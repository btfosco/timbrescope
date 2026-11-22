"""Measurements on a recorded block: spectrum, level, THD, THD+N, SNR, noise.

The 9 Nov 2026 arithmetic (the raw lobe sum) matched QuantAsylum's application's THD to 0.1 dB on the application's own
saved samples (tube-bench captures/2026-11-09_qa403_usb_trial/summary.txt); since 10 Nov the floor is taken off each
harmonic and one not clear of the noise reads nothing, so the two part near the floor (0.9 dB at -129 dBc, 2.2 at -134)
and agree within 0.14 dB elsewhere; THD counts "Every harmonic bin" reads as the application does. Conventions: levels in dBV
(0 dBV = 1 V RMS), the band 20 Hz-20 kHz unless given, DC removed before analysis."""
from __future__ import annotations

import functools
import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np

# Half-width, in bins, of a bin-centred tone's main lobe per window; harmonics and the fundamental are summed over it.
_LOBE = {"rect": 1, "bartlett": 2, "hamming": 2, "hann": 2, "blackmanharris": 4, "flattop": 5,
         "kaiser5": 2, "kaiser7": 3, "kaiser14": 5,      # Kaiser: the main lobe's null is at sqrt(1 + (beta/pi)^2) bins
         "equiripple": 7}                                # Dolph-Chebyshev at 170 dB: its null at arccosh(10^8.5) / pi = 6.47 bins
EQUIRIPPLE_DB = 170.0                                    # Audio Precision's "Equiripple": every sidelobe this far down by construction; in
                                                         # use about 165 dB (the n+1-point construction loses an end sample to fit n; interpolated above 131072 points)
_KAISER_BETA = {"kaiser5": 5.0, "kaiser7": 7.0, "kaiser14": 14.0}
# The cosine-sum windows' coefficients (Bartlett, the triangle, is the one that isn't), for their leakage shape.
_COSINE_SUMS = {"rect": (1.0,), "hann": (0.5, 0.5), "hamming": (0.54, 0.46),
                "blackmanharris": (0.35875, 0.48829, 0.14128, 0.01168),
                "flattop": (0.21557895, 0.41663158, 0.277263158, 0.083578947, 0.006947368)}
WINDOWS = tuple(_LOBE)                       # the first five are QuantAsylum's list; Blackman-Harris is ours


