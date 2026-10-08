"""Runs a sync under a database lease (so the daily job, the CLI and 'Sync now' never overlap, on any host)
and logs a SyncRun."""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from alaka.core import scope
from alaka.core.models import SyncLock, SyncRun
from alaka.plaid_io import sync

LEASE = timedelta(minutes=15)  # longer than any normal run; a crashed run frees itself after this


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # naive UTC, as stored


class SyncAlreadyRunning(Exception):
    pass


def _process(db, jev=None) -> dict:
    """Classify whatever is new, then match. Each step reports an error code instead of raising (never persists details)."""
    from alaka.classify.jev import JevClient
    from alaka.classify.pipeline import run_classification
    from alaka.core.config import load_config
    from alaka.flows.matching import run_matching

    cfg, out = load_config(), {}
    try:
        out["classify"] = run_classification(db, jev or JevClient(cfg.jev_model, cfg.jev_concurrency), cfg)
    except Exception as e:
        db.rollback()
        out["classify"] = {"error": type(e).__name__}
    try:
        out["match"] = run_matching(db, cfg)
    except Exception as e:
        db.rollback()
        out["match"] = {"error": type(e).__name__}
    return out


def acquire_lease(engine, owner: str, now: datetime | None = None) -> bool:
    """Atomically claim the lease. One UPDATE decides the winner, so concurrent callers can't both succeed."""
    now = now or _now()
    Session = sessionmaker(engine, expire_on_commit=False)
    with Session() as db:
        if db.get(SyncLock, 1) is None:
            try:
                db.add(SyncLock(id=1)); db.commit()
            except IntegrityError:  # another process created it first
                db.rollback()
        won = db.execute(update(SyncLock).where(
            SyncLock.id == 1, (SyncLock.locked_until.is_(None)) | (SyncLock.locked_until < now),
        ).values(owner=owner, locked_until=now + LEASE)).rowcount
        db.commit()
        return won == 1


def release_lease(engine, owner: str) -> None:
    with sessionmaker(engine)() as db:
        db.execute(update(SyncLock).where(SyncLock.id == 1, SyncLock.owner == owner).values(owner=None, locked_until=None))
        db.commit()


def run_sync(engine, client, trigger: str, owner_id: int, wait_seconds: int = 0, run_id: int | None = None,
             process: bool = False, jev=None) -> dict:
    """Sync one person's banks. process=True also classifies new transactions and re-runs matching (the daily job:
    'refresh'). The lease is global, so two people's syncs never overlap either."""
    owner = uuid.uuid4().hex
    if not acquire_lease(engine, owner):
        raise SyncAlreadyRunning("another sync is in progress")
    try:
        db = scope.bind(sessionmaker(engine, expire_on_commit=False)(), owner_id)
        run = db.get(SyncRun, run_id) if run_id else None
        if not run:
            run = SyncRun(trigger=trigger, started_at=_now(), status="running")
            db.add(run); db.commit()
        try:
            report = sync.sync_all(client, db, wait_seconds=wait_seconds)
            if process and report["status"] != "failed":
                report |= _process(db, jev)
                if "error" in (report.get("classify") or {}) or "error" in (report.get("match") or {}):
                    report["status"] = "partial" if report["status"] == "ok" else report["status"]
            run.status, run.report = report["status"], report
        except Exception as e:  # never persist str(e): could echo request details
            run.status, run.report = "failed", {"error": type(e).__name__}
            report = run.report
        run.finished_at = _now()
        db.commit()
        db.close()
        return report | {"run_id": run.id}
    finally:
        release_lease(engine, owner)
