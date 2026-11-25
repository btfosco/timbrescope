"""The simulated DAC [design 13.1, 12.9]: its clock, closed-form lines, its own interpolator and its output stage.

Signals are made inline as integer codes, so that nothing of the signal library is relied on; every figure is read
here by plain least squares or an FFT, never by dac.clock.

The simulated DAC is the program's own [design 13.1]; its filters are models of the kinds the design names (sharp,
slow, minimum-phase, none), not any maker's. Where the expected figures come from: jitter's sidebands, each
20 log10(pi f J) under the tone for sinusoidal jitter of peak J and the pair 20 log10(2 pi f J) for RMS jitter J
[Dunn AN-5 pp.22-23, eqs. 7 to 9; design T25] (Dunn writes J peak to peak; the simulator's J is a peak, the
equations here are written for it); the 3.5 ns RMS case [design Appendix B, "Jitter to sidebands"]; triangular
dither's floor, 3 LSB^2 / 12 spread to half the rate [AES17 5.1.3; Dunn AN-5 p.109]; a zero-order hold's sin x / x
images, a minimum phase from the Hilbert transform of the log magnitude, and the harmonics of a power-series
nonlinearity (textbook arithmetic, worked here); an image's phase reversed below the rate, worked here; the idle tone
that moves with the DC offset [design 13.1, T29; Dunn AN-5 pp.107-108].
"""
import ast
import math
from pathlib import Path

import numpy as np

from dac.sim import FILTERS, SimulatedDac, capture, filter_response, lines_of
from dac.sim import interp

from dac.checkvalues import B as _B

JITTER_EACH_DB = _B["jitter"]["pp500p_20k_each_db"]
JITTER_PAIR_DB = _B["jitter"]["rms3n5_12k_pair_db"]


def tone(rate, bits, freq, dbfs, *, seconds=3.0, phase=0.3, channel="L", dither=False, seed=5, other=None):
    """Codes of a cosine (plus `other` on the other channel, the same tone 6 dB down) and its lines in play() form.
    The dither is TPDF of 1 LSB peak each part, drawn once for the whole length (enough for these renders)."""
    n = int(seconds * rate)
    k = np.arange(n)
    amp = 10 ** (dbfs / 20)
    scale = 2 ** (bits - 1)
    ideal = np.zeros((n, 2))
    c = "LR".index(channel)
    ideal[:, c] = amp * np.cos(2 * np.pi * np.mod(freq / rate * k, 1.0) + phase) * scale
    lines = [(freq, amp, phase, channel)]
    if other:
        ideal[:, 1 - c] = amp / 2 * np.cos(2 * np.pi * np.mod(freq / rate * k, 1.0) + phase) * scale
        lines.append((freq, amp / 2, phase, "LR"[1 - c]))
    if dither:
        rng = np.random.default_rng(seed)
        ideal = ideal + rng.uniform(-0.5, 0.5, ideal.shape) + rng.uniform(-0.5, 0.5, ideal.shape)
    codes = np.clip(np.rint(ideal), -scale, scale - 1).astype(np.int64)

    def frames(start, count):
        out = np.zeros((count, 2), dtype=np.int64)
        a, b = max(start, 0), min(start + count, n)
        if b > a:
            out[a - start:b - start] = codes[a:b]
        return out
    return frames, lines, codes, ideal


def fit(x, fs, freqs, t0=0.0):
    """Least-squares amplitudes (peak) and phases of cosines at freqs, with a constant, at t0 + k / fs."""
    t = t0 + np.arange(len(x)) / fs
    cols = [np.ones_like(t)]
    for f in freqs:
        cols += [np.cos(2 * np.pi * f * t), np.sin(2 * np.pi * f * t)]
    sol, *_ = np.linalg.lstsq(np.array(cols).T, x, rcond=None)
    amps = [math.hypot(sol[1 + 2 * i], sol[2 + 2 * i]) for i in range(len(freqs))]
    phases = [math.atan2(-sol[2 + 2 * i], sol[1 + 2 * i]) for i in range(len(freqs))]
    resid = x - np.array(cols).T @ sol
    return amps, phases, resid


def db(x):
    return 20 * math.log10(x)


def test_level_at_shifted_frequency():
    # 997 Hz at -1 dBFS on a 2 V DAC reads 2.0 x 10^(-1/20) V RMS at the analyzer's instants
    ppm = 37.0
    dac = SimulatedDac(full_scale_v=2.0, ppm=ppm)
    frames, lines, _, _ = tone(48000, 24, 997.0, -1.0)
    dac.play(rate=48000, bits=24, frames=frames, lines=lines, start_s=0.0)
    left, right = dac.render(96000, 0.5, 96000)
    shift = 1 + ppm * 1e-6
    amps, _, resid = fit(left, 96000, [997.0 * shift, (48000 - 997.0) * shift], t0=0.5)
    assert abs(db(amps[0] / math.sqrt(2)) - db(2.0 * 10 ** (-1 / 20))) < 0.001
    assert abs(db(amps[1] / amps[0]) + 100) < 0.01      # its image, the sharp filter's 100 dB down
    assert np.sqrt(np.mean(resid ** 2)) < 1e-6 * amps[0]
    assert np.max(np.abs(right)) < 1e-12              # nothing on the undriven channel
    # at the nominal frequency the fit leaves much of the tone behind: the shift is real
    _, _, off = fit(left, 96000, [997.0, 48000 - 997.0], t0=0.5)
    assert np.sqrt(np.mean(off ** 2)) > 1e3 * np.sqrt(np.mean(resid ** 2))


