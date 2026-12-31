"""A DSD stream's own figures [design 5.4, 5.5 "Every stream's own figures", 9.2].

Every DSD stream the program makes carries its own figures, read from the bits as made: the in-band THD+N, noise and
tone level after decimating in software; the format's meters (the peak modulation level of [SA-CD Part 2 D.3.1] and
a long-term level standing in for the L-Level of [SA-CD Part 2 D.3.2]); the level from 40 to 100 kHz (after
[SA-CD Part 2 D.4]); the power from 20 to 50 kHz, 50 to 100 kHz and 100 kHz to half the rate; and the largest lines
near half and a quarter of the rate, where a modulator's idle tones sit and dither doesn't remove them [Vanderkooy &
Lipshitz I §6, p.5; Reefman and Nuijten, AES paper 5396, 2001, p.3]. Beside the power average, two synchronous
averages show what a modulator has locked into [design 5.5 "Averaging"]: in step over the periods of one stream
(coherent averaging, which lowers what is not locked to the signal and shows what one spectrum hides [Lipshitz &
Vanderkooy 2001, p.4 (b); Vanderkooy & Lipshitz I §10, p.10]), and over streams of the same signal made with different
dither seeds (as Hawksford averaged 1028 sequences, each with its own dither, AES paper 5877, 2003, §5, Fig. 5-7,
p.12).

Units. A stream is read as +-1 (a one is +1: a one gives a rising output [SA-CD Part 2 E.4]). Levels are in dB SA-CD:
0 dB SA-CD is a sine of peak 0.5 of full modulation [SA-CD Part 2 D.2], so a power P (mean square of the +-1 values)
reads 10 log10(P / 0.125) dB SA-CD, the level of a sine with that RMS. A +-1 stream carries power 1, 9.03 dB over a
0 dB SA-CD sine; full modulation as a peak is +6.02 dB SA-CD. The Scarlet Book is written for 2.8224 MHz streams; at
other rates its levels are used by convention and the figures' notes say so [design 5.4].

The decimator (the program's own design, from the standard properties of half-band filters [design 5.5 "How, in the
audio band"]). ``decimate`` takes a +-1 stream down by a power of two in as many half-band stages. Each stage is a
linear-phase FIR, a half-band sinc under a Kaiser window, of odd half-length D (2D + 1 taps, centred, so the output
keeps the stream's timing: output sample n is the stream at input sample n M). A stage from rate F to F/2 must reject
only what would fold into the final pass band [0, p]: the band from F/2 - p to F/2. Its cut-off is therefore F/4,
which makes it a half-band filter whose every other tap is zero, computed as two polyphase branches (the centre tap on
the even samples, the odd-offset taps on the odd samples) by numpy's correlate. Anything a stage lets fold into the
band between p and its new half rate is either rejected by a later stage or lands between p and the output's half rate,
which is not read. Each stage's length starts from Kaiser's estimate for DESIGN_DB (Kaiser's formulas for the
window's beta and the filter's length, J. F. Kaiser, 1974) and grows until its response, evaluated on
a dense grid, is REJECT_DB or more down over the whole of its stop band; its pass band then deviates by the same tiny
ripple (a half-band filter's ripples are equal), far under 0.001 dB. The default pass band is PASS_SHARE of the output
rate: 20 kHz at 44.1 kHz. ``response_db`` gives the cascade's gain for a component at any input frequency and where it
lands, and the tests check 150 dB over every frequency that folds into the band.

Above the band, the stream is read without decimating: a Hann power average of the +-1 values over the full band to
half the DSD rate (``above_band_spectrum``, [design 5.5 "How, above it"]). The 40 to 100 kHz level is a band sum of
that average. [SA-CD Part 2 D.4] specifies 40 kHz high-pass and 100 kHz low-pass Butterworth filters of 30 dB per
octave and a first-order average of coefficient 2^-19, and [design 5.5] asks for them; this module does not
reproduce them (a brick-wall band sum, read once over the record), and the figure's note says it is not D.4's figure.
"""
from __future__ import annotations

import functools
import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import spectra as _S
from dac import text as _X
from dac import thresholds as _T
from dac.levels import sacd_db

# --- Constants (each once, with its section) ---------------------------------------------------------------------------
REJECT_DB = 150.0                 # [design 5.5]: the decimator rejects what would fold into the band by this much or
                                  # more
DESIGN_DB = 160.0                 # Kaiser's estimate is started from this (10 dB over the requirement), then checked
                                  # (the program's own margin)
PASS_FLAT_DB = 0.001              # as [design 8.2]'s acceptance of the resampler: flat within this over the pass band
PASS_SHARE = 20000.0 / 44100.0    # the decimator's default pass band as a share of its output rate: 20 kHz at 44.1 kHz
                                  # (the band of [design 5.5]'s in-band figures)
# [SA-CD Part 2 D.2]: the power of a 0 dB SA-CD sine (0.125 of full modulation squared)
SACD_SINE_POWER = _T.DSD_SACD_REF_AMP ** 2 / 2.0
SACD_RATE = 2822400               # the rate the Scarlet Book's levels are written for [design 5.4]
MOD_WINDOW = 28                   # [SA-CD Part 2 D.3.1]: the modulation level is counted over any 28 consecutive bits
SB_LOWPASS_HZ = 50000.0           # [design 9.2; SA-CD Part 2 D.1]: level readings of DSD material go through a 50 kHz
                                  # low-pass ...
SB_LOWPASS_DB_PER_OCTAVE = 30.0   # ... Butterworth of 30 dB per octave [SA-CD Part 2 D.1]: five poles, as a magnitude
LONG_TERM_S = _T.DSD_LONG_TERM_S              # the program's stand-in for [SA-CD Part 2 D.3.2]'s L-Level: a one-second
LONG_TERM_STEP_S = _T.DSD_LONG_TERM_STEP_S    # running mean of power, stepped in blocks of this length (both in
                                              # thresholds); D.3.2's own meter is a peak hold of the modulation level
                                              # with a 258 ms slow-down followed by a 64 ms low-pass, not this
ABOVE_BIN_HZ = 200.0              # above the band: Hann blocks of the power of two giving bins of this width or finer
                                  # (the program's own)
ABOVE_OVERLAP = 0.5               # Hann at 50 %, its recommended overlap [Heinzel 2002, §C.4, Table 2]
LINE_SHARE = 0.02                 # [design 5.5, 10.3 S15]: the largest lines within 2 % (the program's own share) of
                                  # half and of a quarter of the rate
HARMONICS = 10                    # harmonics of the tone looked at, up to the band's top
FLOOR_BINS = 32                   # the local shaped floor round a harmonic: this many bins either side, beyond its lobe
SEEN_OVER_FLOOR_DB = _T.DSD_SEEN_OVER_FLOOR_DB   # a tone, harmonic or line is seen when it stands this far over
                                  # the local floor (held in thresholds: [design 15.2] gives no value)
