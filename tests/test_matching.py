from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from alaka.classify.pipeline import current_classification
from alaka.core import models  # noqa: F401
from alaka.core.config import load_config
from alaka.core.db import Base
from alaka.core.models import (Account, BalanceSnapshot, Classification, InvestmentTransaction, Link, Transaction)
from alaka.flows import matching
from alaka.flows.matching import name_similarity, run_matching
from alaka.insights import spending

CFG = load_config()
D = date(2026, 3, 10)
_n = 0


@pytest.fixture
def db():
    e = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(e)
    s = sessionmaker(e, expire_on_commit=False)()
    s.add_all([Account(id=1, name="Checking", account_class="cash", mask="1"), Account(id=2, name="Card", account_class="credit", mask="2"),
               Account(id=3, name="Card2", account_class="credit", mask="3"), Account(id=4, name="Savings", account_class="cash", mask="4"),
               Account(id=5, name="Brokerage", account_class="investment", mask="5")])
    s.commit()
    return s


def tx(db, acct, cents, merchant, flow="spending", cat="shopping", d=D, desc=None, status="auto", source="jev", tags=None, **kw):
    global _n; _n += 1
    t = Transaction(plaid_transaction_id=f"t{_n}", account_id=acct, posted_date=d, amount_cents=cents, merchant_name=merchant,
                    description=desc or merchant, **kw)
    db.add(t); db.flush()
    db.add(Classification(transaction_id=t.id, flow_type=flow, flow_type_conf=0.9, category=cat if flow == "spending" else None,
                          tags=tags or {}, source=source, review_status=status))
    db.commit()
    return t


def cur(db, t): return current_classification(db, t.id)
def match(db): return run_matching(db, CFG)


# ---- card payments

def test_card_payment_pair_overrides_jev(db):
    out = tx(db, 1, -44672, "Payment to Chase card ending in 8528", flow="credit_card_payment", plaid_category_detailed="LOAN_PAYMENTS_CREDIT_CARD_PAYMENT")
    inn = tx(db, 2, 44672, "Payment Thank You-Mobile", flow="income", d=D + timedelta(days=2), plaid_category_detailed="LOAN_PAYMENTS_CREDIT_CARD_PAYMENT")
    rep = match(db)
    assert rep["card_payments_matched"] == 1
    for t in (out, inn):
        c = cur(db, t)
        assert (c.flow_type, c.review_status, c.source) == ("credit_card_payment", "auto", "match") and c.category is None
    assert db.query(Link).filter_by(kind="card_payment").one().from_transaction_id == out.id


def test_card_payment_window_amount_and_signal(db):
    tx(db, 1, -10000, "Payment to card", flow="credit_card_payment")
    tx(db, 2, 10000, "Payment Thank You", flow="income", d=D + timedelta(days=6))  # 6 days: outside window
    tx(db, 1, -5000, "Some Merchant", flow="spending", d=D)  # no payment signal
    tx(db, 2, 5000, "Some Merchant Refund", flow="refund", d=D)
    assert match(db)["card_payments_matched"] == 0


def test_card_payment_closest_date_wins_one_to_one(db):
    o1 = tx(db, 1, -30000, "Payment to card", flow="credit_card_payment", d=D)
    o2 = tx(db, 1, -30000, "Payment to card", flow="credit_card_payment", d=D + timedelta(days=4))
    i = tx(db, 2, 30000, "Payment Thank You", flow="income", d=D + timedelta(days=4))
    match(db)
    l = db.query(Link).filter_by(kind="card_payment").one()
    assert (l.from_transaction_id, l.to_transaction_id) == (o2.id, i.id)
    assert cur(db, o1).review_status == "needs_review"  # the unmatched one goes to review


def test_unmatched_card_credit_never_stays_income(db):
    t = tx(db, 2, 103694, "ONLINE PAYMENT - THANK YOU", flow="income", plaid_category_detailed="LOAN_PAYMENTS_CREDIT_CARD_PAYMENT")
    match(db)
    c = cur(db, t)
    assert c.flow_type == "credit_card_payment" and c.review_status == "needs_review" and "unlinked" in c.review_reason


