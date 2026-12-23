"""A spectrogram's look: its colour map, the span of levels its colours cover, its orientation and its colour bar, the
same in the report and the window. The window's rule (graph.js SG_COLOURS, sgRgb, sgSpan) and the report's (plots.SG_COLOURS,
sg_rgb, sg_span) are each held once; the cases below are fed to both."""
import base64
import re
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
T_CASES = [(t, name) for name in ST.SG_COLOURS + ("grey",) for t in (0.0, 1.0, -0.5, 1.7, 0.5, 0.3125, 0.9, float("nan"))]
# (the loudest cell, the page's settings) -> the span
SPAN_CASES = [(-3.0, {"sgRange": 90, "sgTop": "Peak"}), (-3.0, {"sgRange": 150, "sgTop": "Peak"}), (12.4, {"sgRange": 200, "sgTop": "Peak"}),
              (-3.0, {"sgRange": 60, "sgTop": "Typed", "sgTopLevel": -20.0}), (-41.0, {"sgRange": 120, "sgTop": "Typed", "sgTopLevel": 5.5}),
              (-120.0, {"sgRange": 180, "sgTop": "Peak"}),
              # never under the cells' floor (one byte: -200 dBV): a quiet run at the default range, a low typed top
              (-120.0, {"sgRange": 150, "sgTop": "Peak"}), (-3.0, {"sgRange": 200, "sgTop": "Typed", "sgTopLevel": -50.0}),
              # a typed top that is empty or not a number reads as Peak; a range not a positive number as the default
              (-3.0, {"sgRange": 90, "sgTop": "Typed", "sgTopLevel": ""}), (-3.0, {"sgRange": 90, "sgTop": "Typed", "sgTopLevel": "abc"}),
              (-3.0, {"sgRange": 90, "sgTop": "Typed", "sgTopLevel": None}), (-3.0, {"sgRange": 0}), (-3.0, {"sgRange": "x"}),
              (-3.0, {"sgRange": -40}), (-3.0, {"sgRange": None}),
              # a top held within the typed top's limits: a peak above the cells' top, a typed top too low or too high
              (60.0, {"sgRange": 90}), (-3.0, {"sgRange": 90, "sgTop": "Typed", "sgTopLevel": -190.0}),
              (-3.0, {"sgRange": 90, "sgTop": "Typed", "sgTopLevel": 100.0}), (None, {"sgRange": 90})]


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
    # the bar never promises what a byte can't hold: its bottom is never under -200 dBV
    assert plots.sg_span(-120.0, {"sgRange": 150}) == (-200.0, -120.0)
    assert plots.sg_span(-3.0, {"sgRange": 200, "sgTop": "Typed", "sgTopLevel": -50.0}) == (-200.0, -50.0)
    assert plots.sg_span(-3.0, {"sgRange": 90, "sgTop": "Typed", "sgTopLevel": ""}) == (-90.0, 0.0)          # empty: Peak
    assert plots.sg_span(-3.0, {"sgRange": 0}) == (-150.0, 0.0) and plots.sg_span(60.0, {"sgRange": 90}) == (-35.0, 55.0)
    f = ST.SCHEMA["thd"]["sgTopLevel"]
    assert (f.lo, f.hi) == (-180.0, 55.0)                                                # a span of 20 dB at the least


def _b64(g):
    return base64.b64encode(np.clip(np.round(g) + 200, 0, 255).astype(np.uint8).tobytes()).decode()


def _sg(rows=40, cols=64, lo=-150, hi=-3, low_loud=None, **kw):
    """A spectrogram as a run keeps it; low_loud: its lowest two columns that loud (the leakage of an unresolved band),
    and R 20 dB under L."""
    g = np.linspace(lo, hi, rows * cols).reshape(rows, cols)
    if low_loud is not None:
        g[:, :2] = low_loud
    out = {"rows": rows, "cols": cols, "fmin": 10.0, "fmax": 24000.0, "dt": 0.01, "offset": 200, "frame": 2048, "frameMs": 42.667,
           "hopMs": 10.0, "blocks": 1, "merge": 1, "L": _b64(g), "R": _b64(g - 20)}
    out.update(kw)
    return out


