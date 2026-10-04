"""Recurring-charge pattern detection (used for the is_subscription tag and the Subscriptions page)."""
import statistics
from collections import defaultdict
from datetime import date

BANDS = {"weekly": (6, 8), "monthly": (27, 33), "yearly": (360, 370)}


def detect(occurrences: list[tuple[int, date, int]], tol: float = 0.10) -> tuple[str, set[int]] | None:
    """occurrences = [(txn_id, date, abs_cents)] for ONE merchant.
    Returns (cadence, ids of the in-tolerance charges) or None."""
    if len(occurrences) < 2:
        return None
    med = statistics.median(c for _, _, c in occurrences)
    ok = sorted((d, i) for i, d, c in occurrences if med and abs(c - med) <= tol * med)
    if len(ok) < 2:
        return None
    gaps = [(b[0] - a[0]).days for a, b in zip(ok, ok[1:])]
    for cadence, (lo, hi) in BANDS.items():
        hits = sum(lo <= g <= hi for g in gaps)
        need = 1 if cadence == "yearly" else 2  # weekly/monthly need >=3 charges (2 gaps)
        if hits >= need and hits / len(gaps) >= 0.75:
            return cadence, {i for _, i in ok}
    return None


def patterns(by_merchant: dict[str, list[tuple[int, date, int]]], tol: float = 0.10) -> dict[int, str]:
    """-> {txn_id: cadence} for every transaction that belongs to a detected recurring series."""
    out: dict[int, str] = {}
    for occ in by_merchant.values():
        r = detect(occ, tol)
        if r:
            out |= {i: r[0] for i in r[1]}
    return out
