"""The frequency response's tiles, hints and marks table say what their figures are: the reference channel isn't
judged, the channel match's largest difference, the corners' reference frequency, the span flatness read, the RIAA
target's deviation and its IEC variant, and the noise method's delay (it is measured)."""
import copy
import json

import numpy as np
import pytest

from tests.test_window_js import app, bench, run  # noqa: F401  (the fixture, used by name)


def _fr(c, ctl):
    bench(c, ctl)
    c.set(fr={"len": 65536}, limits={"on": True, "fr": 0.5})
    c.run("fr", wait=True)
    return c.results("fr")


def _tiles(tmp, c, ctl, fr, settings=None):
    js = "QA.S.results.fr = " + json.dumps(fr) + ";"
    if settings:
        js += " Object.assign(QA.S.server.settings.fr, " + json.dumps(settings) + ");"
    return run(tmp, c, ctl, js + " return { tiles: QA.tiles('fr'), panel: QA.panels('fr') };")


def test_the_response_tiles_name_what_they_read(app):  # noqa: F811
    c, ctl, tmp = app
    fr = _fr(c, ctl)
    res = fr["results"]
    # the right input as reference: R is the reference, not judged (it read 'not within it, even at 1 kHz')
    a = copy.deepcopy(fr)
    a["results"]["reference"] = "Right input"
    a["verdict"] = dict(a.get("verdict") or {"limit": 0.5, "metric": "Deviation from 1 kHz", "values": {}, "pass": True, "perChannel": {}},
                        within={"L": {"lo": {"hz": 10.5, "beyond": True}, "hi": {"hz": 21900.0, "beyond": True}}})
    t = _tiles(tmp, c, ctl, a)["tiles"]
    assert "the reference: not judged" in t
    # the channel match names its largest difference and where; the flatness its span; the corners their reference
    b = copy.deepcopy(fr)
    b["results"]["match"].update(at1kDb=-0.5, bandDevDb=0.0, bandMaxDb=-0.5, bandMaxAt=20.0)
    b["results"]["flatSpan"] = [21.42, 18885.1]
    b["results"]["refHz"] = 100.0
    ans = _tiles(tmp, c, ctl, b, {"bwRef": "1 kHz", "normHz": 100.0})
    t, p = ans["tiles"].replace(" ", " "), ans["panel"].replace(" ", " ")
    assert "largest −0.500 dB, at 20 Hz" in t and "across the band ±" not in t
    assert "21.4 Hz – 18.89 kHz" in t and "Against the gain at 100 Hz" in t and "gain at 1 kHz" not in t
    assert "against the gain at 100 Hz, the reference frequency" in p and "100 Hz to 10 kHz" not in p
    # against the RIAA curve (with the IEC pole) the phase is the deviation's, and the target can be chosen
    d = copy.deepcopy(fr)
    d["results"]["target"] = "RIAA + IEC 7950 µs"
    ans = _tiles(tmp, c, ctl, d, {"target": "RIAA + IEC 7950 µs"})
    assert "Against the RIAA + IEC curve: the deviation’s phase" in ans["tiles"] and "Against the generator, delay removed" not in ans["tiles"]
    assert "RIAA + IEC 7950 µs" in ans["panel"] and "built to the IEC amendment" in ans["panel"]
    # the noise method measures the delay: the tile gives the path's whole delay and what the device adds
    e = copy.deepcopy(fr)
    e["results"]["method"] = "Noise"
    for ch in e["results"]["channels"].values():
        ch.update(fittedDelayFrames=ch["delayFrames"] + 24.0, extraDelayUs=500.0)
    t = _tiles(tmp, c, ctl, e)["tiles"]
    assert "the device adds +500 µs" in t and "not measured" not in t and "doesn’t measure" not in t and "Found by the noise" in t
    assert res["method"] == "Chirp"
    # the group delay at 20 Hz to the precision it holds near the sweep's start, about 10 us: 0.01 ms
    g = copy.deepcopy(fr)
    g["results"]["channels"]["L"]["gd20us"] = 3978.94
    t = _tiles(tmp, c, ctl, g)["tiles"]
    assert ">3.98<" in t and "3.979" not in t
    from app.readings import readings_rows
    row = [x for x in readings_rows("fr", g["results"]) if x[0] == "Group delay at 20 Hz"][0]
    assert row[1].replace("\u2009", " ").startswith("3979 ")