# (a kept spectrogram, the page's settings, the channels shown) -> what both sides draw: the channel, the first column
# resolved, the loudest resolved cell and the span
PLAN_CASES = [(_sg(), {}, "LR"), (_sg(low_loud=20), {}, "LR"), (_sg(low_loud=20), {}, "R"), (_sg(), {}, ""),
              (_sg(frame=256), {"sgRange": 90}, "L"), (_sg(frame=8192), {}, "LR"),
              (dict(_sg(), frame=None, frameMs=None, block=4096 / 48000), {}, "LR"),       # Noise & hum's whole blocks
              (dict(_sg(), frame=None, frameMs=None, block=1.0), {}, "LR"),                # ... long ones: nothing lost
              (dict(_sg(), R=""), {}, "R"), (dict(_sg(), L="", R=""), {}, "LR")]


def _plan_py(sg, g, shown):
    p = plots.sg_plan(sg, g, shown)
    return {"c": p["channel"]} if p["channel"] is None else {"c": p["channel"], "first": p["first"], "lowest": round(p["lowestHz"], 6),
                                                             "peak": p["peak"], "lo": p["lo"], "hi": p["hi"]}


def test_the_lowest_bands_the_fft_does_not_resolve_are_left_out_of_the_top_and_drawn_empty():
    sg = _sg(low_loud=20)                    # 2048 points at 48 kHz: bins 23.4 Hz apart, so under 46.9 Hz unresolved
    p = plots.sg_plan(sg, {}, "LR")
    centre = 10.0 * 2400 ** ((np.arange(64) + 0.5) / 64)
    assert p["lowestHz"] == pytest.approx(2 * 48000 / 2048) and p["first"] == int(np.count_nonzero(centre < 46.875)) > 2
    assert p["peak"] == -3.0 and p["hi"] == 0.0                      # the leakage at +20 dBV sets nothing
    fig = plots.picture("thd", {"graph": {"spectrogram": sg}, "channels": {}}, ST.defaults(), view="spectrogram")
    try:
        mesh = fig.axes[0].collections[0]
        arr = mesh.get_array()
        assert np.ma.is_masked(arr) and arr.mask.reshape(64, 40)[: p["first"]].all() and not arr.mask.reshape(64, 40)[p["first"]:].any()
        assert "below 47 Hz not resolved" in fig.axes[0].get_title(loc="left")
    finally:
        import matplotlib.pyplot as plt
        plt.close(fig)
    # Noise & hum's spectrogram of long blocks resolves below 10 Hz: nothing is lost
    assert plots.sg_plan(dict(_sg(), frame=None, block=32768 / 48000), {}, "LR")["first"] == 0


def test_the_picture_draws_the_channel_the_window_shows_and_says_which():
    sg = _sg()
    for shown, want in (("LR", "left"), ("L", "left"), ("R", "right")):
        fig = plots.picture("noise", {"graph": {"spectrogram": sg}, "channels": {}}, ST.defaults(), view="spectrogram", channels=shown)
        try:
            assert f"{want} channel" in fig.axes[0].get_title(loc="left"), shown
            assert fig.axes[0].collections[0].get_clim()[1] == (0.0 if want == "left" else -20.0)      # its own peak sets the top
        finally:
            import matplotlib.pyplot as plt
            plt.close(fig)
    for res, shown, said in (({"graph": {"spectrogram": sg}}, "", "Both channels are hidden"),
                             ({"graph": {"spectrogram": dict(sg, L="", R="")}}, "LR", "neither channel")):
        fig = plots.picture("noise", dict(res, channels={}), ST.defaults(), view="spectrogram", channels=shown)
        try:
            assert any(said in t.get_text() for t in fig.axes[0].texts)
        finally:
            import matplotlib.pyplot as plt
            plt.close(fig)


