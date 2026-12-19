"""Overload recovery after a burst; polarity in words; the two peaks apart; the transfer curve's bend."""
import math

import numpy as np
import pytest

from app import engine as E
from app import recovery as RV
from app import settings as ST
from app.readings import readings_rows
from qa403 import QA403
from qa403.fake import FakeAnalyzer

FS, SPC, ON, PERIOD = 48000, 48, 20, 200


def burst(n=65536, start=777, noise=1e-4, seed=1):
    k = np.arange(n) + start
    ph = k % (PERIOD * SPC)
    return k, ph, noise * np.random.default_rng(seed).standard_normal(n)


def test_a_clean_burst_is_not_overloaded_and_recovers_at_once():
    k, ph, nz = burst()
    x = np.sin(2 * np.pi * k / SPC) * np.where(ph < ON * SPC, 1.0, 0.1) + nz
    r = RV.analyse({"L": x[None, :]}, FS, 1000.0, ON, PERIOD, 20.0, "L")
    ch = r["channels"]["L"]
    assert ch["stands"] == pytest.approx(20.0, abs=0.02) and abs(ch["compression"]) < 0.02 and ch["recoveryMs"] == 0.0 and ch["baselineMs"] is None
    assert not r["overloaded"] and r["text"].startswith("Not overloaded") and r["onMs"] == 20.0 and r["periodMs"] == 200.0
    assert len(r["graph"]["ms"]) == PERIOD and len(r["graph"]["L"]["env"]) == PERIOD and r["graph"]["on"] == ON
    assert r["graph"]["L"]["env"][5] == pytest.approx(20.0, abs=0.05) and abs(r["graph"]["L"]["env"][150]) < 0.05
    # too short a block to hold two periods, or nothing that looks like a burst: nothing is claimed
    assert RV.analyse({"L": x[None, :12000]}, FS, 1000.0, ON, PERIOD, 20.0, "L") is None
    assert RV.analyse({"L": (0.1 * np.sin(2 * np.pi * k / SPC) + nz)[None, :]}, FS, 1000.0, ON, PERIOD, 20.0, "L") is None


def test_blocking_after_an_overload_is_timed():
    # the burst clipped to half; then the quiet tone comes back from -12 dB with a 30 ms time constant, and the
    # output's mean, thrown 50 mV, with a 50 ms one: a valve stage whose coupling capacitor charged through grid current
    k, ph, nz = burst(seed=2)
    after = np.maximum(ph - ON * SPC, 0) / FS
    y = np.where(ph < ON * SPC, np.clip(np.sin(2 * np.pi * k / SPC), -0.5, 0.5),
                 0.1 * np.sin(2 * np.pi * k / SPC) * (1 - 0.75 * np.exp(-after / 0.030)) + 0.05 * np.exp(-after / 0.050)) + nz
    r = RV.analyse({"L": y[None, :], "R": y[None, :]}, FS, 1000.0, ON, PERIOD, 20.0, "LR")
    ch = r["channels"]["L"]
    assert r["overloaded"] and ch["compression"] == pytest.approx(4.3, abs=0.3)
    assert ch["recoveryMs"] == pytest.approx(-30 * math.log(0.109 / 0.75), abs=3.0)          # 1 dB down is 10.9 % short
    assert ch["dip"] < -9 and ch["dipMs"] <= 2.0
    assert ch["baselineV"] == pytest.approx(0.047, abs=0.006) and 80 < ch["baselineMs"] < 130
    assert "squashed by 4." in r["text"] and "ms to come back within 1 dB" in r["text"] and "mean shifts" in r["text"]
    assert r["channels"]["R"] == ch


def test_polarity_in_words():
    assert E.polarity_of(0.02) == "same" and E.polarity_of(-30.0) == "same" and E.polarity_of(179.5) == "inverted"
    assert E.polarity_of(-178.0) == "inverted" and E.polarity_of(90.0) == "unclear" and E.polarity_of(None) is None and E.polarity_of(359.0) == "same"


