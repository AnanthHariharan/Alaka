"""Changes the assistant may suggest, which only the person can make happen.

When the model calls one of these tools, nothing is written. `propose` checks the call against the person's own data
(through their scoped session) and works out exactly what would change, before and after. chat.py stores that as an
AgentAction and shows it to the person as a card. The change itself runs only from POST /api/agent/actions/{id}/apply,
which only the person's click sends: there is no tool for it, so the model cannot apply its own proposal, and no tool
result can cause a write. `apply` checks everything again at that moment, under the clicking person's scoped session,
then calls the same service function the app's own pages use.

Every classification it writes is stamped labeled_by="assistant". Budgets, rules, accounts, balances and syncs have
no such column, so the AgentAction row (what, before and after, when it was applied, what came of it) is their record,
and a sync started this way is recorded with trigger "assistant".

Not here, on purpose: linking or reconnecting banks, anything admin, and anything that deletes.
"""
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from anthropic.lib.tools import ToolError
from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.classify.pipeline import TAG_QUESTIONS, current_classification
from alaka.core import manual, scope
from alaka.core.config import Config
from alaka.core.models import ACCOUNT_CLASSES, Account, BalanceSnapshot, Budget, Item, SyncRun, Transaction
from alaka.core.money import balance_to_cents, dollars_to_cents, format_cents
from alaka.insights import budgets
from alaka.plaid_io import runner
from alaka.review import service

LABELED_BY = "assistant"
TAGS = tuple(TAG_QUESTIONS)
_AMOUNT = {"type": ["string", "number"], "description": "Dollars, e.g. \"600\" or \"1250.50\"."}


def _spec(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"name": name, "description": description + " Nothing changes until the person presses Apply on the card; "
                                                       "you cannot apply it yourself.",
            "input_schema": {"type": "object", "additionalProperties": False, "required": required, "properties": properties}}


SPECS = [
    _spec("accept_suggestion", "Suggest confirming a transaction's current classification as right (for an Inbox item).",
          {"tx_id": {"type": "integer"}}, ["tx_id"]),
    _spec("recategorize", "Suggest changing how a transaction is classified. With always=true it also creates a rule "
                          "for that merchant, which re-files its other unconfirmed transactions too.",
          {"tx_id": {"type": "integer"},
           "flow_type": {"type": "string", "description": "spending, income, refund, reimbursement, internal_transfer, credit_card_payment or investment_activity"},
           "category": {"type": "string", "description": "A spending category; required when the result is spending."},
           "tags": {"type": "object", "additionalProperties": {"type": "boolean"}, "description": "Tags to set, e.g. {\"is_reimbursable\": true}."},
           "always": {"type": "boolean", "description": "Also file every transaction from this merchant this way from now on."}},
          ["tx_id"]),
    _spec("set_budget", "Suggest setting (or, with amount null, removing) a monthly budget for a spending category.",
          {"category": {"type": "string"}, "amount": {**_AMOUNT, "type": ["string", "number", "null"]}}, ["category", "amount"]),
    _spec("add_manual_account", "Suggest adding an account that is not connected to a bank (a house, a car loan, an "
                                "employer plan), whose balance the person enters by hand.",
          {"name": {"type": "string"}, "account_class": {"type": "string", "enum": list(ACCOUNT_CLASSES)},
           "subtype": {"type": "string"}}, ["name", "account_class"]),
    _spec("update_balance", "Suggest recording today's balance for a manual account (from get_net_worth). For a credit "
                            "account, give the amount owed as a positive number.",
          {"account_id": {"type": "integer"}, "amount": _AMOUNT}, ["account_id", "amount"]),
    _spec("start_sync", "Suggest refreshing every bank connection now (it otherwise happens once a day).", {}, []),
]
NAMES = frozenset(s["name"] for s in SPECS)
LABELS = {"accept_suggestion": "Suggesting a confirmation", "recategorize": "Suggesting a change", "set_budget": "Suggesting a budget",
          "add_manual_account": "Suggesting an account", "update_balance": "Suggesting a balance", "start_sync": "Suggesting a refresh"}


def _label(s: str | None) -> str:
    return "none" if not s else s.replace("_", " ").capitalize()


def _int(v: object, what: str) -> int:
    if not isinstance(v, int) or isinstance(v, bool):
        raise ToolError(f"{what} must be a number")
    return v


def _cents(v: object) -> int:
    if isinstance(v, bool) or not isinstance(v, (str, int, float)):
        raise ToolError("amount must be dollars, like \"600\"")
    try:
        d = Decimal(str(v).replace("$", "").replace(",", "").strip())
    except InvalidOperation:
        raise ToolError(f"amount must be dollars, like \"600\", not {v!r}")
    if not d.is_finite() or d < 0 or d > 100_000_000:
        raise ToolError("amount must be a positive number of dollars")
    return dollars_to_cents(d)


