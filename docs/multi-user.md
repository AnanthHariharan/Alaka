# Multi-user (step 2: owners and isolation)

Status: **built on branch `multi-user-owner`; not deployed.** Sign-in (step 3) does not exist yet: the person is chosen by
configuration (`ALAKA_USER_EMAIL`, or the only user). With one user, nothing changes.

## The rule
Each person's data is invisible and untouchable to the others. This is enforced in the database layer, not by remembering
to add a filter in every endpoint.

- `users` table; Ananth Hariharan is user 1. Every table of user data (13 of them) has a required `owner_id`.
  Not owned on purpose: `users`, `jev_cache` (content-hash cache of model answers, never listed or returned),
  `sync_lock` (the one global lease). A test fails if a new table forgets an owner.
- Budgets are one per (person, category), so two people can each have a "housing" budget.
- `core/scope.py`: every ORM session carries its person. Hooks add `WHERE owner_id = me` to every SELECT, UPDATE and
  DELETE that touches an owned table (found by the tables in the statement, not by ORM entities: `select(count()).select_from(X)`
  names no entity and once slipped through), stamp every new row with the owner, and refuse writes across people. A session
  with no person raises `ScopeError` instead of returning everything.
- API: `get_current_user_id` is the seam for sign-in. `get_db` binds the session to that person.
- Daily refresh (`/api/cron/refresh`, `alaka refresh`): one person at a time; one failure doesn't stop the rest; the
  dead-man ping fires only if everyone succeeded. CLI: `alaka user add EMAIL NAME`, `alaka user list`, `--user` on `sync`/`refresh`.
- Supabase: the migration also locks `users` away from the public Data API.

## Known limits (honest list)
- Raw SQL / Core `Table` queries run through a Session are not scoped. App code has none (checked); only the whole-database
  admin tools (copy, backup, restore) use raw SQL. Postgres row-level security is the planned second layer.
- `jev_cache` is shared. It is keyed by a hash of the transaction text and never enumerated, so nobody can read another
  person's entries, but a cache hit can come from someone else's identical transaction.
- Per-person settings still in `config.yaml` (employer names, reimbursement patterns, ambiguous merchants, categories):
  shared by everyone for now.

## Deploying (order matters)
The new code requires the new columns. **Run the migration against the production database BEFORE the code deploys**:
`alaka db upgrade <production url>` (Ananth becomes user 1 and owns everything already there). Writes from the old code
fail after the migration until the new code is live, so do both close together; reads keep working.
`alaka db copy` into a fresh database still works: a brand-new database gets no user from the migration, and the copy
brings users along.

## Tests
`tests/test_isolation.py` (16): structure, fail-closed, every read endpoint, joins/subqueries/counts, bulk delete/update,
matching re-run, stamping, cross-owner writes, acting on someone else's ids, who-am-I, per-person daily refresh.
`tests/test_migrations.py`: existing data becomes Ananth's on SQLite and Postgres; a fresh database stays empty.

# Step 3: sign-in (backend half; branch `auth-backend`)

Status: **server side built and tested; not deployed; the browser half is separate (sign-in page UI in progress, Supabase
client wiring still to do).** Nothing changes in production until `ALAKA_AUTH=supabase` is set.

## How it works
1. The browser signs in with Google through Supabase Auth and holds a signed pass (a JWT).
2. Every `/api` request carries it as `Authorization: Bearer <pass>`.
3. `api/deps.get_current_user_id` runs on **every** request (it is an app-level dependency, so no route can forget it).
   With `auth=supabase` it verifies the pass (`core/supabase_auth.py`), takes the email and finds that person in the
   `users` table: **the users table is the invite list**. `alaka user add EMAIL NAME` invites someone.
4. Not signed in: `401` (`unauthorized`, or `session_expired`). Signed in with Google but not invited: `403 not_invited`.
   `GET /api/me` answers who you are; the sign-in screen calls it right after Google.

## What the verifier insists on
Signature against the project's public ES256/RS256 keys (JWKS, cached), algorithm list fixed in code (never HS*, never
`none`, so the public-key-as-HMAC-secret trick fails), issuer, audience `authenticated`, expiry, a Google provider and an
email Google has verified. Fails closed: if the key fetch fails, that is a 401.

## Not covered by sign-in on purpose
The page shell, `/link`, `/oauth-return` and static files (no data in them; the browser can't attach a header to a page
navigation), `/api/health`, and `/api/cron/*` (its own `CRON_SECRET`). A test walks the whole route table and fails if any
other `/api` route answers a visitor with no pass.

## Settings
`ALAKA_AUTH=supabase` and `SUPABASE_URL=https://<project>.supabase.co` (not secrets). Default is `dev`: the person is
`ALAKA_USER_EMAIL` or the only user, which is what production does today behind the Vercel gate. The CSP now allows the
browser to reach `https://fnzgdlutmoqerojzyvqg.supabase.co`.

## Rollout (order matters)
1. Merge, run the user migration on production (see above), deploy. Still `auth=dev`, Vercel gate still on: no change.
2. Finish the browser half; set `ALAKA_AUTH=supabase` + `SUPABASE_URL` in Vercel; sign in and check everything works.
3. `alaka staging probe https://alaka.hariharan.uk --app-auth` : a stranger must get 401 from every API route.
4. Only then turn off Vercel Authentication, so the other three can reach the site. Re-run the probe.

## Still to do
- Browser: Supabase client, attach the pass to every API call, sign-in flow, handle 401/403 (the UI session defines the
  `useAuth` interface this plugs into).
- The Plaid link page (`/link`, `/oauth-return`, `static/link.js`) is a separate page and must attach the pass too.
- Google Cloud OAuth client + Supabase dashboard provider settings (Ananth does these; secrets never go through chat).
- Possible hardening: bind the Supabase user id to the users row on first sign-in (today the email is the identity).