def test_the_black_and_white_picture_greys_the_spectrogram_and_its_bar_and_says_so():
    fig = plots.picture("thd", {"graph": {"spectrogram": _sg()}, "channels": {}}, ST.defaults(), view="spectrogram", theme="bw")
    try:
        mesh = fig.axes[0].collections[0]
        assert tuple(round(v * 255) for v in mesh.cmap(0.0)[:3]) == plots.SG_GREY[0] and tuple(round(v * 255) for v in mesh.cmap(1.0)[:3]) == plots.SG_GREY[1]
        assert "dark grey to" in fig.axes[0].get_title(loc="left") and "light grey" in fig.axes[0].get_title(loc="left")
    finally:
        import matplotlib.pyplot as plt
        plt.close(fig)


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
    got = _js(app, CANVAS + "var g = QA.graph.sg; return { rgb: " + json.dumps(cases) + ".map(function (c) { return g.rgb(c[0] === null ? NaN : c[0], c[1]); }),"
              " span: " + json.dumps(SPAN_CASES) + ".map(function (c) { var s = g.span(c[0], c[1]); return [s.lo, s.hi]; }),"
              " none: [g.span(-3, {}).lo, g.span(-3, {}).hi], colours: g.colours, grey: g.grey,"
              " plans: " + json.dumps(PLAN_CASES) + ".map(function (c) { var sh = { L: c[2].indexOf('L') >= 0, R: c[2].indexOf('R') >= 0 }, p = g.plan(c[0], c[1], sh);"
              " return p.c ? { c: p.c, first: p.first, lowest: Math.round(p.lowest * 1e6) / 1e6, peak: p.peak, lo: p.lo, hi: p.hi } : { c: null }; }) };")
    assert got["colours"] == {k: [list(v) for v in st] for k, st in plots.SG_COLOURS.items()}
    assert got["rgb"] == [list(plots.sg_rgb(t, name)) for t, name in T_CASES]
    assert got["span"] == [list(plots.sg_span(p, g)) for p, g in SPAN_CASES]
    assert got["none"] == list(plots.sg_span(-3.0, {}))         # the schema's defaults, on both sides
    assert got["grey"] == [list(v) for v in plots.SG_GREY]
    assert got["plans"] == [_plan_py(*c) for c in PLAN_CASES]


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
            " var alpha = function (im, x, y) { return im.data[(y * im.width + x) * 4 + 3]; }, f = M.series[0].first, ac = M.series[0].across;"
            " return { kind: M.kind, x: [M.x.lo, M.x.hi, M.x.log], y: [M.y.lo, M.y.hi, M.y.log], xUnit: M.xUnit, yUnit: M.yUnit, bar: M.bar, chip: M.chip, hint: M.hint,"
            " w: heat.width, h: heat.height, first: f, firstOldest: ac ? px(heat, 0, heat.height - 1 - f) : px(heat, f, heat.height - 1),"
            " emptyOldest: alpha(heat, 0, heat.height - 1), shownOldest: ac ? alpha(heat, 0, heat.height - 1 - f) : alpha(heat, f, heat.height - 1), topRight: px(heat, heat.width - 1, 0),"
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
    plan = plots.sg_plan(sg, {}, "LR")
    k0 = plan["first"]
    assert k0 > 0                                         # 2048 points at 48 kHz: the lowest bands are not resolved
    peak = int(cells[:, k0:].max())                       # the top is the loudest resolved cell's
    top = int(np.ceil(peak / 10) * 10)
    # the defaults: rainbow, 150 dB below the peak rounded up, time across (time along x, log frequency up)
    d = _drawn(app, "thd", first, {})
    assert d["kind"] == "spectrogram" and d["xUnit"] == "s" and d["yUnit"] == "Hz" and d["y"][2] is True and d["x"][2] is False
    assert d["w"] == sg["rows"] and d["h"] == sg["cols"]                 # one image: a pixel a cell, frames across
    assert d["bar"]["lo"] == top - 150 and d["bar"]["hi"] == top and d["bar"]["name"] == "Rainbow" and d["bar"]["unit"] == "dBV"
    lo = top - 150
    assert d["first"] == k0 and d["emptyOldest"] == 0 and d["shownOldest"] == 255      # the unresolved drawn empty, the rest opaque
    assert d["firstOldest"] == list(plots.sg_rgb((cells[0, k0] - lo) / 150, "Rainbow"))      # the oldest frame's lowest resolved band
    assert "not resolved at this FFT size; a larger Spectrogram FFT size shows lower" in d["chip"]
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
    assert v["firstOldest"] == list(plots.sg_rgb((cells[0, k0] + 110) / 90, "Violet to yellow")) and v["emptyOldest"] == 0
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
    assert d["xUnit"] == "Hz" and d["bar"]["hi"] - d["bar"]["lo"] == min(120, d["bar"]["hi"] + 200) and "dBV" in d["texts"]
    assert d["bar"]["lo"] >= -200                                      # never under what a cell can hold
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
    old["results"]["graph"]["spectrogram"] = None          # a 0.32.0 run whose recording held no inputs: said so
    said = _js(app, body % json.dumps(old))
    assert said[0] is None and "saved no recording of its inputs to work a spectrogram from" in said[1]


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


