"""Screen tools: the assistant moves the person's own page ("show me"). They run in the browser, not here.

The server's part is to check each call before it reaches the browser: `navigate` only to pages of the app on the
allowlist below, and the other two only for a transaction the asking person owns (looked up through their scoped
session, so someone else's id is simply "not found"). A checked call becomes an `action` event for the browser, which
carries it out and reports back in a word; that report is the tool's result. Nothing here reads or writes data beyond
that one lookup, and moving the page changes nothing either.
"""
import re
from urllib.parse import parse_qs, urlsplit

from anthropic.lib.tools import ToolError
from sqlalchemy.orm import Session

from alaka.classify.pipeline import current_classification
from alaka.core.models import Transaction

# The only places the assistant may take someone. Deliberately not /settings/people (the owner's register of people),
# and nothing outside the app: no /api, /link, other sites or schemes.
PAGES = {
    "/overview": "the overview",
    "/cash-flow": "Cash flow",
    "/cash-flow/budgets": "Budgets",
    "/cash-flow/in-and-out": "In and out",
    "/cash-flow/recurring": "Recurring charges",
    "/wealth": "Wealth",
    "/review": "the Inbox",
    "/settings": "Settings",
}
MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")

SPECS = [
    {"name": "navigate",
     "description": "Move the person's screen to a page of the app, when they ask to see something or when showing it "
                    "helps. Pages: " + ", ".join(PAGES) + ". Cash flow pages also take ?month=2026-09. "
                    "Say in your answer what you opened.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["path"],
                      "properties": {"path": {"type": "string", "description": "A page path from the list, e.g. /cash-flow?month=2026-09"}}}},
    {"name": "highlight_transaction",
     "description": "Show one spending or refund transaction on the Cash flow page: opens its month and category and "
                    "highlights the row. Use an id from search_transactions or another lookup.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["tx_id"],
                      "properties": {"tx_id": {"type": "integer", "description": "The transaction's id."}}}},
    {"name": "open_review_item",
     "description": "Open the Inbox at one transaction that is waiting to be confirmed or corrected, so the person can "
                    "decide it. Use an id from get_inbox. The assistant cannot decide it for them.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["tx_id"],
                      "properties": {"tx_id": {"type": "integer", "description": "The transaction's id."}}}},
]
NAMES = frozenset(s["name"] for s in SPECS)
LABELS = {"navigate": "Moving the page", "highlight_transaction": "Showing a transaction", "open_review_item": "Opening the Inbox"}


def check_path(path: object) -> tuple[str, str]:
    """The allowed, normalised form of a page path and the page's name, or ToolError."""
    if not isinstance(path, str) or not path.startswith("/") or len(path) > 200:
        raise ToolError("path must be a page of the app, like /cash-flow")
    parts = urlsplit(path)
    if parts.scheme or parts.netloc or parts.fragment:
        raise ToolError("only pages inside the app can be opened")
    page = parts.path.rstrip("/") or "/"
    if page not in PAGES:
        raise ToolError(f"{page} is not a page the assistant can open; choose one of: {', '.join(PAGES)}")
    query = parse_qs(parts.query, keep_blank_values=True, max_num_fields=4) if parts.query else {}
    if not query:
        return page, PAGES[page]
    month = query.get("month", [])
    if not page.startswith("/cash-flow") or set(query) != {"month"} or len(month) != 1 or not MONTH.fullmatch(month[0]):
        raise ToolError("the only option is ?month=YYYY-MM, on Cash flow pages")
    return f"{page}?month={month[0]}", PAGES[page]


def _owned(db: Session, tx_id: object) -> Transaction:
    if not isinstance(tx_id, int) or isinstance(tx_id, bool):
        raise ToolError("tx_id must be a transaction id (a number)")
    t = db.get(Transaction, tx_id)   # scoped: another person's transaction is not found, exactly like a missing one
    if t is None or t.removed:
        raise ToolError(f"there is no transaction {tx_id}")
    return t


def prepare(db: Session, name: str, args: dict) -> dict:
    """Check one screen-tool call. Returns what the browser needs: the page to open, the transaction to find there (if
    any), and the line the panel shows. Raises ToolError, which goes back to the model, when the call is not allowed."""
    if name == "navigate":
        path, page = check_path(args.get("path"))
        return {"path": path, "target": None, "label": f"Moved you to {page}"}
    t = _owned(db, args.get("tx_id"))
    c = current_classification(db, t.id)
    who = t.merchant_name or t.description
    if name == "highlight_transaction":
        if t.pending or not c or c.flow_type not in ("spending", "refund") or not c.category:
            raise ToolError("only categorised spending and refunds are listed on a page; describe this one in words instead")
        month = f"{t.posted_date:%Y-%m}"
        return {"path": f"/cash-flow?month={month}&category={c.category}&tx={t.id}", "target": t.id,
                "label": f"Showing {who} in Cash flow"}
    if name == "open_review_item":
        if not c or c.review_status not in ("needs_review", "flagged"):
            raise ToolError("that transaction is not waiting in the Inbox")
        return {"path": f"/review?tx={t.id}", "target": t.id, "label": f"Opened {who} in the Inbox"}
    raise ToolError(f"unknown screen tool {name}")
