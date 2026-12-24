"""Cross-correlation averaging: one device channel fed to both of the analyzer's inputs by a splitter, and, beside the
run's ordinary power average of each input, the cross-spectrum of the two inputs averaged over the blocks, the mean of
L(f) conj(R(f)), from which a few figures are read again (app.engine xcorr_*).

What the two inputs share keeps its expectation in the cross-spectrum: the device's signal, its distortion and noise,
and anything else common to both (a common reference, supply or clock, crosstalk between the inputs, the splitter's
and the cables' own noise, hum both pick up, the analyzer's distortion of the one signal). What each input adds on its
own (the noise its two converters do not share) has mean nought there. Only that unshared noise falls.

Per bin (complex Gaussian bins; a, b each input's unshared noise of powers Pa, Pb; s the shared part, power Ps; N
independent blocks), C = (1/N) sum_k (s_k + a_k) conj(s_k + b_k):

    E[C] = Ps                                       (real: the two inputs read the shared part alike)
    Var(Re C) = (Paa Pbb + Re(C)^2 - Im(C)^2) / (2N),   Paa = Ps + Pa, Pbb = Ps + Pb

the second from Isserlis' theorem for one block's L conj(R) (E[X^2] = 2 C^2 for circular L and R), divided by N. A
band figure is therefore read as P = sum_k g_k Re(C_k) over exactly the bins, and through exactly the gains (weighting,
notch), the ordinary figure is read over: unbiased for what the inputs share. Neighbouring bins of one windowed block
are correlated, so the band sum's variance is the bins' own times the window's factor for a band sum,
kappa_w = n sum(w^4) / (sum w^2)^2 (1.94 for Hann; not the noise bandwidth), and the blocks count as the Welch
effective number N_eff of the window used:

    Var(P) = kappa_w sum_k g_k^2 (Paa_k Pbb_k + Re(C_k)^2) / (2 N_eff)        (Im C ~ 0 for one signal)

taken with the measured Paa, Pbb and Re C (tests/test_xcorr.py holds the spread of P over seeded trials to it, with
and without a shared part, overlapping blocks too). The variance is taken from the sample spectra, so it is itself
uncertain where few bins and few blocks are summed: a figure is made only where bins x N_eff is at least MIN_DOF. P
standing MEASURED_SIGMA standard deviations clear is a measurement, with the larger side of its one-sigma in dB beside
it; else an upper bound, max(P, 0) + K_SIGMA sigma, never a bare number.

The magnitude |C| is drawn as a trace only. With nothing shared it does not fall to nought: exactly
E|C| = c_N sqrt(Pa Pb / N), c_N = (sqrt(pi)/2) Gamma(N + 1/2) / (Gamma(N) sqrt(N)) (pi/4 at N = 1, sqrt(pi)/2 as N grows),
so the trace sits on that residual where nothing is shared: 10 log10(sqrt(N) / c_N) dB under the power average, which
is drawn beside it as a dashed line. No figure is read from |C|."""
from __future__ import annotations

import math
from typing import Dict, Optional, Sequence

import numpy as np

from qa403 import measure as M

NAME = "Cross-correlation"          # the Averaging type's choice on Noise & hum (noise.avgType)
K_SIGMA = 3.0                       # an upper bound lies this many standard deviations over the sum (or over nought)
MEASURED_SIGMA = 5.0                # a cross-correlated figure is measured where it stands this many clear of nought
MIN_DOF = 100.0                     # bins x effective averages a figure sums at least, or it is not made: under it the
                                    # sample variance is too uncertain for the bound to hold as promised
# the check of what both inputs carry ("One signal on both inputs"), against the splitter acknowledged at the run
SAME_PHASE_DEG = 2.0                # the shared part's phase, IN R against IN L, beyond the estimate's own spread
SAME_SPREAD = 5.0                   # the estimate's own standard deviations allowed besides (a right hookup never fails
                                    # by chance: one in about 1.7 million at 5 sigma)
SAME_PHASE_MAX_DEG = 30.0           # the phase tolerance never wider: where it would be, the shared part is too little to
                                    # compare, and the check has nothing to go by
SAME_BAND_DB = 1.0                  # the inputs' power over the band (each reads its own noise and the shared)
COMMON_Z = 5.0                      # something shared stands clear (or reversed) where the band's real-part sum stands
                                    # this many of its standard deviations over (or under) nought


def residual_factor(n: float) -> float:
    """c_N: the mean magnitude of the cross-average of N blocks of independent noise, over sqrt(Pa Pb / N)."""
    n = max(1.0, float(n))
    return math.sqrt(math.pi) / 2.0 * math.exp(math.lgamma(n + 0.5) - math.lgamma(n)) / math.sqrt(n)


