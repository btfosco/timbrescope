"""The second two-clock method: blocks turned back by their own fundamental [design 8.6], and check K5's
comparison of it with the resampling method [design 8.2, 10.4 K5, Decision 16].

The idea of turning each block back by its own fundamental is another open-source analyzer program's (Phonalyser,
named in [design 8.6, 18]; methods only, no code taken, and no key in the sources list); its rules here are the
design's own [design 8.6].

The method reads the capture as it is, on the analyzer's clock, with no resampling and nothing from dac.clock's fit,
resampler or split. The capture is cut into windowed blocks at the window's recommended overlap
[Heinzel 2002, section 10] (84.1 % for the HFT248D flat-top, whose side lobes reach -248 dB [Heinzel 2002, D.3.9], so a
line's lobe stands clear wherever the tone falls). In every block the fundamental's phase is measured afresh at the
block's centre: it is never carried forward open-loop, which over a long record would lose coherence as the clocks
wander. Each harmonic's whole lobe is then turned back by h times that angle (one angle for the lobe, not a ramp across
its bins) and the blocks are summed as vectors. Since the harmonics of a DAC's tone are locked to it on the DAC's clock,
they add up block on block while noise and anything on another clock do not. A line's level is the power summed over its
lobe, not one or two bins [AES17 B.3].

Where several lines are strong enough to time a block (a strong harmonic, the second tone of the two-tone polarity
signal at twice the first), each sets the reference, weighted by its strength (its power) and the square of its
harmonic number: line h measures the fundamental's phase with an error 1 / h of its own, so that weight is each
estimate's inverse variance (the textbook weighting of independent estimates).

Noise is never read from the result: a vector sum lowers noise and keeps only what is locked to the blocks
[design 7.3; Dunn AN-5 p. 80]. What turnback gives about noise is only how far each line stands above the noise in its
own lobe, which says whether the line can be compared at all.

[design Decision 16]: the resampling method gives the reported figure; this one runs beside it for every signal with a
tone, and k5_methods reports a disagreement beyond METHODS_TOL_DB on any line METHODS_MIN_OVER_NOISE_DB or more over the
noise in its lobe as "failed".

Lines on other clocks (mains hum, the USB frame rates) that fall inside a harmonic's lobe are not taken off: the vector
sum lowers them by about 1 / (pi x their distance from the harmonic in Hz x the record's seconds) in amplitude, which
is nothing like the resampling method's exclusion of them, so a strong hum line a few hertz from a weak harmonic can
make the two methods disagree. That is reported, not hidden.
"""
from __future__ import annotations

import functools
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import spectra as _S
from dac import text as _W
from dac import thresholds as _T
from dac.clock import coherent as _CO          # the resampling method's split: read only on its side of K5's comparison
from dac.errors import Refused
from dac.meas import grid_why
from dac.model import MeasInput, Part, PathCheck, Reading, Result, Series, dash
from dac.model import check_why as _M_why

# ---- constants, each with its section --------------------------------------------------------------------------
# The figures are the program's own choices within the rules of [design 8.6] unless a source is named.

WINDOW_DEFAULT = "hft248d"        # [design 8.6]: side lobes far below anything to be read (Heinzel's flat-top, -248 dB
                                  # [Heinzel 2002, D.3.9])
SPACING_LOBES = 4                 # [design 8.6]: blocks long enough that harmonics stand this many lobes (of
                                  # LOBE_BINS + 2 bins) apart, leaving room beside each lobe for the noise round it
BLOCK_MIN = 4096                  # [design 8.6]: no shorter block, so a weak tone's phase is still well defined in each
MIN_BLOCKS = 4                    # [design 8.6]: the blocks the record should hold; when the spacing above leaves
                                  # fewer, the block is shortened (to any length) until it holds this many
SPACING_GAP_BINS = 4              # [design 8.6]: ...but never so far that two neighbouring harmonics' lobes (of
                                  # LOBE_BINS + 2 bins) leave fewer than this many bins of noise between them
MIN_BLOCKS_SHORT = 2              # [design 8.6]: a record too short for MIN_BLOCKS such blocks (a 20 Hz tone in a 1.4 s
                                  # reading) is read in as few as this, each still timed afresh; under it, refused
NICE = 1024                       # a block that is not a power of two is a multiple of this, so its transform is quick
HARMONIC_HZ = 1e-3                # another line this close to a multiple of the tone is that harmonic, not a line apart
SEARCH_PPM = 2000.0               # [design 8.6]: the fundamental is looked for this far either side of the frequency
                                  # given (twice the largest offset of [design T3]), and never less than SEARCH_MIN_BINS
SEARCH_MIN_BINS = 2
LOCATE_BLOCKS = 32                # blocks (spread over the record) whose power average places the fundamental
FUND_MIN_OVER_NOISE_DB = 20.0     # [design 8.6]: the fundamental must stand this far over each block's noise to time it
REF_MIN_OVER_NOISE_DB = 20.0      # [design 8.6]: another line sets the reference only this far over each block's noise
CHUNK = 1 << 22                   # samples of blocks transformed at once
NOISE_BINS = 32                   # bins either side of a lobe kept for the noise round it
E_MOST = 1 << 21                  # the DFT kernels of every harmonic are kept at once up to this many points

METHODS_TOL_DB = _T.METHODS_TOL_DB                     # [design 8.6, Decision 16, 15.2]
METHODS_MIN_OVER_NOISE_DB = _T.METHODS_MIN_OVER_NOISE_DB

CHECK_NAME = "two two-clock methods"                   # the K5 check's name [design 10.4], the part's name after it
VIEW = "methods"                                       # the Series' view: harmonic levels by each method
RESAMPLING = "resampling (8.2)"
TURNBACK = "blocks turned back (8.6)"
NOT_ANALYSED = "the part was not analysed onto the DAC's grid"
NO_TONE = "no part with a tone was measured in this run"
SKIPPED_KINDS = ("multitone", "three-tone")    # [design X17]: what lies between a multitone's tones is the reading,
                                               # not harmonics of one; so with three tones (0.50.0), whose line list
                                               # (dac.clock.coherent) holds no harmonics to compare


@functools.lru_cache(maxsize=None)
def _overlap(window: str) -> float:
    """The window's recommended overlap, computed from the window (dac.spectra.recommended_overlap)
    [Heinzel 2002, section 10]."""
    return float(_S.recommended_overlap(window))


def block_count(frames: int, n: int, window: str = WINDOW_DEFAULT) -> int:
    """How many blocks of n frames a record of `frames` holds at the window's recommended overlap."""
    hop = max(1, int(round(n * (1.0 - _overlap(window)))))
    return 1 + (int(frames) - n) // hop if int(frames) >= n else 0


