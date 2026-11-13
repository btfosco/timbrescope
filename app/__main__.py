"""python -m app: Timbrescope (the window, the local API, the analyzer).

  python -m app               open the window; connect to the QA403 if it's plugged in
  python -m app --demo        a simulated QA403 (a balanced stereo loopback): no hardware needed
  python -m app --headless    no window, the API only: for scripts (docs/api.md)
  python -m app --smoke       hidden window, demo mode, a throwaway data folder: the window clicks through every page
                              and measurement by itself (app/ui/js/selftest.js); exits 0 if everything passed
  python -m app --smoke-hw    the same on the QA403 with the outputs off: no tone plays, so no hookup is needed

The window opens on the welcome screen (recent projects, New, Open) unless a project is given or the preference to
reopen the last one is on. Options: --port N (default 8403, or a free one if it's taken), --project PATH (open that
project), --projects-dir PATH (the projects folder, default ~/Documents/Timbrescope), --rate 48000|96000|192000,
--no-connect (don't connect at start), --standard-title-bar (the window keeps its own title bar; its three buttons
are otherwise in the app's bar).
Each start writes the address and a fresh token to ~/.timbrescope/api.json (readable by you only)."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import sys
import tempfile
import threading
from pathlib import Path

from . import APP_NAME, APP_VERSION, LEGACY_CONFIG_DIR, adopt_legacy_config
from . import settings as ST
from .controller import ApiError, Controller
from .server import API_FILE, DEFAULT_PORT, AppServer
from .store import CONFIG_DIR, Store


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
    ap.add_argument("--smoke-timeout", type=float, default=900.0, help="seconds the self-test may take (default 900: it takes about ten minutes)")
    return ap.parse_args(argv)


def _print_selftest(report) -> None:
    if not report:
        print("Self-test: no result (the window never reported).")
        return
    if not report.get("done", True):
        print("Self-test didn't finish; it got this far (page " + str(report.get("visibility")) + "):")
    for s in report.get("steps", []):
        mark = "ok  " if s.get("ok") else "FAIL"
        print(f"  {mark} {s['name']:<55} {s.get('ms', 0) / 1000:6.1f} s  {s.get('detail') or s.get('error', '')}")
    for e in report.get("errors", []):
        print("  window error:", e)
    print("Self-test", "passed" if report.get("ok") else "FAILED", f"({report.get('mode')})")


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


def _keep_running_hidden(window) -> None:
    """A self-test runs in a hidden window. WebKit throttles a hidden page's timers to about a second, and now and then
    stops them altogether: the heartbeat went 1 s, 2 s, then quiet, and the test timed out (10 Nov 2026, about one run in
    four, then every hw run; sampled, the web content process sat idle: its timers had stopped, nothing was looping).
    So the self-test window turns off WebKit's hidden-page timer throttling, its growing throttling and its process
    suppression (WKPreferences SPI, guarded), and the public inactiveSchedulingPolicy = none, once the page has loaded.
    Only the hidden self-test window: a window someone looks at keeps WebKit's defaults."""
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

    window.events.loaded += loaded


def _window(srv: AppServer, smoke, timeout: float, merged_title: bool = True) -> int:
    import webview

    _dress_as_app()

    url = srv.url + (f"/?selftest={smoke}" if smoke else "/")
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

    srv.on_quit = close
    if smoke:
        _keep_running_hidden(window)

    def choose_folder(start: str, kind: str = "folder", types=None, name=None):
        """A native dialog: choose a folder, a file to open, or where to save one (with a name to suggest)."""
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
            srv.selftest_event.wait(timeout)
            close()
        threading.Thread(target=watch, name="qa403-smoke-watch", daemon=True).start()
    storage = CONFIG_DIR / "webview"
    if not smoke:
        storage.mkdir(parents=True, exist_ok=True)
    menu = None
    if not smoke:                                    # the menu bar: every command of the window, with its key (app/menus.py)
        try:
            from . import menus as MN
            menu = MN.build(window)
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


def _headless(srv: AppServer) -> int:
    def stop(*_):
        srv.quit_event.set()
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    print("Headless: the API is serving. Ctrl-C, or POST /api/v1/quit, to stop.", flush=True)
    while not srv.quit_event.wait(0.5):
        pass
    return 0


def main(argv=None) -> int:
    args = _args(argv)
    smoke = "hw" if args.smoke_hw else "demo" if args.smoke else None
    if not smoke:
        moved = adopt_legacy_config()                # what the app kept under its first name comes along, once
        if moved:
            print(f"Brought over from {LEGACY_CONFIG_DIR}: {', '.join(moved)}", flush=True)
    tmp = tempfile.mkdtemp(prefix="qa403-smoke-") if smoke else None
    # A self-test keeps everything, its recent list included, in a throwaway folder.
    store = Store(Path(tmp) if tmp else Path(args.data_dir).expanduser() if args.data_dir else None,
                  config_dir=Path(tmp) / "config" if tmp else CONFIG_DIR)
    ctl = Controller(store, demo=bool(args.demo or smoke == "demo"), project=args.project)
    if args.project and ctl.session is None:
        print(f"Couldn't open the project {args.project}.", file=sys.stderr)
        return 2
    if args.rate:
        ctl.settings = ST.validate_patch(ctl.settings, {"analyzer": {"rate": args.rate}})
    srv = AppServer(ctl, port=0 if smoke else args.port, api_file=None if smoke else API_FILE).start()
    srv.request_trace = {"inflight": {}, "done": []}           # the last 40 requests: for the diagnostics bundle too
    if smoke:
        srv.selftest_trace = []
    print(f"{APP_NAME} {APP_VERSION} · API {srv.url}/api/v1 · data {store.root}" + ("" if smoke else f" · token in {API_FILE}"), flush=True)
    if not args.no_connect:
        try:
            st = ctl.connect()
            print("Connected:", "simulated QA403 (demo)" if st["demo"] else f"QA403 {st.get('serial', '')}", f"at {st['rate'] // 1000} kHz", flush=True)
        except ApiError as e:
            print("Not connected:", e.message, flush=True)
    code = 0
    try:
        code = _headless(srv) if args.headless else _window(srv, smoke, args.smoke_timeout, not args.standard_title_bar)
    finally:
        ctl.shutdown()
        srv.stop()
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return code


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)          # a request still in flight when the window closed can't keep the app open