def suppression_db(n: float) -> float:
    """How far the magnitude trace's residual of unshared noise lies under the inputs' power average, dB in power units:
    10 log10(sqrt(N) / c_N)."""
    n = max(1.0, float(n))
    return 10.0 * math.log10(math.sqrt(n) / residual_factor(n))


def kappa(window_name: str, n: int) -> float:
    """The window's factor for the variance of a band sum of its bins, n sum(w^4) / (sum w^2)^2."""
    w = M.window(window_name, int(n))
    return float(len(w) * np.sum(w ** 4) / np.sum(w ** 2) ** 2)


def cross_average(blocks_a: Sequence[np.ndarray], blocks_b: Sequence[np.ndarray], window_name: str):
    """(C, Paa, Pbb, n): the mean cross-spectrum of the blocks of the two inputs, each block's mean taken off and the
    window applied as qa403.measure.spectrum does, and each input's power average, all scaled as measure.Spectrum.pwr
    (V^2 a bin; C complex), and the blocks' length."""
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
    return cs * scale / k, pa * scale / k, pb * scale / k, n


class Cross:
    """A cross-average and what its figures are read with: c (complex), paa, pbb (V^2 a bin), f (Hz), the window and
    its length, the effective number of averages."""

    def __init__(self, blocks_a, blocks_b, fs: float, window_name: str, effective: Optional[float] = None):
        self.c, self.paa, self.pbb, self.n = cross_average(blocks_a, blocks_b, window_name)
        self.fs, self.window = float(fs), window_name
        self.blocks = len(blocks_a)
        self.effective = float(effective) if effective else float(self.blocks)
        self.f = np.fft.rfftfreq(self.n, 1.0 / self.fs)
        self.kappa = kappa(window_name, self.n)

    def band(self, bins, gain=None) -> Dict[str, float]:
        """The real-part sum P over the bins through the gains, and its standard deviation sd (V^2); also each input's
        power over them."""
        idx = np.asarray(bins)
        if idx.dtype == bool:
            idx = np.flatnonzero(idx)
        g = np.ones(len(idx)) if gain is None else np.asarray(gain, dtype=float)
        re = np.real(self.c[idx])
        p = float((g * re).sum())
        im = np.imag(self.c[idx])
        var = self.kappa * float((g ** 2 * (self.paa[idx] * self.pbb[idx] + re ** 2)).sum()) / (2.0 * self.effective)
        # the imaginary sum's own spread, Var(Im C) = (Paa Pbb - Re(C)^2 + Im(C)^2) / (2N): for the check alone
        vim = self.kappa * float((g ** 2 * (self.paa[idx] * self.pbb[idx] - re ** 2 + im ** 2)).sum()) / (2.0 * self.effective)
        return {"p": p, "sd": math.sqrt(max(var, 0.0)), "pa": float((g * self.paa[idx]).sum()),
                "pb": float((g * self.pbb[idx]).sum()), "im": float((g * im).sum()), "sdIm": math.sqrt(max(vim, 0.0)),
                "bins": int(len(idx))}

    def magnitude_db(self) -> np.ndarray:
        """|C| in dBV a bin (the trace), as measure.Spectrum.amp would draw a power (amp of a bin-centred tone)."""
        w = M.window(self.window, self.n)
        amp = np.sqrt(np.abs(self.c) * float(np.mean(w ** 2))) / float(np.mean(w))
        return 20.0 * np.log10(np.maximum(amp, 1e-12))

    def residual_db(self, smooth: int = 33) -> np.ndarray:
        """Per bin, the magnitude unshared noise alone would leave, c_N sqrt(Paa Pbb / N) (a picture's dashed line:
        Paa and Pbb hold the shared part too, so it is never under the true residual), in dBV as magnitude_db."""
        pa, pb = self.paa, self.pbb
        if smooth > 1 and len(pa) > smooth:
            k = np.ones(smooth) / smooth
            pa, pb = np.convolve(pa, k, "same"), np.convolve(pb, k, "same")
        r = residual_factor(self.effective) * np.sqrt(pa * pb / self.effective)
        w = M.window(self.window, self.n)
        amp = np.sqrt(r * float(np.mean(w ** 2))) / float(np.mean(w))
        return 20.0 * np.log10(np.maximum(amp, 1e-12))


