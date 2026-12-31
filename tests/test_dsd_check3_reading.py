"""Check 3's own decimator: above DSD256 the loops' noise at their zeros is under what the figures' decimator folds into
the band, so check 3 reads there with a deeper one. Up to DSD256, and in every other reading, nothing changes."""
import numpy as np
import pytest

from conftest import need_native, run_native_dir

from dac import spectra as S
from dac.dsd import checks as C
from dac.dsd import figures as F
from dac.dsd import profiles as P
from dac.dsd.modulate import modulate

NEW = sorted(P.DESIGNS_TO_MEASURE, key=lambda k: (k[1], k[0]))


@pytest.fixture
def native(monkeypatch):
    monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", run_native_dir())
    from dac import native as NA
    NA.reset()
    need_native("the compiled modulator loop")
    yield
    NA.reset()


def test_only_the_rates_above_dsd256_are_read_deeper():
    for rate in sorted({r for _, r in P.DESIGNS}):
        deep = C.multiple(rate) > 4
        assert C._check3_reject_db(rate) == (200.0 if deep else F.REJECT_DB), rate
    assert F.REJECT_DB == 150.0


def test_the_figures_decimator_is_what_it_was_and_the_deeper_one_does_what_it_says():
    for _, rate in NEW[::2]:
        fo = F.out_rate_for(rate, C.BAND_HZ[1])
        assert F.design(rate, fo) == F.design(rate, fo, None, F.REJECT_DB)
        f = np.concatenate([k * fo + np.linspace(-C.BAND_HZ[1], C.BAND_HZ[1], 101) for k in (1, 2, 3, 7, 64)])
        gain, lands = F.response_db(rate, fo, f, reject_db=C.CHECK3_REJECT_DB)
        assert np.all(lands <= C.BAND_HZ[1] + 1e-6) and gain.max() <= -C.CHECK3_REJECT_DB
        flat, _ = F.response_db(rate, fo, np.linspace(0.0, C.BAND_HZ[1], 201), reject_db=C.CHECK3_REJECT_DB)
        assert np.abs(flat).max() < F.PASS_FLAT_DB


@pytest.mark.parametrize("name,rate", NEW)
def test_what_folds_in_is_far_under_the_loops_own_noise_at_its_zeros(native, name, rate):
    """The same streams read as check 3 reads them and with a decimator deeper still: the difference is what folds."""
    p = P.to_measure(name, rate)
    runs, own, folds = 4, 0.0, 0.0
    for k in range(runs):
        r = modulate(C._tone(p, -60.0, C.CHECK3_PERIODS), p.loop, C._dither(p, 9000 + k))
        a, fo = C._decimated_record(r.bits, p, C.CHECK3_PERIODS, C._check3_reject_db(rate))
        y = F.decimate(r.bits, rate, int(fo), reject_db=260.0)
        n = len(a)
        stop = len(y) - F.edge_samples(rate, int(fo), reject_db=C._check3_reject_db(rate))    # the same stretch as `a`
        b = y[stop - n:stop]
        X = np.fft.rfft(b)
        X[::C.CHECK3_PERIODS] = 0.0                                     # the tone and its harmonics
        own = own + S.power_average(np.fft.irfft(X, n), fo, n, "blackmanharris", 0.0, detrend="none").pwr / runs
        sp = S.power_average(a - b, fo, n, "blackmanharris", 0.0, detrend="none")
        folds = folds + sp.pwr / runs
    k = np.arange(len(sp.f)) % C.CHECK3_PERIODS
    use = (sp.f >= C.BAND_HZ[0]) & (sp.f <= C.BAND_HZ[1]) & (k > 5) & (k < C.CHECK3_PERIODS - 5)
    worst = 10 * np.log10(np.max(folds[use] / own[use]))
    assert worst < -40.0, worst