def block_length(fs: float, f0: float, window: str = WINDOW_DEFAULT, frames: Optional[int] = None,
                 apart: Optional[float] = None) -> int:
    """The block length for a fundamental at f0 Hz: the smallest power of two, BLOCK_MIN or more, whose bins put the
    harmonics SPACING_LOBES lobes apart (each lobe LOBE_BINS + 2 bins), and, with `apart` (Hz: how near the signal's
    nearest other line comes to a harmonic), that line two lobes and SPACING_GAP_BINS from it, so its lobe stays out
    of the harmonic's.

    With `frames` (the record's length), when that record holds fewer than MIN_BLOCKS such blocks (a low tone in a
    short reading, or another line close by): the longest block, a multiple of NICE, that it holds MIN_BLOCKS times,
    provided the harmonics then stand two lobes and SPACING_GAP_BINS apart; failing that, the shortest block that puts
    them so far apart, which the record holds fewer times (turnback reads it when that is MIN_BLOCKS_SHORT or more)."""
    lobe = _S.LOBE_BINS[window] + 2
    need = float(fs) * SPACING_LOBES * lobe / float(f0)
    if apart is not None and apart > 0:
        need = max(need, float(fs) * (2 * lobe + SPACING_GAP_BINS) / float(apart))
    n = BLOCK_MIN
    while n < need:
        n *= 2
    if frames is None or block_count(frames, n, window) >= MIN_BLOCKS:
        return n
    least = float(fs) * (2 * lobe + SPACING_GAP_BINS) / float(f0)
    least = max(BLOCK_MIN, NICE * int(math.ceil(least / NICE)))
    k = int(int(frames) / (1.0 + (MIN_BLOCKS - 1) * (1.0 - _overlap(window)))) // NICE * NICE
    k = min(k, n - NICE)
    while k >= least and block_count(frames, k, window) < MIN_BLOCKS:
        k -= NICE
    return k if k >= least else min(least, n)


def _check_args(x, fs, f0, harmonics, window) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    if x.ndim != 1:
        raise ValueError("turnback reads one channel: a 1-D array")
    if not (fs > 0 and math.isfinite(float(fs))):
        raise ValueError(f"capture rate {fs!r}: above 0")
    if not (f0 > 0 and math.isfinite(float(f0))):
        raise ValueError(f"fundamental {f0!r} Hz: above 0")
    if int(harmonics) != harmonics or harmonics < 1:
        raise ValueError(f"harmonics {harmonics!r}: a whole number from 1")
    if window not in _S.LOBE_BINS or _S.LOBE_BINS[window] == 0:
        raise ValueError(f"window {window!r}: one of dac.spectra's windows with a main lobe "
                         f"({', '.join(w for w in _S.LOBE_BINS if _S.LOBE_BINS[w])}); the rectangular window's side "
                         "lobes are not far down")
    if not np.all(np.isfinite(x)):
        raise ValueError("the capture holds values that are not finite")
    return x