def figure(p: float, sd: float, scale=None) -> dict:
    """A cross-correlated power P with its standard deviation as the figure shows it: measured (P >= MEASURED_SIGMA
    sd) with the larger side of its one-sigma in dB of the figure, or an upper bound max(P, 0) + K_SIGMA sd. `scale`
    maps a power (V^2) to the figure's own number in dB (dBV, dB against a reference); default 10 log10. {"value",
    "sigma" (dB), "bound" ("<" or None), "power", "sd"}."""
    to = scale or (lambda x: 10.0 * math.log10(x))
    if p > 0 and p >= MEASURED_SIGMA * sd:
        return {"value": round(to(p), 3), "sigma": round(-10.0 * math.log10(1.0 - sd / p), 2), "bound": None,
                "power": p, "sd": sd}
    top = max(p, 0.0) + K_SIGMA * sd
    return {"value": round(to(top), 3) if top > 0 else None, "sigma": None, "bound": "<", "power": p, "sd": sd}


def check_band(x: Cross, lo: float, hi: float) -> dict:
    """Whether the signal agrees with one output split to both inputs, over the band: the inputs' power within
    SAME_BAND_DB (one input open or shorted where the device stands over the inputs' own noise reads far less:
    contradicts); a shared part standing COMMON_Z of its own standard deviations under nought (one input reversed):
    contradicts, and so does one standing that far clear a quarter turn apart (the imaginary sum, by its own spread);
    standing that far over nought and in phase within SAME_PHASE_DEG plus SAME_SPREAD of its own spread
    (sd / P, radians): agrees, out of phase: contradicts; where that tolerance would pass SAME_PHASE_MAX_DEG the shared
    part is too little to compare, and nothing shared standing clear: nothing to go by (a device under the inputs' own
    noise, and two signals that share nothing, read alike)."""
    m = (x.f >= lo) & (x.f <= hi) & (x.f > 0)
    b = x.band(m)
    if b["pa"] <= 0 or b["pb"] <= 0:
        return {"outcome": "contradicts", "how": "band", "reason": "nothing on one input"}
    ldb = 10.0 * math.log10(b["pb"] / b["pa"]) + 0.0
    z = b["p"] / b["sd"] if b["sd"] > 0 else 0.0
    out = {"how": "band", "levelDb": round(ldb, 3), "commonZ": round(z, 1),
           "coherence": round(b["p"] / math.sqrt(b["pa"] * b["pb"]), 4)}
    if abs(ldb) > SAME_BAND_DB:
        return dict(out, outcome="contradicts", reason="levels differ")
    if z <= -COMMON_Z:
        return dict(out, outcome="contradicts", reason="reversed")
    if z < COMMON_Z:
        if b["sdIm"] > 0 and abs(b["im"]) >= COMMON_Z * b["sdIm"]:
            # something shared stands clear, a quarter turn apart: one output split to both inputs never reads so
            return dict(out, outcome="contradicts", reason="phases differ")
        return dict(out, outcome="nothing to go by", reason="nothing shared stands clear")
    ph = math.degrees(math.atan2(b["im"], b["p"])) + 0.0
    tol = SAME_PHASE_DEG + SAME_SPREAD * math.degrees(b["sd"] / b["p"])
    out.update(phaseDeg=round(ph, 2), phaseTolDeg=round(min(tol, SAME_PHASE_MAX_DEG), 2))
    if abs(ph) > min(tol, SAME_PHASE_MAX_DEG):
        return dict(out, outcome="contradicts", reason="phases differ")
    if tol > SAME_PHASE_MAX_DEG:
        return dict(out, outcome="nothing to go by", reason="too poor to compare")
    return dict(out, outcome="agrees", reason="")


# --- The noise the two inputs share, from a record with nothing connected (the characterisation's shorted inputs) ------
#
# Cross-correlation takes away what the inputs do not share, so what a real unit's inputs do share sets how far down it
# can be believed, and in opposite polarity it takes away from the device's own noise as well. Both inputs shorted and
# recorded together, the averaged cross-spectrum holds that part alone. Over a band, through a weighting g:
#
#     P = sum_k g_k Re(C_k)  (signed, V^2)          rho = P / sqrt(sum_k g_k Paa_k  sum_k g_k Pbb_k)
#
# The blocks are DISJOINT, so their scatter is the figure's own: the band is cut into groups of neighbouring bins, each
# group's per-block values give the variance of its mean, and the groups' variances add (neighbouring groups share only
# the window's overlap at their edges: under 1 % of the variance for SHARED_GROUP bins). Nothing is assumed of the bins,
# so a steady line, whose bins are not Gaussian, is counted as what it is. rho's spread is that of its linearised form,
# z = Re(C) / sqrt(A B) - rho/2 (Paa/A + Pbb/B). Where the whole band moves together from block to block (a burst, an
# offset still settling), the groups are not independent, and the whole band's own scatter is taken instead.

