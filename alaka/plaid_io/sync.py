"""Pull data from Plaid into the local DB. Idempotent; safe to re-run.

Per item: transactions (cursor sync), investments (holdings + transactions), liabilities,
and a daily balance snapshot. A failure in one product never blocks the others, and a failure
in one item never blocks the others. Reports contain counts and error codes only.
"""
import json
import time
from datetime import date, datetime

from plaid import ApiException
from plaid.model.accounts_get_request import AccountsGetRequest
from plaid.model.investments_holdings_get_request import InvestmentsHoldingsGetRequest
from plaid.model.investments_transactions_get_request import InvestmentsTransactionsGetRequest
from plaid.model.investments_transactions_get_request_options import InvestmentsTransactionsGetRequestOptions
from plaid.model.item_get_request import ItemGetRequest
from plaid.model.liabilities_get_request import LiabilitiesGetRequest
from plaid.model.transactions_sync_request import TransactionsSyncRequest
from plaid.model.transactions_sync_request_options import TransactionsSyncRequestOptions
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from alaka.core import secrets
from alaka.core.config import load_config
from alaka.core.models import (Account, BalanceSnapshot, CreditLiability, Holding, InvestmentTransaction, Item,
                               Transaction, TransactionRaw)
from alaka.core.money import balance_to_cents, dollars_to_cents, plaid_amount_to_cents
from alaka.plaid_io.client import PlaidCallError, to_plaid_error

RETRY_CODES = {"RATE_LIMIT_EXCEEDED", "INTERNAL_SERVER_ERROR", "PLANNED_MAINTENANCE", "INSTITUTION_DOWN"}
NOT_READY = {"PRODUCT_NOT_READY"}
MAX_SYNC_RESTARTS = 5


def _plain(x):
    """Plaid SDK model (or dict) -> JSON-safe plain dict."""
    d = x.to_dict() if hasattr(x, "to_dict") else x
    return json.loads(json.dumps(d, default=str))


def _call(fn, req, attempts=4, sleep=time.sleep):
    for n in range(attempts):
        try:
            return fn(req)
        except ApiException as e:
            pe = to_plaid_error(e)
            if pe.code in RETRY_CODES and n < attempts - 1:
                sleep(2 ** n)
                continue
            raise pe from None


def _date(v) -> date | None:
    if not v:
        return None
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def _cents(v) -> int | None:
    return None if v is None else dollars_to_cents(v)


# ---------------------------------------------------------------- transactions

def _fetch_all_pages(client, token: str, cursor: str | None, sleep=time.sleep):
    """Pull every page from `cursor`. On a mid-pagination mutation, restart from the ORIGINAL cursor."""
    for _ in range(MAX_SYNC_RESTARTS):
        added, modified, removed, cur, status = [], [], [], cursor, None
        try:
            while True:
                kw = dict(access_token=token, count=500,
                          options=TransactionsSyncRequestOptions(include_original_description=True, include_personal_finance_category=True))
                if cur:
                    kw["cursor"] = cur
                r = _call(client.transactions_sync, TransactionsSyncRequest(**kw), sleep=sleep)
                added += [_plain(t) for t in r["added"]]
                modified += [_plain(t) for t in r["modified"]]
                removed += [_plain(t)["transaction_id"] for t in r["removed"]]
                cur, status = r["next_cursor"], r.get("transactions_update_status")
                if not r["has_more"]:
                    return added, modified, removed, cur, str(status) if status else None
        except PlaidCallError as e:
            if e.code != "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION":
                raise
    raise PlaidCallError("TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION", "gave up after restarts")


def _apply_tx(db: Session, acct_ids: dict[str, int], t: dict) -> bool:
    aid = acct_ids.get(t["account_id"])
    if aid is None:
        return False
    pfc = t.get("personal_finance_category") or {}
    tid = t["transaction_id"]
    raw = db.get(TransactionRaw, tid)
    if raw:
        raw.payload = t
    else:
        db.add(TransactionRaw(plaid_transaction_id=tid, payload=t))
    fields = dict(
        account_id=aid, posted_date=_date(t["date"]), authorized_date=_date(t.get("authorized_date")),
        amount_cents=plaid_amount_to_cents(t["amount"]),
        merchant_name=t.get("merchant_name") or t.get("name"),
        description=t.get("original_description") or t.get("name") or "",
        plaid_category_primary=pfc.get("primary"), plaid_category_detailed=pfc.get("detailed"),
        pending=bool(t.get("pending")), pending_transaction_id=t.get("pending_transaction_id"), removed=False,
    )
    row = db.scalar(select(Transaction).where(Transaction.plaid_transaction_id == tid))
    if row:
        for k, v in fields.items():
            setattr(row, k, v)
    else:
        db.add(Transaction(plaid_transaction_id=tid, **fields))
    return True


