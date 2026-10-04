from unittest.mock import MagicMock

import keyring
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from alaka.api import deps
from alaka.api.main import app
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
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    plaid = MagicMock()
    plaid.link_token_create.return_value = {"link_token": "link-sandbox-x"}
    plaid.item_public_token_exchange.return_value = {"access_token": "access-secret-123", "item_id": "item1"}
    plaid.accounts_get.return_value = {"accounts": [
        {"account_id": "a1", "name": "Plaid Checking", "mask": "0000", "type": "depository", "subtype": "checking"},
        {"account_id": "a2", "name": "Freedom", "mask": "1111", "type": "credit", "subtype": "credit card"},
    ]}
    app.dependency_overrides[deps.get_plaid] = lambda: plaid
    def _db():
        s = sessionmaker(eng, expire_on_commit=False)()
        try: yield s
        finally: s.close()
    app.dependency_overrides[deps.get_db] = _db
    yield TestClient(app), plaid, eng
    app.dependency_overrides.clear()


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
