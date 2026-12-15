"""A spectrogram's look: its colour map, the span of levels its colours cover, its orientation and its colour bar, the
same in the report and the window. The window's rule (graph.js SG_COLOURS, sgRgb, sgSpan) and the report's (plots.SG_COLOURS,
sg_rgb, sg_span) are each held once; the cases below are fed to both."""
import base64
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("matplotlib")
from app import engine  # noqa: E402,F401  (loads the measurements before the plots, as the app does)
from app import plots  # noqa: E402
from app import settings as ST  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

# (fraction of the span, colour map): the bottom, the top, below and above the span, between two stops
T_CASES = [(t, name) for name in ST.SG_COLOURS for t in (0.0, 1.0, -0.5, 1.7, 0.5, 0.3125, 0.9, float("nan"))]
# (the loudest cell, the page's settings) -> the span
SPAN_CASES = [(-3.0, {"sgRange": 90, "sgTop": "Peak"}), (-3.0, {"sgRange": 150, "sgTop": "Peak"}), (12.4, {"sgRange": 200, "sgTop": "Peak"}),
              (-3.0, {"sgRange": 60, "sgTop": "Typed", "sgTopLevel": -20.0}), (-41.0, {"sgRange": 120, "sgTop": "Typed", "sgTopLevel": 5.5}),
              (-120.0, {"sgRange": 180, "sgTop": "Peak"})]


def test_the_colour_of_a_cell_at_the_bottom_the_top_and_beyond_the_span_is_an_end_colour_never_blank():
    for name, stops in plots.SG_COLOURS.items():
        assert plots.sg_rgb(0.0, name) == stops[0] and plots.sg_rgb(1.0, name) == stops[-1]
        assert plots.sg_rgb(-3.0, name) == stops[0] and plots.sg_rgb(9.0, name) == stops[-1]        # below and above
        assert plots.sg_rgb(float("nan"), name) == stops[0]
    assert set(plots.SG_COLOURS) == set(ST.SG_COLOURS)
    # today's violet to yellow kept as the other choice, the rainbow's ends violet and red
    assert plots.SG_COLOURS["Violet to yellow"][0] == (68, 1, 84) and plots.SG_COLOURS["Violet to yellow"][-1] == (253, 231, 37)
    lo, hi = plots.SG_COLOURS["Rainbow"][0], plots.SG_COLOURS["Rainbow"][-1]
    assert lo[2] > lo[0] > lo[1] and hi[0] > 200 and hi[1] < 60 and len(plots.SG_COLOURS["Rainbow"]) >= 7


def test_the_span_is_the_peak_rounded_up_or_the_level_typed_and_the_range_below_it():
    assert plots.sg_span(-3.0, {"sgRange": 90, "sgTop": "Peak"}) == (-90.0, 0.0)          # earlier versions' colours
    assert plots.sg_span(-3.0, {"sgRange": 150, "sgTop": "Peak"}) == (-150.0, 0.0)
    assert plots.sg_span(-3.0, {"sgRange": 60, "sgTop": "Typed", "sgTopLevel": -20.0}) == (-80.0, -20.0)
    assert plots.sg_span(-3.0, {}) == (-150.0, 0.0)                                       # the defaults
    assert ST.SCHEMA["thd"]["sgRange"].default == 150 and 90 in ST.SG_RANGES and max(ST.SG_RANGES) >= 150


def _sg(rows=40, cols=64, lo=-150, hi=-3):
    g = np.linspace(lo, hi, rows * cols).reshape(rows, cols)
    b = base64.b64encode(np.clip(np.round(g) + 200, 0, 255).astype(np.uint8).tobytes()).decode()
    return {"rows": rows, "cols": cols, "fmin": 10.0, "fmax": 24000.0, "dt": 0.01, "offset": 200, "frame": 2048, "frameMs": 42.667,
            "hopMs": 10.0, "blocks": 1, "merge": 1, "L": b, "R": b}