def sync_transactions(client, db: Session, item: Item, token: str, wait_seconds: int = 0, sleep=time.sleep) -> dict:
    acct_ids = {a.plaid_account_id: a.id for a in db.scalars(select(Account).where(Account.item_id == item.id))}
    cursor = item.cursor
    waited = 0
    while True:
        added, modified, removed, new_cursor, status = _fetch_all_pages(client, token, cursor, sleep)
        # Fresh item whose history isn't ready yet: poll rather than silently reporting "0 transactions".
        if cursor is None and status == "NOT_READY" and waited < wait_seconds:
            sleep(10); waited += 10
            continue
        break
    n_added = sum(_apply_tx(db, acct_ids, t) for t in added)
    n_mod = sum(_apply_tx(db, acct_ids, t) for t in modified)
    n_rem = 0
    for tid in removed:
        row = db.scalar(select(Transaction).where(Transaction.plaid_transaction_id == tid))
        if row:
            row.removed = True
            n_rem += 1
    item.cursor = new_cursor  # saved only after every page was fetched and applied
    db.flush()
    return {"added": n_added, "modified": n_mod, "removed": n_rem, "update_status": status}


# ---------------------------------------------------------------- balances

def snapshot_balances(client, db: Session, item: Item, token: str, today: date) -> int:
    r = _call(client.accounts_get, AccountsGetRequest(access_token=token))
    by_pid = {a.plaid_account_id: a for a in db.scalars(select(Account).where(Account.item_id == item.id))}
    n = 0
    for pa in r["accounts"]:
        acct = by_pid.get(pa["account_id"])
        if not acct:
            continue
        bal = pa["balances"]
        cur, avail = balance_to_cents(bal.get("current"), acct.account_class), balance_to_cents(bal.get("available"), acct.account_class)
        snap = db.scalar(select(BalanceSnapshot).where(
            BalanceSnapshot.account_id == acct.id, BalanceSnapshot.date == today, BalanceSnapshot.source == "plaid"))
        if snap:
            snap.current_cents, snap.available_cents = cur, avail
        else:
            db.add(BalanceSnapshot(account_id=acct.id, date=today, current_cents=cur, available_cents=avail, source="plaid"))
        n += 1
    db.flush()
    return n


# ---------------------------------------------------------------- investments

def sync_investments(client, db: Session, item: Item, token: str, start: date, today: date, sleep=time.sleep) -> dict:
    by_pid = {a.plaid_account_id: a for a in db.scalars(select(Account).where(Account.item_id == item.id))}

    def with_ready_retry(fn, req):
        for n in range(6):
            try:
                return _call(fn, req, sleep=sleep)
            except PlaidCallError as e:
                if e.code in NOT_READY and n < 5:
                    sleep(10)
                    continue
                raise

    h = with_ready_retry(client.investments_holdings_get, InvestmentsHoldingsGetRequest(access_token=token))
    sec = {s["security_id"]: _plain(s) for s in h["securities"]}
    touched = {by_pid[x["account_id"]].id for x in h["holdings"] if x["account_id"] in by_pid}
    for aid in touched:  # replace today's snapshot of holdings
        db.execute(delete(Holding).where(Holding.account_id == aid, Holding.as_of == today))
    n_hold = 0
    for x in h["holdings"]:
        acct = by_pid.get(x["account_id"])
        if not acct:
            continue
        s = sec.get(x["security_id"], {})
        db.add(Holding(account_id=acct.id, as_of=today, security_id=x["security_id"], security_name=s.get("name"),
                       ticker=s.get("ticker_symbol"), quantity=str(x["quantity"]),
                       value_cents=_cents(x.get("institution_value")), cost_basis_cents=_cents(x.get("cost_basis"))))
        n_hold += 1

    n_tx, offset = 0, 0
    while True:
        r = with_ready_retry(client.investments_transactions_get, InvestmentsTransactionsGetRequest(
            access_token=token, start_date=start, end_date=today,
            options=InvestmentsTransactionsGetRequestOptions(count=500, offset=offset)))
        txs = r["investment_transactions"]
        for t in map(_plain, txs):
            acct = by_pid.get(t["account_id"])
            if not acct:
                continue
            row = db.scalar(select(InvestmentTransaction).where(
                InvestmentTransaction.plaid_investment_transaction_id == t["investment_transaction_id"]))
            vals = dict(account_id=acct.id, date=_date(t["date"]), name=t.get("name"), type=t.get("type"),
                        subtype=t.get("subtype"), amount_cents=plaid_amount_to_cents(t["amount"]), payload=t)
            if row:
                for k, v in vals.items():
                    setattr(row, k, v)
            else:
                db.add(InvestmentTransaction(plaid_investment_transaction_id=t["investment_transaction_id"], **vals))
            n_tx += 1
        offset += len(txs)
        if not txs or offset >= r["total_investment_transactions"]:
            break
    db.flush()
    return {"holdings": n_hold, "investment_transactions": n_tx}


