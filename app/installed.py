"""The way into the installed app: Timbrescope.app from the disk image, which holds its own Python (scripts/make_installer.py).
Nothing here runs from a checkout, whose Timbrescope.app is the launcher of scripts/make_app.py.

Opened (a double-click, or its program Contents/MacOS/Timbrescope run with the options of python -m app), it does what
that launcher does: the app is started with --front-if-running, so opening it while Timbrescope runs brings the running
window to the front; what it prints goes to ~/.timbrescope/app.log, between a start line and an exit line with the exit
code; and a start that fails shows an alert with the cause (none with --headless, which may have nobody at the screen).

Its program also takes the place of `python` where the program starts a process of its own (sys.executable -m NAME: the
parts of a self-test, the guard that puts an audio device's settings back) and for a script's author: with -m and one of
MODULES first, it runs that module as `python -m NAME` would, and prints where it is run."""
from __future__ import annotations

import datetime as _dt
import importlib
import multiprocessing
import os
import platform
import subprocess
import sys
import traceback
from pathlib import Path

from . import APP_NAME, CONFIG_DIR, uninstall

OLDEST_MACOS = "13.3"               # what the window needs: scripts/make_installer.py builds for it
MODULES = {"app": "app.__main__", "app.client": "app.client", "dac.sink.guard": "dac.sink.guard"}
LOG = CONFIG_DIR / "app.log"
ALREADY_RUNNING = 3                 # app.__main__.ALREADY_RUNNING: that start has said so in an alert of its own


def _alert(title: str, text: str) -> None:
    """A native alert (given up after two minutes). As app.__main__._alert, but here even when that can't be imported."""
    try:
        subprocess.run(["/usr/bin/osascript", "-e", "on run argv", "-e",
                        "display alert (item 1 of argv) message (item 2 of argv) giving up after 120", "-e", "end run",
                        title, text], capture_output=True, timeout=130)
    except (OSError, subprocess.SubprocessError):
        pass


def _log_line(log: Path, text: str) -> None:
    try:
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"=== {_dt.datetime.now():%Y-%m-%d %H:%M:%S} {text}\n")
    except OSError:
        pass


def _print_to(log: Path) -> None:
    """Standard output and error to the end of the log, for this process and those it starts. Left as they are when the
    log can't be written."""
    try:
        fd = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    except OSError:
        return
    for stream in (sys.stdout, sys.stderr):
        if stream is not None:
            stream.flush()
    os.dup2(fd, 1)
    os.dup2(fd, 2)
    if fd > 2:
        os.close(fd)
    # (opened from the Finder there is no locale to take the encoding from)
    sys.stdout = open(1, "w", encoding="utf-8", errors="backslashreplace", closefd=False)
    sys.stderr = open(2, "w", encoding="utf-8", errors="backslashreplace", buffering=1, closefd=False)


def _last_said(log: Path, start: int) -> str:
    """The last line that this start wrote in the log: of a failure, its cause."""
    try:
        with open(log, "rb") as f:
            f.seek(start)
            lines = [x.strip() for x in f.read().decode("utf-8", "replace").splitlines()]
    except OSError:
        return ""
    said = [x for x in lines if x and not x.startswith("=== ")]
    return said[-1][:400] if said else ""


def _code(e: SystemExit) -> int:
    """The exit code of a SystemExit, as Python gives it to the system."""
    if e.code is None or isinstance(e.code, int):
        return e.code or 0
    print(e.code, file=sys.stderr)
    return 1


def _own_font_list() -> None:
    """Matplotlib's list of the Mac's fonts in the app's own folder, not in ~/.matplotlib, which other programs share: what
    the app writes for itself is then all its own, and goes with it when it is uninstalled (app/uninstall.py)."""
    os.environ.setdefault("MPLCONFIGDIR", str(CONFIG_DIR / "matplotlib"))


def _one_blas_thread() -> None:
    """The app's NumPy, the one that runs on macOS 13.3, brings OpenBLAS, which starts a thread for every core and keeps them
    all busy waiting for the next of our many small products and fits. That took ten times the processor's time for the same
    calculation, and the more else the Mac did, the longer it took. One thread also gives the same figures on any Mac."""
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")


def open_app(args, run=None, log: Path = LOG, alert=_alert) -> int:
    """The app opened: the exit code. `run` stands in for app.__main__.main."""
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    _log_line(log, "start")
    try:
        start = log.stat().st_size
    except OSError:
        start = 0
    _print_to(log)
    try:
        if run is None:
            run = importlib.import_module(MODULES["app"]).main
        code = run(["--front-if-running", *args])
    except SystemExit as e:
        code = _code(e)
    except BaseException:                                # noqa: BLE001  (said in the log and in the alert)
        traceback.print_exc()
        code = 1
    sys.stdout.flush()
    sys.stderr.flush()
    cause = _last_said(log, start) if code else ""
    _log_line(log, f"exit {code}")
    if code not in (0, ALREADY_RUNNING) and "--headless" not in args:
        alert(f"{APP_NAME} stopped with an error ({code})",
              (cause + "\n\n" if cause else "") + "What it said is at the end of ~/.timbrescope/app.log.")
    return code


def run_module(name: str, args) -> int:
    """`python -m name args`, for the modules of MODULES: the exit code."""
    if name not in MODULES:
        print(f"{APP_NAME}'s program runs these modules with -m: {', '.join(MODULES)}; not {name or 'none'}.", file=sys.stderr)
        return 2
    sys.argv = [name, *args]
    try:
        return importlib.import_module(MODULES[name]).main(list(args))
    except SystemExit as e:
        return _code(e)


def too_old(version: str) -> bool:
    """Whether this macOS is older than the app can run on. (Not told, it is not: the start then shows.)"""
    def numbers(text):
        return tuple(int(x) for x in (text.split(".") + ["0", "0"])[:3])
    try:
        return numbers(version) < numbers(OLDEST_MACOS)
    except ValueError:
        return False


def main(argv=None) -> int:
    multiprocessing.freeze_support()                   # (first: a helper process of Python's own starts this program again)
    args = list(sys.argv[1:] if argv is None else argv)
    version = platform.mac_ver()[0]
    if too_old(version):                               # before a library is loaded that this macOS doesn't have what it needs for
        text = f"{APP_NAME} needs macOS {OLDEST_MACOS} or later. This Mac has macOS {version}."
        print(text, file=sys.stderr, flush=True)
        if args[:1] != ["-m"] and "--headless" not in args:
            _alert(f"{APP_NAME} can’t open on this Mac", text)
        return 1
    uninstall.remember_start()
    _own_font_list()
    _one_blas_thread()                                 # (before NumPy is loaded)
    if args[:1] == ["-m"]:
        return run_module(args[1] if len(args) > 1 else "", args[2:])
    return open_app(args)
