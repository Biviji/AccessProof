from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from accessproof.config import Settings
from accessproof.llm import LLM
from accessproof.regression import BaselineStore
from accessproof.runner import Runner, file_issue, list_results, load_result, new_run_id, result_json
from accessproof.scenario import find_scenario, list_scenarios
from accessproof.urlguard import check_public_url
from server.demo import router as demo_router

UI_DIR = Path(__file__).parent / "ui"
MAX_QUEUED_PUBLIC = 3


class RunRequest(BaseModel):
    scenario: str = "login"
    url: str | None = None
    baseline_mode: Literal["auto", "save", "compare"] = "auto"


class IssueRequest(BaseModel):
    dry_run: bool = True


class RunState:
    def __init__(self, run_id: str, scenario: str, url: str):
        self.id = run_id
        self.scenario = scenario
        self.url = url
        self.status = "queued"
        self.log: list[str] = []
        self.error = ""

    def add(self, message: str) -> None:
        self.log.append(f"{datetime.now():%H:%M:%S} {message}")


class RunManager:
    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="accessproof-run")
        self.states: dict[str, RunState] = {}
        self.lock = threading.Lock()

    def start(self, settings: Settings, body: RunRequest) -> RunState:
        scenario = find_scenario(settings.scenarios_dir, body.scenario)
        url = scenario.resolve_url(body.url or None, settings.base_url)
        if settings.public_mode:
            if len(self.active()) >= MAX_QUEUED_PUBLIC:
                raise ValueError("The demo is busy with other tests. Try again in a minute.")
            check_public_url(url, {urlsplit(settings.base_url).hostname or ""})
        state = RunState(new_run_id(), scenario.name, url)
        with self.lock:
            self.states[state.id] = state

        def work() -> None:
            state.status = "running"
            try:
                Runner(settings, log=state.add).run(scenario, url, body.baseline_mode, run_id=state.id)
                state.status = "done"
            except Exception as exc:
                state.status = "error"
                state.error = f"{type(exc).__name__}: {exc}"
                state.add(state.error)

        self.pool.submit(work)
        return state

    def active(self) -> list[RunState]:
        with self.lock:
            return [s for s in self.states.values() if s.status in {"queued", "running"}]


def create_app(settings: Settings | None = None) -> FastAPI:
    base_settings = settings or Settings.from_env()
    base_settings.runs_dir.mkdir(parents=True, exist_ok=True)
    manager = RunManager()
    app = FastAPI(title="AccessProof")
    app.include_router(demo_router)

    @app.middleware("http")
    async def revalidate_ui(request: Request, call_next):
        response = await call_next(request)
        if request.url.path in {"/", "/app"} or request.url.path.startswith("/ui/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    app.mount("/artifacts", StaticFiles(directory=base_settings.runs_dir), name="artifacts")
    app.mount("/ui", StaticFiles(directory=UI_DIR), name="ui")

    def current(request: Request) -> Settings:
        return base_settings.with_overrides(base_url=str(request.base_url).rstrip("/"))

    @app.get("/", include_in_schema=False)
    def landing() -> FileResponse:
        return FileResponse(UI_DIR / "landing.html")

    @app.get("/app", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(UI_DIR / "index.html")

    @app.get("/api/config")
    def config(request: Request) -> dict:
        s = current(request)
        llm = LLM(s)
        return {
            "llm_enabled": llm.enabled,
            "llm_status": llm.status(),
            "llm_provider": s.llm_provider,
            "llm_label": s.llm_label,
            "model": s.model,
            "github_configured": s.github_configured,
            "github_repo": s.github_repo or "",
            "base_url": s.base_url,
            "demo": [
                {"id": "v1", "label": "Version 1 (before update)", "url": f"{s.base_url}/demo/v1/login"},
                {"id": "v2", "label": "Version 2 (after update)", "url": f"{s.base_url}/demo/v2/login"},
            ],
        }

    @app.get("/api/scenarios")
    def scenarios() -> list[dict]:
        return [s.model_dump() for s in list_scenarios(base_settings.scenarios_dir)]

    @app.get("/api/baselines")
    def baselines() -> list[dict]:
        return [
            {"scenario": b.scenario, "url": b.url, "created_at": b.created_at, "tab_order": [t.name for t in b.tab_order], "elements": len(b.elements)}
            for b in BaselineStore(base_settings.baselines_dir).list()
        ]

    @app.delete("/api/baselines/{scenario}")
    def delete_baseline(scenario: str) -> dict:
        return {"deleted": BaselineStore(base_settings.baselines_dir).delete(scenario)}

    @app.post("/api/runs", status_code=202)
    def start_run(body: RunRequest, request: Request) -> dict:
        try:
            state = manager.start(current(request), body)
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"id": state.id, "status": state.status, "url": state.url}

    @app.get("/api/runs")
    def runs() -> list[dict]:
        items = [{"id": s.id, "scenario": s.scenario, "url": s.url, "status": s.status, "verdict": None, "summary": ""} for s in manager.active()]
        for r in list_results(base_settings):
            items.append({"id": r.id, "scenario": r.scenario, "url": r.url, "status": "done", "verdict": r.verdict, "summary": r.summary, "started_at": r.started_at, "duration_s": r.duration_s})
        return items

    @app.get("/api/runs/{run_id}")
    def run(run_id: str) -> dict:
        state = manager.states.get(run_id)
        result = load_result(base_settings, run_id)
        if state is None and result is None:
            raise HTTPException(status_code=404, detail="Unknown run")
        return {
            "id": run_id,
            "status": state.status if state else "done",
            "log": state.log if state else [],
            "error": state.error if state else "",
            "result": result_json(result) if result and (state is None or state.status in {"done", "error"}) else None,
        }

    @app.post("/api/runs/{run_id}/issue")
    def issue(run_id: str, body: IssueRequest, request: Request) -> dict:
        result = load_result(base_settings, run_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Unknown run")
        s = current(request)
        if not body.dry_run and not s.github_configured:
            raise HTTPException(status_code=400, detail="Set GITHUB_TOKEN and GITHUB_REPO in .env to create issues")
        try:
            issue_result = file_issue(s, result, dry_run=body.dry_run)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return issue_result.model_dump()

    return app

