from __future__ import annotations

import base64
import io
import time
from collections.abc import Callable
from typing import Literal

from PIL import Image
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from pydantic import BaseModel, Field

from accessproof.config import Settings
from accessproof.dom import DomElement, snapshot
from accessproof.locator import LocateResult, Locator
from accessproof.scenario import Scenario, Step

FrameSink = Callable[[str, bytes, dict], None]
Status = Literal["pass", "fail", "skipped"]


class StepResult(BaseModel):
    index: int
    action: str
    target: str = ""
    value: str = ""
    status: Status
    attempts: int = 0
    method: str = ""
    element: DomElement | None = None
    reason: str = ""
    error: str = ""
    duration_ms: int = 0


class AgentRun(BaseModel):
    mode: str = "mouse"
    status: Literal["pass", "fail"]
    url: str
    final_url: str = ""
    steps: list[StepResult] = Field(default_factory=list)
    error: str = ""


def settle(page: Page, timeout_ms: int = 3000) -> None:
    try:
        page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
    except PlaywrightError:
        pass


def _devtools(page: Page):
    session = getattr(page, "_accessproof_cdp", None)
    if session is None:
        session = page.context.new_cdp_session(page)
        setattr(page, "_accessproof_cdp", session)
    return session


def safe_screenshot(page: Page) -> bytes | None:
    try:
        data = _devtools(page).send("Page.captureScreenshot", {"format": "png"})["data"]
        width, height = page.evaluate("[window.innerWidth, window.innerHeight]")
    except PlaywrightError:
        return None
    png = base64.b64decode(data)
    image = Image.open(io.BytesIO(png))
    if (image.width, image.height) == (width, height):
        return png
    out = io.BytesIO()
    image.resize((width, height), Image.LANCZOS).save(out, format="PNG")
    return out.getvalue()


def find_element(
    page: Page,
    locator: Locator,
    step: Step,
    settings: Settings,
    on_attempt: Callable[[int, LocateResult], None] | None = None,
) -> tuple[LocateResult, int]:
    result = LocateResult(reason="not attempted")
    for attempt in range(1, settings.max_attempts + 1):
        settle(page)
        elements = snapshot(page)
        result = locator.locate(elements, safe_screenshot(page), step.target, step.action)
        if on_attempt is not None:
            on_attempt(attempt, result)
        if result.element is not None:
            return result, attempt
        time.sleep(0.4 * attempt)
    return result, settings.max_attempts


def check_expectation(page: Page, step: Step, settings: Settings) -> tuple[bool, int, str]:
    error = ""
    for attempt in range(1, settings.max_attempts + 1):
        try:
            if step.action == "expect_text":
                page.get_by_text(step.value).first.wait_for(state="visible", timeout=settings.action_timeout_ms // settings.max_attempts)
            else:
                page.wait_for_url(f"**{step.value}**", timeout=settings.action_timeout_ms // settings.max_attempts)
            return True, attempt, ""
        except PlaywrightError as exc:
            error = str(exc).splitlines()[0]
    return False, settings.max_attempts, error or f'"{step.value}" did not appear'


class BrowserAgent:
    def __init__(self, settings: Settings, locator: Locator, frame_sink: FrameSink | None = None, log: Callable[[str], None] | None = None):
        self.settings = settings
        self.locator = locator
        self.frame_sink = frame_sink
        self.log = log or (lambda message: None)

    def run(self, page: Page, scenario: Scenario, url: str) -> AgentRun:
        run = AgentRun(status="pass", url=url)
        try:
            page.goto(url, wait_until="domcontentloaded")
        except PlaywrightError as exc:
            run.status = "fail"
            run.error = f"Could not open {url}: {str(exc).splitlines()[0]}"
            return run
        for index, step in enumerate(scenario.steps):
            if run.status == "fail":
                run.steps.append(StepResult(index=index, action=step.action, target=step.target, value=step.value, status="skipped"))
                continue
            result = self._run_step(page, index, step)
            run.steps.append(result)
            self.log(f"[mouse] {step.describe()}: {result.status.upper()}" + (f" ({result.error})" if result.error else ""))
            if result.status == "fail":
                run.status = "fail"
                run.error = f"Step {index + 1} failed: {step.describe()}: {result.error}"
                self._capture(page, f"mouse-fail-step-{index + 1}", {"step": index, "kind": "failure"})
        run.final_url = page.url
        return run

    def _run_step(self, page: Page, index: int, step: Step) -> StepResult:
        started = time.monotonic()
        result = StepResult(index=index, action=step.action, target=step.target, value=step.value, status="fail")
        if not step.needs_element:
            self._simple_step(page, step, result)
        else:
            self._element_step(page, step, result)
        result.duration_ms = int((time.monotonic() - started) * 1000)
        return result

    def _simple_step(self, page: Page, step: Step, result: StepResult) -> None:
        if step.action == "press":
            page.keyboard.press(step.value)
            result.status, result.attempts = "pass", 1
            return
        ok, attempts, error = check_expectation(page, step, self.settings)
        result.status = "pass" if ok else "fail"
        result.attempts = attempts
        result.error = error

    def _element_step(self, page: Page, step: Step, result: StepResult) -> None:
        attempts = 0
        last_error = ""
        while attempts < self.settings.max_attempts:
            found, used = find_element(page, self.locator, step, self.settings)
            attempts += used
            result.method = found.method
            result.reason = found.reason
            if found.element is None:
                last_error = f'Element "{step.target}" not found after {used} attempts; stopped instead of guessing'
                break
            result.element = found.element
            try:
                handle = page.locator(found.element.selector)
                if step.action == "fill":
                    handle.fill(step.value)
                elif step.action == "check":
                    handle.check()
                else:
                    handle.click()
                result.status = "pass"
                result.attempts = attempts
                return
            except PlaywrightError as exc:
                last_error = str(exc).splitlines()[0]
                time.sleep(0.4 * attempts)
        result.attempts = min(attempts, self.settings.max_attempts)
        result.error = last_error

    def _capture(self, page: Page, label: str, meta: dict) -> None:
        if self.frame_sink is None:
            return
        png = safe_screenshot(page)
        if png is not None:
            self.frame_sink(label, png, meta)
