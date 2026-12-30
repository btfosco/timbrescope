"""python -m app: Timbrescope (the window, the local API, the analyzer).

  python -m app               open the window; connect to the QA403 if it's plugged in
  python -m app --demo        a simulated QA403 (a balanced stereo loopback): no hardware needed
  python -m app --headless    no window, the API only: for scripts (docs/api.md)
  python -m app --smoke       the window clicks through every page and measurement by itself on the demo (app/ui/js/
                              selftest.js), in shards run all at once, each in a process with a hidden window and a
                              throwaway data folder of its own; exits 0 if everything passed (--smoke --smoke-serial: the
                              whole sequence in one window; --smoke-shard NAME: one shard)
  python -m app --smoke-hw    the same on the QA403 with the outputs off, in one window: no tone plays, so no hookup is needed

The window opens on the Projects page (New, Open), unless a project is given or the preference to
reopen the last one is on. Options: --port N (default 8403, or a free one if a program other than Timbrescope holds
it), --project PATH (open that project), --projects-dir PATH (the projects folder, default ~/Documents/Timbrescope),
--rate 48000|96000|192000, --no-connect (don't connect at start), --standard-title-bar (the window keeps its own title
bar; its three buttons are otherwise in the app's bar), --front-if-running (see below).
Each start writes the address and a fresh token to ~/.timbrescope/api.json (readable by you only). Only one runs at a
time: while another Timbrescope runs (the one api.json names answers, or one holds the port asked for), a start is
refused, naming it (pid, port, the project it has open) and how to quit it, and exits 3; a self-test is the exception.
A start from Timbrescope.app (its launcher passes --front-if-running, and is told as the start's parent in any case)
is no refusal: the one that runs is asked to bring its window to the front (POST /api/v1/window/front), and the new
start exits 0 with no alert. When that can't be done (the one that runs is headless, or doesn't answer the request),
the start is refused as above.

The red button, Cmd-W and Quit ask first while a measurement runs or a tone plays (the window puts the question).

However the app is ended (the window closed, Quit or Cmd-Q, the Dock, POST /api/v1/quit, Ctrl-C, SIGTERM, SIGHUP, a
logout, restart or shut-down), it goes through the same shutdown: a running job cancelled, the analyzer's outputs
silenced and disarmed and its stream stopped, and a line in ~/.timbrescope/events.log saying why it stopped, then one
with its exit code."""
from __future__ import annotations

import argparse
import faulthandler
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import weakref
from pathlib import Path

from dac.native import installed_app

from . import APP_NAME, APP_VERSION, LEGACY_CONFIG_DIR, adopt_legacy_config
from . import releases
from . import settings as ST
from .controller import ApiError, Controller
from .server import API_FILE, DEFAULT_PORT, AppServer
from .store import CONFIG_DIR, DEFAULT_ROOT, Store, trash_folder


# The computer's audio layer the app asks for by name (app.controller.Controller._audio_hal): Core Audio on a Mac; none
# for a self-test (it never reaches the computer's audio devices) or elsewhere. TIMBRESCOPE_AUDIO_LAYER names another:
# "off" for none, "fake:<state file>" for the fake devices of dac.sink.fakehal.
AUDIO_LAYER_ENV = "TIMBRESCOPE_AUDIO_LAYER"


def _audio_layer(smoke) -> "str | None":
    if smoke:
        return None
    asked = os.environ.get(AUDIO_LAYER_ENV, "").strip()
    if asked:
        return None if asked.lower() in ("off", "none", "0") else asked
    return "coreaudio" if sys.platform == "darwin" else None


def _args(argv):
    ap = argparse.ArgumentParser(prog="python -m app", description="Timbrescope: window, local API and analyzer for the QA403.",
                                 epilog=__doc__.split("\n\n", 1)[1] if __doc__ else None, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--demo", action="store_true", help="use a simulated QA403, wired as a balanced stereo loopback unless the project names another demo device (no hardware)")
    ap.add_argument("--headless", action="store_true", help="no window: serve the API only")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"API port (default {DEFAULT_PORT})")
    ap.add_argument("--projects-dir", "--data-dir", dest="data_dir", help="the projects folder (default ~/Documents/Timbrescope)")
    ap.add_argument("--project", help="open this project (its folder) at start")
    ap.add_argument("--rate", type=int, choices=(48000, 96000, 192000), help="sample rate at start")
    ap.add_argument("--no-connect", action="store_true", help="don't connect to the analyzer at start")
    ap.add_argument("--smoke", action="store_true", help="hidden self-test in demo mode, then exit")
    ap.add_argument("--smoke-hw", action="store_true", help="hidden self-test on the QA403 with the outputs off, then exit")
    ap.add_argument("--standard-title-bar", action="store_true", help="keep the window's standard title bar (the close, minimise and zoom buttons are otherwise in the app's own bar)")
    ap.add_argument("--front-if-running", action="store_true", help="when Timbrescope already runs with its window, bring that window to the front and exit 0, with no alert, rather than refuse to start (Timbrescope.app starts the app this way)")
    ap.add_argument("--smoke-serial", action="store_true", help="with --smoke: run the demo self-test as one sequence in one window, in real time (about fifteen minutes)")
    ap.add_argument("--smoke-shard", metavar="NAME", choices=tuple(SMOKE_SHARDS), help="only this shard of the demo self-test, in this process: " + ", ".join(SMOKE_SHARDS))
    ap.add_argument("--smoke-timeout", type=float, default=None, help=f"time limit in seconds for each shard of a self-test (default {SMOKE_SHARD_TIMEOUT:g}), or for the whole self-test with --smoke-serial (default {SMOKE_TIMEOUT:g}) or --smoke-hw (default {SMOKE_HW_TIMEOUT:g})")
    ap.add_argument("--smoke-report", help=argparse.SUPPRESS)       # a shard's result, as JSON, for the run that started it
    args = ap.parse_args(argv)
    # An option that says how a self-test runs, given without the self-test it belongs to, would be passed over and the
    # ordinary app would start, on the analyzer: said here instead (exit 2), before anything is opened.
    if args.smoke_serial and (args.smoke_hw or not args.smoke):
        ap.error("--smoke-serial works only with the demo self-test: use --smoke --smoke-serial")
    if not (args.smoke or args.smoke_hw or args.smoke_shard):
        for name, given in (("--smoke-timeout", args.smoke_timeout), ("--smoke-report", args.smoke_report)):
            if given is not None:
                ap.error(f"{name} needs a self-test: add --smoke, --smoke-shard NAME or --smoke-hw")
    return args


