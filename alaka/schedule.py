"""launchd agent for the daily sync. launchd runs a missed StartCalendarInterval job on wake."""
import plistlib
import subprocess
import sys
from pathlib import Path

from alaka.core.config import ROOT

LABEL = "uk.hariharan.alaka.sync"
PLIST = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
LOG_DIR = Path.home() / "Library/Logs/alaka"


def build_plist(hour: int, minute: int) -> dict:
    return {
        "Label": LABEL,
        "ProgramArguments": [sys.executable, "-m", "alaka.cli", "refresh", "--trigger", "schedule"],
        "WorkingDirectory": str(ROOT),
        "StartCalendarInterval": {"Hour": hour, "Minute": minute},
        "StandardOutPath": str(LOG_DIR / "sync.out.log"),
        "StandardErrorPath": str(LOG_DIR / "sync.err.log"),
        "RunAtLoad": False,
    }


def install(hour: int, minute: int) -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_bytes(plistlib.dumps(build_plist(hour, minute)))
    uid = subprocess.check_output(["id", "-u"], text=True).strip()
    subprocess.run(["launchctl", "bootout", f"gui/{uid}", str(PLIST)], capture_output=True)
    subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(PLIST)], check=True)
    return PLIST


def uninstall() -> bool:
    uid = subprocess.check_output(["id", "-u"], text=True).strip()
    subprocess.run(["launchctl", "bootout", f"gui/{uid}", str(PLIST)], capture_output=True)
    existed = PLIST.exists()
    PLIST.unlink(missing_ok=True)
    return existed
