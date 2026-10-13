"""What the assistant can look at. Read-only, by construction: nothing here adds, changes or deletes a row.

Every method runs on the session it was given, and that session is bound to one person (core/scope.py), so a tool
cannot see anyone else's data even if the model asks it to. Results are summaries sized for a model to read (top
rows, totals, dollars as text), not the raw tables the pages draw from.

The methods' docstrings are the tool descriptions the model sees, and their parameters become the tool schemas.
"""
import functools
import json
from datetime import date

from anthropic import beta_tool
from anthropic.lib.tools import ToolError
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from alaka.core.config import Config
from alaka.core.models import Account, Transaction
from alaka.core.money import format_cents
from alaka.insights import budgets, cashflow, networth, overview, subscriptions, unusual
from alaka.insights.spending import UNATTRIBUTED, _latest_classifications, month_bounds, monthly
from alaka.review import service

MAX_ROWS = 50


def usd(cents: int | None) -> str | None:
    return None if cents is None else format_cents(cents)


def _month(s: str, what: str = "month") -> tuple[int, int]:
    try:
        y, m = map(int, s.split("-"))
        date(y, m, 1)
    except (ValueError, AttributeError):
        raise ToolError(f"{what} must look like 2026-09, not {s!r}")
    return y, m


def _day(s: str, what: str) -> date:
    try:
        return date.fromisoformat(s)
    except (ValueError, TypeError):
        raise ToolError(f"{what} must look like 2026-09-30, not {s!r}")


