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


@app.command()
def sync(trigger: str = "cli", wait: int = typer.Option(90, help="Seconds to wait for a brand-new item's history")):
    """Pull transactions, investments, liabilities and balances from Plaid."""
    from alaka.core.db import make_engine
    from alaka.plaid_io.client import plaid_client
    from alaka.plaid_io.runner import SyncAlreadyRunning, run_sync

    try:
        rep = run_sync(make_engine(), plaid_client(), trigger, wait_seconds=wait)
    except SyncAlreadyRunning:
        typer.echo("Another sync is already running."); raise typer.Exit(2)
    for r in rep.get("items", []):
        parts = [f"{k}={v}" for k, v in r.items() if k in ("transactions", "investments", "liabilities", "balances")]
        typer.echo(f"{r['institution']}: " + ("; ".join(map(str, parts)) or "-") + (f"  ERRORS {r['errors']}" if r["errors"] else ""))
    typer.echo(f"status: {rep.get('status', rep.get('error'))}")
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


if __name__ == "__main__":
    app()
