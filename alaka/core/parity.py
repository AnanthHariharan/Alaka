"""Run the app's read-side computations against two databases and compare the answers. Used to prove a migrated
database behaves identically (net worth, spending by month, cash flow, subscriptions, review queue, accuracy...)."""
import json
from datetime import date

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from alaka.core import scope
from alaka.core.config import load_config
from alaka.core.models import User


def _one_user(db, cfg, today: date) -> dict:
    from alaka.insights import budgets, cashflow, networth, overview, subscriptions, unusual
    from alaka.insights.spending import monthly
    from alaka.review import accuracy, service

    start = cfg.data_start_date
    return {
        "overview": overview.overview(db, cfg, today),
        "spending_by_month": monthly(db, start, today),
        "spending_by_month_with_pending": monthly(db, start, today, include_pending=True),
        "cashflow": cashflow.cashflow(db, start, today),
        "networth_today": networth.networth_today(db, today),
        "networth_series": networth.networth_series(db, start, today),
        "subscriptions": subscriptions.detect_all(db, cfg, today),
        "unusual": unusual.unusual(db, start, today, 0.0, 50),
        "budgets": budgets.status(db, cfg, today.year, today.month, today),
        "review_count": service.count(db),
        "review_queue_ids": [(i.tx.id, i.cls.id) for i in service.queue(db)],
        "accuracy": accuracy.accuracy(db),
        "handling": accuracy.handling_over_time(db),
    }


def snapshot(engine: Engine, today: date | None = None) -> dict:
    """Every computation, for every user, keyed '<user id>:<name>'."""
    cfg, today, out = load_config(), today or date.today(), {}
    with sessionmaker(engine)() as s:
        owner_ids = list(s.scalars(select(User.id).order_by(User.id)))
    for uid in owner_ids:
        with scope.bind(sessionmaker(engine)(), uid) as db:
            out |= {f"{uid}:{k}": v for k, v in _one_user(db, cfg, today).items()}
    return json.loads(json.dumps(out, default=str, sort_keys=True))


def compare(a: Engine, b: Engine, today: date | None = None) -> dict:
    sa, sb = snapshot(a, today), snapshot(b, today)
    differing = [k for k in sa if sa[k] != sb[k]]
    return {"computations_compared": len(sa), "identical": len(sa) - len(differing), "differing": differing}
