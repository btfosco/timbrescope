"""What the window prints and asks for, run in JavaScriptCore as tests/test_window_js.py runs the window:

1. No DAC figure is printed finer than its unit's step (specification 11): the step table the scripts hold is dac.text.STEPS,
   and every figure of a DAC result (tiles, a standing's interval, the clock line, the DAC page, the graph's read-out
   and ticks) and of the new tiles (leakage, averaging, a window's costs) reads as the server prints it.
2. The hookup sheet opens before an analogue run that only listens, as it always has, and before a DAC run.
3. While idle the window asks GET /windows only for what is shown: the chosen window's costs; the others once the
   select's list is opened, one at a time, dropped when the size or the page changes; nothing where no window is shown.
4. The sweep's hint for a leaky window names the recommended window the select marks, not a typed one."""
import html
import json
import math
import re

import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

from test_window_js import window_js, window_js_async  # noqa: E402  (skips off macOS)
from test_dac_window_pages import window, _made, _rd, _tiles_against_cells  # noqa: E402

import dac.native as N  # noqa: E402
from dac import text as T  # noqa: E402
from app import dacviews as DV  # noqa: E402
from app.client import Client  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.server import AppServer  # noqa: E402
from app.store import Store  # noqa: E402


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    """Anything that may build the compiled library builds it in a temporary folder."""
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def app(tmp_path):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    c.new_project("Gate window", dut="device", device="A line stage")
    c.connect()
    yield c, ctl, tmp_path
    ctl.shutdown()
    srv.stop()


def js(app, body, ui=None):
    c, ctl, tmp = app
    return window_js(tmp, body, ctl.state(), c.schema(), ui)


# ---- 1. figures to their unit's step ------------------------------------------------------------------------------------

UNITS = ["", "dB", "dBc", "dBFS", "dBV", "dBu", "dB SA-CD", "dBV/√Hz", "ppm", "ppm/s", "%", "°", "°C", "V", "ns", "Hz", "bins", " dB "]


def test_the_window_s_step_table_is_dac_text_s(app):
    ans = js(app, "return { steps: QA.DAC_STEPS, by: " + json.dumps(UNITS) + ".map(QA.dacStepFor) };")
    assert ans["steps"] == T.STEPS
    assert ans["by"] == [T.step_for(u) for u in UNITS]


def test_a_dac_figure_under_its_unit_s_step_reads_as_the_report_prints_it(app):
    """The gate's runs: gainMatching −2.59e-7 dB, compressionFs −1.94e-6 dB, response:20 7.45e-7 dB. Each tile row, the
    standing's interval and the clock line read as app.dacviews prints the same reading."""
    c, ctl, tmp = app
    rs = [_rd("gainMatching", -2.59e-7, "dB", "verified"),
          _rd("compressionFs", -1.94e-6, "dB", "interval", interval=[-0.0000123, 0.0016]),
          _rd("response:20", 7.45e-7, "dB", "limited by the test signal", interval=[None, 0.00031]),
          _rd("phase", 0.0000456, "dBc", "not judged"),          # (degrees: test_dac_window_pages holds QA.dacFig to T.sig)
          _rd("drift", 0.0000123, "ppm", "verified"),
          _rd("level", -20.0000004, "dBFS", "verified", "L"),
          _rd("thdn", -0.00049, "%", "not judged")]
    res = _made(rs, l1Dbfs=-0.5, l2V=1.99, record={"l1Dbfs": -0.5, "l2V": 1.99}, clock={"ppm": 0.0000123, "sigmaNs": 0.000356})
    rows = {(k, ch): row for k, ch, row in _tiles_against_cells(c, ctl, tmp, res)}       # every row against DV.cell
    assert rows[("gainMatching", "")]["val"] == "0.000" and rows[("gainMatching", "")]["unit"] == "dB"
    assert rows[("compressionFs", "")]["val"] == "0.000" and rows[("compressionFs", "")]["sub"] == "between −0.001 and 0.002 dB"
    assert rows[("response:20", "")]["sub"] == "limited by the test signal; at most 0.001 dB, perhaps nothing"
    assert rows[("phase", "")]["val"] == "0.000" and rows[("drift", "")]["val"] == "0.0000" and rows[("thdn", "")]["val"] == "−0.0005"
    assert rows[("level", "L")]["val"] == "−20"
    # the clock line under the tiles: the offset to 0.0001 ppm, nought with no sign; the scatter in the unit that reads
    # best, as the record's "Timing scatter (sigma)" row prints it (0.000356 ns as 0.356 ps)
    foot = window(tmp, "QA.S.results.thd = { results: " + json.dumps(res) + " }; return __tilesRead('thd').foot;", ctl.state(), c.schema())
    assert DV._time_words(0.000356) == "0.356 ps"
    assert "clock 0.0000 ppm, σ 0.356 ps" in foot and "+0.0000" not in foot and " ns" not in foot, foot
    assert T.num(0.0000123, "ppm", signed=True) == "0.0000 ppm"
    res["dac"]["clock"] = {"ppm": -47.123}
    foot = window(tmp, "QA.S.results.thd = { results: " + json.dumps(res) + " }; return __tilesRead('thd').foot;", ctl.state(), c.schema())
    assert "clock −47.1 ppm" in foot
    res["dac"]["clock"] = {"ppm": 3.21}
    foot = window(tmp, "QA.S.results.thd = { results: " + json.dumps(res) + " }; return __tilesRead('thd').foot;", ctl.state(), c.schema())
    assert "clock +3.21 ppm" in foot


