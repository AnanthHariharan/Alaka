"""Net worth from balance snapshots.

Signed balances (credit-card debt negative). Brokerage, IRA, 401(k) and HSA count here and NEVER in cash flow.
History: Plaid snapshots start the day syncing began, so earlier points are DERIVED for cash and credit accounts
(today's balance minus later posted transactions). Investment/retirement/HSA values can't be reconstructed, so they
only appear from their first snapshot; a point is `complete` only when every account has a value.
"""
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.core.models import Account, BalanceSnapshot, Item, Transaction

CLASSES = ["cash", "investment", "retirement", "hsa", "credit"]
STALE_MANUAL_DAYS = 35


def _snapshots(db: Session) -> dict[int, list[BalanceSnapshot]]:
    out: dict[int, list] = {}
    for s in db.scalars(select(BalanceSnapshot).where(BalanceSnapshot.current_cents.is_not(None)).order_by(BalanceSnapshot.date, BalanceSnapshot.id)):
        out.setdefault(s.account_id, []).append(s)
    return out


def accounts_overview(db: Session, today: date | None = None) -> list[dict]:
    today = today or date.today()
    snaps = _snapshots(db)
    items = {i.id: i for i in db.scalars(select(Item))}
    out = []
    for a in db.scalars(select(Account).order_by(Account.id)):
        last = snaps.get(a.id, [])[-1:] or [None]
        s = last[0]
        it = items.get(a.item_id)
        out.append({"id": a.id, "name": a.name, "mask": a.mask, "class": a.account_class, "manual": a.is_manual,
                    "institution": it.institution_name if it else "Manual", "item_id": a.item_id,
                    "status": it.status if it else "manual", "last_synced_at": it.last_synced_at if it else None,
                    "balance_cents": s.current_cents if s else None, "as_of": s.date if s else None,
                    "stale": bool(a.is_manual and (not s or (today - s.date).days > STALE_MANUAL_DAYS))})
    return out


def networth_today(db: Session, today: date | None = None) -> dict:
    accts = accounts_overview(db, today)
    by = {c: 0 for c in CLASSES}
    for a in accts:
        if a["balance_cents"] is not None:
            by[a["class"]] += a["balance_cents"]
    return {"total": sum(by.values()), "by_class": by, "accounts": accts,
            "missing": [a["name"] for a in accts if a["balance_cents"] is None],
            "stale_manual": [a["name"] for a in accts if a["stale"]]}


def _month_ends(start: date, end: date) -> list[date]:
    out, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        nxt = date(y + (m == 12), m % 12 + 1, 1)
        out.append(min(nxt - timedelta(days=1), end))
        y, m = nxt.year, nxt.month
    return out


def networth_series(db: Session, start: date, today: date | None = None) -> list[dict]:
    """Month-end points from `start` to today (last point = today). Each: by_class (None = no data), total, complete."""
    today = today or date.today()
    snaps = _snapshots(db)
    accts = list(db.scalars(select(Account)))
    txs: dict[int, list] = {}
    for t in db.scalars(select(Transaction).where(Transaction.removed.is_(False), Transaction.pending.is_(False))):
        txs.setdefault(t.account_id, []).append(t)
    points = []
    for d in _month_ends(start, today) + ([today] if today not in _month_ends(start, today) else []):
        by: dict[str, int | None] = {c: None for c in CLASSES}
        complete = True
        for a in accts:
            ss = snaps.get(a.id, [])
            prior = [s for s in ss if s.date <= d]
            val = None
            if a.is_manual or a.account_class in ("investment", "retirement", "hsa"):
                val = prior[-1].current_cents if prior else None  # carry forward; no backfill before the first snapshot
            elif ss:  # cash / credit: exact snapshot if we have one, else derive from the earliest anchor on/after d
                exact = [s for s in ss if s.date == d]
                if exact:
                    val = exact[-1].current_cents
                else:
                    anchor = next((s for s in reversed(ss)), None)  # latest snapshot
                    if anchor and anchor.date >= d:
                        later = sum(t.amount_cents for t in txs.get(a.id, []) if d < t.posted_date <= anchor.date)
                        val = anchor.current_cents - later
                    elif anchor:
                        val = anchor.current_cents
            if val is None:
                complete = False
                continue
            by[a.account_class] = (by[a.account_class] or 0) + val
        points.append({"date": d, "by_class": by, "total": sum(v for v in by.values() if v is not None), "complete": complete})
    return points
