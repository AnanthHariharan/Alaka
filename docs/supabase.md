# Supabase database (7 Oct 2026)

Status: **schema stood up and locked down on a new Supabase project (us-east-2, Postgres 17). No data copied, nothing
pointed at it yet; production still runs on Neon.**

## Why
The multi-user plan needs a login for family. Supabase bundles auth, so it can supply the sign-in and user table instead
of us building them. The app only uses plain Postgres through SQLAlchemy, so the database is swappable.

## What was done
- Schema created from our Alembic migrations (`alembic upgrade head --sql`), applied through the Supabase MCP.
  Verified identical to a fresh local Postgres build: 111/111 columns and 26/26 indexes (matching hashes).
- **Data API locked down** (migration `c4e8a1d27f90`): Supabase exposes every `public` table to the `anon` and
  `authenticated` roles via PostgREST. Alaka never uses that API (the backend connects as the owner, which bypasses
  RLS), so all 16 tables have RLS enabled with no policies and those roles have zero grants. The migration is a no-op
  on databases without those roles. `alembic_version` on Supabase is at `c4e8a1d27f90`.
- Advisor (security): 16 INFO notices "RLS enabled, no policies". Intended: deny-all.

## Not done
- The test suite has not run *through the Supabase pooler* (needs the database password, which is yours to enter).
- No data copied. Use `alaka db copy` + `alaka db parity` (+ `--reencrypt-tokens`) only after the pooler run passes.
- Vercel `DATABASE_URL` still points at Neon.
- Auth, `owner_id` columns and per-user RLS policies are the next phase.