def test_the_clock_scatter_reads_in_the_unit_the_record_prints_it_in(app):
    """QA.dacTime (the clock line's scatter) and app.dacviews._time_words alike: ps under 1 ns, ns, µs from 1000 ns,
    nought as 0 ns; and the clock gate's own note (dac.clock.blocks) writes a scatter under 1 ns in ps too."""
    from dac.clock import blocks as B
    vals = [0.000356, 0.00274, -0.00427, 0.5, 0.999, 1.0, 3.21, 999.4, 1000.0, 1534.0, 0.0]
    got = js(app, "return " + json.dumps(vals) + ".map(QA.dacTime);")
    assert got == [DV._time_words(v).replace("-", "−") for v in vals], got
    assert got[0] == "0.356 ps" and got[3] == "500 ps" and got[6] == "3.21 ns" and got[9] == "1.53 µs" and got[10] == "0 ns"
    assert B._t(2.74e-12) == DV._time_words(0.00274) == "2.74 ps"
    assert B._t(3.21e-9) == "3.21 ns" and B._t(0.0) == "0 ns" and B._t(1.53e-6) == "1.53 µs"
    g = B.gate(4.27e-12, 3.97e-12, 60, 997.0, figure_db=-120.0)
    assert "σ 4.27 ps" in g.note and " ns" not in g.note, g.note


def test_a_tile_s_head_drops_every_form_of_claim_the_label_carries(app):
    """The headline tile names the reading without its claim (the foot says it): each of the claim forms dac.meas.aes17
    makes, as aes17.labelled writes it into a label, comes off; a citation of a condition (5.2.8) is not a claim."""
    from dac.meas import aes17 as A17
    labels = [A17.labelled("Phase linearity", A17.claim("6.8.4", form))
              for form in (A17.CLAIM_FULL, A17.CLAIM_METHOD, A17.CLAIM_READING)]
    labels.append(A17.labelled("THD+N, 20 kHz band", A17.claim("6.3.1", A17.CLAIM_METHOD, in_part=True)))
    assert labels[2] == "Phase linearity (a reading of AES17 6.8.4)", labels
    got = js(app, "return " + json.dumps(labels) + ".map(QA.dacHead);")
    assert got == ["Phase linearity"] * 3 + ["THD+N, 20 kHz band"], got


def test_the_graph_s_read_out_and_ticks_keep_to_the_y_unit_s_step(app):
    """A flat response: every point within a millionth of a dB. The read-out prints "0.000 dB" (the server's text), and the
    axis spans a few steps at least, so no two of its labels read alike."""
    c, ctl, tmp = app
    xs = [20.0, 100.0, 1000.0, 10000.0, 20000.0]
    ys = [7.45e-7, -2.1e-7, 0.0, 3.3e-7, -9.9e-7]
    view = {"title": "Frequency response", "x": {"label": "Frequency", "unit": "Hz", "log": True}, "y": {"label": "Level", "unit": "dB"},
            "series": [{"key": "response", "label": "Response, L", "channel": "L", "role": "measured", "x": xs, "y": ys}]}
    res = _made([_rd("thdn", -100.0, "dB", "verified")])
    res["graph"] = {"views": {"response": view}}
    ans = window(tmp, "QA.S.results.tvf = { results: " + json.dumps(res) + " }; QA.S.server.view.page = 'tvf'; QA.graph.invalidate(); QA.graph.render('tvf');"
                      " var M = QA.graph.model(); var c = M.cursor(M.x.map(1000));"
                      " return { parts: c.parts.map(function (p) { return p.t; }), ticks: M.y.ticks.filter(function (t) { return t.label; }).map(function (t) { return t.label; }) };",
                 ctl.state(), c.schema())
    assert ans["parts"][0] == "1000 Hz" and ans["parts"][1] == "Response L 0 dB", ans["parts"]
    for x, y in zip(xs, ys):
        got = window(tmp, "QA.S.results.tvf = { results: " + json.dumps(res) + " }; QA.S.server.view.page = 'tvf'; QA.graph.invalidate(); QA.graph.render('tvf');"
                          " var M = QA.graph.model(); return M.cursor(M.x.map(" + json.dumps(x) + ")).parts[1].t;", ctl.state(), c.schema())
        assert got == "Response L " + T.num(y, "dB"), (x, got)
    ticks = ans["ticks"]
    assert len(ticks) >= 2 and len(set(ticks)) == len(ticks), ticks
    assert all(re.fullmatch(r"−?\d+(\.\d{1,3})?", t) for t in ticks), ticks            # never finer than 0.001 dB


