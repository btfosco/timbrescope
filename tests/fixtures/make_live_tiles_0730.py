"""Write tests/fixtures/live_tiles_0730.json.gz: how version 0.73.0 draws Level & distortion in continuous mode, held after Stop and before
its first run. Run on that version's tree with this file copied into its tests/fixtures and tests/ on the path:
python tests/fixtures/make_live_tiles_0730.py <out.json.gz>. tests/test_live_tiles_0730_browser.py draws the same states (CASES, by
DRAW) with the window as it is and compares."""
import gzip
import json
import sys
import tempfile
import time
from pathlib import Path

# the live results the states are drawn from: what is set before continuous mode starts
RESULTS = {
    "tone": {},
    "one channel": {"path": {"chan": "Left"}},
    "listen only": {"thd": {"wave": "Off: listen only"}},
    "weighted": {"thd": {"weight": "A", "band": "22-22k"}},
}
# each state: the live result (None: before the first run), the settings on show, the window's own choices, and how the result is changed
SMALL = {"channels": {"R": {"level": -100.0}, "L": {"level": 0.0}}}
CASES = {
    "live": ("tone", {}, {}, {}),
    "live, distortion in %": ("tone", {"thdUnit": "%"}, {}, {}),
    "live, volts": ("tone", {"units": "V"}, {}, {}),
    "live, volts, one channel small": ("tone", {"units": "V"}, {}, SMALL),
    "live, dBu and an external gain, distortion in %": ("tone", {"units": "dBu", "extGain": 6, "thdUnit": "%"}, {}, {}),
    "live, dBr": ("tone", {"units": "dBr"}, {}, {}),
    "live, watts": ("tone", {"units": "W"}, {}, {"loadOhms": 8.0}),
    "live, every result": ("tone", {}, {"tilesAll": {"thd": True}}, {}),
    "live, Cards open": ("tone", {}, {"tilesEdit": "thd"}, {}),
    "live, Cards open, some hidden": ("tone", {}, {"tilesEdit": "thd", "tilesOff": {"thd": ["snr", "peaks"]}, "cardsOff": {"thd": ["gain"]}}, {}),
    "live, some hidden": ("tone", {}, {"tilesOff": {"thd": ["snr", "peaks"]}, "cardsOff": {"thd": ["gain"]}}, {}),
    "live, clipped": ("tone", {"thdUnit": "%"}, {}, {"overloaded": True}),
    "live, noise in one channel": ("tone", {}, {}, {"channels": {"L": {"made": {"most": "noise", "share": {"thd": 0.0, "hum": 0.001, "noise": 0.999}}},
                                                                 "R": {"made": {"most": "thd", "share": {"thd": 0.6, "hum": 0.1, "noise": 0.3}}}}}),
    "one channel": ("one channel", {}, {}, {}),
    "listen only": ("listen only", {}, {"tilesAll": {"thd": True}}, {}),
    "weighted": ("weighted", {"weight": "A", "band": "22-22k"}, {}, {}),
    "held": ("tone", {"held": True}, {}, {}),
    "held, volts, distortion in %, an external gain": ("tone", {"held": True, "units": "V", "thdUnit": "%", "extGain": -3}, {"tilesAll": {"thd": True}}, {}),
    "held, Cards open": ("tone", {"held": True}, {"tilesEdit": "thd", "tilesOff": {"thd": ["snr"]}}, {}),
    "before a run": (None, {}, {}, {}),
    "before a run, every result": (None, {}, {"tilesAll": {"thd": True}}, {}),
    "before a run, Cards open": (None, {}, {"tilesEdit": "thd", "tilesOff": {"thd": ["snr"]}}, {}),
}
# each case drawn, in one turn of the page: {name: [what stands in #tiles, its classes, what a window command left hidden, what it then draws]}
DRAW = """(() => { const S = QA.S, el = document.getElementById('tiles'), keep = { server: S.server, live: S.live, results: S.results, planned: S.planned, ui: S.ui, cls: el.className }, out = {};
  const over = (a, b) => { const x = Array.isArray(a) ? a.slice() : Object.assign({}, a); Object.keys(b).forEach((k) => { x[k] = b[k] && typeof b[k] === 'object' && !Array.isArray(b[k]) && a && a[k] ? over(a[k], b[k]) : b[k]; }); return x; };
  for (const [name, [of, set, ui, change]] of Object.entries(CASES)) { const s = Object.assign({}, set), held = s.held; delete s.held;
    S.server = over(keep.server, { settings: { thd: s }, live: null, liveFrozen: null, job: null, prefs: { resultLayout: 'columns' } }); S.server.current = {}; S.results = {};
    S.planned = PLANNED ? { thd: { key: QA.resultsKey(S.server, 'thd'), planned: PLANNED } } : {}; S.ui = Object.assign({}, keep.ui, { tilesEdit: null, tilesAll: {}, tilesOff: {}, cardsOff: {} }, JSON.parse(JSON.stringify(ui)));
    const r = of ? over(RESULTS[of], change) : null, frozen = { measurement: 'thd', id: 1, seq: 5, at: '2026-12-28T10:00:00', why: 'Stopped', canKeep: true };
    S.live = r ? { measurement: 'thd', id: 1, seq: 5, results: r, verdict: null, live: r.live, stopped: held ? frozen : null } : null; if (held) S.server.liveFrozen = frozen; else if (r) S.server.live = { measurement: 'thd', id: 1, seq: 5 };
    el.className = 'tiles'; const html = QA.tiles('thd'), cls = el.className; const save = QA.saveUi, render = QA.render; QA.saveUi = () => {}; QA.render = () => {}; let said, after;
    try { said = [QA.command('tile', { tile: 'thdn', shown: false }), JSON.stringify([S.ui.tilesOff, S.ui.cardsOff])]; after = QA.tiles('thd'); } finally { QA.saveUi = save; QA.render = render; }
    out[name] = [html, cls, said, after]; }
  S.server = keep.server; S.live = keep.live; S.results = keep.results; S.planned = keep.planned; S.ui = keep.ui; el.className = keep.cls; return out; })()"""


