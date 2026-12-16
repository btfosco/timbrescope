"""Cross-correlation averaging: one device channel fed to both of the analyzer's inputs, and the cross-spectrum of the
two inputs averaged over the blocks, mean of L(f) conj(R(f)), in place of each input's power average.

What both inputs carry alike (the device's signal, its distortion, its noise, and anything common to both inputs: hum
both pick up, the analyzer's reference) keeps its expectation. What each input adds on its own (the analyzer's input
noise, its two converters' noise independent) has mean nought in the cross-spectrum, and its magnitude falls with the
number of blocks N.

The derivation, per bin (complex Gaussian bins, a and b each input's own noise of powers Pa, Pb, s the common part of
power Ps; N independent blocks):

    C = (1/N) sum_k (s_k + a_k) conj(s_k + b_k),   E[C] = Ps,   E|C - Ps|^2 = (Ps + Pa)(Ps + Pb) / N

With nothing common (Ps = 0), conditionally on the b's, C is complex Gaussian of power Pa sum|b_k|^2 / N^2, and
sum|b_k|^2 / Pb is Gamma(N, 1), so exactly

    E|C| = c_N sqrt(Pa Pb / N),   c_N = (sqrt(pi) / 2) Gamma(N + 1/2) / (Gamma(N) sqrt(N))

c_1 = pi/4 (0.785), c_N rises to sqrt(pi)/2 (0.886) as N grows. The magnitude drawn is in power units (V^2 a bin), so
the residual of the analyzer's own noise, against its power average sqrt(Pa Pb), lies 10 log10(sqrt(N) / c_N) dB down:
5 dB for every tenfold of averages, plus 10 log10(1 / c_N) (1.05 dB at N = 1, 0.53 dB from about N = 16 on). It
never falls to nought: that residual is the BIAS of the magnitude, and this module states it (floor_*), it never takes
it off. A figure within the residual's reach is printed as a bound, "<" the figure read (the magnitude summed over a
band is at least the common power summed, short of the band's own scatter, so the bound holds).

The two inputs must carry ONE signal for this to mean anything: two different signals (the device's two channels, one
on each input) have little in common and their cross-spectrum reads far under either; one input disconnected the
same. same_signal() tests it from the run's own blocks before the result is believed."""
from __future__ import annotations

import math
from typing import Dict, Optional, Sequence

import numpy as np

from qa403 import measure as M

NAME = "Cross-correlation"          # the Averaging type's choice (thd.avgType, noise.avgType)

# the same-signal check's tolerances (xcorr.same): one output split to both inputs reads alike on both to the inputs'
# own match (hundredths of a dB on the analyzer), while a level apart by this much means the inputs do not carry one
# signal, and the cross magnitude, the geometric mean of the two, would be half of it off
SAME_LEVEL_DB = 0.5                 # the tone's level, IN R against IN L
SAME_PHASE_DEG = 5.0                # the tone's phase, IN R against IN L (both inputs sampled together)
SAME_BAND_DB = 1.0                  # with no tone: the inputs' power over the band
SAME_BAND_PHASE_DEG = 10.0          # with no tone: the phase of what the band holds in common
COMMON_Z = 5.0                      # with no tone: what the band holds in common stands this many of its own standard
                                    # deviations over nought, or nothing common is seen
OWN_CLEAR = 2.0                     # with no tone and the analyzer's own floor known: the inputs read this many times it
OWN_ACCOUNTED = 0.5                 # ... and what they hold in common is at least this share of what they read over it
FLOOR_MARGIN_MIN = 0.05             # a band reading within its floor's reach: at most this share over it, or the scatter's
FLOOR_SCATTER_SD = 4.0              # ... that many standard deviations of the band's sum, whichever is more
CLOSE_DB = 9.54                     # a reading under three times its floor (as the baseline's comparison says it) is close


