"""The window's side of the drawing points: a DAC view's caption counts what is drawn and its cursor reads every value
on an axis to one place; two crosstalk directions are one list of steps, never a gap in each curve; the window's rule
for that list is the program's; a level is signed in the window's own lines (the run line, the settings' hints, the
graph's ticks and cursor); the settings column of a DAC's Level & distortion speaks of its readings as the DAC page sets
them and offers no second pane; a clipped run is never advised a lower range; a gain not yet applied says so; the
readability check catches a pair of channels written to two places. The graph's pieces run in node with the browser's
globals stubbed; the settings column as tests/test_window_js.py runs it (JavaScriptCore, macOS)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app import present_sweeps as SW

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "app" / "ui" / "js"
need_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed: the window's graph is not run")

NODE = """
const fs = require('fs'), vm = require('vm');
const [dir, body, args] = [process.argv[1], process.argv[2], JSON.parse(process.argv[3])];
const doc = { addEventListener() {}, querySelector() { return null; }, getElementById() { return null; } };
const win = { addEventListener() {}, document: doc, location: { search: '' }, setTimeout, clearTimeout,
              localStorage: { getItem() { return null; }, setItem() {} } };
win.window = win;
const ctx = Object.assign({ console }, win, { window: win });
vm.createContext(ctx);
for (const f of ['core.js', 'tiles.js', 'present.js', 'graph.js']) vm.runInContext(fs.readFileSync(dir + '/' + f, 'utf8'), ctx, { filename: f });
ctx.args = args;
process.stdout.write(JSON.stringify(vm.runInContext('(function (QA) {' + body + '})(window.QA)', ctx)));
"""


def node(body: str, args=None):
    p = subprocess.run(["node", "-e", NODE, str(JS), body, json.dumps(args)], capture_output=True, text=True, timeout=60, check=True)
    return json.loads(p.stdout)


def _series(key, ch, xs, ys, **more):
    return dict({"key": key, "label": key.split(":")[0], "channel": ch, "x": xs, "y": ys, "xUnit": "dB", "yUnit": "dB",
                 "kind": "line", "role": "measured"}, **more)


LEVELS = [-60.0, -50.0, -40.0, -30.0]
TVL = {"graph": {"views": {"thdn-level": {"title": "THD+N against level", "x": {"label": "Level", "unit": "dB"}, "y": {"label": "Level", "unit": "dB"},
                                          "series": [_series("thdnVsLevel:L", "L", LEVELS, [-60.0, -70.12, -78.25, -88.5]),
                                                     _series("thdnVsLevel:R", "R", LEVELS, [-61.0, -71.0, -79.0, -89.0]),
                                                     # (the same THD+N kept again among its parts: drawn once)
                                                     _series("x4:thdnInParts:L", "L", LEVELS[1:], [-70.12, -78.25, -88.5]),
                                                     _series("x4:noisePart:L", "L", LEVELS[1:], [-70.5, -78.9, -88.75]),
                                                     _series("x4:thdPart:L", "L", LEVELS[1:], [None, None, None])]}}}}


@need_node
def test_a_dac_view_s_caption_counts_the_traces_it_draws_and_its_cursor_reads_each_once_to_one_place():
    got = node("QA.S.ui.showL = true; QA.S.ui.showR = true; var M = QA.graph.dacModel('tvl', args, 'thdn-level');"
               " return { chip: M.chip, dp: M.y.dp, xdp: M.x.dp, lines: M.series.filter(function (s) { return s.type === 'line' && s.width !== 0.001 && s.pts.some(function (p) { return p[1] !== null; }); }).length,"
               " cur: M.cursor(M.x.map(-40)).parts.map(function (p) { return p.t; }) };", TVL)
    assert got["chip"].startswith("3 traces"), got                  # (L, R and the noise part: the repeat drawn once)
    assert got["lines"] == 3
    vals = got["cur"][1:]
    assert len(vals) == 3 and all(v.endswith(" dB") for v in vals), got["cur"]
    places = {len(m.group(1)) for v in vals for m in [re.search(r"\.(\d+) dB$", v)] if m}
    assert places == {got["dp"] + 1}, got                           # (one decimal finer than the axis's ticks, every value)
    assert got["cur"][0] == "−40." + "0" * (got["xdp"] + 1) + " dB"


XT = {"graph": {"views": {"crosstalk": {"title": "Crosstalk", "x": {"label": "Frequency", "unit": "Hz", "log": True}, "y": {"label": "Level", "unit": "dB"},
                                        "series": [_series("crosstalk:L", "L", [20.0, 31.5, 63.0, 125.0], [-98.0, -98.1, -98.2, -98.3], xUnit="Hz", logX=True),
                                                   _series("crosstalk:R", "R", [20.08, 31.6, 63.2, 125.4], [-97.0, -97.1, -97.2, -97.3], xUnit="Hz", logX=True)]}}}}


@need_node
def test_two_crosstalk_directions_a_little_apart_are_drawn_whole_with_no_gap():
    got = node("QA.S.ui.showL = true; QA.S.ui.showR = true; var M = QA.graph.dacModel('xtalk', args, 'crosstalk');"
               " return M.series.filter(function (s) { return s.type === 'line' && s.data; }).map(function (s) { return s.pts.map(function (p) { return p[1]; }); });", XT)
    assert len(got) == 2 and all(len(ys) == 4 and all(y is not None for y in ys) for ys in got), got


@need_node
def test_the_window_lists_two_directions_steps_as_the_program_does():
    cases = [[[20.0, 31.5, 63.0], [20.08, 31.6, 63.2, 125.0]], [[1000.0, 1059.5], [1000.0]], [[20.0, 25.0], [20.02, 25.03]], [[], [50.0]]]
    got = node("return args.map(function (c) { return [QA.stepsOf(c), QA.stepTol(c)]; });", cases)
    assert got == [[SW.steps_of(c), pytest.approx(SW.step_tol(c))] for c in cases]


@need_node
def test_an_axis_of_levels_and_the_cursor_sign_each_figure():
    got = node("return { tick: QA.fig.signed('20'), zero: QA.fig.signed('0'), line: QA.fig.signedLevels('L 7.7 dBV · 0.5 V'),"
               " sg: QA.sg(0.0004, 3) };")
    assert got == {"tick": "+20", "zero": "0", "line": "L +7.7 dBV · 0.5 V", "sg": "0.000"}
    graph = (JS / "graph.js").read_text(encoding="utf-8")
    assert "fillText(tickText(t, M.y.pct ? '%' : M.yUnit)" in graph and "QA.fig.signedLevels(QA.minus(p.t))" in graph


# == the settings column (JavaScriptCore) ==============================================================================

pytest.importorskip("matplotlib")
osa = pytest.mark.skipif(shutil.which("osascript") is None, reason="the window's scripts are run in JavaScriptCore through osascript (macOS)")


@osa
def test_a_dac_level_and_distortion_s_column_speaks_of_the_dac_page_s_readings_and_offers_no_second_pane(tmp_path):
    from test_window_js import app as _app, window_js  # noqa: F401
    from app.client import Client
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        c = Client(api_file=tmp_path / "api.json")
        c.new_project("DAC", dut="none")
        c.set(dac={"source": "Test files", "player": "This computer", "readS": 0.25})
        st = ctl.state()
        st["view"]["page"] = "thd"
        col = window_js(tmp_path, "return QA.panels('thd');", st, c.schema(), {})
        words = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", col))
        assert "The readings are the DAC page’s, 0.25 s each" in words and "per reading" not in words, words[:400]
        assert "a new reading every" not in words and "A reading every" not in words and " ms · " not in words
        assert 'data-set="thd.panes"' not in col and "Another view of the same run" not in words
        assert "Two extra acquisitions, each output alone" not in words
    finally:
        ctl.shutdown()
        srv.stop()


def test_a_clipped_run_is_never_advised_a_lower_range_and_a_gain_not_applied_says_so():
    """The settings column's words, read where they are made (app/ui/js/panels.js)."""
    src = (JS / "panels.js").read_text(encoding="utf-8")
    hint = src[src.index("const rangeHint = "):src.index("const rangeRow = ")]
    clipped, lower = hint.index("results.overloaded === true"), hint.index("a lower range would read less noise")
    assert clipped < lower and "This run clipped the input: a higher range reads it." in hint
    eg = src[src.index("const egHint = "):src.index("const egHint0 = ")]
    assert "it.inReadings === false" in eg and "Once applied (Analyse again now)" in eg