def test_the_window_draws_the_channel_shown_greys_it_in_monochrome_and_says_what_a_long_sweep_s_frames_leave_out(app):
    sg = _sg()
    res = {"runId": "r0001", "results": {"meas": "thd", "graph": {"spectrogram": sg}, "channels": {}}}
    body = (CANVAS + "QA.S.results.thd = " + json.dumps(res) + "; QA.S.server.view.page = 'thd'; QA.S.server.settings.thd.view = 'Spectrogram';"
            " QA.report = function (where, e) { throw e; }; QA.graph.render('thd'); var M = QA.graph.model();"
            " return M ? { c: M.hint, hi: M.bar.hi, name: M.bar.name, chip: M.chip } : { none: document.getElementById('plotEmpty').innerHTML };")
    r = _js(app, body, {"showL": False, "showR": True})
    assert "right channel" in r["c"] and r["hi"] == -20                 # IN L switched off: IN R, and its own peak
    none = _js(app, body, {"showL": False, "showR": False})
    assert "Both channels are hidden" in none["none"]
    mono = _js(app, body, {"showL": True, "showR": True, "mono": True})
    assert mono["name"] == "grey" and "(dark grey) to" in mono["chip"] and "(light grey)" in mono["chip"]
    # a long sweep: the frame cap spreads its 2048-point frames 68.6 ms apart, 25.9 ms of each step not shown
    fr = {"runId": "r0002", "results": {"meas": "fr", "method": "Chirp", "graph": {"spectrogram": dict(sg, hopMs=68.6)}, "channels": {}}}
    gap = _js(app, CANVAS + "QA.S.results.fr = " + json.dumps(fr) + "; QA.S.server.view.page = 'fr'; QA.S.server.settings.fr.view = 'Spectrogram';"
              " QA.report = function (where, e) { throw e; }; QA.graph.render('fr'); return QA.graph.model().chip;")
    assert "frames of 42.7 ms, every 68.6 ms: 25.9 ms between frames not shown; a larger Spectrogram FFT size closes it" in gap


# -- zooms, notes and the Axes fields on a spectrogram -------------------------------------------------------------------
def _sg_page(sg, settings, ui_js=""):
    res = {"runId": "r0001", "results": {"meas": "thd", "graph": {"spectrogram": sg}, "channels": {}},
           "annotations": [{"view": "Spectrogram", "x": 1000.0, "y": 0.2, "text": "kept by 0.31.0"}]}
    return (CANVAS + "QA.S.results.thd = " + json.dumps(res) + "; QA.S.server.view.page = 'thd'; QA.S.server.settings.thd.view = 'Spectrogram';"
            " Object.assign(QA.S.server.settings.thd, " + json.dumps(settings) + "); QA.report = function (where, e) { throw e; }; " + ui_js)


def test_the_axes_fields_on_a_log_axis_up_the_side_refuse_zero_and_never_hang_the_window(app):
    body = _sg_page(_sg(), {"sgAxes": "Time across"},
                    "QA.graph.render('thd'); QA.S.ui.axes = { page: 'thd' };"
                    " var vals = { x0: '0', x1: '0.3', y0: '0', y1: '1k' };"
                    " document.querySelector = function (q) { var m = /data-axes=\"(\\w+)\"/.exec(q); return m ? { value: vals[m[1]] } : null; };"
                    " QA.actions['axes-apply'](); var said = QA.S.ui.axes.err;"
                    " vals.y0 = '100'; QA.actions['axes-apply'](); QA.graph.render('thd'); var M = QA.graph.model();"
                    " var api = QA.command('zoom', { x0: 0, x1: 0.3, y0: 0, y1: 1000 });"
                    " var ax = QA.graph.axes.logAxis(0, 1000);"
                    " return { said: said, y: [M.y.lo, M.y.hi, M.y.log], x: [M.x.lo, M.x.hi], api: api, ticks: ax.ticks.length };")
    r = _js(app, body)
    assert r["said"] == "A log axis starts above zero."                 # Up's "0" on the frequency axis: refused, no hang
    assert r["y"] == [100, 1000, True] and r["x"] == [0, 0.3]          # "1k" read as hertz on the axis up the side
    assert r["api"] is False and r["ticks"] > 0                         # the API's zoom refuses it too; logAxis(0, …) ends


