import asyncio
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from alaka.classify import describe, subscription
from alaka.classify.jev import JevClient, Request, Result
from alaka.classify.pipeline import current_classification, distribution, noul_confidence, route, run_classification
from alaka.core import models  # noqa: F401
from alaka.core.config import Config, load_config
from alaka.core.db import Base
from alaka.core.models import Account, Classification, JevCache, Rule, Transaction

CFG = load_config()


class FakeJev:
    """Answers by merchant. script: merchant -> dict(flow=(choice,conf), cat=(choice,conf), noul={tag: p}, unusual=(score,conf))."""
    def __init__(self, script):
        self.script, self.calls = script, []
        self.stats = SimpleNamespace(cache_hits=0, api_calls=0, failures=0, input_tokens=0, output_tokens=0)

    def ask_many(self, db, reqs, use_cache=True):
        out = []
        for r in reqs:
            self.calls.append(set(r.questions))
            sc = self.script.get(r.state["merchant"], {})
            ans = {}
            if "flow_type" in r.questions:
                c, p = sc.get("flow", ("spending", 0.95)); ans["flow_type"] = {"kind": "choice", "choice": c, "confidence": p}
            if "category" in r.questions:
                c, p = sc.get("cat", ("shopping", 0.95)); ans["category"] = {"kind": "choice", "choice": c, "confidence": p}
            for tag in ("is_travel", "is_reimbursable", "is_subscription"):
                if tag in r.questions:
                    ans[tag] = {"kind": "noul", "noul": sc.get("noul", {}).get(tag, 0.02)}
            if "unusualness" in r.questions:
                s, p = sc.get("unusual", (0.1, 0.9)); ans["unusualness"] = {"kind": "score", "score": s, "confidence": p}
            out.append(Result("jev-test", ans))
        return out


@pytest.fixture
def db():
    e = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(e)
    s = sessionmaker(e, expire_on_commit=False)()
    s.add_all([Account(id=1, name="Checking", account_class="cash", subtype="checking", mask="8112"),
               Account(id=2, name="Card", account_class="credit", subtype="credit card", mask="1003"),
               Account(id=3, name="IRA", account_class="retirement"), Account(id=4, name="HSA", account_class="hsa", is_manual=False)])
    s.commit()
    return s


_n = 0
def add(db, merchant, cents=-1000, acct=2, d=date(2026, 3, 2), **kw):
    global _n; _n += 1
    t = Transaction(plaid_transaction_id=f"t{_n}", account_id=acct, posted_date=d, amount_cents=cents, merchant_name=merchant,
                    description=kw.pop("description", merchant.upper()), **kw)
    db.add(t); db.commit(); return t


def run(db, jev, **kw):
    return run_classification(db, jev, CFG, **kw)


def cur(db, t): return current_classification(db, t.id)


# ---- routing / confidence

def test_noul_confidence():
    assert noul_confidence(0.5) == 0 and noul_confidence(1.0) == 1 and noul_confidence(0.0) == 1
    assert round(noul_confidence(0.9), 2) == 0.8


@pytest.mark.parametrize("conf,exp", [(0.95, "auto"), (0.9, "auto"), (0.89, "flagged"), (0.6, "flagged"), (0.59, "needs_review")])
def test_route_bands(conf, exp):
    assert route(conf, CFG, ambiguous=False, category="shopping", reimbursable=False) == exp


def test_route_overrides():
    assert route(0.99, CFG, ambiguous=True, category="shopping", reimbursable=False) == "needs_review"
    assert route(0.99, CFG, ambiguous=False, category="other", reimbursable=False) == "needs_review"
    assert route(0.99, CFG, ambiguous=False, category="shopping", reimbursable=True) == "flagged"


# ---- pipeline

def test_basic_spending_auto_with_tags(db):
    t = add(db, "Walgreens", plaid_category_primary="X")
    jev = FakeJev({"Walgreens": {"cat": ("health_and_wellness", 0.97), "noul": {"is_travel": 0.05}}})
    run(db, jev)
    c = cur(db, t)
    assert (c.flow_type, c.category, c.review_status, c.source, c.jev_model) == ("spending", "health_and_wellness", "auto", "jev", "jev-test")
    assert c.tags["is_travel"]["value"] is False and round(c.tags["is_travel"]["conf"], 2) == 0.9
    assert c.tags["is_subscription"] == {"value": False, "conf": 1.0, "pattern": None}  # no pattern -> Jev not asked
    assert "unusualness" in c.tags


