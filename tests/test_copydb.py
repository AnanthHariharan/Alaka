import os
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from alaka.core import models
from alaka.core.copydb import CopyError, copy_database, find_orphans, verify
from alaka.core.db import Base
from tests.conftest import fresh_engine

PG = os.environ.get("ALAKA_TEST_DATABASE_URL")


def sqlite_engine():
    e = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(e)
    return e


def seed(e):
    from alaka.core import scope
    s = scope.bind(sessionmaker(e)(), 1)   # explicit, so this works with or without the default-test-user hook
    s.add(models.User(id=1, email="one@example.test", name="Test One")); s.flush()
    s.add(models.Item(id=1, plaid_item_id="i", institution_name="Chase", access_token_enc=b"\x00\x01sealed", status="healthy",
                      last_synced_at=datetime(2026, 10, 5, 8, 59, 1, 123456)))
    s.add_all([models.Account(id=1, item_id=1, name="Checking", account_class="cash", mask="1", plaid_account_id="a1"),
               models.Account(id=7, name="HSA", account_class="hsa", is_manual=True)])
    s.flush()
    s.add_all([models.Transaction(id=5, plaid_transaction_id="t1", account_id=1, posted_date=date(2026, 3, 1), amount_cents=-4_250,
                                  description="Café", merchant_name="Cafe", pending=False),
               models.Transaction(id=9, plaid_transaction_id="t2", account_id=1, posted_date=date(2026, 3, 2), amount_cents=-5_000_000_000,
                                  description="Big"),
               models.BalanceSnapshot(account_id=7, date=date(2026, 10, 4), current_cents=320051, source="manual")])
    s.flush()
    s.add(models.Classification(transaction_id=5, flow_type="spending", category="food_and_drink", tags={"unusualness": {"value": 0.1, "conf": 0.9}},
                                source="jev", review_status="auto", flow_type_conf=0.97))
    s.add(models.TransactionRaw(plaid_transaction_id="t1", payload={"amount": 42.5, "name": "Café ☕"}))
    s.add(models.Budget(category="housing", monthly_cents=150_000))
    s.commit(); s.close()


def test_copy_between_sqlite_databases_is_identical_and_verified():
    src, dst = sqlite_engine(), sqlite_engine()
    seed(src)
    rep = copy_database(src, dst, check_schema=False)
    assert rep["copied"]["transactions"] == 2 and rep["verification"]["tables_identical"] == len(Base.metadata.tables)
    s = sessionmaker(dst)()
    assert s.get(models.Transaction, 9).amount_cents == -5_000_000_000 and s.get(models.Item, 1).access_token_enc == b"\x00\x01sealed"


def test_refuses_non_empty_target_and_detects_orphans():
    src, dst = sqlite_engine(), sqlite_engine()
    seed(src); seed(dst)
    with pytest.raises(CopyError, match="not empty"):
        copy_database(src, dst, check_schema=False)
    bad = sqlite_engine()
    with bad.begin() as c:   # SQLite lets a child row point at a parent that does not exist
        c.execute(text("insert into users (id, email, name) values (1, 'one@example.test', 'Test One')"))
        c.execute(text("insert into classifications (transaction_id, source, review_status, tags, owner_id) values (999, 'jev', 'auto', '{}', 1)"))
    assert find_orphans(bad) == {"classifications.transaction_id -> transactions": 1}
    with pytest.raises(CopyError, match="orphaned"):
        copy_database(bad, sqlite_engine(), check_schema=False)


def test_verify_catches_a_difference():
    src, dst = sqlite_engine(), sqlite_engine()
    seed(src); copy_database(src, dst, check_schema=False)
    with dst.begin() as c:
        c.execute(text("update transactions set amount_cents = amount_cents + 1 where id = 5"))
    with pytest.raises(CopyError, match="transactions"):
        verify(src, dst)


@pytest.mark.skipif(not PG, reason="needs ALAKA_TEST_DATABASE_URL (Postgres)")
def test_sqlite_to_postgres_copy_identical_and_sequences_advance():
    src = sqlite_engine(); seed(src)
    dst = fresh_engine(seed_user=False)
    rep = copy_database(src, dst, check_schema=False)
    assert rep["verification"]["tables_identical"] == len(Base.metadata.tables)
    s = sessionmaker(dst)()
    # explicit ids were copied; new rows must continue after the max id instead of colliding
    t = models.Transaction(plaid_transaction_id="new", account_id=1, posted_date=date(2026, 4, 1), amount_cents=-100, description="n")
    s.add(t); s.commit()
    assert t.id == 10
    a = models.Account(name="n", account_class="cash"); s.add(a); s.commit()
    assert a.id == 8


def test_refuses_when_schema_is_not_at_head():
    src, dst = sqlite_engine(), sqlite_engine()   # create_all builds tables but no alembic_version
    with pytest.raises(CopyError, match="alaka db upgrade"):
        copy_database(src, dst)


