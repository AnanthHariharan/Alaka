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


def _reset_postgres(conn):
    """Empty the scratch Postgres. Earlier tests may leave sessions open (idle in a transaction); they would block DROP."""
    conn.execute(text("select pg_terminate_backend(pid) from pg_stat_activity "
                      "where datname = current_database() and pid <> pg_backend_pid()"))
    conn.execute(text("drop schema public cascade")); conn.execute(text("create schema public"))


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
        _reset_postgres(conn)
        command.upgrade(_cfg(conn), "head")
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert diff == [], diff


@pytest.mark.skipif(not PG, reason="needs ALAKA_TEST_DATABASE_URL (Postgres)")
def test_postgres_migration_downgrade_then_upgrade_roundtrips():
    eng = create_engine(PG, poolclass=NullPool)
    with eng.begin() as conn:
        _reset_postgres(conn)
        cfg = _cfg(conn)
        command.upgrade(cfg, "head"); command.downgrade(cfg, "13e50b49bbb1"); command.upgrade(cfg, "head")
        assert compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata) == []


def _owner_migration_flow(eng):
    """The owner migration: a database that already holds someone's money gives it all to Ananth (user 1); a brand-new
    database stays empty so `alaka db copy` can fill it (that tool refuses a target that has data)."""
    with eng.begin() as conn:
        command.upgrade(_cfg(conn), "c4e8a1d27f90")
        conn.execute(text("insert into items (plaid_item_id, institution_name, access_token_enc, status) values ('i', 'Chase', :b, 'healthy')"), {"b": b"\x00"})
        conn.execute(text("insert into accounts (id, item_id, name, account_class, is_manual) values (1, 1, 'Checking', 'cash', false)"))
        conn.execute(text("insert into transactions (plaid_transaction_id, account_id, posted_date, amount_cents, description, pending, removed) "
                          "values ('t', 1, '2026-03-01', -500, 'Coffee', false, false)"))
        conn.execute(text("insert into rules (merchant_pattern, category) values ('cafe', 'food_and_drink')"))
        conn.execute(text("insert into budgets (category, monthly_cents) values ('housing', 150000)"))
    with eng.begin() as conn:
        command.upgrade(_cfg(conn), "head")
    with eng.begin() as conn:
        assert conn.execute(text("select id, email, name from users")).all() == [(1, "ananthhariharan1@gmail.com", "Ananth Hariharan")]
        for t in ("items", "accounts", "transactions", "rules", "budgets"):
            assert tuple(conn.execute(text(f"select count(*), min(owner_id), max(owner_id) from {t}")).one()) == (1, 1, 1), t
        assert conn.execute(text("select category, monthly_cents from budgets")).all() == [("housing", 150000)]
        assert conn.execute(text("select email from users where is_admin")).all() == [("ananthhariharan1@gmail.com",)]   # only the owner
        conn.execute(text("insert into users (email, name) values ('b@example.test', 'B')"))           # the next person gets id 2
        assert conn.execute(text("select is_admin from users where email = 'b@example.test'")).scalar() in (False, 0)   # nobody else by default
        assert conn.execute(text("select max(id) from users")).scalar() == 2
        conn.execute(text("insert into budgets (owner_id, category, monthly_cents) values (2, 'housing', 1)"))   # same category, other person


def test_existing_data_becomes_ananths_on_sqlite(tmp_path):
    _owner_migration_flow(create_engine(f"sqlite:///{tmp_path / 'old.db'}", poolclass=NullPool))


@pytest.mark.skipif(not PG, reason="needs ALAKA_TEST_DATABASE_URL (Postgres)")
def test_existing_data_becomes_ananths_on_postgres():
    eng = create_engine(PG, poolclass=NullPool)
    with eng.begin() as conn:
        _reset_postgres(conn)
    _owner_migration_flow(eng)


def test_a_fresh_database_gets_no_users(tmp_path):
    fresh = create_engine(f"sqlite:///{tmp_path / 'fresh.db'}", poolclass=NullPool)
    with fresh.begin() as conn:
        command.upgrade(_cfg(conn), "head")
    with fresh.connect() as conn:
        assert conn.execute(text("select count(*) from users")).scalar() == 0
