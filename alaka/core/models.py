"""ORM models. Money columns are integer cents (see core/money.py for sign convention)."""
from datetime import date, datetime

from sqlalchemy import JSON, BigInteger, Boolean, Date, DateTime, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint, func
from sqlalchemy import false
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from alaka.core.db import Base

JsonType = JSON().with_variant(JSONB(), "postgresql")  # native JSONB on Postgres, JSON text on SQLite

ACCOUNT_CLASSES = ("cash", "credit", "investment", "retirement", "hsa")
ITEM_STATUSES = ("healthy", "needs_relogin", "error")
REVIEW_STATUSES = ("auto", "flagged", "needs_review", "confirmed")


class User(Base):
    """A person who can sign in. Everything below except the shared caches is owned by exactly one user (OwnedMixin);
    core/scope.py makes the database layer refuse to read or write across owners."""
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String, unique=True)
    name: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # may see the list of people; set only by migration/CLI


class OwnedMixin:
    """Marks a table whose rows belong to one user. Not owned, on purpose: users, jev_cache (a content-hash cache of
    model answers that is never listed or returned to anyone) and sync_lock (the single global lease)."""
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)


class Item(OwnedMixin, Base):
    __tablename__ = "items"
    id: Mapped[int] = mapped_column(primary_key=True)
    plaid_item_id: Mapped[str] = mapped_column(String, unique=True)
    institution_id: Mapped[str | None] = mapped_column(String)
    institution_name: Mapped[str] = mapped_column(String)
    access_token_enc: Mapped[bytes] = mapped_column(LargeBinary)  # Fernet-encrypted
    cursor: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String, default="healthy")
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    accounts: Mapped[list["Account"]] = relationship(back_populates="item")


class Account(OwnedMixin, Base):
    __tablename__ = "accounts"
    id: Mapped[int] = mapped_column(primary_key=True)
    plaid_account_id: Mapped[str | None] = mapped_column(String, unique=True)  # null for manual accounts
    item_id: Mapped[int | None] = mapped_column(ForeignKey("items.id"))  # null for manual accounts
    name: Mapped[str] = mapped_column(String)
    mask: Mapped[str | None] = mapped_column(String(8))
    type: Mapped[str | None] = mapped_column(String)
    subtype: Mapped[str | None] = mapped_column(String)
    account_class: Mapped[str] = mapped_column(String)  # one of ACCOUNT_CLASSES
    is_manual: Mapped[bool] = mapped_column(Boolean, default=False)
    item: Mapped[Item | None] = relationship(back_populates="accounts")


class BalanceSnapshot(OwnedMixin, Base):
    __tablename__ = "balance_snapshots"
    __table_args__ = (UniqueConstraint("account_id", "date", "source"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    date: Mapped[date] = mapped_column(Date)
    current_cents: Mapped[int | None] = mapped_column(BigInteger)  # signed: credit debt negative
    available_cents: Mapped[int | None] = mapped_column(BigInteger)
    source: Mapped[str] = mapped_column(String)  # plaid | manual


class TransactionRaw(OwnedMixin, Base):
    __tablename__ = "transactions_raw"
    plaid_transaction_id: Mapped[str] = mapped_column(String, primary_key=True)
    payload: Mapped[dict] = mapped_column(JsonType)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Transaction(OwnedMixin, Base):
    __tablename__ = "transactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    plaid_transaction_id: Mapped[str] = mapped_column(String, unique=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    posted_date: Mapped[date] = mapped_column(Date, index=True)
    authorized_date: Mapped[date | None] = mapped_column(Date)
    amount_cents: Mapped[int] = mapped_column(BigInteger)  # signed, negative = money out
    merchant_name: Mapped[str | None] = mapped_column(String)
    description: Mapped[str] = mapped_column(String)
    plaid_category_primary: Mapped[str | None] = mapped_column(String)
    plaid_category_detailed: Mapped[str | None] = mapped_column(String)
    pending: Mapped[bool] = mapped_column(Boolean, default=False)
    pending_transaction_id: Mapped[str | None] = mapped_column(String)
    removed: Mapped[bool] = mapped_column(Boolean, default=False)


class Holding(OwnedMixin, Base):
    __tablename__ = "holdings"
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    as_of: Mapped[date] = mapped_column(Date)
    security_id: Mapped[str] = mapped_column(String)
    security_name: Mapped[str | None] = mapped_column(String)
    ticker: Mapped[str | None] = mapped_column(String)
    quantity: Mapped[str] = mapped_column(String)  # decimal as string, not money
    value_cents: Mapped[int | None] = mapped_column(BigInteger)
    cost_basis_cents: Mapped[int | None] = mapped_column(BigInteger)


class InvestmentTransaction(OwnedMixin, Base):
    __tablename__ = "investment_transactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    plaid_investment_transaction_id: Mapped[str] = mapped_column(String, unique=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    date: Mapped[date] = mapped_column(Date)
    name: Mapped[str | None] = mapped_column(String)
    type: Mapped[str | None] = mapped_column(String)
    subtype: Mapped[str | None] = mapped_column(String)
    amount_cents: Mapped[int] = mapped_column(BigInteger)
    payload: Mapped[dict] = mapped_column(JsonType)


class Classification(OwnedMixin, Base):
    """One row per run; the latest non-superseded row per transaction is current."""
    __tablename__ = "classifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"), index=True)
    flow_type: Mapped[str | None] = mapped_column(String)
    flow_type_conf: Mapped[float | None]
    category: Mapped[str | None] = mapped_column(String)
    category_conf: Mapped[float | None]
    tags: Mapped[dict] = mapped_column(JsonType, default=dict)  # {tag: {"value": bool|float, "conf": float}}
    source: Mapped[str] = mapped_column(String)  # rule | jev | user | match (written by flows/matching)
    jev_model: Mapped[str | None] = mapped_column(String)
    review_status: Mapped[str] = mapped_column(String)  # one of REVIEW_STATUSES
    review_reason: Mapped[str | None] = mapped_column(String)  # why it needs a human, shown in review
    labeled_by: Mapped[str | None] = mapped_column(String)  # user rows only: 'ananth' | 'assistant' (Claude, on Ananth's say-so)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Rule(OwnedMixin, Base):
    __tablename__ = "rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    merchant_pattern: Mapped[str] = mapped_column(String)
    flow_type: Mapped[str | None] = mapped_column(String)
    category: Mapped[str | None] = mapped_column(String)
    tags: Mapped[dict | None] = mapped_column(JsonType)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Link(OwnedMixin, Base):
    """A matched pair. Direction: card_payment/transfer = outflow -> inflow; refund = refund -> original charge;
    reimbursement = reimbursement inflow -> covered expense (one row per expense).
    The counterpart is either a transaction or (transfers to/from Schwab) an investment transaction."""
    __tablename__ = "links"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String)  # transfer | card_payment | refund | reimbursement
    from_transaction_id: Mapped[int] = mapped_column(ForeignKey("transactions.id"), index=True)
    to_transaction_id: Mapped[int | None] = mapped_column(ForeignKey("transactions.id"), index=True)
    to_investment_transaction_id: Mapped[int | None] = mapped_column(ForeignKey("investment_transactions.id"))
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)  # user-confirmed links survive re-matching
    source: Mapped[str] = mapped_column(String, default="auto")  # auto | user
    note: Mapped[str | None] = mapped_column(String)