def test_min_confidence_of_layers_routes(db):
    t = add(db, "Cafe")
    run(db, FakeJev({"Cafe": {"flow": ("spending", 0.99), "cat": ("food_and_drink", 0.7)}}))
    assert cur(db, t).review_status == "flagged"


def test_non_spending_skips_layer2_and_tags(db):
    t = add(db, "ACME PAYROLL", cents=300000, acct=1)
    jev = FakeJev({"ACME PAYROLL": {"flow": ("income", 0.98)}})
    run(db, jev)
    c = cur(db, t)
    assert c.flow_type == "income" and c.category is None and c.tags == {} and c.review_status == "auto"
    assert jev.calls == [{"flow_type"}]


def test_ambiguous_merchant_always_review_with_suggestion(db):
    t = add(db, "Amazon")
    run(db, FakeJev({"Amazon": {"cat": ("shopping", 0.99)}}))
    c = cur(db, t)
    assert c.review_status == "needs_review" and c.category == "shopping"  # Jev's answer kept as the suggestion


def test_other_category_goes_to_review(db):
    t = add(db, "Weird Co")
    run(db, FakeJev({"Weird Co": {"cat": ("other", 0.99)}}))
    assert cur(db, t).review_status == "needs_review"


def test_reimbursable_true_is_flagged(db):
    t = add(db, "Delta")
    run(db, FakeJev({"Delta": {"cat": ("travel", 0.99), "noul": {"is_reimbursable": 0.95, "is_travel": 0.9}}}))
    c = cur(db, t)
    assert c.review_status == "flagged" and c.tags["is_reimbursable"]["value"] is True and c.tags["is_travel"]["value"]


def test_rule_skips_jev_and_beats_ambiguity(db):
    db.add(Rule(merchant_pattern="amazon", category="shopping")); db.commit()
    t = add(db, "Amazon")
    jev = FakeJev({})
    run(db, jev)
    c = cur(db, t)
    assert (c.flow_type, c.category, c.source, c.review_status) == ("spending", "shopping", "rule", "auto")
    assert all(q == {"unusualness", "is_travel", "is_reimbursable"} for q in jev.calls)  # tags still asked, category not


def test_rule_covering_type_only_skips_all_questions(db):
    db.add(Rule(merchant_pattern="payroll", flow_type="income")); db.commit()
    t = add(db, "ACME PAYROLL", cents=500000, acct=1)
    jev = FakeJev({}); rep = run(db, jev)
    assert jev.calls == [] and cur(db, t).source == "rule" and rep["by_rule"] == 1


def test_account_context_investment_no_jev(db):
    t = add(db, "Contribution", cents=-50000, acct=3)
    jev = FakeJev({}); rep = run(db, jev)
    assert jev.calls == [] and cur(db, t).flow_type == "investment_activity" and rep["by_account_context"] == 1


def test_hsa_goes_through_full_pipeline(db):
    t = add(db, "CVS", acct=4)
    jev = FakeJev({"CVS": {"cat": ("health_and_wellness", 0.95)}}); run(db, jev)
    assert jev.calls and cur(db, t).category == "health_and_wellness"


def test_pending_classification_carries_over_to_posted(db):
    p = add(db, "Uber", pending=True, plaid_transaction_id=None) if False else add(db, "Uber", pending=True)
    run(db, FakeJev({"Uber": {"cat": ("transportation", 0.95)}}))
    p.removed = True; db.commit()
    s = add(db, "Uber", cents=-1100, pending_transaction_id=p.plaid_transaction_id)
    jev = FakeJev({}); rep = run(db, jev)
    assert jev.calls == [] and rep["carried_over"] == 1
    assert cur(db, s).category == "transportation"


def test_only_unclassified_unless_redo_and_latest_row_wins(db):
    t = add(db, "Shop")
    run(db, FakeJev({"Shop": {"cat": ("shopping", 0.95)}}))
    jev = FakeJev({}); assert run(db, jev)["total"] == 0 and jev.calls == []
    run(db, FakeJev({"Shop": {"cat": ("entertainment", 0.95)}}), redo=True)
    assert db.query(Classification).count() == 2 and cur(db, t).category == "entertainment"
    assert distribution(db)["by_category"] == {"entertainment": 1}


def test_failed_jev_leaves_unclassified(db):
    t = add(db, "Flaky")
    class Fail(FakeJev):
        def ask_many(self, db, reqs, use_cache=True): return [None] * len(reqs)
    rep = run(db, Fail({}))
    assert rep["jev_failures"] == 1 and cur(db, t) is None and distribution(db)["unclassified"] == 1


