"""Match related transactions (brief section 6) and override Layer 1 where a match is found.

Run order: card payments -> transfers -> refunds -> reimbursements -> leftovers to review.
Safe to re-run: unconfirmed links are rebuilt every run; classification rows written here have source="match"
and are reverted to the previous (rules/Jev) answer if a match disappears. Anything the user has confirmed
(a `user` / `confirmed` classification, or a confirmed link) is never touched.

Sign convention: negative = money out, positive = money in (core/money.py).
"""
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from difflib import SequenceMatcher

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from alaka.classify.pipeline import current_classification
from alaka.core.config import Config
from alaka.core.models import Account, Classification, InvestmentTransaction, Link, Transaction

PAYMENT_WORDS = re.compile(r"payment|autopay|thank you|epay|e-payment|crcardpmt|card ending", re.I)
CASHBACK_WORDS = re.compile(r"cash ?back|redeem|statement credit|rewards?", re.I)
TRANSFER_CATS = ("TRANSFER_IN", "TRANSFER_OUT")
CARD_PAY_CAT = "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT"
STRIP_PREFIX = re.compile(r"^(aplpay|apl pay|sq \*|tst\*|pp\*|paypal \*|google \*)", re.I)


@dataclass
class Override:
    flow_type: str
    status: str
    reason: str
    category: str | None = None  # set for refunds: the original charge's category


def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z]", "", STRIP_PREFIX.sub("", (s or "").lower()))


def name_similarity(a: Transaction, b: Transaction) -> float:
    best = 0.0
    for x in (_norm(a.merchant_name), _norm(a.description)):
        for y in (_norm(b.merchant_name), _norm(b.description)):
            if not x or not y:
                continue
            if len(min(x, y, key=len)) >= 4 and (x in y or y in x):
                return 1.0
            best = max(best, SequenceMatcher(None, x, y).ratio())
    return best


def _plaid_transferish(t: Transaction) -> bool:
    return (t.plaid_category_primary or "").startswith(TRANSFER_CATS) or t.plaid_category_detailed == CARD_PAY_CAT