SHARED_BLOCK_S = 0.34               # a block is at least this long (bins of 2.93 Hz at every rate that plays), so that a mains
                                    # multiple takes 18 Hz and leaves most of the band between two of them
SHARED_MIN_BLOCKS = 4               # ... and a record holds at least this many, or it is not read
SHARED_GROUP = 64                   # bins to a group of the band figures
SHARED_GROUP_FINE = 8               # ... and of the coarse spectrum's narrow bands, which hold one whole group at least
SHARED_TOGETHER = 7.0               # the whole band's variance this many times the groups' own: they moved together (by
                                    # chance one time in ten thousand with four blocks: chi-squared of 3 over 3)
SHARED_MAINS_HZ = (50, 60)          # both, whatever the mains is: a unit's record holds for any project
SHARED_MAINS_ORDERS = 40            # the multiples left out (to 2 and 2.4 kHz): as far as mains harmonics are counted in
                                    # IEC 61000-3-2
SHARED_LINE_BINS = 3                # either side of a multiple: Hann's main lobe (2 bins) and the mains' own drift
SHARED_HUM_OVER = 10.0 ** 1.5       # mains lines this many times the noise (15 dB): past it what Hann leaves of them beyond
                                    # SHARED_LINE_BINS (under 1e-4 of their power) would count as shared noise, 0.3 % of it
SHARED_FLAT_RUN = 64                # this many equal samples in a row on an input: no converter's noise, a gap in the record
SHARED_WEIGHTS = {"none": None, "A": "A", "CCIR-RMS": "ARM"}      # the names the noise figures use, and qa403.measure's


class NotRead(ValueError):
    """A record no shared noise can be read from; `why` is its cause's key: "short", "notFinite", "gap", "hum"."""

    def __init__(self, why: str, channel: Optional[str] = None):
        super().__init__(why)
        self.why, self.channel = why, channel


def _whole(x: np.ndarray, channel: str) -> None:
    if not np.all(np.isfinite(x)):
        raise NotRead("notFinite", channel)
    same = np.flatnonzero(np.diff(x) != 0.0)           # the places the samples change: a run between two of them
    edges = np.concatenate([[-1], same, [len(x) - 1]])
    if np.diff(edges).max(initial=0) >= SHARED_FLAT_RUN:
        raise NotRead("gap", channel)


