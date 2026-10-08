from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from alaka.api import cron, deps
from alaka.api import sync as sync_api
from alaka.api.main import create_app
from alaka.core.config import Config
from alaka.plaid_io import runner

SECRET = "s3cret-value"
OK = {"status": "ok", "run_id": 7, "classify": {"total": 3}, "match": {}, "items": [{"institution": "Chase", "errors": {}}]}


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("CRON_SECRET", SECRET)
    monkeypatch.setenv("HEALTHCHECK_PING_URL", "https://hc-ping.com/abc")
    run = MagicMock(return_value=OK)
    monkeypatch.setattr(cron.runner, "run_sync", run)
    ping = MagicMock()
    monkeypatch.setattr(cron.httpx, "get", ping)
    app = create_app(Config(env="local"))
    app.dependency_overrides[deps.get_plaid] = lambda: object()
    from tests.conftest import fresh_engine
    eng = fresh_engine()
    app.dependency_overrides[deps.get_engine] = lambda: eng
    return TestClient(app), run, ping


def auth(secret=SECRET):
    return {"authorization": f"Bearer {secret}"}


def test_disabled_without_a_configured_secret(env, monkeypatch):
    client, run, _ = env
    monkeypatch.delenv("CRON_SECRET")
    assert client.get("/api/cron/refresh", headers=auth()).status_code == 503
    run.assert_not_called()


@pytest.mark.parametrize("headers", [{}, {"authorization": "Bearer wrong"}, {"authorization": SECRET}, {"authorization": "Basic " + SECRET},
                                     {"authorization": "Bearer "}])
def test_rejects_missing_or_wrong_credentials(env, headers):
    client, run, ping = env
    assert client.get("/api/cron/refresh", headers=headers).status_code == 401
    run.assert_not_called(); ping.assert_not_called()


def test_runs_a_full_refresh_and_pings_on_success(env):
    client, run, ping = env
    r = client.get("/api/cron/refresh", headers=auth())
    assert r.status_code == 200 and r.json() == {"status": "ok", "run_id": 7, "users": 1, "classified": 3}
    args, kwargs = run.call_args
    assert args[2] == "cron" and kwargs["process"] is True                  # sync + classify + match
    ping.assert_called_once()
    assert ping.call_args[0][0] == "https://hc-ping.com/abc"                  # success ping, no /fail


def test_failure_reports_fail_ping_and_never_leaks_details(env):
    client, run, ping = env
    run.return_value = {"status": "failed", "run_id": 8, "error": "RuntimeError"}
    r = client.get("/api/cron/refresh", headers=auth())
    assert r.status_code == 500 and r.json()["status"] == "failed"
    assert ping.call_args[0][0] == "https://hc-ping.com/abc/fail"
    assert "Runtime" not in r.text


def test_partial_is_ok_http_but_does_not_count_as_a_healthy_ping(env):
    client, run, ping = env
    run.return_value = {"status": "partial", "run_id": 9}
    assert client.get("/api/cron/refresh", headers=auth()).status_code == 200
    assert ping.call_args[0][0].endswith("/fail")             # the dead-man switch only stays quiet for complete successes


def test_ping_trouble_never_breaks_the_job(env):
    client, run, ping = env
    ping.side_effect = RuntimeError("network down")
    assert client.get("/api/cron/refresh", headers=auth()).status_code == 200


def test_no_ping_url_configured_is_fine(env, monkeypatch):
    client, run, ping = env
    monkeypatch.delenv("HEALTHCHECK_PING_URL")
    assert client.get("/api/cron/refresh", headers=auth()).status_code == 200
    ping.assert_not_called()


def test_already_running_returns_409_and_does_not_ping(env):
    client, run, ping = env
    run.side_effect = runner.SyncAlreadyRunning("busy")
    assert client.get("/api/cron/refresh", headers=auth()).status_code == 409
    ping.assert_not_called()


def test_cron_is_get_only(env):
    client, *_ = env
    assert client.post("/api/cron/refresh", headers=auth()).status_code == 405


# ---- "Sync now" runs inline (a serverless function cannot rely on a background thread)

def test_sync_now_runs_inline_and_returns_the_result(monkeypatch):
    run = MagicMock(return_value={"status": "ok", "run_id": 11})
    monkeypatch.setattr(sync_api.runner, "run_sync", run)
    app = create_app(Config(env="local"))
    app.dependency_overrides[deps.get_plaid] = lambda: object()
    from sqlalchemy.orm import sessionmaker
    from tests.conftest import fresh_engine
    eng = fresh_engine(); db = sessionmaker(eng, expire_on_commit=False)()
    app.dependency_overrides[deps.get_db] = lambda: db
    app.dependency_overrides[deps.get_engine] = lambda: eng
    r = TestClient(app).post("/api/sync")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    run.assert_called_once()
    assert run.call_args.kwargs["process"] is True and run.call_args.kwargs["run_id"] is not None


def test_sync_now_conflict_marks_the_run_and_returns_409(monkeypatch):
    monkeypatch.setattr(sync_api.runner, "run_sync", MagicMock(side_effect=runner.SyncAlreadyRunning("busy")))
    app = create_app(Config(env="local"))
    app.dependency_overrides[deps.get_plaid] = lambda: object()
    from sqlalchemy.orm import sessionmaker
    from tests.conftest import fresh_engine
    from alaka.core.models import SyncRun
    eng = fresh_engine(); db = sessionmaker(eng, expire_on_commit=False)()
    app.dependency_overrides[deps.get_db] = lambda: db
    app.dependency_overrides[deps.get_engine] = lambda: eng
    assert TestClient(app).post("/api/sync").status_code == 409
    assert db.query(SyncRun).one().status == "failed"


# ---- authentication must come before ANYTHING else is touched (no secret lookups, no Plaid client, no DB)

def test_unauthenticated_requests_never_reach_dependencies(monkeypatch):
    """Regression: dependencies used to resolve before the bearer check, so a stranger could trigger secret lookups
    and got a 500 (not a 401) when a Plaid secret was missing."""
    touched = []
    monkeypatch.setenv("CRON_SECRET", SECRET)
    monkeypatch.setattr(cron, "get_plaid", lambda: touched.append("plaid"))
    app = create_app(Config(env="local"))
    from alaka.api import deps
    app.dependency_overrides[deps.get_plaid] = lambda: touched.append("plaid") or object()
    app.dependency_overrides[deps.get_engine] = lambda: touched.append("engine") or object()
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/api/cron/refresh").status_code == 401
    assert c.get("/api/cron/refresh", headers=auth("wrong")).status_code == 401
    assert touched == []                                              # nothing was built for an unauthenticated caller


def test_missing_plaid_secrets_do_not_turn_a_bad_request_into_a_500(monkeypatch):
    monkeypatch.setenv("CRON_SECRET", SECRET)
    c = TestClient(create_app(Config(env="local")), raise_server_exceptions=False)     # real dependencies, no Plaid secrets at all
    assert c.get("/api/cron/refresh").status_code == 401
    monkeypatch.delenv("CRON_SECRET")
    assert c.get("/api/cron/refresh").status_code == 503