class Matcher:
    def __init__(self, db: Session, cfg: Config):
        self.db, self.cfg = db, cfg
        self.accts = {a.id: a for a in db.scalars(select(Account))}
        self.window = timedelta(days=cfg.match_window_days)
        self.overrides: dict[int, Override] = {}
        self.links: list[Link] = []
        self.report: dict = {}
        txs = db.scalars(select(Transaction).where(Transaction.removed.is_(False), Transaction.pending.is_(False))
                         .order_by(Transaction.posted_date, Transaction.id)).all()
        # base = latest non-"match" classification (what rules/Jev/user said)
        self.base: dict[int, Classification] = {}
        for c in db.scalars(select(Classification).order_by(Classification.id)):
            if c.source != "match":
                self.base[c.transaction_id] = c
        self.user_final = {tid for tid, c in self.base.items() if c.source == "user" or c.review_status == "confirmed"}
        self.confirmed_links = db.scalars(select(Link).where(Link.confirmed.is_(True))).all()
        locked = {l.from_transaction_id for l in self.confirmed_links} | {l.to_transaction_id for l in self.confirmed_links if l.to_transaction_id}
        self.all = [t for t in txs if t.id in self.base]  # includes user-confirmed: they can still be refund originals
        self.txs = [t for t in self.all if t.id not in self.user_final and t.id not in locked]
        self.used: set[int] = set()
        self.used_inv: set[int] = {l.to_investment_transaction_id for l in self.confirmed_links if l.to_investment_transaction_id}

    # ------------------------------------------------------------ helpers
    def cls(self, t) -> str:
        return self.accts[t.account_id].account_class

    def flow(self, t) -> str | None:
        return self.base[t.id].flow_type

    def _pairs(self, outs, ins):
        """Same absolute amount within the window, closest dates first (greedy one-to-one)."""
        by_amt = defaultdict(list)
        for i in ins:
            by_amt[i.amount_cents].append(i)
        cand = []
        for o in outs:
            for i in by_amt.get(-o.amount_cents, []):
                if o.account_id != i.account_id and abs(o.posted_date - i.posted_date) <= self.window:
                    cand.append((abs((o.posted_date - i.posted_date).days), o.id, i.id, o, i))
        for _, _, _, o, i in sorted(cand, key=lambda c: c[:3]):
            if o.id not in self.used and i.id not in self.used:
                yield o, i

    def _link(self, kind, a, b, note=None, inv=None):
        self.links.append(Link(kind=kind, from_transaction_id=a.id, to_transaction_id=b.id if b else None,
                               to_investment_transaction_id=inv.id if inv else None, note=note))
        self.used.add(a.id)
        if b: self.used.add(b.id)
        if inv: self.used_inv.add(inv.id)

    # ------------------------------------------------------------ card payments
    def _card_signal(self, t) -> bool:
        return (t.plaid_category_detailed == CARD_PAY_CAT or _plaid_transferish(t) or bool(PAYMENT_WORDS.search(t.description))
                or self.flow(t) in ("credit_card_payment", "internal_transfer"))

    def card_payments(self):
        outs = [t for t in self.txs if t.amount_cents < 0 and self.cls(t) in ("cash", "hsa") and self._card_signal(t)]
        ins = [t for t in self.txs if t.amount_cents > 0 and self.cls(t) == "credit" and self._card_signal(t)]
        n = 0
        for o, i in self._pairs(outs, ins):
            self._link("card_payment", o, i)
            for t, side in ((o, "payment out of checking"), (i, "payment received on card")):
                self.overrides[t.id] = Override("credit_card_payment", "auto", f"Card payment matched ({side}), same amount within {self.cfg.match_window_days} days")
            n += 1
        self.report["card_payments_matched"] = n

    # ------------------------------------------------------------ transfers
    def transfers(self):
        eligible = lambda t: self.cls(t) in ("cash", "hsa") and (self._plaid_or_jev_transfer(t))
        outs = [t for t in self.txs if t.amount_cents < 0 and eligible(t)]
        ins = [t for t in self.txs if t.amount_cents > 0 and eligible(t)]
        n = 0
        for o, i in self._pairs(outs, ins):
            self._link("transfer", o, i)
            for t in (o, i):
                self.overrides[t.id] = Override("internal_transfer", "auto", f"Transfer matched between own accounts within {self.cfg.match_window_days} days")
            n += 1
        # Schwab-style counterpart: the other side exists only as an investment transaction
        inv = [x for x in self.db.scalars(select(InvestmentTransaction)) if x.type == "transfer" or (x.type == "cash" and x.subtype in ("contribution", "deposit", "withdrawal"))]
        m = 0
        for o in [t for t in outs + ins if t.id not in self.used]:
            best = None
            for x in inv:
                if x.id in self.used_inv or x.account_id == o.account_id or x.amount_cents != -o.amount_cents:
                    continue
                gap = abs((x.date - o.posted_date).days)
                if gap <= self.window.days and (best is None or gap < best[0]):
                    best = (gap, x)
            if best:
                self._link("transfer", o, None, inv=best[1], note="counterpart is a Schwab investment transaction")
                self.overrides[o.id] = Override("internal_transfer", "auto", "Transfer matched to an investment-account deposit/withdrawal")
                m += 1
        self.report["transfers_matched"] = n
        self.report["transfers_matched_to_investment_account"] = m

    def _plaid_or_jev_transfer(self, t) -> bool:
        return _plaid_transferish(t) or self.flow(t) in ("internal_transfer", "credit_card_payment", "investment_activity") \
            or bool(re.search(r"schwab|wealthfront|transfer|moneylink", t.description, re.I))

    # ------------------------------------------------------------ refunds
    def refunds(self):
        charges = [t for t in self.all if t.amount_cents < 0 and self.flow(t) == "spending"]
        refunded: dict[int, int] = defaultdict(int)  # already-confirmed refunds count against the original
        amt = {t.id: t.amount_cents for t in self.all}
        for l in self.confirmed_links:
            if l.kind == "refund" and l.to_transaction_id:
                refunded[l.to_transaction_id] += amt.get(l.from_transaction_id, 0)
        window = timedelta(days=self.cfg.refund_window_days)
        n = unmatched = 0
        cands = [t for t in self.txs if t.amount_cents > 0 and self.id_not_used(t) and (
            self.flow(t) == "refund" or (self.cls(t) == "credit" and CASHBACK_WORDS.search(t.description)
                                         and self.flow(t) in ("income", "refund")))]
        for r in sorted(cands, key=lambda t: t.posted_date):
            cashback = bool(CASHBACK_WORDS.search(r.description)) and self.flow(r) != "refund"
            best, n_cand = None, 0
            for c in charges:
                left = -c.amount_cents - refunded[c.id]
                gap = (r.posted_date - c.posted_date).days
                if left < r.amount_cents or not (0 <= gap <= self.cfg.refund_window_days):
                    continue
                if cashback:  # rewards redemption: exact same amount, same card, within 10 days
                    if c.account_id != r.account_id or -c.amount_cents != r.amount_cents or gap > 10:
                        continue
                    score = 1.0
                else:
                    score = name_similarity(r, c)
                    if score < 0.6:
                        continue
                n_cand += 1
                key = (-c.amount_cents == r.amount_cents, score, c.account_id == r.account_id, -gap)
                if best is None or key > best[0]:
                    best = (key, c)
            if best:
                (_, score, same_acct, _), c = best
                refunded[c.id] += r.amount_cents
                self._link("refund", r, c, note=f"merchant similarity {score:.2f}")
                exact = -c.amount_cents == r.amount_cents
                certain = score >= 0.85 and same_acct and (exact or n_cand == 1)
                cat = self.base[c.id].category
                why = "" if certain else (" - several possible original charges, please confirm" if n_cand > 1 and not exact else " - please confirm")
                self.overrides[r.id] = Override("refund", "auto" if certain else "flagged",
                                                f"Refund linked to charge on {c.posted_date} ({c.merchant_name or c.description[:30]}){why}", cat)
                n += 1
            else:
                unmatched += 1
                self.overrides[r.id] = Override(self.flow(r), "needs_review",
                                                "Rewards/cash-back credit with no matching charge" if cashback else
                                                "Refund with no original charge found within 90 days (may predate the data or be a different merchant name)")
        self.report["refunds_linked"], self.report["refunds_unmatched"] = n, unmatched

    def id_not_used(self, t) -> bool:
        return t.id not in self.used

    # ------------------------------------------------------------ reimbursements
    def reimbursements(self):
        pats = [p.lower() for p in self.cfg.reimbursement_patterns]
        emps = [e.lower() for e in self.cfg.employer_names]
        n_total = n_linked = 0
        for t in self.txs:
            d = t.description.lower()
            if t.amount_cents <= 0 or not any(p in d for p in pats):
                continue
            n_total += 1
            trusted = any(e in d for e in emps)
            tagged = [x for x in self.txs if x.amount_cents < 0 and self.flow(x) == "spending"
                      and self.base[x.id].tags.get("is_reimbursable", {}).get("value") is True
                      and timedelta(0) <= t.posted_date - x.posted_date <= timedelta(days=90)]
            hit = _subset_sum(tagged, t.amount_cents)
            if hit:
                for x in hit:
                    self._link("reimbursement", t, x)
                n_linked += 1
                status, reason = ("auto" if trusted else "flagged"), f"Reimbursement matched exactly to {len(hit)} tagged expense(s)"
            else:
                self.used.add(t.id)
                status = "needs_review"
                reason = ("No reimbursable-tagged expenses add up to this amount. Run `alaka reimbursements` to see candidates and link them."
                          if trusted else "Matches the reimbursement pattern but not an employer name; confirm it, then link the expenses it covered.")
            self.overrides[t.id] = Override("reimbursement", status, reason)
        self.report["reimbursements_seen"], self.report["reimbursements_linked_to_expenses"] = n_total, n_linked

    # ------------------------------------------------------------ leftovers
    def leftovers(self):
        flagged = 0
        for t in self.txs:
            if t.id in self.used or t.id in self.overrides:
                continue
            b = self.base[t.id]
            looks = b.flow_type in ("internal_transfer", "credit_card_payment") or _plaid_transferish(t)
            if not looks:
                continue
            reason = ("Looks like a transfer or card payment but no matching counterpart was found within "
                      f"{self.cfg.match_window_days} days (the other account may not be linked)")
            flow = b.flow_type or "spending"
            if self.cls(t) == "credit" and t.amount_cents > 0 and (t.plaid_category_detailed == CARD_PAY_CAT or PAYMENT_WORDS.search(t.description)):
                flow = "credit_card_payment"  # a payment credit on a card is never income
                reason = "Payment credit on a card with no matching outflow in a linked account (paid from an unlinked account?)"
            self.overrides[t.id] = Override(flow, "needs_review", reason, b.category if flow == b.flow_type else None)
            flagged += 1
        self.report["unmatched_transfer_like_sent_to_review"] = flagged

    # ------------------------------------------------------------ apply
    def apply(self) -> dict:
        db = self.db
        db.execute(delete(Link).where(Link.confirmed.is_(False)))
        db.add_all(self.links)
        written = reverted = 0
        touched = set(self.overrides) | {t.id for t in self.txs}
        for tid in touched:
            cur = current_classification(db, tid)
            if not cur or tid in self.user_final:
                continue
            b, ov = self.base[tid], self.overrides.get(tid)
            if ov is None:
                if cur.source == "match":  # the match is gone: restore what rules/Jev said
                    db.add(_copy(b)); reverted += 1
                continue
            category = ov.category if ov.category is not None else (b.category if ov.flow_type == b.flow_type else None)
            want = dict(flow_type=ov.flow_type, review_status=ov.status, review_reason=ov.reason, category=category)
            if all(getattr(cur, k) == v for k, v in want.items()) and cur.source == "match":
                continue
            row = _copy(b)
            row.source = "match"
            row.flow_type_conf = 1.0 if ov.status == "auto" else b.flow_type_conf
            for k, v in want.items():
                setattr(row, k, v)
            row.tags = b.tags if ov.flow_type == "spending" else {}  # only spending carries tags
            db.add(row); written += 1
        db.commit()
        self.report |= {"classification_rows_written": written, "reverted": reverted, "links": len(self.links)}
        return self.report