DUST_DB_SACD = -250.0             # under this a power is the arithmetic's own residue, not a reading: float64 on a +-1
                                  # stream (+9 dB SA-CD) leaves errors near -300 dB SA-CD, and no modulator's noise or
                                  # line comes within 50 dB of it (the linear ceiling of [design 5.5] is near
                                  # -160 dB SA-CD)
# [design 5.5, 10.3 S15]
BANDS_HZ = (("20-50k", 20000.0, 50000.0), ("50-100k", 50000.0, 100000.0), ("100k-half", 100000.0, None))
HF_BAND_HZ = (40000.0, 100000.0)  # [SA-CD Part 2 D.4]: signal plus noise from 40 to 100 kHz (here a band sum, not
                                  # D.4's filters and averaging: see the module's docstring) ...
HF_LIMIT_DB_SACD = _T.DSD_HF_LIMIT_SACD_DB   # ... at most the RMS of a sine at -20 dB SA-CD [SA-CD Part 2 D.4]
WINDOWED = "hft248d"              # in band, when the record holds no whole number of periods: a flat-top of -248 dB
                                  # [Heinzel 2002, §D.3.9]

FIGURE_KEYS = ("thdnDb", "noiseDbSacd", "hf40to100DbSacd", "peakModulation", "longTermDbSacd", "bandsDb",
               "halfRateLine", "quarterRateLine", "toneDbSacd")   # the figures every stream carries [design 5.5]


# --- Helpers -------------------------------------------------------------------------------------------------------------

def _pm1(bits_ch) -> np.ndarray:
    """One channel as +-1 float64: bits (bool or unsigned integers, 0 or 1) map 1 -> +1, 0 -> -1; any other numbers
    are taken as the values themselves (so a test or a model can pass a float signal)."""
    a = np.asarray(bits_ch)
    if a.ndim != 1:
        raise ValueError(f"one channel: a one-dimensional array, not of shape {a.shape}")
    if a.dtype.kind in "bu":
        if a.size and int(a.max()) > 1:
            raise ValueError("bits must be 0 or 1")
        return a.astype(np.float64) * 2.0 - 1.0
    if a.dtype.kind not in "if":
        raise ValueError(f"a stream of bits or numbers, not {a.dtype}")
    x = a.astype(np.float64)
    if x.size and not np.all(np.isfinite(x)):
        raise ValueError("the stream's values must be finite")
    return x


def _one_channel(bits_ch) -> np.ndarray:
    """One channel as given, held to what _pm1 takes: the long readings turn it into numbers a stretch at a time (as
    float64 a second of DSD1024 is 0.4 GB)."""
    a = np.asarray(bits_ch)
    if a.ndim != 1:
        raise ValueError(f"one channel: a one-dimensional array, not of shape {a.shape}")
    if a.dtype.kind in "bu":
        if a.size and int(a.max()) > 1:
            raise ValueError("bits must be 0 or 1")
        return a
    return _pm1(a)


def _mean(a: np.ndarray) -> float:
    """The mean of _pm1(a): whole numbers add up exactly, so of bits it is a count of the ones."""
    if a.dtype.kind in "bu":
        return float((2 * int(np.count_nonzero(a)) - a.size) / a.size)
    return float(np.mean(a))


def _ones(bits_ch) -> np.ndarray:
    """One channel as 0/1 integers (a float stream is read by its sign, >= 0 as a one)."""
    a = np.asarray(bits_ch)
    if a.ndim != 1:
        raise ValueError(f"one channel: a one-dimensional array, not of shape {a.shape}")
    if a.dtype.kind in "bu":
        if a.size and int(a.max()) > 1:
            raise ValueError("bits must be 0 or 1")
        return a.astype(np.int64)
    return (np.asarray(a, dtype=float) >= 0.0).astype(np.int64)


def _channels(bits) -> List[np.ndarray]:
    a = np.asarray(bits)
    if a.ndim == 1:
        return [a]
    if a.ndim == 2:
        return [a[:, c] for c in range(a.shape[1])]
    raise ValueError(f"bits shaped [n] or [n, channels], not {a.shape}")


def db_sacd(power: float) -> Optional[float]:
    """A power (mean square of the +-1 values) as dB SA-CD, the level of a sine with that RMS; None for no power."""
    p = float(power)
    if not p > 0.0 or not math.isfinite(p):
        return None
    return 10.0 * math.log10(p / SACD_SINE_POWER)


def _db(ratio: float) -> Optional[float]:
    r = float(ratio)
    if not r > 0.0 or not math.isfinite(r):
        return None
    return 10.0 * math.log10(r)


# --- The decimator -------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Stage:
    """One half-band stage: from rate_in to rate_in / 2, taps h (2 half + 1, centred), Kaiser beta, and the worst
    gain found over its stop band on the design grid (dB)."""
    rate_in: float
    half: int
    beta: float
    taps: Tuple[float, ...]
    stop_db: float


def _kaiser_beta(a_db: float) -> float:
    # Kaiser's formula for the window's beta, for an attenuation over 50 dB (J. F. Kaiser, 1974)
    return 0.1102 * (a_db - 8.7)


def _halfband_taps(half: int, beta: float) -> np.ndarray:
    k = np.arange(-half, half + 1, dtype=float)
    h = 0.5 * np.sinc(0.5 * k) * np.kaiser(2 * half + 1, beta)
    h[(np.abs(k).astype(int) % 2 == 0) & (k != 0)] = 0.0       # a half-band's even offsets are zero, exactly
    return h / h.sum()                                          # unity at DC


