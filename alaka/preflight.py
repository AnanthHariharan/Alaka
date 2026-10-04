"""Phase 0 pre-flight checks. Prints only non-secret facts."""
import time

import plaid
from plaid.api import plaid_api
from plaid.model.country_code import CountryCode
from plaid.model.institutions_search_request import InstitutionsSearchRequest
from plaid.model.institutions_search_request_options import InstitutionsSearchRequestOptions
from plaid.model.products import Products
from plaid.model.sandbox_public_token_create_request import SandboxPublicTokenCreateRequest
from plaid.model.item_public_token_exchange_request import ItemPublicTokenExchangeRequest
from plaid.model.item_remove_request import ItemRemoveRequest

from alaka.core import secrets

INSTITUTION_QUERIES = ["Chase", "American Express", "Charles Schwab", "Wealthfront", "Human Interest", "Elevate", "Rippling"]
PRODUCTS = ["transactions", "investments", "liabilities"]


def plaid_client(env: str) -> plaid_api.PlaidApi:
    secret = secrets.require(secrets.PLAID_SECRET_SANDBOX if env == "sandbox" else secrets.PLAID_SECRET_PRODUCTION)
    cfg = plaid.Configuration(
        host=plaid.Environment.Sandbox if env == "sandbox" else plaid.Environment.Production,
        api_key={"clientId": secrets.require(secrets.PLAID_CLIENT_ID), "secret": secret},
    )
    return plaid_api.PlaidApi(plaid.ApiClient(cfg))


def check_sandbox() -> str:
    """Create a sandbox item, exchange it, then remove it (sandbox items are free/disposable)."""
    c = plaid_client("sandbox")
    pt = c.sandbox_public_token_create(
        SandboxPublicTokenCreateRequest(institution_id="ins_109508", initial_products=[Products("transactions")])
    )
    at = c.item_public_token_exchange(ItemPublicTokenExchangeRequest(public_token=pt["public_token"]))["access_token"]
    c.item_remove(ItemRemoveRequest(access_token=at))
    return "sandbox credentials OK (created + removed a sandbox item)"


def search_institutions(env: str) -> dict[str, list[dict]]:
    c = plaid_client(env)
    out = {}
    for q in INSTITUTION_QUERIES:
        r = c.institutions_search(
            InstitutionsSearchRequest(
                query=q,
                country_codes=[CountryCode("US")],
                options=InstitutionsSearchRequestOptions(include_optional_metadata=True),
            )
        )
        out[q] = [
            {
                "name": i["name"],
                "id": i["institution_id"],
                "products": sorted(str(p) for p in i["products"]),
                "oauth": i.get("oauth"),
            }
            for i in r["institutions"][:4]
        ]
    return out


def check_jev() -> dict:
    from typesafe_sdk import Choice, TypeSafeClient

    t = time.perf_counter()
    r = TypeSafeClient(api_key=secrets.require(secrets.TYPESAFE_API_KEY)).system_one(
        "Merchant: STARBUCKS #1234; amount $6.45 outflow; account: credit card; Plaid hint: FOOD_AND_DRINK_COFFEE",
        {"category": Choice(instructions="Which spending category is this?", criteria={"food_and_drink": "Meals, coffee, groceries", "shopping": "General merchandise", "other": "Anything else"})},
        model="jev-latest",
    )
    ans = r.choices["category"] if hasattr(r, "choices") else r.answers["category"]
    return {
        "latency_s": round(time.perf_counter() - t, 2),
        "model_reported": r.model,
        "choice": ans.choice,
        "confidence": ans.confidence,
        "probabilities": ans.probabilities,
        "usage": r.usage.model_dump() if hasattr(r.usage, "model_dump") else str(r.usage),
    }
