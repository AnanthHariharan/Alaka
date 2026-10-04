"""Classification pipeline (brief section 5).

Per transaction, in order: pending carry-over -> rules -> account context -> Jev Layer 1 -> Jev Layer 2 + tags
-> confidence routing. Matching of related transactions (transfers, refunds...) is Phase 4 and runs after this.

User rules win over everything, including the always-ask merchant list: a rule only exists because Ananth
created it from a correction.
"""
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session
from typesafe_sdk import Choice, Noul, Score

from alaka.classify import subscription
from alaka.classify.describe import build_state, merchant_key, typical_stats
from alaka.classify.jev import JevClient, Request
from alaka.classify.rules import is_ambiguous, load_rules, match_rule
from alaka.core.config import Config
from alaka.core.models import Account, Classification, Transaction

NON_SPENDING_CLASSES = {"investment", "retirement"}
UNUSUAL_LEVELS = ["Normal for this merchant/user", "Somewhat unusual", "Very unusual"]
TAG_QUESTIONS = {
    "is_travel": "Was this purchase made while traveling or as part of a trip? Classify by what the purchase is: a meal on a trip is Food & Drink with this tag.",
    "is_reimbursable": "Is this likely a work expense the user will be reimbursed for?",
    "is_subscription": "Is this charge a recurring subscription or membership?",
}


def noul_confidence(p: float) -> float:
    return abs(2 * p - 1)


def route(conf: float, cfg: Config, *, ambiguous: bool, category: str | None, reimbursable: bool) -> str:
    """-> auto | flagged | needs_review."""
    if ambiguous or category == "other" or conf < cfg.thresholds.review:
        return "needs_review"
    status = "auto" if conf >= cfg.thresholds.auto else "flagged"
    if reimbursable and status == "auto":
        status = "flagged"  # reimbursable tags are always confirmed by Ananth
    return status


@dataclass
class Draft:
    tx: Transaction
    acct: Account
    flow_type: str | None = None
    flow_conf: float | None = None
    category: str | None = None
    category_conf: float | None = None
    tags: dict = field(default_factory=dict)
    skip_tags: set = field(default_factory=set)
    used_jev: bool = False
    jev_core: bool = False  # Jev supplied the flow type or category (not just tags)
    jev_model: str | None = None
    ambiguous: bool = False
    done_as: Classification | None = None  # set for carry-overs


def current_classification(db: Session, transaction_id: int) -> Classification | None:
    return db.scalar(select(Classification).where(Classification.transaction_id == transaction_id)
                     .order_by(Classification.id.desc()).limit(1))


def _choice(name: str, instructions: str, options: dict[str, str]) -> Choice:
    return Choice(instructions=instructions, criteria=dict(options))


