"""Recurring charges: same merchant, similar amount (+-10%), regular interval (weekly/monthly/yearly)."""
from collections import defaultdict
from datetime import date, timedelta
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.classify import subscription
from alaka.classify.describe import merchant_key
from alaka.core.config import Config
from alaka.core.models import Account, Classification, Transaction

INTERVAL = {"weekly": 7, "monthly": 30, "yearly": 365}
PER_MONTH = {"weekly": 52 / 12, "monthly": 1.0, "yearly": 1 / 12}


def detect_all(db: Session, cfg: Config, today: date | None = None) -> dict:
    today = today or date.today()
    latest = {}
    for c in db.scalars(select(Classification).order_by(Classification.id)):
        latest[c.transaction_id] = c
    accts = {a.id: a for a in db.scalars(select(Account))}
    by: dict[str, list] = defaultdict(list)
    tx = {}
    for t in db.scalars(select(Transaction).where(Transaction.removed.is_(False), Transaction.pending.is_(False), Transaction.amount_cents < 0)):
        c = latest.get(t.id)
        if c and c.flow_type == "spending":
            by[merchant_key(t)].append((t.id, t.posted_date, -t.amount_cents))
            tx[t.id] = t
    rows = []
    for key, occ in by.items():
        r = subscription.detect(occ, cfg.subscription_amount_tolerance)
        if not r:
            continue
        cadence, ids = r
        series = sorted((d, a, i) for i, d, a in occ if i in ids)
        last_date, last_amt, last_id = series[-1]
        gaps = [(b[0] - a[0]).days for a, b in zip(series, series[1:])]
        interval = round(median(gaps)) if gaps else INTERVAL[cadence]
        monthly = round(last_amt * PER_MONTH[cadence])
        tagged = sum(1 for i in ids if (latest[i].tags.get("is_subscription") or {}).get("value") is True)
        t = tx[last_id]
        rows.append({"merchant": t.merchant_name or key, "cadence": cadence, "charges": len(ids),
                     "last_amount_cents": last_amt, "monthly_cents": monthly, "yearly_cents": monthly * 12,
                     "first_charge": series[0][0], "last_charge": last_date,
                     "next_expected": last_date + timedelta(days=interval),
                     "active": (today - last_date).days <= interval * 1.5,
                     "jev_confirmed": tagged / len(ids) >= 0.5, "category": latest[last_id].category,
                     "account": accts[t.account_id].name})
    rows.sort(key=lambda r: (not r["active"], -r["monthly_cents"]))
    active = [r for r in rows if r["active"]]
    return {"subscriptions": rows, "active_monthly_cents": sum(r["monthly_cents"] for r in active),
            "active_yearly_cents": sum(r["yearly_cents"] for r in active)}
