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
def test_a_dac_view_s_caption_counts_every_trace_and_says_which_lie_under_another_and_its_cursor_reads_to_one_place():
    """Two measurements that coincide (the THD+N kept again among its parts) are both drawn, named and counted, the
    caption saying how many lie exactly under another; only the same series twice (one key, one channel) is drawn once.
    The cursor reads every trace (a seventh too), each value one decimal finer than its axis as it is now (zoomed)."""
    got = node("QA.S.ui.showL = true; QA.S.ui.showR = true; var M = QA.graph.dacModel('tvl', args, 'thdn-level');"
               " var c0 = M.cursor(M.x.map(-40)).parts.map(function (p) { return p.t; });"
               " var dp0 = M.y.dp; M.y = Object.assign({}, M.y, { dp: M.y.dp + 2 });"
               " return { chip: M.chip, dp: dp0, xdp: M.x.dp, cur: c0, zoomed: M.cursor(M.x.map(-40)).parts.map(function (p) { return p.t; }) };", TVL)
    assert got["chip"].startswith("4 traces, 1 of them lying exactly under another (") and " under " in got["chip"].split("another (")[1], got
    vals = got["cur"][1:]
    assert len(vals) == 4 and all(v.endswith(" dB") for v in vals), got["cur"]
    places = {len(m.group(1)) for v in vals for m in [re.search(r"\.(\d+) dB$", v)] if m}
    assert places == {got["dp"] + 1}, got                           # (one decimal finer than the axis's ticks, every value)
    assert got["cur"][0] == "−40." + "0" * (got["xdp"] + 1) + " dB"
    zp = {len(m.group(1)) for v in got["zoomed"][1:] for m in [re.search(r"\.(\d+) dB$", v)] if m}
    assert zp == {min(got["dp"] + 3, 3)}, got["zoomed"]               # (the axis as it is now, never finer than 0.001 dB)
    twice = {"graph": {"views": {"thdn-level": dict(TVL["graph"]["views"]["thdn-level"], series=TVL["graph"]["views"]["thdn-level"]["series"][:2]
                                                     + [TVL["graph"]["views"]["thdn-level"]["series"][0]])}}}
    got = node("QA.S.ui.showL = true; QA.S.ui.showR = true; return QA.graph.dacModel('tvl', args, 'thdn-level').chip;", twice)
    assert got.startswith("2 traces ·"), got                        # (one key of one channel twice: drawn once)


@need_node
def test_the_cursor_reads_every_trace_the_legend_names_the_seventh_too():
    got = node("QA.S.ui.showL = true; QA.S.ui.showR = true; var M = QA.graph.dacModel('tvl', args, 'thdn-level');"
               " return M.cursor(M.x.map(-40)).parts.map(function (p) { return p.t; });", SEVEN)
    assert len(got) == 1 + 7 and got[-1].endswith(" dB") and "−86" in got[-1], got


FS = [20.0, 31.5, 63.0, 125.0]
XT = {"graph": {"views": {"crosstalk": {"title": "Crosstalk", "x": {"label": "Frequency", "unit": "Hz", "log": True}, "y": {"label": "Level", "unit": "dB"},
                                        "series": [_series("crosstalk:L", "L", [f * 1.004 for f in FS], [-98.0, -98.1, -98.2, -98.3], xUnit="Hz", logX=True,
                                                           bounds=["<", "<", "<", "<"]),
                                                   _series("crosstalk:R", "R", FS, [-97.0, -97.1, -97.2, -97.3], xUnit="Hz", logX=True,
                                                           bounds=["<", "<", "<", "<"])]}}}}


@need_node
def test_two_crosstalk_directions_are_drawn_on_the_rows_the_program_gives_and_read_in_the_legend_s_order():
    """The window draws the rows app.present_sweeps.xtalk_rows gives with the view (never a matching of its own): each
    direction whole, no gap; the cursor L→R before R→L, each direction's own frequency said where it is not the row's;
    a view all of bounds says what its rings mean, never "measured solid"."""
    view = XT["graph"]["views"]["crosstalk"]
    al = SW._xtalk_view_rows({}, view)
    res = {"graph": {"views": {"crosstalk": dict(view, align=al)}}}
    got = node("QA.S.ui.showL = true; QA.S.ui.showR = true; var M = QA.graph.dacModel('xtalk', args, 'crosstalk');"
               " return { ys: M.series.filter(function (s) { return s.type === 'line' && s.data && !s.ring; }).map(function (s) { return s.pts.map(function (p) { return p[1]; }); }),"
               " xs: M.series.filter(function (s) { return s.type === 'line' && s.data && !s.ring; }).map(function (s) { return s.pts.map(function (p) { return p[0]; }); }),"
               " cur: M.cursor(M.x.map(63)).parts.map(function (p) { return p.t; }), chip: M.chip };", res)
    assert len(got["ys"]) == 2 and all(len(ys) == 4 and all(y is not None for y in ys) for ys in got["ys"]), got
    assert all(xs == [r["f"] for r in al["rows"]] for xs in got["xs"]), got
    assert got["cur"][1].startswith("L→R") and got["cur"][2].startswith("R→L") and got["cur"][2].endswith("at 63.3 Hz"), got["cur"]
    assert "solid: measured" not in got["chip"] and "ringed: a bound; the true figure is at or below it" in got["chip"], got["chip"]


