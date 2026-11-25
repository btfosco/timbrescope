"""Levels: full scale, dBFS, dB SA-CD, the four level figures of a signal, the true peak, gain and compression.

[design 5.1] (the four figures), [design 5.4, 9.2] (dB SA-CD, [SA-CD Part 2 D.2]), [design 9.1] (dBFS, gain in
dB(V/FS), compression at full scale). Plain arithmetic on numpy arrays: of the package it uses dac.thresholds (the
constants) and dac.dither (in figures, for codes not given).

Conventions: "fraction of full scale" is a peak amplitude over 2**(bits-1) (see full_scale for how that departs from
[AES17 3.9, 3.12.1]); only an RMS level against a full-scale sine is called dBFS [AES17 3.12.3], so a full-scale sine
reads 0.00 dBFS and a full-code square +3.01 dBFS ([AES17 3.12.3 NOTE 3]). Peaks are fractions of full scale (or
"dB FS peak" when put in dB by the caller), never "FS", which names an RMS level only [AES17 3.12.2 NOTE 2].
"""
from __future__ import annotations

import math
from typing import Dict, Optional

import numpy as np

from dac import thresholds as _T

# [SA-CD Part 2 D.2; design 5.4]: 0 dB SA-CD is a sine whose peak is half the theoretical maximum DSD level (full
# modulation). Defined once as dac.thresholds.DSD_SACD_REF_AMP; this name is kept as an alias of it.
SACD_REF_AMP = _T.DSD_SACD_REF_AMP

# [design 9.1; Dunn AN-5 pp.84-85]: the gain is read with a tone this far under full scale and scaled back up.
GAIN_TONE_DBFS = -20.0

# [design 5.1]: the true peak is found by oversampling at least this many times, then refined near the largest values.
# The method (FFT interpolation, then Newton steps on the trigonometric interpolant) is the program's own; the three
# numbers are its choices.
TRUE_PEAK_MIN_UP = 16
TRUE_PEAK_REFINE = 8          # how many of the largest crests are refined on the exact interpolant
TRUE_PEAK_NEWTON_STEPS = 6    # Newton steps on the interpolant's slope; it converges in two or three

# The unit of a series (a graph's axis) whose values are fractions of the full-scale peak: never AES17's "FS", which
# names an RMS level only [AES17 3.12.2 NOTE 2], so half the peak code is 0.707 FS, not 0.5.
FRACTION_OF_PEAK = "fraction of full-scale peak"


def full_scale(bits: int) -> float:
    """Full scale of a word of `bits` bits, in LSBs: 2**(bits-1) (the peak of a full-scale sine).

    This is the program's reference, and it departs from [AES17 3.9, 3.12.1] and [design 9.1], which put full scale
    at the highest code, 2**(bits-1) - 1: a sine whose peak just reaches that code reads 20 log10(1 - 2**(1-bits))
    dBFS here: -0.068 dB at 8 bits, -0.0042 dB at 12, -0.00027 dB at 16 and -0.000001 dB at 24. It keeps the lowest
    code, -2**(bits-1), at exactly -1.0 of full scale. [design errata, "Full scale"] accepts the difference: it is
    stated in each result's notes and is not a departure.
    """
    if isinstance(bits, bool) or not isinstance(bits, (int, np.integer)) or not 1 <= bits <= 64:
        raise ValueError(f"a word length must be a whole number of bits from 1 to 64, not {bits!r}")
    return float(2 ** (int(bits) - 1))


def rms_dbfs(x_fs: np.ndarray) -> float:
    """RMS level in dBFS of a signal given as fractions of full scale, against a full-scale sine [AES17 3.12.2, 3.12.3].

    The mean square is taken over every value given: pass one channel at a time. A full-scale sine reads 0.00, a
    full-code square +3.01. Silence (all zeros) has no level in dB and returns minus infinity, for the caller to show
    as a dash with its reason.
    """
    x = np.asarray(x_fs, dtype=np.float64)
    if x.size == 0:
        raise ValueError("an empty signal has no level")
    ms = float(np.mean(x * x))
    if not math.isfinite(ms):
        raise ValueError("the signal holds a value that is not a finite number")
    if ms <= 0.0:
        return float("-inf")
    # a full-scale sine has mean square 1/2
    return 10.0 * math.log10(ms * 2.0)


