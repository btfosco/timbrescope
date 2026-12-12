"""[AES17 6.4.4; design 7.3, 8.3]: the rectified envelope is a record of noise and of modulation in no step with the
grid, so its spectrum is taken through a window, power-normalised, and not as an exact period: a modulation that does
not fit the record a whole number of times stays in its own third octave and does not leak into its neighbours.

1 % AM at 73 Hz on the 9998 Hz tone, on a record of 73 cycles (1 s) and of 109.5 (1.5 s). The rectifier leaves a
73 Hz line of RMS (2 / pi) A m / sqrt(2) against the tone's A / sqrt(2): 20 log10(2 m / pi) re the tone, all of it in
the 80 Hz band (70.8 to 89.1 Hz). What reaches the 63 Hz band (56.2 to 70.8 Hz) is computed here independently: the
same line through a Hann window of the record's length, its power-normalised spectrum summed over the band's cells."""
import math
import os

import numpy as np
import pytest

from dac import signals
from dac.clock import coherent as C
from dac.meas import aes17more as M
from dac.model import Capture, ClockFit, GridRecord, MeasInput, Part, spec
from conftest import run_native_dir  # noqa: E402

RATE = 48000
M_AM, F_AM = 0.01, 73.0


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


def _band_db_hann(x, fs, lo, hi):
    """The power in [lo, hi] of x through a Hann window, power-normalised (Parseval), each cell's share of the band
    taken: numpy alone."""
    n = len(x)
    w = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / n)
    X = np.fft.rfft(x * w)
    p = np.abs(X) ** 2 / (n * n * np.mean(w * w))
    p[1:-1] *= 2.0
    f = np.arange(len(p)) * fs / n
    b = fs / n
    share = np.clip(np.minimum(f + b / 2, hi) - np.maximum(f - b / 2, lo), 0.0, None) / b
    return 10 * math.log10(max(float(np.sum(share * p)), 1e-300))


@pytest.mark.parametrize("periods", [2, 3])         # 73 and 109.5 cycles of the modulation
def test_an_asynchronous_modulation_stays_in_its_own_third_octave(periods):
    sig = signals.make(spec("sigmod", RATE))
    n = periods * sig.period
    t = np.arange(n) / RATE
    f0, a = sig.lines[0].freq, 2.0 * math.sqrt(2) * sig.lines[0].amp
    x = a * (1.0 + M_AM * np.cos(2 * math.pi * F_AM * t)) * np.cos(2 * math.pi * f0 * t + sig.lines[0].phase)
    g = GridRecord(fs=RATE, left=x, right=x.copy(), period=sig.period, periods=periods,
                   fit=ClockFit.of(RATE, RATE, source="unity"), start_t=0.0)
    cap = Capture(fs=RATE, left=x, right=x, input_range=6, overloaded=False, spec=sig.spec, digest=sig.digest)
    p = Part("sigmod", sig.spec, sig, cap, grid=g, split=C.split(g, sig))
    res = M.signal_mod_noise(MeasInput(parts={"sigmod": p}, settings={"dac": {"bandEdge": 20000.0}}))
    # the 63 and 80 Hz bands on IEC 61260-1's base-10 grid: centres 1000 x 10^(k / 10), edges 10^(+-1/20) about them
    c63, c80 = 1000 * 10 ** (-12 / 10), 1000 * 10 ** (-11 / 10)
    line = (2 / math.pi) * a * M_AM * np.cos(2 * math.pi * F_AM * t)       # the rectifier's 73 Hz line
    ref_db = 10 * math.log10(a * a / 2)
    want63 = _band_db_hann(line, RATE, c63 / 10 ** 0.05, c63 * 10 ** 0.05) - ref_db
    want80 = 20 * math.log10(2 * M_AM / math.pi)
    for ch in "LR":
        got80 = res.reading("sigModNoise:80", ch).value
        got63 = res.reading("sigModNoise:63", ch).value
        assert abs(got80 - want80) < 0.02, (periods, got80, want80)
        # the leakage into the neighbour is the window's, not a rectangular record's (-60 dB at 1.5 s)
        # (on a whole number of cycles both are nothing but rounding)
        assert got63 < -80.0, (periods, got63)
        assert (got63 < -150.0 if want63 < -150.0 else abs(got63 - want63) < 1.0), (periods, got63, want63)
