"""Encrypted logical backups, independent of the database engine (no pg_dump needed).

File = age-encrypted gzip of JSON lines: a manifest (per-table row counts and content hashes) then one line per row.
Only the PUBLIC key is needed to create a backup, so the server can never read its own backups; the private key stays
with the owner. `restore_test` proves a backup is usable: decrypt, rebuild a scratch database, re-hash every table and
compare with the manifest.
"""
import base64
import gzip
import io
import json
import os
from datetime import date, datetime, timezone

import pyrage
from pyrage import x25519
from sqlalchemy import JSON, Date, DateTime, LargeBinary, create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from alaka.core import models  # noqa: F401
from alaka.core.copydb import CopyError, fingerprint_rows, schema_state
from alaka.core.db import Base

FORMAT = 1


class BackupError(Exception):
    pass


def generate_keypair() -> tuple[str, str]:
    """-> (secret identity 'AGE-SECRET-KEY-...', public recipient 'age1...')."""
    i = x25519.Identity.generate()
    return str(i), str(i.to_public())


def _enc(col, v):
    if v is None:
        return None
    t = col.type
    if isinstance(t, DateTime):
        return v.isoformat()
    if isinstance(t, Date):
        return v.isoformat()
    if isinstance(t, LargeBinary):
        return base64.b64encode(bytes(v)).decode()
    return v  # JSON, numbers, strings, booleans are already JSON-safe


def _dec(col, v):
    if v is None:
        return None
    t = col.type
    if isinstance(t, DateTime):
        return datetime.fromisoformat(v)
    if isinstance(t, Date):
        return date.fromisoformat(v)
    if isinstance(t, LargeBinary):
        return base64.b64decode(v)
    return v


def create_backup(engine: Engine, recipients: list[str]) -> tuple[bytes, dict]:
    """-> (encrypted file bytes, summary). Reads every table in ONE transaction so the snapshot is consistent."""
    if not recipients:
        raise BackupError("at least one age recipient (public key) is required")
    try:
        keys = [x25519.Recipient.from_str(r) for r in recipients]
    except Exception:
        raise BackupError("recipient is not a valid age public key (expected age1...)") from None
    tables, lines, summary = {}, [], {}
    with engine.connect() as c:
        if engine.dialect.name == "postgresql":
            c.execution_options(isolation_level="REPEATABLE READ")
        for t in Base.metadata.sorted_tables:
            rows = [tuple(r) for r in c.execute(select(t))]
            n, h = fingerprint_rows(t, rows)
            tables[t.name] = {"rows": n, "sha256": h}
            summary[t.name] = n
            for row in rows:
                lines.append(json.dumps({"t": t.name, "r": {col.name: _enc(col, v) for col, v in zip(t.columns, row)}}, separators=(",", ":")))
    cur, head = schema_state(engine)
    manifest = {"format": FORMAT, "created_at": datetime.now(timezone.utc).isoformat(), "alembic_revision": cur, "tables": tables}
    raw = ("\n".join([json.dumps(manifest, separators=(",", ":"))] + lines) + "\n").encode()
    return pyrage.encrypt(gzip.compress(raw, 6), keys), {"tables": summary, "rows": sum(summary.values()), "alembic_revision": cur}


def _decrypt(blob: bytes, identity: str) -> tuple[dict, dict[str, list[dict]]]:
    try:
        plain = pyrage.decrypt(blob, [x25519.Identity.from_str(identity.strip())])
    except Exception:
        raise BackupError("could not decrypt: wrong private key, or the file is corrupted or has been tampered with") from None
    try:
        raw = gzip.decompress(plain).decode().splitlines()
        manifest = json.loads(raw[0])
        rows: dict[str, list[dict]] = {}
        for line in raw[1:]:
            o = json.loads(line)
            rows.setdefault(o["t"], []).append(o["r"])
    except Exception:
        raise BackupError("backup content is not in the expected format") from None
    if manifest.get("format") != FORMAT:
        raise BackupError(f"unsupported backup format {manifest.get('format')}")
    return manifest, rows


