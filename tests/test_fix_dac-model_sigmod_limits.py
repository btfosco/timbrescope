"""[AES17 6.4.4]: "The output signal shall be full-wave rectified." The program works the rectifier band by band, to
first order in what is not the tone (dac.meas.aes17more.envelope): every reading says so in its notes, as the
method, since products of two components other than the tone and their shift of the rectifier's switching instants
are left out. And a band about an odd multiple of the tone that lies only partly within the capture's reach is read
as far as the reach goes, not skipped: here a capture at 156 kHz reaches 70.2 kHz, and a 1 % spur at seven times the
9998 Hz tone plus 100 Hz (70.086 kHz) is within it; an independent full-wave rectifier, run on the same record
sampled 64 times finer, gives the 100 Hz line the reading must match."""
import math

import numpy as np

from dac import signals
from dac.clock import coherent as C
from dac.meas import aes17more as M
from dac.model import Capture, ClockFit, GridRecord, Part, spec

from test_dac_aes17_more import _get, _inp, _native_dir  # noqa: F401

RATE = 48000
OVER = 64
FIRST_ORDER = "worked to first order in what is not the tone"


def _wave(t, f0, a, h, e):
    x = a * math.sqrt(2.0) * np.cos(2 * math.pi * f0 * t + 0.4)
    if e:
        x += e * a * math.sqrt(2.0) * np.cos(2 * math.pi * (h * f0 + 100.0) * t + 1.1)
    return x


def _part(fs, h, e):
    sig = signals.make(spec("sigmod", RATE))
    f0 = sig.lines[0].freq
    period = sig.period * fs // RATE
    t = np.arange(period) / fs
    x = _wave(t, f0, 0.5, h, e)
    g = GridRecord(fs=fs, left=x, right=x.copy(), period=period, periods=1,
                   fit=ClockFit.of(fs, RATE, source="unity"), start_t=0.0)
    cap = Capture(fs=fs, left=x, right=x.copy(), input_range=6, overloaded=False, spec=sig.spec, digest=sig.digest)
    return Part("sigmod", sig.spec, sig, cap, grid=g, split=C.split(g, sig)), f0, len(x) / fs


def _rectified_100hz_db(fs, f0, seconds, h, e):
    n = int(round(seconds * fs * OVER))
    t = np.arange(n) / (fs * OVER)
    y = np.abs(_wave(t, f0, 0.5, h, e))
    c = 2.0 * np.mean(y * np.exp(-2j * math.pi * 100.0 * t))
    return 20 * math.log10(abs(c) / math.sqrt(2.0) / 0.5)


def test_every_reading_says_the_rectifier_is_worked_to_first_order():
    p, _, _ = _part(192000, 3, 0.01)
    res = M.signal_mod_noise(_inp({"sigmod": p}, l1_dbfs=0.0))
    for ch in "LR":
        for r in [x for x in res.readings if x.key.startswith("sigModNoise") and x.channel == ch]:
            assert any(FIRST_ORDER in n for n in r.notes) and not any(FIRST_ORDER in d for d in r.departures), \
                (r.key, r.notes, r.departures)
            assert not r.named.startswith("AES17"), (r.key, r.named)


def test_a_band_partly_within_the_reach_is_read_to_the_reach():
    fs = 156000
    p, f0, secs = _part(fs, 7, 0.01)
    assert 7 * f0 - M.SIGMOD_ENVELOPE_HALF_HZ < M._reach(p) < 7 * f0 + M.SIGMOD_ENVELOPE_HALF_HZ
    want = _rectified_100hz_db(fs, f0, secs, 7, 0.01)
    assert abs(want - 20 * math.log10(2 * 0.01 / (7 * math.pi))) < 0.02, want
    res = M.signal_mod_noise(_inp({"sigmod": p}, l1_dbfs=0.0))
    for ch in "LR":
        got = _get(res, "sigModNoise:100", ch).value
        assert abs(got - want) < 0.1, (ch, got, want)
        assert any(d.startswith("AES17 6.4.4:") and "7 times the tone" in d and "70.2 kHz" in d
                   for d in _get(res, "sigModNoise", ch).departures)
    assert 7 in res.record["signalModNoise"]["L"]["oddMultiples"]
