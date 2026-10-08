from datetime import date, timedelta

import pytest
from tests.conftest import fresh_engine
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from typer.testing import CliRunner

from alaka.api import deps
from alaka.api.main import create_app
from alaka.classify.pipeline import current_classification
from alaka.classify.plaid_map import baseline
from alaka.core import models  # noqa: F401
from alaka.core.config import load_config
from alaka.core.db import Base
from alaka.core.models import Account, Classification, Link, Rule, Transaction
from alaka.review import accuracy, service

CFG = load_config()
_n = 0


@pytest.fixture
def db():
    e = fresh_engine()
    Base.metadata.create_all(e)
    s = sessionmaker(e, expire_on_commit=False)()
    s.add_all([Account(id=1, name="Checking", account_class="cash", mask="1"), Account(id=2, name="Card", account_class="credit", mask="2")])
    s.commit()
    s.bind_engine = e
    return s


def tx(db, merchant, cents=-1000, acct=2, d=date(2026, 3, 2), flow="spending", cat="shopping", status="needs_review", source="jev",
       fconf=0.95, cconf=0.9, plaid=("GENERAL_MERCHANDISE", "GENERAL_MERCHANDISE_SUPERSTORES"), **kw):
    global _n; _n += 1
    t = Transaction(plaid_transaction_id=f"r{_n}", account_id=acct, posted_date=d, amount_cents=cents, merchant_name=merchant,
                    description=kw.pop("description", merchant.upper()), plaid_category_primary=plaid[0], plaid_category_detailed=plaid[1], **kw)
    db.add(t); db.flush()
    db.add(Classification(transaction_id=t.id, flow_type=flow, flow_type_conf=fconf, category=cat if flow == "spending" else None,
                          category_conf=cconf if flow == "spending" else None, tags={}, source=source, review_status=status, jev_model="jev-x"))
    db.commit()
    return t


def cur(db, t): return current_classification(db, t.id)


# ---- queue

def test_queue_order_and_count(db):
    a = tx(db, "A", status="flagged", d=date(2026, 3, 5)); b = tx(db, "B", status="needs_review", d=date(2026, 3, 1))
    c = tx(db, "C", status="needs_review", d=date(2026, 3, 4)); tx(db, "D", status="auto"); tx(db, "P", status="needs_review", pending=True)
    assert [i.tx.id for i in service.queue(db)] == [c.id, b.id, a.id]  # needs_review first, newest first
    assert service.count(db) == {"needs_review": 2, "flagged": 1, "total": 3}


def test_confirming_removes_from_queue(db):
    t = tx(db, "A")
    service.accept(db, t.id)
    assert service.count(db)["total"] == 0 and cur(db, t).review_status == "confirmed" and cur(db, t).source == "user"


# ---- accept / correct

def test_accept_creates_label_with_same_answer_and_provenance(db):
    t = tx(db, "Walmart", cat="shopping")
    row = service.accept(db, t.id, labeled_by="assistant")
    assert (row.flow_type, row.category, row.source, row.labeled_by, row.review_status) == ("spending", "shopping", "user", "assistant", "confirmed")


def test_accept_spending_without_category_refused(db):
    t = tx(db, "X", cat=None)
    with pytest.raises(ValueError):
        service.accept(db, t.id)


def test_correct_category_and_validation(db):
    t = tx(db, "Sunglass Hut", cat="health_and_wellness")
    service.correct(db, CFG, t.id, category="shopping")
    assert cur(db, t).category == "shopping" and cur(db, t).labeled_by == "ananth"
    with pytest.raises(ValueError):
        service.correct(db, CFG, t.id, category="nonsense")
    with pytest.raises(ValueError):
        service.correct(db, CFG, t.id, flow_type="bogus")


def test_correct_to_non_spending_drops_category_and_tags(db):
    t = tx(db, "Zelle", cat="cash_and_p2p")
    service.correct(db, CFG, t.id, flow_type="internal_transfer")
    c = cur(db, t)
    assert c.flow_type == "internal_transfer" and c.category is None and c.tags == {}


def test_correct_tag_only_keeps_answer_and_confirms_links(db):
    t = tx(db, "Delta", cat="travel"); u = tx(db, "Other")
    db.add(Link(kind="refund", from_transaction_id=t.id, to_transaction_id=u.id)); db.commit()
    service.correct(db, CFG, t.id, tags={"is_reimbursable": True})
    assert cur(db, t).tags["is_reimbursable"]["value"] is True and cur(db, t).category == "travel"
    assert db.query(Link).one().confirmed is True


