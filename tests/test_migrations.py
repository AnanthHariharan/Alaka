"""Alembic must build exactly the schema the models describe. Production is created by migrations, not create_all."""
import os

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from alaka.core import models  # noqa: F401
from alaka.core.config import ROOT
from alaka.core.db import Base

PG = os.environ.get("ALAKA_TEST_DATABASE_URL")


def _cfg(conn) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["connection"] = conn
    return cfg


def test_migrations_build_a_working_sqlite_schema(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'm.db'}", poolclass=NullPool)
    with eng.begin() as conn:
        command.upgrade(_cfg(conn), "head")
    with eng.connect() as conn:
        assert {"transactions", "classifications", "links", "sync_runs"} <= set(Base.metadata.tables) & {r[0] for r in conn.execute(text("select name from sqlite_master"))}


@pytest.mark.skipif(not PG, reason="needs ALAKA_TEST_DATABASE_URL (Postgres)")
def test_postgres_migrations_match_the_models_exactly():
    eng = create_engine(PG, poolclass=NullPool)
    with eng.begin() as conn:
        conn.execute(text("drop schema public cascade")); conn.execute(text("create schema public"))
        command.upgrade(_cfg(conn), "head")
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert diff == [], diff


@pytest.mark.skipif(not PG, reason="needs ALAKA_TEST_DATABASE_URL (Postgres)")
def test_postgres_migration_downgrade_then_upgrade_roundtrips():
    eng = create_engine(PG, poolclass=NullPool)
    with eng.begin() as conn:
        conn.execute(text("drop schema public cascade")); conn.execute(text("create schema public"))
        cfg = _cfg(conn)
        command.upgrade(cfg, "head"); command.downgrade(cfg, "13e50b49bbb1"); command.upgrade(cfg, "head")
        assert compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata) == []
