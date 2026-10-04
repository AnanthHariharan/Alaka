from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from alaka.core import manual
from alaka.core.db import Base
from alaka.core import models  # noqa: F401
from alaka.core.models import BalanceSnapshot


@pytest.fixture
def db():
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    return sessionmaker(e)()


def test_manual_account_and_balance_upsert(db):
    a = manual.add_manual_account(db, "Human Interest 401(k)", "retirement")
    manual.record_balance(db, a.id, "12345.67", date(2026, 10, 1))
    manual.record_balance(db, a.id, "13000.00", date(2026, 10, 1))  # same day -> replaced
    manual.record_balance(db, a.id, "13500.10", date(2026, 11, 1))
    snaps = db.query(BalanceSnapshot).order_by(BalanceSnapshot.date).all()
    assert [(s.current_cents, s.source) for s in snaps] == [(1300000, "manual"), (1350010, "manual")]


def test_validation(db):
    with pytest.raises(ValueError):
        manual.add_manual_account(db, "x", "bogus")
    a = manual.add_manual_account(db, "HSA", "hsa")
    with pytest.raises(ValueError):
        manual.add_manual_account(db, "HSA", "hsa")
    with pytest.raises(ValueError):
        manual.record_balance(db, 999, "1")
    assert a.is_manual and a.item_id is None