# The demo self-test's shards (app/ui/js/selftest.js, shards()), started all at once, each in a process of its own, and
# how fast each one's simulated analyzer runs against the clock: real time (1) for the shards whose steps watch it (live
# mode, a sweep seen growing, a measurement's own progress, a sequence's progress line), SMOKE_FAST times faster for the
# rest. Sped up, the analyzer gives the same data, only sooner, and the waits for it to settle shorten with it
# (qa403.fake, QA403.pace).
SMOKE_FAST = 64.0
SMOKE_SHARDS = {"start": SMOKE_FAST, "live": 1.0, "progress": 1.0, "sweeps": SMOKE_FAST, "more": SMOKE_FAST,
                "report": SMOKE_FAST, "views": SMOKE_FAST, "recipes": SMOKE_FAST, "readings": SMOKE_FAST, "files": SMOKE_FAST,
                "window": SMOKE_FAST, "dac": SMOKE_FAST, "dacmore": SMOKE_FAST, "dacfile": SMOKE_FAST}
SMOKE_SHARD_TIMEOUT = 300.0         # seconds a shard may take (the longest takes about a minute, all of them at once)
SMOKE_TIMEOUT = 1500.0              # seconds the whole sequence in one window may take (--smoke-serial)
SMOKE_HW_TIMEOUT = 900.0            # seconds the analyzer's own sequence may take (--smoke-hw), as it always had
SMOKE_GRACE_S = 60.0                # and a shard's process this much longer to report and end, before it is stopped
SMOKE_STOP_S = 30.0                 # seconds the shards have, once told to stop, to say how far they got and clear away


def _step_lines(report) -> list:
    """A self-test's steps, a line each (ok or FAIL, the step, its seconds, what it found or why it failed), and the
    window's errors; first a line saying so when it didn't finish."""
    if not report:
        return []
    out = [] if report.get("done", True) else ["Self-test didn't finish; it got this far (page " + str(report.get("visibility")) + "):"]
    for s in report.get("steps", []):
        mark = "ok  " if s.get("ok") else "FAIL"
        out.append(f"  {mark} {s['name']:<55} {s.get('ms', 0) / 1000:6.1f} s  {s.get('detail') or s.get('error', '')}")
    out.extend(f"  window error: {e}" for e in report.get("errors", []))
    return out


def _print_selftest(report) -> None:
    if not report:
        print("Self-test: no result (the window never reported).")
        return
    for line in _step_lines(report):
        print(line)
    print("Self-test", "passed" if report.get("ok") else "FAILED", f"({report.get('mode')})")