@pytest.mark.parametrize("m", ["thd", "noise", "fr", "gen"])
def test_the_report_s_spectrogram_follows_the_page_s_settings_and_carries_its_colour_bar(m):
    res = {"graph": {"spectrogram": _sg()}, "method": "Chirp", "channels": {}}
    s = ST.defaults()
    s[m].update(sgColours="Violet to yellow", sgRange=60, sgTop="Typed", sgTopLevel=-10.0, sgAxes="Frequency across")
    fig = plots.picture(m, res, s, view="spectrogram")
    try:
        ax = fig.axes[0]
        bars = [a for a in fig.axes if a.get_label() == "<colorbar>"]
        assert len(bars) == 1 and bars[0].get_ylabel() == "dBV"           # the colour bar, in the unit of the cells
        mesh = ax.collections[0]
        assert mesh.get_clim() == (-70.0, -10.0)
        assert tuple(round(v * 255) for v in mesh.cmap(1.0)[:3]) == plots.SG_COLOURS["Violet to yellow"][-1]
        assert ax.get_xscale() == "log" and ax.get_ylabel() == "seconds"              # frequency across
        s[m].update(sgColours="Rainbow", sgTop="Peak", sgRange=150, sgAxes="Time across")
        fig2 = plots.picture(m, res, s, view="spectrogram")
        ax2 = fig2.axes[0]
        assert ax2.collections[0].get_clim() == (-150.0, 0.0)
        assert tuple(round(v * 255) for v in ax2.collections[0].cmap(0.0)[:3]) == plots.SG_COLOURS["Rainbow"][0]
        assert ax2.get_yscale() == "log" and ax2.get_ylabel() == "Hz" and ax2.get_xlabel() == "seconds"   # time across
        assert "−150 dBV violet to 0 dBV red" in ax2.get_title(loc="left")             # the colours in words, for who can't see them
        import matplotlib.pyplot as plt
        plt.close(fig2)
    finally:
        import matplotlib.pyplot as plt
        plt.close(fig)


def test_a_stepped_response_s_spectrogram_view_says_it_needs_the_log_sweep():
    fig = plots.picture("fr", {"graph": {}, "method": "Stepped", "channels": {}}, ST.defaults(), view="spectrogram")
    try:
        assert any("log sweep" in t.get_text() for t in fig.axes[0].texts)
    finally:
        import matplotlib.pyplot as plt
        plt.close(fig)


# -- the window: the same rule, and the settings applied to the run on show ----------------------------------------------
def _window():
    if sys.platform != "darwin" or not shutil.which("osascript"):
        pytest.skip("the window's scripts are run in JavaScriptCore through osascript (macOS)")
    import test_window_js as WJ
    return WJ


@pytest.fixture
def app(tmp_path):
    WJ = _window()
    from app.client import Client
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    yield c, ctl, tmp_path, WJ
    ctl.shutdown()
    srv.stop()


def _js(app, body, ui=None):
    c, ctl, tmp, WJ = app
    return WJ.window_js(tmp, body, ctl.state(), c.schema(), ui)


def test_the_window_and_the_report_give_every_cell_the_same_colour_and_every_spectrogram_the_same_span(app):
    cases = [[t if t == t else None, name] for t, name in T_CASES]
    got = _js(app, "var g = QA.graph.sg; return { rgb: " + json.dumps(cases) + ".map(function (c) { return g.rgb(c[0] === null ? NaN : c[0], c[1]); }),"
              " span: " + json.dumps(SPAN_CASES) + ".map(function (c) { var s = g.span(c[0], c[1]); return [s.lo, s.hi]; }),"
              " none: [g.span(-3, {}).lo, g.span(-3, {}).hi], colours: g.colours };")
    assert got["colours"] == {k: [list(v) for v in st] for k, st in plots.SG_COLOURS.items()}
    assert got["rgb"] == [list(plots.sg_rgb(t, name)) for t, name in T_CASES]
    assert got["span"] == [list(plots.sg_span(p, g)) for p, g in SPAN_CASES]
    assert got["none"] == list(plots.sg_span(-3.0, {}))         # the schema's defaults, on both sides


def _bench(c, ctl, device="Loopback"):
    c.new_project("Spectrograms", dut="device", device="A line stage")
    c.connect(demo=True)
    c.set(analyzer={"settle": 0.1, "demoDevice": device})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the spectrogram test")


