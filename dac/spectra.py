"""Spectra with their noise bandwidth: windows' factors, power and vector averages, band sums, density and line power
[design 7.3, 10.1, T4, T8, T26; Heinzel 2002, sections 8 to 11; AES17 5.2.10, B.3, B.5.1].

Conventions. A Spec's `pwr` is volts squared per bin, one-sided, scaled so that a sum of bins over a band is the band's
power whatever the window (the power-correct scaling: Heinzel's PS [Heinzel 2002, eq. 23] divided by the normalised
noise bandwidth NENBW [eq. 21], which is his PSD [eq. 24] times the bin width): white noise of variance s^2 puts s^2
into the bins from 0 to half the rate. Its `amp` is the RMS of a bin-centred tone in that bin (the amplitude-correct
scaling, Heinzel's LS [eq. 26], the square root of his PS). The two differ by the window's noise bandwidth in bins,
which every Spec carries, computed from the window as applied, never from a table [Heinzel 2002, section 9, eq. 21]:
amp^2 = pwr x nbw_bins, and a density is amp / sqrt(nbw_bins x bin width) [eq. 24, 25].

The DC bin and the bin at half the rate (even lengths) are not doubled, being half a bin's cell each on the positive
side: a DC level V reads amp V, and white noise reads the same density there as elsewhere. This departs from
Heinzel, who applies the factor 2 to every bin, the first and last included [Heinzel 2002, section 9, after eq. 23]:
here a band sum that reaches DC or half the rate is to stay exact.

Noise is read from power averages, never from a vector average, which keeps only what is locked to the blocks
[design 7.3; Dunn AN-5 p. 80; Heinzel 2002, section 10]. With overlapped blocks the averages that count are fewer than
the blocks: `effective_averages` (qa403.measure) follows Welch's variance of an overlapped average (P. D. Welch, 1967,
Heinzel's reference 1) with Heinzel's overlap correlation
[Heinzel 2002, section 10, eq. 27].

Bands are fixed in hertz [AES17 B.5.1]: band_power weights each bin by the share of its cell inside the band, so a
band sum does not move with the FFT length. Everything is a function of numpy arrays, one channel at a time.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Optional

import numpy as np

from dac import filters as _F
from qa403 import measure as _M

# Heinzel's HFT248D flat-top [Heinzel 2002, D.3.9, eq. 194, coefficients as printed]: ten cosine terms, highest side
# lobe -248.4 dB at 13.37 bins, first zero at 11 bins, noise bandwidth 5.6512 bins [eq. 195], recommended overlap
# 84.1 % [D.3.9; Table 2]. Verified here against all four (tests/test_dac_spectra.py): the window as built reaches
# -248.4 dB and 5.6512 bins.
HFT248D = (1.0, -1.985844164102, 1.791176438506, -1.282075284005, 0.667777530266, -0.240160796576,
           0.056656381764, -0.008134974479, 0.000624544650, -0.000019808998, 0.000000132974)
# The plain Blackman window, a textbook window (Blackman and Tukey; listed in Harris, 1978, which is AES17's Annex C
# reference on windows): the "exact" Blackman coefficients rounded to 0.42, 0.5, 0.08.
# Noise bandwidth 1.7268 bins, factor 0.7610 [design T8, Appendix B]. Heinzel does not list it.
BLACKMAN = (0.42, -0.5, 0.08)

WINDOWS = tuple(_M.WINDOWS) + ("blackman", "hft248d")

# Half-width in bins of a bin-centred line's main lobe (its first zero), for line_power. Cosine sums of m terms past
# the first reach their zero at m + 1 bins [Heinzel 2002, C.4, C.6, D.3.9: Hann 2, Blackman-Harris 4, HFT248D 11];
# Kaiser's at sqrt(1 + alpha^2) with alpha = beta/pi [Heinzel 2002, Table 4, the column "zero"]; qa403's figures for
# its others. "rect" is 0: here a rectangular window is used only where the lines sit on bins (one exact period, a
# vector average of blocks locked to the signal), and a line on a bin is all in that bin [AES17 A.2, B.2].
LOBE_BINS = {"rect": 0, "bartlett": 2, "hamming": 2, "hann": 2, "blackman": 3, "blackmanharris": 4, "flattop": 5,
             "kaiser5": 2, "kaiser7": 3, "kaiser14": 5, "equiripple": 7, "hft248d": 11}

DETRENDS = ("record", "block", "none")


def window(name: str, n: int) -> np.ndarray:
    """A periodic window of n points (the FFT convention, Heinzel's z = 2 pi j / N for a cosine sum
    [Heinzel 2002, eq. 122, 123]): qa403.measure's, plus the plain Blackman and HFT248D."""
    if n < 1:
        raise ValueError(f"window length {n!r}: one point or more")
    if name == "blackman":
        return _cosine_sum(BLACKMAN, n)
    if name == "hft248d":
        return _cosine_sum(HFT248D, n)
    if name not in _M.WINDOWS:
        raise ValueError(f"window {name!r}: choose one of {', '.join(WINDOWS)}")
    return np.asarray(_M.window(name, n), dtype=float)


