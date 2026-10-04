from collections.abc import Iterator

from sqlalchemy.orm import Session, sessionmaker

from alaka.core.db import make_engine
from alaka.plaid_io.client import plaid_client

_engine = None


def get_engine():
    global _engine
    if _engine is None:
        _engine = make_engine()
    return _engine


def get_db() -> Iterator[Session]:
    s = sessionmaker(get_engine(), expire_on_commit=False)()
    try:
        yield s
    finally:
        s.close()


def get_plaid():
    return plaid_client()