def restore(blob: bytes, identity: str, target: Engine, create_schema: bool = False) -> dict:
    """Load a backup into `target` (must be empty), then verify every table against the manifest."""
    manifest, rows = _decrypt(blob, identity)
    if create_schema:
        Base.metadata.create_all(target)
    with target.connect() as s:   # a plain connection, not an ORM session: this tool works on whole databases, not on one person's
        for t in Base.metadata.sorted_tables:
            if s.execute(select(t).limit(1)).first() is not None:
                raise BackupError(f"target table {t.name} is not empty; refusing to restore into a database with data")
    with target.begin() as c:
        for t in Base.metadata.sorted_tables:
            cols = {col.name: col for col in t.columns}
            data = [{k: _dec(cols[k], v) for k, v in r.items()} for r in rows.get(t.name, [])]
            for i in range(0, len(data), 500):
                c.execute(t.insert(), data[i:i + 500])
        if target.dialect.name == "postgresql":
            from sqlalchemy import text
            for t in Base.metadata.sorted_tables:
                pk = list(t.primary_key.columns)
                if len(pk) == 1 and pk[0].type.python_type is int and pk[0].autoincrement is not False:
                    c.execute(text(f"select setval(pg_get_serial_sequence('{t.name}', '{pk[0].name}'), "
                                   f"coalesce((select max({pk[0].name}) from {t.name}), 0) + 1, false)"))
    bad = {}
    with target.connect() as c:
        for t in Base.metadata.sorted_tables:
            got = fingerprint_rows(t, [tuple(r) for r in c.execute(select(t))])
            want = manifest["tables"].get(t.name)
            if want is None or got != (want["rows"], want["sha256"]):
                bad[t.name] = {"expected_rows": (want or {}).get("rows"), "restored_rows": got[0]}
    if bad:
        raise BackupError(f"restore verification FAILED for: {bad}")
    return {"created_at": manifest["created_at"], "alembic_revision": manifest["alembic_revision"],
            "tables_verified": len(manifest["tables"]), "rows": sum(t["rows"] for t in manifest["tables"].values())}


def restore_test(blob: bytes, identity: str) -> dict:
    """Prove a backup is usable by restoring it into a throwaway in-memory database. Nothing real is touched."""
    scratch = create_engine("sqlite://")
    rep = restore(blob, identity, scratch, create_schema=True)
    with scratch.connect() as c:
        from sqlalchemy import text
        rep["integrity_check"] = c.execute(text("pragma integrity_check")).scalar()
    if rep["integrity_check"] != "ok":
        raise BackupError("restored database failed its integrity check")
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from alaka.core.config import ROOT
    cfg = Config(str(ROOT / "alembic.ini")); cfg.set_main_option("script_location", str(ROOT / "migrations"))
    rep["schema_matches_current_code"] = rep["alembic_revision"] == ScriptDirectory.from_config(cfg).get_current_head()
    return rep


def write_secret_file(path: str, content: str) -> None:
    """Create a file readable only by the owner; refuses to overwrite."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(content + "\n")


ROLE_NAME = __import__("re").compile(r"^[a-z_][a-z0-9_]{0,30}$")


def make_readonly_role(owner_engine: Engine, role: str = "alaka_backup") -> str:
    """Create (or reset) a login that can only READ the database, and return its connection URL.

    The nightly backup job needs nothing more, so a leaked credential can neither change nor delete anything. Run with
    the owner's engine. The password is random and exists only inside the returned URL (the caller must not print it).
    Proves the result before returning: the new login can read, and cannot write or create tables."""
    import secrets as _secrets

    from sqlalchemy import text
    from sqlalchemy.engine import make_url

    if owner_engine.dialect.name != "postgresql":
        raise BackupError("a read-only role only makes sense on Postgres")
    if not ROLE_NAME.match(role):
        raise BackupError("role name must be lowercase letters, digits and underscores")
    password = _secrets.token_urlsafe(24)                      # URL-safe, so it can sit inside a connection string
    with owner_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        exists = c.execute(text("select 1 from pg_roles where rolname = :r"), {"r": role}).scalar()
        c.exec_driver_sql(f'{"ALTER" if exists else "CREATE"} ROLE "{role}" WITH LOGIN PASSWORD \'{password}\' NOSUPERUSER NOCREATEDB NOCREATEROLE')
        db = c.execute(text("select current_database()")).scalar()
        owner = c.execute(text("select current_user")).scalar()
        for stmt in (f'REVOKE ALL ON SCHEMA public FROM "{role}"', f'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM "{role}"',
                     f'GRANT CONNECT ON DATABASE "{db}" TO "{role}"', f'GRANT USAGE ON SCHEMA public TO "{role}"',
                     f'GRANT SELECT ON ALL TABLES IN SCHEMA public TO "{role}"',
                     f'ALTER DEFAULT PRIVILEGES FOR ROLE "{owner}" IN SCHEMA public GRANT SELECT ON TABLES TO "{role}"'):
            c.exec_driver_sql(stmt)
    url = make_url(owner_engine.url.render_as_string(hide_password=False)).set(username=role, password=password)
    ro = create_engine(url, poolclass=__import__("sqlalchemy.pool", fromlist=["NullPool"]).NullPool)
    try:
        with ro.connect() as c:
            c.execute(text("select count(*) from users"))        # can read
        for forbidden in ("create table _alaka_probe (i int)", "update users set name = name", "delete from users"):
            try:
                with ro.begin() as c:
                    c.exec_driver_sql(forbidden)
            except Exception:
                continue
            raise BackupError(f"the backup login can write ({forbidden.split()[0]}); refusing to use it")
    finally:
        ro.dispose()
    return url.render_as_string(hide_password=False)