_window_of = window               # the functions below take a window's name as an argument called `window`


def _cosine_sum(a, n: int) -> np.ndarray:
    # w_j = sum_k a_k cos(k z), z = 2 pi j / n [Heinzel 2002, eq. 122, 123]
    z = 2.0 * np.pi * np.arange(n) / n
    w = np.zeros(n)
    for m in range(len(a) - 1, -1, -1):          # smallest terms first, for the far side lobes' sake
        w += a[m] * np.cos(m * z)
    return w


def nbw_bins(window: np.ndarray) -> float:
    """The window's equivalent noise bandwidth in bins, from the window as applied: N sum(w^2) / (sum w)^2, Heinzel's
    NENBW = N S2 / S1^2 [Heinzel 2002, eq. 19 to 21]."""
    w = np.asarray(window, dtype=float)
    s1 = float(np.sum(w))
    if s1 == 0.0:
        raise ValueError("a window that sums to zero has no noise bandwidth")
    return float(len(w) * np.sum(w * w) / (s1 * s1))


def amp_factor(window: np.ndarray) -> float:
    """The window's amplitude factor as the design gives it [design Appendix B, T8]: its coherent gain over its RMS,
    mean(w) / sqrt(mean(w^2)) = 1 / sqrt(nbw_bins) (Blackman 0.7610, four-term Blackman-Harris 0.7063). It is the
    factor between a spectrum scaled for tones and one scaled for noise, the square root of the ratio of Heinzel's PSD
    per bin to his PS, sqrt(PSD x bin width / PS) [Heinzel 2002, eq. 23, 24]. It is not the plain coherent gain mean(w) (Blackman 0.42): that is
    coherent_gain()."""
    w = np.asarray(window, dtype=float)
    return float(np.mean(w) / math.sqrt(float(np.mean(w * w))))


def coherent_gain(window: np.ndarray) -> float:
    """The window's plain coherent gain, mean(w) (0.5 for Hann, 0.42 for Blackman): Heinzel's S1 / N
    [Heinzel 2002, eq. 19]."""
    return float(np.mean(np.asarray(window, dtype=float)))


# The overlap figures are defined once, in qa403.measure, and bound here under this module's names: the overlap
# correlation [Heinzel 2002, section 10, eq. 27] and amplitude or power flatness [section 10] of a window array,
# the hop, and the effective averages of a window array at a hop (Welch's variance with that correlation).
overlap_correlation = _M.overlap_correlation
flatness = _M.overlap_flatness
_hop = _M.overlap_hop
effective_averages = _M.effective_averages_of


