import getpass

import typer

from alaka.core import secrets

app = typer.Typer(help="Alaka personal finance", no_args_is_help=True)
secrets_app = typer.Typer(help="Manage Keychain secrets (values are never printed)")
app.add_typer(secrets_app, name="secrets")

manual_app = typer.Typer(help="Manual accounts (no Plaid connection)")
app.add_typer(manual_app, name="manual")


@manual_app.command("add")
def manual_add(name: str, account_class: str = typer.Option(..., "--class", help="cash|credit|investment|retirement|hsa"), subtype: str = None):
    from alaka.core import manual
    from alaka.core.db import session_scope

    with session_scope() as db:
        a = manual.add_manual_account(db, name, account_class, subtype)
        typer.echo(f"Added manual account {a.id}: {a.name} ({a.account_class})")


@manual_app.command("balance")
def manual_balance(account_id: int, balance: str = typer.Argument(..., help="Dollars, e.g. 12345.67"), on: str = typer.Option(None, help="YYYY-MM-DD, default today")):
    from datetime import date

    from alaka.core import manual
    from alaka.core.db import session_scope

    with session_scope() as db:
        s = manual.record_balance(db, account_id, balance, date.fromisoformat(on) if on else None)
        typer.echo(f"Recorded {s.current_cents} cents on {s.date}")


@manual_app.command("list")
def manual_list():
    from sqlalchemy import select

    from alaka.core.db import session_scope
    from alaka.core.models import Account, BalanceSnapshot
    from alaka.core.money import format_cents

    with session_scope() as db:
        for a in db.scalars(select(Account).where(Account.is_manual)):
            s = db.scalar(select(BalanceSnapshot).where(BalanceSnapshot.account_id == a.id).order_by(BalanceSnapshot.date.desc()))
            typer.echo(f"{a.id}  {a.name} ({a.account_class})  " + (f"{format_cents(s.current_cents)} as of {s.date}" if s else "no balance yet"))


@secrets_app.command("set")
def secrets_set(name: str = typer.Argument(..., help=f"One of: {', '.join(secrets.ALL_KEYS)}")):
    if name not in secrets.ALL_KEYS:
        raise typer.BadParameter(f"Unknown secret. Choose from {secrets.ALL_KEYS}")
    secrets.set_(name, getpass.getpass(f"{name} (hidden): ").strip())
    typer.echo(f"{name} stored in Keychain.")


@secrets_app.command("generate")
def secrets_generate():
    """Print fresh production secrets (a Fernet key and a cron secret). Nothing is stored. Paste them into the hosting
    dashboard yourself, then clear your terminal. Never commit or share them."""
    import secrets as pysecrets

    from cryptography.fernet import Fernet

    typer.echo("# Paste each into Vercel (Environment Variables, mark Sensitive, Production only). Not stored anywhere else.")
    typer.echo(f"FERNET_MASTER_KEY={Fernet.generate_key().decode()}")
    typer.echo(f"CRON_SECRET={pysecrets.token_urlsafe(32)}")


@secrets_app.command("status")
def secrets_status():
    secrets.ensure_fernet_key()
    for k, present in secrets.describe().items():
        typer.echo(f"{'✓' if present else '✗'} {k}")


@app.command()
def preflight(env: str = typer.Option("sandbox", help="sandbox | production (institution search)")):
    """Phase 0 checks: Plaid creds, institution coverage, one live Jev call."""
    import json

    from alaka import preflight as pf

    for name, fn in [("Plaid sandbox", pf.check_sandbox), (f"Plaid institutions ({env})", lambda: pf.search_institutions(env)), ("Jev", pf.check_jev)]:
        try:
            typer.echo(f"== {name}\n{json.dumps(fn(), indent=2, default=str)}")
        except Exception as e:  # never echo request bodies/keys
            typer.echo(f"== {name} FAILED: {type(e).__name__}: {str(e)[:300]}")


@app.command()
def serve(port: int = 8000):
    """Run the API + Link page on localhost only (http://localhost:PORT/link)."""
    import uvicorn

    uvicorn.run("alaka.api.main:app", host="127.0.0.1", port=port)


schedule_app = typer.Typer(help="Daily sync via macOS launchd")
app.add_typer(schedule_app, name="schedule")


@schedule_app.command("install")
def schedule_install(hour: int = 6, minute: int = 30, dry_run: bool = False):
    import plistlib

    from alaka import schedule

    if dry_run:
        typer.echo(plistlib.dumps(schedule.build_plist(hour, minute)).decode())
        return
    typer.echo(f"Installed {schedule.install(hour, minute)} (daily {hour:02d}:{minute:02d}; logs in {schedule.LOG_DIR})")


@schedule_app.command("uninstall")
def schedule_uninstall():
    from alaka import schedule

    typer.echo("Removed." if schedule.uninstall() else "Nothing installed.")


