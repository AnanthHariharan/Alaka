"""The list of people, for the owner only.

Deliberately NOT built on the per-person session: it has to count across everyone, so it reads aggregates straight from a
Core connection (which the isolation hooks don't cover) and returns a fixed set of fields. No balances, no transactions,
no bank names: only who has an account and whether their bank connections look healthy. A test pins the exact fields."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select

from alaka.api.deps import get_current_user_id, get_engine
from alaka.core.models import Item, User

router = APIRouter()


def require_admin(user_id: int = Depends(get_current_user_id), engine=Depends(get_engine)) -> int:
    with engine.connect() as c:
        if not c.execute(select(User.is_admin).where(User.id == user_id)).scalar():
            raise HTTPException(403, "admin_only")
    return user_id


@router.get("/api/admin/users")
def list_people(admin_id: int = Depends(require_admin), engine=Depends(get_engine)):
    items, users = Item.__table__, User.__table__
    banks = (select(items.c.owner_id, func.count().label("banks"),
                    func.count().filter(items.c.status != "healthy").label("needs_attention"),
                    func.max(items.c.last_synced_at).label("last_synced_at"))
             .group_by(items.c.owner_id).subquery())
    q = (select(users.c.id, users.c.name, users.c.email, users.c.created_at, users.c.is_admin, banks.c.banks,
                banks.c.needs_attention, banks.c.last_synced_at)
         .outerjoin(banks, banks.c.owner_id == users.c.id).order_by(users.c.id))
    with engine.connect() as c:
        return [{"id": r.id, "name": r.name, "email": r.email, "joined": r.created_at, "is_admin": bool(r.is_admin),
                 "is_you": r.id == admin_id, "banks": r.banks or 0, "needs_attention": r.needs_attention or 0,
                 "last_synced_at": r.last_synced_at} for r in c.execute(q)]
