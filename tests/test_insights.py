from datetime import date, datetime, timedelta

import pytest
from tests.conftest import fresh_engine
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from alaka.api import deps
from alaka.api.main import create_app
from alaka.core import models  # noqa: F401
from alaka.core.config import load_config
from alaka.core.db import Base
from alaka.core.models import Account, BalanceSnapshot, Classification, Item, SyncRun, Transaction
from alaka.insights import budgets, cashflow, networth, overview, subscriptions, unusual
from alaka.insights.spending import monthly

CFG = load_config()
_n = 0


@pytest.fixture
def db():
    e = fresh_engine()
    Base.metadata.create_all(e)
    s = sessionmaker(e, expire_on_commit=False)()
    s.add(Item(id=1, plaid_item_id="i", institution_name="Chase", access_token_enc=b"x", status="healthy"))
    s.add_all([Account(id=1, item_id=1, name="Checking", account_class="cash", mask="1", plaid_account_id="a1"),
               Account(id=2, item_id=1, name="Card", account_class="credit", mask="2", plaid_account_id="a2"),
               Account(id=3, name="Brokerage", account_class="investment", is_manual=False, plaid_account_id="a3"),
               Account(id=4, name="401k", account_class="retirement", is_manual=True),
               Account(id=5, name="HSA", account_class="hsa", is_manual=True)])
    s.commit()
    return s


def tx(db, acct, cents, merchant, flow="spending", cat="shopping", d=date(2026, 3, 5), tags=None, status="auto", **kw):
    global _n; _n += 1
    t = Transaction(plaid_transaction_id=f"i{_n}", account_id=acct, posted_date=d, amount_cents=cents, merchant_name=merchant,
                    description=kw.pop("description", merchant), **kw)
    db.add(t); db.flush()
    db.add(Classification(transaction_id=t.id, flow_type=flow, flow_type_conf=0.95, category=cat if flow in ("spending", "refund") else None,
                          tags=tags or {}, source="jev", review_status=status))
    db.commit()
    return t


def snap(db, acct, d, cents, source="plaid"):
    db.add(BalanceSnapshot(account_id=acct, date=d, current_cents=cents, source=source)); db.commit()


# ---- monthly / cash flow

def test_monthly_and_cashflow_exclusions(db):
    tx(db, 1, 500000, "ACME PAYROLL", flow="income", d=date(2026, 3, 1))
    tx(db, 2, -20000, "Zara", d=date(2026, 3, 5)); tx(db, 2, 5000, "Zara", flow="refund", d=date(2026, 3, 9))
    tx(db, 1, -90000, "Payment to card", flow="credit_card_payment"); tx(db, 1, -200000, "Schwab", flow="internal_transfer")
    tx(db, 1, 10000, "BREX REIMB", flow="reimbursement", d=date(2026, 3, 20))
    tx(db, 1, 300000, "ACME PAYROLL", flow="income", d=date(2026, 4, 1))
    cf = cashflow.cashflow(db, date(2026, 3, 1), date(2026, 4, 30))
    assert [c["month"] for c in cf] == ["2026-03", "2026-04"]
    mar = cf[0]
    assert (mar["income"], mar["spending"], mar["reimbursements"], mar["net"]) == (500000, 15000, 10000, 495000)
    assert cf[1]["income"] == 300000 and cf[1]["spending"] == 0
    assert [m["month"] for m in monthly(db, date(2026, 1, 15), date(2026, 3, 2))] == ["2026-01", "2026-02", "2026-03"]  # empty months present


# ---- net worth

def test_networth_today_by_class_and_signs(db):
    t = date(2026, 10, 4)
    snap(db, 1, t, 976820); snap(db, 2, t, -3649); snap(db, 3, t, 1273793)
    snap(db, 4, t - timedelta(days=5), 2250623, "manual"); snap(db, 5, t - timedelta(days=100), 320051, "manual")
    nw = networth.networth_today(db, t)
    assert nw["by_class"] == {"cash": 976820, "investment": 1273793, "retirement": 2250623, "hsa": 320051, "credit": -3649}
    assert nw["total"] == 976820 + 1273793 + 2250623 + 320051 - 3649
    assert nw["stale_manual"] == ["HSA"] and nw["missing"] == []


