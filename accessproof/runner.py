from __future__ import annotations

import json
import secrets
import shutil
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from accessproof.a11y_tree import AccessibilityAnalyzer, AccessibilityReport
from accessproof.browser import open_browser
from accessproof.browser_agent import AgentRun, BrowserAgent, safe_screenshot
from accessproof.config import Settings
from accessproof.evidence import Evidence, EvidenceRecorder
from accessproof.github_integration import Finding, GitHubClient, IssueResult, IssueWriter, publish_issue
from accessproof.keyboard import KeyboardIssue, KeyboardNavigator, KeyboardRun, tab_sweep
from accessproof.llm import LLM
from accessproof.locator import Locator
from accessproof.regression import BaselineStore, RegressionReport, build_snapshot, compare
from accessproof.scenario import Scenario

BaselineMode = Literal["auto", "save", "compare"]
Log = Callable[[str], None]


class LLMUsage(BaseModel):
    enabled: bool
    model: str
    provider: str = "anthropic"
    calls: int = 0
    errors: list[str] = Field(default_factory=list)


class RunResult(BaseModel):
    id: str
    scenario: str
    url: str
    started_at: str
    finished_at: str = ""
    duration_s: float = 0.0
    verdict: Literal["PASS", "FAIL"] = "FAIL"
    summary: str = ""
    baseline_action: Literal["saved", "saved_first", "compared", "none"] = "none"
    mouse: AgentRun | None = None
    keyboard: KeyboardRun | None = None
    accessibility: AccessibilityReport | None = None
    regression: RegressionReport | None = None
    tab_order: list[str] = Field(default_factory=list)
    evidence: Evidence | None = None
    finding: Finding | None = None
    issue: IssueResult | None = None
    llm: LLMUsage | None = None
    error: str = ""


def new_run_id() -> str:
    now = datetime.now()
    return now.strftime("%Y%m%d-%H%M%S") + f"{now.microsecond // 1000:03d}-" + secrets.token_hex(2)


def primary_issue(keyboard: KeyboardRun | None) -> KeyboardIssue | None:
    if keyboard is None:
        return None
    for kind in ("unreachable", "focus_trap", "activation_failed", "focus_lost", "not_found"):
        for issue in keyboard.issues:
            if issue.kind == kind:
                return issue
    return None


def _noun(issue: KeyboardIssue, result: RunResult) -> str:
    name = issue.element.display_name if issue.element else ""
    if result.regression:
        for regression in result.regression.regressions:
            if regression.element.lower() == name.lower() and regression.before.startswith("role="):
                return regression.before.removeprefix("role=")
    step = result.keyboard.steps[issue.step_index] if result.keyboard and issue.step_index is not None else None
    target = (step.target if step else "").lower()
    for word in ("button", "link", "field", "checkbox"):
        if word in target:
            return word
    return issue.element.semantic_kind if issue.element else "element"


def build_finding(result: RunResult) -> Finding | None:
    if result.verdict == "PASS":
        return None
    issue = primary_issue(result.keyboard)
    others: list[str] = []
    if result.keyboard:
        others += [i.message for i in result.keyboard.issues if i is not issue]
    if result.regression:
        others += [f"Regression: {r.message}" for r in result.regression.regressions]
    if result.accessibility:
        others += [f"axe-core {f.rule_id} on `{f.target}`: {f.fix}" for f in result.accessibility.fixes]
    if issue is not None and issue.element is not None:
        element = issue.element
        name = element.display_name
        noun = _noun(issue, result)
        presses_before = 0
        path: list[str] = []
        if issue.expected_after is not None and result.keyboard:
            for stop in result.keyboard.focus_path:
                if stop.element is not None:
                    path.append(stop.element.display_name)
                    if stop.element.ap_id == issue.expected_after.ap_id:
                        presses_before = stop.press
                        break
        steps = [f"Open {result.url}", "Click the page background (or reload) so focus starts at the top of the page"]
        if presses_before:
            steps.append(f"Press Tab {presses_before} times: focus moves through " + " → ".join(f'"{p}"' for p in path))
            steps.append(f'Press Tab once more, expecting focus on "{name}"')
        else:
            steps.append(f'Keep pressing Tab and watch for focus on "{name}"')
        if issue.kind == "unreachable":
            actual_next = issue.actual_next.display_name if issue.actual_next else "outside the page"
            reason = f"<{element.tag}> with no tabindex" if not element.focusable else "an element left out of the Tab order"
            actual = f'Focus skips "{name}" and lands on "{actual_next}". The {noun} is {reason}, so keyboard users cannot activate it.'
            summary = f'The "{name}" {noun} cannot be reached with the keyboard, so the "{result.scenario}" flow cannot be completed without a mouse.'
            title = f'[A11y] "{name}" {noun} is not reachable with the keyboard'
        elif issue.kind == "focus_trap":
            actual = issue.message
            summary = f'Keyboard focus gets trapped before "{name}", so the "{result.scenario}" flow cannot be completed.'
            title = f'[A11y] Keyboard focus is trapped before "{name}"'
        else:
            actual = issue.message
            summary = issue.message
            title = f'[A11y] "{name}" {noun} does not work with the keyboard'
        if element.tag in {"div", "span"} and noun in {"button", "link"}:
            tag = "button type=\"submit\"" if noun == "button" else 'a href="..."'
            close = "button" if noun == "button" else "a"
            css = f' class="{element.css_class}"' if element.css_class else ""
            fix = f"Use a native element instead of <{element.tag}>:\n\n```html\n<{tag}{css}>{name}</{close}>\n```\n\nIf it must stay a <{element.tag}>, add role=\"{noun}\", tabindex=\"0\" and Enter/Space key handlers."
        else:
            fix = "Make the element focusable and reachable in a logical Tab order, and make sure Enter or Space activates it."
        return Finding(
            scenario=result.scenario,
            url=result.url,
            element=f'"{name}" {noun}',
            element_html=element.html,
            severity=issue.severity if issue.severity != "minor" else "moderate",
            summary=summary,
            title_hint=title,
            steps_to_reproduce=steps,
            expected=f'Focus moves to "{name}", it is visibly highlighted, and Enter activates it.',
            actual=actual,
            impact="People who use a keyboard, a screen reader or a switch device cannot complete this flow.",
            suggested_fix=fix,
            details=others,
        )
    reason = (result.mouse.error if result.mouse and result.mouse.status == "fail" else "") or (
        result.regression.regressions[0].message if result.regression and result.regression.regressions else result.summary
    )
    return Finding(
        scenario=result.scenario,
        url=result.url,
        element=result.scenario,
        severity="critical" if result.mouse and result.mouse.status == "fail" else "serious",
        summary=reason,
        title_hint=f"[A11y] {result.scenario}: {reason}"[:120],
        steps_to_reproduce=[f"Open {result.url}", f'Follow the "{result.scenario}" scenario'],
        expected="The scenario completes and matches the accessibility baseline.",
        actual=reason,
        details=others,
    )


