from collections.abc import Iterator

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session, sessionmaker

from alaka.core import scope, users
from alaka.core.db import make_engine
from alaka.plaid_io.client import plaid_client

_engine = None


def get_engine():
    global _engine
    if _engine is None:
        _engine = make_engine()
    return _engine


def get_current_user_id(engine=Depends(get_engine)) -> int:
    """The seam for sign-in: today the person is chosen by configuration (core/users.py); once login exists this
    reads the session cookie instead. Everything downstream only ever sees an id."""
    with sessionmaker(engine)() as s:
        try:
            return users.resolve_default(s).id
        except users.NoSuchUser:
            raise HTTPException(503, "no user is configured")


def get_db(owner_id: int = Depends(get_current_user_id), engine=Depends(get_engine)) -> Iterator[Session]:
    s = scope.bind(sessionmaker(engine, expire_on_commit=False)(), owner_id)
    try:
        yield s
    finally:
        s.close()


def get_plaid():
    return plaid_client()
