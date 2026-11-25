"""The worst case of [AES17 6.6.7] in place of its graph is over the tones read, each tone of the sweep counted as
read only when that tone itself was: a DAC at 96 kHz captured at 192 kHz (read to 86.4 kHz) puts the first image of
9,580 Hz at 86.42 kHz, past the reach, and that of 9,620 Hz at 86.38 kHz, within it. The two tones lie within 1 % of
each other, yet only one was read: the headline is over one of two tones and says so. Simulated DAC only."""
from dac.meas import aes17more as M
from dac.sim.dac import SimulatedDac

from test_dac_aes17_more import _inp, _native_dir, _part, _sig  # noqa: F401


def test_a_tone_close_to_one_read_is_not_counted_as_read():
    rate = 96000
    parts = {"t20": _part("t20", _sig("sine", rate=rate, freq=997.0, level=-20.0), SimulatedDac(), fs=192000)}
    for f in (9580, 9620):
        parts[f"image:{f}"] = _part(f"image:{f}", _sig("sine", rate=rate, freq=float(f), level=-20.0),
                                    SimulatedDac(), fs=192000)
    res = M.images(_inp(parts))
    for ch in "LR":
        assert res.reading("images:9580", ch).is_dash
        assert not res.reading("images:9620", ch).is_dash
        head = res.reading("images", ch)
        assert "the largest over 1 of 2 tones" in head.notes, head.notes
        assert any(d.startswith("AES17 6.6.7:") and "1 of the 2 tones" in d and "9580 Hz" in d.replace(",", "")
                   for d in head.departures), head.departures