def test_correcting_a_match_removes_its_link_and_rematches(db):
    out = tx(db, "Payment to card", cents=-10000, acct=1, flow="credit_card_payment", status="auto", plaid=("LOAN_PAYMENTS", "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT"))
    inn = tx(db, "Payment Thank You", cents=10000, acct=2, flow="income", status="auto", plaid=("LOAN_PAYMENTS", "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT"))
    from alaka.flows.matching import run_matching
    run_matching(db, CFG)
    assert db.query(Link).count() == 1
    service.correct(db, CFG, out.id, flow_type="spending", category="other")  # user says it's actually spending
    assert db.query(Link).count() == 0
    assert cur(db, out).flow_type == "spending" and cur(db, out).source == "user"
    c = cur(db, inn)  # the orphaned counterpart now needs a human
    assert c.review_status == "needs_review" and c.flow_type == "credit_card_payment"


# ---- rules

def test_always_apply_creates_rule_and_updates_existing_unconfirmed(db):
    a = tx(db, "Equinoxx", cat="shopping", status="flagged"); b = tx(db, "Equinoxx", cat="shopping", status="auto", d=date(2026, 4, 2))
    done = tx(db, "Equinoxx", cat="travel", status="confirmed", source="user", d=date(2026, 5, 2))
    other = tx(db, "Starbucks", cat="food_and_drink", status="auto")
    _, rule = service.correct(db, CFG, a.id, category="health_and_wellness", always=True)
    assert rule.merchant_pattern == "Equinoxx" and rule.category == "health_and_wellness" and rule.flow_type is None
    assert cur(db, a).source == "user"
    assert (cur(db, b).category, cur(db, b).source, cur(db, b).review_status) == ("health_and_wellness", "rule", "auto")
    assert cur(db, done).category == "travel" and cur(db, done).source == "user"  # confirmed labels untouched
    assert cur(db, other).category == "food_and_drink"


def test_rule_for_non_spending_type(db):
    a = tx(db, "ACME PAYROLL", cents=300000, acct=1, flow="spending", cat="other")
    _, rule = service.correct(db, CFG, a.id, flow_type="income", always=True)
    assert rule.flow_type == "income" and rule.category is None


def test_no_rule_when_answer_unchanged(db):
    t = tx(db, "Target")
    _, rule = service.correct(db, CFG, t.id, category="shopping", always=True)
    assert rule is None and db.query(Rule).count() == 0


# ---- audit

def test_audit_sample_only_unreviewed_auto_jev(db):
    autos = [tx(db, f"M{i}", status="auto") for i in range(5)]
    tx(db, "Flag", status="flagged"); tx(db, "Rule", status="auto", source="rule"); tx(db, "Done", status="confirmed", source="user")
    got = service.audit_sample(db, 3, seed=1)
    assert len(got) == 3 and {i.tx.id for i in got} <= {t.id for t in autos}


# ---- accuracy

def label(db, t, flow="spending", cat="shopping", by="ananth"):
    service.correct(db, CFG, t.id, flow_type=flow, category=cat, labeled_by=by) if (flow, cat) != (cur(db, t).flow_type, cur(db, t).category) \
        else service.accept(db, t.id, labeled_by=by)


def test_baseline_mapping():
    assert baseline("FOOD_AND_DRINK", "FOOD_AND_DRINK_GROCERIES", -100) == ("spending", "food_and_drink")
    assert baseline("TRANSFER_OUT", "TRANSFER_OUT_ACCOUNT_TRANSFER", -100) == ("internal_transfer", None)
    assert baseline("LOAN_PAYMENTS", "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT", -100) == ("credit_card_payment", None)
    assert baseline("INCOME", "INCOME_SALARY", 100) == ("income", None)
    assert baseline("GENERAL_SERVICES", "GENERAL_SERVICES_EDUCATION", -100) == ("spending", "education")
    assert baseline(None, None, -100) == (None, None)