def _smoke_parallel(args) -> int:
    """python -m app --smoke: every shard of the demo self-test at once, each a process of its own (python -m app --smoke
    --smoke-shard NAME, its own throwaway data and config folders, a free port, a hidden window), then their steps grouped
    by shard, one result line, the wall time and each shard's. A shard that fails doesn't stop the others; exits 0 only
    if every shard passed. The shards' logs and results are kept in a folder
    (said) when one fails, else thrown away; each shard removes its own data folder as it ends.

    Stopped (Ctrl-C, or SIGTERM or SIGHUP to it), it tells every shard still running to stop as that signal tells the
    app (each says how far it got and clears its folder away), gives them SMOKE_STOP_S to do so (told again, it doesn't
    wait), stops any left, then says how far each got and clears its own folder away, theirs inside it: nothing is left
    behind. Exits 1."""
    import time
    timeout = args.smoke_timeout or SMOKE_SHARD_TIMEOUT
    work = Path(tempfile.mkdtemp(prefix="qa403-smoke-shards-"))
    env = dict(os.environ)          # the shards run this same code, wherever it was started from
    here = str(Path(__file__).resolve().parents[1])
    env["PYTHONPATH"] = here + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["TMPDIR"] = str(work)       # a shard's throwaway folders inside this run's: whatever a shard leaves goes with it
    print(f"{APP_NAME} {APP_VERSION} · self-test (demo): {len(SMOKE_SHARDS)} shards at once, each in a hidden window of its own", flush=True)
    t0 = time.monotonic()
    runs, left, stopped = {}, set(), None

    def ended(name, code):
        r = runs[name]
        r.update(code=code, seconds=time.monotonic() - r["start"])
        r["log"].close()
        left.discard(name)
        print(f"  shard {name} ended in {r['seconds']:.0f} s" + ("" if code == 0 else f" (exit {code})"), flush=True)

    class Stop(Exception):
        pass

    def on_signal(signum, frame):
        raise Stop(SIGNAL_WORDS.get(signum, f"signal {signum}"))

    def handle(sig, how):                            # (only the main thread may: elsewhere the signals stay as they are)
        try:
            before.setdefault(sig, signal.signal(sig, how))
        except ValueError:
            pass

    caught = [sig for sig in (signal.SIGTERM, signal.SIGHUP) if signal.getsignal(sig) is not signal.SIG_IGN]
    before = {}
    for sig in caught:                               # (Ctrl-C: Python's KeyboardInterrupt, as ever)
        handle(sig, on_signal)
    try:
        try:
            for name in SMOKE_SHARDS:
                log = open(work / f"{name}.log", "w", encoding="utf-8")
                cmd = [sys.executable, "-m", "app", "--smoke", "--smoke-shard", name, "--smoke-timeout", f"{timeout:g}",
                       "--smoke-report", str(work / f"{name}.json")]
                runs[name] = {"log": log, "start": time.monotonic()}
                runs[name]["proc"] = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, cwd=here)
                left.add(name)
            while left:
                for name in sorted(left):
                    r = runs[name]
                    code = r["proc"].poll()
                    if code is None and time.monotonic() - r["start"] > timeout + SMOKE_GRACE_S:
                        r["proc"].kill()                 # it didn't end, even after its own time ran out
                        code, r["killed"] = r["proc"].wait(), True
                    if code is not None:
                        ended(name, code)
                if left:
                    time.sleep(0.2)
        except (KeyboardInterrupt, Stop) as e:
            stopped = str(e) if isinstance(e, Stop) else SIGNAL_WORDS[signal.SIGINT]
        if stopped:                                  # every shard still running told to stop, as the signal tells the app
            again = []
            for sig in [signal.SIGINT] + caught:     # told again: no more waiting
                handle(sig, lambda signum, frame: again.append(signum))
            left.update(n for n in runs if "proc" in runs[n] and "code" not in runs[n])   # (one started as it was stopped)
            print(f"Stopping: {stopped}; telling the {len(left)} shards still running to stop", flush=True)
            for name in [n for n in runs if "proc" not in runs[n]]:      # (one stopped as it was being started)
                runs[name]["log"].close()
                runs[name].update(code=None, seconds=0.0)
            for name in sorted(left):
                runs[name]["stopped"] = True
                try:
                    runs[name]["proc"].send_signal(signal.SIGTERM)
                except OSError:
                    pass
            end = time.monotonic() + SMOKE_STOP_S
            while left and not again and time.monotonic() < end:
                for name in sorted(left):
                    code = runs[name]["proc"].poll()
                    if code is not None:
                        ended(name, code)
                time.sleep(0.1)
            for name in sorted(left):                # still not ended: stopped at once
                runs[name]["proc"].kill()
                ended(name, runs[name]["proc"].wait())
    finally:
        for sig, was in before.items():
            signal.signal(sig, was)
    wall = time.monotonic() - t0
    failed = []
    for name, r in runs.items():
        try:
            got = json.loads((work / f"{name}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            got = {}
        rep = got.get("report")
        speed = SMOKE_SHARDS[name]
        print(f"Shard {name} ({'real time' if speed == 1 else f'the simulated analyzer {speed:g} times faster'}) · {r['seconds']:.1f} s")
        for line in _step_lines(rep):
            print(line)
        ok = bool(rep and rep.get("ok")) and r["code"] == 0
        if not ok:
            failed.append(f"  {name}: {_shard_failure(rep, r, stopped)}")
            if stopped:
                continue                             # (its output goes with the rest)
            print(f"  (its whole output: {work / (name + '.log')})")
            tail = [ln.rstrip() for ln in (work / f"{name}.log").read_text(encoding="utf-8", errors="replace").splitlines()]
            for ln in [ln for ln in tail if not ln.startswith(("  ok ", "  FAIL "))][-14:]:
                print("    |", ln)
    if stopped:
        print(f"Self-test stopped (demo): {stopped}, with {len(failed)} of {len(runs)} shards not through" + (":" if failed else ""))
        for line in failed:
            print(line)
    elif failed:
        print("Self-test FAILED (demo), in", len(failed), "of", len(runs), "shards:")
        for line in failed:
            print(line)
    else:
        print("Self-test passed (demo)")
    if stopped or not failed:
        shutil.rmtree(work, ignore_errors=True)
    print(f"Wall time {wall:.1f} s · " + ", ".join(f"{n} {r['seconds']:.1f} s" for n, r in runs.items()), flush=True)
    return 1 if failed or stopped else 0


def _smoke_timeout(args, smoke) -> float:
    """Seconds a self-test in this process may take: --smoke-timeout, else a shard's (SMOKE_SHARD_TIMEOUT), the
    analyzer's sequence's as it always was (--smoke-hw, SMOKE_HW_TIMEOUT), or the whole demo sequence's (--smoke-serial)."""
    return args.smoke_timeout or (SMOKE_SHARD_TIMEOUT if args.smoke_shard else SMOKE_HW_TIMEOUT if smoke == "hw" else SMOKE_TIMEOUT)


def _shard_failure(rep, r, stopped=None) -> str:
    """Why a shard didn't pass, in words: its failing step and why, else what ended it (`r`: its process's code, killed
    for taking too long, stopped with the rest), else the window's error outside any step, else that it didn't finish."""
    bad = [s for s in (rep or {}).get("steps", []) if not s.get("ok")]
    if bad:
        return "; ".join(f"{s['name']}: {s.get('error', '')}" for s in bad)
    if r.get("stopped"):
        return f"stopped with the rest ({stopped})" if stopped else "stopped with the rest"
    if r.get("killed"):
        return "stopped, it took too long"
    if r.get("code") is None:
        return "not started"
    if rep and rep.get("done", True):
        errors = rep.get("errors") or []
        if errors:
            more = f" (and {len(errors) - 1} more)" if len(errors) > 1 else ""
            return f"every step passed, but the window reported an error outside them: {str(errors[0])[:200]}{more}"
        if r.get("code"):
            return f"every step passed, but its process ended with exit {r['code']}"
    if rep:
        return "didn't finish"
    return f"no result (the window never reported; exit {r.get('code')})"


def _dress_as_app() -> None:
    """The menu bar and the Dock say Timbrescope, with its icon, rather than Python (the app runs on the venv's Python)."""
    try:
        from AppKit import NSApplication, NSImage
        from Foundation import NSBundle
        info = NSBundle.mainBundle().infoDictionary()
        if info is not None:
            info["CFBundleName"] = APP_NAME
        icon = Path(__file__).parent / "ui" / "icon.png"
        if icon.exists():
            NSApplication.sharedApplication().setApplicationIconImage_(NSImage.alloc().initWithContentsOfFile_(str(icon)))
    except Exception:
        pass


def _keep_running_hidden(window, early: bool = True) -> None:
    """A self-test runs in a hidden window. WebKit throttles a hidden page's timers to about a second, and now and then
    stops them altogether: the heartbeat went 1 s, 2 s, then quiet, and the test timed out (10 Nov 2026, about one run in
    four, then every hw run; sampled, the web content process sat idle: its timers had stopped, nothing was looping).
    So the self-test window turns off WebKit's hidden-page timer throttling, its growing throttling and its process
    suppression (WKPreferences SPI, guarded), and the public inactiveSchedulingPolicy = none: before the page loads, and
    again once it has. Set only once it had loaded, the page could still be suspended a few seconds in (17 Nov 2026,
    shards of the self-test started from a program in the background, the app never active: WKWebView._isSuspended
    turned true about 7 s in, and the page never ran again); set before it loads, it isn't. early False: once it has
    loaded only (the analyzer's self-test, --smoke-hw, as it always had).
    Only the hidden self-test window: a window someone looks at keeps WebKit's defaults."""
    said = []

    def apply():
        try:
            from webview.platforms.cocoa import BrowserView
            views = [i.webview for i in BrowserView.instances.values()]
            for wv in views:
                prefs = wv.configuration().preferences()       # the configuration is a copy; its preferences aren't
                done = []
                if prefs.respondsToSelector_("setInactiveSchedulingPolicy:"):
                    prefs.setInactiveSchedulingPolicy_(2)      # WKInactiveSchedulingPolicyNone
                    done.append("inactive scheduling none")
                # WebKit's own switches for a hidden page's timers (SPI, used only for this hidden self-test window)
                for sel, label in (("_setHiddenPageDOMTimerThrottlingEnabled:", "no hidden-page timer throttling"),
                                   ("_setHiddenPageDOMTimerThrottlingAutoIncreases:", "no growing throttling"),
                                   ("_setPageVisibilityBasedProcessSuppressionEnabled:", "no process suppression")):
                    if prefs.respondsToSelector_(sel):
                        getattr(prefs, sel.replace(":", "_"))(False)
                        done.append(label)
                if not said:                              # (said once: the same again once the page has loaded)
                    said.append(True)
                    print("Self-test window:", ", ".join(done) or "no WebKit switches available", flush=True)
            if not views:
                print("Self-test window: no web view to keep running", flush=True)
        except Exception as e:
            print("Self-test window: couldn't keep it running:", e, flush=True)

    def loaded():
        try:
            from PyObjCTools import AppHelper
            AppHelper.callAfter(apply)
        except Exception:
            pass

    if early:
        window.events.before_show += apply         # on the main thread, the web view made, its page not yet asked for
    window.events.loaded += loaded


QUIT_WORDS = "asked to quit (Quit or Cmd-Q, the Dock, or a quit request from another program)"
SIGNAL_WORDS = {signal.SIGINT: "Ctrl-C (SIGINT)", signal.SIGTERM: "a signal to stop (SIGTERM)",
                signal.SIGHUP: "a hang-up signal (SIGHUP: the terminal it ran in closed, or one was sent)"}
NS_TERMINATE_CANCEL, NS_TERMINATE_NOW = 0, 1
# A quit Apple Event's reason (its kAEQuitReason attribute, 'why?'), as loginwindow sets it on a logout, a restart or a
# shut-down; an ordinary Quit has none.
SYSTEM_QUIT_WORDS = {"logo": "the Mac is logging out", "rlgo": "the Mac is logging out",
                     "rrst": "the Mac is restarting", "rest": "the Mac is restarting",
                     "rsdn": "the Mac is shutting down", "shut": "the Mac is shutting down"}
_delegate_class: list = []          # the app delegate below, made once (an Objective-C class can only be defined once)


def _four(code: str) -> int:
    return int.from_bytes(code.encode("mac_roman"), "big")


def _system_quit():
    """Why macOS asks the app to quit, in words, when it is a logout, a restart or a shut-down (read from the quit
    Apple Event being handled); None for an ordinary Quit (the menu, Cmd-Q, the Dock, another program's quit)."""
    try:
        from Foundation import NSAppleEventManager
        ev = NSAppleEventManager.sharedAppleEventManager().currentAppleEvent()
        if ev is None or (ev.eventClass(), ev.eventID()) != (_four("aevt"), _four("quit")):
            return None
        d = ev.attributeDescriptorForKeyword_(_four("why?")) or ev.paramDescriptorForKeyword_(_four("why?"))
        v = (d.typeCodeValue() or d.enumCodeValue()) if d is not None else 0
        return SYSTEM_QUIT_WORDS.get(v.to_bytes(4, "big").decode("mac_roman")) if v else None
    except Exception:                                    # noqa: BLE001  (unreadable: an ordinary Quit)
        return None


def _closing(ctl, why: dict):
    """The window's closing event: the red button or Cmd-W, or Quit (on_terminate asks the window first, `why` saying
    so). While a measurement runs or a tone plays, the person is asked first (ctl.ask_before_quitting): False calls the
    close off, and the window puts the question, with Quit and Keep running. A logout, a restart or a shut-down never
    asks. Otherwise the app says why it is stopping, and the close goes ahead (None)."""
    if not why.get("system") and ctl.ask_before_quitting(why.get("how") or "the window's close button or Cmd-W"):
        return False
    ctl.stopping(why.get("cause") or "the window was closed")
    return None


def _every_quit_closes_the_window(window, close, ctl, report=print, end_now=None) -> None:
    """In the window, every way of quitting ends as closing the window does, so main() shuts down as it always does
    (the job cancelled, the outputs silenced and disarmed, the stream stopped, the logs written).

    Quit (the menu item and Cmd-Q, the Dock, a quit Apple Event, and Ctrl-C through PyObjC's handler) sends AppKit's
    terminate:, whose delegate pywebview answers YES: AppKit then ends the process itself and main() never gets back
    control. Here the delegate asks the window as before (its closing event: the window's place is kept), says why the
    app is stopping, closes the window and answers Cancel; webview.start() returns and main()'s shutdown runs. SIGTERM
    and SIGHUP (which would otherwise end the process at once) and SIGINT do the same through the run loop
    (PyObjCTools.MachSignals). SIGHUP is left alone when it was set to be ignored (nohup). A signal is handled only
    while the run loop is in its default mode: one sent while a native dialog is open waits until the dialog closes.

    A logout, a restart or a shut-down sends the same quit, with its reason: Cancel would stop it (macOS would say the
    app interrupted it), so there the shutdown is run at once (`end_now`, given why) and the answer is Now: AppKit
    ends the process. Answering Later instead keeps AppKit in a loop of its own that the window's closing doesn't end
    (tried: run() never returned).

    The red button, Cmd-W and Quit ask first while a measurement runs or a tone plays (_closing): the close is called
    off and the window puts the question; its Quit answers POST /api/v1/quit/answer, which closes the window as POST
    /api/v1/quit does (window.destroy, no closing event: nothing asks again). The signals never ask."""
    import objc
    from PyObjCTools import AppHelper, MachSignals
    from webview.platforms.cocoa import BrowserView

    why = {"cause": None, "system": False, "how": None}

    def closing():
        out = _closing(ctl, why)
        if out is False:                               # the window puts the question: bring it to the front to be seen
            try:
                import AppKit
                AppKit.NSApp.activateIgnoringOtherApps_(True)
            except Exception:                          # noqa: BLE001
                pass
        return out

    window.events.closing += closing

    def on_terminate():
        system = _system_quit()
        why.update(cause=system or QUIT_WORDS, system=bool(system), how="Quit")
        try:
            stay = not all(BrowserView.should_close(i.pywebview_window) for i in list(BrowserView.instances.values()))
        finally:
            why.update(cause=None, system=False, how=None)
        if stay:
            return NS_TERMINATE_CANCEL
        if system and end_now is not None:             # the Mac waits on this answer: shut down here, then let AppKit end
            end_now(system)
            return NS_TERMINATE_NOW
        ctl.stopping(QUIT_WORDS)
        close()
        return NS_TERMINATE_CANCEL

    if not _delegate_class:
        base = BrowserView.AppDelegate

        class TimbrescopeAppDelegate(base):
            def applicationShouldTerminate_(self, app):
                hook = getattr(TimbrescopeAppDelegate, "hook", None)
                if hook is None:
                    return objc.super(TimbrescopeAppDelegate, self).applicationShouldTerminate_(app)
                try:
                    return hook()
                except Exception as e:                   # never stuck open: pywebview's own answer, as before
                    report(f"Quit: {type(e).__name__}: {e}")
                    return objc.super(TimbrescopeAppDelegate, self).applicationShouldTerminate_(app)
        _delegate_class.append(TimbrescopeAppDelegate)
    _delegate_class[0].hook = staticmethod(on_terminate)
    BrowserView.AppDelegate = _delegate_class[0]            # made when the window is (BrowserView.__init__)

    def on_signal(signum):
        ctl.stopping(SIGNAL_WORDS.get(signum, f"signal {signum}"))
        close()

    MachSignals.signal(signal.SIGTERM, on_signal)
    if signal.getsignal(signal.SIGHUP) is not signal.SIG_IGN:
        MachSignals.signal(signal.SIGHUP, on_signal)
    # pywebview sets its own Ctrl-C handler just before the run loop starts; this one takes over once the loop runs
    AppHelper.callAfter(MachSignals.signal, signal.SIGINT, on_signal)


def _self_test_stays_out_of_the_way() -> None:
    """A self-test's hidden window takes no place in the Dock and never comes to the front (several run at once, while
    someone may be at work in another app), and its process isn't put to sleep while it runs in the background (App Nap
    slows a background app's timers: the self-test waits on them)."""
    try:
        import AppKit
        import webview.platforms.cocoa  # noqa: F401  (pywebview sets an ordinary app's policy as it loads: first, then this)
        from Foundation import NSActivityUserInitiatedAllowingIdleSystemSleep, NSProcessInfo
        AppKit.NSApplication.sharedApplication().setActivationPolicy_(AppKit.NSApplicationActivationPolicyProhibited)
        _activity.append(NSProcessInfo.processInfo().beginActivityWithOptions_reason_(
            NSActivityUserInitiatedAllowingIdleSystemSleep, "the self-test runs"))
    except Exception as e:                               # noqa: BLE001  (it runs all the same, as before)
        print("Self-test window: left as it was:", e, flush=True)


_activity: list = []                # a self-test's hold on App Nap (kept for the life of the process)


def _window(srv: AppServer, smoke, timeout: float, merged_title: bool = True, shard: str | None = None, uninstalling=None) -> int:
    import webview

    if smoke == "demo":                            # (the analyzer's self-test, --smoke-hw, as it always had)
        _self_test_stays_out_of_the_way()
    else:
        _dress_as_app()

    url = srv.url + (f"/?selftest={smoke}" + (f"&shard={shard}" if shard else "") if smoke else "/")
    # The window comes back where it was left and as large (a self-test's window is always the same size).
    place_file = CONFIG_DIR / "window.json"
    place = {}
    if not smoke:
        try:
            saved = json.loads(place_file.read_text(encoding="utf-8"))
            if 1024 <= int(saved["width"]) <= 8000 and 700 <= int(saved["height"]) <= 5000:
                place = {"width": int(saved["width"]), "height": int(saved["height"])}
                if isinstance(saved.get("x"), (int, float)) and isinstance(saved.get("y"), (int, float)) and -50 <= saved["x"] <= 8000 and 0 <= saved["y"] <= 5000:
                    place.update(x=int(saved["x"]), y=int(saved["y"]))
        except (OSError, ValueError, KeyError, TypeError):
            place = {}
    window = webview.create_window(APP_NAME, url, min_size=(1024, 700), hidden=bool(smoke), background_color="#0E1014", text_select=True,
                                   **{"width": 1440, "height": 980, **place})
    if not smoke:
        def remember_place():
            try:
                place_file.parent.mkdir(parents=True, exist_ok=True)
                place_file.write_text(json.dumps({"width": window.width, "height": window.height, "x": window.x, "y": window.y}), encoding="utf-8")
            except Exception:
                pass
        window.events.closing += remember_place

    def close():
        try:
            window.destroy()
        except Exception:
            pass
        try:                                         # the run loop stops only once an event comes after the window has
            from PyObjCTools import AppHelper        # closed: one is sent, so a quiet hidden window ends as well
            AppHelper.callAfter(_nudge)
        except Exception:
            pass

    srv.on_quit = close
    if smoke:
        _keep_running_hidden(window, early=smoke == "demo")

    def choose_folder(start: str, kind: str = "folder", types=None, name=None):
        """A native dialog: choose a folder, a file to open, where to save one (with a name to suggest), or a project to import."""
        if kind == "project":
            import AppKit
            return _on_main(lambda: _project_panel(AppKit.NSOpenPanel.openPanel(), start or str(Path.home() / "Documents")))
        import webview as wv
        fd = getattr(wv, "FileDialog", None)
        k = {"folder": fd.FOLDER if fd else wv.FOLDER_DIALOG, "open": fd.OPEN if fd else wv.OPEN_DIALOG,
             "save": fd.SAVE if fd else wv.SAVE_DIALOG}[kind]
        kw = {"directory": start or str(Path.home() / "Documents")}
        if types:
            kw["file_types"] = tuple(types)
        if kind == "save" and name:
            kw["save_filename"] = name
        r = window.create_file_dialog(k, **kw)
        return (r[0] if isinstance(r, (list, tuple)) else r) if r else None

    srv.dialog = choose_folder
    if smoke:
        def watch():
            ended = srv.selftest_event.wait(timeout)
            srv.ctl.stopping("the self-test ended" if ended else "the self-test ran out of time")
            close()
        threading.Thread(target=watch, name="qa403-smoke-watch", daemon=True).start()

    def end_now(cause):                              # a logout, restart or shut-down: AppKit ends the process once answered
        _shut_down(srv.ctl, srv, cause, 0)

    try:
        _every_quit_closes_the_window(window, close, srv.ctl, lambda text: print(text, flush=True), end_now)
    except Exception as e:                           # the app still runs; only Quit and the signals end it as before
        print("Quit: left as pywebview has it:", e, flush=True)
    storage = CONFIG_DIR / "webview"
    if not smoke:
        storage.mkdir(parents=True, exist_ok=True)
    menu = None
    if not smoke:                                    # the menu bar: every command of the window, with its key (app/menus.py)
        try:
            from . import menus as MN
            menu = MN.build(window, uninstalling.chosen if uninstalling is not None else None)
            MN.install(lambda text: print(text, flush=True))
            MN.follow(window, lambda text: print(text, flush=True))      # greyed out when a command would do nothing, ticked when in force
        except Exception as e:
            print("Menu bar: not built:", e, flush=True)
            menu = None
        if merged_title:                             # the window's three buttons in the app's own bar (app/titlebar.py); it puts the standard bar back if it can't
            try:
                from . import titlebar as TB
                TB.install(window, lambda text: print(text, flush=True))
            except Exception as e:
                print("Title bar: left as the standard one:", e, flush=True)
    webview.start(private_mode=bool(smoke), storage_path=None if smoke else str(storage), **({"menu": menu} if menu else {}))
    if smoke:
        _print_selftest(srv.selftest)
        report_file = getattr(srv, "selftest_report_file", None)
        if report_file:                              # a shard's result, for the run that started it (its trace is in its output)
            try:
                Path(report_file).write_text(json.dumps({"report": srv.selftest}, default=str), encoding="utf-8")
            except OSError as e:
                print("Self-test: couldn't write its result:", e, flush=True)
        if srv.selftest and not srv.selftest.get("done", True) and srv.selftest_trace:
            print("Last progress posts (time, heartbeat, step, steps done):")
            for row in srv.selftest_trace[-6:]:
                print("  ", *row)
            rt = srv.request_trace or {}
            print("Requests still in flight (started, method, path):", list(rt.get("inflight", {}).values()) or "none")
            print("Last requests done (started, method, path, seconds):")
            for row in (rt.get("done") or [])[-12:]:
                print("  ", *row)
        return 0 if srv.selftest and srv.selftest.get("ok") else 1
    return 0


def _nudge() -> None:
    """An empty event for the run loop (on the main thread), so a stop asked between events takes effect."""
    try:
        import AppKit
        ev = AppKit.NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
            AppKit.NSEventTypeApplicationDefined, AppKit.NSMakePoint(0, 0), 0, 0.0, 0, None, 0, 0, 0)
        AppKit.NSApp.postEvent_atStart_(ev, False)
    except Exception:
        pass


def _front(app, win) -> bool:
    """The window to the front, on the main thread: the app shown again if it was hidden (Cmd-H), the window back from
    the Dock if it was minimised, then made the key window in front, and the app made active. The window is also put in
    front of other apps' windows on its own, so it is seen even when macOS declines to make the app active (an app
    asking for that while another is in use may be refused). False when there is no window (it has closed)."""
    if win is None:
        return False
    if app.isHidden():
        app.unhide_(None)
    if win.isMiniaturized():
        win.deminiaturize_(None)
    win.makeKeyAndOrderFront_(None)
    win.orderFrontRegardless()
    app.activateIgnoringOtherApps_(True)
    return True


def _front_now() -> bool:
    """_front with the app's own window (the one pywebview made; None while it is still being made). On the main thread."""
    import AppKit
    from webview.platforms.cocoa import BrowserView
    views = list(BrowserView.instances.values())
    return _front(AppKit.NSApp, getattr(views[0], "window", None) if views else None)


def _bring_to_front(timeout: float = 3.0) -> bool:
    """POST /api/v1/window/front, from the API's thread: _front_now on the main thread, waited for up to `timeout`
    seconds. True once it is done; False when there is no window, or the main thread didn't get to it in time (it then
    does it as soon as it can). main() sets it before the API answers, for a start with a window: asked while the app is
    still starting (the analyzer connecting, the window not yet open), it is done once the window's run loop runs, the
    window open by then."""
    from PyObjCTools import AppHelper
    done, out = threading.Event(), {"front": False}

    def go():
        try:
            out["front"] = _front_now()
        except Exception as e:                        # noqa: BLE001  (said in the log; the request answers false)
            print(f"To the front: {type(e).__name__}: {e}", flush=True)
        finally:
            done.set()
    AppHelper.callAfter(go)
    return done.wait(timeout) and out["front"]


def _headless(srv: AppServer) -> int:
    # The handler only notes the signal; the loop below acts on it. A handler runs on the main thread, which may hold
    # the quit event's own lock (as it does for a moment in every wait) or the controller's: setting the event or
    # saying why from the handler could then wait for ever on its own thread (the program's own design).
    signals: list = []

    def stop(signum, _frame=None):
        signals.append(signum)
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    if signal.getsignal(signal.SIGHUP) is not signal.SIG_IGN:      # (left alone under nohup)
        signal.signal(signal.SIGHUP, stop)
    print("Headless: the API is serving. Ctrl-C, or POST /api/v1/quit, to stop.", flush=True)
    while not srv.quit_event.wait(0.5):
        if signals:
            srv.ctl.stopping(SIGNAL_WORDS.get(signals[0], f"signal {signals[0]}"))
            srv.quit_event.set()
    return 0


_ended = weakref.WeakSet()          # the controllers whose shutdown has run (it runs once, whichever way the app ends)


def _shut_down(ctl, srv, cause: str, code: int, answering: bool = False) -> list:
    """The app's shutdown, the same however it ends: why it stops (said once), a running job cancelled, the analyzer
    left at rest and let go, the API stopped (not with `answering`: the caller does it), then the exit code in the log.
    Runs once. What of it failed or did not end in time, in words; a second call says that it was the second."""
    if ctl in _ended:
        return ["it had already been shut down"]
    _ended.add(ctl)
    ctl.stopping(cause)
    trouble = []
    for step in (ctl.shutdown, *(() if answering else (srv.stop,))):
        try:
            trouble += step() or []
        except Exception as e:                       # one step failing never keeps the next from running
            print(f"While stopping: {type(e).__name__}: {e}", flush=True)
            trouble.append(f"{type(e).__name__}: {e}")
    ctl.stopped(code)
    return trouble


_crash_file: list = []              # the file a native crash's trace goes to (kept open for the life of the process)


ALREADY_RUNNING = 3                 # the exit code of a start refused because another Timbrescope is running


def _probe(port: int, path: str, token: str = "", timeout: float = 2.0, method: str = "GET"):
    """GET (or POST, with no body) http://127.0.0.1:<port><path>, with the token if one is given: (status, Server
    header, the JSON answer or None), or None when nothing there answers HTTP."""
    import http.client
    try:
        conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=timeout)
        try:
            conn.request(method, path, body=b"" if method != "GET" else None,
                         headers={"Authorization": "Bearer " + token} if token else {})
            r = conn.getresponse()
            status, server, raw = r.status, r.getheader("Server") or "", r.read()
        finally:
            conn.close()
    except (OSError, ValueError, http.client.HTTPException):
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        data = None
    return status, server, data


