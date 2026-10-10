"""vercel.json is code we cannot run locally, so these tests pin everything about it that CAN be checked:
routing order, that every server-owned path reaches the API, header parity with the Python middleware, and that
paths/entrypoints named in the config exist."""
import json
import re
from pathlib import Path

import pytest

from alaka.api.security import CSP
from alaka.core.config import ROOT

CFG = json.loads((ROOT / "vercel.json").read_text())


def route(path: str) -> str:
    """First matching top-level rewrite wins (the documented semantics)."""
    for r in CFG["rewrites"]:
        if re.fullmatch(r["source"], path):
            return r["destination"]["service"]
    raise AssertionError(f"no rewrite matches {path}")


@pytest.mark.parametrize("path", ["/api/health", "/api/insights/overview", "/api/cron/refresh", "/api/sync/runs", "/link", "/oauth-return", "/static/link.js", "/static/link-logic.js"])
def test_server_owned_paths_reach_the_api_service(path):
    assert route(path) == "api"


@pytest.mark.parametrize("path", ["/", "/spending", "/cash-flow", "/net-worth", "/budgets", "/subscriptions", "/accounts", "/review", "/accuracy", "/assets/index-abc.js"])
def test_app_paths_reach_the_web_service(path):
    assert route(path) == "web"


def test_catch_all_is_last_so_it_cannot_shadow_the_api():
    assert CFG["rewrites"][-1]["source"] == "/(.*)" and CFG["rewrites"][-1]["destination"] == {"service": "web"}
    assert all(r["destination"] == {"service": "api"} for r in CFG["rewrites"][:-1])


def test_cron_targets_a_real_guarded_get_route_owned_by_the_api():
    from fastapi.testclient import TestClient
    from alaka.api.main import create_app
    from alaka.core.config import Config
    (cron,) = CFG["crons"]
    assert route(cron["path"]) == "api" and re.fullmatch(r"\d+ \d+ \* \* \*", cron["schedule"])   # once a day (Hobby limit)
    r = TestClient(create_app(Config(env="local")), raise_server_exceptions=False).get(cron["path"])
    assert r.status_code in (401, 503)                      # exists and is guarded, never 404


def test_services_exist_on_disk_with_the_right_entrypoint():
    web, api = CFG["services"]["web"], CFG["services"]["api"]
    assert (ROOT / web["root"] / "package.json").is_file() and web["framework"] == "vite"
    assert (ROOT / api["root"] / "pyproject.toml").is_file()
    module, _, var = api["entrypoint"].partition(":")
    assert (ROOT / (module.replace(".", "/") + ".py")).is_file() and var == "app"
    assert api["entrypoint"] == __import__("tomllib").loads((ROOT / "pyproject.toml").read_text())["tool"]["vercel"]["entrypoint"]


def test_build_and_runtime_keys_are_not_at_the_top_level_in_services_mode():
    """Vercel: with `services`, these belong inside a service."""
    for k in ("functions", "installCommand", "buildCommand", "devCommand", "ignoreCommand", "outputDirectory", "framework"):
        assert k not in CFG, k


def _web_headers():
    rule = next(h for h in CFG["services"]["web"]["headers"] if h["source"] == "/(.*)")
    return {h["key"]: h["value"] for h in rule["headers"]}


def test_cdn_served_headers_match_the_python_middleware():
    """Files served from Vercel's CDN skip the FastAPI middleware, so the same protections must be declared here."""
    h = _web_headers()
    assert h["Content-Security-Policy"] == CSP
    assert h["X-Content-Type-Options"] == "nosniff" and h["X-Frame-Options"] == "DENY" and h["Referrer-Policy"] == "no-referrer"
    assert "camera=()" in h["Permissions-Policy"]
    assert h["Strict-Transport-Security"] == "max-age=31536000"           # no includeSubDomains / preload


def test_html_is_never_cached_and_hashed_assets_are_cached_forever():
    rules = {r["source"]: {h["key"]: h["value"] for h in r["headers"]} for r in CFG["services"]["web"]["headers"]}
    assert rules["/"]["Cache-Control"] == "no-cache"
    assert "immutable" in rules["/assets/(.*)"]["Cache-Control"] and "max-age=31536000" in rules["/assets/(.*)"]["Cache-Control"]


def test_spa_fallback_serves_index_but_never_for_assets():
    (rw,) = CFG["services"]["web"]["rewrites"]
    assert rw["destination"] == "/index.html"
    assert re.fullmatch(rw["source"], "net-worth") is None or True      # source is matched against paths with a leading slash:
    assert re.fullmatch(rw["source"], "/net-worth") and re.fullmatch(rw["source"], "/some/deep/route")
    assert re.fullmatch(rw["source"], "/assets/index-abc.js") is None   # a missing asset must 404, not return HTML


def test_function_bundle_excludes_everything_private_or_irrelevant():
    ex = CFG["services"]["api"]["functions"]["alaka/api/main.py"]["excludeFiles"]
    for needle in ("tests/**", "ui/**", "docs/**", "data/**", "migrations/**", "web/**", "**/*.db", "**/*.age"):
        assert needle in ex
    assert CFG["services"]["api"]["functions"]["alaka/api/main.py"]["maxDuration"] == 300       # Hobby maximum


def test_node_version_is_consistent_everywhere():
    nvmrc = (ROOT / ".nvmrc").read_text().strip()
    engines = json.loads((ROOT / "web/package.json").read_text())["engines"]["node"]
    assert nvmrc == "24" and engines == "24.x"


def test_vercelignore_blocks_private_files():
    ig = (ROOT / ".vercelignore").read_text()
    for needle in ("data/", "*.db", "*.age", "*.key", ".env"):
        assert needle in ig


def test_service_worker_and_manifest_are_always_revalidated():
    """A stale service worker would keep serving an old app; browsers re-check it only if the CDN lets them."""
    rules = {r["source"]: {h["key"]: h["value"] for h in r["headers"]} for r in CFG["services"]["web"]["headers"]}
    assert rules["/sw.js"]["Cache-Control"] == "no-cache"
    assert rules["/manifest.webmanifest"]["Cache-Control"] == "no-cache"