def recommended_overlap(window_name: str, n: int = 8192) -> float:
    """Heinzel's recommended overlap of this module's window `window_name` (Blackman and HFT248D included), by
    qa403.measure.recommended_overlap_of: the overlap where amplitude flatness less overlap correlation is largest
    [Heinzel 2002, section 10]; Hann 50.0 %, HFT248D 84.1 % [Heinzel 2002, Table 2]. Computed from the window, never
    from a table."""
    return _M.recommended_overlap_of(window(window_name, n))


@dataclass
class Spec:
    """A one-sided spectrum and what is needed to read it as levels or densities later: the noise bandwidth is
    recorded with it, as Heinzel asks [Heinzel 2002, section 9; design 7.3]."""
    f: np.ndarray                 # Hz, the bins' centres, 0 to half the rate
    pwr: np.ndarray               # V^2 per bin: sums over a band give the band's power
    amp: np.ndarray               # V RMS of a bin-centred tone in that bin
    fs: float                     # the sample rate the spectrum was taken at
    n: int                        # the FFT length (block length)
    window_name: str
    nbw_bins: float               # the window's noise bandwidth in bins, as applied [Heinzel 2002, eq. 21]
    averages: int = 1             # blocks averaged into it
    effective_averages: float = 1.0   # the averages that count for the noise's scatter [Heinzel 2002, section 10]

    @property
    def bin_hz(self) -> float:
        return float(self.fs) / self.n

    @property
    def nbw_hz(self) -> float:
        return self.nbw_bins * self.bin_hz

    def to_json(self) -> dict:
        """The description only; arrays are left out, as the data model's to_json does."""
        return {"fs": float(self.fs), "n": int(self.n), "window": self.window_name, "nbwBins": float(self.nbw_bins),
                "binHz": self.bin_hz, "averages": int(self.averages),
                "effectiveAverages": float(self.effective_averages)}


def _one_sided(X: np.ndarray, n: int, s2: float) -> np.ndarray:
    """|X|^2 of rfft bins to V^2 per bin, power-correct: 2|X|^2 / (n^2 mean(w^2)) = 2|X|^2 / (n S2), Heinzel's PSD
    [Heinzel 2002, eq. 24] times the bin width fs / n; the DC bin and an even length's last bin not doubled (a
    departure from Heinzel: see the module's docstring)."""
    p = (2.0 / (n * n * s2)) * (X.real ** 2 + X.imag ** 2)
    p[..., 0] *= 0.5
    if n % 2 == 0:
        p[..., -1] *= 0.5
    return p


def _make(pwr: np.ndarray, fs: float, n: int, name: str, nbw: float, averages: int, eff: float) -> Spec:
    f = np.fft.rfftfreq(n, 1.0 / fs)
    return Spec(f, pwr, np.sqrt(pwr * nbw), float(fs), int(n), name, float(nbw), int(averages), float(eff))


_CHUNK = 1 << 22                  # samples of blocks transformed at once, so a long record never needs all its blocks in memory