# a canvas that keeps what is drawn: each image put (its size and pixels) and each text written
CANVAS = r"""
window.atob = function (s) { var A = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/', o = '', b = 0, n = 0;
  for (var i = 0; i < s.length; i++) { var v = A.indexOf(s.charAt(i)); if (v < 0) continue; b = (b << 6) | v; n += 6; if (n >= 8) { n -= 8; o += String.fromCharCode((b >> n) & 255); } }
  return o; };
var __imgs = [], __texts = [];
function __ctx2(el) {
  var c = { canvas: el };
  ['setTransform', 'clearRect', 'beginPath', 'moveTo', 'lineTo', 'stroke', 'fill', 'fillRect', 'strokeRect', 'arc', 'save', 'restore', 'rect', 'clip',
   'setLineDash', 'closePath', 'drawImage'].forEach(function (k) { c[k] = function () {}; });
  c.measureText = function (t) { return { width: String(t).length * 6 }; };
  c.createImageData = function (w, h) { return { width: w, height: h, data: new Array(w * h * 4) }; };
  c.putImageData = function (im) { __imgs.push(im); };
  c.fillText = function (t, x, y) { __texts.push([String(t), x, y]); };
  return c;
}
var __mk = document.createElement;
document.createElement = function (t) { var el = __mk(t); el.getContext = function () { return __ctx2(el); }; return el; };
var __plot = document.getElementById('plot'); __plot.getContext = function () { return __ctx2(__plot); };
__plot.clientWidth = 900; __plot.clientHeight = 380; window.devicePixelRatio = 1;
window.getComputedStyle = function () { return { getPropertyValue: function () { return '#808080'; } }; };
"""


def _drawn(app, page, res, settings):
    body = (CANVAS + "QA.S.results." + page + " = " + json.dumps(res) + "; QA.S.server.view.page = '" + page + "';"
            " Object.assign(QA.S.server.settings." + page + ", " + json.dumps(settings) + ");"
            " QA.report = function (where, e) { throw e; }; QA.graph.render('" + page + "'); var M = QA.graph.model();"
            " var heat = __imgs.filter(function (im) { return im.width > 1; })[0], bar = __imgs.filter(function (im) { return im.width === 1; })[0];"
            " var px = function (im, x, y) { var o = (y * im.width + x) * 4; return [im.data[o], im.data[o + 1], im.data[o + 2]]; };"
            " return { kind: M.kind, x: [M.x.lo, M.x.hi, M.x.log], y: [M.y.lo, M.y.hi, M.y.log], xUnit: M.xUnit, yUnit: M.yUnit, bar: M.bar, chip: M.chip, hint: M.hint,"
            " w: heat.width, h: heat.height, bottomLeft: px(heat, 0, heat.height - 1), topRight: px(heat, heat.width - 1, 0),"
            " barTop: px(bar, 0, 0), barBottom: px(bar, 0, bar.height - 1), texts: __texts.map(function (t) { return t[0]; }), at: __texts,"
            " cursor: M.cursor(0.5).parts.map(function (p) { return p.t; }) };")
    return _js(app, body)


def _cells(sg, c="L"):
    return np.frombuffer(base64.b64decode(sg[c]), dtype=np.uint8).reshape(sg["rows"], sg["cols"]).astype(int) - sg["offset"]


