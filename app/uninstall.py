"""Uninstall Timbrescope: the installed app (Timbrescope.app from the disk image) and what it saved for itself, moved to the
Trash as the app quits. Nothing is deleted, and nothing outside ITEMS and the app itself is touched: never a project, a run,
a report or a recording. A checkout has no such command, nor has an app started with --headless.

Only the person can start it: the command is in the app's own menu (app/menus.py), which calls Uninstalling.chosen here, and
the question is a macOS alert. No request to the API reaches any of it.

It is all or nothing, and decided before anything moves (check): whatever speaks against it is said, with what to do about
it. The app shuts down first; then everything is looked at once more, what the person didn't agree to is taken out (agreed),
the app is moved, and only when that has worked the rest (carry_out). The API goes on answering until the end, so that another
Timbrescope started meanwhile finds this one running and doesn't start."""
from __future__ import annotations

import os
import plistlib
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Dict, Iterable, List, NamedTuple, Optional, Tuple

from . import APP_NAME

IDENTIFIER = "com.btfosco.timbrescope"          # the app's identifier (scripts/make_installer.py): macOS files its data by it
SETTINGS = ".timbrescope"

# All that is ever moved besides the app, each under the home folder: (its place, whether it is a folder, what it is).
# `temporary`: what is made again when it is needed. `settings`: what the app saved for its user, logs included. `window`:
# what the web view and macOS saved for the app's window.
ITEMS = (
    (f"Library/Caches/{IDENTIFIER}", True, "temporary"),
    (SETTINGS, True, "settings"),
    (f"Library/WebKit/{IDENTIFIER}", True, "window"),
    (f"Library/HTTPStorages/{IDENTIFIER}", True, "window"),
    (f"Library/HTTPStorages/{IDENTIFIER}.binarycookies", False, "window"),
    (f"Library/Saved Application State/{IDENTIFIER}.savedState", True, "window"),
    (f"Library/Preferences/{IDENTIFIER}.plist", False, "window"),
)
KEPT_WITH_SETTINGS = ("settings", "window")     # what the switch Keep my settings leaves where it is
WRITTEN_AT_THE_END = ("temporary", "window")    # what macOS and the web view may still write while the app closes

# Everything the app writes at the top of ~/.timbrescope, by name: with anything else in it, the folder is left where it is
# (a test runs the app and reads its source, and fails when something is written there that is missing here).
WRITTEN = (
    r"api\.(json|tmp)", r"(events|app)\.log(\.[1-3])?", r"crash\.log", r"window\.json",
    r"(recent|prefs|templates|presets|baselines|parts|recipes)\.json", r"recipes\.json\.migrated(\.[0-9]+)?",
    r"(units|prefs)(\.unreadable(-[0-9]+)?)?\.json", r"recipes", r"dac", r"matplotlib", r"webview",
    r"(recent|prefs(\.unreadable(-[0-9]+)?)?|templates|presets|baselines|parts|units)\.json\.[0-9a-f]{16}\.tmp",  # (a write cut short)
)

ONCE_MORE = f"and choose Uninstall {APP_NAME} again."
FINDER = f"Move {APP_NAME} to the Applications folder with the Finder, open it from there, {ONCE_MORE}"
AGAIN = f"Quit {APP_NAME}, open it again, {ONCE_MORE}"


class Refused(Exception):
    """Why nothing is uninstalled, in words, and what to do about it."""

    def __init__(self, say: str, remedy: str = ""):
        super().__init__(say)
        self.say, self.remedy = say, remedy

    def words(self) -> str:
        return self.say + ("\n\n" + self.remedy if self.remedy else "")


# -- the app that runs ---------------------------------------------------------------------------------------------------

class Started(NamedTuple):
    """This process's program as it was started: its path as given, the app it is in (None: not in one), that app's
    device and inode numbers, and whether the path led through a link."""
    program: str
    bundle: Optional[Path]
    id: Optional[Tuple[int, int]]
    linked: bool


def _program() -> str:
    """The path this process's program was started by, as macOS has it: with any link in it still there."""
    try:
        import ctypes
        size = ctypes.c_uint32(4096)
        buf = ctypes.create_string_buffer(size.value)
        if ctypes.CDLL(None)._NSGetExecutablePath(buf, ctypes.byref(size)) == 0 and buf.value:
            return os.fsdecode(buf.value)
    except (OSError, AttributeError, ImportError):
        pass
    return sys.executable