def test_a_zoom_and_a_note_stay_on_the_same_frequency_and_time_whichever_way_round(app):
    zoom = ("QA.graph.render('thd'); var M = QA.graph.model(); QA.zoom.push('thd', M, { x0: 0.1, x1: 0.3, y0: 200, y1: 2000 });"
            " QA.graph.render('thd'); var Z = QA.graph.model(), z1 = { x: [Z.x.lo, Z.x.hi, Z.xUnit], y: [Z.y.lo, Z.y.hi, Z.yUnit] };"
            " QA.S.server.settings.thd.sgAxes = 'Frequency across'; QA.graph.invalidate(); QA.graph.render('thd'); var F = QA.graph.model();"
            " var note = function () { var h = document.getElementById('plotOverlay').innerHTML, m = /class=\"annot\" data-x=\"([\\d.]+)\" style=\"left: [\\d.]+px; top: ([\\d.]+)px/.exec(h); return m ? [+m[1], +m[2]] : null; };"
            " return { z1: z1, z2: { x: [F.x.lo, F.x.hi, F.xUnit], y: [F.y.lo, F.y.hi, F.yUnit] } };")
    r = _js(app, _sg_page(_sg(), {"sgAxes": "Time across"}, zoom))
    assert r["z1"] == {"x": [0.1, 0.3, "s"], "y": [200, 2000, "Hz"]}
    assert r["z2"] == {"x": [200, 2000, "Hz"], "y": [0.1, 0.3, "s"]}      # the same frequencies and times, turned round
    # a note kept by 0.31.0 (frequency across: x 1000 Hz, y 0.2 s) lands at 1000 Hz and 0.2 s either way round
    place = ("QA.graph.render('thd'); var M = QA.graph.model(), P = M.pad, w = 900 - P.l - P.r, h = 380 - P.t - P.b;"
             " var hm = document.getElementById('plotOverlay').innerHTML, m = /class=\"annot\" data-x=\"([\\d.]+)\" style=\"left: [\\d.]+px; top: ([\\d.]+)px/.exec(hm);"
             " var fx = M.xUnit === 'Hz' ? 1000 : 0.2, fy = M.yUnit === 'Hz' ? 1000 : 0.2;"
             " return { got: m ? [+m[1], +m[2]] : null, want: [P.l + M.x.map(fx) * w, P.t + (M.y.log ? 1 - M.y.map(fy) : (M.y.hi - fy) / (M.y.hi - M.y.lo)) * h] };")
    for axes in ("Time across", "Frequency across"):
        n = _js(app, _sg_page(_sg(), {"sgAxes": axes}, place))
        assert n["got"] is not None and abs(n["got"][0] - n["want"][0]) < 0.6 and abs(n["got"][1] - n["want"][1]) < 0.6, (axes, n)


def test_the_report_draws_a_spectrogram_s_note_at_its_frequency_and_time(tmp_path):
    notes = [{"view": "Spectrogram", "x": 1000.0, "y": 0.2, "text": "kept by 0.31.0"}]
    for axes, want in (("Time across", (0.2, 1000.0)), ("Frequency across", (1000.0, 0.2))):
        s = ST.defaults()
        s["thd"]["sgAxes"] = axes
        fig = plots.picture("thd", {"graph": {"spectrogram": _sg()}, "channels": {}}, s, view="spectrogram", annotations=notes)
        try:
            got = [a.xy for a in fig.axes[0].texts if "kept by 0.31.0" in a.get_text()]
            assert got and tuple(map(float, got[0])) == want, (axes, got)
        finally:
            import matplotlib.pyplot as plt
            plt.close(fig)