def _blocks(x: np.ndarray, n: int, hop: int, which: np.ndarray):
    """Chunks of blocks (their indices and the blocks themselves, windowless), so no long record needs all its blocks
    in memory at once."""
    per = max(1, CHUNK // n)
    for c0 in range(0, len(which), per):
        k = which[c0:c0 + per]
        yield c0, k, x[(k * hop)[:, None] + np.arange(n)[None, :]]


def _centred(X: np.ndarray) -> np.ndarray:
    """rfft bins referred to the block's centre (sample n/2): a line's bins then carry its phase at the centre, times
    the window's transform, which is real for a symmetric window."""
    sign = np.ones(X.shape[-1])
    sign[1::2] = -1.0
    return X * sign


def _locate(x: np.ndarray, fs: float, n: int, hop: int, m: int, w: np.ndarray, f0: float, lobe: int) -> float:
    """Where the fundamental lies, from the power average of up to LOCATE_BLOCKS blocks spread over the record: the
    largest bin within the search either side of f0, then the power's centroid over the lobe round it, twice (the
    program's own way of placing it)."""
    which = np.unique(np.linspace(0, m - 1, min(m, LOCATE_BLOCKS)).round().astype(int))
    u0 = f0 * n / fs
    search = max(SEARCH_MIN_BINS, SEARCH_PPM * 1e-6 * u0)
    lo = int(math.floor(u0 - search - 2 * lobe - 2))
    hi = int(math.ceil(u0 + search + 2 * lobe + 2))
    if lo < 1 or hi > n // 2:
        raise Refused("no_strong_line", f"The tone at {_W.num(f0, 'Hz')} lies too near 0 Hz or half the capture rate "
                                        "for its lobe to be read.", hz=float(f0))
    acc = np.zeros(hi - lo + 1)
    for _, _, blk in _blocks(x, n, hop, which):
        X = np.fft.rfft(blk * w, axis=1)[:, lo:hi + 1]
        acc += (X.real ** 2 + X.imag ** 2).sum(axis=0)
    k = np.arange(lo, hi + 1)
    near = np.abs(k - u0) <= search + 1
    u = float(k[near][np.argmax(acc[near])])
    for _ in range(3):
        sel = np.abs(k - u) <= lobe
        u = float(np.sum(k[sel] * acc[sel]) / np.sum(acc[sel]))
    return u * fs / n


def _wrap(a):
    return (np.asarray(a) + np.pi) % (2.0 * np.pi) - np.pi


def _noise_bins(span: np.ndarray, centre: float, lobe: int, avoid: Sequence[float]) -> np.ndarray:
    """The bins of a window of bins (their numbers `span`) clear of the line's lobe and of every other line's."""
    near = np.concatenate(([float(centre)], np.asarray(avoid, dtype=float).ravel()))
    near = near[(near >= span[0] - lobe - 2) & (near <= span[-1] + lobe + 2)]
    return np.all(np.abs(span[:, None] - near[None, :]) >= lobe + 2, axis=1)


def _apart(others: Sequence[float], f0: float, harmonics: int, fs: float) -> Optional[float]:
    """How near (Hz) the nearest of the signal's other lines comes to a harmonic read, those that are themselves
    harmonics left out; None when there are none."""
    hs = np.arange(1, harmonics + 1) * f0
    hs = hs[hs < fs / 2.0]
    best = None
    for o in others:
        o = float(o)
        if not o > 0 or (round(o / f0) >= 1 and abs(o - round(o / f0) * f0) <= HARMONIC_HZ):
            continue
        d = float(np.min(np.abs(hs - o))) if len(hs) else math.inf
        best = d if best is None or d < best else best
    return best


def _reference(D: np.ndarray, harm: np.ndarray, p_sig: np.ndarray, noise_block: np.ndarray,
               over_block: np.ndarray) -> Tuple[np.ndarray, List[int], float]:
    """Each block's angle of the fundamental [design 8.6], from the fundamental and every other harmonic standing
    REF_MIN_OVER_NOISE_DB over the noise in each block, each weighted by its power and the square of its harmonic
    number; a harmonic's own fixed phase against the fundamental is taken off first. Returns (the angles, the
    reference harmonics' indices, the angle's variance per block from the noise: line i alone would give
    noise / (2 power h^2), and the weighted mean has sum(w^2 var) / sum(w)^2)."""
    theta_f = np.angle(D[:, 0])
    ref = [i for i in range(len(harm)) if i == 0 or over_block[i] >= REF_MIN_OVER_NOISE_DB]
    wts = np.array([p_sig[i] * harm[i] ** 2 for i in ref])
    var_i = np.array([noise_block[i] / (2.0 * p_sig[i] * harm[i] ** 2) if p_sig[i] > 0 else math.inf for i in ref])
    theta = theta_f
    if len(ref) > 1:
        acc = np.zeros(len(theta_f))
        for wt, i in zip(wts[1:], ref[1:]):
            psi = np.angle(np.sum(D[:, i] * np.exp(-1j * harm[i] * theta_f)))
            acc += wt * _wrap(np.angle(D[:, i]) - psi - harm[i] * theta_f) / harm[i]
        theta = theta_f + acc / float(np.sum(wts))
    tot = float(np.sum(wts))
    var = float(np.sum(wts ** 2 * var_i) / (tot * tot)) if tot > 0 and np.all(np.isfinite(var_i)) else math.inf
    return theta, ref, var


def _turn_back(x: np.ndarray, n: int, hop: int, m: int, w: np.ndarray, theta: np.ndarray, harm: np.ndarray,
               first: np.ndarray, width: int) -> np.ndarray:
    """The second pass [design 8.6]: each harmonic's bins (first[i] onwards, `width` of them) in every block turned back
    by h times that block's angle, one angle for the whole lobe, and the blocks summed as vectors: [H, width]."""
    Y = np.zeros((len(harm), width), dtype=complex)
    rots = np.exp(-1j * np.outer(theta, harm))                         # [m, H]
    for c0, k, blk in _blocks(x, n, hop, np.arange(m)):
        X = _centred(np.fft.rfft(blk * w, axis=1))
        r = rots[c0:c0 + len(k)]
        for i in range(len(harm)):
            Y[i] += r[:, i] @ X[:, first[i]:first[i] + width]
    return Y


def turnback(x: np.ndarray, fs: int, f0: float, harmonics: int = 10, *, window: str = WINDOW_DEFAULT,
             others: Sequence[float] = ()) -> Dict[str, Any]:
    """The harmonic levels of the tone near f0 Hz in one channel's capture x (volts at fs), by turning each block back
    by its own fundamental's phase [design 8.6]. No resampling: f0 need only be near (within SEARCH_PPM); the tone is
    found in the capture and its frequency there refined from its phase from block to block.

    others: the signal's other lines (Hz, on the same footing as f0: the DAC's grid). They are moved by the ratio
    found between f0 and the tone as captured; a harmonic whose lobe overlaps one of theirs (and that is not itself a
    harmonic) is marked "shared", since its level then includes some of that line. A harmonic among them (the second
    tone of the two-tone polarity signal) is read as harmonic 2 and may set the reference.

    Returns {"lines": [{"h", "hz" (as captured), "dbc", "phase" (radians, against h times the fundamental's phase at
    the blocks' centres), "rmsV", "overNoiseDb" (the line's power over the noise in its lobe of the vector sum),
    "lobeNoiseDbc" (that noise against the fundamental: what a line must clear to be compared, not a noise reading),
    "lossDb" (what the reference's own scatter takes from the line's absolute level in the vector sum, h^2 times its
    variance less what a reference line's own noise gives back, below 0 for the fundamental; already put back on
    rmsV, and dbc taken from the levels so restored), "reference" (it set the reference), "shared"}], "blocks",
    "window", "blockFrames", "hop", "overlap", "f0Hz" (as captured), "ratio" (f0Hz over f0: the clocks' ratio as this
    method sees it, never used by the other), "referenceHarmonics", "notes"}. Harmonics whose lobe would reach half
    the capture rate are left out. Never a noise level [design 7.3].

    Raises Refused "no_strong_line" when the tone is not strong enough in each block to time it, and "record_short"
    when the record holds fewer than MIN_BLOCKS_SHORT blocks of the shortest length block_length allows."""
    x = _check_args(x, fs, f0, harmonics, window)
    fs = float(fs)
    f0 = float(f0)
    lobe = _S.LOBE_BINS[window]
    n = block_length(fs, f0, window, frames=len(x), apart=_apart(others, f0, int(harmonics), fs))
    overlap = _overlap(window)
    hop = max(1, int(round(n * (1.0 - overlap))))
    m = block_count(len(x), n, window)
    if m < MIN_BLOCKS_SHORT:
        raise Refused("record_short", f"The record of {_W.num(len(x) / fs, 's')} holds fewer than {MIN_BLOCKS_SHORT} "
                                      f"blocks of {_W.num(n / fs, 's')}, the shortest that keeps the harmonics of a "
                                      f"tone at {_W.num(f0, 'Hz')} clear of each other.",
                      blocks=int(m), blockFrames=int(n))
    x = x - x.mean()
    w = _S.window(window, n)
    f1 = _locate(x, fs, n, hop, m, w, f0, lobe)
    spacing = f1 * n / fs                                   # bins between harmonics
    # bins either side of each harmonic kept: its lobe and the noise round it, reaching past its neighbours' lobes
    # when the harmonics stand close (the noise bins then lie in the gaps between lobes)
    reach = lobe + 2 + NOISE_BINS
    width = 2 * reach + 1
    top = n // 2 + 1                                         # rfft bins
    hs = [h for h in range(1, int(harmonics) + 1) if int(math.ceil(h * spacing)) + lobe + 2 < n // 2]
    if not hs:
        raise Refused("no_strong_line", f"The tone at {_W.num(f0, 'Hz')} lies too near half the capture rate.")
    H = len(hs)
    harm = np.array(hs, dtype=float)
    first = np.array([min(max(int(round(h * spacing)) - reach, 0), top - width) for h in hs])
    centre_t = np.arange(n) - n / 2.0
    big = n * H > E_MOST
    E = None if big else np.exp(-2j * np.pi * np.outer(centre_t, harm * f1 / fs))   # [n, H]

    def dfts(bw: np.ndarray) -> np.ndarray:
        """Each block's DFT at each harmonic, referred to the block's centre: [blocks, H]."""
        if E is not None:
            return bw @ E
        return np.stack([bw @ np.exp(-2j * np.pi * centre_t * (h * f1 / fs)) for h in harm], axis=1)

    # first pass: each block's DFT at each harmonic, and the power average of the bins round each
    D = np.empty((m, H), dtype=complex)
    pavg = np.zeros((H, width))
    for c0, k, blk in _blocks(x, n, hop, np.arange(m)):
        bw = blk * w
        D[c0:c0 + len(k)] = dfts(bw)
        X = np.fft.rfft(bw, axis=1)
        for i in range(H):
            seg = X[:, first[i]:first[i] + width]
            pavg[i] += (seg.real ** 2 + seg.imag ** 2).sum(axis=0)
    pavg /= m
    t_b = (np.arange(m) * hop + n / 2.0) / fs

    # the fundamental's frequency as captured, refined from its phase from block to block
    theta_f = np.angle(D[:, 0])
    if m >= 2:
        # against the phase a tone at f1 would have at each block's centre, so what is left moves slowly
        slope = np.polyfit(t_b, np.unwrap(_wrap(theta_f - 2.0 * np.pi * f1 * t_b)), 1)[0]
        f2 = f1 + slope / (2.0 * np.pi)
    else:
        f2 = f1
    u = harm * f2 * n / fs                                             # each harmonic's place, in bins
    moved = [float(o) * f2 / f0 for o in others if o and o > 0]
    alien = [o for o in moved if abs(o / f2 - round(o / f2)) * f2 * n / fs > 0.5 or round(o / f2) < 1]
    alien_bins = [o * n / fs for o in alien]
    # every multiple of the fundamental (0 Hz, the harmonics read and those past them) and every other line: no noise
    # bin lies in any of their lobes
    multiples = np.arange(0, int((n // 2) / max(f2 * n / fs, 1e-9)) + 2) * (f2 * n / fs)
    avoid = np.concatenate((multiples, np.asarray(alien_bins, dtype=float)))

    # the noise in one block's bin round each harmonic (the power average of the bins clear of every lobe), and how
    # far each line stands over it in each block
    noise_block = np.empty(H)
    keeps = []
    for i in range(H):
        span = first[i] + np.arange(width)
        keep = _noise_bins(span, u[i], lobe, avoid)
        keeps.append(keep)
        noise_block[i] = float(np.median(pavg[i][keep])) if keep.any() else 0.0
    p_line = (D.real ** 2 + D.imag ** 2).mean(axis=0)
    p_sig = np.maximum(p_line - noise_block, 0.0)
    with np.errstate(divide="ignore"):
        over_block = 10.0 * np.log10(np.where(noise_block > 0, p_sig / np.maximum(noise_block, 1e-300), np.inf))
    if not over_block[0] >= FUND_MIN_OVER_NOISE_DB:
        raise Refused("no_strong_line", f"The tone at {_W.num(f0, 'Hz')} stands only "
                                        f"{_W.db(float(over_block[0]))} over the noise in each block, under the "
                                        f"{_W.db(FUND_MIN_OVER_NOISE_DB)} needed to time the blocks by it.",
                      overNoiseDb=float(over_block[0]))

    # the reference: the fundamental, with every other harmonic strong enough to time a block (_reference). The
    # angle's scatter per block costs harmonic h exp(-h^2 var) of its power in the vector sum (the mean of exp(i h e)
    # for a Gaussian e of variance var is exp(-h^2 var / 2), a textbook result; the power goes as its square). A line
    # that sets the reference is turned back by an angle measured partly on its own noise, so its lobe's noise leans
    # with the angle and gives back 2 kappa g of its power, where g = h^2 noise / (2 sum(p h^2)) is its share of the
    # scatter and kappa = sum(w) sum(w^3) / sum(w^2)^2 the window's correlation of the lobe with the line's own DFT
    # (to first order in the noise; the program's own working). Both are put back on each line's absolute level, and
    # dBc follows from those levels
    theta, ref, var = _reference(D, harm, p_sig, noise_block, over_block)
    w_ref = float(sum(p_sig[i] * harm[i] ** 2 for i in ref))
    kappa = float(np.sum(w) * np.sum(w ** 3) / np.sum(w * w) ** 2)

    # second pass: each harmonic's lobe turned back by h times the block's angle, the blocks summed as vectors
    Y = _turn_back(x, n, hop, m, w, theta, harm, first, width)
    rots = np.exp(-1j * np.outer(theta, harm))
    s2 = float(np.sum(w * w))
    lines: List[Dict[str, Any]] = []
    powers = np.empty(H)
    noise_lobe = np.empty(H)
    for i in range(H):
        span = first[i] + np.arange(width)
        in_lobe = np.abs(span - u[i]) <= lobe
        P = float(np.sum(Y[i].real[in_lobe] ** 2 + Y[i].imag[in_lobe] ** 2))
        keep = keeps[i]
        # the noise's mean power from the median of its bins: for a complex Gaussian the power is exponential, whose
        # median is ln 2 of its mean (a textbook result)
        pn = float(np.median(Y[i].real[keep] ** 2 + Y[i].imag[keep] ** 2)) / math.log(2.0) * int(in_lobe.sum()) \
            if keep.any() else 0.0
        powers[i] = P
        noise_lobe[i] = pn
        z = np.sum(D[:, i] * rots[:, i])
        # shared when another line's lobe overlaps this one's: their centres under two lobes (and a bin) apart
        shared = any(abs(a - u[i]) <= 2 * lobe + 2 for a in alien_bins)
        g = harm[i] ** 2 * noise_block[i] / (2.0 * w_ref) if i in ref and w_ref > 0 else 0.0
        loss = 10.0 * math.log10(math.e) * (harm[i] ** 2 * var - 2.0 * kappa * g) if math.isfinite(var) else math.inf
        lines.append({"h": int(harm[i]), "hz": float(harm[i] * f2),
                      "phase": float(np.angle(z)),
                      "rmsV": math.sqrt(2.0 * P / (m * m * n * s2)) * 10.0 ** (loss / 20.0),
                      "overNoiseDb": (10.0 * math.log10(P / pn)) if pn > 0 and P > 0 else
                      (math.inf if P > 0 else -math.inf),
                      "lossDb": loss,
                      "reference": i in ref, "shared": bool(shared)})
    for i, ln in enumerate(lines):
        rel = ln["lossDb"] - lines[0]["lossDb"] if math.isfinite(var) else math.inf
        ln["dbc"] = 10.0 * math.log10(powers[i] / powers[0]) + rel if powers[i] > 0 else -math.inf
        # the noise left in this lobe of the vector sum, against the fundamental: only what a line must clear to be
        # compared (K5), never a noise reading [design 7.3]
        ln["lobeNoiseDbc"] = 10.0 * math.log10(noise_lobe[i] / powers[0]) if noise_lobe[i] > 0 else -math.inf
    notes = []
    if len(ref) > 1:
        notes.append("The reference is set by harmonics " + ", ".join(str(int(harm[i])) for i in ref) +
                     ", each weighted by its power and the square of its harmonic number.")
    if m < MIN_BLOCKS:
        notes.append(f"The record holds only {m} blocks of {_W.num(n / fs, 's')} for a tone at "
                     f"{_W.num(f0, 'Hz')}, fewer than the {MIN_BLOCKS} wanted: the shortest blocks that keep its "
                     "harmonics clear of each other.")
    if len(hs) < int(harmonics):
        notes.append(f"Harmonics above {hs[-1]} are not read: their lobes would reach half the capture rate.")
    return {"lines": lines, "blocks": int(m), "window": window, "blockFrames": int(n), "hop": int(hop),
            "overlap": overlap, "f0Hz": float(f2), "ratio": float(f2 / f0),
            "referenceHarmonics": [int(harm[i]) for i in ref], "notes": notes}


# ---------------------------------------------------------------------------------------------------------------------
# K5: the two two-clock methods against each other [design 10.4, Decision 16]
# ---------------------------------------------------------------------------------------------------------------------

HARMONICS = 10                    # K5: harmonics compared, as the resampling method's line list holds them [design 8.3]
SAME_HZ = 1e-3                    # a line of the split is harmonic h of a tone when it lies this close to h times it
SHARED_UNDER_DB = 40.0            # K5: another line this far or more under the nearest harmonic (both in the raw
                                  # capture) can move it by under 0.09 dB, a fifth of METHODS_TOL_DB, and is not
                                  # counted as sharing
SHARED_MIN_OVER_NOISE_DB = 10.0   # K5: nor is a line whose bin of the raw capture stands less than this over the
                                  # noise in a bin there (a bin of noise alone passes it about once in 20000, exp(-10))


def _sent_tones(part: Part, ch: str) -> List[float]:
    """The frequencies sent as tones on that channel, lowest first."""
    seen: Dict[float, float] = {}
    for ln in getattr(part.sent, "lines", ()) or ():
        if ln.channel == ch and ln.role == "tone" and ln.amp > 0 and ln.freq > 0:
            seen.setdefault(round(float(ln.freq), 6), float(ln.freq))
    return sorted(seen.values())


def _own_tones(part: Part, ch: str) -> List[float]:
    """The tones read as fundamentals: a tone that is a harmonic of a lower one (the two-tone polarity signal's 2f) is
    read as that one's harmonic, not again as a fundamental of its own."""
    out: List[float] = []
    for f in _sent_tones(part, ch):
        if not any(abs(f / g - round(f / g)) * g <= SAME_HZ for g in out):
            out.append(f)
    return out


def _record_span(part: Part, ch: str) -> Tuple[np.ndarray, int]:
    """The channel's capture as the signal occupies it: inside meta["signalSpan"] when pilots surround it, after
    meta["leadS"] (the lead-in before the tone is steady [design 7.4])."""
    cap = part.capture
    x = np.asarray(cap.left if ch == "L" else cap.right, dtype=float)
    meta = cap.meta or {}
    k0, k1 = 0, len(x)
    span = meta.get("signalSpan")
    if span is not None:
        k0, k1 = int(span[0]), int(span[1])
    k0 += int(round(float(meta.get("leadS") or 0.0) * cap.fs))
    return x[k0:k1], int(cap.fs)


def _resampling_noise(part: Part, ch: str):
    """The noise under a fitted line of the resampling method, as a peak (LineFit.amp_v's terms), as a function of the
    line's frequency: the remainder's power in a band one record bin wide there, as _CO.band_parts reads it
    [design 8.3], the remainder's spectrum taken once for all the lines."""
    g = part.grid
    df = g.fs / len(g.left)
    r = np.asarray(part.split.remainder[ch], dtype=float)
    sp = _S.power_average(r, g.fs, _CO.remainder_block(len(r), g.fs), window="hann", overlap=_overlap("hann"),
                          detrend="record")

    def at(f: float) -> float:
        return math.sqrt(2.0 * max(_S.band_power(sp, f - df / 2.0, f + df / 2.0, "none"), 0.0))
    return at


def _db_ratio(a: float, b: float) -> float:
    return 20.0 * math.log10(a / b) if a > 0 and b > 0 else -math.inf


def _finite(v: Optional[float]) -> Optional[float]:
    return float(v) if v is not None and math.isfinite(v) else None


def _planned(part: Part) -> List[float]:
    """Every frequency the signal sent may put out on the grid, from the lines sent alone: the resampling method's line
    list as dac.clock.coherent.line_list makes it [design 8.3], never what that method fitted there."""
    sent = tuple(getattr(part.sent, "lines", ()) or ())
    rate = int(part.spec.rate) if getattr(part, "spec", None) is not None else int(part.grid.fs)
    return [float(ln.freq) for ln in _CO.line_list(sent, rate, int(part.grid.fs))]


def _others(x: np.ndarray, fs: int, f: float, planned: Sequence[float], tones: Sequence[float]) -> List[float]:
    """The lines of the signal, other than the harmonics of the tone at f, that could move one of its harmonics in the
    turned-back sum, decided from the frequencies sent and the raw capture alone, never from the method K5 checks
    [design 8.6, Decision 16]: every sent tone, and every other planned line (_planned) that the raw capture shows
    SHARED_MIN_OVER_NOISE_DB or more over the noise there and less than SHARED_UNDER_DB under the harmonic nearest it.
    A line further under moves the harmonic by under 20 log10(1 + 10^(-SHARED_UNDER_DB / 20)) dB however their lobes
    meet.

    The raw capture is read as one HFT248D block the length of the record, its finest resolution, the planned lines
    moved by the clocks' ratio found from the tone there (the largest bin within the search, then the lobe's centroid,
    as _locate places it). Each line is read in the bin where it falls: the flat top holds a line's level there wherever
    it falls in the bin, so the bin's power over the noise in it is the line's power over the noise in one noise
    bandwidth. A line under 11 bins (HFT248D's first zero [Heinzel 2002, D.3.9]) from a plain harmonic reads part of
    the harmonic's lobe in its bin, and is kept when that part is less than SHARED_UNDER_DB under the harmonic: what is
    there cannot then be told apart, and the harmonic is shared. The method of deciding is the program's own. A line
    left out that is in fact there shows in the turned-back lobe, and the two methods disagree there, which is
    reported."""
    def harmonic(o: float) -> bool:
        return round(o / f) >= 1 and abs(o - round(o / f) * f) <= SAME_HZ

    out = {round(float(t), 6): float(t) for t in tones if t > 0 and not harmonic(float(t))}
    cand = {}
    for o in planned:
        o = float(o)
        if o > 0 and not harmonic(o) and round(o, 6) not in out:
            cand[round(o, 6)] = o
    if not cand:
        return sorted(out.values())
    keep_all = sorted({**out, **cand}.values())
    x = np.asarray(x, dtype=float)
    fs = float(fs)
    n = len(x)
    lobe = _S.LOBE_BINS[WINDOW_DEFAULT]
    if n < BLOCK_MIN:
        return keep_all                          # turnback refuses so short a record whatever it is given
    pw = _S.power_average(x, fs, n, window=WINDOW_DEFAULT, overlap=0.0, detrend="record").pwr
    top = len(pw) - 1
    u0 = f * n / fs
    search = max(SEARCH_MIN_BINS, SEARCH_PPM * 1e-6 * u0)
    lo, hi = int(math.floor(u0 - search - 1)), int(math.ceil(u0 + search + 1))
    if lo - lobe < 1 or hi + lobe > top:
        return keep_all                          # turnback refuses a tone so near 0 Hz or half the rate
    u = float(lo + np.argmax(pw[lo:hi + 1]))
    for _ in range(3):
        k = np.arange(int(math.floor(u - lobe)), int(math.ceil(u + lobe)) + 1)
        u = float(np.sum(k * pw[k]) / np.sum(pw[k]))
    ratio = (u * fs / n) / f
    step = f * ratio * n / fs                    # bins between harmonics
    places = {key: o * ratio * n / fs for key, o in {**out, **cand}.items()}
    multiples = np.arange(0, int(top / step) + 2) * step
    avoid = np.concatenate((multiples, np.array(list(places.values()), dtype=float)))
    # the bins clear of every line's lobe (and a bin either side, as _noise_bins keeps them), for the noise
    edge = np.zeros(len(pw) + 1)
    np.add.at(edge, np.clip(np.floor(avoid - (lobe + 2)).astype(int) + 1, 0, len(pw)), 1.0)
    np.add.at(edge, np.clip(np.ceil(avoid + (lobe + 2)).astype(int), 0, len(pw)), -1.0)
    clear = np.cumsum(edge[:-1]) == 0
    floor = float(np.median(pw[clear])) if clear.any() else 0.0
    reach = lobe + 2 + 4 * NOISE_BINS

    def noise_at(c: float) -> float:
        """The noise's mean power in one bin near c: one block's bins of noise are exponential in power, whose median
        is ln 2 of the mean (a textbook result)."""
        a, b = max(0, int(c) - reach), min(len(pw), int(c) + reach + 1)
        near = pw[a:b][clear[a:b]]
        return (float(np.median(near)) if len(near) else floor) / math.log(2.0)

    def level(c: float) -> float:
        return float(pw[min(max(int(round(c)), 0), top)])

    harms = [h * step for h in range(1, HARMONICS + 1) if h * step + lobe + 2 < top]
    for key, o in cand.items():
        c = places[key]
        if c > top + lobe:
            continue
        p = level(c)
        if p < noise_at(c) * 10.0 ** (SHARED_MIN_OVER_NOISE_DB / 10.0):
            continue
        if harms:
            near = min(harms, key=lambda a: abs(a - c))
            if p < level(near) * 10.0 ** (-SHARED_UNDER_DB / 10.0):
                continue
        out[key] = o
    return sorted(out.values())


def _compare_tone(part: Part, ch: str, f: float, x: np.ndarray, fs: int, noise_v) -> Dict[str, Any]:
    """One tone on one channel: its harmonics by both methods, line by line, and the verdict. Every harmonic the
    resampling method lists (below the grid's half rate) and turnback reads is required: one it lacks leaves the tone
    "cannot tell", and one it holds at a level of zero while the turned-back sum puts it METHODS_MIN_OVER_NOISE_DB or
    more over the noise in its lobe (or the other way about) is a disagreement [design 8.6, Decision 16]."""
    lfs = part.split.lines.get(ch, [])
    by_h: Dict[int, Any] = {}
    for lf in lfs:
        r = float(lf.line.freq) / f
        h = int(round(r))
        if 1 <= h <= HARMONICS and abs(float(lf.line.freq) - h * f) <= SAME_HZ and h not in by_h:
            by_h[h] = lf
    planned = _planned(part)
    # every other line the signal may hold (the other tone, its harmonics, the products, the images) that could move a
    # harmonic, from the frequencies sent and the raw capture: one whose lobe overlaps a harmonic's makes that
    # harmonic shared (_others)
    others = _others(x, fs, f, planned, _sent_tones(part, ch))
    out: Dict[str, Any] = {"toneHz": f, "lines": [], "word": "cannot tell", "why": "", "turnback": None,
                           "read": False, "missing": [], "oneSided": [], "pastTurnback": []}
    fund = by_h.get(1)
    if fund is None or not fund.amp_v > 0:
        out["why"] = f"the resampling method fitted no tone at {_W.num(f, 'Hz')}"
        out["code"] = "no-tone-found"
        return out
    try:
        tb = turnback(x, fs, f, HARMONICS, window=WINDOW_DEFAULT, others=others)
    except (Refused, ValueError) as e:
        out["why"] = f"the blocks could not be turned back: {getattr(e, 'words', None) or e}"
        out["code"] = "unreadable"
        return out
    out["read"] = True
    out["turnback"] = {k: tb[k] for k in ("blocks", "window", "blockFrames", "hop", "overlap", "f0Hz", "ratio",
                                          "referenceHarmonics", "notes")}
    tb_by_h = {ln["h"]: ln for ln in tb["lines"]}
    worst = None
    compared = 0
    for h in range(2, HARMONICS + 1):
        lf, tl = by_h.get(h), tb_by_h.get(h)
        if tl is None:
            if lf is not None:
                # a line the resampling method holds where the turned-back method reads nothing (its lobe would reach
                # half the capture rate): not compared, and named so, never dropped without a word
                out["pastTurnback"].append(h)
                out["lines"].append({"h": h, "hz": h * f, "resamplingDbc": _db_ratio(lf.amp_v, fund.amp_v),
                                     "turnbackDbc": None, "diffDb": None, "overNoiseDb": None,
                                     "resamplingOverNoiseDb": _db_ratio(lf.amp_v, noise_v(h * f)),
                                     "resamplingOverLobeNoiseDb": None, "lossDb": None, "shared": False,
                                     "mayIncludeMains": bool(lf.may_include_mains), "compared": False,
                                     "why": f"{TURNBACK} does not read it: its lobe would reach half the capture "
                                            "rate"})
            continue
        if lf is None:
            # a harmonic the resampling method lists but holds no line for is evidence missing, unless another line
            # shares its lobe (then it would not be compared anyway)
            if not tl["shared"] and any(abs(o - h * f) <= SAME_HZ for o in planned):
                out["missing"].append(h)
                out["lines"].append({"h": h, "hz": h * f, "resamplingDbc": None, "turnbackDbc": tl["dbc"],
                                     "diffDb": None, "overNoiseDb": tl["overNoiseDb"], "resamplingOverNoiseDb": None,
                                     "resamplingOverLobeNoiseDb": None, "lossDb": tl["lossDb"], "shared": False,
                                     "mayIncludeMains": False, "compared": False,
                                     "why": "the resampling method holds no line there"})
            continue
        rs_dbc = _db_ratio(lf.amp_v, fund.amp_v)
        rs_over = _db_ratio(lf.amp_v, noise_v(h * f))
        # the resampling method's level against the noise in the turned-back lobe: a line it puts well over that
        # noise must show in the turned-back sum too, so the turned-back level then bounds it from above
        rs_over_lobe = rs_dbc - tl["lobeNoiseDbc"] if math.isfinite(tl["lobeNoiseDbc"]) else math.inf
        row = {"h": h, "hz": h * f, "resamplingDbc": rs_dbc, "turnbackDbc": tl["dbc"],
               "diffDb": tl["dbc"] - rs_dbc if math.isfinite(tl["dbc"]) and math.isfinite(rs_dbc) else None,
               "overNoiseDb": tl["overNoiseDb"], "resamplingOverNoiseDb": rs_over,
               "resamplingOverLobeNoiseDb": rs_over_lobe, "lossDb": tl["lossDb"],
               "shared": tl["shared"], "mayIncludeMains": bool(lf.may_include_mains), "compared": False}
        if tl["shared"]:
            row["why"] = "another line of the signal lies in its lobe"
        elif max(tl["overNoiseDb"], rs_over_lobe) < METHODS_MIN_OVER_NOISE_DB:
            # the lobe is the turned-back sum's [design 8.6], and the line is compared when either method puts it that
            # far over its noise; the resampling side's own noise is kept for the record only, since a resampling gone
            # wrong raises its own remainder and would hide the very disagreement looked for
            row["why"] = f"under {_W.db(METHODS_MIN_OVER_NOISE_DB)} over the noise in its lobe by either method"
        elif row["diffDb"] is None:
            zero_rs = lf.amp_v == 0.0 and math.isfinite(tl["dbc"]) and tl["overNoiseDb"] >= METHODS_MIN_OVER_NOISE_DB
            zero_tb = tl["dbc"] == -math.inf and math.isfinite(rs_dbc) and rs_over_lobe >= METHODS_MIN_OVER_NOISE_DB
            if zero_rs or zero_tb:
                # found plainly by one method and at a level of zero by the other: a disagreement with no number
                row["why"] = "found by one method only"
                out["oneSided"].append(row)
            else:
                row["why"] = "a level that is not a number"
                out["missing"].append(h)
        else:
            row["compared"] = True
            compared += 1
            if worst is None or abs(row["diffDb"]) > abs(worst["diffDb"]):
                worst = row
        out["lines"].append(row)
    out["compared"] = compared
    out["worst"] = worst
    if (worst is not None and abs(worst["diffDb"]) > METHODS_TOL_DB) or out["oneSided"]:
        out["word"] = "failed"
        out["code"] = "disagree"
    elif out["missing"]:
        out["code"] = "one-method-only"
        hs = ", ".join(str(h) for h in out["missing"])
        out["why"] = (f"harmonic{'s' if len(out['missing']) > 1 else ''} {hs} read by {TURNBACK} but with no level "
                      f"from {RESAMPLING} to hold against it")
    elif compared:
        out["word"] = "confirmed"
    else:
        out["why"] = f"no harmonic stands {_W.db(METHODS_MIN_OVER_NOISE_DB)} or more over the noise in its lobe"
        out["code"] = "under-noise"
    return out


def _tone_words(ch: str, c: Dict[str, Any]) -> str:
    tone = _W.num(c["toneHz"], "Hz")
    past = c.get("pastTurnback") or []
    beyond = ("" if not past else
              f" Harmonic{'s' if len(past) > 1 else ''} {', '.join(str(h) for h in past)} "
              f"{'lie' if len(past) > 1 else 'lies'} too near half the capture rate for {TURNBACK} to read, and "
              f"{'were' if len(past) > 1 else 'was'} not compared.")
    if c["word"] == "cannot tell":
        return f"{ch}, {tone}: cannot tell ({c['why']}).{beyond}"
    w = c["worst"]
    weak = sum(1 for r in c["lines"] if not r["compared"] and not any(r is s for s in c.get("oneSided", ()))
               and r["h"] not in past)
    tail = ("" if not weak else " 1 other harmonic was too weak or shared to compare." if weak == 1 else
            f" {weak} other harmonics were too weak or shared to compare.") + beyond
    if c["word"] == "failed":
        said = []
        if w is not None and abs(w["diffDb"]) > METHODS_TOL_DB:
            said.append(f"harmonic {w['h']} reads {_W.db(w['resamplingDbc'], 'dBc')} by {RESAMPLING} and "
                        f"{_W.db(w['turnbackDbc'], 'dBc')} by {TURNBACK}, {_W.db(abs(w['diffDb']))} apart, beyond the "
                        f"{_W.db(METHODS_TOL_DB)} within which the two must agree (Decision 16)")
        for r in c.get("oneSided", ()):
            found, zero = (TURNBACK, RESAMPLING) if math.isfinite(r["turnbackDbc"]) else (RESAMPLING, TURNBACK)
            level = r["turnbackDbc"] if found == TURNBACK else r["resamplingDbc"]
            said.append(f"harmonic {r['h']} reads {_W.db(level, 'dBc')} by {found} and a level of zero by {zero}, "
                        f"where the two must agree within {_W.db(METHODS_TOL_DB)} (Decision 16)")
        return f"{ch}, {tone}: " + "; ".join(said) + f".{tail}"
    hs = [str(r["h"]) for r in c["lines"] if r["compared"]]
    which = f"harmonic {hs[0]}" if len(hs) == 1 else "harmonics " + ", ".join(hs)
    return (f"{ch}, {tone}: {which} agree within {_W.db(METHODS_TOL_DB)}; the largest difference is "
            f"{_W.db(w['diffDb'], signed=True)} on harmonic {w['h']} ({_W.db(w['resamplingDbc'], 'dBc')} by "
            f"resampling).{tail}")


def _part_result(name: str, part: Part, res: Result) -> Dict[str, Any]:
    """K5's comparison for one part: its check, a reading per channel, the two methods' traces."""
    chans = [ch for ch in ("L", "R") if _sent_tones(part, ch)]
    label = f"Two two-clock methods, largest difference ({name})"
    key = f"methodsDiff:{name}"
    if part.grid is None or part.split is None or part.split.method != "lines":
        why = grid_why(part)
        reason = f"{NOT_ANALYSED}: {why}" if why else NOT_ANALYSED
        code = "not-on-grid" if part.grid is None else "no-split"
        if part.split is not None and part.split.method != "lines":
            reason = "the resampling method read this signal by averaging its periods, not as lines"
            code = "averaged"
        res.checks.append(PathCheck(f"{CHECK_NAME}: {name}", "cannot tell", reason[:1].upper() + reason[1:] + ".").why(code))
        for ch in chans:
            res.readings.append(dash(key, label, "dB", reason, channel=ch))
        return {"word": "cannot tell", "why": reason}
    rec: Dict[str, Any] = {}
    words: List[str] = []
    verdicts: List[str] = []
    unread = 0
    incomplete = 0
    for ch in chans:
        x, fs = _record_span(part, ch)
        noise_v = _resampling_noise(part, ch)
        tones = [_compare_tone(part, ch, f, x, fs, noise_v) for f in _own_tones(part, ch)]
        rec[ch] = tones
        best = None
        for c in tones:
            verdicts.append(c["word"])
            unread += 0 if c["read"] else 1
            incomplete += 1 if c.get("missing") else 0
            words.append(_tone_words(ch, c))
            w = c.get("worst")
            if w is not None and (best is None or abs(w["diffDb"]) > abs(best["diffDb"])):
                best = w
        one_sided = [r for c in tones for r in c.get("oneSided", ())]
        if one_sided:
            # the largest difference is not a number when one method finds a line the other puts at zero
            res.readings.append(dash(key, label, "dB", f"harmonic {one_sided[0]['h']} is found by one method and at a "
                                                       "level of zero by the other", channel=ch))
        elif best is None:
            why = "; ".join(c["why"] for c in tones if c["why"]) or "no harmonic could be compared"
            res.readings.append(dash(key, label, "dB", why, channel=ch))
        elif any(not c["read"] or c.get("missing") for c in tones):
            # a tone not read, or a harmonic one method gives no level for, leaves the largest difference unknown: the
            # difference on the harmonics that were compared is not it
            gaps = [f"{_W.num(c['toneHz'], 'Hz')}: {c['why']}" if not c["read"] else
                    f"harmonic{'s' if len(c['missing']) > 1 else ''} {', '.join(str(h) for h in c['missing'])} of "
                    f"{_W.num(c['toneHz'], 'Hz')} read by {TURNBACK} with no level from {RESAMPLING}"
                    for c in tones if not c["read"] or c.get("missing")]
            res.readings.append(dash(key, label, "dB", "not known, since " + "; ".join(gaps), channel=ch))
        else:
            res.readings.append(Reading(key=key, label=label, value=float(best["diffDb"]), unit="dB", channel=ch,
                                        notes=(f"harmonic {best['h']}, {TURNBACK} less {RESAMPLING}",
                                               f"window {WINDOW_DEFAULT}, tolerance {_W.db(METHODS_TOL_DB)}")))
        for c in tones:
            rows = c["lines"]
            if not rows:
                continue
            xs = [float(r["hz"]) for r in rows]
            tag = f"{name}:{ch}:{_W.num(c['toneHz'])}"
            res.series.append(Series(key=f"methods:{tag}:resampling", label=f"{name} {ch}: {RESAMPLING}", view=VIEW,
                                     x=xs, y=[_finite(r["resamplingDbc"]) for r in rows], x_unit="Hz", y_unit="dBc",
                                     channel=ch, kind="points", role="measured"))
            res.series.append(Series(key=f"methods:{tag}:turnback", label=f"{name} {ch}: {TURNBACK}", view=VIEW,
                                     x=list(xs), y=[_finite(r["turnbackDbc"]) for r in rows], x_unit="Hz",
                                     y_unit="dBc", channel=ch, kind="points", role="reference"))
    # confirmed only when every tone was read by both methods: a tone that could not be read, or a harmonic one
    # method gives no level for, leaves part of the signal unchecked, so the part says cannot tell (each tone's words
    # say which)
    word = "failed" if "failed" in verdicts else \
        "confirmed" if "confirmed" in verdicts and not unread and not incomplete else "cannot tell"
    figures = {"tolDb": METHODS_TOL_DB, "minOverNoiseDb": METHODS_MIN_OVER_NOISE_DB}
    worst_all = [c["worst"]["diffDb"] for ts in rec.values() for c in ts if c.get("worst")]
    # the part's largest difference is a figure only when every tone was read and every harmonic required has a level
    # from both methods; otherwise the largest difference is not known, and no figure is given
    known = all(c["read"] and not c.get("missing") and not c.get("oneSided") for ts in rec.values() for c in ts)
    if worst_all and known:
        figures["largestDiffDb"] = max(worst_all, key=abs)
    members = [(f"{ch}|{_W.num(c['toneHz'], 'Hz')}", c["word"], c.get("code")) for ch, ts in rec.items() for c in ts]
    if word == "cannot tell" and not members:
        members.append(("LR", "cannot tell", "no-tone-sent"))            # no tone of its own sent on either channel
    res.checks.append(PathCheck(f"{CHECK_NAME}: {name}", word, " ".join(words), figures).why(*_M_why(word, members)))
    return {"word": word, "channels": rec}


def k5_methods(inp: MeasInput) -> Result:
    """Check K5 for tones and tone pairs [design 10.4, 8.6, Decision 16]: every part with a tone read by both two-clock
    methods, the resampling method's lines (Part.split [design 8.2, 8.3]) against the blocks turned back by their own
    fundamental on the raw capture (turnback). A harmonic is compared when either method puts it
    METHODS_MIN_OVER_NOISE_DB or more over the noise in its turned-back lobe and no other line of the signal shares
    that lobe (which other lines there are is decided from the frequencies sent and the raw capture, _others). Each
    part's check is "confirmed" when every harmonic compared agrees within METHODS_TOL_DB, every tone was read and
    every harmonic the resampling method lists has a level from it, "failed" when one does not agree (the disagreement
    is reported with both levels) or one method puts at zero a line the other finds plainly, and "cannot tell" when no
    harmonic is strong enough, a listed harmonic has no level, or a tone or the part could not be read. The
    resampling method's figure is the one reported elsewhere [design Decision 16]; this procedure reports only the
    comparison. A multitone is not read: what lies between its tones is its reading [design X17]; nor are three tones."""
    res = Result(procedure="turnback.k5_methods")
    parts: Dict[str, Any] = {}
    skipped: List[str] = []
    for name, part in inp.parts.items():
        if not any(_sent_tones(part, ch) for ch in ("L", "R")):
            continue
        if getattr(part.spec, "kind", "") in SKIPPED_KINDS:
            skipped.append(name)
            continue
        parts[name] = _part_result(name, part, res)
    res.record = {"methods": {"tolDb": METHODS_TOL_DB, "minOverNoiseDb": METHODS_MIN_OVER_NOISE_DB,
                              "window": WINDOW_DEFAULT, "parts": parts, "skipped": skipped}}
    if not parts:
        res.readings.append(dash("methodsDiff", "Two two-clock methods, largest difference", "dB", NO_TONE))
        res.summary = f"Two two-clock methods: {NO_TONE}."
        return res
    words = {n: p["word"] for n, p in parts.items()}
    failed = [n for n, w in words.items() if w == "failed"]
    agreed = [n for n, w in words.items() if w == "confirmed"]
    if failed:
        res.summary = (f"The two two-clock methods disagree beyond {_W.db(METHODS_TOL_DB)} on "
                       f"{', '.join(failed)} (Decision 16).")
    elif agreed:
        res.summary = (f"The two two-clock methods agree within {_W.db(METHODS_TOL_DB)} on {', '.join(agreed)}" +
                       (f"; cannot tell on {', '.join(n for n in words if n not in agreed)}." if len(agreed) <
                        len(words) else "."))
    else:
        res.summary = (f"The two two-clock methods: cannot tell on {', '.join(words)}; each part's check says why "
                       "(no harmonic strong enough, a harmonic with no level from the resampling method, or a tone "
                       "that could not be read).")
    return res