def _pid_on_port(port: int):
    """The pid of the process listening on 127.0.0.1:<port>, or None when it can't be told (lsof)."""
    try:
        out = subprocess.run(["lsof", "-nP", f"-iTCP:{int(port)}", "-sTCP:LISTEN", "-t"], capture_output=True, text=True, timeout=3).stdout
        return int(out.split()[0]) if out.split() else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _running_instance(api_file: Path, port: int):
    """Another Timbrescope already running: the one the API file names, when it answers, or one holding the port this
    start asks for (0: none asked). {pid, port, project (its name; "" when it has none open; None when it can't be
    told), named (the API file names it)}, or None.
    A stale API file, whose instance no longer answers, is ignored; so is a port held by a program that isn't
    Timbrescope (the server then takes a free port, as ever)."""
    import urllib.parse
    filed = None
    try:
        info = json.loads(Path(api_file).read_text(encoding="utf-8"))
        u = urllib.parse.urlsplit(str(info.get("url") or ""))
        if u.hostname in ("127.0.0.1", "localhost") and u.port:
            filed, token = u.port, str(info.get("token") or "")
            got = _probe(u.port, "/api/v1", token)    # the index takes no lock: a busy app answers it at once
            if got is not None and got[1].startswith("timbrescope/"):
                if got[0] == 200:                    # its token is the file's: the one the file names
                    out = {"pid": info.get("pid"), "port": u.port, "named": True, "project": None}
                    proj = _probe(u.port, "/api/v1/project", token, timeout=3.0)      # its project, if it says in time
                    if proj is not None and proj[0] == 200 and isinstance(proj[2], dict):
                        p = proj[2].get("project")
                        out["project"] = p.get("name") if isinstance(p, dict) else ""     # "": none open
                    return out
                return {"pid": _pid_on_port(u.port), "port": u.port, "named": False, "project": None}
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    if port and port != filed:
        got = _probe(port, "/api/v1")
        if got is not None and got[1].startswith("timbrescope/"):
            return {"pid": _pid_on_port(port), "port": port, "named": False, "project": None}
    return None


