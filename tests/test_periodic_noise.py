"""Periodic noise for the Frequency response's Noise method (AMH: random noise read through a window leaks and wavers;
noise that repeats every block, read a block at a time with no window, is exact at every bin)."""
import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from qa403 import signals, measure as M
from qa403 import signals

FS = 48000
SEEDS = (1, 2, 3, 4)                         # the draws of the periodic noise tests that state its rule


def _device(x, fs=FS):
    """A first-order low-pass at 5 kHz and a 3 dB loss: a response to read."""
    a = np.exp(-2 * np.pi * 5000 / fs)
    y = np.empty_like(x)
    v = 0.0
    for i, s in enumerate(x):
        v = (1 - a) * s + a * v
        y[i] = v
    return y * 10 ** (-3 / 20)


def test_the_noise_repeats_holds_every_bin_and_reaches_the_peak_asked():
    # (fixed seeds: the noise is random by design. Over 200 unseeded draws the loop's true peak lay 0.0003 dB under the
    # sine's at the median, 0.018 dB at the 1st percentile and 0.40 dB at worst, against this test's floor of 0.1 dB: one
    # draw in 200 fell under it. Each seed here states the rule; none falls under the floor.)
    for seed in SEEDS:
        full, block, noises = signals.periodic_noise("White", -10.0, FS, 8192, 20.0, 20000.0, 3, 8192 * 6, seed=seed)
        assert noises.shape == (3, 8192) and len(block) == 8192 * 6
        assert np.allclose(block[:8192], block[8192:16384]) and np.allclose(block[16384:24576], noises[1])     # each played twice
        assert not np.allclose(noises[0], noises[1])                                                          # and new each time
        period = noises[0]
        # the loop's true peak (between its samples) reaches the sine's, or a hair under where the steps from one noise to
        # the next ring past it (see below); its largest sample sits under it
        peak = np.sqrt(2) * 10 ** (-10 / 20)
        top = max(signals.true_peak_of(x) for x in noises)
        assert peak * 10 ** (-0.1 / 20) < top <= peak * (1 + 1e-9) and np.max(np.abs(noises)) <= peak + 1e-9
        X = np.abs(np.fft.rfft(period))
        f = np.fft.rfftfreq(8192, 1 / FS)
        band = (f >= 20) & (f <= 20000)
        assert np.ptp(X[band]) / X[band].mean() < 1e-9 and X[~band].max() < 1e-9 * X[band].mean()
        _, _, pink = signals.periodic_noise("Pink", -10.0, FS, 8192, 20.0, 20000.0, 1, 8192 * 2, seed=seed)
        P = np.abs(np.fft.rfft(pink[0]))
        k1, k2 = int(round(1000 / (FS / 8192))), int(round(4000 / (FS / 8192)))
        assert 20 * np.log10(P[k2] / P[k1]) == pytest.approx(-6.02, abs=0.05)                     # 3 dB an octave


