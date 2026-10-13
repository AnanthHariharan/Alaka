"""agent_conversations.pending: a reply paused while the browser carries out a screen tool

Revision ID: a9e4b1c7d260
Revises: f2c6d8a3b517
Create Date: 2026-10-12 18:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a9e4b1c7d260"
down_revision: Union[str, Sequence[str], None] = "f2c6d8a3b517"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("agent_conversations") as b:
        b.add_column(sa.Column("pending", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("agent_conversations") as b:
        b.drop_column("pending")
