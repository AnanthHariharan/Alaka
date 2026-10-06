"""Is the daily refresh still running? Used by the nightly backup job so one GitHub email covers both
"the backup failed" and "the sync silently stopped" (Vercel sends no email when a cron stops running)."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.engine import Engine

from alaka.core.models import SyncRun

FINISHED = ("ok", "partial")   # a run that completed; 'failed'/'running' do not count as fresh


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # naive UTC, as stored


def latest_finished_run(engine: Engine) -> datetime | None:
    with engine.connect() as c:
        return c.execute(select(func.max(SyncRun.finished_at)).where(SyncRun.status.in_(FINISHED))).scalar()


def check_fresh(engine: Engine, max_age_hours: float, now: datetime | None = None) -> tuple[bool, str]:
    """(ok, message). An empty database is stale: a brand-new deployment that never synced should say so."""
    now = now or _now()
    last = latest_finished_run(engine)
    if last is None:
        return False, "no completed sync run has ever been recorded"
    age = now - last
    if age > timedelta(hours=max_age_hours):
        return False, f"last completed sync was {age.total_seconds() / 3600:.1f}h ago (limit {max_age_hours:g}h): {last:%Y-%m-%d %H:%M} UTC"
    return True, f"last completed sync {age.total_seconds() / 3600:.1f}h ago"