def test_offset_and_quadratic_phase_of_drift():
    rate = fs = 48000
    frames, lines, _, _ = tone(rate, 24, 9973.0, -3.0, seconds=8.0)
    # +100 ppm: the tone sits at f (1 + 1e-4) on the analyzer's clock
    dac = SimulatedDac(ppm=100.0)
    dac.play(rate=rate, bits=24, frames=frames, lines=lines, start_s=0.0)
    x, _ = dac.render(fs, 1.0, fs)
    est = _frequency(x, fs, 9973.0 * (1 + 1e-4))
    assert abs(est / 9973.0 - 1 - 1e-4) < 1e-10
    # with drift the phase is quadratic as set: instantaneous offset ppm + drift t, t since the program started
    drift, t0 = 0.1, 5.0
    dac = SimulatedDac(ppm=100.0, drift_ppm_per_s=drift)
    dac.play(rate=rate, bits=24, frames=frames, lines=lines, start_s=t0 - 0.2)
    x, _ = dac.render(fs, t0, 2 * fs)
    block = fs // 20
    f_ref = 9973.0 * (1 + 100e-6)
    mids, phs = [], []
    for b in range(0, len(x) - block + 1, block):
        _, ph, _ = fit(x[b:b + block], fs, [f_ref], t0=t0 + b / fs)
        mids.append(t0 + (b + block / 2) / fs)
        phs.append(ph[0])
    phs = np.unwrap(phs)
    c2, c1, _ = np.polyfit(np.array(mids) - t0, phs, 2)
    # phase(t) = 2 pi f (drift 1e-6 t^2 / 2 + ...) about the reference: quadratic term pi f drift 1e-6,
    # linear term 2 pi f drift 1e-6 t0 (the offset grown since the program started)
    assert abs(c2 / (math.pi * 9973.0 * drift * 1e-6) - 1) < 0.01
    assert abs(c1 / (2 * math.pi * 9973.0 * drift * 1e-6 * t0) - 1) < 0.01
    assert abs(float(dac.ppm_at(t0)) - (100.0 + drift * t0)) < 1e-12


def _frequency(x, fs, guess):
    """The tone's frequency from the phase advance between the first and last halves."""
    h = len(x) // 2
    _, p1, _ = fit(x[:h], fs, [guess])
    _, p2, _ = fit(x[h:2 * h], fs, [guess], t0=h / fs)
    dp = (p2[0] - p1[0] + math.pi) % (2 * math.pi) - math.pi
    return guess + dp / (2 * math.pi * h / fs)


def test_sinusoidal_jitter_sidebands():
    # 250 ps peak (500 ps peak to peak) at 3 kHz on a 20 kHz tone: each sideband 20 log10(pi f J) under it, J the
    # peak [Dunn AN-5 p.22, eq. 7; design T25]; -96.1 dB [design Appendix B]
    rate = fs = 96000
    dac = SimulatedDac(jitter_sine=(250e-12, 3000.0))
    frames, lines, _, _ = tone(rate, 24, 20000.0, -1.0, seconds=2.0)
    dac.play(rate=rate, bits=24, frames=frames, lines=lines, start_s=0.0)
    x, _ = dac.render(fs, 0.25, fs)
    amps, _, _ = fit(x, fs, [20000.0, 17000.0, 23000.0], t0=0.25)
    assert abs(db(math.pi * 20000 * 250e-12) - JITTER_EACH_DB) < 0.05
    for side in amps[1:]:
        assert abs(db(side / amps[0]) - JITTER_EACH_DB) < 0.1


def test_random_jitter_pair():
    # 3.5 ns RMS of white timing noise on 12 kHz: the sidebands to half the DAC's rate sum to 20 log10(2 pi f J)
    # [Dunn AN-5 p.23, eq. 9]; -71.6 dB [design Appendix B, T25]
    rate, fs = 48000, 96000
    dac = SimulatedDac(jitter_rms_s=3.5e-9, seed=3)
    frames, lines, _, _ = tone(rate, 24, 12000.0, -1.0, seconds=2.0)
    dac.play(rate=rate, bits=24, frames=frames, lines=lines, start_s=0.0)
    x, _ = dac.render(fs, 0.25, fs)
    amps, _, resid = fit(x, fs, [12000.0], t0=0.25)
    spec = np.abs(np.fft.rfft(resid)) ** 2
    f = np.fft.rfftfreq(len(resid), 1 / fs)
    band = spec[(f > 0) & (f < rate / 2)].sum() * 2 / len(resid) ** 2    # power of the remainder up to rate / 2
    assert abs(10 * math.log10(band / (amps[0] ** 2 / 2)) - JITTER_PAIR_DB) < 0.2


def test_dithered_floor_is_the_codes_own():
    # 16-bit TPDF-dithered 997 Hz rendered at 0 ppm, 44.1 kHz into 48 kHz: the floor is the codes' own
    # quantisation noise (the second resampler adds nothing of its own)
    rate, fs = 44100, 48000
    dac = SimulatedDac(full_scale_v=2.0)
    frames, lines, codes, _ = tone(rate, 16, 997.0, -1.0, seconds=2.0, dither=True)
    dac.play(rate=rate, bits=16, frames=frames, lines=lines, start_s=0.0)
    x, _ = dac.render(fs, 0.25, fs)
    t = 0.25 + np.arange(fs) / fs
    peak = 2.0 * math.sqrt(2)
    lines_v = peak * 10 ** (-1 / 20) * np.cos(2 * np.pi * 997.0 * t + 0.3)
    got = _band_power(x - lines_v, fs, 20.0, 20000.0)
    k = np.arange(int(0.25 * rate), int(1.25 * rate))
    err = (codes[k, 0] / 2 ** 15 - 10 ** (-1 / 20) * np.cos(2 * np.pi * 997.0 / rate * k + 0.3)) * peak
    want = _band_power(err, rate, 20.0, 20000.0)
    assert abs(10 * math.log10(got / want)) < 0.3
    # and it is the 16-bit dithered floor: 3 LSB^2 / 12 spread to half the rate, in 20 Hz to 20 kHz (triangular
    # dither's 1/6 and the rounding's 1/12 [AES17 5.1.3; Dunn AN-5 p.109])
    lsb = peak / 2 ** 15
    assert abs(10 * math.log10(want / (lsb ** 2 / 4 * 19980 / (rate / 2)))) < 0.3


