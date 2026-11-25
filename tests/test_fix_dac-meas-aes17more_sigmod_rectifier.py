"""[AES17 6.4.4]: "The output signal shall be full-wave rectified." The rectifier sees the whole output, not only the
band about the tone: a spur by an odd multiple of the tone beats with the rectifier's own switching and leaves a line
in the bands of 50 to 500 Hz. Here a 9998 Hz carrier carries a 1 % spur at three times it plus 100 Hz; an independent
full-wave rectifier, run here on the same record sampled 64 times finer, gives the 100 Hz line the reading must
match. A carrier alone, the control, shows nothing in the bands."""
import math

import numpy as np

from dac import signals
from dac.clock import coherent as C
from dac.meas import aes17more as M
from dac.model import Capture, ClockFit, GridRecord, Part, spec

from test_dac_aes17_more import _get, _inp, _native_dir, _readable  # noqa: F401

FS = 192000          # a 48 kHz DAC's grid at 192 kHz capture: its reach (86.4 kHz) holds three times the tone
RATE = 48000
OVER = 64            # the independent rectifier's oversampling


def _wave(t, f0, a, spur):
    x = a * math.sqrt(2.0) * np.cos(2 * math.pi * f0 * t + 0.4)
    if spur:
        x += 0.01 * a * math.sqrt(2.0) * np.cos(2 * math.pi * (3 * f0 + 100.0) * t + 1.1)
    return x


def _part(spur):
    sig = signals.make(spec("sigmod", RATE))
    f0 = sig.lines[0].freq
    period = sig.period * FS // RATE
    t = np.arange(period) / FS
    x = _wave(t, f0, 0.5, spur)
    g = GridRecord(fs=FS, left=x, right=x.copy(), period=period, periods=1,
                   fit=ClockFit.of(FS, RATE, source="unity"), start_t=0.0)
    cap = Capture(fs=FS, left=x, right=x.copy(), input_range=6, overloaded=False, spec=sig.spec, digest=sig.digest)
    return Part("sigmod", sig.spec, sig, cap, grid=g, split=C.split(g, sig)), f0, len(x) / FS


def _rectified_100hz_db(f0, seconds):
    """The 100 Hz line of |x|, dB re the carrier's RMS: a direct full-wave rectifier on a record sampled OVER times
    finer than the grid (its own harmonics fold back far under the line at that rate)."""
    n = int(round(seconds * FS * OVER))
    t = np.arange(n) / (FS * OVER)
    y = np.abs(_wave(t, f0, 0.5, True))
    c = 2.0 * np.mean(y * np.exp(-2j * math.pi * 100.0 * t))       # the line's peak
    return 20 * math.log10(abs(c) / math.sqrt(2.0) / 0.5)


def test_a_spur_at_an_odd_multiple_of_the_tone_reads_as_the_full_wave_rectifier_gives_it():
    p, f0, secs = _part(True)
    want = _rectified_100hz_db(f0, secs)
    # to first order 20 log10(2 e / (3 pi)) for a spur e by the third multiple, -53.47 dB at 1 %, a textbook result
    assert abs(want - 20 * math.log10(2 * 0.01 / (3 * math.pi))) < 0.02, want
    res = M.signal_mod_noise(_inp({"sigmod": p}, l1_dbfs=0.0))
    _readable(res)
    for ch in "LR":
        got = _get(res, "sigModNoise:100", ch).value
        assert abs(got - want) < 0.1, (ch, got, want)
        assert _get(res, "sigModNoise", ch).value == got


def test_a_carrier_alone_shows_nothing_in_the_bands():
    p, _, _ = _part(False)
    res = M.signal_mod_noise(_inp({"sigmod": p}, l1_dbfs=0.0))
    _readable(res)
    for ch in "LR":
        bands = [r for r in res.readings if r.key.startswith("sigModNoise:") and r.channel == ch]
        assert len(bands) == 11 and all(r.value < -120.0 for r in bands), [(r.key, r.value) for r in bands]