def test_networth_uses_latest_snapshot_per_account(db):
    snap(db, 4, date(2026, 8, 1), 100, "manual"); snap(db, 4, date(2026, 9, 1), 250, "manual")
    assert networth.networth_today(db, date(2026, 9, 5))["by_class"]["retirement"] == 250
    assert networth.networth_today(db, date(2026, 9, 5))["missing"] == ["Checking", "Card", "Brokerage", "HSA"]


def test_networth_series_derives_cash_and_credit_but_not_investments(db):
    today = date(2026, 4, 10)
    snap(db, 1, today, 100000); snap(db, 2, today, -30000); snap(db, 3, today, 500000)
    tx(db, 1, 40000, "Pay", flow="income", d=date(2026, 4, 2))      # after Mar-31
    tx(db, 2, -10000, "Zara", d=date(2026, 4, 5))
    series = networth.networth_series(db, date(2026, 3, 1), today)
    mar = next(p for p in series if p["date"] == date(2026, 3, 31))
    assert mar["by_class"]["cash"] == 60000 and mar["by_class"]["credit"] == -20000   # today minus April's activity
    assert mar["by_class"]["investment"] is None and mar["complete"] is False         # no history: not invented
    last = series[-1]
    assert last["date"] == today and last["by_class"]["investment"] == 500000 and last["by_class"]["cash"] == 100000


# ---- budgets

def test_budget_set_status_and_pace(db):
    budgets.set_budget(db, CFG, "food_and_drink", 60000); budgets.set_budget(db, CFG, "housing", 150000)
    tx(db, 2, -20000, "Cafe", cat="food_and_drink", d=date(2026, 3, 3)); tx(db, 2, 4000, "Cafe", flow="refund", cat="food_and_drink", d=date(2026, 3, 4))
    tx(db, 1, -150000, "Rent", cat="housing", d=date(2026, 3, 1)); tx(db, 2, -9900, "Zara", cat="shopping", d=date(2026, 3, 6))
    s = budgets.status(db, CFG, 2026, 3, today=date(2026, 3, 10))
    rows = {r["category"]: r for r in s["rows"]}
    assert rows["food_and_drink"]["spent"] == 16000 and rows["food_and_drink"]["pct"] == pytest.approx(26.7, abs=0.1)  # net of the refund
    assert rows["food_and_drink"]["projected"] == round(16000 * 31 / 10)  # linear pace by day 10 of 31
    assert rows["housing"]["over"] is False and rows["shopping"]["budget"] is None
    assert s["total_budget"] == 210000 and s["spent_in_budgeted"] == 166000 and s["spent_total"] == 175900
    past = budgets.status(db, CFG, 2026, 3, today=date(2026, 5, 1))
    assert {r["category"]: r["projected"] for r in past["rows"]}["food_and_drink"] == 16000  # finished month: no extrapolation


def test_budget_validation_and_removal(db):
    with pytest.raises(ValueError):
        budgets.set_budget(db, CFG, "bogus", 100)
    with pytest.raises(ValueError):
        budgets.set_budget(db, CFG, "housing", -1)
    budgets.set_budget(db, CFG, "housing", 100); budgets.set_budget(db, CFG, "housing", None)
    assert budgets.get_budgets(db) == {}


# ---- subscriptions

def test_subscriptions_cost_cadence_and_active(db):
    for m in (1, 2, 3, 4, 5, 6):
        tx(db, 2, -1599, "Netflix", cat="subscriptions_and_software", d=date(2026, m, 5), tags={"is_subscription": {"value": True, "conf": 0.9}})
    for i in range(5):
        tx(db, 2, -1000, "Gym", cat="health_and_wellness", d=date(2026, 1, 4) + timedelta(days=7 * i))
    for m in (1, 2, 3):
        tx(db, 2, -999, "Old App", d=date(2026, m, 10))
    tx(db, 2, -4500, "Random Cafe", d=date(2026, 3, 3)); tx(db, 2, -4700, "Random Cafe", d=date(2026, 4, 20))
    r = subscriptions.detect_all(db, CFG, today=date(2026, 6, 20))
    by = {s["merchant"]: s for s in r["subscriptions"]}
    assert set(by) == {"Netflix", "Gym", "Old App"}
    assert (by["Netflix"]["cadence"], by["Netflix"]["monthly_cents"], by["Netflix"]["yearly_cents"], by["Netflix"]["active"], by["Netflix"]["jev_confirmed"]) == ("monthly", 1599, 19188, True, True)
    assert by["Gym"]["cadence"] == "weekly" and by["Gym"]["monthly_cents"] == round(1000 * 52 / 12) and by["Gym"]["active"] is False
    assert by["Old App"]["active"] is False and by["Old App"]["jev_confirmed"] is False
    assert r["active_monthly_cents"] == 1599 and r["active_yearly_cents"] == 19188  # lapsed ones don't count
    assert by["Netflix"]["next_expected"] == date(2026, 6, 5) + timedelta(days=31)  # median gap between charges (31 days)