def _band_power(x, fs, lo, hi):
    spec = np.abs(np.fft.rfft(x)) ** 2
    f = np.fft.rfftfreq(len(x), 1 / fs)
    return spec[(f >= lo) & (f <= hi)].sum() * 2 / len(x) ** 2


def test_filter_responses_as_defined():
    rate = 44100
    f = np.array([1000.0, 10000.0, 20000.0, 0.55 * rate])
    mag = {name: 20 * np.log10(np.abs(filter_response(name, f, rate))) for name in FILTERS}
    # the four kinds of [design 13.1], as the simulator defines them (the figures are its own definitions)
    # sharp: flat to 0.4535 of the rate within 0.0001 dB, 100 dB down from half the rate
    assert np.all(np.abs(mag["sharp"][:3]) <= 1e-4)
    assert mag["sharp"][3] <= -100 + 1e-9
    assert abs(20 * np.log10(abs(filter_response("sharp", 0.4535 * rate, rate)))) <= 1e-4
    assert 20 * np.log10(abs(filter_response("sharp", 0.5 * rate, rate))) <= -100 + 1e-9
    # slow: about -3 dB near 0.45 of the rate, gentle, images 10 to 40 dB down near 0.55
    assert abs(mag["slow"][0]) < 1e-6 and -0.01 < mag["slow"][1] < 0
    assert -4.0 < mag["slow"][2] < -2.0
    assert abs(20 * np.log10(abs(filter_response("slow", 0.45 * rate, rate))) + 3.01) < 0.01
    assert -40 < mag["slow"][3] < -10
    # minimum: the sharp magnitude with a phase that is not linear (more delay near the band edge)
    assert np.allclose(mag["minimum"], mag["sharp"], atol=1e-12)
    ph = np.unwrap(np.angle(filter_response("minimum", np.array([0.0, 500.0, 1000.0, 19500.0, 20000.0]), rate)))
    gd_low = -(ph[2] - ph[1]) / (2 * np.pi * 500.0)
    gd_edge = -(ph[4] - ph[3]) / (2 * np.pi * 500.0)
    assert 0 < gd_low < gd_edge
    # none: a zero-order hold, sin x / x with images unattenuated
    want = 20 * np.log10(np.abs(np.sinc(f / rate)))
    assert np.allclose(mag["none"], want, atol=1e-9)
    assert abs(mag["none"][3] - 20 * math.log10(math.sin(0.55 * math.pi) / (0.55 * math.pi))) < 1e-9


def test_minimum_phase_is_causal():
    # the minimum phase is the Hilbert transform of the log magnitude: its impulse response starts at zero time
    x, h = interp.impulse(lambda u: filter_response("minimum", u, 1.0), 2.0, period=1 << 12)
    e = h ** 2
    assert e[x < -0.5].sum() < 1e-8 * e.sum()
    # the sharp filter's (zero phase) is symmetric, so the same test fails for it
    x, h = interp.impulse(lambda u: filter_response("sharp", u, 1.0), 2.0, period=1 << 12)
    assert (h[x < -0.5] ** 2).sum() > 1e-3 * (h ** 2).sum()
    # and the interpolator's reach follows: a minimum-phase filter rings on after an instant, hardly before it
    plan = interp.Plan(lambda u: filter_response("minimum", u, 1.0), 0.6)
    assert plan.pre < plan.post / 4


def test_each_filter_through_both_paths():
    # a 10 kHz tone in closed form, and the same codes with no lines (all through the interpolator), both read the
    # filter's response; 44.1 kHz into 48 kHz
    rate, fs = 44100, 48000
    frames, lines, _, _ = tone(rate, 24, 10000.0, -1.0, seconds=1.0)
    for name in FILTERS:
        h = filter_response(name, 10000.0, rate)
        want = 10 ** (-1 / 20) * 2.0 * math.sqrt(2) * abs(h)
        for given in (lines, []):
            dac = SimulatedDac(filter=name)
            dac.play(rate=rate, bits=24, frames=frames, lines=given, start_s=0.0)
            x, _ = dac.render(fs, 0.2, 24000)
            amps, phases, _ = fit(x, fs, [10000.0], t0=0.2)
            # both paths apply the filter as defined
            assert abs(db(amps[0] / want)) < 1e-5, (name, bool(given))
            # phase at analyzer time 0.2 s: the cosine's own plus the filter's
            ref = (2 * math.pi * 10000.0 * 0.2 + 0.3 + np.angle(h) + math.pi) % (2 * math.pi) - math.pi
            assert abs((phases[0] - ref + math.pi) % (2 * math.pi) - math.pi) < 1e-6, (name, bool(given))


def test_zero_order_hold_images():
    # a 'none' filter's image of 1 kHz at 44.1 kHz appears at rate - f at sin x / x level (and rate + f too)
    rate, fs = 44100, 96000
    frames, lines, _, _ = tone(rate, 24, 1000.0, -1.0, seconds=1.0)
    for given in (lines, []):
        dac = SimulatedDac(filter="none")
        dac.play(rate=rate, bits=24, frames=frames, lines=given, start_s=0.0)
        x, _ = dac.render(fs, 0.2, 48000)
        amps, _, _ = fit(x, fs, [1000.0, rate - 1000.0, rate + 1000.0], t0=0.2)
        a = 10 ** (-1 / 20) * 2.0 * math.sqrt(2)
        tol = 0.001 if given else 0.05
        assert abs(db(amps[0] / (a * np.sinc(1000 / rate)))) < tol
        assert abs(db(amps[1] / (a * abs(np.sinc((rate - 1000) / rate))))) < tol
        assert abs(db(amps[2] / (a * abs(np.sinc((rate + 1000) / rate))))) < tol
    # the sharp filter leaves the image 100 dB down
    dac = SimulatedDac(filter="sharp")
    dac.play(rate=rate, bits=24, frames=frames, lines=lines, start_s=0.0)
    x, _ = dac.render(fs, 0.2, 48000)
    amps, _, _ = fit(x, fs, [1000.0, rate - 1000.0], t0=0.2)
    assert abs(db(amps[1] / amps[0]) + 100) < 0.01