def slim(x):
    """A live result without its traces: nothing over 40 numbers in a row."""
    if isinstance(x, dict):
        return {k: slim(v) for k, v in x.items() if not (isinstance(v, list) and len(v) > 40) and k not in ("present", "drawnWith")}
    return [slim(v) for v in x] if isinstance(x, list) else x


def results():
    from app.controller import Controller
    from app.store import Store
    out = {}
    for name, patch in RESULTS.items():
        tmp = Path(tempfile.mkdtemp())
        ctl = Controller(Store(tmp / "d", config_dir=tmp / "c"), demo=True, fake_realtime=False)
        try:
            ctl.new_project("Tiles", {"dut": "none"})
            ctl.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "avg": 1}})
            if patch:
                ctl.patch_settings(patch)
            ctl.connect()
            ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
            ctl.live_start("thd")
            end, got = time.monotonic() + 60, None
            while got is None and time.monotonic() < end:
                got = ctl.live_latest(0)
                time.sleep(0.01)
            ctl.live_stop()
            out[name] = json.loads(json.dumps(slim(got), default=float))
        finally:
            ctl.shutdown()
    return out


def draw(live, planned=None):
    """The cases drawn by the window of the tree this runs in."""
    import test_ui_rules_text as T
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    from browser import Browser
    tmp = Path(tempfile.mkdtemp())
    ctl = Controller(Store(tmp / "d", config_dir=tmp / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    try:
        ctl.connect()
        ctl.new_project("Tiles", {"dut": "none"})
        ctl.set_view({"page": "thd"})
        with Browser(Path(tempfile.mkdtemp())) as b:
            js = "(() => { const CASES = %s, RESULTS = %s, PLANNED = %s; return %s; })()" % (json.dumps(CASES), json.dumps(live), json.dumps(planned), DRAW)
            return b.run(srv.url + "/", 1440, 900, T.READY, [{"eval": js}], timeout=300)[0]
    finally:
        ctl.shutdown()
        srv.stop()


if __name__ == "__main__":
    sys.path[:0] = [str(Path.cwd()), str(Path.cwd() / "tests")]
    live = results()
    with gzip.GzipFile(sys.argv[1], "wb", mtime=0) as f:
        f.write(json.dumps({"version": __import__("app").APP_VERSION, "results": live, "drawn": draw(live)}, ensure_ascii=False, sort_keys=True).encode("utf-8"))