def _amplitude(h: np.ndarray, f: np.ndarray, rate: float) -> np.ndarray:
    """The zero-phase amplitude of a centred symmetric FIR at f (Hz), in chunks so a long grid fits in memory."""
    half = (len(h) - 1) // 2
    m = np.arange(1, half + 1, dtype=float)
    c = h[half + 1:]
    f = np.asarray(f, dtype=float)
    out = np.empty(f.shape)
    flat_f, flat_o = f.reshape(-1), out.reshape(-1)
    step = max(1, (1 << 22) // max(1, half))
    for i in range(0, flat_f.size, step):
        w = 2.0 * np.pi * flat_f[i:i + step, None] / rate
        flat_o[i:i + step] = h[half] + 2.0 * np.cos(w * m[None, :]) @ c
    return out


@functools.lru_cache(maxsize=64)
def design(rate: int, out_rate: int, pass_hz: Optional[float] = None,
           reject_db: float = REJECT_DB) -> Tuple[Stage, ...]:
    """The decimator's stages from rate to out_rate (a power of two below it), pass band [0, pass_hz] (default
    PASS_SHARE of out_rate). Each stage is checked on a grid of 4096 points over its stop band, and lengthened until
    it is reject_db down there (REJECT_DB for every figure; check 3 asks for more at the highest rates)."""
    rate, out_rate = int(rate), int(out_rate)
    if rate <= 0 or out_rate <= 0:
        raise ValueError("rates must be positive")
    if rate % out_rate:
        raise ValueError(f"{rate} Hz is not a whole multiple of {out_rate} Hz")
    m = rate // out_rate
    if m < 2 or m & (m - 1):
        raise ValueError(f"the decimator divides by a power of two of 2 or more, not {m}")
    p = PASS_SHARE * out_rate if pass_hz is None else float(pass_hz)
    if not 0.0 < p < out_rate / 2.0:
        raise ValueError(f"the pass band must end between 0 and half the output rate ({out_rate / 2:.0f} Hz)")
    stages = []
    f_in = float(rate)
    reject_db = float(reject_db)
    if not 0.0 < reject_db < math.inf:
        raise ValueError(f"a stop band is down by a number of dB above 0, not {reject_db!r}")
    est_db = reject_db + (DESIGN_DB - REJECT_DB)
    beta = _kaiser_beta(est_db)
    while f_in > out_rate:
        stop_lo, stop_hi = f_in / 2.0 - p, f_in / 2.0
        dw = 2.0 * np.pi * (stop_lo - p) / f_in
        n_est = (est_db - 7.95) / (2.285 * dw) + 1.0
        half = max(3, int(math.ceil(n_est / 2.0)))
        if half % 2 == 0:
            half += 1                       # odd: the end taps are odd offsets, so not zero
        grid = np.linspace(stop_lo, stop_hi, 4096)
        most = 2 * half + 16                # the estimate is within a few taps where doubles reach that far down at all
        while True:
            h = _halfband_taps(half, beta)
            worst = float(np.max(np.abs(_amplitude(h, grid, f_in))))
            worst_db = 20.0 * math.log10(max(worst, 1e-300))
            if worst_db <= -reject_db - 1.0:
                break
            half += 2
            if half > most:
                raise ValueError(f"no filter in double precision is {reject_db:g} dB down over the whole stop band (this "
                                 f"one stays at {-worst_db:.0f} dB)")
        stages.append(Stage(f_in, half, beta, tuple(float(v) for v in h), worst_db))
        f_in /= 2.0
    return tuple(stages)


def edge_samples(rate: int, out_rate: int, pass_hz: Optional[float] = None, reject_db: float = REJECT_DB) -> int:
    """How many output samples at each end of a decimated record still hold the filters' start and end (the record was
    extended with zeros there): the stages' half-lengths in output samples, rounded up, plus one."""
    tot = 0.0
    for st in design(rate, out_rate, pass_hz, reject_db):
        tot += st.half * out_rate / st.rate_in
    return int(math.ceil(tot)) + 1


def _stage_run(x: np.ndarray, h: np.ndarray, half: int) -> np.ndarray:
    # y[n] = sum_k h[k] x[2n + half - k]: the centre tap on the even samples, the odd offsets on the odd ones
    n2 = len(x) // 2
    xe = x[0:2 * n2:2]
    xo = x[1:2 * n2:2]
    lead = (half + 1) // 2
    a = np.concatenate([np.zeros(lead), xo, np.zeros(half - lead)])
    v = np.ascontiguousarray(h[0::2])
    return h[half] * xe + np.correlate(a, v, "valid")


def decimate(bits_ch: np.ndarray, rate: int, out_rate: int, *, pass_hz: Optional[float] = None,
             reject_db: float = REJECT_DB) -> np.ndarray:
    """A +-1 stream to audio-band samples at out_rate (rate / out_rate a power of two): the cascade of half-band
    stages of ``design``, centred, so output sample n is the stream filtered at input sample n M. Everything that would
    fold into [0, pass_hz] is reject_db (150 dB unless asked) or more down; the pass band is flat within PASS_FLAT_DB.
    The record is taken as zero outside its ends: the first and last ``edge_samples`` outputs carry those ends and are
    not to be read. Output length len // M."""
    x = _pm1(bits_ch)
    for st in design(int(rate), int(out_rate), pass_hz, reject_db):
        x = _stage_run(x, np.asarray(st.taps), st.half)
    return x


def response_db(rate: int, out_rate: int, f, pass_hz: Optional[float] = None,
                reject_db: float = REJECT_DB) -> Tuple[np.ndarray, np.ndarray]:
    """The decimator's gain (dB) for a component at input frequency f (Hz, 0 to rate / 2), and the frequency it lands
    on at the output: each stage's amplitude at the component's frequency as that stage sees it, then folded to the
    stage's output rate."""
    fi = np.abs(np.asarray(f, dtype=float))
    g = np.ones(fi.shape)
    for st in design(int(rate), int(out_rate), pass_hz, reject_db):
        g = g * np.abs(_amplitude(np.asarray(st.taps), fi, st.rate_in))
        r = st.rate_in / 2.0
        fi = np.abs(fi - r * np.round(fi / r))
    return 20.0 * np.log10(np.maximum(g, 1e-300)), fi


# --- The format's meters [SA-CD Part 2 D.3] ---------------------------------------------------------------------------

def modulation_peak(bits_ch: np.ndarray, window: int = MOD_WINDOW) -> float:
    """[SA-CD Part 2 D.3.1]'s modulation level, (28 - 2N) / 28 for N ones in 28 consecutive bits, at its largest over
    the stream (window bits at every position). D.3.1 allows N from 4 to 24, so the level is taken in magnitude,
    |2N - 28| / 28: a run of zeros counts as a run of ones does, 24 ones in 28 reads 20/28 (+3.10 dB SA-CD as a sine's
    peak, the limit of D.3.1), and so do 4. As a fraction of full modulation; a stream shorter than the window is read
    over its own length (the program's own extension)."""
    w = int(window)
    if w < 1:
        raise ValueError("the window is one bit or more")
    b = _ones(bits_ch)
    if b.size == 0:
        raise ValueError("an empty stream has no modulation level")
    w = min(w, b.size)
    c = np.concatenate([[0], np.cumsum(b)])
    n = c[w:] - c[:-w]
    return float(np.max(np.abs(2 * n - w)) / w)


def sb_lowpass_db(f) -> np.ndarray:
    """[design 9.2; SA-CD Part 2 D.1]: the 50 kHz Butterworth low-pass of 30 dB per octave that level readings of DSD
    material go through, applied in arithmetic as a gain in dB [design 9.2]. D.1 names the type, the corner and the
    slope; 30 dB per octave is five poles (30 / 6.02 = 4.98, rounded), so the magnitude is -3 dB at 50 kHz and 30 dB per
    octave above: -10 log10(1 + (f / 50 kHz)^10). Only the magnitude is used: the readings it scales are powers."""
    order = SB_LOWPASS_DB_PER_OCTAVE / (20.0 * math.log10(2.0))       # 4.98, five poles
    order = round(order)
    r = np.abs(np.asarray(f, dtype=float)) / SB_LOWPASS_HZ
    return -10.0 * np.log10(1.0 + r ** (2 * order))


def _block_powers(x: np.ndarray, rate: float, block: int) -> np.ndarray:
    """The mean square of each block of x after the [SA-CD Part 2 D.1] low-pass, by Parseval on the block's
    transform."""
    nb = len(x) // block
    out = np.empty(nb)
    f = np.fft.rfftfreq(block, 1.0 / rate)
    g = 10.0 ** (sb_lowpass_db(f) / 10.0)
    g[1:] *= 2.0
    if block % 2 == 0:
        g[-1] *= 0.5
    for i in range(nb):
        X = np.fft.rfft(_pm1(x[i * block:(i + 1) * block]))
        out[i] = float(np.sum(g * (X.real ** 2 + X.imag ** 2))) / (block * block)
    return out


def long_term_db(bits_ch: np.ndarray, rate: int) -> float:
    """A long-term level standing in for [SA-CD Part 2 D.3.2]'s L-Level, in dB SA-CD (the level of a sine with that
    RMS), at its largest over the stream, against D.3.2's limit of +1.51 dB SA-CD. D.3.2 defines its own meter (a peak
    hold with slow-down, time constant 258 ms, of the DSD modulation level, then a low-pass of time constant 64 ms,
    its Figure D-1); this function does not reproduce it. Here it is the largest running mean over LONG_TERM_S (one
    second) of the power after the [design 9.2] low-pass, stepped in blocks of LONG_TERM_STEP_S (the program's own
    measure). A stream shorter than a second is read as one mean over its whole length. -inf for a stream with no
    power."""
    x = _one_channel(bits_ch)
    rate = float(rate)
    if x.size == 0:
        raise ValueError("an empty stream has no level")
    block = max(1, int(round(rate * LONG_TERM_STEP_S)))
    if len(x) < block:
        block = len(x)
    pw = _block_powers(x, rate, block)
    w = max(1, int(round(LONG_TERM_S / LONG_TERM_STEP_S)))
    if len(pw) <= w:
        best = float(np.mean(pw))
    else:
        c = np.concatenate([[0.0], np.cumsum(pw)])
        best = float(np.max((c[w:] - c[:-w]) / w))
    d = db_sacd(best)
    return float("-inf") if d is None else d


# --- Spectra -----------------------------------------------------------------------------------------------------------

def above_band_spectrum(bits_ch: np.ndarray, rate: int) -> _S.Spec:
    """The Hann power average of the +-1 stream over the full band to half the DSD rate, without decimating [design
    5.5 "How, above it"]: blocks of the power of two that gives bins of ABOVE_BIN_HZ or finer (fewer when the stream
    is shorter), 50 % overlap [Heinzel 2002, §C.4, Table 2], no detrending (the +-1 stream's whole power stays,
    9.03 dB SA-CD)."""
    x = _one_channel(bits_ch)
    n = 1 << int(math.ceil(math.log2(max(2.0, float(rate) / ABOVE_BIN_HZ))))
    while n > len(x) and n > 2:
        n >>= 1
    if len(x) < 2:
        raise ValueError("a stream of two samples or more")
    return _power_average(x, float(rate), n)


def _power_average(a: np.ndarray, fs: float, n: int) -> _S.Spec:
    """dac.spectra.power_average(_pm1(a), fs, n, "hann", ABOVE_OVERLAP, detrend="none") with only the blocks in hand
    turned into numbers: the same blocks transformed together and added in the same order, so the same figures to the
    last bit."""
    w = _S._window_of("hann", n)
    s2 = float(np.mean(w * w))
    hop = _S._hop(n, ABOVE_OVERLAP)
    m = 1 + (len(a) - n) // hop
    acc = np.zeros(n // 2 + 1)
    per = max(1, _S._CHUNK // n)
    for b0 in range(0, m, per):
        k = np.arange(b0, min(m, b0 + per)) - b0
        x = _pm1(a[b0 * hop:(b0 + int(k[-1])) * hop + n])
        blk = x[(k * hop)[:, None] + np.arange(n)[None, :]]
        acc += _S._one_sided(np.fft.rfft(blk * w, axis=1), n, s2).sum(axis=0)
    return _S._make(acc / m, fs, n, "hann", _S.nbw_bins(w), m, _S.effective_averages(w, hop, m))


def out_rate_for(rate: int, band_hi: float) -> int:
    """The lowest output rate rate / 2^k whose decimator pass band (PASS_SHARE of it) reaches band_hi."""
    rate = int(rate)
    best = None
    m = 2
    while rate % m == 0 and rate // m * PASS_SHARE >= band_hi - 1e-6:
        best = rate // m
        m *= 2
    if best is None:
        raise ValueError(f"a band to {band_hi:.0f} Hz can't be read from a decimated stream of {rate} Hz")
    return best


def _line_window(sp: _S.Spec, lo: float, hi: float) -> Dict[str, Any]:
    """The largest line between lo and hi, judged against the local shaped floor as the harmonics are (the program's
    own test).

    The bin of most power is the candidate; it is a line ("seen") when it stands SEEN_OVER_FLOOR_DB or more over the
    floor's mean per bin round it (``_floor``), and over DUST_DB_SACD. A seen line reads {"hz", "db"}: its lobe summed
    (line_power, the noise in the lobe counted with it) in dB SA-CD, its frequency the power-weighted centre of the
    lobe. Otherwise the largest lobe is the shaped noise's own, whose level would follow the bin width: "hz" and "db"
    are None and "underDb" is the bound (no line there stands over this). "floorDbSacdHz" is the floor's density in
    dB SA-CD in 1 Hz either way."""
    out: Dict[str, Any] = {"hz": None, "db": None, "seen": False, "underDb": None, "floorDbSacdHz": None}
    k = np.nonzero((sp.f >= lo) & (sp.f <= hi))[0]
    if k.size == 0:
        return out
    kk = int(k[np.argmax(sp.pwr[k])])
    lobe = _S.LOBE_BINS[sp.window_name]
    a, b = max(0, kk - lobe), min(len(sp.pwr) - 1, kk + lobe)
    p = sp.pwr[a:b + 1]
    tot = float(np.sum(p))
    fl = _floor(sp.pwr, kk, lobe, [], sp.effective_averages)
    if fl is not None and fl > 0:
        # the bins are power-correct (a band's sum is its power), so a mean bin power over the bin width is the
        # density, whatever the window [Heinzel 2002, eq. 24 times the bin width; dac.spectra's docstring]
        out["floorDbSacdHz"] = db_sacd(fl / sp.bin_hz)
    level = db_sacd(tot)
    over = None if (fl is None or not fl > 0 or not sp.pwr[kk] > 0) else 10.0 * math.log10(sp.pwr[kk] / fl)
    if level is not None and level > DUST_DB_SACD and over is not None and over >= SEEN_OVER_FLOOR_DB:
        out.update(hz=float(np.sum(p * sp.f[a:b + 1]) / tot), db=level, seen=True)
    else:
        out["underDb"] = max(level, DUST_DB_SACD) if level is not None else DUST_DB_SACD
    return out


def _median_share(averages: float) -> float:
    """The median of a bin of noise as a share of its mean: ln 2 for one spectrum (exponentially distributed), and
    for an average of k the median of a gamma of shape k, (1 - 1/(9k))^3 (Wilson and Hilferty's cube-root
    approximation, 1931), which tends to 1."""
    k = float(averages)
    if k <= 1.0:
        return math.log(2.0)
    return max(math.log(2.0), (1.0 - 1.0 / (9.0 * k)) ** 3)


def _floor(pwr: np.ndarray, k: int, lobe: int, avoid: Sequence[int], averages: float = 1.0) -> Optional[float]:
    """The local shaped floor's mean per bin round bin k: the median of FLOOR_BINS bins either side beyond its lobe,
    other lines' lobes left out, over the median's share of the mean (ln 2 for a single spectrum)."""
    idx = np.r_[k - lobe - FLOOR_BINS:k - lobe, k + lobe + 1:k + lobe + 1 + FLOOR_BINS]
    idx = idx[(idx > 0) & (idx < len(pwr))]
    bad = np.zeros(len(idx), dtype=bool)
    for a in avoid:
        bad |= np.abs(idx - a) <= lobe
    idx = idx[~bad]
    if idx.size == 0:
        return None
    return float(np.median(pwr[idx]) / _median_share(averages))


def in_band_spectrum(bits_ch: np.ndarray, rate: int, *, tone_hz: Optional[float] = None, period: int = 0,
                     band: Tuple[float, float] = (20.0, 20000.0)) -> Tuple[_S.Spec, str]:
    """The in-band spectrum of a stream after decimating, and how it was taken: "exact" (one transform over a whole
    number of the signal's periods, no window: every component on a bin [design 5.5 "How, in the audio band"]) or
    "windowed" (no whole period fits, or none is given: one HFT248D block over the record [Heinzel 2002,
    §D.3.9])."""
    sp, how, _ = in_band_split(bits_ch, rate, tone_hz=tone_hz, period=period, band=band)
    return sp, how


def _fit_lines(y: np.ndarray, fs: float, freqs: Sequence[float]) -> Tuple[np.ndarray, List[Tuple[float, float]]]:
    """Sines at the known frequencies freqs and a constant fitted to y by least squares together, and taken off:
    (what is left, [(f, the fitted sine's power)]). The program's own method."""
    t = np.arange(len(y)) / float(fs)
    cols = [np.ones(len(y))]
    for f in freqs:
        w = 2.0 * np.pi * float(f) * t
        cols += [np.cos(w), np.sin(w)]
    a = np.column_stack(cols)
    c = np.linalg.lstsq(a, y, rcond=None)[0]
    fits = [(float(f), 0.5 * float(c[1 + 2 * i] ** 2 + c[2 + 2 * i] ** 2)) for i, f in enumerate(freqs)]
    return y - a @ c, fits


def in_band_split(bits_ch: np.ndarray, rate: int, *, tone_hz: Optional[float] = None, period: int = 0,
                  band: Tuple[float, float] = (20.0, 20000.0),
                  fit_hz: Sequence[float] = ()) -> Tuple[_S.Spec, str, List[Tuple[float, float]]]:
    """in_band_spectrum, with the known lines fit_hz split off where the record is read windowed: (spectrum, how,
    [(f, power)]). A flat-top spreads a line over its main lobe, where a second-order notch takes it off only in part,
    so each line of fit_hz under half the decimated rate is fitted to the decimated record and taken off before the
    window, and its power is given apart [design 5.5; AES17 5.2.8]; the spectrum is then of what is left. An "exact"
    spectrum holds every line on its own bin and comes back whole, with no lines apart."""
    from dac.dsd import pieces as _PC                  # (it reads this module)
    x = _one_channel(bits_ch)
    lo, hi = float(band[0]), float(band[1])
    if not 0.0 <= lo < hi:
        raise ValueError(f"band {lo!r} to {hi!r} Hz")
    rate = int(rate)
    fo = out_rate_for(rate, hi)
    m = rate // fo
    y = _PC.decimate(x, rate, fo)
    e = edge_samples(rate, fo)
    use = y[e:len(y) - e]
    if period and period > 0:
        q = m // math.gcd(int(period), m)
        unit = q * int(period) // m
        c = len(use) // unit if unit > 0 else 0
        if c >= 1:
            rec = use[:c * unit]
            if tone_hz is None or abs(tone_hz * len(rec) / fo - round(tone_hz * len(rec) / fo)) < 1e-6:
                return _S.exact(rec, float(fo)), "exact", []
    if len(use) < 64:
        raise ValueError("the stream is too short to read in band after decimating")
    fits: List[Tuple[float, float]] = []
    known = [float(f) for f in fit_hz if 0.0 < float(f) < fo / 2.0]
    if known:
        use, fits = _fit_lines(use, float(fo), known)
    # The flat-top's lobe round DC is 11 bins, wider than 20 Hz on any record this short, so a DC left in reads as
    # in-band noise. Its own weighted mean is taken off, not the plain mean: a tone with no whole number of cycles
    # has a plain mean of its own, and taking that off would plant a DC the window then spreads into the band.
    w = _S.window(WINDOWED, len(use))
    use = use - float(np.dot(w, use) / np.sum(w))
    return _S.power_average(use, float(fo), len(use), WINDOWED, 0.0, detrend="none"), "windowed", fits


def _lines_power(sp: _S.Spec, how: str, lines_hz: Sequence[float], lo: float, hi: float) -> float:
    """The power in [lo, hi] of the bins that hold the signal's own lines at lines_hz: each line's bin when every
    component is on a bin ("exact"), else its main lobe (LOBE_BINS either side, as line_power reads it); a bin shared
    by two lobes counted once, each weighted by its share of the band as band_power weights it."""
    lobe = 0 if how == "exact" else _S.LOBE_BINS[sp.window_name]
    take = np.zeros(len(sp.pwr), dtype=bool)
    for f in lines_hz:
        u = float(f) / sp.bin_hz
        if lobe == 0:
            k = int(round(u))
            if 0 <= k < len(take):
                take[k] = True
        else:
            take[max(0, int(math.ceil(u - lobe - 1e-9))):max(0, int(math.floor(u + lobe + 1e-9)) + 1)] = True
    g = _S.bin_weights(sp, lo, hi)
    return float(np.sum(g[take] * sp.pwr[take]))


def _in_band(x: np.ndarray, rate: int, tone_hz, period: int, band,
             lines_hz: Sequence[float] = ()) -> Dict[str, Any]:
    lo, hi = float(band[0]), float(band[1])
    # decimated to a rate whose flat pass band holds the tone too, so that a tone above the band (a sweep's 21,609 Hz
    # top) is read at its level, not through the decimator's transition band [design 5.5 "Level accuracy"]
    top = hi if tone_hz is None else max(hi, float(tone_hz))
    # read windowed, the tone is fitted and taken off before the window (in_band_split): what is left is read in the
    # band with the same weights as any other component, so a tone whose lobe the band holds only in part takes no
    # noise out with it [design 5.5; AES17 5.2.5]
    sp, how, fits = in_band_split(x, rate, tone_hz=tone_hz, period=period, band=(lo, top),
                                  fit_hz=() if tone_hz is None else (float(tone_hz),))
    total = _S.band_power(sp, lo, hi)
    out: Dict[str, Any] = {"thdnDb": None, "toneDbSacd": None, "harmonics": [], "thdDb": None, "how": how,
                           "outRate": float(sp.fs), "bins": int(len(sp.f)), "binHz": sp.bin_hz, "reasons": {}}
    why = out["reasons"]

    def noise(p: float) -> Optional[float]:
        d = db_sacd(p)
        if d is None or d <= DUST_DB_SACD:
            why["noiseDbSacd"] = (f"nothing in the band: under {_X.num(DUST_DB_SACD, 'dB SA-CD')}, the arithmetic's "
                                  "own residue")
            return None
        return d

    if tone_hz is None:
        # a signal that is not one sine: its own lines are the signal, not noise [design 5.5 "Every stream's own
        # figures"]; what is left (distortion products included) is the noise
        own = _lines_power(sp, how, lines_hz, lo, hi) if lines_hz else 0.0
        out["noiseDbSacd"] = noise(max(total - own, 0.0))
        return out
    lobe = 0 if how == "exact" else _S.LOBE_BINS[sp.window_name]
    k0 = int(round(float(tone_hz) / sp.bin_hz))
    own_hz: List[float] = [] if fits else [float(tone_hz)]   # the tone where it is still in the spectrum
    if fits:
        tone_p = fits[0][1]
    elif lobe == 0:
        tone_p = float(sp.pwr[k0]) if k0 < len(sp.pwr) else 0.0
    else:
        tone_p = _S.line_power(sp, float(tone_hz))
    # each harmonic's bin rounded from its own frequency, not k0 times the order: read windowed, the order times k0's
    # rounding would move the floor's guard off the harmonic's lobe [Heinzel 2002, §D.3.9]
    kb = {h: int(round(h * float(tone_hz) / sp.bin_hz)) for h in range(2, HARMONICS + 1)}
    hs = [h for h in range(2, HARMONICS + 1) if h * float(tone_hz) <= hi and kb[h] < len(sp.pwr)]
    lines = [k0] + [kb[h] for h in hs]
    # The tone must be there before anything is read against it: a channel that doesn't carry it (the other channel
    # of a one-sided signal, a stream fed zero) would read its own noise over its own noise as THD+N.
    fl0 = _floor(sp.pwr, k0, lobe, lines[1:])
    fl0_lobe = None if fl0 is None else fl0 * (2 * lobe + 1)
    tone_db = db_sacd(tone_p)
    present = bool(tone_db is not None and tone_db > DUST_DB_SACD and fl0_lobe is not None
                   and (fl0_lobe <= 0 or 10.0 * math.log10(tone_p / fl0_lobe) >= SEEN_OVER_FLOOR_DB))
    if not present:
        bound = max(tone_db if tone_db is not None else DUST_DB_SACD, DUST_DB_SACD)
        reason = (f"no tone at {_X.num(float(tone_hz), 'Hz')} in this channel: "
                  f"{_X.bound('<', bound, 'dB SA-CD')}, not {_X.num(SEEN_OVER_FLOOR_DB, 'dB')} over the floor")
        for k in ("thdnDb", "thdDb", "toneDbSacd"):
            why[k] = reason
        out["noiseDbSacd"] = noise(total)
        return out
    # A level reading of DSD material goes through the low-pass of [design 9.2; SA-CD Part 2 D.1] (nothing at 1 kHz;
    # -0.00046 dB at 20 kHz)
    lp = float(10.0 ** (sb_lowpass_db(tone_hz) / 10.0))
    out["toneDbSacd"] = db_sacd(tone_p * lp)
    seen_p = 0.0
    seen_hz: List[float] = []
    for h in hs:
        kh = kb[h]
        p = float(sp.pwr[kh]) if lobe == 0 else _S.line_power(sp, h * float(tone_hz))
        fl = _floor(sp.pwr, kh, lobe, [a for a in lines if a != kh])
        fl_lobe = None if fl is None else fl * (2 * lobe + 1)
        seen = bool(fl_lobe is not None and p > 0 and 10.0 * math.log10(p / fl_lobe) >= SEEN_OVER_FLOOR_DB)
        if seen:
            seen_p += p
            seen_hz.append(h * float(tone_hz))
        out["harmonics"].append({"h": h, "hz": h * float(tone_hz),
                                 "dbc": _db(p / tone_p) if tone_p > 0 else None,
                                 "floorDbc": _db(fl_lobe / tone_p) if (tone_p > 0 and fl_lobe) else None,
                                 "seen": seen})
    # the tone and the seen harmonics are taken out of the band by the share of their bins the band holds
    # (_lines_power), as the band sums them: a tone at the band's bottom or top, half its cell or lobe outside, takes
    # out only the half that was summed
    rest = max(total - _lines_power(sp, how, own_hz, lo, hi), 0.0)
    if not lo <= float(tone_hz) <= hi:
        outside = (f"the tone at {_X.num(float(tone_hz), 'Hz')} lies outside the band, {_X.num(lo, 'Hz')} to "
                   f"{_X.num(hi, 'Hz')}, that THD+N is read over")
        why["thdnDb"] = why["thdDb"] = outside
    else:
        out["thdnDb"] = _db(rest / tone_p) if tone_p > 0 else None
        out["thdDb"] = _db(seen_p / tone_p) if (tone_p > 0 and seen_p > 0) else None
        if out["thdnDb"] is None:
            why["thdnDb"] = "nothing is left in the band once the tone is taken out"
        if out["thdDb"] is None:
            why["thdDb"] = f"no harmonic stands {_X.num(SEEN_OVER_FLOOR_DB, 'dB')} over the local floor"
    out["noiseDbSacd"] = noise(max(total - _lines_power(sp, how, own_hz + seen_hz, lo, hi), 0.0))
    return out


def _channel_figures(ch: np.ndarray, rate: int, tone_hz, period: int, band,
                     lines_hz: Sequence[float] = ()) -> Dict[str, Any]:
    from dac.dsd import pieces as _PC                  # (it reads this module)
    x = _one_channel(ch)
    ib = _in_band(x, rate, tone_hz, period, band, lines_hz)
    sp = above_band_spectrum(x, rate)
    half = rate / 2.0
    bands = {}
    for name, lo, hi in BANDS_HZ:
        bands[name] = db_sacd(_S.band_power(sp, lo, half if hi is None else min(hi, half)))
    hf = db_sacd(_S.band_power(sp, HF_BAND_HZ[0], min(HF_BAND_HZ[1], half)))
    peak = _PC.modulation_peak(ch)
    lt = long_term_db(x, rate)
    lt = None if not math.isfinite(lt) else lt
    return {
        "thdnDb": ib["thdnDb"],
        "noiseDbSacd": ib["noiseDbSacd"],
        "hf40to100DbSacd": hf,
        "peakModulation": peak,
        "peakModulationDbSacd": sacd_db(peak) if peak > 0 else None,
        "longTermDbSacd": lt,
        "bandsDb": bands,
        "halfRateLine": _line_window(sp, half * (1.0 - LINE_SHARE), half),
        "quarterRateLine": _line_window(sp, half / 2.0 * (1.0 - LINE_SHARE), half / 2.0 * (1.0 + LINE_SHARE)),
        "toneDbSacd": ib["toneDbSacd"],
        "thdDb": ib["thdDb"],
        "harmonics": ib["harmonics"],
        "meanDc": _mean(x),
        "limitsOk": {"peakModulation": bool(peak <= _T.DSD_MOD_LIMIT + 1e-12),
                     "longTerm": bool(lt is None or lt <= _T.DSD_LONG_TERM_DB),
                     "hf40to100": bool(hf is None or hf <= HF_LIMIT_DB_SACD)},
        "inBand": {"how": ib["how"], "outRate": ib["outRate"], "binHz": ib["binHz"]},
        "aboveBand": {"n": int(sp.n), "binHz": sp.bin_hz, "averages": int(sp.averages)},
        "reasons": dict(ib["reasons"]),
    }


def _notes(rate: int, band, ib_how: str, out_rate: float, above_n: int, averages: int,
           tone_hz: Optional[float] = None) -> Dict[str, str]:
    lo, hi = float(band[0]), float(band[1])
    how = ("one transform over a whole number of the signal's periods, no window, every component on a bin"
           if ib_how == "exact" else
           "one flat-top (HFT248D) block over the record, its window-weighted mean taken off first so that a DC's "
           "lobe doesn't reach into the band: no whole number of periods fits")
    if ib_how != "exact" and tone_hz is not None:
        how += "; the tone is fitted and taken off before the window, and its level read from the fit"
    notes = {
        "inBand": (f"From {_X.num(lo, 'Hz')} to {_X.num(hi, 'Hz')} after decimating to {_X.num(out_rate, 'Hz')} "
                   f"(flat within {_X.num(PASS_FLAT_DB, 'dB')}, everything that would fold into the band "
                   f"{_X.num(REJECT_DB, 'dB')} or more down): {how}. The tone is read only where it stands "
                   f"{_X.num(SEEN_OVER_FLOOR_DB, 'dB')} over the local shaped floor; harmonics are judged against "
                   f"that floor the same way."),
        "lines": (f"The largest line within {_X.num(LINE_SHARE * 100, '%')} of half and of a quarter of the rate, "
                  f"read only where its peak stands {_X.num(SEEN_OVER_FLOOR_DB, 'dB')} over the local shaped floor; "
                  "otherwise the noise's own largest lobe gives a bound, with the floor's density beside it."),
        "aboveBand": (f"A Hann power average of the ±1 stream to half the rate, without decimating: {averages} blocks "
                      f"of {above_n} samples, 50 % overlap."),
        "hf40to100": ("Read as a band sum of the Hann power average from 40 to 100 kHz: the Scarlet Book's D.4 filters "
                      "and averaging are not reproduced in the specification, so this is not their figure."),
        "longTerm": (f"The largest {_X.num(LONG_TERM_S, 's')} running mean of the power after the 50 kHz low-pass "
                     f"of 9.2, as a sine's level: SB D.3.2 gives the limit, not the averaging."),
        "peakModulation": "SB D.3.1: (2N − 28)/28 for N ones in any 28 bits, at its largest, either sign.",
        "level": ("Levels in dB SA-CD (0 dB SA-CD a sine of peak 0.5 of full modulation); a power reads as the level "
                  "of a sine with that RMS. The tone's level and the long-term level are read after the 50 kHz "
                  "low-pass of 30 dB per octave of 9.2 (taken as a fifth-order Butterworth magnitude), applied in "
                  "arithmetic."),
    }
    if int(rate) != SACD_RATE:
        notes["level"] += (f" The Scarlet Book defines dB SA-CD at {_X.num(SACD_RATE / 1e6, 'MHz', n=5)}; at "
                           f"{_X.num(rate / 1e6, 'MHz', n=5)} it is used by convention (5.4).")
    return notes


def _worse(a, b):
    if a is None:
        return b
    if b is None:
        return a
    return max(a, b)


def stream_figures(bits: np.ndarray, rate: int, *, tone_hz: Optional[float] = None, period: int = 0,
                   band: Tuple[float, float] = (20.0, 20000.0),
                   lines_hz: Optional[Sequence[Sequence[float]]] = None) -> Dict[str, Any]:
    """A stream's own figures [design 5.5 "Every stream's own figures"], JSON-able (None where a figure has nothing to
    read):

    thdnDb           THD+N in the band against the tone (dB), after decimating; None without a tone, or where the
                     tone doesn't stand SEEN_OVER_FLOOR_DB over the local floor (reasons says so)
    noiseDbSacd      the noise in the band (tone and seen harmonics taken out; without a tone, the lines of
                     lines_hz), dB SA-CD; None under DUST_DB_SACD
    toneDbSacd       the tone's level, dB SA-CD, through [design 9.2]'s 50 kHz low-pass; None where the tone isn't
                     there
    hf40to100DbSacd  40 to 100 kHz as a band sum (see its note; the limit of [SA-CD Part 2 D.4] is -20 dB SA-CD)
    peakModulation   [SA-CD Part 2 D.3.1]'s modulation level at its largest, fraction of full modulation (20/28 is
                     the limit); peakModulationDbSacd the same as a sine's peak level
    longTermDbSacd   the long-term level standing in for [SA-CD Part 2 D.3.2]'s L-Level, dB SA-CD (limit +1.51)
    bandsDb          {"20-50k", "50-100k", "100k-half"}: power in each band, dB SA-CD
    halfRateLine, quarterRateLine
                     {"hz", "db", "seen", "underDb", "floorDbSacdHz"}: the largest line within 2 % of half and of a
                     quarter of the rate, dB SA-CD, where one stands clear of the shaped floor ("seen"); otherwise
                     hz and db are None and underDb is the bound (see _line_window)
    also harmonics [{"h", "hz", "dbc", "floorDbc", "seen"}], thdDb (the seen harmonics), meanDc (fraction of full
    modulation), limitsOk {"peakModulation", "longTerm", "hf40to100"}, inBand, aboveBand, reasons {figure: why it is
    None}, notes {...}.

    bits [n] reads one channel; [n, channels] reads each, under "channels" {"L", "R"} (or "0", "1", ...), with the
    top-level figures the larger of the channels' that have them (the worse for every limit and noise figure), and
    fromChannel naming the channel each came from; the harmonics are those of the channel whose THD is given. period
    is the signal's own period in DSD samples (0: none): with it the in-band record is a whole number of periods.
    lines_hz, one list per channel, gives the frequencies of a signal's own lines where it is not one sine (a pair, a
    multitone): without a tone_hz, their bins (their lobes, read windowed) are taken out of the noise.
    """
    chans = _channels(bits)
    if lines_hz is not None and len(lines_hz) != len(chans):
        raise ValueError(f"lines_hz: one list per channel ({len(chans)}), not {len(lines_hz)}")
    if np.asarray(bits).shape[0] < 2:
        raise ValueError("a stream of two samples or more")
    per = [_channel_figures(c, int(rate), tone_hz, int(period or 0), band, () if lines_hz is None else lines_hz[i])
           for i, c in enumerate(chans)]
    if len(per) == 1:
        res = dict(per[0])
    else:
        names = ("L", "R") if len(per) == 2 else tuple(str(i) for i in range(len(per)))
        res = {}
        frm: Dict[str, str] = {}
        why: Dict[str, str] = {}
        # Each top-level figure is the worse (larger) channel's, over the channels that have it: a channel without
        # the tone has no THD+N, so it never sets the stream's. fromChannel names the channel each came from.
        for k in ("thdnDb", "noiseDbSacd", "hf40to100DbSacd", "peakModulation", "peakModulationDbSacd",
                  "longTermDbSacd", "toneDbSacd", "thdDb"):
            have = [(p[k], n) for p, n in zip(per, names) if p[k] is not None]
            if have:
                res[k], frm[k] = max(have, key=lambda vn: vn[0])
            else:
                res[k] = None
                for p in per:
                    if k in p["reasons"]:
                        why[k] = p["reasons"][k]
                        break
        res["bandsDb"] = {name: functools.reduce(_worse, [p["bandsDb"][name] for p in per], None)
                          for name, _, _ in BANDS_HZ}
        for k in ("halfRateLine", "quarterRateLine"):
            seen = [(p[k], n) for p, n in zip(per, names) if p[k]["seen"]]
            if seen:
                res[k], frm[k] = max(seen, key=lambda dn: dn[0]["db"])
            else:     # no line in any channel: the weaker bound is the one that holds for both
                res[k], frm[k] = max(((p[k], n) for p, n in zip(per, names)),
                                     key=lambda dn: -math.inf if dn[0]["underDb"] is None else dn[0]["underDb"])
        # the harmonics listed are those of the channel whose THD is given (or THD+N, where no harmonic is seen)
        src = frm.get("thdDb", frm.get("thdnDb", names[0]))
        res["harmonics"] = per[names.index(src)]["harmonics"]
        frm["harmonics"] = src
        res["meanDc"] = max((p["meanDc"] for p in per), key=abs)
        res["limitsOk"] = {k: all(p["limitsOk"][k] for p in per) for k in per[0]["limitsOk"]}
        res["inBand"], res["aboveBand"] = per[0]["inBand"], per[0]["aboveBand"]
        res["fromChannel"] = frm
        res["reasons"] = why
        res["channels"] = {n: p for n, p in zip(names, per)}
    ib, ab = per[0]["inBand"], per[0]["aboveBand"]
    res["notes"] = _notes(int(rate), band, ib["how"], ib["outRate"], ab["n"], ab["averages"], tone_hz)
    return res


# --- Synchronous averages [design 5.5 "Averaging"] --------------------------------------------------------------------

def _stream_parts(s, channel: int):
    """(values, rate, period, start, stop) of a DsdStream (the signal proper, between lead and tail) or an array."""
    if hasattr(s, "bits") and hasattr(s, "rate"):
        b = np.asarray(s.bits)
        b = b[:, channel] if b.ndim == 2 else b
        stop = len(b) - int(s.tail)
        return _pm1(b[int(s.lead):stop]), float(s.rate), int(s.period)
    a = np.asarray(s)
    a = a[:, channel] if a.ndim == 2 else a
    return _pm1(a), None, 0


def sync_average(streams_or_bits, period: Optional[int] = None, *, rate: Optional[float] = None,
                 channel: int = 0) -> _S.Spec:
    """The synchronous average over the periods of a stream [design 5.5 "Averaging"; coherent averaging as in Lipshitz &
    Vanderkooy 2001, p.4 (b)]: the stream cut into whole periods from its start, averaged in step, and the spectrum of
    that one period (no window; every component of the period on a bin). What is locked to the period stays at its
    level; what is not falls by 10 log10 of the number of periods, 3 dB for each doubling. streams_or_bits: a DsdStream
    (its signal proper, between lead and tail; its own period and rate unless given), a bit array [n] or [n, channels]
    (channel), or a list of them, every whole period of each averaged together. The Spec's `averages` is the number of
    periods; its frequencies are in Hz when the rate is known, else in fractions of the rate (rate 1)."""
    items = streams_or_bits if isinstance(streams_or_bits, (list, tuple)) else [streams_or_bits]
    blocks = []
    fs = rate
    for s in items:
        x, r, p = _stream_parts(s, channel)
        p = int(period) if period else p
        if not p or p < 2:
            raise ValueError("a period of two samples or more is needed")
        fs = fs if fs is not None else r
        k = len(x) // p
        if k:
            blocks.append(x[:k * p].reshape(k, p))
    if not blocks:
        raise ValueError("no whole period to average")
    allb = np.vstack(blocks)
    return _S.vector_average(allb, float(fs) if fs else 1.0, "rect")


def seed_average(streams: Sequence[Any], *, length: Optional[int] = None, rate: Optional[float] = None,
                 channel: int = 0) -> _S.Spec:
    """The average over streams of the same signal made with different dither seeds [design 5.5 "Averaging"; as
    Hawksford, AES paper 5877, 2003, §5, p.12], sample by sample from the start of each signal proper, over the length
    they share (or `length`), and its spectrum (no window). The signal itself stays; a pattern the modulator locked into
    in one stream, which survives sync_average, does not survive this (it falls by 10 log10 of the number of streams).
    Two streams or more; DsdStreams or bit arrays."""
    if len(streams) < 2:
        raise ValueError("two streams or more")
    xs, fs = [], rate
    for s in streams:
        x, r, _ = _stream_parts(s, channel)
        xs.append(x)
        fs = fs if fs is not None else r
    n = min(len(x) for x in xs) if length is None else int(length)
    if n < 2 or any(len(x) < n for x in xs):
        raise ValueError("the streams share fewer samples than asked")
    return _S.vector_average(np.vstack([x[:n] for x in xs]), float(fs) if fs else 1.0, "rect")


def unlocked_drop_db(spec: _S.Spec) -> float:
    """What a synchronous average takes off what is not locked: 10 log10 of the blocks averaged (3 dB a doubling)."""
    return 10.0 * math.log10(max(1, int(spec.averages)))
