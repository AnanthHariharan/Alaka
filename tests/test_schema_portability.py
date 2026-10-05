"""Things that behave differently on Postgres than on SQLite. Run with ALAKA_TEST_DATABASE_URL to exercise Postgres."""
from datetime import date

from sqlalchemy import inspect
from sqlalchemy.orm import sessionmaker
from sqlalchemy.types import BigInteger

from alaka.core import models
from alaka.core.db import Base
from tests.conftest import fresh_engine

HUGE = 5_000_000_000  # $50M in cents: overflows a 32-bit INTEGER


def test_money_columns_hold_values_beyond_32_bits():
    eng = fresh_engine()
    s = sessionmaker(eng)()
    a = models.Account(name="Big", account_class="investment")
    s.add(a); s.flush()
    t = models.Transaction(plaid_transaction_id="x", account_id=a.id, posted_date=date(2026, 1, 1), amount_cents=-HUGE, description="d")
    s.add_all([t, models.BalanceSnapshot(account_id=a.id, date=date(2026, 1, 1), current_cents=HUGE, available_cents=HUGE, source="manual"),
               models.Holding(account_id=a.id, as_of=date(2026, 1, 1), security_id="s", quantity="1", value_cents=HUGE, cost_basis_cents=HUGE),
               models.Budget(category="housing", monthly_cents=HUGE)])
    s.commit()
    assert s.get(models.Transaction, t.id).amount_cents == -HUGE
    s.close()


def test_every_cents_column_is_biginteger():
    """Guards against a new money column being added as a 32-bit INTEGER."""
    bad = [f"{t.name}.{c.name}" for t in Base.metadata.tables.values() for c in t.columns
           if c.name.endswith("_cents") and not isinstance(c.type, BigInteger)]
    assert bad == []


def test_database_url_normalization_and_engine_settings():
    from alaka.core.db import make_engine, normalize_url
    assert normalize_url("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_url("postgresql://u:p@h/db?sslmode=require") == "postgresql+psycopg://u:p@h/db?sslmode=require"
    assert normalize_url("postgresql+psycopg://u@h/db") == "postgresql+psycopg://u@h/db"
    assert normalize_url("sqlite:///x.db") == "sqlite:///x.db"
    e = make_engine("postgres://u:p@localhost:5433/db")   # building the engine does not connect
    assert e.dialect.name == "postgresql" and e.pool.__class__.__name__ == "NullPool"