def summarize(result: RunResult) -> str:
    parts = []
    if result.mouse:
        parts.append(f"mouse {result.mouse.status.upper()}")
    if result.keyboard:
        parts.append(f"keyboard {result.keyboard.status.upper()}")
    if result.accessibility:
        parts.append(f"{len(result.accessibility.violations)} axe violation(s)")
    if result.regression and result.regression.status != "no_baseline":
        parts.append(f"{len(result.regression.regressions)} regression(s)")
    elif result.baseline_action in {"saved", "saved_first"}:
        parts.append("baseline saved")
    issue = primary_issue(result.keyboard)
    head = issue.message if issue and issue.severity == "critical" else ""
    return (head + " | " if head else "") + ", ".join(parts)


class Runner:
    def __init__(self, settings: Settings, log: Log | None = None):
        self.settings = settings
        self.log = log or (lambda message: None)
        self.llm = LLM(settings)
        self.locator = Locator(self.llm)
        self.store = BaselineStore(settings.baselines_dir)

    def run(self, scenario: Scenario, url: str | None = None, baseline_mode: BaselineMode = "auto", run_id: str | None = None) -> RunResult:
        target = scenario.resolve_url(url, self.settings.base_url)
        run_id = run_id or new_run_id()
        run_dir = self.settings.runs_dir / run_id
        recorder = EvidenceRecorder(run_dir)
        started = time.monotonic()
        result = RunResult(id=run_id, scenario=scenario.name, url=target, started_at=datetime.now(UTC).isoformat(timespec="seconds"))
        self.log(f"Run {run_id}: {scenario.name} on {target} (LLM {'on: ' + self.llm.label if self.llm.enabled else 'off, using heuristics: ' + self.llm.status()})")
        try:
            self._execute(scenario, target, baseline_mode, recorder, result)
        except Exception as exc:
            result.error = f"{type(exc).__name__}: {exc}"
            result.verdict = "FAIL"
            self.log(f"Run crashed: {result.error}")
        result.evidence = recorder.evidence
        result.finding = build_finding(result)
        result.summary = result.error or summarize(result)
        result.duration_s = round(time.monotonic() - started, 2)
        result.finished_at = datetime.now(UTC).isoformat(timespec="seconds")
        result.llm = LLMUsage(enabled=self.llm.enabled, model=self.settings.model, provider=self.settings.llm_provider, calls=self.llm.calls, errors=self.llm.errors)
        save_result(self.settings, result)
        self.log(f"Verdict: {result.verdict}: {result.summary}")
        return result

    def _execute(self, scenario: Scenario, url: str, baseline_mode: BaselineMode, recorder: EvidenceRecorder, result: RunResult) -> None:
        run_dir = recorder.run_dir
        with open_browser(self.settings) as launcher:
            self.log("Module 1: browser agent runs the scenario with the mouse")
            with launcher.session(run_dir / "raw-video" / "mouse", recorder.attach("mouse")) as mouse_session:
                result.mouse = BrowserAgent(self.settings, self.locator, recorder.sink("mouse"), self.log).run(mouse_session.page, scenario, url)
            recorder.add_video("mouse", mouse_session.video_path)
            self.log("Module 2: keyboard navigator runs the same scenario with Tab, Enter and Space only")
            with launcher.session(run_dir / "raw-video" / "keyboard", recorder.attach("keyboard")) as kb_session:
                result.keyboard = KeyboardNavigator(self.settings, self.locator, recorder.sink("keyboard"), self.log).run(kb_session.page, scenario, url)
            recorder.add_video("keyboard", kb_session.video_path)
            shutil.rmtree(run_dir / "raw-video", ignore_errors=True)
            self.log("Module 3: reading the accessibility tree and running axe-core")
            with launcher.session() as analysis:
                analysis.page.goto(url, wait_until="domcontentloaded")
                shot = safe_screenshot(analysis.page)
                result.accessibility = AccessibilityAnalyzer(self.llm).analyze(analysis.page, shot)
                order = tab_sweep(analysis.page)
                result.tab_order = [el.display_name for el in order]
        self.log("Module 4: comparing with the baseline")
        snapshot = build_snapshot(scenario.name, url, result.mouse, result.keyboard, result.accessibility, order)
        baseline = self.store.load(scenario.name)
        if baseline_mode == "save":
            self.store.save(snapshot)
            result.baseline_action = "saved"
        elif baseline is not None:
            result.regression = compare(baseline, snapshot)
            result.baseline_action = "compared"
        elif baseline_mode == "auto" and result.mouse.status == "pass" and result.keyboard.status == "pass":
            self.store.save(snapshot)
            result.baseline_action = "saved_first"
        else:
            result.regression = RegressionReport(status="no_baseline")
        for error in self.llm.errors:
            self.log(f"[llm] {error}")
        for regression in result.regression.regressions if result.regression else []:
            self.log(f"[regression] {regression.severity}: {regression.message}")
        self.log("Module 5: assembling evidence")
        issue = primary_issue(result.keyboard)
        missed = issue.press if issue else None
        recorder.build_gif("keyboard", missed_press=missed)
        if issue is not None and issue.element is not None:
            focused = issue.actual_next.bbox if issue.actual_next else None
            caption = f'Focus should be on "{issue.element.display_name}"'
            if issue.actual_next is not None:
                caption += f' but went to "{issue.actual_next.display_name}"'
            recorder.failure_screenshot("keyboard", missed, issue.element.bbox, focused, caption)
        failed = result.mouse.status == "fail" or result.keyboard.status == "fail"
        blocking = result.regression is not None and result.regression.status == "fail"
        critical = any(i.severity == "critical" for i in result.keyboard.issues)
        result.verdict = "FAIL" if failed or blocking or critical else "PASS"