def _interp_terms(n: int):
    """Angular frequency per sample of each rfft bin, and its weight in the real band-limited interpolant."""
    k = np.arange(n // 2 + 1, dtype=np.float64)
    w = np.full(k.size, 2.0)
    w[0] = 1.0
    if n % 2 == 0:
        w[-1] = 1.0           # the Nyquist bin, split evenly between plus and minus half the rate
    return 2.0 * np.pi * k / n, w


def _refine(X: np.ndarray, omega: np.ndarray, w: np.ndarray, n: int, t0: float, step: float) -> float:
    """The largest |value| of the band-limited (trigonometric) interpolant near time t0 (samples), by Newton steps on
    its slope, kept within one coarse step of where it started. Exact evaluation, so the error is the arithmetic's."""
    a = X * w / n
    nyq = n % 2 == 0

    def derivs(t):
        e = np.exp(1j * omega * t)
        if nyq:
            # the Nyquist term of a real signal is real; its interpolant is X cos(pi t), not X exp(i pi t)
            e[-1] = math.cos(math.pi * t)
            ae = a * e
            y = float(np.sum(ae.real))
            d1 = float(np.sum((1j * omega[:-1] * ae[:-1]).real)) - float(a[-1].real) * math.pi * math.sin(math.pi * t)
            d2 = float(np.sum((-(omega[:-1] ** 2) * ae[:-1]).real)) - float(a[-1].real) * math.pi ** 2 * math.cos(math.pi * t)
            return y, d1, d2
        ae = a * e
        return float(np.sum(ae.real)), float(np.sum((1j * omega * ae).real)), float(np.sum((-(omega ** 2) * ae).real))

    y0, _, _ = derivs(t0)
    best = abs(y0)
    sign = 1.0 if y0 >= 0 else -1.0
    t = t0
    for _ in range(TRUE_PEAK_NEWTON_STEPS):
        y, d1, d2 = derivs(t)
        y, d1, d2 = sign * y, sign * d1, sign * d2
        best = max(best, y)
        if d2 >= 0.0:            # not a crest of |y| here: keep what was found
            break
        dt = -d1 / d2
        t_new = min(max(t + dt, t0 - step), t0 + step)
        if abs(t_new - t) < 1e-12:
            break
        t = t_new
    y, _, _ = derivs(t)
    return max(best, sign * y)


def _true_peak_1d(x: np.ndarray, periodic: bool, up: int) -> float:
    n0 = x.size
    if n0 < 2:
        return float(np.max(np.abs(x))) if n0 else 0.0
    if not periodic:
        # zero-padded to twice its length (and even), so the circular interpolant doesn't wrap one end onto the other
        n = 2 * n0
        x = np.concatenate([x, np.zeros(n - n0)])
    else:
        n = n0
    X = np.fft.rfft(x)
    omega, w = _interp_terms(n)
    k = np.arange(X.size, dtype=np.float64)
    # the coarse grid: the signal delayed by j/up of a sample, for each j, one band-limited fractional delay at a time
    # (memory stays at one signal's length however long it is)
    best = np.abs(x).astype(np.float64)
    where = np.zeros(n, dtype=np.float64)
    for j in range(1, up):
        frac = j / up
        Xj = X * np.exp(1j * 2.0 * np.pi * k * frac / n)
        if n % 2 == 0:
            Xj[-1] = X[-1].real * math.cos(math.pi * frac)
        yj = np.abs(np.fft.irfft(Xj, n))
        better = yj > best
        best[better] = yj[better]
        where[better] = frac
    # refine the largest few crests on the exact interpolant: neighbouring samples of one crest are skipped
    order = np.argsort(best)[::-1]
    peak = float(best[order[0]])
    done = []
    for i in order[: 4 * TRUE_PEAK_REFINE]:
        t0 = float(i) + float(where[i])
        if any(abs(t0 - d) < 1.0 or abs(abs(t0 - d) - n) < 1.0 for d in done):
            continue
        done.append(t0)
        peak = max(peak, _refine(X, omega, w, n, t0, 1.0 / up))
        if len(done) >= TRUE_PEAK_REFINE:
            break
    return peak


def true_peak(x_fs: np.ndarray, periodic: bool = True, up: int = 16) -> float:
    """The peak between samples, as a fraction of full scale, of the band-limited signal the samples define
    [design 5.1]. The program's own method; the check values are the design's [design Appendix B].

    A periodic signal (one period of a loop) is oversampled by FFT zero-padding, `up` times and never fewer than 16,
    and the largest crests are then refined on the exact trigonometric interpolant, so the error is far under 0.005
    dB. A signal that is not periodic is first zero-padded to twice its length; its ends then count as steps to and
    from silence, as a DAC would play them. For [n, channels] input the largest over the channels is returned.
    """
    x = np.asarray(x_fs, dtype=np.float64)
    if x.size == 0:
        raise ValueError("an empty signal has no peak")
    if not np.all(np.isfinite(x)):
        raise ValueError("the signal holds a value that is not a finite number")
    if isinstance(up, bool) or not isinstance(up, (int, np.integer)) or up < 1:
        raise ValueError(f"the oversampling factor must be a whole number, not {up!r}")
    up = max(int(up), TRUE_PEAK_MIN_UP)
    if x.ndim == 1:
        return _true_peak_1d(x, periodic, up)
    if x.ndim == 2:
        return max(_true_peak_1d(np.ascontiguousarray(x[:, c]), periodic, up) for c in range(x.shape[1]))
    raise ValueError("a signal is one channel [n] or several [n, channels]")


def figures(ideal_lsb, codes, bits, peak_formula_fs) -> Dict[str, float]:
    """The four level figures of [design 5.1], each named: a dict with keys peak_formula, largest_sample, true_peak,
    rms_dbfs.

    peak_formula is the caller's peak by formula (from the components' amplitudes), as a fraction of full scale.
    The other three are of the signal as sent, the codes: the largest sample and the true peak as fractions of full
    scale, and the RMS level in dBFS. For [n, channels] codes each is the largest over the channels. When `codes` is
    None the ideal is quantised by the default rule (nearest, ties to even) without dither and read instead; the
    ideal is otherwise not used, the figures being those of what is sent. Callers build LevelFigures(**d).
    """
    fs = full_scale(bits)
    if codes is None:
        if ideal_lsb is None:
            raise ValueError("figures need the codes or the ideal signal")
        from dac.dither import quantise          # a sibling module, plain arithmetic
        codes = quantise(np.asarray(ideal_lsb, dtype=np.float64))
    c = np.asarray(codes, dtype=np.float64)
    if c.size == 0:
        raise ValueError("an empty signal has no level")
    x = c / fs
    if x.ndim == 1:
        rms = rms_dbfs(x)
    elif x.ndim == 2:
        rms = max(rms_dbfs(x[:, ch]) for ch in range(x.shape[1]))
    else:
        raise ValueError("a signal is one channel [n] or several [n, channels]")
    return {
        "peak_formula": float(peak_formula_fs),
        "largest_sample": float(np.max(np.abs(x))),
        "true_peak": float(true_peak(x, periodic=True)),
        "rms_dbfs": float(rms),
    }


def sacd_db(amp_fullmod: float) -> float:
    """A sine's level in dB SA-CD from its peak as a fraction of full modulation: 0.5 is 0 dB SA-CD
    [SA-CD Part 2 D.2]. The Super Audio CD format is 2.8224 MHz; using the same reference at other DSD rates is
    convention, and results say so [design 5.4]."""
    a = float(amp_fullmod)
    if not a > 0.0 or not math.isfinite(a):
        raise ValueError(f"a level in dB needs an amplitude above zero, not {amp_fullmod!r}")
    return 20.0 * math.log10(a / SACD_REF_AMP)


def amp_of_sacd(db: float) -> float:
    """A sine's peak as a fraction of full modulation from its level in dB SA-CD (the inverse of sacd_db)."""
    d = float(db)
    if not math.isfinite(d):
        raise ValueError(f"a level must be a finite number of dB, not {db!r}")
    return SACD_REF_AMP * 10.0 ** (d / 20.0)


def gain_db_v_per_fs(v_rms_at_m20: float) -> float:
    """[design 9.1]: the gain in dB(V/FS), from the output (volts RMS) for a tone at -20 dBFS scaled up 20 dB, as
    [Dunn AN-5 p.85] reads a DAC's gain. [AES17 6.2.2] measures no gain for a digital-to-analogue device ([AES17 5.5.2,
    Table 4 NOTE]): this figure is beside the standard."""
    v = float(v_rms_at_m20)
    if not v > 0.0 or not math.isfinite(v):
        raise ValueError(f"the output at -20 dBFS must be a voltage above zero, not {v_rms_at_m20!r}")
    return 20.0 * math.log10(v) - GAIN_TONE_DBFS


def compression_db(l2_v: float, gain_db_v_fs: float) -> float:
    """[design 9.1]: the compression at full scale, L2 (volts RMS, in dBV) less the gain in dB(V/FS): the comparison
    of the full-scale output with what the gain at -20 dBFS implies [Dunn AN-5 p.94].

    Zero for a DAC linear to full scale; negative when the output at full scale falls short of what its gain at
    -20 dBFS predicts.
    """
    v = float(l2_v)
    if not v > 0.0 or not math.isfinite(v):
        raise ValueError(f"the maximum output level must be a voltage above zero, not {l2_v!r}")
    return 20.0 * math.log10(v) - float(gain_db_v_fs)