def _another_instance(api_file: Path, own_port: int, asked: int):
    """Another Timbrescope than this one, found as a start finds one (_running_instance): the one the API file names, or one
    on the port this start asked for or, with this account's own home folder, the usual one. None when there is none."""
    from .uninstall import _account_home
    ports = {asked} | ({DEFAULT_PORT} if Path.home().resolve() == _account_home() else set())
    for file, port in [(api_file, 0)] + [(Path(os.devnull), p) for p in sorted(ports - {0, own_port})]:
        r = _running_instance(file, port)
        if r is not None and r["port"] != own_port:
            return r
    return None


def _already_running_words(r: dict) -> str:
    """Why this start doesn't go ahead, naming the Timbrescope that runs (headless, when it said it has no window) and
    how to quit it."""
    headless = r.get("window") is False
    who = [f"pid {r['pid']}" if r.get("pid") else "", f"port {r['port']}", "headless" if headless else "",
           f"the project “{r['project']}” open" if r.get("project") else "no project open" if r.get("project") == "" else ""]
    how, tail = ([] if headless else ["Quit in its window (Cmd-Q)"]) + ["Ctrl-C where it runs headless"], ""
    if r.get("named"):
        how.append("python -m app.client quit")
        tail = ", which reaches it through ~/.timbrescope/api.json"
    elif r.get("pid"):
        how.append(f"kill {r['pid']}")
    ways = ", ".join(how[:-1]) + ("," if len(how) > 2 else "") + " or " + how[-1] + tail
    return (f"{APP_NAME} is already running ({', '.join(x for x in who if x)}), so this one doesn't start: two would share "
            f"the analyzer, the sequence folder and ~/.timbrescope/api.json. Quit that one first: {ways}. Then start again.")


