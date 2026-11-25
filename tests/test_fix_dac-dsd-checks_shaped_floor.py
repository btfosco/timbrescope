"""A harmonic is judged against the local shaped floor [design 5.5, "Every stream's own figures"]: at a zero of the
noise transfer function the floor under the harmonic is the shape's own there, not the median of its neighbours'
higher shape. The high-level DSD64 loop of the 48 kHz family has a zero at 18.1 kHz, under the 12th harmonic of
check 3's 1500 Hz tone, where the neighbours' median shape stands about 10 dB over the shape at the harmonic.

The record is made here, in the band, as noise shaped by the loop's |NTF|^2 (seeded) with a tone and a planted 12th
harmonic on their bins; the floor it should read is computed from the shape alone (the program's own test)."""
import numpy as np

from dac.dsd import checks as C
from dac.dsd import figures as F
from dac.dsd import ntf as N
from dac.dsd import profiles as P
from dac import spectra as S

KEY = ("high-level", 3072000)
PERIODS = C.CHECK3_PERIODS
H = 12


def _setup():
    p = P.profile(*KEY)
    fo = F.out_rate_for(p.rate, C.BAND_HZ[1])
    n = PERIODS * (C._tone_period(p) // (p.rate // fo))
    f = np.fft.rfftfreq(n, 1.0 / fo)

    def shape(ff):
        return np.abs(N.ntf_of(p.loop, ff, p.rate)) ** 2

    amp = np.sqrt(shape(f)) * 1e-2 * n             # the noise's spectrum, before its random phase and size
    amp[0] = 0.0
    # what each bin's power is on average: the exact spectrum of the record with that spectrum's sizes, no randomness
    mean_pwr = S.exact(np.fft.irfft(amp, n), fo).pwr
    nh, _ = C._band_count(p, PERIODS)
    thr = C.seen_ratio(1.0, nh)
    return p, fo, n, shape, amp, mean_pwr, thr, nh


def _record(n, amp, tone_pwr, harmonic_pwr):
    rng = np.random.default_rng(11)
    X = amp * (rng.standard_normal(amp.size) + 1j * rng.standard_normal(amp.size)) / np.sqrt(2.0)
    X[np.arange(amp.size) % PERIODS == 0] = 0.0      # the harmonics' bins carry only what is planted
    one = S.exact(np.fft.irfft(np.where(np.arange(amp.size) == PERIODS, 1.0, 0.0), n), 1.0).pwr[PERIODS]
    X[PERIODS] = np.sqrt(tone_pwr / one)
    X[H * PERIODS] = np.sqrt(harmonic_pwr / one)
    return np.fft.irfft(X, n)


def test_the_shaped_floor_under_a_harmonic_at_a_zero_is_the_shape_there():
    p, fo, n, shape, amp, mean_pwr, thr, nh = _setup()
    kb = H * PERIODS
    true_floor = float(mean_pwr[kb])
    k = np.arange(kb - C.FLOOR_BINS, kb + C.FLOOR_BINS + 1)
    k = k[k != kb]
    # the neighbours' shape over the harmonic's own: the old estimator's excess (about 10 dB)
    assert 10.0 * np.log10(np.median(mean_pwr[k]) / true_floor) > 8.0
    # a harmonic midway (in dB) between the threshold over the true floor and over the neighbours' median
    planted = thr * true_floor * np.sqrt(np.median(mean_pwr[k]) / true_floor)
    rec = _record(n, amp, 1e-4, planted)
    ib = C._in_band(rec, fo, PERIODS, nh, shape=shape)
    h12 = next(h for h in ib["harmonics"] if h["h"] == H)
    assert h12["seen"], h12
    assert abs(h12["dbSacd"] - F.db_sacd(planted)) < 1e-6
    # and with no harmonic there, the bound is the threshold over the shaped floor
    rec = _record(n, amp, 1e-4, 0.0)
    ib = C._in_band(rec, fo, PERIODS, nh, shape=shape)
    h12 = next(h for h in ib["harmonics"] if h["h"] == H)
    assert not h12["seen"]
    assert abs(h12["boundDbSacd"] - F.db_sacd(thr * true_floor)) < 1.5, (h12, F.db_sacd(thr * true_floor))
