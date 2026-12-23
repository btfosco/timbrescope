"""The frequency response's hints, legend and readings say what their figures are: the corners' reference frequency, the
RIAA target and its IEC variant, the group delay's precision in the readings, and the legend of a run read against the
right input. (The page's figures are drawn from its run's presentation since 0.15.0: what its tiles said, the reference
channel unjudged, the match's largest difference, the span flatness read over, the RIAA deviation's phase, the noise
method's delay, one channel's run with no match, is held by tests/test_present_analog.py.)"""
import copy
import json
import re

import numpy as np
import pytest  # noqa: F401

from tests.test_window_js import app, bench, run  # noqa: F401  (the fixture, used by name)


def _fr(c, ctl):
    bench(c, ctl)
    c.set(fr={"len": 65536}, limits={"on": True, "fr": 0.5})
    c.run("fr", wait=True)
    return c.results("fr")


def _panel(tmp, c, ctl, fr, settings=None):
    js = "QA.S.results.fr = " + json.dumps(fr) + ";"
    if settings:
        js += " Object.assign(QA.S.server.settings.fr, " + json.dumps(settings) + ");"
    return run(tmp, c, ctl, js + " return QA.panels('fr');").replace("\u202f", " ").replace("\u00a0", " ")


def test_the_response_s_hints_and_readings_name_what_they_read(app):  # noqa: F811
    c, ctl, tmp = app
    fr = _fr(c, ctl)
    # the corners' reference: the hint names the frequency the gain is read against
    b = copy.deepcopy(fr)
    b["results"]["refHz"] = 100.0
    p = _panel(tmp, c, ctl, b, {"bwRef": "1 kHz", "normHz": 100.0})
    p = re.sub(r"<[^>]+>", "", p).replace("\u00a0", " ")
    assert "Relative to the gain at 100 Hz" in p and "100 Hz to 10 kHz" not in p
    # against the RIAA curve (with the IEC pole): the target can be chosen
    d = copy.deepcopy(fr)
    d["results"]["target"] = "RIAA + IEC 7950 µs"
    p = _panel(tmp, c, ctl, d, {"target": "RIAA + IEC 7950 µs"})
    assert 'data-v="RIAA + IEC 7950 µs" class="on"' in p
    # the group delay at 20 Hz in the readings, to the precision it holds near the sweep's start, about 10 us
    g = copy.deepcopy(fr)
    g["results"]["channels"]["L"]["gd20us"] = 3978.94
    from app.readings import readings_rows
    row = [x for x in readings_rows("fr", g["results"]) if x[0] == "Group delay at 20 Hz"][0]
    assert row[1].replace("\u2009", " ").startswith("3979 ")


def test_a_reference_that_read_no_signal_gives_no_l_over_r_legend(app):  # noqa: F811
    """Right input as the reference with nothing on IN R: the analysis reads L against the generator and says why
    (referenceMissing); the graph's legend doesn't name L over R. A run read against the right input names it, whatever
    the setting says now."""
    c, ctl, tmp = app
    fr = _fr(c, ctl)
    a = copy.deepcopy(fr)
    a["results"].update(reference="Generator", referenceMissing="IN R reads no signal")
    head = lambda r: run(tmp, c, ctl, "QA.S.results.fr = " + json.dumps(r) + "; Object.assign(QA.S.server.settings.fr, {ref: 'Right input'});"  # noqa: E731
                         " QA.S.server.view.page = 'fr'; document.getElementById('plot').clientWidth = 0;"
                         " QA.graph.render('fr'); return document.getElementById('graphHead').innerHTML;")
    assert "IN L over IN R" not in head(a)
    b = copy.deepcopy(fr)
    b["results"]["reference"] = "Right input"
    assert "IN L over IN R" in head(b)


def test_every_response_view_of_a_run_that_read_nothing_says_why(app):  # noqa: F811
    """gate-b11-n1: a calibration the run doesn't reach leaves the response with no point. The harmonics view built its
    axis from a first frequency that wasn't there (NaN). Now each frequency view draws nothing and says why, the time
    views keep the impulse response, and none raises."""
    from app import plots
    from tests.test_fr_readings_true import _path_then_device
    c, ctl, tmp = app
    path = lambda f: 0.5 * np.ones_like(np.asarray(f, float), dtype=complex)  # noqa: E731
    _, res = _path_then_device(48000, {"start": 20.0, "stop": 200.0}, {"start": 1000.0, "stop": 20000.0}, path, path)
    assert res["nothingRead"] and not res["graph"]["L"]["f"]
    views = list(plots.FR_VIEWS)
    # (the run holds a spectrogram of its recording, as every log sweep does since 0.32.0: the page's host is given the
    # browser's atob to decode it, as the spectrogram tests give theirs)
    atob = ("window.atob = function (s) { var A = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/', o = '', b = 0, n = 0;"
            " for (var i = 0; i < s.length; i++) { var v = A.indexOf(s.charAt(i)); if (v < 0) continue; b = (b << 6) | v; n += 6;"
            " if (n >= 8) { n -= 8; o += String.fromCharCode((b >> n) & 255); } } return o; };")
    js = (atob + "QA.S.results.fr = { runId: 'r0002', results: " + json.dumps(res) + " }; QA.S.server.view.page = 'fr';"
          " QA.report = function (where, e) { throw e; }; document.getElementById('plot').clientWidth = 0;"
          " return " + json.dumps(views) + ".map(function (v) { QA.S.server.settings.fr.view = v; QA.graph.render('fr');"
          " var M = QA.graph.model(); return [v, M ? M.kind : null, M && M.x ? [M.x.lo, M.x.hi] : null, document.getElementById('plotEmpty').innerHTML]; });")
    got = run(tmp, c, ctl, js)
    for v, kind, x, said in got:
        if plots.FR_VIEWS[v] in ("gain", "phase", "bode", "gd", "pd", "harmonics", "nyquist", "nichols", "coherence"):
            assert kind is None and "Nothing read: the calibration covers 21.4 Hz" in said, (v, kind, said)
        else:                                         # the time views and the spectrogram keep the recording's
            assert kind is not None, v
        assert x is None or all(isinstance(e, (int, float)) for e in x), (v, x)