def test_the_graph_s_read_out_rounds_a_bound_outward_as_the_report_does(app):
    """A point that is a bound reads in the cursor as dac.text.bound prints it: a "<" bound rounded up, a ">" bound
    rounded down ([design errata E20]), so "< −110.68 dBc" reads "< −110 dBc", never "< −111 dBc"."""
    c, ctl, tmp = app
    xs, ys, bs = [1000.0, 2000.0], [-110.68, 110.68], ["<", ">"]
    view = {"title": "Spurious", "x": {"label": "Frequency", "unit": "Hz", "log": True}, "y": {"label": "Level", "unit": "dBc"},
            "series": [{"key": "spur", "label": "Spurs, L", "channel": "L", "role": "measured", "x": xs, "y": ys, "bounds": bs}]}
    res = _made([_rd("thdn", -100.0, "dB", "verified")])
    res["graph"] = {"views": {"spur": view}}
    got = [window(tmp, "QA.S.results.tvf = { results: " + json.dumps(res) + " }; QA.S.server.view.page = 'tvf'; QA.graph.invalidate(); QA.graph.render('tvf');"
                       " var M = QA.graph.model(); return M.cursor(M.x.map(" + json.dumps(x) + ")).parts[1].t;", ctl.state(), c.schema()) for x in xs]
    assert got == ["Spurs L " + T.bound(b, y, "dBc") for b, y in zip(bs, ys)], got
    assert got == ["Spurs L < −110 dBc", "Spurs L > 110 dBc"], got


def test_each_tick_s_label_names_its_own_value_at_the_unit_s_step(app):
    """A response within about ±0.006 dB (a DAC's flatness) was ticked every 0.0025 dB, which prints to the step as 0.003
    and 0.007: labels that misstate their ticks and look unevenly spaced. The spacing is now a whole number of the axis
    unit's steps, so each label reads back as its tick's own value and as dac.text prints that value."""
    c, ctl, tmp = app
    cases = [(u, h) for u in ("dB", "ppm", "%") for h in (0.0005, 0.0006, 0.002, 0.0055, 0.006, 0.0065, 0.012, 0.055, 0.6, 7.0)]
    res = _made([_rd("thdn", -100.0, "dB", "verified")])
    body = ("var base = " + json.dumps(res) + "; var out = []; " + json.dumps(cases) + ".forEach(function (cu) { var u = cu[0], h = cu[1];"
            " var res = JSON.parse(JSON.stringify(base)); res.graph = { views: { response: { title: 'R', x: { label: 'Frequency', unit: 'Hz', log: true }, y: { label: 'Level', unit: u },"
            " series: [{ key: 'response', label: 'Response, L', channel: 'L', role: 'measured', x: [20, 1000, 20000], y: [-h, 0.0001 * h, h] }] } } };"
            " QA.S.results.tvf = { results: res }; QA.S.server.view.page = 'tvf'; QA.graph.invalidate(); QA.graph.render('tvf'); var M = QA.graph.model();"
            " out.push([u, h, M.y.step, M.y.ticks.map(function (t) { return [t.v, t.label]; })]); }); return out;")
    got = window(tmp, body, ctl.state(), c.schema())
    seen = set()
    for u, h, step, ticks in got:
        st = T.step_for(u)
        assert abs(step / st - round(step / st)) < 1e-6 and step >= st * (1 - 1e-9), (u, h, step)
        assert len(ticks) >= 3, (u, h, ticks)
        for v, label in ticks:
            assert abs(float(label.replace("−", "-")) - v) < 1e-12, (u, h, v, label)
            assert label == T.sig(v, step=st), (u, h, v, label)
        seen.add((u, round(step, 12)))
    assert ("dB", 0.005) in seen or ("dB", 0.002) in seen                          # the ±0.006 dB case: no 0.0025 any more
    assert not any(abs(s / T.step_for(u) - 2.5) < 1e-9 for u, s in seen)


