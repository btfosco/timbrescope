"""The DAC tiles' words, run in JavaScriptCore as tests/test_gate_window.py runs the window:

1. A bound says so once on its tile: a reading that carries both the sign and the standing "bound" reads "a bound" once,
   as does one with the sign alone (what the peaks test sends).
2. A polarity reading at the head of a tile prints the word [AES17 6.2.8] reports it in, "non-inverting" or "inverting"
   [design errata E7], as the report and the API print it (dac.meas.aes17.reading_word), never 0° or 180°."""
import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

import html  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402

from test_gate_window import app, _native_dir  # noqa: E402,F401  (skips off macOS)
from test_dac_window_pages import window  # noqa: E402

from dac.meas import aes17 as A17  # noqa: E402


def _dac_tiles(app, res, page="thd"):
    """A DAC run's tiles as QA.tiles draws them on `page`: {tile key: [(figure, unit, sub-text), ...]}, unescaped."""
    c, ctl, tmp = app
    ex = html.unescape(window(tmp, "QA.S.results[" + json.dumps(page) + "] = { runId: 'r1', results: " + json.dumps(res) + " };"
                              " QA.S.server.view.page = " + json.dumps(page) + "; return QA.tiles(" + json.dumps(page) + ");",
                              ctl.state(), c.schema()))
    out = {}
    for key, body in re.findall(r'<div class="tile[^"]*" data-tile="([^"]+)">(.*?)(?=<div class="tile[ "]|$)', ex, re.S):
        out[key] = re.findall(r'<span class="tval[^"]*">(.*?)</span>(?:<span class="tunit">(.*?)</span>)?(?:<span class="tsub num">(.*?)</span>)?', body)
    return out


def _res(headline, readings, channels=None):
    return {"generic": "dac", "summary": "", "checks": [], "channels": channels or {"L": {}, "R": {}}, "graph": {"views": {}},
            "dac": {"route": "Audio device", "device": {"name": "A DAC"}, "format": "PCM 48 kHz 24-bit", "paths": [],
                    "headline": headline, "results": [{"procedure": "p", "readings": readings}],
                    "record": {}, "clock": {}, "sentence": ""}}


def _peaks(ch, standing):
    r = {"key": "peaksProducts:4", "label": "Products at odd multiples of a 4th of the rate, the change from the lower copy",
         "channel": ch, "value": -120.0, "unit": "dBc", "bound": "<", "notes": []}
    if standing:
        r["standing"] = {"word": "bound", "text": "under the noise"}
    return r


def test_a_bound_says_so_once_with_or_without_its_standing(app):
    """(The peaks test's products were a tile of their own beside the headline until 0.14.0; Out of band draws them in
    its peaks table, from its run's presentation.) Both channels' bound reads "<" once in its cell, with the sign alone
    or with the standing "bound" too, and what "<" means is said once, under the table."""
    from app import present as PR
    res = _res([], [_peaks("L", True), _peaks("R", False)])
    res["dac"]["results"][0]["procedure"] = "spectra.x12_peaks"
    t = next(x for x in PR.present("oob", {"results": res, "runId": "r1", "appVersion": "0.14.0"})["tables"] if x["id"] == "peaks")
    row = t["rows"][0]
    assert row[3:5] == ["< −120 dBc", "< −120 dBc"], row
    assert "a bound" not in " ".join(row) and "<: at most this" in t["note"] and t["note"].count("at most") == 1, t["note"]


@pytest.mark.parametrize("deg", [0.0, 180.0, -179.0, 3.0])
def test_a_polarity_reading_at_a_tile_s_head_prints_its_word(app, deg):
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device"})
    rs = [{"key": "polarityBurst", "label": "Polarity, by the burst", "channel": ch, "value": deg, "unit": "°", "notes": []}
          for ch in ("L", "R")]
    word = A17.reading_word(rs[0])
    assert word in ("non-inverting", "inverting")
    t = _dac_tiles(app, _res(["polarityBurst"], rs))
    rows = t["dac_polarityBurst"]
    assert [r[:2] for r in rows] == [(word, ""), (word, "")], rows


def test_a_polarity_figure_from_the_channels_alone_prints_its_word(app):
    """No Reading carried for a channel: the figure res.channels gives is still a polarity, so its word."""
    c, ctl, tmp = app
    c.set(dac={"source": "Audio device"})
    rs = [{"key": "polarityTwoTone", "label": "Polarity, by the two tones", "channel": "L", "value": 180.0, "unit": "°", "notes": []}]
    t = _dac_tiles(app, _res(["polarityTwoTone"], rs, {"L": {"polarityTwoTone": 180.0}, "R": {"polarityTwoTone": 0.0}}))
    rows = t["dac_polarityTwoTone"]
    assert [r[:2] for r in rows] == [("inverting", ""), ("non-inverting", "")], rows
