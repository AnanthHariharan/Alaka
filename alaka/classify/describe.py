"""Builds the privacy-safe description of a transaction that is sent to Jev.

Sent: merchant, cleaned description, amount + direction, date, weekday, account type, Plaid's category hint.
Never sent: account numbers/masks, account or person names, addresses. Digit runs are masked and the
counterparty of person-to-person payments is dropped.
"""
import re
import statistics
from datetime import date

from alaka.core.models import Account, Transaction
from alaka.core.money import format_cents

P2P = re.compile(r"\b(venmo|zelle|paypal|cash\s?app|apple cash)\b", re.I)
DIGITS = re.compile(r"\d{4,}")
SPACES = re.compile(r"\s+")


def clean_description(desc: str) -> str:
    m = P2P.search(desc)
    if m:  # keep the service, drop the counterparty name / memo / ids
        kind = "payment from" if re.search(r"\bfrom\b", desc, re.I) else "payment to" if re.search(r"\bto\b", desc, re.I) else "payment"
        return f"{m.group(1).title()} {kind} a person"
    d = DIGITS.sub("#", desc)
    return SPACES.sub(" ", d).strip()[:120]


def merchant_key(t: Transaction) -> str:
    """Normalized merchant identity for subscription / typical-amount grouping."""
    name = (t.merchant_name or t.description or "").lower()
    return SPACES.sub(" ", re.sub(r"[\d#*]+", " ", name)).strip()


def account_label(a: Account) -> str:
    if a.account_class == "credit":
        return "credit card"
    if a.account_class == "hsa":
        return "HSA"
    return "savings" if (a.subtype or "").lower() in {"savings", "cash management", "money market"} else "checking"


def build_state(t: Transaction, a: Account, typical: tuple[int, int] | None = None) -> dict:
    """typical = (median abs cents for this merchant, times seen); only included for the 'unusual' question."""
    s = {
        "merchant": t.merchant_name or "",
        "description": clean_description(t.description),
        "amount": format_cents(abs(t.amount_cents)),
        "direction": "outflow" if t.amount_cents < 0 else "inflow",
        "date": t.posted_date.isoformat(),
        "day_of_week": t.posted_date.strftime("%A"),
        "account_type": account_label(a),
        "plaid_category": t.plaid_category_detailed or t.plaid_category_primary or "unknown",
    }
    if typical:
        s["merchant_typical_amount"] = format_cents(typical[0])
        s["merchant_times_seen"] = typical[1]
    return s


def typical_stats(history: list[tuple[int, int]], self_id: int) -> tuple[int, int] | None:
    """history = [(txn_id, abs_cents)] for one merchant. Excludes the transaction itself."""
    others = [c for i, c in history if i != self_id]
    return (int(statistics.median(others)), len(others)) if others else None