def _tx(db: Session, tx_id: object):
    t = db.get(Transaction, _int(tx_id, "tx_id"))   # scoped: someone else's id is not found
    if t is None or t.removed:
        raise ToolError(f"there is no transaction {tx_id}")
    c = current_classification(db, t.id)
    if c is None:
        raise ToolError("that transaction has not been classified yet")
    return t, c


def _describe(t: Transaction) -> str:
    return f"{t.merchant_name or t.description} · {format_cents(t.amount_cents)} on {t.posted_date:%b %-d}"


def _classed(flow: str | None, category: str | None) -> str:
    return f"{_label(flow)} · {_label(category)}" if flow == "spending" else _label(flow)


def _rule_reach(db: Session, pattern: str, tx_id: int) -> int:
    """How many other transactions a rule for `pattern` would re-file (the ones not confirmed by the person)."""
    p, n = pattern.lower(), 0
    for t in db.scalars(select(Transaction).where(Transaction.removed.is_(False), Transaction.id != tx_id)):
        c = current_classification(db, t.id)
        if c and c.source != "user" and p in f"{t.merchant_name or ''} {t.description}".lower():
            n += 1
    return n


def propose(db: Session, cfg: Config, name: str, args: dict) -> dict:
    """Check a suggested change and describe it exactly. Writes nothing. Raises ToolError (sent back to the model)."""
    args = args or {}
    if name == "accept_suggestion":
        t, c = _tx(db, args.get("tx_id"))
        if c.review_status not in service.QUEUE_STATUSES:
            raise ToolError("that transaction is not waiting in the Inbox")
        if c.flow_type == "spending" and not c.category:
            raise ToolError("it has no category to confirm; suggest recategorize instead")
        return {"title": f"Confirm {_describe(t)}",
                "changes": [{"what": "Classification", "before": f"{_classed(c.flow_type, c.category)} (needs a look)",
                             "after": f"{_classed(c.flow_type, c.category)} (confirmed)"}], "notes": []}

    if name == "recategorize":
        t, c = _tx(db, args.get("tx_id"))
        flow = args.get("flow_type") or c.flow_type
        if flow not in cfg.flow_types:
            raise ToolError(f"unknown flow_type {flow!r}; known: {', '.join(cfg.flow_types)}")
        category = None
        if flow == "spending":   # as service.correct: keep the current category unless a new one is given
            category = args.get("category") or (c.category if c.flow_type == "spending" else None)
        if flow == "spending" and category not in cfg.categories:
            raise ToolError(f"spending needs a category from: {', '.join(cfg.categories)}")
        tags = args.get("tags") or {}
        if not isinstance(tags, dict) or any(k not in TAGS or not isinstance(v, bool) for k, v in tags.items()):
            raise ToolError(f"tags must map {', '.join(TAGS)} to true or false")
        always = args.get("always") is True
        changed = flow != c.flow_type or category != c.category
        if not changed and not tags:
            raise ToolError(f"it is already {_classed(flow, category)}; there is nothing to change")
        changes = [{"what": "Classification", "before": _classed(c.flow_type, c.category), "after": f"{_classed(flow, category)} (confirmed)"}]
        for k, v in tags.items():
            old = ((c.tags or {}).get(k) or {}).get("value")
            changes.append({"what": _label(k.removeprefix("is_")), "before": "yes" if old is True else "no", "after": "yes" if v else "no"})
        notes = []
        if always and changed:
            pattern = service.merchant_pattern(t)
            n = _rule_reach(db, pattern, t.id)
            notes.append(f"Also creates a rule: from now on, transactions from “{pattern}” are filed as {_classed(flow, category)}"
                         + (f", and {n} other unconfirmed one{'s' if n != 1 else ''} already here will be re-filed." if n else "."))
        elif always:
            notes.append("No rule is created, because the classification itself does not change.")
        return {"title": f"Re-file {_describe(t)}", "changes": changes, "notes": notes}

    if name == "set_budget":
        category = args.get("category")
        if category not in cfg.categories:
            raise ToolError(f"unknown category {category!r}; known: {', '.join(cfg.categories)}")
        amount = args.get("amount")
        cents = None if amount is None else _cents(amount)
        row = db.scalar(select(Budget).where(Budget.category == category))
        before = format_cents(row.monthly_cents) + " a month" if row else "no budget"
        after = "no budget" if cents is None else format_cents(cents) + " a month"
        if before == after:
            raise ToolError(f"the {_label(category)} budget is already {before}")
        return {"title": f"{'Remove' if cents is None else 'Set'} the {_label(category)} budget",
                "changes": [{"what": f"{_label(category)} budget", "before": before, "after": after}], "notes": []}

    if name == "add_manual_account":
        acct_name = args.get("name")
        if not isinstance(acct_name, str) or not acct_name.strip() or len(acct_name) > 60:
            raise ToolError("name must be 1 to 60 characters")
        acct_name = " ".join(acct_name.split())
        cls = args.get("account_class")
        if cls not in ACCOUNT_CLASSES:
            raise ToolError(f"account_class must be one of {', '.join(ACCOUNT_CLASSES)}")
        subtype = args.get("subtype")
        if subtype is not None and (not isinstance(subtype, str) or len(subtype) > 40):
            raise ToolError("subtype must be a short word")
        if db.scalar(select(Account).where(Account.is_manual, Account.name == acct_name)):
            raise ToolError(f"there is already a manual account called {acct_name!r}")
        return {"title": f"Add a manual account: {acct_name}",
                "changes": [{"what": "Accounts", "before": "—", "after": f"{acct_name} ({_label(cls)}), balance entered by hand"}],
                "notes": ["It counts toward net worth once a balance is entered; never toward spending."]}

    if name == "update_balance":
        a = db.get(Account, _int(args.get("account_id"), "account_id"))   # scoped
        if a is None:
            raise ToolError(f"there is no account {args.get('account_id')}")
        if not a.is_manual:
            raise ToolError(f"{a.name} is connected to a bank; its balance comes from the bank")
        cents = balance_to_cents(Decimal(_cents(args.get("amount"))) / 100, a.account_class)
        last = db.scalar(select(BalanceSnapshot).where(BalanceSnapshot.account_id == a.id).order_by(BalanceSnapshot.date.desc()))
        before = f"{format_cents(last.current_cents)} (as of {last.date:%b %-d})" if last and last.current_cents is not None else "no balance yet"
        return {"title": f"Update the balance of {a.name}",
                "changes": [{"what": f"{a.name} balance", "before": before, "after": f"{format_cents(cents)} (as of today)"}], "notes": []}

    if name == "start_sync":
        items = db.scalars(select(Item)).all()
        if not items:
            raise ToolError("there are no bank connections to refresh")
        last = max((i.last_synced_at for i in items if i.last_synced_at), default=None)
        return {"title": "Refresh your banks now",
                "changes": [{"what": "Bank connections", "before": f"last refreshed {last:%b %-d, %H:%M} UTC" if last else "never refreshed",
                             "after": "fetches new transactions and balances, then sorts them"}],
                "notes": ["It can take a minute. Only one refresh runs at a time."]}

    raise ToolError(f"unknown tool {name}")


