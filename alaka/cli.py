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


if __name__ == "__main__":
    app()