def test_the_transfer_curve_and_the_peaks():
    fs, f0, n = 48000, 1000.0, 48000
    t = np.arange(n) / fs
    u = np.sin(2 * np.pi * f0 * t)
    g = E.transfer_graph({"L": u, "R": u - 0.02 * u ** 3}, f0, fs)           # the right: 2 % of cubic compression
    assert len(g["x"]) == E.TRANSFER_BINS and g["x"][0] < -95 and g["x"][-1] > 95
    flat = [v for v in g["L"]["up"] + g["L"]["down"] if v is not None]
    assert max(abs(v) for v in flat) < 1e-6
    up = g["R"]["up"]
    # u - 0.02 u^3 less its own fundamental (0.985 u): 0.015 u - 0.02 u^3, as percent of the fundamental's peak
    for i in (5, 20, 40, 60, 75):
        x = g["x"][i] / 100
        assert up[i] == pytest.approx(100 * (0.015 * x - 0.02 * x ** 3) / 0.985, abs=0.03)
    assert g["R"]["down"][20] == pytest.approx(up[20], abs=0.01)             # no memory: both halves the same
    # found on the QA403: the inputs' offset settling over the block (millivolts) is not the device's bend, nor is hum
    drift = 2e-3 * np.exp(-t / 0.47) + 1e-5 * np.sin(2 * np.pi * 60.06 * t)
    gd = E.transfer_graph({"L": u + drift}, f0, fs)
    assert max(abs(v) for v in gd["L"]["up"] + gd["L"]["down"] if v is not None) < 5e-4          # under 5 ppm of the peak
    # and a tone that doesn't fall on the samples: its peaks are read between them (raw, a perfect sine read 0.009 dB lopsided)
    odd = 1.4142 * np.sin(2 * np.pi * 999.7559 * t + 0.3)
    raw_, fit_ = E._wideband(odd), E._wideband(odd, 999.7559, fs)
    assert abs(fit_["asym"]) < 1e-3 and fit_["peakPos"] == pytest.approx(1.4142, rel=2e-5) and fit_["peakNeg"] == pytest.approx(-1.4142, rel=2e-5)
    assert raw_["peakV"] <= 1.4142 + 3e-4 and E._wideband(odd, 15000.0, fs)["peakPos"] == raw_["peakPos"]        # too few samples a cycle: as sampled
    w = E._wideband(np.clip(u, -1.0, 0.8))                                   # the positive half clipped
    assert w["peakPos"] == pytest.approx(0.8 + 0.049, abs=0.03) and w["asym"] < -1.0 and E._wideband(u)["asym"] == pytest.approx(0.0, abs=0.01)


def gen_run(fake_kw, **gen):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.defaults()
    s["gen"].update(signal="Burst", freq=1000.0, level=-10.0, on=20.0, period=200.0, down=20, duration=1.0, fft=65536, range=6)
    s["gen"].update(gen)
    return E.ANALYSE["gen"](E.ACQUIRE["gen"](E.Ctx(qa, s)), s)


def test_the_generator_page_reads_recovery_from_its_burst():
    r = gen_run({})
    rv = r["recovery"]
    assert rv and not rv["overloaded"] and abs(rv["channels"]["L"]["compression"]) < 0.1 and rv["channels"]["L"]["recoveryMs"] == 0.0
    rows = {row[0]: row[1:] for row in readings_rows("gen", r)}
    assert rows["Burst compression"][0].endswith("dB") and rows["Back within 1 dB after"] == ["0.0 ms", "0.0 ms"]
    # a device that clips at 0.2 V: the -10 dBV burst (0.45 V peak) is squashed, the quiet tone is untouched and back at once
    r = gen_run({"dut_clip_v": 0.2})
    rv = r["recovery"]
    assert rv["overloaded"] and rv["channels"]["L"]["compression"] > 2.0 and rv["channels"]["L"]["recoveryMs"] <= 2.0 and "squashed" in rv["text"]
    # silent between bursts: there is no quiet tone to follow, so no recovery reading
    assert gen_run({}, down="Silent")["recovery"] is None
    # a tone, through Level & distortion: polarity, the two peaks, and the transfer curve
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.defaults()
    s["thd"].update(fft=32768, range=6, level=0.0, xtalk="Off")
    r = E.analyse_thd(E.acquire_thd(E.Ctx(qa, s)), s)
    ch = r["channels"]["L"]
    assert ch["polarity"] == "same" and abs(ch["asym"]) < 0.01 and ch["peakPos"] == pytest.approx(-ch["peakNeg"], rel=1e-3)
    # each channel is read from its own input (the left's peaks, phases and wideband level were once the right's):
    # with only the left playing, the right has nothing like the left's peak
    s2 = ST.defaults()
    s2["thd"].update(fft=32768, range=6, level=0.0, xtalk="Off")
    s2["path"]["chan"] = "Left"
    r2 = E.analyse_thd(E.acquire_thd(E.Ctx(qa, s2)), s2)
    assert r2["channels"]["L"]["peakV"] > 1.3 and r2["channels"]["R"]["peakV"] < 0.01 and r2["channels"]["R"]["rmsWide"] < -80 < r2["channels"]["L"]["rmsWide"]
    assert r["graph"]["transfer"] and len(r["graph"]["transfer"]["L"]["up"]) == E.TRANSFER_BINS
    rows = {row[0]: row[1:] for row in readings_rows("thd", r)}
    assert rows["Polarity"] == ["normal", "normal"] and "Peaks, positive over negative" in rows


