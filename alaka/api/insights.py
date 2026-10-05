from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.api.deps import get_db
from alaka.core.config import load_config
from alaka.core.models import Account, Transaction
from alaka.core.money import dollars_to_cents
from alaka.insights import budgets, cashflow, networth, overview, subscriptions, unusual
from alaka.insights.spending import _latest_classifications, monthly

router = APIRouter()


def _range(start: date | None, end: date | None):
    return start or load_config().data_start_date, end or date.today()


@router.get("/api/insights/overview")
def get_overview(db: Session = Depends(get_db)):
    return overview.overview(db, load_config())


@router.get("/api/insights/spending")
def spending(start: date | None = None, end: date | None = None, account_id: list[int] = Query(default=[]),
             pending: bool = False, db: Session = Depends(get_db)):
    s, e = _range(start, end)
    return monthly(db, s, e, account_id or None, pending)


@router.get("/api/insights/transactions")
def transactions(month: str, category: str | None = None, account_id: list[int] = Query(default=[]), db: Session = Depends(get_db)):
    """Drill-down: spending (and refunds) in a month, optionally one category / accounts."""
    y, m = map(int, month.split("-"))
    from alaka.insights.spending import month_bounds
    lo, hi = month_bounds(y, m)
    cl = _latest_classifications(db)
    accts = {a.id: a for a in db.scalars(select(Account))}
    q = select(Transaction).where(Transaction.removed.is_(False), Transaction.pending.is_(False),
                                  Transaction.posted_date >= lo, Transaction.posted_date <= hi)
    if account_id:
        q = q.where(Transaction.account_id.in_(account_id))
    out = []
    for t in db.scalars(q.order_by(Transaction.posted_date.desc(), Transaction.id.desc())):
        c = cl.get(t.id)
        if not c or c.flow_type not in ("spending", "refund"):
            continue
        if category and (c.category or "(unattributed)") != category:
            continue
        out.append({"id": t.id, "date": t.posted_date, "merchant": t.merchant_name or t.description, "amount_cents": t.amount_cents,
                    "flow_type": c.flow_type, "category": c.category, "account": accts[t.account_id].name, "status": c.review_status,
                    "unusualness": (c.tags or {}).get("unusualness", {}).get("value")})
    return out


@router.get("/api/insights/cashflow")
def get_cashflow(start: date | None = None, end: date | None = None, account_id: list[int] = Query(default=[]), db: Session = Depends(get_db)):
    s, e = _range(start, end)
    return cashflow.cashflow(db, s, e, account_id or None)


@router.get("/api/insights/networth")
def get_networth(db: Session = Depends(get_db)):
    return networth.networth_today(db)


@router.get("/api/insights/networth/series")
def get_networth_series(start: date | None = None, db: Session = Depends(get_db)):
    return networth.networth_series(db, start or load_config().data_start_date)


@router.get("/api/insights/subscriptions")
def get_subscriptions(db: Session = Depends(get_db)):
    return subscriptions.detect_all(db, load_config())


@router.get("/api/insights/unusual")
def get_unusual(start: date | None = None, end: date | None = None, min_score: float = 1.0, limit: int = 15, db: Session = Depends(get_db)):
    s, e = _range(start, end)
    return unusual.unusual(db, s, e, min_score, limit)


class BudgetReq(BaseModel):
    monthly: str | None  # dollars as a string ("1500.00"); null removes the budget


@router.get("/api/budgets")
def get_budgets(db: Session = Depends(get_db)):
    return budgets.get_budgets(db)


@router.put("/api/budgets/{category}")
def put_budget(category: str, req: BudgetReq, db: Session = Depends(get_db)):
    try:
        budgets.set_budget(db, load_config(), category, None if req.monthly in (None, "") else dollars_to_cents(req.monthly))
    except (ValueError, ArithmeticError) as e:
        raise HTTPException(400, str(e))
    return budgets.get_budgets(db)


@router.get("/api/budgets/status")
def budget_status(month: str | None = None, db: Session = Depends(get_db)):
    d = date.today()
    y, m = map(int, month.split("-")) if month else (d.year, d.month)
    return budgets.status(db, load_config(), y, m)
