"""Local/sandbox-only helpers. Not registered at all in production (see api/main.py)."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from alaka.api.deps import get_db, get_plaid
from alaka.api.links import _item_out
from alaka.core.config import load_config
from alaka.plaid_io import link

router = APIRouter()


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


