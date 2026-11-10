"""python -m app: the QA403 app (the window, the local API, the analyzer).

  python -m app               open the window; connect to the QA403 if it's plugged in
  python -m app --demo        a simulated QA403 (a balanced stereo loopback): no hardware needed
  python -m app --headless    no window, the API only: for scripts and Claude Code (docs/api.md)
  python -m app --smoke       hidden window, demo mode, a throwaway data folder: the window clicks through every page
                              and measurement by itself (app/ui/js/selftest.js); exits 0 if everything passed
  python -m app --smoke-hw    the same on the QA403 with the outputs off: no tone plays, so no hookup is needed

Options: --port N (default 8403, or a free one if it's taken), --data-dir PATH (default ~/Documents/QA403),
--session ID (reopen a saved session), --rate 48000|96000|192000, --no-connect (don't connect at start).
Each start writes the address and a fresh token to ~/.mac-qa403/api.json (readable by you only)."""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import sys
import tempfile
import threading
from pathlib import Path

from . import APP_VERSION
from . import settings as ST
from .controller import ApiError, Controller
from .server import API_FILE, DEFAULT_PORT, AppServer
from .store import Store


def _args(argv):
    ap = argparse.ArgumentParser(prog="python -m app", description="The QA403 app: window, local API and analyzer.")
    ap.add_argument("--demo", action="store_true", help="use a simulated QA403 (no hardware)")
    ap.add_argument("--headless", action="store_true", help="no window: serve the API only")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"API port (default {DEFAULT_PORT})")
    ap.add_argument("--data-dir", help="where sessions are kept (default ~/Documents/QA403)")
    ap.add_argument("--session", help="reopen a saved session by its id")
    ap.add_argument("--rate", type=int, choices=(48000, 96000, 192000), help="sample rate at start")
    ap.add_argument("--no-connect", action="store_true", help="don't connect to the analyzer at start")
    ap.add_argument("--smoke", action="store_true", help="hidden self-test in demo mode, then exit")
    ap.add_argument("--smoke-hw", action="store_true", help="hidden self-test on the QA403 with the outputs off, then exit")
    ap.add_argument("--smoke-timeout", type=float, default=420.0, help="seconds the self-test may take (default 420)")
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


def _window(srv: AppServer, smoke, timeout: float) -> int:
    import webview

    url = srv.url + (f"/?selftest={smoke}" if smoke else "/")
    window = webview.create_window("QA403", url, width=1440, height=980, min_size=(1024, 700), hidden=bool(smoke),
                                   background_color="#0E1014", text_select=True)

    def close():
        try:
            window.destroy()
        except Exception:
            pass

    srv.on_quit = close
    if smoke:
        def watch():
            srv.selftest_event.wait(timeout)
            close()
        threading.Thread(target=watch, name="qa403-smoke-watch", daemon=True).start()
    storage = Path.home() / ".mac-qa403" / "webview"
    if not smoke:
        storage.mkdir(parents=True, exist_ok=True)
    webview.start(private_mode=bool(smoke), storage_path=None if smoke else str(storage))
    if smoke:
        _print_selftest(srv.selftest)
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
    tmp = tempfile.mkdtemp(prefix="qa403-smoke-") if smoke else None
    store = Store(Path(tmp) if tmp else Path(args.data_dir).expanduser() if args.data_dir else None)
    try:
        ctl = Controller(store, demo=bool(args.demo or smoke == "demo"), session_id=args.session)
    except KeyError:
        print(f"No session {args.session} in {store.root}.", file=sys.stderr)
        return 2
    if args.rate:
        ctl.settings = ST.validate_patch(ctl.settings, {"analyzer": {"rate": args.rate}})
    srv = AppServer(ctl, port=0 if smoke else args.port, api_file=None if smoke else API_FILE).start()
    print(f"QA403 app {APP_VERSION} · API {srv.url}/api/v1 · data {store.root}" + ("" if smoke else f" · token in {API_FILE}"), flush=True)
    if not args.no_connect:
        try:
            st = ctl.connect()
            print("Connected:", "simulated QA403 (demo)" if st["demo"] else f"QA403 {st.get('serial', '')}", f"at {st['rate'] // 1000} kHz", flush=True)
        except ApiError as e:
            print("Not connected:", e.message, flush=True)
    code = 0
    try:
        code = _headless(srv) if args.headless else _window(srv, smoke, args.smoke_timeout)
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
