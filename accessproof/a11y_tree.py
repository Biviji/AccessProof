from __future__ import annotations

import json
import re
from pathlib import Path

import axe_playwright_python
from playwright.sync_api import Page
from pydantic import BaseModel, Field

from accessproof.llm import LLM, image_block

AXE_JS = Path(axe_playwright_python.__file__).parent / "axe.min.js"
INTERACTIVE_ROLES = {
    "button", "link", "textbox", "searchbox", "checkbox", "radio", "combobox", "listbox", "option",
    "menuitem", "menuitemcheckbox", "menuitemradio", "tab", "switch", "slider", "spinbutton", "treeitem",
}
SKIPPED_ROLES = {"InlineTextBox", "LineBreak", "none", "presentation", "RootWebArea"}
IMPACT_ORDER = {"critical": 0, "serious": 1, "moderate": 2, "minor": 3}

FIX_SYSTEM = """You are an accessibility engineer reviewing axe-core violations found on a web page.
For each violation node you get the rule, the failure summary and the element's HTML, plus a screenshot of the page.
Work out from context what the element is for (for example an icon-only button with a trash icon deletes something, an eye icon toggles password visibility) and give a concrete fix: the corrected HTML or the exact attribute to add, with the accessible name a screen reader user would expect.
Keep each explanation to one or two sentences, written for the developer who has to fix it."""

TEMPLATES = {
    "button-name": ("The button has no accessible name, so screen readers announce only \"button\".", 'Add visible text or aria-label="{hint}" to the <button>.'),
    "link-name": ("The link has no accessible name.", 'Add link text or aria-label="{hint}".'),
    "image-alt": ("The image has no text alternative.", 'Add alt="{hint}" (or alt="" if it is decorative).'),
    "label": ("The form field has no label.", 'Add <label for="..."> or aria-label="{hint}".'),
    "color-contrast": ("Text contrast is below the WCAG AA ratio (4.5:1 for body text).", "Darken the text or lighten the background until the ratio is at least 4.5:1."),
    "html-has-lang": ("The page has no language set.", 'Add lang="en" (or the page language) to <html>.'),
    "document-title": ("The page has no title.", "Add a descriptive <title>."),
    "region": ("Content is outside any landmark.", "Wrap page content in <main>, <nav>, <header> or <footer>."),
    "landmark-one-main": ("The page has no main landmark.", "Wrap the primary content in <main>."),
    "page-has-heading-one": ("The page has no level-one heading.", "Add an <h1> that describes the page."),
}
ICON_HINTS = {
    "eye": "Show password", "trash": "Delete", "bin": "Delete", "delete": "Delete", "close": "Close", "x-mark": "Close",
    "search": "Search", "menu": "Open menu", "hamburger": "Open menu", "cart": "Cart", "edit": "Edit", "pencil": "Edit",
    "plus": "Add", "add": "Add", "settings": "Settings", "gear": "Settings", "user": "Account", "heart": "Add to favourites",
    "share": "Share", "download": "Download", "upload": "Upload", "play": "Play", "pause": "Pause", "next": "Next", "prev": "Previous",
}


class AXNode(BaseModel):
    role: str
    name: str = ""
    focusable: bool = False
    disabled: bool = False
    properties: dict[str, str | bool | float | int | None] = Field(default_factory=dict)
    backend_id: int | None = None

    @property
    def interactive(self) -> bool:
        return self.role in INTERACTIVE_ROLES

    @property
    def key(self) -> str:
        return f"{self.role}:{self.name.strip().lower()}"


class ViolationNode(BaseModel):
    target: str
    html: str = ""
    failure_summary: str = ""


class AxeViolation(BaseModel):
    id: str
    impact: str = "minor"
    description: str = ""
    help: str = ""
    help_url: str = ""
    tags: list[str] = Field(default_factory=list)
    nodes: list[ViolationNode] = Field(default_factory=list)


class FixSuggestion(BaseModel):
    rule_id: str
    target: str
    explanation: str
    fix: str
    method: str = "template"


class LLMFix(BaseModel):
    rule_id: str
    target: str
    explanation: str
    fix: str


class LLMFixes(BaseModel):
    fixes: list[LLMFix]