def identity(path) -> Tuple[int, int]:
    """A file's or a folder's device and inode numbers (a link's own)."""
    st = os.lstat(path)
    return st.st_dev, st.st_ino


def started(program=None) -> Started:
    """`program` (this process's own unless given), and the Timbrescope.app it belongs to: one only where the program
    stands in its place and the app carries Timbrescope's identifier."""
    given = os.path.abspath(program or _program())
    real = Path(os.path.realpath(given))
    if len(real.parents) < 3 or real.parent.name != "MacOS" or real.parents[1].name != "Contents" or real.parents[2].suffix != ".app":
        return Started(given, None, None, False)
    try:
        info = plistlib.loads((real.parents[1] / "Info.plist").read_bytes())
        if info.get("CFBundleIdentifier") != IDENTIFIER:
            return Started(given, None, None, False)
        return Started(given, real.parents[2], identity(real.parents[2]), given != str(real))
    except (OSError, ValueError, AttributeError, plistlib.InvalidFileException):
        return Started(given, None, None, False)


_started: Optional[Started] = None


def remember_start() -> None:
    """Which app this process runs from, noted as it starts (app/installed.py): a copy put in its place later is another."""
    global _started
    _started = started()


# -- what is looked at before anything moves ------------------------------------------------------------------------------

class Target(NamedTuple):
    path: Path
    id: Tuple[int, int]
    kind: str = ""                                     # of ITEMS; "": the app itself


class Plan(NamedTuple):
    """What to move, the app first; what is left where it is although the person let it go, with the cause; and how."""
    targets: List[Target]
    aside: List[Tuple[Path, str]]
    move: Callable[[Path], None]


def _account_home() -> Path:
    import pwd
    return Path(os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir))


def _under_test() -> bool:
    return "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules


def _within(inner: Path, outer: Path) -> bool:
    return inner == outer or outer in inner.parents


def _project_file(name: str) -> bool:
    from .store import LEGACY_FILE, PROJECT_FILE
    return name.casefold() in (PROJECT_FILE, LEGACY_FILE)


def _project_name(name: str) -> bool:
    from .store import PROJECT_EXT
    return name.casefold().endswith(PROJECT_EXT)


def _no_project(path: Path, projects: Iterable[Path]) -> None:
    """Refused where a project, or one of the folders in `projects`, lies in `path` or holds it. Every folder in it is read."""
    move_it = f"Move it to another folder with the Finder, {ONCE_MORE}"
    move_out = f"Move {path.name} to another folder with the Finder, {ONCE_MORE}"
    for p in projects:
        if _within(p, path):
            raise Refused(f"{path} would go to the Trash, and there are projects in it: {p}.", move_it)
        if _within(path, p):
            raise Refused(f"{path} would go to the Trash, and it is in a folder with projects: {p}.", move_out)
    for up in path.parents:
        try:
            found = _project_name(up.name) or any(map(_project_file, os.listdir(up)))
        except PermissionError:                        # (a folder this account can't list holds no project of its own)
            continue
        if found:
            raise Refused(f"{path} would go to the Trash, and it is in a project: {up}.", move_out)
    if not path.is_dir():
        return

    def unread(e: OSError):
        raise Refused(f"{e.filename or path} can’t be read ({e.strerror}), so {APP_NAME} can’t tell whether there is a project in it.",
                      f"Give your account permission to read it, {ONCE_MORE}")
    for at, dirs, files in os.walk(path, onerror=unread):
        for name in dirs + files:
            if _project_name(name) or _project_file(name):
                raise Refused(f"{path} would go to the Trash, and there is a project in it: {Path(at) / name if _project_name(name) else at}.", move_it)


def _movable(path: Path) -> bool:
    return os.access(path.parent, os.W_OK | os.X_OK) and (not path.is_dir() or os.access(path, os.W_OK | os.X_OK))


