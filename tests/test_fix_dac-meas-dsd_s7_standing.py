"""S7's sweep is judged by the method of [AES17 6.2.3] ("from 20 Hz to the upper band-edge frequency in steps of no
more than one octave") on the points that stand as figures, each channel's, not on the tones played [design errata E5;
design 0, rule 3]: a dashed end point leaves the sweep short, and that is said; and again after the clock's gate.

- L's 20 Hz tone not found: L's readings say the sweep starts at 40 Hz; R's, whose 20 Hz stands, do not.
- L's top tone not found: L's readings say the sweep ends at the point under it.
- A reading dashed after the procedure (as the clock's gate does) is judged again by s7_sweep_departures.
- Control: with every point standing, the departures are those of the tones played, in the PCM family's words.

Parts and players are tests/test_dac_dsd_meas.py's; the compiled modulator is built in a temporary folder and the file
is skipped without a C compiler."""
import dataclasses
import importlib

import pytest

from dac import meas as MEAS
from dac import model as M
from dac.meas import dsd as D

_T = importlib.import_module("test_dac_dsd_meas")
native = _T.native                                   # the module's fixture
FREQS = (20, 40, 1000, 2000)
HEAD = "by the method of AES17 6.2.3: "


@pytest.fixture(scope="module")
def parts(native):
    pl = _T.Player(_T._dac())
    return {f"dsd:f:{f}": pl.part(f"dsd:f:{f}", _T._dsd("sine", -20.0, float(f))) for f in FREQS}


def _lose(monkeypatch, name, ch):
    tone = D._tone

    def fake(part, c):
        if part.name == name and c == ch:
            raise D._Dash("tone not found")
        return tone(part, c)
    monkeypatch.setattr(D, "_tone", fake)


def _sweep_words(r):
    return [d for d in r.departures if d.startswith(HEAD)]


def test_a_dashed_bottom_point_leaves_the_sweep_starting_higher(parts, monkeypatch):
    _lose(monkeypatch, "dsd:f:20", "L")
    res = MEAS.run("dsd.s7_response", _T._inp(parts))
    assert res.reading("response:20", "L").is_dash
    for f in (40, 1000, 2000):
        got = _sweep_words(res.reading(f"response:{f}", "L"))
        assert any("the sweep starts at 40 Hz, not 20 Hz" in d for d in got), got
        assert not any("starts at" in d for d in _sweep_words(res.reading(f"response:{f}", "R")))


def test_a_dashed_top_point_leaves_the_sweep_ending_lower(parts, monkeypatch):
    _lose(monkeypatch, "dsd:f:2000", "L")
    res = MEAS.run("dsd.s7_response", _T._inp(parts))
    left = _sweep_words(res.reading("response:40", "L"))
    right = _sweep_words(res.reading("response:40", "R"))
    assert any("the sweep ends at 1000 Hz" in d for d in left), left
    assert not any("the sweep ends at 2000 Hz" in d for d in left), left
    assert any("the sweep ends at 2000 Hz" in d for d in right), right


def test_a_point_dashed_after_the_procedure_is_judged_again(parts):
    res = MEAS.run("dsd.s7_response", _T._inp(parts))
    i = next(i for i, r in enumerate(res.readings) if r.key == "response:20" and r.channel == "L")
    res.readings[i] = M.dash("response:20", res.readings[i].label, "dB", "the clock's gate", channel="L")
    D.s7_sweep_departures(res)
    got = _sweep_words(res.reading("response:40", "L"))
    assert any("the sweep starts at 40 Hz, not 20 Hz" in d for d in got), got
    assert not any("starts at" in d for d in _sweep_words(res.reading("response:40", "R")))
    assert len(got) == len(set(got))                                 # each said once


def test_every_point_standing_keeps_the_departures_of_the_tones_played(parts):
    inp = _T._inp(parts)
    res = MEAS.run("dsd.s7_response", inp)
    want = D._s7_departures(inp, [float(f) for f in FREQS])
    for ch in ("L", "R"):
        for f in FREQS:
            r = res.reading(f"response:{f}", ch)
            assert list(r.departures) == want, (r.departures, want)
            assert r.named.endswith("with 0 dB SA-CD as reference"), r.named
    assert not any("DAC's rate" in d for d in want), want
    again = dataclasses.replace(res, readings=list(res.readings))
    D.s7_sweep_departures(again)
    assert again.readings == res.readings                             # judged again, nothing changes