@pytest.mark.skipif(not PG, reason="needs ALAKA_TEST_DATABASE_URL (Postgres)")
def test_verification_is_independent_of_database_text_ordering():
    """Plaid ids are mixed-case strings: SQLite and Postgres order them differently, so the check must not rely on ORDER BY."""
    src = sqlite_engine()
    with src.begin() as c:
        c.execute(text("insert into users (id, email, name) values (1, 'one@example.test', 'Test One')"))
        for i, pid in enumerate(["Zeta-1", "alpha_2", "Beta-3", "alpha-1", "_x", "B"]):
            c.execute(text("insert into transactions_raw (plaid_transaction_id, payload, owner_id) values (:i, :p, 1)"), {"i": pid, "p": '{"n": %d}' % i})
    dst = fresh_engine(seed_user=False)
    rep = copy_database(src, dst, check_schema=False)
    assert rep["verification"]["tables_identical"] == len(Base.metadata.tables)


@pytest.mark.skipif(not PG, reason="needs ALAKA_TEST_DATABASE_URL (Postgres)")
def test_parity_sqlite_vs_postgres_on_copied_data():
    from alaka.core.parity import compare
    src = sqlite_engine(); seed(src)
    dst = fresh_engine(seed_user=False); copy_database(src, dst, check_schema=False)
    rep = compare(src, dst, today=date(2026, 10, 5))
    assert rep["differing"] == [] and rep["identical"] == rep["computations_compared"]


# ---- re-encrypting Plaid tokens under a new (production) key during the copy

def _items_with_tokens(e, old_key):
    from cryptography.fernet import Fernet
    f = Fernet(old_key)
    s = sessionmaker(e)()
    s.add(models.User(id=1, email="one@example.test", name="Test One")); s.flush()
    s.add(models.Item(id=1, plaid_item_id="i1", institution_name="Chase", access_token_enc=f.encrypt(b"access-production-AAA"), status="healthy"))
    s.add(models.Item(id=2, plaid_item_id="i2", institution_name="Schwab", access_token_enc=f.encrypt(b"access-production-BBB"), status="healthy"))
    s.commit(); s.close()


def test_copy_reencrypts_tokens_under_the_new_key_and_verifies():
    from cryptography.fernet import Fernet, InvalidToken
    from alaka.core.copydb import fernet_reencryptor
    old, new = Fernet.generate_key(), Fernet.generate_key()
    src, dst = sqlite_engine(), sqlite_engine()
    _items_with_tokens(src, old)
    transform, check = fernet_reencryptor(old.decode(), new.decode())
    rep = copy_database(src, dst, check_schema=False, token_transform=transform, token_check=check)
    assert rep["verification"]["tables_identical"] == len(Base.metadata.tables) and rep["tokens_reencrypted"] == 2
    got = {i.id: i.access_token_enc for i in sessionmaker(dst)().query(models.Item)}
    assert Fernet(new).decrypt(got[1]) == b"access-production-AAA" and Fernet(new).decrypt(got[2]) == b"access-production-BBB"
    with pytest.raises(InvalidToken):
        Fernet(old).decrypt(got[1])                         # the old (local) key no longer opens the production copy
    assert b"access-production" not in str(rep).encode() and old.decode() not in str(rep) and new.decode() not in str(rep)


def test_reencrypt_refuses_identical_keys_and_wrong_source_key():
    from cryptography.fernet import Fernet
    from alaka.core.copydb import fernet_reencryptor
    k = Fernet.generate_key().decode()
    with pytest.raises(CopyError, match="different"):
        fernet_reencryptor(k, k)                           # reusing the local key in production defeats the point of rotating
    old, new, wrong = (Fernet.generate_key().decode() for _ in range(3))
    src, dst = sqlite_engine(), sqlite_engine()
    _items_with_tokens(src, old.encode())
    transform, check = fernet_reencryptor(wrong, new)     # not the key the tokens were sealed with
    with pytest.raises(CopyError, match="could not be decrypted") as e:
        copy_database(src, dst, check_schema=False, token_transform=transform, token_check=check)
    assert "access-production" not in str(e.value)
    assert sessionmaker(dst)().query(models.Item).count() == 0      # nothing half-copied


def test_verification_detects_a_token_that_does_not_match():
    from cryptography.fernet import Fernet
    from alaka.core.copydb import fernet_reencryptor
    old, new = Fernet.generate_key(), Fernet.generate_key()
    src, dst = sqlite_engine(), sqlite_engine()
    _items_with_tokens(src, old)
    transform, check = fernet_reencryptor(old.decode(), new.decode())
    copy_database(src, dst, check_schema=False, token_transform=transform, token_check=check)
    with dst.begin() as c:   # corrupt the copy: seal a different token under the new key
        c.execute(text("update items set access_token_enc = :b where id = 1"), {"b": Fernet(new).encrypt(b"access-production-WRONG")})
    with pytest.raises(CopyError, match="items"):
        verify(src, dst, token_check=check)