def test_a_burst_squashed_flat_says_so_instead_of_nothing():
    """A46: a burst under 1.5 x the quiet tone gave no reading and a message about the block length."""
    k, ph, nz = burst(seed=3)
    x = np.clip(np.sin(2 * np.pi * k / SPC) * np.where(ph < ON * SPC, 1.0, 0.1), -0.05, 0.05) + nz    # clipped hard: the burst stands about 0.4 dB over the (also clipped) quiet tone
    r = RV.analyse({"L": x[None, :]}, FS, 1000.0, ON, PERIOD, 20.0, "L")
    assert r is not None and r["squashed"] and r["overloaded"]
    ch = r["channels"]["L"]
    assert ch["squashed"] and abs(ch["stands"]) < 1.0 and ch["compression"] > 19.0 and "recoveryMs" not in ch
    assert "squashed flat" in r["text"] and "no step" in r["text"]
    # a burst 2 dB over the quiet tone (squashed, but a step): timed as before
    y = np.clip(np.sin(2 * np.pi * k / SPC) * np.where(ph < ON * SPC, 1.0, 0.1), -0.126, 0.126) + nz
    r2 = RV.analyse({"L": y[None, :]}, FS, 1000.0, ON, PERIOD, 20.0, "L")
    assert not r2["squashed"] and r2["channels"]["L"]["recoveryMs"] is not None


def test_recovery_times_are_interpolated_and_expansion_is_named():
    """A107: times were whole cycles on an unaligned grid; A108: an expander read 'not overloaded, as played'."""
    k, ph, nz = burst(seed=4)
    after = np.maximum(ph - ON * SPC, 0) / FS
    # the quiet tone comes back from -6 dB with a 30 ms time constant: 1 dB is reached at tau * ln((1 - 10^(-6/20)) / (1 - 10^(-1/20)))
    y = np.where(ph < ON * SPC, np.sin(2 * np.pi * k / SPC), 0.1 * np.sin(2 * np.pi * k / SPC) * (1 - 0.5 * np.exp(-after / 0.030))) + nz
    want = 30.0 * math.log(0.5 / 0.109)
    for off in (0, 7, 23):                                                       # the block starting anywhere in the cycle
        r = RV.analyse({"L": y[None, off:]}, FS, 1000.0, ON, PERIOD, 20.0, "L")
        assert r["channels"]["L"]["recoveryMs"] == pytest.approx(want, abs=1.2), (off, r["channels"]["L"]["recoveryMs"])
    # an expander: the quiet tone 27 dB under the burst for 20 played
    z = np.where(ph < ON * SPC, np.sin(2 * np.pi * k / SPC), 0.045 * np.sin(2 * np.pi * k / SPC)) + nz
    r2 = RV.analyse({"L": z[None, :]}, FS, 1000.0, ON, PERIOD, 20.0, "L")
    assert r2["expanded"] and not r2["overloaded"] and r2["text"].startswith("Expanded") and r2["channels"]["L"]["compression"] < -6


def test_a_gain_coming_back_puts_no_shift_on_the_mean():
    """The per-cycle mean of a tone whose size changes within the cycle is about -a'/omega: a device with no DC whose gain
    came back after the burst read 'the output's mean shifts 1.17 mV' (100 Hz, 12 dB back over 50 ms). A real shift still reads."""
    fs = 48000
    rng = np.random.default_rng(3)
    for f, on, period, g, tau in ((1000.0, 100, 1000, 6.0, 0.05), (100.0, 10, 100, 12.0, 0.05), (100.0, 10, 100, 9.0, 0.02)):
        spc = int(round(fs / f))
        k = np.arange(int(3.3 * period * spc))
        t = ((k + 37 * spc) % (period * spc)) / fs
        on_s = on * spc / fs
        gdb = np.where(t < on_s, -g * (1 - np.exp(-t / 0.002)), -g * np.exp(-(t - on_s) / tau))
        x = np.where(t < on_s, 1.0, 0.1) * 10 ** (gdb / 20) * np.sin(2 * np.pi * k / spc) + 1e-5 * rng.standard_normal(len(k))
        r = RV.analyse({"L": x[None, :]}, fs, f, on, period, 20.0, "L")
        ch = r["channels"]["L"]
        assert r["overloaded"] and ch["baselineMs"] is None and ch["baselineV"] == 0.0 and "mean shifts" not in r["text"], (f, g, tau, ch["baselineV"])
        thrown = x + np.where(t < on_s, 0.0, 0.005 * np.exp(-(t - on_s) / 0.05))            # 5 mV thrown, back over 50 ms
        ch = RV.analyse({"L": thrown[None, :]}, fs, f, on, period, 20.0, "L")["channels"]["L"]
        # read from the second cycle after the burst (the first holds the edge), its middle 1.5 cycles in
        assert ch["baselineV"] == pytest.approx(0.005 * math.exp(-1.5 * spc / fs / 0.05), rel=0.05) and ch["baselineMs"] is not None


