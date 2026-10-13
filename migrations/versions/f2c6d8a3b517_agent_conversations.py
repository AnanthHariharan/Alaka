"""agent_conversations, agent_messages: the assistant's chats, owned like every other row of user data

On Supabase both tables are locked away from the public Data API, like the rest.

Revision ID: f2c6d8a3b517
Revises: e3b9f6a41c25
Create Date: 2026-10-12 12:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f2c6d8a3b517"
down_revision: Union[str, Sequence[str], None] = "e3b9f6a41c25"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")

LOCK_DOWN = """
DO $$
DECLARE t text;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN RETURN; END IF;
  FOREACH t IN ARRAY ARRAY['agent_conversations', 'agent_messages'] LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON TABLE public.%I FROM anon, authenticated', t);
  END LOOP;
  REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM anon, authenticated;
END $$;
"""


def upgrade() -> None:
    op.create_table(
        "agent_conversations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_agent_conversations_owner_id", "agent_conversations", ["owner_id"])
    op.create_table(
        "agent_messages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("conversation_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(), nullable=False),
        sa.Column("content", JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
        sa.ForeignKeyConstraint(["conversation_id"], ["agent_conversations.id"]),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_agent_messages_owner_id", "agent_messages", ["owner_id"])
    op.create_index("ix_agent_messages_conversation_id", "agent_messages", ["conversation_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute(LOCK_DOWN)


def downgrade() -> None:
    op.drop_table("agent_messages")
    op.drop_table("agent_conversations")
