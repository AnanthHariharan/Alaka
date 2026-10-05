"""Which backups to delete. Policy: keep every backup from the last 30 days, plus the FIRST backup of each of the last
12 calendar months. Files that do not look like `alaka-YYYY-MM-DD.age` are never touched, the newest backup is never
deleted, and the count never drops below 3."""
import re
from datetime import date, timedelta

_NAME = re.compile(r"^alaka-(\d{4})-(\d{2})-(\d{2})\.age$")
DAILY_DAYS = 30
MONTHLY_MONTHS = 12
MIN_KEEP = 3


def parse_backup_date(name: str) -> date | None:
    m = _NAME.match(name)
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def _months_back(today: date, n: int) -> date:
    y, m = today.year, today.month - n
    while m <= 0:
        y, m = y - 1, m + 12
    return date(y, m, 1)


def select_deletions(names: list[str], today: date) -> list[str]:
    dated = sorted(((d, n) for n in names if (d := parse_backup_date(n)) is not None))
    if len(dated) <= MIN_KEEP:
        return []
    keep: set[str] = {dated[-1][1]}                                       # the newest is sacred
    cutoff = today - timedelta(days=DAILY_DAYS)
    keep |= {n for d, n in dated if d > cutoff}                           # all recent dailies
    window_start = _months_back(today, MONTHLY_MONTHS - 1)                # the last 12 calendar months, this one included
    first_of_month: dict[tuple[int, int], str] = {}
    for d, n in dated:
        if d >= window_start:
            first_of_month.setdefault((d.year, d.month), n)
    keep |= set(first_of_month.values())
    doomed = [n for _, n in dated if n not in keep]
    # Never go below MIN_KEEP: spare the newest of the doomed ones if needed.
    while doomed and len(dated) - len(doomed) < MIN_KEEP:
        doomed.pop()
    return sorted(doomed)
