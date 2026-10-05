"""Spending math and statement reconciliation.

Definitions (all cents, Alaka sign convention: negative = money out):
  gross spending      = sum of money out classified `spending`
  refunds             = money in classified `refund` (reduces spending; attributed to the original charge's category)
  net of refunds      = gross - refunds
  reimbursements      = money in classified `reimbursement`
  net of reimbursed   = net of refunds - reimbursements   (cash basis: counted in the month received)
Never counted as spending or income: credit_card_payment, internal_transfer, investment_activity.
Investment-account activity is never in cash flow.
"""
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.core.models import Account, BalanceSnapshot, Classification, Link, Transaction

UNATTRIBUTED = "(unattributed)"


def _latest_classifications(db: Session) -> dict[int, Classification]:
    latest = {}
    for c in db.scalars(select(Classification).order_by(Classification.id)):
        latest[c.transaction_id] = c
    return latest


def rows(db: Session, start: date, end: date, account_ids=None, include_pending=False, cl=None):
    """[(Transaction, Classification)] posted in [start, end] inclusive, non-removed."""
    cl = cl or _latest_classifications(db)
    q = select(Transaction).where(Transaction.removed.is_(False), Transaction.posted_date >= start, Transaction.posted_date <= end)
    if not include_pending:
        q = q.where(Transaction.pending.is_(False))
    if account_ids:
        q = q.where(Transaction.account_id.in_(account_ids))
    return [(t, cl[t.id]) for t in db.scalars(q.order_by(Transaction.posted_date, Transaction.id)) if t.id in cl]


def _context(db: Session):
    """Shared lookups: latest classification per transaction, reimbursement->expense links, expense categories/amounts."""
    cl = _latest_classifications(db)
    linked: dict[int, list[int]] = {}
    for l in db.scalars(select(Link).where(Link.kind == "reimbursement")):
        linked.setdefault(l.from_transaction_id, []).append(l.to_transaction_id)
    amounts = {}
    if linked:
        ids = [i for v in linked.values() for i in v]
        amounts = {t.id: t.amount_cents for t in db.scalars(select(Transaction).where(Transaction.id.in_(ids)))}
    return cl, linked, {tid: c.category for tid, c in cl.items()}, amounts


def _summarize(rs, linked, cats, amounts, start: date, end: date) -> dict:
    gross, refunds, reimb_alloc = defaultdict(int), defaultdict(int), defaultdict(int)
    unalloc_reimb = income = 0
    unresolved = {"count": 0, "spending_cents": 0}
    for t, c in rs:
        if c.review_status == "needs_review":
            unresolved["count"] += 1
        if c.flow_type == "spending":
            gross[c.category or UNATTRIBUTED] += -t.amount_cents
            if c.review_status == "needs_review":
                unresolved["spending_cents"] += -t.amount_cents
        elif c.flow_type == "refund":
            refunds[c.category or UNATTRIBUTED] += t.amount_cents
        elif c.flow_type == "income":
            income += t.amount_cents
        elif c.flow_type == "reimbursement":
            exps = linked.get(t.id)
            if exps:
                for e in exps:
                    reimb_alloc[cats.get(e) or UNATTRIBUTED] += -amounts[e]
                unalloc_reimb += max(t.amount_cents - sum(-amounts[e] for e in exps), 0)
            else:
                unalloc_reimb += t.amount_cents
    cat_names = sorted(set(gross) | set(refunds) | set(reimb_alloc))
    by_cat = {k: {"gross": gross[k], "refunds": refunds[k], "net": gross[k] - refunds[k],
                  "reimbursed": reimb_alloc[k], "net_of_reimbursed": gross[k] - refunds[k] - reimb_alloc[k]} for k in cat_names}
    g, r = sum(gross.values()), sum(refunds.values())
    reimb = sum(reimb_alloc.values()) + unalloc_reimb
    return {"start": start, "end": end, "gross": g, "refunds": r, "net": g - r, "income": income,
            "reimbursements": reimb, "reimbursements_unallocated": unalloc_reimb,
            "net_of_reimbursements": g - r - reimb, "by_category": by_cat, "unresolved": unresolved}


def spending_summary(db: Session, start: date, end: date, account_ids=None, include_pending=False) -> dict:
    cl, linked, cats, amounts = _context(db)
    return _summarize(rows(db, start, end, account_ids, include_pending, cl), linked, cats, amounts, start, end)


def month_bounds(y: int, m: int) -> tuple[date, date]:
    return date(y, m, 1), date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)


def monthly(db: Session, start: date, end: date, account_ids=None, include_pending=False) -> list[dict]:
    """One summary per calendar month in [start, end] (months with no activity included, oldest first)."""
    cl, linked, cats, amounts = _context(db)
    out, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        lo, hi = month_bounds(y, m)
        s = _summarize(rows(db, max(lo, start), min(hi, end), account_ids, include_pending, cl), linked, cats, amounts, lo, hi)
        s["month"] = f"{y:04d}-{m:02d}"
        out.append(s)
        y, m = (y + (m == 12), m % 12 + 1)
    return out


def _balance_anchor(db: Session, account_id: int):
    s = db.scalar(select(BalanceSnapshot).where(BalanceSnapshot.account_id == account_id, BalanceSnapshot.source == "plaid",
                                                BalanceSnapshot.current_cents.is_not(None)).order_by(BalanceSnapshot.date.desc()))
    return s


def reconcile_account(db: Session, account_id: int, start: date, end: date) -> dict:
    """Decompose one account's activity in [start, end] by classification, and derive opening/closing balance
    from today's balance minus later posted transactions (compare with the statement)."""
    a = db.get(Account, account_id)
    buckets: dict[str, dict] = defaultdict(lambda: {"out": 0, "in": 0, "count": 0})
    unresolved = 0
    for t, c in rows(db, start, end, [account_id]):
        b = buckets[c.flow_type or "unclassified"]
        b["out" if t.amount_cents < 0 else "in"] += t.amount_cents
        b["count"] += 1
        unresolved += c.review_status == "needs_review"
    pend = [t for t in db.scalars(select(Transaction).where(
        Transaction.account_id == account_id, Transaction.removed.is_(False), Transaction.pending.is_(True)))]
    anchor = _balance_anchor(db, account_id)
    closing = opening = None
    if anchor:
        def after(d):  # posted transactions strictly after d, up to the snapshot date
            return sum(t.amount_cents for t in db.scalars(select(Transaction).where(
                Transaction.account_id == account_id, Transaction.removed.is_(False), Transaction.pending.is_(False),
                Transaction.posted_date > d, Transaction.posted_date <= anchor.date)))
        closing = anchor.current_cents - after(end)
        opening = anchor.current_cents - after(start - timedelta(days=1))
    total_out = sum(b["out"] for b in buckets.values())
    total_in = sum(b["in"] for b in buckets.values())
    return {"account": a.name, "mask": a.mask, "class": a.account_class, "start": start, "end": end,
            "buckets": dict(buckets), "total_out": total_out, "total_in": total_in, "net": total_out + total_in,
            "opening_balance": opening, "closing_balance": closing,
            "balance_anchor": (anchor.date, anchor.current_cents) if anchor else None,
            "pending": [(t.posted_date, t.amount_cents, t.merchant_name or t.description) for t in pend],
            "needs_review_in_period": unresolved}
