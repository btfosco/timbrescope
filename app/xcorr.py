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

import functools
import math
from typing import Dict, List, Optional, Sequence, Tuple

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


# --- The noise correlated between the two inputs, from a record with nothing connected (the characterisation's shorted inputs) ---
#
# Cross-correlation takes away what the inputs do not have in common, so what a real unit's inputs do have in common sets
# how far down it can be believed, and in opposite polarity it takes away from the device's own noise as well. Both inputs
# shorted and recorded together, the averaged cross-spectrum holds that part alone. Over a band, through a weighting g:
#
#     P = sum_k g_k Re(C_k)  (signed, V^2)          rho = P / sqrt(sum_k g_k Paa_k  sum_k g_k Pbb_k)
#
# rho is a correlation coefficient over the band: what the averaging keeps, against the geometric mean of the two inputs'
# noise powers. It is no fraction of either input's noise (all of a quiet input's noise can be a quarter of a loud one's:
# 50 %), and parts of opposite sign at different frequencies cancel in it, as they do in the averaging itself.
#
# Its variance is the largest of three.
# (a) The analytic one, for steady Gaussian noise. One block's bin has
#         Var(Re C) = (A B + R^2 - I^2) / 2,  Var(A) = A^2,  Cov(Re C, A) = A R,  Cov(A, B) = R^2 + I^2     (R + jI = C)
#     and rho's linearised form z = Re(C) / sqrt(Pa Pb) - rho/2 (Paa/Pa + Pbb/Pb) has the variance they give it, the
#     denominator's own scatter with it. Bins d apart of blocks l half blocks apart are correlated by |W(l, d)|^2,
#     W the transform of the window times itself so shifted: for Hann 1, 4/9, 1/36 in one block. The sum over the bins and
#     the blocks takes them all, so half-overlapped blocks are counted for what they are worth.
# (b) The one seen: the bins cut into groups of neighbours, the variance of each group's mean over the blocks from its
#     scatter between them, summed.
# (c) The same of the whole band's sum, which moves together in a click or a burst both inputs pick up.
# (b) or (c) far over (a) is a record whose noise was not steady: no figure is made of it.
# The thresholds are Student's points with the probabilities 5 and 3 standard deviations have for a Gaussian. The degrees
# of freedom are (a)'s, by what each bin adds to the very variance used (rho's or P's: a few bins can hold most of one and
# little of the other), joined by those of the scatter's excess over it (Welch and Satterthwaite): the few that seven blocks
# alone would leave a narrow band never decide a figure by themselves.
#
# Lines are no noise. Those that stand out are left out of both sums with the bins the window spreads them over, the
# mains' own multiples (at the mains frequency found in the record) read by themselves, the others named with their levels.

SHARED_BLOCK_S = 0.34               # a block is at least this long (bins of 2.93 Hz at every rate that plays)
SHARED_MIN_BLOCKS = 4               # a record holds at least this many end to end, or it is not read; they are averaged
                                    # half overlapped (7 for 4): nearly a quarter less standard deviation, from the same samples
SHARED_GROUP = 8                    # bins to a group whose scatter between the blocks is taken; the least a band is read of
SHARED_UNSTEADY = 5.0               # the scatter's variance this many times the analytic one: the noise was not steady (by
                                    # chance about one record in 10,000)
SHARED_MAINS_HZ = (50, 60)
SHARED_MAINS_TOL = 0.01             # the mains frequency is looked for this far either side (EN 50160: +-1 % for 99.5 % of a year)
SHARED_MAINS_ORDERS = 40            # the multiples looked for: as far as mains harmonics are counted in IEC 61000-3-2
SHARED_MAINS_LOW = 10               # a mains frequency is taken from a multiple up to this one, or from three lines at least:
                                    # a line at 1 kHz alone (USB's frame rate) is not mains
SHARED_WANDER = 2e-4                # how far the mains frequency moves within a record, and its reading errs: added to the
                                    # width left out, by the multiple's own frequency
SHARED_LINE_BINS = 4.0              # left out either side of a line: past Hann's main lobe (2 bins) it leaves 3e-5 of its power
SHARED_LINE_OVER = 40.0             # a line stands this many times (16 dB) over the median power beside it in the whole
                                    # record's spectrum, on either input (by chance hardly ever) ...
SHARED_LINE_CROSS = 3.5             # ... or this many times the noise beside it in the averaged cross-spectrum ...
SHARED_MAINS_OVER = 15.0            # ... or, a multiple of a mains frequency already found, this many times the median
SHARED_BESIDE = 10                  # the noise under a line is read of the clear bins this near it, either side
SHARED_LINE_PART = 0.1              # lines common to both inputs are named where together they carry this part of the cross power
                                    # (and one standard deviation of it); one on a single input, this part of its noise
SHARED_OVER = 10.0 ** 1.5           # lines this many times an input's noise (15 dB): past it what the window leaves of them
                                    # beyond SHARED_LINE_BINS, and their own skirts, would count as noise
