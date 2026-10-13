"""agent_actions: changes the assistant suggested, which run only when the person presses Apply

Owned like every other row of user data, and locked away from the Supabase Data API.

Revision ID: c3f7e2a9b814
Revises: a9e4b1c7d260
Create Date: 2026-10-12 21:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c3f7e2a9b814"
down_revision: Union[str, Sequence[str], None] = "a9e4b1c7d260"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")

LOCK_DOWN = """
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN RETURN; END IF;
  ALTER TABLE public.agent_actions ENABLE ROW LEVEL SECURITY;
  REVOKE ALL ON TABLE public.agent_actions FROM anon, authenticated;
END $$;
"""


def upgrade() -> None:
    op.create_table(
        "agent_actions",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("conversation_id", sa.Integer(), nullable=False),
        sa.Column("tool", sa.String(), nullable=False),
        sa.Column("args", JSON, nullable=False),
        sa.Column("preview", JSON, nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("outcome", sa.String(), nullable=True),
        sa.Column("reported", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.ForeignKeyConstraint(["conversation_id"], ["agent_conversations.id"]),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_agent_actions_owner_id", "agent_actions", ["owner_id"])
    op.create_index("ix_agent_actions_conversation_id", "agent_actions", ["conversation_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute(LOCK_DOWN)


def downgrade() -> None:
    op.drop_table("agent_actions")
