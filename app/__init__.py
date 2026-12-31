"""Timbrescope, the Mac app for the QA403: a native window (pywebview) showing app/ui, over a local HTTP API (app/server.py)
and the controller that owns the analyzer (app/controller.py)."""
import functools
import subprocess
from pathlib import Path
from typing import Optional

APP_NAME = "Timbrescope"
# The one place the version is set (dac.__version__ follows it; tests/test_version.py holds them together). pyproject.toml
# reads it from this file's text without running it: keep it a plain string, assigned once. MAJOR.MINOR.
# PATCH: MINOR for a release to main that adds a measurement or feature or can move a reading, a verdict, a standing or
# what an export carries; PATCH for one that moves no reading; each release a heading in docs/changes.md and a tag.
APP_VERSION = "0.78.0"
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


@functools.lru_cache(maxsize=1)
def app_build() -> Optional[str]:
    """The build this program runs from, for the window and the API: the checkout's short commit, with "modified" when
    tracked files differ from it and the branch's name when it isn't main ("3f0439d", "3f0439d modified",
    "3f0439d on fix-x"). None outside a git checkout or without git: the version alone then says what it is."""
    root = Path(__file__).resolve().parent.parent
    if not (root / ".git").exists():
        return None

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=3,
                              check=True).stdout.strip()
    try:
        commit = git("rev-parse", "--short=7", "HEAD")
        branch = git("rev-parse", "--abbrev-ref", "HEAD")
        dirty = bool(git("status", "--porcelain", "--untracked-files=no"))
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    out = commit + (" modified" if dirty else "")
    return out if branch in ("main", "HEAD") else f"{out} on {branch}"
