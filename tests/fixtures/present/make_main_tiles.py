"""Freezes, beside each frozen run, every tile main's page (0.6.0's window code, its own tiles) drew for it, under each
of the page's settings in VARIANTS (as set up, the ratios in %, an external gain, the limits on):
main_tiles_<name>.json, {variant: [{key, head, rows [{ch, val, unit, sub}], feet [every foot's words], grade, gradeWhy}]}.
The page drawn from a presentation must say every one of them as main said it, each where it now stands
(tests/test_present_page.py). Run once from the repository's root, on macOS (the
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

# the page's settings each fixture is drawn under: as set up, THD and THD+N in %, an external gain, the limits on
VARIANTS = {"": None, "pct": {"thd": {"thdUnit": "%"}}, "ext": {"thd": {"extGain": 20.0}}, "limits": {"limits": {"on": True}}}

# a tile's claims as the page drew them: its key, title, every row, every foot (the leak foot too) and its grade
CLAIMS = """
function __claim(t) {
  var head = t.querySelector('.tile-head span'), fv = t.querySelector('.fv');
  return { key: t.getAttribute('data-tile'), head: head ? head.textContent : '',
           rows: t.querySelectorAll('.trow').map(function (r) { return { ch: (r.querySelector('.ch') || {}).textContent || '', val: (r.querySelector('.tval') || {}).textContent || '',
             unit: (r.querySelector('.tunit') || {}).textContent || '', sub: (r.querySelector('.tsub') || {}).textContent || '' }; }),
           feet: t.querySelectorAll('.tfoot').map(function (f) { return f.textContent; }),
           grade: fv ? fv.textContent : '', gradeWhy: fv ? fv.getAttribute('title') || '' : '' };
}
"""

READ = CLAIMS + """
QA.S.ui.tilesAll = { thd: true };
var body = __lay(QA.tiles('thd'));
return __select(body, '#tiles .tile').map(__claim);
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
    return {name: {v: tiles for v, tiles in by.items()} for name, by in _make(tmp).items()}


def _make(tmp: Path) -> dict:
    from app.client import Client
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    from test_window_js import HELP
    from app import settings as ST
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
            out[name] = {}
            for v, patch in VARIANTS.items():
                if patch:
                    ctl.patch_settings(patch)
                out[name][v] = main_tiles(d, rec, ctl.state(), cl.schema(), HELP)
                if patch:                          # each variant from the settings as set up
                    ctl.patch_settings({g: {k: ST.SCHEMA[g][k].default for k in x} for g, x in patch.items()})
        finally:
            ctl.shutdown()
            srv.stop()
    return out


if __name__ == "__main__":
    for name, tiles in make(Path(sys.argv[1])).items():
        (HERE / f"main_tiles_{name}.json").write_text(json.dumps(tiles, ensure_ascii=False, indent=0), encoding="utf-8")
        print(name, {v: len(t) for v, t in tiles.items()})
