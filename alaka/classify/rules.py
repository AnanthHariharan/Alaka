import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from alaka.core.models import Rule, Transaction


def load_rules(db: Session) -> list[Rule]:
    # longest pattern first = most specific wins
    return sorted(db.scalars(select(Rule)).all(), key=lambda r: -len(r.merchant_pattern))


def match_rule(rules: list[Rule], t: Transaction) -> Rule | None:
    hay = f"{t.merchant_name or ''} {t.description}".lower()
    for r in rules:
        if r.merchant_pattern.lower() in hay:
            return r
    return None


def is_ambiguous(merchants: list[str], t: Transaction) -> bool:
    hay = f"{t.merchant_name or ''} {t.description}"
    return any(re.search(rf"(?<![A-Za-z]){re.escape(m)}(?![A-Za-z])", hay, re.I) for m in merchants)
