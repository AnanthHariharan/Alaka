from datetime import date
from functools import lru_cache
from pathlib import Path

import os

import yaml
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[2]


class Thresholds(BaseModel):
    auto: float = 0.9
    review: float = 0.6


class Config(BaseModel):
    plaid_env: str = "sandbox"
    data_start_date: date = date(2026, 1, 1)
    database_url: str = "sqlite:///data/alaka.db"
    jev_model: str = "jev-latest"
    jev_concurrency: int = 8
    thresholds: Thresholds = Thresholds()
    match_window_days: int = 5
    refund_window_days: int = 90
    subscription_amount_tolerance: float = 0.10
    ambiguous_merchants: list[str] = []
    employer_names: list[str] = []
    reimbursement_patterns: list[str] = []
    categories: dict[str, str] = {}
    flow_types: dict[str, str] = {}

    def resolved_database_url(self) -> str:
        url = self.database_url
        if url.startswith("sqlite:///") and not url.startswith("sqlite:////"):
            return "sqlite:///" + str(ROOT / url.removeprefix("sqlite:///"))
        return url


@lru_cache
def load_config(path: Path | None = None) -> Config:
    p = path or ROOT / "config.yaml"
    data = yaml.safe_load(p.read_text()) or {}
    for env_name, key in (("ALAKA_DATABASE_URL", "database_url"), ("ALAKA_PLAID_ENV", "plaid_env")):
        if os.environ.get(env_name):
            data[key] = os.environ[env_name]
    return Config(**data)
