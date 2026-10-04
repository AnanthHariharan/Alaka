from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from alaka.api.deps import get_db
from alaka.core.config import load_config
from alaka.core.money import format_cents
from alaka.review import accuracy as acc
from alaka.review import service

router = APIRouter()


class CorrectReq(BaseModel):
    flow_type: str | None = None
    category: str | None = None
    tags: dict[str, bool] | None = None
    always: bool = False


def _out(i: service.Item) -> dict:
    t, c = i.tx, i.cls
    cfg = load_config()
    return {
        "id": t.id, "date": t.posted_date, "merchant": t.merchant_name or t.description, "description": t.description,
        "amount_cents": t.amount_cents, "amount": format_cents(t.amount_cents), "account": f"{i.account.name} ··{i.account.mask or ''}",
        "plaid_category": t.plaid_category_detailed,
        "suggestion": {"flow_type": c.flow_type, "category": c.category, "flow_type_conf": c.flow_type_conf, "category_conf": c.category_conf,
                       "tags": {k: v for k, v in (c.tags or {}).items() if v.get("value") is True and k != "unusualness"},
                       "source": c.source, "status": c.review_status, "reason": c.review_reason},
        "always_ask_merchant": service.is_ambiguous_merchant(cfg, t),
    }


@router.get("/api/review/options")
def options():
    cfg = load_config()
    return {"flow_types": list(cfg.flow_types), "categories": list(cfg.categories)}


@router.get("/api/review/count")
def count(db: Session = Depends(get_db)):
    return service.count(db)


@router.get("/api/review/queue")
def queue(limit: int = 50, db: Session = Depends(get_db)):
    return [_out(i) for i in service.queue(db, limit)]


@router.get("/api/review/audit")
def audit(n: int = 10, db: Session = Depends(get_db)):
    return [_out(i) for i in service.audit_sample(db, n)]


@router.post("/api/review/{tx_id}/accept")
def accept(tx_id: int, db: Session = Depends(get_db)):
    try:
        service.accept(db, tx_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "remaining": service.count(db)["total"]}


@router.post("/api/review/{tx_id}/correct")
def correct(tx_id: int, req: CorrectReq, db: Session = Depends(get_db)):
    try:
        _, rule = service.correct(db, load_config(), tx_id, flow_type=req.flow_type, category=req.category, tags=req.tags, always=req.always)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "rule_created": rule.merchant_pattern if rule else None, "remaining": service.count(db)["total"]}


@router.get("/api/accuracy")
def accuracy(labeled_by: str | None = None, db: Session = Depends(get_db)):
    return acc.accuracy(db, labeled_by) | {"handling_over_time": acc.handling_over_time(db)}
