"""Frequency response from noise: H1 against the noise played, and the coherence."""
import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from app.readings import readings_rows
from qa403 import QA403
from qa403 import measure as M
from qa403 import signals
from qa403.dut import FeedbackLoop
from qa403.fake import FakeAnalyzer


def test_the_noise_signal():
    for kind in ("Pink", "White"):
        full, block = signals.noise(kind, -6.0, 48000, 65536, 20.0, 20000.0, seed=3)
        peak = np.sqrt(2) * 10 ** (-6 / 20)
        assert 0.85 * peak < np.max(np.abs(full)) <= peak * (1 + 1e-9)          # peaks up to a sine's, never above
        assert 20 * np.log10(np.sqrt(np.mean(full ** 2))) == pytest.approx(-6 - 10.0, abs=0.5)  # RMS about 10 dB lower (held to its true peak)
        assert len(block) == 65536
        sp = np.abs(np.fft.rfft(full)) ** 2                  # made in one piece, band-limited exactly (a slice leaks)
        f = np.fft.rfftfreq(len(full), 1 / 48000)
        octave = lambda a: sp[(f >= a) & (f < 2 * a)].sum()  # noqa: E731
        ratio = 10 * np.log10(octave(4000) / octave(100))      # 5 octaves up
        assert ratio == pytest.approx(0 if kind == "Pink" else 10 * np.log10(40), abs=1.0)
        # outside the band: nothing, bar what holding the rare peak at 4.5 x RMS spreads (-58 dB for white here)
        assert sp[f < 15].sum() < 1e-4 * sp.sum() and sp[f > 21000].sum() < 1e-4 * sp.sum()


def test_h1_and_coherence_against_a_known_filter():
    fs, n, nfft = 48000, 16384 * 33, 16384
    x = np.random.default_rng(1).standard_normal(n)
    loop = FeedbackLoop(t0=2.0, lo=(30.0,), hi=(5000.0,), mode="broken")
    d = 7.5                                                # an analyzer's delay, fractional
    y = loop.apply(np.concatenate([np.zeros(16), x])[: n], fs)
    y = np.fft.irfft(np.fft.rfft(y) * np.exp(-2j * np.pi * np.fft.rfftfreq(n, 1 / fs) * (d - 16) / fs), n)   # 16 + (7.5 - 16)
    fr = M.noise_response(x, y, fs, nfft, 50, 20000, 12, delay_frames=d)
    t = loop.t(fr.f)
    assert np.max(np.abs(fr.gain_db - 20 * np.log10(np.abs(t)))) < 0.05
    assert np.max(np.abs(fr.phase_deg - np.degrees(np.angle(t)))) < 0.5
    assert np.min(fr.coherence) > 0.999
    # noise at the output as strong as the response: the gain stays right (H1), the coherence falls to about a half
    y2 = y + np.random.default_rng(2).standard_normal(n) * np.sqrt(np.mean(y ** 2))
    fr2 = M.noise_response(x, y2, fs, nfft, 1000, 2000, 3, delay_frames=d)
    assert np.max(np.abs(fr2.gain_db - 20 * np.log10(np.abs(loop.t(fr2.f))))) < 0.3
    sig = np.abs(loop.t(fr2.f)) ** 2
    expect = sig / (sig + np.mean(y ** 2) / np.mean(x ** 2) * 1.0)       # white: per-bin power ratio as overall
    assert np.all(np.abs(fr2.coherence - expect) < 0.1)


@pytest.fixture
def qa_loop():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, hum=[(60.0, 1e-2)])
    q = QA403(fake, settle_s=0.0, input_wiring="balanced")
    q.connect()
    q.arm(0.0, output="balanced")
    return q


NOISE_SEED = 7


@pytest.fixture
def seeded_noise(monkeypatch):
    """The app draws a new noise every run, by design; a test must give the same answer every run, so the noise played
    here is pinned to one draw (unpinned, the periodic loopback's worst point between 1 and 20 kHz was 0.0009 dB at the
    median of 200 runs and up to 0.0021 dB, past its 0.002 dB limit, about one run in forty; this draw gives 0.0012 dB)"""
    asked = []
    for name in ("noise", "periodic_noise"):
        made = getattr(signals, name)
        def pinned(*a, _made=made, **k):
            asked.append((_made, a, k))
            return _made(*a, **dict(k, seed=NOISE_SEED))
        monkeypatch.setattr(signals, name, pinned)
    return asked


