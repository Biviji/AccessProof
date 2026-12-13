import json

import httpx
from pydantic import BaseModel

from accessproof.config import PROVIDERS, Settings
from accessproof.llm import LLM, extract_json, image_block


class Choice(BaseModel):
    ap_id: str | None
    reason: str


def _settings(**changes):
    base = dict(use_llm=True, llm_provider="openrouter", model="gemini-test", llm_base_url="https://llm.test/v1", llm_api_key="key")
    base.update(changes)
    return Settings(**base)


def _reply(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


CONTENT = [image_block(b"\x89PNG"), {"type": "text", "text": "Target: Sign in button"}]


def test_openai_compatible_structured_reply():
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body)
        assert request.headers["authorization"] == "Bearer key"
        return _reply('{"ap_id": "7", "reason": "text matches"}')

    llm = LLM(_settings(), transport=httpx.MockTransport(handler))
    assert llm.enabled
    result = llm.parse(Choice, system="Find it", content=CONTENT)
    assert result == Choice(ap_id="7", reason="text matches")
    body = seen[0]
    assert body["model"] == "gemini-test"
    assert body["response_format"]["type"] == "json_schema"
    assert body["messages"][1]["content"][0]["image_url"]["url"].startswith("data:image/png;base64,")


def test_falls_back_to_json_object_and_text_only():
    formats, images = [], []

    def handler(request):
        body = json.loads(request.content)
        formats.append(body.get("response_format", {}).get("type"))
        images.append(isinstance(body["messages"][1]["content"], list))
        if body.get("response_format", {}).get("type") == "json_schema":
            return httpx.Response(400, json={"error": {"message": "response_format json_schema is not supported"}})
        if isinstance(body["messages"][1]["content"], list):
            return httpx.Response(400, json={"error": {"message": "this model does not support image input"}})
        return _reply('```json\n{"ap_id": null, "reason": "none"}\n```')

    llm = LLM(_settings(), transport=httpx.MockTransport(handler))
    assert llm.parse(Choice, system="Find it", content=CONTENT) == Choice(ap_id=None, reason="none")
    assert formats == ["json_schema", "json_object", "json_object"]
    assert images == [True, True, False]


def test_retries_overloaded_provider():
    replies = iter([httpx.Response(503, json={"error": {"message": "high demand"}}), _reply('{"ap_id": "1", "reason": "ok"}')])
    llm = LLM(_settings(), transport=httpx.MockTransport(lambda r: next(replies)))
    llm.retry_delay = 0
    assert llm.parse(Choice, system="x", content="y") == Choice(ap_id="1", reason="ok")


def test_gemini_preset_sends_plain_requests():
    bodies = []
    llm = LLM(_settings(llm_provider="gemini"), transport=httpx.MockTransport(lambda r: bodies.append(json.loads(r.content)) or _reply('{"ap_id": "1", "reason": "ok"}')))
    llm.parse(Choice, system="x", content="y")
    assert "response_format" not in bodies[0]


def test_repairs_invalid_json_once():
    replies = iter(['{"reason": "missing id"', '{"ap_id": "3", "reason": "fixed"}'])
    llm = LLM(_settings(), transport=httpx.MockTransport(lambda r: _reply(next(replies))))
    assert llm.parse(Choice, system="x", content="y") == Choice(ap_id="3", reason="fixed")


def test_unknown_model_lists_available_models():
    def handler(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "gemini-a"}, {"id": "gemini-b"}]})
        return httpx.Response(404, json={"error": {"message": "model not found"}})

    llm = LLM(_settings(), transport=httpx.MockTransport(handler))
    assert llm.parse(Choice, system="x", content="y") is None
    assert "gemini-a, gemini-b" in llm.errors[0]


def test_enabled_needs_key_and_ollama_server():
    assert not LLM(_settings(llm_provider="gemini", llm_api_key=None)).enabled
    assert "GEMINI_API_KEY" in LLM(_settings(llm_provider="gemini", llm_api_key=None)).status()
    down = LLM(_settings(llm_provider="ollama", llm_api_key=None), transport=httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("down"))))
    assert not down.enabled and "not running" in down.status()
    up = LLM(_settings(llm_provider="ollama", llm_api_key=None), transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"data": []})))
    assert up.enabled


def test_from_env_uses_provider_presets(monkeypatch):
    monkeypatch.setenv("ACCESSPROOF_LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    monkeypatch.delenv("ACCESSPROOF_LLM_MODEL", raising=False)
    monkeypatch.delenv("ACCESSPROOF_MODEL", raising=False)
    monkeypatch.delenv("ACCESSPROOF_LLM_API_KEY", raising=False)
    monkeypatch.delenv("ACCESSPROOF_LLM_BASE_URL", raising=False)
    settings = Settings.from_env()
    assert settings.model == PROVIDERS["gemini"].model
    assert settings.llm_base_url == PROVIDERS["gemini"].base_url
    assert settings.llm_api_key == "abc"
    monkeypatch.setenv("ACCESSPROOF_LLM_PROVIDER", "groq")
    assert Settings.from_env().llm_vision is False


def test_extract_json():
    assert extract_json('Sure! {"a": 1} hope that helps') == '{"a": 1}'