def test_the_dac_page_s_cards_keep_to_the_step(app):
    """The DAC page's own cards (compression at full scale, clock, the DSD offset) as dac.text prints them."""
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device"})
    res = {"generic": "dac", "summary": "", "checks": [], "channels": {"L": {"gainDbVfs": 6.02, "compressionFs": -1.94e-6}}, "graph": {"views": {}},
           "dac": {"route": "Audio device", "device": {"name": "A DAC"}, "format": "PCM 48 kHz 24-bit", "paths": [], "headline": [], "results": [],
                   "record": {"l1Dbfs": -0.5, "l2V": 1.99, "dsdOffsetDb": -0.0000004}, "clock": {"ppm": 0.00003, "driftPpmPerS": -0.000012},
                   "sentence": "", "l1Dbfs": -0.5, "l2V": 1.99}}
    ex = html.unescape(window(tmp, "QA.S.results.dac = { runId: 'r1', results: " + json.dumps(res) + " }; QA.S.server.view.page = 'dac'; return QA.pages.extra('dac');",
                              ctl.state(), c.schema()))
    vals = re.findall(r'<span class="tval[^"]*">(.*?)</span><span class="tunit">(.*?)</span>', ex)
    assert ("0.000", "dB") in vals and ("0.0000", "ppm") in vals and ("0.0000", "ppm/s") in vals, vals
    assert not any(re.search(r"\.\d{4,}", v) and u.startswith("dB") for v, u in vals), vals
    assert ("+6.02", "dBV") in vals


def _dac_tiles(app, res):
    """The DAC page's tiles as drawn for `res`: {tile key: [(figure, unit, sub-text), ...]}, unescaped."""
    c, ctl, tmp = app
    ex = html.unescape(window(tmp, "QA.S.results.dac = { runId: 'r1', results: " + json.dumps(res) + " }; QA.S.server.view.page = 'dac'; return QA.pages.extra('dac');",
                              ctl.state(), c.schema()))
    out = {}
    for key, body in re.findall(r'<div class="tile[^"]*" data-tile="([^"]+)">(.*?)(?=<div class="tile[ "]|</section>)', ex, re.S):
        out[key] = re.findall(r'<span class="tval num">(.*?)</span>(?:<span class="tunit">(.*?)</span>)?(?:<span class="tsub num">(.*?)</span>)?', body)
    return out


def test_the_dac_page_s_volts_sub_text_and_dsd_offset_keep_to_the_step(app):
    """The dBV and dBu beside an output in volts, and a DSD run's DSD-to-PCM offset, under the dB's step: each as
    dac.text prints it (an output a hair over 1 V reads 0.000 dBV, the offset −4e-7 dB reads 0.000 dB)."""
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device"})
    v = 10 ** (3e-7 / 20)                                         # 1 V and a little: +3e-7 dBV
    dbv, dbu = 20 * math.log10(v), 20 * math.log10(v / math.sqrt(0.6))
    sub = T.num(dbv, "dBV", signed=True) + " · " + T.num(dbu, "dBu", signed=True)
    assert sub == "0.000 dBV · +2.22 dBu"
    res = {"generic": "dac", "summary": "", "checks": [], "channels": {"L": {"gainDbVfs": 0.0000003}}, "graph": {"views": {}},
           "dac": {"route": "Audio device", "device": {"name": "A DAC"}, "format": "PCM 48 kHz 24-bit", "paths": [], "headline": [], "results": [],
                   "record": {"l1Dbfs": -0.5, "l2V": v}, "clock": {}, "sentence": "", "l1Dbfs": -0.5, "l2V": v}}
    t = _dac_tiles(app, res)
    assert t["dac_l2"] == [("1", "V", sub)], t["dac_l2"]
    assert t["dac_l1"][0][2] == "1 V · " + T.num(dbu, "dBu", signed=True) + " out", t["dac_l1"]
    # a DSD run: the offset and the reference output beside it
    res["dac"].update(format="DSD64 (DoP)", record={"l1DbSacd": 0.0000002, "l2V": v, "dsdOffsetDb": -0.0000004, "format": "DSD"}, l1DbSacd=0.0000002)
    t = _dac_tiles(app, res)
    assert t["dac_dsd"] == [("0.000", "dB", "0 dB SA-CD against PCM full scale")], t["dac_dsd"]
    assert t["dac_l1"][0][:2] == ("0.000", "dB SA-CD"), t["dac_l1"]
    assert t["dac_l2"] == [("1", "V", sub)], t["dac_l2"]


