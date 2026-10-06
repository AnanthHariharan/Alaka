# Phase 7: deploying Alaka to https://alaka.hariharan.uk (Vercel + Postgres)

Status: **7a–7e DONE: production is live at https://alaka.hariharan.uk with real data (6 Oct 2026).** Sections 1–12 below are the original plan; the Progress list records what actually happened, including where it differed.

## Decision log

| | Decision | Notes |
|---|---|---|
| A | **Vercel**, personal account, one new project (separate from the existing hariharan.uk site) | Familiar; hosting, login and secrets in one dashboard |
| B | **Hosted Postgres** (candidate: Neon via the Vercel Marketplace) | Required: serverless functions have no persistent disk. Verify free-tier limits and restore features before committing |
| C | **React + Vite + TypeScript**, built to static files, same Vercel project | One address, no cross-origin rules |
| D | **No Plaid webhooks** | A public webhook URL would need a hole in the login gate; the daily refresh is enough |
| E | **Login = Vercel Authentication, "All Deployments"** (production domain included), personal account only | Cloudflare Access is not used. 2FA/passkey on the Vercel account is mandatory: it is now the only gate |

## Progress

- **7a DONE (local only, nothing deployed).** The app and all tests run on a real Postgres 16. Findings and changes:
  - Postgres enforces foreign keys, SQLite does not: one test deleted rows in the wrong order. Your real data has **no orphaned rows**, and the copy tool now checks for them.
  - Money columns are `BigInteger` (a 32-bit INTEGER overflows near $21M); JSON columns are JSONB on Postgres. A hand-written Alembic migration does this, and a test fails if the migrations ever drift from the models.
  - The sync lock is now a database **lease** (atomic claim, expires if a run crashes) instead of a lock file, so it works across serverless instances. Verified with 12 concurrent claimers: exactly one wins.
  - Engine settings for hosted Postgres: `postgres://` URLs normalized, no client-side pool, server-side prepared statements off (they break behind a transaction-mode pooler).
  - `alaka db upgrade`, `alaka db copy` (orphan check, refuses a non-empty target, preserves ids, fixes id counters, verifies per-table row counts and content hashes) and `alaka db parity` (13 dashboard computations compared across two databases).
  - **Real-data rehearsal:** your 863 transactions and 14 other tables were copied into a scratch local Postgres: 15 of 15 tables identical, 13 of 13 computations identical (net worth, spending by month, cash flow, subscriptions, review queue, accuracy). The scratch copy was then deleted.
  - Tests: 126 pass on Postgres, 120 on SQLite. Run Postgres tests with `scripts/localpg.sh start`.

- **7b DONE (local only, nothing deployed).** Serverless and production hardening:
  - **Secrets:** environment variables first, Keychain as the local fallback. Production is read-only and **never invents the encryption key** (a fresh key would orphan every stored token): a missing key stops the app loudly. No keychain on the host is not a crash.
  - **Environment config:** `ALAKA_ENV`, database URL (`DATABASE_URL`/`POSTGRES_URL` are trusted **only in production**, so a stray shell variable can never point local runs at another database), Plaid redirect URI, allowed origins, rate limit.
  - **HTTP protections:** security headers (strict CSP with no inline script, nosniff, frame deny, no-referrer, `no-store` on `/api/*`), HSTS only in production and **without** `includeSubDomains`/preload, a same-origin check on every POST/PUT/PATCH/DELETE (CSRF; production requires an Origin), per-client rate limits (tight on sync/link/cron writes, none on status polling), `/docs` and the dev sandbox endpoint absent in production. The Link page's inline script moved to a file so the CSP can stay strict.
  - **Daily job:** `GET /api/cron/refresh` (constant-time bearer check against `CRON_SECRET`, disabled if unset) runs sync + classify + match under the DB lease, then pings the dead-man URL **only after a fully successful run** (`/fail` otherwise). **"Sync now"** now runs inline instead of in a background thread.
  - **Plaid OAuth:** `redirect_uri` is sent when configured; `/oauth-return` resumes the same Link session after Chase/Amex/Schwab redirect back (logic unit-tested under Node; page checked in a real browser under the strict CSP).
  - **Migration simplified:** `alaka db copy <prod url> --reencrypt-tokens` copies directly over TLS and re-seals each Plaid token under the production key as it goes (`ALAKA_TARGET_FERNET_KEY`), then proves each token decrypts to the same plaintext. No intermediate export file exists. Refuses identical keys, a wrong source key, or a non-empty target.
  - **Backups:** `alaka backup keygen | create | restore-test | restore` (age encryption via `pyrage`). The server needs only the **public** key. A restore test decrypts, rebuilds a scratch database, and verifies every table against the manifest hashes; tampering or the wrong key is rejected. Rehearsed on your real data (4,613 rows, 15 tables, 269 KB encrypted; throwaway key and file deleted).
  - **Vercel scaffolding:** `vercel.json` (cron `30 13 * * *` UTC, 300 s max duration, bundle excludes), `tool.vercel.entrypoint`, `.vercelignore` (data/, databases, keys, backups can never be uploaded). Streamlit and pandas moved to the dev group: a production-only install is 106 MB (vs 448 MB), imports with no dev-only modules, and behaves correctly (checked in a clean environment).
  - Tests: 185 pass on SQLite, 192 on Postgres.
