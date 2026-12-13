from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from accessproof.a11y_tree import AccessibilityReport
from accessproof.browser_agent import AgentRun
from accessproof.dom import DomElement
from accessproof.keyboard import KeyboardRun

RegressionKind = Literal["scenario", "semantics", "keyboard", "axe", "focus_order", "missing"]
Severity = Literal["critical", "serious", "moderate", "minor"]
SEVERITY_ORDER = {"critical": 0, "serious": 1, "moderate": 2, "minor": 3}


class BaselineElement(BaseModel):
    role: str
    name: str
    focusable: bool = False


class TabEntry(BaseModel):
    name: str
    kind: str
    tag: str


class Snapshot(BaseModel):
    scenario: str
    url: str
    created_at: str
    mouse_status: str
    keyboard_status: str
    elements: list[BaselineElement] = Field(default_factory=list)
    named_nodes: dict[str, str] = Field(default_factory=dict)
    tab_order: list[TabEntry] = Field(default_factory=list)
    axe_rules: dict[str, str] = Field(default_factory=dict)
    scenario_log: list[dict] = Field(default_factory=list)


class Regression(BaseModel):
    kind: RegressionKind
    severity: Severity
    element: str = ""
    before: str = ""
    after: str = ""
    message: str


class RegressionReport(BaseModel):
    status: Literal["pass", "fail", "no_baseline"]
    baseline_created_at: str = ""
    baseline_url: str = ""
    regressions: list[Regression] = Field(default_factory=list)

    @property
    def critical(self) -> list[Regression]:
        return [r for r in self.regressions if r.severity == "critical"]


def _norm(name: str) -> str:
    return " ".join(name.lower().split())


def build_snapshot(
    scenario: str,
    url: str,
    mouse: AgentRun,
    keyboard: KeyboardRun,
    accessibility: AccessibilityReport,
    tab_order: list[DomElement],
) -> Snapshot:
    named: dict[str, str] = {}
    for node in accessibility.nodes:
        if not node.name:
            continue
        key = _norm(node.name)
        if key not in named or node.interactive:
            named[key] = node.role
    return Snapshot(
        scenario=scenario,
        url=url,
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        mouse_status=mouse.status,
        keyboard_status=keyboard.status,
        elements=[BaselineElement(role=n.role, name=n.name, focusable=n.focusable) for n in accessibility.interactive if n.name],
        named_nodes=named,
        tab_order=[TabEntry(name=el.display_name, kind=el.semantic_kind, tag=el.tag) for el in tab_order],
        axe_rules={v.id: v.impact for v in accessibility.violations},
        scenario_log=[
            {"mode": run.mode, "step": s.index + 1, "action": s.action, "target": s.target, "status": s.status}
            for run in (mouse, keyboard)
            for s in run.steps
        ],
    )


