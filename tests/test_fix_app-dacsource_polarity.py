"""[AES17 6.2.8 b]: the polarity is read from the asymmetrical signal's single peak. A 997 Hz sine alone is symmetrical:
its inversion is itself half a cycle later, so it cannot tell the polarity whatever its delay. With the 1 994 Hz tone
gone from the output, the reading must be "cannot tell", never a sign. The intact signal and the burst still read.
Simulated DAC only."""
import math

import numpy as np
import pytest

from dac import meas

from tests.test_dac_aes17 import _inp, _native_dir, _pol_parts  # noqa: F401  (the fixture builds in a temp folder)


def _only_997(part, delay_frac):
    """The two-tone part with its coherent output replaced by the 997 Hz tone alone, at the fitted amplitude and the
    given extra delay (a fraction of the 997 Hz cycle)."""
    fs = part.grid.fs
    for ch in ("L", "R"):
        coh = part.split.coherent[ch]
        t = np.arange(len(coh)) / fs
        f0 = min((lf for lf in part.split.lines[ch]), key=lambda lf: abs(lf.line.freq - 997.0))
        amp = float(f0.amp_v)
        part.split.coherent[ch] = amp * np.sin(2 * math.pi * f0.line.freq * t + f0.phase
                                               - 2 * math.pi * delay_frac)
    return part


@pytest.mark.parametrize("delay_frac", [0.0, 0.13, 0.25, 0.5, 0.71])
def test_a_symmetrical_sine_cannot_tell_the_polarity(delay_frac):
    parts = _pol_parts()
    parts["pol:two-tone"] = _only_997(parts["pol:two-tone"], delay_frac)
    res = meas.run("aes17.polarity", _inp(parts))
    for ch in ("L", "R"):
        r = res.reading("polarityTwoTone", ch)
        assert r.is_dash and "cannot tell" in r.reason, (delay_frac, ch, r)
    assert res.record["polarity"] == {"L": "non-inverting", "R": "non-inverting"}   # from the burst alone


def test_the_intact_two_tone_and_the_burst_still_read():
    res = meas.run("aes17.polarity", _inp(_pol_parts()))
    for ch in ("L", "R"):
        assert not res.reading("polarityTwoTone", ch).is_dash
        assert not res.reading("polarityBurst", ch).is_dash
    assert res.record["polarity"] == {"L": "non-inverting", "R": "non-inverting"}