def test_the_buffer_as_played_stays_at_the_peak_asked_and_passes_the_ceiling():
    # each noise was held to the peak alone: where one gives way to the next the waveform steps and rang past it, by
    # 5 % (pink, 4096 frames x 16, the first draw), and the ceiling check refused buffers at 0 dBV by a hair
    from qa403 import QA403
    from qa403.fake import FakeAnalyzer
    qa = QA403(FakeAnalyzer(), relock_s=0, settle_s=0)
    qa.connect()
    qa.arm(0.0)
    peak = np.sqrt(2)
    for kind, nfft, navg in (("Pink", 4096, 16), ("Pink", 16384, 4), ("White", 8192, 4), ("White", 4096, 16)):
        n = -(-(2 * nfft * navg + 4096) // 4096) * 4096
        for seed in range(3):
            full, block, noises = signals.periodic_noise(kind, 0.0, FS, nfft, 20.0, 20000.0, navg, n, seed=seed)
            played = signals.fade_ends(full, FS)                             # as record_waveform plays it
            fine = np.abs(signals._oversampled(np.concatenate([played, np.zeros(4096)]), 16)).max()
            assert fine <= peak * (1 + 1e-6), (kind, nfft, navg, seed, fine / peak)
            qa._check_ceiling(played)
            assert max(signals.true_peak_of(x) for x in noises) > peak * 10 ** (-0.5 / 20)



def test_periodic_noise_reads_a_response_exactly_with_few_averages():
    nfft, navg = 8192, 4
    _, block, noises = signals.periodic_noise("Pink", -10.0, FS, nfft, 20.0, 20000.0, navg, 2 * nfft * navg, seed=1)
    y = _device(block) + np.random.default_rng(2).normal(0, 1e-5, len(block))
    fr = M.periodic_noise_response(noises, y, FS, 50.0, 18000.0, 6)
    f = fr.f
    want = -3 + 20 * np.log10(np.abs((1 - np.exp(-2 * np.pi * 5000 / FS)) / (1 - np.exp(-2 * np.pi * 5000 / FS) * np.exp(-2j * np.pi * f / FS))))
    assert np.max(np.abs(fr.gain_db - want)) < 0.01 and fr.coherence.min() > 0.999
    rnd_full, rnd = signals.noise("Pink", -10.0, FS, nfft * (navg + 1) // 2, 20.0, 20000.0, seed=2)
    y2 = _device(rnd) + np.random.default_rng(3).normal(0, 1e-5, len(rnd))
    fr2 = M.noise_response(rnd, y2, FS, nfft, 50.0, 18000.0, 6)
    want2 = np.interp(fr2.f, f, want)
    # the periodic noise reads the response to a few hundredths of a dB; random noise wavers more, by its own luck
    assert np.max(np.abs(fr.gain_db - want)) < 0.02 and np.max(np.abs(fr2.gain_db - want2)) > 2 * np.max(np.abs(fr.gain_db - want))


def test_the_setting_reaches_the_run_and_the_results():
    s = ST.defaults()
    assert s["fr"]["periodic"] == "Periodic"                               # the default, the owner's choice (13 Nov 2026)
    s2 = ST.validate_patch(s, {"fr": {"method": "Noise", "periodic": "Random"}})
    assert s2["fr"]["periodic"] == "Random" and ST.SCHEMA["fr"]["periodic"].relevant(ST.validate_patch(s, {"fr": {"method": "Chirp"}})["fr"]) is False


def test_hum_nearly_in_step_with_the_period_averages_out():
    # 60 Hz goes round 40.96 times in a 32768-frame period: the same noise every period would read it into H; a new
    # noise for each reading lets it average out like any other disturbance
    nfft, navg = 32768, 8
    worst = []
    for seed in range(4):
        _, block, noises = signals.periodic_noise("Pink", -10.0, FS, nfft, 20.0, 20000.0, navg, 2 * nfft * navg, seed=seed)
        t = np.arange(len(block)) / FS
        y = block + 1e-3 * np.sin(2 * np.pi * 60 * t) + np.random.default_rng(4).normal(0, 1e-6, len(block))
        fr = M.periodic_noise_response(noises, y, FS, 20.0, 20000.0, 24)
        near = (fr.f > 50) & (fr.f < 70)
        worst.append((np.max(np.abs(fr.gain_db[near])), np.max(np.abs(fr.gain_db[~near]))))
    assert max(w[0] for w in worst) < 0.5 and max(w[1] for w in worst) < 0.05                   # 7 dB out with one noise
    _, block, noises = signals.periodic_noise("Pink", -10.0, FS, nfft, 20.0, 20000.0, navg, 2 * nfft * navg, seed=9)
    t = np.arange(len(block)) / FS
    y = block + 1e-3 * np.sin(2 * np.pi * 60 * t) + np.random.default_rng(4).normal(0, 1e-6, len(block))
    fr = M.periodic_noise_response(noises, y, FS, 20.0, 20000.0, 24)
    near = (fr.f > 50) & (fr.f < 70)
    assert fr.coherence[near].min() < fr.coherence[~near].min() - 0.003                          # and the hum shows there


class _Late:
    """A flat device `delay_s` late, applied to the whole buffer."""
    def __init__(self, delay_s):
        self.delay_s = delay_s

    def apply(self, v, fs, carry=None, key=""):
        v = np.asarray(v, dtype=float)
        size = 1 << int(np.ceil(np.log2(2 * len(v))))
        f = np.fft.rfftfreq(size, 1.0 / fs)
        return np.fft.irfft(np.fft.rfft(v, size) * np.exp(-2j * np.pi * f * self.delay_s), size)[:len(v)]


@pytest.mark.parametrize("delay_s", [0.2, 0.4])
def test_periodic_noise_finds_a_delay_longer_than_its_period(delay_s):
    """response2-5: the phase slope knows a delay only modulo the period (341 ms at 16k): 200 ms late read 'the device
    adds -141 ms', 400 ms late mixed the next noise in (-0.89 dB, coherence 0.72). The noises as played, cross-
    correlated with the record, find it whole; the periods are read that much later, and fewer are left in the record."""
    from qa403 import QA403
    from qa403.fake import FakeAnalyzer
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, noise=False)
    fake.dut_out = _Late(delay_s)
    qa = QA403(fake, settle_s=0.0, relock_s=0, input_wiring="balanced")
    qa.connect(); qa.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"fr": {"method": "Noise", "periodic": "Periodic", "level": -10.0, "range": 6}})
    r = E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(qa, s)), s)
    ch, gain = r["channels"]["L"], np.array(r["graph"]["L"]["gain"])
    assert abs(ch["extraDelayUs"] - delay_s * 1e6) < 50 and ch["cohMean"] > 0.999
    assert np.max(np.abs(gain - ch["gain1k"])) < 0.01
    assert any("a device this late (%g ms) leaves 15 of the 16 averages" % (delay_s * 1000) in k["text"] for k in r["checks"])


