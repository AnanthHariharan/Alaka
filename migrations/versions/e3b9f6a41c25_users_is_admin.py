"""users.is_admin: who may see the list of people

Revision ID: e3b9f6a41c25
Revises: d7a1c3e9b402
Create Date: 2026-10-08 12:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e3b9f6a41c25"
down_revision: Union[str, Sequence[str], None] = "d7a1c3e9b402"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()))
    # The owner is the only admin. Nobody else becomes one except by a deliberate change in the database.
    op.execute("UPDATE users SET is_admin = true WHERE lower(email) = 'ananthhariharan1@gmail.com'")


def downgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.drop_column("is_admin")
