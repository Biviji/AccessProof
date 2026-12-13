from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _flag(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else default


@dataclass(frozen=True)
class Settings:
    model: str = "claude-opus-5-5"
    use_llm: bool = True
    headless: bool = True
    data_dir: Path = Path("data")
    base_url: str = "http://127.0.0.1:8000"
    github_token: str | None = None
    github_repo: str | None = None
    max_attempts: int = 3
    action_timeout_ms: int = 5000
    viewport: tuple[int, int] = (1280, 800)
    scenarios_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent / "scenarios")

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            model=_env("ACCESSPROOF_MODEL", "claude-opus-5-5"),
            use_llm=_flag("ACCESSPROOF_USE_LLM", True),
            headless=_flag("ACCESSPROOF_HEADLESS", True),
            data_dir=Path(_env("ACCESSPROOF_DATA_DIR", "data")),
            base_url=_env("ACCESSPROOF_BASE_URL", "http://127.0.0.1:8000").rstrip("/"),
            github_token=_env("GITHUB_TOKEN"),
            github_repo=_env("GITHUB_REPO"),
        )

    def with_overrides(self, **changes) -> Settings:
        return replace(self, **changes)

    @property
    def runs_dir(self) -> Path:
        return self.data_dir / "runs"

    @property
    def baselines_dir(self) -> Path:
        return self.data_dir / "baselines"

    @property
    def github_configured(self) -> bool:
        return bool(self.github_token and self.github_repo)