def test_a_loopback_by_periodic_noise_with_hum_in_it(qa_loop, seeded_noise):
    # periodic random noise: exact at every bin, so the response is flat to within the hum's leakage, and the hum (not
    # repeated with the noise) still pulls the coherence down where it is
    s = ST.validate_patch(ST.defaults(), {"fr": {"method": "Noise", "periodic": "Periodic", "nfft": 32768, "navg": 8, "level": -10.0, "range": 6}})
    raw = E.ACQUIRE["fr"](E.Ctx(qa_loop, s))
    r = E.ANALYSE["fr"](raw, s)
    assert r["periodic"] is True and raw.arrays["stim"].shape == (8, 32768)               # the eight noises it played
    made, a, k = seeded_noise[-1]
    assert np.allclose(raw.arrays["stim"], made(*a, **dict(k, seed=NOISE_SEED))[2], atol=1e-6)   # the pinned draw (kept as float32)
    for c in "LR":
        ch, g = r["channels"][c], r["graph"][c]
        f, gain, coh = np.array(g["f"]), np.array(g["gain"]), np.array(g["coh"])
        assert abs(ch["gain1k"]) < 0.005 and np.max(np.abs(gain[(f > 1000) & (f < 20000)])) < 0.002          # away from the hum's lines
        # as with random noise: every band within four of H1's random errors (8 independent averages here), the hum's
        # neighbourhood left out of the bound: read with no window, the leakage of this -40 dBV hum reaches a few
        # hundredths of a dB over a hundred hertz or so either side (a real bench's hum, 50 dB lower, leaves nothing)
        off = (f > 200) & (f < 20000)
        eps = np.sqrt((1 - coh[off]) / (2 * 8 * np.maximum(coh[off], 1e-3)))
        assert np.all(np.abs(gain[off]) < 20 * np.log10(1 + 4 * eps) + 0.01)
        leak = ((f > 20) & (f < 55)) | ((f > 65) & (f < 200))
        assert np.max(np.abs(gain[leak])) < 0.1 and 55 < ch["cohMinAt"] < 65
        # in the hum's own band the hum (10 mV here) outweighs the noise in its bin, so the reading there wanders, with
        # either noise, from run to run; the coherence says so
        assert coh[(f > 55) & (f < 65)].min() < 0.95


def test_a_loopback_by_noise_with_hum_in_it(qa_loop, seeded_noise):
    s = ST.validate_patch(ST.defaults(), {"fr": {"method": "Noise", "periodic": "Random", "nfft": 32768, "navg": 8, "level": -10.0, "range": 6}})
    raw = E.ACQUIRE["fr"](E.Ctx(qa_loop, s))
    r = E.ANALYSE["fr"](raw, s)
    assert r["method"] == "Noise" and r["noise"] == "Pink" and r["nfft"] == 32768
    for c in "LR":
        ch, g = r["channels"][c], r["graph"][c]
        assert abs(ch["gain1k"]) < 0.01
        f, coh = np.array(g["f"]), np.array(g["coh"])
        # H1's random error is sqrt((1 - coh) / (2 n coh)) of the gain (Bendat and Piersol), n the independent
        # averages (8 blocks overlapping by half: about 6): every band within four of those of the true 0 dB
        # (hum is a steady tone, not random noise: its bands, flagged by their coherence, are left out of the bound)
        band = (f > 20) & (f < 20000) & ((f < 55) | (f > 65))
        eps = np.sqrt((1 - coh[band]) / (2 * 6 * np.maximum(coh[band], 1e-3)))
        assert np.all(np.abs(np.array(g["gain"])[band]) < 20 * np.log10(1 + 4 * eps) + 0.01)
        assert (coh[band] > 0.99).sum() > 0.9 * band.sum()
        assert coh[(f > 200) & (f < 20000)].min() > 0.99
        # the hum is not the noise's doing (how far it pulls the coherence down varies with the noise drawn: 0.6 to
        # 0.85 here, against 0.99 and more everywhere else)
        assert coh[(f > 55) & (f < 65)].min() < 0.95
        assert 55 < ch["cohMinAt"] < 65
    assert "ir" not in r["graph"] and "harm" not in r["graph"]             # those need the log sweep
    rows = readings_rows("fr", r)
    assert any(row[0].startswith("Coherence") for row in rows)
    pytest.importorskip("matplotlib")
    from app import plots
    assert plots.render_png("fr", r, ST.validate_patch(s, {"fr": {"view": "Coherence"}}), width=500, height=260)[:4] == b"\x89PNG"
    assert plots.render_png("fr", r, s, view="impulse", width=500, height=260)[:4] == b"\x89PNG"   # says it needs the sweep


