# Backups

What exists: a nightly job (`.github/workflows/backup.yml`, 10:17 UTC) writes an **age-encrypted** copy of the whole
database (everyone's data) to a private Cloudflare R2 bucket, keeps 30 daily + 12 monthly copies, and then **fails (GitHub
emails you)** if the daily bank refresh has stopped for 36 hours. Only the *public* key is on GitHub, so nothing there can
read a backup; the private key is yours alone. Why not just Neon's history: the free plan rewinds only 6 hours.

## One-time setup
1. **Cloudflare R2** (dash.cloudflare.com → R2 Object Storage; R2 asks for a payment method even on the free allowance,
   which is far above this app's ~300 KB). Create a **private** bucket `alaka-backups`. Then *Manage API tokens* → create a
   token, permission **Object Read & Write**, scoped to **that bucket only**, no expiry. Copy the Access Key ID, Secret
   Access Key and the endpoint `https://<ACCOUNT_ID>.r2.cloudflarestorage.com` (shown once).
2. **Key pair** (Terminal.app, in the repo): `uv run alaka backup keygen --out ~/alaka-backup-key.txt`. It prints the
   public key (`age1…`). Put the private file's contents in your password manager AND an offline copy (USB or paper).
   **Lose the private key and every backup is unreadable.**
3. **Read-only database login**: `scripts/prod.sh backup-role` (asks you to type `prod`). Creates `alaka_backup`, which can
   read and nothing else (it checks), and puts its connection string on your clipboard without printing it.
4. **GitHub**: repo → Settings → Environments → New environment `production` → add secrets
   `BACKUP_DATABASE_URL` (paste from step 3, then `pbcopy < /dev/null`), `ALAKA_BACKUP_RECIPIENT` (the public key),
   `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_ENDPOINT`, `R2_BUCKET`. (`BACKUP_PING_URL` is optional; skip it.)
5. **First run**: Actions → "Nightly encrypted backup" → Run workflow → `production`. It must go green and a file
   `alaka-YYYY-MM-DD.age` must appear in the bucket.
6. **Prove restore works** (do not skip): download that file from R2 and run
   `uv run alaka backup restore-test ~/Downloads/alaka-YYYY-MM-DD.age --identity ~/alaka-backup-key.txt`.
   It decrypts, rebuilds a scratch database and checks every table against the manifest. Touches nothing real.

## Routine
Monthly: repeat step 6 with the newest file (a backup nobody has restored is only a hope). If the job emails a failure, it is
either the backup itself or "the daily refresh has stopped"; the log says which.

## Disaster recovery
Create an empty database, `alaka db upgrade <its url>`, then
`uv run alaka backup restore FILE --identity KEYFILE --database <its url>`; it refuses a target that has data and verifies
every table afterwards. Then point Vercel's `DATABASE_URL` at it.

## Notes
- A leaked backup file is useless without the private key; a leaked backup *login* can only read (and the key it reads
  with is separate). Rotate that login any time with `scripts/prod.sh backup-role` and paste the new value into GitHub.
- Restore needs no person/sign-in: the tools work on whole databases. A test now pins that (a ScopeError once broke
  restore silently after the multi-user change; the test suite hid it by giving every session a default user).