def test_interpolator_alone():
    # the interpolator rebuilds a band-limited sequence at arbitrary instants, through the sharp filter's flat band
    # (cut at half the rate, so the -100 dB images are left out)
    plan = interp.Plan(lambda u: filter_response("sharp", u, 1.0), 0.5)
    k = np.arange(-60000, 62000)
    vals = np.stack([np.cos(2 * np.pi * 0.0613 * k + 0.4), np.sin(2 * np.pi * 0.4511 * k)], axis=1)
    p = np.sort(np.random.default_rng(2).uniform(100, 1900, 3000))
    got = interp.interpolate(vals, -60000, p, plan)
    want = np.stack([np.cos(2 * np.pi * 0.0613 * p + 0.4), np.sin(2 * np.pi * 0.4511 * p)], axis=1)
    assert np.max(np.abs(got - want)) < 1e-6
    # unsorted positions give the same values in their own order
    back = interp.interpolate(vals, -60000, p[::-1], plan)
    assert np.array_equal(back, got[::-1])
    # frames outside the values count as nothing
    far = np.array([-60000.0 - 2 * plan.back, 62000.0 + 2 * plan.ahead])
    assert np.all(np.abs(interp.interpolate(vals, -60000, far, plan)) < 1e-12)


def test_same_seed_same_output_and_spans_join():
    def make(seed):
        d = SimulatedDac(seed=seed, ppm=-23.0, wander_ppm=0.5, wander_hz=0.5, noise_v=3e-6, jitter_rms_s=1e-9,
                         jitter_sine=(1e-9, 700.0), a3=1e-3)
        frames, lines, _, _ = tone(48000, 16, 997.0, -6.0, seconds=2.0, dither=True)
        d.play(rate=48000, bits=16, frames=frames, lines=lines, start_s=0.1)
        return d
    fs, n = 48000, 9000
    one = make(7).render(fs, 0.5, 2 * n)
    again = make(7).render(fs, 0.5, 2 * n)
    other = make(8).render(fs, 0.5, 2 * n)
    assert np.array_equal(one[0], again[0]) and np.array_equal(one[1], again[1])
    assert not np.allclose(one[0], other[0])
    # two consecutive spans join without a step: together they are the one long span
    d = make(7)
    a = d.render(fs, 0.5, n)
    b = d.render(fs, 0.5 + n / fs, n)
    joined = np.concatenate([a[0], b[0]])
    assert np.max(np.abs(joined - one[0])) < 1e-9 * np.max(np.abs(one[0]))
    assert abs(d.now_s - (0.5 + 2 * n / fs)) < 1e-12


def test_start_and_stop_are_band_limited():
    rate, fs = 44100, 48000
    dac = SimulatedDac()
    frames, lines, _, _ = tone(rate, 24, 997.0, -1.0, seconds=5.0)
    dac.play(rate=rate, bits=24, frames=frames, lines=lines, start_s=0.1)
    dac.stop(0.3)
    x, _ = dac.render(fs, 0.0, int(0.5 * fs))
    t = np.arange(len(x)) / fs
    peak = 2.0 * math.sqrt(2) * 10 ** (-1 / 20)
    # silent before, but for the linear-phase filter's pre-ringing (2e-3 of the peak 1 ms ahead, 2e-4 at 2 ms)
    assert np.max(np.abs(x[t < 0.098])) < 1e-3 * peak
    assert np.max(np.abs(x[t > 0.302])) < 1e-3 * peak       # and after
    mid = (t > 0.15) & (t < 0.25)
    assert abs(np.max(np.abs(x[mid])) / peak - 1) < 1e-3
    # the closed form and the codes alone agree across the play's edges, so no step where one hands to the other
    dac2 = SimulatedDac()
    dac2.play(rate=rate, bits=24, frames=frames, lines=[], start_s=0.1)
    dac2.stop(0.3)
    y, _ = dac2.render(fs, 0.0, int(0.5 * fs))
    assert np.max(np.abs(x - y)) < 1e-6 * peak
    # a minimum-phase filter does not ring ahead of the start at all
    dac4 = SimulatedDac(filter="minimum")
    dac4.play(rate=rate, bits=24, frames=frames, lines=lines, start_s=0.1)
    w, _ = dac4.render(fs, 0.0, int(0.2 * fs))
    assert np.max(np.abs(w[np.arange(len(w)) / fs < 0.099])) < 1e-6 * peak
    # a length plays that many frames
    dac3 = SimulatedDac()
    dac3.play(rate=rate, bits=24, frames=frames, lines=lines, start_s=0.0, length=4410)
    z, _ = dac3.render(fs, 0.0, int(0.2 * fs))
    assert np.max(np.abs(z[int(0.102 * fs):])) < 1e-3 * peak
    assert np.max(np.abs(z[int(0.01 * fs):int(0.09 * fs)])) > 0.99 * peak


