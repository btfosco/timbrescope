"""[design 10.3 S7; errata E5]: a DSD sweep stopped under the band-edge departs, and the departure says what stopped
it: the PCM family's rate the DSD renderer describes its tones on, not the DAC's rate (2.8224 MHz and up for DSD).
Simulated parts only."""
from types import SimpleNamespace

import pytest

from dac import grid as G
from dac.meas import dsd as D


def test_dsd64_with_a_24_khz_band_edge_names_the_pcm_family_not_the_dacs_rate(monkeypatch):
    part = SimpleNamespace(spec=SimpleNamespace(rate=2822400))
    inp = SimpleNamespace(parts={"dsd:f:1000": part}, part=lambda n: part, settings={"dac": {"bandEdge": 24000.0}})
    monkeypatch.setattr(D, "_reach", lambda p: 21000.0)
    freqs = G.aes17_sweep("octave", 24000.0, 44100)
    got = [w for w in D._s7_departures(inp, freqs) if w.startswith("by the method of AES17 6.2.3: ")]
    end = [w for w in got if "ends at" in w]
    assert end, got
    assert not any("DAC's rate" in w for w in got), got
    assert "0.49 of the PCM family's rate" in end[0] and "44.1 kHz" in end[0], end[0]
    assert "21.61 kHz" in end[0] or "21610 Hz" in end[0] or "21 610 Hz" in end[0], end[0]


def test_a_pcm_sweep_still_names_the_dacs_rate():
    """The PCM wording is the DAC's own rate, and stays so (dac.grid.aes17_sweep_shortfalls)."""
    played = G.aes17_sweep("octave", 47800.0, 96000)
    got = G.aes17_sweep_shortfalls(played, "octave", 47800.0, 96000)
    assert any("of the DAC's rate" in w for w in got), got
