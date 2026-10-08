import json
import os
from datetime import date
from unittest.mock import MagicMock

import keyring
import pytest
from tests.conftest import fresh_engine
from plaid import ApiException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from alaka.core import secrets
from alaka.core import models  # noqa: F401
from alaka.core.db import Base
from alaka.core.models import (Account, BalanceSnapshot, CreditLiability, Holding, InvestmentTransaction, Item,
                               SyncRun, Transaction, TransactionRaw)
from alaka.plaid_io import runner, sync
from tests.test_secrets_db import MemKeyring

TODAY = date(2026, 10, 4)


def api_err(code):
    e = ApiException(status=400, reason="x")
    e.body = json.dumps({"error_code": code, "error_message": "m"})
    return e


def tx(id, acct, amount, d="2026-03-02", **kw):
    return {"transaction_id": id, "account_id": acct, "amount": amount, "date": d, "name": kw.pop("name", "STARBUCKS"),
            "pending": False, **kw}


def page(added=(), modified=(), removed=(), cursor="c1", more=False, status="HISTORICAL_UPDATE_COMPLETE"):
    return {"added": list(added), "modified": list(modified), "removed": [{"transaction_id": r} for r in removed],
            "next_cursor": cursor, "has_more": more, "transactions_update_status": status}


@pytest.fixture
def env():
    MemKeyring.store = {}
    keyring.set_keyring(MemKeyring())
    secrets.ensure_fernet_key()
    from sqlalchemy.pool import StaticPool
    eng = fresh_engine()
    Base.metadata.create_all(eng)
    db = sessionmaker(eng, expire_on_commit=False)()
    item = Item(plaid_item_id="i1", institution_id="ins_56", institution_name="Chase", access_token_enc=secrets.encrypt("access-x"))
    db.add(item); db.flush()
    db.add_all([Account(plaid_account_id="chk", item_id=item.id, name="Checking", account_class="cash"),
                Account(plaid_account_id="cc", item_id=item.id, name="Freedom", account_class="credit")])
    db.commit()
    client = MagicMock()
    client.item_get.return_value = {"item": {"products": ["transactions"], "billed_products": ["liabilities"], "error": None}}
    client.accounts_get.return_value = {"accounts": [
        {"account_id": "chk", "balances": {"current": 1000.50, "available": 900.0}},
        {"account_id": "cc", "balances": {"current": 250.25, "available": 4749.75}}]}
    client.liabilities_get.return_value = {"liabilities": {"credit": []}}
    return eng, db, item, client


def test_signs_and_raw_kept(env):
    _, db, item, client = env
    client.transactions_sync.return_value = page(added=[tx("t1", "chk", 42.50), tx("t2", "cc", 89.10), tx("t3", "chk", -2000.0, name="PAYROLL"), tx("t4", "cc", -500.0, name="PAYMENT")])
    sync.sync_item(client, db, item, TODAY)
    amts = {t.plaid_transaction_id: t.amount_cents for t in db.scalars(select(Transaction))}
    assert amts == {"t1": -4250, "t2": -8910, "t3": 200000, "t4": 50000}
    assert db.get(TransactionRaw, "t1").payload["amount"] == 42.5
    assert item.cursor == "c1" and item.status == "healthy" and item.last_synced_at


def test_balances_credit_negative_and_upsert(env):
    _, db, item, client = env
    client.transactions_sync.return_value = page()
    sync.sync_item(client, db, item, TODAY); sync.sync_item(client, db, item, TODAY)
    snaps = {s.account_id: s.current_cents for s in db.scalars(select(BalanceSnapshot))}
    assert sorted(snaps.values()) == [-25025, 100050]
    assert db.query(BalanceSnapshot).count() == 2  # same-day rerun upserts


def test_paging_and_modified_and_removed(env):
    _, db, item, client = env
    client.transactions_sync.side_effect = [page(added=[tx("t1", "chk", 10)], cursor="a", more=True),
                                            page(added=[tx("t2", "chk", 20)], cursor="b")]
    sync.sync_item(client, db, item, TODAY)
    assert db.query(Transaction).count() == 2 and item.cursor == "b"
    client.transactions_sync.side_effect = None
    client.transactions_sync.return_value = page(modified=[tx("t1", "chk", 11)], removed=["t2"], cursor="c")
    r = sync.sync_item(client, db, item, TODAY)
    t1, t2 = (db.scalar(select(Transaction).where(Transaction.plaid_transaction_id == i)) for i in ("t1", "t2"))
    assert t1.amount_cents == -1100 and not t1.removed and t2.removed
    assert r["transactions"] == {"added": 0, "modified": 1, "removed": 1, "update_status": "HISTORICAL_UPDATE_COMPLETE"}
    assert second_call_cursor(client) == "b"


