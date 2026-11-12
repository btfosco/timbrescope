"""Timbrescope, the Mac app for the QA403: a native window (pywebview) showing app/ui, over the qa403 engine (app/backend.py)."""
from pathlib import Path

APP_NAME = "Timbrescope"
APP_VERSION = "0.1.0"
CONFIG_DIR = Path.home() / ".timbrescope"            # the app's own memory, apart from any project
LEGACY_CONFIG_DIR = Path.home() / ".mac-" "qa403"    # what that folder was called under the app's first name
LEGACY_PROJECTS_DIR = Path.home() / "Documents" / "QA403"      # and the default projects folder of that time


def adopt_legacy_config() -> list:
    """Bring what the app kept under its first name into its folder of today: each file or folder of the old one that
    the new one doesn't have is moved across, and the old folder removed once empty. Returns what was moved. (The
    launcher may have made the new folder for its log before this runs, hence file by file.)"""
    moved = []
    if not LEGACY_CONFIG_DIR.is_dir():
        return moved
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        for p in sorted(LEGACY_CONFIG_DIR.iterdir()):
            dest = CONFIG_DIR / p.name
            if p.name == "app.log" and dest.exists() and dest.stat().st_size < 4096:
                dest.unlink()                         # the launcher's few fresh lines give way to the log that was there
            if not dest.exists():
                p.rename(dest)
                moved.append(p.name)
        if not any(LEGACY_CONFIG_DIR.iterdir()):
            LEGACY_CONFIG_DIR.rmdir()
    except OSError:
        pass
    return moved