# ---- unusual

def test_unusual_ranks_and_filters(db):
    for m in range(1, 5):
        tx(db, 2, -1000, "Cafe", d=date(2026, m, 3), tags={"unusualness": {"value": 0.1, "conf": 0.9}})
    big = tx(db, 2, -30000, "Cafe", d=date(2026, 5, 3), tags={"unusualness": {"value": 1.8, "conf": 0.9}})
    tx(db, 2, -2000, "Shop", d=date(2026, 5, 4), tags={"unusualness": {"value": 1.2, "conf": 0.9}})
    tx(db, 2, -2000, "Other", flow="credit_card_payment", d=date(2026, 5, 4), tags={"unusualness": {"value": 1.9, "conf": 0.9}})
    r = unusual.unusual(db, date(2026, 1, 1), date(2026, 12, 31))
    assert [x["merchant"] for x in r] == ["Cafe", "Shop"] and r[0]["id"] == big.id
    assert r[0]["typical_cents"] == 1000 and r[0]["times_seen"] == 4 and r[0]["score"] == 1.8


# ---- overview + API

def test_overview_and_api(db):
    today = date.today()
    snap(db, 1, today, 500000); snap(db, 4, today, 100000, "manual")
    tx(db, 1, 400000, "ACME", flow="income", d=today.replace(day=1)); tx(db, 2, -25000, "Zara", d=today.replace(day=1), status="needs_review")
    budgets.set_budget(db, CFG, "shopping", 30000)
    db.add(SyncRun(trigger="schedule", started_at=datetime.now(), finished_at=datetime.now(), status="ok")); db.commit()
    o = overview.overview(db, CFG)
    assert o["net_worth"]["total"] == 600000 and o["month"]["income"] == 400000 and o["month"]["net"] == 25000
    assert o["month"]["cash_flow"] == 375000 and o["review"]["total"] == 1 and o["last_sync"]["status"] == "ok"
    assert o["budget"]["total_budget"] == 30000 and o["budget"]["spent_in_budgeted"] == 25000

    def _db(): yield db
    api_app = create_app()   # fresh app = fresh in-memory rate limiter
    api_app.dependency_overrides[deps.get_db] = _db
    api_app.dependency_overrides[deps.get_current_user_id] = lambda: 1
    try:
        c = TestClient(api_app)
        assert c.get("/api/insights/overview").status_code == 200
        assert c.put("/api/budgets/housing", json={"monthly": "1500.50"}).json()["housing"] == 150050
        assert c.put("/api/budgets/bogus", json={"monthly": "1"}).status_code == 400
        assert c.put("/api/budgets/housing", json={"monthly": None}).json() == {"shopping": 30000}
        assert c.get("/api/budgets/status").json()["total_budget"] == 30000
        m = today.strftime("%Y-%m")
        rows = c.get(f"/api/insights/transactions?month={m}&category=shopping").json()
        assert [r["merchant"] for r in rows] == ["Zara"]
        assert c.get("/api/insights/networth").json()["total"] == 600000
        assert len(c.get("/api/insights/spending?account_id=2").json()) >= 1
        assert c.get("/api/insights/cashflow").status_code == 200 and c.get("/api/insights/subscriptions").status_code == 200
        assert c.get("/api/insights/networth/series").status_code == 200 and c.get("/api/insights/unusual").status_code == 200
    finally:
        api_app.dependency_overrides.clear()


def test_overview_flags_broken_connection(db):
    db.get(Item, 1).status = "needs_relogin"; db.commit()
    snap(db, 1, date.today(), 1)
    assert overview.overview(db, CFG)["connections_needing_attention"] == [{"institution": "Chase", "status": "needs_relogin"}]
