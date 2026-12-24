"""The coherent part and the remainder [design 8.3, 7.3], period averages and band sums.

The split is the program's own method [design 8.3]. Its parts are textbook or standard: on whole periods every line sits
on a bin and the exact DFT is the least-squares fit (synchronous analysis, as AES17 describes it [AES17 A.2, B.2]);
averaging over periods is synchronous averaging [Dunn AN-5 p. 80; AP 2700 p. 277]; a band sum is a frequency-domain
filter fixed in hertz [AES17 5.2.10, B.5.1].

On the DAC's grid (dac.clock.resample) a record of whole signal periods puts every line the DAC made on a bin: one
clock ratio moves all of them. It moves nothing else. Mains hum, noise at the USB frame rates (on a third clock) and
the analyzer's own lines stay where they were, between bins. So a record is split in two:

- **Tones, pairs and multitones** ("lines"): the coherent part is a list of lines, each fitted as a sinusoid at its
  known frequency. For a tone or a pair the list is every tone, its harmonics, the sums and differences of a pair to a
  stated order, and the images of all of those about the DAC's rate and its multiples (line_list). For a multitone, the
  tones alone: what lies between them is the reading [design 10.2 X17]. On the grid the lines are on bins, so the fit is
  the exact DFT at those bins, which is the least-squares fit and is orthogonal line by line, with strong unlisted lines
  between bins (hum) fitted jointly so their skirts are not read as the list's; lines off the bins fall back to a joint
  least-squares fit. A line within the fit's resolution of any mains multiple or a USB frame rate is marked "may include
  mains" (mains_marks): what is fitted there may hold some hum. Mains multiples are never on the list; they stay in the
  remainder by definition.
- **Signals with no line list** (noise, low-level waveforms, impulses) ("period-average"): the coherent part is the
  average over the signal's periods, less any of its bins near the mains (mains_clear_average), tiled back over
  the record. A bin holding a line the signal sends is never given back (signal_bins): its fit is marked "may
  include mains" instead, so a 1 kHz low-level tone on a USB frame rate stays in the coherent part.

The remainder is the record less the coherent part. The coherent part is read without a window, the remainder through
one, and a band sum is the sum of both (band_sum). Noise is never read from a vector average: averaging periods keeps
what is locked to the signal and lowers everything else [design 7.3; Dunn AN-5 p. 80], so band_sum reads the remainder
as a power average of windowed blocks (dac.spectra.power_average) and adds the coherent part to it.

Nothing here resamples: it works on GridRecord objects as dac.clock.resample makes them.
"""
from __future__ import annotations

import functools
import math
from dataclasses import replace
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from dac import filters as _F
from dac import spectra as _S
from dac import text as _W
from dac import thresholds as _T
from dac.model import ClockFit, GridRecord, Line, LineFit, Split

MAINS_HZ = _T.MAINS_HZ
MAINS_ORDERS = _T.MAINS_ORDERS
USB_FRAME_HZ = _T.USB_FRAME_HZ

METHODS = ("lines", "period-average")

# [design 8.3]: the kinds whose coherent part is a list of lines: tones (with the pilot, the rate check, the
# modulation-noise tone, the known-distortion tone and the two-tone polarity signal, each a tone or two), pairs and
# multitones. The digital zero is here too, with an empty list: it sends nothing to fit, and its 1 s period is not
# mains-clear, so a period average would keep 50 Hz hum (50 whole cycles a period) in its coherent part; hum belongs in
# the remainder. The dithered 1 LSB tone, the J-test and its control are tones too ([design 5.1]: "a 997 Hz tone can't
# obey this ... which is why tones are not read that way"): their periods (a second; 192 samples, a bin every 250 Hz)
# put mains multiples on their own bins, so a period average would keep hum in the coherent part. They are fitted as
# lines, the J-test's square-wave lines with them (its list as sent is exact, from its codes). Every other kind (noise,
# low-level waveforms, impulses, bursts, the other codes-defined signals) is split by its period average.
LINE_KINDS = frozenset({"sine", "pilot", "sigmod", "ratecheck", "known-distortion", "polarity-two-tone", "pair",
                        "three-tone", "multitone", "zero", "lowlevel-dithered", "jtest", "jtest-control"})

# [design 5.1]: a period read by averaging keeps that section's list (mains to MAINS_ORDERS, the USB frame rates) more
# than this many bins of the averaged record from its own bins (dac.grid.mains_clear's default). In a period average, a
# bin of the period nearer than that to one of them is given back to the remainder, so hum never averages into the
# coherent part even when a period is not clear (a signal forced to this method, a record shorter than planned). Bound
# to the thresholds' own object.
MAINS_CLEAR_BINS = _T.MAINS_CLEAR_BINS

# A line counts as on a bin of the record when its frequency times the record's length over the rate is within this
# many bins of a whole number. On the grid the error is rounding in the frequency's last place (under 1e-9 bins).
ON_BIN_TOL = 1e-6

# Two lines of a list are one line when their frequencies agree to this many hertz (a harmonic and an image computed
# two ways differ in the last place only).
SAME_LINE_HZ = 1e-6

# The joint least-squares fallback accumulates its normal equations this many samples at a time, so a long record
# never needs the whole design matrix in memory.
LSQ_CHUNK = 1 << 16

# band_sum reads the remainder as a power average of windowed blocks. Their length, unless given: the largest power of
# two that leaves REMAINDER_MIN_BLOCKS block lengths in the record (so the average has several blocks to it), but no
# finer than REMAINDER_FINEST_HZ a bin (finer gains nothing for a band sum: the lines are out of the remainder, and
# bands are fixed in hertz). 1.4 s at 192 kHz: 65536 samples, 2.93 Hz bins, 7 blocks at Hann's 50 % overlap.
REMAINDER_MIN_BLOCKS = 4
REMAINDER_FINEST_HZ = 0.5
LOBE_EXCESS_SHARE = 2e-4   # what the window's lobe adds to a weighted low-pass sum (_lobe_excess) is taken off where it
                           # is more than this share of the sum (0.001 dB); under it, with noise alone there, the
                           # reading is left as summed. The program's own choice


