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

Status: **server side and browser half built and tested; not deployed. The browser half sits behind `VITE_AUTH` (see
below); Google itself is not configured yet.** Nothing changes in production until `ALAKA_AUTH=supabase` is set.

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

## Browser half (branch `auth-browser`)
Built behind a build flag. **`VITE_AUTH=supabase` turns real sign-in on**; without it the app behaves exactly as before
(mock user, no Supabase code downloaded, no `Authorization` header). The owner sets it in Vercel at cutover, together with
`ALAKA_AUTH=supabase` and `SUPABASE_URL` (rollout step 2 above); both sides flip, then redeploy.

- `web/src/auth.tsx`: the real provider (supabase-js, PKCE, session kept in localStorage, auto-refresh). After Google it asks
  `/api/me`: 200 signed in; `403 not_invited` shows the not-invited screen and forgets the session so the next click can pick
  another account; `401` gets one refresh then `session_expired`; anything else is `failed`. Sign-out also empties the data cache.
- `web/src/api.ts` sends `Authorization: Bearer` on every request (via `session.ts`); a `401` signs out with "session expired".
- Settings shows who is signed in and a Sign out button (only when the flag is on).
- `/link` and `/oauth-return` (`static/link.js`, logic in `link-logic.js`) read the pass supabase-js keeps in localStorage
  (`sb-fnzgdlutmoqerojzyvqg-auth-token`) and send it. They cannot refresh it. Expired or rejected: a calm line and a link to
  open alakā (which refreshes it). If it lapsed during a bank trip, the pending Link session is kept and reloading the
  `/oauth-return` address resumes it after the app has refreshed the pass. With no Supabase session at all (today's
  `auth=dev`) nothing is sent and nothing is blocked.

### Manual test, once Google is configured (build with `VITE_AUTH=supabase`, server with `ALAKA_AUTH=supabase`)
1. Open the site in a private window: you land on **Sign in**. The address bar shows no `code=` or `#access_token`.
2. Sign in with an invited Google account: you reach the Overview; Settings shows your name and email.
3. Reload: still signed in. Sign out in Settings: back at Sign in; the browser Back button shows no data.
4. Sign in with a Google account that is NOT invited: "This Google account isn't on the invitation list." Click
   "Use a different Google account": Google shows the account picker, and an invited one works.
5. While signed in, open `/link`: accounts load. Delete the `sb-…-auth-token` key in DevTools > Application > Local
   Storage and click Link: "Your sign-in has ended." with a link to open alakā.
6. Link a bank that uses OAuth (Chase): after returning to `/oauth-return` it resumes and links.
7. In DevTools > Network, any `/api/*` request has an `Authorization: Bearer` header; none appears in a URL.

## People page (owner only; branch `admin-people-ui`)
`/settings/people`, linked from Settings only when `/api/me` says `is_admin` (`useAuth().user.isAdmin`; the mock is not an
admin unless `VITE_AUTH_MOCK_ADMIN=1`). It reads `GET /api/admin/users` and shows name, email, joined, banks linked,
"needs a look" (only when above zero), and last sync; never balances or bank names, read only. A non-admin who types the
address sees "Page not found" and no admin request is made; a 403 from the server shows a calm message. The server's 403 is
the real lock. Dev builds only: `?preview=people|empty|forbidden|error` shows each state with no server.

## Still to do
- Google Cloud OAuth client + Supabase dashboard provider settings (Ananth does these; secrets never go through chat),
  then the manual test above, then rollout steps 2-4.
- Possible hardening: bind the Supabase user id to the users row on first sign-in (today the email is the identity).
- After a real Google round trip the visitor lands on `/`, not the page they first asked for (the app only remembers it
  across the in-app redirect).

# Admin: who the platform's people are

`users.is_admin` (set by migration for ananthhariharan1@gmail.com only; no endpoint can change it).
`GET /api/admin/users` (admin only, otherwise `403 admin_only`) returns, per person: id, name, email, joined, is_admin, is_you,
number of linked banks, how many need attention, last sync time. Never balances, transactions or bank names; a test pins the
exact field list. It reads aggregates through a Core connection on purpose (it must count across everyone, which the
per-person session hooks forbid) and nothing else does. `GET /api/me` now includes `is_admin` so the browser can show the page.
To make someone else an admin: a deliberate SQL `update users set is_admin = true ...` on the database.
