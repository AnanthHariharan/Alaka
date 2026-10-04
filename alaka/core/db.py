from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from alaka.core.config import load_config


class Base(DeclarativeBase):
    pass


def make_engine(url: str | None = None):
    url = url or load_config().resolved_database_url()
    if url.startswith("sqlite:///"):
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    return create_engine(url)


@contextmanager
def session_scope(engine=None) -> Iterator[Session]:
    engine = engine or make_engine()
    s = sessionmaker(engine, expire_on_commit=False)()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