def test_the_report_draws_a_run_as_measured_with_the_look_the_window_shows_today(tmp_path, monkeypatch):
    from app import report as RP
    from app.controller import Controller
    from app.store import Store
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        ctl.new_project("Looks", {"dut": "none"})
        ctl.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 32768, "xtalk": "Off", "view": "Spectrogram"}})
        ctl.connect()
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
        ctl.wait_job(ctl.run("thd")["id"], 120)
        rid = ctl.results("thd")["runId"]
        ctl.set_analysis("thd", "as measured")
        # the look changed after the run: the window draws it so at once, and so must the report of the run as measured
        ctl.patch_settings({"thd": {"sgColours": "Violet to yellow", "sgAxes": "Frequency across", "sgRange": 90}})
        seen = []
        real = plots._draw_spectrogram

        def spy(ax, t, m, results, settings, theme, channels=None):
            seen.append(dict((settings.get(m) or {})))
            return real(ax, t, m, results, settings, theme, channels)
        monkeypatch.setattr(plots, "_draw_spectrogram", spy)
        RP.make_report(ctl, "pdf", [rid])
        assert seen and all(g["sgColours"] == "Violet to yellow" and g["sgAxes"] == "Frequency across" and g["sgRange"] == 90 for g in seen), seen
        # the run's own record is untouched: its settings as kept
        assert ctl.run_record(rid)["settings"]["thd"]["sgColours"] == "Rainbow"
    finally:
        ctl.shutdown()


def test_every_report_draws_today_s_look_and_the_channel_the_window_shows(tmp_path, monkeypatch):
    from app import report as RP
    from app.controller import Controller
    from app.store import Store
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        ctl.new_project("Looks", {"dut": "none"})
        ctl.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 32768, "xtalk": "Off", "view": "Spectrogram"}})
        ctl.connect()
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
        ctl.wait_job(ctl.run("thd")["id"], 120)
        rid = ctl.results("thd")["runId"]
        ctl.patch_settings({"thd": {"sgColours": "Violet to yellow", "sgAxes": "Frequency across"}})
        seen = []
        real = plots._draw_spectrogram

        def spy(ax, t, m, results, settings, theme, channels=None):
            seen.append(((settings.get(m) or {}).get("sgColours"), (settings.get(m) or {}).get("sgAxes"), channels))
            return real(ax, t, m, results, settings, theme, channels)
        monkeypatch.setattr(plots, "_draw_spectrogram", spy)
        # a report asked for as measured draws today's look too
        RP.make_report(ctl, "pdf", [rid], analysis="measured")
        assert seen and all(s[:2] == ("Violet to yellow", "Frequency across") for s in seen), seen
        # the window's selection names the channels shown: IN R alone, or none; a program without a selection: both
        for shown in ("R", ""):
            seen.clear()
            RP.make_report(ctl, "pdf", [rid], selection={"thd": {"runId": rid, "view": "spectrogram", "channels": shown}})
            assert seen and all(s[2] == shown for s in seen), (shown, seen)
        seen.clear()
        RP.make_report(ctl, "pdf", [rid])
        assert seen and all(s[2] in (None, "LR") for s in seen), seen
    finally:
        ctl.shutdown()


def test_a_note_begun_one_way_round_and_finished_the_other_keeps_its_frequency_and_time(app):
    body = _sg_page(_sg(), {"sgAxes": "Time across"},
                    "QA.graph.render('thd'); var M = QA.graph.model(), sent = null;"
                    " QA.api = function (method, url, body) { sent = body; return new Promise(function () {}); };"
                    " QA.noteDraft('thd', M, { x: 0.2, y: 1000, px: 100, py: 100 });"          # a click at 0.2 s, 1 kHz (time across)
                    " QA.S.server.settings.thd.sgAxes = 'Frequency across'; QA.graph.invalidate(); QA.graph.render('thd');"
                    " QA.notesKey({ key: 'Enter', target: { id: 'annotInput', value: 'here' } });"
                    " return sent && sent.annotations[sent.annotations.length - 1];")
    n = _js(app, body)
    assert n and n["x"] == 1000 and n["y"] == 0.2 and n["text"] == "here"           # kept as frequency and time


def test_outside_the_recorded_time_and_the_kept_frequencies_there_is_no_reading(app):
    body = _sg_page(_sg(), {"sgAxes": "%s"},
                    "QA.graph.render('thd'); var M = QA.graph.model(); QA.zoom.push('thd', M, M.xUnit === 's' ? { x0: 0, x1: 0.8 } : { x0: 10, x1: 48000 });"
                    " QA.graph.render('thd'); var Z = QA.graph.model();"
                    " return { past: Z.cursor(0.98), inside: !!Z.cursor(0.2) };")
    t = _js(app, body % "Time across")                  # 40 frames of 10 ms: nothing past 0.4 s
    assert t["past"] is None and t["inside"] is True
    f = _js(app, body % "Frequency across")              # kept to 24 kHz: nothing above it
    assert f["past"] is None and f["inside"] is True


