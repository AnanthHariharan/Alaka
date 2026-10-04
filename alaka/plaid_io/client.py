import json

import plaid
from plaid.api import plaid_api

from alaka.core import secrets
from alaka.core.config import load_config


def plaid_client(env: str | None = None) -> plaid_api.PlaidApi:
    env = env or load_config().plaid_env
    secret = secrets.require(secrets.PLAID_SECRET_SANDBOX if env == "sandbox" else secrets.PLAID_SECRET_PRODUCTION)
    cfg = plaid.Configuration(
        host=plaid.Environment.Sandbox if env == "sandbox" else plaid.Environment.Production,
        api_key={"clientId": secrets.require(secrets.PLAID_CLIENT_ID), "secret": secret},
    )
    return plaid_api.PlaidApi(plaid.ApiClient(cfg))


class PlaidCallError(Exception):
    """Plaid failure reduced to non-sensitive fields."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


def to_plaid_error(e: plaid.ApiException) -> PlaidCallError:
    try:
        body = json.loads(e.body)
        return PlaidCallError(body.get("error_code", "UNKNOWN"), body.get("error_message", "")[:200])
    except Exception:
        return PlaidCallError("UNKNOWN", f"HTTP {getattr(e, 'status', '?')}")