def test_nonlinearity_and_gain_error():
    rate = fs = 48000
    a2, a3 = 0.01, 0.02
    full = 2.0 * math.sqrt(2)
    dac = SimulatedDac(a2=a2, a3=a3, gain_error_db=lambda level: -0.5 if level < -5 else 0.0)
    frames, lines, _, _ = tone(rate, 24, 1000.0, -1.0, seconds=1.0, other=True)
    dac.play(rate=rate, bits=24, frames=frames, lines=lines, start_s=0.0)
    left, right = dac.render(fs, 0.2, 24000)
    amps, _, _ = fit(left, fs, [1000.0, 2000.0, 3000.0], t0=0.2)
    a = full * 10 ** (-1 / 20)
    # y = v + a2 v^2 / P + a3 v^3 / P^2: second harmonic a2 A^2 / 2P, third a3 A^3 / 4P^2, the tone gains 3 a3 A^3 / 4P^2
    # (cos^2 and cos^3 expanded: worked here)
    assert abs(db(amps[1] / (a2 * a * a / (2 * full)))) < 0.001
    assert abs(db(amps[2] / (a3 * a ** 3 / (4 * full ** 2)))) < 0.001
    assert abs(db(amps[0] / (a + 3 * a3 * a ** 3 / (4 * full ** 2)))) < 0.001
    # the right channel's line is 6 dB lower, so it takes the gain error of its level (-0.5 dB) before the law
    r_amps, _, _ = fit(right, fs, [1000.0], t0=0.2)
    b = a / 2 * 10 ** (-0.5 / 20)
    assert abs(db(r_amps[0] / (b + 3 * a3 * b ** 3 / (4 * full ** 2)))) < 0.001


def test_nonlinear_products_do_not_fold_back():
    # 10 kHz at 48 kHz: the third harmonic (30 kHz) is past half the analyzer's rate and must not come back at 18 kHz
    rate = fs = 48000
    a3 = 0.05
    dac = SimulatedDac(a3=a3)
    frames, lines, _, _ = tone(rate, 24, 10000.0, -1.0, seconds=1.0)
    dac.play(rate=rate, bits=24, frames=frames, lines=lines, start_s=0.0)
    x, _ = dac.render(fs, 0.2, 24000)
    amps, _, _ = fit(x, fs, [10000.0, 18000.0], t0=0.2)
    full = 2.0 * math.sqrt(2)
    folded = a3 * (full * 10 ** (-1 / 20)) ** 3 / (4 * full ** 2)
    assert amps[1] < folded * 10 ** (-80 / 20)


def test_noise_level_and_capture_floor():
    fs = 96000
    dac = SimulatedDac(noise_v=10e-6, seed=4)
    x, _ = dac.render(fs, 0.0, fs)
    assert abs(10 * math.log10(_band_power(x, fs, 20, 20000) / 10e-6 ** 2)) < 0.2
    quiet = SimulatedDac()
    left, right = capture(quiet, fs, 0.0, fs, analyzer_noise_dbv=-116.0, seed=2)
    for ch in (left, right):
        assert abs(10 * math.log10(_band_power(ch, fs, 20, 20000)) + 116.0) < 0.2
    assert not np.allclose(left, right)


def test_volts_caches_one_render_per_span():
    dac = SimulatedDac(noise_v=1e-6)
    calls = []
    real = dac._reconstruct

    def counted(span):
        calls.append(span.n)
        return real(span)
    dac._reconstruct = counted
    left = dac.volts("L", 48000, 1.0, 4800)
    right = dac.volts("IN R", 48000, 1.0, 4800)
    assert len(calls) == 1 and not np.array_equal(left, right)
    dac.volts("L", 48000, 1.1, 4800)
    assert len(calls) == 2


def test_truth_and_wander():
    gain = lambda level: 0.0  # noqa: E731
    dac = SimulatedDac(name="Test DAC", full_scale_v=4.0, ppm=12.5, drift_ppm_per_s=0.01, wander_ppm=0.3,
                       wander_hz=0.05, seed=9, filter="slow", noise_v=1e-6, a2=1e-4, a3=2e-4, gain_error_db=gain,
                       jitter_sine=(1e-9, 50.0), jitter_rms_s=2e-12, channel_gain_db=(0.0, -0.1))
    frames, lines, _, _ = tone(48000, 24, 997.0, -1.0, seconds=0.5)
    dac.play(rate=48000, bits=24, frames=frames, lines=lines, start_s=0.0)
    tr = dac.truth
    for key, val in (("name", "Test DAC"), ("full_scale_v", 4.0), ("ppm", 12.5), ("drift_ppm_per_s", 0.01),
                     ("wander_ppm", 0.3), ("wander_hz", 0.05), ("seed", 9), ("filter", "slow"), ("noise_v", 1e-6),
                     ("a2", 1e-4), ("a3", 2e-4), ("gain_error_db", gain), ("jitter_sine", (1e-9, 50.0)),
                     ("jitter_rms_s", 2e-12), ("channel_gain_db", (0.0, -0.1))):
        assert tr[key] == val, key
    assert tr["play"]["rate"] == 48000 and tr["play"]["bits"] == 24 and tr["play"]["lines"] == lines
    # the wander: slow (below wander_hz) and of the RMS set
    assert all(0 < p["hz"] <= 0.05 for p in tr["wander_parts"])
    t = np.linspace(0, 4000, 400001)
    w = dac.ppm_at(t) - 12.5 - 0.01 * t
    assert abs(np.sqrt(np.mean(w ** 2)) / 0.3 - 1) < 0.1
    # dac_time is the integral of the offset
    d = (dac.dac_time(10.01) - dac.dac_time(9.99)) / 0.02
    assert abs((d - 1) * 1e6 - float(dac.ppm_at(10.0))) < 1e-4


