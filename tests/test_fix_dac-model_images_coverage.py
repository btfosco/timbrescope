"""The worst case of [AES17 6.6.7] in place of its graph is over the tones read: a DAC at 96 kHz captured at 192 kHz
puts the 8 kHz tone's first image at 88 kHz, past the 86.4 kHz the capture is read to, and the 10 kHz tone's at
86 kHz, read. The headline is then the largest over one of two tones, and says the whole sweep's worst case is not
known."""
from dac.meas import aes17more as M
from dac.sim.dac import SimulatedDac

from test_dac_aes17_more import _inp, _native_dir, _part, _sig  # noqa: F401


def test_the_largest_is_over_the_tones_read_and_says_the_sweep_is_incomplete():
    rate = 96000
    parts = {"t20": _part("t20", _sig("sine", rate=rate, freq=997.0, level=-20.0), SimulatedDac(), fs=192000)}
    for f in (8000, 10000):
        parts[f"image:{f}"] = _part(f"image:{f}", _sig("sine", rate=rate, freq=float(f), level=-20.0),
                                    SimulatedDac(), fs=192000)
    res = M.images(_inp(parts))
    for ch in "LR":
        assert res.reading("images:8000", ch).is_dash
        assert not res.reading("images:10000", ch).is_dash
        head = res.reading("images", ch)
        assert not head.is_dash and head.value == res.reading("images:10000", ch).value
        assert "the largest over 1 of 2 tones" in head.notes, head.notes
        assert not any("the largest over 2 tones" in n for n in head.notes), head.notes
        assert any(d.startswith("AES17 6.6.7:") and "1 of the 2 tones" in d and "not the whole sweep" in d
                   for d in head.departures), head.departures
