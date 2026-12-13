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
class Provider:
    name: str
    label: str
    base_url: str = ""
    model: str = ""
    key_env: str = ""
    vision: bool = True
    needs_key: bool = True
    format_mode: str = "json_schema"


PROVIDERS = {
    "anthropic": Provider("anthropic", "Claude", model="claude-opus-5-5", key_env="ANTHROPIC_API_KEY"),
    "ollama": Provider("ollama", "Ollama (local)", "http://127.0.0.1:11434/v1", "qwen2.5vl:7b", needs_key=False),
    "gemini": Provider("gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-3.1-flash-lite", "GEMINI_API_KEY", format_mode="none"),
    "groq": Provider("groq", "Groq", "https://api.groq.com/openai/v1", "openai/gpt-oss-120b", "GROQ_API_KEY", vision=False),
    "openrouter": Provider("openrouter", "OpenRouter", "https://openrouter.ai/api/v1", "", "OPENROUTER_API_KEY"),
    "openai-compatible": Provider("openai-compatible", "OpenAI-compatible", "", "", "ACCESSPROOF_LLM_API_KEY", needs_key=False),
}


@dataclass(frozen=True)
class Settings:
    model: str = "claude-opus-5-5"
    llm_provider: str = "anthropic"
    llm_base_url: str = ""
    llm_api_key: str | None = None
    llm_vision: bool = True
    use_llm: bool = True
    headless: bool = True
    data_dir: Path = Path("data")
    base_url: str = "http://127.0.0.1:8000"
    github_token: str | None = None
    github_repo: str | None = None
    public_mode: bool = False
    max_attempts: int = 3
    action_timeout_ms: int = 5000
    navigation_timeout_ms: int = 30000
    viewport: tuple[int, int] = (1280, 800)
    scenarios_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent / "scenarios")

    @classmethod
    def from_env(cls) -> Settings:
        name = (_env("ACCESSPROOF_LLM_PROVIDER", "anthropic") or "anthropic").lower()
        if name not in PROVIDERS:
            raise ValueError(f"ACCESSPROOF_LLM_PROVIDER must be one of: {', '.join(PROVIDERS)}")
        provider = PROVIDERS[name]
        return cls(
            model=_env("ACCESSPROOF_LLM_MODEL") or _env("ACCESSPROOF_MODEL") or provider.model,
            llm_provider=name,
            llm_base_url=(_env("ACCESSPROOF_LLM_BASE_URL") or provider.base_url).rstrip("/"),
            llm_api_key=_env("ACCESSPROOF_LLM_API_KEY") or (_env(provider.key_env) if provider.key_env else None),
            llm_vision=_flag("ACCESSPROOF_LLM_VISION", provider.vision),
            use_llm=_flag("ACCESSPROOF_USE_LLM", True),
            headless=_flag("ACCESSPROOF_HEADLESS", True),
            data_dir=Path(_env("ACCESSPROOF_DATA_DIR", "data")),
            base_url=_env("ACCESSPROOF_BASE_URL", "http://127.0.0.1:8000").rstrip("/"),
            github_token=_env("GITHUB_TOKEN"),
            github_repo=_env("GITHUB_REPO"),
            public_mode=_flag("ACCESSPROOF_PUBLIC_MODE", False),
        )

    def with_overrides(self, **changes) -> Settings:
        return replace(self, **changes)

    @property
    def provider(self) -> Provider:
        return PROVIDERS[self.llm_provider]

    @property
    def llm_label(self) -> str:
        return f"{self.provider.label} · {self.model}" if self.model else self.provider.label

    @property
    def runs_dir(self) -> Path:
        return self.data_dir / "runs"

    @property
    def baselines_dir(self) -> Path:
        return self.data_dir / "baselines"

    @property
    def github_configured(self) -> bool:
        return bool(self.github_token and self.github_repo)