def test_the_words_give_a_typed_top_as_typed_and_the_range_hint_is_true_when_the_floor_cuts_the_span(app):
    body = _sg_page(_sg(), {"sgTop": "Typed", "sgTopLevel": -20.4, "sgRange": 60},
                    "QA.graph.render('thd'); var M = QA.graph.model(); QA.S.server.settings.thd.sgRange = 200; QA.S.server.settings.thd.sgTopLevel = -50;"
                    " var chip = M.chip, ticks = M.bar.ticks; delete QA.S.results.thd; return { chip: chip, ticks: ticks, panel: QA.panels('thd') };")
    r = _js(app, body)
    assert "−80.4 dBV (violet) to −20.4 dBV (red)" in r["chip"] and r["ticks"] == [-80, -60, -40]
    plan = plots.sg_plan(_sg(), {"sgTop": "Typed", "sgTopLevel": -20.4, "sgRange": 60}, "LR")
    assert (plan["lo"], plan["hi"]) == (-80.4, -20.4)                  # the report's figures, the same
    # (what the range covers, under the setting; that the lowest colour never stands for less than −200 dBV, in its topic)
    assert 'data-set="thd.sgRange"' in r["panel"] and "150 dB below the top" not in r["panel"]
    topics = json.loads((Path(__file__).resolve().parents[1] / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
    assert "never stands for less than −200 dBV" in topics["sg_range"]["paras"][0]


def test_a_sweep_s_spectrogram_with_the_right_input_as_reference_has_the_inputs_legend_and_switches(app):
    fr = {"runId": "r0002", "results": {"meas": "fr", "method": "Chirp", "reference": "Right input", "channelsPlayed": "LR",
                                        "graph": {"spectrogram": _sg(), "rel": {"f": [100.0, 1000.0], "gain": [0.0, 0.0], "phase": [0.0, 0.0]}}, "channels": {}}}
    head = _js(app, CANVAS + "QA.S.results.fr = " + json.dumps(fr) + "; QA.S.server.view.page = 'fr'; QA.S.server.settings.fr.view = 'Spectrogram';"
               " QA.S.server.settings.fr.ref = 'Right input'; QA.report = function (where, e) { throw e; }; QA.graph.render('fr');"
               " return [document.getElementById('graphHead').innerHTML, QA.graph.model().hint];")
    assert "IN L over IN R" not in head[0] and 'data-act="toggle-ch" data-ch="L"' in head[0] and 'data-act="toggle-ch" data-ch="R"' in head[0]
    assert "left channel" in head[1]                                    # the words say which input is drawn


def test_the_sentence_in_place_of_a_spectrogram_is_worked_out_from_the_run_and_the_switches_on_show(app):
    stepped = {"runId": "r0003", "results": {"meas": "fr", "method": "Stepped", "graph": {}, "channels": {}}}
    sweep = {"runId": "r0002", "results": {"meas": "fr", "method": "Chirp", "graph": {"spectrogram": _sg()}, "channels": {}}}
    body = (CANVAS + "QA.S.server.view.page = 'fr'; QA.S.server.settings.fr.view = 'Spectrogram'; QA.report = function (where, e) { throw e; };"
            " var said = function (r) { QA.S.results.fr = r; QA.graph.invalidate(); QA.graph.render('fr'); return document.getElementById('plotEmpty').innerHTML; };"
            " QA.S.ui.showL = false; QA.S.ui.showR = false; var a = said(%s); var b = said(%s); return [a, b];" % (json.dumps(sweep), json.dumps(stepped)))
    a, b = _js(app, body)
    assert "Both channels are hidden" in a and "needs the log sweep" in b and "hidden" not in b
    one = {"runId": "r0004", "results": {"meas": "fr", "method": "Chirp", "graph": {"spectrogram": dict(_sg(), L="")}, "channels": {}}}
    c = _js(app, CANVAS + "QA.S.server.view.page = 'fr'; QA.S.server.settings.fr.view = 'Spectrogram'; QA.S.results.fr = " + json.dumps(one) + ";"
            " QA.report = function (where, e) { throw e; }; QA.graph.render('fr'); return document.getElementById('plotEmpty').innerHTML;",
            {"showL": True, "showR": False})
    assert "IN L was not saved" in c and "hidden" not in c
    p = plots.sg_plan(dict(_sg(), L=""), {}, "L")
    assert p["channel"] is None and "IN L was not saved" in p["why"]