def apply(db: Session, cfg: Config, name: str, args: dict, *, engine=None, plaid=None) -> str:
    """Make one approved change, checking it again first under the clicking person's scoped session.
    Returns a short account of what happened; raises ValueError (or ToolError) when it can no longer be done."""
    propose(db, cfg, name, args)   # everything still holds: the transaction is still theirs, the category still exists...
    if name == "accept_suggestion":
        service.accept(db, args["tx_id"], labeled_by=LABELED_BY)
        return "Confirmed."
    if name == "recategorize":
        _, rule = service.correct(db, cfg, args["tx_id"], flow_type=args.get("flow_type"), category=args.get("category"),
                                  tags=args.get("tags") or None, always=args.get("always") is True, labeled_by=LABELED_BY)
        return f"Re-filed, and a rule for “{rule.merchant_pattern}” was created." if rule else "Re-filed."
    if name == "set_budget":
        amount = args.get("amount")
        budgets.set_budget(db, cfg, args["category"], None if amount is None else _cents(amount))
        return "Budget removed." if amount is None else "Budget set."
    if name == "add_manual_account":
        a = manual.add_manual_account(db, " ".join(args["name"].split()), args["account_class"], args.get("subtype"))
        return f"Added {a.name}. Enter its balance on the Wealth page, or ask me to."
    if name == "update_balance":
        manual.record_balance(db, args["account_id"], str(Decimal(_cents(args["amount"])) / 100), date.today())
        return "Balance recorded."
    if name == "start_sync":
        run = SyncRun(trigger=LABELED_BY, started_at=datetime.now(timezone.utc).replace(tzinfo=None), status="running")
        db.add(run); db.commit()
        try:
            rep = runner.run_sync(engine, plaid, LABELED_BY, scope.owner_of(db), wait_seconds=0, run_id=run.id, process=True)
        except runner.SyncAlreadyRunning:
            run.status, run.finished_at, run.report = "failed", datetime.now(timezone.utc).replace(tzinfo=None), {"error": "SyncAlreadyRunning"}
            db.commit()
            raise ValueError("a refresh is already running; try again in a minute")
        return f"Refresh finished: {rep.get('status')}."
    raise ValueError(f"unknown tool {name}")