SHARED_SETTLE_S = (0.02, 0.05, 0.1, 0.2, 0.5, 1.0)     # the time constants an offset is looked for with
SHARED_LEAK = 0.002                 # what movement below the band, or a step, may add to the cross power, over the noise (0.2 %) ...
SHARED_LEAK_OWN = 0.02              # ... and to an input's own power
SHARED_STEP_OVER = 6.0              # a step of the offset stands this many times over three quarters of what is found in the
                                    # record, noise and slow noise alike (6.9 standard deviations: never in 9,000 records of noise)
SHARED_FLAT_RUN = 64                # this many equal samples in a row on an input: no converter's noise, a gap in the record
SHARED_WEIGHTS = {"none": None, "A": "A", "CCIR-RMS": "ARM"}      # the names the noise figures use, and qa403.measure's


class NotRead(ValueError):
    """A record no correlated noise can be read from; `why` is its cause's key: "short", "notFinite", "gap", "hum", "line",
    "belowBand", "step", "unsteady"; `channel` the input it was found on ("L", "R") or None; `hz` a line's frequency."""

    def __init__(self, why: str, channel: Optional[str] = None, hz: Optional[float] = None):
        super().__init__(why)
        self.why, self.channel, self.hz = why, channel, hz


def _whole(x: np.ndarray, channel: str) -> None:
    if not np.all(np.isfinite(x)):
        raise NotRead("notFinite", channel)
    same = np.flatnonzero(np.diff(x) != 0.0)           # the places the samples change: a run between two of them
    edges = np.concatenate([[-1], same, [len(x) - 1]])
    if np.diff(edges).max(initial=0) >= SHARED_FLAT_RUN:
        raise NotRead("gap", channel)


# Student's points ----------------------------------------------------------------------------------------------------

def _beta_tail(a: float, b: float, x: float) -> float:
    """The regularised incomplete beta function I_x(a, b), by its continued fraction (Lentz)."""
    if x <= 0.0 or x >= 1.0:
        return 0.0 if x <= 0.0 else 1.0
    if x > (a + 1.0) / (a + b + 2.0):
        return 1.0 - _beta_tail(b, a, 1.0 - x)
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)) / a
    tiny, c, d = 1e-300, 1.0, 1.0 - (a + b) * x / (a + 1.0)
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 500):
        for num in (m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)),
                    -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))):
            d = 1.0 + num * d
            d = 1.0 / (d if abs(d) > tiny else tiny)
            c = 1.0 + num / c
            c = c if abs(c) > tiny else tiny
            h *= c * d
        if abs(c * d - 1.0) < 1e-12:
            break
    return front * h


@functools.lru_cache(maxsize=4096)
def _student(step: int, sigma: float) -> float:
    nu = 1.01 ** step
    p = 0.5 * math.erfc(sigma / math.sqrt(2.0))
    lo, hi = sigma, 1e4
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if 0.5 * _beta_tail(nu / 2.0, 0.5, nu / (nu + mid * mid)) > p:
            lo = mid
        else:
            hi = mid
    return hi


def student_point(sigma: float, dof: float) -> float:
    """How many of its standard deviations a figure whose own standard deviation is read with `dof` degrees of freedom has
    to stand from nought for the probability that `sigma` of them have for a Gaussian (either side alike): 3 is 9.2 with
    three degrees of freedom, 3.1 with a hundred. The degrees of freedom are taken down to the next 1 %."""
    if not dof < 1e5:
        return float(sigma)
    return _student(int(math.floor(math.log(max(float(dof), 1.0)) / math.log(1.01))), float(sigma))


# Spectra ---------------------------------------------------------------------------------------------------------------

