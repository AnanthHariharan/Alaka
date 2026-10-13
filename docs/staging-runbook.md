# Staging runbook (7d)

Goal: prove the whole production design works end to end on a **throwaway environment with fake data only**, before any real data or real bank connection goes near it.

**Ground rules**
- Staging uses the **Plaid Sandbox** secret only. Never put your Plaid *Production* secret, real access tokens, or a copy of your real database in staging.
- **You** create the accounts and enter every secret. I never see them. When you report back to me, send statuses, hostnames and log excerpts, **never secret values**.
- Passkey or 2FA on every account below (Vercel, GitHub, Cloudflare, Neon, Plaid, Healthchecks) **before** you start.
- Anything marked **STOP** means: do not continue, tell me what you saw.

What I (Claude) already built and tested for this: the Vercel project config (`vercel.json`), the gate probe (`alaka staging probe`), secret generator, backup/restore tools, CI, nightly backup workflow, Dependabot.

---

## 1. Generate secrets locally (nothing is stored)

```bash
uv run alaka secrets generate
```
Prints `FERNET_MASTER_KEY=...` and `CRON_SECRET=...`. Copy each into a password-manager note titled "Alaka staging". You will paste them into Vercel in step 6. Clear your terminal afterwards (`clear`).

Make a **staging-only** backup key pair (a separate one for production comes later):
```bash
uv run alaka backup keygen --out ~/alaka-staging-backup-key.txt
```
It prints a public key starting `age1…` (safe to share, you'll paste it into GitHub). **Put the private key file in your password manager** (and an offline copy). Without it, backups can never be opened.

## 2. Neon (Postgres), created directly (not via the Vercel Marketplace)

Why direct: the Marketplace integration injects database credentials into every Vercel environment, previews included. Direct means you decide exactly where the credential lives.

1. neon.com → sign up → create project **alaka-staging**, Postgres 16, region **AWS US East** (closest to Vercel's default function region).
2. In the connection dialog copy **two** strings and store them in your password manager:
   - **Pooled** (host contains `-pooler`): this is what the app uses.
   - **Direct** (no `-pooler`): used from your Mac for schema setup.
3. Free-plan facts to know (from Neon's docs): history/point-in-time restore is only **6 hours**, and compute **suspends after 5 minutes idle** (the first request after idle is slower). Our own nightly encrypted backups are the real safety net.

Create the schema from your Mac using the **direct** string:
```bash
export STAGING_DB_DIRECT='postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require'
uv run alaka db upgrade env:STAGING_DB_DIRECT
unset STAGING_DB_DIRECT
```
Expect `schema is at head`.

## 3. Cloudflare R2 (backup bucket)

1. Cloudflare dashboard → R2 → create bucket **alaka-backups-staging**, **private** (no public access).
2. R2 → Manage API Tokens → create token, permission **Object Read & Write**, **scoped to that one bucket**. Copy the **Access Key ID** and **Secret Access Key** now (shown once) and your **Account ID**.
3. Endpoint is `https://<ACCOUNT_ID>.r2.cloudflarestorage.com`.

## 4. Healthchecks.io (the "sync stopped" alarm)

Create two checks: **alaka-staging-refresh** and **alaka-staging-backup**, each *Simple*, period **1 day**, grace **3 hours**, notify your email. Copy each check's **ping URL** (`https://hc-ping.com/<uuid>`).

## 5. GitHub (secrets for the backup job)

Repo → Settings → Environments → create **staging**. Add these environment secrets:

| Secret | Value |
|---|---|
| `BACKUP_DATABASE_URL` | the Neon **pooled** URL |
| `ALAKA_BACKUP_RECIPIENT` | the `age1…` **public** key from step 1 |
| `R2_ACCESS_KEY_ID` / `R2_SECRET_ACCESS_KEY` | from step 3 |
| `R2_ENDPOINT` | `https://<ACCOUNT_ID>.r2.cloudflarestorage.com` |
| `R2_BUCKET` | `alaka-backups-staging` |
| `BACKUP_PING_URL` | the *backup* check's ping URL |

(For the real thing, a `production` environment gets the production values, and the DB URL should use a read-only database role.)

Also confirm Actions has run CI on `main` (Actions tab). If CI is red, **STOP** and tell me which job.

## 6. Plaid Dashboard

Developers → API → **Allowed redirect URIs** → add `https://alaka-staging.hariharan.uk/oauth-return`. Keep using the **Sandbox** secret.

## 7. Vercel

1. vercel.com (your **personal** account) → Add New → Project → import the **Alaka** GitHub repo. Name it **alaka-staging**. Root directory: the repo root (`.`). Do **not** click Deploy yet.
2. Settings → General: Node.js Version **24.x**.
3. Settings → **Deployment Protection**: Vercel Authentication **on**, scope **All Deployments** (this includes the production domain and the `*.vercel.app` URLs). Make sure you are the only team member (Settings → Members).
4. Settings → **Environment Variables**: add each below for the **Production** environment only (not Preview, not Development), and tick **Sensitive** for all the secrets:

| Variable | Value |
|---|---|
| `ALAKA_ENV` | `production` |
| `ALAKA_PLAID_ENV` | `sandbox` |
| `ALAKA_PLAID_REDIRECT_URI` | `https://alaka-staging.hariharan.uk/oauth-return` |
| `ALAKA_ALLOWED_ORIGINS` | `https://alaka-staging.hariharan.uk` |
| `PLAID_CLIENT_ID` | from the Plaid Dashboard |
| `PLAID_SECRET_SANDBOX` | the **Sandbox** secret from the Plaid Dashboard |
| `TYPESAFE_API_KEY` | your Jev key |
| `ANTHROPIC_API_KEY` | optional: turns on the assistant (Ask); see `docs/assistant.md` |
| `FERNET_MASTER_KEY` | from step 1 |
| `CRON_SECRET` | from step 1 |
| `HEALTHCHECK_PING_URL` | the *refresh* check's ping URL |
| `DATABASE_URL` | the Neon **pooled** URL |

5. Settings → Domains → add `alaka-staging.hariharan.uk`. In Cloudflare DNS add a **CNAME** `alaka-staging` → the target Vercel shows (normally `cname.vercel-dns.com`), **DNS only (grey cloud)** so Vercel can issue the certificate.

## 8. Deploy and read the build log

Deployments → trigger a deployment of `main`. Open the build log. Expected:
- two builds: the **web** service (Node 24, `npm run build`, Vite output) and the **api** service (Python 3.12, dependencies from `uv.lock`);
- no error about `services`, `root: "."` or the entrypoint `alaka.api.main:app`.

**If the build fails:** copy the failing lines (they contain no secrets) and send them to me. The most likely culprits are (a) Services being beta and not accepting `root: "."` for the API, or (b) how the Python build finds the entrypoint. I have a fallback plan (a single Python project serving the built frontend), so a failure here is information, not a dead end.

## 9. The gate probe: the single most important check

From your Mac (not logged in anywhere):
```bash
uv run alaka staging probe https://alaka-staging.hariharan.uk --also https://<your-project>.vercel.app
```
**Expected:** every line `PASS`, ending "All requests were stopped at the gate."
**STOP** on any `FAIL`: it means a stranger can reach part of the app. Tell me which lines failed. Do not continue until it is fully green.

## 10. Use it as yourself (browser, logged in)

1. Open `https://alaka-staging.hariharan.uk`. Vercel asks you to log in; then the dashboard loads (empty).
2. `/link` → **Link a new institution** → Bank & cards → in Plaid Link choose **First Platypus Bank** (sandbox) with `user_good` / `pass_good`. The accounts should appear.
3. Repeat with the OAuth sandbox bank (**Platypus OAuth Bank**) to exercise `/oauth-return`: you are sent to the bank page, redirected back, and the account links.
4. **Accounts → Sync now**: expect "Finished: ok". The Overview/Spending pages fill with sandbox data.
5. **Review**: accept one item, correct one. **Budgets**: set a budget and save.
6. Add a manual account balance (Accounts → Manual balances needs a manual account: skip if none).

Report back: which of 2–5 worked, with any error message text shown on screen.

## 11. Cron through the gate

Vercel → project → Settings → **Cron Jobs** → **Run** on `/api/cron/refresh`. Then Logs → filter the path.
**Expected:** HTTP 200 with `{"status":"ok", …}`, and the Healthchecks **refresh** check shows a fresh ping.
**If** the log shows 401/redirect/login: Deployment Protection is blocking the scheduler. That is the key unknown I flagged. Tell me the exact status and I will propose the narrowly-scoped fix (it will involve Vercel's protection-bypass mechanism for this one path, plus the `CRON_SECRET` we already require).

## 12. Backup and restore rehearsal

1. GitHub → Actions → **Nightly encrypted backup** → Run workflow → environment **staging**.
2. R2 → the bucket shows `alaka-YYYY-MM-DD.age`.
3. Download it, then on your Mac:
   ```bash
   uv run alaka backup restore-test ~/Downloads/alaka-YYYY-MM-DD.age --identity ~/alaka-staging-backup-key.txt
   ```
   **Expected:** JSON with `"integrity_check": "ok"` and `tables_verified: 15`. This proves the encrypted backup can really be restored with your private key.
4. Healthchecks **backup** check shows a ping.

## 13. Alarm rehearsal

```bash
curl -fsS "<refresh check ping URL>/fail"
```
**Expected:** Healthchecks emails you within a minute. This proves "sync stopped" reaches you. (Then ping the normal URL to turn it green again.)

## 14. Report back to me

Send, in this shape: build result (step 8); probe output (step 9, it contains no secrets); steps 10–13 as pass/fail with any error text. **Never** paste keys, tokens or connection strings.

## 15. Teardown (when we're done)

Delete the Vercel project, the Neon project, the R2 bucket and the two Healthchecks checks; remove the Plaid redirect URI. Nothing real was ever stored, so this is just housekeeping. (Or keep staging for later rehearsals.)

---

## Decisions this rehearsal feeds (for production, 7e)

- **Neon plan:** free tier restores only 6 hours of history. Before real data, decide whether to pay for longer history or rely on the nightly backups alone.
- **Vercel Services (beta):** if it works here, we use it; if not, the fallback layout.
- **Cron + protection:** whatever the exact mechanism turns out to be.
