import getpass

import typer

from alaka.core import secrets

app = typer.Typer(help="Alaka personal finance", no_args_is_help=True)
secrets_app = typer.Typer(help="Manage Keychain secrets (values are never printed)")
app.add_typer(secrets_app, name="secrets")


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