def _owner_id(engine, email: str | None) -> int:
    """The person a command acts for: --user, else ALAKA_USER_EMAIL, else the only user."""
    from sqlalchemy.orm import sessionmaker

    from alaka.core import users

    with sessionmaker(engine)() as s:
        try:
            return users.resolve_default(s, email).id
        except users.NoSuchUser as e:
            typer.echo(f"STOPPED: {e}"); raise typer.Exit(2)


user_app = typer.Typer(help="People who use this installation.")
app.add_typer(user_app, name="user")


@user_app.command("add")
def user_add(email: str, name: str):
    """Add a person. They own their own banks, rules and budgets and cannot see anyone else's."""
    from alaka.core import scope, users  # noqa: F401
    from alaka.core.db import make_engine
    from sqlalchemy.orm import sessionmaker

    with sessionmaker(make_engine())() as s:
        u = users.add(s, email, name); s.commit()
        typer.echo(f"added {u.name} <{u.email}> as user {u.id}")


@user_app.command("list")
def user_list():
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from alaka.core.db import make_engine
    from alaka.core.models import User

    with sessionmaker(make_engine())() as s:
        for u in s.scalars(select(User).order_by(User.id)):
            typer.echo(f"{u.id}\t{u.email}\t{u.name}")


@app.command()
def sync(user: str = typer.Option(None, help="Email of the person to sync (default: ALAKA_USER_EMAIL, or the only user)"), trigger: str = "cli", wait: int = typer.Option(90, help="Seconds to wait for a brand-new item's history")):
    """Pull transactions, investments, liabilities and balances from Plaid."""
    from alaka.core.db import make_engine
    from alaka.plaid_io.client import plaid_client
    from alaka.plaid_io.runner import SyncAlreadyRunning, run_sync

    try:
        eng = make_engine()
        rep = run_sync(eng, plaid_client(), trigger, _owner_id(eng, user), wait_seconds=wait)
    except SyncAlreadyRunning:
        typer.echo("Another sync is already running."); raise typer.Exit(2)
    for r in rep.get("items", []):
        parts = [f"{k}={v}" for k, v in r.items() if k in ("transactions", "investments", "liabilities", "balances")]
        typer.echo(f"{r['institution']}: " + ("; ".join(map(str, parts)) or "-") + (f"  ERRORS {r['errors']}" if r["errors"] else ""))
    typer.echo(f"status: {rep.get('status', rep.get('error'))}")
    if rep.get("status") != "ok":
        raise typer.Exit(1)


@app.command()
def refresh(user: str = typer.Option(None, help="Email of the person to refresh (default: ALAKA_USER_EMAIL, or the only user)"), trigger: str = "cli", wait: int = typer.Option(90, help="Seconds to wait for a brand-new item's history")):
    """The daily job: sync from Plaid, classify anything new, then re-run matching."""
    from alaka.core.db import make_engine
    from alaka.plaid_io.client import plaid_client
    from alaka.plaid_io.runner import SyncAlreadyRunning, run_sync

    try:
        eng = make_engine()
        rep = run_sync(eng, plaid_client(), trigger, _owner_id(eng, user), wait_seconds=wait, process=True)
    except SyncAlreadyRunning:
        typer.echo("Another sync is already running."); raise typer.Exit(2)
    for r in rep.get("items", []):
        typer.echo(f"{r['institution']}: " + (f"ERRORS {r['errors']}" if r["errors"] else "ok"))
    c, m = rep.get("classify", {}), rep.get("match", {})
    typer.echo(f"classified {c.get('total', c.get('error', '-'))} new; matching {'ok' if 'error' not in m else m['error']}; status: {rep.get('status')}")
    if rep.get("status") != "ok":
        raise typer.Exit(1)


@app.command()
def status():
    """Per-account coverage: transaction counts, date ranges, latest balance."""
    from sqlalchemy import func, select

    from alaka.core.db import session_scope
    from alaka.core.models import Account, BalanceSnapshot, InvestmentTransaction, Item, Transaction
    from alaka.core.money import format_cents

    with session_scope() as db:
        for a in db.scalars(select(Account).order_by(Account.id)):
            n, lo, hi = db.execute(select(func.count(), func.min(Transaction.posted_date), func.max(Transaction.posted_date)).where(
                Transaction.account_id == a.id, Transaction.removed.is_(False))).one()
            inv = db.execute(select(func.count(), func.min(InvestmentTransaction.date)).where(InvestmentTransaction.account_id == a.id)).one()
            b = db.scalar(select(BalanceSnapshot).where(BalanceSnapshot.account_id == a.id).order_by(BalanceSnapshot.date.desc()))
            inst = db.get(Item, a.item_id).institution_name if a.item_id else "manual"
            line = f"{inst} / {a.name} ··{a.mask or ''} [{a.account_class}]  txns={n} {lo or ''}..{hi or ''}"
            if inv[0]:
                line += f"  inv_txns={inv[0]} from {inv[1]}"
            line += f"  balance={format_cents(b.current_cents) if b and b.current_cents is not None else '-'}"
            typer.echo(line)