# ---------------------------------------------------------------- liabilities

def sync_liabilities(client, db: Session, item: Item, token: str) -> int:
    r = _call(client.liabilities_get, LiabilitiesGetRequest(access_token=token))
    by_pid = {a.plaid_account_id: a for a in db.scalars(select(Account).where(Account.item_id == item.id))}
    n = 0
    for c in (_plain(r["liabilities"]).get("credit") or []):
        acct = by_pid.get(c["account_id"])
        if not acct:
            continue
        row = db.get(CreditLiability, acct.id) or CreditLiability(account_id=acct.id)
        row.next_payment_due_date = _date(c.get("next_payment_due_date"))
        row.minimum_payment_cents = _cents(c.get("minimum_payment_amount"))
        row.last_statement_balance_cents = _cents(c.get("last_statement_balance"))
        row.last_statement_issue_date = _date(c.get("last_statement_issue_date"))
        row.last_payment_cents = _cents(c.get("last_payment_amount"))
        row.last_payment_date = _date(c.get("last_payment_date"))
        row.is_overdue = c.get("is_overdue")
        row.aprs = c.get("aprs")
        row.updated_at = datetime.now()
        db.add(row)
        n += 1
    db.flush()
    return n


# ---------------------------------------------------------------- orchestration

def sync_item(client, db: Session, item: Item, today: date | None = None, wait_seconds: int = 0, sleep=time.sleep) -> dict:
    today = today or date.today()
    start = load_config().data_start_date
    token = secrets.decrypt(item.access_token_enc)
    rep: dict = {"institution": item.institution_name, "errors": {}}
    try:
        info = _call(client.item_get, ItemGetRequest(access_token=token), sleep=sleep)["item"]
        products = {str(p) for p in (info.get("billed_products") or []) + (info.get("products") or [])}
        if info.get("error"):
            raise PlaidCallError(info["error"]["error_code"], "item reports an error")
    except PlaidCallError as e:
        item.status = "needs_relogin" if e.code == "ITEM_LOGIN_REQUIRED" else "error"
        rep["errors"]["item"] = e.code
        db.commit()
        return rep
    rep["products"] = sorted(products)

    steps = [("balances", lambda: snapshot_balances(client, db, item, token, today))]
    if "transactions" in products:
        steps.append(("transactions", lambda: sync_transactions(client, db, item, token, wait_seconds, sleep)))
    if "investments" in products:
        steps.append(("investments", lambda: sync_investments(client, db, item, token, start, today, sleep)))
    if "liabilities" in products:
        steps.append(("liabilities", lambda: sync_liabilities(client, db, item, token)))
    for name, fn in steps:
        try:
            rep[name] = fn()
            db.commit()
        except PlaidCallError as e:
            db.rollback()
            rep["errors"][name] = e.code
            if e.code == "ITEM_LOGIN_REQUIRED":
                item.status = "needs_relogin"
                break
    if item.status != "needs_relogin":
        item.status = "healthy" if not rep["errors"] else "error"
    if not rep["errors"]:
        item.last_synced_at = datetime.now()
    db.commit()
    return rep


def sync_all(client, db: Session, wait_seconds: int = 0, sleep=time.sleep) -> dict:
    items = db.scalars(select(Item).order_by(Item.id)).all()
    reps = [sync_item(client, db, i, wait_seconds=wait_seconds, sleep=sleep) for i in items]
    failed = sum(1 for r in reps if r["errors"])
    return {"items": reps, "status": "ok" if not failed else ("failed" if failed == len(reps) else "partial")}