class Tools:
    """The assistant's tools for one person and one request."""

    def __init__(self, db: Session, cfg: Config, today: date | None = None):
        self.db, self.cfg, self.today = db, cfg, today or date.today()

    def _span(self, start_month: str | None, end_month: str | None) -> tuple[date, date]:
        hi = month_bounds(*_month(end_month, "end_month"))[1] if end_month else self.today
        lo = month_bounds(*_month(start_month, "start_month"))[0] if start_month else date(hi.year, hi.month, 1)
        if lo > hi:
            raise ToolError("start_month is after end_month")
        return max(lo, self.cfg.data_start_date), min(hi, self.today)

    def get_overview(self) -> dict:
        """The person's financial picture right now: net worth, this month's spending and income, budget pace,
        how many transactions wait in the Inbox, when the banks last synced, and any bank connection needing attention.
        A good first call for broad questions."""
        o = overview.overview(self.db, self.cfg, self.today)
        nw, m, b = o["net_worth"], o["month"], o["budget"]
        return {
            "as_of": o["as_of"],
            "net_worth": {"total": usd(nw["total"]), "by_class": {k: usd(v) for k, v in nw["by_class"].items()},
                          "accounts_without_a_balance": nw["missing"], "manual_accounts_not_updated_recently": nw["stale_manual"]},
            "this_month": {"month": m["label"], "spending": usd(m["net"]), "spending_after_reimbursements": usd(m["net_of_reimbursements"]),
                           "income": usd(m["income"]), "net_cash_flow": usd(m["cash_flow"]),
                           "unreviewed_transactions": m["unresolved"]["count"]},
            "budget": {"total_monthly_budget": usd(b["total_budget"]), "spent_in_budgeted_categories": usd(b["spent_in_budgeted"]),
                       "day": f'{b["days_elapsed"]} of {b["days_in_month"]}'},
            "inbox": o["review"],
            "last_sync": o["last_sync"],
            "connections_needing_attention": o["connections_needing_attention"],
        }

    def get_spending(self, start_month: str | None = None, end_month: str | None = None) -> dict:
        """Spending by month and by category. Spending is money paid to merchants or people, after refunds;
        transfers between the person's own accounts, credit card payments and investment activity never count.

        Args:
            start_month: First month, like 2026-07. Defaults to end_month.
            end_month: Last month, like 2026-09. Defaults to the current month.
        """
        lo, hi = self._span(start_month, end_month)
        months = monthly(self.db, lo, hi)
        cats: dict[str, int] = {}
        for m in months:
            for k, v in m["by_category"].items():
                cats[k] = cats.get(k, 0) + v["net"]
        return {
            "start": lo, "end": hi,
            "months": [{"month": m["month"], "spending": usd(m["net"]), "refunds": usd(m["refunds"]), "income": usd(m["income"]),
                        "reimbursements": usd(m["reimbursements"]), "spending_after_reimbursements": usd(m["net_of_reimbursements"]),
                        "unreviewed": m["unresolved"]["count"]} for m in months],
            "by_category_total": {k: usd(v) for k, v in sorted(cats.items(), key=lambda kv: -kv[1]) if v},
            "note": f"'{UNATTRIBUTED}' means spending whose category is not known yet.",
        }

    def search_transactions(self, text: str | None = None, start_date: str | None = None, end_date: str | None = None,
                            category: str | None = None, flow_type: str | None = None, limit: int = 25) -> dict:
        """Find individual transactions, newest first. Combine any of the filters.
        Amounts are signed from the person's point of view: negative is money out, positive is money in.

        Args:
            text: Words to look for in the merchant name or bank description (case does not matter), e.g. "costco".
            start_date: Earliest posted date, like 2026-09-01.
            end_date: Latest posted date, like 2026-09-30.
            category: One of the spending categories, e.g. food_and_drink.
            flow_type: spending, income, refund, reimbursement, internal_transfer, credit_card_payment or investment_activity.
            limit: How many to return (at most 50).
        """
        if category and category not in self.cfg.categories:
            raise ToolError(f"unknown category {category!r}; known: {', '.join(self.cfg.categories)}")
        if flow_type and flow_type not in self.cfg.flow_types:
            raise ToolError(f"unknown flow_type {flow_type!r}; known: {', '.join(self.cfg.flow_types)}")
        q = select(Transaction).where(Transaction.removed.is_(False))
        if text:
            like = f"%{text.strip()}%"
            q = q.where(or_(Transaction.merchant_name.ilike(like), Transaction.description.ilike(like)))
        if start_date:
            q = q.where(Transaction.posted_date >= _day(start_date, "start_date"))
        if end_date:
            q = q.where(Transaction.posted_date <= _day(end_date, "end_date"))
        cl = _latest_classifications(self.db)
        accts = {a.id: a.name for a in self.db.scalars(select(Account))}
        limit = max(1, min(limit, MAX_ROWS))
        out, total, matched = [], 0, 0
        for t in self.db.scalars(q.order_by(Transaction.posted_date.desc(), Transaction.id.desc())):
            c = cl.get(t.id)
            if category and (not c or c.category != category):
                continue
            if flow_type and (not c or c.flow_type != flow_type):
                continue
            matched += 1
            total += t.amount_cents
            if len(out) < limit:
                out.append({"id": t.id, "date": t.posted_date, "merchant": t.merchant_name or t.description,
                            "description": t.description, "amount": usd(t.amount_cents), "account": accts.get(t.account_id),
                            "flow_type": c.flow_type if c else None, "category": c.category if c else None,
                            "status": c.review_status if c else "unclassified", "pending": t.pending})
        return {"matched": matched, "shown": len(out), "sum_of_all_matched": usd(total), "transactions": out}

    def get_cash_flow(self, start_month: str | None = None, end_month: str | None = None) -> dict:
        """Money in versus money out per month: income plus reimbursements, minus spending.

        Args:
            start_month: First month, like 2026-01. Defaults to six months before end_month.
            end_month: Last month, like 2026-09. Defaults to the current month.
        """
        if not start_month:
            y, m = _month(end_month, "end_month") if end_month else (self.today.year, self.today.month)
            y, m = (y, m - 5) if m > 5 else (y - 1, m + 7)
            start_month = f"{y:04d}-{m:02d}"
        lo, hi = self._span(start_month, end_month)
        return {"months": [{"month": r["month"], "income": usd(r["income"]), "reimbursements": usd(r["reimbursements"]),
                            "spending": usd(r["spending"]), "net": usd(r["net"]), "unreviewed": r["unresolved_count"]}
                           for r in cashflow.cashflow(self.db, lo, hi)]}

    def get_net_worth(self) -> dict:
        """Net worth today, by account class and by account, with each account's latest balance and its bank's
        connection status. Credit card debt is negative. Investments, retirement and HSA count here, never in cash flow."""
        nw = networth.networth_today(self.db, self.today)
        return {"total": usd(nw["total"]), "by_class": {k: usd(v) for k, v in nw["by_class"].items()},
                "accounts": [{"name": a["name"], "mask": a["mask"], "class": a["class"], "institution": a["institution"],
                              "balance": usd(a["balance_cents"]), "as_of": a["as_of"], "connection": a["status"],
                              "stale_manual_balance": a["stale"]} for a in nw["accounts"]]}

    def get_net_worth_history(self, start_month: str | None = None) -> dict:
        """Net worth at each month end from start_month to today. A point marked incomplete is missing some
        account's balance (investment balances only exist from the day the account was connected).

        Args:
            start_month: First month, like 2026-01. Defaults to the start of the data.
        """
        lo = month_bounds(*_month(start_month, "start_month"))[0] if start_month else self.cfg.data_start_date
        pts = networth.networth_series(self.db, max(lo, self.cfg.data_start_date), self.today)
        return {"points": [{"date": p["date"], "total": usd(p["total"]), "complete": p["complete"],
                            "by_class": {k: usd(v) for k, v in p["by_class"].items() if v is not None}} for p in pts]}

    def list_subscriptions(self) -> dict:
        """Recurring charges found in the history (same merchant, similar amount, regular interval), active first,
        with what each costs per month and when the next charge is expected."""
        s = subscriptions.detect_all(self.db, self.cfg, self.today)
        return {"active_per_month": usd(s["active_monthly_cents"]), "active_per_year": usd(s["active_yearly_cents"]),
                "subscriptions": [{"merchant": r["merchant"], "cadence": r["cadence"], "last_amount": usd(r["last_amount_cents"]),
                                   "per_month": usd(r["monthly_cents"]), "last_charge": r["last_charge"],
                                   "next_expected": r["next_expected"], "active": r["active"], "category": r["category"],
                                   "account": r["account"]} for r in s["subscriptions"][:MAX_ROWS]]}

    def list_unusual(self, start_month: str | None = None, end_month: str | None = None) -> dict:
        """Purchases that look unusual for that merchant or for this person (score 1 = somewhat, 2 = very),
        with what that merchant usually costs.

        Args:
            start_month: First month, like 2026-08. Defaults to end_month.
            end_month: Last month, like 2026-09. Defaults to the current month.
        """
        lo, hi = self._span(start_month, end_month)
        return {"start": lo, "end": hi, "transactions": [
            {"id": r["id"], "date": r["date"], "merchant": r["merchant"], "amount": usd(r["amount_cents"]), "score": r["score"],
             "category": r["category"], "account": r["account"], "usual_amount": usd(r["typical_cents"]), "times_seen_before": r["times_seen"]}
            for r in unusual.unusual(self.db, lo, hi, 1.0, 25)]}

    def get_budget_status(self, month: str | None = None) -> dict:
        """Each category's monthly budget against what was spent (after refunds and reimbursements). For the current
        month it also projects the month-end total at the pace so far.

        Args:
            month: The month, like 2026-09. Defaults to the current month.
        """
        y, m = _month(month) if month else (self.today.year, self.today.month)
        s = budgets.status(self.db, self.cfg, y, m, self.today)
        return {"month": s["month"], "day": f'{s["days_elapsed"]} of {s["days_in_month"]}',
                "total_budget": usd(s["total_budget"]), "spent_in_budgeted_categories": usd(s["spent_in_budgeted"]),
                "spent_overall": usd(s["spent_total"]), "unreviewed": s["unresolved"]["count"],
                "categories": [{"category": r["category"], "budget": usd(r["budget"]), "spent": usd(r["spent"]),
                                "remaining": usd(r["remaining"]), "percent_used": r["pct"], "projected": usd(r["projected"]),
                                "over": r["over"], "projected_over": r["projected_over"]} for r in s["rows"]]}

    def get_inbox(self, limit: int = 20) -> dict:
        """Transactions waiting in the Inbox for the person to confirm or correct, most urgent first, with the
        suggested classification and why it needs a look. The assistant cannot confirm them; the person does that
        in the Inbox.

        Args:
            limit: How many to return (at most 50).
        """
        items = service.queue(self.db, max(1, min(limit, MAX_ROWS)))
        return {"counts": service.count(self.db), "transactions": [
            {"id": i.tx.id, "date": i.tx.posted_date, "merchant": i.tx.merchant_name or i.tx.description, "amount": usd(i.tx.amount_cents),
             "account": i.account.name, "suggested_flow_type": i.cls.flow_type, "suggested_category": i.cls.category,
             "status": i.cls.review_status, "reason": i.cls.review_reason} for i in items]}

    NAMES = ("get_overview", "get_spending", "search_transactions", "get_cash_flow", "get_net_worth", "get_net_worth_history",
             "list_subscriptions", "list_unusual", "get_budget_status", "get_inbox")

    def runnable(self) -> list:
        """The tools in the form the SDK's tool runner takes. Each wraps a method above and returns its result as JSON
        text; `wraps` keeps the method's signature and docstring, which become the tool's schema and description."""
        def as_tool(method):
            @functools.wraps(method)
            def call(**kw):
                return json.dumps(method(**kw), default=str, separators=(",", ":"))
            return beta_tool(call)
        return [as_tool(getattr(self, n)) for n in self.NAMES]