def window(name: str, n: int) -> np.ndarray:
    """Periodic windows (the FFT convention)."""
    k = 2 * np.pi * np.arange(n) / n
    if name == "hann":
        return 0.5 - 0.5 * np.cos(k)
    if name == "flattop":
        a = (0.21557895, 0.41663158, 0.277263158, 0.083578947, 0.006947368)
        return a[0] - a[1] * np.cos(k) + a[2] * np.cos(2 * k) - a[3] * np.cos(3 * k) + a[4] * np.cos(4 * k)
    if name == "rect":
        return np.ones(n)
    if name == "bartlett":
        return 1 - np.abs(2 * np.arange(n) / n - 1)
    if name == "hamming":
        return 0.54 - 0.46 * np.cos(k)
    if name == "blackmanharris":
        return 0.35875 - 0.48829 * np.cos(k) + 0.14128 * np.cos(2 * k) - 0.01168 * np.cos(3 * k)
    if name in _KAISER_BETA:
        return np.kaiser(n + 1, _KAISER_BETA[name])[:n]          # periodic, as the others
    if name == "equiripple":
        if n <= _CHEB_EXACT:
            return _chebyshev(n + 1, EQUIRIPPLE_DB)[:n]
        # longer: built at _CHEB_EXACT points (where the construction keeps its precision) and interpolated band-limited
        # (its spectrum is a few bins wide, so zero-padding the transform is exact to far under its sidelobes)
        base = _chebyshev(_CHEB_EXACT + 1, EQUIRIPPLE_DB)[:_CHEB_EXACT]
        X = np.fft.rfft(base)
        Y = np.zeros(n // 2 + 1, dtype=complex)
        Y[:len(X)] = X
        if n % 2 == 0 and _CHEB_EXACT % 2 == 0:
            Y[len(X) - 1] *= 0.5
        return np.fft.irfft(Y, n) * n / _CHEB_EXACT
    raise ValueError(f"window {name!r}: choose one of {WINDOWS}")


_CHEB_CACHE: dict = {}
_CHEB_EXACT = 131072                # the Dolph-Chebyshev construction keeps 170 dB up to about this many points


def _chebyshev(m: int, at_db: float) -> np.ndarray:
    """The m-point Dolph-Chebyshev window with every sidelobe at_db down (symmetric, peak 1): the inverse DFT of a
    Chebyshev polynomial sampled round the unit circle (the construction of scipy.signal.windows.chebwin)."""
    key = (m, at_db)
    if key in _CHEB_CACHE:
        return _CHEB_CACHE[key]
    order = m - 1.0
    beta = np.cosh(np.arccosh(10 ** (at_db / 20.0)) / order)
    x = beta * np.cos(np.pi * np.arange(m) / m)
    p = np.zeros(m)
    hi, lo, mid = x > 1, x < -1, np.abs(x) <= 1
    p[hi] = np.cosh(order * np.arccosh(x[hi]))
    p[lo] = (2 * (m % 2) - 1) * np.cosh(order * np.arccosh(-x[lo]))
    p[mid] = np.cos(order * np.arccos(x[mid]))
    if m % 2:
        w = np.real(np.fft.fft(p))
        k = (m + 1) // 2
        w = np.concatenate((w[k - 1:0:-1], w[:k]))
    else:
        w = np.real(np.fft.fft(p * np.exp(1j * np.pi / m * np.arange(m))))
        k = m // 2 + 1
        w = np.concatenate((w[k - 1:0:-1], w[1:k]))
    w = w / np.max(w)
    if len(_CHEB_CACHE) > 8:
        _CHEB_CACHE.clear()
    _CHEB_CACHE[key] = w
    return w


@dataclass
class Spectrum:
    f: np.ndarray            # Hz
    amp: np.ndarray          # volts RMS that a bin-centred tone in this bin would have
    pwr: np.ndarray          # volts squared per bin: sums over a band give the band's power
    fs: int
    window: str
    averages: int = 1        # power spectra averaged into this one (the noise statistics depend on it)
    peak_amp: Optional[np.ndarray] = None   # average_spectra: each bin's largest amplitude in any one block (peak hold)

    @property
    def bin_hz(self) -> float:
        return float(self.f[1])


def spectrum(x: np.ndarray, fs: int, window_name: str = "hann") -> Spectrum:
    x = np.asarray(x, dtype=float)
    n = len(x)
    w = window(window_name, n)
    mag = np.abs(np.fft.rfft((x - x.mean()) * w)) / (n / 2) / np.sqrt(2)
    return Spectrum(np.fft.rfftfreq(n, 1 / fs), mag / w.mean(), mag ** 2 / np.mean(w ** 2), fs, window_name)


def dbv(volts: float) -> float:
    return 20 * np.log10(volts) if volts > 0 else float("-inf")


def db_power(ratio: float) -> float:
    return 10 * np.log10(ratio) if ratio > 0 else float("-inf")


def band_power(s: Spectrum, lo: float = 20.0, hi: float = 20000.0) -> float:
    m = (s.f >= lo) & (s.f <= hi)
    return float(s.pwr[m].sum())


def c_weighting(f: np.ndarray) -> np.ndarray:
    """IEC 61672 C-weighting as a power gain (0 dB at 1 kHz): nearly flat from 31.5 Hz to 8 kHz, so unlike A it keeps
    hum in the reading."""
    f2 = np.asarray(f, dtype=float) ** 2
    rc = (12194.0 ** 2 * f2) / ((f2 + 20.6 ** 2) * (f2 + 12194.0 ** 2))
    return (rc * 10 ** (0.06 / 20)) ** 2


def _itu468_db(f) -> np.ndarray:
    """ITU-R BS.468-4's weighting curve, dB (its closed form, which matches the standard's table within 0.1 dB)."""
    f = np.asarray(f, dtype=float)
    h1 = -4.737338981378384e-24 * f ** 6 + 2.043828333606125e-15 * f ** 4 - 1.363894795463638e-7 * f ** 2 + 1
    h2 = 1.306612257412824e-19 * f ** 5 - 2.118150887518656e-11 * f ** 3 + 5.559488023498642e-4 * f
    with np.errstate(divide="ignore", invalid="ignore"):
        r = 1.246332637532143e-4 * f / np.sqrt(h1 ** 2 + h2 ** 2)
        return 20 * np.log10(np.where(f > 0, r, 1e-30))


_468_AT = {f: float(_itu468_db(np.array([f]))[0]) for f in (1000.0, 2000.0)}


def itu468_weighting(f: np.ndarray, at: float = 1000.0) -> np.ndarray:
    """ITU-R 468 as a power gain, 0 dB at `at`: 1 kHz for the standard curve, 2 kHz for CCIR-ARM (Dolby's: the same
    curve 5.6 dB lower, meant for an average-responding meter; these readings are RMS, as every weighted reading here is)."""
    return 10 ** ((_itu468_db(f) - _468_AT[at]) / 10)


def riaa_weighting(f: np.ndarray, inverse: bool = False) -> np.ndarray:
    """The RIAA playback curve as a power gain, 0 dB at 1 kHz: (1 + s T2) / ((1 + s T1)(1 + s T3)) with T1 = 3180 us,
    T2 = 318 us, T3 = 75 us (+19.3 dB at 20 Hz, -19.6 dB at 20 kHz). inverse: the recording curve."""
    def h2(x):
        w = 2 * np.pi * np.asarray(x, dtype=float)
        return (1 + (w * 318e-6) ** 2) / ((1 + (w * 3180e-6) ** 2) * (1 + (w * 75e-6) ** 2))
    g = h2(f) / h2(1000.0)
    return 1.0 / g if inverse else g


# ITU-R BS.468-4's quasi-peak detector, as the note to its section 2 suggests: full-wave rectification, then two peak
# rectifiers in tandem. The four time constants were fitted to the standard's tone-burst readings (Tables 2 and 3) and
# meet every one of them: 1 ms -15.4 dB, 2 ms -11.4, 5 ms -8.1, 10 ms -6.7, 20 ms -5.8, 50 ms -4.5, 100 ms -3.1,
# 200 ms -1.7; 2, 10 and 100 bursts a second -6.1, -2.8 and -0.25 dB (tests/test_detectors.py).
QP_ATTACK = (0.0011795, 0.12253)      # seconds, the first and the second stage
QP_DECAY = (0.30367, 0.30366)
QP_SETTLE_S = 1.0                     # the reading starts this long in, once the second stage has caught up
EDGE_S = 0.1                          # a record's ends, tapered before it is filtered, aren't read


def quasi_peak(x: np.ndarray, fs: int) -> np.ndarray:
    """The quasi-peak detector's output for x (volts), sample by sample: a steady sine reads its peak."""
    a1, a2 = (1 - math.exp(-1 / (t * fs)) for t in QP_ATTACK)
    d1, d2 = (math.exp(-1 / (t * fs)) for t in QP_DECAY)
    y1 = y2 = 0.0
    out = np.empty(len(x))
    for i, v in enumerate(np.abs(np.asarray(x, dtype=float)).tolist()):
        y1 = y1 + (v - y1) * a1 if v > y1 else y1 * d1
        y2 = y2 + (y1 - y2) * a2 if y1 > y2 else y2 * d2
        out[i] = y2
    return out


RESAMPLE_REACH = 128                # the resampler's kernel reaches this many samples either side ...
RESAMPLE_ATTEN_DB = 140.0           # ... a Kaiser-windowed sinc whose own error stays under this


def sinc_at(x: np.ndarray, p: np.ndarray, reach: int = 64, atten_db: float = 120.0) -> np.ndarray:
    """x's band-limited value at fractional sample positions p (a Kaiser-windowed sinc reaching `reach` samples either
    side; positions near the ends are read against the record reflected there)."""
    x = np.asarray(x, dtype=float)
    p = np.asarray(p, dtype=float)
    beta = 0.1102 * (atten_db - 8.7)
    q = np.arange(-reach + 1, reach + 1)
    i = np.floor(p).astype(int)
    t = (p - i)[:, None] - q[None, :]
    idx = i[:, None] + q[None, :]
    idx = np.where(idx < 0, -idx, idx)
    idx = np.where(idx >= len(x), 2 * (len(x) - 1) - idx, idx)
    w = np.i0(beta * np.sqrt(np.clip(1 - (t / reach) ** 2, 0, 1))) / np.i0(beta)
    return np.sum(x[np.clip(idx, 0, len(x) - 1)] * np.sinc(t) * w, axis=1)


TRUE_PEAK_UP = 16                   # true peak: looked for between samples at a sixteenth of a sample
TRUE_PEAK_REACH = 64                # ... with sinc_at's interpolator, which reaches this many samples either side
TRUE_PEAK_SCAN_ABOVE = 1024         # more flat-run ends than this and than one sample in TRUE_PEAK_SCAN_EVERY (a long
TRUE_PEAK_SCAN_EVERY = 16           # hard-limited file): the whole waveform is read a sixteenth of a sample apart instead
                                    # (_scan_peak), in chunks, which is then the quicker


@functools.lru_cache(maxsize=4)
def _phase_kernels(up: int, reach: int = TRUE_PEAK_REACH, atten_db: float = 120.0) -> np.ndarray:
    """sinc_at's weights for positions a whole number of 1/up of a sample past a sample: row j, column c is the weight
    of x[i - reach + 1 + c] at position i + j / up (the same numbers sinc_at computes there)."""
    beta = 0.1102 * (atten_db - 8.7)
    q = np.arange(-reach + 1, reach + 1)
    t = (np.arange(up) / up)[:, None] - q[None, :]
    w = np.i0(beta * np.sqrt(np.clip(1 - (t / reach) ** 2, 0, 1))) / np.i0(beta)
    k = np.sinc(t) * w
    k.flags.writeable = False
    return k


def _extended(x: np.ndarray, periodic: bool, reach: int = TRUE_PEAK_REACH) -> np.ndarray:
    """x with reach + 1 samples added at each end: the loop round again (periodic), or the record reflected there (as
    sinc_at reads it). ext[reach + 1 + i] is x[i]."""
    n = len(x)
    idx = np.arange(-reach - 1, n + reach + 1)
    if periodic:
        idx = idx % n
    else:
        idx = np.where(idx < 0, -idx, idx)
        idx = np.where(idx >= n, 2 * (n - 1) - idx, idx)
        idx = np.clip(idx, 0, n - 1)
    return x[idx]


def _on_grid(ext: np.ndarray, units: np.ndarray, up: int, reach: int = TRUE_PEAK_REACH) -> np.ndarray:
    """The band-limited values at positions units / up (whole numbers of 1/up of a sample; ext as _extended made it)."""
    kern = _phase_kernels(up, reach)
    i, j = np.divmod(units, up)
    q = np.arange(-reach + 1, reach + 1)
    out = np.empty(len(units))
    for a in range(0, len(units), 4096):
        b = a + 4096
        idx = (reach + 1 + i[a:b])[:, None] + q[None, :]
        out[a:b] = np.einsum("ij,ij->i", ext[idx], kern[j[a:b]])
    return out


def _scan_peak(x: np.ndarray, periodic: bool, reach: int = TRUE_PEAK_REACH) -> Tuple[float, int]:
    """true_peak for a loop, or a waveform with too many flat runs to look round each end (a long hard-limited file): every
    position a sixteenth of a sample apart, by FFT convolution in chunks, with sinc_at's interpolator, the largest
    taken. Not periodic: the positions within reach of either end are left to their samples, as true_peak leaves them."""
    n, up = len(x), TRUE_PEAK_UP
    ext = _extended(x, periodic, reach)
    g = _phase_kernels(up, reach)[:, ::-1]                      # the correlation as a convolution
    C = min(1 << 16, n)
    nfft = 1 << int(math.ceil(math.log2(C + 4 * reach)))
    G = np.fft.rfft(g, nfft, axis=1)
    edge = (not periodic) and n > 4 * reach
    a = np.abs(x)
    best, at = float(a.max()), int(np.argmax(a))
    for c0 in range(0, n, C):
        c1 = min(n, c0 + C)
        seg = ext[c0 + 1:c1 + 2 * reach + 1]                    # ext[reach + 1 + i + q] for i in [c0, c1), q in (-reach, reach]
        y = np.fft.irfft(np.fft.rfft(seg, nfft)[None, :] * G, nfft, axis=1)[:, 2 * reach:2 * reach + (c1 - c0)]
        v = np.abs(y.T)                                         # row i - c0, column j: position i + j / up
        if edge:
            i = c0 + np.arange(c1 - c0)
            v[(i < reach) | (i >= n - reach), 1:] = 0.0          # left to their samples
        k = int(np.argmax(v))
        if v.flat[k] > best:
            best, at = float(v.flat[k]), (c0 + k // up + (1 if k % up >= up // 2 else 0)) % n
    return best, at


def true_peak(x: np.ndarray, candidates: int = 32, periodic: bool = False) -> Tuple[float, int]:
    """The waveform's peak magnitude between its samples, and the sample nearest it: the largest samples (each local
    peak of |x| within 3 dB of the largest, at most `candidates` of them) and both ends of every run of equal samples
    within 3 dB of it (a flat top overshoots at its ends, and its samples all tie, so the largest are all along it)
    looked between, a sixteenth of a sample apart, a sample either side, with sinc_at's band-limited interpolation.
    More run ends than one sample in TRUE_PEAK_SCAN_EVERY (a long hard-limited file): every position is read instead
    (_scan_peak). periodic: x repeats (a loop too long to oversample whole), so every position is read, round its seam
    too (a step there overshoots where no sample is large). Never under the largest sample."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 4:
        k = int(np.argmax(np.abs(x))) if n else 0
        return (float(abs(x[k])) if n else 0.0), k
    a = np.abs(x)
    top = float(a.max())
    if top <= 0:
        return 0.0, 0
    reach = TRUE_PEAK_REACH
    if periodic:
        return _scan_peak(x, True, reach)
    tol = 1e-12 * top
    ap, an, xp, xn = a[:-2], a[2:], x[:-2], x[2:]
    i0, ac, xc = 1, a[1:-1], x[1:-1]
    near = ac >= top / math.sqrt(2)
    same_p, same_n = np.abs(xc - xp) <= tol, np.abs(xc - xn) <= tol
    end = near & (same_p ^ same_n)                                  # either end of a flat run
    loc = np.flatnonzero(near & (ac >= ap) & (ac >= an) & ~same_p & ~same_n) + i0      # local peaks
    ends = np.flatnonzero(end) + i0
    # a crest within the interpolator's reach of either end is read against the record reflected there, which rings:
    # +0.6 dB on a clean tone, +1.1 on short blocks. Those crests are left to their samples (under-read by 0.03 dB at most)
    if n > 4 * reach:
        loc = loc[(loc >= reach) & (loc < n - reach)]
        ends = ends[(ends >= reach) & (ends < n - reach)]
    if len(ends) > max(TRUE_PEAK_SCAN_ABOVE, n // TRUE_PEAK_SCAN_EVERY):
        return _scan_peak(x, False, reach)
    loc = np.concatenate([loc[np.argsort(-a[loc])][:candidates], ends])
    if len(loc) == 0:
        loc = np.array([int(np.argmax(a))])
    ext = _extended(x, False, reach)
    off = np.arange(-TRUE_PEAK_UP, TRUE_PEAK_UP + 1)
    u = ((loc * TRUE_PEAK_UP)[:, None] + off[None, :]).ravel()
    v = np.abs(_on_grid(ext, u, TRUE_PEAK_UP, reach))
    j = int(np.argmax(v))
    if v[j] > top:
        return float(v[j]), int(round(u[j] / TRUE_PEAK_UP)) % n
    return top, int(np.argmax(a))


def true_peak_signed(x: np.ndarray) -> float:
    """true_peak with its sign: the value of the waveform's largest excursion between samples, positive or negative (the
    largest sample's sign could differ from the inter-sample peak's: a +0.998 V sample beside a -1.018 V peak read +1.018)."""
    x = np.asarray(x, dtype=float)
    pk, k = true_peak(x)
    if len(x) < 4:
        return float(x[k]) if len(x) else 0.0
    off = np.arange(-TRUE_PEAK_UP, TRUE_PEAK_UP + 1) / TRUE_PEAK_UP
    v = sinc_at(x, k + off)
    j = int(np.argmax(np.abs(v)))
    return float(math.copysign(pk, v[j])) if abs(v[j]) >= abs(x[k]) * 0.999 else float(math.copysign(pk, x[k]))


def tone_frequency(x: np.ndarray, fs: float, f0: float, rounds: int = 4) -> float:
    """A steady tone's frequency to a small fraction of a bin, from f0 within half a bin of it: a least-squares fit at
    f0 in each half of the record, and the phase the tone gains from one half to the next (repeated: each round's
    error is a small fraction of the last's). Harmonics and noise hardly move it; a fit has no window to bias it."""
    x = np.asarray(x, dtype=float)
    n = len(x) // 2
    for _ in range(rounds):
        ph = []
        for h in (0, 1):
            t = (np.arange(n) + h * n) / fs
            A = np.stack([np.sin(2 * np.pi * f0 * t), np.cos(2 * np.pi * f0 * t), np.ones(n)], axis=1)
            (a, b, _), *_ = np.linalg.lstsq(A, x[h * n:(h + 1) * n], rcond=None)
            ph.append(math.atan2(b, a))
        d = (ph[1] - ph[0] + math.pi) % (2 * math.pi) - math.pi
        f0 = f0 + d / (2 * math.pi * n / fs)
    return float(f0)


def resample_onto_bin(x: np.ndarray, fs: float, f0: float) -> Tuple[np.ndarray, float, int]:
    """The record resampled to a rate a hair under fs at which it holds a whole number k of f0's cycles, so an FFT of
    it with no window has f0 exactly on bin k and its harmonics on 2k, 3k ... (Audio Precision's "frequency
    shifting"): (samples, their rate, k). Band-limited: a Kaiser-windowed sinc reaching RESAMPLE_REACH samples either
    side, its error under RESAMPLE_ATTEN_DB below the signal to 0.46 of the rate; that reach is left off each end."""
    x = np.asarray(x, dtype=float)
    L = RESAMPLE_REACH
    beta = 0.1102 * (RESAMPLE_ATTEN_DB - 8.7)
    n0 = len(x) - 2 * L
    k = int(math.floor(f0 * n0 / fs))
    if k < 2:
        raise ValueError(f"{len(x)} frames hold under two cycles of {f0:g} Hz")
    N = int(math.floor(k * fs / f0))                    # k whole cycles in N frames, N at most n0
    fs_r = f0 * N / k
    step = fs / fs_r
    q = np.arange(-L + 1, L + 1)
    y = np.empty(N)
    for a in range(0, N, 8192):
        j = np.arange(a, min(N, a + 8192))
        p = L + j * step
        i = np.floor(p).astype(int)
        t = (p - i)[:, None] - q[None, :]
        w = np.i0(beta * np.sqrt(np.clip(1 - (t / L) ** 2, 0, 1))) / np.i0(beta)
        y[a:a + len(j)] = np.sum(x[i[:, None] + q[None, :]] * np.sinc(t) * w, axis=1)
    return y, float(fs_r), k


def detector_level(x: np.ndarray, fs: int, kind: str, read: str = "Mean") -> Optional[float]:
    """A signal's level in dBV as a meter with that detector reads it, scaled so that a steady sine reads its RMS:
    "Quasi-peak" (ITU-R BS.468: read "Mean", the mean of the detector's output after its first second, as a needle
    settles on noise, or "Highest", the most it reached after that), or "Average" (the rectified mean, as CCIR-ARM asks
    for). None when the record is too short for the quasi-peak."""
    return detector_level_records([np.asarray(x, dtype=float)], fs, kind, read)


def detector_level_records(records: List[np.ndarray], fs: int, kind: str, read: str = "Mean") -> Optional[float]:
    """detector_level over several contiguous records of the same signal (each filtered by band_signal on its own):
    the meter runs through each record and its readings are pooled, every frame weighing the same, so a join between
    records is never heard (laid end to end, the DC and hum-phase jump at a join read as a click: +2.5 to +6.7 dB on the
    quasi-peak's Highest). Average: the rectified mean over every record's untapered middle. Quasi-peak: the detector's
    output after its first second in each record, pooled; None when no record holds 2 s."""
    k = int(QP_SETTLE_S * fs)
    if kind == "Average":
        num_, den = 0.0, 0
        for x in records:
            x = np.asarray(x, dtype=float)
            e = min(int(EDGE_S * fs), len(x) // 4)     # the record's ends, tapered before filtering (band_signal), are left out:
            y = x[e:len(x) - e] if len(x) > 2 * e + 16 else x    # exactly the tapered length, or short records read 2.5 dB low
            num_ += float(np.sum(np.abs(y)))
            den += len(y)
        return dbv(num_ / den * math.pi / (2 * math.sqrt(2))) if den else None
    qs = []
    for x in records:
        x = np.asarray(x, dtype=float)
        if len(x) < 2 * k:
            continue
        e = min(int(EDGE_S * fs), len(x) // 4)
        qs.append(quasi_peak(x, fs)[k:len(x) - e])
    if not qs:
        return None
    q = np.concatenate(qs)
    return dbv(float(np.max(q) if read == "Highest" else np.mean(q)) / _qp_sine(fs) / math.sqrt(2))


_QP_SINE: dict = {}


def _qp_sine(fs: int) -> float:
    """What the quasi-peak detector settles to on a 1 kHz sine of peak 1 (a little under 1: its first stage charges
    for only part of each half-cycle): the meter is calibrated there, so a steady sine reads its RMS."""
    if fs not in _QP_SINE:
        t = np.arange(int(2 * QP_SETTLE_S * fs)) / fs
        _QP_SINE[fs] = float(np.mean(quasi_peak(np.sin(2 * np.pi * 1000.0 * t), fs)[int(QP_SETTLE_S * fs):]))
    return _QP_SINE[fs]


def band_signal(x: np.ndarray, fs: int, lo: float, hi: float, weighting: str) -> np.ndarray:
    """x as the meter sees it: the band, and the weighting's curve (an amplitude response), applied by FFT. The record
    isn't periodic (the inputs' DC drifts a little as their coupling settles), so its straight-line trend is taken off
    and its ends tapered over EDGE_S first: filtered as it was, the jump from its end to its start came out as a click
    at each end that a quasi-peak meter reads in full."""
    x = np.asarray(x, dtype=float)
    t = np.arange(len(x))
    x = x - np.polyval(np.polyfit(t, x, 1), t) if len(x) > 2 else x - x.mean()
    e = min(int(EDGE_S * fs), len(x) // 4)
    if e > 1:
        ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(e) / e)
        x = x.copy()
        x[:e] *= ramp
        x[len(x) - e:] *= ramp[::-1]
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / fs)
    g = np.sqrt(np.maximum(weighting_gain(weighting, f), 0.0)) * ((f >= lo) & (f <= hi))
    return np.fft.irfft(X * g, len(x))


IEC_T4 = 7950e-6                 # IEC 60098 (1976) amendment's replay pole: a 20.02 Hz high-pass, -3 dB at 20 Hz


def _riaa_h(w, iec: bool = False):
    h = (1 + w * 318e-6) / ((1 + w * 3180e-6) * (1 + w * 75e-6))
    if iec:
        h = h * (w * IEC_T4) / (1 + w * IEC_T4)
    return h


def riaa_complex(f, iec: bool = False) -> np.ndarray:
    """The RIAA playback curve as a complex response, 1 in size at 1 kHz (riaa_response gives it in dB and degrees); with
    `iec` the 1976 IEC replay pole (7950 us) is in, -3.0 dB at 20 Hz, -0.6 at 50 Hz."""
    w = 2j * np.pi * np.asarray(f, dtype=float)
    w1 = 2j * np.pi * 1000.0
    return _riaa_h(w, iec) / abs(_riaa_h(w1, iec))


def riaa_response(f, iec: bool = False) -> Tuple[np.ndarray, np.ndarray]:
    """The RIAA playback curve as a response, (gain in dB, phase in degrees), 0 dB at 1 kHz: what a phono stage is meant to
    do to what a cartridge sends. Its phase is the curve's own (-48.95 degrees at 1 kHz), not set to zero anywhere. `iec`
    adds the 1976 IEC 7950 us replay pole (a stage that has it reads 3 dB down at 20 Hz against the plain curve)."""
    w = 2j * np.pi * np.asarray(f, dtype=float)
    h = _riaa_h(w, iec)
    w1 = 2j * np.pi * 1000.0
    ref = abs(_riaa_h(w1, iec))
    return 20 * np.log10(np.abs(h) / ref), np.degrees(np.angle(h))


_USER_WEIGHTINGS: dict = {}          # "user:<hash>" -> (log10 Hz, dB): curves registered by register_weighting


def register_weighting(points) -> str:
    """A user's weighting curve, [[Hz, dB], ...] (straight lines between, in log frequency; the end values beyond),
    under a name made from its points, for weighting_gain."""
    import hashlib
    import json as _json
    pts = sorted({(float(f), float(db)) for f, db in points if float(f) > 0})
    if len(pts) < 2:
        raise ValueError("a weighting curve needs two points or more")
    key = "user:" + hashlib.sha1(_json.dumps(pts).encode()).hexdigest()[:12]
    _USER_WEIGHTINGS[key] = (np.log10([p[0] for p in pts]), np.array([p[1] for p in pts]))
    return key


def weighting_gain(name: str, f: np.ndarray) -> np.ndarray:
    if "+" in name:                                              # two curves, one after the other: "A+user:1a2b"
        a, b = name.split("+", 1)
        return weighting_gain(a, f) * weighting_gain(b, f)
    if name == "RIAA":
        return riaa_weighting(f)
    if name == "RIAA inv":
        return riaa_weighting(f, inverse=True)
    if name.startswith("user:"):
        lf, db = _USER_WEIGHTINGS[name]
        x = np.log10(np.maximum(np.asarray(f, dtype=float), 1e-6))
        return 10 ** (np.interp(x, lf, db) / 10)                 # a power gain, as the others
    if name == "none":
        return np.ones_like(np.asarray(f, dtype=float))
    if name == "A":
        return a_weighting(f)
    if name == "C":
        return c_weighting(f)
    if name == "468":
        return itu468_weighting(f)
    if name == "ARM":
        return itu468_weighting(f, 2000.0)
    raise ValueError(f"weighting {name!r}: choose none, A, C, 468 or ARM")


def aligned_mean(blocks, starts=None) -> np.ndarray:
    """The blocks averaged in time, each first rolled back by how far after the first it started (modulo the block), so
    anything periodic in the block (a bin-centred tone and its harmonics) adds up whatever the blocks' spacing: without
    that, blocks a hop apart cancel the tone (an eighth of a block at 1 kHz is 90 degrees a block)."""
    blocks = [np.asarray(b, dtype=float) for b in blocks]
    n = len(blocks[0])
    if starts is None or len(starts) != len(blocks):
        return np.mean(blocks, axis=0)
    s0 = int(starts[0])
    return np.mean([np.roll(b, (int(s) - s0) % n) for b, s in zip(blocks, starts)], axis=0)


def average_spectra(blocks, fs: int, window_name: str = "hann", mode: str = "power", weights=None, starts=None) -> Spectrum:
    """One spectrum from several equal blocks. "power" averages the bins' power: the noise floor keeps its level but
    the grass gets steadier, about sqrt(n) less scatter. "sync" averages the blocks in time first (aligned_mean, from
    `starts`, each block's first frame): anything repeating with the block (the analyzer's own tone and its harmonics,
    bin-centred) stays and random noise falls by 10*log10(n) dB, which can lift harmonics out of the noise. Sync needs
    the stimulus periodic in the block, as the analyzer's own bin-centred tones are."""
    blocks = [np.asarray(b, dtype=float) for b in blocks]
    if not blocks or any(len(b) != len(blocks[0]) for b in blocks):
        raise ValueError("average_spectra needs one or more blocks of equal length")
    if mode == "sync":
        sp = spectrum(aligned_mean(blocks, starts), fs, window_name)
        sp.peak_amp = np.max([spectrum(b, fs, window_name).amp for b in blocks], axis=0) if len(blocks) > 1 else None
        return sp
    if mode != "power":
        raise ValueError(f"mode {mode!r}: choose power or sync")
    specs = [spectrum(b, fs, window_name) for b in blocks]
    if weights is not None:
        # a weighted power average (exponential averaging: the newest blocks count most); as many "averages" for the
        # noise statistics as equal weights with the same scatter would be, (sum w)^2 / sum w^2
        w = np.asarray(weights, dtype=float)
        if len(w) != len(specs) or not np.all(w >= 0) or w.sum() <= 0:
            raise ValueError("weights: one non-negative weight per block")
        w = w / w.sum()
        pwr = np.tensordot(w, np.array([sp.pwr for sp in specs]), axes=1)
        amp = np.sqrt(np.tensordot(w, np.array([sp.amp ** 2 for sp in specs]), axes=1))
        eff = max(1, int(round(1.0 / float(np.sum(w ** 2)))))
        return Spectrum(specs[0].f, amp, pwr, fs, window_name, eff, np.max([sp.amp for sp in specs], axis=0))
    pwr = np.mean([sp.pwr for sp in specs], axis=0)
    amp = np.sqrt(np.mean([sp.amp ** 2 for sp in specs], axis=0))
    return Spectrum(specs[0].f, amp, pwr, fs, window_name, len(specs), np.max([sp.amp for sp in specs], axis=0))


def leakage(window_name: str, nu) -> np.ndarray:
    """|W(nu)| / W(0): how much of a tone a window lets into a bin `nu` bins away from it (the large-N limit)."""
    nu = np.asarray(nu, dtype=float)
    if window_name == "bartlett":
        return np.sinc(nu / 2) ** 2
    if window_name in _KAISER_BETA:
        # far out, a Kaiser window's spectrum is its edge step's: the edge over the mean, times |sinc|, within 2 % of the
        # transform from 200 bins on. Read from the 1024-point grid it was 0 past 512 bins (and up to 1.5 times high
        # near there), so a strong hum's far skirt was counted as hiss (26 dB high through Kaiser 5)
        grid, w = _kaiser_leakage(window_name)
        a = np.abs(nu)
        return np.where(a <= _KAISER_FAR, np.interp(a, grid, w), _kaiser_edge(window_name) * np.abs(np.sinc(nu)))
    if window_name == "equiripple":
        grid, w = _kaiser_leakage(window_name)
        return np.interp(np.abs(nu), grid, w, right=float(w[-1]))
    a = _COSINE_SUMS[window_name]
    w = a[0] * np.sinc(nu)
    for m in range(1, len(a)):
        w = w + 0.5 * a[m] * (np.sinc(nu - m) + np.sinc(nu + m))
    return np.abs(w) / a[0]


_KAISER_CACHE: dict = {}
_KAISER_FAR = 128.0                  # bins: past this a Kaiser window's leakage is taken from its edge step (leakage)


@functools.lru_cache(maxsize=None)
def _kaiser_edge(name: str) -> float:
    """A Kaiser window's end value over its mean: the size of the step its far sidelobes come from."""
    w = window(name, 4096)
    return float(w[0] / w.mean())


def _kaiser_leakage(name: str):
    """(offsets in bins, |W| / W(0)) of a Kaiser (or the equiripple) window, from a zero-padded FFT: no closed form as the
    cosine sums have."""
    if name not in _KAISER_CACHE:
        n, pad = (4096, 16) if name == "equiripple" else (1024, 64)
        W = np.abs(np.fft.rfft(window(name, n), n * pad))
        _KAISER_CACHE[name] = (np.arange(len(W)) / pad, W / W[0])
    return _KAISER_CACHE[name]


def enbw(window_name: str) -> float:
    """Equivalent noise bandwidth in bins: a bin-centred tone puts 1/enbw of its power in its own bin."""
    if window_name == "bartlett":
        return 4.0 / 3.0
    if window_name in _KAISER_BETA or window_name == "equiripple":
        w = window(window_name, 4096)
        return float(len(w) * np.sum(w ** 2) / np.sum(w) ** 2)
    a = _COSINE_SUMS[window_name]
    return (a[0] ** 2 + sum(x * x for x in a[1:]) / 2) / a[0] ** 2


def _median_factor(averages: int) -> float:
    """Median over mean of the noise power in one bin of an `averages`-fold power average (chi-squared with 2M degrees
    of freedom): ln 2 exactly for one spectrum, and Wilson-Hilferty's (1 - 1/9M)^3 from two up, nearer 1 the more are
    averaged. (Wilson-Hilferty gives 0.702 for one, where ln 2 is 0.693: floors read 0.06 dB low with it.)"""
    m = max(1, int(averages))
    return float(np.log(2.0)) if m == 1 else (1 - 1 / (9 * m)) ** 3


def _peak_offset(amp: np.ndarray, k: int) -> float:
    """Where a tone peaking in bin k really is, in bins from k: a parabola through the log amplitudes of k-1, k, k+1."""
    if k < 1 or k + 1 >= len(amp):
        return 0.0
    a, b, c = np.log(np.maximum(amp[k - 1:k + 2], 1e-300))
    den = a - 2 * b + c
    return float(np.clip(0.5 * (a - c) / den, -0.5, 0.5)) if den < 0 else 0.0


_KERNEL_POINTS = 4096                # the window's transform is taken at this length: within (1/4096)^2 of any longer one


@functools.lru_cache(maxsize=None)
def _kernel_window(name: str) -> Tuple[np.ndarray, float]:
    w = window(name, _KERNEL_POINTS)
    return w, float(w.sum())


def _kernel(name: str, nu: float) -> float:
    """|W(nu)| / W(0) for the window itself, at any offset nu in bins (its transform taken directly, so exact for every
    window, Kaiser and the equiripple included)."""
    w, total = _kernel_window(name)
    return float(abs(np.dot(w, np.exp(-2j * np.pi * nu * np.arange(len(w)) / len(w)))) / total)


def tone_offset(amp: np.ndarray, k: int, window_name: str) -> float:
    """Where a tone peaking in bin k really is, in bins from k, from the window's own shape: the larger neighbour over
    the peak bin is |W(1 - u)| / |W(u)| for a tone u bins off, solved for u by bisection. The log-parabola
    (_peak_offset) assumes a Gaussian lobe: it read a tone 0.353 bin off as 0.189 through Rectangle and 0.456 through
    Flat top, and the leakage modelled from it was wrong by enough to read THD+N 46 dB high. Through Rectangle a
    bin-centred tone's neighbours hold only noise, and the parabola through them gave random offsets of up to 0.03 bin,
    which switched the leakage model on for leakage that wasn't there (SNR 294 dB); here noise that far down moves u by
    about its own ratio to the tone."""
    if k < 1 or k + 1 >= len(amp) or amp[k] <= 0:
        return 0.0
    a, b, c = float(amp[k - 1]), float(amp[k]), float(amp[k + 1])
    side = 1.0 if c >= a else -1.0
    r = max(a, c) / b

    def g(u):
        return _kernel(window_name, 1.0 - u) / max(_kernel(window_name, u), 1e-300)

    if r <= g(0.0):
        return 0.0
    if r >= 1.0:
        return 0.5 * side
    lo, hi = 0.0, 0.5
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if g(mid) < r:
            lo = mid
        else:
            hi = mid
    return side * 0.5 * (lo + hi)


def _local_noise(pwr: np.ndarray, k: int, lobe: int, span: int = 16) -> float:
    """Noise power per bin around bin k: the median of `span` bins each side of its lobe."""
    v = np.concatenate([pwr[max(1, k - lobe - 1 - span):max(1, k - lobe - 1)], pwr[k + lobe + 2:k + lobe + 2 + span]])
    return float(np.median(v)) if len(v) else 0.0


CLEAN_BINS_MIN = 8          # fewer clean bins than this beside a harmonic: its floor can't be read (_clean_noise)


def _hot_run(hot: np.ndarray, dn: int, up: int, gap: int) -> Tuple[int, int]:
    """(dn, up) widened over the run of `hot` bins (sorted) either side, a gap of at most `gap` bins not ending it."""
    for k in hot[hot > up]:
        if k - up > gap:
            break
        up = int(k)
    for k in hot[hot < dn][::-1]:
        if dn - k > gap or k < 1:
            break
        dn = int(k)
    return dn, up


def _clean_noise(pwr: np.ndarray, k: int, lobe: int, lines: np.ndarray, span: int = 16) -> Tuple[float, int]:
    """(noise power per bin around bin k, how many bins it was read from): the median of the 2 x span bins nearest k,
    within 4 x span either side, that lie outside k's own lobe (and the bin beyond it, as _local_noise) and outside
    `lines` (True where another line's lobe lies: the fundamental's, every other harmonic's, DC's). With a low tone's
    harmonics a few bins apart, _local_noise's 16 bins either side held the neighbouring harmonics' lobes, and the noise
    read was a harmonic: real harmonics read under the noise. (0.0, 0) where no bin is clean."""
    n = len(pwr)
    idx = np.arange(max(1, k - 4 * span), min(n, k + 4 * span + 1))
    idx = idx[(np.abs(idx - k) > lobe + 1) & ~lines[idx]]
    if not len(idx):
        return 0.0, 0
    idx = idx[np.argsort(np.abs(idx - k), kind="stable")[:2 * span]]
    return float(np.median(pwr[idx])), int(len(idx))


def a_weighting(f: np.ndarray) -> np.ndarray:
    """IEC 61672 A-weighting as a power gain (0 dB at 1 kHz)."""
    f2 = np.asarray(f, dtype=float) ** 2
    ra = (12194.0 ** 2 * f2 * f2) / ((f2 + 20.6 ** 2) * np.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2))
                                     * (f2 + 12194.0 ** 2))
    return (ra * 10 ** (2.0 / 20)) ** 2


@dataclass
class ToneResult:
    level_dbv: float                       # RMS over the band, with the whole fundamental even at a band edge
    peak_dbv: float                        # the strongest bin, as a tone level
    freq_hz: float
    thd_db: float
    thdn_db: float
    snr_db: float
    harmonics_dbc: List[Tuple[int, float]] = field(default_factory=list)   # (order, dBc); -inf: under the floor
    fundamental_dbv: float = float("nan")  # the fundamental alone (its main lobe): what a gain or response reading uses
    harmonic_floors_dbc: List[Tuple[int, float]] = field(default_factory=list)   # (order, the noise in its lobe, dBc)
    leakage_dbc: Optional[float] = None    # the tone's modelled leakage left in the band outside the notch, dBc (None: none)
    thd_floor_db: Optional[float] = None   # the harmonics' floors summed, dBc: the noise THD is read against
    thd_bound_db: Optional[float] = None   # the most the harmonics sought could hold and still read as they did, dBc: what THD is under when none stands clear
    notch_hz: Optional[float] = None       # the half-width of the notch round the fundamental THD+N was read with
    residual_dbv: float = float("nan")     # the residuals as levels, whatever `ref` the ratios are against: THD+N's (weighted as it is),
    distortion_dbv: float = float("nan")   # the harmonics THD counts,
    noise_dbv: float = float("nan")        # and the SNR's noise (NaN where the ratio reads nothing)
    harmonics_tried: int = 0               # how many harmonics were sought (each gated for the whole family: analyse_tone_spectrum)
    harmonics_unread: bool = False         # the tone is so few bins up that H2's lobe overlaps its own (THD, THD+N, SNR read nothing), or harmonics_crowded (THD, SNR)
    leakage_over: bool = False             # THD+N or SNR read nothing: the leakage taken off stood over leak_trust() times what it left, or its model missed (below)
    fund_hz: float = float("nan")          # the fundamental's frequency: the bin and its offset, from the window's shape
    leakage_misfit: Optional[float] = None  # how far the leakage model missed the bins it was fitted to (leak_misfit); None: no model, or too few bins to tell
    harmonics_crowded: bool = False        # harmonics_unread because the harmonics' lobes fill the bins between them (no floor to read): THD+N still reads
    spread_hz: Optional[float] = None      # the tone wanders within the block (wow, drift): the half-width, Hz, it spread over and the fundamental was summed over (h times as far past the lobe for the h-th harmonic); None: within the lobe
    spread_crowded: bool = False           # harmonics_crowded because the spread tone's harmonics reach halfway to each other
    spread_over: bool = False              # leakage_over because the spread tone's skirt past the notch is too much of what THD+N or SNR would read
    spread_harmonics: bool = False         # the spread was told by the harmonics, the fundamental still within its lobe
    harmonics_beside: bool = False         # a harmonic beside the tone's skirt can't be told from it (skirt_cross): THD (harmonics_unread) and/or the SNR read nothing

    @property
    def thd_pct(self) -> float:
        return 100 * 10 ** (self.thd_db / 20)

    @property
    def thdn_pct(self) -> float:
        return 100 * 10 ** (self.thdn_db / 20)


def analyse_tone(x: np.ndarray, fs: int, f0: float, lo: float = 20.0, hi: float = 20000.0,
                 window_name: str = "hann", weighting: str = "none", max_harmonic: Optional[int] = None,
                 harm_hi: Optional[float] = None, **kw) -> ToneResult:
    """THD: harmonics 2, 3 ... up to `max_harmonic` and `harm_hi` (default 0.45 fs: everything the analyzer captures,
    whatever the band), each found within 2 bins of h times the measured fundamental and summed over its main lobe,
    less the noise expected there (the median of the bins either side): the floor doesn't count as distortion, and a
    harmonic not clear of it by the gate (analyse_tone_spectrum) reads nothing (-inf). THD+N: everything in the band outside the fundamental's
    notch (+/-10 Hz or its main lobe, whichever is wider; for a tone between bins, as far as its leakage stands out of
    the floor, at most a quarter octave), against the fundamental. SNR: the same without the harmonics. `lo` and `hi`
    are the band filters (for example 22 Hz and 22 kHz). Weighting "A" or "C" applies to the noise only (THD+N and
    SNR), as on an analog analyzer, where the filter follows the notch: the fundamental, the harmonics and the level
    stay unweighted."""
    return analyse_tone_spectrum(spectrum(x, fs, window_name), f0, lo, hi, weighting, max_harmonic, harm_hi, **kw)


LEAK_MODEL_ERR = 1e-3                  # the leakage model taken as good to this share of the leakage in a harmonic's lobe
SPREAD_SHARE = 0.97                    # a tone whose lobe holds under this share of its clean power in the notch is spread (wanders within the block)
SPREAD_HOLD = 0.999                    # a spread tone is summed over the half-width holding this share of it
SPREAD_TAIL = 0.1                      # THD+N and SNR are read where a spread tone's skirt past the notch is at most this share of what they read (0.4 dB)
SPREAD_CLEAR = 1e3                     # and is judged only where it stands this far over the notch's noise
SPREAD_HARM_CLEAR = 30.0               # a harmonic tells of the spread where what it would show past its lobe stands this far over the noise there
SPREAD_HARM_ORDERS = 10                # the harmonics looked at for it
SKIRT_ERR = 0.02                       # a steady harmonic's modelled skirt (_tone_skirt) taken as good to this share of it
# THD+N and SNR are read, for a tone between bins, where the leakage taken off is at most this many times what it leaves,
# per window: the largest ratio at which the model's error still stayed within the reading's own scatter (0.3 dB at
# worst, a single block), measured on tones between bins from 20 Hz to 5 kHz, 16k and 64k points, the noise 90 and 110
# dB under the tone. Hann's skirt is a smooth curve its model follows closely: its SNR read within 0.3 dB up to thirty
# times the noise (1.9 dB low at seventy, a 97 Hz tone). Blackman-Harris's, the flat top's and Kaiser 14's sidelobes
# are tiny but harder to fit: with the leakage at the noise's level the SNR read 2.8, 4.7 and 0.4 dB out. One bound of
# 1 for every window had Hann's THD+N and SNR read nothing where its model is good (a 20 Hz tone, the leakage four
# times the noise) and let those three read dB out. Equiripple's leakage stayed a hundredth of the noise: unmeasured, 1.
LEAK_TRUST = {"hann": 10.0, "blackmanharris": 0.5, "flattop": 0.3, "kaiser14": 0.2}


def leak_trust(window_name: str) -> float:
    """How many times what it leaves the leakage taken off may be, through this window, for THD+N or SNR to be read."""
    return LEAK_TRUST.get(window_name, 1.0)


# The bound above holds only where the model follows the leakage. It can fail to: for a tone a few bins up (31.3 Hz at
# 8192 points, 5.3 bins), its harmonics' lobes leave only far bins to fit, where the offset and the image's phase look
# alike, and the fit walked off (the offset 0.31 bin for a true 0.34). The model then stood twice or half the bins it
# was fitted to, and what it left read THD+N 25 to 28 dB high, THD 51 dB, while the bound passed: the model's own error
# was in what it left. So the model is held against those bins: where it stands LEAK_FIT_OVER times over the noise
# (each bin then within about 15 % of it, by its beat with the noise alone), the median of (power - model) / model is
# within a percent or two when it fits (0.014 at worst, over 5 to 400 bins, 4k to 64k points, 20 Hz to 5 kHz) and was
# 0.37 to 1.0 where it walked off. Past LEAK_MISFIT the model is taken as out by that share of the leakage (a tone
# drifting 500 ppm a block, resampled, missed by 0.26 and still read THD+N right, its leakage far under the rest).
# Where too few fitted bins stand that far over the noise to tell (a 42.6 Hz tone at 8192 points, 7.3 bins up, its
# harmonics' lobes covering the bins near it), it may be out by the whole of it unseen (it read THD+N 29 dB high,
# and a 47 Hz tone's SNR 37 dB low, inside the bound). Either way a harmonic has to stand clear of that error in its
# lobe, and the leakage taken off may be at most LEAK_ERR_TOL / that share times what it leaves, so that the model's
# error moves THD+N or SNR at most 0.4 dB.
LEAK_FIT_OVER = 100.0
LEAK_FIT_BINS = 5                      # fewer such bins: nothing to tell by
LEAK_MISFIT = 0.2
LEAK_ERR_TOL = 0.1


def leak_misfit(pwr: np.ndarray, leak: np.ndarray, fit_bins: np.ndarray, averages: int = 1) -> Optional[float]:
    """How far a leakage model misses the bins it was fitted to: the median of (power - model) / model over those where
    the model stands LEAK_FIT_OVER times over their noise (None: fewer than LEAK_FIT_BINS of them)."""
    if not fit_bins.any():
        return None
    nf = float(np.median(pwr[fit_bins])) / _median_factor(averages)
    m = fit_bins & (leak > LEAK_FIT_OVER * nf)
    if np.count_nonzero(m) < LEAK_FIT_BINS:
        return None
    return float(np.median((pwr[m] - leak[m]) / leak[m]))


# A bin-centred tone's leakage through a window whose sidelobes never vanish (Kaiser, Bartlett) is known but for its
# image's phase, and taking it off leaves two kinds of scatter in what is left: its beat with the noise, 2 Re(L N*) in
# each bin (variance 2 L N, over M averages a Mth of it), and how far the noise in the bins the phase was fitted to
# leaves that phase unsure (the fit's own covariance, times the phase term's reach in the residual's bins). Held only to
# the model's usual error (1e-3 of the leakage), or trusted at any size where the phase was checked, the SNR read 3 to
# 10 dB out through Kaiser 5 at 192 kHz and 8192 points, a device's noise 81 dB under the tone: the leakage 20000 times
# the noise, its beat alone several times it. And where every harmonic to the band's top was sought the phase was fitted
# to 5 bins: a 234.4 Hz tone through Kaiser 7 read the SNR 75.6 dB for 80.9. THD+N and the SNR read only where that
# scatter is at most this share of what they leave, per window: through Kaiser 5 and 7 (tvf sweeps 20 Hz to 2 kHz at 48,
# 96 and 192 kHz, the noise 81 and 107 dB under the tone) every reading kept stayed within about a dB, and those 2 to 6
# dB out stood at 0.75 and over. Bartlett's readings were out by more than this scatter tells (3 dB at 0.36: its
# leakage, 1/k^2 across the whole band, is far the largest), so it is held tighter; none at 0.3 or under was seen out.
LEAK_SCATTER = {"bartlett": 0.3}
LEAK_SCATTER_DEFAULT = 0.7
LEAK_SCATTER_HARMONICS_IN = ("kaiser5", "kaiser7", "bartlett")   # the noise the scatter is worked from keeps the harmonics


def leak_scatter(leak: np.ndarray, info: dict, outside: np.ndarray, wgain: np.ndarray, nf: float,
                 averages: int = 1) -> float:
    """How far taking a bin-centred tone's modelled leakage off may leave the (weighted) residual out, one standard
    deviation: its beat with the noise nf per bin over the residual's bins, and its phase term's own uncertainty."""
    lw = leak[outside]
    gw = wgain[outside]
    beat = 2.0 * float((lw * gw ** 2).sum()) * max(nf, 0.0) / max(int(averages), 1)
    sd = min(float(info.get("phase_sd", math.inf)), 2.0)    # the phase term z = exp(2 i phase) is within -1 .. 1
    cross = info.get("cross")
    ph = sd * float((cross[outside] * gw).sum()) if cross is not None else math.inf
    return math.sqrt(beat + ph * ph)


# A harmonic a few bins up the tone's skirt can't be read by taking the skirt's power off, however well that is
# modelled: the harmonic's phase is locked to the tone's, so its lobe holds the two's cross term as well, 2 Re(X1 X2*),
# which no power model holds. A 27.7 Hz tone at 16384 points through Hann leaves -61 dBc in H2's lobe: H2 at -80 dBc
# read -78.5 to -82.5 dB by the two's phases, and at -85 or -90 it went under its floor while H3 counted (THD -90.3 dB
# for a true -79.6). The cross term is at most 2 g sqrt(p1 P) for a harmonic of power P (skirt_cross gives g, exact
# against the worst phases); a harmonic counts only where that is at most HARM_SKIRT_TOL of it (0.4 dB), and the most it
# could hold unseen is found with it. Where harmonics the skirt hides could hold more than that share of what THD
# counted (or THD counted none), THD reads nothing; where they could hold that share of the SNR's noise, the SNR does.
# For most tones the sidelobes' signs cancel over the lobe and g is tiny (61.3 Hz at 8192 points: H2 readable to
# -109 dBc); on a bin through a cosine-sum window it is nothing.
HARM_SKIRT_TOL = 0.1


_KERNEL_REAL_FAR = 128.0              # bins: the signed kernel of a Kaiser or the equiripple window is tabled to this far


@functools.lru_cache(maxsize=None)
def _kernel_real_table(name: str) -> Tuple[np.ndarray, np.ndarray]:
    """(offsets in bins, W(nu) / W(0) with its sign) of a window with no closed form, taken directly about its centre."""
    n, pad = 1024, 64
    w = window(name, n)
    grid = np.arange(int(_KERNEL_REAL_FAR * pad) + 1) / pad
    return grid, (np.cos(2 * np.pi * np.outer(grid, np.arange(n) - n / 2) / n) @ w) / float(w.sum())


def _kernel_real(name: str, nu) -> np.ndarray:
    """W(nu) / W(0) with its sign, the window's transform taken about its centre (where it is real: every window here is
    symmetric), at offsets nu in bins: the large-N limit, closed form for the cosine sums and Bartlett, tabled for the
    others (past _KERNEL_REAL_FAR a Kaiser window's is its edge step's, as in leakage(); the equiripple's, 170 dB
    down, is taken as nothing there)."""
    nu = np.asarray(nu, dtype=float)
    if name == "bartlett":
        return np.sinc(nu / 2) ** 2
    if name in _COSINE_SUMS:
        a = _COSINE_SUMS[name]
        w = a[0] * np.sinc(nu)
        for m in range(1, len(a)):
            w = w + 0.5 * a[m] * (np.sinc(nu - m) + np.sinc(nu + m))
        return w / a[0]
    grid, tab = _kernel_real_table(name)
    a = np.abs(nu)
    far = _kaiser_edge(name) * np.sinc(nu) if name in _KAISER_BETA else np.zeros_like(nu)
    return np.where(a <= _KERNEL_REAL_FAR, np.interp(a, grid, tab), far)


def skirt_terms(window_name: str, k1: float, lobe: int, kx: np.ndarray, m: np.ndarray):
    """For a tone k1 bins up and harmonics kx bins up (one row of bins m for each): (the tone's kernel squared summed
    over its lobe; its kernel times the harmonic's, bin by bin, for each of the two's four pairings of a line and an
    image, stacked [4, rows, bins]; the harmonic's kernel squared, [rows, bins]). skirt_cross sums them."""
    k0 = int(round(k1))
    m1 = np.arange(max(k0 - lobe, 1), k0 + lobe + 1, dtype=float)
    s1 = float((_kernel_real(window_name, k1 - m1) ** 2).sum())
    kx = np.asarray(kx, dtype=float)[:, None]
    m = np.asarray(m, dtype=float)
    a, b = _kernel_real(window_name, k1 - m), _kernel_real(window_name, k1 + m)
    c, d = _kernel_real(window_name, kx - m), _kernel_real(window_name, kx + m)
    return s1, np.stack([a * c, b * c, a * d, b * d]), c * c


def _skirt_g(s1: float, prod: np.ndarray, c2: np.ndarray) -> float:
    s2 = float(c2.sum())
    if s1 <= 0 or s2 <= 0:
        return 0.0
    return float(np.abs(prod.sum(axis=-1)).sum() / math.sqrt(s1 * s2))


def skirt_cross(window_name: str, k1: float, kx: float, lo: int, hi: int, lobe: int) -> float:
    """g: the most the cross term of a tone k1 bins up (its lobe holding p1) with a harmonic kx bins up (holding P over
    bins lo .. hi) can put in those bins, over 2 sqrt(p1 P), whatever the two's phases: each, and each one's image at
    -f, is the window's real kernel at its offset times a phase that is the same in every bin, so the term is a sum of
    four kernel products, each at most its size."""
    s1, prod, c2 = skirt_terms(window_name, k1, lobe, [kx], np.arange(lo, hi + 1)[None, :])
    return _skirt_g(s1, prod[:, 0], c2[0])


HARMONIC_FALSE = 0.01                  # a harmonic counts where noise alone reaches this seldom (per harmonic)
FAMILY_FALSE = 0.001                   # THD's harmonics: noise alone makes one in no more than this share of measurements
TAIL_ALLOWANCE = 2.5                   # ratio_gate's lognormal floor under-rates a median's low tail at small rates: on one
                                       # Hann spectrum a test asked for 1e-4 or 2e-5 let noise through 1.7 to 2 times as
                                       # often (four averaged: 1.6, 1.7), so a detector held to a rate asks this much less.
                                       # harmonic_gate now models one spectrum's median itself (median_gate), so there
                                       # the allowance only makes the gate stricter than its rate


def z_of(p: float) -> float:
    """The standard normal quantile at p (0.5 < p < 1), by bisection on erfc: no scipy needed."""
    lo, hi = 0.0, 12.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if 0.5 * math.erfc(-mid / math.sqrt(2.0)) < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _gammainc_q(a: float, x: float) -> float:
    """The regularised upper incomplete gamma function Q(a, x) (series below a + 1, continued fraction above): no scipy."""
    if x <= 0:
        return 1.0
    if x < a + 1:
        ap, total, d = a, 1.0 / a, 1.0 / a
        for _ in range(1000):
            ap += 1
            d *= x / ap
            total += d
            if abs(d) < abs(total) * 1e-14:
                break
        return max(0.0, 1.0 - total * math.exp(-x + a * math.log(x) - math.lgamma(a)))
    b = x + 1 - a
    c, d = 1e300, 1.0 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = 1e-300 if abs(d) < 1e-300 else d
        c = b + an / c
        c = 1e-300 if abs(c) < 1e-300 else c
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1) < 1e-14:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def chi2_tail(nu: float, x: float) -> float:
    """P(chi-squared with nu degrees of freedom, over nu, exceeds x)."""
    return _gammainc_q(nu / 2.0, nu * x / 2.0)