def method_for(kind: Optional[str]) -> str:
    """The way a signal of this kind is split [design 8.3]: "lines" or "period-average"."""
    return "lines" if kind in LINE_KINDS else "period-average"


# ---- the line list -----------------------------------------------------------------------------------------------------

def _key(f: float) -> int:
    return int(round(float(f) / SAME_LINE_HZ))


def _period_of(line: Line, rate: int) -> int:
    """The signal's period in DAC frames that the line's cycles count in (0 when the line has no cycle count)."""
    if line.cycles <= 0 or line.freq <= 0:
        return 0
    return int(round(line.cycles * rate / line.freq))


def line_list(sent_lines: Sequence[Line], rate: int, fs_grid: int, *, harmonics: int = 10, imd_order: int = 3,
              images: bool = True, top_hz: Optional[float] = None, multitone: Optional[bool] = None) -> List[Line]:
    """The lines a DAC playing these lines may put out, each channel's in turn [design 8.3]. The list is the program's
    own; its members are the textbook products of a nonlinearity and a sampled system's images.

    For each channel: its own lines as sent; each tone's harmonics 2 to `harmonics` (role "harmonic", order h); for
    two tones (a pair) their sums and differences m f1 + n f2 with m and n not zero and |m| + |n| up to `imd_order`
    (role "imd", order |m| + |n|); and with `images`, the images of all of those about the DAC's rate and its multiples,
    |j rate - f| and j rate + f (role "image", order j), taken from every harmonic and product, those above top_hz
    included, so that what folds into band is listed. For a multitone (more than two tones on a channel, or
    `multitone` True) the lines as sent alone, since what lies between them is the reading [design X17].

    Only lines above 0 Hz and below top_hz are listed, and never at or above half the grid's rate (top_hz None: half
    the grid's rate). Lines that fall on one frequency are listed once, the first kept in the order above (a tone
    before a harmonic before a product before an image). Derived lines carry amp 0 and phase 0 (nothing was sent
    there); their cycles count in the signal's period, as the sent lines' do (0 where that is not known)."""
    if rate <= 0 or fs_grid <= 0:
        raise ValueError("line_list needs a DAC rate and a grid rate above 0")
    if harmonics < 1 or imd_order < 1:
        raise ValueError("harmonics and imd_order count from 1")
    top = fs_grid / 2.0 if top_hz is None else min(float(top_hz), fs_grid / 2.0)

    def keep(f: float) -> bool:
        return 0.0 < f < top

    channels: List[str] = []
    for ln in sent_lines:
        if ln.channel not in channels:
            channels.append(ln.channel)

    out: List[Line] = []
    for ch in channels:
        own = [ln for ln in sent_lines if ln.channel == ch]
        tones = []
        seen_tones = set()
        for ln in own:
            if ln.role == "tone" and _key(ln.freq) not in seen_tones:
                seen_tones.add(_key(ln.freq))
                tones.append(ln)
        multi = (len(tones) > 2) if multitone is None else bool(multitone)

        listed: List[Line] = []
        seen = set()

        def add(ln: Line) -> None:
            k = _key(ln.freq)
            if keep(ln.freq) and k not in seen:
                seen.add(k)
                listed.append(ln)

        # Everything the DAC may make before its images, above top or not: a harmonic or a product above the top
        # still has images in band (the third harmonic of 20 kHz, 60 kHz, has one at 12 kHz about 48 kHz).
        base: List[Line] = []
        base_seen = set()

        def made(ln: Line) -> None:
            k = _key(ln.freq)
            if ln.freq > 0.0 and k not in base_seen:
                base_seen.add(k)
                base.append(ln)
            add(ln)

        for ln in own:
            made(ln)
        if not multi:
            for t in tones:
                for h in range(2, harmonics + 1):
                    made(Line(freq=h * t.freq, cycles=h * t.cycles, amp=0.0, phase=0.0, channel=ch,
                              role="harmonic", order=h))
            for i in range(len(tones)):
                for j in range(i + 1, len(tones)):
                    for ln in _products(tones[i], tones[j], imd_order, ch):
                        made(ln)
            if images:
                for ln in base:
                    for im in _images(ln, rate, top, ch):
                        add(im)
        out.extend(listed)
    return out


def _products(a: Line, b: Line, order: int, ch: str) -> Iterable[Line]:
    """The sums and differences m fa + n fb of two tones, m and n not zero, |m| + |n| up to `order`, lowest order
    first, each at a positive frequency once."""
    for o in range(2, order + 1):
        for m in range(-(o - 1), o):
            if m == 0:
                continue
            for n in (o - abs(m), -(o - abs(m))):
                f = m * a.freq + n * b.freq
                if f <= 0:
                    continue          # its mirror (-m, -n) is the positive one
                cyc = m * a.cycles + n * b.cycles if (a.cycles > 0 and b.cycles > 0) else 0
                yield Line(freq=f, cycles=max(int(cyc), 0), amp=0.0, phase=0.0, channel=ch, role="imd", order=o)


def _images(ln: Line, rate: int, top: float, ch: str) -> Iterable[Line]:
    """A line's images about the DAC's rate and its multiples, |j rate - f| and j rate + f, below `top`. A line above
    j rate folds back: j rate - f below zero is the line f - j rate (12 kHz for 60 kHz about 48 kHz)."""
    per = _period_of(ln, rate)
    j = 1
    while j * rate - ln.freq < top:
        for sign in (-1, 1):
            f = abs(j * rate + sign * ln.freq)
            if 0.0 < f < top:
                cyc = abs(j * per + sign * ln.cycles) if per > 0 else 0
                yield Line(freq=f, cycles=int(cyc), amp=0.0, phase=0.0, channel=ch, role="image", order=j)
        j += 1


