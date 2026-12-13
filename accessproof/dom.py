from __future__ import annotations

from playwright.sync_api import Page
from pydantic import BaseModel

DESCRIBE_JS = """
(el) => {
  const r = el.getBoundingClientRect();
  const cs = getComputedStyle(el);
  const visible = r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none';
  if (!el.dataset.apId) {
    window.__apNext = window.__apNext || 1;
    el.dataset.apId = String(window.__apNext++);
  }
  const isField = el.tagName === 'INPUT' && !['submit', 'button', 'reset', 'image'].includes((el.type || '').toLowerCase());
  const raw = isField || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' ? '' : (el.innerText || el.value || '');
  const labels = el.labels ? Array.from(el.labels).map(l => l.innerText.trim()).filter(Boolean).join(' ') : '';
  const outlineWidth = parseFloat(cs.outlineWidth) || 0;
  const indicator = (cs.outlineStyle !== 'none' && outlineWidth > 0) || (cs.boxShadow && cs.boxShadow !== 'none');
  return {
    ap_id: el.dataset.apId,
    tag: el.tagName.toLowerCase(),
    role: el.getAttribute('role') || '',
    type: (el.getAttribute('type') || '').toLowerCase(),
    text: raw.trim().replace(/\\s+/g, ' ').slice(0, 80),
    aria_label: el.getAttribute('aria-label') || '',
    label: labels,
    placeholder: el.getAttribute('placeholder') || '',
    name: el.getAttribute('name') || '',
    id: el.id || '',
    css_class: (typeof el.className === 'string' ? el.className : '').slice(0, 60),
    tabindex: el.getAttribute('tabindex'),
    focusable: el.tabIndex >= 0 && !el.disabled && visible,
    visible,
    focus_indicator: indicator,
    html: el.outerHTML.replace(/\\sdata-ap-id="\\d+"/g, '').slice(0, 200),
    x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height),
  };
}
"""

SNAPSHOT_JS = """
() => {
  const fn = __DESCRIBE__;
  const selector = 'a[href],button,input,select,textarea,summary,[role],[tabindex],[onclick],[contenteditable="true"]';
  const found = new Set(document.querySelectorAll(selector));
  for (const el of document.body.querySelectorAll('*')) {
    const cs = getComputedStyle(el);
    const parent = el.parentElement;
    if (cs.cursor === 'pointer' && (!parent || getComputedStyle(parent).cursor !== 'pointer')) found.add(el);
  }
  const ordered = Array.from(document.body.querySelectorAll('*')).filter(el => found.has(el));
  return ordered.map((el, index) => Object.assign(fn(el), {dom_index: index}));
}
"""

ACTIVE_JS = """
() => {
  const el = document.activeElement;
  if (!el || el === document.body || el === document.documentElement) return null;
  return (__DESCRIBE__)(el);
}
"""

SNAPSHOT_JS = SNAPSHOT_JS.replace("__DESCRIBE__", DESCRIBE_JS.strip())
ACTIVE_JS = ACTIVE_JS.replace("__DESCRIBE__", DESCRIBE_JS.strip())

INTERACTIVE_TAGS = {"a", "button", "input", "select", "textarea", "summary"}
CLICKABLE_ROLES = {"button", "link", "menuitem", "tab", "checkbox", "radio", "switch", "option"}
TEXT_INPUT_TYPES = {"", "text", "email", "password", "search", "tel", "url", "number"}


class DomElement(BaseModel):
    ap_id: str
    tag: str
    role: str = ""
    type: str = ""
    text: str = ""
    aria_label: str = ""
    label: str = ""
    placeholder: str = ""
    name: str = ""
    id: str = ""
    css_class: str = ""
    tabindex: str | None = None
    focusable: bool = False
    visible: bool = True
    focus_indicator: bool = True
    html: str = ""
    x: int = 0
    y: int = 0
    width: int = 0
    height: int = 0
    dom_index: int = 0

    @property
    def selector(self) -> str:
        return f'[data-ap-id="{self.ap_id}"]'

    @property
    def display_name(self) -> str:
        return self.aria_label or self.label or self.text or self.placeholder or self.name or self.id or f"unnamed {self.semantic_kind}"

    @property
    def is_text_input(self) -> bool:
        return (self.tag == "input" and self.type in TEXT_INPUT_TYPES) or self.tag == "textarea" or self.role == "textbox"

    @property
    def is_toggle(self) -> bool:
        return self.type in {"checkbox", "radio"} or self.role in {"checkbox", "radio", "switch"}

    @property
    def is_clickable(self) -> bool:
        if self.tag in {"button", "a", "summary"} or self.role in CLICKABLE_ROLES:
            return True
        if self.tag == "input" and self.type in {"submit", "button", "reset", "image", "checkbox", "radio"}:
            return True
        return not self.is_text_input

    @property
    def semantic_kind(self) -> str:
        if self.role:
            return self.role
        if self.tag == "button" or (self.tag == "input" and self.type in {"submit", "button", "reset"}):
            return "button"
        if self.tag == "a":
            return "link"
        if self.is_text_input:
            return "textbox"
        if self.tag == "input":
            return self.type or "input"
        return self.tag

    @property
    def bbox(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.width, self.height

    def short(self) -> str:
        return f'"{self.display_name}" ({self.tag}{"[role=" + self.role + "]" if self.role else ""})'

    def for_prompt(self) -> dict:
        data = self.model_dump(exclude={"html", "dom_index", "focus_indicator", "css_class"})
        return {key: value for key, value in data.items() if value not in ("", None)}


def snapshot(page: Page) -> list[DomElement]:
    return [DomElement.model_validate(item) for item in page.evaluate(SNAPSHOT_JS)]


def active_element(page: Page) -> DomElement | None:
    data = page.evaluate(ACTIVE_JS)
    return DomElement.model_validate(data) if data else None