def _alert(title: str, text: str) -> None:
    """A native alert for a start with a window, which may have no terminal to read (given up after two minutes)."""
    try:
        subprocess.run(["osascript", "-e", "on run argv", "-e",
                        "display alert (item 1 of argv) message (item 2 of argv) giving up after 120", "-e", "end run",
                        title, text], capture_output=True, timeout=130)
    except (OSError, subprocess.SubprocessError):
        pass


def _no_folder(root: Path, e: OSError) -> str:
    """The projects folder can't be used, in one line: the installed app shows the last line of its log in an alert. macOS asks
    once whether an app may use the Documents folder, and refuses it from then on where the answer was no."""
    what = f"{APP_NAME} can’t use its projects folder {root}: {e.strerror or e}."
    if isinstance(e, PermissionError) and Path.home() / "Documents" in [root, *root.parents]:
        what += f" In System Settings, under Privacy & Security, allow {APP_NAME} to use the Documents folder. Then open {APP_NAME} again."
    return what


def _event_line(config_dir: Path, text: str) -> None:
    """A line in the app's events.log from a start that doesn't go ahead (it has no controller of its own to log with)."""
    try:
        import datetime as _dt
        config_dir.mkdir(parents=True, exist_ok=True)
        with open(config_dir / "events.log", "a", encoding="utf-8") as f:
            f.write(f"{_dt.datetime.now().isoformat(timespec='seconds')} [-] app: {text}\n")
    except OSError:
        pass


