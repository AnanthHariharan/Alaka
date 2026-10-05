"""sync_lock: database lease replacing the file lock

Revision ID: b81d4c2e9f33
Revises: a7c3e5f10b22
Create Date: 2026-10-05 12:45:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b81d4c2e9f33"
down_revision: Union[str, Sequence[str], None] = "a7c3e5f10b22"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table("sync_lock",
                    sa.Column("id", sa.Integer(), nullable=False),
                    sa.Column("owner", sa.String(), nullable=True),
                    sa.Column("locked_until", sa.DateTime(), nullable=True),
                    sa.PrimaryKeyConstraint("id"))


def downgrade() -> None:
    op.drop_table("sync_lock")
