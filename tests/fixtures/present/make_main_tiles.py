"""Freezes, beside each frozen run, every tile main's page (0.6.0's window code, its own tiles) drew for it:
main_tiles_<name>.json, [{key, head, rows [{ch, val, unit, sub}], foot}]. The page drawn from a presentation must say
every one of them as main said it (tests/test_present_page.py). Run once from the repository's root, on macOS (the
window's scripts run in JavaScriptCore): `python tests/fixtures/present/make_main_tiles.py <tmp>`. Main's scripts are
taken from the tagged 0.6.0 commit (MAIN); the page stand-in and the run's state are today's."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from present_claims import FIXTURES, HERE, load  # noqa: E402

MAIN = "454704ec"                                   # version 0.6.0, the page as it stood before the presentation
MAIN_FILES = ("core.js", "panels.js", "tiles.js", "graph.js", "pages.js", "help.js", "creator.js", "main.js")

READ = """
var all = {}; QA.S.ui.tilesAll = { thd: true };
var t = __tilesRead('thd');
return t.tiles.map(function (x) { return { key: x.key, head: x.head, rows: x.rows.map(function (r) { return { ch: r.ch, val: r.val, unit: r.unit, sub: r.sub }; }), foot: x.foot }; });
"""


def main_tiles(tmp: Path, rec: dict, state: dict, schema: dict, help_topics: dict) -> list:
    from test_dac_window_pages import DOM
    from test_window_js import PAGE
    from app import headline as HL
    src = PAGE + DOM + "\n".join(subprocess.run(["git", "show", f"{MAIN}:app/ui/js/{f}"], cwd=ROOT, capture_output=True,
                                                 text=True, check=True).stdout for f in MAIN_FILES)
    got = {"measurement": "thd", "runId": rec.get("id") or "r0001", "results": rec["results"], "verdict": rec.get("verdict"),
           "own": rec.get("own"), "headline": HL.headline("thd", rec["results"], rec.get("own"))}
    src += ("\n;(function () { QA.S.server = " + json.dumps(state) + "; QA.S.help = " + json.dumps(help_topics)
            + "; QA.S.schema = " + json.dumps(schema) + "; QA.S.results = QA.S.results || {};"
            + " QA.S.results.thd = " + json.dumps(got) + "; QA.S.server.view.page = 'thd';"
            + " return JSON.stringify((function () {\n" + READ + "\n})()); })()")
    f = tmp / "main_window.js"
    f.write_text(src, encoding="utf-8")
    p = subprocess.run(["osascript", "-l", "JavaScript", str(f)], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def make(tmp: Path) -> dict:
    from app.client import Client
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    from test_window_js import HELP
    out = {}
    for name in FIXTURES:
        rec = load(name)
        d = Path(tempfile.mkdtemp(dir=tmp))
        ctl = Controller(Store(d / "d", config_dir=d / "c"), demo=True, fake_realtime=False)
        srv = AppServer(ctl, port=0, api_file=d / "api.json").start()
        try:
            cl = Client(api_file=d / "api.json")
            ctl.new_project("Main", {"dut": "none"})
            if rec["results"].get("generic"):
                ctl.patch_settings({"dac": {"source": "Audio device"}})
            out[name] = main_tiles(d, rec, ctl.state(), cl.schema(), HELP)
        finally:
            ctl.shutdown()
            srv.stop()
    return out


if __name__ == "__main__":
    for name, tiles in make(Path(sys.argv[1])).items():
        (HERE / f"main_tiles_{name}.json").write_text(json.dumps(tiles, ensure_ascii=False, indent=0), encoding="utf-8")
        print(name, len(tiles))
