from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.core.config import Config
from alaka.core.models import SyncRun
from alaka.insights import budgets, networth
from alaka.insights.spending import month_bounds, spending_summary
from alaka.review import service


def overview(db: Session, cfg: Config, today: date | None = None) -> dict:
    today = today or date.today()
    lo, hi = month_bounds(today.year, today.month)
    nw = networth.networth_today(db, today)
    sp = spending_summary(db, lo, hi)
    bs = budgets.status(db, cfg, today.year, today.month, today)
    run = db.scalar(select(SyncRun).where(SyncRun.status != "running").order_by(SyncRun.id.desc()).limit(1))
    broken = list({a["item_id"]: a for a in nw["accounts"] if a["status"] not in ("healthy", "manual")}.values())  # once per connection
    return {
        "as_of": today,
        "net_worth": {"total": nw["total"], "by_class": nw["by_class"], "missing": nw["missing"], "stale_manual": nw["stale_manual"]},
        "month": {"label": f"{today.year:04d}-{today.month:02d}", "gross": sp["gross"], "net": sp["net"],
                  "net_of_reimbursements": sp["net_of_reimbursements"], "income": sp["income"],
                  "cash_flow": sp["income"] + sp["reimbursements"] - sp["net"], "unresolved": sp["unresolved"]},
        "budget": {"total_budget": bs["total_budget"], "spent_in_budgeted": bs["spent_in_budgeted"],
                   "days_elapsed": bs["days_elapsed"], "days_in_month": bs["days_in_month"]},
        "review": service.count(db),
        "last_sync": {"status": run.status, "finished_at": run.finished_at, "trigger": run.trigger} if run else None,
        "connections_needing_attention": [{"institution": a["institution"], "status": a["status"]} for a in broken],
    }