@app.command()
def txns(account_id: int, month: str = typer.Argument(..., help="YYYY-MM"), pending: bool = True):
    """List one account's transactions for a month, with totals, to check against a statement."""
    from datetime import date

    from sqlalchemy import select

    from alaka.core.db import session_scope
    from alaka.core.models import Transaction
    from alaka.core.money import format_cents

    y, m = map(int, month.split("-"))
    lo, hi = date(y, m, 1), date(y + (m == 12), m % 12 + 1, 1)
    with session_scope() as db:
        q = select(Transaction).where(Transaction.account_id == account_id, Transaction.posted_date >= lo,
                                      Transaction.posted_date < hi, Transaction.removed.is_(False)).order_by(Transaction.posted_date)
        rows = [t for t in db.scalars(q) if pending or not t.pending]
        out = sum(t.amount_cents for t in rows if t.amount_cents < 0 and not t.pending)
        inn = sum(t.amount_cents for t in rows if t.amount_cents > 0 and not t.pending)
        for t in rows:
            typer.echo(f"{t.posted_date}  {format_cents(t.amount_cents):>12}  {'PENDING ' if t.pending else ''}{t.merchant_name or t.description}")
        typer.echo(f"\n{len(rows)} rows | posted money out {format_cents(out)} | posted money in {format_cents(inn)} | net {format_cents(out + inn)}")


rules_app = typer.Typer(help="Merchant rules (normally created from review corrections)")
app.add_typer(rules_app, name="rules")


@rules_app.command("add")
def rules_add(pattern: str, flow_type: str = typer.Option(None), category: str = typer.Option(None)):
    from alaka.core.config import load_config
    from alaka.core.db import session_scope
    from alaka.core.models import Rule

    cfg = load_config()
    if flow_type and flow_type not in cfg.flow_types or category and category not in cfg.categories:
        raise typer.BadParameter("unknown flow_type or category (see config.yaml)")
    with session_scope() as db:
        db.add(Rule(merchant_pattern=pattern, flow_type=flow_type, category=category))
    typer.echo("Rule added. It applies the next time transactions are classified (alaka classify --redo).")


@rules_app.command("list")
def rules_list():
    from sqlalchemy import select

    from alaka.core.db import session_scope
    from alaka.core.models import Rule

    with session_scope() as db:
        for r in db.scalars(select(Rule)):
            typer.echo(f"{r.id}  {r.merchant_pattern!r} -> type={r.flow_type} category={r.category} tags={r.tags}")


@app.command()
def classify(redo: bool = typer.Option(False, help="Re-classify everything (new rows; old ones kept)"),
             no_cache: bool = typer.Option(False, help="Ask Jev again even if cached (use after a model upgrade)"),
             limit: int = typer.Option(None, help="Only the first N transactions")):
    """Classify transactions with rules + Jev. Only unclassified ones unless --redo."""
    import json

    from alaka.classify.jev import JevClient
    from alaka.classify.pipeline import distribution, run_classification
    from alaka.core.config import load_config
    from alaka.core.db import session_scope

    cfg = load_config()
    with session_scope() as db:
        rep = run_classification(db, JevClient(cfg.jev_model, cfg.jev_concurrency), cfg, redo=redo, use_cache=not no_cache, limit=limit)
        typer.echo(json.dumps(rep, indent=2))
        typer.echo(json.dumps(distribution(db), indent=2))


def _period(month: str, start: str | None, end: str | None):
    from datetime import date, timedelta

    y, m = map(int, month.split("-"))
    lo, hi = date(y, m, 1), date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    return (date.fromisoformat(start) if start else lo), (date.fromisoformat(end) if end else hi)


@app.command()
def match():
    """Match card payments, transfers, refunds and reimbursements; send unmatched transfer-likes to review."""
    import json

    from alaka.core.config import load_config
    from alaka.core.db import session_scope
    from alaka.flows.matching import run_matching

    with session_scope() as db:
        typer.echo(json.dumps(run_matching(db, load_config()), indent=2))


@app.command()
def spending(month: str = typer.Argument(..., help="YYYY-MM"), start: str = typer.Option(None), end: str = typer.Option(None),
             account: int = typer.Option(None), pending: bool = False):
    """Gross / net-of-refunds / net-of-reimbursements spending by category."""
    from alaka.core.db import session_scope
    from alaka.core.money import format_cents as f
    from alaka.insights.spending import spending_summary

    lo, hi = _period(month, start, end)
    with session_scope() as db:
        s = spending_summary(db, lo, hi, [account] if account else None, pending)
    typer.echo(f"Spending {lo} .. {hi}")
    typer.echo(f"{'category':28} {'gross':>11} {'refunds':>10} {'net':>11} {'reimbursed':>11} {'net-of-reimb':>13}")
    for k, v in sorted(s["by_category"].items(), key=lambda kv: -kv[1]["gross"]):
        typer.echo(f"{k:28} {f(v['gross']):>11} {f(v['refunds']):>10} {f(v['net']):>11} {f(v['reimbursed']):>11} {f(v['net_of_reimbursed']):>13}")
    typer.echo(f"{'TOTAL':28} {f(s['gross']):>11} {f(s['refunds']):>10} {f(s['net']):>11} {f(s['reimbursements']):>11} {f(s['net_of_reimbursements']):>13}")
    typer.echo(f"(reimbursements not yet linked to expenses: {f(s['reimbursements_unallocated'])};"
               f" items awaiting review in period: {s['unresolved']['count']}, of which spending {f(s['unresolved']['spending_cents'])})")