SEVEN = {"graph": {"views": {"thdn-level": {"title": "THD+N against level", "x": {"label": "Level", "unit": "dB"}, "y": {"label": "Level", "unit": "dB"},
                                            "series": [_series(f"part{i}:L", "L", LEVELS, [-60.0 - i, -70.0 - i, -80.0 - i, -90.0 - i]) for i in range(7)]}}}}


@need_node
def test_the_cursor_reads_every_trace_the_legend_names_the_seventh_too():
    got = node("QA.S.ui.showL = true; QA.S.ui.showR = true; var M = QA.graph.dacModel('tvl', args, 'thdn-level');"
               " return M.cursor(M.x.map(-40)).parts.map(function (p) { return p.t; });", SEVEN)
    assert len(got) == 1 + 7 and got[-1].endswith(" dB") and "−86" in got[-1], got


@need_node
def test_the_window_says_a_note_once_for_the_rows_it_covers_and_leaves_it_out_of_them():
    t = {"rows": [["−10 dBFS", "x", "a; b"], ["−20 dBFS", "x", "b"], ["−30 dBFS", "x", "b"], ["−40 dBFS", "x", "b; c"]],
         "groups": [{"text": "b", "rows": [0, 1, 2, 3], "where": "4 steps"}]}
    got = node("return QA.present.ungrouped(args);", t)
    assert [r[2] for r in got] == ["a", "", "", "c"]
    assert node("return QA.present.ungrouped(args);", dict(t, groups=[])) == t["rows"]     # (no group: as stored)