def test_level_and_distortion_s_spectrogram_takes_the_colour_map_range_top_and_orientation_without_a_new_run(app):
    c, ctl, tmp, WJ = app
    _bench(c, ctl)
    c.set(thd={"fft": 32768, "view": "Spectrogram"})
    c.run("thd", wait=True)
    first = c.results("thd")
    sg = first["results"]["graph"]["spectrogram"]
    cells = _cells(sg)
    peak = int(cells.max())
    top = int(np.ceil(peak / 10) * 10)
    # the defaults: rainbow, 150 dB below the peak rounded up, time across (time along x, log frequency up)
    d = _drawn(app, "thd", first, {})
    assert d["kind"] == "spectrogram" and d["xUnit"] == "s" and d["yUnit"] == "Hz" and d["y"][2] is True and d["x"][2] is False
    assert d["w"] == sg["rows"] and d["h"] == sg["cols"]                 # one image: a pixel a cell, frames across
    assert d["bar"]["lo"] == top - 150 and d["bar"]["hi"] == top and d["bar"]["name"] == "Rainbow" and d["bar"]["unit"] == "dBV"
    lo = top - 150
    assert d["bottomLeft"] == list(plots.sg_rgb((cells[0, 0] - lo) / 150, "Rainbow"))      # the oldest frame's lowest band
    assert d["topRight"] == list(plots.sg_rgb((cells[-1, -1] - lo) / 150, "Rainbow"))
    assert d["barTop"] == list(plots.sg_rgb(1 - 0.5 / 128, "Rainbow")) and d["barBottom"] == list(plots.sg_rgb(0.5 / 128, "Rainbow"))
    # the bar's figures: every 50 dB of the span, signed, beside it, and its unit
    figs = [t for t in d["texts"] if t.replace("−", "-").lstrip("-").isdigit()]
    assert "dBV" in d["texts"]
    for v in range(lo, top + 1, 50):
        assert (("−" + str(-v)) if v < 0 else ("+" + str(v)) if v > 0 else "0") in figs, (v, figs)
    assert "violet" in d["chip"] and "red" in d["chip"] and "oldest at the left" in d["hint"]
    # the frequency axis up the side is log, as the image's columns are: a decade the same height wherever it is
    ys = {t: y for t, x, y in d["at"] if t in ("100", "1k", "10k") and x < 70}
    assert len(ys) == 3 and ys["100"] > ys["1k"] > ys["10k"] and abs((ys["100"] - ys["1k"]) - (ys["1k"] - ys["10k"])) <= 1.5, ys
    # violet to yellow, 90 dB under a typed top, frequency across: drawn again from the same run, nothing fetched
    v = _drawn(app, "thd", first, {"sgColours": "Violet to yellow", "sgRange": 90, "sgTop": "Typed", "sgTopLevel": -20, "sgAxes": "Frequency across"})
    assert v["xUnit"] == "Hz" and v["yUnit"] == "s" and v["x"][2] is True and v["w"] == sg["cols"] and v["h"] == sg["rows"]
    assert v["bar"]["lo"] == -110 and v["bar"]["hi"] == -20 and v["bar"]["ticks"] == [-100, -80, -60, -40, -20]
    assert v["bottomLeft"] == list(plots.sg_rgb((cells[0, 0] + 110) / 90, "Violet to yellow"))
    # a cell above the typed top is the top colour, one below the span the lowest: nothing blank
    above = cells.max() > -20 and plots.sg_rgb(9, "Violet to yellow")
    assert above == plots.SG_COLOURS["Violet to yellow"][-1]
    assert "dark violet" in v["chip"] and "yellow" in v["chip"] and "oldest at the bottom" in v["hint"]
    # the settings are view settings: kept with the project, no new run, no reading moves
    c.set(thd={"sgColours": "Violet to yellow", "sgRange": 90, "sgAxes": "Frequency across"})
    now = c.results("thd")
    assert now["runId"] == first["runId"] and now["results"]["summary"] == first["results"]["summary"]
    assert ctl.settings["thd"]["sgRange"] == 90 and all(ST.SCHEMA["thd"][k].kind == "view" for k in ("sgColours", "sgRange", "sgTop", "sgTopLevel", "sgAxes"))


def test_noise_and_hum_s_spectrogram_has_the_colour_bar_and_the_settings_too(app):
    c, ctl, tmp, WJ = app
    _bench(c, ctl)
    c.set(noise={"fft": 4096, "avg": 8, "view": "Spectrogram"})
    c.run("noise", wait=True)
    res = c.results("noise")
    d = _drawn(app, "noise", res, {"sgAxes": "Frequency across", "sgRange": 120})
    assert d["xUnit"] == "Hz" and d["bar"]["hi"] - d["bar"]["lo"] == 120 and "dBV" in d["texts"]
    assert "each block’s spectrum in turn, oldest at the bottom" in d["hint"]


