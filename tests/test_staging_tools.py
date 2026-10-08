import httpx
import pytest
from cryptography.fernet import Fernet
from typer.testing import CliRunner

from alaka.cli import app
from alaka.staging import probe


# ---- secret generator

def test_generate_prints_valid_fresh_secrets_and_stores_nothing():
    import keyring
    r1 = CliRunner().invoke(app, ["secrets", "generate"])
    r2 = CliRunner().invoke(app, ["secrets", "generate"])
    assert r1.exit_code == 0
    lines = {l.split("=", 1)[0]: l.split("=", 1)[1] for l in r1.output.splitlines() if "=" in l}
    Fernet(lines["FERNET_MASTER_KEY"].encode())                               # a valid Fernet key
    assert len(lines["CRON_SECRET"]) >= 40
    lines2 = {l.split("=", 1)[0]: l.split("=", 1)[1] for l in r2.output.splitlines() if "=" in l}
    assert lines["FERNET_MASTER_KEY"] != lines2["FERNET_MASTER_KEY"] and lines["CRON_SECRET"] != lines2["CRON_SECRET"]
    assert keyring.get_password("alaka", "FERNET_MASTER_KEY") is None          # printed only; never written to the local keychain


# ---- the gate probe: what a stranger on the internet can reach

APP_HTML = '<!doctype html><div id="root"></div>'


def transport(handler):
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def protected(request: httpx.Request) -> httpx.Response:
    """A correctly gated deployment: HTTP redirects to HTTPS, everything else is stopped at the platform login."""
    if request.url.scheme == "http":
        return httpx.Response(308, headers={"location": str(request.url).replace("http://", "https://")})
    return httpx.Response(401, text="Authentication Required", headers={"set-cookie": "_vercel_sso_nonce=abc"})


def test_a_correctly_protected_deployment_passes_every_check():
    rep = probe("https://alaka-staging.hariharan.uk", transport(protected))
    assert rep.ok and all(c.ok for c in rep.checks) and len(rep.checks) >= 9


def test_login_redirects_count_as_protected():
    def redirect(req):
        return httpx.Response(307, headers={"location": "https://vercel.com/login?next=..."}) if req.url.scheme == "https" else protected(req)
    assert probe("https://x.example", transport(redirect)).ok


def test_an_open_app_fails_loudly_and_names_what_leaked():
    def open_app(req):
        if req.url.path == "/api/health":
            return httpx.Response(200, json={"ok": True})
        if req.url.path == "/api/insights/overview":
            return httpx.Response(200, json={"net_worth": {"total": 5569329}})
        if req.url.scheme == "http":
            return httpx.Response(308, headers={"location": "https://x.example/"})
        return httpx.Response(200, text=APP_HTML)
    rep = probe("https://x.example", transport(open_app))
    assert not rep.ok
    failed = {c.name for c in rep.checks if not c.ok}
    assert {"app shell", "API health", "financial data"} <= failed
    assert "5569329" not in str(rep)                                           # the report never repeats leaked data


def test_cron_endpoint_must_not_run_for_a_stranger():
    def cron_open(req):
        if req.url.path == "/api/cron/refresh":
            return httpx.Response(200, json={"status": "ok"})
        return protected(req)
    rep = probe("https://x.example", transport(cron_open))
    assert not rep.ok and any(c.name.startswith("cron") and not c.ok for c in rep.checks)


@pytest.mark.parametrize("code", [500, 502])
def test_a_crashing_endpoint_is_not_treated_as_protected(code):
    """500 means the request reached the app (and probably touched secrets or the DB): not acceptable behind a gate."""
    def crash(req):
        return httpx.Response(code) if req.url.path.startswith("/api/") else protected(req)
    assert not probe("https://x.example", transport(crash)).ok


def test_http_must_not_serve_content_over_plain_text():
    def plain(req):
        return httpx.Response(401) if req.url.scheme == "https" else httpx.Response(200, text="hello")
    rep = probe("https://x.example", transport(plain))
    assert not rep.ok and any(c.name == "HTTP is redirected to HTTPS" and not c.ok for c in rep.checks)


def test_network_errors_are_reported_not_raised():
    def boom(req):
        raise httpx.ConnectError("nope")
    rep = probe("https://x.example", transport(boom))
    assert not rep.ok and all("could not connect" in c.detail for c in rep.checks if not c.ok)


