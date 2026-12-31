"""The decimator of checks 3 and 5: above DSD256 the loops' noise at their zeros is under what the figures' decimator
folds into the band, so these two read there with a deeper one. Up to DSD256, and in every other reading, nothing
changes."""
import numpy as np
import pytest

from conftest import need_native, run_native_dir

from dac import spectra as S
from dac.dsd import checks as C
from dac.dsd import figures as F
from dac.dsd import profiles as P
from dac.dsd.modulate import modulate

# the loops above DSD256, waiting for their tables or measured
NEW = sorted((k for k in {**P.DESIGNS_TO_MEASURE, **P.DESIGNS} if C.multiple(k[1]) > 4), key=lambda k: (k[1], k[0]))


@pytest.fixture
def native(monkeypatch):
    monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", run_native_dir())
    from dac import native as NA
    NA.reset()
    need_native("the compiled modulator loop")
    yield
    NA.reset()


def test_only_the_rates_above_dsd256_are_read_deeper():
    for rate in sorted({r for _, r in [*P.DESIGNS, *NEW]}):
        deep = C.multiple(rate) > 4
        assert C._check3_reject_db(rate) == (200.0 if deep else F.REJECT_DB), rate
    assert F.REJECT_DB == 150.0


def test_the_figures_decimator_is_what_it_was_and_the_deeper_one_does_what_it_says():
    """Over the whole pass band, and over every band of the stream that folds into it."""
    assert NEW
    for rate in sorted({r for _, r in NEW}):
        fo, top = F.out_rate_for(rate, C.BAND_HZ[1]), C.BAND_HZ[1]
        assert F.design(rate, fo) == F.design(rate, fo, None, F.REJECT_DB)
        bands = np.arange(1, rate // (2 * fo) + 1)
        assert bands[-1] * fo * 2 == rate                               # (to half the rate, where the last one ends)
        f = (bands[:, None] * fo + np.linspace(-top, top, 201)).ravel()
        f = f[f <= rate / 2]
        for reject in (F.REJECT_DB, C.CHECK3_REJECT_DB):
            gain, lands = F.response_db(rate, fo, f, reject_db=reject)
            assert np.all(lands <= top + 1e-6) and gain.max() <= -reject, (rate, reject)
            flat, stays = F.response_db(rate, fo, np.linspace(0.0, top, 4001), reject_db=reject)
            assert np.abs(flat).max() < F.PASS_FLAT_DB and stays.max() == top


def _settled(bits, rate, fo, n, *reject):
    """The last n samples of a stream decimated by each of the readings, on one stretch: clear of the longest filters'
    start and end, so what differs is what each lets in and never a filter still filling."""
    e = max(F.edge_samples(rate, fo, reject_db=r) for r in reject)
    out = []
    for r in reject:
        y = F.decimate(bits, rate, fo, reject_db=r)
        assert len(y) - e - n >= e
        out.append(y[len(y) - e - n:len(y) - e])
    return out


@pytest.mark.parametrize("name,rate", NEW)
def test_what_folds_in_is_far_under_the_loops_own_noise_at_its_zeros(native, name, rate):
    """The same streams read as check 3 reads them and with a decimator deeper still: the difference is what folds."""
    p = P.to_measure(name, rate)
    runs, own, folds, fo = 4, 0.0, 0.0, F.out_rate_for(rate, C.BAND_HZ[1])
    n = C.CHECK3_PERIODS * C._tone_period(p) // (rate // fo)
    for k in range(runs):
        r = modulate(C._tone(p, -60.0, C.CHECK3_PERIODS), p.loop, C._dither(p, 9000 + k))
        a, b = _settled(r.bits, rate, fo, n, C._check3_reject_db(rate), 260.0)
        X = np.fft.rfft(b)
        X[::C.CHECK3_PERIODS] = 0.0                                     # the tone and its harmonics
        own = own + S.power_average(np.fft.irfft(X, n), fo, n, "blackmanharris", 0.0, detrend="none").pwr / runs
        sp = S.power_average(a - b, fo, n, "blackmanharris", 0.0, detrend="none")
        folds = folds + sp.pwr / runs
    k = np.arange(len(sp.f)) % C.CHECK3_PERIODS
    use = (sp.f >= C.BAND_HZ[0]) & (sp.f <= C.BAND_HZ[1]) & (k > 5) & (k < C.CHECK3_PERIODS - 5)
    worst = 10 * np.log10(np.max(folds[use] / own[use]))
    assert worst < -40.0, worst


@pytest.mark.parametrize("key", [("quiet", 2822400), ("quiet", 12288000)] + NEW[:1])
def test_check_5_reads_as_check_3_does(native, monkeypatch, key):
    asked, record = [], C._decimated_record

    def noted(bits, p, periods, reject_db=F.REJECT_DB):
        asked.append(reject_db)
        return record(bits, p, periods, reject_db)
    monkeypatch.setattr(C, "_decimated_record", noted)
    C.check5_error_waveform(P.to_measure(*key), quick=True)
    assert asked == [200.0 if C.multiple(key[1]) > 4 else 150.0] * len(C.CHECK5_LEVELS_DB)


@pytest.mark.parametrize("name,rate", NEW)
def test_check_5s_whitening_lifts_the_loops_own_noise_and_not_what_folds_in(native, name, rate):
    """The whitening divides the error's spectrum by its running mean: over that mean, at every frequency of the band,
    what folds in is far under the loop's own noise, also at the loop's zeros where the mean is least."""
    p, fo = P.to_measure(name, rate), F.out_rate_for(rate, C.BAND_HZ[1])
    u = C._tone_period(p) // (rate // fo)
    periods = -(-C.CHECK5_SAMPLES // u)
    n = periods * u
    r = modulate(C._tone(p, None, periods), p.loop, C._dither(p, 500))
    a, b = _settled(r.bits, rate, fo, n, C._check3_reject_db(rate), 260.0)
    w = np.blackman(n)
    f = np.fft.rfftfreq(n, 1.0 / fo)

    def mean(x):
        return np.convolve(np.abs(np.fft.rfft((x - x.mean()) * w)) ** 2, np.ones(C.WHITEN_BINS) / C.WHITEN_BINS, "same")
    band = (f >= C.BAND_HZ[0]) & (f <= C.BAND_HZ[1])
    worst = 10 * np.log10(np.max(mean(a - b)[band] / mean(b)[band]))
    assert worst < -30.0, worst
