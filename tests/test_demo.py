import httpx


def test_both_versions_are_served(base_url):
    v1 = httpx.get(f"{base_url}/demo/v1/login").text
    v2 = httpx.get(f"{base_url}/demo/v2/login").text
    assert '<button type="submit" class="btn" id="submit">Sign in</button>' in v1
    assert '<div class="btn" id="submit">Sign in</div>' in v2


def test_login_api(base_url):
    ok = httpx.post(f"{base_url}/demo/api/login", json={"email": "a@b.c", "password": "x"})
    assert ok.json() == {"ok": True, "email": "a@b.c"}
    assert httpx.post(f"{base_url}/demo/api/login", json={"email": "", "password": ""}).status_code == 400


def test_unknown_version(base_url):
    assert httpx.get(f"{base_url}/demo/v9/login").status_code == 404
