import time

import httpx


def _wait(base_url, run_id, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        data = httpx.get(f"{base_url}/api/runs/{run_id}").json()
        if data["result"] or data["status"] == "error":
            return data
        time.sleep(0.3)
    raise AssertionError("run did not finish")


def test_ui_and_config(base_url):
    landing = httpx.get(base_url + "/")
    assert landing.status_code == 200 and 'href="/app"' in landing.text
    page = httpx.get(base_url + "/app")
    assert page.status_code == 200 and "Run Test" in page.text
    assert httpx.get(base_url + "/ui/app.js").status_code == 200
    config = httpx.get(base_url + "/api/config").json()
    assert config["llm_enabled"] is False
    assert config["github_configured"] is False
    assert [d["id"] for d in config["demo"]] == ["v1", "v2"]
    assert httpx.get(base_url + "/api/scenarios").json()[0]["name"] == "login"


def test_full_demo_through_the_api(base_url):
    httpx.delete(f"{base_url}/api/baselines/login")
    first = httpx.post(f"{base_url}/api/runs", json={"scenario": "login", "url": f"{base_url}/demo/v1/login"})
    assert first.status_code == 202
    v1 = _wait(base_url, first.json()["id"])
    assert v1["result"]["verdict"] == "PASS"
    assert any("Module 2" in line for line in v1["log"])
    assert httpx.get(f"{base_url}/api/baselines").json()[0]["scenario"] == "login"

    second = httpx.post(f"{base_url}/api/runs", json={"scenario": "login", "url": f"{base_url}/demo/v2/login"}).json()
    v2 = _wait(base_url, second["id"])["result"]
    assert v2["verdict"] == "FAIL"
    gif = httpx.get(f"{base_url}/artifacts/{v2['id']}/{v2['evidence']['gif']}")
    assert gif.status_code == 200 and gif.content[:6] == b"GIF89a"

    preview = httpx.post(f"{base_url}/api/runs/{v2['id']}/issue", json={"dry_run": True}).json()
    assert preview["dry_run"] and preview["draft"]["title"].startswith("[A11y]")
    refused = httpx.post(f"{base_url}/api/runs/{v2['id']}/issue", json={"dry_run": False})
    assert refused.status_code == 400

    runs = httpx.get(f"{base_url}/api/runs").json()
    assert [r["verdict"] for r in runs[:2]] == ["FAIL", "PASS"]


def test_bad_requests(base_url):
    assert httpx.post(f"{base_url}/api/runs", json={"scenario": "nope"}).status_code == 400
    assert httpx.get(f"{base_url}/api/runs/missing").status_code == 404