@app.command()
def reconcile(month: str = typer.Argument(..., help="YYYY-MM"), account: int = typer.Option(None),
              start: str = typer.Option(None, help="YYYY-MM-DD, e.g. a statement's first day"),
              end: str = typer.Option(None, help="YYYY-MM-DD, e.g. a statement's closing date")):
    """Break an account's activity into spending / payments / transfers / refunds... to tie to a statement."""
    from sqlalchemy import select

    from alaka.core.db import session_scope
    from alaka.core.models import Account, Transaction
    from alaka.core.money import format_cents as f
    from alaka.insights.spending import reconcile_account

    lo, hi = _period(month, start, end)
    with session_scope() as db:
        ids = [account] if account else [a.id for a in db.scalars(select(Account).where(Account.is_manual.is_(False))) if
                                         db.scalar(select(Transaction.id).where(Transaction.account_id == a.id).limit(1))]
        for aid in ids:
            r = reconcile_account(db, aid, lo, hi)
            typer.echo(f"\n=== {r['account']} ··{r['mask']} [{r['class']}]  {lo} .. {hi}")
            if r["opening_balance"] is not None:
                owed = r["class"] == "credit"
                fmt = (lambda c: f"{f(-c)} owed") if owed else f
                typer.echo(f"derived opening balance {fmt(r['opening_balance'])}   derived closing balance {fmt(r['closing_balance'])}"
                           f"   (from the {r['balance_anchor'][0]} balance)")
            typer.echo(f"{'classified as':22} {'count':>5} {'money out':>12} {'money in':>12}")
            for k, b in sorted(r["buckets"].items()):
                typer.echo(f"{k:22} {b['count']:>5} {f(b['out']):>12} {f(b['in']):>12}")
            typer.echo(f"{'TOTAL':22} {sum(b['count'] for b in r['buckets'].values()):>5} {f(r['total_out']):>12} {f(r['total_in']):>12}   net {f(r['net'])}")
            if r["pending"]:
                typer.echo("pending (not in posted totals/balance): " + "; ".join(f"{d} {f(c)} {m[:20]}" for d, c, m in r["pending"]))
            if r["needs_review_in_period"]:
                typer.echo(f"{r['needs_review_in_period']} transaction(s) in this period await review")


reimb_app = typer.Typer(help="Work reimbursements (BREX REIMB): see candidates, link them to expenses")
app.add_typer(reimb_app, name="reimbursements")


@reimb_app.callback(invoke_without_command=True)
def reimb_list(ctx: typer.Context):
    """List reimbursements, whether they're linked, and exact-sum candidate expense sets for the unlinked ones."""
    if ctx.invoked_subcommand:
        return
    from sqlalchemy import select

    from alaka.core.config import load_config
    from alaka.core.db import session_scope
    from alaka.core.models import Link, Transaction
    from alaka.core.money import format_cents as f
    from alaka.flows.matching import reimbursement_candidates

    pats = [p.lower() for p in load_config().reimbursement_patterns]
    with session_scope() as db:
        for t in db.scalars(select(Transaction).where(Transaction.amount_cents > 0, Transaction.removed.is_(False)).order_by(Transaction.posted_date)):
            if not any(p in t.description.lower() for p in pats):
                continue
            exp = [l.to_transaction_id for l in db.scalars(select(Link).where(Link.kind == "reimbursement", Link.from_transaction_id == t.id))]
            typer.echo(f"\n#{t.id}  {t.posted_date}  {f(t.amount_cents)}  {t.description[:50]}  ->  " + (f"linked to {len(exp)} expense(s) {exp}" if exp else "NOT LINKED"))
            if exp:
                continue
            cands = reimbursement_candidates(db, t)
            if not cands:
                typer.echo(f"   no combination of up to 3 expenses adds up exactly. See candidates: alaka reimbursements show {t.id} ; then link with --allow-partial if only some expenses are known")
            for n, cmb in enumerate(cands, 1):
                typer.echo(f"   option {n}: ids {[x.id for x in cmb]}  " + " + ".join(f"{(x.merchant_name or x.description)[:14]} {f(-x.amount_cents)} ({x.posted_date})" for x in cmb))
            if cands:
                typer.echo(f"   link one with: alaka reimbursements link {t.id} <expense ids>")