def test_a_reference_that_read_no_signal_gives_no_l_over_r_figure_or_legend(app):  # noqa: F811
    """Right input as the reference with nothing on IN R: the analysis reads L against the generator and says why
    (referenceMissing); the L over R tile shows a dash with the reason, and the graph's legend doesn't name L over R.
    The tile follows what the run read against, not the setting alone."""
    c, ctl, tmp = app
    fr = _fr(c, ctl)
    a = copy.deepcopy(fr)
    a["results"].update(reference="Generator", referenceMissing="IN R reads no signal")
    t = _tiles(tmp, c, ctl, a, {"ref": "Right input"})["tiles"]
    i = t.index("L over R at 1 kHz")
    assert "IN R reads no signal" in t[i:i + 600] and "against the generator" in t[i:i + 600]
    head = lambda r: run(tmp, c, ctl, "QA.S.results.fr = " + json.dumps(r) + "; Object.assign(QA.S.server.settings.fr, {ref: 'Right input'});"  # noqa: E731
                         " QA.S.server.view.page = 'fr'; document.getElementById('plot').clientWidth = 0;"
                         " QA.graph.render('fr'); return document.getElementById('graphHead').innerHTML;")
    assert "IN L over IN R" not in head(a)
    # a run read against the right input shows the L over R tile, whatever the setting says now, and the legend names it
    b = copy.deepcopy(fr)
    b["results"]["reference"] = "Right input"
    assert "L over R at 1 kHz" in _tiles(tmp, c, ctl, b, {"ref": "Generator"})["tiles"]
    assert "IN L over IN R" in head(b)


def test_with_one_channel_playing_the_window_shows_no_channel_match_or_phase_between_them(app):  # noqa: F811
    """channels2-7: a response with Channels that play Left showed 'Channel match R−L −116.911 dB' and 'Phase between
    the channels −179.36°', made against the silent input's floor. A run that holds such a match (an older one) shows
    neither: the match tile says it needs both channels, and the phase tile is left out."""
    import re
    c, ctl, tmp = app
    fr = _fr(c, ctl)
    assert fr["results"]["match"] and fr["results"]["match"].get("phaseDevDeg") is not None      # both played: shown
    t = re.sub(r"<[^>]+>", " ", _tiles(tmp, c, ctl, fr)["tiles"])
    assert "Phase between the channels" in t
    a = copy.deepcopy(fr)
    a["results"]["channelsPlayed"] = "L"
    a["results"]["match"].update(at1kDb=-116.911, bandMaxDb=29.878, bandMaxAt=30.8, phaseDevDeg=-179.36, phaseDevAt=30.8)
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", _tiles(tmp, c, ctl, a)["tiles"]))
    assert "Phase between the channels" not in t and "116.9" not in t and "179.3" not in t
    assert "Needs both channels" in t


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
    js = ("QA.S.results.fr = { runId: 'r0002', results: " + json.dumps(res) + " }; QA.S.server.view.page = 'fr';"
          " QA.report = function (where, e) { throw e; }; document.getElementById('plot').clientWidth = 0;"
          " return " + json.dumps(views) + ".map(function (v) { QA.S.server.settings.fr.view = v; QA.graph.render('fr');"
          " var M = QA.graph.model(); return [v, M ? M.kind : null, M && M.x ? [M.x.lo, M.x.hi] : null, document.getElementById('plotEmpty').innerHTML]; });")
    got = run(tmp, c, ctl, js)
    for v, kind, x, said in got:
        if plots.FR_VIEWS[v] in ("gain", "phase", "bode", "gd", "pd", "harmonics", "nyquist", "nichols", "coherence"):
            assert kind is None and "Nothing read: the calibration covers 21.4 Hz" in said, (v, kind, said)
        else:
            assert kind is not None, v
        assert x is None or all(isinstance(e, (int, float)) for e in x), (v, x)
