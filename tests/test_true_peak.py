"""True (inter-sample) peak (Cabot, Fundamentals of Modern Audio Measurement): a sampled waveform's own peak lies between
its samples, and the largest sample reads low, by up to 3 dB for a tone at a quarter of the sample rate."""
import math

import numpy as np
import pytest

from app import engine as E
from qa403 import measure as M

FS = 48000


def test_a_tone_at_a_quarter_of_the_rate_sampled_off_its_crests_reads_its_true_peak():
    t = np.arange(8192) / FS
    x = np.sin(2 * np.pi * 12000 * t + math.pi / 4)              # every sample at +/-0.707: 3 dB under the crest
    assert np.max(np.abs(x)) == pytest.approx(math.sqrt(0.5), abs=1e-9)
    assert M.true_peak(x)[0] == pytest.approx(1.0, abs=2e-4)
    for f in (997.0, 6123.4, 17777.7):
        y = 0.3 * np.sin(2 * np.pi * f * np.arange(16384) / FS + 0.7)
        assert M.true_peak(y)[0] == pytest.approx(0.3, abs=0.3 * 3e-4) and M.true_peak(y)[0] >= np.max(np.abs(y))


def test_the_wideband_reading_and_its_crest_factor_use_the_true_peak():
    t = np.arange(8192) / FS
    w = E._wideband(0.5 * np.sin(2 * np.pi * 12000 * t + math.pi / 4))
    assert w["peakV"] == pytest.approx(0.5, abs=2e-4) and w["samplePeakV"] == pytest.approx(0.5 * math.sqrt(0.5), abs=1e-5)
    assert w["crest"] == pytest.approx(3.01, abs=0.01)            # a sine's, as it should: 0 dB taken from the samples


def test_a_pops_true_peak():
    from app import pop
    x = np.zeros(48000)
    t = np.arange(48) / FS
    x[20000:20048] = 0.8 * np.sin(2 * np.pi * 12000 * t + math.pi / 4) * np.hanning(48)
    ch = pop._channel(x, FS, 0.0)
    assert abs(ch["truePeakV"]) > abs(ch["peakV"]) * 1.2 and abs(ch["truePeakV"]) <= 0.8 and ch["peakV"] == pytest.approx(np.max(np.abs(x)) * np.sign(ch["peakV"]))
