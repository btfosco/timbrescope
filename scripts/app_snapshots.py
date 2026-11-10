"""Snapshots of the app window: every page, dark and light, after a run of each measurement on the simulated QA403.
A development aid, to look at the real rendering without a person at the screen (python -m app --smoke tests what it
does; this shows what it looks like).

    .venv/bin/python scripts/app_snapshots.py --out /tmp/qa403-shots [--pages thd,fr] [--themes dark]"""
from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import webview  # noqa: E402

from app.controller import Controller  # noqa: E402
from app.server import AppServer  # noqa: E402
from app.store import Store  # noqa: E402

PAGES = ["welcome", "session", "analyzer", "signal", "thd", "fr", "noise", "tvf", "tvl"]   # welcome: no project open


def snapshot(window, path: Path, height: int) -> None:
    """Take a PNG of the page as rendered, on the main thread (WKWebView's own snapshot)."""
    from AppKit import NSBitmapImageRep, NSBitmapImageFileTypePNG
    from PyObjCTools import AppHelper
    from WebKit import WKSnapshotConfiguration
    from webview.platforms.cocoa import BrowserView
    done = threading.Event()
    box = {}

    def take():
        wv = BrowserView.instances[window.uid].webview
        cfg = WKSnapshotConfiguration.alloc().init()

        def handler(img, err):
            box["img"], box["err"] = img, err
            done.set()
        wv.takeSnapshotWithConfiguration_completionHandler_(cfg, handler)
    AppHelper.callAfter(take)
    if not done.wait(20) or box.get("img") is None:
        raise RuntimeError(f"no snapshot: {box.get('err')}")
    rep = NSBitmapImageRep.imageRepWithData_(box["img"].TIFFRepresentation())
    rep.representationUsingType_properties_(NSBitmapImageFileTypePNG, None).writeToFile_atomically_(str(path), True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--pages", default=",".join(PAGES))
    ap.add_argument("--themes", default="dark,light")
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=2000)
    ap.add_argument("--mode", default="bench", choices=["bench", "sequence"])
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="qa403-shots-")
    ctl = Controller(Store(Path(tmp), config_dir=Path(tmp) / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    ctl.new_project("EL84 amp, rev A", {"dut": "device", "device": "EL84 push-pull amp"})
    ctl.close_project()
    proj = ctl.new_project("PX4 line stage, unit 1", {"dut": "device", "device": "PX4 line stage", "tubes": "2 x 6SN7"})
    ctl.connect()
    ctl.patch_settings({"thd": {"fft": 32768}, "tvf": {"pts": "ISO3", "fft": 8192, "settle": None}, "tvl": {"fft": 8192}})
    ctl.confirm_hookup([True] * 5, by="snapshots")
    for m in ("thd", "noise", "fr", "tvf", "tvl"):
        job = ctl.run(m)
        ctl.wait_job(job["id"], 300)
    ctl.patch_settings({"session": {"operator": "Claude"}})
    window = webview.create_window("QA403", srv.url + "/", width=a.width, height=a.height)
    shots = []

    def drive():
        time.sleep(3)
        try:
            ctl.set_view({"mode": a.mode})
            for theme in a.themes.split(","):
                window.evaluate_js(f"QA.S.ui.theme = '{theme}'; QA.S.ui.guide = false; QA.saveUi(); QA.graph.invalidate(); QA.render();")
                for page in a.pages.split(","):
                    if page == "welcome":
                        ctl.close_project()
                        time.sleep(1.5)
                        p = out / f"{theme}_welcome.png"
                        snapshot(window, p, a.height)
                        shots.append(p)
                        ctl.open_project(proj["path"])
                        time.sleep(1.0)
                        continue
                    ctl.set_view({"page": page})
                    time.sleep(1.5)
                    for part in ("top", "bottom"):
                        window.evaluate_js("window.scrollTo(0, " + ("0" if part == "top" else "document.documentElement.scrollHeight") + ");")
                        time.sleep(0.4)
                        p = out / f"{theme}_{page}_{part}.png"
                        snapshot(window, p, a.height)
                        shots.append(p)
        finally:
            window.destroy()

    webview.start(drive, private_mode=True)
    ctl.shutdown()
    srv.stop()
    shutil.rmtree(tmp, ignore_errors=True)
    for p in shots:
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