@functools.lru_cache(maxsize=None)
def bin_correlation(window_name: str, d: int, n: int = 8192) -> float:
    """|correlation| between the complex amplitudes of bins d apart for white noise through the window: the window's
    squared shape transformed, at d bins (Hann: 0.667 for neighbours, 0.167 two apart; rectangular: none)."""
    w = window(window_name, n)
    w2 = np.fft.rfft(w ** 2)
    return float(abs(w2[d]) / abs(w2[0])) if 0 <= d < len(w2) else 0.0


@functools.lru_cache(maxsize=None)
def lobe_dof(window_name: str, lobe_bins: int, averages: int) -> float:
    """The chi-squared degrees of freedom equivalent to the summed power of lobe_bins adjacent bins of an M-fold power
    average on noise: 2 M lobe_bins^2 / sum |rho(i - j)|^2 over the pairs (2 per bin for independent bins; Hann's
    neighbours are correlated, so its 5-bin lobe is worth 5.7, not 10)."""
    lobe_bins = max(1, int(lobe_bins))
    s = sum(bin_correlation(window_name, abs(i - j)) ** 2 for i in range(lobe_bins) for j in range(lobe_bins))
    return 2.0 * lobe_bins ** 2 * max(1, int(averages)) / s


@functools.lru_cache(maxsize=None)
def noise_rel_sd(window_name: str, noise_bins: int, averages: int, median: bool = True) -> float:
    """The relative scatter of a floor estimate: the median (or mean) of noise_bins bins, each an M-fold power average,
    the window's correlation reducing how many of them are independent: for a mean by the sum of the squared
    correlations over both sides (Hann: 1.94); a median feels it about half as much (the one-sided sum, Hann 1.47, which
    matches Monte Carlo on Hann spectra within 0.25 dB from 1 to 16 averages at 1 % to 0.01 %)."""
    one_sided = sum(bin_correlation(window_name, d) ** 2 for d in range(0, 9))
    m = max(1, int(averages))
    if not median:
        return 1.0 / math.sqrt(max(1.0, int(noise_bins) / (2 * one_sided - 1)) * m)
    s_eff = max(1.0, int(noise_bins) / one_sided)
    c = 1.443 if m == 1 else 1.2533               # the median of exponentials, else of near-Gaussian averages
    return c / math.sqrt(s_eff * m)