@reimb_app.command("show")
def reimb_show(reimbursement_id: int, days: int = 90):
    """List expenses (travel/transport first) from the prior N days that this reimbursement could have covered."""
    from alaka.classify.pipeline import current_classification
    from alaka.core.db import session_scope
    from alaka.core.models import Transaction
    from alaka.core.money import format_cents as f
    from alaka.flows.matching import expense_pool

    with session_scope() as db:
        r = db.get(Transaction, reimbursement_id)
        typer.echo(f"#{r.id} {r.posted_date} {f(r.amount_cents)} {r.description[:40]}")
        for t in sorted(expense_pool(db, r, days), key=lambda t: t.posted_date):
            c = current_classification(db, t.id)
            typer.echo(f"  id {t.id:<5} {t.posted_date}  {f(-t.amount_cents):>9}  {(t.merchant_name or t.description)[:28]:28} {c.category}")


@reimb_app.command("link")
def reimb_link(reimbursement_id: int, expense_ids: list[int], allow_partial: bool = typer.Option(False, help="Allow expenses to sum to less than the reimbursement")):
    """Record (as confirmed) which expenses a reimbursement covered."""
    from alaka.core.db import session_scope
    from alaka.core.models import Link, Transaction
    from alaka.core.money import format_cents as f

    with session_scope() as db:
        r = db.get(Transaction, reimbursement_id)
        exps = [db.get(Transaction, i) for i in expense_ids]
        if not r or r.amount_cents <= 0 or any(e is None or e.amount_cents >= 0 for e in exps):
            raise typer.BadParameter("first id must be a reimbursement inflow and the rest expense outflows")
        total = sum(-e.amount_cents for e in exps)
        if total != r.amount_cents and not (allow_partial and total < r.amount_cents):
            raise typer.BadParameter(f"expenses total {f(total)} but the reimbursement is {f(r.amount_cents)}")
        for e in exps:
            db.add(Link(kind="reimbursement", from_transaction_id=r.id, to_transaction_id=e.id, confirmed=True, source="user"))
        typer.echo(f"Linked {len(exps)} expense(s) totalling {f(total)}.")


def _pick(title: str, options: list[str], default: str | None = None) -> str | None:
    typer.echo(title)
    for n, o in enumerate(options, 1):
        typer.echo(f"  {n:>2}. {o}" + ("  (current)" if o == default else ""))
    ans = typer.prompt("number (Enter = keep)", default="", show_default=False).strip()
    if not ans:
        return default
    return options[int(ans) - 1] if ans.isdigit() and 1 <= int(ans) <= len(options) else default


@app.command()
def review(audit: int = typer.Option(0, help="Review N random auto-applied items instead of the queue (measures accuracy at high confidence)"),
           limit: int = typer.Option(0, help="Stop after N items")):
    """Weekly review: accept (y) or correct (n) each flagged / needs-review transaction."""
    from alaka.core.config import load_config
    from alaka.core.db import session_scope
    from alaka.core.money import format_cents as f
    from alaka.review import service

    cfg = load_config()
    done = 0
    with session_scope() as db:
        items = service.audit_sample(db, audit) if audit else service.queue(db)
        c = service.count(db)
        typer.echo(f"{c['needs_review']} need review, {c['flagged']} flagged." if not audit else f"Auditing {len(items)} random auto-applied items.")
        for n, it in enumerate(items, 1):
            if limit and done >= limit:
                break
            t, c = it.tx, it.cls
            conf = " / ".join(f"{x:.2f}" for x in (c.flow_type_conf, c.category_conf) if x is not None)
            tags = ", ".join(k for k, v in (c.tags or {}).items() if v.get("value") is True and k != "unusualness")
            typer.echo(f"\n[{n}/{len(items)}] {t.posted_date}  {f(t.amount_cents):>11}  {t.merchant_name or t.description}")
            typer.echo(f"      {it.account.name} ··{it.account.mask or ''}   plaid: {t.plaid_category_detailed}")
            typer.echo(f"      suggested: {c.flow_type}" + (f" / {c.category}" if c.category else "") + f"   confidence {conf or '-'}   [{c.source}]" + (f"   tags: {tags}" if tags else ""))
            if c.review_reason:
                typer.echo(f"      why: {c.review_reason}")
            ans = typer.prompt("accept? [y]es / [n]o, correct / [s]kip / [q]uit", default="y").strip().lower()[:1]
            if ans == "q":
                break
            if ans == "s":
                continue
            try:
                if ans == "y":
                    service.accept(db, t.id)
                else:
                    flow = _pick("What kind of money movement is it?", list(cfg.flow_types), c.flow_type)
                    cat = _pick("Which category?", list(cfg.categories), c.category) if flow == "spending" else None
                    always = typer.confirm("Always apply to this merchant?", default=False)
                    _, rule = service.correct(db, cfg, t.id, flow_type=flow, category=cat, always=always)
                    if rule:
                        typer.echo(f"      rule saved for {rule.merchant_pattern!r}")
                done += 1
            except ValueError as e:
                typer.echo(f"      cannot save: {e}")
        typer.echo(f"\nReviewed {done}. Remaining: {service.count(db)['total']}")


