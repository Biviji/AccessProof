from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from pydantic import BaseModel, Field

from accessproof.browser_agent import FrameSink, check_expectation, find_element, safe_screenshot, settle
from accessproof.config import Settings
from accessproof.dom import DomElement, active_element, snapshot
from accessproof.locator import Locator
from accessproof.scenario import Scenario, Step

IssueKind = Literal["unreachable", "focus_trap", "focus_lost", "no_focus_indicator", "activation_failed", "not_found"]
Severity = Literal["critical", "serious", "moderate", "minor"]


class FocusStop(BaseModel):
    press: int
    step_index: int
    key: str = "Tab"
    element: DomElement | None = None

    @property
    def left_page(self) -> bool:
        return self.element is None

    def label(self) -> str:
        return self.element.short() if self.element else "(focus left the page)"


class KeyboardIssue(BaseModel):
    kind: IssueKind
    severity: Severity
    message: str
    step_index: int | None = None
    element: DomElement | None = None
    expected_after: DomElement | None = None
    actual_next: DomElement | None = None
    press: int | None = None


class KeyboardStepResult(BaseModel):
    index: int
    action: str
    target: str = ""
    value: str = ""
    status: Literal["pass", "fail", "skipped"]
    tab_presses: int = 0
    activation_key: str = ""
    element: DomElement | None = None
    error: str = ""


class KeyboardRun(BaseModel):
    mode: str = "keyboard"
    status: Literal["pass", "fail"]
    url: str
    final_url: str = ""
    steps: list[KeyboardStepResult] = Field(default_factory=list)
    focus_path: list[FocusStop] = Field(default_factory=list)
    issues: list[KeyboardIssue] = Field(default_factory=list)
    total_presses: int = 0
    error: str = ""

    @property
    def reachable(self) -> list[DomElement]:
        seen: dict[str, DomElement] = {}
        for stop in self.focus_path:
            if stop.element is not None and stop.element.ap_id not in seen:
                seen[stop.element.ap_id] = stop.element
        return list(seen.values())


def tab_sweep(page: Page, max_presses: int = 60) -> list[DomElement]:
    page.evaluate("() => { if (document.activeElement) document.activeElement.blur(); window.scrollTo(0, 0); }")
    order: list[DomElement] = []
    seen: set[str] = set()
    for _ in range(max_presses):
        page.keyboard.press("Tab")
        focused = active_element(page)
        if focused is None:
            if order:
                break
            continue
        if focused.ap_id in seen:
            break
        seen.add(focused.ap_id)
        order.append(focused)
    return order


def precedes(a: DomElement, b: DomElement) -> bool:
    if a.y + a.height / 2 < b.y:
        return True
    same_row = abs((a.y + a.height / 2) - (b.y + b.height / 2)) < max(a.height, b.height) / 2
    return same_row and a.x < b.x


class TabOutcome(BaseModel):
    reached: bool
    presses: int
    cycle_complete: bool = False
    left_page: bool = False
    stops: list[FocusStop] = Field(default_factory=list)


