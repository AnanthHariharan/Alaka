"""Supabase: no access for the public Data API roles

Supabase exposes every table in `public` through PostgREST to the `anon` and `authenticated` roles. Alaka never uses
that API (the backend connects as the owner, which bypasses RLS), so every table gets RLS enabled with no policies and
those roles lose all privileges. Does nothing on a database without those roles (local Postgres, SQLite).

Revision ID: c4e8a1d27f90
Revises: b81d4c2e9f33
Create Date: 2026-10-07 22:00:00
"""
from typing import Sequence, Union

from alembic import op

revision: str = "c4e8a1d27f90"
down_revision: Union[str, Sequence[str], None] = "b81d4c2e9f33"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LOCK_DOWN = """
DO $$
DECLARE t text;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN RETURN; END IF;
  FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON TABLE public.%I FROM anon, authenticated', t);
  END LOOP;
  REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM anon, authenticated;
  ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon, authenticated;
  ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM anon, authenticated;
END $$;
"""


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(LOCK_DOWN)


def downgrade() -> None:
    pass  # re-opening the public API is never what you want
