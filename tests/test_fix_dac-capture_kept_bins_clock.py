"""[design 8.3, 4.4]: a period average gives back to the remainder the bins near the mains and the USB frame rates as
they lie on the grid's clock (dac.clock.coherent.mains_bins with the grid's fit). The bins spectra reports as given
back (kept_bins: the readings' split, their note and the transfer reading) must be those same bins, not the nominal
ones. Planted: +1000 ppm, which moves the 8 kHz USB line onto bin 169 of the period."""
import math
import types

import numpy as np

from dac.clock import coherent as C
from dac.meas import spectra as X
from dac.model import ClockFit, GridRecord, Line, Part

RATE, G, UP = 48000, 192000, 4
PERIOD, PERIODS, PPM = 1015, 66, 1000.0   # a bin every 47.29 Hz; 8 kHz at +1000 ppm lies on bin 169 (7 992.0 Hz)


def period_record(sent_bin_r):
    """66 periods on the grid at +1000 ppm: on L a tone on bin 10, on R one on sent_bin_r; on both, analyzer side,
    1 mV of the 8 kHz USB frame-rate line."""
    fit = ClockFit.of(G, RATE, ppm=PPM, source="planted")
    pg = PERIOD * UP
    n = pg * PERIODS
    t_dac = np.arange(n) / G
    s = fit.capture_frame(t_dac) / fit.fs_capture
    usb = 1e-3 * np.cos(2.0 * math.pi * ((8000.0 * s) % 1.0) + 0.7)
    f10, fr = 10 * G / pg, sent_bin_r * G / pg
    left = 0.1 * np.cos(2.0 * math.pi * ((f10 * t_dac) % 1.0)) + usb
    right = 1e-3 * np.cos(2.0 * math.pi * ((fr * t_dac) % 1.0) + 0.3) + usb
    g = GridRecord(fs=G, left=left, right=right, period=pg, periods=PERIODS, fit=fit, start_t=0.0)
    sent = [Line(freq=f10, cycles=10, amp=0.1, phase=0.0, channel="L", role="tone"),
            Line(freq=fr, cycles=sent_bin_r, amp=1e-3, phase=0.3, channel="R", role="tone")]
    return g, sent, pg


def _part():
    g, sent, pg = period_record(10)
    sp = C.split(g, None, lines=sent, method="period-average")
    cap = types.SimpleNamespace(meta={}, input_range=0, fs=g.fs)
    return Part(name="t", spec=None, sent=types.SimpleNamespace(lines=sent), capture=cap, grid=g, split=sp), pg


def _given_back(part, ch):
    g = int(part.grid.period)
    x = np.asarray(part.grid.left if ch == "L" else part.grid.right, dtype=float)
    plain = np.abs(np.fft.rfft(C.period_average(x, g)))
    coh = np.abs(np.fft.rfft(part.split.coherent[ch][:g]))
    return set(np.nonzero((coh < 1e-9 * plain.max()) & (plain > 1e-9 * plain.max()))[0].tolist())


def test_kept_bins_follow_the_fitted_clock_as_the_split_does():
    part, _ = _part()
    for ch in "LR":
        kept = set(X.kept_bins(part, ch).tolist())
        assert 169 in _given_back(part, ch)
        assert 169 in kept, sorted(kept)
        assert kept == set(C.mains_bins(int(part.grid.period), part.grid.fs, len(part.split.remainder[ch]),
                                        keep=X._signal_bins(part, ch), clock=part.grid.fit,
                                        start_t=part.grid.start_t).tolist())