def test_the_new_tiles_figures_keep_to_the_step(app):
    """The window-costs tile (the flat top's worst error between bins, −0.00978 dB), the leakage line and the averaging
    words: each dB or % figure to its unit's step."""
    c, ctl, tmp = app
    costs = {"window": "flattop", "n": 4096, "mainLobeBins": 10.0, "enbwBins": 3.77, "betweenBinsDb": -0.009778, "highestSideLobeDb": -93.0256}
    ans = js(app, "var r = QA.windowCostsSaid({ windowCosts: " + json.dumps(costs) + ", window: 'Flat top' });"
                  " return { r: r, avg: QA.averagingText(0.00003, 2.43, 8), dac: QA.dacAveragingWords({ remainderBlocks: 4, remainderPoints: 8192, overlapPct: 0.00002, effectiveAverages: 3.1 }),"
                  " leak: QA.leakSaid({ L: { leakLimited: { window: 'Hann', toneHz: 1000, readings: ['thdn'], each: { thdn: { leakDbc: -150.00004, floorDbc: -0.00004, per: 'bin' } } } } }, function () { return true; }) };")
    assert "worst error between bins −0.01 dB" in ans["r"]["rest"] and ans["r"]["side"] == "−93", ans["r"]
    assert ans["avg"].startswith("0.0000 %: 2.43 averages in effect"), ans["avg"]
    assert ans["dac"] == "4 blocks of 8192 points, overlap 0.0000 %, 3.1 effective averages" == DV._averaging_words(
        {"remainderBlocks": 4, "remainderPoints": 8192, "overlapPct": 0.00002, "effectiveAverages": 3.1})
    assert "leaks up to −150 dBc a bin" in ans["leak"] and "the floor there 0.000 dBc a bin" in ans["leak"], ans["leak"]


# ---- 2. the hookup sheet before a run that only listens -------------------------------------------------------------------

def _start(app, setup):
    """Run pressed with the hookup not confirmed: whether the sheet opened, or the run was sent."""
    c, ctl, tmp = app
    st = ctl.state()
    assert not st["hookup"]["confirmed"]
    return window_js_async(tmp, setup + """
      var hk = JSON.parse(JSON.stringify(QA.S.server.hookup)), sent = [];
      QA.get = function (p) { return Promise.resolve(JSON.parse(JSON.stringify(hk))); };
      QA.post = function (p, b) { sent.push(p); return Promise.resolve({}); };
      await QA.actions['single']();
      done({ sheet: QA.S.ui.sheet ? QA.S.ui.sheet.meas : null, sent: sent });""", st, c.schema())


@pytest.mark.parametrize("page,settings", [
    ("pop", {}), ("wf", {"wf": {"source": "Outside source"}}), ("tvf", {"tvf": {"source": "Outside source"}}), ("trend", {"trend": {"signal": "Listen"}}),
    ("thd", {}), ("xtalk", {})])
def test_run_opens_the_hookup_sheet_before_an_analogue_run_even_one_that_only_listens(app, page, settings):
    c, ctl, tmp = app
    if settings:
        c.set(**settings)
    ans = _start(app, "QA.S.server.view.page = " + json.dumps(page) + ";")
    assert ans == {"sheet": page, "sent": []}, ans


def test_noise_and_level_and_distortion_without_its_sine_run_without_the_sheet_as_before(app):
    c, ctl, tmp = app
    assert _start(app, "QA.S.server.view.page = 'noise';") == {"sheet": None, "sent": ["/api/v1/run"]}
    wave = next(w for w in c.schema()["groups"]["thd"]["wave"]["choices"] if w != "Sine")
    c.set(thd={"wave": wave})
    assert _start(app, "QA.S.server.view.page = 'thd';") == {"sheet": None, "sent": ["/api/v1/run"]}


