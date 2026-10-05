import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import NoKeyringError

from alaka.core import secrets
from tests.test_secrets_db import MemKeyring


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    MemKeyring.store = {}
    keyring.set_keyring(MemKeyring())
    for k in secrets.ALL_KEYS + ["ALAKA_ENV"]:
        monkeypatch.delenv(k, raising=False)


def test_environment_wins_over_keychain(monkeypatch):
    secrets.set_(secrets.TYPESAFE_API_KEY, "from-keychain")
    assert secrets.get(secrets.TYPESAFE_API_KEY) == "from-keychain"
    monkeypatch.setenv("TYPESAFE_API_KEY", "from-env")
    assert secrets.get(secrets.TYPESAFE_API_KEY) == "from-env"


def test_empty_environment_value_counts_as_unset(monkeypatch):
    secrets.set_(secrets.TYPESAFE_API_KEY, "from-keychain")
    monkeypatch.setenv("TYPESAFE_API_KEY", "")
    assert secrets.get(secrets.TYPESAFE_API_KEY) == "from-keychain"


def test_no_keychain_backend_is_not_a_crash(monkeypatch):
    class Broken(KeyringBackend):
        priority = 1
        def get_password(self, s, u): raise NoKeyringError("none")
        def set_password(self, s, u, p): raise NoKeyringError("none")
        def delete_password(self, s, u): raise NoKeyringError("none")
    keyring.set_keyring(Broken())
    assert secrets.get(secrets.PLAID_CLIENT_ID) is None
    monkeypatch.setenv("PLAID_CLIENT_ID", "cid")
    assert secrets.get(secrets.PLAID_CLIENT_ID) == "cid"          # env still works with no keychain at all
    with pytest.raises(RuntimeError, match="not set"):
        secrets.require(secrets.TYPESAFE_API_KEY)                  # clear error, not a keyring traceback


def test_production_never_invents_an_encryption_key(monkeypatch):
    """A fresh key would make every stored Plaid token undecryptable. Production must fail loudly instead."""
    monkeypatch.setenv("ALAKA_ENV", "production")
    with pytest.raises(RuntimeError, match="FERNET_MASTER_KEY"):
        secrets.ensure_fernet_key()
    assert secrets.get(secrets.FERNET_MASTER_KEY) is None            # nothing was generated or stored


def test_production_uses_the_key_from_the_environment(monkeypatch):
    from cryptography.fernet import Fernet
    monkeypatch.setenv("ALAKA_ENV", "production")
    monkeypatch.setenv("FERNET_MASTER_KEY", Fernet.generate_key().decode())
    secrets.ensure_fernet_key()                                      # present: fine, nothing to generate
    assert secrets.decrypt(secrets.encrypt("access-xyz")) == "access-xyz"


def test_production_refuses_to_write_secrets(monkeypatch):
    monkeypatch.setenv("ALAKA_ENV", "production")
    with pytest.raises(RuntimeError, match="production"):
        secrets.set_(secrets.TYPESAFE_API_KEY, "x")


def test_local_still_generates_a_key():
    secrets.ensure_fernet_key()
    assert secrets.get(secrets.FERNET_MASTER_KEY)


def test_describe_reports_presence_from_either_source(monkeypatch):
    monkeypatch.setenv("PLAID_CLIENT_ID", "cid")
    secrets.set_(secrets.TYPESAFE_API_KEY, "k")
    d = secrets.describe()
    assert d[secrets.PLAID_CLIENT_ID] and d[secrets.TYPESAFE_API_KEY] and not d[secrets.PLAID_SECRET_SANDBOX]
    assert "cid" not in str(d) and "k" not in str(d).replace("TYPESAFE_API_KEY", "")   # presence only, never values