def save_result(settings: Settings, result: RunResult) -> Path:
    path = settings.runs_dir / result.id / "result.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
    return path


def load_result(settings: Settings, run_id: str) -> RunResult | None:
    path = settings.runs_dir / run_id / "result.json"
    if not path.exists() or "/" in run_id or "\\" in run_id or ".." in run_id:
        return None
    return RunResult.model_validate_json(path.read_text(encoding="utf-8"))


def list_results(settings: Settings, limit: int = 30) -> list[RunResult]:
    if not settings.runs_dir.exists():
        return []
    results = []
    for path in sorted(settings.runs_dir.glob("*/result.json"), reverse=True)[:limit]:
        try:
            results.append(RunResult.model_validate_json(path.read_text(encoding="utf-8")))
        except ValueError:
            continue
    return results


def file_issue(settings: Settings, result: RunResult, dry_run: bool = False) -> IssueResult:
    finding = result.finding or build_finding(result)
    if finding is None:
        raise ValueError("This run passed: there is nothing to report")
    run_dir = settings.runs_dir / result.id
    evidence = result.evidence or Evidence(run_dir=str(run_dir))
    files = {
        "failure": run_dir / evidence.failure_screenshot if evidence.failure_screenshot else None,
        "gif": run_dir / evidence.gif if evidence.gif else None,
        "video": run_dir / evidence.videos["keyboard"] if "keyboard" in evidence.videos else None,
        "report": run_dir / "result.json",
    }
    files = {key: path for key, path in files.items() if path is not None}
    base = f"{settings.base_url}/artifacts/{result.id}"
    local = {key: f"{base}/{path.relative_to(run_dir).as_posix()}" for key, path in files.items()}
    client = GitHubClient(settings.github_token, settings.github_repo) if settings.github_configured and not dry_run else None
    issue = publish_issue(finding, IssueWriter(LLM(settings)), files, result.id, client, local, dry_run=dry_run or client is None)
    result.issue = issue
    save_result(settings, result)
    return issue


def result_json(result: RunResult) -> dict:
    return json.loads(result.model_dump_json())
