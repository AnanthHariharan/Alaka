"""Secrets: environment variables first (production: Vercel env vars), then the macOS Keychain via `keyring`
(local, service name "alaka").

Never log or print values. `describe()` reports only presence.
Production (ALAKA_ENV=production) is read-only and never invents the Fernet key: a fresh key would make every stored
Plaid token undecryptable, so a missing key must fail loudly.
"""
import os

import keyring
from cryptography.fernet import Fernet
from keyring.errors import KeyringError

SERVICE = "alaka"
PLAID_CLIENT_ID = "PLAID_CLIENT_ID"
PLAID_SECRET_SANDBOX = "PLAID_SECRET_SANDBOX"
PLAID_SECRET_PRODUCTION = "PLAID_SECRET_PRODUCTION"
TYPESAFE_API_KEY = "TYPESAFE_API_KEY"
ANTHROPIC_API_KEY = "ANTHROPIC_API_KEY"  # the assistant (alaka/agent); without it the chat says it is not set up
CRON_SECRET = "CRON_SECRET"  # bearer token the platform scheduler presents to /api/cron/*
HEALTHCHECK_PING_URL = "HEALTHCHECK_PING_URL"  # dead-man switch: pinged after a successful daily refresh
FERNET_MASTER_KEY = "FERNET_MASTER_KEY"
ALL_KEYS = [PLAID_CLIENT_ID, PLAID_SECRET_SANDBOX, PLAID_SECRET_PRODUCTION, TYPESAFE_API_KEY, ANTHROPIC_API_KEY, FERNET_MASTER_KEY, CRON_SECRET, HEALTHCHECK_PING_URL]


def is_production() -> bool:
    return os.environ.get("ALAKA_ENV", "local").lower() == "production"


def get(name: str) -> str | None:
    v = os.environ.get(name)
    if v:  # an empty value counts as unset
        return v
    try:
        return keyring.get_password(SERVICE, name)
    except KeyringError:  # no keychain on this host (e.g. a serverless function): environment only
        return None


def require(name: str) -> str:
    v = get(name)
    if not v:
        hint = f"set the {name} environment variable" if is_production() else f"run: alaka secrets set {name}"
        raise RuntimeError(f"Secret {name} is not set ({hint})")
    return v


def set_(name: str, value: str) -> None:
    if is_production():
        raise RuntimeError("secrets are read-only in production: set environment variables in the hosting dashboard")
    keyring.set_password(SERVICE, name, value)


def describe() -> dict[str, bool]:
    return {k: bool(get(k)) for k in ALL_KEYS}


def ensure_fernet_key() -> None:
    if get(FERNET_MASTER_KEY):
        return
    if is_production():
        raise RuntimeError("FERNET_MASTER_KEY is not set. Production never generates one: a new key would orphan every stored token")
    set_(FERNET_MASTER_KEY, Fernet.generate_key().decode())


def _fernet() -> Fernet:
    return Fernet(require(FERNET_MASTER_KEY).encode())


def encrypt(plaintext: str) -> bytes:
    return _fernet().encrypt(plaintext.encode())


def decrypt(token: bytes) -> str:
    return _fernet().decrypt(token).decode()