# ---- transfers

def test_transfer_between_own_accounts(db):
    a = tx(db, 1, -50000, "Transfer to savings", flow="internal_transfer", plaid_category_primary="TRANSFER_OUT")
    b = tx(db, 4, 50000, "Transfer from checking", flow="internal_transfer", d=D + timedelta(days=1), plaid_category_primary="TRANSFER_IN")
    assert match(db)["transfers_matched"] == 1
    assert cur(db, a).flow_type == cur(db, b).flow_type == "internal_transfer" and cur(db, a).review_status == "auto"


def test_transfer_to_schwab_matches_investment_transaction(db):
    a = tx(db, 1, -1250000, "SCHWAB BROKERAGE MONEYLINK", flow="internal_transfer", status="flagged")
    db.add(InvestmentTransaction(plaid_investment_transaction_id="i1", account_id=5, date=D + timedelta(days=1), type="transfer",
                                 subtype="transfer", amount_cents=1250000, payload={}))
    db.commit()
    rep = match(db)
    assert rep["transfers_matched_to_investment_account"] == 1
    l = db.query(Link).filter_by(kind="transfer").one()
    assert l.to_transaction_id is None and l.to_investment_transaction_id is not None
    assert cur(db, a).review_status == "auto"


def test_unmatched_transfer_goes_to_review_not_spending(db):
    t = tx(db, 1, -250100, "Wealthfront EDI PYMNTS", flow="internal_transfer", status="auto")
    z = tx(db, 1, -4975, "Zelle payment", flow="spending", status="auto", plaid_category_primary="TRANSFER_OUT")
    match(db)
    assert cur(db, t).review_status == "needs_review" and "counterpart" in cur(db, t).review_reason
    assert cur(db, z).review_status == "needs_review" and cur(db, z).flow_type == "spending"


# ---- refunds

def test_refund_links_inherits_category_and_fuzzy_name(db):
    charge = tx(db, 2, -16009, "Le Quinta Inn", cat="travel", d=date(2026, 7, 19))
    refund = tx(db, 2, 7500, "LAQUINTA INN DURHAM", flow="refund", d=date(2026, 7, 20))
    assert match(db)["refunds_linked"] == 1
    c = cur(db, refund)
    assert c.flow_type == "refund" and c.category == "travel"
    assert c.review_status == "flagged"  # fuzzy merchant name: linked, but the user confirms
    assert db.query(Link).filter_by(kind="refund").one().to_transaction_id == charge.id


@pytest.mark.parametrize("amount,gap,expect", [(20000, 5, 0), (5000, 91, 0), (5000, 90, 1)])
def test_refund_limits(db, amount, gap, expect):
    tx(db, 2, -10000, "Zara", d=D)
    tx(db, 2, amount, "Zara", flow="refund", d=D + timedelta(days=gap))
    rep = match(db)
    assert rep["refunds_linked"] == expect and rep["refunds_unmatched"] == 1 - expect


def test_refund_cumulative_cannot_exceed_original(db):
    tx(db, 2, -10000, "Zara")
    r1 = tx(db, 2, 6000, "Zara", flow="refund", d=D + timedelta(days=1))
    r2 = tx(db, 2, 6000, "Zara", flow="refund", d=D + timedelta(days=2))
    assert match(db)["refunds_linked"] == 1 and cur(db, r2).review_status == "needs_review"


def test_ambiguous_original_is_flagged_not_auto(db):
    tx(db, 2, -4664, "Walmart", d=date(2026, 1, 15)); tx(db, 2, -37160, "Walmart", d=date(2026, 1, 12))
    r = tx(db, 2, 2280, "Walmart", flow="refund", d=date(2026, 1, 20))
    match(db)
    assert cur(db, r).review_status == "flagged" and "several" in cur(db, r).review_reason


