from alaka.core.money import balance_to_cents, dollars_to_cents, format_cents, plaid_amount_to_cents


def test_no_float_drift():
    assert dollars_to_cents(0.1 + 0.2) == 30
    assert dollars_to_cents("19.99") == 1999
    assert dollars_to_cents(1.005) == 100  # via str -> Decimal half-even


def test_checking_debit_is_negative():
    # Plaid: $42.50 purchase from checking is +42.50
    assert plaid_amount_to_cents(42.50) == -4250


def test_checking_deposit_is_positive():
    assert plaid_amount_to_cents(-2000.00) == 200000


def test_credit_card_charge_is_negative():
    assert plaid_amount_to_cents(89.10) == -8910


def test_credit_card_payment_and_refund_are_positive():
    assert plaid_amount_to_cents(-500.00) == 50000
    assert plaid_amount_to_cents(-12.34) == 1234


def test_credit_balance_is_debt():
    assert balance_to_cents(1234.56, "credit") == -123456
    assert balance_to_cents(1234.56, "cash") == 123456
    assert balance_to_cents(None, "cash") is None


def test_format():
    assert format_cents(-123456) == "-$1,234.56"