def _the_app(app: Optional[Started]) -> Target:
    """The app this process runs from, where it can be moved."""
    if app is None or app.bundle is None or app.id is None:
        raise Refused(f"Only the installed app can be uninstalled. This {APP_NAME} runs from a checkout.")
    at = app.bundle
    if "AppTranslocation" in at.parts:
        raise Refused(f"macOS opened {APP_NAME} from a temporary copy, and the app itself can’t be found from there.", FINDER)
    if os.statvfs(at).f_flag & os.ST_RDONLY:
        if at.parts[1:2] == ("Volumes",):
            raise Refused(f"{APP_NAME} was opened from the disk image: {at}.", "Eject the disk image; nothing was installed from here.")
        raise Refused(f"{APP_NAME} is on a disk that can’t be changed: {at}.", FINDER)
    if app.linked or os.path.realpath(at) != str(at):
        raise Refused(f"{APP_NAME} was started through a link: {app.program}.", f"Quit it, open the app itself, {at}, {ONCE_MORE}")
    if identity(at) != app.id:
        raise Refused(f"The app at {at} is not the one that is running: it was replaced after {APP_NAME} was opened.", AGAIN)
    if not _movable(at):
        raise Refused(f"You don’t have permission to move {at}.", FINDER)
    return Target(at, app.id)


def _own(home: Path, place: str, folder: bool) -> Optional[Target]:
    """One of ITEMS in `home`, or None where there is nothing. Refused for what isn't plainly the app's own: a link or a way
    through one, another kind of file, another user's, one this account can't move."""
    path = home
    for part in Path(place).parts:
        path = path / part
        if path.is_symlink():
            raise Refused(f"{path} is a link to another place, and {APP_NAME} moves nothing through a link.",
                          f"Remove the link, or put the folder itself in its place, {ONCE_MORE}")
    if not os.path.lexists(path):
        return None
    if not (path.is_dir() if folder else path.is_file()):
        raise Refused(f"{path} is not what {APP_NAME} writes there.", f"Move it to another folder with the Finder, {ONCE_MORE}")
    st = os.lstat(path)
    if st.st_uid != os.getuid():
        raise Refused(f"{path} belongs to another user of this Mac.", "Ask that user, or whoever looks after this Mac, to remove it.")
    if not _movable(path):
        raise Refused(f"You don’t have permission to move {path}.", f"Give your account permission to change it, {ONCE_MORE}")
    return Target(path, (st.st_dev, st.st_ino))


def foreign(folder: Path) -> List[str]:
    """What the app did not put in its settings folder, by name: at its top, and in the folder of sequences, where people put files of
    their own (docs/api.md). The other folders in it are the app's alone."""
    from .store import RECIPE_FOLDER, not_sequences
    names = [n for n in os.listdir(folder) if not any(re.fullmatch(w, n) for w in WRITTEN)]
    recipes = folder / RECIPE_FOLDER
    if recipes.is_symlink() or recipes.is_file():
        names.append(RECIPE_FOLDER)
    elif recipes.is_dir():
        names += [f"{RECIPE_FOLDER}/{n}" for n in not_sequences(recipes)]
    return sorted(names)


def foreign_words(names: List[str]) -> str:
    few = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
    return f"it holds files that {APP_NAME} did not put there ({few})"


