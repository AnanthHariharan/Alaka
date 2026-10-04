from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.api.deps import get_db, get_plaid
from alaka.core.config import load_config
from alaka.core.models import Account, Item
from alaka.plaid_io import link
from alaka.plaid_io.client import PlaidCallError

router = APIRouter()
STATIC = Path(__file__).parent / "static"


class TokenReq(BaseModel):
    kind: str


class ExchangeReq(BaseModel):
    public_token: str
    institution_id: str | None = None
    institution_name: str


def _item_out(i: Item, db: Session) -> dict:
    accts = db.scalars(select(Account).where(Account.item_id == i.id)).all()
    return {
        "id": i.id, "institution": i.institution_name, "institution_id": i.institution_id,
        "status": i.status, "last_synced_at": i.last_synced_at,
        "accounts": [{"id": a.id, "name": a.name, "mask": a.mask, "subtype": a.subtype, "class": a.account_class} for a in accts],
    }


@router.get("/link", include_in_schema=False)
def link_page():
    return FileResponse(STATIC / "link.html")


@router.get("/api/items")
def list_items(db: Session = Depends(get_db)):
    return [_item_out(i, db) for i in db.scalars(select(Item).order_by(Item.id))]


@router.get("/api/link/connected")
def connected(db: Session = Depends(get_db)):
    return sorted(link.connected_institution_ids(db))


@router.post("/api/link/token")
def link_token(req: TokenReq, plaid=Depends(get_plaid)):
    try:
        return {"link_token": link.create_link_token(plaid, req.kind)}
    except ValueError as e:
        raise HTTPException(400, str(e))
    except PlaidCallError as e:
        raise HTTPException(502, str(e))


@router.post("/api/link/exchange")
def link_exchange(req: ExchangeReq, db: Session = Depends(get_db), plaid=Depends(get_plaid)):
    try:
        item = link.exchange_public_token(plaid, db, req.public_token, req.institution_id, req.institution_name)
    except link.DuplicateInstitution as e:
        raise HTTPException(409, str(e))
    except PlaidCallError as e:
        raise HTTPException(502, str(e))
    return _item_out(item, db)


@router.post("/api/items/{item_id}/reconnect-token")
def reconnect_token(item_id: int, db: Session = Depends(get_db), plaid=Depends(get_plaid)):
    item = db.get(Item, item_id) or _404()
    try:
        return {"link_token": link.create_update_token(plaid, item)}
    except PlaidCallError as e:
        raise HTTPException(502, str(e))


@router.post("/api/items/{item_id}/refresh-status")
def refresh_status(item_id: int, db: Session = Depends(get_db), plaid=Depends(get_plaid)):
    """Call after update-mode Link succeeds (no token exchange needed) or to re-check health."""
    item = db.get(Item, item_id) or _404()
    link.refresh_item_status(plaid, db, item)
    return _item_out(item, db)


@router.post("/api/dev/sandbox-link", include_in_schema=False)
def dev_sandbox_link(institution_id: str = "ins_109508", db: Session = Depends(get_db), plaid=Depends(get_plaid)):
    """Sandbox only: create an item without the Link UI, for end-to-end testing."""
    if load_config().plaid_env != "sandbox":
        raise HTTPException(403, "sandbox only")
    from plaid.model.products import Products
    from plaid.model.sandbox_public_token_create_request import SandboxPublicTokenCreateRequest
    pt = plaid.sandbox_public_token_create(SandboxPublicTokenCreateRequest(institution_id=institution_id, initial_products=[Products("transactions")]))
    try:
        item = link.exchange_public_token(plaid, db, pt["public_token"], institution_id, "Sandbox " + institution_id)
    except link.DuplicateInstitution as e:
        raise HTTPException(409, str(e))
    return _item_out(item, db)


def _404():
    raise HTTPException(404, "item not found")
