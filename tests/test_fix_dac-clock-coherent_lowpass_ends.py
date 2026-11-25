"""[AES17 5.2.5]: the standard low-pass is flat within ±0.1 dB from 20 Hz to the band-edge, both ends included.

- On a short record the remainder's blocks were so short (8192 samples at 192 kHz for 0.25 s, 23.4 Hz bins) that a
  20 Hz line's main lobe ran into the DC cell, which the sum leaves out: a 1 V RMS 20 Hz line read about 1.25 dB low.
- A tone moved a hair past the band-edge ([AES17 5.1.4] allows 0.05 %) is added whole to a band meant to hold it; on a
  period-average split the band sum had already counted part of its bin, so the line was counted up to one and a half
  times.
Simulated signals only."""
import math
from types import SimpleNamespace

import numpy as np
import pytest

from dac import filters as F
from dac.clock import coherent as C
from dac.meas import aes17 as A
from dac.model import Line, LineFit, Split


def _db(x):
    return 10.0 * math.log10(x)


def _split(x, where, lines=()):
    z = np.zeros(len(x))
    coh = {"L": x if where == "coherent" else z, "R": z}
    rem = {"L": x if where == "remainder" else z, "R": z}
    return Split(method="period-average", lines={"L": list(lines), "R": []}, coherent=coh, remainder=rem)


def _sine(f, n, fs, phase=0.3, rms=1.0):
    t = np.arange(n) / fs
    return rms * math.sqrt(2.0) * np.sin(2.0 * np.pi * f * t + phase)


@pytest.mark.parametrize("fs,seconds", [(192000, 0.25), (192000, 0.5), (96000, 0.25), (48000, 0.25)])
@pytest.mark.parametrize("phase", [0.0, 0.3, 1.2])
def test_a_20_hz_line_reads_whole_on_a_short_record(fs, seconds, phase):
    n = int(fs * seconds)
    g = C.band_sum(_split(_sine(20.0, n, fs, phase), "remainder"), "L", F.LOWPASS_LO_HZ, F.LOWPASS_EDGE_HZ, fs=fs,
                   lowpass=True)
    assert abs(_db(g)) <= F.LOWPASS_FLAT_DB, (fs, seconds, phase, _db(g))


def test_a_long_record_keeps_its_block():
    # a record long enough for the 20 Hz end already: the block it is read with is the same as before
    assert C.remainder_block(384000, 192000.0, lo=F.LOWPASS_LO_HZ) == C.remainder_block(384000, 192000.0)


def test_a_tone_a_hair_past_the_edge_is_counted_once_on_a_period_average_split():
    fs, n = 192000, 45000                         # 4.27 Hz bins: 20 kHz falls between two
    b = fs / n
    k = int(math.ceil(F.LOWPASS_EDGE_HZ / b))
    f0 = k * b                                    # the first bin above the edge, within 0.05 % of it
    assert F.LOWPASS_EDGE_HZ < f0 <= F.LOWPASS_EDGE_HZ * (1.0 + A.FREQ_TOL)
    x = _sine(f0, n, fs)
    lf = LineFit(line=Line(freq=f0, cycles=k, amp=0.5, phase=0.0, channel="L"), amp_v=math.sqrt(2.0), phase=0.3)
    part = SimpleNamespace(split=_split(x, "coherent", [lf]), grid=SimpleNamespace(fs=fs))
    for lowpass in (True, False):
        got = A._bsum_tone(part, "L", F.LOWPASS_LO_HZ, F.LOWPASS_EDGE_HZ, f0, lowpass=lowpass)
        assert abs(_db(got)) <= F.LOWPASS_FLAT_DB, (lowpass, _db(got))
