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

PAGES = ["welcome", "session", "analyzer", "signal", "thd", "fr", "noise", "tvf", "tvl", "zout", "wave"]   # welcome: no project open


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
    ap.add_argument("--amp", action="store_true", help="a simulated 20 dB amplifier into 8 ohms, levels set in watts out")
    ap.add_argument("--hidden", action="store_true", help="keep the window off screen")
    ap.add_argument("--hum", action="store_true", help="with --amp: hum at 60, 120 and 180 Hz and a 17.5 kHz whine")
    ap.add_argument("--loop", action="store_true", help="a feedback loop measured by injection (L over R), Loop gain on")
    ap.add_argument("--driver", action="store_true", help="the Loudspeaker driver demo device on the impedance jig: a free-air "
                    "Impedance run, then one with 10 g on the cone (the Driver tiles); only Impedance runs (--pages imp)")
    ap.add_argument("--topic", default="", help="open this help topic in the guide (for example hb_trouble)")
    ap.add_argument("--set", default="", help="settings to patch first, as JSON: '{\"fr\": {\"view\": \"Waterfall\"}}'")
    ap.add_argument("--js", default="", help="JavaScript to run on each page before its pictures (e.g. click a step)")
    ap.add_argument("--before", default="", help="settings to patch before the runs, as JSON: '{\"fr\": {\"method\": \"Noise\"}}'")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="qa403-shots-")
    factory, stage = None, None
    if a.loop:
        from qa403.dut import FeedbackLoop
        from qa403.fake import FakeAnalyzer
        factory = lambda: FakeAnalyzer(jig=FeedbackLoop(), realtime=False)  # noqa: E731
    elif a.amp:
        from qa403.dut import OutputStage
        from qa403.fake import FakeAnalyzer
        stage = OutputStage(r_ohm=1.1, l_h=25e-6, load_ohm=8.0)
        factory = lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0,  # noqa: E731
                                       dut_clip_v=12.0, dut_out=stage, realtime=False,
                                       hum=[(60.0, 3e-5), (180.0, 8e-6), (120.0, 2e-6), (17500.0, 1.5e-6)] if a.hum else None)
    ctl = Controller(Store(Path(tmp), config_dir=Path(tmp) / "cfg"), demo=True, fake_realtime=False, fake_factory=factory)
    srv = AppServer(ctl, port=0, api_file=None).start()
    ctl.new_project("EL84 amp, rev A", {"dut": "device", "device": "EL84 push-pull amp"})
    ctl.close_project()
    proj = ctl.new_project("Line stage, unit 1", {"dut": "device", "device": "Line stage", "tubes": "2 x 6SN7"})
    ctl.connect()
    ctl.patch_settings({"thd": {"fft": 32768}, "tvf": {"pts": "ISO3", "fft": 8192, "settle": None}, "tvl": {"fft": 8192}})
    if a.loop:
        ctl.patch_settings({"path": {"mode": "Unbalanced"}, "fr": {"ref": "Right input", "loop": "On", "level": -20.0, "range": 6}})
    if a.amp:
        ctl.patch_settings({"session": {"load": 8}, "thd": {"drive": "Output watts", "outW": 1.0, "range": "Auto"},
                            "zout": {"load2": 4, "pts": "ISO3", "fft": 8192},
                            "tvl": {"drive": "Output watts", "fromW": 0.05, "toW": 10.0, "step": 1.0, "stopAt": 10},
                            "fr": {"drive": "Output volts", "outV": 2.83, "range": "Auto"}})
    if a.before:
        import json as _json
        ctl.patch_settings(_json.loads(a.before))
    if a.driver:                             # the woofer on the jig: nothing but Impedance plays into it
        ctl.patch_settings({"analyzer": {"demoDevice": "Loudspeaker driver"},
                            "session": {"dut": "jig", "device": "Simulated loudspeaker driver", "model": "6.5-inch woofer", "tubes": ""},
                            "imp": {"sd": 132.0}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="snapshots")
    if a.driver:
        for mass in (0.0, 10.0):
            ctl.patch_settings({"imp": {"mass": mass}})
            ctl.wait_job(ctl.run("imp")["id"], 300)
    wanted = [p for p in a.pages.split(",") if p in ("xtalk", "maxout", "trend", "pop", "gen")]       # slower ones: only when their page is asked for
    for m in () if a.driver else ("thd", "noise", "fr", "tvf", "tvl", "wave", "imd") + tuple(wanted) + (("zout",) if a.amp else ()):
        job = ctl.run(m)
        if m == "zout":                       # the load swap: the simulated stage's load changes, then Continue
            while ctl.job_info(job["id"])["state"] == "running":
                time.sleep(0.05)
            stage.load_ohm = 4.0
            ctl.continue_job(job["id"], by="snapshots")
        ctl.wait_job(job["id"], 300)
        if m == "zout":
            stage.load_ohm = 8.0
            ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="snapshots")
    ctl.patch_settings({"session": {"operator": "Sam"}})
    if a.set:
        import json as _json
        ctl.patch_settings(_json.loads(a.set))
    window = webview.create_window("Timbrescope", srv.url + "/", width=a.width, height=a.height, hidden=a.hidden)
    if a.hidden:
        from app.__main__ import _keep_running_hidden
        _keep_running_hidden(window)
    shots = []

    def drive():
        time.sleep(3)
        try:
            for theme in a.themes.split(","):
                guide = "true" if a.topic else "false"
                window.evaluate_js(f"QA.S.ui.theme = '{theme}'; QA.S.ui.guide = {guide}; QA.S.ui.topic = {repr(a.topic) if a.topic else 'null'}; "
                                   "QA.saveUi(); QA.graph.invalidate(); QA.render();")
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
                    if a.js:
                        window.evaluate_js(a.js)
                        time.sleep(1.5)
                    for part in ("top", "bottom"):
                        # the page scrolls inside <main>; the header and the footer stay put
                        window.evaluate_js("(function () { var m = document.getElementById('main'); m.scrollTop = "
                                           + ("0" if part == "top" else "m.scrollHeight") + "; })();")
                        time.sleep(0.4)
                        p = out / f"{theme}_{page}_{part}.png"
                        snapshot(window, p, a.height)
                        shots.append(p)
            errs = window.evaluate_js("JSON.stringify(QA.errors || [])")
            if errs and errs != "[]":
                print("window errors:", errs, flush=True)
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
