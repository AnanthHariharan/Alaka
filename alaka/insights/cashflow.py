"""Cash flow per month: income vs spending. Transfers, card payments and investment activity are excluded.

  net cash flow = income + reimbursements - (gross spending - refunds)
Spending is counted when the purchase happens (card charges count when charged, not when the card is paid).
"""
from datetime import date

from sqlalchemy.orm import Session

from alaka.insights.spending import monthly


def cashflow(db: Session, start: date, end: date, account_ids=None) -> list[dict]:
    out = []
    for m in monthly(db, start, end, account_ids):
        spending = m["net"]
        out.append({"month": m["month"], "income": m["income"], "reimbursements": m["reimbursements"],
                    "spending": spending, "net": m["income"] + m["reimbursements"] - spending,
                    "unresolved_count": m["unresolved"]["count"]})
    return out
