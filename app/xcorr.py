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
and without a shared part, overlapping blocks too). P stands K standard deviations clear: a measurement, with its
one-sigma beside it; else an upper bound, max(P, 0) + K sigma, never a bare number.

The magnitude |C| is drawn as a trace only. With nothing shared it does not fall to nought: exactly
E|C| = c_N sqrt(Pa Pb / N), c_N = (sqrt(pi)/2) Gamma(N + 1/2) / (Gamma(N) sqrt(N)) (pi/4 at N = 1, sqrt(pi)/2 as N grows),
so the trace sits on that residual where nothing is shared: 10 log10(sqrt(N) / c_N) dB under the power average, which
is drawn beside it as a dashed line. No figure is read from |C|."""
from __future__ import annotations

import math
from typing import Dict, Optional, Sequence

import numpy as np

from qa403 import measure as M

NAME = "Cross-correlation"          # the Averaging type's choice (thd.avgType, noise.avgType)
K_SIGMA = 3.0                       # a cross-correlated figure is measured where it stands this many standard deviations
                                    # clear of nought; else an upper bound this many over it
# the check of what both inputs carry ("One signal on both inputs"), against the confirmed splitter hookup
SAME_LEVEL_DB = 0.5                 # a tone clear on both: IN R against IN L, beyond the estimate's own spread
SAME_PHASE_DEG = 2.0                # ... and its phase (both inputs sampled together), beyond the same
SAME_SPREAD = 5.0                   # the estimate's own standard deviations allowed besides (a right hookup never fails
                                    # by chance: one in about 1.7 million at 5 sigma)
SAME_BAND_DB = 1.0                  # no tone: the inputs' power over the band (each reads its own noise and the shared)
COMMON_Z = 5.0                      # no tone: something shared stands clear where the band's real-part sum stands this
                                    # many of its standard deviations over nought
TONE_BIN_DB = 20.0                  # a tone stands clear on an input where its lobe's top bin stands this far over the
                                    # median bin of the noise beside it, in that input's own power average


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
        var = self.kappa * float((g ** 2 * (self.paa[idx] * self.pbb[idx] + re ** 2)).sum()) / (2.0 * self.effective)
        return {"p": p, "sd": math.sqrt(max(var, 0.0)), "pa": float((g * self.paa[idx]).sum()),
                "pb": float((g * self.pbb[idx]).sum()), "im": float((g * np.imag(self.c[idx])).sum()), "bins": int(len(idx))}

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
    """A cross-correlated power P with its standard deviation as the figure shows it: measured (P >= K sd) with its
    one-sigma in dB of the figure, or an upper bound max(P, 0) + K sd. `scale` maps a power (V^2) to the figure's own
    number (dBV, dB against a reference); default 10 log10. {"value", "sigma" (dB), "bound" ("<" or None), "power",
    "sd"}."""
    to = scale or (lambda x: 10.0 * math.log10(x))
    if p > 0 and p >= K_SIGMA * sd:
        return {"value": round(to(p), 3), "sigma": round(10.0 * math.log10((p + sd) / p), 2), "bound": None,
                "power": p, "sd": sd}
    top = max(p, 0.0) + K_SIGMA * sd
    return {"value": round(to(top), 3) if top > 0 else None, "sigma": None, "bound": "<", "power": p, "sd": sd}


def _dft(blocks: np.ndarray, f: float, fs: float) -> np.ndarray:
    """Each block's Hann-windowed DFT at f (any frequency, on a bin or not)."""
    n = blocks.shape[1]
    t = np.arange(n)
    w = M.window("hann", n)
    e = np.exp(-2j * np.pi * float(f) * t / float(fs)) * w
    return (blocks - blocks.mean(axis=1, keepdims=True)) @ e


