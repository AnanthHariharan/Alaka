import gzip
import json
import os
import stat
from datetime import date, datetime

import pyrage
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from typer.testing import CliRunner

from alaka.core import models
from alaka.core.backup import BackupError, create_backup, generate_keypair, restore, restore_test, write_secret_file
from alaka.core.db import Base
from tests.conftest import fresh_engine
from tests.test_copydb import seed, sqlite_engine

PG = os.environ.get("ALAKA_TEST_DATABASE_URL")


@pytest.fixture
def keys():
    return generate_keypair()


def test_roundtrip_restore_test_verifies_every_table(keys):
    secret, public = keys
    src = sqlite_engine(); seed(src)
    blob, summary = create_backup(src, [public])
    assert summary["rows"] > 5 and summary["tables"]["transactions"] == 2
    rep = restore_test(blob, secret)
    assert rep["tables_verified"] == len(Base.metadata.tables) and rep["integrity_check"] == "ok" and rep["rows"] == summary["rows"]


def test_backup_is_really_encrypted(keys):
    _, public = keys
    src = sqlite_engine(); seed(src)
    blob, _ = create_backup(src, [public])
    for needle in (b"Cafe", b"Chase", b"transactions", b"food_and_drink", b"sealed"):
        assert needle not in blob
    assert blob.startswith(b"age-encryption.org")


def test_only_the_matching_private_key_opens_it(keys):
    secret, public = keys
    other_secret, _ = generate_keypair()
    src = sqlite_engine(); seed(src)
    blob, _ = create_backup(src, [public])
    with pytest.raises(BackupError, match="could not decrypt"):
        restore_test(blob, other_secret)
    with pytest.raises(BackupError, match="could not decrypt"):
        restore_test(blob[:-5] + b"XXXXX", secret)               # flipped bytes: age is authenticated encryption
    with pytest.raises(BackupError, match="could not decrypt"):
        restore_test(b"not an age file", secret)


def test_multiple_recipients_each_can_restore():
    (s1, p1), (s2, p2) = generate_keypair(), generate_keypair()
    src = sqlite_engine(); seed(src)
    blob, _ = create_backup(src, [p1, p2])
    assert restore_test(blob, s1)["rows"] == restore_test(blob, s2)["rows"]


def test_invalid_recipient_and_no_recipient_are_refused():
    src = sqlite_engine()
    with pytest.raises(BackupError, match="valid age public key"):
        create_backup(src, ["not-a-key"])
    with pytest.raises(BackupError, match="at least one"):
        create_backup(src, [])


def test_restore_test_catches_a_backup_whose_contents_were_altered(keys):
    """Someone with the PUBLIC key can forge a file, but it must not pass verification against its own manifest."""
    secret, public = keys
    src = sqlite_engine(); seed(src)
    blob, _ = create_backup(src, [public])
    raw = gzip.decompress(pyrage.decrypt(blob, [pyrage.x25519.Identity.from_str(secret)])).decode().splitlines()
    out = []
    for line in raw:
        o = json.loads(line)
        if o.get("t") == "transactions" and o["r"]["id"] == 5:
            o["r"]["amount_cents"] = 1
        out.append(json.dumps(o))
    forged = pyrage.encrypt(gzip.compress(("\n".join(out) + "\n").encode()), [pyrage.x25519.Recipient.from_str(public)])
    with pytest.raises(BackupError, match="verification FAILED") as e:
        restore_test(forged, secret)
    assert "transactions" in str(e.value)


def test_restore_preserves_types_and_big_numbers(keys):
    secret, public = keys
    src = sqlite_engine(); seed(src)
    blob, _ = create_backup(src, [public])
    dst = sqlite_engine()
    restore(blob, secret, dst)
    s = sessionmaker(dst)()
    t = s.get(models.Transaction, 9)
    assert t.amount_cents == -5_000_000_000 and t.posted_date == date(2026, 3, 2)
    assert s.get(models.Item, 1).last_synced_at == datetime(2026, 10, 5, 8, 59, 1, 123456)       # microseconds survive
    assert s.get(models.Item, 1).access_token_enc == b"\x00\x01sealed"                          # sealed tokens stay byte-identical
    assert s.query(models.TransactionRaw).one().payload == {"amount": 42.5, "name": "Café ☕"}   # unicode and JSON survive


