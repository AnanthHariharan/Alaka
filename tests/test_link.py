from unittest.mock import MagicMock

import keyring
import pytest
from tests.conftest import fresh_engine
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from alaka.api import deps
from alaka.api.main import create_app
from alaka.core import models, secrets  # noqa: F401
from alaka.core.db import Base, make_engine
from alaka.core.models import Account, Item
from alaka.plaid_io import link
from tests.test_secrets_db import MemKeyring


@pytest.fixture
def env():
    MemKeyring.store = {}
    keyring.set_keyring(MemKeyring())
    secrets.ensure_fernet_key()
    from sqlalchemy import create_engine
    eng = fresh_engine()
    Base.metadata.create_all(eng)
    plaid = MagicMock()
    plaid.link_token_create.return_value = {"link_token": "link-sandbox-x"}
    plaid.item_public_token_exchange.return_value = {"access_token": "access-secret-123", "item_id": "item1"}
    plaid.accounts_get.return_value = {"accounts": [
        {"account_id": "a1", "name": "Plaid Checking", "mask": "0000", "type": "depository", "subtype": "checking"},
        {"account_id": "a2", "name": "Freedom", "mask": "1111", "type": "credit", "subtype": "credit card"},
    ]}
    app = create_app()   # fresh app per test: the in-memory rate limiter must not carry over between tests
    app.dependency_overrides[deps.get_plaid] = lambda: plaid
    def _db():
        s = sessionmaker(eng, expire_on_commit=False)()
        try: yield s
        finally: s.close()
    app.dependency_overrides[deps.get_db] = _db
    app.dependency_overrides[deps.get_current_user_id] = lambda: 1
    yield TestClient(app), plaid, eng


def test_classify_accounts():
    c = link.classify_account
    assert c("depository", "checking", "Chase") == "cash"
    assert c("credit", "credit card", "Chase") == "credit"
    assert c("loan", "mortgage", "Bank") == "credit"
    assert c("investment", "brokerage", "Charles Schwab") == "investment"
    assert c("investment", "ira", "Charles Schwab") == "retirement"
    assert c("investment", "401k", "Human Interest") == "retirement"
    assert c("investment", "other", "Human Interest") == "retirement"
    assert c("investment", "hsa", "Rippling") == "hsa"
    assert c("depository", "hsa", "Rippling") == "hsa"


def test_link_token_requests_300_days_and_no_redirect(env):
    client, plaid, _ = env
    assert client.post("/api/link/token", json={"kind": "bank"}).json() == {"link_token": "link-sandbox-x"}
    req = plaid.link_token_create.call_args[0][0]
    assert req["transactions"]["days_requested"] == 300
    assert "redirect_uri" not in req.to_dict() or req.to_dict().get("redirect_uri") is None
    assert client.post("/api/link/token", json={"kind": "nope"}).status_code == 400


def test_investments_token_has_no_transactions_config(env):
    client, plaid, _ = env
    client.post("/api/link/token", json={"kind": "investments"})
    assert "transactions" not in plaid.link_token_create.call_args[0][0].to_dict()


def test_exchange_encrypts_token_and_classifies(env):
    client, _, eng = env
    r = client.post("/api/link/exchange", json={"public_token": "public-x", "institution_id": "ins_56", "institution_name": "Chase"})
    assert r.status_code == 200 and "access-secret" not in r.text
    s = sessionmaker(eng)()
    item = s.query(Item).one()
    assert b"access-secret" not in item.access_token_enc
    assert secrets.decrypt(item.access_token_enc) == "access-secret-123"
    assert {a.account_class for a in s.query(Account)} == {"cash", "credit"}


def test_duplicate_institution_blocked_without_calling_plaid(env):
    client, plaid, _ = env
    body = {"public_token": "p", "institution_id": "ins_11", "institution_name": "Charles Schwab"}
    assert client.post("/api/link/exchange", json=body).status_code == 200
    plaid.item_public_token_exchange.reset_mock()
    assert client.post("/api/link/exchange", json=body).status_code == 409
    plaid.item_public_token_exchange.assert_not_called()
    assert client.get("/api/link/connected").json() == ["ins_11"]


def test_update_mode_token_uses_access_token_and_no_exchange(env):
    client, plaid, _ = env
    client.post("/api/link/exchange", json={"public_token": "p", "institution_id": "ins_56", "institution_name": "Chase"})
    plaid.item_public_token_exchange.reset_mock()
    assert client.post("/api/items/1/reconnect-token").status_code == 200
    req = plaid.link_token_create.call_args[0][0]
    assert req["access_token"] == "access-secret-123"
    plaid.item_public_token_exchange.assert_not_called()


def test_refresh_status_marks_needs_relogin(env):
    client, plaid, _ = env
    client.post("/api/link/exchange", json={"public_token": "p", "institution_id": "ins_56", "institution_name": "Chase"})
    plaid.item_get.return_value = {"item": {"error": {"error_code": "ITEM_LOGIN_REQUIRED"}}}
    assert client.post("/api/items/1/refresh-status").json()["status"] == "needs_relogin"
    plaid.item_get.return_value = {"item": {"error": None}}
    assert client.post("/api/items/1/refresh-status").json()["status"] == "healthy"


def test_redirect_uri_sent_only_when_configured(env, monkeypatch):
    client, plaid, _ = env
    client.post("/api/link/token", json={"kind": "bank"})
    assert "redirect_uri" not in plaid.link_token_create.call_args[0][0].to_dict()           # local: unset (popup flow)
    from alaka.core.config import load_config
    monkeypatch.setenv("ALAKA_PLAID_REDIRECT_URI", "https://alaka.hariharan.uk/oauth-return")
    load_config.cache_clear()
    try:
        client.post("/api/link/token", json={"kind": "bank"})
        assert plaid.link_token_create.call_args[0][0]["redirect_uri"] == "https://alaka.hariharan.uk/oauth-return"
        client.post("/api/link/exchange", json={"public_token": "p", "institution_id": "ins_56", "institution_name": "Chase"})
        client.post("/api/items/1/reconnect-token")                                            # update mode needs it too
        assert plaid.link_token_create.call_args[0][0]["redirect_uri"] == "https://alaka.hariharan.uk/oauth-return"
    finally:
        load_config.cache_clear()


def test_oauth_return_serves_the_link_page(env):
    client, *_ = env
    r = client.get("/oauth-return")
    assert r.status_code == 200 and "link-logic.js" in r.text and client.get("/static/link-logic.js").status_code == 200