def _copy(c: Classification) -> Classification:
    return Classification(transaction_id=c.transaction_id, flow_type=c.flow_type, flow_type_conf=c.flow_type_conf,
                          category=c.category, category_conf=c.category_conf, tags=c.tags, source=c.source,
                          jev_model=c.jev_model, review_status=c.review_status, review_reason=c.review_reason)


def _subset_sum(items: list[Transaction], target: int, max_items: int = 40, node_cap: int = 200_000) -> list[Transaction] | None:
    """Exact-sum subset of expenses (absolute cents). Returns None unless the answer is UNIQUE among the
    candidates (an ambiguous answer is worse than none: the user resolves it)."""
    items = sorted(items[:max_items], key=lambda t: t.amount_cents)  # largest expense first
    vals = [-t.amount_cents for t in items]
    suffix = [0] * (len(vals) + 1)
    for i in range(len(vals) - 1, -1, -1):
        suffix[i] = suffix[i + 1] + vals[i]
    sols: list[list[int]] = []
    nodes = 0

    def rec(i, remaining, chosen):
        nonlocal nodes
        nodes += 1
        if len(sols) > 1 or nodes > node_cap:
            return
        if remaining == 0:
            sols.append(chosen[:]); return
        if i == len(vals) or remaining < 0 or remaining > suffix[i]:
            return
        chosen.append(i); rec(i + 1, remaining - vals[i], chosen); chosen.pop()
        rec(i + 1, remaining, chosen)

    rec(0, target, [])
    return [items[i] for i in sols[0]] if len(sols) == 1 and nodes <= node_cap else None