def compare(baseline: Snapshot, current: Snapshot) -> RegressionReport:
    found: list[Regression] = []
    for mode, before, after in (("mouse", baseline.mouse_status, current.mouse_status), ("keyboard", baseline.keyboard_status, current.keyboard_status)):
        if before == "pass" and after != "pass":
            found.append(Regression(
                kind="scenario", severity="critical", element=f"{mode} scenario", before="pass", after=after,
                message=f'The "{current.scenario}" scenario passed with the {mode} before this update and fails now',
            ))
    current_interactive = {_norm(el.name): el for el in current.elements}
    for el in baseline.elements:
        key = _norm(el.name)
        now = current_interactive.get(key)
        if now is not None and now.role == el.role:
            if el.focusable and not now.focusable:
                found.append(Regression(
                    kind="keyboard", severity="critical", element=el.name, before="focusable", after="not focusable",
                    message=f'"{el.name}" ({el.role}) was focusable and no longer is',
                ))
            continue
        if now is not None:
            found.append(Regression(
                kind="semantics", severity="critical", element=el.name, before=f"role={el.role}", after=f"role={now.role}",
                message=f'"{el.name}" changed role from {el.role} to {now.role}',
            ))
            continue
        role = current.named_nodes.get(key)
        if role:
            found.append(Regression(
                kind="semantics", severity="critical", element=el.name, before=f"role={el.role}", after=f"role={role} (not interactive)",
                message=f'"{el.name}" was a {el.role} and is now plain {_plain(role)}: screen readers and the keyboard no longer treat it as a {el.role}',
            ))
        else:
            found.append(Regression(
                kind="missing", severity="serious", element=el.name, before=f"role={el.role}", after="missing",
                message=f'"{el.name}" ({el.role}) is no longer in the accessibility tree',
            ))
    now_tab = {_norm(entry.name): entry for entry in current.tab_order}
    before_tab = {_norm(entry.name) for entry in baseline.tab_order}
    for position, entry in enumerate(baseline.tab_order):
        if _norm(entry.name) in now_tab:
            continue
        renamed = current.tab_order[position] if position < len(current.tab_order) else None
        if renamed is not None and renamed.tag == entry.tag and _norm(renamed.name) not in before_tab:
            found.append(Regression(
                kind="semantics", severity="serious", element=entry.name, before=f'name="{entry.name}"', after=f'name="{renamed.name}"',
                message=f'"{entry.name}" ({entry.kind}) is still reachable with Tab but lost its accessible name',
            ))
            continue
        found.append(Regression(
            kind="keyboard", severity="critical", element=entry.name, before="reachable with Tab", after="skipped by Tab",
            message=f'"{entry.name}" ({entry.kind}) was reachable with Tab and is now skipped',
        ))
    common = [_norm(e.name) for e in baseline.tab_order if _norm(e.name) in now_tab]
    common_now = [_norm(e.name) for e in current.tab_order if _norm(e.name) in set(common)]
    if common and common != common_now:
        found.append(Regression(
            kind="focus_order", severity="moderate", element="Tab order", before=" → ".join(common), after=" → ".join(common_now),
            message="The Tab order of existing elements changed",
        ))
    for rule, impact in current.axe_rules.items():
        if rule not in baseline.axe_rules:
            found.append(Regression(
                kind="axe", severity=_axe_severity(impact), element=rule, before="no violation", after=f"{impact} violation",
                message=f'New axe-core violation "{rule}" ({impact})',
            ))
    found.sort(key=lambda r: SEVERITY_ORDER[r.severity])
    blocking = any(r.severity in {"critical", "serious"} for r in found)
    return RegressionReport(
        status="fail" if blocking else "pass",
        baseline_created_at=baseline.created_at,
        baseline_url=baseline.url,
        regressions=found,
    )


def _plain(role: str) -> str:
    return "text" if role == "StaticText" else f"a {role} element"


def _axe_severity(impact: str) -> Severity:
    return impact if impact in SEVERITY_ORDER else "minor"


class BaselineStore:
    def __init__(self, directory: Path):
        self.directory = Path(directory)

    def path(self, scenario: str) -> Path:
        return self.directory / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', scenario)}.json"

    def load(self, scenario: str) -> Snapshot | None:
        path = self.path(scenario)
        if not path.exists():
            return None
        return Snapshot.model_validate_json(path.read_text(encoding="utf-8"))

    def save(self, snapshot: Snapshot) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.path(snapshot.scenario)
        path.write_text(json.dumps(snapshot.model_dump(), indent=2, ensure_ascii=False), encoding="utf-8")
        return path

    def delete(self, scenario: str) -> bool:
        path = self.path(scenario)
        if path.exists():
            path.unlink()
            return True
        return False

    def list(self) -> list[Snapshot]:
        if not self.directory.exists():
            return []
        return [Snapshot.model_validate_json(p.read_text(encoding="utf-8")) for p in sorted(self.directory.glob("*.json"))]