_GH_X, _GH_W = np.polynomial.hermite_e.hermegauss(24)
_GH_W = _GH_W / _GH_W.sum()


def ratio_tail(g: float, nu: float, s: float) -> float:
    """P(num / den > g) for num ~ chi-squared(nu)/nu and den the floor estimate, lognormal with mean 1 and relative
    scatter s (its lower tail is what lets noise through), by Gauss-Hermite quadrature over den."""
    if s <= 0:
        return chi2_tail(nu, g)
    sig = math.sqrt(math.log(1 + s * s))
    dens = np.exp(sig * _GH_X - 0.5 * sig * sig)
    return float(sum(w * chi2_tail(nu, g * d) for w, d in zip(_GH_W, dens)))


@functools.lru_cache(maxsize=None)
def ratio_gate(false: float, nu: float, s: float) -> float:
    """How many times its estimated floor a lobe's power has to read for noise alone to pass this seldom: the quantile
    of ratio_tail, by bisection. Checked against Monte Carlo on Hann spectra (1 to 16 averages, 1 % to 0.01 %):
    within 0.35 dB throughout, where a chi-squared quantile for the lobe alone sits 0.9 dB low on one spectrum. Within
    0.35 dB is not within the rate: for a floor that is the median of 32 to 48 bins the lognormal's low tail is too
    light, and on noise one test passed 1.1 to 1.6 times as often as asked on one spectrum at 0.1 % and below, 1.1 to
    2.7 times on 2 to 16 averages (Hann and Blackman-Harris). So on one spectrum harmonic_gate takes median_gate's
    quantile where it is the higher (on noise then 0.7 to 0.9 times the rate with 32 bins, less with fewer or more),
    as the IMD products' gate does (imd.seen_gate); its callers' stated rates hold end to end, where the positions are
    counted generously: THD's noise-made harmonics 0.9 to 1.1 % for 1 %, hum lines 0.8 to 1 % of spectra for 1 %
    (measured before the median model, which only raises the one-spectrum gate)."""
    false = min(max(float(false), 1e-12), 0.5)
    lo, hi = 1.0, 1e6
    for _ in range(300):
        mid = math.sqrt(lo * hi)
        if ratio_tail(mid, nu, s) > false:
            lo = mid
        else:
            hi = mid
        if hi / lo < 1 + 1e-6:
            break
    return float(math.sqrt(lo * hi))


_MEDIAN_Z = np.linspace(-40.0, 25.0, 651)          # a median's quantile u = 1 / (1 + e^-z), from far down its low tail
MEDIAN_BINS_MAX = 32                                # median_gate models a median of up to this many bins (see harmonic_gate)


@functools.lru_cache(maxsize=None)
def median_gate(false: float, nu: float, m: float) -> float:
    """How many times its floor estimate a lobe's power (chi-squared with nu degrees of freedom, over nu) reads with
    noise alone this seldom, the estimate being the median of m independent exponential bins over ln 2 (one spectrum):
    the median's quantile u is Beta((m + 1) / 2, (m + 1) / 2), integrated over, where ratio_gate's lognormal has too
    light a low tail. Only the stretch of u whose weight can move the answer is summed: a few hundred points, not 651."""
    false = min(max(float(false), 1e-12), 0.5)
    a = (m + 1) / 2
    u = 1.0 / (1.0 + np.exp(-_MEDIAN_Z))
    w = np.exp(a * np.log(u) + a * np.log1p(-u) - (2 * math.lgamma(a) - math.lgamma(2 * a)))   # Beta density x du/dz
    dz = float(_MEDIAN_Z[1] - _MEDIAN_Z[0])
    keep = w * dz > false * 1e-6
    w, y = w[keep], (-np.log1p(-u) / math.log(2.0))[keep]     # the median over the mean it estimates
    w = w * dz

    def tail(g: float) -> float:
        return float(sum(wi * chi2_tail(nu, g * yi) for wi, yi in zip(w, y) if nu * g * yi < 1400))
    lo, hi = 1.0, 1e5
    while hi / lo > 1 + 1e-6:
        mid = math.sqrt(lo * hi)
        lo, hi = (mid, hi) if tail(mid) > false else (lo, mid)
    return float(math.sqrt(lo * hi))


def harmonic_gate(averages: int, lobe: int, positions: int = 1, false: Optional[float] = None,
                  window_name: str = "hann", noise_bins: int = 32) -> float:
    """How far over its estimated noise a harmonic's lobe power has to stand to count: the HARMONIC_FALSE (or `false`)
    quantile of noise alone, spread over the `positions` bins it is searched over, for the 2 lobe + 1 bins of an M-fold
    power average through the window (their correlation in: lobe_dof) against the noise estimated from noise_bins bins
    beside them (the median's scatter in: noise_rel_sd). One Hann spectrum: 3.7 (5.7 dB); four: 2.0 (3.0 dB); sixteen:
    1.43 (1.5 dB). The lobe's chi-squared quantile alone (3.0, 1.9, 1.4) let noise through 2.3 %, 1.7 % and 1.4 % of
    the time for a stated 1 %; a fixed 3 dB gate 13 % on one spectrum. On one spectrum the floor is the median of
    exponential bins, whose low tail ratio_gate's lognormal under-rates (on noise it let 1.1 to 1.6 times the rate
    through at 0.1 % and below, with 32 or 48 bins; more with 16): there the gate is median_gate's where that is the
    higher, with the bins counted up to MEDIAN_BINS_MAX (the median of more only scatters less, and the model's
    correlation count is checked up to there)."""
    p = (HARMONIC_FALSE if false is None else false) / max(1, positions)
    nu = lobe_dof(window_name, 2 * int(lobe) + 1, averages)
    s = noise_rel_sd(window_name, noise_bins, averages)
    g = ratio_gate(round(p, 12), round(nu, 6), round(s, 6))
    if max(1, int(averages)) == 1:
        one_sided = sum(bin_correlation(window_name, d) ** 2 for d in range(0, 9))
        m = max(1.0, min(max(1, int(noise_bins)), MEDIAN_BINS_MAX) / one_sided)
        g = max(g, median_gate(round(p, 12), round(nu, 6), round(m, 4)))
    return g


def _leakage_model(s: Spectrum, k0: int, frac: float, lobe: int, p1: float, fit_bins: np.ndarray,
                   refine: int = 5, info: Optional[dict] = None) -> Tuple[Optional[np.ndarray], float]:
    """(the power a tone k0 + frac bins up puts in every bin through the window, scaled to the tone read (p1, its lobe),
    the offset refined). A real tone is two: the one at +f and its image at -f, and the image's leakage adds to or takes
    from the tone's according to the tone's phase, by d / 2 k0 of it d bins away. For a window whose sidelobes fall
    slowly (Rectangle, Hamming) that is most of what the model has to get right: modelled at one phase it was 10 % out
    a quarter octave from 1 kHz, and THD+N read 40 dB high. The cross term is linear in exp(2 i phase) (and in its mean
    over a power average); the image also moves the bins the offset was read from (by 2e-5 to 7e-5 bin at 1 kHz,
    enough to leave the leakage 35 dB short of the noise). So the phase term and a correction to the offset are fitted
    together, by least squares on the bins outside the lobe and the harmonics, a few rounds."""
    nbins = len(s.pwr)
    n = 2 * (nbins - 1)
    w = window(s.window, n)
    scale = 1.0 / (n / 2) ** 2 / 2 / float(np.mean(w ** 2)) / 4      # as spectrum() scales a cosine's power
    lobe_sl = slice(max(k0 - lobe, 1), k0 + lobe + 1)
    ramp = np.arange(n)

    memo = {}

    def parts(u):
        if u in memo:                                     # a bin-centred tone's offset never moves: one transform
            return memo[u]
        if len(memo) > 2:
            memo.clear()
        memo[u] = _parts(u)
        return memo[u]

    def _parts(u):
        X = np.fft.fft(w * np.exp(2j * np.pi * (k0 + u) * ramp / n))
        pos = X[:nbins]                                   # the tone at +f, at each bin 0 .. n/2
        img = np.conj(X[(n - np.arange(nbins)) % n])      # its image at -f, at the same bins
        return (np.abs(pos) ** 2 + np.abs(img) ** 2) * scale, 2 * pos * np.conj(img) * scale

    z, model = 0j, None
    move = frac != 0.0                                    # a bin-centred tone is where it is: only its phase is fitted
    # the noise per bin under the leakage: the fit bins' median (most of them lie where the leakage is below it)
    nfloor = float(np.median(s.pwr[fit_bins])) / _median_factor(s.averages) if fit_bins.any() else 0.0
    for it in range(refine + 1):
        p0, cross = parts(frac)                           # the model's power is p0 + Re(cross z), z = exp(2 i phase)
        mp = float((p0[lobe_sl] + np.real(cross[lobe_sl] * z)).sum())
        if it < refine and mp > 0 and np.count_nonzero(fit_bins) > 3:
            g = p1 / mp
            if move:
                eps = 1e-4 if frac <= 0 else -1e-4
                p0e, crosse = parts(frac + eps)
                de = (p0e + np.real(crosse * z) - p0 - np.real(cross * z)) / eps     # how the model moves with the offset
            cols = [np.real(cross[fit_bins]), -np.imag(cross[fit_bins])] + ([de[fit_bins]] if move else [])
            # and a constant: the noise under the leakage, which isn't the model's (without it, the fit bent the phase
            # to take some of the noise off as leakage, and THD+N read 4 dB too good)
            y = s.pwr[fit_bins] - g * p0[fit_bins]
            level = float(np.median(np.abs(y))) or 1.0
            a = np.concatenate([np.stack(cols, axis=1) * g, np.full((len(y), 1), level)], axis=1)
            # for a bin-centred tone the cross term is real and the phase's sine undetermined: an unbounded guess at it
            # threw the cosine off when z was clipped, so that column is left out (its share taken as none)
            norms = np.linalg.norm(a, axis=0)
            if norms[1] < 1e-6 * norms[0]:
                a[:, 1] = 0.0
            if nfloor > 0:
                # each bin weighted by its scatter: the noise's own, and its beat with the leakage, 2 sqrt(L N), which
                # near the tone is far the larger (unweighted, those bins bent the fit and THD+N read 4 dB too good)
                wt = 1.0 / np.sqrt(nfloor * (nfloor + 2.0 * g * (p0[fit_bins] + np.real(cross[fit_bins] * z))).clip(min=nfloor))
                sol, *_ = np.linalg.lstsq(a * wt[:, None], y * wt, rcond=None)
                if info is not None and not move:
                    # how far the noise in the fitted bins leaves the phase term unsure: its standard deviation by the
                    # least squares' own covariance, each bin's scatter as weighted (an average of M spectra scatters
                    # 1 / sqrt(M) as much), the sine's column left out where it is
                    aw = (a * wt[:, None])[:, [j for j in range(a.shape[1]) if j != 1 or a[:, 1].any()]]
                    try:
                        cov = np.linalg.inv(aw.T @ aw) / max(int(s.averages), 1)
                        info["phase_sd"] = float(math.sqrt(max(cov[0, 0], 0.0)))
                    except np.linalg.LinAlgError:
                        info["phase_sd"] = math.inf
            else:
                sol, *_ = np.linalg.lstsq(a, y, rcond=None)
                if info is not None and not move:
                    info["phase_sd"] = 0.0                # no noise under it: the phase is as fitted
            z = complex(sol[0], sol[1])
            step = float(np.clip(sol[2], -0.01, 0.01)) if move else 0.0
            if abs(frac + step) <= 0.5:
                frac += step
            continue
        if abs(z) > 1:                                    # a mean of exp(2 i phase) can't exceed 1
            z /= abs(z)
        model = np.maximum(p0 + np.real(cross * z), 0.0)
        break
    mp = float(model[lobe_sl].sum()) if model is not None else 0.0
    if info is not None and mp > 0:
        info["cross"] = np.abs(cross) * (p1 / mp)          # the phase term's reach in each bin, scaled as the model is
        info["phase"] = z
    return (model * (p1 / mp) if mp > 0 else None), frac


