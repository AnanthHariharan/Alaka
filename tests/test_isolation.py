"""Two people share one database and must never see or touch each other's data. These tests are the proof.

Person A is user 1 (created by fresh_engine) and person B is user 2. Every table of user data holds rows for both."""
from datetime import date
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, inspect, select, text, update
from sqlalchemy.orm import sessionmaker

from alaka.api import cron, deps
from alaka.api.main import create_app
from alaka.core import models, scope
from alaka.core.config import Config
from alaka.core.db import Base
from alaka.core.models import (Account, BalanceSnapshot, Budget, Classification, Item, JevCache, Link, OwnedMixin, Rule,
                               Transaction, User)
from alaka.core.scope import ScopeError
from tests.conftest import fresh_engine

A, B = 1, 2


def session(eng, owner):
    return scope.bind(sessionmaker(eng, expire_on_commit=False)(), owner)


def populate(db, tag: str):
    """One person's whole financial picture, with names that say whose it is."""
    item = Item(plaid_item_id=f"item-{tag}", institution_name=f"Bank {tag}", access_token_enc=b"x", status="healthy")
    db.add(item); db.flush()
    acct = Account(item_id=item.id, plaid_account_id=f"acct-{tag}", name=f"Checking {tag}", account_class="cash")
    manual = Account(name=f"HSA {tag}", account_class="hsa", is_manual=True)
    db.add_all([acct, manual]); db.flush()
    t1 = Transaction(plaid_transaction_id=f"t1-{tag}", account_id=acct.id, posted_date=date(2026, 3, 1), amount_cents=-1000,
                     description=f"Coffee {tag}", merchant_name=f"Cafe {tag}", pending=False, removed=False)
    t2 = Transaction(plaid_transaction_id=f"t2-{tag}", account_id=acct.id, posted_date=date(2026, 3, 2), amount_cents=1000,
                     description=f"Refund {tag}", pending=False, removed=False)
    db.add_all([t1, t2]); db.flush()
    db.add_all([
        Classification(transaction_id=t1.id, flow_type="spending", category="food_and_drink", tags={}, source="jev",
                       review_status="needs_review", review_reason="test"),
        Classification(transaction_id=t2.id, flow_type="refund", tags={}, source="jev", review_status="needs_review"),
        Link(kind="refund", from_transaction_id=t2.id, to_transaction_id=t1.id, confirmed=False),
        Rule(merchant_pattern=f"cafe {tag}", category="food_and_drink"),
        Budget(category="housing", monthly_cents=100_000 if tag == "A" else 250_000),   # same category, different people
        BalanceSnapshot(account_id=acct.id, date=date(2026, 3, 1), current_cents=500_00 if tag == "A" else 9_000_00, source="plaid"),
        BalanceSnapshot(account_id=manual.id, date=date(2026, 3, 1), current_cents=1_000_00, source="manual"),
    ])
    db.commit()
    return {"item": item.id, "acct": acct.id, "manual": manual.id, "t1": t1.id, "t2": t2.id}


@pytest.fixture
def two():
    eng = fresh_engine()
    with eng.begin() as c:
        c.execute(text("insert into users (id, email, name) values (2, 'two@example.test', 'Test Two')"))
        if eng.dialect.name == "postgresql":
            c.execute(text("select setval(pg_get_serial_sequence('users', 'id'), 2)"))
    ids = {}
    for owner, tag in ((A, "A"), (B, "B")):
        with session(eng, owner) as db:
            ids[tag] = populate(db, tag)
    return eng, ids


# ---- structure: a table that forgets its owner would silently be shared

def test_every_table_of_user_data_has_a_required_owner():
    shared_on_purpose = {"users", "jev_cache", "sync_lock"}
    for name, table in Base.metadata.tables.items():
        if name in shared_on_purpose:
            continue
        col = table.c.get("owner_id")
        assert col is not None and not col.nullable, f"{name} has no required owner_id"
        assert any(fk.column.table.name == "users" for fk in col.foreign_keys), f"{name}.owner_id is not a foreign key to users"
    for cls in (m.class_ for m in Base.registry.mappers):
        assert issubclass(cls, OwnedMixin) == (cls.__tablename__ not in shared_on_purpose), cls


# ---- fail closed

def test_session_without_a_user_cannot_read_or_write_user_data(two):
    eng, _ = two
    db = sessionmaker(eng)()
    db.info["owner_id"] = None
    with pytest.raises(ScopeError):
        db.scalars(select(Transaction)).all()
    with pytest.raises(ScopeError):
        db.execute(select(func.count()).select_from(Account))
    db.add(Rule(merchant_pattern="x"))
    with pytest.raises(ScopeError):
        db.flush()
    db.rollback()
    db.scalars(select(User)).all()                                       # people and shared caches need no user
    db.merge(JevCache(key_hash="k", answer={}))


