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


def fingerprint_rows(table, rows, mask: str | None = None) -> tuple[int, str]:
    """(row count, content hash) of python-typed rows. Sorted in Python, never by the database."""
    pk = [i for i, c in enumerate(table.columns) if c.primary_key]
    masked = table.columns.keys().index(mask) if mask else None
    canon = [tuple("<masked>" if i == masked else _canon(v) for i, v in enumerate(row)) for row in rows]
    canon.sort(key=lambda r: tuple(r[i] for i in pk))
    h = hashlib.sha256()
    for r in canon:
        h.update("|".join(r).encode()); h.update(b"\n")
    return len(canon), h.hexdigest()


def table_fingerprint(engine: Engine, table, mask: str | None = None) -> tuple[int, str]:
    """(row count, content hash). Rows are sorted in Python, never by the database: SQLite sorts text by bytes and
    Postgres by locale, so ORDER BY on a string key would hash identical data in different orders."""
    with engine.connect() as c:
        return fingerprint_rows(table, [tuple(r) for r in c.execute(select(table))], mask)


def fernet_reencryptor(old_key: str, new_key: str):
    """-> (transform, check). transform(ciphertext) re-seals a token under the new key; check(old_ct, new_ct) confirms both
    hold the same plaintext. Plaintext tokens exist only briefly in memory and are never logged or returned."""
    from cryptography.fernet import Fernet, InvalidToken

    if old_key == new_key:
        raise CopyError("the production key must be different from the local one (reusing it defeats rotating)")
    old, new = Fernet(old_key.encode()), Fernet(new_key.encode())

    def transform(ct: bytes) -> bytes:
        try:
            return new.encrypt(old.decrypt(ct))
        except InvalidToken:
            raise CopyError("a stored Plaid token could not be decrypted with the source key (wrong FERNET_MASTER_KEY?)") from None

    def check(old_ct: bytes, new_ct: bytes) -> bool:
        try:
            return old.decrypt(old_ct) == new.decrypt(new_ct)
        except InvalidToken:
            return False

    return transform, check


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


def copy_database(src: Engine, dst: Engine, allow_orphans: bool = False, check_schema: bool = True,
                  token_transform=None, token_check=None) -> dict:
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
    copied, reencrypted = {}, 0
    with src.connect() as s, dst.begin() as d:
        for t in Base.metadata.sorted_tables:
            rows = [dict(r) for r in s.execute(select(t)).mappings().all()]
            if t.name == "items" and token_transform:
                for r in rows:
                    r["access_token_enc"] = token_transform(r["access_token_enc"])
                    reencrypted += 1
            for i in range(0, len(rows), BATCH):
                d.execute(t.insert(), rows[i:i + BATCH])
            copied[t.name] = len(rows)
        if dst.dialect.name == "postgresql":  # explicit ids were inserted, so move each sequence past the max id
            for t in Base.metadata.sorted_tables:
                pk = list(t.primary_key.columns)
                if len(pk) == 1 and pk[0].autoincrement is not False and pk[0].type.python_type is int:
                    d.execute(text(f"select setval(pg_get_serial_sequence('{t.name}', '{pk[0].name}'), "
                                   f"coalesce((select max({pk[0].name}) from {t.name}), 0) + 1, false)"))
    rep = {"copied": copied, "orphans_ignored": orphans, "verification": verify(src, dst, token_check=token_check)}
    if token_transform:
        rep["tokens_reencrypted"] = reencrypted
    return rep


def verify(src: Engine, dst: Engine, token_check=None) -> dict:
    bad, ok = {}, 0
    for t in Base.metadata.sorted_tables:
        mask = "access_token_enc" if (t.name == "items" and token_check) else None
        a, b = table_fingerprint(src, t, mask), table_fingerprint(dst, t, mask)
        problem = a != b
        if mask and not problem:  # everything else matches; now confirm each token decrypts to the same plaintext
            with src.connect() as sc, dst.connect() as dc:
                sa = {r[0]: r[1] for r in sc.execute(select(t.c.id, t.c.access_token_enc))}
                sb = {r[0]: r[1] for r in dc.execute(select(t.c.id, t.c.access_token_enc))}
            problem = any(not token_check(sa[i], sb[i]) for i in sa)
        if problem:
            bad[t.name] = {"source_rows": a[0], "target_rows": b[0], "same_content": a[1] == b[1]}
        else:
            ok += 1
    if bad:
        raise CopyError(f"verification FAILED for: {bad}")
    return {"tables_identical": ok}
