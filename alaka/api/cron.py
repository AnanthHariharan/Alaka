"""Daily refresh endpoint for the platform scheduler (Vercel Cron: GET with `Authorization: Bearer $CRON_SECRET`).

Disabled unless CRON_SECRET is configured. Runs sync + classify + match inline under the DB lease, then pings a
dead-man-switch URL: success ping only for a fully successful run, /fail otherwise. If nothing pings for about a day,
the monitoring service emails you: that is the "sync stopped" alert.
"""
import hmac

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from alaka.api.deps import get_engine, get_plaid
from alaka.core import secrets
from alaka.core.models import User
from alaka.plaid_io import runner

router = APIRouter()


def _ping(ok: bool) -> None:
    url = secrets.get(secrets.HEALTHCHECK_PING_URL)
    if not url:
        return
    try:
        httpx.get(url if ok else url.rstrip("/") + "/fail", timeout=5)
    except Exception:  # monitoring trouble must never break the job
        pass


def require_cron_auth(authorization: str | None = Header(default=None)) -> None:
    """Runs FIRST: FastAPI resolves dependencies in declaration order and stops at the first error, so an
    unauthenticated caller never causes a secret lookup, a Plaid client or a database connection to be built."""
    expected = secrets.get(secrets.CRON_SECRET)
    if not expected:
        raise HTTPException(503, "cron is not configured")
    scheme, _, token = (authorization or "").partition(" ")
    if scheme != "Bearer" or not hmac.compare_digest(token.encode(), expected.encode()):  # constant-time compare
        raise HTTPException(401, "unauthorized")


@router.get("/api/cron/refresh")
def cron_refresh(_: None = Depends(require_cron_auth), engine=Depends(get_engine), plaid=Depends(get_plaid)):
    """Refresh everyone, one person at a time. One person's failure never stops the others, and the dead-man ping fires
    only if every person's refresh succeeded."""
    with sessionmaker(engine)() as s:
        user_ids = list(s.scalars(select(User.id).order_by(User.id)))
    reports = []
    for uid in user_ids:
        try:
            reports.append(runner.run_sync(engine, plaid, "cron", uid, wait_seconds=0, process=True))
        except runner.SyncAlreadyRunning:
            raise HTTPException(409, "a refresh is already running")
    statuses = [r.get("status") for r in reports]
    status = "failed" if "failed" in statuses else "partial" if "partial" in statuses else "ok"
    _ping(status == "ok")
    classified = sum((r.get("classify") or {}).get("total") or 0 for r in reports)
    body = {"status": status, "run_id": reports[-1].get("run_id") if reports else None, "users": len(reports),
            "classified": classified if reports else None}
    return JSONResponse({k: v for k, v in body.items() if v is not None}, status_code=500 if status == "failed" else 200)