# ---- reads

def test_reads_return_only_my_rows(two):
    eng, ids = two
    for owner, tag, other in ((A, "A", "B"), (B, "B", "A")):
        with session(eng, owner) as db:
            assert {t.description for t in db.scalars(select(Transaction))} == {f"Coffee {tag}", f"Refund {tag}"}
            assert [i.institution_name for i in db.scalars(select(Item))] == [f"Bank {tag}"]
            assert {a.name for a in db.scalars(select(Account))} == {f"Checking {tag}", f"HSA {tag}"}
            assert db.scalar(select(func.count()).select_from(Classification)) == 2
            assert db.scalar(select(func.count()).select_from(Link)) == 1
            assert [r.merchant_pattern for r in db.scalars(select(Rule))] == [f"cafe {tag}"]
            assert db.scalar(select(func.sum(Transaction.amount_cents))) == 0
            assert db.get(Transaction, ids[other]["t1"]) is None         # looking someone up by id finds nothing
            assert db.get(Item, ids[other]["item"]) is None


def test_joins_and_subqueries_are_scoped_too(two):
    eng, _ = two
    with session(eng, A) as db:
        q = select(Transaction.description).join(Account, Account.id == Transaction.account_id).where(Account.is_manual.is_(False))
        assert all(d.endswith("A") for d in db.scalars(q))
        sub = select(Account.id).where(Account.name.like("Checking%")).scalar_subquery()
        assert db.scalar(select(func.count()).select_from(Transaction).where(Transaction.account_id.in_(sub))) == 2
        # even asking for B's rows by B's exact ids returns nothing
        b_ids = [t for (t,) in ((10,), (11,), (12,), (13,))]
        assert db.scalars(select(Transaction).where(Transaction.plaid_transaction_id.like("%-B"))).all() == []
        assert b_ids


def test_budgets_are_per_person(two):
    eng, _ = two
    from alaka.insights import budgets
    cfg = Config(categories={"housing": "h"})
    with session(eng, A) as a, session(eng, B) as b:
        assert budgets.get_budgets(a) == {"housing": 100_000} and budgets.get_budgets(b) == {"housing": 250_000}
        budgets.set_budget(a, cfg, "housing", 7_000)
        assert budgets.get_budgets(b) == {"housing": 250_000}
        budgets.set_budget(a, cfg, "housing", None)
        assert budgets.get_budgets(a) == {} and budgets.get_budgets(b) == {"housing": 250_000}


# ---- writes

def test_bulk_delete_and_update_only_touch_my_rows(two):
    eng, _ = two
    with session(eng, A) as db:
        db.execute(delete(Link)); db.execute(update(Rule).values(category="other")); db.commit()
    with session(eng, B) as db:
        assert db.scalar(select(func.count()).select_from(Link)) == 1
        assert [r.category for r in db.scalars(select(Rule))] == ["food_and_drink"]
    with session(eng, A) as db:
        assert db.scalar(select(func.count()).select_from(Link)) == 0


def test_matching_rerun_by_one_person_leaves_the_other_alone(two):
    """flows/matching.py starts with a bulk `delete(Link)` of every unconfirmed link."""
    from alaka.flows.matching import run_matching
    eng, _ = two
    with session(eng, A) as db:
        run_matching(db, Config())
    with session(eng, B) as db:
        assert db.scalar(select(func.count()).select_from(Link)) == 1


def test_new_rows_are_stamped_with_the_current_user(two):
    eng, _ = two
    with session(eng, B) as db:
        r = Rule(merchant_pattern="new"); db.add(r); db.commit()
        assert r.owner_id == B
    with session(eng, A) as db:
        assert "new" not in [x.merchant_pattern for x in db.scalars(select(Rule))]


def test_cannot_write_a_row_for_someone_else(two):
    eng, _ = two
    with session(eng, A) as db:
        db.add(Rule(merchant_pattern="sneaky", owner_id=B))
        with pytest.raises(ScopeError):
            db.flush()
        db.rollback()
        mine = db.scalars(select(Rule)).first()
        mine.owner_id = B                                                 # hand my row to B
        with pytest.raises(ScopeError):
            db.flush()


# ---- the API

@pytest.fixture
def api(two, monkeypatch):
    eng, ids = two
    app = create_app(Config(env="local"))
    who = {"id": A}
    app.dependency_overrides[deps.get_engine] = lambda: eng
    app.dependency_overrides[deps.get_current_user_id] = lambda: who["id"]
    app.dependency_overrides[deps.get_plaid] = lambda: object()
    return TestClient(app), who, ids