def test_lines_of_and_refusals():
    class L:
        def __init__(self, freq, amp, phase, channel):
            self.freq, self.amp, self.phase, self.channel = freq, amp, phase, channel

    class Sig:
        lines = (L(997, 0.5, 0.1, "L"), L(1994.0, 0.25, -0.2, "R"))
    assert lines_of(Sig()) == [(997.0, 0.5, 0.1, "L"), (1994.0, 0.25, -0.2, "R")]
    dac = SimulatedDac()
    frames, _, _, _ = tone(48000, 16, 997.0, -1.0, seconds=0.1)
    for bad in (dict(rate=0), dict(bits=0), dict(lines=[(30000.0, 0.5, 0.0, "L")]),
                dict(lines=[(997.0, 0.5, 0.0, "C")])):
        kw = dict(rate=48000, bits=16, frames=frames, lines=[], start_s=0.0)
        kw.update(bad)
        try:
            dac.play(**kw)
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted {bad}")
    for bad in (dict(filter="brickwall"), dict(full_scale_v=0.0), dict(noise_v=-1.0)):
        try:
            SimulatedDac(**bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted {bad}")


def test_no_imports_of_the_analysis_or_the_app():
    root = Path(__file__).resolve().parent.parent / "dac" / "sim"
    for name in ("__init__.py", "dac.py", "interp.py"):
        tree = ast.parse((root / name).read_text())
        for node in ast.walk(tree):
            mods = []
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [node.module or ""]
            for m in mods:
                assert not m.startswith(("dac.clock", "app", "scipy", "sounddevice")), (name, m)


# ------------------------------------------------------------------------- the interpolator path against the filters

def multitone(rate, bits, freqs, dbfs_each, *, seconds, phase0=0.2):
    """Codes of several cosines on the left channel (undithered, `bits`) and their lines."""
    n = int(seconds * rate)
    k = np.arange(n)
    amp = 10 ** (dbfs_each / 20)
    scale = 2 ** (bits - 1)
    ideal = np.zeros((n, 2))
    lines = []
    for i, f in enumerate(freqs):
        ph = phase0 + 0.7 * i
        ideal[:, 0] += amp * np.cos(2 * np.pi * np.mod(f / rate * k, 1.0) + ph)
        lines.append((f, amp, ph, "L"))
    codes = np.clip(np.rint(ideal * scale), -scale, scale - 1).astype(np.int64)

    def frames(start, count):
        out = np.zeros((count, 2), dtype=np.int64)
        a, b = max(start, 0), min(start + count, n)
        if b > a:
            out[a - start:b - start] = codes[a:b]
        return out
    return frames, lines


TONES = (20.0, 1000.0, 5000.0, 10000.0, 15000.0, 19000.0, 20000.0)


def test_each_filter_through_both_paths_across_the_band():
    # 1, 10, 19 and 20 kHz (and more) in closed form, and the same codes with no lines (all through the
    # interpolator), at 44.1k into 48k, 48k into 96k, 96k into 48k and 192k into 48k: both read the filter's response,
    # and the sharp and minimum filters read flat within 0.0001 dB to 0.4535 of the rate on both paths [design 13.1]
    fs_pairs = ((44100, 48000), (48000, 96000), (96000, 48000), (192000, 48000))
    for rate, fs in fs_pairs:
        frames, lines = multitone(rate, 24, TONES, -20.0, seconds=0.6)
        for name in FILTERS:
            h = filter_response(name, np.array(TONES), rate)
            want = 10 ** (-20 / 20) * 2.0 * math.sqrt(2) * np.abs(h)
            for given in (lines, []):
                dac = SimulatedDac(filter=name)
                dac.play(rate=rate, bits=24, frames=frames, lines=given, start_s=0.0)
                x, _ = dac.render(fs, 0.3, fs // 10)
                amps, phases, _ = fit(x, fs, list(TONES), t0=0.3)
                for i, f in enumerate(TONES):
                    where = (rate, fs, name, bool(given), f)
                    assert abs(db(amps[i] / want[i])) < 2e-5, where
                    ref = 2 * math.pi * f * 0.3 + lines[i][2] + np.angle(h[i])
                    assert abs((phases[i] - ref + math.pi) % (2 * math.pi) - math.pi) < 3e-6, where
                    if name in ("sharp", "minimum") and f <= 0.4535 * rate:
                        assert abs(db(amps[i] / (want[i] / abs(h[i])))) < 1e-4, where


def test_images_at_055_of_the_rate_through_both_paths():
    # a tone at 0.45 of the rate leaves an image at 0.55 of the rate at the filter's level there, read at 96 kHz
    rate, fs = 44100, 96000
    f = 0.45 * rate
    frames, lines = multitone(rate, 24, (f,), -1.0, seconds=0.6)
    for name in FILTERS:
        rel = abs(filter_response(name, rate - f, rate)) / abs(filter_response(name, f, rate))
        for given in (lines, []):
            dac = SimulatedDac(filter=name)
            dac.play(rate=rate, bits=24, frames=frames, lines=given, start_s=0.0)
            x, _ = dac.render(fs, 0.3, fs // 10)
            amps, _, _ = fit(x, fs, [f, rate - f], t0=0.3)
            tol = 0.2 if rel < 1e-4 else 0.001
            assert abs(db(amps[1] / amps[0]) - db(rel)) < tol, (name, bool(given))


def test_image_phase_below_the_rate_is_reversed():
    # The image at rate - f of cos(2 pi f n / rate + phase) is cos(2 pi (rate - f) n / rate - phase): its phase is the
    # line's reversed, plus the filter's own at rate - f. Read in both paths (the closed form, and the interpolator,
    # which knows nothing of lines); a closed form that kept the phase as it is would be 0.6 rad out here.
    rate, fs = 44100, 96000
    for name, f in (("none", 1000.0), ("slow", 20000.0), ("minimum", 19000.0)):
        frames, lines, _, _ = tone(rate, 24, f, -1.0, seconds=1.0, phase=0.3)
        want = -0.3 + float(np.angle(filter_response(name, rate - f, rate)))
        for given in (lines, []):
            dac = SimulatedDac(filter=name)
            dac.play(rate=rate, bits=24, frames=frames, lines=given, start_s=0.0)
            x, _ = dac.render(fs, 0.2, 48000)
            _, phases, _ = fit(x, fs, [f, rate - f], t0=0.2)
            err = (phases[1] - want + math.pi) % (2 * math.pi) - math.pi
            assert abs(err) < 1e-6, (name, bool(given), err)


def test_noise_through_the_interpolator_keeps_its_level():
    # white codes with no lines (everything through the interpolator) at 44.1k into 48k: the band power in 20 Hz to
    # 20 kHz equals the codes' own, as the sharp filter is flat there (the old kernel read 0.026 dB low)
    rate, fs = 44100, 48000
    n = int(1.6 * rate)
    rng = np.random.default_rng(11)
    codes = np.rint(rng.standard_normal((n, 2)) * 2 ** 20).astype(np.int64)

    def frames(start, count):
        out = np.zeros((count, 2), dtype=np.int64)
        a, b = max(start, 0), min(start + count, n)
        if b > a:
            out[a - start:b - start] = codes[a:b]
        return out
    dac = SimulatedDac(filter="sharp")
    dac.play(rate=rate, bits=24, frames=frames, lines=[], start_s=0.0)
    m = 1 << 15
    x, _ = dac.render(fs, 0.5, m)
    # the codes themselves over the same stretch of time, at their own rate
    k0 = int(0.5 * rate)
    ref = codes[k0:k0 + int(round(m * rate / fs)), 0] / 2 ** 23 * 2.0 * math.sqrt(2)
    got = _band_power(x, fs, 20.0, 20000.0)
    exp_ = _band_power(ref, rate, 20.0, 20000.0)
    assert abs(10 * math.log10(got / exp_)) < 0.002


# ------------------------------------------------------------------------- time, gain at the edges, lines_of

def test_timing_holds_at_a_large_program_time():
    # the same play started at 0 s and at 100 000 s (28 hours on): the residual against the ideal tone is the same
    rate = fs = 96000
    frames, lines, _, _ = tone(rate, 24, 20000.0, -0.9, seconds=1.0)
    res = []
    for start in (0.0, 1e5):
        dac = SimulatedDac()
        dac.play(rate=rate, bits=24, frames=frames, lines=lines, start_s=start)
        x, _ = dac.render(fs, start + 0.5, fs // 10)
        k = np.arange(len(x)) / fs
        ideal = 2.0 * math.sqrt(2) * 10 ** (-0.9 / 20) * np.cos(2 * np.pi * 20000.0 * (0.5 + k) + 0.3)
        res.append(db(np.sqrt(np.mean((x - ideal) ** 2)) / (2.0 * math.sqrt(2))))
    assert res[0] < -140
    assert abs(res[1] - res[0]) < 1.0, res


def test_gain_error_holds_across_start_and_stop():
    # a gain error of -1 dB at every level: the output is the error-free output times 10^(-1/20) everywhere, through
    # the play's start, the closed form's handover and its stop (no step where the closed form takes over)
    rate, fs = 44100, 48000
    frames, lines, _, _ = tone(rate, 24, 997.0, -6.0, seconds=3.0)
    out = []
    for gain in (None, lambda level: -1.0):
        dac = SimulatedDac(gain_error_db=gain)
        dac.play(rate=rate, bits=24, frames=frames, lines=lines, start_s=0.1)
        dac.stop(1.4)
        out.append(dac.render(fs, 0.0, int(1.6 * fs))[0])
    peak = 2.0 * math.sqrt(2) * 10 ** (-6 / 20)
    assert np.max(np.abs(out[1] - 10 ** (-1 / 20) * out[0])) < 1e-6 * peak


def test_lines_of_keeps_only_lines_in_the_codes():
    class L:
        def __init__(self, freq, role):
            self.freq, self.amp, self.phase, self.channel, self.role = freq, 0.1, 0.0, "L", role

    class Sig:
        lines = (L(997, "tone"), L(1994, "harmonic"), L(2991, "imd"), L(50, "own"), L(43103, "image"),
                 L(50.0, "mains"), L(1000.0, "usb"))
    assert [f for f, *_ in lines_of(Sig())] == [997.0, 1994.0, 2991.0, 50.0]


def test_the_second_stages_kernel_is_unchanged_bit_for_bit():
    """The slow run: the stage-2 Kaiser weights. Its window's scale is computed once now; nothing else is kept, since
    the instants never repeat a fraction of a sample. The kernel equals the formula as it was, to the last bit, on
    random offsets, and an interpolation through it equals one through that formula."""
    rng = np.random.default_rng(11)
    x = rng.random((4000, 2 * interp.STAGE2_HALF)) * (2 * interp.STAGE2_HALF) - interp.STAGE2_HALF

    def before(x):
        z = np.clip(x / interp.STAGE2_HALF, -1.0, 1.0)
        return np.sinc(x) * np.i0(interp.STAGE2_BETA * np.sqrt(1.0 - z * z)) / np.i0(interp.STAGE2_BETA)

    assert np.array_equal(interp._stage2(x).view(np.int64), before(x).view(np.int64))
    plan = interp.Plan(lambda u: filter_response("sharp", np.asarray(u) * 48000.0, 48000.0), 2.0)
    vals = rng.standard_normal((3000, 2))
    pos = np.sort(rng.random(5000) * 2900.0 + 50.0)
    now = interp.interpolate(vals, 0, pos, plan)
    old = interp._stage2
    try:
        interp._stage2 = before
        then = interp.interpolate(vals, 0, pos, plan)
    finally:
        interp._stage2 = old
    assert np.array_equal(now.view(np.int64), then.view(np.int64))


# ---- the idle tone as a spread pattern [design 13.1, T29] ------------------------------------------------------------

def _held(dc, seconds=2.0, rate=48000):
    """24-bit codes held at a DC offset of dc LSBs on both channels."""
    codes = np.full((int(seconds * rate), 2), int(dc), dtype=np.int64)

    def frames(start, count):
        out = np.zeros((count, 2), dtype=np.int64)
        a, b = max(start, 0), min(start + count, len(codes))
        if b > a:
            out[a - start:b - start] = codes[a:b]
        return out
    return frames


PATTERN = {"base_hz": 100.0, "hz_per_lsb": 1.0, "dbfs": -100.0, "harmonics": 9, "from_harmonic": 4,
           "from_lsb": 10.0, "to_lsb": 40.0}


def test_idle_pattern_lines_follow_their_law_at_each_offset():
    """The spread idle tone: lines at k x |base_hz + hz_per_lsb x the offset| for k from from_harmonic to harmonics,
    each at its dBFS; nothing at the harmonics either side; silent outside its span of offsets [design 13.1, T29]."""
    fs, n = 48000, 48000                                 # 1 Hz bins: every line of a whole-hertz tone on one
    peak = 2.0 * math.sqrt(2)                            # the default 2 V RMS full scale
    want = 10 ** (PATTERN["dbfs"] / 20) * peak
    for dc in (20, 35):
        dac = SimulatedDac(idle_tone=PATTERN)
        dac.play(rate=48000, bits=24, frames=_held(dc), lines=[], start_s=0.0)
        left, right = dac.render(fs, 0.5, n)
        f0 = 100.0 + dc
        assert dac.idle_tone_hz(dc) == f0
        assert dac.idle_tone_lines(dc) == [k * f0 for k in range(4, 10)]
        for x in (left, right):
            mag = 2 * np.abs(np.fft.rfft(x)) / n
            for k in range(4, 10):
                assert abs(db(mag[int(k * f0)] / want)) < 0.01, (dc, k, db(mag[int(k * f0)] / want))
            for k in (1, 2, 3, 10, 11):                     # harmonics outside the band are not there
                assert mag[int(k * f0)] < 1e-6 * want, (dc, k)
            # nothing between the lines either: the pattern is its listed lines alone
            others = np.ones(len(mag), dtype=bool)
            others[[0] + [int(k * f0) for k in range(4, 10)]] = False
            assert np.max(mag[others]) < 1e-6 * want
    # outside the span of offsets it is silent, and its law lists no lines there
    for dc in (5, 45, -20):
        dac = SimulatedDac(idle_tone=PATTERN)
        assert dac.idle_tone_lines(dc) == []
        dac.play(rate=48000, bits=24, frames=_held(dc), lines=[], start_s=0.0)
        left, _ = dac.render(fs, 0.5, n)
        assert np.max(np.abs(left - left.mean())) < 1e-12 * peak, dc


def test_idle_pattern_closed_form_is_the_sum_of_its_lines():
    from dac.sim.dac import _harmonic_band
    rng = np.random.default_rng(4)
    ph = np.concatenate([rng.uniform(-40.0, 40.0, 5000), 2 * np.pi * np.arange(-5, 6), [1e-14, -1e-13]])
    for lo, hi in ((1, 1), (1, 40), (4, 9), (40, 400), (7, 8)):
        direct = sum(np.cos(k * ph) for k in range(lo, hi + 1))
        assert np.max(np.abs(_harmonic_band(ph, lo, hi) - direct)) < 1e-9 * (hi - lo + 1), (lo, hi)


def test_idle_pattern_harmonics_past_the_cut_are_filtered_not_aliased():
    # lines past the analyzer's cut are filtered off one by one, as the sine's is (the closed form is used only while
    # every line is inside the cut's flat part)
    tone = {"base_hz": 5000.0, "dbfs": -80.0, "harmonics": 6}
    dac = SimulatedDac(idle_tone=tone)
    dac.play(rate=48000, bits=24, frames=_held(0), lines=[], start_s=0.0)
    left, _ = dac.render(48000, 0.5, 48000)
    mag = 2 * np.abs(np.fft.rfft(left)) / 48000
    want = 10 ** (-80 / 20) * 2 * math.sqrt(2)
    for k in range(1, 5):                               # 5 to 20 kHz: inside the cut
        assert abs(db(mag[5000 * k] / want)) < 0.01, k
    assert mag[23000] < 1e-9 * want and mag[18000] < 1e-9 * want    # 25 and 30 kHz would alias to 23 and 18 kHz


def test_idle_pattern_settings_are_checked_and_stated():
    plain = SimulatedDac(idle_tone={"base_hz": 200.0, "dbfs": -140.0})
    assert set(plain.truth["idle_tone"]) == {"base_hz", "dbfs", "hz_per_lsb"}      # a plain tone stays as it was
    assert "harmonics" not in plain.truth["idle_tone_rule"]
    tr = SimulatedDac(idle_tone=PATTERN).truth
    assert tr["idle_tone"] == {k: float(v) if k not in ("harmonics", "from_harmonic") else v
                               for k, v in PATTERN.items()}
    rule = tr["idle_tone_rule"]
    assert "harmonics 4 to 9" in rule and "from 10 LSB to 40 LSB" in rule, rule
    for bad in ({"harmonics": 0}, {"harmonics": 2.5}, {"harmonics": True}, {"from_harmonic": 5, "harmonics": 3},
                {"from_lsb": 5.0, "to_lsb": 1.0}, {"to_lsb": math.inf}, {"ring": 1}):
        try:
            SimulatedDac(idle_tone=dict({"base_hz": 100.0, "dbfs": -100.0}, **bad))
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")
