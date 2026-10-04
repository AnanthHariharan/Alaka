"""Manual accounts (no Plaid connection): a balance Ananth enters, stored as a snapshot.

Manual balances count toward net worth only, never toward cash flow or spending.
"""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.core.models import ACCOUNT_CLASSES, Account, BalanceSnapshot
from alaka.core.money import balance_to_cents, dollars_to_cents


def add_manual_account(db: Session, name: str, account_class: str, subtype: str | None = None) -> Account:
    if account_class not in ACCOUNT_CLASSES:
        raise ValueError(f"account_class must be one of {ACCOUNT_CLASSES}")
    if db.scalar(select(Account).where(Account.is_manual, Account.name == name)):
        raise ValueError(f"Manual account '{name}' already exists")
    a = Account(name=name, account_class=account_class, subtype=subtype, type="manual", is_manual=True)
    db.add(a)
    db.commit()
    return a


def record_balance(db: Session, account_id: int, balance, on: date | None = None) -> BalanceSnapshot:
    """Upsert the manual snapshot for a date. `balance` is dollars (positive; credit-class debt is negated)."""
    a = db.get(Account, account_id)
    if not a or not a.is_manual:
        raise ValueError("Not a manual account")
    on = on or date.today()
    cents = balance_to_cents(balance, a.account_class)
    snap = db.scalar(select(BalanceSnapshot).where(
        BalanceSnapshot.account_id == a.id, BalanceSnapshot.date == on, BalanceSnapshot.source == "manual"))
    if snap:
        snap.current_cents = cents
    else:
        snap = BalanceSnapshot(account_id=a.id, date=on, current_cents=cents, source="manual")
        db.add(snap)
    db.commit()
    return snap