def _hardly_squashed(burst_gain_db, mute_db, mute_ms, back_tau_ms=0.0, n=131072, noise=2e-6, seed=1):
    """1 kHz at 48 kHz, 10 cycles on in every 1000, 20 dB down between; the burst squashed by -burst_gain_db, and the
    quiet tone after it down mute_db for mute_ms, then coming back with back_tau_ms."""
    spc, on, period, down = 48, 10, 1000, 20.0
    k = np.arange(n + period * spc)
    cyc = (k // spc) % period
    t_after = ((k % (period * spc)) - on * spc) / 48000 * 1000.0
    env = np.where(cyc < on, 10 ** (burst_gain_db / 20), 10 ** (-down / 20))
    quiet = cyc >= on
    g = np.ones(len(k))
    g[quiet & (t_after < mute_ms)] = 10 ** (mute_db / 20)
    if back_tau_ms > 0:
        rec = quiet & (t_after >= mute_ms)
        g[rec] = 10 ** (mute_db * np.exp(-(t_after[rec] - mute_ms) / back_tau_ms) / 20)
    x = 0.4472 * env * g * np.sin(2 * np.pi * k / spc) + np.random.default_rng(seed).normal(0, noise, len(k))
    x = x[:n]
    return RV.analyse({"L": x[None, :], "R": x[None, :]}, 48000, 1000.0, on, period, down, "LR")


def test_a_quiet_tone_slow_to_return_is_timed_though_the_burst_is_hardly_squashed():
    # muted 40 dB for 150 ms after an untouched burst: it read 'Not overloaded ... the quiet tone is there at once'
    r = _hardly_squashed(0.0, -40.0, 150.0)
    assert r["slowReturn"] is True and r["overloaded"] is False and "there at once" not in r["text"]
    assert "150 ms" in r["text"] and "-40.0 dB" in r["text"] and "isn't squashed" in r["text"]
    for kw, ms in ((dict(burst_gain_db=-0.3, mute_db=-20.0, mute_ms=40.0), "40 ms"),
                   (dict(burst_gain_db=-0.4, mute_db=-12.0, mute_ms=5.0, back_tau_ms=80.0), "203 ms")):
        r = _hardly_squashed(**kw)
        assert r["slowReturn"] is True and r["overloaded"] is False and "there at once" not in r["text"], r["text"]
        assert ms in r["text"] and "hardly squashed" in r["text"]
    # a clean device: there at once, as before
    r = _hardly_squashed(0.0, 0.0, 0.0)
    assert r["slowReturn"] is False and r["overloaded"] is False and "there at once" in r["text"]


def test_a_clean_burst_isnt_said_to_mute_by_its_edges_or_by_its_noise():
    # a linear path at 4 and 5 samples to the cycle, 40 dB down: the burst's edge in the first kept cycle (+2.4 dB) read
    # 'takes 0 ms to come back ... muting', and a rise in the last cycle before the next burst read a 19 ms slow return
    for spc in (4, 5):
        on, period = 20, 200
        k = np.arange(65536) + 777
        frac = 0.37                                   # the edge between two samples, as a real path's delay puts it
        ph = (k + frac) % (period * spc)
        edge = np.clip((ph - on * spc) / 2.0 + 0.5, 0.0, 1.0)                    # the burst's end, two samples long
        start = np.clip((period * spc - ph) / 2.0, 0.0, 1.0) * (ph > on * spc)   # and the next one's start reaching back
        env = np.where(ph < on * spc, 1.0, 0.01) + 0.99 * (1 - edge) * (ph >= on * spc) + 0.02 * (1 - start) * (ph > on * spc)
        x = env * np.sin(2 * np.pi * k / spc) + 1e-6 * np.random.default_rng(spc).standard_normal(len(k))
        r = RV.analyse({"L": x[None, :]}, 48000, 48000.0 / spc, on, period, 40.0, "L")
        assert r["slowReturn"] is False and "there at once" in r["text"] and "muting" not in r["text"], (spc, r["text"])
    # and a quiet tone 5 dB over the noise: its scatter passed 1 dB tens of ms after the burst, 4 seeds in 10
    for seed in range(10):
        k = np.arange(65536) + 777
        ph = k % (PERIOD * SPC)
        sigma = 0.01 / math.sqrt(2) / 10 ** (5 / 20)
        x = np.sin(2 * np.pi * k / SPC) * np.where(ph < ON * SPC, 1.0, 0.01) + sigma * np.random.default_rng(seed).standard_normal(len(k))
        r = RV.analyse({"L": x[None, :]}, FS, 1000.0, ON, PERIOD, 40.0, "L")
        assert r["slowReturn"] is False and "muting" not in r["text"], (seed, r["text"])
