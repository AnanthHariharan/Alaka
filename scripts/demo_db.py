"""Build a throwaway SQLite database for an invented household, for screenshots and demos of the web app.

Every name, account and amount here is made up. Nothing touches Plaid, the keychain or a real database: the script
refuses to write anywhere but a brand-new file.

    uv run python scripts/demo_db.py /tmp/alaka-demo.db
    ALAKA_DATABASE_URL=sqlite:////tmp/alaka-demo.db uv run alaka serve
"""
import random
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from alaka.core import models  # noqa: F401  (registers tables)
from alaka.core import scope
from alaka.core.db import Base
from alaka.core.models import (Account, BalanceSnapshot, Budget, Classification, Item, SyncRun, Transaction, User)

TODAY = date.today()
NOW = datetime.now(timezone.utc).replace(tzinfo=None)  # stored naive UTC, like real sync runs
rng = random.Random(7)  # same household every run

# (merchant, category, typical dollars, times a month)
SPENDING = [
    ("Whole Foods Market", "food_and_drink", 96, 4), ("Trader Joe's", "food_and_drink", 54, 3),
    ("Blue Bottle Coffee", "food_and_drink", 7, 8), ("Osteria Mozza", "food_and_drink", 118, 1),
    ("Shell", "transportation", 48, 2), ("Lyft", "transportation", 19, 3),
    ("PG&E", "housing", 142, 1), ("Comcast Xfinity", "housing", 80, 1),
    ("Netflix", "subscriptions_and_software", 15.49, 1), ("Spotify", "subscriptions_and_software", 11.99, 1),
    ("iCloud+", "subscriptions_and_software", 2.99, 1), ("Equinox", "health_and_wellness", 215, 1),
    ("CVS Pharmacy", "health_and_wellness", 23, 1), ("Uniqlo", "shopping", 64, 1), ("Amazon", "shopping", 38, 3),
    ("AMC Theatres", "entertainment", 31, 1), ("Bookshop.org", "entertainment", 26, 1),
]
RENT = ("Oakwood Property Mgmt", "housing", 2650)
BUDGETS = {"food_and_drink": 900, "transportation": 300, "shopping": 350, "subscriptions_and_software": 60}


def cents(dollars: float) -> int:
    return round(dollars * 100)


def build(path: Path) -> None:
    if path.exists():
        sys.exit(f"{path} already exists. Pick a new file; this script never overwrites anything.")
    eng = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(eng)
    with Session(eng) as db:
        db.add(User(id=1, email="demo@example.com", name="Demo Household"))
        db.commit()
        scope.bind(db, 1)

        bank = Item(plaid_item_id="demo-bank", institution_name="Harbor Federal", access_token_enc=b"demo", status="healthy", last_synced_at=NOW)
        card = Item(plaid_item_id="demo-card", institution_name="Meridian Card", access_token_enc=b"demo", status="healthy", last_synced_at=NOW)
        broker = Item(plaid_item_id="demo-broker", institution_name="Northgate Investments", access_token_enc=b"demo", status="healthy", last_synced_at=NOW)
        db.add_all([bank, card, broker])
        db.flush()
        checking = Account(item_id=bank.id, plaid_account_id="d-chk", name="Everyday Checking", mask="4821", type="depository", subtype="checking", account_class="cash")
        savings = Account(item_id=bank.id, plaid_account_id="d-sav", name="High-Yield Savings", mask="9037", type="depository", subtype="savings", account_class="cash")
        credit = Account(item_id=card.id, plaid_account_id="d-cc", name="Rewards Visa", mask="1166", type="credit", subtype="credit card", account_class="credit")
        brokerage = Account(item_id=broker.id, plaid_account_id="d-brk", name="Brokerage", mask="7702", type="investment", subtype="brokerage", account_class="investment")
        retire = Account(item_id=broker.id, plaid_account_id="d-401k", name="401(k)", mask="3359", type="investment", subtype="401k", account_class="retirement")
        db.add_all([checking, savings, credit, brokerage, retire])
        db.flush()

        n = 0

        def tx(acct: Account, day: date, dollars: float, merchant: str, flow: str, category: str | None, status: str = "auto", reason: str | None = None):
            nonlocal n
            n += 1
            t = Transaction(plaid_transaction_id=f"demo-{n}", account_id=acct.id, posted_date=day, amount_cents=cents(dollars),
                            merchant_name=merchant, description=merchant.upper())
            db.add(t)
            db.flush()
            db.add(Classification(transaction_id=t.id, flow_type=flow, flow_type_conf=.97, category=category, category_conf=.94 if category else None,
                                  tags={}, source="rule", review_status=status, review_reason=reason))

        start = (TODAY.replace(day=1) - timedelta(days=95)).replace(day=1)
        d = start
        while d <= TODAY:
            if d.day in (1, 15):
                tx(checking, d, 4875.00, "Lindqvist & Moreau Payroll", "income", None)
            if d.day == 1:
                tx(checking, d, -RENT[2], RENT[0], "spending", RENT[1])
                tx(checking, d, -600, "Transfer to Savings", "internal_transfer", None)
                tx(savings, d, 600, "Transfer from Checking", "internal_transfer", None)
            d += timedelta(days=1)
        for month_start in sorted({(start + timedelta(days=i)).replace(day=1) for i in range((TODAY - start).days + 1)}):
            last = min(TODAY, (month_start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1))
            span = (last - month_start).days + 1
            for merchant, cat, typical, per_month in SPENDING:
                for _ in range(round(per_month * span / 30 + rng.uniform(-.3, .3))):
                    day = month_start + timedelta(days=rng.randrange(span))
                    tx(credit, day, -round(typical * rng.uniform(.8, 1.2), 2), merchant, "spending", cat)
        # A few things that need a person's judgement, so the Inbox isn't empty.
        tx(checking, TODAY - timedelta(days=2), -140.00, "Zelle to R. Okafor", "spending", "cash_and_p2p", "needs_review", "Person-to-person payment with no clear purpose")
        tx(credit, TODAY - timedelta(days=1), -86.40, "SQ *MARKET HALL", "spending", "other", "needs_review", "Merchant not recognised")

        for acct, now, monthly_growth in [(checking, 6240.18, 0), (savings, 18450.00, 0), (credit, -1382.56, 0),
                                          (brokerage, 48210.77, .009), (retire, 112480.40, .011)]:
            for back in range(11, -1, -1):
                day = TODAY if back == 0 else (TODAY.replace(day=1) - timedelta(days=1)) - timedelta(days=30 * (back - 1))
                if acct.account_class in ("cash", "credit") and back:
                    continue  # cash and card history is derived from transactions
                wobble = 1 + rng.uniform(-.006, .006) if back else 1
                db.add(BalanceSnapshot(account_id=acct.id, date=day, current_cents=cents(now / (1 + monthly_growth) ** back * wobble), source="plaid"))

        db.add_all([Budget(category=c, monthly_cents=cents(v)) for c, v in BUDGETS.items()])
        db.add(SyncRun(trigger="schedule", started_at=NOW - timedelta(hours=3, minutes=1), finished_at=NOW - timedelta(hours=3), status="ok", report={}))
        db.commit()
    print(f"Demo household written to {path}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    build(Path(sys.argv[1]).expanduser().resolve())