- **7c DONE (local only, nothing deployed).** Production frontend in `web/`, built on **Node 24 LTS** (pinned in `.nvmrc` and `engines`; Vercel supports 24/22/20, defaults to 24, and Node 20 is deprecated there from 1 Oct 2026). React 19, Vite 8, TypeScript 7 (strict), React Router, TanStack Query, Recharts. Nine pages mapping 1:1 onto the existing API: Overview, Spending (drill-down by category), Cash flow, Net worth, Budgets (editable), Subscriptions, Accounts (sync now, manual balances), Review (accept/correct/always-apply/audit sample), Accuracy.
  - **Money stays integer cents** in the UI: formatting and dollar parsing use string/integer arithmetic only; round-trip tested over thousands of values.
  - **Security:** same-origin `fetch` only; no `dangerouslySetInnerHTML`; build output has no inline script, so the strict CSP holds. 5xx error text is never shown to the user. `npm audit`: 0 vulnerabilities.
  - **Performance/accessibility:** per-page code splitting (first load 302 kB, 96 kB gzipped; the 352 kB chart library loads only on chart pages); charts don't animate (reduced-motion friendly); progress bars are labelled; works at 375 px with no horizontal scroll.
  - **Served by FastAPI** (`alaka/api/spa.py`): deep links get the app, `/api/*` misses stay JSON 404s, `/docs` etc. are 404 in production, hashed assets cache for a year, `index.html` never caches, path traversal tested.
  - **Tests:** 78 frontend (Vitest), plus 217 backend on Postgres / 210 on SQLite.
  - **Test-isolation incident (fixed):** one of my new tests called `/api/sync` against an un-isolated app and wrote 10 junk sync-run rows and a stale lease into the real SQLite database (no real sync ran, no Plaid or Jev call; I removed the rows, released the lease, backed up first). The suite is now hermetic: every test gets a private temp database and an empty fake keychain, secrets and hosting variables are scrubbed, opening the real database from a test raises an error, and canary tests (`tests/test_hermetic.py`) verify it.
  - **Not done in 7c, by design:** the Vercel build wiring for `web/` (how Vercel runs `npm run build` and serves `web/dist` next to the Python function) is verified against the docs and a real deployment in 7d.
- **7d PREPARED (repo side done; the rehearsal itself needs your hands: see `docs/staging-runbook.md`).** Nothing external has been created.
  - **Vercel layout decided from the docs:** *Services* (beta, all plans): a `web` service (Vite, root `web/`) and an `api` service (FastAPI, entrypoint `alaka.api.main:app`) in **one project behind one gate**; top-level rewrites send `/api/*`, `/link`, `/oauth-return`, `/static/*` to the API (which receives the original path) and everything else to the frontend. Deployment Protection and the firewall apply once, to both. `vercel.json` is pinned by tests: routing order, header parity with the Python middleware (CDN-served files skip it), real cron route, files named exist.
  - **Bug found and fixed:** the cron endpoint resolved its dependencies (secret lookups, Plaid client) *before* checking the bearer token, so a stranger could trigger lookups and got a 500 instead of a 401. Authentication is now the first dependency; regression tests added.
  - **`alaka staging probe <url> [--also <url>]`:** requests the site as a stranger and fails loudly if anything answers (a 200, or even a 500 from a crashing handler); reports never repeat response bodies.
  - **`alaka secrets generate`** (prints, stores nothing), **`alaka backup prune-list`** (30 days of dailies + first of each of 12 months; never deletes the newest, never goes below 3, never touches unrecognised files).
  - **GitHub:** CI (backend on SQLite and Postgres, frontend typecheck/test/build/audit, gitleaks over full history), weekly Dependabot (uv, npm, Actions), and the nightly encrypted backup to R2 (least-privilege token, secrets passed by environment only, success-only dead-man ping, selectable staging/production environment). Workflow properties are pinned by tests.
  - **Facts learned that shape production:** Neon's free plan restores only the last **6 hours** and suspends compute after 5 minutes idle, so our own nightly backups are the real safety net (a paid plan is a decision for 7e). Create Neon directly (not via the Marketplace) so credentials are not auto-injected into preview environments.
  - **Tests:** 78 frontend; 258 backend on SQLite (Postgres run in CI and locally).