def _ask_to_front(api_file: Path, port: int):
    """Ask the Timbrescope the API file names to bring its window to the front (POST /api/v1/window/front, with the
    file's token): its answer, {window, front}, or None when it gave none (one older than the request, or no answer)."""
    try:
        token = str(json.loads(Path(api_file).read_text(encoding="utf-8")).get("token") or "")
    except (OSError, ValueError, AttributeError):
        return None
    got = _probe(port, "/api/v1/window/front", token, timeout=6.0, method="POST")     # (it waits up to 3 s for its window)
    return got[2] if got is not None and got[0] == 200 and isinstance(got[2], dict) else None


LAUNCHER_EXE = ".app/Contents/MacOS/Timbrescope"    # Timbrescope.app's launcher (scripts/make_app.py), as its process names it


def _runs_the_launcher(command: str) -> bool:
    """A process's command line, as ps gives it, runs Timbrescope.app's launcher: its interpreter (the launcher's
    #!/bin/bash), then the launcher itself, a file whose path ends in LAUNCHER_EXE (the bundle's name may hold spaces),
    then its arguments if any. A command that only names that path somewhere (a shell's -c text, another script's
    argument) is not the launcher."""
    interpreter, _, rest = command.strip().partition(" ")
    if not interpreter or not rest or rest.startswith("-"):
        return False
    at = rest.find(LAUNCHER_EXE)
    while at >= 0:
        end = at + len(LAUNCHER_EXE)
        if end == len(rest) or rest[end].isspace():
            return Path(rest[:end]).is_file()
        at = rest.find(LAUNCHER_EXE, end)
    return False