@app.command("eval")
def eval_(labeled_by: str = typer.Option(None, help="ananth | assistant (default: all labels)")):
    """Jev accuracy (by confidence band) vs your confirmed labels, with Plaid's categories as the baseline."""
    from alaka.core.db import session_scope
    from alaka.review.accuracy import accuracy

    with session_scope() as db:
        r = accuracy(db, labeled_by)
    typer.echo(f"Confirmed labels used: {r['labeled']} ({r['labeled_by']})")
    for name, key in (("Layer 1 (type of money movement)", "jev_layer1"), ("Layer 2 (category)", "jev_layer2")):
        typer.echo(f"\nJev {name}")
        for band, v in r[key].items():
            typer.echo(f"  {band:8} n={v['n']:<4} correct={v['correct']:<4} " + (f"{v['accuracy']:.1%}" if v["accuracy"] is not None else "-"))
    typer.echo("\nPlaid baseline (same items)")
    for k, v in r["plaid_baseline"].items():
        typer.echo(f"  {k:30} n={v['n']:<4} correct={v['correct']:<4} " + (f"{v['accuracy']:.1%}" if v["accuracy"] is not None else "-"))
    typer.echo("\n" + r["note"])


@app.command()
def ui(port: int = 8501):
    """Start the API (localhost:8000) and the Streamlit proof-of-concept UI (localhost:PORT)."""
    import subprocess
    import sys
    import time

    import socket

    from alaka.core.config import ROOT

    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", 8000)) == 0:
            typer.echo("Port 8000 is already in use (an old `alaka serve`?). Stop it first, or the UI would talk to a stale API.")
            raise typer.Exit(1)
    api = subprocess.Popen([sys.executable, "-m", "uvicorn", "alaka.api.main:app", "--host", "127.0.0.1", "--port", "8000"], cwd=ROOT)
    try:
        time.sleep(2)
        subprocess.run([sys.executable, "-m", "streamlit", "run", "ui/app.py", "--server.address", "127.0.0.1", "--server.port", str(port),
                        "--browser.gatherUsageStats", "false"], cwd=ROOT)
    finally:
        api.terminate()


budget_app = typer.Typer(help="Monthly budgets per category")
app.add_typer(budget_app, name="budget")


@budget_app.command("set")
def budget_set(category: str, monthly: str = typer.Argument(..., help="Dollars per month, e.g. 600 (use 'none' to remove)")):
    from alaka.core.config import load_config
    from alaka.core.db import session_scope
    from alaka.core.money import dollars_to_cents
    from alaka.insights import budgets

    with session_scope() as db:
        budgets.set_budget(db, load_config(), category, None if monthly.lower() == "none" else dollars_to_cents(monthly))
    typer.echo("ok")


@budget_app.command("status")
def budget_status_cmd(month: str = typer.Argument(None, help="YYYY-MM (default: this month)")):
    from datetime import date

    from alaka.core.config import load_config
    from alaka.core.db import session_scope
    from alaka.core.money import format_cents as f
    from alaka.insights import budgets

    d = date.today()
    y, m = map(int, month.split("-")) if month else (d.year, d.month)
    with session_scope() as db:
        s = budgets.status(db, load_config(), y, m)
    typer.echo(f"{s['month']}  day {s['days_elapsed']}/{s['days_in_month']}")
    for r in s["rows"]:
        typer.echo(f"{r['category']:28} budget {f(r['budget']) if r['budget'] is not None else '-':>10}  spent {f(r['spent']):>10}  "
                   f"{'%.0f%%' % r['pct'] if r['pct'] is not None else '':>5}  projected {f(r['projected']):>10}" + ("  OVER" if r["over"] else ""))
    typer.echo(f"total budget {f(s['total_budget'])}, spent in budgeted categories {f(s['spent_in_budgeted'])}, all spending {f(s['spent_total'])}")


db_app = typer.Typer(help="Database tools (migrations, copying between databases)")
app.add_typer(db_app, name="db")


def _resolve_url(v: str) -> str:
    """'env:NAME' reads the URL from an environment variable (keeps passwords out of shell history)."""
    import os

    if v.startswith("env:"):
        got = os.environ.get(v[4:])
        if not got:
            raise typer.BadParameter(f"environment variable {v[4:]} is not set")
        return got
    return v


@db_app.command("upgrade")
def db_upgrade(url: str = typer.Argument(..., help="Database URL, or env:NAME")):
    """Create/upgrade the schema in a database to the latest migration."""
    from alembic import command
    from alembic.config import Config

    from alaka.core.config import ROOT
    from alaka.core.db import make_engine

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    with make_engine(_resolve_url(url)).begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
    typer.echo("schema is at head")