def test_averaged_sweeps_lower_the_noise_and_give_the_coherence():
    from qa403 import QA403
    from qa403.fake import FakeAnalyzer
    def flat_scatter(sweeps):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_noise=3e-4)
        qa = QA403(fake, relock_s=0)
        qa.connect(); qa.arm(0.0, output="balanced")
        s = ST.validate_patch(ST.defaults(), {"fr": {"level": -40.0, "len": 65536, "sweeps": sweeps, "range": 0, "smooth": "None"}})
        raw = E.ACQUIRE["fr"](E.Ctx(qa, s))
        r = E.ANALYSE["fr"](raw, s)
        g = r["graph"]["L"]
        f = np.array(g["f"])
        band = (f > 500) & (f < 15000)
        return raw, r, float(np.std(np.array(g["gain"])[band])), g
    raw1, r1, s1, g1 = flat_scatter(1)
    raw8, r8, s8, g8 = flat_scatter(8)
    assert "Ls" not in raw1.arrays and raw8.arrays["Ls"].shape == (8, len(raw8.arrays["L"])) and r8["sweeps"] == 8
    assert "coh" not in g1 and r1["channels"]["L"].get("cohMean") is None
    assert s8 < s1 * 0.55                                   # 8 sweeps: 9 dB less noise on the curve (2.8 times less scatter)
    coh = np.array(g8["coh"])
    assert len(coh) == len(g8["f"]) and 0.2 < r8["channels"]["L"]["cohMean"] <= 1.0
    # a clean loopback: every sweep the same
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    qa = QA403(fake, relock_s=0)
    qa.connect(); qa.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"fr": {"level": -10.0, "len": 65536, "sweeps": 2}})
    r = E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(qa, s)), s)
    assert r["channels"]["L"]["cohMin"] > 0.999 and abs(r["channels"]["L"]["gain1k"]) < 0.01
    # pure noise reads 1 / the number of passes
    rng = np.random.default_rng(3)
    f, c = M.repeat_coherence(np.sin(np.arange(8192) ** 1.5 * 1e-3), rng.standard_normal((4, 8192)), 48000, 100, 20000, 3)
    assert abs(float(c.mean()) - 0.25) < 0.08


class _Late:
    """A flat device `delay_s` late, applied to the whole buffer."""
    def __init__(self, delay_s):
        self.delay_s = delay_s

    def apply(self, v, fs, carry=None, key=""):
        v = np.asarray(v, dtype=float)
        size = 1 << int(np.ceil(np.log2(2 * len(v))))
        f = np.fft.rfftfreq(size, 1.0 / fs)
        return np.fft.irfft(np.fft.rfft(v, size) * np.exp(-2j * np.pi * f * self.delay_s), size)[:len(v)]