def _started_by_the_app() -> bool:
    """This start's parent is Timbrescope.app's launcher: a double-click on the app (one built before the launcher
    passed --front-if-running is told this way)."""
    try:
        out = subprocess.run(["ps", "-o", "command=", "-p", str(os.getppid())], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return _runs_the_launcher(out)


def _second_start(args, api_file: Path, config_dir: Path, alert=None):
    """What this start does when another Timbrescope already runs. None when none runs: this one starts.
    Started from Timbrescope.app (--front-if-running, which its launcher passes, or the launcher as its parent) with a
    window, it asks the one that runs to bring its window to the front; once that is done, this start ends quietly: a
    line on stdout and in events.log, no alert, 0. Otherwise (a start from the command line or a headless one, or the
    one that runs is headless or couldn't do it) this start is refused: the message on stderr (and in an alert, for a
    start with a window), a line in events.log saying so, and ALREADY_RUNNING."""
    r = _running_instance(api_file, args.port)
    if r is None:
        return None
    if not args.headless and r.get("named") and (args.front_if_running or _started_by_the_app()):
        said = _ask_to_front(api_file, r["port"])
        if said is not None and said.get("window") is True and said.get("front") is True:
            who = ", ".join(x for x in (f"pid {r['pid']}" if r.get("pid") else "", f"port {r['port']}") if x)
            print(f"{APP_NAME} is already running ({who}): its window was brought to the front, and this start ends.", flush=True)
            _event_line(config_dir, f"A second start (pid {os.getpid()}) brought the window of the one running ({who}) "
                                    f"to the front, and ended.")
            return 0
        if said is not None and said.get("window") is False:
            r = dict(r, window=False)                # it runs headless: no window to bring forward, and the refusal says so
    text = _already_running_words(r)
    print(text, file=sys.stderr, flush=True)
    _event_line(config_dir, f"A second start (pid {os.getpid()}) was refused: {text}")
    if not args.headless:
        (alert or _alert)(f"{APP_NAME} is already running", text)
    return ALREADY_RUNNING


def _crash_log(folder: Path) -> None:
    """A crash Python can't catch (a fault in native code, an abort) leaves the threads' traces in crash.log in the app's
    own folder, where the logs are."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        f = open(folder / "crash.log", "a", encoding="utf-8")
        faulthandler.enable(file=f, all_threads=True)
        _crash_file.append(f)
    except (OSError, ValueError, RuntimeError):
        pass


def _project_panel(panel, start: str):
    """The dialog for a project to import: one that takes a project's folder, whatever its name (one from before projects
    has no .qa403), or a project exported as a .zip (the window's other dialogs take either folders or files). The path
    chosen, or None. On the main thread."""
    import Foundation
    panel.setCanChooseFiles_(True)
    panel.setCanChooseDirectories_(True)
    panel.setAllowsMultipleSelection_(False)
    panel.setAllowedFileTypes_(["zip", "qa403", "public.folder"])
    panel.setMessage_("Choose a project folder or a project exported as a .zip.")
    panel.setPrompt_("Import")
    panel.setDirectoryURL_(Foundation.NSURL.fileURLWithPath_(start))
    if panel.runModal() != 1:                          # (NSModalResponseOK)
        return None
    return str(panel.URL().path())


def _on_main(fn):
    """What fn returns, run on the main thread while this one waits (a request's thread asks the person through it)."""
    from PyObjCTools import AppHelper
    done, got = threading.Event(), {}

    def go():
        try:
            got["is"] = fn()
        except Exception as e:                         # raised again where it was asked for
            got["error"] = e
        finally:
            done.set()
    AppHelper.callAfter(go)
    done.wait()
    if "error" in got:
        raise got["error"]
    return got["is"]


def main(argv=None) -> int:
    args = _args(argv)
    if args.smoke_shard and (args.smoke_hw or args.smoke_serial):
        print("--smoke-shard is a shard of the demo self-test: not with --smoke-hw or --smoke-serial.", file=sys.stderr)
        return 2
    if args.smoke_shard:
        args.smoke = True
    if args.smoke and not args.smoke_hw and not args.smoke_serial and not args.smoke_shard:
        return _smoke_parallel(args)                 # every shard at once, each a process of its own (this one starts none)
    smoke = "hw" if args.smoke_hw else "demo" if args.smoke else None
    if not smoke:                                    # (a self-test keeps everything to itself)
        ended = _second_start(args, API_FILE, CONFIG_DIR)
        if ended is not None:
            return ended
    if not smoke:
        moved = adopt_legacy_config()                # what the app kept under its first name comes along, once
        if moved:
            print(f"Brought over from {LEGACY_CONFIG_DIR}: {', '.join(moved)}", flush=True)
    tmp = tempfile.mkdtemp(prefix="qa403-smoke-") if smoke else None
    _crash_log(Path(tmp) / "config" if tmp else CONFIG_DIR)
    # A self-test keeps everything, its recent list included, in a throwaway folder.
    root = Path(tmp) if tmp else Path(args.data_dir).expanduser() if args.data_dir else None
    try:
        store = Store(root, config_dir=Path(tmp) / "config" if tmp else CONFIG_DIR, trash=Path(tmp) / "config" / "Trash" if tmp else None)
        os.listdir(store.root)                       # (macOS may refuse this alone, for a folder that is there already)
    except OSError as e:
        print(_no_folder(root or DEFAULT_ROOT, e), file=sys.stderr)
        return 2
    # a shard's simulated analyzer runs as fast as its steps allow (SMOKE_SHARDS); otherwise at real time
    speed = SMOKE_SHARDS[args.smoke_shard] if args.smoke_shard else 1.0
    ctl = Controller(store, demo=bool(args.demo or smoke == "demo"), project=args.project, fake_realtime=True if speed == 1 else speed,
                     audio_layer=_audio_layer(smoke))
    if args.project and ctl.session is None:
        print(f"Couldn't open the project {args.project}.", file=sys.stderr)
        return 2
    if args.rate:
        ctl.settings = ST.validate_patch(ctl.settings, {"analyzer": {"rate": args.rate}})
    srv = AppServer(ctl, port=0 if smoke else args.port, api_file=None if smoke else API_FILE)
    # A window is on its way: from the moment the API answers, a second start (Timbrescope.app opened again while the
    # analyzer connects) hears there is one, and the window comes forward once it is open. A self-test's stays hidden.
    if not smoke and not args.headless:
        srv.front = _bring_to_front
    srv.start()
    srv.request_trace = {"inflight": {}, "done": []}           # the last 40 requests: for the diagnostics bundle too
    if smoke:
        srv.selftest_trace = []
        srv.selftest_report_file = args.smoke_report
    print(f"{APP_NAME} {APP_VERSION} · API {srv.url}/api/v1 · data {store.root}" + ("" if smoke else f" · token in {API_FILE}"), flush=True)
    ctl.log_started(srv.port)
    if not args.no_connect:
        try:
            st = ctl.connect()
            print("Connected:", "simulated QA403 (demo)" if st["demo"] else f"QA403 {st.get('serial', '')}", f"at {st['rate'] // 1000} kHz", flush=True)
        except ApiError as e:
            print("Not connected:", e.message, flush=True)
        except Exception as e:                       # anything else on the way: the app starts without the analyzer, and says why
            ctl.error = f"The analyzer couldn't be opened: {type(e).__name__}: {e}"
            print("Not connected:", ctl.error, flush=True)
    if not smoke:
        # A newer release: GitHub is asked as the window opens, never by a self-test or with --headless. (An address on this
        # Mac in GitHub's place is asked with --headless too: how the installed app is checked without a window.)
        if not args.headless or releases.stand_in():
            ctl.look_for_release()
    uninstalling = None                              # Uninstall Timbrescope, of the installed app's own menu: only with a window
    if installed_app() and not args.headless and not smoke:
        from . import uninstall as UN
        uninstalling = UN.Uninstalling(srv, lambda: _another_instance(API_FILE, srv.port, args.port), _on_main, _alert,
                                       trash=store.trash or trash_folder())
    code, trouble = 1, []                            # (an error out of the window or the API's loop: Python's own exit code)
    try:
        code = _headless(srv) if args.headless else _window(srv, smoke, _smoke_timeout(args, smoke), not args.standard_title_bar, args.smoke_shard, uninstalling)
    finally:
        # (the cause is said only if nothing said why before: pywebview's own Cmd-Q, when the page took the key, stops
        # the run loop without a word)
        going = uninstalling is not None and uninstalling.keep is not None
        trouble = _shut_down(ctl, srv, "the API's loop ended" if args.headless else "the window's run loop stopped", code, answering=going)
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    if going:
        uninstalling.finish(trouble)
        srv.stop()
    return code


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)          # a request still in flight when the window closed can't keep the app open
