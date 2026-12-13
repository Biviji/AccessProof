from __future__ import annotations

import json
import re

from pydantic import BaseModel, Field

from accessproof.dom import DomElement
from accessproof.llm import LLM, image_block

FIELD_WORDS = {"field", "input", "textbox", "box", "поле", "ввода"}
BUTTON_WORDS = {"button", "btn", "кнопка", "кнопку", "кнопки"}
LINK_WORDS = {"link", "ссылка", "ссылку"}
CHECK_WORDS = {"checkbox", "check", "toggle", "флажок", "чекбокс"}
STOP_WORDS = FIELD_WORDS | BUTTON_WORDS | LINK_WORDS | CHECK_WORDS | {"the", "a", "an", "on", "to", "of", "for", "in", "и"}
MIN_SCORE = 5.0

LOCATOR_SYSTEM = """You find elements on a web page for an accessibility testing agent.
You get a screenshot of the page, a JSON list of candidate elements (each with an ap_id, its tag, role, text, labels and its position in CSS pixels), the action to perform and a description of the target.
Pick the single element a real user would act on for that description, judging by meaning and by what is visible on screen, not by exact wording.
Prefer the element that receives the action itself: the input for a field, not its label.
If no candidate clearly matches, return ap_id null. Never guess."""


class LocateResult(BaseModel):
    element: DomElement | None = None
    method: str = "heuristic"
    confidence: float = 0.0
    reason: str = ""


class LLMChoice(BaseModel):
    ap_id: str | None = Field(description="ap_id of the matching element, or null when nothing clearly matches")
    confidence: float = Field(description="0 to 1")
    reason: str


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-zа-яё0-9]+", text.lower())


def _kind(tokens: list[str], action: str) -> str:
    words = set(tokens)
    if words & CHECK_WORDS or action == "check":
        return "check"
    if words & FIELD_WORDS or action == "fill":
        return "field"
    if words & LINK_WORDS:
        return "link"
    if words & BUTTON_WORDS or action == "click":
        return "button"
    return "any"


def score(element: DomElement, target: str, action: str) -> float:
    tokens = _tokens(target)
    content = [token for token in tokens if token not in STOP_WORDS] or tokens
    if not content:
        return 0.0
    names = [element.aria_label, element.label, element.text, element.placeholder]
    hay = set(_tokens(" ".join(names + [element.name, element.id, element.type])))
    matched = sum(1 for token in content if token in hay)
    if not matched:
        return 0.0
    value = matched / len(content) * 10
    phrase = " ".join(content)
    if any(" ".join(_tokens(name)) == phrase for name in names if name):
        value += 5
    kind = _kind(tokens, action)
    if kind == "field":
        value += 3 if element.is_text_input else -4
    elif kind == "check":
        value += 3 if element.is_toggle else -3
    elif kind == "link":
        value += 3 if element.tag == "a" or element.role == "link" else -1
    elif kind == "button":
        value += 3 if element.is_clickable and not element.is_text_input else -4
    if element.tag == "label":
        value -= 3
    if not element.visible:
        value -= 10
    return value


def heuristic_locate(elements: list[DomElement], target: str, action: str) -> LocateResult:
    ranked = sorted(((score(el, target, action), el) for el in elements), key=lambda pair: (-pair[0], pair[1].dom_index))
    if not ranked or ranked[0][0] < MIN_SCORE:
        return LocateResult(method="heuristic", reason=f'No element matches "{target}"')
    best, element = ranked[0]
    return LocateResult(
        element=element,
        method="heuristic",
        confidence=min(1.0, best / 18),
        reason=f"Best text and role match (score {best:.1f})",
    )


def signature(element: DomElement) -> tuple:
    return (element.tag, element.role, element.type, element.text, element.aria_label, element.label, element.placeholder, element.name, element.id)


class Locator:
    def __init__(self, llm: LLM):
        self.llm = llm
        self._cache: dict[tuple, tuple] = {}

    def locate(self, elements: list[DomElement], screenshot: bytes | None, target: str, action: str) -> LocateResult:
        visible = [el for el in elements if el.visible]
        if self.llm.enabled and screenshot is not None:
            key = (target, action, tuple(sorted(signature(el) for el in visible)))
            if key in self._cache:
                wanted = self._cache[key]
                match = next((el for el in visible if signature(el) == wanted), None)
                if match is not None:
                    return LocateResult(element=match, method="llm (cached)", confidence=1.0, reason="Same page and target as an earlier step")
            result = self._llm_locate(visible, screenshot, target, action)
            if result is not None:
                if result.element is not None:
                    self._cache[key] = signature(result.element)
                return result
        return heuristic_locate(visible, target, action)

    def _llm_locate(self, elements: list[DomElement], screenshot: bytes, target: str, action: str) -> LocateResult | None:
        payload = json.dumps([el.for_prompt() for el in elements], ensure_ascii=False)
        choice = self.llm.parse(
            LLMChoice,
            system=LOCATOR_SYSTEM,
            effort="low",
            max_tokens=4000,
            content=[
                image_block(screenshot),
                {"type": "text", "text": f"Action: {action}\nTarget: {target}\nCandidates:\n{payload}"},
            ],
        )
        if choice is None:
            return None
        if choice.ap_id is None:
            return LocateResult(method="llm", confidence=choice.confidence, reason=choice.reason)
        match = next((el for el in elements if el.ap_id == choice.ap_id), None)
        if match is None:
            return None
        return LocateResult(element=match, method="llm", confidence=choice.confidence, reason=choice.reason)