class KeyboardNavigator:
    def __init__(self, settings: Settings, locator: Locator, frame_sink: FrameSink | None = None, log: Callable[[str], None] | None = None):
        self.settings = settings
        self.locator = locator
        self.frame_sink = frame_sink
        self.log = log or (lambda message: None)
        self._no_indicator: set[str] = set()

    def run(self, page: Page, scenario: Scenario, url: str) -> KeyboardRun:
        run = KeyboardRun(status="pass", url=url)
        self._no_indicator = set()
        try:
            page.goto(url, wait_until="domcontentloaded")
        except PlaywrightError as exc:
            run.status = "fail"
            run.error = f"Could not open {url}: {str(exc).splitlines()[0]}"
            return run
        settle(page)
        page.evaluate("() => { if (document.activeElement) document.activeElement.blur(); window.scrollTo(0, 0); }")
        self._capture(page, "keyboard-start", {"press": 0, "step": 0, "kind": "start"})
        for index, step in enumerate(scenario.steps):
            if run.status == "fail":
                run.steps.append(KeyboardStepResult(index=index, action=step.action, target=step.target, value=step.value, status="skipped"))
                continue
            result = self._run_step(page, run, index, step, scenario)
            run.steps.append(result)
            self.log(f"[keyboard] {step.describe()}: {result.status.upper()}" + (f" ({result.error})" if result.error else ""))
            if result.status == "fail":
                run.status = "fail"
                run.error = f"Step {index + 1} failed: {step.describe()}: {result.error}"
        run.final_url = page.url
        return run

    def _run_step(self, page: Page, run: KeyboardRun, index: int, step: Step, scenario: Scenario) -> KeyboardStepResult:
        result = KeyboardStepResult(index=index, action=step.action, target=step.target, value=step.value, status="fail")
        if step.action == "press":
            page.keyboard.press(step.value)
            result.status = "pass"
            return result
        if not step.needs_element:
            ok, _, error = check_expectation(page, step, self.settings)
            if ok:
                result.status = "pass"
                return result
            result.error = error
            previous = scenario.steps[index - 1] if index else None
            if previous is not None and previous.action == "click":
                activated = run.steps[-1].element if run.steps else None
                key = run.steps[-1].activation_key if run.steps else "Enter"
                run.issues.append(KeyboardIssue(
                    kind="activation_failed",
                    severity="critical",
                    step_index=index - 1,
                    element=activated,
                    message=f'Pressing {key} on {activated.short() if activated else previous.target} did not complete the action: "{step.value}" never appeared',
                ))
            return result
        found, _ = find_element(page, self.locator, step, self.settings)
        if found.element is None:
            result.error = f'Element "{step.target}" not found; stopped instead of guessing'
            run.issues.append(KeyboardIssue(kind="not_found", severity="serious", step_index=index, message=result.error))
            return result
        target = found.element
        result.element = target
        outcome = self._tab_to(page, run, index, target)
        result.tab_presses = outcome.presses
        if not outcome.reached:
            issue = self._unreached_issue(index, target, outcome)
            run.issues.append(issue)
            result.error = issue.message
            self._capture(page, f"keyboard-missed-step-{index + 1}", {
                "press": run.total_presses,
                "step": index,
                "kind": "failure",
                "target": target.bbox,
                "focused": issue.actual_next.bbox if issue.actual_next else None,
                "caption": f"Missed: {target.display_name}",
            })
            return result
        try:
            result.activation_key = self._activate(page, step, target)
        except PlaywrightError as exc:
            result.error = str(exc).splitlines()[0]
            return result
        result.status = "pass"
        return result

    def _tab_to(self, page: Page, run: KeyboardRun, index: int, target: DomElement) -> TabOutcome:
        focusable = [el for el in snapshot(page) if el.focusable]
        limit = max(10, len(focusable) * 2 + 4)
        outcome = TabOutcome(reached=False, presses=0)
        current = active_element(page)
        if current is not None and current.ap_id == target.ap_id:
            outcome.reached = True
            return outcome
        seen: list[str] = [current.ap_id] if current is not None else []
        previous_left = current is None
        last_element = current
        while outcome.presses < limit:
            page.keyboard.press("Tab")
            outcome.presses += 1
            run.total_presses += 1
            focused = active_element(page)
            stop = FocusStop(press=run.total_presses, step_index=index, element=focused)
            run.focus_path.append(stop)
            outcome.stops.append(stop)
            self._capture(page, f"keyboard-tab-{run.total_presses:03d}", {
                "press": run.total_presses,
                "step": index,
                "kind": "tab",
                "focused": focused.bbox if focused else None,
                "target": target.bbox,
                "caption": f"Tab {run.total_presses}: {focused.display_name if focused else 'left the page'}",
            })
            if focused is None:
                outcome.left_page = True
                previous_left = True
                continue
            self._check_indicator(run, index, focused, run.total_presses)
            if focused.ap_id == target.ap_id:
                outcome.reached = True
                return outcome
            if focused.ap_id in seen:
                outcome.cycle_complete = True
                return outcome
            if previous_left and last_element is not None and precedes(last_element, focused):
                run.issues.append(KeyboardIssue(
                    kind="focus_lost",
                    severity="serious",
                    step_index=index,
                    element=focused,
                    press=run.total_presses,
                    message=f"Focus left the page and came back to {focused.short()} instead of continuing in order",
                ))
            previous_left = False
            last_element = focused
            seen.append(focused.ap_id)
        return outcome

    def _check_indicator(self, run: KeyboardRun, index: int, element: DomElement, press: int) -> None:
        if element.focus_indicator or element.ap_id in self._no_indicator:
            return
        self._no_indicator.add(element.ap_id)
        run.issues.append(KeyboardIssue(
            kind="no_focus_indicator",
            severity="moderate",
            step_index=index,
            element=element,
            press=press,
            message=f"{element.short()} has no visible focus indicator: keyboard users cannot see where they are",
        ))

    def _unreached_issue(self, index: int, target: DomElement, outcome: TabOutcome) -> KeyboardIssue:
        elements = [stop.element for stop in outcome.stops if stop.element is not None]
        unique = list({el.ap_id: el for el in elements}.values())
        if not outcome.left_page and (target.focusable or not outcome.cycle_complete):
            names = ", ".join(el.short() for el in unique[:4])
            return KeyboardIssue(
                kind="focus_trap",
                severity="critical",
                step_index=index,
                element=target,
                press=outcome.stops[-1].press if outcome.stops else None,
                message=f"Focus is trapped among {names}; {target.short()} can never be reached with Tab",
            )
        before = [el for el in unique if precedes(el, target)]
        expected_after = max(before, key=lambda el: (el.y + el.height / 2, el.x)) if before else None
        actual_next = None
        press = None
        if expected_after is not None:
            stops = outcome.stops
            for position, stop in enumerate(stops):
                if stop.element is not None and stop.element.ap_id == expected_after.ap_id and position + 1 < len(stops):
                    actual_next = stops[position + 1].element
                    press = stops[position + 1].press
                    break
        reason = "it is not focusable" if not target.focusable else "Tab never lands on it"
        if expected_after is not None:
            after = actual_next.short() if actual_next else "outside the page"
            detail = f"focus moves from {expected_after.short()} straight to {after}"
        else:
            detail = "no element before it is in the Tab order"
        return KeyboardIssue(
            kind="unreachable",
            severity="critical",
            step_index=index,
            element=target,
            expected_after=expected_after,
            actual_next=actual_next,
            press=press,
            message=f"{target.short()} cannot be reached with the keyboard ({reason}): {detail}",
        )

    def _activate(self, page: Page, step: Step, target: DomElement) -> str:
        if step.action == "fill":
            page.keyboard.press("Control+A")
            page.keyboard.type(step.value)
            return "type"
        key = "Space" if step.action == "check" or target.is_toggle else "Enter"
        page.keyboard.press(key)
        return key

    def _capture(self, page: Page, label: str, meta: dict) -> None:
        if self.frame_sink is None:
            return
        png = safe_screenshot(page)
        if png is not None:
            self.frame_sink(label, png, meta)