# ---- fitting lines -----------------------------------------------------------------------------------------------------

def _bins(freqs: np.ndarray, fs_grid: float, n: int) -> Tuple[np.ndarray, np.ndarray]:
    """Each frequency's position in bins of an n-sample record, and whether it is on a bin (strictly between DC and
    half the rate)."""
    k = freqs * n / float(fs_grid)
    kr = np.round(k)
    on = (np.abs(k - kr) <= ON_BIN_TOL) & (kr >= 1) & (kr < n / 2.0)
    return kr.astype(np.int64), on


def fit_lines(x: np.ndarray, fs_grid: int, lines: Sequence[Line], *, skirt: bool = True) -> List[LineFit]:
    """Each line fitted as a sinusoid at its known frequency: peak volts and cosine phase at grid sample 0, so that
    the line is amp_v cos(2 pi f n / fs_grid + phase). On the grid a record of whole periods puts every line on a bin,
    and the least-squares fit is then the exact DFT at those bins (the lines are orthogonal; each is fitted alone: a
    textbook property of the DFT on whole periods [AES17 A.2]).
    With `skirt` (the default), strong lines that are not on the list and lie between bins (hum, USB frame noise)
    are found in the windowed remainder and fitted jointly with the list, so that their skirts are not read as the
    list's lines; they are not returned (they stay in the remainder). When any line is off the bins the fit is a
    joint least-squares fit of all of them. Lines that are one frequency get the same fit. Lines at or below 0 Hz, or
    at or above half the grid's rate, are a ValueError."""
    x = np.asarray(x, dtype=float)
    if x.ndim != 1 or len(x) < 2:
        raise ValueError("fit_lines reads one channel: a 1-D record of 2 samples or more")
    if not lines:
        return []
    n = len(x)
    freqs = np.array([float(ln.freq) for ln in lines])
    bad = (freqs <= 0) | (freqs >= fs_grid / 2.0)
    if np.any(bad):
        f = float(freqs[np.argmax(bad)])
        raise ValueError(f"a line at {_W.num(f, 'Hz')} is outside 0 Hz to half the grid's rate")
    kb, on = _bins(freqs, fs_grid, n)
    if np.all(on):
        X = np.fft.rfft(x)
        if skirt:
            X = _without_skirts(x, X, fs_grid, np.unique(kb))
        amps = 2.0 * np.abs(X[kb]) / n
        phases = np.angle(X[kb])
    else:
        amps, phases = _lsq(x, fs_grid, freqs)
    return [LineFit(line=ln, amp_v=float(a), phase=float(p)) for ln, a, p in zip(lines, amps, phases)]


# ---- the skirts of lines between bins ----------------------------------------------------------------------------------
#
# Read without a window, a line between bins (mains hum, USB frame noise, the analyzer's own lines: none moved by the
# DAC's clock) spreads along a slow skirt, falling only as 1 / distance, and adds to every bin the list is read at
# ([design 8.3]; 1 mV of hum half a bin off moves a harmonic at -120 dBc of a 997 Hz tone by 2.5 dB). So the on-bin fit
# finds the strong lines that are not on the list in the windowed remainder and fits them jointly with the list: each as
# a sinusoid at its estimated frequency plus the same times time from the record's middle (which takes up the error of
# the estimate, and a slow drift, to first order). They are fitted only to be kept out of the list's bins: they stay in
# the remainder. The program's own method [design 8.3]; the figures below are its own choices.
SKIRT_WINDOW = "blackmanharris"   # sidelobes at -92 dB [Heinzel 2002, C.6]: a peak is found apart from its neighbours'
                                  # skirts
SKIRT_PROMINENCE_DB = 20.0        # a peak this far over the local median of the windowed power is a line, not noise
SKIRT_FLOOR_BINS = 512            # the local median is taken over this many bins
SKIRT_REL_FLOOR = 1e-9            # nothing under this fraction of the record's largest sample (-180 dB) is a line
SKIRT_EXCLUDE_BINS = 3            # a peak this close to a listed line is not fitted apart from it (it is marked)
SKIRT_SEPARATION_BINS = 8         # peaks closer than this to a stronger one are its lobe or sidelobes
SKIRT_TERMS_MAX = 16              # the strongest this many are fitted
SKIRT_PASSES = 3                  # alternating passes of the joint fit; each cuts the coupling's error by its square