def _tone_skirt(window_name: str, n: int, k: float, lobe: int) -> Tuple[np.ndarray, slice]:
    """(the power a tone k bins up puts in every bin 0 .. n/2 through the window, its image's in (the phase term left
    out: a harmonic's skirt is far under the fundamental's, and its phase isn't fitted), scaled so the lobe round its
    nearest bin holds 1; that lobe). What a harmonic between bins leaves past its own lobe."""
    nbins = n // 2 + 1
    w = window(window_name, n)
    X = np.fft.fft(w * np.exp(2j * np.pi * k * np.arange(n) / n))
    p0 = np.abs(X[:nbins]) ** 2 + np.abs(np.conj(X[(n - np.arange(nbins)) % n])) ** 2
    kc = int(round(k))
    sl = slice(max(kc - lobe, 1), kc + lobe + 1)
    tot = float(p0[sl].sum())
    return (p0 / tot if tot > 0 else p0 * 0.0), sl


@functools.lru_cache(maxsize=64)
def _skirt_edge(window_name: str, n: int, lobe: int) -> float:
    """The most of its lobe's power a tone puts in any one bin past the lobe, at the worst offset (half a bin): which
    harmonics' skirts can matter at all."""
    p0, sl = _tone_skirt(window_name, n, n / 8 + 0.5, lobe)
    p0 = p0.copy()
    p0[sl] = 0.0
    return float(p0.max())


def _harmonic_spreads(pwr: np.ndarray, window_name: str, lobe: int, kf: float, reach: int, top: int, nf: float,
                      exact: bool, leak: Optional[np.ndarray] = None, leak_err: float = 0.0) -> List[tuple]:
    """How each harmonic (2 to `top`, at most SPREAD_HARM_ORDERS) of a tone `kf` bins up shows a spread. A tone that
    wanders spreads its h-th harmonic h times as far, so a harmonic shows it where the fundamental is still within its
    lobe; a separate line near the fundamental (an interferer, a sideband of the supply) doesn't stand by the harmonics.
    [(h, its clean power within h times `reach` bins, at most short of halfway to the next; the share of it past its
    lobe, less what a steady tone at its offset leaves there through the window; what the noise and the error of the
    fundamental's leakage model taken off (`leak`, good to `leak_err` of it) leave over those bins; the power past its
    lobe in the run of bins either side that stands over the noise and over the skirt of a steady tone half a bin off
    (a separate line further off, hum, isn't in it), less a steady skirt at its offset; what noise and models leave over
    that run; the run's half-width in bins about h x kf)]."""
    out = []
    nbins = len(pwr)
    n_pts = 2 * (nbins - 1)
    for h in range(2, min(top, SPREAD_HARM_ORDERS) + 1):
        c = h * kf
        kh = int(round(c))
        wdt = min(h * reach, int(kf / 2) - lobe - 1)
        if wdt <= lobe or kh + wdt >= nbins or kh - wdt < 1:
            break
        seg = slice(kh - wdt, kh + wdt + 1)
        ex = pwr[seg] - nf
        lk = leak[seg] if leak is not None else np.zeros(2 * wdt + 1)
        total = float(ex.sum())
        rough = nf * (2 * wdt + 1) + leak_err * float(lk.sum())
        if total <= SPREAD_HARM_CLEAR * rough:
            continue                              # too near the noise to tell anything
        inner = max(float(ex[wdt - lobe:wdt + lobe + 1].sum()), 0.0)
        if exact and window_name in _COSINE_SUMS:
            sk_c = np.zeros(2 * wdt + 1)          # on a bin through a cosine sum: nothing past the lobe
        else:
            # at the harmonic's own offset, read from its peak (h times the fundamental's is out by h times its error,
            # and a steady skirt modelled 0.05 bin off left 60 % of itself)
            kp = kh - 1 + int(np.argmax(pwr[kh - 1:kh + 2]))
            u = tone_offset(np.sqrt(np.maximum(pwr[kp - 1:kp + 2], 0.0)), 1, window_name)
            sk_c = _tone_skirt(window_name, n_pts, kp + u, lobe)[0][seg] * inner
        sk_c[wdt - lobe:wdt + lobe + 1] = 0.0
        past = total - inner - float(sk_c.sum())
        sk_h = _tone_skirt(window_name, n_pts, c + 0.5, lobe)[0][seg] * inner
        skm = np.maximum(sk_h, sk_c)
        # over the noise, its beat with the skirt and what the skirt's model may be out by (its image's phase left out)
        over = ex - skm > 3 * nf + 4 * np.sqrt(skm * nf) + SKIRT_ERR * skm
        over[wdt - lobe:wdt + lobe + 1] = True
        # outward from the lobe while it stands over them and doesn't rise again: a rise is another line (hum beside a
        # harmonic, 6.8 bins off, was read as the harmonic spreading), not the harmonic's own spread falling away
        v = ex - skm
        dn = up = wdt
        if inner > SPREAD_HARM_CLEAR * nf * (2 * lobe + 1):
            up, dn = wdt + lobe, wdt - lobe
            while up + 1 < len(over) and over[up + 1] and (up == wdt + lobe or v[up + 1] <= 2 * v[up]):
                up += 1
            while dn - 1 >= 0 and over[dn - 1] and (dn == wdt - lobe or v[dn - 1] <= 2 * v[dn]):
                dn -= 1
        run = np.zeros(2 * wdt + 1, dtype=bool)
        run[dn:up + 1] = True
        run[wdt - lobe:wdt + lobe + 1] = False
        n_run = int(run.sum())
        # a tone that wanders spreads its harmonics both ways about the block's mean frequency; a line beside one (hum on
        # a mains multiple next to H3 of 20.5 Hz) stands on one side: only what both sides hold counts
        side = (ex - sk_c) * run
        past_run = 2 * min(float(side[:wdt].sum()), float(side[wdt + 1:].sum())) if n_run else 0.0
        rough_run = (nf * n_run + leak_err * float(lk[run].sum()) + SKIRT_ERR * float(sk_c[run].sum())
                     + 2 * float(np.sqrt(sk_c[run] * nf).sum()))
        half_run = float(max(kh - wdt + up - c, c - (kh - wdt + dn)))
        out.append((h, total, max(past, 0.0) / total, rough, max(past_run, 0.0), rough_run, half_run))
    return out


