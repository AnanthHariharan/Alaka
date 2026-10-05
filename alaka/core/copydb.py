"""Copy the whole database from one engine to another (SQLite -> Postgres), then PROVE the copy is identical.

Steps: source orphan check (SQLite does not enforce foreign keys; Postgres does) -> target must be empty ->
copy in foreign-key order preserving primary keys -> fix Postgres id counters -> per-table row counts and content
checksums compared. Encrypted Plaid tokens are copied as-is (still sealed with the source's Fernet key).
"""
import hashlib
import json
from datetime import date, datetime

from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine

from alaka.core import models  # noqa: F401
from alaka.core.db import Base

BATCH = 500


class CopyError(Exception):
    pass


def find_orphans(engine: Engine) -> dict[str, int]:
    """{'child.column -> parent': n} for child rows whose foreign key points at nothing."""
    out = {}
    with engine.connect() as c:
        for t in Base.metadata.sorted_tables:
            for fk in t.foreign_key_constraints:
                parent = fk.referred_table
                for col, pcol in zip(fk.columns, (e.column for e in fk.elements)):
                    q = select(func.count()).select_from(t).where(
                        col.is_not(None), ~select(pcol).where(pcol == col).exists())
                    n = c.execute(q).scalar()
                    if n:
                        out[f"{t.name}.{col.name} -> {parent.name}"] = n
    return out


def _canon(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray, memoryview)):
        return bytes(v).hex()
    if isinstance(v, (dict, list)):
        return json.dumps(v, sort_keys=True, default=str)
    return repr(v)


def table_fingerprint(engine: Engine, table) -> tuple[int, str]:
    """(row count, content hash). Rows are sorted in Python, never by the database: SQLite sorts text by bytes and
    Postgres by locale, so ORDER BY on a string key would hash identical data in different orders."""
    pk = [i for i, c in enumerate(table.columns) if c.primary_key]
    with engine.connect() as c:
        rows = [tuple(_canon(v) for v in row) for row in c.execute(select(table))]
    rows.sort(key=lambda r: tuple(r[i] for i in pk))
    h = hashlib.sha256()
    for r in rows:
        h.update("|".join(r).encode()); h.update(b"\n")
    return len(rows), h.hexdigest()


def schema_state(engine: Engine) -> tuple[str | None, str]:
    """(current revision in the database, latest revision in the code)."""
    from alembic.script import ScriptDirectory
    from alembic.config import Config

    from alaka.core.config import ROOT

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    head = ScriptDirectory.from_config(cfg).get_current_head()
    try:
        with engine.connect() as c:
            cur = c.execute(text("select version_num from alembic_version")).scalar()
    except Exception:
        cur = None
    return cur, head


def copy_database(src: Engine, dst: Engine, allow_orphans: bool = False, check_schema: bool = True) -> dict:
    if check_schema:
        for label, e in (("source", src), ("target", dst)):
            cur, head = schema_state(e)
            if cur != head:
                raise CopyError(f"{label} database schema is at {cur or 'nothing'} but the code expects {head}; "
                                f"run `alaka db upgrade <{label} url>` first")
    orphans = find_orphans(src)
    if orphans and not allow_orphans:
        raise CopyError(f"source has orphaned rows (would violate foreign keys on Postgres): {orphans}")
    with dst.connect() as c:
        for t in Base.metadata.sorted_tables:
            if c.execute(select(func.count()).select_from(t)).scalar():
                raise CopyError(f"target table {t.name} is not empty; refusing to copy into a database that has data")
    copied = {}
    with src.connect() as s, dst.begin() as d:
        for t in Base.metadata.sorted_tables:
            rows = s.execute(select(t)).mappings().all()
            for i in range(0, len(rows), BATCH):
                d.execute(t.insert(), [dict(r) for r in rows[i:i + BATCH]])
            copied[t.name] = len(rows)
        if dst.dialect.name == "postgresql":  # explicit ids were inserted, so move each sequence past the max id
            for t in Base.metadata.sorted_tables:
                pk = list(t.primary_key.columns)
                if len(pk) == 1 and pk[0].autoincrement is not False and pk[0].type.python_type is int:
                    d.execute(text(f"select setval(pg_get_serial_sequence('{t.name}', '{pk[0].name}'), "
                                   f"coalesce((select max({pk[0].name}) from {t.name}), 0) + 1, false)"))
    return {"copied": copied, "orphans_ignored": orphans, "verification": verify(src, dst)}


def verify(src: Engine, dst: Engine) -> dict:
    bad, ok = {}, 0
    for t in Base.metadata.sorted_tables:
        a, b = table_fingerprint(src, t), table_fingerprint(dst, t)
        if a != b:
            bad[t.name] = {"source_rows": a[0], "target_rows": b[0], "same_content": a[1] == b[1]}
        else:
            ok += 1
    if bad:
        raise CopyError(f"verification FAILED for: {bad}")
    return {"tables_identical": ok}