def test_periodic_noise_reads_a_short_delay_and_every_period():
    fs, nfft = FS, 4096
    _, block, noises = signals.periodic_noise("Pink", -10.0, fs, nfft, 20.0, 20000.0, 4, 2 * nfft * 4 + 2048, seed=2)
    y = np.concatenate([np.zeros(30), block])[: len(block)]      # 30 frames late
    fr = M.periodic_noise_response(noises, y, fs, 20.0, 20000.0, 24)
    assert abs(fr.fitted_delay_frames - 30.0) < 0.01 and fr.averages == 4 and np.max(np.abs(fr.gain_db)) < 0.01


def _lr4(fc):
    """A fourth-order Linkwitz-Riley low-pass: a crossover's output, its impulse response spread over many frames."""
    return lambda f: (1 / (1 - (np.asarray(f, float) / fc) ** 2 + 1j * np.asarray(f, float) / fc * np.sqrt(2))) ** 2


@pytest.mark.parametrize("fc, late", [(100.0, 0), (100.0, 960), (2000.0, 0), (2000.0, 3000)])
def test_periodic_noise_reads_a_spread_response_from_before_its_peak(fc, late):
    """The whole-frame delay came from the cross-correlation's peak, and each period was read from there on: but a
    low-pass's response peaks well after it starts, so the period's end already held the start of the answer to the next
    noise, and every bin leaked (an LR4 at 100 Hz read -36.98 dB at 296 Hz for -37.80, and -57 dB at 1 kHz for -80, with
    'reads no signal'). Each period is read up to a quarter of a period before the peak and turned back: exact."""
    fs, nfft, count = FS, 16384, 4
    _, block, noises = signals.periodic_noise("Pink", -10.0, fs, nfft, 20.0, 20000.0, count, 2 * nfft * count + nfft, seed=3)
    size = 1 << int(np.ceil(np.log2(2 * len(block))))
    f = np.fft.rfftfreq(size, 1.0 / fs)
    H = _lr4(fc)
    y = np.fft.irfft(np.fft.rfft(block, size) * H(f) * np.exp(-2j * np.pi * f * late / fs), size)[:len(block)]
    fr = M.periodic_noise_response(noises, y, fs, 20.0, 20000.0, 24)
    truth = 20 * np.log10(np.abs(H(fr.f)))
    seen = truth > -70.0
    assert fr.averages == count
    assert np.max(np.abs(fr.gain_db[seen] - truth[seen])) < 0.02, (fc, late, float(np.max(np.abs(fr.gain_db[seen] - truth[seen]))))
    assert fr.coherence[seen].min() > 0.999
    # the phase holds the device's whole delay, as before: against the truth with the same delay, nothing is left
    want = np.degrees(np.angle(H(fr.f) * np.exp(-2j * np.pi * fr.f * late / fs)))
    err = (fr.phase_deg - want + 180.0) % 360.0 - 180.0
    assert np.max(np.abs(err[seen])) < 0.5, (fc, late, float(np.max(np.abs(err[seen]))))