def second_call_cursor(client):
    return client.transactions_sync.call_args[0][0]["cursor"]


def test_pending_then_posted_keeps_link(env):
    _, db, item, client = env
    client.transactions_sync.return_value = page(added=[tx("p1", "cc", 30, pending=True)])
    sync.sync_item(client, db, item, TODAY)
    client.transactions_sync.return_value = page(added=[tx("s1", "cc", 30, pending_transaction_id="p1")], removed=["p1"], cursor="c2")
    sync.sync_item(client, db, item, TODAY)
    posted = db.scalar(select(Transaction).where(Transaction.plaid_transaction_id == "s1"))
    pend = db.scalar(select(Transaction).where(Transaction.plaid_transaction_id == "p1"))
    assert posted.pending_transaction_id == "p1" and not posted.pending and pend.removed


def test_mutation_during_pagination_restarts_from_original_cursor(env):
    _, db, item, client = env
    item.cursor = "orig"
    seen = []
    def fake(req):
        seen.append(req["cursor"] if "cursor" in req.to_dict() and req["cursor"] else None)
        n = len(seen)
        if n == 1: return page(added=[tx("t1", "chk", 5)], cursor="mid", more=True)
        if n == 2: raise api_err("TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION")
        return page(added=[tx("t1", "chk", 5)], cursor="final")
    client.transactions_sync.side_effect = fake
    sync.sync_item(client, db, item, TODAY, sleep=lambda s: None)
    assert seen == ["orig", "mid", "orig"] and item.cursor == "final" and db.query(Transaction).count() == 1


def test_waits_for_history_on_fresh_item(env):
    _, db, item, client = env
    waits = []
    client.transactions_sync.side_effect = [page(status="NOT_READY"), page(added=[tx("t1", "chk", 5)], status="HISTORICAL_UPDATE_COMPLETE")]
    r = sync.sync_item(client, db, item, TODAY, wait_seconds=30, sleep=waits.append)
    assert waits == [10] and r["transactions"]["added"] == 1


def test_product_failure_isolated_and_status_error(env):
    _, db, item, client = env
    client.transactions_sync.return_value = page(added=[tx("t1", "chk", 5)])
    client.liabilities_get.side_effect = api_err("PRODUCTS_NOT_SUPPORTED")
    r = sync.sync_item(client, db, item, TODAY)
    assert r["errors"] == {"liabilities": "PRODUCTS_NOT_SUPPORTED"} and r["transactions"]["added"] == 1
    assert item.status == "error" and item.last_synced_at is None


def test_login_required_marks_item(env):
    _, db, item, client = env
    client.item_get.side_effect = api_err("ITEM_LOGIN_REQUIRED")
    r = sync.sync_item(client, db, item, TODAY)
    assert item.status == "needs_relogin" and r["errors"] == {"item": "ITEM_LOGIN_REQUIRED"}
    client.transactions_sync.assert_not_called()


def test_liabilities(env):
    _, db, item, client = env
    client.transactions_sync.return_value = page()
    client.liabilities_get.return_value = {"liabilities": {"credit": [{
        "account_id": "cc", "next_payment_due_date": "2026-10-25", "minimum_payment_amount": 35.0,
        "last_statement_balance": 1234.56, "last_statement_issue_date": "2026-09-28", "is_overdue": False, "aprs": []}]}}
    sync.sync_item(client, db, item, TODAY)
    cl = db.scalars(select(CreditLiability)).one()
    assert (cl.minimum_payment_cents, cl.last_statement_balance_cents, cl.next_payment_due_date) == (3500, 123456, date(2026, 10, 25))