def test_random_noise_follows_a_device_late_by_more_than_half_a_block():
    """response2-5: the phase slope within a block knows a delay only modulo the block; a flat device 200 ms late (more
    than half a 16k block) read -20 dB with a coherence of 0.07. Found from the whole record's cross-correlation, the
    blocks are lined up on it."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    fake.dut_out = _Late(0.2)
    qa = QA403(fake, settle_s=0.0, relock_s=0, input_wiring="balanced")
    qa.connect(); qa.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"fr": {"method": "Noise", "periodic": "Random", "level": -10.0, "range": 6}})
    r = E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(qa, s)), s)
    ch = r["channels"]["L"]
    assert abs(ch["gain1k"]) < 0.1 and ch["cohMean"] > 0.95 and abs(ch["extraDelayUs"] - 200000.0) < 50
    # the 9600 frames it is late take one of the 16 blocks out of the record: a check says so
    assert any("IN L and IN R: a device this late (200 ms) leaves 15 of the 16 averages" in k["text"] for k in r["checks"])


def _lr4(fc):
    """A Linkwitz-Riley 4th-order low-pass (a crossover's output): a response spread out in time."""
    def H(f):
        s = 1j * np.asarray(f, dtype=float) / fc
        return (1 / (1 + np.sqrt(2) * s + s ** 2)) ** 2
    return H


class _Device:
    def __init__(self, H):
        self.H = H

    def apply(self, v, fs, carry=None, key=""):
        v = np.asarray(v, dtype=float)
        n = len(v)
        size = 1 << int(np.ceil(np.log2(2 * n)))
        return np.fft.irfft(np.fft.rfft(v, size) * self.H(np.fft.rfftfreq(size, 1.0 / fs)), size)[:n]


@pytest.mark.parametrize("fc", [100.0, 2000.0])
def test_each_method_gives_a_spread_response_the_same_delay_its_impulse_responses_peak(fc, seeded_noise):
    """response-06-b11-1: the noise methods gave the delay as the cross-correlation's peak plus a slope fit, the log
    sweep as the impulse response's peak plus a fraction: an LR4 100 Hz low-pass read 2.2 ms by periodic noise, 4.6 ms
    by random noise and 4.6 ms by the sweep (an LR4 2 kHz: 75, 75 and 223 us). One definition now, the sweep's: each
    reads within a frame of the impulse response's own peak. (The noise is pinned here; fresh draws are the next test's.)"""
    fs = 48000
    H = _lr4(fc)
    n = 1 << 20
    h = np.fft.irfft(H(np.fft.rfftfreq(n, 1 / fs)), n)
    truth = np.argmax(np.abs(h[: n // 2])) / fs * 1e6
    got = {}
    for name, patch in (("sweep", {}), ("periodic", {"method": "Noise", "periodic": "Periodic"}), ("random", {"method": "Noise", "periodic": "Random"})):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, noise=True)
        fake.dut_out = _Device(H)
        qa = QA403(fake, settle_s=0.0, relock_s=0, input_wiring="balanced")
        qa.connect()
        qa.arm(0.0, output="balanced")
        s = ST.validate_patch(ST.defaults(), {"fr": dict({"level": -10.0, "range": 6, "norm": "Absolute"}, **patch)})
        r = E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(qa, s)), s)
        got[name] = r["channels"]["L"]["extraDelayUs"]
    frame = 1e6 / fs
    assert all(abs(v - truth) < 1.5 * frame for v in got.values()), (truth, got)
    assert max(got.values()) - min(got.values()) < 1.5 * frame, got


def _spread_peak_truth(H, fs):
    """Where the impulse response of H, band-limited to 20 Hz - 20 kHz as played, peaks between frames (interpolated 64 times)."""
    n, up = 1 << 16, 64
    f = np.fft.rfftfreq(n, 1 / fs)
    h = np.fft.irfft(np.where((f >= 20) & (f <= 20000), H(f), 0), n * up)
    return np.argmax(np.abs(h[: n * up // 2])) / up


def test_a_spread_response_reads_its_peak_between_frames_by_the_sweep():
    """b21-noise-fr-delay-scatter: an LR4 100 Hz low-pass's impulse response is so flat at its top (the frames either
    side within 0.002 % of the largest) that the largest frame is chance, and the phase slope above 100 Hz, where it
    passes nothing, no help: the log sweep read it a frame early. Its top is fitted now."""
    fs, H = 48000, _lr4(100.0)
    n = 1 << 17
    rng = np.random.default_rng(0)
    x = rng.standard_normal(n)
    y = np.fft.irfft(np.fft.rfft(x) * H(np.fft.rfftfreq(n, 1 / fs)), n) + 1e-6 * rng.standard_normal(n)
    fr = M.frequency_response(x, y, fs, 20.0, 20000.0, 12)
    assert abs(fr.fitted_delay_frames - _spread_peak_truth(H, fs)) < 0.2, fr.fitted_delay_frames


@pytest.mark.parametrize("seed", range(8))
def test_fresh_noise_reads_a_spread_response_the_same_delay_as_the_sweep(seed, monkeypatch):
    """b21-noise-fr-delay-scatter: with fresh noise each run (no pinned draw), random and periodic noise read an LR4
    100 Hz low-pass's delay as the sweep does: before, the largest frame of its flat-topped impulse response was
    chance, a frame either side, and the methods were 2.3 frames apart about one run in five."""
    for name in ("noise", "periodic_noise"):
        made = getattr(signals, name)
        monkeypatch.setattr(signals, name, lambda *a, _made=made, **k: _made(*a, **dict(k, seed=1000 + seed)))
    fs = 48000
    H = _lr4(100.0)
    truth = _spread_peak_truth(H, fs) / fs * 1e6
    got = {}
    for name, patch in (("sweep", {}), ("periodic", {"method": "Noise", "periodic": "Periodic"}), ("random", {"method": "Noise", "periodic": "Random"})):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, noise=True)
        fake.dut_out = _Device(H)
        qa = QA403(fake, settle_s=0.0, relock_s=0, input_wiring="balanced")
        qa.connect()
        qa.arm(0.0, output="balanced")
        s = ST.validate_patch(ST.defaults(), {"fr": dict({"level": -10.0, "range": 6, "norm": "Absolute"}, **patch)})
        r = E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(qa, s)), s)
        got[name] = r["channels"]["L"]["extraDelayUs"]
    frame = 1e6 / fs
    # within half a frame of the peak between frames (the figure is given to three significant figures: 10 us here)
    assert all(abs(v - truth) < 0.5 * frame for v in got.values()), (truth, got)
    assert max(got.values()) - min(got.values()) < 0.5 * frame, got
