import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from alaka.core.config import ROOT, load_config


class Base(DeclarativeBase):
    pass


def normalize_url(url: str) -> str:
    """Hosting providers hand out postgres:// or postgresql:// URLs; we use the psycopg 3 driver."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url


def make_engine(url: str | None = None):
    url = normalize_url(url or load_config().resolved_database_url())
    if url.startswith("sqlite:///"):
        path = Path(url.removeprefix("sqlite:///"))
        if "PYTEST_CURRENT_TEST" in os.environ and (ROOT / "data") in path.resolve().parents:
            raise RuntimeError("refusing to open the real database from a test (isolation failure)")
        path.parent.mkdir(parents=True, exist_ok=True)
    if url.startswith("postgresql"):
        # Serverless: every invocation is short-lived, so no client-side pool (the host's pooler shares connections).
        # prepare_threshold=None: server-side prepared statements break behind a transaction-mode pooler (PgBouncer).
        return create_engine(url, poolclass=NullPool, pool_pre_ping=True, connect_args={"prepare_threshold": None})
    return create_engine(url)


@contextmanager
def session_scope(engine=None, owner_id: int | None = None, email: str | None = None) -> Iterator[Session]:
    """A session acting for one user: `owner_id`, else the user named by `email` / ALAKA_USER_EMAIL / the only user."""
    from alaka.core import scope, users

    engine = engine or make_engine()
    s = sessionmaker(engine, expire_on_commit=False)()
    try:
        scope.bind(s, owner_id if owner_id is not None else users.resolve_default(s, email).id)
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