def tone_clear(p: np.ndarray, f: np.ndarray, f0: float, window_name: str) -> bool:
    """Whether a tone at f0 stands clear in one input's power average p (bins at f): its lobe's top bin TONE_BIN_DB
    over the median of 32 bins either side past the lobe."""
    df = float(f[1])
    k0 = int(round(float(f0) / df))
    lobe = M._LOBE.get(window_name, 2) + 1
    if k0 <= lobe or k0 + lobe >= len(p):
        return False
    top = float(np.max(p[k0 - lobe:k0 + lobe + 1]))
    ring = np.concatenate([p[max(1, k0 - lobe - 33):k0 - lobe - 1], p[k0 + lobe + 2:k0 + lobe + 34]])
    med = float(np.median(ring)) if len(ring) else 0.0
    return med > 0 and top > med * 10 ** (TONE_BIN_DB / 10)


def check_tone(blocks_a, blocks_b, fs: float, f0: float, clear_a: bool, clear_b: bool) -> dict:
    """With a tone at f0: the two inputs compared by paired products over the blocks, sum z_b conj(z_a), sum |z_a|^2,
    sum |z_b|^2 (never each input's amplitudes summed over blocks: a tone off a bin, an outside one or the live hop
    turns from block to block and would cancel). Clear on one input and not the other: contradicts. Clear on both:
    agrees where IN R reads IN L's level and phase within SAME_LEVEL_DB and SAME_PHASE_DEG plus SAME_SPREAD of the
    estimate's own standard deviation (from the coherence of the blocks at the tone: sd(phase) = sqrt((1 - g2) /
    (2 N g2)) rad, the level's the same in nepers)."""
    if clear_a != clear_b:
        return {"outcome": "contradicts", "how": "tone", "reason": "tone on one input"}
    za = _dft(np.asarray(blocks_a, dtype=float), f0, fs)
    zb = _dft(np.asarray(blocks_b, dtype=float), f0, fs)
    cab = complex(np.sum(zb * np.conj(za)))
    pa, pb = float(np.sum(np.abs(za) ** 2)), float(np.sum(np.abs(zb) ** 2))
    if pa <= 0 or pb <= 0 or abs(cab) <= 0:
        return {"outcome": "contradicts", "how": "tone", "reason": "tone on one input"}
    n = len(za)
    g2 = min(1.0, abs(cab) ** 2 / (pa * pb))
    sd = math.sqrt(max(1.0 - g2, 0.0) / (2.0 * n * max(g2, 1e-12)))
    ldb = 10.0 * math.log10(pb / pa) + 0.0
    ph = math.degrees(math.atan2(cab.imag, cab.real)) + 0.0
    tol_db = SAME_LEVEL_DB + SAME_SPREAD * 8.686 * sd
    tol_deg = SAME_PHASE_DEG + SAME_SPREAD * math.degrees(sd)
    out = {"how": "tone", "levelDb": round(ldb, 3), "phaseDeg": round(ph, 2), "coherence": round(g2, 4),
           "levelTolDb": round(tol_db, 3), "phaseTolDeg": round(tol_deg, 2)}
    if abs(ldb) > tol_db:
        return dict(out, outcome="contradicts", reason="levels differ")
    if abs(ph) > tol_deg:
        return dict(out, outcome="contradicts", reason="phases differ")
    return dict(out, outcome="agrees", reason="")


def check_band(x: Cross, lo: float, hi: float) -> dict:
    """With no tone clear: over the band, the inputs' power within SAME_BAND_DB (one input open or shorted where the
    device stands over the inputs' own noise reads far less: contradicts); where the shared part stands COMMON_Z of its
    own standard deviations clear, its phase within SAME_PHASE_DEG plus SAME_SPREAD of its own spread (sd(Im) / P,
    radians) agrees, else contradicts; nothing shared standing clear: nothing to go by (a device under the inputs' own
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
    if z < COMMON_Z:
        return dict(out, outcome="nothing to go by", reason="nothing shared stands clear")
    ph = math.degrees(math.atan2(b["im"], b["p"])) + 0.0
    tol = SAME_PHASE_DEG + SAME_SPREAD * math.degrees(b["sd"] / b["p"])
    out.update(phaseDeg=round(ph, 2), phaseTolDeg=round(tol, 2))
    if abs(ph) > tol:
        return dict(out, outcome="contradicts", reason="phases differ")
    return dict(out, outcome="agrees", reason="")
