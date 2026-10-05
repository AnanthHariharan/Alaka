"""The suite must never touch real data or real services. These are the canaries: if any fails, STOP and fix isolation."""
import os
from pathlib import Path

import pytest

from alaka.api import deps
from alaka.core import secrets
from alaka.core.config import ROOT, load_config
from alaka.core.db import make_engine


def test_default_database_is_a_private_temp_file_never_the_real_one():
    url = load_config().resolved_database_url()
    assert str(ROOT / "data") not in url, url
    assert "pytest" in url or "tmp" in url, url


def test_no_real_keychain_secrets_are_visible():
    for name in secrets.ALL_KEYS:
        assert secrets.get(name) is None, f"{name} leaked into the test environment"


def test_the_app_engine_points_at_the_temp_database():
    assert str(ROOT / "data") not in str(deps.get_engine().url)


def test_opening_the_real_database_from_a_test_is_refused():
    real = f"sqlite:///{ROOT / 'data' / 'alaka.db'}"
    with pytest.raises(RuntimeError, match="real database"):
        make_engine(real)


def test_environment_is_not_production_and_has_no_hosting_urls():
    assert os.environ.get("ALAKA_ENV", "local") != "production"
    assert os.environ.get("DATABASE_URL") is None and os.environ.get("POSTGRES_URL") is None


def test_each_test_gets_a_fresh_cached_engine():
    first = deps.get_engine()
    deps._engine = None
    assert deps.get_engine() is not first