def _into(folder: Path) -> Callable[[Path], None]:
    """Move to a folder that takes the Trash's part, by a rename alone: beside what is there, never over it, and never a copy."""
    def move(path: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        to, k = folder / path.name, 2
        while os.path.lexists(to):                     # (a link that leads nowhere is something there too)
            to, k = folder / f"{path.stem} {k}{path.suffix}", k + 1
        os.rename(path, to)
    return move


def _to_the_trash(path: Path) -> None:
    from . import store
    store._system_trash(path)


def _way(home: Path, trash, targets: List[Target]) -> Callable[[Path], None]:
    """How the targets are moved. With this account's own home folder always to this Mac's Trash, whatever else is named. A
    folder takes its part only for a home folder of another place, for what is in that home, and on the same disk."""
    if home == _account_home():
        return _to_the_trash
    if trash is None:
        raise Refused("A home folder that is not this account’s own needs a folder in the Trash’s place.")
    folder = Path(os.path.abspath(trash))
    at = folder
    while not at.exists():
        at = at.parent
    for t in targets:
        if not _within(t.path, home):
            raise Refused(f"{t.path} is not in the home folder in use, {home}: it does not go to the folder in the Trash’s place.")
        if t.id[0] != os.stat(at).st_dev:
            raise Refused(f"{t.path} is on another disk than the folder in the Trash’s place, {folder}.")
    return _into(folder)


def check(home, keep: bool, projects: Iterable = (), trash=None, app: Optional[Started] = None) -> Plan:
    """What to move from `home`, with the app (this process's own unless given), looked at in full: every target, whether a
    project is in it or around it, and where it goes. Refused, with the cause, where anything speaks against it: then nothing
    is moved. `keep`: the settings stay. A test never gets anywhere with this account's own home folder."""
    if Path(os.path.realpath(home)) == _account_home() and _under_test():
        raise RuntimeError("A test asked to uninstall from this account's own home folder: refused.")
    try:
        home = Path(os.path.realpath(home))
        targets, aside = [_the_app(app or _started)], []
        if _within(targets[0].path, home):
            at = home
            for part in targets[0].path.relative_to(home).parts:
                at = at / part
                if at.is_symlink():
                    raise Refused(f"{at} is a link to another place, and {APP_NAME} moves nothing through a link.", FINDER)
        for place, folder, kind in ITEMS:
            if keep and kind in KEPT_WITH_SETTINGS:
                continue
            found = _own(home, place, folder)
            others = foreign(found.path) if found is not None and place == SETTINGS else []
            if others:
                aside.append((found.path, foreign_words(others)))
            elif found is not None:
                targets.append(found._replace(kind=kind))
        projects = [Path(os.path.realpath(p)) for p in projects]
        for path in [*(t.path for t in targets), *(at for at, _ in aside)]:      # (a project is a refusal where the folder would stay too)
            _no_project(path, projects)
        return Plan(targets, aside, _way(home, trash, targets))
    except (OSError, RuntimeError) as e:               # (pathlib gives a loop of links as a RuntimeError)
        raise Refused(f"{APP_NAME} could not look at everything that it would move: {_cause(e)}"
                      + (f" ({e.filename})" if getattr(e, "filename", None) else "") + ".", AGAIN) from None


def agreed(plan: Plan, answered: Plan, listed: Iterable[Path]) -> Plan:
    """`plan`, looked at after the shutdown, cut down to what the person agreed to: a target stays where it is unless the question
    `listed` it as going and it was there, the same one, in the plan `answered` that was looked at after the answer. Refused
    where the app itself is not among them.

    What is WRITTEN_AT_THE_END, and that alone, need only be listed: macOS and the web view make some of these files, or put new
    ones in their places, while the app closes, so they would stay behind each time. The question names them "as far as they
    exist", they hold nothing of the person's, and `plan` has just held each to the same checks as any other (_own). The app
    and the settings folder must be the very ones that were there."""
    listed, was = set(listed), {t.path: t.id for t in answered.targets}
    held = {path for path, _ in answered.aside}
    targets, aside = [], list(plan.aside)
    for t in plan.targets:
        why = "the question listed it among what stays" if t.path not in listed else \
            "" if t.kind in WRITTEN_AT_THE_END else \
            f"it held files that {APP_NAME} did not put there when you answered" if t.path in held else \
            "it was made after you had answered" if t.path not in was else \
            "it was replaced by another after you had answered" if was[t.path] != t.id else ""
        if not why:
            targets.append(t)
        elif not targets:                              # (the app: the first of all)
            raise Refused(f"{t.path} is not what you agreed to move to the Trash: {why}.", AGAIN)
        else:
            aside.append((t.path, why))
    return plan._replace(targets=targets, aside=aside)


# -- the move ------------------------------------------------------------------------------------------------------------

class Done(NamedTuple):
    moved: List[Path]                                  # in the Trash now, by where they were
    left: List[Tuple[Path, str]]                       # where they were, and why
    by_error: Tuple[Path, ...] = ()                    # those of `left` that an error left there: the others are left on purpose


def _cause(e: BaseException) -> str:
    return (getattr(e, "strerror", None) or str(e) or type(e).__name__).rstrip(".")


def carry_out(plan: Plan) -> Done:
    """Move the plan's targets, the app first: where it stays, everything stays. Each must still be the very file or folder
    that was checked; at the first that isn't, or an error nobody foresaw, that one and all after it stay. What stays after one that
    was replaced was not looked at again, so it is not among those an error left."""
    moved, left, by_error, stop, replaced = [], [], [], "", False
    for t in plan.targets:
        if stop:
            left.append((t.path, stop))
            if not replaced:
                by_error.append(t.path)
            continue
        try:
            if identity(t.path) != t.id:
                raise Refused("it was replaced by another after it was checked")
            plan.move(t.path)
            moved.append(t.path)
        except BaseException as e:                     # noqa: BLE001  (said in the last alert, whatever it is)
            left.append((t.path, _cause(e)))
            replaced = isinstance(e, Refused)
            if not replaced:
                by_error.append(t.path)
            if not moved:
                stop = "the app was not moved"
            elif not isinstance(e, OSError):
                stop = f"nothing more was moved after {t.path}"
    return Done(moved, left + list(plan.aside), tuple(by_error))


def done_words(done: Done, error: str = "") -> Optional[Tuple[str, str]]:
    """The last alert, (title, text), or None where everything was moved. It says that the app is uninstalled only where the
    app was moved."""
    if not done.moved:
        at, why = done.left[0]                         # (the app: the first of all)
        return f"{APP_NAME} was not uninstalled", f"{at} could not be moved to the Trash: {why}. Nothing was moved.\n\n{FINDER}"
    if not done.left and not error:
        return None
    failed = [f"{p}: {why}" for p, why in done.left if p in done.by_error]
    others = [f"{p}: {why}" for p, why in done.left if p not in done.by_error]
    return f"{APP_NAME} is uninstalled, but not everything was moved", "\n\n".join(p for p in (
        "Moved to the Trash:\n" + "\n".join(map(str, done.moved)),
        # (only what an error left is there to be thrown away: another folder holds the person's own files, or may be another's)
        "Could not be moved:\n" + "\n".join(failed) + "\nYou can move this to the Trash with the Finder." if failed else "",
        "Left where it is:\n" + "\n".join(others) if others else "",
        f"What went wrong: {error}." if error else "") if p)


# -- the question --------------------------------------------------------------------------------------------------------

QUESTION = f"Uninstall {APP_NAME}?"
CHECKOUT_NOTE = (f"A {APP_NAME} that you run from a source checkout on this Mac uses the same settings. It loses them too: your "
                 "presets, your own sequences and the analyzer’s characterisation.")


class Listed(NamedTuple):
    """What the question names: what goes to the Trash, and what stays, in words."""
    goes: List[Path]
    stays: List[str]


def listed(home, app: Optional[Path], keep: bool) -> Listed:
    goes, stays = [app], []
    for place, _, kind in ITEMS:
        at = Path(home) / place
        if keep and kind in KEPT_WITH_SETTINGS:
            stays.append(str(at))
        else:
            goes.append(at)
    settings = Path(home) / SETTINGS
    try:
        others = [] if keep else foreign(settings)
    except OSError:                                    # (there is none, or check says why it can't be read)
        others = []
    if others:
        goes.remove(settings)
        stays.append(f"{settings}: {foreign_words(others)}")
    return Listed(goes, stays)


def asked_words(home, app: Optional[Path], keep: bool, projects_folder, named: Optional[Listed] = None) -> str:
    """The alert's text: what goes to the Trash and what stays, each with its full path, as the switch stands."""
    goes, stays = named or listed(home, app, keep)
    return "\n\n".join(p for p in (
        f"{APP_NAME} quits, and moves these to the Trash, as far as they exist:\n" + "\n".join(map(str, goes)),
        "These stay:\n" + "\n".join([f"{projects_folder} (your projects folder)", *stays]),
        "No project is touched, wherever it is, nor its runs, reports and recordings.",
        "" if keep else CHECKOUT_NOTE) if p)


_switch: list = []                                     # (an Objective-C class can only be defined once)


def _switch_class():
    if not _switch:
        import AppKit

        class TimbrescopeKeepSettings(AppKit.NSObject):
            def turned_(self, sender):
                self.turned()
        _switch.append(TimbrescopeKeepSettings)
    return _switch[0]


def make_alert(words: Callable[[bool], str]):
    """The question as a macOS alert, not yet shown: (the alert, its switch Keep my settings, what must live as long as it is
    up). On the main thread. `words` gives the text for the switch on and off. Cancel is the default button."""
    import AppKit
    alert = AppKit.NSAlert.alloc().init()
    alert.setAlertStyle_(AppKit.NSAlertStyleWarning)
    alert.setMessageText_(QUESTION)
    alert.setInformativeText_(words(True))
    go, no = alert.addButtonWithTitle_("Uninstall"), alert.addButtonWithTitle_("Cancel")
    if go.respondsToSelector_("setHasDestructiveAction:"):
        go.setHasDestructiveAction_(True)
    go.setKeyEquivalent_("")
    no.setKeyEquivalent_("\r")
    alert.setShowsSuppressionButton_(True)             # (the one check box an alert has a place for)
    switch = alert.suppressionButton()
    switch.setTitle_("Keep my settings")
    switch.setState_(1)

    def turned():
        alert.setInformativeText_(words(bool(switch.state())))
        alert.layout()
    target = _switch_class().alloc().init()
    target.turned = turned
    switch.setTarget_(target)
    switch.setAction_("turned:")
    return alert, switch, target


def ask(words: Callable[[bool], str]) -> Optional[bool]:
    """The question put to the person, on the main thread: whether to keep the settings, or None where it was cancelled."""
    import AppKit
    alert, switch, target = make_alert(words)
    no = alert.buttons()[1]

    def escape(event):                                 # (a button has one key, and Cancel's is Return)
        if event.keyCode() != 53:
            return event
        no.performClick_(None)
        return None
    monitor = AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(AppKit.NSEventMaskKeyDown, escape)
    try:
        AppKit.NSApp.activateIgnoringOtherApps_(True)
        answer = alert.runModal()
    finally:
        AppKit.NSEvent.removeMonitor_(monitor)
        target.turned = None
    return bool(switch.state()) if answer == AppKit.NSAlertFirstButtonReturn else None


def tell(title: str, text: str) -> None:
    """Something said to the person in an alert with one button, on the main thread."""
    import AppKit
    alert = AppKit.NSAlert.alloc().init()
    alert.setAlertStyle_(AppKit.NSAlertStyleWarning)
    alert.setMessageText_(title)
    alert.setInformativeText_(text)
    alert.addButtonWithTitle_("OK")
    AppKit.NSApp.activateIgnoringOtherApps_(True)
    alert.runModal()


# -- the whole way -------------------------------------------------------------------------------------------------------

def _other_programs(bundle: Path, mine_too: bool) -> List[int]:
    """The processes that run a program of the app at `bundle`, other than this one; those it started itself only with
    `mine_too`."""
    try:
        out = subprocess.run(["/bin/ps", "-axwwo", "pid=,ppid=,command="], capture_output=True, text=True, timeout=10, check=True).stdout
    except (OSError, subprocess.SubprocessError) as e:
        raise Refused(f"{APP_NAME} could not tell whether another {APP_NAME} is running ({e}).", AGAIN) from None
    rows = [line.split(None, 2) for line in out.splitlines()]
    return [int(r[0]) for r in rows if len(r) == 3 and r[2].startswith(f"{bundle}/Contents/") and int(r[0]) != os.getpid()
            and (mine_too or int(r[1]) != os.getpid())]


class Uninstalling:
    """The command, from the menu to the last word. `another` finds another Timbrescope that runs (app/__main__.py's own way);
    `ask` and `tell` put the alerts up while the window is open, through `on_main`, and `last` after it has closed."""
    ENDING_S = 5.0                                     # how long this app's own helper processes have to end with it

    def __init__(self, srv, another: Callable[[], Optional[dict]], on_main: Callable, last: Callable[[str, str], None],
                 home=None, trash=None, ask: Callable = ask, tell: Callable = tell):
        self.srv, self.ctl, self.another, self.on_main, self.last = srv, srv.ctl, another, on_main, last
        self.home, self.trash = Path(os.path.realpath(home if home is not None else Path.home())), trash
        self.ask, self.tell = ask, tell
        self.keep: Optional[bool] = None               # the person's answer: None until they chose Uninstall
        self.goes: Dict[bool, List[Path]] = {}         # what the question last listed as going, with the switch on and off
        self.answered: Optional[Plan] = None           # what was there to move when they had answered
        self.projects: List[Path] = []
        self._up = threading.Lock()                    # one alert at a time

    def _nobody_else(self, ended: bool = False) -> None:
        r = self.another()
        if r is not None:
            who = ", ".join(f"{k} {r[k]}" for k in ("pid", "port") if r.get(k))
            raise Refused(f"Another {APP_NAME} is running on this Mac" + (f" ({who})" if who else "") + ".", f"Quit it, {ONCE_MORE}")
        until = time.monotonic() + (self.ENDING_S if ended else 0.0)
        while others := _other_programs(_started.bundle, mine_too=ended):
            if time.monotonic() >= until:
                raise Refused(f"Another {APP_NAME} from {_started.bundle} is running (pid {', '.join(map(str, others))}).", f"Quit it, {ONCE_MORE}")
            time.sleep(0.2)

    def _look(self, keep: bool) -> Plan:
        """Everything that is asked before a move, and the plan. Refused where anything speaks against it."""
        if _started is None or _started.bundle is None:
            _the_app(_started)
        self.ctl.uninstall_refusal()
        self._nobody_else()
        self.projects = self.ctl.uninstall_projects()
        return check(self.home, keep, self.projects, self.trash)

    def chosen(self) -> None:
        """Uninstall Timbrescope was chosen in the menu. Not on the main thread, which the alerts need."""
        if not self._up.acquire(blocking=False):
            return
        try:
            self._chosen()
        except Exception as e:                         # noqa: BLE001  (said, whatever it is)
            title = f"{APP_NAME} can’t be uninstalled now"
            text = (e.words() if isinstance(e, Refused) else f"{type(e).__name__}: {e}") + "\n\nNothing was moved."
            print(f"{title}: {' '.join(text.split())}", flush=True)
            self.on_main(lambda: self.tell(title, text))
        finally:
            self._up.release()

    def _chosen(self) -> None:
        self.srv.nothing_at_work()
        self._look(True)
        app, folder = _started.bundle, self.ctl.store.root
        self.goes = {}

        def words(on: bool) -> str:
            named = listed(self.home, app, on)
            self.goes[on] = named.goes
            return asked_words(self.home, app, on, folder, named)
        keep = self.on_main(lambda: self.ask(words))
        if keep is None:
            return
        # from here no request that would change something is taken; then everything is asked once more
        self.srv.hold(True)
        try:
            self.srv.nothing_at_work()
            self.answered = self._look(keep)
            self.ctl.uninstall_begin()
        except BaseException:
            self.srv.hold(False)
            raise
        self.keep = keep
        self.ctl.stopping(f"{APP_NAME} is being uninstalled" + (", its settings left where they are" if keep else ""))
        self.srv.request_quit()

    def finish(self, trouble: Iterable[str] = ()) -> None:
        """The move, once the app has shut down (`trouble`: what of that failed or did not end in time). Everything is looked at once
        more, and only what the person agreed to is moved (agreed). Nothing can be loaded from the app once it is moved:
        everything the rest needs is there before."""
        done, said = Done([], []), None
        try:
            try:
                import Foundation
                Foundation.NSFileManager, Foundation.NSURL
            except ImportError:
                pass
            trouble = list(trouble)
            if trouble:
                raise Refused(f"{APP_NAME} did not shut down as it should: {'; '.join(trouble)}.", AGAIN)
            self.ctl.uninstall_records()
            self._nobody_else(ended=True)
            plan = check(self.home, self.keep, self.projects, self.trash)
            done = carry_out(agreed(plan, self.answered, self.goes.get(self.keep, ())))
            said = done_words(done)
        except Refused as e:
            said = f"{APP_NAME} was not uninstalled", e.words() + "\n\nNothing was moved."
        except Exception as e:                         # noqa: BLE001  (said, whatever it is)
            error = f"{type(e).__name__}: {e}"
            said = done_words(done, error) if done.moved else (f"{APP_NAME} was not uninstalled", f"{error}\n\nNothing was moved.")
        print("Uninstalled. Moved to the Trash: " + ", ".join(map(str, done.moved)) if done.moved else "Not uninstalled.", flush=True)
        if said is not None:
            print(f"{said[0]}: {' '.join(said[1].split())}", flush=True)
            self.last(*said)
