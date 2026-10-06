"""CI/backup workflows run on GitHub, not here, so pin the properties that make them safe."""
import re

import yaml

from alaka.core.config import ROOT

WF = ROOT / ".github" / "workflows"


def load(name):
    return yaml.safe_load((WF / name).read_text())


def all_workflows():
    return {p.name: yaml.safe_load(p.read_text()) for p in WF.glob("*.yml")}


def steps(wf):
    return [s for j in wf["jobs"].values() for s in j.get("steps", [])]


def test_least_privilege_and_no_dangerous_triggers():
    for name, wf in all_workflows().items():
        assert wf["permissions"] == {"contents": "read"}, name           # read-only token, nothing more
        triggers = wf.get(True) or wf.get("on")                           # YAML parses the key `on` as boolean True
        assert "pull_request_target" not in triggers, name                # runs untrusted PR code with secrets: never


def test_every_action_is_version_pinned():
    for name, wf in all_workflows().items():
        for s in steps(wf):
            if "uses" in s:
                assert re.search(r"@(v\d+|[0-9a-f]{40})$", s["uses"]), (name, s["uses"])


def test_secrets_are_passed_through_env_never_interpolated_into_scripts():
    """`${{ secrets.X }}` inside a run: block is a script-injection and log-leak risk."""
    for name, wf in all_workflows().items():
        for s in steps(wf):
            assert "secrets." not in s.get("run", ""), (name, s.get("name"))


def test_ci_covers_both_databases_the_frontend_and_secret_scanning():
    ci = load("ci.yml")
    assert set(ci["jobs"]) == {"backend", "frontend", "secrets-scan"}
    runs = [s.get("run", "") for s in ci["jobs"]["backend"]["steps"]]
    assert sum("pytest" in r for r in runs) == 2                                              # SQLite, then Postgres
    pg = next(s for s in ci["jobs"]["backend"]["steps"] if "Postgres" in s.get("name", ""))
    assert pg["env"]["ALAKA_TEST_DATABASE_URL"].startswith("postgresql+psycopg://")
    assert ci["jobs"]["backend"]["services"]["postgres"]["image"] == "postgres:16"
    fe = ci["jobs"]["frontend"]["steps"]
    node = next(s for s in fe if s.get("uses", "").startswith("actions/setup-node"))
    assert node["with"]["node-version-file"] == ".nvmrc"                                      # same Node as local and Vercel
    assert [s["run"] for s in fe if "run" in s] == ["npm ci", "npm run typecheck", "npm test", "npm run build", "npm audit --audit-level=high"]
    scan = ci["jobs"]["secrets-scan"]["steps"]
    assert any(s.get("with", {}).get("fetch-depth") == 0 for s in scan)                       # full history, not just the tip


def test_backup_workflow_is_encrypted_pruned_monitored_and_never_decrypts():
    bk = load("backup.yml")
    triggers = bk.get(True) or bk.get("on")
    (sched,) = triggers["schedule"]
    assert len(sched["cron"].split()) == 5 and "workflow_dispatch" in triggers
    text = (WF / "backup.yml").read_text()
    assert "--no-dev" in text and "alaka backup create" in text and "prune-list" in text and "BACKUP_PING_URL" in text
    assert "AGE-SECRET-KEY" not in text and "restore" not in text.lower().replace("restore tests are run", "")   # no private key, no decrypting
    assert "ALAKA_BACKUP_RECIPIENT" in text                                                   # only the PUBLIC key is used
    assert bk["concurrency"]["cancel-in-progress"] is False                                   # never kill a backup half way
    ping = next(s for s in steps(bk) if "dead-man" in s.get("name", ""))
    assert ping["if"].startswith("success()")                                                 # silence = something is wrong


def test_backup_skips_when_unconfigured_and_fails_loudly_when_the_refresh_has_stopped():
    bk = load("backup.yml")
    ss = steps(bk)
    assert any(s.get("id") == "cfg" for s in ss)
    guarded = [s for s in ss if s.get("id") != "cfg" and "uses" not in s]   # checkout/setup-uv are inert
    assert all("steps.cfg.outputs.configured" in s.get("if", "") for s in guarded)           # nothing runs unconfigured
    fresh = next(s for s in ss if "refresh is still running" in s.get("name", ""))
    assert "alaka backup freshness" in fresh["run"]
    order = [s.get("name", "") for s in ss]
    assert order.index("Prune old backups") < order.index(fresh["name"])                      # backup first, then the check


def test_dependabot_watches_python_npm_and_actions():
    d = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text())
    eco = {(u["package-ecosystem"], u["directory"]) for u in d["updates"]}
    assert eco == {("uv", "/"), ("npm", "/web"), ("github-actions", "/")}


def test_backup_environment_is_selectable_but_scheduled_runs_always_use_production():
    bk = load("backup.yml")
    inp = (bk.get(True) or bk.get("on"))["workflow_dispatch"]["inputs"]["environment"]
    assert inp["options"] == ["production", "staging"] and inp["default"] == "production"
    assert bk["jobs"]["backup"]["environment"] == "${{ inputs.environment || 'production' }}"      # empty on schedule -> production