def _grouped(z: np.ndarray, size: int) -> float:
    """The variance of the blocks' mean of the sum over the bins, z [blocks, bins]: see above."""
    k = z.shape[0]
    n = max(1, z.shape[1] // size)
    parts = np.array_split(z, n, axis=1)
    sums = np.stack([p.sum(axis=1) for p in parts], axis=1)
    own = float(sums.var(axis=0, ddof=1).sum()) / k
    together = float(sums.sum(axis=1).var(ddof=1)) / k
    return together if n > 1 and together > SHARED_TOGETHER * own else own


def _shared_over(c: np.ndarray, a: np.ndarray, b: np.ndarray, g: np.ndarray, size: int = SHARED_GROUP) -> Optional[Dict[str, float]]:
    """{p, sd, rho, rhoSd} over the bins g > 0, from the blocks' own spectra [blocks, bins]; None with no bins left."""
    at = np.flatnonzero(g > 0)
    if not len(at):
        return None
    c, a, b = c[:, at] * g[at], a[:, at] * g[at], b[:, at] * g[at]
    p, pa, pb = float(c.mean(axis=0).sum()), float(a.mean(axis=0).sum()), float(b.mean(axis=0).sum())
    if pa <= 0 or pb <= 0:
        return None
    root = math.sqrt(pa * pb)
    rho = p / root
    z = c / root - 0.5 * rho * (a / pa + b / pb)
    return {"p": p, "sd": math.sqrt(_grouped(c, size)), "rho": rho, "rhoSd": math.sqrt(_grouped(z, size)), "of": root}


def shared_noise(left: np.ndarray, right: np.ndarray, fs: float, lo: float, hi: float) -> Dict[str, object]:
    """What the two inputs' records of one moment share from lo to hi: {"blocks", "blockLen", "band" [lo, hi], "noise"
    {weighting: figure} with the mains multiples left out, "mains" {"50" | "60": figure} over that mains frequency's
    multiples alone, "spectrum" [[from Hz, to Hz, rho, its standard deviation], ...] by third octaves, unweighted, the
    mains multiples left out}; a figure as shared_figure gives it. NotRead where the record will not do."""
    x, y = np.asarray(left, dtype=float), np.asarray(right, dtype=float)
    n = 1 << int(math.ceil(math.log2(fs * SHARED_BLOCK_S)))
    k = min(len(x), len(y)) // n
    if k < SHARED_MIN_BLOCKS:
        raise NotRead("short")
    _whole(x, "L")
    _whole(y, "R")
    w = M.window("hann", n)
    scale = 1.0 / ((n / 2) ** 2 * 2.0) / float(np.mean(w ** 2))
    fx, fy = (np.fft.rfft((s - s.mean(axis=1, keepdims=True)) * w, axis=1)[:, 1:-1]     # DC and the Nyquist bin left out
              for s in (x[:k * n].reshape(k, n), y[:k * n].reshape(k, n)))
    c, a, b = np.real(fx * np.conj(fy)) * scale, np.abs(fx) ** 2 * scale, np.abs(fy) ** 2 * scale
    f = np.arange(1, n // 2) * (fs / n)
    d = fs / n
    band = np.clip(np.minimum(f + d / 2, hi) - np.maximum(f - d / 2, lo), 0.0, None) / d      # each bin's share of the band
    lines = {}
    for hz in SHARED_MAINS_HZ:
        order = np.clip(np.round(f / hz), 1, SHARED_MAINS_ORDERS)
        lines[hz] = np.abs(f - order * hz) <= (SHARED_LINE_BINS + 0.5) * d
    plain = np.where(np.logical_or.reduce(list(lines.values())), 0.0, band)
    out: Dict[str, object] = {"blocks": k, "blockLen": n, "band": [float(lo), float(hi)]}
    out["noise"] = {name: shared_figure(_shared_over(c, a, b, plain if wt is None else plain * M.weighting_gain(wt, f)))
                    for name, wt in SHARED_WEIGHTS.items()}
    # (a mains multiple's bins stand apart from the next one's: each multiple is a group of its own)
    out["mains"] = {str(hz): shared_figure(_shared_over(c, a, b, np.where(at, band, 0.0), 2 * SHARED_LINE_BINS + 1))
                    for hz, at in lines.items()}
    # by third octaves (IEC 61260-1, base ten), those too narrow for a group of clear bins joined to the next one up
    noise, hum = out["noise"]["none"], [m["ofDbv"] for m in out["mains"].values() if m]
    if noise and hum and max(hum) > noise["ofDbv"] + 10.0 * math.log10(SHARED_HUM_OVER):
        raise NotRead("hum")
    spec, start = [], float(lo)
    for i in range(13, 44):
        end = min(10.0 ** ((i + 0.5) / 10.0), float(hi))
        g = np.where((f >= start) & (f < end), plain, 0.0)
        if end > start and np.count_nonzero(g) >= SHARED_GROUP_FINE:
            s = _shared_over(c, a, b, g, SHARED_GROUP_FINE)
            if s is not None:
                spec.append([round(start, 1), round(end, 1), round(s["rho"], 5), round(s["rhoSd"], 5)])
            start = end
    out["spectrum"] = spec
    return out


def shared_figure(s: Optional[Dict[str, float]]) -> Optional[Dict[str, object]]:
    """A shared part as it is saved: {"share", "shareSd" (of an input's noise power, signed: under nought, in opposite
    polarity), "power", "powerSd" (V^2, signed), "measured" (the share and the power each stand MEASURED_SIGMA of their
    standard deviations from nought: a click both inputs pick up is most of one block's power and none of the others', so
    its share is steady and its power is not), "polarity" ("same", "opposite"; None where it is not measured: its sign is not known), "under" (where
    it is not measured: the bound on its size either way, its distance from nought plus K_SIGMA standard deviations, 1 at
    most; else None), "dbv" (the measured part's level, or the bound's), "ofDbv" (the level it is a share of: an input's noise over the
    same bins, the two inputs' geometric mean)}."""
    if s is None:
        return None
    p, sd, rho, rsd = s["p"], s["sd"], s["rho"], s["rhoSd"]
    got = rho != 0.0 and abs(rho) >= MEASURED_SIGMA * rsd and abs(p) >= MEASURED_SIGMA * sd
    level = abs(p) if got else abs(p) + K_SIGMA * sd
    return {"share": rho, "shareSd": rsd, "power": p, "powerSd": sd, "measured": bool(got),
            "polarity": ("same" if rho > 0 else "opposite") if got else None,
            "under": None if got else min(1.0, abs(rho) + K_SIGMA * rsd),
            "dbv": round(10.0 * math.log10(level), 2) if level > 0 else None,
            "ofDbv": round(10.0 * math.log10(s["of"]), 2)}