def power_average(x: np.ndarray, fs: float, n: int, window: str = "hann", overlap: float = 0.5,
                  detrend: str = "record") -> Spec:
    """The power average of windowed blocks of n samples, `overlap` apart: Welch's overlapped segmented average
    [Heinzel 2002, sections 10, 12; design 7.3]. As many whole blocks as the record holds; the record's tail beyond the
    last is not read. detrend: "record" takes the whole record's mean off first
    [Heinzel 2002, section 11, way 1: only DC goes, nothing in the low bins], "block" each block's mean before its
    window [way 4], "none" nothing."""
    x = np.asarray(x, dtype=float)
    if x.ndim != 1:
        raise ValueError("power_average reads one channel: a 1-D array")
    n = int(n)
    if n < 2 or len(x) < n:
        raise ValueError(f"a record of {len(x)} samples holds no block of {n}")
    if detrend not in DETRENDS:
        raise ValueError(f"detrend {detrend!r}: choose one of {', '.join(DETRENDS)}")
    if detrend == "record":
        x = x - x.mean()
    w = _window_of(window, n)
    s2 = float(np.mean(w * w))
    hop = _hop(n, overlap)
    m = 1 + (len(x) - n) // hop
    acc = np.zeros(n // 2 + 1)
    per = max(1, _CHUNK // n)
    for b0 in range(0, m, per):
        k = np.arange(b0, min(m, b0 + per))
        idx = (k * hop)[:, None] + np.arange(n)[None, :]
        blk = x[idx]
        if detrend == "block":
            blk = blk - blk.mean(axis=1, keepdims=True)
        acc += _one_sided(np.fft.rfft(blk * w, axis=1), n, s2).sum(axis=0)
    return _make(acc / m, fs, n, window, nbw_bins(w), m, effective_averages(w, hop, m))


def vector_average(blocks: np.ndarray, fs: float, window: str = "rect") -> Spec:
    """The vector (synchronous) average of equal blocks, shape [M, n]: their transforms averaged as complex numbers,
    so only what is locked to the blocks stays [Dunn AN-5 p. 80; AP 2700 p. 277]. Never used for noise
    [design 7.3]. One spectrum's scatter: effective averages 1."""
    b = np.asarray(blocks, dtype=float)
    if b.ndim == 1:
        b = b[None, :]
    if b.ndim != 2 or b.shape[1] < 2:
        raise ValueError("vector_average needs blocks shaped [M, n], n of 2 or more")
    m, n = b.shape
    w = _window_of(window, n)
    X = np.fft.rfft(b * w, axis=1).mean(axis=0)
    return _make(_one_sided(X, n, float(np.mean(w * w))), fs, n, window, nbw_bins(w), m, 1.0)


def exact(x_period: np.ndarray, fs: float) -> Spec:
    """The spectrum of one exact period, with no window: every line of the period on a bin, nothing leaking (the
    coherent part, the signal as sent), as synchronous analysis has it [AES17 A.2, B.2]."""
    x = np.asarray(x_period, dtype=float)
    if x.ndim != 1 or len(x) < 2:
        raise ValueError("exact reads one channel's period: a 1-D array of 2 samples or more")
    n = len(x)
    return _make(_one_sided(np.fft.rfft(x), n, 1.0), fs, n, "rect", 1.0, 1, 1.0)


def bin_weights(sp: Spec, lo: float, hi: float) -> np.ndarray:
    """Each bin's share of the band [lo, hi] in hertz: the part of its cell (its centre +/- half a bin; half a cell
    at DC and at half the rate) inside the band. So a band is fixed in hertz, not in bins [AES17 B.5.1]; the
    fractional share at the band's ends is the program's own [design 10.1]."""
    if hi < lo:
        raise ValueError(f"band {lo!r} to {hi!r} Hz: the top is below the bottom")
    b = sp.bin_hz
    a = np.maximum(sp.f - b / 2.0, 0.0)
    z = np.minimum(sp.f + b / 2.0, sp.fs / 2.0)
    width = z - a
    inside = np.clip(np.minimum(z, hi) - np.maximum(a, lo), 0.0, None)
    return np.where(width > 0, inside / np.where(width > 0, width, 1.0), 0.0)


def notch_as_applied(sp: Spec, notch):
    """The notch as band_power applies it to this spectrum. A second-order notch is itself. A removed-bins notch is
    never narrower than the window's main lobe as a whole number of cells, (2 LOBE_BINS + 1) bins, so that every bin
    of a fundamental's lobe goes wherever it lies between bins [design 10.1, Decision 8; AES17 5.2.8, B.3]: a
    narrower one comes back widened to that, its describe() saying so, since otherwise the lobe's skirts would be
    read as noise and the width would depend on the FFT length [AES17 B.5.1]."""
    if notch is None or notch.shape != "removed-bins":
        return notch
    if sp.window_name not in LOBE_BINS:
        raise ValueError(f"window {sp.window_name!r}: no main lobe known, so removed bins can't be sized")
    least = (2 * LOBE_BINS[sp.window_name] + 1) * sp.bin_hz
    if notch.width >= least:
        return notch
    return replace(notch, width_hz=least, widened_from_hz=notch.width)


def band_power(sp: Spec, lo: float, hi: float, weight: Optional[str] = None, notch=None) -> float:
    """The power in volts squared from lo to hi hertz: the sum of bins weighted by their share of the band, through
    the weighting `weight` (a name of dac.filters.WEIGHTINGS; None is none), taken at the bin's centre, and the notch
    (a dac.filters.Notch): a second-order one taken at the bin's centre, removed bins as the share of each bin's cell
    inside the removed band, which is fixed in hertz and at least the window's main lobe (notch_as_applied). A
    frequency-domain filter [AES17 5.2.10, B.5.1]: AES17's low-pass [AES17 5.2.5] is band_power(sp, 20, 20000).
    With removed bins each cell keeps the share of it inside the band less the share inside both the band and the
    removed band (both are spans of the same cell, so their shares are subtracted, not multiplied)."""
    g = bin_weights(sp, lo, hi)
    if notch is not None:
        nt = notch_as_applied(sp, notch)
        if nt.shape == "removed-bins":
            a, z = max(lo, nt.f0 - nt.width / 2.0), min(hi, nt.f0 + nt.width / 2.0)
            if z > a:
                g = np.clip(g - bin_weights(sp, a, z), 0.0, None)
        else:
            g = g * _F.notch_response(nt, sp.f)
    if weight is not None and weight != "none":
        g = g * _F.weighting(weight, sp.f)
    return float(np.sum(g * sp.pwr))


def density(sp: Spec) -> np.ndarray:
    """V per root hertz in each bin, from the window's noise bandwidth: amp / sqrt(nbw_bins x cell), Heinzel's LSD
    [Heinzel 2002, eq. 24, 25], the cell a bin wide (half a bin at DC and at half the rate, the departure of the
    module's docstring) [design T26]. White noise reads the same under every window and FFT length, the
    two end cells included. The DC cell is a noise reading only of a spectrum taken with detrend "none": a mean taken
    off the record or the blocks takes part of the noise near DC with it, so after detrending that cell reads low."""
    cell = np.full(len(sp.f), sp.bin_hz)
    cell[0] *= 0.5
    if sp.n % 2 == 0:
        cell[-1] *= 0.5
    return np.sqrt(sp.amp ** 2 / (sp.nbw_bins * cell))


def line_power(sp: Spec, f: float, lobe_bins: Optional[int] = None) -> float:
    """A line's power in volts squared: the bins within its main lobe summed (lobe_bins either side of where it lies;
    by default the window's first zero, LOBE_BINS), not one or two bins: a window-width filter
    [AES17 B.1, B.3; design 8.6]. Whatever noise lies in the lobe is counted with it."""
    if lobe_bins is None:
        if sp.window_name not in LOBE_BINS:
            raise ValueError(f"window {sp.window_name!r}: no main lobe known; give lobe_bins")
        lobe_bins = LOBE_BINS[sp.window_name]
    # A line below 0 Hz or above half the rate is not in the one-sided spectrum (Spec.f), so it has no power here;
    # read otherwise, its lobe would reach the end bins and take their power for its own (the program's own choice).
    if not 0.0 <= float(f) <= float(sp.fs) / 2.0:
        return 0.0
    u = float(f) / sp.bin_hz
    k0 = max(0, int(math.ceil(u - lobe_bins - 1e-9)))
    k1 = min(len(sp.pwr) - 1, int(math.floor(u + lobe_bins + 1e-9)))
    if lobe_bins == 0:
        k0 = k1 = min(len(sp.pwr) - 1, max(0, int(round(u))))
    if k1 < k0:
        return 0.0
    return float(np.sum(sp.pwr[k0:k1 + 1]))
