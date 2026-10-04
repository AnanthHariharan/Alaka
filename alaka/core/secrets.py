"""Secrets live in the macOS Keychain via `keyring`, service name "alaka".

Never log or print values. `describe()` reports only presence.
"""
import keyring
from cryptography.fernet import Fernet

SERVICE = "alaka"
PLAID_CLIENT_ID = "PLAID_CLIENT_ID"
PLAID_SECRET_SANDBOX = "PLAID_SECRET_SANDBOX"
PLAID_SECRET_PRODUCTION = "PLAID_SECRET_PRODUCTION"
TYPESAFE_API_KEY = "TYPESAFE_API_KEY"
FERNET_MASTER_KEY = "FERNET_MASTER_KEY"
ALL_KEYS = [PLAID_CLIENT_ID, PLAID_SECRET_SANDBOX, PLAID_SECRET_PRODUCTION, TYPESAFE_API_KEY, FERNET_MASTER_KEY]


def get(name: str) -> str | None:
    return keyring.get_password(SERVICE, name)


def require(name: str) -> str:
    v = get(name)
    if not v:
        raise RuntimeError(f"Secret {name} is not set. Run: alaka secrets set {name}")
    return v


def set_(name: str, value: str) -> None:
    keyring.set_password(SERVICE, name, value)


def describe() -> dict[str, bool]:
    return {k: bool(get(k)) for k in ALL_KEYS}


def ensure_fernet_key() -> None:
    if not get(FERNET_MASTER_KEY):
        set_(FERNET_MASTER_KEY, Fernet.generate_key().decode())


def _fernet() -> Fernet:
    return Fernet(require(FERNET_MASTER_KEY).encode())


def encrypt(plaintext: str) -> bytes:
    return _fernet().encrypt(plaintext.encode())


def decrypt(token: bytes) -> str:
    return _fernet().decrypt(token).decode()
