import datetime as dt

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.api.deps import get_db
from alaka.core import manual
from alaka.core.models import Account, BalanceSnapshot
from alaka.core.money import dollars_to_cents

router = APIRouter()


class ManualAccountReq(BaseModel):
    name: str
    account_class: str
    subtype: str | None = None


class BalanceReq(BaseModel):
    balance: str  # dollars as a string, parsed with Decimal (never float)
    date: dt.date | None = None


@router.get("/api/accounts/manual")
def list_manual(db: Session = Depends(get_db)):
    out = []
    for a in db.scalars(select(Account).where(Account.is_manual).order_by(Account.id)):
        s = db.scalar(select(BalanceSnapshot).where(BalanceSnapshot.account_id == a.id).order_by(BalanceSnapshot.date.desc()))
        out.append({"id": a.id, "name": a.name, "class": a.account_class,
                    "latest_balance_cents": s.current_cents if s else None, "as_of": s.date if s else None})
    return out


@router.post("/api/accounts/manual")
def add_manual(req: ManualAccountReq, db: Session = Depends(get_db)):
    try:
        a = manual.add_manual_account(db, req.name, req.account_class, req.subtype)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"id": a.id, "name": a.name, "class": a.account_class}


@router.post("/api/accounts/{account_id}/balance")
def set_balance(account_id: int, req: BalanceReq, db: Session = Depends(get_db)):
    try:
        dollars_to_cents(req.balance)
        s = manual.record_balance(db, account_id, req.balance, req.date)
    except Exception as e:
        raise HTTPException(400, str(e))
    return {"account_id": account_id, "date": s.date, "current_cents": s.current_cents}
