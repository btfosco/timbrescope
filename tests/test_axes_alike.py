"""A saved picture, the API's plot and a report's graph label their axes as the window's graph does: the same tick
positions and the same words for the same range, by one rule per axis kind (app.plots log_ticks, lin_ticks, pct_ticks
against graph.js logAxis, linAxis with niceStep, pctAxis, run in the window's own script engine); never powers of ten."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from present_claims import load  # noqa: E402
from test_present_page import _drawn, _got  # noqa: E402

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="the window's scripts run in JavaScriptCore (macOS)")

LOG = [(20.0, 20000.0), (40.0, 20000.0), (10.0, 96000.0), (900.0, 1100.0)]
LIN = [(900.0, 1100.0), (-160.0, 0.0), (-150.0, -30.0), (0.0, 0.25), (-1.5, 2.5)]
PCT = [(-120.0, -40.0), (-140.0, -20.0), (-100.0, -60.0)]


def _same(js, py):
    assert len(js) == len(py), (js, py)
    for a, (v, lab, major) in zip(js, py):
        assert a["v"] == pytest.approx(v, rel=1e-9, abs=1e-12) and a["label"] == lab and bool(a["major"]) == major, (a, (v, lab, major))


def test_every_axis_kind_is_ticked_and_labelled_as_the_window_ticks_it(tmp_path):
    from app import plots
    js = (" var A = QA.graph.axes, out = { log: [], lin: [], pct: [] };"
          " " + json.dumps(LOG) + ".forEach(function (r) { out.log.push(A.logAxis(r[0], r[1]).ticks); });"
          " " + json.dumps(LIN) + ".forEach(function (r) { out.lin.push(A.linAxis(r[0], r[1], A.niceStep(r[1] - r[0], 6)).ticks); });"
          " " + json.dumps(PCT) + ".forEach(function (r) { out.pct.push(A.pctAxis(r[0], r[1]).ticks); });"
          " return out;")
    ans = _drawn(tmp_path, _got(load("analogue_thd")), js)
    for (lo, hi), ticks in zip(LOG, ans["log"]):
        _same(ticks, plots.log_ticks(lo, hi))
    for (lo, hi), ticks in zip(LIN, ans["lin"]):
        _same(ticks, plots.lin_ticks(lo, hi))
    for (lo, hi), ticks in zip(PCT, ans["pct"]):
        _same(ticks, plots.pct_ticks(lo, hi))
    labels = [lab for _, lab, _ in plots.log_ticks(20.0, 20000.0) if lab]
    assert labels == ["20", "50", "100", "200", "500", "1k", "2k", "5k", "10k", "20k"]


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_a_saved_picture_s_axes_are_the_window_s_never_powers_of_ten(theme):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from app import plots
    from app import settings as ST
    for name, view in (("analogue_thd", "spectrum"), ("dac_thd", "spectrum-log")):
        res = load(name)["results"]
        fig = plots.picture("thd", res, ST.defaults(), view=view, width=1200, height=520, theme=theme)
        try:
            ax = fig.axes[0]
            fig.canvas.draw()
            lo, hi = ax.get_xlim()
            want = [lab for _, lab, mj in plots.log_ticks(lo, hi) if mj]
            said = [t.get_text() for t in ax.xaxis.get_majorticklabels()]
            assert said == want and not any("^" in t or "10^" in t for t in said), (name, said)
            assert not any(t.get_text() for t in ax.xaxis.get_minorticklabels())
            ylo, yhi = ax.get_ylim()
            assert [t.get_text() for t in ax.yaxis.get_majorticklabels()] == [lab for _, lab, _ in plots.lin_ticks(min(ylo, yhi), max(ylo, yhi))]
        finally:
            plt.close(fig)


def test_a_picture_is_asked_for_the_range_the_window_drew_so_its_axes_say_what_the_window_s_say(tmp_path):
    from test_present_page import PNG
    ans = _drawn(tmp_path, _got(load("analogue_thd")), PNG + " var b = __png('thd'), M = QA.graph.model();"
                 " return { z: b.zoom, x: [M.x.lo, M.x.hi], y: [M.y.lo, M.y.hi] };")
    assert ans["z"] == {"x0": ans["x"][0], "x1": ans["x"][1], "y0": ans["y"][0], "y1": ans["y"][1]}