def test_a_dac_run_opens_its_own_hookup_sheet_even_on_noise(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device"})
    for page in ("noise", "thd", "jtest"):
        ans = _start(app, "QA.S.server.view.page = " + json.dumps(page) + ";")
        assert ans == {"sheet": page, "sent": []}, (page, ans)
    st = ctl.state()
    sheet = window_js(tmp, "QA.S.ui.sheet = { meas: 'noise', action: 'run', checks: [], key: QA.S.server.hookup.key }; return QA.pages.sheet();", st, c.schema())
    assert "a DAC plays this measurement’s signals" in html.unescape(sheet)


def test_a_listening_page_shows_the_confirmation_as_the_pages_that_ask_do(app):
    c, ctl, tmp = app
    c.confirm_hookup(key=c.hookup()["key"], by="the window test")
    out = {}
    for page in ("pop", "thd", "noise"):
        out[page] = "Hookup confirmed" in js(app, "QA.S.server.view.page = " + json.dumps(page) + "; return QA.pages.titlebar();")
    assert out == {"pop": True, "thd": True, "noise": False}


# ---- 3. window costs asked only for what is shown ---------------------------------------------------------------------------

SPY = "var calls = []; fetch = function (u) { calls.push(String(u)); return new Promise(function () {}); };"


def test_idle_the_window_asks_only_the_chosen_window_s_costs(app):
    c, ctl, tmp = app
    c.set(thd={"fft": 8192, "win": "Blackman-Harris"})
    bh = {"8192|Blackman-Harris": c.windows(8192, name="Blackman-Harris")["windows"][0]}
    idle = " QA.S.server.job = null; QA.S.server.live = null;"
    ans = js(app, SPY + idle + " var h = QA.panels('thd'); return { calls: calls, h: h };")
    assert ans["calls"] == ["/api/v1/windows?n=8192&name=Blackman-Harris"], ans["calls"]
    assert 'data-win-costs="thd" data-win-n="8192"' in ans["h"]
    # the chosen one's costs had: nothing more is asked while the list is shut, however often the page is drawn
    ans = js(app, SPY + idle + " QA.S.winCosts = " + json.dumps(bh) + "; QA.panels('thd'); QA.panels('thd'); QA.panels('noise'); return calls;")
    assert ans == ["/api/v1/windows?n=" + str(ctl.state()["settings"]["noise"]["fft"]) + "&name=" + ctl.state()["settings"]["noise"]["win"].replace(" ", "%20")], ans


def test_a_page_that_shows_no_window_asks_nothing(app):
    ans = js(app, SPY + " QA.S.server.job = null; QA.S.server.live = null; ['pop', 'imp', 'session', 'signal', 'dac', 'xtalk', 'nmod'].forEach(function (p) { QA.panels(p); });"
                        " return calls;")
    assert ans == [], ans


def test_opening_the_list_asks_the_others_one_at_a_time_and_a_new_size_drops_them(app):
    c, ctl, tmp = app
    c.set(thd={"fft": 8192, "win": "Blackman-Harris"})
    got = {f"8192|{w['name']}": w for w in c.windows(8192)["windows"]}
    names = [w for w in c.schema()["groups"]["thd"]["win"]["choices"]]
    others = [w for w in names if w != "Blackman-Harris"]
    ans = window_js_async(tmp, """
      QA.render = function () {};
      QA.S.server.job = null; QA.S.server.live = null;
      var got = """ + json.dumps(got) + """, calls = [], hold = [], shownN = 8192, optText = {};
      // the page as drawn: the thd window select's costs line at the size shownN, its options' text kept
      document.querySelector = function (sel) {
        var m = /\\[data-win-costs="(\\w+)"\\]\\[data-win-n="(\\d+)"\\]/.exec(sel);
        if (m) return m[1] === 'thd' && +m[2] === shownN ? {} : null;
        if (sel === 'select[data-set="thd.win"]') return { querySelector: function (o) { var k = /value="([^"]+)"/.exec(o)[1]; return { set textContent(t) { optText[k] = t; } }; } };
        return null;
      };
      fetch = function (u) { calls.push(String(u)); var name = decodeURIComponent(/name=([^&]+)/.exec(u)[1]);
        return new Promise(function (r) { hold.push(function () { r({ ok: true, status: 200, headers: { get: function () { return 'application/json'; } },
          json: function () { return Promise.resolve({ n: 8192, recommended: ['Hann', 'Blackman-Harris', 'Flat top', 'Equiripple'], windows: [got['8192|' + name]] }); } }); }); }); };
      var settle = async function () { for (var i = 0; i < 60; i++) await Promise.resolve(); };
      var h = QA.panels('thd');                              // drawn: the chosen window's costs asked
      hold.shift()(); await settle();
      var drawn = calls.length;
      // the person presses the select: its row as the page has it
      var line = { getAttribute: function (a) { return a === 'data-win-n' ? '8192' : null; } };
      var sel = { tagName: 'SELECT', dataset: { set: 'thd.win' }, options: """ + json.dumps([{"value": n} for n in names]) + """,
                  closest: function () { return { querySelector: function () { return line; } }; } };
      var was = QA.winSelectOpened(sel);
      var atOpen = calls.length;
      hold.shift()(); await settle();
      var afterOne = calls.length;
      hold.shift()(); await settle();
      var afterTwo = calls.length;
      shownN = 16384;                                         // the size changed: the page now shows 16k
      hold.shift()(); await settle();
      var afterSize = calls.length;
      done({ was: was, drawn: drawn, atOpen: atOpen, afterOne: afterOne, afterTwo: afterTwo, afterSize: afterSize, calls: calls, optText: optText,
             notWindow: QA.winSelectOpened({ tagName: 'SELECT', dataset: { set: 'thd.fft' } }) });""", ctl.state(), c.schema())
    url = lambda name: "/api/v1/windows?n=8192&name=" + name.replace(" ", "%20")       # noqa: E731
    assert ans["was"] is True and ans["notWindow"] is False
    assert ans["calls"][0] == url("Blackman-Harris") and ans["drawn"] == 1
    assert ans["atOpen"] == 2 and ans["calls"][1] == url(others[0])                   # one at a time, the list's order
    assert ans["afterOne"] == 3 and ans["calls"][2] == url(others[1])
    assert ans["afterTwo"] == 4 and ans["calls"][3] == url(others[2])
    assert ans["afterSize"] == 4, ans["calls"]                                       # the rest dropped: that size is no longer shown
    # an answer that came while the list was open says itself in its option at once
    w = got["8192|" + others[0]]
    assert ans["optText"][others[0]] == others[0] + f" · side lobes {T.num(w['highestSideLobeDb'], 'dB')}, noise bandwidth {T.sig(w['enbwBins'])} bins"


# the page's listeners as main.js adds them, kept by type so a test can press a key or the mouse on the page
ON = "var __on = {}; document.addEventListener = function (t, f) { (__on[t] = __on[t] || []).push(f); };"


@pytest.mark.parametrize("kind,event,target,asked", [
    ("mousedown", {"button": 0}, "thd.win", True),
    ("keydown", {"key": "ArrowDown"}, "thd.win", True),
    ("keydown", {"key": " "}, "thd.win", True),
    ("keydown", {"key": "Enter"}, "thd.win", True),
    ("mousedown", {"button": 2}, "thd.win", False),              # a right press opens no list
    ("keydown", {"key": "a"}, "thd.win", False),                 # a letter picks a window, the list stays shut
    ("mousedown", {"button": 0}, "thd.fft", False),              # another select: not a window list
    ("mousedown", {"button": 0}, "div", False),                  # not a select at all
])
def test_pressing_the_window_select_on_the_page_asks_the_others_and_nothing_else_does(app, kind, event, target, asked):
    """main.js's own listeners, as the page calls them: a left press, or a key that opens the list, on a window select
    asks the other windows' costs; anything else asks none."""
    c, ctl, tmp = app
    c.set(thd={"fft": 8192, "win": "Blackman-Harris"})
    names = [w for w in c.schema()["groups"]["thd"]["win"]["choices"]]
    others = [w for w in names if w != "Blackman-Harris"]
    bh = {"8192|Blackman-Harris": c.windows(8192, name="Blackman-Harris")["windows"][0]}
    tag, ds = ("DIV", "thd.win") if target == "div" else ("SELECT", target)
    ans = window_js_async(tmp, """
      QA.render = function () {};
      QA.S.server.job = null; QA.S.server.live = null; QA.S.winCosts = """ + json.dumps(bh) + """;
      var calls = [];
      document.querySelector = function (sel) { return /data-win-costs="thd".*data-win-n="8192"/.test(sel) ? {} : null; };
      fetch = function (u) { calls.push(String(u)); return new Promise(function () {}); };
      var line = { getAttribute: function (a) { return a === 'data-win-n' ? '8192' : null; } };
      var row = { querySelector: function (q) { return /data-win-n/.test(q) ? line : null; } };
      var el = { tagName: """ + json.dumps(tag) + """, dataset: { set: """ + json.dumps(ds) + """ }, options: """ + json.dumps([{"value": n} for n in names]) + """,
                 closest: function (q) { return q === '.row' ? row : null; } };
      var ev = Object.assign({ target: el, preventDefault: function () {}, detail: 0, clientX: 0, clientY: 0, metaKey: false, ctrlKey: false }, """ + json.dumps(event) + """);
      var hs = __on[""" + json.dumps(kind) + """] || [], thrown = [];
      hs.forEach(function (f) { try { f(ev); } catch (e) { thrown.push(String(e)); } });
      for (var i = 0; i < 60; i++) await Promise.resolve();
      done({ handlers: hs.length, calls: calls, thrown: thrown });""", ctl.state(), c.schema(), pre=ON)
    assert ans["handlers"] >= 1, ans
    if asked:
        assert ans["calls"] == ["/api/v1/windows?n=8192&name=" + others[0].replace(" ", "%20")], ans
    else:
        assert ans["calls"] == [], ans


def test_answers_waiting_are_dropped_when_the_page_on_show_has_no_window(app):
    c, ctl, tmp = app
    c.set(thd={"fft": 8192, "win": "Hann"})
    got = {f"8192|{w['name']}": w for w in c.windows(8192)["windows"]}
    ans = window_js_async(tmp, """
      QA.render = function () {};
      QA.S.server.job = null; QA.S.server.live = null;
      var got = """ + json.dumps(got) + """, calls = [], hold = [], shown = true;
      document.querySelector = function (sel) { return /data-win-costs/.test(sel) && shown ? {} : null; };
      fetch = function (u) { calls.push(String(u)); var name = decodeURIComponent(/name=([^&]+)/.exec(u)[1]);
        return new Promise(function (r) { hold.push(function () { r({ ok: true, status: 200, headers: { get: function () { return 'application/json'; } },
          json: function () { return Promise.resolve({ n: 8192, windows: [got['8192|' + name]] }); } }); }); }); };
      QA.winListOpen('thd', 8192, ['Hann', 'Rectangle', 'Bartlett', 'Hamming']);
      var first = calls.length;
      shown = false;                                          // the person went to a page with no window
      hold.shift()();
      for (var i = 0; i < 60; i++) await Promise.resolve();
      done({ first: first, calls: calls, left: QA.winAsk.want.length });""", ctl.state(), c.schema())
    assert ans["first"] == 1 and len(ans["calls"]) == 1 and ans["left"] == 0, ans


# ---- 4. the sweep's hint names the recommended window ----------------------------------------------------------------------

def _tvf_hint(app, extra=""):
    c, ctl, tmp = app
    h = html.unescape(js(app, extra + " return QA.panels('tvf');"))
    m = re.search(r"An outside source’s tones fall between the bins[^<]*", h)
    return m.group(0) if m else None


def test_the_sweep_s_hint_for_a_leaky_window_names_the_recommended_one_the_select_marks(app):
    c, ctl, tmp = app
    c.set(tvf={"source": "Outside source", "fit": "Window", "win": "Hann"})
    rec = c.schema()["groups"]["tvf"]["win"]["recommended"]
    assert "Equiripple" in rec and "Kaiser 14" not in rec
    hint = _tvf_hint(app)
    assert hint == "An outside source’s tones fall between the bins, and this window’s skirts read as noise: choose Equiripple, recommended for the smallest lines of all.", hint
    assert "Kaiser 14" not in hint
    # the same list the select uses: with another list, the hint follows it
    hint = _tvf_hint(app, "QA.S.schema.groups.tvf.win.recommended = ['Hann', 'Blackman-Harris', 'Flat top'];")
    assert "choose Blackman-Harris, recommended for small lines beside a big one." in hint, hint
    hint = _tvf_hint(app, "QA.S.schema.groups.tvf.win.recommended = []; QA.S.winRecommended = null;")
    assert hint.endswith("choose a window whose skirts fall further."), hint
    # a window that doesn't leak: no such hint
    c.set(tvf={"win": "Equiripple"})
    assert _tvf_hint(app) is None


# ---- every page still renders readably ------------------------------------------------------------------------------------

def test_every_page_renders_with_no_error_and_nothing_unreadable(app):
    c, ctl, tmp = app
    pages = ["session", "analyzer", "signal", "thd", "fr", "noise", "tvf", "tvl", "xtalk", "zout", "cmrr", "wave", "imd", "maxout",
             "trend", "pop", "gen", "imp", "wf", "dac", "nmod", "oob", "lowlevel", "jtest"]
    ans = window(tmp, "var out = {}; " + json.dumps(pages) + ".forEach(function (p) { QA.errors.length = 0; QA.S.server.view.page = p;"
                      " var t = __tilesRead(p); QA.panels(p); QA.pages.extra(p); QA.pages.titlebar();"
                      " out[p] = { errors: QA.errors.slice(), bad: t.bad }; }); return out;", ctl.state(), c.schema())
    for p in pages:
        assert ans[p] == {"errors": [], "bad": []}, (p, ans[p])
