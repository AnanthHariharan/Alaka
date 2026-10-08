"""users, and an owner on every row of user data

Adds the users table. A database that already holds data gets Ananth as user 1 and every existing row is assigned to him. Budgets move from one row per
category to one row per (owner, category). On Supabase the new table is locked away from the public Data API too.

Revision ID: d7a1c3e9b402
Revises: c4e8a1d27f90
Create Date: 2026-10-08 09:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d7a1c3e9b402"
down_revision: Union[str, Sequence[str], None] = "c4e8a1d27f90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OWNED = ["items", "accounts", "balance_snapshots", "transactions_raw", "transactions", "holdings",
         "investment_transactions", "classifications", "rules", "links", "credit_liabilities", "sync_runs"]

LOCK_DOWN = """
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN RETURN; END IF;
  ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
  REVOKE ALL ON TABLE public.users FROM anon, authenticated;
  REVOKE ALL ON SEQUENCE public.users_id_seq FROM anon, authenticated;
END $$;
"""


def upgrade() -> None:
    users = op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email"))
    bind = op.get_bind()
    has_data = any(bind.execute(sa.text(f"SELECT 1 FROM {t} LIMIT 1")).first() for t in OWNED + ["budgets"])
    if has_data:
        # An existing installation is Ananth's: he becomes user 1 and owns everything already here. A brand-new database
        # stays empty so that `alaka db copy` (which refuses a non-empty target) can fill it, users included.
        op.bulk_insert(users, [{"id": 1, "email": "ananthhariharan1@gmail.com", "name": "Ananth Hariharan"}])
        if bind.dialect.name == "postgresql":
            op.execute("SELECT setval(pg_get_serial_sequence('users', 'id'), 1)")  # the next user gets id 2
    if bind.dialect.name == "postgresql":
        op.execute(LOCK_DOWN)

    for t in OWNED:
        with op.batch_alter_table(t) as b:
            b.add_column(sa.Column("owner_id", sa.Integer(), nullable=True))
        op.execute(f"UPDATE {t} SET owner_id = 1")
        with op.batch_alter_table(t) as b:
            b.alter_column("owner_id", existing_type=sa.Integer(), nullable=False)
            b.create_foreign_key(f"fk_{t}_owner_id_users", "users", ["owner_id"], ["id"])
            b.create_index(f"ix_{t}_owner_id", ["owner_id"])

    # budgets: the primary key changes from (category) to (owner_id, category), so rebuild the table.
    op.create_table(
        "budgets_new",
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("category", sa.String(), nullable=False),
        sa.Column("monthly_cents", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "category"))
    op.execute("INSERT INTO budgets_new (owner_id, category, monthly_cents) SELECT 1, category, monthly_cents FROM budgets")
    op.drop_table("budgets")
    op.rename_table("budgets_new", "budgets")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE budgets RENAME CONSTRAINT budgets_new_pkey TO budgets_pkey")


def downgrade() -> None:
    op.create_table("budgets_old", sa.Column("category", sa.String(), nullable=False),
                    sa.Column("monthly_cents", sa.BigInteger(), nullable=False), sa.PrimaryKeyConstraint("category"))
    op.execute("INSERT INTO budgets_old (category, monthly_cents) SELECT category, monthly_cents FROM budgets WHERE owner_id = 1")
    op.drop_table("budgets")
    op.rename_table("budgets_old", "budgets")
    for t in reversed(OWNED):
        with op.batch_alter_table(t) as b:
            b.drop_index(f"ix_{t}_owner_id")
            b.drop_constraint(f"fk_{t}_owner_id_users", type_="foreignkey")
            b.drop_column("owner_id")
    op.drop_table("users")