def test_exact_amount_match_among_many_is_auto(db):
    tx(db, 2, -4664, "Walmart", d=date(2026, 1, 15)); tx(db, 2, -2280, "Walmart", d=date(2026, 1, 12))
    r = tx(db, 2, 2280, "Walmart", flow="refund", d=date(2026, 1, 20))
    match(db)
    assert cur(db, r).review_status == "auto"


def test_cashback_redemption_matches_same_amount_charge(db):
    tx(db, 2, -1628, "Amazon", d=D)
    c = tx(db, 2, 1628, "Redeem Cash Back at Amazon.com Credit", flow="income", status="needs_review", d=D)
    match(db)
    assert cur(db, c).flow_type == "refund" and cur(db, c).review_status == "auto"


def test_name_similarity():
    mk = lambda m, d: Transaction(merchant_name=m, description=d)
    assert name_similarity(mk("Walmart", "x"), mk("Walmart", "WALMART.COM 800 BENTONVILLE AR")) == 1.0
    assert name_similarity(mk("Le Quinta Inn", ""), mk(None, "LAQUINTA INN DURHAM")) >= 0.6
    assert name_similarity(mk("Target", ""), mk("Zipcar", "")) < 0.6


# ---- reimbursements

def reimb(db, amount, desc="BLEE, INC. BREX REIMB PPD ID: 1", d=date(2026, 5, 8)):
    return tx(db, 1, amount, "BLEE", flow="reimbursement", desc=desc, d=d)


def test_reimbursement_pattern_and_employer_trust(db):
    a = reimb(db, 9775)
    b = reimb(db, 5000, desc="ACME BREX REIMB")  # pattern but no employer name
    match(db)
    assert cur(db, a).flow_type == "reimbursement" and cur(db, a).review_status == "needs_review"  # nothing tagged to link
    assert "Brex" not in (cur(db, b).review_reason or "") and cur(db, b).review_status == "needs_review"
    assert "employer" in cur(db, b).review_reason


def test_reimbursement_links_unique_tagged_subset(db):
    e1 = tx(db, 2, -25520, "Chase Travel", cat="travel", d=date(2026, 3, 22), tags={"is_reimbursable": {"value": True, "conf": 0.9}})
    e2 = tx(db, 2, -2181, "Burger", d=date(2026, 3, 29), tags={"is_reimbursable": {"value": True, "conf": 0.9}})
    tx(db, 2, -1000, "Coffee", d=date(2026, 3, 30))  # untagged: ignored
    r = reimb(db, 27701)
    rep = match(db)
    assert rep["reimbursements_linked_to_expenses"] == 1
    assert {l.to_transaction_id for l in db.query(Link).filter_by(kind="reimbursement")} == {e1.id, e2.id}
    assert cur(db, r).review_status == "auto"


def test_reimbursement_ambiguous_subset_not_guessed(db):
    flag = {"is_reimbursable": {"value": True, "conf": 0.9}}
    tx(db, 2, -5000, "A", d=date(2026, 4, 1), tags=flag); tx(db, 2, -4000, "B", d=date(2026, 4, 2), tags=flag)
    tx(db, 2, -3000, "C", d=date(2026, 4, 3), tags=flag); tx(db, 2, -6000, "D", d=date(2026, 4, 4), tags=flag)  # 5+4 == 6+3
    r = reimb(db, 9000, d=date(2026, 4, 20))
    assert match(db)["reimbursements_linked_to_expenses"] == 0 and cur(db, r).review_status == "needs_review"


def test_reimbursement_candidates_for_user(db):
    tx(db, 2, -25520, "Chase Travel", cat="travel", d=date(2026, 3, 22)); tx(db, 2, -2181, "Burger", d=date(2026, 3, 29))
    r = reimb(db, 27701)
    c = matching.reimbursement_candidates(db, r)
    assert len(c) == 1 and sorted(t.merchant_name for t in c[0]) == ["Burger", "Chase Travel"]


# ---- re-run safety

