import keyring
import pytest
from keyring.backend import KeyringBackend

from alaka.core import secrets
from alaka.core.db import Base, make_engine
from alaka.core import models  # noqa: F401


class MemKeyring(KeyringBackend):
    priority = 1
    store: dict = {}

    def get_password(self, s, u): return self.store.get((s, u))
    def set_password(self, s, u, p): self.store[(s, u)] = p
    def delete_password(self, s, u): self.store.pop((s, u), None)


@pytest.fixture(autouse=True)
def mem_keyring():
    MemKeyring.store = {}
    keyring.set_keyring(MemKeyring())


def test_encrypt_roundtrip_and_ciphertext_differs():
    secrets.ensure_fernet_key()
    tok = secrets.encrypt("access-sandbox-abc")
    assert b"access-sandbox" not in tok
    assert secrets.decrypt(tok) == "access-sandbox-abc"


def test_describe_reports_presence_only():
    secrets.set_(secrets.TYPESAFE_API_KEY, "shh")
    d = secrets.describe()
    assert d[secrets.TYPESAFE_API_KEY] is True and d[secrets.PLAID_SECRET_SANDBOX] is False


def test_schema_creates_in_memory():
    e = make_engine("sqlite://")
    Base.metadata.create_all(e)
    assert "transactions" in Base.metadata.tables
