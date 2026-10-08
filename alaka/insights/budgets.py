import calendar
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.core.config import Config
from alaka.core.models import Budget
from alaka.insights.spending import month_bounds, spending_summary


def get_budgets(db: Session) -> dict[str, int]:
    return {b.category: b.monthly_cents for b in db.scalars(select(Budget))}


def set_budget(db: Session, cfg: Config, category: str, monthly_cents: int | None) -> None:
    """monthly_cents=None removes the budget."""
    if category not in cfg.categories:
        raise ValueError(f"unknown category {category!r}")
    row = db.scalar(select(Budget).where(Budget.category == category))  # scoped to the current user
    if monthly_cents is None:
        if row:
            db.delete(row)
    else:
        if monthly_cents < 0:
            raise ValueError("budget cannot be negative")
        if row:
            row.monthly_cents = monthly_cents
        else:
            db.add(Budget(category=category, monthly_cents=monthly_cents))
    db.commit()


def status(db: Session, cfg: Config, year: int, month: int, today: date | None = None) -> dict:
    """Spent = gross - refunds - reimbursements attributed to the category, for the month.
    For the current month, `projected` extrapolates the pace so far."""
    today = today or date.today()
    lo, hi = month_bounds(year, month)
    s = spending_summary(db, lo, hi)
    budgets = get_budgets(db)
    days_in = calendar.monthrange(year, month)[1]
    elapsed = min(max((today - lo).days + 1, 1), days_in) if lo <= today <= hi else (days_in if today > hi else 0)
    current = lo <= today <= hi
    rows = []
    for cat in cfg.categories:
        spent = s["by_category"].get(cat, {}).get("net_of_reimbursed", 0)
        b = budgets.get(cat)
        if b is None and not spent:
            continue
        projected = round(spent * days_in / elapsed) if current and elapsed else spent
        rows.append({"category": cat, "budget": b, "spent": spent, "remaining": None if b is None else b - spent,
                     "pct": None if not b else round(spent / b * 100, 1), "projected": projected,
                     "over": b is not None and spent > b, "projected_over": b is not None and projected > b})
    unattr = s["by_category"].get("(unattributed)", {}).get("net_of_reimbursed", 0)
    total_budget = sum(budgets.values())
    spent_budgeted = sum(r["spent"] for r in rows if r["budget"] is not None)
    return {"month": f"{year:04d}-{month:02d}", "rows": rows, "total_budget": total_budget,
            "spent_in_budgeted": spent_budgeted, "spent_total": s["net_of_reimbursements"], "unattributed": unattr,
            "days_elapsed": elapsed, "days_in_month": days_in,
            "unresolved": s["unresolved"]}
