"""A sweep "from 20 Hz to the upper band-edge" [AES17 6.2.3, 6.6.7; 3.3, 4.3] that stops short of a band-edge set
above what the DAC's rate lets the program play (dac.grid.AES17_TOP_SHARE of it) falls short of the clause, and the
check of its end says so [design errata E5], however small the shortfall: the slack at the ends is for tones moved
onto a co-prime bin, not for a top the program cannot play to."""
from types import SimpleNamespace

import pytest

from dac import grid as G
from dac.meas import dsd as D


@pytest.mark.parametrize("step", ("octave", "third"))
def test_a_sweep_short_of_the_band_edge_departs_at_96_khz(step):
    """At 96 kHz the tones stop at 0.49 of the rate, 47 040 Hz, under a 47.8 kHz band-edge."""
    edge = 47800.0
    played = G.aes17_sweep(step, edge, 96000)
    assert played[-1] == pytest.approx(47040.0)
    got = G.aes17_sweep_shortfalls(played, step, edge, 96000)
    assert any("ends at" in w and "47800 Hz" in w for w in got), got


@pytest.mark.parametrize("step", ("octave", "third"))
def test_a_sweep_to_the_band_edge_at_192_khz_meets_the_clause(step):
    edge = 47800.0
    played = G.aes17_sweep(step, edge, 192000)
    assert played[-1] == pytest.approx(edge)
    assert G.aes17_sweep_shortfalls(played, step, edge, 192000) == []


@pytest.mark.parametrize("step", ("octave", "third"))
def test_a_shortfall_inside_the_end_slack_set_by_the_rate_departs(step):
    """A 47.4 kHz band-edge at 96 kHz: the tones stop at 47 040 Hz, 0.76 % short, inside AES17_SWEEP_SLACK; the sweep
    still does not reach the band-edge."""
    edge = 47400.0
    played = G.aes17_sweep(step, edge, 96000)
    assert played[-1] == pytest.approx(47040.0)
    assert played[-1] >= edge * (1.0 - G.AES17_SWEEP_SLACK)
    got = G.aes17_sweep_shortfalls(played, step, edge, 96000)
    assert any("ends at" in w and "47400 Hz" in w and "0.49" in w for w in got), got


@pytest.mark.parametrize("bad", (0, -48000, 48000.0, "48000", True))
def test_a_complete_sweep_still_checks_the_rate(bad):
    played = G.aes17_sweep("octave", 20000.0, 48000)
    with pytest.raises(ValueError):
        G.aes17_sweep_shortfalls(played, "octave", 20000.0, bad)


def test_a_sweep_that_reaches_the_band_edge_meets_the_clause():
    for rate in (44100, 48000, 96000, 192000):
        assert G.aes17_sweep_shortfalls(G.aes17_sweep("octave", 20000.0, rate), "octave", 20000.0, rate) == []
        assert G.aes17_sweep_shortfalls(G.aes17_sweep("third", 20000.0, rate), "third", 20000.0, rate) == []


def test_dsd_s7_judges_its_sweep_against_the_band_edge_set(monkeypatch):
    """DSD64 is on the 44.1 kHz grid, so its tones stop at 0.49 of 44.1 kHz, 21 609 Hz: with a 30 kHz band-edge set, the
    sweep of [AES17 6.2.3] falls short of it, and S7 says so beside the capture's reach [design 10.3 S7, errata E5]."""
    part = SimpleNamespace(spec=SimpleNamespace(rate=2822400))
    inp = SimpleNamespace(parts={"dsd:f:1000": part}, part=lambda n: part, settings={"dac": {"bandEdge": 30000.0}})
    monkeypatch.setattr(D, "_reach", lambda p: 21000.0)
    freqs = G.aes17_sweep("octave", 30000.0, 44100)
    assert freqs[-1] == pytest.approx(21609.0)
    got = D._s7_departures(inp, freqs)
    assert any(w.startswith("by the method of AES17 6.2.3: ") and "ends at" in w and "30000 Hz" in w
               for w in got), got
