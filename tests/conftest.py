"""Shared test database. SQLite in memory by default; set ALAKA_TEST_DATABASE_URL (a Postgres URL) to run the
same suite against a real Postgres. The target database is wiped and recreated for every test, so point it at a
scratch database only."""
import os

import keyring
import pytest
from keyring.backend import KeyringBackend
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool, StaticPool

from alaka.core import models  # noqa: F401  (registers tables)
from alaka.core import secrets
from alaka.core.config import load_config
from alaka.core.db import Base


def fresh_engine(seed_user: bool = True):
    url = os.environ.get("ALAKA_TEST_DATABASE_URL")
    if url:
        eng = create_engine(url, poolclass=NullPool)  # no lingering connections between tests
        with eng.begin() as c:  # earlier tests leave sessions open (idle in transaction); they would block DROP TABLE
            c.execute(text("select pg_terminate_backend(pid) from pg_stat_activity "
                           "where datname = current_database() and pid <> pg_backend_pid()"))
        Base.metadata.drop_all(eng)
    else:
        eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    if not seed_user:  # a target for the copy and restore tools, which refuse anything that already has data
        return eng
    with eng.begin() as c:  # user 1 exists in every test database, like Ananth does after the migration
        c.execute(text("insert into users (id, email, name) values (1, 'one@example.test', 'Test One')"))
        if eng.dialect.name == "postgresql":
            c.execute(text("select setval(pg_get_serial_sequence('users', 'id'), 1)"))
    return eng


class _IsolatedKeyring(KeyringBackend):
    """An empty in-memory keychain: tests can never read (or write) the developer's real secrets."""
    priority = 1

    def __init__(self):
        super().__init__()
        self.store: dict = {}

    def get_password(self, service, username): return self.store.get((service, username))
    def set_password(self, service, username, password): self.store[(service, username)] = password
    def delete_password(self, service, username): self.store.pop((service, username), None)


@pytest.fixture(autouse=True)
def default_test_user(request):
    """Most tests are about one person's data and just open a session. Give a session that was never bound to anyone
    user 1, so they don't each have to. Production has no such default: an unbound session raises ScopeError.
    A test that wants to see that (or to act as someone else) sets session.info["owner_id"] itself, even to None."""
    from sqlalchemy import event
    from sqlalchemy.orm import Session

    if request.node.get_closest_marker("no_default_user"):   # for tools that must work with no person at all
        yield
        return

    def bind_default(session, *_):
        session.info.setdefault("owner_id", 1)

    def on_execute(state):
        bind_default(state.session)

    event.listen(Session, "do_orm_execute", on_execute, insert=True)
    event.listen(Session, "before_flush", bind_default, insert=True)
    yield
    event.remove(Session, "do_orm_execute", on_execute)
    event.remove(Session, "before_flush", bind_default)


@pytest.fixture(autouse=True)
def hermetic(monkeypatch, tmp_path):
    """Every test: a private temp database, an empty fake keychain, no secrets or hosting variables in the environment,
    and no cached engine or config from a previous test. A test that wants more must set it up explicitly."""
    from alaka.api import deps

    for name in secrets.ALL_KEYS + ["DATABASE_URL", "POSTGRES_URL", "ALAKA_ENV", "ALAKA_PLAID_ENV", "ALAKA_PLAID_REDIRECT_URI",
                                    "ALAKA_ALLOWED_ORIGINS", "ALAKA_RATE_LIMIT_PER_MINUTE", "ALAKA_BACKUP_RECIPIENT", "ALAKA_TARGET_FERNET_KEY"]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ALAKA_DATABASE_URL", f"sqlite:///{tmp_path / 'pytest-app.db'}")
    keyring.set_keyring(_IsolatedKeyring())
    load_config.cache_clear()
    deps._engine = None
    yield
    deps._engine = None
    load_config.cache_clear()