def run_classification(db: Session, jev: JevClient, cfg: Config, *, redo: bool = False, use_cache: bool = True,
                       limit: int | None = None) -> dict:
    accts = {a.id: a for a in db.scalars(select(Account))}
    txs = db.scalars(select(Transaction).where(Transaction.removed.is_(False)).order_by(Transaction.posted_date, Transaction.id)).all()
    already = {c for c in db.scalars(select(Classification.transaction_id))}
    todo = [t for t in txs if redo or t.id not in already]
    if limit:
        todo = todo[:limit]

    # merchant history: typical amounts and recurring series (outflows from cash/credit/hsa accounts only)
    hist: dict[str, list[tuple[int, int]]] = defaultdict(list)
    series: dict[str, list] = defaultdict(list)
    for t in txs:
        if t.amount_cents < 0 and accts[t.account_id].account_class not in NON_SPENDING_CLASSES:
            k = merchant_key(t)
            hist[k].append((t.id, -t.amount_cents))
            series[k].append((t.id, t.posted_date, -t.amount_cents))
    recurring = subscription.patterns(series, cfg.subscription_amount_tolerance)

    rules = load_rules(db)
    report = {"total": len(todo), "carried_over": 0, "by_rule": 0, "by_account_context": 0, "jev_failures": 0}
    drafts: list[Draft] = []
    for t in todo:
        d = Draft(t, accts[t.account_id])
        d.ambiguous = is_ambiguous(cfg.ambiguous_merchants, t)
        prior = None
        if t.pending_transaction_id:  # posted version of a charge we already classified while pending
            pt = db.scalar(select(Transaction).where(Transaction.plaid_transaction_id == t.pending_transaction_id))
            prior = current_classification(db, pt.id) if pt else None
        if prior:
            d.done_as = prior
            report["carried_over"] += 1
        elif d.acct.account_class in NON_SPENDING_CLASSES:
            d.flow_type, d.flow_conf = "investment_activity", 1.0
            report["by_account_context"] += 1
        else:
            r = match_rule(rules, t)
            if r:
                report["by_rule"] += 1
                if r.flow_type: d.flow_type, d.flow_conf = r.flow_type, 1.0
                if r.category:
                    d.category, d.category_conf = r.category, 1.0
                    if not d.flow_type: d.flow_type, d.flow_conf = "spending", 1.0
                for k, v in (r.tags or {}).items():
                    d.tags[k] = {"value": v, "conf": 1.0}
                    d.skip_tags.add(k)
                d.ambiguous = False  # explicit user rule overrides always-ask
        drafts.append(d)

    # Layer 1
    l1 = [d for d in drafts if not d.done_as and d.flow_type is None]
    q_flow = {"flow_type": _choice("flow_type", "What kind of money movement is this transaction?", cfg.flow_types)}
    for d, res in zip(l1, jev.ask_many(db, [Request(build_state(d.tx, d.acct), q_flow) for d in l1], use_cache)):
        if res is None:
            report["jev_failures"] += 1; continue
        a = res.answers["flow_type"]
        d.flow_type, d.flow_conf, d.used_jev, d.jev_core, d.jev_model = a["choice"], a["confidence"], True, True, res.model

    # Layer 2 + tags (spending only)
    sp = [d for d in drafts if not d.done_as and d.flow_type == "spending"]
    reqs, plan = [], []
    for d in sp:
        qs: dict = {}
        if d.category is None:
            qs["category"] = _choice("category", "Which spending category does this purchase belong to?", cfg.categories)
        for tag in ("is_travel", "is_reimbursable"):
            if tag not in d.skip_tags:
                qs[tag] = Noul(instructions=TAG_QUESTIONS[tag])
        pattern = recurring.get(d.tx.id)
        if "is_subscription" not in d.skip_tags:
            if pattern:
                qs["is_subscription"] = Noul(instructions=TAG_QUESTIONS["is_subscription"])
            else:
                d.tags["is_subscription"] = {"value": False, "conf": 1.0, "pattern": None}
        qs["unusualness"] = Score(instructions="How unusual is this purchase for this merchant and user?", criteria=UNUSUAL_LEVELS)
        typical = typical_stats(hist.get(merchant_key(d.tx), []), d.tx.id)
        reqs.append(Request(build_state(d.tx, d.acct, typical), qs)); plan.append((d, pattern))
    for (d, pattern), res in zip(plan, jev.ask_many(db, reqs, use_cache)):
        if res is None:
            report["jev_failures"] += 1; d.flow_type = None; continue  # leave unclassified; next run retries
        d.used_jev, d.jev_model = True, res.model
        A = res.answers
        if "category" in A:
            d.category, d.category_conf = A["category"]["choice"], A["category"]["confidence"]
            d.jev_core = True
        for tag in ("is_travel", "is_reimbursable"):
            if tag in A:
                p = A[tag]["noul"]
                d.tags[tag] = {"value": p > 0.5, "conf": noul_confidence(p)}
        if "is_subscription" in A:
            p = A["is_subscription"]["noul"]
            d.tags["is_subscription"] = {"value": p > 0.5 and bool(pattern), "conf": noul_confidence(p), "pattern": pattern}
        d.tags["unusualness"] = {"value": A["unusualness"]["score"], "conf": A["unusualness"]["confidence"]}

    # Route + persist
    for d in drafts:
        if d.done_as:
            p = d.done_as
            db.add(Classification(transaction_id=d.tx.id, flow_type=p.flow_type, flow_type_conf=p.flow_type_conf,
                                  category=p.category, category_conf=p.category_conf, tags=p.tags, source=p.source,
                                  jev_model=p.jev_model, review_status=p.review_status))
            continue
        if d.flow_type is None:
            continue
        confs = [c for c in (d.flow_conf, d.category_conf) if c is not None]
        reimb = bool(d.tags.get("is_reimbursable", {}).get("value"))
        status = route(min(confs), cfg, ambiguous=d.ambiguous and d.used_jev, category=d.category, reimbursable=reimb)
        db.add(Classification(transaction_id=d.tx.id, flow_type=d.flow_type, flow_type_conf=d.flow_conf, category=d.category,
                              category_conf=d.category_conf, tags=d.tags, source="jev" if d.jev_core else "rule",
                              jev_model=d.jev_model, review_status=status))
    db.commit()
    report["jev"] = {"cache_hits": jev.stats.cache_hits, "api_calls": jev.stats.api_calls, "failures": jev.stats.failures,
                     "input_tokens": jev.stats.input_tokens, "output_tokens": jev.stats.output_tokens}
    return report


def distribution(db: Session) -> dict:
    """Summary of CURRENT classifications (latest row per non-removed transaction)."""
    from collections import Counter
    latest: dict[int, Classification] = {}
    for c in db.scalars(select(Classification).order_by(Classification.id)):
        latest[c.transaction_id] = c
    live = {i for i in db.scalars(select(Transaction.id).where(Transaction.removed.is_(False)))}
    rows = [c for i, c in latest.items() if i in live]
    return {"classified": len(rows), "unclassified": len(live) - len(rows),
            "by_status": dict(Counter(c.review_status for c in rows)),
            "by_source": dict(Counter(c.source for c in rows)),
            "by_flow_type": dict(Counter(c.flow_type for c in rows)),
            "by_category": dict(Counter(c.category for c in rows if c.flow_type == "spending"))}