def reimbursement_candidates(db: Session, reimb: Transaction, limit: int = 8, max_items: int = 3) -> list[list[Transaction]]:
    """Possible expense sets (<= max_items, within 90 days before) that add up exactly to a reimbursement.
    Travel/transport spending first. For the user to choose from; never auto-applied."""
    from itertools import combinations
    pool = expense_pool(db, reimb)[:80]
    out = []
    for k in range(1, max_items + 1):
        for cmb in combinations(pool, k):
            if sum(-t.amount_cents for t in cmb) == reimb.amount_cents:
                out.append(list(cmb))
                if len(out) >= limit:
                    return out
    return out


def expense_pool(db: Session, reimb: Transaction, days: int = 90) -> list[Transaction]:
    """Spending that a reimbursement could have covered (prior `days`, no larger than it), travel/transport first."""
    accts = {a.id: a for a in db.scalars(select(Account))}
    pool = []
    for t in db.scalars(select(Transaction).where(Transaction.removed.is_(False), Transaction.pending.is_(False), Transaction.amount_cents < 0)):
        c = current_classification(db, t.id)
        if c and c.flow_type == "spending" and accts[t.account_id].account_class in ("credit", "cash") \
                and timedelta(0) <= reimb.posted_date - t.posted_date <= timedelta(days=days) and -t.amount_cents <= reimb.amount_cents:
            pool.append((c.category in ("travel", "transportation") or bool(c.tags.get("is_travel", {}).get("value")), t))
    pool.sort(key=lambda x: (not x[0], -x[1].amount_cents))
    return [t for _, t in pool]


def run_matching(db: Session, cfg: Config) -> dict:
    m = Matcher(db, cfg)
    m.card_payments(); m.transfers(); m.refunds(); m.reimbursements(); m.leftovers()
    return m.apply()
