"""Plaid's own personal_finance_category mapped onto Alaka's flow types / categories.

This is the BASELINE the accuracy page compares Jev against: what you'd get by trusting Plaid's category
and translating it with a sensible fixed table. Detailed categories override primary ones.
"""
FLOW = {  # Plaid primary -> Alaka flow type (everything else is spending)
    "INCOME": "income",
    "TRANSFER_IN": "internal_transfer",
    "TRANSFER_OUT": "internal_transfer",
}
FLOW_DETAILED = {"LOAN_PAYMENTS_CREDIT_CARD_PAYMENT": "credit_card_payment"}

CATEGORY = {  # Plaid primary -> Alaka category
    "BANK_FEES": "financial", "ENTERTAINMENT": "entertainment", "FOOD_AND_DRINK": "food_and_drink",
    "GENERAL_MERCHANDISE": "shopping", "HOME_IMPROVEMENT": "housing", "MEDICAL": "health_and_wellness",
    "PERSONAL_CARE": "health_and_wellness", "GENERAL_SERVICES": "other", "GOVERNMENT_AND_NON_PROFIT": "other",
    "TRANSPORTATION": "transportation", "TRAVEL": "travel", "RENT_AND_UTILITIES": "housing",
    "LOAN_PAYMENTS": "financial", "OTHER": "other",
}
CATEGORY_DETAILED = {
    "GENERAL_SERVICES_EDUCATION": "education", "GENERAL_SERVICES_INSURANCE": "financial",
    "GENERAL_SERVICES_ACCOUNTING_AND_FINANCIAL_PLANNING": "financial", "GENERAL_SERVICES_AUTOMOTIVE": "transportation",
    "GENERAL_SERVICES_CHILDCARE": "other", "GOVERNMENT_AND_NON_PROFIT_DONATIONS": "gifts_and_giving",
    "GOVERNMENT_AND_NON_PROFIT_TAX_PAYMENT": "financial", "GENERAL_MERCHANDISE_GIFTS_AND_NOVELTIES": "gifts_and_giving",
    "LOAN_PAYMENTS_CAR_PAYMENT": "transportation", "ENTERTAINMENT_TV_AND_MOVIES": "subscriptions_and_software",
    "GENERAL_MERCHANDISE_BOOKSTORES_AND_NEWSSTANDS": "entertainment",
    "GENERAL_MERCHANDISE_ELECTRONICS": "shopping", "PERSONAL_CARE_GYMS_AND_FITNESS_CENTERS": "health_and_wellness",
    "TRANSPORTATION_FLIGHTS": "travel", "RENT_AND_UTILITIES_RENT": "housing",
}


def baseline(primary: str | None, detailed: str | None, amount_cents: int) -> tuple[str | None, str | None]:
    """-> (flow_type, category) Plaid's category implies. Plaid has no refund/reimbursement notion, so an
    inflow in a merchant category is read as spending (which is exactly why it is only a baseline)."""
    if not primary:
        return None, None
    flow = FLOW_DETAILED.get(detailed or "") or FLOW.get(primary) or "spending"
    if flow != "spending":
        return flow, None
    return "spending", CATEGORY_DETAILED.get(detailed or "") or CATEGORY.get(primary, "other")
