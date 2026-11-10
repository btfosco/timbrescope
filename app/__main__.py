"""python -m app [--demo] [--smoke | --smoke-hw]

Opens the QA403 window. --demo uses the simulated analyzer (no hardware). --smoke opens it hidden, in demo mode, runs
the window's own self-test (connect, a tone, live blocks drawn and read, a live change, stop) and exits 0 if it passed.
--smoke-hw does the same on the real QA403 with the outputs off (no tone, so no hookup check): live noise blocks read
and drawn, then stop."""
import argparse
import os
import sys
import threading

import webview

from .api import Api
from .backend import Backend


def main() -> int:
    ap = argparse.ArgumentParser(prog="python -m app")
    ap.add_argument("--demo", action="store_true", help="use the simulated analyzer")
    ap.add_argument("--smoke", action="store_true", help="hidden self-test in demo mode, then exit")
    ap.add_argument("--smoke-hw", action="store_true", help="hidden self-test on the QA403, outputs off, then exit")
    args = ap.parse_args()
    smoke = "hw" if args.smoke_hw else "demo" if args.smoke else None
    backend = Backend(demo=args.demo or args.smoke)
    api = Api(backend, smoke=smoke)
    ui = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui", "index.html")
    window = webview.create_window("QA403", ui, js_api=api, width=1440, height=960, min_size=(1100, 720),
                                   hidden=bool(smoke), background_color="#0E1014")
    api._window = window
    window.events.closing += lambda: backend.shutdown()
    if smoke:
        timer = threading.Timer(60.0, lambda: (api._smoke_result is None) and window.destroy())
        timer.daemon = True
        timer.start()
    webview.start(http_server=True, private_mode=True)
    backend.shutdown()                        # the analyzer is at rest from here
    code = 0
    if smoke:
        print(api._smoke_result)
        code = 0 if api._smoke_result and api._smoke_result.get("ok") else 1
    return code


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)    # a call from the page still in flight when the window closed can't keep the app open
