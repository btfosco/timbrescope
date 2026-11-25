"""The window's graph of a digital run [design 8.4; design errata E1]: the cursor gives each value in its own series'
unit and with its bound's sign, and a bound is ringed, never drawn as a figure read. A view kept from before may hold
series in more than one unit (a jitter density and its running total), so the cursor cannot take the view's.
Run as tests/test_dac_window_pages.py runs the window's scripts (macOS)."""
import json

import pytest

pytest.importorskip("matplotlib")

from tests.test_dac_window_pages import _made, _native_dir, app, window  # noqa: E402,F401  (fixtures)


def _view(series, xu, yu, title):
    return {"title": title, "x": {"label": xu, "unit": xu, "log": True}, "y": {"label": yu, "unit": yu, "log": False},
            "series": series}


def _s(key, label, xs, ys, xu, yu, **kw):
    d = {"key": key, "label": label, "view": "", "x": xs, "y": ys, "xUnit": xu, "yUnit": yu, "channel": "L",
         "kind": "line", "logX": True, "role": "measured"}
    d.update(kw)
    return d


def _cursor(c, ctl, tmp, res, view, at_hz):
    body = ("QA.S.results.jtest = { results: " + json.dumps(res) + " }; QA.S.server.view.page = 'jtest';"
            " var S = QA.settings().jtest || {};"
            " (QA.S.ui.dacView || (QA.S.ui.dacView = {})).jtest = { v: " + json.dumps(view) + ", under: QA.graph.dacSettingView('jtest', S) };"
            " QA.graph.invalidate(); QA.graph.render('jtest'); var M = QA.graph.model();"
            " return { cur: M.cursor(M.x.map(" + json.dumps(at_hz) + ")), rings: M.series.filter(function (s) { return s.ring; }).map(function (s) { return s.pts; }), chip: M.chip };")
    return window(tmp, body, ctl.state(), c.schema())


def test_the_cursor_gives_each_series_in_its_own_unit_and_a_bound_with_its_sign(app):
    c, ctl, tmp = app
    res = _made([])
    res["graph"]["views"] = {
        "skirt": _view([_s("jitterDensity:t:L", "Skirt as jitter density", [10.0, 100.0], [0.5, 0.25], "Hz", "ns/√Hz"),
                        _s("jitterTotal:t:L", "Running total", [10.0, 100.0], [2.0, 1.0], "Hz", "ns")],
                       "Hz", "ns/√Hz", "Skirt as jitter"),
        "thdn-frequency": _view([_s("thdnVsFreq:-1:L", "THD+N against frequency", [997.0, 2000.0, 20000.0],
                                    [-60.0, -50.0, None], "Hz", "dB", bounds=[None, "<", None])],
                                "Hz", "dB", "THD+N against frequency")}
    ans = _cursor(c, ctl, tmp, res, "skirt", 10.0)
    texts = [p["t"] for p in ans["cur"]["parts"][1:]]
    total = next(t for t in texts if t.startswith("Running total"))
    density = next(t for t in texts if t.startswith("Skirt as jitter density"))
    assert total.endswith(" ns") and "√Hz" not in total, texts
    assert density.endswith("ns/√Hz"), texts
    ans = _cursor(c, ctl, tmp, res, "thdn-frequency", 2000.0)
    t = ans["cur"]["parts"][1]["t"]
    assert "< " in t and t.endswith("dB"), t
    assert ans["rings"] == [[[2000.0, -50.0]]], ans["rings"]
    assert "a bound" in ans["chip"]
