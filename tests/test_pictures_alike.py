"""A picture of a graph says what the window's graph says, checked where it lands: for every view of every page's
registry, on a run made in the demo, the ticks the window draws (positions and words as drawn, an axis of levels
signed, both axes) are the ticks read
back from the Matplotlib figure the PNG button asks for (app/plots.py picture, given the window's axes as
QA.graph.pictureAxes puts them in the plot's data coordinates), and every trace drawn has points inside the axes.
An axis the picture draws in a unit the window's can't be put into keeps its painter's ticks, and is named here."""
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_api_audit import QUICK, run_through  # noqa: E402
from test_window_js import window_js  # noqa: E402

from app import plots  # noqa: E402
from app import settings as ST  # noqa: E402
from app.client import Client  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.server import AppServer  # noqa: E402
from app.store import Store  # noqa: E402

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="the window's scripts run in JavaScriptCore (macOS)")

# the axes a picture draws in a unit the window's can't be put into: (page, view, axis) and why; each keeps the ticks
# its painter gave it
OWN_UNITS = {}


@pytest.fixture
def app(tmp_path):
    ctl = Controller(Store(tmp_path / "data"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    c.new_project("Pictures", dut="none")
    yield c, ctl, tmp_path
    ctl.shutdown()
    srv.stop()


def _made(c, m, after=None):
    c.connect()
    c.set(**{g: kv for g, kv in QUICK.items() if kv and g in ("analyzer", m)})
    if after:                                          # the case's own settings, over the quick ones
        c.set(**after)
    if m in ST.DAC_ONLY:
        c.set(dac=QUICK["dac"])
    if m in ST.DAC_FILES_ONLY:
        c.set(dac={"source": "Test files", "player": "This computer"})
    if m == "imp":
        c.set(session={"dut": "jig", "device": "a part", "rs": 1000}, path={"mode": "Unbalanced"})
    elif m in ("zout", "maxout"):
        c.set(session={"dut": "device", "device": "an amplifier", "load": 8})
    c.confirm_hookup(key=c.hookup()["key"], by="the picture test")
    if m in ST.DAC_ONLY and m != "dac":
        run_through(c, "dac")
    run_through(c, m)
    return c.results(m)


def _key(m):
    return next((k for k in ("view", "show") if k in ST.SCHEMA[m]), None)


def _inside(ax):
    """Each drawn trace (a line of two finite points or more) with some point inside the axes."""
    (x0, x1), (y0, y1) = sorted(ax.get_xlim()), sorted(ax.get_ylim())
    out = []
    for ln in ax.get_lines():
        if not ln.get_visible() or ln.get_transform() != ax.transData:
            continue                                   # (a reference line across the axes is drawn in their own frame)
        x, y = np.asarray(ln.get_xdata(), dtype=float), np.asarray(ln.get_ydata(), dtype=float)
        if x.shape != y.shape or x.size < 2:
            continue
        ok = np.isfinite(x) & np.isfinite(y)
        if ok.sum() < 2:
            continue
        out.append(bool(((x >= x0) & (x <= x1) & (y >= y0) & (y <= y1) & ok).any()))
    bars = [p for p in ax.patches if p.get_data_transform() == ax.transData and hasattr(p, "get_x") and p.get_visible()]
    if bars:                                           # a graph of bars (Bands): some bar's top inside
        out.append(any(x0 <= p.get_x() <= x1 and y0 <= p.get_y() + p.get_height() <= y1 for p in bars))
    return out


@pytest.mark.parametrize("m", ST.MEASUREMENTS)
def test_every_view_s_picture_ticks_its_axes_as_the_window_does_and_holds_its_traces(app, m):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    c, ctl, tmp = app
    got = _made(c, m)
    key = _key(m)
    labels = [lab for lab in plots.VIEW_MAP[m] if lab] or [""]
    seen = 0
    for label in labels:
        if label and key:
            try:
                ctl.patch_settings({m: {key: label}})
            except Exception:                          # a view this run's settings can't show (another mode's)
                continue
            got = c.results(m)
        body = ("QA.S.results[" + json.dumps(m) + "] = " + json.dumps(got) + "; QA.S.server.view.page = " + json.dumps(m) + ";"
                + " QA.S.server.current = QA.S.server.current || {}; QA.S.server.current[" + json.dumps(m) + "] = " + json.dumps(got.get("runId")) + ";"
                + " document.getElementById('plot').clientWidth = 0; QA.graph.render(" + json.dumps(m) + "); var M = QA.graph.model();"
                + " if (!M || !M.x || !M.y) return null;"
                + " var t = function (A, u) { return (A.ticks || []).filter(function (k) { return k.v >= A.lo - 1e-9 && k.v <= A.hi + 1e-9 && k.label; }).map(function (k) { return QA.graph.tickWords(k, u); }); };"
                + " return { axes: QA.graph.pictureAxes(M), x: t(M.x, M.xUnit), y: t(M.y, M.y.pct ? '%' : M.yUnit), kind: M.kind };")
        ans = window_js(tmp, body, ctl.state(), c.schema())
        view = plots.VIEW_MAP[m].get(label) or None
        fig = plots.picture(m, got["results"], ctl.get_settings(), view=view, axes=(ans or {}).get("axes"))
        if not ans:                                    # the window draws no graph for this view: nor does the picture
            try:
                ax = fig.axes[0]
                assert plots.writes_words(ax) or not _inside(ax), (m, label)
                seen += 1
                continue
            finally:
                plt.close(fig)
        try:
            ax = fig.axes[0]
            fig.canvas.draw()
            if plots.writes_words(ax):                 # a picture that says in words why it draws nothing here
                seen += 1
                continue
            for k, axis in (("x", ax.xaxis), ("y", ax.yaxis)):
                said = [t.get_text() for t in axis.get_majorticklabels()]
                lo, hi = sorted(ax.get_xlim() if k == "x" else ax.get_ylim())
                locs = [v for v in axis.get_majorticklocs() if lo - 1e-9 * abs(hi - lo) <= v <= hi + 1e-9 * abs(hi - lo)]
                if getattr(axis, "_timbrescope_window", False):
                    assert said[:len(locs)] == ans[k] or [w for w in said if w] == ans[k], (m, label, k, said, ans[k])
                else:
                    assert (m, label, k) in OWN_UNITS, (m, label, k, ans["axes"][k] if ans["axes"] else None,
                                                        ax.get_xlabel() if k == "x" else ax.get_ylabel())
            held = _inside(ax)
            assert all(held), (m, label, held)
            seen += 1
        finally:
            plt.close(fig)
    assert seen, m


# the cases a picture's axes most easily get wrong: a level in another unit or with an external gain, a density, a
# linear frequency axis, X–Y at 100 mV, distortion in percent (and zoomed on it), phase with the delay in, gain with
# limits on, the multitone's distortion against frequency, impedance and damping factor
CASES = [
    ("thd", {"thd": {"units": "dBu"}}, "Spectrum", None), ("thd", {"thd": {"units": "dBr"}}, "Bands", None),
    ("thd", {"thd": {"extGain": 20.0}}, "Spectrum", None), ("thd", {"thd": {"units": "W"}, "session": {"dut": "device", "device": "an amplifier", "load": 8}}, "Spectrum", None),
    ("noise", {"noise": {"density": "On"}}, "Spectrum", None), ("thd", {"thd": {"fscale": "Linear"}}, "Spectrum", None),
    ("thd", {"thd": {"level": -20.0}}, "X–Y", None),
    ("tvf", {"tvf": {"dist": "%"}}, "THD+N", None), ("tvf", {"tvf": {"dist": "%"}}, "THD+N", "vertical"),
    ("fr", {"fr": {"delay": "Included"}}, "Phase", None), ("fr", {"limits": {"on": True}}, "Gain", None),
    ("imd", {"imd": {"std": "Multitone", "mode": "Single"}}, "Distortion against frequency", None),
    ("imp", {}, "Impedance", None), ("zout", {}, "Impedance", None), ("zout", {}, "Damping factor", None),
]


@pytest.mark.parametrize("m,patch,label,zoom", CASES)
def test_a_picture_of_the_hard_cases_ticks_as_the_window_and_holds_its_traces(app, m, patch, label, zoom):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    c, ctl, tmp = app
    key = _key(m)
    after = {g: dict(kv) for g, kv in patch.items()}
    if key:
        after.setdefault(m, {})[key] = label
    got = _made(c, m, after)
    zoomed = (" QA.zoom.push(" + json.dumps(m) + ", M, { x0: M.x.lo, x1: M.x.hi, y0: M.y.lo + (M.y.hi - M.y.lo) * 0.3, y1: M.y.hi - (M.y.hi - M.y.lo) * 0.2 });"
              " QA.graph.invalidate(); QA.graph.render(" + json.dumps(m) + "); M = QA.graph.model();") if zoom else ""
    body = ("QA.S.results[" + json.dumps(m) + "] = " + json.dumps(got) + "; QA.S.server.view.page = " + json.dumps(m) + ";"
            + " QA.S.server.current = QA.S.server.current || {}; QA.S.server.current[" + json.dumps(m) + "] = " + json.dumps(got.get("runId")) + ";"
            + " document.getElementById('plot').clientWidth = 0; QA.graph.render(" + json.dumps(m) + "); var M = QA.graph.model();" + zoomed
            + " var t = function (A, u) { return (A.ticks || []).filter(function (k) { return k.v >= A.lo - 1e-9 && k.v <= A.hi + 1e-9 && k.label; }).map(function (k) { return QA.graph.tickWords(k, u); }); };"
            + " return { axes: QA.graph.pictureAxes(M), x: t(M.x, M.xUnit), y: t(M.y, M.y.pct ? '%' : M.yUnit), zoomed: !!M.zoomed };")
    ans = window_js(tmp, body, ctl.state(), c.schema())
    assert ans and (ans["zoomed"] or not zoom)
    fig = plots.picture(m, got["results"], ctl.get_settings(), view=plots.VIEW_MAP[m].get(label), axes=ans["axes"])
    try:
        ax = fig.axes[0]
        fig.canvas.draw()
        assert not plots.writes_words(ax), (m, label)
        for k, axis in (("x", ax.xaxis), ("y", ax.yaxis)):
            assert getattr(axis, "_timbrescope_window", False), (m, label, k, ax.get_xlabel() if k == "x" else ax.get_ylabel())
            said = [t.get_text() for t in axis.get_majorticklabels() if t.get_text()]
            assert said == ans[k], (m, label, k, said, ans[k])
            assert not any("10^" in w or "mathdefault" in w for w in said)
        if zoom:                                       # the window's vertical zoom is the picture's
            lo, hi = sorted(ax.get_ylim())
            assert lo == pytest.approx(ans["axes"]["y"]["lo"]) and hi == pytest.approx(ans["axes"]["y"]["hi"])
        held = _inside(ax)
        assert held and all(held), (m, label, held)
        # and the traces fill the picture as they fill the window's graph, never a dot in a range a thousand times theirs
        spans = []
        for k, lim in (("x", ax.get_xlim()), ("y", ax.get_ylim())):
            lo, hi = sorted(lim)
            ext = [np.ptp(v[np.isfinite(v)]) for ln in ax.get_lines() if ln.get_transform() == ax.transData
                   for v in [np.asarray(ln.get_xdata() if k == "x" else ln.get_ydata(), dtype=float)] if np.isfinite(v).sum() > 1]
            if ext and label == "X–Y":                 # a trace that spans its own graph (others may be flat)
                spans.append(max(ext) / (hi - lo))
        assert all(s > 0.05 for s in spans), (m, label, spans)
    finally:
        plt.close(fig)


def test_an_axis_put_into_the_picture_s_unit_says_the_window_s_unit_with_the_window_s_words():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig = plt.figure()
    try:
        ax = fig.add_subplot(111)
        ax.plot([-0.14, 0.14], [-0.14, 0.14])
        ax.set_xlabel("IN L, V")
        axes = {"x": {"lo": -300, "hi": 300, "unit": "IN L, mV", "words": "IN L, mV", "zoomed": True,
                      "ticks": [[-200, "−200"], [0, "0"], [200, "+200"]]}}
        plots.window_ticks(ax, axes)
        assert ax.get_xlabel() == "IN L, mV" and ax.get_xlim() == pytest.approx((-0.3, 0.3))
        assert list(ax.xaxis.get_majorticklocs()) == pytest.approx([-0.2, 0.0, 0.2])
    finally:
        plt.close(fig)
