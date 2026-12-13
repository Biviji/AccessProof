from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import TypeVar

import anthropic
from pydantic import BaseModel

from accessproof.config import Settings

T = TypeVar("T", bound=BaseModel)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


def has_credentials() -> bool:
    if any(os.getenv(name) for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE")):
        return True
    return (Path.home() / ".config" / "anthropic").exists()


def image_block(png: bytes) -> dict:
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png", "data": base64.standard_b64encode(png).decode("ascii")},
    }


class LLM:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._client: anthropic.Anthropic | None = None
        self.errors: list[str] = []
        self.calls = 0

    @property
    def enabled(self) -> bool:
        return self.settings.use_llm and has_credentials()

    @property
    def client(self) -> anthropic.Anthropic:
        if self._client is None:
            self._client = anthropic.Anthropic()
        return self._client

    def parse(
        self,
        schema: type[T],
        *,
        system: str,
        content: list[dict] | str,
        effort: str = "medium",
        max_tokens: int = 16000,
    ) -> T | None:
        if not self.enabled:
            return None
        self.calls += 1
        try:
            response = self.client.beta.messages.parse(
                model=self.settings.model,
                max_tokens=max_tokens,
                betas=[FALLBACK_BETA],
                fallbacks="default",
                system=system,
                output_config={"effort": effort},
                output_format=schema,
                messages=[{"role": "user", "content": content}],
            )
        except anthropic.AuthenticationError:
            self._fail("Claude authentication failed: check ANTHROPIC_API_KEY or run `ant auth login`")
            return None
        except anthropic.RateLimitError:
            self._fail("Claude rate limit reached")
            return None
        except anthropic.APIStatusError as exc:
            self._fail(f"Claude API error {exc.status_code}: {exc.message}")
            return None
        except anthropic.APIConnectionError:
            self._fail("Could not reach the Claude API")
            return None
        except ValueError as exc:
            self._fail(f"Claude returned output that does not match the schema: {exc}")
            return None
        if response.stop_reason == "refusal":
            self._fail("Claude declined the request")
            return None
        if response.stop_reason == "max_tokens":
            self._fail("Claude response was cut off at max_tokens")
            return None
        return response.parsed_output

    def _fail(self, message: str) -> None:
        if message not in self.errors:
            self.errors.append(message)
