from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from alaka.api.deps import get_current_user_id, get_engine
from alaka.core.models import User

router = APIRouter()


@router.get("/api/me")
def me(user_id: int = Depends(get_current_user_id), engine=Depends(get_engine)):
    """Who am I signed in as. The sign-in screen calls this right after Google: 200 means welcome in, 403 `not_invited`
    means Google knows them but they are not on the invite list."""
    with Session(engine) as s:
        u = s.get(User, user_id)
        return {"id": u.id, "email": u.email, "name": u.name, "is_admin": bool(u.is_admin)}
