from __future__ import annotations

import base64
import json
import os
import re
import time
from pathlib import Path
from typing import TypeVar

import anthropic
import httpx
from pydantic import BaseModel, ValidationError

from accessproof.config import Settings

T = TypeVar("T", bound=BaseModel)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


def has_anthropic_credentials() -> bool:
    if any(os.getenv(name) for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE")):
        return True
    return (Path.home() / ".config" / "anthropic").exists()


def image_block(png: bytes) -> dict:
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png", "data": base64.standard_b64encode(png).decode("ascii")},
    }


def to_openai_content(content: list[dict] | str, vision: bool) -> list[dict] | str:
    if isinstance(content, str):
        return content
    parts: list[dict] = []
    for block in content:
        if block.get("type") == "image":
            if vision:
                source = block["source"]
                parts.append({"type": "image_url", "image_url": {"url": f"data:{source['media_type']};base64,{source['data']}"}})
        elif block.get("type") == "text":
            parts.append({"type": "text", "text": block["text"]})
    if all(part["type"] == "text" for part in parts):
        return "\n\n".join(part["text"] for part in parts)
    return parts


def extract_json(text: str) -> str:
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    start = min((i for i in (text.find("{"), text.find("[")) if i >= 0), default=-1)
    if start < 0:
        return text.strip()
    end = max(text.rfind("}"), text.rfind("]"))
    return text[start:end + 1] if end > start else text[start:]