def _skirt_peaks(r: np.ndarray, fs: float, list_bins: np.ndarray) -> np.ndarray:
    """The frequencies of the strong lines in r (the record less the listed lines), strongest first."""
    n = len(r)
    if n < 64:
        return np.zeros(0)
    w = _S.window(SKIRT_WINDOW, n)
    Y = np.fft.rfft(w * (r - float(np.mean(r))))
    p = np.abs(Y) ** 2
    m = len(p)
    seg = min(SKIRT_FLOOR_BINS, m)
    nseg = -(-m // seg)
    padded = np.concatenate([p, np.full(nseg * seg - m, np.nan)]).reshape(nseg, seg)
    floor = np.repeat(np.nanmedian(padded, axis=1), seg)[:m]
    amp_min = (SKIRT_REL_FLOOR * float(np.max(np.abs(r)) or 0.0) * float(np.sum(w)) / 2.0) ** 2
    k = np.arange(2, m - 1)
    pk = p[k]
    cand = k[(pk > p[k - 1]) & (pk >= p[k + 1]) & (pk > floor[k] * 10.0 ** (SKIRT_PROMINENCE_DB / 10.0))
             & (pk > amp_min)]
    if cand.size and list_bins.size:
        lb = np.sort(list_bins)
        i = np.searchsorted(lb, cand)
        d = np.minimum(np.abs(cand - lb[np.minimum(i, len(lb) - 1)]), np.abs(cand - lb[np.maximum(i - 1, 0)]))
        cand = cand[d > SKIRT_EXCLUDE_BINS]
    cand = cand[np.argsort(-p[cand], kind="stable")]
    got: List[float] = []
    taken: List[int] = []
    for c in cand:
        if len(got) >= SKIRT_TERMS_MAX:
            break
        if any(abs(int(c) - t) < SKIRT_SEPARATION_BINS for t in taken):
            continue
        # the peak placed between bins by a parabola through the log of three powers (a textbook interpolation)
        lo, mid, hi = np.log(np.maximum(p[c - 1: c + 2], 1e-300))
        den = lo - 2.0 * mid + hi
        delta = 0.5 * (lo - hi) / den if den < 0 else 0.0
        taken.append(int(c))
        got.append((c + float(np.clip(delta, -0.5, 0.5))) * fs / n)
    return np.array(got)


def _skirt_columns(f: np.ndarray, fs: float, idx: np.ndarray, n: int) -> np.ndarray:
    # with a constant last: a line between bins has a mean over the record, so without one the record's DC would be
    # fitted as the line and its leakage read at the list's bins [design 8.3]
    th = _cycles_at(f, fs, idx)
    tau = ((idx - (n - 1) / 2.0) / n)[:, None]
    c, s = np.cos(th), np.sin(th)
    return np.concatenate([c, s, tau * c, tau * s, np.ones((len(idx), 1))], axis=1)


def _without_skirts(x: np.ndarray, X: np.ndarray, fs: float, list_bins: np.ndarray) -> np.ndarray:
    """The record's spectrum X with the skirts of its strong unlisted lines taken out at the list's bins: a joint
    least-squares fit of the listed lines (on bins, so read from the spectrum) and the unlisted ones (columns made
    sample by sample), by alternating passes. Only the list's bins of the result are used."""
    n = len(x)
    Xr = X.copy()
    Xr[list_bins] = 0.0
    r = np.fft.irfft(Xr, n)                    # the record less the listed lines
    f = _skirt_peaks(r, fs, list_bins)
    if f.size == 0:
        return X
    m = 4 * len(f) + 1
    G = np.zeros((m, m))
    for s in range(0, n, LSQ_CHUNK):
        idx = np.arange(s, min(n, s + LSQ_CHUNK))
        A = _skirt_columns(f, fs, idx, n)
        G += A.T @ A
    Xl = X
    for _ in range(SKIRT_PASSES):
        b = np.zeros(m)
        for s in range(0, n, LSQ_CHUNK):
            idx = np.arange(s, min(n, s + LSQ_CHUNK))
            b += _skirt_columns(f, fs, idx, n).T @ r[idx]
        try:
            coef = np.linalg.solve(G, b)
        except np.linalg.LinAlgError:
            coef = np.linalg.lstsq(G, b, rcond=None)[0]
        h = np.zeros(n)
        for s in range(0, n, LSQ_CHUNK):
            idx = np.arange(s, min(n, s + LSQ_CHUNK))
            h[idx] = _skirt_columns(f, fs, idx, n) @ coef
        Xl = np.fft.rfft(x - h)                # the list's bins of this are its lines, the skirts out
        only = np.zeros_like(Xl)
        only[list_bins] = Xl[list_bins]
        r = x - np.fft.irfft(only, n)          # and the record less those lines, for the next pass
    return Xl


def _unique(freqs: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """The distinct frequencies (by SAME_LINE_HZ) and, for each given one, its index among them."""
    keys = np.round(freqs / SAME_LINE_HZ).astype(np.int64)
    uk, first, inv = np.unique(keys, return_index=True, return_inverse=True)
    return freqs[first], inv


def _cycles_at(f: np.ndarray, fs: float, idx: np.ndarray) -> np.ndarray:
    # 2 pi f n / fs, with the turns reduced first so a long record keeps its phase to the last place
    turns = np.outer(idx.astype(float), f / fs)
    return 2.0 * np.pi * (turns - np.floor(turns))


def _lsq(x: np.ndarray, fs: float, freqs: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """A joint least-squares fit of cosines and sines at the given frequencies, by normal equations built in chunks
    (the textbook least-squares sine fit at known frequencies). A constant is fitted with them and not returned: off
    the bins a sinusoid has a mean over the record, and the record's DC would otherwise be read as the lines
    [design 8.3]."""
    uf, inv = _unique(freqs)
    m = len(uf)
    G = np.zeros((2 * m + 1, 2 * m + 1))
    b = np.zeros(2 * m + 1)
    n = len(x)
    for s in range(0, n, LSQ_CHUNK):
        idx = np.arange(s, min(n, s + LSQ_CHUNK))
        th = _cycles_at(uf, fs, idx)
        A = np.concatenate([np.cos(th), np.sin(th), np.ones((len(idx), 1))], axis=1)
        G += A.T @ A
        b += A.T @ x[idx]
    sol = np.linalg.lstsq(G, b, rcond=None)[0]
    c, s_ = sol[:m], sol[m:2 * m]
    # a cos + b sin = A cos(theta + phi): a = A cos phi, b = -A sin phi
    amps = np.hypot(c, s_)
    phases = np.arctan2(-s_, c)
    return amps[inv], phases[inv]


def synthesise(fits: Sequence[LineFit], fs_grid: int, n: int) -> np.ndarray:
    """The fitted lines as a record of n samples on the grid (each frequency once). On-bin lines are placed in one
    spectrum and transformed back; any off the bins are added sample by sample."""
    out = np.zeros(int(n))
    if not fits:
        return out
    freqs = np.array([float(lf.line.freq) for lf in fits])
    uf, inv = _unique(freqs)
    first = np.full(len(uf), -1)
    for i, u in enumerate(inv):
        if first[u] < 0:
            first[u] = i
    amps = np.array([fits[i].amp_v for i in first])
    phs = np.array([fits[i].phase for i in first])
    kb, on = _bins(uf, fs_grid, n)
    if np.any(on):
        X = np.zeros(n // 2 + 1, dtype=complex)
        np.add.at(X, kb[on], amps[on] * n / 2.0 * np.exp(1j * phs[on]))
        out += np.fft.irfft(X, n)
    off = ~on
    if np.any(off):
        for s in range(0, n, LSQ_CHUNK):
            idx = np.arange(s, min(n, s + LSQ_CHUNK))
            th = _cycles_at(uf[off], fs_grid, idx)
            out[idx] += np.cos(th + phs[off][None, :]) @ amps[off]
    return out


def _grid_scale(clock: Optional[ClockFit], fs_grid: float, n: int, start_t: float) -> Tuple[float, float]:
    """The least and greatest factor that takes a frequency on the analyzer's clock to the grid's over the record:
    ds/dt of the clock fit (analyzer seconds per DAC second), at the record's two ends, since the fitted ratio changes
    linearly along it [design 8.1]. (1, 1) with no fit. The program's own use of its clock model."""
    if clock is None:
        return 1.0, 1.0
    t = np.array([float(start_t), float(start_t) + float(n) / float(fs_grid)])
    s = clock.capture_frame(t) / float(clock.fs_capture)
    q = 1.0 / (clock.a[1] + 2.0 * clock.a[2] * s)
    return float(np.min(q)), float(np.max(q))


def mains_marks(lines: Sequence[LineFit], fs_grid: int, n: int, mains=MAINS_HZ, orders: Optional[int] = None,
                usb=USB_FRAME_HZ, *, clock: Optional[ClockFit] = None, start_t: float = 0.0) -> List[LineFit]:
    """The fitted lines, each marked may_include_mains when its frequency is within the fit's resolution (one bin of the
    n-sample record, fs_grid / n) of a multiple of a mains frequency, or of a USB frame rate [design 8.3]: hum there is
    not moved by the DAC's clock and can't be told from the line. [design 8.3] marks a line near any mains multiple, so
    `orders` None (the default) counts every multiple; a number stops at that multiple ([design 5.1]'s MAINS_ORDERS is
    the limit for choosing periods, not for marks). `mains` is a frequency or several; a mark already set is kept.
    997 Hz was chosen so that none of its harmonics in band is marked (on records of 1.4 s or more: its 13th and 17th
    harmonics are 1 Hz from 12 960 Hz and 16 950 Hz).

    With `clock` (the grid's ClockFit, the grid starting at DAC time `start_t`), the mains and USB frequencies are
    taken onto the grid's clock first: one ratio moves the DAC's lines and not these [design 8.3], so on the grid each
    lies at its frequency times ds/dt, over the span the fitted drift gives along the record (_grid_scale), and a line
    within the resolution of that span is marked. The USB frame rates are on a third clock [design 8.3] that is not
    measured; they are taken as on the analyzer's."""
    if n < 1 or fs_grid <= 0:
        raise ValueError("mains_marks needs a record length and a grid rate above 0")
    ms = [float(mains)] if np.isscalar(mains) else [float(m) for m in mains]
    us = [float(usb)] if np.isscalar(usb) else [float(u) for u in usb]
    ms = [m for m in ms if m > 0.0]
    res = float(fs_grid) / float(n)
    q_lo, q_hi = _grid_scale(clock, fs_grid, n, start_t)

    def within(f: float, g: float) -> bool:
        # f within the resolution of g as it lies on the grid: g q_lo to g q_hi
        return g * q_lo - res <= f <= g * q_hi + res

    out = []
    for lf in lines:
        if not isinstance(lf, LineFit):
            raise ValueError("mains_marks marks fitted lines (LineFit)")
        f = float(lf.line.freq)
        near = any(within(f, u) for u in us)
        for m in ms:
            # the multiples whose span on the grid can reach f (the nearest, the first at least)
            for h in range(max(1, int(math.floor(f / (m * q_hi)))), max(1, int(math.ceil(f / (m * q_lo)))) + 1):
                if orders is not None:
                    h = min(h, int(orders))
                near = near or within(f, h * m)
        out.append(replace(lf, may_include_mains=bool(lf.may_include_mains or near)))
    return out


# ---- period averages ---------------------------------------------------------------------------------------------------

def period_average(x: np.ndarray, period: int) -> np.ndarray:
    """The average over the record's whole periods, one period long (along the first axis of x, so [n] or [n, ch]):
    what is locked to the period stays, and what is not falls as 10 log10(periods) in power: synchronous averaging
    [Dunn AN-5 p. 80; AP 2700 p. 277]. A tail short of a whole period is not read. Never a noise reading
    [design 7.3]."""
    x = np.asarray(x, dtype=float)
    period = int(period)
    if period < 1:
        raise ValueError("a period average needs a period of one sample or more")
    m = x.shape[0] // period
    if m < 1:
        raise ValueError(f"a record of {x.shape[0]} samples holds no whole period of {period}")
    return x[: m * period].reshape((m, period) + x.shape[1:]).mean(axis=0)


def signal_bins(lines: Sequence[Line], period: int, fs: float) -> np.ndarray:
    """The bins of a period (of `period` samples at fs) that hold a line the signal sends (amp over 0): the bins a
    period average never gives back to the remainder, whatever lies near them (the 1 kHz low-level tone sits on a USB
    frame rate) [design 8.3].

    Only the listed lines are kept. What else the codes carry on a mains or USB bin (the quantisation of an undithered
    tone or of the low-bits signal) is not listed and is given back with the hum: it is at the level of the codes' own
    quantisation, it lies only on the few bins of [design 5.1]'s list, and it is moved, not lost (a band sum adds the
    coherent part and the remainder). Taking the bins from the codes' spectrum instead would need the sent period mapped
    onto the grid's, which the line list already is."""
    period = int(period)
    fr = np.array([float(ln.freq) for ln in lines if float(ln.amp) > 0.0 and float(ln.freq) > 0.0])
    if fr.size == 0 or period < 1:
        return np.zeros(0, dtype=np.int64)
    kb, on = _bins(fr, fs, period)
    return np.unique(kb[on])


def mains_bins(period: int, fs: float, n: int, mains=MAINS_HZ, usb=USB_FRAME_HZ,
               keep: Sequence[int] = (), *, clock: Optional[ClockFit] = None, start_t: float = 0.0) -> np.ndarray:
    """The bins of a period (of `period` samples) within MAINS_CLEAR_BINS bins of an n-sample record of [design 5.1]'s
    list: the multiples of each mains frequency to MAINS_ORDERS and the USB frame rates. Empty for a period clear of
    them. The bins in `keep` (signal_bins: the signal's own lines) are never among them.

    With `clock` (the grid's ClockFit, the grid starting at DAC time `start_t`), each frequency of the list is taken
    onto the grid's clock first, over the span the fitted drift gives along the record, as mains_marks does
    (_grid_scale): the DAC's clock does not move it [design 8.3], so on the grid it lies at its frequency times ds/dt."""
    period = int(period)
    ms = [float(mains)] if np.isscalar(mains) else [float(m) for m in mains]
    us = [float(usb)] if np.isscalar(usb) else [float(u) for u in usb]
    targets = [m * h for m in ms if m > 0 for h in range(1, MAINS_ORDERS + 1)] + us
    tol = MAINS_CLEAR_BINS * float(fs) / float(n)
    q_lo, q_hi = _grid_scale(clock, fs, n, start_t)
    fk = np.arange(period // 2 + 1) * float(fs) / period
    hit = np.zeros(len(fk), dtype=bool)
    for t in targets:
        if 0.0 < t < fs / 2.0:
            hit |= (fk >= t * q_lo - tol) & (fk <= t * q_hi + tol)
    hit[0] = False
    kept = np.asarray(keep, dtype=np.int64)
    kept = kept[(kept >= 0) & (kept < len(hit))]
    hit[kept] = False
    return np.nonzero(hit)[0]


def mains_clear_average(avg: np.ndarray, fs: float, n: int, mains=MAINS_HZ, keep: Sequence[int] = (), *,
                        clock: Optional[ClockFit] = None, start_t: float = 0.0) -> np.ndarray:
    """A period average with its bins near [design 5.1]'s mains list (mains_bins, on the grid's clock with `clock`)
    taken out, so that what is there (hum, if the period was not clear of it) goes back to the remainder: [design 8.3]
    puts a mains multiple in the remainder by definition. A bin in `keep` (a line of the signal, signal_bins) stays: the
    signal is never handed to the remainder, and its line's fit is marked may_include_mains instead (mains_marks). The
    same array when nothing is taken out."""
    avg = np.asarray(avg, dtype=float)
    hit = mains_bins(len(avg), fs, n, mains=mains, keep=keep, clock=clock, start_t=start_t)
    if hit.size == 0:
        return avg
    A = np.fft.rfft(avg)
    A[hit] = 0.0
    return np.fft.irfft(A, len(avg))


def remainder_noise_factor(periods: int) -> float:
    """How far a period-average remainder's noise reads low, as a power ratio to multiply it by: periods / (periods
    - 1). Averaging P periods leaves 1/P of the noise's power in the coherent part; band_sum adds both parts, so it
    needs no correction. Only a reading of the remainder alone does. (Elementary statistics of an average, the
    program's own use of it.)"""
    p = int(periods)
    if p < 2:
        raise ValueError("a period average needs two periods or more")
    return p / (p - 1.0)


# ---- the split ---------------------------------------------------------------------------------------------------------

def _union_by_channel(lines: Sequence[Line], channels: Sequence[str]) -> Dict[str, List[Line]]:
    """Every frequency of the list on every channel: a channel's own line where it has one, else the line moved to
    that channel with amp 0 and phase 0 (nothing was sent there: what is fitted there is crosstalk, or the DAC's own)."""
    order: List[int] = []
    first: Dict[int, Line] = {}
    own: Dict[Tuple[str, int], Line] = {}
    for ln in lines:
        k = _key(ln.freq)
        if k not in first:
            first[k] = ln
            order.append(k)
        own.setdefault((ln.channel, k), ln)
    out: Dict[str, List[Line]] = {}
    for ch in channels:
        lst = []
        for k in order:
            ln = own.get((ch, k))
            lst.append(ln if ln is not None else replace(first[k], channel=ch, amp=0.0, phase=0.0))
        out[ch] = lst
    return out


def split(grid: GridRecord, sent, *, lines: Optional[Sequence[Line]] = None, method: Optional[str] = None,
          mains=MAINS_HZ) -> Split:
    """The record split into its coherent part and the remainder, each channel [design 8.3].

    method None takes the sent signal's kind (method_for): "lines" fits the line list (`lines`, or line_list of the
    sent lines at the signal's rate, a multitone's tones alone) on both channels, every frequency on each (on the
    channel that was not driven, what is fitted is crosstalk), marks lines near mains multiples and USB frame rates,
    and makes the coherent part from the fits. "period-average" takes the coherent part as the average over the
    grid's periods (grid.period samples each, two periods or more), less its bins near [design 5.1]'s mains list
    (mains_clear_average: nothing for a period chosen clear of it), tiled back over the record; its lines are the
    sent signal's own, fitted on the averaged period. A record with no period (grid.period 0) has no coherent part.
    The remainder is the record less the coherent part. `sent` is a PcmSignal, a DsdStream or None (then `lines` or
    the grid's period say what is coherent)."""
    spec = getattr(sent, "spec", None)
    kind = getattr(spec, "kind", None)
    if method is None:
        method = "lines" if (lines is not None or (kind is not None and kind in LINE_KINDS)) else "period-average"
    if method not in METHODS:
        raise ValueError(f"split method {method!r}: choose one of {', '.join(METHODS)}")
    chans = ("L", "R")
    xs = {"L": np.asarray(grid.left, dtype=float), "R": np.asarray(grid.right, dtype=float)}
    n = len(xs["L"])
    if len(xs["R"]) != n:
        raise ValueError("the grid record's channels differ in length")
    fs = int(grid.fs)
    sent_lines: Sequence[Line] = tuple(getattr(sent, "lines", ()) or ())

    fits: Dict[str, List[LineFit]] = {}
    coherent: Dict[str, np.ndarray] = {}
    if method == "lines":
        if lines is None:
            rate = int(spec.rate) if spec is not None else fs
            lines = line_list(sent_lines, rate, fs, multitone=True if kind == "multitone" else None)
        per_ch = _union_by_channel(lines, chans)
        for ch in chans:
            f = mains_marks(fit_lines(xs[ch], fs, per_ch[ch]), fs, n, mains=mains, clock=grid.fit,
                            start_t=grid.start_t)
            fits[ch] = f
            coherent[ch] = synthesise(f, fs, n)
    else:
        period = int(grid.period)
        if period <= 0:
            for ch in chans:
                fits[ch] = []
                coherent[ch] = np.zeros(n)
        else:
            if n // period < 2:
                raise ValueError(f"a period average needs two periods or more; the record holds "
                                 f"{_W.num(n / period)} of {period} samples")
            listed = [ln for ln in (lines if lines is not None else sent_lines) if 0.0 < ln.freq < fs / 2.0]
            own = _union_by_channel(listed, chans)
            for ch in chans:
                avg = period_average(xs[ch], period)
                # the bins of the lines this channel was sent stay coherent even beside a mains or USB line (a
                # 1 kHz low-level tone): what is there is marked "may include mains" by mains_marks, not handed over
                keep = signal_bins([ln for ln in listed if ln.channel == ch], period, fs)
                coherent[ch] = np.resize(mains_clear_average(avg, fs, n, mains=mains, keep=keep, clock=grid.fit,
                                                             start_t=grid.start_t), n)
                fits[ch] = (mains_marks(fit_lines(avg, fs, own[ch]), fs, n, mains=mains, clock=grid.fit,
                                        start_t=grid.start_t) if own[ch] else [])
    remainder = {ch: xs[ch] - coherent[ch] for ch in chans}
    return Split(method=method, lines=fits, coherent=coherent, remainder=remainder)


# ---- band sums ---------------------------------------------------------------------------------------------------------

@functools.lru_cache(maxsize=None)
def _overlap(window: str) -> float:
    return 0.0 if window == "rect" else _S.recommended_overlap(window)


def remainder_block(n_record: int, fs: float, lo: Optional[float] = None, window: str = "hann") -> int:
    """The block length band_sum reads the remainder with (REMAINDER_MIN_BLOCKS, REMAINDER_FINEST_HZ).

    lo: the bottom of a low-pass read flat through its ends (band_sum's lowpass): the block is then long enough that a
    line at lo keeps its whole main lobe above the DC cell, which the sum leaves out, a bin of at most
    lo / (LOBE_BINS + 0.5), fewer blocks if need be, as many samples as the record holds at most [AES17 5.2.5: flat
    within 0.1 dB from 20 Hz]. (The rule is the program's own; on a long record it changes nothing.)"""
    if n_record < 2:
        raise ValueError("a remainder of fewer than 2 samples has no spectrum")
    most = max(2, n_record // REMAINDER_MIN_BLOCKS)
    # rounded down, so a bin is never finer than REMAINDER_FINEST_HZ (rounding up gave 0.37 Hz at 192 kHz)
    finest = int(2 ** math.floor(math.log2(max(2.0, fs / REMAINDER_FINEST_HZ))))
    n = 1 << int(math.floor(math.log2(most)))
    n = max(2, min(n, finest, n_record))
    if lo is not None and lo > 0 and window in _S.LOBE_BINS:
        need = 1 << int(math.ceil(math.log2(max(2.0, fs * (_S.LOBE_BINS[window] + 0.5) / float(lo)))))
        n = max(n, min(need, n_record))
    return n


def lowpass_block(n_record: int, fs: float, lo: float, window: str = "hann") -> Optional[int]:
    """The block band_sum's lowpass from lo reads a remainder of n_record samples with, where it is not the default
    (remainder_block without lo: a short record, whose low-pass wants longer and so fewer blocks); None where the two
    are the same. A procedure that reads a low-pass sum names this block in its record's "remainderBlocks", so the
    run's record states the averages the reading rests on [design F4/F5 5; design 7.3]."""
    nb = remainder_block(n_record, fs, lo=lo, window=window)
    return None if nb == remainder_block(n_record, fs, window=window) else int(nb)


def _gain(f, weight: Optional[str], notch) -> np.ndarray:
    f = np.atleast_1d(np.asarray(f, dtype=float))
    g = np.ones(len(f))
    with np.errstate(divide="ignore", invalid="ignore"):
        if weight is not None and weight != "none":
            g = g * np.nan_to_num(_F.weighting(weight, f))
        if notch is not None:
            g = g * _F.notch_response(notch, f)
    return g


def _lowpass_ends(lo: float, hi: float, d: float, bin_hz: float) -> Tuple[float, float]:
    """The ends a low-pass sum runs to so that a line at either end of its passband is read whole: d hertz past each,
    the bottom never down into the DC cell (below half a bin) when it was above it."""
    return min(lo, max(lo - d, 0.5 * bin_hz)), hi + d


def _lobe_excess(sp: _S.Spec, lo: float, hi: float, weight: str, notch) -> float:
    """How much more a weighted sum from lo to hi reads of the lines in it than their own weight gives them, V^2. The
    window spreads a line over the bins round it, each weighted at its own frequency, and on a short record's wide bins
    a weighting that curves there gives the whole more than the line's: a 20 Hz line read 0.12 dB high through CCIR-RMS
    and 1.5 dB through A in 5.9 Hz bins [AES17 5.2.5, flat within 0.1 dB]. A window whose power has the variance v (in
    bins squared: the sum of its samples' squared differences over that of their squares, over 4 pi^2, times n^2) reads
    a gain G as G + D to second order, D = v / 2 times G's second difference, so the gain that reads as G is
    G - D + v / 2 times D's own second difference, one step further. What that takes off is summed as the band itself
    is, by the same share of each bin (its ends, the notch), so what the notch took out is not taken off again. The
    program's own arithmetic."""
    w = _S.window(sp.window_name, sp.n)
    v = float(np.sum(np.diff(w, append=w[0]) ** 2) / np.sum(w ** 2)) * (sp.n / (2.0 * math.pi)) ** 2
    # (the gain is the same either side of 0 Hz)
    d = 0.5 * v * np.diff(_gain(np.abs(np.arange(-2, len(sp.pwr) + 2)) * sp.bin_hz, weight, None), 2)
    return _S.band_power(replace(sp, pwr=sp.pwr * (d[1:-1] - 0.5 * v * np.diff(d, 2))), lo, hi, None, notch)


def band_parts(split: Split, channel: str, lo: float, hi: float, *, fs: int, weight: str = "none",
               notch: Optional[_F.Notch] = None, window: str = "hann", n: Optional[int] = None,
               lowpass: bool = False) -> Tuple[float, float]:
    """The two parts of band_sum, in volts squared: (coherent, remainder). lowpass: the band is AES17's standard
    low-pass from lo to the band-edge hi, flat through both (band_sum)."""
    if hi < lo:
        raise ValueError(f"band {_W.num(lo, 'Hz')} to {_W.num(hi, 'Hz')}: the top is below the bottom")
    if channel not in split.remainder:
        raise ValueError(f"channel {channel!r}: the split has {', '.join(split.remainder)}")
    if split.method == "lines":
        coh = 0.0
        for lf in split.lines.get(channel, []):
            f = float(lf.line.freq)
            if lo <= f <= hi:
                coh += 0.5 * lf.amp_v ** 2 * float(_gain(f, weight, notch)[0])
    else:
        c = np.asarray(split.coherent[channel], dtype=float)
        if np.any(c):
            sc = _S.exact(c, fs)
            # a line on the bin at an end of the passband is in it whole, not by half its cell [AES17 5.2.5]
            a, z = _lowpass_ends(lo, hi, 0.5 * sc.bin_hz, sc.bin_hz) if lowpass else (lo, hi)
            coh = _S.band_power(sc, a, z, weight, notch)
        else:
            coh = 0.0
    r = np.asarray(split.remainder[channel], dtype=float)
    nb = remainder_block(len(r), fs, lo=lo if lowpass else None, window=window) if n is None else int(n)
    sp = _S.power_average(r, fs, nb, window=window, overlap=_overlap(window), detrend="record")
    a, z = lo, hi
    if lowpass:
        if window not in _S.LOBE_BINS:
            raise ValueError(f"window {window!r}: no main lobe known, so the low-pass can't be kept flat to its ends")
        # a line at an end of the passband keeps its whole main lobe: the sum runs that lobe and a bin past each end,
        # a few hertz where [AES17 5.2.5] asks nothing (above the band-edge, its transition band up to 24 kHz for a
        # 20 kHz band-edge; below 20 Hz, no limit at all)
        a, z = _lowpass_ends(lo, hi, (_S.LOBE_BINS[window] + 1) * sp.bin_hz, sp.bin_hz)
    rem = _S.band_power(sp, a, z, weight, notch)
    if lowpass and weight not in (None, "none"):
        over = _lobe_excess(sp, a, z, weight, notch)
        if abs(over) > LOBE_EXCESS_SHARE * rem:
            # (no more off what lies under the passband than it read: near 7 Hz, where the curve is too steep for this,
            # a strong line would else be taken off the band itself)
            low = _S.band_power(sp, a, lo, weight, notch) - _lobe_excess(sp, a, lo, weight, notch)
            rem = rem - over + max(-low, 0.0)
    if lo <= 0.0 <= hi:
        # the record's mean was taken off for the windowed blocks (so it can't leak); a band from DC counts it here
        rem += float(np.mean(r)) ** 2 * float(_gain(0.0, weight, notch)[0])
    return float(coh), float(rem)


def band_sum(split: Split, channel: str, lo: float, hi: float, *, fs: int, weight: str = "none",
             notch: Optional[_F.Notch] = None, window: str = "hann", n: Optional[int] = None,
             lowpass: bool = False) -> float:
    """The power in volts squared from lo to hi hertz [design 8.3]: the coherent part read without a window plus the
    remainder read through one, each through the weighting `weight` (dac.filters.WEIGHTINGS) and the notch.

    lowpass: the band is AES17's standard low-pass, its passband lo (20 Hz) to the band-edge hi, flat within 0.1 dB
    through both ends [AES17 5.2.5]. A band sum shares the bins at its ends by their cells, which reads a line at an end
    at about half its power (3 dB down); with lowpass a line at either end is read whole: the exact spectrum's sum runs
    half a bin past each end, the remainder's the window's main lobe and a bin past each (dac.spectra.LOBE_BINS), a few
    hertz where the clause asks nothing, well short of where its stop band starts. (How far past is the program's own.)
    Without it, the plain band sum, whose ends are fixed in hertz for noise.

    The coherent part: for "lines", each fitted line in [lo, hi] (its ends included) as amp_v^2 / 2, weighted and
    through the notch at its own frequency; for "period-average", the exact spectrum of the coherent record (whole
    periods, no window) summed by dac.spectra.band_power. The remainder: the power average of windowed blocks of n
    samples (remainder_block by default) at the window's recommended overlap, summed by dac.spectra.band_power, so the
    band is fixed in hertz [AES17 B.5.1]; a band from 0 Hz adds the remainder's mean. Noise is read here and never
    from a vector average [design 7.3; Dunn AN-5 p. 80]."""
    c, r = band_parts(split, channel, lo, hi, fs=fs, weight=weight, notch=notch, window=window, n=n, lowpass=lowpass)
    return c + r