@db_app.command("copy")
def db_copy(target: str = typer.Argument(..., help="Target database URL (empty, at the latest schema), or env:NAME"),
            source: str = typer.Option(None, help="Source URL (default: the configured database)"),
            allow_orphans: bool = typer.Option(False, help="Copy even if the source has rows that point at missing parents"),
            reencrypt_tokens: bool = typer.Option(False, "--reencrypt-tokens", help="Re-seal Plaid tokens under the key in $ALAKA_TARGET_FERNET_KEY (use for production)")):
    """Copy everything from one database to another and verify the copy is identical."""
    import json
    import os

    from alaka.core import secrets
    from alaka.core.copydb import CopyError, copy_database, fernet_reencryptor
    from alaka.core.db import make_engine

    kw = {}
    try:
        if reencrypt_tokens:
            new_key = os.environ.get("ALAKA_TARGET_FERNET_KEY")
            if not new_key:
                raise CopyError("set ALAKA_TARGET_FERNET_KEY (the production key) in your environment first")
            kw["token_transform"], kw["token_check"] = fernet_reencryptor(secrets.require(secrets.FERNET_MASTER_KEY), new_key)
        rep = copy_database(make_engine(_resolve_url(source) if source else None), make_engine(_resolve_url(target)), allow_orphans, **kw)
    except CopyError as e:
        typer.echo(f"STOPPED: {e}"); raise typer.Exit(1)
    typer.echo(json.dumps(rep, indent=2))


@db_app.command("check-tokens")
def db_check_tokens(database: str = typer.Argument(..., help="Database URL, or env:NAME")):
    """Can the key in $ALAKA_TARGET_FERNET_KEY open every stored Plaid token? Prints counts only, never a token."""
    import os

    from cryptography.fernet import Fernet, InvalidToken
    from sqlalchemy import select

    from alaka.core.db import make_engine
    from alaka.core.models import Item

    key = os.environ.get("ALAKA_TARGET_FERNET_KEY")
    if not key:
        raise typer.BadParameter("set ALAKA_TARGET_FERNET_KEY first")
    f = Fernet(key.encode())
    ok = bad = 0
    with make_engine(_resolve_url(database)).connect() as c:
        for (ct,) in c.execute(select(Item.access_token_enc)):
            try:
                f.decrypt(bytes(ct)); ok += 1
            except InvalidToken:
                bad += 1
    typer.echo(f"tokens opened with this key: {ok}, not opened: {bad}")
    if bad:
        raise typer.Exit(1)


backup_app = typer.Typer(help="Encrypted backups (age). The server only ever needs the PUBLIC key.")
app.add_typer(backup_app, name="backup")


@backup_app.command("keygen")
def backup_keygen(out: str = typer.Option(..., help="Where to write the PRIVATE key (created 0600, never overwritten)")):
    """Make a key pair. Keep the private key file in your password manager plus an offline copy; share only the public key."""
    from alaka.core.backup import generate_keypair, write_secret_file

    secret, public = generate_keypair()
    write_secret_file(out, secret)
    typer.echo(f"Private key written to {out} (keep it safe: without it backups cannot be opened).")
    typer.echo(f"Public key (safe to share, set as ALAKA_BACKUP_RECIPIENT): {public}")


@backup_app.command("create")
def backup_create(out: str = typer.Option(..., help="Output file, e.g. alaka-2026-10-05.age"),
                  recipient: list[str] = typer.Option(None, "--recipient", help="age public key (repeatable). Default: $ALAKA_BACKUP_RECIPIENT"),
                  database: str = typer.Option(None, help="Database URL or env:NAME (default: the configured database)")):
    """Write an encrypted backup of the whole database."""
    import os

    from alaka.core.backup import BackupError, create_backup
    from alaka.core.db import make_engine

    recipients = recipient or ([os.environ["ALAKA_BACKUP_RECIPIENT"]] if os.environ.get("ALAKA_BACKUP_RECIPIENT") else [])
    try:
        blob, summary = create_backup(make_engine(_resolve_url(database) if database else None), recipients)
    except BackupError as e:
        typer.echo(f"STOPPED: {e}"); raise typer.Exit(1)
    with open(out, "xb") as f:   # never overwrite an existing backup
        f.write(blob)
    typer.echo(f"{out}: {summary['rows']} rows in {len(summary['tables'])} tables, {len(blob):,} bytes, schema {summary['alembic_revision']}")


@backup_app.command("make-role")
def backup_make_role(database: str = typer.Option(..., help="The OWNER database URL (direct), or env:NAME"),
                     role: str = typer.Option("alaka_backup", help="Name of the read-only login to create or reset"),
                     clipboard: bool = typer.Option(False, "--clipboard", help="Put the new connection URL on the clipboard (macOS). The URL is never printed.")):
    """Create (or reset the password of) a READ-ONLY database login for the nightly backup job, and copy its connection
    string to the clipboard so you can paste it into the GitHub secret BACKUP_DATABASE_URL. Never prints the password."""
    import subprocess

    from alaka.core.backup import BackupError, make_readonly_role
    from alaka.core.db import make_engine

    if not clipboard:
        typer.echo("STOPPED: the connection string is never printed; add --clipboard (macOS) to receive it."); raise typer.Exit(2)
    try:
        url = make_readonly_role(make_engine(_resolve_url(database)), role)
    except BackupError as e:
        typer.echo(f"STOPPED: {e}"); raise typer.Exit(1)
    subprocess.run(["pbcopy"], input=url.encode(), check=True)
    typer.echo(f"Read-only login '{role}' is ready (it can read, and cannot write or create anything: checked).")
    typer.echo("Its connection string is on your clipboard: paste it into the GitHub secret BACKUP_DATABASE_URL, then clear the clipboard (pbcopy < /dev/null).")


