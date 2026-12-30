"""Uninstall Timbrescope: the installed app (Timbrescope.app from the disk image) and what it saved for itself, moved to the
Trash as the app quits. Nothing is deleted, and nothing outside ITEMS and the app itself is touched: never a project, a run,
a report or a recording. A checkout has no such command.

The person asks for it in the app's menu; the window shows what goes and what stays (Controller.uninstall_info) and sends the
answer (Controller.uninstall). The move itself comes last, once the analyzer is at rest and the server has stopped, so
that nothing is written again after it (app/__main__.py, main)."""
from __future__ import annotations

import os
import plistlib
import sys
from pathlib import Path
from typing import Iterable, List, Optional

from . import APP_NAME
from .store import PROJECT_EXT, PROJECT_FILE, move_to_trash

IDENTIFIER = "com.btfosco.timbrescope"          # the app's identifier (scripts/make_installer.py): macOS files its data by it

# All that is ever moved besides the app, each under the home folder: (its place, whether it is a folder, what it is).
# `settings`: what the app saved for its user, logs included. `window`: what the web view saved, the window's layout and
# appearance among it. `temporary`: what is made again when it is needed.
ITEMS = (
    ("Library/Caches/Timbrescope", True, "temporary"),                  # (the compiled library of a checkout)
    (f"Library/Caches/{IDENTIFIER}", True, "temporary"),
    (f"Library/WebKit/{IDENTIFIER}", True, "window"),
    (f"Library/HTTPStorages/{IDENTIFIER}", True, "window"),
    (f"Library/HTTPStorages/{IDENTIFIER}.binarycookies", False, "window"),
    (f"Library/Saved Application State/{IDENTIFIER}.savedState", True, "window"),
    (f"Library/Preferences/{IDENTIFIER}.plist", False, "window"),
    (".timbrescope", True, "settings"),
)
KEPT_WITH_SETTINGS = ("settings", "window")     # what the switch Keep my settings leaves where it is


class NotOurs(Exception):
    """Why something is left where it is, in words."""


def _account_home() -> Path:
    import pwd
    return Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()


def _under_test() -> bool:
    return "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules


def app_bundle(program=None) -> Optional[Path]:
    """The Timbrescope.app that `program` (this process's own unless given) belongs to, or None: it is one only where the
    program stands in its place and the app carries Timbrescope's identifier."""
    p = Path(program or sys.executable).resolve()
    if len(p.parents) < 3 or p.parent.name != "MacOS" or p.parents[1].name != "Contents" or p.parents[2].suffix != ".app":
        return None
    try:
        info = plistlib.loads((p.parents[1] / "Info.plist").read_bytes())
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    return p.parents[2] if info.get("CFBundleIdentifier") == IDENTIFIER else None


def why_the_app_stays(bundle: Path) -> Optional[str]:
    """Why the app can't be moved from where it is, or None where nothing speaks against it (the move itself may still
    fail, and says so)."""
    try:
        if os.statvfs(bundle).f_flag & os.ST_RDONLY:
            return "it was opened from the disk image, or from another place that can’t be changed"
    except OSError as e:
        return e.strerror or str(e)
    if not (os.access(bundle.parent, os.W_OK) and os.access(bundle, os.W_OK)):
        return "you don’t have permission to move it"
    return None


def _within(inner: Path, outer: Path) -> bool:
    return inner == outer or outer in inner.parents


def own(home: Path, place: str, folder: bool, projects: Iterable = ()) -> Optional[Path]:
    """The path of one of ITEMS in `home`, looked at before it is moved, or None where there is nothing. NotOurs, with the
    cause, for what isn't plainly the app's own: a link or a way through one, another kind of file, another user's, one that
    holds or lies in one of the folders in `projects`, or that has a project anywhere in it."""
    home = Path(home).resolve()
    path = home
    for part in Path(place).parts:
        path = path / part
        if path.is_symlink():
            raise NotOurs("it is a link to another place")
    if not os.path.lexists(path):
        return None
    if not (path.is_dir() if folder else path.is_file()):
        raise NotOurs("it is not what the app writes there")
    if path.lstat().st_uid != os.getuid():
        raise NotOurs("it belongs to another user")
    for p in projects:
        p = Path(p).resolve()
        if _within(p, path) or _within(path, p):
            raise NotOurs("your projects are there")
    if folder:
        def unread(e):
            raise NotOurs(f"it can’t be read whole ({e.strerror})")
        for _, dirs, files in os.walk(path, onerror=unread):
            if PROJECT_FILE in files or any(d.endswith(PROJECT_EXT) for d in dirs):
                raise NotOurs("there is a project in it")
    return path


def carry_out(home, trash, bundle: Optional[Path], keep_settings: bool = False, projects: Iterable = ()) -> dict:
    """Move the app's own things in `home`, and the app at `bundle` last, to the Trash: {moved: [...], left: [{what, why}]}.
    `trash` is the folder that takes the Trash's part, or None for this Mac's own, which goes with this account's own home
    folder alone. A test never gets as far with that home: refused before anything is looked at."""
    home, real = Path(home).resolve(), _account_home()
    if home == real and _under_test():
        raise RuntimeError("A test asked to uninstall from this account's own home folder: refused.")
    if home != real and trash is None:
        raise ValueError("A home folder of its own needs a folder in the Trash's place.")
    projects = [Path(p) for p in projects]
    moved: List[str] = []
    left: List[dict] = []

    def move(what: str, find) -> None:
        try:
            path = find()
            if path is not None:
                move_to_trash(path, trash)
                moved.append(what)
        except (NotOurs, OSError) as e:
            left.append({"what": what, "why": getattr(e, "strerror", None) or str(e)})

    for place, folder, kind in ITEMS:
        if not (keep_settings and kind in KEPT_WITH_SETTINGS):
            move(place, lambda place=place, folder=folder: own(home, place, folder, projects))
    if bundle is not None:
        def the_app() -> Path:
            why = why_the_app_stays(bundle)
            if why or app_bundle(Path(bundle) / "Contents" / "MacOS" / APP_NAME) != Path(bundle).resolve():
                raise NotOurs(why or f"it is not {APP_NAME}’s own app")
            if any(_within(p.resolve(), Path(bundle).resolve()) for p in projects):
                raise NotOurs("your projects are in it")
            return Path(bundle)
        move(APP_NAME + ".app", the_app)
    return {"moved": moved, "left": left}


def left_words(done: dict) -> str:
    """What an uninstall left behind and what to do, for the person: "" where nothing was."""
    out = []
    for x in done["left"]:
        if x["what"] == APP_NAME + ".app":
            out.append(f"The app could not be moved to the Trash: {x['why']}. Drag {APP_NAME} to the Trash yourself.")
        else:
            out.append(f"“{Path(x['what']).name}” in your home folder was left where it is: {x['why']}.")
    return "\n\n".join(out)