def test_probe_cli_exit_codes(monkeypatch):
    import alaka.staging as st
    monkeypatch.setattr(st, "default_client", lambda: transport(protected))
    assert CliRunner().invoke(app, ["staging", "probe", "https://x.example"]).exit_code == 0
    monkeypatch.setattr(st, "default_client", lambda: transport(lambda r: httpx.Response(200, text=APP_HTML)))
    bad = CliRunner().invoke(app, ["staging", "probe", "https://x.example"])
    assert bad.exit_code == 1 and "NOT PROTECTED" in bad.output


def test_check_tokens_reports_counts_only(monkeypatch):
    from cryptography.fernet import Fernet
    from sqlalchemy import insert
    from typer.testing import CliRunner

    from alaka import cli
    from alaka.core.models import Item
    from tests.conftest import fresh_engine

    good, other = Fernet.generate_key(), Fernet.generate_key()
    eng = fresh_engine()
    with eng.begin() as c:
        for tok, key in (("secret-a", good), ("secret-b", good), ("secret-c", other)):
            c.execute(insert(Item).values(plaid_item_id=tok + "id", institution_name="x", access_token_enc=Fernet(key).encrypt(tok.encode()), status="ok", owner_id=1))
    monkeypatch.setattr("alaka.core.db.make_engine", lambda url=None: eng)
    monkeypatch.setenv("ALAKA_TARGET_FERNET_KEY", good.decode())
    res = CliRunner().invoke(cli.app, ["db", "check-tokens", "sqlite://"])
    assert res.exit_code == 1 and "opened with this key: 2, not opened: 1" in res.output
    assert "secret" not in res.output and good.decode() not in res.output


# ---- the probe for when the app's own sign-in is the gate

def _app_auth_server(leak: str | None = None, shell_for_docs: bool = False, docs_body: str | None = None):
    """A deployment where strangers get the public pages and 401 from every API route (optionally one leaky route)."""
    def handler(req):
        path = req.url.path
        if req.url.scheme == "http":
            return httpx.Response(308, headers={"location": "https://x.example/"})
        if leak and path == leak:
            return httpx.Response(200, text="private data")
        if path in ("/", "/link", "/oauth-return") or path == "/api/health":
            return httpx.Response(200, text="ok")
        if path in ("/docs", "/openapi.json", "/redoc"):
            if docs_body is not None:
                return httpx.Response(200, text=docs_body)
            return httpx.Response(200, text="<!doctype html><div id=root></div>") if shell_for_docs else httpx.Response(404)
        if path.startswith("/api/cron/"):
            return httpx.Response(401)
        return httpx.Response(401) if path.startswith("/api/") else httpx.Response(404)
    return transport(handler)


def test_app_auth_probe_passes_when_every_api_route_refuses_strangers():
    from alaka.staging import probe_app_auth
    rep = probe_app_auth("https://x.example", _app_auth_server())
    assert rep.ok, str(rep)


@pytest.mark.parametrize("leak", ["/api/insights/overview", "/api/me", "/api/not-a-route", "/api/items"])
def test_app_auth_probe_fails_if_any_api_route_answers_a_stranger(leak):
    from alaka.staging import probe_app_auth
    rep = probe_app_auth("https://x.example", _app_auth_server(leak))
    assert not rep.ok and "private data" not in str(rep)


def test_app_auth_probe_cli(monkeypatch):
    import alaka.staging as st
    monkeypatch.setattr(st, "default_client", lambda: _app_auth_server())
    ok = CliRunner().invoke(app, ["staging", "probe", "https://x.example", "--app-auth"])
    assert ok.exit_code == 0 and "refused" in ok.output
    monkeypatch.setattr(st, "default_client", lambda: _app_auth_server("/api/budgets"))
    assert CliRunner().invoke(app, ["staging", "probe", "https://x.example", "--app-auth"]).exit_code == 1


def test_app_auth_probe_accepts_the_app_shell_answering_docs_addresses():
    """Production serves the React page for any unknown address, so /docs is a 200 that is NOT the API docs."""
    from alaka.staging import probe_app_auth
    assert probe_app_auth("https://x.example", _app_auth_server(shell_for_docs=True)).ok


@pytest.mark.parametrize("body", ['{"openapi":"3.1.0","paths":{}}', "<html><title>alakā - Swagger UI</title>", "<redoc spec-url=x>"])
def test_app_auth_probe_fails_if_real_api_docs_are_exposed(body):
    from alaka.staging import probe_app_auth
    rep = probe_app_auth("https://x.example", _app_auth_server(docs_body=body))
    assert not rep.ok and any("exposed" in c.detail for c in rep.checks) and body not in str(rep)