class Budget(OwnedMixin, Base):
    __tablename__ = "budgets"
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)  # one budget per category per person
    category: Mapped[str] = mapped_column(String, primary_key=True)
    monthly_cents: Mapped[int] = mapped_column(BigInteger)


class JevCache(Base):
    __tablename__ = "jev_cache"
    key_hash: Mapped[str] = mapped_column(String, primary_key=True)  # sha256(data + question + model)
    answer: Mapped[dict] = mapped_column(JsonType)
    model: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class CreditLiability(OwnedMixin, Base):
    """Latest card details from /liabilities/get (one row per credit account, upserted)."""
    __tablename__ = "credit_liabilities"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    next_payment_due_date: Mapped[date | None] = mapped_column(Date)
    minimum_payment_cents: Mapped[int | None] = mapped_column(BigInteger)
    last_statement_balance_cents: Mapped[int | None] = mapped_column(BigInteger)  # amount owed, positive
    last_statement_issue_date: Mapped[date | None] = mapped_column(Date)
    last_payment_cents: Mapped[int | None] = mapped_column(BigInteger)
    last_payment_date: Mapped[date | None] = mapped_column(Date)
    is_overdue: Mapped[bool | None] = mapped_column(Boolean)
    aprs: Mapped[list | None] = mapped_column(JsonType)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class SyncRun(OwnedMixin, Base):
    __tablename__ = "sync_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    trigger: Mapped[str] = mapped_column(String)  # cli | api | schedule
    started_at: Mapped[datetime] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String)  # running | ok | partial | failed
    report: Mapped[dict | None] = mapped_column(JsonType)


class SyncLock(Base):
    """Single-row lease so only one refresh runs at a time, across processes and serverless instances.
    A crashed run releases itself when `locked_until` passes."""
    __tablename__ = "sync_lock"
    id: Mapped[int] = mapped_column(primary_key=True)  # always 1
    owner: Mapped[str | None] = mapped_column(String)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime)  # naive UTC


class AgentConversation(OwnedMixin, Base):
    """One chat with the assistant (alaka/agent)."""
    __tablename__ = "agent_conversations"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String)  # the start of the first question
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    # A reply paused on screen tools the browser is carrying out (agent/actions.py): the results gathered so far, and
    # the calls still waiting for the browser's word. Null when nothing is waiting.
    pending: Mapped[dict | None] = mapped_column(JsonType)


class AgentMessage(OwnedMixin, Base):
    """One message of a chat, exactly as the model API takes it back (`content` is its list of blocks: text, tool calls
    and results, and the model's thinking blocks, which must be replayed unchanged). Append-only."""
    __tablename__ = "agent_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("agent_conversations.id"), index=True)
    role: Mapped[str] = mapped_column(String)  # user | assistant
    content: Mapped[list] = mapped_column(JsonType)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())



class AgentAction(OwnedMixin, Base):
    """A change the assistant suggested (agent/writes.py), shown to the person as a card. Single use: it runs only when
    they press Apply (POST /api/agent/actions/{id}/apply), before it expires; and it stays as the record of what the
    assistant changed on their say-so."""
    __tablename__ = "agent_actions"
    id: Mapped[str] = mapped_column(String, primary_key=True)  # random and unguessable, never a counter
    conversation_id: Mapped[int] = mapped_column(ForeignKey("agent_conversations.id"), index=True)
    tool: Mapped[str] = mapped_column(String)
    args: Mapped[dict] = mapped_column(JsonType)
    preview: Mapped[dict] = mapped_column(JsonType)  # exactly what the card showed: title, before and after, notes
    status: Mapped[str] = mapped_column(String)  # proposed | applying | applied | cancelled | expired | failed
    created_at: Mapped[datetime] = mapped_column(DateTime)  # naive UTC
    expires_at: Mapped[datetime] = mapped_column(DateTime)  # naive UTC
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    outcome: Mapped[str | None] = mapped_column(String)  # what happened, or why it could not be done
    reported: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # the model has been told the outcome

from alaka.core import scope  # noqa: E402,F401  (registers the isolation hooks: importing the models is enough to get them)