def test_investments_paging_and_holdings_replace(env):
    _, db, item, client = env
    db.add(Account(plaid_account_id="brk", item_id=item.id, name="Brokerage", account_class="investment")); db.commit()
    client.item_get.return_value = {"item": {"products": ["investments"], "billed_products": [], "error": None}}
    client.accounts_get.return_value = {"accounts": []}
    client.investments_holdings_get.return_value = {"securities": [{"security_id": "s1", "name": "VTI", "ticker_symbol": "VTI"}],
        "holdings": [{"account_id": "brk", "security_id": "s1", "quantity": 2.5, "institution_value": 600.10, "cost_basis": 500.0}]}
    it = lambda i: {"investment_transaction_id": i, "account_id": "brk", "date": "2026-02-01", "name": "BUY", "type": "buy", "subtype": "buy", "amount": 100.0}
    client.investments_transactions_get.side_effect = [
        {"investment_transactions": [it("a"), it("b")], "total_investment_transactions": 3},
        {"investment_transactions": [it("c")], "total_investment_transactions": 3}]
    r = sync.sync_item(client, db, item, TODAY)
    assert r["investments"] == {"holdings": 1, "investment_transactions": 3}
    assert client.investments_transactions_get.call_args_list[0][0][0]["start_date"] == date(2026, 1, 1)
    assert db.query(InvestmentTransaction).count() == 3
    assert db.scalars(select(InvestmentTransaction)).first().amount_cents == -10000
    client.investments_transactions_get.side_effect = [{"investment_transactions": [], "total_investment_transactions": 0}]
    sync.sync_item(client, db, item, TODAY)
    h = db.scalars(select(Holding)).all()
    assert len(h) == 1 and h[0].value_cents == 60010 and h[0].quantity == "2.5"


def test_runner_logs_run_and_releases_lease(env):
    eng, db, item, client = env
    client.transactions_sync.return_value = page()
    rep = runner.run_sync(eng, client, "cli", 1)
    assert rep["status"] == "ok"
    run = db.get(SyncRun, rep["run_id"])
    assert run.status == "ok" and run.finished_at
    from alaka.core.models import SyncLock
    db.expire_all()
    assert db.get(SyncLock, 1).owner is None and db.get(SyncLock, 1).locked_until is None  # released: a second run can start
    assert runner.run_sync(eng, client, "cli", 1)["status"] == "ok"


def test_lease_blocks_second_run_and_expires(env):
    from datetime import timedelta
    eng, db, item, client = env
    client.transactions_sync.return_value = page()
    assert runner.acquire_lease(eng, "me")
    assert not runner.acquire_lease(eng, "someone-else")              # held
    with pytest.raises(runner.SyncAlreadyRunning):
        runner.run_sync(eng, client, "cli", 1)
    runner.release_lease(eng, "someone-else")                          # only the owner can release
    assert not runner.acquire_lease(eng, "someone-else")
    runner.release_lease(eng, "me")
    assert runner.acquire_lease(eng, "next")
    later = runner._now() + runner.LEASE + timedelta(seconds=1)       # a crashed run's lease expires by itself
    assert runner.acquire_lease(eng, "rescuer", now=later)


@pytest.mark.skipif(not __import__("os").environ.get("ALAKA_TEST_DATABASE_URL"), reason="needs real concurrent connections (Postgres)")
def test_lease_has_exactly_one_winner_under_concurrency(env):
    from concurrent.futures import ThreadPoolExecutor
    eng, *_ = env
    with ThreadPoolExecutor(12) as ex:
        wins = list(ex.map(lambda i: runner.acquire_lease(eng, f"w{i}"), range(12)))
    assert sum(wins) == 1


def test_refresh_processes_new_transactions_after_sync(env, tmp_path):
    eng, db, item, client = env
    client.transactions_sync.return_value = page(added=[tx("t1", "chk", 42.50)])
    seen = {}
    class FakeJev:
        def ask_many(self, d, reqs, use_cache=True):
            from alaka.classify.jev import Result
            seen["n"] = len(reqs)
            return [Result("jev-t", {"flow_type": {"kind": "choice", "choice": "income", "confidence": 0.99}}) for _ in reqs]
        stats = type("S", (), {"cache_hits": 0, "api_calls": 0, "failures": 0, "input_tokens": 0, "output_tokens": 0})()
    rep = runner.run_sync(eng, client, "schedule", 1, process=True, jev=FakeJev())
    assert rep["status"] == "ok" and rep["classify"]["total"] == 1 and "error" not in rep["match"]
    from alaka.core.models import Classification
    assert db.query(Classification).count() == 1


def test_refresh_survives_classify_failure(env, tmp_path):
    eng, db, item, client = env
    client.transactions_sync.return_value = page(added=[tx("t1", "chk", 42.50)])
    class Boom:
        def ask_many(self, *a, **k): raise RuntimeError("secret detail")
    rep = runner.run_sync(eng, client, "schedule", 1, process=True, jev=Boom())
    assert rep["classify"] == {"error": "RuntimeError"} and rep["status"] == "partial"   # synced data kept; no detail leaked
    assert db.query(Transaction).count() == 1
