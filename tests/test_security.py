import pytest
from fastapi.testclient import TestClient

from alaka.api.main import create_app
from alaka.core.config import Config

PROD = dict(env="production", allowed_origins=["https://alaka.hariharan.uk"])


def client(**kw):
    return TestClient(create_app(Config(**kw)), base_url="https://alaka.hariharan.uk", raise_server_exceptions=False)


# ---- headers

def test_security_headers_on_every_response():
    r = client(**PROD).get("/api/health")
    h = r.headers
    assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY" and h["referrer-policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in h["content-security-policy"] and "default-src 'self'" in h["content-security-policy"]
    assert "camera=()" in h["permissions-policy"]
    assert h["cache-control"] == "no-store"                                   # financial data is never cached


def test_hsts_only_in_production_and_never_for_subdomains():
    prod = client(**PROD).get("/api/health").headers["strict-transport-security"]
    assert prod == "max-age=31536000"                                          # no includeSubDomains / preload: other hariharan.uk sites unaffected
    assert "strict-transport-security" not in client(env="local").get("/api/health").headers


def test_csp_allows_plaid_link_but_no_inline_script():
    csp = client(**PROD).get("/api/health").headers["content-security-policy"]
    script = next(d for d in csp.split(";") if d.strip().startswith("script-src"))
    assert "https://cdn.plaid.com" in script and "'unsafe-inline'" not in script and "'unsafe-eval'" not in script


def test_link_page_has_no_inline_script_so_csp_can_stay_strict():
    html = client(**PROD).get("/link").text
    assert "<script src=\"https://cdn.plaid.com" in html and "<script src=\"/static/link.js\"" in html
    assert "<script>" not in html
    assert client(**PROD).get("/static/link.js").status_code == 200


# ---- production surface

def test_docs_and_dev_endpoints_absent_in_production():
    c = client(**PROD)
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert c.get(path).status_code == 404
    dev = c.post("/api/dev/sandbox-link", headers={"origin": "https://alaka.hariharan.uk"})
    assert dev.status_code in (404, 405) and "sandbox" not in dev.text.lower()   # not served at all (405 = only the app shell answers GET there)


def test_docs_available_locally():
    assert client(env="local").get("/docs").status_code == 200


# ---- same-origin check (CSRF)

@pytest.mark.parametrize("origin,expected", [
    ("https://alaka.hariharan.uk", True),            # the app itself
    ("https://evil.example", False),                 # another site's page making the browser POST here
    ("https://alaka.hariharan.uk.evil.example", False),
    (None, False),                                   # production requires an Origin on state-changing requests
])
def test_origin_check_on_post_in_production(origin, expected):
    headers = {"origin": origin} if origin else {}
    r = client(**PROD).post("/api/link/token", json={"kind": "nope"}, headers=headers)
    assert (r.status_code != 403) is expected           # allowed requests reach the handler (400 for the bad kind); blocked get 403


def test_allowed_extra_origin_and_get_requests_unaffected():
    c = client(env="production", allowed_origins=["https://alaka.hariharan.uk", "https://alaka-staging.hariharan.uk"])
    assert c.post("/api/link/token", json={"kind": "x"}, headers={"origin": "https://alaka-staging.hariharan.uk"}).status_code != 403
    assert client(**PROD).get("/api/health").status_code == 200       # reads never need an Origin


def test_local_allows_missing_origin_for_scripts_but_still_rejects_foreign_origin():
    c = TestClient(create_app(Config(env="local")), base_url="http://localhost:8000", raise_server_exceptions=False)
    assert c.post("/api/link/token", json={"kind": "x"}).status_code != 403                       # Streamlit / curl
    assert c.post("/api/link/token", json={"kind": "x"}, headers={"origin": "http://localhost:8000"}).status_code != 403
    assert c.post("/api/link/token", json={"kind": "x"}, headers={"origin": "https://evil.example"}).status_code == 403


# ---- rate limit

def test_rate_limit_returns_429_with_retry_after():
    c = client(env="production", allowed_origins=["https://alaka.hariharan.uk"], rate_limit_per_minute=5)
    codes = [c.get("/api/health").status_code for _ in range(8)]
    assert codes[:5] == [200] * 5 and codes[5:] == [429] * 3
    assert "retry-after" in c.get("/api/health").headers


def test_sensitive_paths_have_a_tighter_limit():
    c = client(**PROD)
    codes = [c.post("/api/sync", headers={"origin": "https://alaka.hariharan.uk"}).status_code for _ in range(12)]
    assert 429 in codes and codes.index(429) <= 10


def test_rate_limit_is_per_client(monkeypatch):
    c = client(env="production", allowed_origins=["https://alaka.hariharan.uk"], rate_limit_per_minute=2)
    for _ in range(2):
        assert c.get("/api/health", headers={"x-forwarded-for": "1.1.1.1"}).status_code == 200
    assert c.get("/api/health", headers={"x-forwarded-for": "1.1.1.1"}).status_code == 429
    assert c.get("/api/health", headers={"x-forwarded-for": "2.2.2.2"}).status_code == 200


def test_status_polling_is_not_treated_as_sensitive():
    c = client(env="production", allowed_origins=["https://alaka.hariharan.uk"], rate_limit_per_minute=60)
    codes = [c.get("/api/sync/runs").status_code for _ in range(30)]     # the Accounts page polls this every 2 seconds
    assert 429 not in codes
