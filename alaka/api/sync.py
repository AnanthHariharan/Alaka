from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.core import scope
from alaka.api.deps import get_db, get_engine, get_plaid
from alaka.core.models import SyncRun
from alaka.plaid_io import runner

router = APIRouter()


@router.post("/api/sync")
def sync_now(plaid=Depends(get_plaid), db: Session = Depends(get_db), engine=Depends(get_engine)):
    """'Sync now': sync + classify + match, run inline. (A serverless function can be frozen once it has responded,
    so there is no background thread; the caller simply waits for the result.)"""
    run = SyncRun(trigger="api", started_at=datetime.now(timezone.utc).replace(tzinfo=None), status="running")
    db.add(run); db.commit()
    try:
        rep = runner.run_sync(engine, plaid, "api", scope.owner_of(db), wait_seconds=0, run_id=run.id, process=True)
    except runner.SyncAlreadyRunning:
        run.status, run.finished_at, run.report = "failed", datetime.now(timezone.utc).replace(tzinfo=None), {"error": "SyncAlreadyRunning"}
        db.commit()
        raise HTTPException(409, "a refresh is already running")
    return {"run_id": run.id, "status": rep.get("status")}


@router.get("/api/sync/runs")
def runs(limit: int = 10, db: Session = Depends(get_db)):
    rows = db.scalars(select(SyncRun).order_by(SyncRun.id.desc()).limit(limit)).all()
    return [{"id": r.id, "trigger": r.trigger, "started_at": r.started_at, "finished_at": r.finished_at,
             "status": r.status, "report": r.report} for r in rows]