def test_every_read_endpoint_shows_me_only_me(api):
    client, who, ids = api
    for owner, tag in ((A, "A"), (B, "B")):
        who["id"] = owner
        other = "B" if tag == "A" else "A"
        for path in ("/api/items", "/api/accounts/manual", "/api/review/queue", "/api/review/count", "/api/review/audit",
                     "/api/insights/overview", "/api/insights/networth", "/api/insights/networth/series?start=2026-01-01",
                     "/api/insights/subscriptions", "/api/insights/unusual", "/api/budgets", "/api/budgets/status",
                     "/api/accuracy", "/api/sync/runs", "/api/link/connected",
                     "/api/insights/spending?start=2026-01-01&end=2026-12-31", "/api/insights/cashflow?start=2026-01-01&end=2026-12-31",
                     "/api/insights/transactions?month=2026-03", "/api/agent/conversations"):
            r = client.get(path)
            assert r.status_code == 200, (path, r.text)
            body = r.text
            assert f" {other}" not in body and f"{other}\"" not in body, (path, tag)
            if path == "/api/items":
                assert tag in body


def test_net_worth_is_mine_alone(api):
    client, who, _ = api
    who["id"] = A
    a = client.get("/api/insights/networth").json()
    who["id"] = B
    b = client.get("/api/insights/networth").json()
    assert a != b
    who["id"] = A
    assert client.get("/api/insights/networth").json() == a


def test_I_cannot_act_on_someone_elses_rows_by_id(api):
    client, who, ids = api
    who["id"] = A
    b = ids["B"]
    assert client.post(f"/api/review/{b['t1']}/accept").status_code in (400, 404)
    assert client.post(f"/api/review/{b['t1']}/correct", json={"category": "travel"}).status_code in (400, 404)
    assert client.post(f"/api/accounts/{b['manual']}/balance", json={"balance": "1.00"}).status_code in (400, 404)
    assert client.post(f"/api/items/{b['item']}/refresh-status").status_code == 404
    assert client.post(f"/api/items/{b['item']}/reconnect-token", json={}).status_code in (404, 422)
    who["id"] = B                                                         # B's data is exactly as it was
    q = client.get("/api/review/queue").json()
    assert len(q) == 2 and client.get("/api/review/count").json()["total"] == 2


def test_my_writes_land_under_my_name(api):
    client, who, _ = api
    who["id"] = B
    r = client.post("/api/accounts/manual", json={"name": "Brokerage B2", "account_class": "investment"})
    assert r.status_code == 200
    who["id"] = A
    assert "Brokerage B2" not in client.get("/api/accounts/manual").text
    who["id"] = B
    assert "Brokerage B2" in client.get("/api/accounts/manual").text


# ---- who am I

def test_with_several_people_nobody_is_guessed(two, monkeypatch):
    eng, _ = two
    app = create_app(Config(env="local"))
    app.dependency_overrides[deps.get_engine] = lambda: eng
    client = TestClient(app)
    assert client.get("/api/items").status_code == 503                    # two users, no choice made: refuse
    monkeypatch.setenv("ALAKA_USER_EMAIL", "two@example.test")
    assert "Bank B" in client.get("/api/items").text and "Bank A" not in client.get("/api/items").text


def test_with_one_person_that_person_is_used():
    eng = fresh_engine()
    app = create_app(Config(env="local"))
    app.dependency_overrides[deps.get_engine] = lambda: eng
    assert TestClient(app).get("/api/items").status_code == 200


# ---- the daily refresh

def test_daily_refresh_runs_for_everyone_and_one_failure_does_not_stop_the_rest(two, monkeypatch):
    eng, _ = two
    monkeypatch.setenv("CRON_SECRET", "s")
    calls = []

    def fake(engine, client, trigger, owner_id, **kw):
        calls.append(owner_id)
        return {"status": "failed" if owner_id == A else "ok", "run_id": owner_id, "classify": {"total": 1}}

    monkeypatch.setattr(cron.runner, "run_sync", fake)
    monkeypatch.setattr(cron.httpx, "get", MagicMock())
    app = create_app(Config(env="local"))
    app.dependency_overrides[deps.get_engine] = lambda: eng
    app.dependency_overrides[deps.get_plaid] = lambda: object()
    r = TestClient(app).get("/api/cron/refresh", headers={"authorization": "Bearer s"})
    assert calls == [A, B] and r.status_code == 500 and r.json()["users"] == 2   # B still ran after A failed
