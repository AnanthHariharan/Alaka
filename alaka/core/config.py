from datetime import date
from functools import lru_cache
from pathlib import Path

import os

import yaml
from pydantic import BaseModel, model_validator

ROOT = Path(__file__).resolve().parents[2]


class Thresholds(BaseModel):
    auto: float = 0.9
    review: float = 0.6


class Config(BaseModel):
    env: str = "local"  # local | production (from ALAKA_ENV)
    plaid_redirect_uri: str | None = None  # needed in production for OAuth banks; unset locally
    allowed_origins: list[str] = []  # browser origins allowed to make state-changing requests (production)
    rate_limit_per_minute: int = 120
    auth: str = "dev"  # dev: the person comes from ALAKA_USER_EMAIL (or the only user); supabase: Google sign-in, required on /api
    supabase_url: str | None = None  # https://<project>.supabase.co ; the issuer and key source for sign-in passes
    plaid_env: str = "sandbox"
    data_start_date: date = date(2026, 1, 1)
    database_url: str = "sqlite:///data/alaka.db"
    jev_model: str = "jev-latest"
    jev_concurrency: int = 8
    agent_model: str = "claude-opus-5-5"  # the assistant (alaka/agent)
    agent_effort: str = "medium"  # low | medium | high: how hard it thinks per answer (cost and speed)
    thresholds: Thresholds = Thresholds()
    match_window_days: int = 5
    refund_window_days: int = 90
    subscription_amount_tolerance: float = 0.10
    ambiguous_merchants: list[str] = []
    employer_names: list[str] = []
    reimbursement_patterns: list[str] = []
    categories: dict[str, str] = {}
    flow_types: dict[str, str] = {}

    @model_validator(mode="after")
    def _auth_is_coherent(self):
        if self.auth not in ("dev", "supabase"):
            raise ValueError(f"auth must be 'dev' or 'supabase', not {self.auth!r}")
        if self.auth == "supabase" and not (self.supabase_url or "").startswith("https://"):
            raise ValueError("auth=supabase needs SUPABASE_URL (https://<project>.supabase.co)")
        return self

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    def resolved_database_url(self) -> str:
        url = self.database_url
        if url.startswith("sqlite:///") and not url.startswith("sqlite:////"):
            return "sqlite:///" + str(ROOT / url.removeprefix("sqlite:///"))
        return url


@lru_cache
def load_config(path: Path | None = None) -> Config:
    p = path or ROOT / "config.yaml"
    data = yaml.safe_load(p.read_text()) or {}
    env = os.environ.get("ALAKA_ENV", "local").lower()
    data["env"] = env
    # Hosting providers inject DATABASE_URL / POSTGRES_URL. Only trusted in production: a stray variable in a
    # developer's shell must never redirect local runs to another database.
    db_vars = ["ALAKA_DATABASE_URL"] + (["DATABASE_URL", "POSTGRES_URL"] if env == "production" else [])
    for name in db_vars:
        if os.environ.get(name):
            data["database_url"] = os.environ[name]
            break
    if os.environ.get("ALAKA_PLAID_ENV"):
        data["plaid_env"] = os.environ["ALAKA_PLAID_ENV"]
    if os.environ.get("ALAKA_PLAID_REDIRECT_URI"):
        data["plaid_redirect_uri"] = os.environ["ALAKA_PLAID_REDIRECT_URI"]
    if os.environ.get("ALAKA_ALLOWED_ORIGINS"):
        data["allowed_origins"] = [o.strip() for o in os.environ["ALAKA_ALLOWED_ORIGINS"].split(",") if o.strip()]
    if os.environ.get("ALAKA_AUTH"):
        data["auth"] = os.environ["ALAKA_AUTH"].strip().lower()
    if os.environ.get("SUPABASE_URL"):
        data["supabase_url"] = os.environ["SUPABASE_URL"].strip().rstrip("/")
    if os.environ.get("ALAKA_RATE_LIMIT_PER_MINUTE"):
        data["rate_limit_per_minute"] = int(os.environ["ALAKA_RATE_LIMIT_PER_MINUTE"])
    return Config(**data)
