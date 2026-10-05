"""Runs a sync with a cross-process lock (launchd, CLI and 'Sync now' must not overlap) and logs a SyncRun."""
import fcntl
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from alaka.core.config import ROOT
from alaka.core.models import SyncRun
from alaka.plaid_io import sync

LOCK_PATH = ROOT / "data" / "sync.lock"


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


def run_sync(engine, client, trigger: str, wait_seconds: int = 0, lock_path: Path = LOCK_PATH, run_id: int | None = None,
             process: bool = False, jev=None) -> dict:
    """process=True also classifies new transactions and re-runs matching (the daily job: 'refresh')."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock_path, "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        raise SyncAlreadyRunning("another sync is in progress") from None
    try:
        db = sessionmaker(engine, expire_on_commit=False)()
        run = db.get(SyncRun, run_id) if run_id else None
        if not run:
            run = SyncRun(trigger=trigger, started_at=datetime.now(), status="running")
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
        run.finished_at = datetime.now()
        db.commit()
        db.close()
        return report | {"run_id": run.id}
    finally:
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()
