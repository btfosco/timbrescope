"""What the window says beside its figures, held against the run it shows: units, references, the band a sweep covered,
the settings a run was made with. Drawn by the window's own code run outside the window (see test_window_js)."""
import html
import json
import re

import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

from app import readings as RD  # noqa: E402
from qa403.dut import HighPass  # noqa: E402
from qa403.fake import FakeAnalyzer  # noqa: E402
from test_window_js import app, run  # noqa: E402,F401  (the demo server and the window's scripts, as the window tests have them)

LOOP = {"IN L": "OUT L±", "IN R": "OUT R±"}


def bench(c, ctl, **fake):
    """A device project on a simulated analyzer built as asked, connected, its hookup confirmed."""
    if fake:
        ctl.fake_factory = (lambda: FakeAnalyzer(**fake))
    c.new_project("Words", dut="device", device="A device")
    c.connect(demo=True)
    c.set(analyzer={"settle": 0.1})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")


def tiles(tmp, c, ctl, page, res, ui=None, pre=""):
    """A page's tiles as (title, [row texts], foot)."""
    h = run(tmp, c, ctl, pre + "QA.S.server.view.page = " + json.dumps(page) + "; QA.S.results[" + json.dumps(page) + "] = " + json.dumps(res)
            + "; return QA.tiles(" + json.dumps(page) + ");", ui)
    out = {}
    for t in re.split(r'<div class="tile[^"]*" data-tile=', h)[1:]:
        title = html.unescape(re.search(r'<div class="tile-head"><span>(.*?)</span>', t).group(1))
        rows = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", r)).replace(" ", " ")).strip()
                for r in re.findall(r'<div class="trow[^"]*">(.*?)</div>', t, re.S)]
        foot = re.search(r'<div class="tfoot">(.*?)</div>', t)
        out[title] = (rows, html.unescape(foot.group(1)) if foot else "")
    return out


def test_dbr_against_the_left_level_reads_the_left_channel_at_0_dbr_whatever_external_gain(app):
    """window-2: 0 dBr is the left channel's tone as measured; with External gain the reference was the raw level and the
    gain was taken off again, so the left channel read -20 dBr against itself."""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP)
    c.run("thd", wait=True)
    c.set(thd={"units": "dBr", "dbrRef": "Left level", "extGain": 20})
    r = c.results("thd")
    t = tiles(tmp, c, ctl, "thd", r)
    assert t["Level"][0][0].startswith("L 0.000 dBr"), t["Level"]
    off = run(tmp, c, ctl, "return [QA.unitOff({units: 'dBr', dbrRef: 'Left level', extGain: 20}, {channels: {L: {level: 3}}}, 'thd'),"
                           " QA.unitOff({units: 'dBr', dbrRef: 'Typed', dbrVal: 3, extGain: 20}, {channels: {L: {level: 3}}}, 'thd')];")
    assert off == [-3, -23]                              # a typed reference keeps what it did


def test_a_sweep_short_of_the_band_names_the_span_it_covered_and_no_group_delay_reads_0_ms(app):
    """window-6: 'Flat within ±0.222 dB, 20 Hz – 20 kHz' from a 200 Hz – 10 kHz sweep of a device 8.6 dB down at 20 Hz.
    window-3: with no reading at 20 Hz the group delay tile read 0.000 ms (null / 1000 is 0)."""
    c, ctl, tmp = app
    bench(c, ctl, wiring=LOOP, dut_hp=HighPass(50.0))
    c.set(fr={"start": 200.0, "stop": 10000.0})
    c.run("fr", wait=True)
    r = c.results("fr")
    R = r["results"]
    lo, hi = R["flatBand"]
    assert [lo, hi] == [200.0, 10000.0]
    assert "20 Hz – 20 kHz" not in R["summary"] and R["summary"].endswith("200 Hz – 10 kHz")
    assert "20 Hz – 20 kHz" not in r["headline"]["text"]
    assert R["channels"]["L"]["gd20us"] is None
    t = tiles(tmp, c, ctl, "fr", r)
    assert not t["Flatness"][1].startswith("20 Hz") and " kHz, on the curve" in t["Flatness"][1], t["Flatness"]
    assert "20 Hz – 20 kHz" not in t["Phase between the channels"][1]
    gd = t["Group delay at 20 Hz"][0]
    assert all("0.000" not in x and "—" in x and "the sweep is read from 213.1 Hz" in x for x in gd), gd
    labels = [row[0] for row in RD.readings_rows("fr", R)]
    assert any(x.startswith("  largest across") for x in labels) and not any("20 Hz – 20 kHz" in x for x in labels)
    # the whole band swept: named as the band, and the group delay read (about 2.74 ms for a 50 Hz first-order high-pass)
    c.set(fr={"start": 10.0, "stop": 23000.0})
    c.run("fr", wait=True)
    r = c.results("fr")
    R = r["results"]
    assert R["flatBand"] == [20.0, 20000.0] and R["summary"].endswith("20 Hz – 20 kHz")
    t = tiles(tmp, c, ctl, "fr", r)
    assert t["Flatness"][1].startswith("20 Hz – 20 kHz") and t["Group delay at 20 Hz"][0][0].startswith("L 2.7")
