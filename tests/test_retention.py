from datetime import date, timedelta

from typer.testing import CliRunner

from alaka.core.retention import parse_backup_date, select_deletions

TODAY = date(2026, 10, 5)


def names(days):
    return [f"alaka-{(TODAY - timedelta(days=d)).isoformat()}.age" for d in days]


def test_parse_backup_date():
    assert parse_backup_date("alaka-2026-10-05.age") == date(2026, 10, 5)
    for bad in ["notes.txt", "alaka-2026-13-40.age", "alaka-2026-10-05.age.bak", "x/alaka-2026-10-05.age"]:
        assert parse_backup_date(bad) is None


def test_keeps_30_days_of_dailies_and_nothing_is_deleted_early():
    assert select_deletions(names(range(0, 30)), TODAY) == []


def test_keeps_the_first_backup_of_each_of_the_last_12_months_and_deletes_the_rest():
    old = [f"alaka-2026-{m:02d}-{d:02d}.age" for m in (3, 4) for d in (1, 2, 15)]
    got = select_deletions(old + names(range(0, 5)), TODAY)
    assert "alaka-2026-03-01.age" not in got and "alaka-2026-04-01.age" not in got        # monthly keepers
    assert set(got) == {"alaka-2026-03-02.age", "alaka-2026-03-15.age", "alaka-2026-04-02.age", "alaka-2026-04-15.age"}


def test_drops_monthlies_older_than_twelve_months():
    ancient = ["alaka-2025-01-01.age", "alaka-2025-09-01.age", "alaka-2025-11-01.age"]
    got = select_deletions(ancient + names(range(0, 5)), TODAY)
    assert "alaka-2025-01-01.age" in got and "alaka-2025-09-01.age" in got          # > 12 months back
    assert "alaka-2025-11-01.age" not in got                                         # still inside the 12-month window


def test_never_touches_files_it_does_not_recognise():
    got = select_deletions(["README.txt", "alaka-latest.age", "manual-copy.age"] + names([100, 101]), TODAY)
    assert all(g.startswith("alaka-2026") for g in got)


def test_newest_backup_and_a_minimum_of_three_are_always_kept():
    assert select_deletions(names([400]), TODAY) == []                                # a single old backup is the only one: keep it
    few = names([400, 401, 402])
    assert select_deletions(few, TODAY) == []                                         # never reduce below 3 backups
    four = names([400, 401, 402, 403])
    assert len(select_deletions(four, TODAY)) <= 1


def test_idempotent_and_input_order_independent():
    pool = names(range(0, 200, 3))
    first = select_deletions(pool, TODAY)
    assert select_deletions(list(reversed(pool)), TODAY) == first
    assert select_deletions([n for n in pool if n not in first], TODAY) == []


def test_empty_input():
    assert select_deletions([], TODAY) == []


def test_cli_prints_only_names_to_delete():
    from alaka.cli import app
    out = CliRunner().invoke(app, ["backup", "prune-list", "--today", "2026-10-05"], input="\n".join(names([0, 1, 400, 401, 402, 403, 404])) + "\n")
    assert out.exit_code == 0
    lines = out.output.split()
    assert lines and all(l.startswith("alaka-") for l in lines) and names([0])[0] not in lines


def test_freshness_check():
    from tests.conftest import fresh_engine as make
    fresh_engine = make()
    from datetime import datetime, timedelta

    from sqlalchemy.orm import Session

    from alaka.core.freshness import check_fresh
    from alaka.core.models import SyncRun

    now = datetime(2026, 10, 6, 12, 0)
    ok, msg = check_fresh(fresh_engine, 36, now)
    assert not ok and "ever been" in msg                                                          # empty database is stale
    with Session(fresh_engine) as s:
        s.add(SyncRun(trigger="cron", started_at=now - timedelta(hours=60), finished_at=now - timedelta(hours=60), status="ok"))
        s.add(SyncRun(trigger="cron", started_at=now - timedelta(hours=2), finished_at=now - timedelta(hours=2), status="failed"))
        s.commit()
    ok, msg = check_fresh(fresh_engine, 36, now)
    assert not ok and "60.0h" in msg                                                          # a failed run does not count
    with Session(fresh_engine) as s:
        s.add(SyncRun(trigger="cron", started_at=now - timedelta(hours=20), finished_at=now - timedelta(hours=20), status="partial"))
        s.commit()
    assert check_fresh(fresh_engine, 36, now)[0]
