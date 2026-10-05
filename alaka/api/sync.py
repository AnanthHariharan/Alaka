import threading
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.api.deps import get_db, get_engine, get_plaid
from alaka.core.models import SyncRun
from alaka.plaid_io import runner

router = APIRouter()


@router.post("/api/sync")
def sync_now(plaid=Depends(get_plaid), db: Session = Depends(get_db)):
    """'Sync now': starts a background sync and returns its run id immediately."""
    run = SyncRun(trigger="api", started_at=datetime.now(), status="running")
    db.add(run); db.commit()

    def work():
        try:
            runner.run_sync(get_engine(), plaid, "api", wait_seconds=60, run_id=run.id, process=True)
        except runner.SyncAlreadyRunning:
            with Session(get_engine()) as s:
                r = s.get(SyncRun, run.id)
                r.status, r.finished_at, r.report = "failed", datetime.now(), {"error": "SyncAlreadyRunning"}
                s.commit()

    threading.Thread(target=work, daemon=True).start()
    return {"run_id": run.id, "status": "running"}


@router.get("/api/sync/runs")
def runs(limit: int = 10, db: Session = Depends(get_db)):
    rows = db.scalars(select(SyncRun).order_by(SyncRun.id.desc()).limit(limit)).all()
    return [{"id": r.id, "trigger": r.trigger, "started_at": r.started_at, "finished_at": r.finished_at,
             "status": r.status, "report": r.report} for r in rows]