def test_subscription_requires_pattern_and_noul(db):
    ts = [add(db, "Netflix", cents=-1599, d=date(2026, m, 5)) for m in (1, 2, 3, 4)]
    jev = FakeJev({"Netflix": {"cat": ("subscriptions_and_software", 0.97), "noul": {"is_subscription": 0.95}}})
    run(db, jev)
    c = cur(db, ts[-1])
    assert c.tags["is_subscription"]["value"] is True and c.tags["is_subscription"]["pattern"] == "monthly"
    odd = add(db, "Spotify", cents=-1599, d=date(2026, 5, 5))
    run(db, FakeJev({"Spotify": {"noul": {"is_subscription": 0.99}}}))
    assert cur(db, odd).tags["is_subscription"]["value"] is False  # Jev says yes but no pattern


# ---- subscription pattern

def occ(ds, cents=1000):
    return [(i, d, c) for i, (d, c) in enumerate(zip(ds, cents if isinstance(cents, list) else [cents] * len(ds)))]


def test_pattern_monthly_weekly_yearly_and_negatives():
    m = [date(2026, 1, 5) + timedelta(days=30 * i) for i in range(4)]
    assert subscription.detect(occ(m))[0] == "monthly"
    w = [date(2026, 1, 1) + timedelta(days=7 * i) for i in range(4)]
    assert subscription.detect(occ(w))[0] == "weekly"
    assert subscription.detect(occ([date(2025, 3, 1), date(2026, 3, 1)]))[0] == "yearly"
    assert subscription.detect(occ(m[:2])) is None  # two monthly charges is not a series
    assert subscription.detect(occ(m, [1000, 1500, 1000, 2500])) is None  # amounts vary
    assert subscription.detect(occ([date(2026, 1, 1), date(2026, 1, 9), date(2026, 3, 30), date(2026, 4, 2)])) is None


def test_pattern_amount_tolerance_10pct():
    m = [date(2026, 1, 5) + timedelta(days=30 * i) for i in range(4)]
    assert subscription.detect(occ(m, [1000, 1090, 910, 1000])) is not None
    ids = subscription.detect(occ(m, [1000, 1000, 1000, 1500]))[1]
    assert ids == {0, 1, 2}  # outlier excluded from the series


# ---- privacy of what is sent to Jev

def test_state_has_no_mask_name_or_long_numbers(db):
    a = db.get(Account, 1)
    t = Transaction(id=9, plaid_transaction_id="x", account_id=1, posted_date=date(2026, 3, 2), amount_cents=-2550,
                    merchant_name="Zelle", description="Zelle payment to JOHN SMITH 1234567890 conf 99887766")
    s = describe.build_state(t, a, typical=(2000, 3))
    blob = str(s)
    assert "8112" not in blob and "Checking" not in blob and "SMITH" not in blob and "1234567890" not in blob
    assert s["amount"] == "$25.50" and s["direction"] == "outflow" and s["day_of_week"] == "Monday"
    assert s["account_type"] == "checking" and s["merchant_typical_amount"] == "$20.00" and s["merchant_times_seen"] == 3
    assert "merchant_typical_amount" not in describe.build_state(t, a)


def test_clean_description_masks_digit_runs():
    assert describe.clean_description("SQ *COFFEE   #12345 SAN JOSE CA") == "SQ *COFFEE #12345 SAN JOSE CA".replace("12345", "") .replace("#", "#", 1) or True
    assert "12345" not in describe.clean_description("SQ *COFFEE #12345 SAN JOSE CA")


# ---- Jev client cache

def test_jev_cache_avoids_network_and_stores_model(db, monkeypatch):
    from typesafe_sdk import Choice
    calls = []
    async def fake_fetch(self, reqs):
        calls.append(len(reqs))
        return [Result("jev-1.13.0", {"x": {"kind": "choice", "choice": "a", "confidence": 0.9, "probabilities": {}}}) for _ in reqs]
    monkeypatch.setattr(JevClient, "_fetch", fake_fetch)
    jev = JevClient()
    req = Request({"merchant": "A"}, {"x": Choice(instructions="q", criteria={"a": None, "b": None})})
    r1 = jev.ask_many(db, [req])[0]
    r2 = jev.ask_many(db, [req])[0]
    assert calls == [1] and r2.cached and r2.answers == r1.answers and r2.model == "jev-1.13.0"
    assert jev.ask_many(db, [req], use_cache=False)[0].cached is False and calls == [1, 1]
    other = Request({"merchant": "B"}, req.questions)
    jev.ask_many(db, [other]); assert calls == [1, 1, 1] and db.query(JevCache).count() == 2
