"""Shared test database. SQLite in memory by default; set ALAKA_TEST_DATABASE_URL (a Postgres URL) to run the
same suite against a real Postgres. The target database is wiped and recreated for every test, so point it at a
scratch database only."""
import os

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool, StaticPool

from alaka.core import models  # noqa: F401  (registers tables)
from alaka.core.db import Base


def fresh_engine():
    url = os.environ.get("ALAKA_TEST_DATABASE_URL")
    if url:
        eng = create_engine(url, poolclass=NullPool)  # no lingering connections between tests
        with eng.begin() as c:  # earlier tests leave sessions open (idle in transaction); they would block DROP TABLE
            c.execute(text("select pg_terminate_backend(pid) from pg_stat_activity "
                           "where datname = current_database() and pid <> pg_backend_pid()"))
        Base.metadata.drop_all(eng)
    else:
        eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return eng
