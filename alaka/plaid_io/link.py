"""Plaid Link: token creation, exchange, duplicate-link guard, update mode.

Duplicate guard (Trial plan = 10 linked logins): an institution that already has an Item is
never linked again. The Link page also exits Link the moment a connected institution is
selected (before credentials are entered); `exchange` re-checks server-side.
"""
from datetime import datetime

from plaid import ApiException
from plaid.model.accounts_get_request import AccountsGetRequest
from plaid.model.country_code import CountryCode
from plaid.model.item_get_request import ItemGetRequest
from plaid.model.item_public_token_exchange_request import ItemPublicTokenExchangeRequest
from plaid.model.link_token_create_request import LinkTokenCreateRequest
from plaid.model.link_token_transactions import LinkTokenTransactions
from plaid.model.link_token_create_request_update import LinkTokenCreateRequestUpdate
from plaid.model.link_token_create_request_user import LinkTokenCreateRequestUser
from plaid.model.products import Products
from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.core import secrets
from alaka.core.models import Account, Item
from alaka.plaid_io.client import PlaidCallError, to_plaid_error

USER_ID = "alaka-owner"  # single-user app
HISTORY_DAYS = 300  # reaches back to ~Jan 2026; fixed at first link

# kind -> (products, required_if_supported, optional)
LINK_KINDS: dict[str, tuple[list[str], list[str], list[str]]] = {
    "bank": (["transactions"], ["liabilities"], []),  # Chase, Amex, Wealthfront
    "investments": (["investments"], [], []),  # Schwab (both accounts in one session), Human Interest
    "hsa": (["investments"], [], ["transactions"]),  # HSA: investments, plus debit-card transactions if offered
}


class DuplicateInstitution(Exception):
    pass


def _p(names): return [Products(n) for n in names]


def create_link_token(client, kind: str, redirect_uri: str | None = None) -> str:
    if kind not in LINK_KINDS:
        raise ValueError(f"kind must be one of {list(LINK_KINDS)}")
    products, required_if, optional = LINK_KINDS[kind]
    kwargs = dict(
        client_name="Alaka",
        language="en",
        country_codes=[CountryCode("US")],
        user=LinkTokenCreateRequestUser(client_user_id=USER_ID),
        products=_p(products),
    )
    if redirect_uri:  # production: required for OAuth banks; must be HTTPS and registered in the Plaid Dashboard
        kwargs["redirect_uri"] = redirect_uri
    if required_if: kwargs["required_if_supported_products"] = _p(required_if)
    if optional: kwargs["optional_products"] = _p(optional)
    if "transactions" in products + required_if + optional:
        kwargs["transactions"] = LinkTokenTransactions(days_requested=HISTORY_DAYS)
    try:
        return client.link_token_create(LinkTokenCreateRequest(**kwargs))["link_token"]
    except ApiException as e:
        raise to_plaid_error(e) from None


def connected_institution_ids(db: Session) -> set[str]:
    return {i for i in db.scalars(select(Item.institution_id)) if i}


def classify_account(plaid_type: str | None, subtype: str | None, institution_name: str) -> str:
    """Assign Alaka's account class. Institution overrides first, then Plaid type/subtype."""
    t, st, inst = (plaid_type or "").lower(), (subtype or "").lower(), institution_name.lower()
    if st == "hsa" or "hsa" in inst:
        return "hsa"
    if inst.startswith("human interest") or st in {"401k", "403b", "457b", "ira", "roth", "roth 401k", "sep ira", "simple ira", "pension", "keogh", "profit sharing plan", "thrift savings plan", "retirement"}:
        return "retirement"
    if t in {"credit", "loan"}:
        return "credit"
    if t == "investment" or t == "brokerage":
        return "investment"
    return "cash"  # depository (checking, savings, cash management, ...)


def exchange_public_token(client, db: Session, public_token: str, institution_id: str | None, institution_name: str) -> Item:
    if institution_id and institution_id in connected_institution_ids(db):
        raise DuplicateInstitution(f"{institution_name} is already connected; use Reconnect instead.")
    try:
        ex = client.item_public_token_exchange(ItemPublicTokenExchangeRequest(public_token=public_token))
        access_token, plaid_item_id = ex["access_token"], ex["item_id"]
        accts = client.accounts_get(AccountsGetRequest(access_token=access_token))["accounts"]
    except ApiException as e:
        raise to_plaid_error(e) from None
    item = Item(
        plaid_item_id=plaid_item_id,
        institution_id=institution_id,
        institution_name=institution_name,
        access_token_enc=secrets.encrypt(access_token),
        status="healthy",
    )
    db.add(item)
    db.flush()
    for a in accts:
        db.add(Account(
            plaid_account_id=a["account_id"],
            item_id=item.id,
            name=a["name"],
            mask=a.get("mask"),
            type=str(a["type"]),
            subtype=str(a["subtype"]) if a.get("subtype") else None,
            account_class=classify_account(str(a["type"]), str(a["subtype"]) if a.get("subtype") else None, institution_name),
        ))
    db.commit()
    return item


def create_update_token(client, item: Item, redirect_uri: str | None = None) -> str:
    """Update mode: repairs a broken Item in place. No public-token exchange follows."""
    extra = {"redirect_uri": redirect_uri} if redirect_uri else {}
    req = LinkTokenCreateRequest(
        client_name="Alaka",
        language="en",
        country_codes=[CountryCode("US")],
        user=LinkTokenCreateRequestUser(client_user_id=USER_ID),
        access_token=secrets.decrypt(item.access_token_enc),
        update=LinkTokenCreateRequestUpdate(account_selection_enabled=True),
        **extra,
    )
    try:
        return client.link_token_create(req)["link_token"]
    except ApiException as e:
        raise to_plaid_error(e) from None


def refresh_item_status(client, db: Session, item: Item) -> str:
    """Ask Plaid whether the Item is healthy; updates item.status."""
    try:
        r = client.item_get(ItemGetRequest(access_token=secrets.decrypt(item.access_token_enc)))
        err = r["item"].get("error")
        item.status = "healthy" if not err else ("needs_relogin" if err["error_code"] == "ITEM_LOGIN_REQUIRED" else "error")
    except ApiException as e:
        pe = to_plaid_error(e)
        item.status = "needs_relogin" if pe.code == "ITEM_LOGIN_REQUIRED" else "error"
    db.commit()
    return item.status