def analyse_tone_spectrum(s: Spectrum, f0: float, lo: float = 20.0, hi: float = 20000.0, weighting: str = "none",
                          max_harmonic: Optional[int] = None, harm_hi: Optional[float] = None,
                          notch_width: str = "lobe", ref: str = "fundamental", gated: bool = True, family: int = 1,
                          tried: Optional[int] = None) -> ToneResult:
    """analyse_tone on a spectrum already taken, for example an averaged one (average_spectra).

    A harmonic counts where noise alone would stand that far over its floor in no more than FAMILY_FALSE of
    measurements: the rate shared (Bonferroni) over the positions searched for each harmonic, the harmonics sought (at
    least `tried`, where the caller shows more from the same spectrum) and the `family` of spectra the measurement reads
    together (its channels, a sweep's steps), asked of ratio_gate TAIL_ALLOWANCE times smaller for the tail it
    under-rates. At 1 % a harmonic, over H2 to H10 and two channels, a clean tone printed a THD from a lone H4 or H5 in
    1 run of 5 at FFT 8192, and 7 stepped sweeps of 10 printed one; without the allowance the table (H2 to H20) showed a
    noise-made row in 0.19 % of measurements."""
    window_name = s.window
    lobe = _LOBE[window_name]
    sw = s
    if weighting != "none":                       # weighting is for the noise: the residual and the SNR's noise
        g = weighting_gain(weighting, s.f)
        sw = Spectrum(s.f, s.amp * np.sqrt(g), s.pwr * g, s.fs, s.window, s.averages)
    band = (s.f >= lo) & (s.f <= hi)
    ipk = np.flatnonzero(band)[np.argmax(s.amp[band])]
    k0 = int(round(f0 / s.bin_hz))
    a = max(k0 - lobe - 1, 1)                     # near DC a wide window's search would start below bin 1
    k0 = a + int(np.argmax(s.amp[a:k0 + lobe + 2]))
    frac = tone_offset(s.amp, k0, window_name)    # the tone's offset from bin k0: 0 for a bin-centred tone
    if abs(frac) < 1e-3:
        frac = 0.0
    f_fund = (k0 + frac) * s.bin_hz
    nbins = len(s.pwr)

    def lobe_power(spec, k):
        return float(spec.pwr[max(k - lobe, 1):k + lobe + 1].sum())

    p1 = lobe_power(s, k0)
    top_hz = harm_hi if harm_hi is not None else 0.45 * s.fs     # everything the analyzer captures, whatever the band
    top_hz = min(top_hz, s.fs / 2 - (lobe + 1) * s.bin_hz)
    top = int(top_hz / f_fund) if f_fund > 0 else 1
    if max_harmonic:
        top = min(top, max_harmonic)
    orders = range(2, top + 1)
    unread = k0 <= 2 * lobe
    if unread:
        # The fundamental is so few bins up that H2's lobe overlaps its own: no harmonic can be told apart from the
        # fundamental (a 17.6 Hz tone in an 8k FFT read THD -7.8 dB before this), and any notch wide enough for the
        # fundamental takes in part of H2 (THD+N read 6 dB low, the SNR counted H2 as noise). THD, THD+N and the SNR read
        # nothing (harmonics_unread says why: a larger FFT reads them).
        orders = range(0)
    med = _median_factor(s.averages)
    exact = frac == 0.0                           # a bin-centred tone: its harmonics sit exactly on their bins
    half = max(10.0, (lobe + 1) * s.bin_hz)
    leak = misfit = None
    linfo = {}                                    # the leakage model's fit: how unsure its phase term is (_leakage_model)
    fitted = 0                                    # how many bins the leakage model was fitted to
    floor = 0.0
    hp = s.pwr                                    # what the harmonics are read from: the spectrum less the tone's leakage
    if frac != 0.0 or window_name not in _COSINE_SUMS:
        # The tone leaks past its lobe: between bins through any window, and on a bin through a window that isn't a
        # cosine sum (Kaiser, Bartlett), whose sidelobes never vanish. Model that leakage exactly, as the window's own
        # spectrum for a tone at this offset scaled to the tone read; notch as far as it stands ten times over the
        # floor (at most a quarter octave each side) and take what remains of it off the bins outside. The harmonics
        # are read from the spectrum less it too: through Bartlett the 20 Hz tone's own skirt at 40 Hz, -60 dBc, read
        # as H2 (THD -61 dB for a true -82.5).
        fit_bins = band.copy()
        fit_bins[max(k0 - lobe - 1, 0):k0 + lobe + 2] = False
        for h in range(2, top + 1):               # the harmonics aren't leakage: left out of the fit
            c = int(round(h * f_fund / s.bin_hz))
            fit_bins[max(c - lobe - 2, 0):c + lobe + 3] = False
        leak, frac = _leakage_model(s, k0, frac, lobe, p1, fit_bins, info=linfo)
        fitted = int(np.count_nonzero(fit_bins))
        floor = float(np.median(s.pwr[band])) / med
        if leak is not None:
            hp = s.pwr - leak
            misfit = leak_misfit(s.pwr, leak, fit_bins, s.averages)
            if floor > 0:
                # only the run of bins either side of the tone where it does stand that far over (a gap narrower than
                # the main lobe, a sidelobe's null between bins, Bartlett's every other bin on a bin, doesn't end it):
                # a stray bin further off (the model's DC bin, where a part-cycle's windowed cosine less its mean isn't
                # zero) never widens it; that bin once set the notch at the quarter octave for a tone between bins
                hot = np.flatnonzero(leak > 10 * floor)
                gap = 2 * lobe + 1
                up = dn = k0
                for k in hot[hot > k0]:
                    if k - up > gap:
                        break
                    up = k
                for k in hot[hot < k0][::-1]:
                    if dn - k > gap or k < 1:
                        break
                    dn = k
                far = max(up - k0, k0 - dn)
                if far > 0:
                    half = max(half, min((far + 1) * s.bin_hz, f_fund * (2 ** 0.25 - 1)))
    if not unread:
        # the notch stops short of H2's lobe, whatever the 10 Hz minimum or the leakage asked
        half = min(half, max((lobe + 1) * s.bin_hz, f_fund - (lobe + 1) * s.bin_hz))
    # A tone that wanders within the block (wow, drift, modulation) spreads over more bins than the window's main lobe
    # once the bins are finer than the wandering, and its h-th harmonic h times as far: summed over the lobe alone, a
    # 3150 Hz tone with 0.1 % wow read the fundamental 3.9 dB low and THD 2.5 dB too good at FFT 131072, and THD -74 dB
    # for -49.6 at 524288. Its power in the notch, less the noise and the modelled leakage past the lobe, tells: where
    # the lobe holds under SPREAD_SHARE of it, the fundamental is summed over the half-width holding SPREAD_HOLD of it
    # and each harmonic over h times as far past the lobe (spread_hz says how wide). Its leakage isn't a steady
    # tone's, so no model is taken off.
    spread = 0                                    # the half-width in bins the fundamental was summed over (0: its lobe)
    spread_over = False
    by_harm = False
    spread_tail = 0.0                             # what a spread tone's skirt is taken to leave past THD+N's notch (weighted power)
    centre = float(k0 + frac)
    if not unread:
        nf = float(np.median(s.pwr[band])) / med if band.any() else 0.0
        nidx = np.flatnonzero((np.abs(s.f - f_fund) <= half) & (s.f > 0))
        ex = s.pwr[nidx] - nf
        if leak is not None:
            ex = ex - np.where(np.abs(nidx - k0) > lobe, leak[nidx], 0.0)
        clean = float(ex.sum())
        p1n = p1 - min(2 * lobe + 1, k0 + lobe) * nf
        spread_says = clean > SPREAD_CLEAR * nf * len(nidx) and p1n < SPREAD_SHARE * clean
        # The harmonics tell a wandering tone from a steady one with a separate line in its notch (a line 5 Hz off at
        # -12 dBc read the fundamental 0.27 dB high and was said to wander; Read by Window, lines 100 Hz either side at
        # -15 dBc left THD and SNR nothing): the h-th harmonic of a tone that wanders spreads h times as far, a steady
        # tone's harmonics stay in their lobes. And they show a spread the fundamental's lobe still holds: at FFT 16384
        # and 32768 a 3150 Hz tone with 0.1 % wow read SNR 82 and 60 dB for 110.7, H2's and H3's skirts read as noise.
        spread_min = 0
        by_harm = False
        if nf > 0 and len(orders):
            q1 = max(1.0 - p1n / clean, 0.0) if clean > 0 else 0.0
            hs = _harmonic_spreads(hp, window_name, lobe, k0 + frac, max(int(half / s.bin_hz), lobe + 1), top, nf,
                                   exact, leak, max(LEAK_MODEL_ERR, abs(misfit or 0.0)))
            if spread_says:
                told = [x for x in hs if q1 * x[1] > SPREAD_HARM_CLEAR * x[3]]
                if told and all(x[2] < q1 / 4 for x in told):
                    spread_says = False
            shown = [x for x in hs if x[4] > SPREAD_HARM_CLEAR * x[5] and x[5] > 0]
            # only for a fundamental that stands clear, as the fundamental's own judgement asks: a typed fundamental
            # with no tone at it has no harmonics, and another tone's line near one of its multiples is not one
            if shown and not spread_says and clean > SPREAD_CLEAR * nf * len(nidx):
                # the fundamental within its lobe: as wide as the harmonics show it (the h-th h times as far)
                spread_says = by_harm = True
                spread_min = max(lobe + int(math.ceil(max(x[6] - lobe, 0.0) / x[0])) for x in shown)
        if spread_says:
            # its width: looked for within the notch, and further (doubling, at most a quarter octave and short of H2)
            # while what holds it reaches the edge: a 200 Hz tone with 4 % wow spread past +/-10 Hz, and THD+N read
            # its sidebands as distortion (-37.6 dB for a true -50.5)
            reach_hz = half
            cap = max(half, min(f_fund * (2 ** 0.25 - 1), f_fund - (lobe + 1) * s.bin_hz))
            while True:
                nidx = np.flatnonzero((np.abs(s.f - f_fund) <= reach_hz) & (s.f > 0))
                ex = s.pwr[nidx] - nf
                clean = float(ex.sum())
                wt_ = np.maximum(ex, 0.0)
                centre = float((nidx * wt_).sum() / wt_.sum())
                d = np.abs(nidx - centre)
                order = np.argsort(d, kind="stable")
                cum = np.cumsum(ex[order])
                at = int(np.argmax(cum >= SPREAD_HOLD * clean)) if (cum >= SPREAD_HOLD * clean).any() else len(cum) - 1
                spread = max(int(math.ceil(d[order][at])), lobe + 1)
                if (spread + 2 * lobe) * s.bin_hz <= reach_hz or reach_hz >= cap:
                    break
                reach_hz = min(2 * reach_hz, cap)
            spread = max(spread, spread_min)          # as wide as the harmonics show it, h times as far for the h-th
            kc = int(round(centre))
            p1 = float(s.pwr[max(kc - spread, 1):kc + spread + 1].sum())
            f_fund = centre * s.bin_hz
            frac = centre - k0
            exact = False
            leak = misfit = None
            hp = s.pwr
            # THD+N's notch: past the spread, as far as its skirt (the window's leakage of a tone that isn't one steady
            # line) stands ten times over the noise, as a steady tone's modelled leakage widens it, at most a quarter
            # octave: summed to SPREAD_HOLD alone, the 0.1 % left outside read as distortion
            hot = np.flatnonzero(s.pwr > 10 * nf) if nf > 0 else np.zeros(0, dtype=int)
            dn, up = _hot_run(hot, kc - spread, kc + spread, 2 * lobe + 1)
            far = max(up - centre, centre - dn)
            half = max(10.0, (lobe + 1) * s.bin_hz, min((far + 1) * s.bin_hz, cap))
            half = min(half, max((lobe + 1) * s.bin_hz, f_fund - (lobe + 1) * s.bin_hz))
            # Where the skirt still stands ten times over the noise at the notch's furthest reach, what it leaves past the
            # notch: read from the notch's edge and halfway to it (the skirt taken to fall as a power of the distance,
            # between 6 dB an octave, Rectangle's and Hamming's, and 18, Hann's), and summed from the edge out. Through
            # Rectangle or Hamming a wandering tone's skirt stands over the noise across the whole band: THD+N read
            # -43.7 dB and SNR 45 dB for -49.6 and 110.7 (judged against what is left, below)
            kk = max(int(half / s.bin_hz), lobe + 1)
            w = max(8, kk // 8)

            def ring(q):
                return max(float(np.concatenate([s.pwr[max(kc - q, 1):max(kc - q + w, 2)], s.pwr[kc + q - w + 1:kc + q + 1]]).mean()) - nf, 0.0)
            edge_p, mid_p = (ring(kk), ring(max(kk // 2, lobe + 1))) if (far + 1) * s.bin_hz > cap else (0.0, 0.0)
            fall = min(max(math.log2(mid_p / edge_p), 2.0), 6.0) if edge_p > 0 and mid_p > edge_p else 2.0
            spread_tail = 2 * edge_p * kk / (fall - 1) * (float(sw.pwr[kc] / s.pwr[kc]) if s.pwr[kc] > 0 else 1.0)
    wgain = sw.pwr / np.where(s.pwr > 0, s.pwr, 1.0)            # the weighting's gain per bin (1 unweighted)
    hp_w = hp * wgain
    family_size = (1 if exact else 5) * max(len(orders), int(tried or 0), 1) * max(int(family), 1)
    gate = harmonic_gate(s.averages, lobe, family_size, false=FAMILY_FALSE / TAIL_ALLOWANCE, window_name=s.window)
    # what the leakage model may be out by, as a share of the leakage: its usual error, what it was seen to miss the
    # bins it was fitted to by, or for a tone between bins with too few of those to tell, the whole of it
    model_err = LEAK_MODEL_ERR
    if leak is not None and misfit is not None and abs(misfit) > LEAK_MISFIT:
        model_err = abs(misfit)
    elif leak is not None and misfit is None and (not exact or fitted < LEAK_FIT_BINS):
        # and a bin-centred tone's, where its harmonics' lobes left too few bins to fit it to: a 50 Hz tone with every
        # harmonic to the band's top sought (378 orders, 3 bins left) through Kaiser 5 had its image's phase unfitted,
        # and the SNR read 51 dB for a true 106
        model_err = 1.0
    # Where a line lies (DC, the fundamental and every multiple of it to the top of the spectrum): the bins a harmonic's
    # floor is read from leave them out. A bin-centred tone through a cosine sum leaves nothing at its lobe's nulls
    # (lobe bins off), so those stay; anything else (between bins, Kaiser, Bartlett) fills its whole lobe.
    reach = lobe - 1 if exact and window_name in _COSINE_SUMS else lobe
    lines = np.zeros(nbins, dtype=bool)
    step = f_fund / s.bin_hz
    if step > 0:
        for m, c in enumerate(np.rint(np.arange(0.0, nbins + reach, step)).astype(int)):
            r_m = reach if not spread or m == 0 else m * (spread - lobe) + lobe     # a spread tone's m-th line, m times as wide
            lines[max(c - r_m, 0):max(c + r_m + 1, 0)] = True
    floor_pwr = np.abs(hp) if leak is not None else hp
    gates = {32: gate}                            # the gate for each count of bins a floor was read from
    crowded = False
    # The SNR's noise leaves out every harmonic in the band that stands clear, not only those THD counts: under H5 or
    # H10 a clipping stage's H11 to H19 were read as noise (SNR 79 dB and the noise -79 dBV for a true -117). The
    # orders past THD's are read for that alone, each gated for the whole family sought.
    band_top = int(min(hi, s.fs / 2 - (lobe + 1) * s.bin_hz) / f_fund) if f_fund > 0 and len(orders) else 0
    beyond = range(top + 1, band_top + 1)
    family_all = (1 if exact else 5) * max(len(orders) + len(beyond), int(tried or 0), 1) * max(int(family), 1)
    gates_beyond = {}
    harmonics, floors, ph, ph_w, hide, counted = [], [], 0.0, 0.0, 0.0, []
    spread_crowded = False
    # what harmonics the tone's skirt hides could hold (HARM_SKIRT_TOL): of THD's, and weighted, of those in the band
    hid, hid_w, hid_any = 0.0, 0.0, False    # hid_any: a harmonic of THD's lost its reading to the skirt
    k1 = float(k0 + frac)

    # the skirt's kernels at each harmonic's bins (two either side of its lobe, where its peak is searched), at once: none
    # for a spread tone (its own rules), as measured (ungated), or a bin-centred tone through a cosine sum, whose kernel
    # is nothing at whole bins
    sk = None
    n_sought = len(orders) + len(beyond)
    if gated and not spread and n_sought and not (leak is None and exact and window_name in _COSINE_SUMS):
        hs_ = np.arange(2, 2 + n_sought)
        sk_c = np.rint(hs_ * f_fund / s.bin_hz).astype(int)
        sk = (sk_c,) + skirt_terms(window_name, k1, lobe, hs_ * k1, sk_c[:, None] + np.arange(-lobe - 2, lobe + 3))

    def skirt_read(p, raw, gate_, noise, h, kh, hw):
        """(what harmonic h, summed over kh +/- hw, reads; the most it could hold; what the skirt hides of it). The
        skirt's cross term with it is at most 2 g sqrt(p1 P) (skirt_cross): its reading p is kept only where that is at
        most HARM_SKIRT_TOL of it. The most it could hold is x^2, x = g sqrt(p1) + sqrt(g^2 p1 + R), R = (sqrt(raw) +
        sqrt(gate x floor))^2. Hidden: all of x^2 where it lost its reading to the skirt; for one under its floor, what
        x^2 stands over what it could hold were its floor the band's noise alone (the gate's bound, which THD leaves out
        by convention), where that is more than that share of it and the skirt, the leakage in its lobe, stands over
        that noise: the model's error, the skirt's beat with the noise and its cross term then raise the floor, not the
        noise (0: nothing hidden); and for the SNR, which sums them over every harmonic in the band, only what the
        model's error and the cross term add over the floor read beside it: the beat, noise-like, stays the noise's
        (summed over a low tone's hundreds of harmonics as a worst case, it took a 20.5 Hz tone's SNR that Hann reads
        within 0.1 dB)."""
        r_ = (math.sqrt(max(raw, 0.0)) + math.sqrt(gate_ * noise)) ** 2
        if sk is None:
            return p, r_, 0.0, 0.0
        ka, kb = max(kh - hw, 1), kh + hw + 1
        i_, a_ = h - 2, ka - (sk[0][h - 2] - lobe - 2)
        g = _skirt_g(sk[1], sk[2][:, i_, a_:a_ + kb - ka], sk[3][i_, a_:a_ + kb - ka])
        x = g * math.sqrt(p1) + math.sqrt(g * g * p1 + r_)
        if p > 0:
            if 2 * g * math.sqrt(p1 * p) > HARM_SKIRT_TOL * p:
                return 0.0, x * x, x * x, x * x       # its reading lost: THD misses up to all it could hold
            return p, x * x, 0.0, 0.0

        def over(r0):
            return x * x - r0 if x * x > (1 + HARM_SKIRT_TOL) * r0 else 0.0
        lk_h = float(leak[ka:kb].sum()) if leak is not None else 0.0
        plain = (kb - ka) * floor
        r_plain = (math.sqrt(max(raw, 0.0)) + math.sqrt(gate_ * plain)) ** 2 if lk_h > plain else r_
        # the floor read beside it less the model's error: what its beat with the noise leaves, noise-like
        r_beat = (math.sqrt(max(raw, 0.0)) + math.sqrt(gate_ * (noise - model_err * lk_h))) ** 2
        return 0.0, x * x, over(r_plain), over(r_beat)

    for h in list(orders) + list(beyond):
        c = int(round(h * f_fund / s.bin_hz))     # where the harmonic is: on the bin, or searched over 2 bins either side
        hw = lobe if not spread else h * (spread - lobe) + lobe      # the half-width it is summed over
        if spread and 2 * hw >= step:
            # a spread tone's harmonics reach halfway to each other: none can be told apart (THD and SNR read nothing);
            # past THD's count, the rest stay in the SNR's noise
            if h <= top:
                spread_crowded = crowded = True
            break
        if c + hw >= nbins:
            break
        if exact or spread:
            kh = c
        else:
            lo_k = max(c - 2, 1)
            kh = lo_k + int(np.argmax(hp[lo_k:min(c + 3, nbins)]))
        raw = float(hp[max(kh - hw, 1):kh + hw + 1].sum())
        # the floor: where the leakage was taken off, what is left scatters either side of the noise, by the
        # leakage's beat with it, and that scatter is the floor a harmonic has to stand clear of; read only from bins
        # that hold no other line
        per_bin, used = _clean_noise(floor_pwr, kh, hw, lines, span=max(16, hw))
        if h > top:
            # past THD's count: for the SNR's noise only, and only a harmonic that stands clear of a floor read
            if used < CLEAN_BINS_MIN:
                continue
            if used not in gates_beyond:
                gates_beyond[used] = harmonic_gate(s.averages, lobe, family_all, false=FAMILY_FALSE / TAIL_ALLOWANCE,
                                                   window_name=s.window, noise_bins=used)
            noise = (2 * hw + 1) * per_bin / med
            if leak is not None:
                noise += model_err * float(leak[max(kh - hw, 1):kh + hw + 1].sum())
            pb, xb, _, hidden = skirt_read(raw - noise if raw > 0 and raw > gates_beyond[used] * noise else 0.0, raw,
                                        gates_beyond[used], noise, h, kh, hw)
            if pb > 0:
                ka, kb = max(kh - hw, 1), kh + hw + 1
                ph_w += float(hp_w[ka:kb][band[ka:kb]].sum()) * pb / raw
            elif hidden > 0 and band[kh]:
                hid_w += hidden * float(wgain[kh])
            continue
        if used < CLEAN_BINS_MIN:
            # the harmonics' lobes fill the bins between them: no floor to read any of them against (a 29 Hz tone in
            # an 8k FFT through Kaiser 14 read each harmonic's neighbours as its floor, and real harmonics as under it)
            crowded = True
            break
        if used not in gates:
            gates[used] = harmonic_gate(s.averages, lobe, family_size, false=FAMILY_FALSE / TAIL_ALLOWANCE,
                                        window_name=s.window, noise_bins=used)
        gate = gates[used]
        noise = (2 * hw + 1) * per_bin / med
        if leak is not None:
            # and what the leakage model may be out by in this lobe: a harmonic has to stand clear of that as well
            noise += model_err * float(leak[max(kh - hw, 1):kh + hw + 1].sum())
        if gated:
            p = raw - noise if raw > gate * noise else 0.0    # the floor isn't distortion; one not clear of it reads nothing
        else:
            p = max(raw, 0.0)                             # as measured: the harmonic's bins as they are, noise and all (QA40x)
        # The most this harmonic could be and still read as it did: the noise in its lobe is under gate x its floor
        # (that is what the gate is), and the harmonic is the lobe less that noise, at most (sqrt(raw) + sqrt(gate x
        # floor))^2 whatever their phases (Minkowski, over the lobe's bins). The floors summed, or gate - 1 times them,
        # let a harmonic between its floor and the gate stand over the bound. Beside the tone's skirt, its cross term
        # with the harmonic as well (skirt_read).
        p_clear = p
        p, x2, hidden, hidden_snr = skirt_read(p, raw, gate, noise, h, kh, hw)
        if hidden > 0:
            hid += hidden
            hid_any = hid_any or p_clear > 0          # one clear of its floor that lost its reading to the skirt
        if hidden_snr > 0 and band[kh]:
            hid_w += hidden_snr * float(wgain[kh])
        harmonics.append((h, p))
        if p > 0:
            counted.append((h, p))
        floors.append((h, noise))
        hide += x2
        ph += p
        if p > 0:
            # What this harmonic put into the band's residual (rest_w below), for the SNR to leave out: only the part of
            # its lobe that lies in the band. A harmonic counted above the band (H3 of 10 kHz at 96 kHz, with the band
            # ending at 20 kHz) put nothing there; taking its power off regardless once left less than nothing, and the
            # SNR read 300 dB.
            ka, kb = max(kh - hw, 1), kh + hw + 1
            if spread and nf > 0:
                # a spread harmonic's skirt past its span, as far as it stands ten times over the noise (short of halfway
                # to the next): distortion, not noise (H2 at -50 dBc left the SNR at 94 dB for a true 110.7)
                rd, ru = _hot_run(hot, ka, kb - 1, 2 * lobe + 1)
                ka, kb = max(rd, kh - int(step / 2) + 1, 1), min(ru, kh + int(step / 2) - 1, nbins - 1) + 1
                raw_x = float(hp[ka:kb].sum())
                p_x = raw_x - (kb - ka) * per_bin / med
                ph_w += float(hp_w[ka:kb][band[ka:kb]].sum()) * max(p_x, 0.0) / raw_x if raw_x > 0 else 0.0
            else:
                ph_w += float(hp_w[ka:kb][band[ka:kb]].sum()) * p / raw
    if crowded:
        # THD and the SNR read nothing (harmonics_unread); THD+N, which needs no harmonic told apart, still reads
        unread = True
        orders = range(0)
        harmonics, floors, ph, ph_w, hide, counted = [], [], 0.0, 0.0, 0.0, []
    beside = False
    if not crowded and len(orders) and (hid > HARM_SKIRT_TOL * ph if ph > 0 else hid_any):
        # harmonics the tone's skirt hides could hold more than that share of what THD counted, or THD counted none
        # where one stood clear of its floor and lost its reading to the skirt (its bound would say "no harmonic above
        # the noise" of it): THD and the SNR read nothing (harmonics_unread, harmonics_beside); THD+N, which needs no
        # harmonic told apart, still reads. With none counted and none lost, the bound (hide, the skirt's part in it)
        # stands: it is what THD is under
        beside = unread = True
        orders = range(0)
        harmonics, floors, ph, ph_w, hide, counted = [], [], 0.0, 0.0, 0.0, []
    if leak is not None and floor > 0 and counted:
        # Each harmonic between bins (or through a window whose sidelobes never vanish) leaves its own skirt past its
        # lobe, as the fundamental does: that is distortion, not noise, and was read as noise (through Hann, H2 at -20
        # dBc left the SNR at 53 dB for a true 110.7). Modelled as the fundamental's is, at h times its refined
        # frequency, scaled to what the harmonic's lobe holds, and taken off with it (or, where it stands too far over
        # what it leaves, THD+N and SNR read nothing: leak_trust below). A skirt nowhere a tenth of the noise is left out.
        n_pts = 2 * (nbins - 1)
        edge = _skirt_edge(window_name, n_pts, lobe)
        leak = leak.copy()
        for h, p in counted:
            if p * edge <= 0.1 * floor:
                continue
            kx = h * (k0 + frac)
            if int(round(kx)) + lobe >= nbins:
                continue
            sk, sl = _tone_skirt(window_name, n_pts, kx, lobe)
            sk = sk * p
            sk[sl] = 0.0
            sk[0] = 0.0
            leak += sk
    # the fundamental's frequency: from the window's own shape over the tone's top bins (tone_offset), where the tone
    # stands far over everything else, or a spread tone's centre. Not the leakage model's offset: that is fitted to the
    # bins outside the lobe, where the noise and the harmonics' skirts lie, and it read a 1003.7 Hz tone with H2 at
    # -20 dBc 0.011 bin off through Hann (Equiripple 0.05) where the shape alone read it within 0.0003
    fund_hz = f_fund
    notch = (np.abs(s.f - f_fund) <= half) & (s.f > 0)
    if notch_width == "octave":
        # AES17-2015 (as QuantAsylum and REW describe it): the fundamental taken as everything within one octave round
        # it, so close sidebands (hum at +/-120 Hz, jitter) count as the signal, not the residual
        notch |= (s.f >= f_fund / math.sqrt(2)) & (s.f <= f_fund * math.sqrt(2)) & (s.f > 0)
    pn = float(s.pwr[notch].sum())                # the fundamental: unweighted, as is everything but the noise
    outside = band & ~notch
    thdn_ok = snr_ok = True
    leak_over = False
    if leak is None:
        rest = float(s.pwr[outside].sum())
        rest_w = float(sw.pwr[outside].sum())
        leak_dbc = None
    else:
        # Taken off as a sum, not bin by bin floored at zero: where the leakage stands far over the noise, each bin's
        # power less the leakage scatters either side of the noise (the two beat), and flooring the negative ones left
        # a residual that grew with the leakage, not the noise (Kaiser 5 on a bin read THD+N 2 dB high, Rectangle off
        # a bin 46 dB). What is left of that beat is the reading's scatter: under 0.1 dB through Kaiser 5 or 7 on a
        # bin, about 1.5 dB through Bartlett, whose leakage past a quarter octave stays 37 dB over the noise.
        rest = max(float((s.pwr[outside] - leak[outside]).sum()), 0.0)
        rest_w = max(float((sw.pwr[outside] - leak[outside] * wgain[outside]).sum()), 0.0)
        lk = float(leak[outside].sum())
        lk_w = float((leak[outside] * wgain[outside]).sum())
        leak_dbc = db_power(lk / p1) if lk > 0 and p1 > 0 else None
        # For a tone between bins, what is left is read only where the leakage taken off is at most leak_trust() times
        # it, for this window: further over, the model's error (its offset and phase fitted from noisy bins) can be more
        # than what it leaves, and THD+N read 46 dB high or SNR 300 dB. Those read nothing (NaN) instead. A bin-centred
        # tone's leakage (Kaiser, Bartlett) is known but for its image's phase, and is read where what it leaves stands
        # clear of the scatter taking it off leaves (leak_scatter).
        trust = leak_trust(window_name) if not exact else math.inf
        if model_err > LEAK_MODEL_ERR:            # a model seen to miss, or that couldn't be checked (LEAK_ERR_TOL)
            trust = min(trust, LEAK_ERR_TOL / model_err)
        if math.isfinite(trust):
            thdn_ok = lk_w <= trust * rest_w
            snr_ok = lk_w <= trust * (rest_w - ph_w)
        if exact:
            # the noise it beats with: the residual less the harmonics counted, through a window whose sidelobes are
            # tiny (with them in, H2 at -70 dBc made the noise a bin 12000 times what it was, and Kaiser 14 lost an SNR
            # it read within 0.05 dB). Through Kaiser 5, Kaiser 7 and Bartlett the harmonics stay in: their own leakage
            # isn't modelled, and with them out 107 of a survey's SNRs on a distorting device read 2 to 16 dB out
            # where this holds them back (it loses some right ones with them)
            quiet = rest if window_name in LEAK_SCATTER_HARMONICS_IN else max(rest - ph, 0.0)
            u_w = leak_scatter(leak, linfo, outside, wgain, quiet / max(int(np.count_nonzero(outside)), 1), s.averages)
            tol = LEAK_SCATTER.get(window_name, LEAK_SCATTER_DEFAULT)
            thdn_ok = thdn_ok and u_w <= tol * rest_w
            snr_ok = snr_ok and u_w <= tol * (rest_w - ph_w)
        leak_over = not (thdn_ok and snr_ok)
    if spread_tail > 0:
        thdn_ok = spread_tail <= SPREAD_TAIL * rest_w
        snr_ok = spread_tail <= SPREAD_TAIL * (rest_w - ph_w)
        spread_over = leak_over = not (thdn_ok and snr_ok)
    # The SNR's noise: what is left with the harmonics out. None left (a harmonic's lobe holding the whole residual, or
    # leakage taken off) is no reading at all; it read 300 dB.
    snr_ok = snr_ok and rest_w - ph_w > 0 and not unread
    if snr_ok and hid_w > HARM_SKIRT_TOL * (rest_w - ph_w):
        # harmonics the tone's skirt hides could hold more than that share of the SNR's noise: it reads nothing
        snr_ok = False
        beside = True
    thdn_ok = thdn_ok and not (unread and not (crowded or beside))
    # The band filters limit the noise, not the tone: the fundamental counts in full even when its lobe crosses a band
    # edge (a 20.5 Hz tone read with a 20 Hz edge lost two Hann bins, 0.8 dB, before this).
    # the reference: the fundamental alone (IEEE, IEV's total harmonic ratio, QuantAsylum), or the whole signal, the
    # fundamental with everything else (IEC's total harmonic factor, Audio Precision's THD+N ratio): they part only
    # near clipping (0.04 dB at 10 %, 0.37 at 30 %, about 0.9 dB for a square)
    den_thd = p1 if ref == "fundamental" else pn + rest
    den_thdn = pn if ref == "fundamental" else pn + rest
    return ToneResult(level_dbv=db_power(pn + rest), peak_dbv=dbv(float(s.amp[ipk])), freq_hz=float(s.f[ipk]),
                      thd_db=db_power(ph / den_thd) if not unread else float("nan"), thdn_db=db_power(rest_w / den_thdn) if thdn_ok else float("nan"),
                      snr_db=db_power(pn / (rest_w - ph_w)) if snr_ok else float("nan"),
                      harmonics_dbc=[(h, db_power(p / p1)) for h, p in harmonics], fundamental_dbv=db_power(p1),
                      harmonic_floors_dbc=[(h, db_power(nz / p1)) for h, nz in floors], leakage_dbc=leak_dbc,
                      thd_floor_db=db_power(sum(nz for _, nz in floors) / p1) if floors and p1 > 0 and sum(nz for _, nz in floors) > 0 else None,
                      thd_bound_db=db_power(hide / p1) if floors and p1 > 0 and hide > 0 else None,
                      notch_hz=float(half) if notch_width != "octave" else float(max(half, f_fund * (1 - 1 / math.sqrt(2)))),
                      fund_hz=float(fund_hz),
                      leakage_over=leak_over, harmonics_unread=unread, leakage_misfit=misfit, harmonics_tried=len(orders),
                      harmonics_crowded=crowded, spread_hz=float(spread * s.bin_hz) if spread else None,
                      spread_crowded=spread_crowded, spread_over=spread_over, spread_harmonics=bool(spread and by_harm),
                      harmonics_beside=beside, residual_dbv=db_power(rest_w) if thdn_ok else float("nan"),
                      distortion_dbv=db_power(ph) if not unread else float("nan"),
                      noise_dbv=db_power(rest_w - ph_w) if snr_ok else float("nan"))


@dataclass
class NoiseLine:
    freq_hz: float
    level_dbv: float
    above_noise_db: float                  # against the median of the bins within 30 Hz


@dataclass
class NoiseResult:
    rms_dbv: float
    a_weighted_dbv: float
    dc_v: float
    lines: List[NoiseLine] = field(default_factory=list)


def analyse_noise(x: np.ndarray, fs: int, lo: float = 20.0, hi: float = 20000.0, mains_hz: float = 60.0,
                  window_name: str = "hann") -> NoiseResult:
    """RMS noise over the band, unweighted and A-weighted, the DC offset, and the mains lines (1st to 3rd)."""
    x = np.asarray(x, dtype=float)
    s = spectrum(x, fs, window_name)
    band = (s.f >= lo) & (s.f <= hi)
    lines = []
    for h in (1, 2, 3):
        f = h * mains_hz
        near = np.abs(s.f - f) <= 2.0
        around = (np.abs(s.f - f) <= 30.0) & (np.abs(s.f - f) > 3.0)
        if not near.any() or not around.any():
            continue
        level = dbv(float(s.amp[near].max()))
        floor = float(np.median(20 * np.log10(np.maximum(s.amp[around], 1e-15))))
        lines.append(NoiseLine(f, level, level - floor))
    return NoiseResult(rms_dbv=db_power(float(s.pwr[band].sum())),
                       a_weighted_dbv=db_power(float((s.pwr * a_weighting(s.f))[band].sum())),
                       dc_v=float(x.mean()), lines=lines)


@dataclass
class FrequencyResponse:
    f: np.ndarray                  # Hz, the mean frequency of each band's bins
    gain_db: np.ndarray            # response / stimulus
    phase_deg: np.ndarray          # after removing delay_frames
    delay_frames: float            # the delay removed from the phase: the analyzer's own when it was given, else fitted
    fitted_delay_frames: float = float("nan")   # what the data say: whole frames from the impulse response's peak plus
                                                # the fraction from the phase slope (a DUT's own lag included)
    gated: bool = False                         # the sweep's harmonic echoes were gated out
    coherence: Optional[np.ndarray] = None      # noise_response: 0 to 1 per band, how much of the output the input explains
    averages: Optional[int] = None              # the noise methods: the blocks (periods) read, once the device's delay is lined up


def _wrap_deg(deg: float) -> float:
    return float((deg + 180.0) % 360.0 - 180.0)


def _slope_frames(f: np.ndarray, ph_rad: np.ndarray, fs: int) -> float:
    """The delay a phase slope stands for, in frames: a least-squares line through (f, unwrapped phase) WITH an
    intercept, so a constant phase (an inverting device's 180 degrees, a -90 degree stage) doesn't bias it (through the
    origin, 180 degrees read as -3.6 frames at 48 kHz and a flat inverting device -1.6 dB at 19 kHz)."""
    f = np.asarray(f, dtype=float)
    ph = np.asarray(ph_rad, dtype=float)
    if len(f) < 2:
        return 0.0
    fm = f - f.mean()
    den = float(np.sum(fm ** 2))
    if den <= 0:
        return 0.0
    b = float(np.sum(fm * (ph - ph.mean())) / den)
    d = -b / (2 * np.pi) * fs
    return d if np.isfinite(d) else 0.0


SPREAD_PEAK_TOP = 1e-3      # an impulse response whose frames either side of its peak are within this of it is spread out


def _spread_peak(a: np.ndarray, k: int) -> Optional[float]:
    """Where between frames the peak of a spread-out impulse response is, from `a` (its size, a circular record) and
    `k` (its largest frame): None for a sharp one. A response spread out in time (a low-pass well inside the band) has
    a peak so flat that its largest frame is chance (an LR4 100 Hz low-pass's neighbours are within 0.002 % of it, and
    random noise put it a frame either side, the log sweep a frame early), and the phase slope between 100 Hz and
    10 kHz is no help where the device passes nothing. Its top, the frames within 0.1 % of the largest, is fitted with
    a parabola (least squares) and its vertex taken: over many frames, the noise averages out (a tenth of a frame
    either side). A sharp peak (a device that passes the band: a frame either side falls well below it) keeps the
    phase slope's fraction, exact for a delay."""
    n = len(a)
    top = float(a[k])
    near = (1.0 - SPREAD_PEAK_TOP) * top
    if n < 5 or top <= 0 or a[(k - 1) % n] < near or a[(k + 1) % n] < near:
        return None
    lo, hi = k - 1, k + 1
    while k - lo < n // 8 and a[(lo - 1) % n] >= near:
        lo -= 1
    while hi - k < n // 8 and a[(hi + 1) % n] >= near:
        hi += 1
    x = np.arange(lo, hi + 1)
    c = np.polyfit((x - k).astype(float), a[x % n].astype(float), 2)
    if not c[0] < 0:
        return None
    v = -c[1] / (2 * c[0])
    return float(k + v) if np.isfinite(v) and lo <= k + v <= hi else None


def frequency_response(stimulus: np.ndarray, response: np.ndarray, fs: int, f_lo: float = 20.0,
                       f_hi: float = 20000.0, per_octave: int = 24, delay_frames: Optional[float] = None,
                       sweep: Optional[Tuple[float, float, float]] = None) -> FrequencyResponse:
    """Gain and phase of `response` against `stimulus` (same length, the stimulus a sweep that fits inside it), by
    deconvolution, averaged over 1/`per_octave`-octave bands.

    `delay_frames` is the analyzer's own output-to-input delay (qa403.sweep.LOOPBACK_DELAY_FRAMES): when it is given,
    exactly that is taken out of the phase, so a device's own lag shows (a 30 kHz roll-off is -34 degrees at 20 kHz;
    fitted away, it read +3.7). Without it the delay is fitted: whole frames from the impulse response's peak, then the
    fraction from the phase slope between 100 Hz and 10 kHz (a spread-out response's peak from its top: _spread_peak). Either way the fit is reported, as fitted_delay_frames.

    `sweep` = (f1, f2, length in frames) of an exponential sweep: the harmonic distortion's echoes of the impulse
    response, which a log sweep puts before it (Farina), are gated out when the sweep is long enough, so a distorting
    device's harmonics don't ripple the low end (1 % H2 and H3: 0.16 dB peak to peak below 200 Hz, 0.010 dB gated).
    `gated` in the result says whether it was."""
    stimulus = np.asarray(stimulus, dtype=float)
    response = np.asarray(response, dtype=float)
    if len(stimulus) != len(response):
        raise ValueError("stimulus and response differ in length")
    n = len(stimulus)
    X, Y = np.fft.rfft(stimulus), np.fft.rfft(response - response.mean())
    f = np.fft.rfftfreq(n, 1 / fs)
    strong = np.abs(X) > np.abs(X).max() * 1e-3
    H = np.where(strong, Y / np.where(strong, X, 1), 0)
    gated = None
    if sweep is not None:
        gated = _gate_harmonics(H, n, fs, *sweep)
        if gated is not None:
            H = np.where(strong, gated, 0)
    a = np.abs(np.fft.irfft(H, n))
    whole = int(np.argmax(a[: n // 2]))
    fitted = float(whole)
    Hw = H * np.exp(2j * np.pi * f * whole / fs)
    fit = strong & (f >= 100) & (f <= min(10000, 0.4 * fs))
    frac = 0.0
    spread = _spread_peak(a, whole)      # a spread-out response: its peak between frames from its top, not the slope
    if spread is not None:
        fitted = spread
    elif fit.sum() > 10:
        frac = _slope_frames(f[fit], np.unwrap(np.angle(Hw[fit])), fs)
        if abs(frac) < 1:
            fitted = whole + frac
    removed = float(delay_frames) if delay_frames is not None else fitted
    # The bands are averaged with the response's own delay (the fit) taken out, whatever is to be removed from the
    # phase: a device that adds delay of its own (a DSP stage, a long filter) leaves a phase that turns across each
    # band, and a complex mean of that reads low (1 ms: 5 dB low at 20 kHz in 1/24-octave bands). The phase of what is
    # left to remove is put back afterwards, at each band's own frequency.
    H = H * np.exp(2j * np.pi * f * fitted / fs)
    edges = f_lo * 2 ** (np.arange(int(np.log2(f_hi / f_lo) * per_octave) + 2) / per_octave)
    centres, gain, phase = [], [], []
    for a, b in zip(edges[:-1], edges[1:]):
        m = (f >= a) & (f < b) & strong
        if m.sum() == 0:
            continue
        # magnitude (power mean) and phase (the mean direction) averaged apart: a complex mean reads low where the phase
        # turns across the band, and with the delay fitted from the phase slope a smooth minimum-phase response was
        # de-rotated as if it were delay (a perfect RIAA stage read -0.23 dB at 20 kHz at 1/3 octave)
        hm = H[m]
        mag = float(np.sqrt(np.mean(np.abs(hm) ** 2)))
        ang = float(np.angle(np.mean(hm / np.maximum(np.abs(hm), 1e-30))))
        fc = float(f[m].mean())                  # where the averaged bins are, not the band's nominal centre
        centres.append(fc)
        gain.append(20 * np.log10(max(mag, 1e-30)))
        phase.append(_wrap_deg(np.degrees(ang) - 360.0 * fc * (fitted - removed) / fs))
    return FrequencyResponse(np.array(centres), np.array(gain), np.array(phase), removed, fitted, gated is not None)


def subtract_curve(f, gain_db, phase_deg, cf, cgain, cphase=None) -> Tuple[np.ndarray, np.ndarray]:
    """(gain, phase) less a correction curve given at frequencies cf (dB, and degrees or None), log-interpolated;
    beyond the curve's ends its end values hold. The phase comes back wrapped to +/-180 degrees."""
    f = np.asarray(f, dtype=float)
    g, p = np.asarray(gain_db, dtype=float), np.asarray(phase_deg, dtype=float)
    cf = np.asarray(cf, dtype=float)
    x, cx = np.log(np.maximum(f, 1e-9)), np.log(np.maximum(cf, 1e-9))
    g = g - np.interp(x, cx, np.asarray(cgain, dtype=float))
    if cphase is not None:
        cp = np.degrees(np.unwrap(np.radians(np.asarray(cphase, dtype=float))))
        p = (p - np.interp(x, cx, cp) + 180.0) % 360.0 - 180.0
    return g, p


def repeat_coherence(stimulus: np.ndarray, responses: np.ndarray, fs: int, f_lo: float = 20.0, f_hi: float = 20000.0,
                     per_octave: int = 24) -> Tuple[np.ndarray, np.ndarray]:
    """(f, coherence) from the same stimulus recorded several times (rows of `responses`): in each
    1/per_octave-octave band, the power of the recordings' mean over the mean of their powers. 1 where every pass read
    the same; pure noise gives 1 / the number of passes, the lowest it can read. The bands are frequency_response's."""
    stimulus = np.asarray(stimulus, dtype=float)
    Y = np.fft.rfft(np.asarray(responses, dtype=float) - np.mean(responses, axis=1, keepdims=True), axis=1)
    X = np.fft.rfft(stimulus)
    f = np.fft.rfftfreq(len(stimulus), 1 / fs)
    strong = np.abs(X) > np.abs(X).max() * 1e-3
    num = np.abs(Y.mean(axis=0)) ** 2
    den = (np.abs(Y) ** 2).mean(axis=0)
    edges = f_lo * 2 ** (np.arange(int(np.log2(f_hi / f_lo) * per_octave) + 2) / per_octave)
    centres, coh = [], []
    for a, b in zip(edges[:-1], edges[1:]):
        m = (f >= a) & (f < b) & strong
        if m.sum() == 0:
            continue
        centres.append(float(f[m].mean()))
        d = float(den[m].sum())
        coh.append(float(num[m].sum()) / d if d > 0 else 0.0)
    return np.array(centres), np.clip(np.array(coh), 0.0, 1.0)


def _xcorr_lag(x: np.ndarray, y: np.ndarray, most: int) -> int:
    """The whole frames by which `y` follows `x`, 0 to `most`: the peak of the size of their cross-correlation (an
    inverting device's is negative), found by FFT with both records zero-padded so that it doesn't wrap."""
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    most = max(0, min(int(most), len(y) - 1))
    if len(x) < 2 or most == 0:
        return 0
    size = 1 << int(np.ceil(np.log2(len(x) + len(y))))
    r = np.fft.irfft(np.conj(np.fft.rfft(x, size)) * np.fft.rfft(y, size), size)[: most + 1]
    return int(np.argmax(np.abs(r)))


def _peak_frames(H: np.ndarray, f: np.ndarray, fs: int, strong: np.ndarray) -> float:
    """The delay a response H (on an rfft grid, of an even block) holds, defined as frequency_response's fit is: whole
    frames from its impulse response's peak, signed within the block, then the fraction from the phase slope between
    100 Hz and 10 kHz where it is under a frame (a spread-out response's peak from its top: _spread_peak). A response spread out in time (a low-pass) has no single delay: its
    peak, its start and its group delay at a frequency differ; the noise methods and the log sweep name the same one,
    so the same device reads the same delay by each (a slope fit read an LR4 100 Hz low-pass as 2.2 ms by periodic
    noise and 4.6 ms by random noise; its impulse response peaks at 4.6 ms)."""
    H = np.where(strong, H, 0)
    n = 2 * (len(H) - 1)
    if n < 2 or not np.any(strong):
        return 0.0
    h = np.fft.irfft(H, n)
    k = int(np.argmax(np.abs(h)))
    spread = _spread_peak(np.abs(h), k)
    if spread is not None:
        return spread - n if spread > n // 2 else spread
    if k > n // 2:
        k -= n
    fit = strong & (f >= 100) & (f <= min(10000, 0.4 * fs))
    if fit.sum() > 10:
        frac = _slope_frames(f[fit], np.unwrap(np.angle(H[fit] * np.exp(2j * np.pi * f[fit] * k / fs))), fs)
        if abs(frac) < 1:
            return k + frac
    return float(k)


def noise_response(stimulus: np.ndarray, response: np.ndarray, fs: int, nfft: int, f_lo: float = 20.0,
                   f_hi: float = 20000.0, per_octave: int = 24, delay_frames: float = 0.0) -> FrequencyResponse:
    """Gain, phase and coherence of `response` against a noise `stimulus`, as a two-channel FFT analyzer finds them:
    Hann-windowed blocks of nfft frames overlapping by half, the cross-spectrum Gxy and the auto-spectra Gxx, Gyy
    summed over them, H = Gxy / Gxx (the H1 estimate: noise at the output averages out of it) and the coherence
    |Gxy|^2 / (Gxx Gyy): 1 where the output is all response to the input, lower where noise, hum or distortion (which
    random noise doesn't repeat) make up part of it.

    `delay_frames` (the analyzer's own) is taken out first: whole frames by lining the blocks up, the fraction from the
    phase. Bands as frequency_response: H from the band's summed spectra, the coherence the band's mean weighted by
    the stimulus."""
    x = np.asarray(stimulus, dtype=float)
    y = np.asarray(response, dtype=float)
    y = y - y.mean()
    whole = int(round(delay_frames))
    frac = float(delay_frames) - whole
    if whole > 0:
        x, y = x[: len(x) - whole], y[whole:]
    n = min(len(x), len(y))
    if n < nfft:
        raise ValueError(f"{n} frames is shorter than one {nfft}-frame block")
    w = np.hanning(nfft + 1)[:-1]
    hop = nfft // 2
    nb = nfft // 2 + 1
    f = np.fft.rfftfreq(nfft, 1 / fs)

    def spectra(lag: int):
        """Gxx, Gyy, Gxy with the response read `lag` frames later than the stimulus (blocks lined up on it)."""
        xs, ys = (x[: len(x) - lag], y[lag:]) if lag > 0 else (x, y)
        count = 1 + (min(len(xs), len(ys)) - nfft) // hop
        gxx, gyy, gxy = np.zeros(nb), np.zeros(nb), np.zeros(nb, dtype=complex)
        for k in range(max(count, 0)):
            X = np.fft.rfft(xs[k * hop: k * hop + nfft] * w)
            Y = np.fft.rfft(ys[k * hop: k * hop + nfft] * w)
            gxx += np.abs(X) ** 2
            gyy += np.abs(Y) ** 2
            gxy += np.conj(X) * Y
        return gxx, gyy, gxy * np.exp(2j * np.pi * f * frac / fs)

    def slope(gxx, gxy) -> float:
        """The delay left in Gxy, frames, from its phase slope between 100 Hz and 10 kHz (0 if it can't be told)."""
        fit = (gxx > gxx.max() * 1e-6) & (f >= 100) & (f <= min(10000, 0.4 * fs))
        if fit.sum() <= 10:
            return 0.0
        return _slope_frames(f[fit], np.unwrap(np.angle(gxy[fit])), fs)
    # A device's own delay turns the phase across each band, and the band's summed cross-spectrum then reads low (as in
    # frequency_response); a long one also slides the response out of the block its stimulus is in. So the whole frames
    # of it are found first from the peak of the cross-correlation of the whole record (the phase slope within a block
    # knows a delay only modulo the block: a device 200 ms late read 3 ms early and -20 dB), the blocks lined up on
    # them, and the fraction left fitted from the phase slope; the phase of all of it is put back at each band's
    # frequency afterwards. The record bounds the delay: at least one block must remain once it is lined up.
    lag = _xcorr_lag(x[:n], y[:n], n - nfft)
    gxx, gyy, gxy = spectra(lag)
    with np.errstate(divide="ignore", invalid="ignore"):
        peak = lag + _peak_frames(gxy / np.maximum(gxx, 1e-300), f, fs, gxx > gxx.max() * 1e-6)
    rest = slope(gxx, gxy)
    # once lined up, what is left is a fraction of a frame: a slope steeper than this is noise's, and a device never
    # answers before it is driven
    if abs(rest) > nfft / 8 or lag + rest < -1.0:
        rest = 0.0
    own = lag + rest
    gxy = gxy * np.exp(2j * np.pi * f * rest / fs)
    used = 1 + (n - lag - nfft) // hop
    strong = gxx > gxx.max() * 1e-6
    with np.errstate(divide="ignore", invalid="ignore"):
        coh = np.where(strong, np.abs(gxy) ** 2 / np.maximum(gxx * gyy, 1e-300), 0.0)
    edges = f_lo * 2 ** (np.arange(int(np.log2(f_hi / f_lo) * per_octave) + 2) / per_octave)
    centres, gain, phase, cohs = [], [], [], []
    for a, b in zip(edges[:-1], edges[1:]):
        sel = (f >= a) & (f < b) & strong
        if sel.sum() == 0:
            continue
        h = gxy[sel].sum() / gxx[sel].sum()
        fc = float(f[sel].mean())
        centres.append(fc)
        gain.append(20 * np.log10(max(abs(h), 1e-30)))
        phase.append(_wrap_deg(np.degrees(np.angle(h)) - 360.0 * fc * own / fs))
        cohs.append(float(np.sum(coh[sel] * gxx[sel]) / np.sum(gxx[sel])))
    # the delay reported is the impulse response's peak, as the log sweep's (own, the slope's, only lines the bands up)
    return FrequencyResponse(np.array(centres), np.array(gain), np.array(phase), float(delay_frames), float(delay_frames) + peak, False,
                             np.clip(np.array(cohs), 0.0, 1.0), used)


def periodic_noise_response(noises: np.ndarray, response: np.ndarray, fs: int, f_lo: float = 20.0, f_hi: float = 20000.0,
                            per_octave: int = 24, delay_frames: float = 0.0) -> FrequencyResponse:
    """Gain, phase and coherence of `response` against periodic random noise (signals.periodic_noise: each of the
    `noises`, count x period, played twice): the second playing of each read whole with no window (the device has
    settled to it, so nothing leaks), and their cross- and auto-spectra summed as noise_response sums its blocks. The
    noise is new each time, so hum, noise and distortion average out of H and show in the coherence.

    `delay_frames` (the analyzer's own) is taken out as in noise_response: whole frames by reading each period that
    much later, the fraction from the phase. A delay of the device's own is found in whole frames from the peak of the
    cross-correlation of the noises as played (each twice) with the record, which knows it beyond the period (the
    phase slope knows it only modulo the period), each period then read that much later again less up to a quarter of
    a period (the peak is not the start of a spread response; the difference is turned back in the phase, exactly), and
    its fraction from the phase slope. A device that late leaves fewer periods in the record: those are read (`averages` says how many)."""
    xs = np.atleast_2d(np.asarray(noises, dtype=float))
    y = np.asarray(response, dtype=float)
    y = y - y.mean()
    nfft = xs.shape[1]
    whole = int(round(delay_frames))
    frac = float(delay_frames) - whole
    played = np.repeat(xs, 2, axis=0).ravel()          # the noises as played: each twice, settle then read
    lag = _xcorr_lag(played, y[max(whole, 0):], len(y) - max(whole, 0) - 2 * nfft) if len(y) - whole >= 2 * nfft else 0
    # The peak of the cross-correlation is the response's peak, not its start: a device whose impulse response is spread
    # out (a low-pass, a crossover's output) peaks some way after it starts answering, and a period read from the peak
    # on already holds the start of the answer to the next noise at its end, which leaks into every bin. The steady state
    # holds for any period that starts no later than the response does and after the last one has died away, and reading
    # it earlier is a rotation within the period, exact at every bin: so each period is read up to a quarter of a period
    # before the peak (from the analyzer's own delay on, for a device less late than that), and turned back by as much.
    back = min(lag, nfft // 4)
    start = whole + lag - back
    count = min(len(xs), (len(y) - start) // (2 * nfft))
    if count < 1:
        raise ValueError(f"{len(y)} frames hold no noise played twice over ({2 * nfft} frames)")
    f = np.fft.rfftfreq(nfft, 1 / fs)
    nb = len(f)
    gxx, gyy, gxy = np.zeros(nb), np.zeros(nb), np.zeros(nb, dtype=complex)
    for k in range(count):
        X = np.fft.rfft(xs[k])
        Y = np.fft.rfft(y[start + (2 * k + 1) * nfft: start + (2 * k + 2) * nfft])
        gxx += np.abs(X) ** 2
        gyy += np.abs(Y) ** 2
        gxy += np.conj(X) * Y
    gxy = gxy * np.exp(2j * np.pi * f * (frac + back) / fs)
    with np.errstate(divide="ignore", invalid="ignore"):
        peak = lag + _peak_frames(gxy / np.maximum(gxx, 1e-300), f, fs, gxx > gxx.max() * 1e-6)
    fit = (gxx > gxx.max() * 1e-6) & (f >= 100) & (f <= min(10000, 0.4 * fs))
    rest = 0.0
    if fit.sum() > 10:
        d = _slope_frames(f[fit], np.unwrap(np.angle(gxy[fit])), fs)
        # once lined up, a fraction of a frame is left: steeper is noise's, and a device never answers before it is driven
        rest = d if abs(d) < nfft / 8 and lag + d >= -1.0 else 0.0
    own = lag + rest
    gxy = gxy * np.exp(2j * np.pi * f * rest / fs)
    strong = gxx > gxx.max() * 1e-6
    with np.errstate(divide="ignore", invalid="ignore"):
        coh = np.where(strong, np.abs(gxy) ** 2 / np.maximum(gxx * gyy, 1e-300), 0.0)
    edges = f_lo * 2 ** (np.arange(int(np.log2(f_hi / f_lo) * per_octave) + 2) / per_octave)
    centres, gain, phase, cohs = [], [], [], []
    for a, b in zip(edges[:-1], edges[1:]):
        sel = (f >= a) & (f < b) & strong
        if sel.sum() == 0:
            continue
        h = gxy[sel].sum() / gxx[sel].sum()
        fc = float(f[sel].mean())
        centres.append(fc)
        gain.append(20 * np.log10(max(abs(h), 1e-30)))
        phase.append(_wrap_deg(np.degrees(np.angle(h)) - 360.0 * fc * own / fs))
        cohs.append(float(np.sum(coh[sel] * gxx[sel]) / np.sum(gxx[sel])))
    return FrequencyResponse(np.array(centres), np.array(gain), np.array(phase), float(delay_frames), float(delay_frames) + peak, False,
                             np.clip(np.array(cohs), 0.0, 1.0), count)


def impulse_response(stimulus: np.ndarray, response: np.ndarray, fs: int, delay_frames: float,
                     sweep: Optional[Tuple[float, float, float]] = None, taper: float = 0.1,
                     gauss_f3: Optional[float] = None, against=None) -> np.ndarray:
    """The impulse response by deconvolution, as frequency_response finds it: the analyzer's own delay taken out (time 0
    at index 0, negative times wrapped to the end), the sweep's harmonic echoes gated out when it is long enough, and
    the top `taper` of the swept band rolled off with a raised cosine, so the band's own hard edge doesn't ring.
    gauss_f3 also rolls it off as a Gaussian, -3 dB there, as a scope's bandwidth would: then a flat device's step
    response doesn't overshoot at all, and only the device's own ringing shows. `against`, a function of frequency
    giving a complex response, is divided out: the impulse response of what is left (a phono stage against the RIAA
    curve: how far it is from the curve, as an impulse)."""
    stimulus = np.asarray(stimulus, dtype=float)
    response = np.asarray(response, dtype=float)
    n = len(stimulus)
    X, Y = np.fft.rfft(stimulus), np.fft.rfft(response - response.mean())
    f = np.fft.rfftfreq(n, 1 / fs)
    strong = np.abs(X) > np.abs(X).max() * 1e-3
    H = np.where(strong, Y / np.where(strong, X, 1), 0)
    if sweep is not None:
        gated = _gate_harmonics(H, n, fs, *sweep)
        if gated is not None:
            H = np.where(strong, gated, 0)
    H = H * np.exp(2j * np.pi * f * float(delay_frames) / fs)
    if against is not None:
        T = np.asarray(against(f), dtype=complex)
        H = np.where(np.abs(T) > 0, H / np.where(np.abs(T) > 0, T, 1), 0)
    if strong.any() and taper > 0:
        top = float(f[strong].max())
        a = top * (1 - taper)
        roll = np.where(f <= a, 1.0, np.where(f >= top, 0.0, 0.5 + 0.5 * np.cos(np.pi * (f - a) / max(top - a, 1e-9))))
        H = H * roll
    if gauss_f3:
        H = H * np.exp(-(np.log(2) / 2) * (f / gauss_f3) ** 2)
    return np.fft.irfft(H, n)


def gated_response(h: np.ndarray, fs: int, gate_s: float, f_lo: float = 20.0, f_hi: float = 20000.0,
                   per_octave: int = 24) -> Tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """(f, gain dB, phase degrees, the device's own delay in frames) from the first gate_s of an impulse response (time 0
    at index 0, the analyzer's own delay already out, negative times wrapped to the end), averaged over
    1/per_octave-octave bands: what arrives later (a reflection, an echo, a room) is left out. The gate opens a tenth
    of its length (48 frames at least) before time 0 with a raised-cosine rise, and closes over its last quarter.
    Nothing is read below 1/gate_s: a gate that long can't tell lower frequencies apart, and nothing above f_hi (the
    sweep's top: the band past it is empty). The device's own delay (the peak inside the gate, then the phase slope)
    is taken out before the bands are averaged, as frequency_response does (left in, 1 ms read -5.4 dB at 20 kHz at
    1/24 octave), and put back into the phase at each band's frequency."""
    n = len(h)
    post = max(8, min(int(round(gate_s * fs)), n // 2))
    pre = min(max(48, post // 10), n // 4)        # room for a band-limited click's ringing before time 0
    w = np.zeros(n)
    w[:post] = 1.0
    fall = max(2, post // 4)
    w[post - fall:post] = 0.5 + 0.5 * np.cos(np.pi * (np.arange(fall) + 1) / (fall + 1))
    w[n - pre:] = 0.5 - 0.5 * np.cos(np.pi * (np.arange(pre) + 1) / (pre + 1))
    hw = h * w
    H = np.fft.rfft(hw)
    f = np.fft.rfftfreq(n, 1 / fs)
    whole = int(np.argmax(np.abs(hw[:post])))
    Hw = H * np.exp(2j * np.pi * f * whole / fs)
    fit = (f >= 100) & (f <= min(10000, 0.4 * fs, f_hi))
    own = float(whole)
    if fit.sum() > 10:
        frac = _slope_frames(f[fit], np.unwrap(np.angle(Hw[fit])), fs)
        if abs(frac) < 1:
            own = whole + frac
    H = H * np.exp(2j * np.pi * f * own / fs)
    f_lo = max(f_lo, 1.0 / (post / fs))
    edges = f_lo * 2 ** (np.arange(int(np.log2(max(f_hi / f_lo, 1.0001)) * per_octave) + 2) / per_octave)
    centres, gain, phase = [], [], []
    for a, b in zip(edges[:-1], edges[1:]):
        m = (f >= a) & (f < b) & (f <= f_hi)
        if m.sum() == 0:
            continue
        hm = H[m]
        mag = float(np.sqrt(np.mean(np.abs(hm) ** 2)))        # magnitude and phase apart, as frequency_response
        if mag <= 0:
            continue
        ang = float(np.angle(np.mean(hm / np.maximum(np.abs(hm), 1e-30))))
        fc = float(f[m].mean())
        centres.append(fc)
        gain.append(20 * np.log10(mag))
        phase.append(_wrap_deg(np.degrees(ang) - 360.0 * fc * own / fs))
    return np.array(centres), np.array(gain), np.array(phase), own


def _gate_harmonics(H: np.ndarray, n: int, fs: int, f1: float, f2: float, length: float) -> Optional[np.ndarray]:
    """Gate the impulse response around its peak to drop an exponential sweep's harmonic echoes, which land before it
    (order k at length*ln(k)/ln(f2/f1) frames earlier, wrapped round to the end): keep from half-way to the H2 echo
    before the peak to half the record after it, with raised-cosine tapers a quarter of the H2 distance long (the
    shape tonebench uses). None when that leaves less than 0.1 s before the peak: the gate would then cut into the
    response's own low-frequency ringing and ripple the bottom octave itself (0.09 dB on a 65536-frame sweep, against
    0.007 dB on the 131072-frame default)."""
    if not (f2 > f1 > 0) or length <= 0:
        return None
    d2 = length * np.log(2) / np.log(f2 / f1)
    pre, post = int(d2 / 2), n // 2
    if pre < 0.1 * fs:
        return None
    tap = max(1, pre // 2)
    h = np.fft.irfft(H, n)
    peak = int(np.argmax(np.abs(h)))
    off = np.arange(-pre, post + 1)
    edge = np.minimum(off + pre, post - off)
    g = np.zeros(n)
    g[(off + peak) % n] = np.where(edge >= tap, 1.0, 0.5 - 0.5 * np.cos(np.pi * edge / tap))
    # what the gate drops is held at its mean, not cut to zero: the response's mean is taken out before the
    # deconvolution, so H is 0 at DC whatever the device, which puts a constant offset under the whole impulse
    # response; cut to the gate's length, that offset leaked into the bottom octaves (a perfect wire read -10 us of
    # group delay at 20 Hz and +170 us at 12 Hz on a 10 Hz, 131072-frame sweep). The echoes themselves average out.
    out = g == 0
    m = float(h[out].mean()) if out.any() else 0.0
    return np.fft.rfft(h * g + m * (1.0 - g))
