from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

Action = Literal["fill", "click", "check", "press", "expect_text", "expect_url"]
ELEMENT_ACTIONS = {"fill", "click", "check"}


class Step(BaseModel):
    action: Action
    target: str = ""
    value: str = ""

    @property
    def needs_element(self) -> bool:
        return self.action in ELEMENT_ACTIONS

    def describe(self) -> str:
        if self.action == "fill":
            return f'Type into "{self.target}"'
        if self.action == "click":
            return f'Activate "{self.target}"'
        if self.action == "check":
            return f'Check "{self.target}"'
        if self.action == "press":
            return f"Press {self.value}"
        if self.action == "expect_text":
            return f'See "{self.value}"'
        return f'Reach URL containing "{self.value}"'


class Scenario(BaseModel):
    name: str
    title: str = ""
    description: str = ""
    url: str = ""
    steps: list[Step] = Field(min_length=1)

    @classmethod
    def load(cls, path: Path) -> Scenario:
        return cls.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))

    def resolve_url(self, url: str | None, base_url: str) -> str:
        target = url or self.url
        if not target:
            raise ValueError(f"Scenario {self.name!r} has no URL")
        if target.startswith("/"):
            return base_url.rstrip("/") + target
        return target


def list_scenarios(directory: Path) -> list[Scenario]:
    return [Scenario.load(path) for path in sorted(Path(directory).glob("*.json"))]


def find_scenario(directory: Path, name: str) -> Scenario:
    for scenario in list_scenarios(directory):
        if scenario.name == name:
            return scenario
    raise KeyError(f"No scenario named {name!r}")
