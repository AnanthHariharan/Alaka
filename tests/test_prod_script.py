"""scripts/prod.sh runs alaka commands against production using a Keychain-stored string. It must stay safe to read and
must never accept the pooled string, print the value, or run without asking."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prod.sh"
zsh = pytest.mark.skipif(shutil.which("zsh") is None, reason="needs zsh")


@zsh
def test_script_is_valid_zsh():
    assert subprocess.run(["zsh", "-n", str(SCRIPT)]).returncode == 0


@zsh
@pytest.mark.parametrize("args", [[], ["nonsense"], ["user-add", "only-one-arg"], ["run"]])
def test_bad_usage_prints_help_and_exits_2(args):
    r = subprocess.run(["zsh", str(SCRIPT), *args], capture_output=True, text=True)
    assert r.returncode == 2 and "scripts/prod.sh setup" in r.stdout


def test_script_never_echoes_or_stores_the_string():
    text = SCRIPT.read_text()
    assert "echo \"$u\"" not in text and "> .env" not in text and "pbcopy" not in text
    assert text.count("confirm ") >= 3                                  # writes ask first: upgrade, user-add, run
    assert "ALAKA_TEST_DATABASE_URL" not in text.replace("# The test suite is never pointed at it", "")  # never feeds the test suite
    assert "-pooler" in text                                            # refuses the pooled string for migrations