@backup_app.command("freshness")
def backup_freshness(database: str = typer.Option(None, help="Database URL or env:NAME (default: the configured database)"),
                     max_hours: float = typer.Option(36, help="Fail if the last completed sync is older than this")):
    """Exit 1 if the daily refresh has stopped (so the backup job, and GitHub's failure email, flag it)."""
    from alaka.core.db import make_engine
    from alaka.core.freshness import check_fresh

    ok, msg = check_fresh(make_engine(_resolve_url(database) if database else None), max_hours)
    typer.echo(("OK: " if ok else "STALE: ") + msg)
    if not ok:
        raise typer.Exit(1)


@backup_app.command("prune-list")
def backup_prune_list(today: str = typer.Option(None, help="YYYY-MM-DD (default: today)")):
    """Read backup file names on stdin and print the ones to delete (30 days of dailies + the first of each of 12 months)."""
    import sys
    from datetime import date

    from alaka.core.retention import select_deletions

    names = [l.strip() for l in sys.stdin if l.strip()]
    for n in select_deletions(names, date.fromisoformat(today) if today else date.today()):
        typer.echo(n)


@backup_app.command("restore-test")
def backup_restore_test(file: str, identity: str = typer.Option(..., help="Path to your PRIVATE key file")):
    """Prove a backup works: decrypt, rebuild a scratch database, verify every table against the manifest. Touches nothing real."""
    import json

    from alaka.core.backup import BackupError, restore_test

    try:
        rep = restore_test(open(file, "rb").read(), open(identity).read())
    except (BackupError, OSError) as e:
        typer.echo(f"FAILED: {e}"); raise typer.Exit(1)
    typer.echo(json.dumps(rep, indent=2))


@backup_app.command("restore")
def backup_restore(file: str, identity: str = typer.Option(..., help="Path to your PRIVATE key file"),
                   into: str = typer.Option(..., help="EMPTY target database URL (or env:NAME) at the latest schema")):
    """Disaster recovery: load a backup into an empty database and verify it."""
    import json

    from alaka.core.backup import BackupError, restore
    from alaka.core.copydb import schema_state
    from alaka.core.db import make_engine

    target = make_engine(_resolve_url(into))
    cur, head = schema_state(target)
    if cur != head:
        typer.echo(f"STOPPED: target schema is {cur or 'empty'}, expected {head}. Run `alaka db upgrade` on it first."); raise typer.Exit(1)
    try:
        typer.echo(json.dumps(restore(open(file, "rb").read(), open(identity).read(), target), indent=2))
    except (BackupError, OSError) as e:
        typer.echo(f"FAILED: {e}"); raise typer.Exit(1)


@db_app.command("parity")
def db_parity(a: str = typer.Argument(..., help="First database URL, or env:NAME"), b: str = typer.Argument(..., help="Second database URL, or env:NAME")):
    """Run every dashboard computation on both databases and report whether the answers are identical."""
    import json

    from alaka.core.db import make_engine
    from alaka.core.parity import compare

    rep = compare(make_engine(_resolve_url(a)), make_engine(_resolve_url(b)))
    typer.echo(json.dumps(rep, indent=2))
    if rep["differing"]:
        raise typer.Exit(1)


staging_app = typer.Typer(help="Check a deployed environment from the outside")
app.add_typer(staging_app, name="staging")


@staging_app.command("probe")
def staging_probe(url: str = typer.Argument(..., help="e.g. https://alaka-staging.hariharan.uk"),
                  also: list[str] = typer.Option(None, "--also", help="Another URL for the same deployment, e.g. its *.vercel.app address (repeatable)"),
                  app_auth: bool = typer.Option(False, "--app-auth", help="The app's own Google sign-in is the gate (Vercel protection is off): pages are public, every /api route must answer 401")):
    """Request the site as a stranger. Every request must be stopped at the login gate; anything that reaches the app is a failure."""
    from alaka import staging

    failed = False
    for u in [url, *(also or [])]:
        rep = (staging.probe_app_auth if app_auth else staging.probe)(u, staging.default_client())
        typer.echo(f"\n{u}\n{rep}")
        failed |= not rep.ok
    typer.echo("\nNOT PROTECTED: fix this before putting any data here." if failed else "\nAll requests were stopped at the gate." if not app_auth else "\nEvery API request from a stranger was refused.")
    if failed:
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