def test_a_log_sweep_s_spectrogram_in_the_window_rises_and_says_its_harmonics_and_a_stepped_one_says_it_needs_the_sweep(app):
    c, ctl, tmp, WJ = app
    _bench(c, ctl, "Push-pull amp")
    c.set(fr={"view": "Spectrogram"})
    c.run("fr", wait=True)
    res = c.results("fr")
    d = _drawn(app, "fr", res, {})
    sg = res["results"]["graph"]["spectrogram"]
    assert d["xUnit"] == "s" and d["w"] == sg["rows"] and d["x"][1] == pytest.approx(sg["rows"] * sg["dt"])
    assert "short FFTs through the sweep’s recording" in d["hint"] and "each harmonic a line above it" in d["chip"]
    # half way through the sweep the cursor names the sweep's frequency then, the loudest there
    assert d["cursor"][0].endswith(" s") and "loudest" in d["cursor"][1]
    # the view on the page's list, its rows under Display and Analysis
    head = _js(app, "QA.S.results.fr = " + json.dumps(res) + "; QA.S.server.view.page = 'fr'; QA.S.server.settings.fr.view = 'Spectrogram';"
               " document.getElementById('plot').clientWidth = 0; QA.graph.render('fr'); return [document.getElementById('graphHead').innerHTML, QA.panels ? '' : ''];")
    assert 'data-v="Spectrogram"' in head[0]
    # a stepped response: the view's place says it needs the log sweep
    c.set(fr={"method": "Stepped", "ppo": "1"})
    c.run("fr", wait=True)
    step = c.results("fr")
    said = _js(app, "QA.S.results.fr = " + json.dumps(step) + "; QA.S.server.view.page = 'fr'; QA.S.server.settings.fr.view = 'Spectrogram';"
               " document.getElementById('plot').clientWidth = 0; QA.graph.render('fr'); return [QA.graph.model(), document.getElementById('plotEmpty').innerHTML];")
    assert said[0] is None and "Spectrogram needs the log sweep" in said[1]


def test_a_sweep_kept_by_an_earlier_version_says_recalculate_and_one_whose_recording_holds_no_inputs_says_so(app):
    c, ctl, tmp, WJ = app
    _bench(c, ctl)
    c.set(fr={"view": "Spectrogram"})
    c.run("fr", wait=True)
    res = c.results("fr")
    old = json.loads(json.dumps(res))
    del old["results"]["graph"]["spectrogram"]
    old["analysis"], old["appVersion"] = "as measured", "0.31.0"
    body = ("QA.S.results.fr = %s; QA.S.server.view.page = 'fr'; QA.S.server.settings.fr.view = 'Spectrogram';"
            " document.getElementById('plot').clientWidth = 0; QA.graph.render('fr'); return [QA.graph.model(), document.getElementById('plotEmpty').innerHTML];")
    said = _js(app, body % json.dumps(old))
    assert said[0] is None and "made by an earlier version" in said[1] and "Recalculate" in said[1]
    old["analysis"] = "analysed again"
    said = _js(app, body % json.dumps(old))
    assert said[0] is None and "holds no inputs to work a spectrogram from" in said[1]


def test_the_settings_panel_shows_the_spectrogram_s_settings_with_their_hints_where_the_view_is_on(app):
    c, ctl, tmp, WJ = app
    _bench(c, ctl)
    for page, extra in (("thd", {}), ("noise", {}), ("fr", {}), ("gen", {})):
        c.set(**{page: dict(view="Spectrogram", sgTop="Typed", **extra)})
        html = _js(app, "return QA.panels('%s');" % page)
        html = html if isinstance(html, str) else json.dumps(html)
        for k in ("sgColours", "sgRange", "sgTop", "sgTopLevel", "sgAxes"):
            assert f'data-set="{page}.{k}"' in html, (page, k)
        if page == "fr":
            assert 'data-set="fr.sgFrame"' in html
        c.set(**{page: {"view": "Spectrum" if page != "fr" else "Gain"}})
