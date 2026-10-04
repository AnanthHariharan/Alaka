"""Accuracy of Jev vs the confirmed labels, with Plaid's own categories as the baseline.

Ground truth = latest user-confirmed row per transaction. Jev's prediction = the latest `jev` row written
BEFORE the label (so matching overrides and later rules don't hide Jev's own answer).
Caveat shown in the UI: labels mostly come from the review queue (hard cases), so overall accuracy reads low;
use `alaka review --audit N` to label a random sample of auto-applied items for an unbiased high-confidence number.
"""
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.classify.plaid_map import baseline
from alaka.core.models import Classification, Transaction

BANDS = [("<0.6", 0.0, 0.6), ("0.6-0.9", 0.6, 0.9), (">=0.9", 0.9, 1.01)]


def _band(conf: float) -> str:
    return next(name for name, lo, hi in BANDS if lo <= conf < hi)


def _acc(n: int, ok: int) -> dict:
    return {"n": n, "correct": ok, "accuracy": round(ok / n, 4) if n else None}


def accuracy(db: Session, labeled_by: str | None = None) -> dict:
    rows = defaultdict(list)
    for c in db.scalars(select(Classification).order_by(Classification.id)):
        rows[c.transaction_id].append(c)
    txs = {t.id: t for t in db.scalars(select(Transaction))}
    l1 = {b[0]: [0, 0] for b in BANDS}; l2 = {b[0]: [0, 0] for b in BANDS}
    base1, base2 = [0, 0], [0, 0]       # Plaid on the SAME items Jev was scored on
    base2_all = [0, 0]                  # Plaid on every labeled spending item
    labeled = rule_n = 0
    for tid, rs in rows.items():
        labels = [r for r in rs if r.source == "user" and r.review_status == "confirmed"
                  and (labeled_by is None or r.labeled_by == labeled_by)]
        if not labels:
            continue
        lab = labels[-1]
        labeled += 1
        t = txs[tid]
        pf, pc = baseline(t.plaid_category_primary, t.plaid_category_detailed, t.amount_cents)
        if lab.flow_type == "spending" and pf is not None:
            base2_all[0] += 1; base2_all[1] += pc == lab.category
        jev = [r for r in rs if r.source == "jev" and r.id < lab.id]
        if not jev:
            rule_n += any(r.source == "rule" and r.id < lab.id for r in rs)
            continue
        j = jev[-1]
        ok1 = j.flow_type == lab.flow_type
        b = l1[_band(j.flow_type_conf or 0.0)]; b[0] += 1; b[1] += ok1
        if pf is not None:
            base1[0] += 1; base1[1] += pf == lab.flow_type
        if j.flow_type == "spending" and lab.flow_type == "spending" and j.category:
            ok2 = j.category == lab.category
            b = l2[_band(j.category_conf or 0.0)]; b[0] += 1; b[1] += ok2
            if pf is not None:
                base2[0] += 1; base2[1] += pc == lab.category
    def pack(d): return {k: _acc(*v) for k, v in d.items()} | {"all": _acc(sum(v[0] for v in d.values()), sum(v[1] for v in d.values()))}
    return {"labeled": labeled, "labeled_by": labeled_by or "all",
            "jev_layer1": pack(l1), "jev_layer2": pack(l2),
            "plaid_baseline": {"layer1_same_items": _acc(*base1), "layer2_same_items": _acc(*base2), "layer2_all_labeled_spending": _acc(*base2_all)},
            "note": "Labels are mostly review-queue items (the hard cases); audit a random sample to measure auto-applied accuracy."}


def handling_over_time(db: Session) -> list[dict]:
    """Per posted month: how many transactions are currently settled by a rule, by Jev, or by a human."""
    latest = {}
    for c in db.scalars(select(Classification).order_by(Classification.id)):
        latest[c.transaction_id] = c
    out = defaultdict(lambda: {"rule": 0, "jev": 0, "ananth": 0, "assistant": 0})
    for t in db.scalars(select(Transaction).where(Transaction.removed.is_(False))):
        c = latest.get(t.id)
        if not c:
            continue
        who = (c.labeled_by or "ananth") if c.source == "user" else ("rule" if c.source == "rule" else "jev")
        out[t.posted_date.strftime("%Y-%m")][who] += 1
    return [{"month": m, **v} for m, v in sorted(out.items())]
