"""Money utilities.

Storage: all money is integer cents. Never floats.

Sign convention (Alaka-wide): amounts are signed from Ananth's point of view.
    negative  = money leaves him (spending, outflow)
    positive  = money comes in   (income, refund, inflow)

Plaid reports the opposite: a positive amount is money leaving the account.
That holds for depository accounts (a debit is positive) and for credit cards
(a charge is positive, a payment/refund credit is negative). So in both cases
    alaka_cents = -plaid_amount_in_cents
Credit card balances are the exception for *balances* (not transactions):
Plaid reports an owed balance as a positive number; see `balance_to_cents`.
"""
from decimal import ROUND_HALF_EVEN, Decimal


def dollars_to_cents(value: "Decimal | float | int | str") -> int:
    """Convert a dollar amount to integer cents (via Decimal, no float drift)."""
    d = Decimal(str(value))
    return int((d * 100).quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


def plaid_amount_to_cents(plaid_amount: "Decimal | float | int | str") -> int:
    """Plaid transaction amount (positive = money out) -> Alaka signed cents."""
    return -dollars_to_cents(plaid_amount)


def balance_to_cents(plaid_balance: "Decimal | float | int | str | None", account_class: str) -> int | None:
    """Plaid balance -> signed cents where credit card debt is negative."""
    if plaid_balance is None:
        return None
    cents = dollars_to_cents(plaid_balance)
    return -cents if account_class == "credit" else cents


def format_cents(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    c = abs(cents)
    return f"{sign}${c // 100:,}.{c % 100:02d}"