- **7d DONE (staging rehearsal, 5–6 Oct 2026).** Deployed to a throwaway Vercel project + Neon project with Plaid Sandbox data only. Proven: Vercel Services build (web + api in one project) works; the gate stops strangers (12 of 12 probe checks, redirect to Vercel login); logged-in use, Link and Sync now work in production mode; the cron route works **through** the gate (Vercel's scheduler presents `CRON_SECRET`, HTTP 200) and fired unattended; env vars are Production-only and Sensitive. Not rehearsed, by decision: backup/restore against R2, Healthchecks, the sandbox OAuth bank. Staging (Neon + Vercel) was deleted afterwards.
- **Decision (7e): no monitoring, no automated backups** (single user for now; the data not recoverable from Plaid is labels, rules, budgets and manual balances). Neon free plan = 6 hours of history. Kept cheaply: the nightly backup workflow now **skips** (warns) when its GitHub environment has no `BACKUP_DATABASE_URL`, and fails if the daily refresh has stopped (`alaka backup freshness`, 36 h limit; needs the DB URL secret). Healthchecks was not set up. The local SQLite file is untouched and remains a copy as of 6 Oct 2026 morning. Revisit before adding family members.
- **7e DONE: production cutover (6 Oct 2026).**
  - New Neon project `alaka-prod` (us-east-2, Postgres 18) and new Vercel project `alaka` (Services, Node 24, Vercel Authentication on All Deployments, 2FA on the account), domain `alaka.hariharan.uk` (Cloudflare CNAME, DNS only). Production-only Sensitive variables: `ALAKA_ENV`, `ALAKA_PLAID_ENV=production`, `ALAKA_PLAID_REDIRECT_URI`, `ALAKA_ALLOWED_ORIGINS`, `PLAID_CLIENT_ID`, `PLAID_SECRET_PRODUCTION`, `TYPESAFE_API_KEY`, `FERNET_MASTER_KEY` (new, not the local key), `CRON_SECRET`, `DATABASE_URL` (pooled). Gate probe passed 12 of 12 on the real domain **before** any data moved.
  - Data copied with `alaka db copy --reencrypt-tokens`: 4 items, 9 accounts, 863 transactions, 1194 classifications, 59 links, 16 balance snapshots, 14 holdings, etc.; counts identical to local on every table. Local launchd schedule uninstalled so only the cloud syncs.
  - **Incident: first hosted sync failed with `InvalidToken`.** The Fernet key in Vercel did not match the key the tokens were re-sealed under. Diagnosed with the new `alaka db check-tokens` (counts only: 4 of 4 opened with the intended key, so the Vercel variable was the wrong one); fixed by re-entering `FERNET_MASTER_KEY` and redeploying. Next sync: ok, all four banks healthy. Lesson: set the Vercel key from the same password-manager entry used for the copy, and run `scripts/check_prod_tokens.sh` (Terminal.app) after any key change.
  - **Operational lesson:** the chat app's command box types into the terminal pane's shell, so hidden `read -s` prompts swallow the next command. Enter secrets only by typing/pasting directly into a real terminal (Terminal.app), never via the chat box.
  - Dependabot PRs (checkout 7, setup-uv 7, setup-node 7, gitleaks-action 3) merged one at a time with main's CI green after each. The gitleaks job failed only on Dependabot-run PRs (reduced Dependabot token), not on main.
- **Still open:** confirm the production cron appears in Settings → Cron Jobs and a `cron` run lands daily; monthly budgets per category (owed by the user); Neon plan/history and backups before family members; the Plaid redirect URI is registered but unexercised until a bank needs a re-login via the hosted `/link`.
- **Verified at staging (was: to verify):** that Vercel Cron's request gets through Authentication on a protected deployment (Vercel does not follow redirects, so a login redirect would silently end the job, which the dead-man ping would catch); the cron time zone (assumed UTC); that the project installs from `pyproject.toml` + `uv.lock` with the local package layout; Hobby timing (any minute within the scheduled hour).

## 1. What is at stake

The server side holds: Plaid access tokens for 4 institutions (read-only: transactions, investments, liabilities; they cannot move money), the Plaid secret, the Jev key, and your full transaction history. Priorities: (1) nobody but you can reach it, (2) the key that unlocks the tokens is stored away from the database holding them, (3) you can rebuild everything from a backup you control.

## 2. Architecture

```
 you ──https──> Vercel edge ──> Vercel Authentication gate (only your Vercel account)
                                    │
                    ┌───────────────┴────────────────┐
                    ▼                                ▼
          static React app (CDN)          FastAPI as a Vercel Function (/api/*)
                                                     │  pooled TLS connection
                                                     ▼
                                           Hosted Postgres (data + ENCRYPTED Plaid tokens)

 Vercel Cron (daily) ──> /api/cron/refresh  (sync + classify + match) ──> ping Healthchecks.io on success
 Secrets (Plaid, Jev, Fernet key, DB URL, CRON_SECRET) live ONLY in Vercel env vars (Sensitive, Production scope)
 Nightly: GitHub Action pg_dump -> age-encrypt (your public key) -> Cloudflare R2
```

Two vendors each hold half: the database host has ciphertext tokens; Vercel has the key.

## 3. Login

- **Vercel Authentication on All Deployments** (this also protects the production domain and the generated `*.vercel.app` URLs). The Vercel project belongs to your personal account, which is the only member.
- Turn on a passkey or 2FA for the Vercel account (and for the GitHub account that deploys it).
- We do not build a password system or passkeys in the app. The cost of this design: Alaka cannot independently verify who is calling it (the gate is entirely Vercel's), so we keep the API itself stateless and minimal, never expose it outside the project, and keep Preview deployments from receiving Production secrets.
- CSRF: state-changing requests (POST/PUT) require a same-origin `Origin`, since the gate cookie is sent automatically by the browser.
- Open item to verify at staging: that Vercel Cron's request reaches a protected deployment, and what extra bypass (if any) it needs. If a bypass is needed it is scoped to the single cron path and still requires `Authorization: Bearer $CRON_SECRET`.

## 4. Database: SQLite -> Postgres

- **Why:** a serverless function has no disk that persists between runs and many can run at once, so the data must live in an always-on service.
- **Code changes:** money columns to `BigInteger` (32-bit INTEGER tops out near $21M); JSON -> JSONB; pooled connection string with SQLAlchemy `NullPool` (each invocation opens connections and Postgres allows few); the file lock in `plaid_io/runner.py` -> a Postgres advisory lock; Alembic migrations run and tested on Postgres.
- **Test what we ship:** run all tests against a local Postgres (and keep SQLite working for quick runs), then copy the real data with a verified tool (row counts and money totals compared).
- **Backups:** the provider's own restore feature (check its retention) plus our own nightly encrypted dump: GitHub Action -> `pg_dump` -> `age` encrypted with **your public key** -> private Cloudflare R2 bucket (free tier covers it). Your private key stays in your password manager plus an offline copy. **A restore test (decrypt, restore to a scratch DB, integrity and row-count check) is required before go-live**, then monthly.

## 5. Serverless changes to the app

- **Daily job:** `vercel.json` cron -> `GET /api/cron/refresh` (Hobby: once a day, within the hour after the scheduled time). Verifies `Authorization: Bearer $CRON_SECRET`, runs sync + classify + match under the advisory lock, then pings a Healthchecks.io dead-man URL **only on success** (it emails you if no ping for about 26 hours: that is the "sync stopped" alert). Max run time is 5 minutes on Hobby, which covers a normal incremental day; the job is resumable (cursors, and classification only touches unclassified rows).
- **"Sync now":** runs the refresh inside the request (no background thread, which serverless may freeze) up to the function time limit, with the UI waiting on it.
- **Secrets:** a backend that reads environment variables first (production) and falls back to the Keychain (local). Same names as today.
- **Removed in production:** the dev sandbox endpoint, `/docs`, and the Streamlit UI (never deployed).
- **Local development keeps working** (SQLite or local Postgres, Keychain, `alaka ui`).

## 6. Frontend

React + Vite + TypeScript, built to static files and served from Vercel's CDN in the same project as the FastAPI function (Vercel's FastAPI support serves a built frontend directory). Nine pages mapping 1:1 to the existing API endpoints (Overview, Spending, Cash flow, Net worth, Budgets, Subscriptions, Accounts, Review, Accuracy), responsive for phone. Charts via a small library (Recharts or similar), no heavy UI framework.

## 7. Plaid in production

- You register `https://alaka.hariharan.uk/oauth-return` as a redirect URI in the Plaid Dashboard. Chase, Amex and Schwab are OAuth institutions, so the production Link page must resume Link after the bank redirects back (same `link_token`, received redirect URI).
- **Your 4 connections keep working: no re-linking.** Access tokens belong to your Plaid client id, not to a machine or domain. Only the encryption wrapper changes (section 8). Trial-plan count stays at 4 of 10.
- Reconnect (update mode) works through the same page. No webhooks.

## 8. Secrets and migration

- **You enter every production secret yourself** in the Vercel dashboard (Sensitive, Production only). I never see them.
- **New production Fernet key.** `alaka db copy <production url> --reencrypt-tokens` (7b): copies straight from your Mac into the production Postgres over TLS, re-sealing each access token under the production key in memory (never written or printed), then verifies every table and that each token decrypts to the same plaintext. Before switching on: `item_get` for each connection and a dry-run sync.
- **Cutover order:** final local refresh; export; import to production Postgres; verify; `alaka schedule uninstall` locally so two machines never sync the same cursors; first production refresh. **Rollback:** reinstall the local schedule; the local DB and Keychain remain valid. Keep the local DB as an offline backup.
- After cutover, optionally rotate the Plaid secret (one click in the Dashboard) once the Keychain copy is no longer needed.

## 9. Hardening

- **DNS:** `alaka` CNAME at Cloudflare to Vercel, **DNS only (grey cloud)** so Vercel issues the certificate. Zone-wide Cloudflare "HSTS/Always HTTPS" is not used (it would affect your other hariharan.uk sites); the app sets its own HSTS header, `max-age` one year, **no `includeSubDomains`/preload**.
- **Rate limiting:** a modest in-app limit, plus Vercel's firewall rules if available on the plan (verify).
- **Logging:** no request/response bodies, no secrets, error details reduced to codes (already true of sync/classify); check Vercel's runtime logs after staging.
- **Dependencies/CI:** private GitHub repo (Vercel deploys from it), Dependabot for Python and npm, tests in CI, and `gitleaks` over the full history **before the first push**.
- **Secrets hygiene:** Production-scope only; Preview deployments get none; protect the GitHub and Vercel accounts with passkeys.

## 10. Sequence (each external step stops for your explicit OK)

1. **7a, local only:** run the app and all tests on a local Postgres; type fixes (BigInteger/JSONB); advisory lock; pooling; SQLite-to-Postgres copy tool with verification. *No accounts, nothing deployed.*
2. **7b, local only:** serverless refactor (cron endpoint, inline Sync now, env-first secrets, CSRF check, security headers), plus export/restore-test tooling and tests.
3. **7c, local only:** the React frontend against the local API.
4. **7d, staging on a throwaway hostname (e.g. `alaka-staging.hariharan.uk`) with Plaid Sandbox and fake data only.** You create: a private GitHub repo, a Vercel project, a Postgres database, an R2 bucket and a Healthchecks.io check; I give you exact steps and you enter every secret. We verify Authentication, Cron-through-the-gate, the OAuth return path, a backup, and a restore.
5. **7e, production cutover** per section 8, with your explicit go at the moment of export.

## 11. Cost (approximate)

Vercel Hobby $0 (personal, non-commercial use), hosted Postgres free tier or a few dollars/month (verify), R2 $0, Healthchecks.io $0, GitHub private repo $0. Likely $0 to about $5 per month.

## 12. Risks that remain

- **The Vercel account is the single gate.** A takeover exposes the app: passkeys on Vercel, GitHub and Google (the account email) are essential.
- **No independent identity check inside the app** (see section 3).
- **Hobby-plan limits:** daily cron with imprecise timing and a 5-minute function limit. Fine today; Pro is the escape hatch if needed.
- **Plaid access tokens are read-only**, so even a full compromise cannot move money; they can be invalidated with Plaid's API.
- **Third-party hosted database:** it holds your transaction history in plaintext columns (only the tokens are encrypted by us). Mitigations: TLS, provider access controls, no public admin tooling, encrypted backups.
