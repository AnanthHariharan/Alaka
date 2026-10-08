"""The owner can see who the platform's people are (and nothing about their money); nobody else can."""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from alaka.api import deps
from alaka.api.main import create_app
from alaka.core.config import Config
from tests.conftest import fresh_engine

FIELDS = {"id", "name", "email", "joined", "is_admin", "is_you", "banks", "needs_attention", "last_synced_at"}


@pytest.fixture
def world():
    eng = fresh_engine()                                                          # user 1: Test One
    with eng.begin() as c:
        c.execute(text("update users set is_admin = true where id = 1"))          # the owner
        c.execute(text("insert into users (id, email, name) values (2, 'mum@example.test', 'Mum'), (3, 'gf@example.test', 'Friend')"))
        for owner, name, status, synced in ((1, "OwnerBank", "healthy", "2026-10-08 06:00:00"), (2, "MumSecretBank", "healthy", "2026-10-07 06:00:00"),
                                            (2, "MumOtherBank", "needs_relogin", "2026-10-01 06:00:00")):
            c.execute(text("insert into items (plaid_item_id, institution_name, access_token_enc, status, last_synced_at, owner_id) "
                           "values (:p, :n, :t, :s, :l, :o)"), {"p": f"{name}-id", "n": name, "t": b"x", "s": status, "l": datetime.fromisoformat(synced), "o": owner})
    app = create_app(Config(env="local"))
    who = {"id": 1}
    app.dependency_overrides[deps.get_engine] = lambda: eng
    app.dependency_overrides[deps.get_current_user_id] = lambda: who["id"]
    return TestClient(app), who


def test_the_owner_sees_everyone_with_counts(world):
    c, who = world
    r = c.get("/api/admin/users")
    assert r.status_code == 200
    people = {p["email"]: p for p in r.json()}
    assert set(people) == {"one@example.test", "mum@example.test", "gf@example.test"}
    assert people["one@example.test"]["is_you"] and people["one@example.test"]["is_admin"] and not people["mum@example.test"]["is_you"]
    assert (people["mum@example.test"]["banks"], people["mum@example.test"]["needs_attention"]) == (2, 1)
    assert people["mum@example.test"]["last_synced_at"].startswith("2026-10-07")
    assert (people["gf@example.test"]["banks"], people["gf@example.test"]["needs_attention"], people["gf@example.test"]["last_synced_at"]) == (0, 0, None)


def test_only_metadata_is_ever_returned_never_money_or_bank_names(world):
    c, _ = world
    r = c.get("/api/admin/users")
    assert all(set(p) == FIELDS for p in r.json())                                # an exact allow-list of fields
    assert "SecretBank" not in r.text and "OtherBank" not in r.text and "OwnerBank" not in r.text


@pytest.mark.parametrize("who_id", [2, 3])
def test_everyone_else_is_refused(world, who_id):
    c, who = world
    who["id"] = who_id
    r = c.get("/api/admin/users")
    assert r.status_code == 403 and r.json()["detail"] == "admin_only" and "mum@example.test" not in r.text


def test_nobody_can_make_themselves_admin_through_the_api(world):
    c, who = world
    paths = c.app.openapi()["paths"]
    assert [p for p in paths if "admin" in p] == ["/api/admin/users"] and list(paths["/api/admin/users"]) == ["get"]
    who["id"] = 2
    for method, path in (("put", "/api/me"), ("post", "/api/me"), ("patch", "/api/me"), ("post", "/api/admin/users")):
        assert c.request(method, path, json={"is_admin": True}).status_code in (404, 405, 403)
    who["id"] = 1
    assert [p["email"] for p in c.get("/api/admin/users").json() if p["is_admin"]] == ["one@example.test"]


def test_me_reports_whether_you_are_the_admin(world):
    c, who = world
    assert c.get("/api/me").json()["is_admin"] is True
    who["id"] = 2
    assert c.get("/api/me").json()["is_admin"] is False
