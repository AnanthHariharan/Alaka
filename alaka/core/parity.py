"""Run the app's read-side computations against two databases and compare the answers. Used to prove a migrated
database behaves identically (net worth, spending by month, cash flow, subscriptions, review queue, accuracy...)."""
import json
from datetime import date

from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from alaka.core.config import load_config


def snapshot(engine: Engine, today: date | None = None) -> dict:
    from alaka.insights import budgets, cashflow, networth, overview, subscriptions, unusual
    from alaka.insights.spending import monthly
    from alaka.review import accuracy, service

    cfg, today = load_config(), today or date.today()
    start = cfg.data_start_date
    with sessionmaker(engine)() as db:
        out = {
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
    return json.loads(json.dumps(out, default=str, sort_keys=True))


def compare(a: Engine, b: Engine, today: date | None = None) -> dict:
    sa, sb = snapshot(a, today), snapshot(b, today)
    differing = [k for k in sa if sa[k] != sb[k]]
    return {"computations_compared": len(sa), "identical": len(sa) - len(differing), "differing": differing}
