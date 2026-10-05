"""money columns to BIGINT and JSON columns to JSONB (Postgres only)

SQLite integers are already 64-bit and its JSON is text, so this is a no-op there.

Revision ID: a7c3e5f10b22
Revises: 13e50b49bbb1
Create Date: 2026-10-05 12:30:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a7c3e5f10b22"
down_revision: Union[str, Sequence[str], None] = "13e50b49bbb1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MONEY = [("balance_snapshots", "current_cents"), ("balance_snapshots", "available_cents"), ("transactions", "amount_cents"),
         ("holdings", "value_cents"), ("holdings", "cost_basis_cents"), ("investment_transactions", "amount_cents"),
         ("budgets", "monthly_cents"), ("credit_liabilities", "minimum_payment_cents"),
         ("credit_liabilities", "last_statement_balance_cents"), ("credit_liabilities", "last_payment_cents")]
JSONS = [("transactions_raw", "payload"), ("investment_transactions", "payload"), ("classifications", "tags"),
         ("rules", "tags"), ("jev_cache", "answer"), ("credit_liabilities", "aprs"), ("sync_runs", "report")]


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for t, c in MONEY:
        op.alter_column(t, c, type_=sa.BigInteger(), existing_type=sa.Integer())
    for t, c in JSONS:
        op.alter_column(t, c, type_=postgresql.JSONB(), existing_type=sa.JSON(), postgresql_using=f"{c}::jsonb")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for t, c in JSONS:
        op.alter_column(t, c, type_=sa.JSON(), existing_type=postgresql.JSONB(), postgresql_using=f"{c}::json")
    for t, c in MONEY:
        op.alter_column(t, c, type_=sa.Integer(), existing_type=sa.BigInteger())