class LLM:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        self.settings = settings
        self._client: anthropic.Anthropic | None = None
        self._http: httpx.Client | None = None
        self._transport = transport
        self._format_mode = settings.provider.format_mode
        self._vision = settings.llm_vision
        self._reachable: bool | None = None
        self.errors: list[str] = []
        self.calls = 0
        self.retry_delay = 3.0

    @property
    def is_anthropic(self) -> bool:
        return self.settings.llm_provider == "anthropic"

    @property
    def enabled(self) -> bool:
        if not self.settings.use_llm:
            return False
        if self.is_anthropic:
            return has_anthropic_credentials()
        provider = self.settings.provider
        if not self.settings.llm_base_url or not self.settings.model:
            return False
        if provider.needs_key and not self.settings.llm_api_key:
            return False
        if self.settings.llm_provider == "ollama":
            return self._ollama_running()
        return True

    @property
    def label(self) -> str:
        return self.settings.llm_label

    def status(self) -> str:
        if not self.settings.use_llm:
            return "LLM turned off (ACCESSPROOF_USE_LLM=false)"
        provider = self.settings.provider
        if self.is_anthropic and not has_anthropic_credentials():
            return "No Claude credentials: set ANTHROPIC_API_KEY or run `ant auth login`"
        if not self.is_anthropic and not self.settings.llm_base_url:
            return "Set ACCESSPROOF_LLM_BASE_URL"
        if not self.settings.model:
            return "Set ACCESSPROOF_LLM_MODEL"
        if provider.needs_key and not self.settings.llm_api_key:
            return f"Set {provider.key_env} (or ACCESSPROOF_LLM_API_KEY)"
        if self.settings.llm_provider == "ollama" and not self._ollama_running():
            return f"Ollama is not running at {self.settings.llm_base_url}"
        return "ready"

    @property
    def client(self) -> anthropic.Anthropic:
        if self._client is None:
            self._client = anthropic.Anthropic()
        return self._client

    @property
    def http(self) -> httpx.Client:
        if self._http is None:
            headers = {"Content-Type": "application/json"}
            if self.settings.llm_api_key:
                headers["Authorization"] = f"Bearer {self.settings.llm_api_key}"
            self._http = httpx.Client(base_url=self.settings.llm_base_url, headers=headers, timeout=90, transport=self._transport)
        return self._http

    def _ollama_running(self) -> bool:
        if self._reachable is None:
            try:
                self._reachable = self.http.get("/models", timeout=2).status_code < 500
            except httpx.HTTPError:
                self._reachable = False
        return self._reachable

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
        if self.is_anthropic:
            return self._parse_anthropic(schema, system, content, effort, max_tokens)
        return self._parse_openai(schema, system, content, max_tokens)

    def _parse_anthropic(self, schema: type[T], system: str, content, effort: str, max_tokens: int) -> T | None:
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

    def _parse_openai(self, schema: type[T], system: str, content, max_tokens: int) -> T | None:
        json_schema = schema.model_json_schema()
        instructions = (
            f"{system}\n\nReply with a single JSON object and nothing else. "
            f"It must match this JSON Schema:\n{json.dumps(json_schema, ensure_ascii=False)}"
        )
        messages = [
            {"role": "system", "content": instructions},
            {"role": "user", "content": to_openai_content(content, self._vision)},
        ]
        for attempt in range(2):
            text = self._chat(schema.__name__, json_schema, messages, max_tokens, content)
            if text is None:
                return None
            try:
                return schema.model_validate_json(extract_json(text))
            except (ValidationError, ValueError) as exc:
                if attempt == 1:
                    self._fail(f"{self.label} returned JSON that does not match the schema: {str(exc).splitlines()[0]}")
                    return None
                messages = messages + [
                    {"role": "assistant", "content": text},
                    {"role": "user", "content": f"That reply was not valid: {str(exc)[:500]}\nReply again with only the corrected JSON object."},
                ]
        return None

    def _chat(self, name: str, json_schema: dict, messages: list[dict], max_tokens: int, original) -> str | None:
        retries = 0
        while True:
            body: dict = {"model": self.settings.model, "messages": messages, "max_tokens": max_tokens}
            if self._format_mode == "json_schema":
                body["response_format"] = {"type": "json_schema", "json_schema": {"name": name, "schema": json_schema, "strict": False}}
            elif self._format_mode == "json_object":
                body["response_format"] = {"type": "json_object"}
            try:
                response = self.http.post("/chat/completions", json=body)
            except httpx.HTTPError as exc:
                if retries < 2:
                    retries += 1
                    time.sleep(self.retry_delay * retries)
                    continue
                self._fail(f"Could not reach {self.label} at {self.settings.llm_base_url}: {type(exc).__name__}")
                return None
            if response.status_code in {429, 500, 502, 503, 504} and retries < 2:
                retries += 1
                time.sleep(self.retry_delay * retries)
                continue
            if response.status_code == 200:
                try:
                    data = response.json()
                    return data["choices"][0]["message"].get("content") or ""
                except (ValueError, KeyError, IndexError):
                    self._fail(f"{self.label} sent an unexpected response")
                    return None
            detail = self._error_text(response)
            lowered = detail.lower()
            if response.status_code in {400, 422} and self._format_mode != "none" and ("response_format" in lowered or "json" in lowered or "schema" in lowered):
                self._format_mode = "json_object" if self._format_mode == "json_schema" else "none"
                continue
            if response.status_code in {400, 422} and self._vision and any(word in lowered for word in ("image", "vision", "multimodal", "image_url")):
                self._vision = False
                messages = [messages[0], {"role": "user", "content": to_openai_content(original, False)}] + messages[2:]
                continue
            if response.status_code in {401, 403}:
                self._fail(f"{self.label} rejected the API key ({response.status_code}): {detail}")
            elif response.status_code == 404 or "model" in lowered and "not found" in lowered:
                self._fail(f"{self.label} has no model {self.settings.model!r}. {self._model_hint()}")
            elif response.status_code == 429:
                self._fail(f"{self.label} rate limit reached: {detail}")
            else:
                self._fail(f"{self.label} error {response.status_code}: {detail}")
            return None

    def _error_text(self, response: httpx.Response) -> str:
        try:
            data = response.json()
        except ValueError:
            return response.text[:300]
        if isinstance(data, list) and data:
            data = data[0]
        error = data.get("error", data) if isinstance(data, dict) else data
        if isinstance(error, dict):
            return str(error.get("message") or error)[:300]
        return str(error)[:300]

    def _model_hint(self) -> str:
        try:
            data = self.http.get("/models", timeout=10).json()
            names = [item.get("id", "") for item in data.get("data", [])][:12]
        except (httpx.HTTPError, ValueError, AttributeError):
            names = []
        if self.settings.llm_provider == "ollama":
            return f"Run `ollama pull {self.settings.model}`" + (f" or pick one of: {', '.join(names)}" if names else "")
        return f"Set ACCESSPROOF_LLM_MODEL to one of: {', '.join(names)}" if names else "Set ACCESSPROOF_LLM_MODEL"

    def _fail(self, message: str) -> None:
        if message not in self.errors:
            self.errors.append(message)