class AccessibilityReport(BaseModel):
    nodes: list[AXNode] = Field(default_factory=list)
    violations: list[AxeViolation] = Field(default_factory=list)
    fixes: list[FixSuggestion] = Field(default_factory=list)
    method: str = "template"
    error: str = ""

    @property
    def interactive(self) -> list[AXNode]:
        return [node for node in self.nodes if node.interactive]

    def counts(self) -> dict[str, int]:
        result = {level: 0 for level in IMPACT_ORDER}
        for violation in self.violations:
            result[violation.impact] = result.get(violation.impact, 0) + 1
        return result


def _value(entry: dict | None):
    if not entry:
        return None
    return entry.get("value")


def accessibility_tree(page: Page) -> list[AXNode]:
    cdp = page.context.new_cdp_session(page)
    try:
        cdp.send("Accessibility.enable")
        raw = cdp.send("Accessibility.getFullAXTree")
    finally:
        cdp.detach()
    nodes: list[AXNode] = []
    for item in raw.get("nodes", []):
        if item.get("ignored"):
            continue
        role = str(_value(item.get("role")) or "")
        name = str(_value(item.get("name")) or "").strip()
        if role in SKIPPED_ROLES or (role in {"generic", "StaticText"} and not name):
            continue
        properties = {prop["name"]: _value(prop.get("value")) for prop in item.get("properties", [])}
        nodes.append(AXNode(
            role=role,
            name=name,
            focusable=bool(properties.get("focusable")),
            disabled=bool(properties.get("disabled")),
            properties={key: value for key, value in properties.items() if isinstance(value, (str, bool, int, float)) or value is None},
            backend_id=item.get("backendDOMNodeId"),
        ))
    return nodes


def run_axe(page: Page) -> list[AxeViolation]:
    if not page.evaluate("() => typeof window.axe !== 'undefined'"):
        page.add_script_tag(path=str(AXE_JS))
    result = page.evaluate("async () => await axe.run(document, {resultTypes: ['violations']})")
    violations = []
    for item in result.get("violations", []):
        violations.append(AxeViolation(
            id=item["id"],
            impact=item.get("impact") or "minor",
            description=item.get("description", ""),
            help=item.get("help", ""),
            help_url=item.get("helpUrl", ""),
            tags=item.get("tags", []),
            nodes=[
                ViolationNode(
                    target=" ".join(str(part) for part in node.get("target", [])),
                    html=node.get("html", "")[:300],
                    failure_summary=node.get("failureSummary", ""),
                )
                for node in item.get("nodes", [])
            ],
        ))
    return sorted(violations, key=lambda v: IMPACT_ORDER.get(v.impact, 9))


def name_hint(html: str) -> str:
    lowered = html.lower()
    for word, hint in ICON_HINTS.items():
        if re.search(rf"[\s\"'_-]{re.escape(word)}[\s\"'_-]", lowered) or f"icon-{word}" in lowered:
            return hint
    return "Describe the action"


def template_fixes(violations: list[AxeViolation]) -> list[FixSuggestion]:
    fixes = []
    for violation in violations:
        explanation, fix = TEMPLATES.get(violation.id, (violation.help or violation.description, f"See {violation.help_url}"))
        for node in violation.nodes:
            fixes.append(FixSuggestion(
                rule_id=violation.id,
                target=node.target,
                explanation=explanation,
                fix=fix.replace("{hint}", name_hint(node.html)),
            ))
    return fixes


class AccessibilityAnalyzer:
    def __init__(self, llm: LLM):
        self.llm = llm

    def analyze(self, page: Page, screenshot: bytes | None = None) -> AccessibilityReport:
        report = AccessibilityReport(nodes=accessibility_tree(page), violations=run_axe(page))
        if not report.violations:
            return report
        fixes = self._llm_fixes(report.violations, screenshot) if self.llm.enabled else None
        if fixes:
            report.fixes, report.method = fixes, "llm"
        else:
            report.fixes = template_fixes(report.violations)
        return report

    def _llm_fixes(self, violations: list[AxeViolation], screenshot: bytes | None) -> list[FixSuggestion] | None:
        payload = [
            {"rule_id": v.id, "impact": v.impact, "help": v.help, "nodes": [node.model_dump() for node in v.nodes[:5]]}
            for v in violations
        ]
        content: list[dict] = []
        if screenshot is not None:
            content.append(image_block(screenshot))
        content.append({"type": "text", "text": "Violations:\n" + json.dumps(payload, ensure_ascii=False)})
        result = self.llm.parse(LLMFixes, system=FIX_SYSTEM, content=content, effort="medium")
        if result is None or not result.fixes:
            return None
        return [FixSuggestion(**fix.model_dump(), method="llm") for fix in result.fixes]
