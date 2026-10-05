"""Unusualness (Jev Score, 0 = normal for this merchant/user, 1 = somewhat unusual, 2 = very unusual).
Shown on the dashboard only. No alerts."""
from datetime import date
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.classify.describe import merchant_key
from alaka.core.models import Account, Classification, Transaction


def unusual(db: Session, start: date, end: date, min_score: float = 1.0, limit: int = 15) -> list[dict]:
    latest = {}
    for c in db.scalars(select(Classification).order_by(Classification.id)):
        latest[c.transaction_id] = c
    amounts: dict[str, list[tuple[int, int]]] = {}
    txs = [t for t in db.scalars(select(Transaction).where(Transaction.removed.is_(False), Transaction.amount_cents < 0)) if t.id in latest]
    for t in txs:
        amounts.setdefault(merchant_key(t), []).append((t.id, -t.amount_cents))
    accts = {a.id: a for a in db.scalars(select(Account))}
    out = []
    for t in txs:
        c = latest[t.id]
        sc = (c.tags or {}).get("unusualness")
        if c.flow_type != "spending" or not sc or sc["value"] < min_score or not (start <= t.posted_date <= end):
            continue
        others = [a for i, a in amounts[merchant_key(t)] if i != t.id]
        out.append({"id": t.id, "date": t.posted_date, "merchant": t.merchant_name or t.description, "amount_cents": -t.amount_cents,
                    "score": round(sc["value"], 2), "category": c.category, "account": accts[t.account_id].name,
                    "typical_cents": int(median(others)) if others else None, "times_seen": len(others)})
    out.sort(key=lambda r: (-r["score"], -r["amount_cents"]))
    return out[:limit]