def test_restore_refuses_a_target_that_has_data(keys):
    secret, public = keys
    src = sqlite_engine(); seed(src)
    blob, _ = create_backup(src, [public])
    with pytest.raises(BackupError, match="not empty"):
        restore(blob, secret, src)


def test_keygen_file_is_private_and_never_overwritten(tmp_path):
    path = str(tmp_path / "key.txt")
    secret, _ = generate_keypair()
    write_secret_file(path, secret)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    with pytest.raises(FileExistsError):
        write_secret_file(path, "other")
    assert open(path).read().strip() == secret


def test_cli_end_to_end(tmp_path, monkeypatch):
    from alaka.cli import app
    dbfile = tmp_path / "a.db"
    eng = create_engine(f"sqlite:///{dbfile}"); Base.metadata.create_all(eng); seed(eng)
    r = CliRunner()
    key = tmp_path / "k.txt"
    out = r.invoke(app, ["backup", "keygen", "--out", str(key)])
    assert out.exit_code == 0 and "age1" in out.output and "AGE-SECRET-KEY" not in out.output      # private key never printed
    public = out.output.split(": ")[-1].strip()
    bak = tmp_path / "b.age"
    out = r.invoke(app, ["backup", "create", "--out", str(bak), "--recipient", public, "--database", f"sqlite:///{dbfile}"])
    assert out.exit_code == 0 and "rows in" in out.output
    assert r.invoke(app, ["backup", "create", "--out", str(bak), "--recipient", public, "--database", f"sqlite:///{dbfile}"]).exit_code != 0   # no overwrite
    ok = r.invoke(app, ["backup", "restore-test", str(bak), "--identity", str(key)])
    assert ok.exit_code == 0 and '"integrity_check": "ok"' in ok.output
    bad = tmp_path / "wrong.txt"; write_secret_file(str(bad), generate_keypair()[0])
    assert r.invoke(app, ["backup", "restore-test", str(bak), "--identity", str(bad)]).exit_code == 1


def test_recipient_from_environment(tmp_path, monkeypatch):
    from alaka.cli import app
    _, public = generate_keypair()
    monkeypatch.setenv("ALAKA_BACKUP_RECIPIENT", public)
    dbfile = tmp_path / "a.db"
    eng = create_engine(f"sqlite:///{dbfile}"); Base.metadata.create_all(eng)
    out = CliRunner().invoke(app, ["backup", "create", "--out", str(tmp_path / "e.age"), "--database", f"sqlite:///{dbfile}"])
    assert out.exit_code == 0


@pytest.mark.skipif(not PG, reason="needs ALAKA_TEST_DATABASE_URL (Postgres)")
def test_backup_from_postgres_restores_into_sqlite_and_back_into_postgres(keys):
    secret, public = keys
    pg = fresh_engine(seed_user=False)
    sqlite_src = sqlite_engine(); seed(sqlite_src)
    from alaka.core.copydb import copy_database
    copy_database(sqlite_src, pg, check_schema=False)
    blob, summary = create_backup(pg, [public])
    assert restore_test(blob, secret)["rows"] == summary["rows"]                    # Postgres -> scratch SQLite
    pg2 = fresh_engine(seed_user=False)
    rep = restore(blob, secret, pg2)                                                # Postgres -> Postgres (disaster recovery)
    assert rep["rows"] == summary["rows"]
    s = sessionmaker(pg2)()
    t = models.Transaction(plaid_transaction_id="n", account_id=1, posted_date=date(2026, 4, 1), amount_cents=-1, description="n")
    s.add(t); s.commit()
    assert t.id == 10                                                                # sequences moved past restored ids