def residual_factor(n: float) -> float:
    """c_N: the mean magnitude of the cross-average of N blocks of independent noise, over sqrt(Pa Pb / N)."""
    n = max(1.0, float(n))
    return math.sqrt(math.pi) / 2.0 * math.exp(math.lgamma(n + 0.5) - math.lgamma(n)) / math.sqrt(n)


def suppression_db(n: float) -> float:
    """How far the residual of the inputs' own noise lies under their power average, in dB of the magnitude drawn
    (power units): 10 log10(sqrt(N) / c_N). 5 dB a tenfold of averages, and 0.53 dB more from about 16 on."""
    n = max(1.0, float(n))
    return 10.0 * math.log10(math.sqrt(n) / residual_factor(n))


def stats_averages(n: float) -> int:
    """The number of power averages whose noise statistics the cross magnitude is read with (the median floors' factor,
    the harmonic gates): the magnitude of a cross-average is not a power average's chi-squared. Its median over its mean
    (seeded simulation, noise alone to a common part ten times the inputs' own) is at least 0.83 at N = 2, 0.88 at 4,
    0.91 at 8, 0.93 from 16 up, and its scatter about half its mean however many blocks: taken as fewer averages than
    that, its floors read high (0.2 to 0.8 dB) and its gates strict, never the other way."""
    n = float(n)
    return 1 if n <= 2.5 else 2 if n <= 6 else 3


