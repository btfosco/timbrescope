"""A tone a small fraction of a bin off, through Hann [design F4/F5 4]: the leakage message takes the tone's frequency
as fitted, not as asked, so a tone 0.0005 bin off a bin is tested against its true distance in bins. Below 0.001 bin
the analysis takes the tone as on its bin and models no leakage, so what Hann leaks of it past THD+N's notch stays in
THD+N's residual; the message must say so. At 48 kHz and 8192 points, a tone at bin 171.0005 leaks about -98.9 dBc
past the notch (a direct sum of Hann's transform below), over a residual at -120 dBc."""
import math

import numpy as np
import pytest

from app import engine as E
from qa403 import measure as M

FS = 48000
N = 8192
K = 171
RESIDUAL_DBC = -120.0


def _spectrum(offset):
    j = np.arange(N)
    rng = np.random.default_rng(3)
    band = int(20000 / (FS / N)) - int(20 / (FS / N))
    # white noise whose Hann-windowed power, summed over the 20 Hz to 20 kHz bins, is RESIDUAL_DBC under the tone's
    sigma = math.sqrt(10 ** (RESIDUAL_DBC / 10) / band * N / 2 / 1.5)
    x = math.sqrt(2) * np.cos(2 * np.pi * (K + offset) * j / N) + rng.normal(0.0, sigma, N)
    return M.spectrum(x, FS, "hann")


def _thdn_flag(offset):
    sp = _spectrum(offset)
    r = M.analyse_tone_spectrum(sp, K * sp.bin_hz, 20.0, 20000.0)
    # as app.engine.analyse_thd reads it: THD+N's bins outside the notch as the reading took them, and the tone at
    # its fitted frequency
    f_fit = float(r.fund_hz)
    p_tone = 10 ** (r.fundamental_dbv / 10)
    out_b = np.flatnonzero((sp.f >= 20.0) & (sp.f <= 20000.0) & (np.abs(sp.f - r.notch_centre_hz) > r.notch_hz)
                           & (sp.f > 0))
    assert r.notch_centre_hz == pytest.approx(K * sp.bin_hz, rel=1e-12)      # the notch where the reading put it
    flags = E.leak_limited(sp, f_fit, p_tone, {"thdn": (out_b, E.floor_per_bin(sp, out_b))})
    return sp, r, out_b, flags


def _direct_leak_dbc(offset, bins):
    """Hann's leakage of a tone at K + offset into `bins` and their images, by direct sums of its transform
    [Heinzel 2002, appendix B], against the tone's power (its lobe's sum: N sum(w^2) / sum(w)^2 times the peak)."""
    w = M._applied("hann", N)[0]
    s1 = float(w.sum())
    t = K + offset
    lk = np.abs(M._dtft(w, bins - t) / s1) ** 2 + np.abs(M._dtft(w, bins + t) / s1) ** 2
    enbw = N * float(np.dot(w, w)) / s1 ** 2
    return 10 * math.log10(float(lk.sum()) / enbw)


def test_a_tone_0_0005_bin_off_carries_the_message():
    sp, r, out_b, flags = _thdn_flag(0.0005)
    leak = _direct_leak_dbc(0.0005, out_b.astype(float))
    assert leak == pytest.approx(-98.9, abs=0.3)
    assert r.fund_hz == pytest.approx((K + 0.0005) * sp.bin_hz, abs=1e-4 * sp.bin_hz)     # the frequency as fitted
    assert "thdn" in flags, flags
    assert flags["thdn"]["leakDbc"] == pytest.approx(leak, abs=0.5)
    # the reading stays as read: the leak is in it
    assert r.thdn_db == pytest.approx(10 * math.log10(10 ** (leak / 10) + 10 ** (RESIDUAL_DBC / 10)), abs=1.5)


def test_the_tone_on_its_bin_carries_none():
    sp, r, out_b, flags = _thdn_flag(0.0)
    assert r.fund_hz == pytest.approx(K * sp.bin_hz, abs=1e-5 * sp.bin_hz)
    assert flags == {}
    assert r.thdn_db == pytest.approx(RESIDUAL_DBC, abs=2.5)