def test_accuracy_bands_and_baseline(db):
    # high-confidence Jev: right; mid: wrong category; low: wrong flow
    right = tx(db, "Right", cat="shopping", fconf=0.97, cconf=0.97)
    midwrong = tx(db, "MidWrong", cat="travel", fconf=0.8, cconf=0.7, plaid=("TRAVEL", "TRAVEL_FLIGHTS"))
    lowflow = tx(db, "LowFlow", flow="income", fconf=0.5, plaid=("GENERAL_MERCHANDISE", "GENERAL_MERCHANDISE_SUPERSTORES"))
    label(db, right); label(db, midwrong, cat="entertainment"); label(db, lowflow, flow="spending", cat="shopping")
    a = accuracy.accuracy(db)
    assert a["labeled"] == 3
    l1 = a["jev_layer1"]
    assert (l1[">=0.9"]["n"], l1[">=0.9"]["correct"]) == (1, 1) and (l1["0.6-0.9"]["n"], l1["0.6-0.9"]["correct"]) == (1, 1)
    assert (l1["<0.6"]["n"], l1["<0.6"]["correct"]) == (1, 0) and l1["all"]["n"] == 3
    l2 = a["jev_layer2"]  # only items where Jev AND the label say spending
    assert (l2[">=0.9"]["correct"], l2["0.6-0.9"]["n"], l2["0.6-0.9"]["correct"]) == (1, 1, 0) and l2["all"]["n"] == 2
    pb = a["plaid_baseline"]
    assert pb["layer1_same_items"] == {"n": 3, "correct": 3, "accuracy": 1.0}  # Plaid says spending for all three; labels agree
    assert pb["layer2_same_items"]["n"] == 2 and pb["layer2_same_items"]["correct"] == 1  # Right ok (shopping); MidWrong plaid=travel != entertainment


def test_accuracy_ignores_rule_rows_and_filters_by_labeler(db):
    t = tx(db, "A", cat="shopping", fconf=0.95, cconf=0.95); u = tx(db, "B", cat="shopping", fconf=0.95, cconf=0.95)
    label(db, t, by="ananth"); label(db, u, by="assistant")
    assert accuracy.accuracy(db)["labeled"] == 2
    assert accuracy.accuracy(db, "assistant")["labeled"] == 1 and accuracy.accuracy(db, "ananth")["jev_layer1"]["all"]["n"] == 1


def test_handling_over_time(db):
    tx(db, "J", status="auto", d=date(2026, 3, 1)); tx(db, "R", status="auto", source="rule", d=date(2026, 3, 2))
    c = tx(db, "U", d=date(2026, 4, 1)); service.accept(db, c.id)
    d = tx(db, "V", d=date(2026, 4, 2)); service.accept(db, d.id, labeled_by="assistant")
    assert accuracy.handling_over_time(db) == [{"month": "2026-03", "rule": 1, "jev": 1, "ananth": 0, "assistant": 0},
                                              {"month": "2026-04", "rule": 0, "jev": 0, "ananth": 1, "assistant": 1}]


# ---- API + CLI

def test_api_flow(db):
    t = tx(db, "Target", cat="shopping", status="needs_review")
    def _db(): yield db
    api_app = create_app()   # fresh app = fresh in-memory rate limiter
    api_app.dependency_overrides[deps.get_db] = _db
    api_app.dependency_overrides[deps.get_current_user_id] = lambda: 1
    try:
        c = TestClient(api_app)
        assert c.get("/api/review/count").json()["total"] == 1
        q = c.get("/api/review/queue").json()
        assert q[0]["merchant"] == "Target" and q[0]["always_ask_merchant"] is True and q[0]["suggestion"]["category"] == "shopping"
        assert c.post(f"/api/review/{t.id}/correct", json={"category": "bogus"}).status_code == 400
        r = c.post(f"/api/review/{t.id}/correct", json={"category": "housing", "always": True}).json()
        assert r["rule_created"] == "Target" and r["remaining"] == 0
        assert c.get("/api/accuracy").json()["labeled"] == 1
        assert "spending" in c.get("/api/review/options").json()["flow_types"]
    finally:
        api_app.dependency_overrides.clear()


def test_cli_review_accept_correct_skip(db, monkeypatch):
    a = tx(db, "Alpha", cat="shopping"); b = tx(db, "Beta", cat="shopping", d=date(2026, 3, 1)); c = tx(db, "Gamma", cat="shopping", d=date(2026, 2, 1))
    from contextlib import contextmanager
    import alaka.core.db as coredb
    @contextmanager
    def fake_scope(engine=None):
        yield db
    monkeypatch.setattr(coredb, "session_scope", fake_scope)
    from alaka.cli import app
    cats = list(CFG.categories)
    # Alpha: accept; Beta: correct -> flow keep (Enter), category = number for 'travel', always=n; Gamma: skip
    inp = f"y\nn\n\n{cats.index('travel') + 1}\nn\ns\n"
    res = CliRunner().invoke(app, ["review"], input=inp)
    assert res.exit_code == 0, res.output
    assert cur(db, a).review_status == "confirmed" and cur(db, a).category == "shopping"
    assert cur(db, b).category == "travel" and cur(db, b).source == "user"
    assert cur(db, c).review_status == "needs_review"
    assert "Remaining: 1" in res.output