@functools.lru_cache(maxsize=1)
def _hann_reach() -> np.ndarray:
    """|W(l, d)|^2: how far a bin's product of one block goes with that of the bin d away, l half blocks later: [l 0..1,
    d 0..7]. The same for every block length."""
    n = 4096
    w = M.window("hann", n)
    out = []
    for s in (0, n // 2):
        x = np.zeros(n)
        x[:n - s] = w[:n - s] * w[s:]
        out.append(np.abs(np.fft.fft(x)[:8]) ** 2 / np.sum(w ** 2) ** 2)
    return np.array(out)


@functools.lru_cache(maxsize=8)
def _between(k: int) -> Tuple[float, float]:
    """For k half-overlapped blocks: the variance of their mean over the sample variance of a band's sums, and the degrees of
    freedom of that sample variance."""
    reach = _hann_reach()
    r = (reach[1][0] + 2 * reach[1][1:].sum()) / (reach[0][0] + 2 * reach[0][1:].sum())
    c = np.eye(k) + r * (np.eye(k, k=1) + np.eye(k, k=-1))
    h = np.eye(k) - 1.0 / k
    m = h @ c @ h
    return float(c.sum() / k ** 2 / (np.trace(m) / (k - 1))), float(np.trace(m) ** 2 / np.trace(m @ m))


class _Blocks:
    """The blocks' spectra of the two inputs, bins 1 to the band's end: c [blocks, bins] (complex), a, b (V^2 a bin)."""

    def __init__(self, x: np.ndarray, y: np.ndarray, n: int, bins: int):
        k = 2 * (min(len(x), len(y)) // n) - 1
        w = M.window("hann", n)
        self.root = math.sqrt(1.0 / ((n / 2) ** 2 * 2.0) / float(np.mean(w ** 2)))
        t = np.linspace(-1.0, 1.0, n)
        t /= math.sqrt(float(t @ t))
        self.x, self.y = [], []
        fs = []
        for s, into in ((x, self.x), (y, self.y)):
            f = []
            for i in range(k):
                z = s[i * n // 2: i * n // 2 + n]
                z = z - z.mean()
                z = z - t * float(t @ z)                      # a straight line off each block: an offset moving evenly is none of its noise
                into.append(z)
                f.append(np.fft.rfft(z * w)[1:bins + 1] * self.root)
            fs.append(np.array(f))
        self.w, self.k, self.n = w, k, n
        self.c = fs[0] * np.conj(fs[1])
        self.a, self.b = np.abs(fs[0]) ** 2, np.abs(fs[1]) ** 2
        self.mc, self.ma, self.mb = self.c.mean(axis=0), self.a.mean(axis=0), self.b.mean(axis=0)

    def drift(self, x: np.ndarray, y: np.ndarray, fs: float, g: np.ndarray) -> Tuple[float, float, float]:
        """What the slow movement left in the blocks after their straight lines puts into the bins g > 0 through the window's
        side lobes: (cross, L, R), V^2. The movement is what of the records an offset settling with any of SHARED_SETTLE_S
        follows, and a curve of the second to the fifth order through each block besides."""
        q, fq, curve, fc = _slow(self.n, self.k, fs)
        top = min(len(g), fq.shape[2])
        both = []
        for s, blocks in ((x, self.x), (y, self.y)):
            c = q.T @ s[:q.shape[0]]
            both.append((np.einsum("j,ijb->ib", c, fq[:, :, :top]) + (np.array(blocks) @ curve) @ fc[:, :top]) * self.root)
        dx, dy = both
        g = g[:top]
        return (abs(float((g * np.real(dx * np.conj(dy))).mean(axis=0).sum())),
                float((g * np.abs(dx) ** 2).mean(axis=0).sum()), float((g * np.abs(dy) ** 2).mean(axis=0).sum()))

    def step(self, x: np.ndarray, y: np.ndarray, g: np.ndarray) -> Tuple[float, float, float]:
        """What a step of the offset puts into the bins g > 0: (cross, L, R), V^2, noughts with none. It is looked for every 32nd
        of a block: the level after less the level before over a quarter of a block either way (less near the ends), a slope
        allowed for. Over a quarter of that width a step is as high, a click four times as high and a bend far lower."""
        m = (self.k + 1) * self.n // 2
        sums = [[np.concatenate([[0.0], np.cumsum(v)]) for v in (z, z * (np.arange(m) + 0.5))]
                for z in (x[:m] - np.mean(x[:m]), y[:m] - np.mean(y[:m]))]

        def height(p, w):
            return np.array([4.0 / w * (c[p + w] - 2.0 * c[p] + c[p - w] - 1.5 / w * (ct[p + w] - ct[p - w] - p * (c[p + w] - c[p - w])))
                             for c, ct in sums])
        p = np.arange(self.n // 16, m - self.n // 16 + 1, self.n // 32)
        w = np.minimum(self.n // 4, np.minimum(p, m - p))
        h = height(p, w)
        over = np.abs(h) * np.sqrt(w)
        over /= np.maximum(np.quantile(over, 0.75, axis=1, keepdims=True), 1e-300)
        c, i = np.unravel_index(np.argmax(over), over.shape)
        near = height(np.arange(p[i] - self.n // 32, p[i] + self.n // 32 + 1), w[i] // 4)
        j = np.argmax(np.abs(near[c]))
        if over[c, i] < SHARED_STEP_OVER or not 0.5 < near[c, j] / h[c, i] < 2.0:
            return 0.0, 0.0, 0.0
        one = (np.arange(m) >= p[i] - self.n // 32 + j).astype(float)
        leak = float(g @ _Blocks(one, one, self.n, len(g)).ma)
        return abs(h[0, i] * h[1, i]) * leak, h[0, i] ** 2 * leak, h[1, i] ** 2 * leak


@functools.lru_cache(maxsize=1)
def _slow(n: int, k: int, fs: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """What _Blocks.drift holds a record against: the settling offsets over the whole record, orthonormal [samples, j], their
    windowed blocks' spectra (each block's straight line and curve off) [blocks, j, bins], the curves of a block [n, 4] and
    their spectra [4, bins]. (The eight ranges of a rate use one.)"""
    m, w, top = (k + 1) * n // 2, M.window("hann", n), 400        # (what leaks falls fast: nothing is left of it 400 bins up)
    t = np.arange(m) / fs
    q = np.linalg.qr(np.stack([np.ones(m), t, *(np.exp(-t / s) for s in SHARED_SETTLE_S)], axis=1))[0][:, 2:]
    line = np.linalg.qr(np.polynomial.legendre.legvander(np.linspace(-1.0, 1.0, n), 5))[0]
    fq = []
    for i in range(k):
        z = q[i * n // 2: i * n // 2 + n]
        fq.append(np.fft.rfft((z - line @ (line.T @ z)) * w[:, None], axis=0)[1:top + 1].T)
    return q, np.array(fq), line[:, 2:], np.fft.rfft(line[:, 2:] * w[:, None], axis=0)[1:top + 1].T


def _spread(v: np.ndarray, g: np.ndarray, k: int) -> float:
    """The variance of the mean over k half-overlapped blocks of a sum over the bins, from each bin's own variance in one
    block v and the gains g: every pair of bins and of blocks by how far they go together (see _hann_reach)."""
    reach, out = _hann_reach(), 0.0
    for d in range(min(reach.shape[1], len(g))):
        pairs = float((g[:len(g) - d] * g[d:] * 0.5 * (v[:len(v) - d] + v[d:])).sum()) * (1.0 if d == 0 else 2.0)
        out += pairs * (reach[0][d] / k + 2.0 * (k - 1) * reach[1][d] / k ** 2)
    return out


def _seen(z: np.ndarray, k: int) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    """The variance of the blocks' mean of the sum over the bins, z [blocks, bins]: from the groups' scatter, and from the whole
    sum's, each with its degrees of freedom."""
    factor, dof = _between(k)
    n = z.shape[1]
    edges = np.linspace(0, n, max(1, n // SHARED_GROUP) + 1).astype(int)
    sums = np.add.reduceat(z, edges[:-1], axis=1)
    v = np.var(sums, axis=0, ddof=1) * factor * _edge()[np.minimum(np.diff(edges), 2 * SHARED_GROUP)]
    own = float(v.sum())
    return (own, dof * own ** 2 / float((v ** 2).sum()) if own > 0 else dof), (float(sums.sum(axis=1).var(ddof=1)) * factor, dof)


@functools.lru_cache(maxsize=1)
def _edge() -> np.ndarray:
    """By a group's bins (0 to 2 SHARED_GROUP): the variance of a long sum over that of its groups' added up, which leaves out
    what each group's edge bins have in common with the next one's."""
    reach = _hann_reach()[0]
    size = np.arange(2 * SHARED_GROUP + 1)
    held = reach[0] + 2 * sum(reach[d] * np.maximum(0.0, 1.0 - d / np.maximum(size, 1)) for d in range(1, len(reach)))
    return (reach[0] + 2 * reach[1:].sum()) / held


def _variance(v: np.ndarray, g: np.ndarray, z: np.ndarray, dof: float, k: int, least: float) -> Tuple[float, float, bool]:
    """(the variance, its degrees of freedom, whether the noise was steady) of a sum over the bins: see above. v: each bin's
    analytic variance in one block; z: the blocks' own values, gains in; dof: the analytic one's; least: rounding."""
    a = max(_spread(v, g, k), least)
    own, own_dof = max(_seen(z, k))
    steady = own <= SHARED_UNSTEADY * a
    if own <= a:
        return a, dof, steady
    return own, own ** 2 / (a ** 2 / dof + (own - a) ** 2 / own_dof), steady


def _shared_over(s: _Blocks, g: np.ndarray, part: str = "re", line: Optional[Tuple[np.ndarray, np.ndarray, np.ndarray]] = None
                 ) -> Optional[Dict[str, float]]:
    """{p, sd, dof, rho, rhoSd, rhoDof, of, steady} over the bins g > 0; None with none left. part "im": of the imaginary
    part (what is common a quarter cycle apart). line: (L, R, cross) powers of steady lines in the bins, which have no
    scatter of their own."""
    at = np.flatnonzero(g > 0)
    if not len(at):
        return None
    lo, hi = at[0], at[-1] + 1
    g = g[lo:hi]
    c, a, b, mc, ma, mb = s.c[:, lo:hi], s.a[:, lo:hi], s.b[:, lo:hi], s.mc[lo:hi], s.ma[lo:hi], s.mb[lo:hi]
    c, mr, mo = (c.real, mc.real, mc.imag) if part == "re" else (c.imag, mc.imag, mc.real)
    p, pa, pb = float(g @ mr), float(g @ ma), float(g @ mb)
    if pa <= 0 or pb <= 0:
        return None
    root = math.sqrt(pa * pb)
    rho = p / root
    al, be, ga = 1.0 / root, 0.5 * rho / pa, 0.5 * rho / pb

    def own(a, b, r, o):
        cc = 0.5 * (a * b + r ** 2 - o ** 2)
        return cc, al ** 2 * cc + be ** 2 * a ** 2 + ga ** 2 * b ** 2 - 2 * al * r * (be * a + ga * b) + 2 * be * ga * (r ** 2 + o ** 2)

    def free(v, al, be, ga):
        """The degrees of freedom of the sum of g^2 v, v being read of the averaged spectra: each bin's v scatters as its derivatives
        by A, B, R and I and their own variances say, so a few bins that hold most of the sum give it few."""
        da, db = 0.5 * al ** 2 * mb + 2 * be ** 2 * ma - 2 * al * be * mr, 0.5 * al ** 2 * ma + 2 * ga ** 2 * mb - 2 * al * ga * mr
        dr, do = al ** 2 * mr - 2 * al * (be * ma + ga * mb) + 4 * be * ga * mr, (4 * be * ga - al ** 2) * mo
        r2, o2, da, db = 0.5 * (ma * mb + mr ** 2 - mo ** 2), 0.5 * (ma * mb - mr ** 2 + mo ** 2), da * ma, db * mb
        both = 2 * da * db * (mr ** 2 + mo ** 2) / np.maximum(ma * mb, 1e-300) + 2 * (da + db) * (dr * mr + do * mo) + 2 * dr * do * mr * mo
        scatter = float((g ** 4 * (da ** 2 + db ** 2 + dr ** 2 * r2 + do ** 2 * o2 + both)).sum())
        return 2 * averages * float((g ** 2 * v).sum()) ** 2 / (width * scatter) if scatter > 0 else 1e6
    vp, vr = own(ma, mb, mr, mo)
    reach = _hann_reach()
    averages, width = s.k / (1.0 + 2.0 * (s.k - 1) / s.k * reach[1][0]), reach[0][0] + 2 * reach[0][1:].sum()
    if line is None:
        dof, rdof = free(vp, 1.0, 0.0, 0.0), free(vr, al, be, ga)
    else:                                                     # what scatters is the noise under the lines, read of the bins beside them
        dof = rdof = averages * SHARED_BESIDE / width
        la, lb, lc = (x[lo:hi] for x in line)
        lp, lr = own(la, lb, *((lc.real, lc.imag) if part == "re" else (lc.imag, lc.real)))
        vp, vr = vp - lp, vr - lr
    keep = g > 0
    z = (g * c)[:, keep]
    var, vdof, steady = _variance(vp, g, z, dof, s.k, 1e-12 * root ** 2)
    rvar, rdof, rsteady = _variance(vr, g, z / root - be * (g * a)[:, keep] - ga * (g * b)[:, keep], rdof, s.k, 1e-12)
    return {"p": p, "sd": math.sqrt(var), "dof": float(vdof), "rho": rho, "rhoSd": math.sqrt(rvar), "rhoDof": float(rdof), "of": root,
            "pa": pa, "pb": pb, "steady": steady and rsteady}


# Lines -----------------------------------------------------------------------------------------------------------------

def _beside(p: np.ndarray, near: int, far: int) -> np.ndarray:
    """The level beside each bin: the median over the bins near to far under it, or over it, the higher (so that the edge of a
    hump of noise, or the slope of an offset still settling, stands over neither); at the low end as many as there are."""
    n, w = len(p), far - near + 1
    med = np.median(np.lib.stride_tricks.sliding_window_view(p, w), axis=1)     # med[i]: of p[i .. i + w - 1]
    i = np.arange(n)
    up = np.where(i + near < len(med), med[np.minimum(i + near, len(med) - 1)], 0.0)
    down = med[np.clip(i - far, 0, len(med) - 1)]
    for j in range(min(far, n)):
        down[j] = np.median(p[:j - near + 1]) if j >= near else np.inf
    return np.maximum(up, down)


def _peak_hz(p: np.ndarray, i: int, d: float) -> float:
    """A line's frequency from the power spectrum's bins round its highest, i (bin j holds (j + 1) d; Hann)."""
    if not 0 < i < len(p) - 1:
        return (i + 1) * d
    side = 1 if p[i + 1] >= p[i - 1] else -1
    r = math.sqrt(p[i + side] / p[i]) if p[i] > 0 else 0.0
    return (i + 1 + side * min(max((2 * r - 1) / (r + 1), 0.0), 0.5)) * d


def _lines(s: _Blocks, x: np.ndarray, y: np.ndarray, fs: float, hi: float) -> Tuple[List[float], Dict[str, object]]:
    """(the frequencies, Hz, of the lines that stand out, on either input or common to both, from the third bin of the whole
    record's blocks to hi; the whole record's spectra, for the mains multiples)."""
    n = (min(len(x), len(y)) // s.n) * s.n
    w, t, df = M.window("hann", n), np.linspace(-1.0, 1.0, n), fs / n
    t /= math.sqrt(float(t @ t))
    top = int((len(s.mc) + 1) * fs / s.n / df)
    long = []
    for z in (x[:n], y[:n]):
        z = z - z.mean()
        long.append(np.abs(np.fft.rfft((z - t * float(t @ z)) * w)[1:top + 1]) ** 2)
    ref = [_beside(p, 4, 20) for p in long]
    over = np.maximum(*(p / np.maximum(r, 1e-300) for p, r in zip(long, ref)))
    first = 2 * int(round(n / s.n))
    found = []
    for i in np.flatnonzero(over[first:] > SHARED_LINE_OVER) + first:
        if over[i] >= over[max(0, i - 3):i + 4].max():
            p = long[int(long[1][i] * ref[0][i] > long[0][i] * ref[1][i])]
            found.append((float(over[i]), _peak_hz(p, int(i), df)))
    # ... and in the averaged cross-spectrum, where a line common to both stands out of the two inputs' noise sooner
    level = _beside(np.sqrt(s.ma * s.mb), 3, 10)
    pad = np.pad(s.mc, 10, mode="edge")
    round_ = np.lib.stride_tricks.sliding_window_view(pad, 21)[:, [*range(0, 8), *range(13, 21)]]
    rest = np.median(round_.real, axis=1) + 1j * np.median(round_.imag, axis=1)
    out = np.abs(s.mc - rest) / np.maximum(level, 1e-300) / (1.0 + 0.6 * np.minimum(np.abs(rest) / np.maximum(level, 1e-300), 1.0))
    both, d = np.sqrt(long[0] * long[1]), fs / s.n
    for i in np.flatnonzero(out[2:] > SHARED_LINE_CROSS) + 2:
        if out[i] >= out[max(0, i - 1):i + 2].max():
            a, b = max(1, int((i - 0.5) * d / df)), min(len(both) - 1, int((i + 2.5) * d / df))
            found.append((float(out[i]), _peak_hz(both, a + int(np.argmax(both[a:b])), df)))
    hz: List[float] = []
    for _, f in sorted(found, reverse=True):                  # the strongest first; one beside it is its own skirt
        if f <= hi + SHARED_LINE_BINS * d and all(abs(f - q) > SHARED_LINE_BINS * d for q in hz):
            hz.append(f)
    return sorted(hz), {"df": df, "over": over}


def _mains(hz: List[float], long: Dict[str, object], hi: float) -> Optional[Dict[str, object]]:
    """The mains frequency among the lines found: {"nominal" 50 or 60, "hz", "orders" (the multiples that stand out), "lines"
    (those of hz that are its multiples)}; None where none is there."""
    best = None
    df, over = float(long["df"]), long["over"]
    for nominal in SHARED_MAINS_HZ:
        grid = nominal * (1.0 + np.arange(-1.0, 1.0001, 0.01) * SHARED_MAINS_TOL)
        for f0 in grid:
            fit = [(h, f) for f in hz for h in (int(round(f / f0)),)
                   if 1 <= h <= SHARED_MAINS_ORDERS and abs(f - h * f0) <= 0.6 * df + 0.25 * SHARED_MAINS_TOL * 0.01 * h * f0]
            if not fit or not (min(h for h, _ in fit) <= SHARED_MAINS_LOW
                               or len(fit) >= 3 and any(abs(f / 1000.0 - round(f / 1000.0)) * 1000.0 > df for _, f in fit)):
                continue
            off = sum((f - h * f0) ** 2 for h, f in fit)
            score = (len(fit), -min(h for h, _ in fit), -off)
            if best is None or score > best[0]:
                best = (score, nominal, fit)
    if best is None:
        return None
    _, nominal, fit = best
    f0 = sum(h * f for h, f in fit) / sum(h * h for h, _ in fit)
    orders = {h for h, _ in fit}
    for h in range(1, SHARED_MAINS_ORDERS + 1):
        i, r = h * f0 / df - 1.0, 1 + int(math.ceil(SHARED_WANDER * h * f0 / df))
        if h not in orders and h * f0 <= hi and over[max(0, int(round(i)) - r):int(round(i)) + r + 1].max(initial=0.0) > SHARED_MAINS_OVER:
            orders.add(h)
    return {"nominal": nominal, "hz": f0, "orders": sorted(orders), "lines": [f for _, f in fit]}


def shared_noise(left: np.ndarray, right: np.ndarray, fs: float, lo: float, hi: float) -> Dict[str, object]:
    """What the noise of the two inputs' records of one moment has in common from lo to hi (docs/api.md has the entry):
    {"blocks", "blockLen", "band" [lo, hi], "kept" (the part of the band left in, by width), "noise" {weighting: figure}
    without the lines, "mains" {"50" | "60": a figure over that mains frequency's multiples alone, with "hz" and "orders",
    or None where none stands out}, "lines" [{"hz", "dbv" {"L", "R"}, "cross" (V^2, signed), "crossDbv", "polarity",
    "common", "named"}] (the others that stand out), "spectrum" [[from Hz, to Hz, rho, its standard deviation, the
    interval's ends, measured], ...] by third octaves, unweighted, without the lines}; a figure as shared_figure gives
    it. NotRead where the record will not do."""
    x, y = np.asarray(left, dtype=float), np.asarray(right, dtype=float)
    n = 1 << int(math.ceil(math.log2(fs * SHARED_BLOCK_S)))
    if min(len(x), len(y)) // n < SHARED_MIN_BLOCKS:
        raise NotRead("short")
    _whole(x, "L")
    _whole(y, "R")
    d = fs / n
    bins = min(n // 2 - 1, int(hi / d) + 24)
    s = _Blocks(x, y, n, bins)
    f = np.arange(1, bins + 1) * d
    band = np.clip(np.minimum(f + d / 2, hi) - np.maximum(f - d / 2, lo), 0.0, None) / d      # each bin's share of the band

    # the lines, and what is left of the band without them
    found, long = _lines(s, x, y, fs, hi)
    mains = _mains(found, long, hi)
    out_mains = np.zeros(bins, dtype=bool)
    if mains:
        for h in mains["orders"]:
            out_mains |= np.abs(f - h * mains["hz"]) <= SHARED_LINE_BINS * d + SHARED_WANDER * h * mains["hz"]
        found = [q for q in found if q not in mains["lines"] and all(abs(q - h * mains["hz"]) > SHARED_LINE_BINS * d for h in mains["orders"])]
    at = {q: np.abs(f - q) <= SHARED_LINE_BINS * d for q in found}
    clear = ~np.logical_or.reduce([out_mains, *at.values()])
    plain = np.where(clear, band, 0.0)
    noise = _shared_over(s, plain)
    if noise is None:
        raise NotRead("line")

    for why, (cross, da, db) in (("belowBand", s.drift(x, y, fs, plain)), ("step", s.step(x, y, plain))):
        if cross > SHARED_LEAK * noise["of"] or da > SHARED_LEAK_OWN * noise["pa"] or db > SHARED_LEAK_OWN * noise["pb"]:
            ra, rb = da / noise["pa"], db / noise["pb"]
            raise NotRead(why, None if min(ra, rb) > 0.1 * max(ra, rb) else "L" if ra > rb else "R")

    def beside(where):
        """The noise under the bins `where`, a bin (L, R, cross): the mean of the clear bins on either side."""
        i = np.flatnonzero(where)
        near = np.flatnonzero(clear[max(0, i[0] - SHARED_BESIDE):i[-1] + SHARED_BESIDE + 1]) + max(0, i[0] - SHARED_BESIDE)
        near = near if len(near) else np.flatnonzero(clear)
        return tuple(np.median(v[near]) for v in (s.ma, s.mb)) + (complex(np.median(s.mc.real[near]), np.median(s.mc.imag[near])),)
    # each input's own lines against its own noise: the worse decides
    line_a, line_b, line_c = np.zeros(bins), np.zeros(bins), np.zeros(bins, dtype=complex)
    if mains:
        for h in mains["orders"]:
            w = np.abs(f - h * mains["hz"]) <= SHARED_LINE_BINS * d + SHARED_WANDER * h * mains["hz"]
            na, nb, nc = beside(w)
            line_a[w], line_b[w] = np.maximum(s.ma[w] - na, 0.0), np.maximum(s.mb[w] - nb, 0.0)
            size, r = np.sqrt(line_a[w] * line_b[w]), s.mc[w] - nc
            line_c[w] = r * np.minimum(1.0, size / np.maximum(np.abs(r), 1e-300))
        hum = {"L": float(line_a.sum()) / noise["pa"], "R": float(line_b.sum()) / noise["pb"]}
        worst = max(hum, key=lambda c: hum[c])
        if hum[worst] > SHARED_OVER:
            raise NotRead("hum", worst, mains["hz"])
    lines, averages = [], s.k / (1.0 + 2.0 * (s.k - 1) / s.k * _hann_reach()[1][0])
    for q, w in at.items():
        na, nb, nc = beside(w)
        la, lb = max(float((s.ma[w] - na).sum()), 0.0), max(float((s.mb[w] - nb).sum()), 0.0)
        for c, v, own in (("L", la, noise["pa"]), ("R", lb, noise["pb"])):
            if v > SHARED_OVER * own:
                raise NotRead("line", c, q)
        i = np.flatnonzero(w)
        i = i[np.argmax(np.abs(s.mc[i] - nc))]
        pa, pb = max(s.ma[i] - na, 0.0), max(s.mb[i] - nb, 0.0)
        common = abs(s.mc[i] - nc) > 4.0 * math.sqrt((pa * nb + pb * na + na * nb) / (2.0 * averages))
        cross = float((s.mc.real[w] - nc.real).sum())
        # a level on an input where the line stands clear of the noise's own scatter there, and always on the one it was found on
        own = {"L": la / noise["pa"], "R": lb / noise["pb"]}
        dbv = {c: round(10.0 * math.log10(v), 2) if v > 0 and (v > 8.0 * nv or not common and own[c] == max(own.values())) else None
               for c, v, nv in (("L", la, na), ("R", lb, nb))}
        lines.append({"hz": round(q, 2), "dbv": dbv, "cross": cross,
                      "crossDbv": round(10.0 * math.log10(abs(cross)), 2) if common and cross else None,
                      "polarity": ("same" if cross > 0 else "opposite") if common else None, "common": bool(common),
                      "part": max(own.values())})
    together = sum(abs(q["cross"]) for q in lines if q["common"])
    carried = together >= max(noise["sd"], SHARED_LINE_PART * abs(noise["p"] + sum(q["cross"] for q in lines if q["common"])))
    for q in lines:
        q["named"] = bool(carried and q["crossDbv"] is not None if q["common"] else q["part"] >= SHARED_LINE_PART)
        q["part"] = round(q["part"], 5)

    out: Dict[str, object] = {"blocks": s.k, "blockLen": n, "band": [float(lo), float(hi)],
                              "kept": round(float(plain.sum() / band.sum()), 4), "noise": {}}
    for name, wt in SHARED_WEIGHTS.items():
        g = plain if wt is None else plain * M.weighting_gain(wt, f)
        r = noise if wt is None else _shared_over(s, g)
        if not r["steady"]:
            raise NotRead("unsteady")
        out["noise"][name] = shared_figure(r, _shared_over(s, g, "im"))
    out["mains"] = {str(hz): None for hz in SHARED_MAINS_HZ}
    if mains:
        g = np.where(out_mains, band, 0.0)
        m = _shared_over(s, g, line=(line_a, line_b, line_c))
        if m is not None:
            out["mains"][str(mains["nominal"])] = dict(shared_figure(m), hz=round(mains["hz"], 3), orders=mains["orders"])
    out["lines"] = lines
    # by third octaves (IEC 61260-1, base ten), those too narrow for a group of clear bins joined to the next one up
    spec, start = [], float(lo)
    for i in range(13, 44):
        end = min(10.0 ** ((i + 0.5) / 10.0), float(hi))
        g = np.where((f >= start) & (f < end), plain, 0.0)
        if end > start and np.count_nonzero(g) >= SHARED_GROUP:
            r = _shared_over(s, g)
            if r is not None:
                half = student_point(K_SIGMA, r["rhoDof"]) * r["rhoSd"]
                spec.append([round(start, 1), round(end, 1), round(r["rho"], 5), round(r["rhoSd"], 5), round(max(-1.0, r["rho"] - half), 5),
                             round(min(1.0, r["rho"] + half), 5), _share_stands(r)])
            start = end
    out["spectrum"] = spec
    return out


def _share_stands(s: Dict[str, float]) -> bool:
    """Whether a share stands from nought by Student's point for MEASURED_SIGMA of its standard deviations."""
    return bool(s["rho"] != 0.0 and abs(s["rho"]) >= student_point(MEASURED_SIGMA, s.get("rhoDof", math.inf)) * s["rhoSd"])


def _stands(s: Dict[str, float]) -> bool:
    """Whether a figure is measured: its share stands clear, and its power stands from nought by Student's point for K_SIGMA (a
    level is given with it; with much in common in few bins the share is sure before the level is)."""
    return _share_stands(s) and bool(abs(s["p"]) >= student_point(K_SIGMA, s.get("dof", math.inf)) * s["sd"])


def shared_figure(s: Optional[Dict[str, float]], im: Optional[Dict[str, float]] = None) -> Optional[Dict[str, object]]:
    """A correlated part as it is saved: {"share", "shareSd" (the correlation coefficient, signed: under nought, in opposite
    polarity), "interval" (Student's point for K_SIGMA either way, whatever is shown), "dof" (the degrees of freedom of shareSd), "power",
    "powerSd" (V^2, signed), "measured" (see _stands), "polarity" ("same", "opposite"; None where it is not measured: its sign is
    not known), "under" (where it is not measured: a bound on its size either way, its distance from
    nought and Student's point for K_SIGMA times its standard deviation, 1 at most; else None), "dbv" (the measured part's
    level, or the bound's), "ofDbv" (the level it is a share of: the geometric mean of the two inputs' noise powers over the
    same bins), "quadrature" ({"share", "shareSd", "measured"}: the part in common a quarter cycle apart, which the figure
    does not hold; None with none given)}."""
    if s is None:
        return None
    p, sd, rho, rsd = s["p"], s["sd"], s["rho"], s["rhoSd"]
    dof, pdof = s.get("rhoDof", math.inf), s.get("dof", math.inf)
    got = _stands(s)
    half, level = student_point(K_SIGMA, dof) * rsd, abs(p) if got else abs(p) + student_point(K_SIGMA, pdof) * sd
    out = {"share": rho, "shareSd": rsd, "interval": [max(-1.0, rho - half), min(1.0, rho + half)],
           "dof": round(dof, 1) if dof < 1e5 else None, "power": p, "powerSd": sd, "measured": got,
           "polarity": ("same" if rho > 0 else "opposite") if got else None,
           "under": None if got else min(1.0, abs(rho) + half),
           "dbv": round(10.0 * math.log10(level), 2) if level > 0 else None,
           "ofDbv": round(10.0 * math.log10(s["of"]), 2), "quadrature": None}
    if im is not None:
        out["quadrature"] = {"share": im["rho"], "shareSd": im["rhoSd"], "measured": _stands(im)}
    return out
