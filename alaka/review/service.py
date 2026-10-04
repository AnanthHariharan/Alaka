"""Weekly review: queue, accept, correct, rules, confirmed labels.

A label is a Classification row with source="user", review_status="confirmed". The latest such row per
transaction is its ground truth; the test set for the accuracy page is simply the set of those rows.
"""
import random
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.classify.pipeline import current_classification
from alaka.classify.rules import is_ambiguous
from alaka.core.config import Config
from alaka.core.models import Account, Classification, Link, Rule, Transaction
from alaka.flows.matching import run_matching

QUEUE_STATUSES = ("needs_review", "flagged")
SEVERITY = {"needs_review": 0, "flagged": 1}


@dataclass
class Item:
    tx: Transaction
    cls: Classification
    account: Account


def _items(db: Session, txs) -> list[Item]:
    accts = {a.id: a for a in db.scalars(select(Account))}
    out = []
    for t in txs:
        c = current_classification(db, t.id)
        if c:
            out.append(Item(t, c, accts[t.account_id]))
    return out


def _latest(db: Session) -> dict[int, Classification]:
    latest = {}
    for c in db.scalars(select(Classification).order_by(Classification.id)):
        latest[c.transaction_id] = c
    return latest


def queue(db: Session, limit: int | None = None) -> list[Item]:
    """Transactions awaiting a human: needs_review first, then flagged; newest first within each."""
    latest = _latest(db)
    txs = [t for t in db.scalars(select(Transaction).where(Transaction.removed.is_(False), Transaction.pending.is_(False)))
           if t.id in latest and latest[t.id].review_status in QUEUE_STATUSES]
    txs.sort(key=lambda t: (SEVERITY[latest[t.id].review_status], -t.posted_date.toordinal(), t.id))
    accts = {a.id: a for a in db.scalars(select(Account))}
    items = [Item(t, latest[t.id], accts[t.account_id]) for t in txs]
    return items[:limit] if limit else items


def count(db: Session) -> dict:
    latest = _latest(db)
    live = {i for i in db.scalars(select(Transaction.id).where(Transaction.removed.is_(False), Transaction.pending.is_(False)))}
    n = {s: 0 for s in QUEUE_STATUSES}
    for tid, c in latest.items():
        if tid in live and c.review_status in n:
            n[c.review_status] += 1
    return {**n, "total": sum(n.values())}


def audit_sample(db: Session, n: int, seed: int | None = None) -> list[Item]:
    """Random auto-applied (never reviewed) transactions, so accuracy at HIGH confidence can be measured too."""
    latest = _latest(db)
    pool = [t for t in db.scalars(select(Transaction).where(Transaction.removed.is_(False), Transaction.pending.is_(False)))
            if t.id in latest and latest[t.id].review_status == "auto" and latest[t.id].source == "jev"]
    random.Random(seed).shuffle(pool)
    return _items(db, pool[:n])


# ---------------------------------------------------------------- actions

def _label(db: Session, base: Classification, *, flow_type, category, tags, labeled_by, reason=None) -> Classification:
    row = Classification(transaction_id=base.transaction_id, flow_type=flow_type, flow_type_conf=1.0,
                         category=category, category_conf=1.0 if category else None, tags=tags, source="user",
                         jev_model=None, review_status="confirmed", review_reason=reason, labeled_by=labeled_by)
    db.add(row)
    return row


def accept(db: Session, tx_id: int, labeled_by: str = "ananth", note: str | None = None) -> Classification:
    cur = current_classification(db, tx_id)
    if not cur:
        raise ValueError("transaction has no classification")
    if cur.flow_type == "spending" and not cur.category:
        raise ValueError("spending needs a category: use correct()")
    row = _label(db, cur, flow_type=cur.flow_type, category=cur.category, tags=cur.tags or {}, labeled_by=labeled_by, reason=note)
    # accepting a matched answer makes its links permanent (matching will not revisit them)
    for l in db.scalars(select(Link).where((Link.from_transaction_id == tx_id) | (Link.to_transaction_id == tx_id))):
        l.confirmed, l.source = True, "user"
    db.commit()
    return row


def correct(db: Session, cfg: Config, tx_id: int, *, flow_type: str | None = None, category: str | None = None,
            tags: dict[str, bool] | None = None, always: bool = False, labeled_by: str = "ananth",
            note: str | None = None) -> tuple[Classification, Rule | None]:
    cur = current_classification(db, tx_id)
    if not cur:
        raise ValueError("transaction has no classification")
    flow = flow_type or cur.flow_type
    if flow not in cfg.flow_types:
        raise ValueError(f"unknown flow type {flow!r}")
    if flow == "spending":
        category = category or (cur.category if cur.flow_type == "spending" else None)
        if category not in cfg.categories:
            raise ValueError("spending needs a category from config.yaml")
    else:
        category = None
    new_tags = {k: dict(v) for k, v in (cur.tags or {}).items()} if flow == "spending" else {}
    for k, v in (tags or {}).items():
        new_tags[k] = {**new_tags.get(k, {}), "value": bool(v), "conf": 1.0}
    row = _label(db, cur, flow_type=flow, category=category, tags=new_tags, labeled_by=labeled_by, reason=note)
    changed = flow != cur.flow_type or category != cur.category
    linked = db.scalars(select(Link).where((Link.from_transaction_id == tx_id) | (Link.to_transaction_id == tx_id), Link.confirmed.is_(False))).all()
    if changed:  # a match that the user overrode is no longer valid
        for l in linked:
            db.delete(l)
    else:
        for l in linked:
            l.confirmed, l.source = True, "user"
    rule = None
    if always and changed:
        t = db.get(Transaction, tx_id)
        rule = make_rule(db, t, flow_type if flow != "spending" else None, category if flow == "spending" else None)
    db.commit()
    if changed:
        run_matching(db, cfg)  # the counterpart of a broken match must not silently keep its old answer
    return row, rule


def merchant_pattern(t: Transaction) -> str:
    return (t.merchant_name or t.description).strip()


def make_rule(db: Session, t: Transaction, flow_type: str | None, category: str | None) -> Rule:
    pat = merchant_pattern(t)
    rule = db.scalar(select(Rule).where(Rule.merchant_pattern == pat)) or Rule(merchant_pattern=pat)
    rule.flow_type, rule.category = flow_type, category
    db.add(rule); db.flush()
    apply_rule_to_existing(db, rule)
    return rule


def apply_rule_to_existing(db: Session, rule: Rule) -> int:
    """Re-apply a new/changed rule to every transaction of that merchant that Ananth hasn't confirmed."""
    latest = _latest(db)
    pat, n = rule.merchant_pattern.lower(), 0
    for t in db.scalars(select(Transaction).where(Transaction.removed.is_(False))):
        c = latest.get(t.id)
        if not c or c.source == "user" or pat not in f"{t.merchant_name or ''} {t.description}".lower():
            continue
        flow = rule.flow_type or ("spending" if rule.category else c.flow_type)
        db.add(Classification(transaction_id=t.id, flow_type=flow, flow_type_conf=1.0, category=rule.category if flow == "spending" else None,
                              category_conf=1.0 if rule.category else None, tags=c.tags if flow == "spending" else {},
                              source="rule", review_status="auto"))
        n += 1
    return n


def is_ambiguous_merchant(cfg: Config, t: Transaction) -> bool:
    return is_ambiguous(cfg.ambiguous_merchants, t)