def test_idempotent_revert_and_user_final(db):
    out = tx(db, 1, -10000, "Payment to card", flow="credit_card_payment")
    inn = tx(db, 2, 10000, "Payment Thank You", flow="income")
    match(db)
    n = db.query(Classification).count()
    rep = match(db)
    assert rep["classification_rows_written"] == 0 and db.query(Classification).count() == n
    db.delete(db.query(Link).first()); db.delete(out); db.query(Classification).filter_by(transaction_id=out.id).delete(); db.commit()
    rep = match(db)  # counterpart vanished: inn reverts to its pre-match answer, then goes to review as unmatched
    assert cur(db, inn).flow_type == "credit_card_payment" or cur(db, inn).flow_type == "income"
    # user-confirmed answers are never overridden
    u = tx(db, 2, 7777, "Payment Thank You", flow="income", source="user", status="confirmed")
    tx(db, 1, -7777, "Payment to card", flow="credit_card_payment")
    match(db)
    assert cur(db, u).flow_type == "income" and cur(db, u).source == "user"


# ---- spending math

def test_spending_summary_gross_net_and_exclusions(db):
    tx(db, 2, -10000, "Zara", cat="shopping"); tx(db, 2, -5000, "Cafe", cat="food_and_drink")
    tx(db, 2, 3000, "Zara", flow="refund"); tx(db, 1, 400000, "ACME PAYROLL", flow="income")
    tx(db, 1, -20000, "Payment to card", flow="credit_card_payment"); tx(db, 1, -50000, "SCHWAB", flow="internal_transfer")
    tx(db, 1, 9000, "BLEE BREX REIMB", flow="reimbursement", desc="BLEE BREX REIMB")
    tx(db, 2, -999, "Pending thing", pending=True)
    match(db)
    s = spending.spending_summary(db, date(2026, 3, 1), date(2026, 3, 31))
    assert (s["gross"], s["refunds"], s["net"], s["reimbursements"], s["net_of_reimbursements"]) == (15000, 3000, 12000, 9000, 3000)
    assert s["by_category"]["shopping"]["net"] == 7000 and s["by_category"]["food_and_drink"]["gross"] == 5000
    assert s["reimbursements_unallocated"] == 9000
    assert spending.spending_summary(db, date(2026, 3, 1), date(2026, 3, 31), include_pending=True)["gross"] == 15999


def test_reconcile_derived_balances_and_buckets(db):
    db.add(BalanceSnapshot(account_id=2, date=date(2026, 4, 1), current_cents=-30000, source="plaid")); db.commit()
    tx(db, 2, -20000, "Zara", d=date(2026, 3, 5)); tx(db, 2, 5000, "Payment Thank You", flow="credit_card_payment", d=date(2026, 3, 20))
    tx(db, 2, -15000, "April thing", d=date(2026, 3, 31) + timedelta(days=1))  # after the period
    r = spending.reconcile_account(db, 2, date(2026, 3, 1), date(2026, 3, 31))
    assert r["buckets"]["spending"]["out"] == -20000 and r["buckets"]["credit_card_payment"]["in"] == 5000
    assert r["net"] == -15000 and r["closing_balance"] == -15000 and r["opening_balance"] == 0  # -300 now, -150 spent after


def test_user_confirmed_charge_is_still_a_refund_original(db):
    charge = tx(db, 2, -20749, "Sunglass Hut", cat="shopping", source="user", status="confirmed")
    refund = tx(db, 2, 20749, "SUNGLASS HUT 3070", flow="refund", d=D + timedelta(days=3))
    assert match(db)["refunds_linked"] == 1
    assert cur(db, refund).category == "shopping" and cur(db, charge).source == "user"


def test_confirmed_refund_link_counts_against_original(db):
    charge = tx(db, 2, -10000, "Zara")
    r1 = tx(db, 2, 6000, "Zara", flow="refund", d=D + timedelta(days=1), source="user", status="confirmed")
    db.add(Link(kind="refund", from_transaction_id=r1.id, to_transaction_id=charge.id, confirmed=True, source="user")); db.commit()
    r2 = tx(db, 2, 6000, "Zara", flow="refund", d=D + timedelta(days=2))
    assert match(db)["refunds_linked"] == 0 and cur(db, r2).review_status == "needs_review"  # only $40 of the charge is left