@need_node
def test_an_axis_of_levels_and_the_cursor_sign_each_figure():
    """The ticks the graph draws (QA.graph.tickWords, what pictureAxes hands a picture) of an axis of levels signed; the
    cursor's and the pins' words signed by the one rule, a person's own words in them never."""
    view = {"title": "Residual", "x": {"label": "Level", "unit": "dB"}, "y": {"label": "Level", "unit": "dBV"},
            "series": [_series("residual:L", "L", LEVELS, [-20.0, -5.0, 5.0, 20.0], yUnit="dBV")]}
    got = node("QA.S.ui.showL = true; QA.S.ui.showR = true; var M = QA.graph.dacModel('tvl', args, 'residual');"
               " var A = QA.graph.pictureAxes(M); return { y: A.y.ticks.map(function (t) { return t[1]; }).filter(Boolean),"
               " line: QA.fig.signedLevels('L 7.7 dBV · 0.5 V', []), keep: QA.fig.signedLevels('Amp 2 dBV at 2 dBV', ['Amp 2 dBV']),"
               " sg: QA.sg(0.0004, 3) };", {"graph": {"views": {"residual": view}}})
    assert any(t.startswith("+") for t in got["y"]) and all(not re.match(r"^\d*[1-9]", t) for t in got["y"]), got["y"]
    assert got["line"] == "L +7.7 dBV · 0.5 V" and got["keep"] == "Amp 2 dBV at +2 dBV" and got["sg"] == "0.000", got


@need_node
def test_the_strip_names_the_readings_the_page_shows_a_line_each_never_a_figure_cut():
    """A line a reading, never a figure without its name: two channels as "117 / 116 dB", the words after the unit
    dropped first, then the name shortened by a fixed list; the whole line in the hover; a card hidden never named."""
    parts = [{"id": "thdn", "name": "THD+N", "text": "−116 dB"},
             {"id": "dynamicRange", "name": "Dynamic range", "text": "L 117, R 116 dB CCIR-RMS"},
             {"id": "enob", "name": "ENOB", "text": "18.5 bits"}]
    got = node("return [QA.present.stripLines(args, []), QA.present.stripLines(args, ['dynamicRange'])];", parts)
    assert got[0] == [{"text": "THD+N: −116 dB", "title": "THD+N: −116 dB"},
                      {"text": "Dynamic range: 117 / 116 dB", "title": "Dynamic range: L 117, R 116 dB CCIR-RMS"}], got[0]
    assert [x["text"] for x in got[1]] == ["THD+N: −116 dB", "ENOB: 18.5 bits"]          # (a card hidden: never named)
    got = node("return QA.present.stripLines([{ id: 'a', name: 'Dynamic range, unweighted', text: 'L 117.5, R 116.5 dB CCIR-RMS' }], []);")
    assert got[0]["text"] == "Dyn. range, unweighted: 117.5 / 116.5 dB", got
    got = node("return QA.present.stripLines([{ id: 'a', name: 'Frequency response flatness', text: '+0.271 dB' }], []);")
    assert got == [{"text": "Flatness: +0.271 dB", "title": "Frequency response flatness: +0.271 dB"}], got
    # (0.24.0's longer names, each line measured at 1280: the two that no longer read whole have a short form)
    got = node("return QA.present.stripLines([{ id: 'a', name: 'RMS level', text: '+9.115 dBV / +9.108 dBV' }, "
               "{ id: 'b', name: 'Extrapolated full-scale output', text: '2 V (from the gain at −20 dBFS)' }], []);")
    assert [x["text"] for x in got] == ["RMS: +9.115 dBV / +9.108 dBV", "Extrap. full-scale output: 2 V (from the gain at −20 dBFS)"], got


