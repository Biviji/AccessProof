import json

import httpx

from accessproof.config import Settings
from accessproof.github_integration import Finding, GitHubClient, IssueWriter, publish_issue
from accessproof.llm import LLM

FINDING = Finding(
    scenario="login",
    url="http://127.0.0.1:8000/demo/v2/login",
    element='"Sign in" button',
    element_html='<div class="btn" id="submit">Sign in</div>',
    summary='The "Sign in" button cannot be reached with the keyboard.',
    title_hint='[A11y] "Sign in" button is not reachable with the keyboard',
    steps_to_reproduce=["Open the page", "Press Tab 3 times"],
    expected='Focus moves to "Sign in" and it is highlighted.',
    actual='Focus jumps from the password toggle to "Forgot password?".',
    suggested_fix='<button type="submit" class="btn">Sign in</button>',
    details=['New axe-core violation "button-name" (critical)'],
)


def _writer():
    return IssueWriter(LLM(Settings(use_llm=False)))


def test_template_draft_has_all_sections():
    draft = _writer().draft(FINDING, {"failure": "http://x/failure.png", "gif": "http://x/focus.gif", "video": "http://x/k.webm"})
    assert draft.title == '[A11y] "Sign in" button is not reachable with the keyboard'
    assert draft.labels == ["bug", "accessibility", "priority-high"]
    for heading in ("## Steps to reproduce", "## Expected behaviour", "## Actual behaviour", "## Evidence", "## Suggested fix"):
        assert heading in draft.body
    assert "2. Press Tab 3 times" in draft.body
    assert "![Tab focus walking through the page](http://x/focus.gif)" in draft.body


def test_dry_run_without_client(tmp_path):
    result = publish_issue(FINDING, _writer(), {}, "run1", None, {"gif": "http://local/focus.gif"})
    assert result.dry_run and not result.created
    assert "http://local/focus.gif" in result.draft.body


def test_publish_uploads_evidence_and_creates_issue(tmp_path):
    gif = tmp_path / "keyboard-focus.gif"
    gif.write_bytes(b"GIF89a")
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        path = request.url.path
        if request.method == "GET" and path.endswith("/git/ref/heads/accessproof-evidence"):
            return httpx.Response(404, json={"message": "Not Found"})
        if request.method == "GET" and path == "/repos/acme/web":
            return httpx.Response(200, json={"default_branch": "main"})
        if request.method == "GET" and path.endswith("/git/ref/heads/main"):
            return httpx.Response(200, json={"object": {"sha": "abc"}})
        if request.method == "POST" and path.endswith("/git/refs"):
            return httpx.Response(201, json={})
        if request.method == "GET" and "/contents/" in path:
            return httpx.Response(404, json={"message": "Not Found"})
        if request.method == "PUT":
            return httpx.Response(201, json={"content": {}})
        if request.method == "GET" and "/labels/" in path:
            return httpx.Response(200 if path.endswith("/bug") else 404, json={})
        if request.method == "POST" and path.endswith("/labels"):
            return httpx.Response(201, json={})
        if request.method == "POST" and path.endswith("/issues"):
            body = json.loads(request.content)
            assert body["labels"] == ["bug", "accessibility", "priority-high"]
            assert "https://github.com/acme/web/blob/accessproof-evidence/accessproof/run1/keyboard-focus.gif?raw=true" in body["body"]
            return httpx.Response(201, json={"html_url": "https://github.com/acme/web/issues/7", "number": 7})
        return httpx.Response(500, json={"message": f"unexpected {request.method} {path}"})

    client = GitHubClient("token", "acme/web", transport=httpx.MockTransport(handler))
    result = publish_issue(FINDING, _writer(), {"gif": gif}, "run1", client, {})
    assert result.created, result.error
    assert result.url == "https://github.com/acme/web/issues/7" and result.number == 7
    assert ("PUT", "/repos/acme/web/contents/accessproof/run1/keyboard-focus.gif") in calls
    assert sum(1 for method, path in calls if method == "POST" and path.endswith("/labels")) == 2


def test_publish_reports_github_errors(tmp_path):
    client = GitHubClient("bad", "acme/web", transport=httpx.MockTransport(lambda r: httpx.Response(401, json={"message": "Bad credentials"})))
    result = publish_issue(FINDING, _writer(), {}, "run1", client, {"gif": "http://local/focus.gif"})
    assert not result.created
    assert "Bad credentials" in result.error
