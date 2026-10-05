import pytest

from alaka.core.config import load_config


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in ["ALAKA_ENV", "ALAKA_DATABASE_URL", "DATABASE_URL", "POSTGRES_URL", "ALAKA_PLAID_ENV", "ALAKA_PLAID_REDIRECT_URI",
              "ALAKA_ALLOWED_ORIGINS", "ALAKA_RATE_LIMIT_PER_MINUTE"]:
        monkeypatch.delenv(k, raising=False)
    load_config.cache_clear()
    yield
    load_config.cache_clear()


def test_defaults_are_local():
    c = load_config()
    assert c.env == "local" and c.plaid_redirect_uri is None and c.allowed_origins == []
    assert c.database_url.startswith("sqlite")


def test_generic_database_url_is_ignored_locally(monkeypatch):
    """A stray DATABASE_URL in a developer's shell must never redirect local runs to some other database."""
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@somewhere/prod")
    assert load_config().database_url.startswith("sqlite")


def test_production_reads_hosting_provider_variables(monkeypatch):
    monkeypatch.setenv("ALAKA_ENV", "production")
    monkeypatch.setenv("POSTGRES_URL", "postgres://u:p@h/db")
    assert load_config().database_url == "postgres://u:p@h/db"
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@pooled/db")
    load_config.cache_clear()
    assert load_config().database_url == "postgres://u:p@pooled/db"       # DATABASE_URL beats POSTGRES_URL
    monkeypatch.setenv("ALAKA_DATABASE_URL", "postgres://explicit")
    load_config.cache_clear()
    assert load_config().database_url == "postgres://explicit"             # the explicit one beats both


def test_explicit_alaka_variables_work_everywhere(monkeypatch):
    monkeypatch.setenv("ALAKA_DATABASE_URL", "sqlite:///other.db")
    monkeypatch.setenv("ALAKA_PLAID_ENV", "sandbox")
    monkeypatch.setenv("ALAKA_PLAID_REDIRECT_URI", "https://alaka.hariharan.uk/oauth-return")
    monkeypatch.setenv("ALAKA_ALLOWED_ORIGINS", "https://alaka.hariharan.uk, https://alaka-staging.hariharan.uk")
    monkeypatch.setenv("ALAKA_RATE_LIMIT_PER_MINUTE", "30")
    c = load_config()
    assert (c.database_url, c.plaid_env, c.plaid_redirect_uri) == ("sqlite:///other.db", "sandbox", "https://alaka.hariharan.uk/oauth-return")
    assert c.allowed_origins == ["https://alaka.hariharan.uk", "https://alaka-staging.hariharan.uk"] and c.rate_limit_per_minute == 30


def test_production_flag(monkeypatch):
    monkeypatch.setenv("ALAKA_ENV", "Production")
    assert load_config().env == "production" and load_config().is_production