@need_node
def test_a_note_said_once_for_its_rows_is_left_out_of_them_and_back_on_them_when_sorted():
    t = {"rows": [["−10 dBFS", "x", "a; b"], ["−20 dBFS", "x", "b"], ["−30 dBFS", "x", "b"], ["−40 dBFS", "x", "b; c"]],
         "groups": [{"text": "b", "rows": [0, 1, 2, 3], "where": "4 steps"}]}
    got = node("return QA.present.ungrouped(args);", t)
    assert [r[2] for r in got] == ["a", "", "", "c"]
    assert node("return QA.present.ungrouped(args);", dict(t, groups=[])) == t["rows"]     # (no group: as stored)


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
        c.set(dac={"source": "Test files", "player": "This computer", "acquisitionS": 0.25})
        st = ctl.state()
        st["view"]["page"] = "thd"
        col = window_js(tmp_path, "return QA.panels('thd');", st, c.schema(), {})
        words = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", col))
        assert "acquisitions of 0.25 s or longer at 192 kHz" in words and "Uses FFT size and Window from this page. All other settings come from the DAC page." in words and "per reading" not in words, words[:400]
        assert "a new reading every" not in words and "Logging interval" not in words and " ms · " not in words
        assert 'data-set="thd.panes"' not in col and "Another view of the same run" not in words
        assert "Two extra acquisitions, each output alone" not in words
    finally:
        ctl.shutdown()
        srv.stop()


@osa
def test_a_clipped_run_is_never_advised_a_lower_range_nor_one_it_has_and_a_gain_not_applied_says_so(tmp_path):
    """The settings column drawn (JavaScriptCore): a run whose input clipped on +6 dBV, with +6 dBV set, is told a higher
    range reads it, never that a lower one would read less noise; with +12 set, that this range is higher; on the highest,
    clipped on the highest, that it clipped there; an external gain changed and not yet applied says what it will do once applied."""
    from test_window_js import window_js
    from test_changed_column_window import item
    from app.client import Client
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        c = Client(api_file=tmp_path / "api.json")
        c.new_project("Amp", dut="device", device="an amplifier", load=8)
        out = {}
        for rng, on in ((6, 6), (12, 6), (42, 42)):
            c.set(thd={"range": rng, "level": -10.0, "extGain": 6.0})
            st = ctl.state()
            st["view"]["page"] = "thd"
            st.setdefault("current", {})["thd"] = "r0009"
            st["changes"]["thd"] = {"run": [], "applied": [item("thd", "extGain", 0.0, inReadings=False)]}
            body = ("QA.S.results.thd = { runId: 'r0009', results: { overloaded: true, inputRange: " + str(on) + ", channels: {} } };"
                    " return QA.panels('thd');")
            out[rng] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", window_js(tmp_path, body, st, c.schema(), {})))
        assert "⚠ This run clipped the input: a higher range reads it." in out[6] and "a lower range has a lower noise floor" not in out[6], out[6][:600]
        assert "⚠ This run clipped the input on the +6 dBV range; this range is higher." in out[12].replace("\u00a0", " ")
        assert "⚠ This run clipped the input on the highest range." in out[42] and "a higher range" not in out[42]
        assert "Not applied yet. Recalculate applies it" in out[6]
    finally:
        ctl.shutdown()
        srv.stop()

SEVEN = {"graph": {"views": {"thdn-level": {"title": "THD+N against level", "x": {"label": "Level", "unit": "dB"}, "y": {"label": "Level", "unit": "dB"},
                                            "series": [_series(f"part{i}:L", "L", LEVELS, [-60.0 - i, -70.0 - i, -80.0 - i, -90.0 - i]) for i in range(7)]}}}}


@need_node
def test_a_crosstalk_point_reads_in_the_cursor_as_its_table_writes_it():
    """A view of one step quantity: the cursor writes each figure to the places the table's column does ("−98.1 dB", a
    bound whole dB "< −142 dB"), one reading one way on the page."""
    view = XT["graph"]["views"]["crosstalk"]
    res = {"graph": {"views": {"crosstalk": dict(view, align=SW._xtalk_view_rows({}, view), places={"dp": 1, "boundDp": 0, "signed": False})}}}
    got = node("QA.S.ui.showL = true; QA.S.ui.showR = true; var M = QA.graph.dacModel('xtalk', args, 'crosstalk');"
               " return M.cursor(M.x.map(20)).parts.map(function (p) { return p.t; });", res)
    assert got[1] == "L→R < −97 dB" and got[2].startswith("R→L < −98 dB"), got


@need_node
def test_the_steps_table_sorts_signed_figures_bounds_and_words_by_their_values():
    """The step table's sort reads each displayed cell for its value: a signed figure, a bound, a figure with a note,
    a figure in kHz; a dash or words sort last (the sort puts null last)."""
    cells = ["+2.0 dB", "−3.1 dB", "< −147.6 dB", "+0.5 dB (not judged)", "—", "1.2 kHz", "980 Hz", "not read"]
    got = node("return args.map(function (c) { return QA.present.sortValue(c); });", cells)
    assert got == [2.0, -3.1, -147.6, 0.5, None, 1200.0, 980.0, None], got