def cross_average(blocks_a: Sequence[np.ndarray], blocks_b: Sequence[np.ndarray], fs: int, window_name: str):
    """(C, Paa, Pbb, w): the mean cross-spectrum of the blocks of the two inputs, each block's mean taken off and the
    window applied as qa403.measure.spectrum does, and each input's power average, all scaled as measure.Spectrum.pwr
    (V^2 a bin: a bin's power of noise; C complex)."""
    a = [np.asarray(x, dtype=float) for x in blocks_a]
    b = [np.asarray(x, dtype=float) for x in blocks_b]
    if not a or len(a) != len(b) or any(len(x) != len(a[0]) for x in a + b):
        raise ValueError("cross_average needs as many blocks of each input, all of one length")
    n = len(a[0])
    w = M.window(window_name, n)
    scale = 1.0 / ((n / 2) ** 2 * 2.0) / float(np.mean(w ** 2))
    cs = np.zeros(n // 2 + 1, dtype=complex)
    pa = np.zeros(n // 2 + 1)
    pb = np.zeros(n // 2 + 1)
    for x, y in zip(a, b):
        fx = np.fft.rfft((x - x.mean()) * w)
        fy = np.fft.rfft((y - y.mean()) * w)
        cs += fx * np.conj(fy)
        pa += np.abs(fx) ** 2
        pb += np.abs(fy) ** 2
    k = len(a)
    return cs * scale / k, pa * scale / k, pb * scale / k, w


def cross_spectrum(blocks_a, blocks_b, fs: int, window_name: str, effective: Optional[float] = None) -> "CrossSpectrum":
    """The magnitude of the averaged cross-spectrum as a measure.Spectrum (pwr |C|, V^2 a bin; amp the RMS of a
    bin-centred tone common to both inputs, the geometric mean of the two), with the complex average, each input's power
    average and the residual of the inputs' own noise held beside it (CrossSpectrum)."""
    c, pa, pb, w = cross_average(blocks_a, blocks_b, fs, window_name)
    n = len(np.asarray(blocks_a[0]))
    mag = np.abs(c)
    amp = np.sqrt(mag * float(np.mean(w ** 2))) / float(np.mean(w))
    blocks = len(blocks_a)
    eff = float(effective) if effective is not None else float(blocks)
    sp = M.Spectrum(np.fft.rfftfreq(n, 1 / fs), amp, mag, fs, window_name, stats_averages(eff),
                    np.max([M.spectrum(np.asarray(x, dtype=float), fs, window_name).amp for x in blocks_a], axis=0) if blocks > 1 else None)
    sp.effective = eff
    return CrossSpectrum(sp, c, pa, pb, blocks, eff)


class CrossSpectrum:
    """A cross-average and what it is read against. sp: the magnitude as a measure.Spectrum; c the complex average;
    paa, pbb each input's power average (V^2 a bin); blocks averaged, and the effective number (overlapping blocks)."""

    def __init__(self, sp: M.Spectrum, c: np.ndarray, paa: np.ndarray, pbb: np.ndarray, blocks: int, effective: float):
        self.sp, self.c, self.paa, self.pbb, self.blocks, self.effective = sp, c, paa, pbb, int(blocks), float(effective)

    def own_parts(self):
        """Each input's own part, V^2 a bin: its power average less what it holds in common with the other (the real
        part of the cross-average, its expectation the common power), never under nought."""
        common = np.real(self.c)
        return np.maximum(self.paa - common, 0.0), np.maximum(self.pbb - common, 0.0)

    def floor_bins(self, smooth: int = 33) -> np.ndarray:
        """Per bin, the magnitude the inputs' own noise leaves after this many averages, c_N sqrt(Ua Ub / N) (V^2 a
        bin), each input's own part smoothed over `smooth` bins (alone it scatters as much as itself). For the graph's
        floor line and the floors of narrow readings."""
        ua, ub = self.own_parts()
        if smooth > 1 and len(ua) > smooth:
            k = np.ones(smooth) / smooth
            ua, ub = np.convolve(ua, k, "same"), np.convolve(ub, k, "same")
        return residual_factor(self.effective) * np.sqrt(ua * ub / self.effective)

    def band(self, mask: np.ndarray, gain: Optional[np.ndarray] = None) -> Dict[str, float]:
        """A band's reading and its floor, both as powers (V^2), through `gain` (the weighting and any notch, one per
        bin of the mask): read, the magnitude summed as drawn; floor, what the inputs' own noise alone would read there
        after these averages (c_N / sqrt(N) of the geometric mean of the inputs' own parts summed: by Cauchy-Schwarz at
        least the sum of each bin's own, so never under it); limit, the reading's reach, the floor widened for the sum's
        own scatter; common, the real part summed (the common power, unbiased) and its standard deviation sd."""
        idx = np.flatnonzero(mask) if mask.dtype == bool else np.asarray(mask)
        g = np.ones(len(idx)) if gain is None else np.asarray(gain, dtype=float)
        ua, ub = self.own_parts()
        read = float((g * np.abs(self.c[idx])).sum())
        floor = residual_factor(self.effective) / math.sqrt(self.effective) * math.sqrt(
            float((g * ua[idx]).sum()) * float((g * ub[idx]).sum()))
        # the band's sum scatters by about half a bin's mean over the root of the bins that count apart (the window's
        # equivalent noise bandwidth binds neighbours together)
        enbw = M.enbw(self.sp.window) if self.sp.window else 1.5
        indep = max(1.0, len(idx) / max(enbw, 1.0))
        margin = max(FLOOR_MARGIN_MIN, FLOOR_SCATTER_SD * 0.7 / math.sqrt(indep))
        common = float((g * np.real(self.c[idx])).sum())
        sd = math.sqrt(float((g ** 2 * self.paa[idx] * self.pbb[idx]).sum()) * max(enbw, 1.0) / (2.0 * self.effective))
        return {"read": read, "floor": floor, "limit": floor * (1.0 + margin), "common": common, "sd": sd}


def standing_of(read: float, floor: float, limit: float) -> str:
    """'under' (the reading is within what these averages leave of the inputs' own noise: a bound, '<' it), 'close'
    (above that but short of three times it: part of it is that residual), or 'clear'."""
    if not (read > 0) or read <= limit:
        return "under"
    if floor > 0 and 10.0 * math.log10(read / floor) < CLOSE_DB:
        return "close"
    return "clear"


def _bin_of(x: np.ndarray, f: float, fs: int) -> complex:
    n = len(x)
    t = np.arange(n)
    w = M.window("hann", n)
    return complex(np.sum((x - x.mean()) * w * np.exp(-2j * np.pi * f * t / fs)))


def same_signal(blocks_a, blocks_b, fs: int, f0: Optional[float], tone_clear: bool, xs: CrossSpectrum,
                lo: float, hi: float, own: Optional[float] = None) -> dict:
    """Whether both inputs carry one signal, from the run's own blocks: {outcome: passed | failed | unconfirmed, how:
    tone | band, the figures, reason}.

    With a tone standing clear (tone_clear, at f0): its level and phase on IN R against IN L, from the blocks summed in
    time at the tone (the analyzer's own tone sits on a bin), within SAME_LEVEL_DB and SAME_PHASE_DEG.
    With none: the inputs' power over the band within SAME_BAND_DB; what the band holds in common standing COMMON_Z of
    its own standard deviations over nought (its coherence, as a share of the inputs' power), its phase within
    SAME_BAND_PHASE_DEG; and, where the analyzer's own floor for this range is known (`own`, V^2 over the band, each
    input), the inputs reading OWN_CLEAR times it must hold at least OWN_ACCOUNTED of their excess in common. Nothing
    common seen with the levels alike: unconfirmed (a device quieter than the analyzer looks so, and so do two signals
    each under it)."""
    a = np.asarray(blocks_a, dtype=float)
    b = np.asarray(blocks_b, dtype=float)
    if tone_clear and f0:
        za = sum(_bin_of(x, f0, fs) for x in a)
        zb = sum(_bin_of(x, f0, fs) for x in b)
        if abs(za) <= 0 or abs(zb) <= 0:
            return {"outcome": "failed", "how": "tone", "levelDb": None, "phaseDeg": None, "reason": "no tone on one input"}
        ldb = 20.0 * math.log10(abs(zb) / abs(za)) + 0.0
        ph = math.degrees(np.angle(zb / za))
        ok = abs(ldb) <= SAME_LEVEL_DB and abs(ph) <= SAME_PHASE_DEG
        why = "" if ok else ("levels differ" if abs(ldb) > SAME_LEVEL_DB else "phases differ")
        return {"outcome": "passed" if ok else "failed", "how": "tone", "levelDb": round(ldb, 3), "phaseDeg": round(ph, 2),
                "reason": why}
    f = xs.sp.f
    m = (f >= lo) & (f <= hi) & (f > 0)
    pa, pb = float(xs.paa[m].sum()), float(xs.pbb[m].sum())
    if pa <= 0 or pb <= 0:
        return {"outcome": "failed", "how": "band", "levelDb": None, "phaseDeg": None, "coherence": None,
                "reason": "nothing on one input"}
    ldb = 10.0 * math.log10(pb / pa)
    cs = complex(xs.c[m].sum())
    bd = xs.band(m)
    share = bd["common"] / math.sqrt(pa * pb)
    z = bd["common"] / bd["sd"] if bd["sd"] > 0 else 0.0
    ph = math.degrees(np.angle(cs)) if abs(cs) > 0 else None
    out = {"how": "band", "levelDb": round(ldb, 3), "phaseDeg": round(ph, 2) if ph is not None else None,
           "coherence": round(share, 4), "commonZ": round(z, 1)}
    if abs(ldb) > SAME_BAND_DB:
        return dict(out, outcome="failed", reason="levels differ")
    if own and own > 0 and min(pa, pb) >= OWN_CLEAR * own and bd["common"] < OWN_ACCOUNTED * (min(pa, pb) - own):
        return dict(out, outcome="failed", reason="little in common")
    if z < COMMON_Z:
        return dict(out, outcome="unconfirmed", reason="nothing common seen")
    if ph is None or abs(ph) > SAME_BAND_PHASE_DEG:
        return dict(out, outcome="failed", reason="phases differ")
    return dict(out, outcome="passed", reason="")
