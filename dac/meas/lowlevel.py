"""Measurements beyond the standard, low-level and timing: [design 10.2] X6, X7, X8, X14, X15, X18, X22, X23, X24,
X26 and X27, with [design 8.3] and [design 7.5]: the low-level tone as a waveform, the staircase, a tone on an offset and
idle tones, the J-test, sidebands and skirts as jitter, the clock, balanced legs, repeatability, a pass at every rate,
the DAC's own noise and truncation inside the DAC.

None of these is labelled AES17 [design 10.2; design 0, rule 3]: every reading's `named` is empty. Every procedure is
`def name(inp: MeasInput) -> Result`, reads only the parts it names [design 7.6] and gives a dash with "not measured in
this run" for a part not played.

Parts read ([design 7.6]'s vocabulary, with the names this module adds marked +):

- x6_waveform: lowtone. x7_staircase: staircase. x8_offset: offset:<lsb>. x8_idle_tones: slow, slow:under (and any
  slow:<...> part, one per level of the slow sine), + floor (a 1 kHz tone at -80 dBFS, the floor of [design 10.2]'s
  last idle-tone item). x14_jtest: jtest, jtest:control. x15_jitter: hi:<hz>, mid:<hz> (+ hi:<hz>:<dB>, mid:<hz>:<dB>
  for the same tone at another level) and zero. x18_clock: every part with a fitted grid (stab:* in time order when
  their meta carries atS). + x22_legs: legs or legs:<x> (the hot leg on the left input, the cold on the right).
  x23_repeat: + rep:<n> parts, or record["repeat"]. x24_rates: + rate:<hz> parts (and rate:<hz>:<f> for a second
  frequency), or record["byRate"]. x26_own_noise: t60, zero. x27_truncation: trunc.

How each reads, where the design leaves room (each choice a named constant below), and where each comes from:

- Waveforms (X6, X7) are period averages on the DAC's grid (averaging in step, as [AP 2700 pp. 276-279] describes
  synchronous averaging), taken here (dac.clock.coherent.period_average) rather than from the split, whose period
  average gives the bins near the mains back to the remainder (the signal's own lines excepted: a 1 kHz tone sits on
  a USB frame rate and stays, marked; the staircase, with no line list, has bins there that would go). X6 says which
  frequency was played. The average is aligned with the signal as sent (its codes raised to the grid's rate,
  band-limited) by circular cross-correlation refined to a fraction of a sample: the program's own alignment.
- Lines locked to a signal's period (X8 offsets, X14, X27) are read from the exact spectrum of the grid record (whole
  periods, no window: every line on a bin, as [Dunn AN-5 p. 78] describes for a signal that repeats a whole number of
  times in the block). A line is seen when its bin's power stands LINE_SEEN_TIMES over the mean noise per bin about it
  (power in a bin of noise is exponential: noise alone passes that once in 500 million); otherwise it is a "<" bound
  at that threshold. The threshold is the program's own.
- Idle tones (X8): the slow sine of [Norsworthy & Rich 1993, section VI] (a sine of 1 Hz or slower stands in for a
  DC level swept up and down) and the tone under it are fitted with their frequencies, levels and phases free to move
  slowly (the grid is only as good as the clock's fit), their products on their known frequencies, and all taken off;
  what remains is band-limited from IDLE_HIGHPASS_HZ to the capture's reach with the mains multiples taken out. Each
  level (each slow part) is read three ways [design 10.2 X8]: its spectrum to the reach (lines over a running median
  floor, IDLE_SIGMAS of the averaged spectrum's scatter); and, in IDLE_OFFSET_BINS bins of the slow sine's offset,
  its waveform (kurtosis against what noise plus the signal's own dither would give, the dither known from the
  signal as sent; peak to RMS printed beside it, the measure of [Norsworthy & Rich 1993, section IV]) and its
  autocorrelation ([Norsworthy & Rich 1993, section III]; here against the median of the offset bins, so the noise's
  own colour cancels: what changes with the offset stands out). A pattern that is the same at every offset is no
  idle tone of [design 10.2]'s kind: it stays a fixed line, which the spectrum shows. The fit, the binning by offset
  and the kurtosis test are the program's own.
- Jitter (X15) is read from the remainder of the split (the tone and its listed lines taken off), in a four-term
  Blackman-Harris power average [Heinzel 2002, C.6]: lines in the skirt over the running median floor, each side's
  power summed over its lobe less the floor in it. The skirt as a density in seconds per root hertz counts both sides
  where both are in the band (doubles the lower side where the upper passes the band-edge) and is an upper bound:
  everything there is taken as jitter [Dunn AN-5 pp. 71-72, 129-130]. Its running total is integrated from the top of
  the span down, so it never rises with frequency, as [Dunn AN-5 p. 130]'s integrated curve is. A pair unequal as
  their own frequencies is converted side by side with each one's frequency [Dunn & Dennis 1994, 3.1, Model 2]. A
  pair whose upper side is past the band-edge (the high tone's) takes its symmetry from another tone's pair at the
  same offset (the mid-band tone for symmetry, [Dunn AN-5 p. 130]).
- Truncation (X27) [Dunn AN-5 p. 67]: on a period of a second or so every bin is a harmonic of the tone, so the bins
  near the mains multiples and USB frame rates are left out, and so is a line that stands at digital zero too (part
  zero, if played).
- The DAC's own noise (X26) is the output's noise less the signal's own dither noise from the analysis as sent over
  as many passes as the record held (up to OWN_NOISE_PASSES), by power [Dunn AN-5 p. 111]; where the difference is
  not OWN_SIGMAS times its scatter (the band's B T, the program's own estimate) it is a "<" bound.

Pages of [Dunn AN-5] and [AP 2700] are the printed page numbers.
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import assent as _A
from dac import filters as _F
from dac import levels as _L
from dac import spectra as _S
from dac import standing as _ST
from dac import text as _W
from dac import thresholds as _T
from dac.clock import coherent as _C
from dac.meas import aes17 as _A17
from dac.meas import grid_why
from dac.model import NOT_MEASURED, MeasInput, Part, PathCheck, Reading, Result, Series, dash

# ---- constants, each with its section -----------------------------------------------------------------------------------
# Each names its section of the design and its source where it has one. A value marked "a starting value" is the
# build's judgement, for the bench to set [design 15.2]; it has no publication behind it.

NOT_ANALYSED = "the part was not analysed onto the DAC's grid"   # the dash's words; the runner's reason follows
NO_PERIOD = "the record holds no whole period of the signal"
LOW_HZ = 20.0                          # [AES17 5.2.5]: bands start at 20 Hz
LINE_SEEN_TIMES = 20.0                 # a line's bin this many times the mean noise per bin about it is seen (13 dB);
#                                        a starting value (noise alone passes it with chance e^-20)
NOISE_BINS = 64                        # bins either side of a line the noise per bin is taken from (the program's own)
TONE_HARMONICS = 10                    # [design 10.2 X8, X27]: harmonics read ([design 8.3]'s list goes to the tenth)
INVERT_MARGIN = 1.05                   # X6, X7: the inverted correlation must beat the upright by this (a starting
#                                        value)
STAIRCASE_SIGMAS = 3.0                 # [design 10.2 X7]: a step is up (or down) when it stands this many of its
#                                        scatters clear (a starting value)
IDLE_OFFSET_BINS = 8                   # [design 10.2 X8]: the slow sine's offset read in this many equal bins (a
#                                        starting value)
IDLE_HIGHPASS_HZ = 20.0                # [design 10.2 X8]: the slow sine filtered off below here
IDLE_MAINS_HALF_HZ = 1.0               # mains multiples and USB frame rates taken out this far either side (the
#                                        program's own)
IDLE_SIGMAS = 6.0                      # [design 10.2 X8]: a spectrum line, waveform or autocorrelation departs this
#                                        far from noise's (a starting value)
IDLE_LAGS_S = 0.002                    # autocorrelation lags read, to this many seconds (a repeating pattern within it;
#                                        autocorrelation as [Norsworthy & Rich 1993, section III] uses it)
IDLE_SPECTRUM_HZ = 6.0                 # the level's spectrum resolution, about (a power of two in samples)
IDLE_FLOOR_BINS = 64                   # a running median over this many bins either side is the floor (the program's
#                                        own)
IDLE_SENT_PASSES = 2                   # passes of the signal as sent its dither statistics are read from
IDLE_MIN_SAMPLES = 2000                # an offset bin with fewer samples is not read
IDLE_REFINE_PASSES = 3                 # [design 10.2 X8]: passes moving each sent line's frequency before it is taken
#                                        off (the program's own fit, _free_fit)
IDLE_ENVELOPE_ORDER = 4                # ... and its level and phase free to move as a polynomial in time of this order
FLOOR_PART = "floor"                   # [design 10.2 X8]: the floor is quoted with 1 kHz at -80 dBFS, so no mute is
#                                        involved
FLOOR_DBFS = -80.0
JTEST_ORDERS = 12                      # [design 10.2 X14]: lines read at the tone +- k times the square wave's rate, k
#                                        to this (the odd harmonics of rate / 192 [Dunn AN-5 p. 131])
JTEST_SAME_DB = 6.0                    # a line in the J-test and its control within this is in both (a starting value)
JTEST_SPECTRUM_POINTS = 2048           # the J-test's spectrum is drawn with at most this many points, the peak of each
#                                        group of bins kept so the lines keep their height
# Views of the jtest page (app.plots.VIEWS["jtest"]): X14 draws "spectrum" and "sidebands", X15 "skirt"
VIEW_SPECTRUM, VIEW_SIDEBANDS, VIEW_SKIRT = "spectrum", "sidebands", "skirt"
JITTER_BIN_HZ = 1.0                    # [design 10.2 X15]: the skirt read with bins about this fine, the record
#                                        allowing
JITTER_SPAN_HZ = 5000.0                # [design 10.2 X15]: offsets read to here from the tone (a starting value;
#                                        printed)
JITTER_FROM_BINS = 6                   # ... and from this many bins (clear of the tone's own lobe in the remainder)
JITTER_WINDOW = "blackmanharris"       # [design 10.2 X15; Dunn & Dennis 1994, 3.2]: a wide-dynamic-range window, its
#                                        side lobes at -92 dB [Heinzel 2002, C.6], far under what is read
JITTER_FLOOR_BINS = 64
JITTER_FALSE = 1e-9                    # the chance per bin noise alone stands over a line's threshold (a starting
#                                        value)
JITTER_SYMMETRY_DB = 1.0               # [design 10.2 X15]: a pair within this is symmetric (a starting value)
JITTER_SCALE_DB = 2.0                  # [design 10.2 X15]: sidebands scale with the tone's frequency and level within
#                                        this (a starting value)
JITTER_SAME_OFFSET_BINS = 3            # sidebands of two tones within this many bins are at the same offset
OWN_NOISE_PASSES = 16                  # [design 10.2 X26]: passes of the signal as sent its noise is read over, at most
OWN_SIGMAS = 3.0                       # [design 10.2 X26]: the difference stands this many scatters clear, else a bound
#                                        (a starting value)
TRUNC_AVERAGES = 256                   # [design 10.2 X27; Dunn AN-5 p. 67]: the spectrum averaged this many times
TRUNC_SHOWN = 10                       # the strongest this many are given as readings
UNIT_DB = "dB"
UNIT_DBC = "dBc"
UNIT_DBV = "dBV"
UNIT_DBFS = "dBFS"
UNIT_LSB = "LSB"
# X8: offsets as fractions of the full-scale peak code, as the Audio Precision's Sine+Offset waveform states them
# [AP 2700 p. 106]. Not AES17's "FS", which is an RMS level only [AES17 3.12.2 NOTE 2]: half of the peak code is
# 0.707 FS.
UNIT_FS = _L.FRACTION_OF_PEAK
UNIT_NS = "ns"
CHANNELS = ("L", "R")


# ---- jitter arithmetic ---------------------------------------------------------------------------------------------------
# [design 10.2 X15; design Appendix B; design T25]. The formulas are Dunn's: [Dunn AN-5 p. 23, eq. 8 and 9],
# [Dunn 1992, 3.2, eq. 1] and [Dunn & Dennis 1994, 3.1].

def sideband_db(f_hz: float, j_peak_s: float) -> float:
    """Each sideband of sinusoidal jitter of peak J on a tone of f, dB under the tone: 20 log10(pi f J)
    [Dunn AN-5 p. 23, eq. 8; Dunn 1992, 3.2, eq. 1; Dunn & Dennis 1994, 3.1, Model 1]. The sources write it
    20 log10(J w / 4) with J peak to peak and w = 2 pi f, the same figure; 500 ps peak to peak on 20 kHz gives -96.1 dB
    [Dunn 1992, 3.2]."""
    return 20.0 * math.log10(math.pi * float(f_hz) * float(j_peak_s))


def pair_db(f_hz: float, j_rms_s: float) -> float:
    """A pair of sidebands summed (or a skirt against noise), from RMS jitter J: 20 log10(2 pi f J)
    [Dunn AN-5 p. 23, eq. 9], which writes it 20 log10(J f) - 104 dB with J in nanoseconds and f in kilohertz (the
    same figure: 20 log10(2 pi 10^-6) is -104.0 dB)."""
    return 20.0 * math.log10(2.0 * math.pi * float(f_hz) * float(j_rms_s))


def peak_from_sideband(f_hz: float, db: float) -> float:
    """The peak sinusoidal jitter, seconds, one sideband of `db` under a tone of f shows: sideband_db turned round."""
    return 10.0 ** (float(db) / 20.0) / (math.pi * float(f_hz))


def rms_from_pair(f_hz: float, db: float) -> float:
    """The RMS jitter, seconds, a pair summed to `db` under a tone of f shows: pair_db turned round."""
    return 10.0 ** (float(db) / 20.0) / (2.0 * math.pi * float(f_hz))


def own_frequency_db(f_hz: float, fj_hz: float, j_peak_s: float) -> Tuple[float, float]:
    """(below, above): sidebands of a DAC that delivers a charge per sample, each going with its own frequency
    instead of the tone's [Dunn & Dennis 1994, 3.1, Model 2; Dunn AN-5 pp. 27-28, eq. 11]: 20 log10(pi (f -+ fj) J),
    J peak."""
    return sideband_db(float(f_hz) - float(fj_hz), j_peak_s), sideband_db(float(f_hz) + float(fj_hz), j_peak_s)


def peak_from_pair(f_hz: float, offset_hz: float, below_db: Optional[float], above_db: Optional[float], *,
                   own_frequency: bool = False) -> Optional[float]:
    """The peak sinusoidal jitter, seconds, a pair of sidebands at f -+ offset shows (either side may be None: not
    used). Symmetric, each side goes with the tone's frequency: J from the sides' mean power, 20 log10(pi f J). Unequal
    as their own frequencies (a DAC delivering a charge per sample), each side goes with its own, 20 log10(pi (f -+
    offset) J): each side converted so [Dunn & Dennis 1994, 3.1, Model 2], and the J values averaged (the
    averaging is the program's own)."""
    sides = [(db, float(f_hz) + sgn * float(offset_hz)) for db, sgn in ((below_db, -1.0), (above_db, 1.0))
             if db is not None]
    if not sides:
        return None
    if own_frequency:
        js = [10.0 ** (db / 20.0) / (math.pi * f) for db, f in sides if f > 0]
        return float(np.mean(js)) if js else None
    amp = math.sqrt(float(np.mean([10.0 ** (db / 10.0) for db, _ in sides])))
    return amp / (math.pi * float(f_hz))


def jitter_density(f_hz: float, rel_density: np.ndarray) -> np.ndarray:
    """Seconds per root hertz from a skirt's power per hertz (both sides summed) over the tone's power: all of it taken
    as phase, S_tau = S / (2 pi f)^2, pair_db per hertz turned round. An upper bound: noise added to the tone counts as
    jitter too [Dunn AN-5 pp. 71-72, 129-130]."""
    rel = np.clip(np.asarray(rel_density, dtype=float), 0.0, None)
    return np.sqrt(rel) / (2.0 * math.pi * float(f_hz))


def running_total(offsets_hz: np.ndarray, density_s_rthz: np.ndarray) -> np.ndarray:
    """RMS jitter, seconds, from each offset to the top of the span: the density squared integrated downwards, so the
    total never rises with frequency, as [Dunn AN-5 p. 72, p. 130]'s integrated curve is (the total from the frequency
    on the axis to the right-hand limit). Offsets in rising order; each point stands for its cell (spacing between
    neighbours)."""
    f = np.asarray(offsets_hz, dtype=float)
    d = np.asarray(density_s_rthz, dtype=float)
    if f.ndim != 1 or f.shape != d.shape:
        raise ValueError("offsets and density are one array each, of one length")
    if f.size == 0:
        return f.copy()
    if np.any(np.diff(f) <= 0):
        raise ValueError("offsets must rise")
    cell = np.gradient(f) if f.size > 1 else np.ones(1)
    s = np.clip(d, 0.0, None) ** 2 * cell
    return np.sqrt(np.cumsum(s[::-1])[::-1])


# ---- small arithmetic ---------------------------------------------------------------------------------------------------

def _db10(p) -> Optional[float]:
    try:
        p = float(p)
    except (TypeError, ValueError):
        return None
    return 10.0 * math.log10(p) if p > 0.0 and math.isfinite(p) else None


def _k(v: float) -> str:
    """A number for a machine key: whole numbers without a point, else up to three decimals."""
    v = float(v)
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:.3f}".rstrip("0").rstrip(".")


def _hz(f: float) -> str:
    return _W.num(f, "Hz", n=4) if f < 999.5 else _W.num(f / 1000.0, "kHz", n=4)


def _gamma_cdf(x: float, k: int) -> float:
    """P(Gamma(k, 1) <= x) for whole k: 1 - e^-x sum_{j<k} x^j / j! (the Erlang distribution's cumulative function;
    standard statistics, no source in the program's list)."""
    if x <= 0:
        return 0.0
    j = np.arange(k, dtype=float)
    lf = np.concatenate(([0.0], np.cumsum(np.log(np.arange(1, k, dtype=float))))) if k > 1 else np.zeros(1)
    lt = -x + j * math.log(x) - lf
    m = float(lt.max())
    return 1.0 - math.exp(m) * float(np.sum(np.exp(lt - m)))


def _gamma_times(k: float, p: float) -> Tuple[float, float]:
    """For an average of k bins of noise (each exponential), (the level over the mean that noise passes with
    chance p, the median over the mean), both by bisection on the gamma distribution of whole shape k. The thresholds
    built on it are the program's own."""
    k = max(1, int(round(k)))

    def quantile(q: float) -> float:
        lo, hi = 0.0, k + 60.0 * math.sqrt(k) + 60.0
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            if _gamma_cdf(mid, k) < q:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi) / k

    return quantile(1.0 - p), quantile(0.5)


def _running_median(p: np.ndarray, half: int) -> np.ndarray:
    """The median of each bin's neighbourhood (half bins either side; shorter at the ends): the program's own floor
    estimate, which a line does not lift."""
    n = len(p)
    if n == 0:
        return p.copy()
    half = max(1, min(int(half), max(1, (n - 1) // 2)))
    pad = np.concatenate([p[half:0:-1], p, p[-2:-half - 2:-1]]) if n > half + 1 else p
    if len(pad) < 2 * half + 1:
        return np.full(n, float(np.median(p)))
    win = np.lib.stride_tricks.sliding_window_view(pad, 2 * half + 1)
    med = np.median(win, axis=1)
    return med[:n] if len(med) >= n else np.concatenate([med, np.full(n - len(med), med[-1])])


def _exact(x: np.ndarray) -> np.ndarray:
    """The record's spectrum as peak amplitudes with cosine phase at sample 0 (2 X / n, DC and an even length's top
    bin not doubled): a sinusoid on a bin reads its own amplitude and phase. Whole periods and no window, as
    [Dunn AN-5 p. 78] describes for a signal that repeats a whole number of times in the block."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    X = np.fft.rfft(x) * (2.0 / n)
    X[0] *= 0.5
    if n % 2 == 0:
        X[-1] *= 0.5
    return X


def _noise_per_bin(P: np.ndarray, b: int, lines: set, half: int = NOISE_BINS, lo_bin: int = 1) -> Optional[float]:
    """The mean power per bin of the bins about b that are not lines (power as the record's RMS^2: |X|^2 / 2)."""
    i0, i1 = max(lo_bin, b - half), min(len(P) - 1, b + half)
    idx = [i for i in range(i0, i1 + 1) if i not in lines]
    if len(idx) < 4:
        return None
    return float(np.mean(P[idx]))


# ---- parts, channels, scales --------------------------------------------------------------------------------------------

def _dac(inp: MeasInput) -> Dict[str, Any]:
    return dict(inp.settings.get("dac") or {})


def _band_edge(inp: MeasInput) -> float:
    v = _dac(inp).get("bandEdge")
    return float(v) if v else _T.UPPER_BAND_EDGE_HZ


def _mains(inp: MeasInput) -> Tuple[float, ...]:
    v = inp.settings.get("mainsHz")
    return (float(v),) if v else tuple(_T.MAINS_HZ)


def _driven(part: Part) -> List[str]:
    chans = str(getattr(part.spec, "channels", "LR") or "LR")
    return [c for c in CHANNELS if c in chans] or list(CHANNELS)


def _not_ready(part: Part, *, period: bool = False, split: bool = False) -> Optional[str]:
    """Why the part can't be read here, or None."""
    if part.grid is None or (split and part.split is None):
        why = grid_why(part)
        return f"{NOT_ANALYSED}: {why}" if why else NOT_ANALYSED
    if period and (int(part.grid.period) <= 0 or int(part.grid.periods) < 1):
        return NO_PERIOD
    return None


def _x(part: Part, ch: str) -> np.ndarray:
    return np.asarray(part.grid.left if ch == "L" else part.grid.right, dtype=float)


def _reach(part: Part) -> float:
    """The highest frequency read: 0.45 of the capture rate (dac.filters.highpass_top, [design 2.3]), under half the
    grid's rate."""
    return min(_F.highpass_top(part.capture.fs), part.grid.fs / 2.0)


def _ratio(part: Part) -> int:
    """Grid samples per DAC frame (the grid is a whole multiple of the DAC's rate, [design 8.2])."""
    return max(1, int(round(part.grid.fs / float(part.spec.rate))))


def _tone_line(part: Part, ch: str):
    """The sent signal's strongest tone on a channel, or None."""
    ls = [ln for ln in getattr(part.sent, "lines", ()) or () if ln.channel == ch and ln.role == "tone"
          and ln.amp > 0 and ln.freq > 0]
    return max(ls, key=lambda ln: float(ln.amp)) if ls else None


def _record_bin(part: Part, ln) -> Optional[int]:
    """The bin of the grid record a line of the signal's period lands on."""
    if int(part.grid.period) <= 0:
        return None
    if ln.cycles > 0:
        return int(ln.cycles) * int(part.grid.periods)
    n = len(part.grid.left)
    u = float(ln.freq) * n / part.grid.fs
    return int(round(u)) if abs(u - round(u)) < 1e-6 else None


def _fs_rms_v(inp: MeasInput) -> Optional[float]:
    """The RMS volts of a full-scale sine when known: settings dac.fullScaleV, else L2 over L1 [design 9.1]."""
    v = _dac(inp).get("fullScaleV")
    try:
        if v and float(v) > 0:
            return float(v)
    except (TypeError, ValueError):
        pass
    if inp.l2_v and inp.l2_v > 0 and inp.l1_dbfs is not None:
        return float(inp.l2_v) / 10.0 ** (float(inp.l1_dbfs) / 20.0)
    return None


def _fit_of(part: Part, ch: str, freq: float, role: Optional[str] = None):
    if part.split is None:
        return None
    for lf in part.split.lines.get(ch, []):
        if abs(float(lf.line.freq) - freq) <= max(1e-6, 1e-9 * freq) and (role is None or lf.line.role == role):
            return lf
    return None


def _gain_peak(part: Part, ch: str) -> Optional[float]:
    """Volts peak per full scale from the part's tone: the fitted line over its amplitude as sent."""
    ln = _tone_line(part, ch)
    if ln is None:
        return None
    lf = _fit_of(part, ch, float(ln.freq), "tone")
    if lf is not None and lf.amp_v > 0:
        return float(lf.amp_v) / float(ln.amp)
    b = _record_bin(part, ln)
    if b is None:
        return None
    X = _exact(_x(part, ch))
    return float(abs(X[b])) / float(ln.amp) if b < len(X) else None


def _value(key, label, value, unit, ch, *, reason, notes=(), bound=None) -> Reading:
    if value is None or not math.isfinite(float(value)):
        return dash(key, label, unit, reason, channel=ch, notes=tuple(notes))
    return Reading(key=key, label=label, value=float(value), unit=unit, channel=ch, bound=bound, notes=tuple(notes))


def _drawn(series: Series) -> Series:
    """A measured trace none of whose points is a reading, said so where it is built (dac.meas.aes17.linked), so a point
    that happens to equal a reading is never taken for it when the clock's gate dashes that reading [design 8.4]."""
    return _A17.linked(series, [None] * len(series.x))


def _zero_unfit(part: Part) -> Optional[str]:
    """Why a part played as digital zero is no idle reference, or None: digital zero is dither alone [AES17 3.14], and
    all-zero codes may mute the DAC or stop its modulator, so nothing seen there is not nothing there."""
    if _A17.dithered_zero(part.spec):
        return None
    return ("digital zero was played as all-zero codes, without dither" if part.spec.kind == "zero" else
            "the signal played as digital zero is more than dither")


def _absent(res: Result, key: str, label: str, unit: str, reason: str) -> Result:
    res.readings.append(dash(key, label, unit, reason))
    res.summary = f"{label}: {reason}."
    return res


def _characterisation(inp: MeasInput):
    if not inp.analyzer:
        return None
    from dac.capture import own_figures            # imported here so the module loads lightly
    try:
        return own_figures(inp.analyzer, inp.settings)
    except (KeyError, TypeError, ValueError):
        return None


def _suffix(name: str, prefix: str) -> str:
    return name[len(prefix):].lstrip(":")


# ---- aligned period averages (X6, X7) -----------------------------------------------------------------------------------
# Averaging in step as [AP 2700 pp. 276-279] describes it; the alignment with the signal as sent is the program's own.

def _sent_up(part: Part, ch: str) -> np.ndarray:
    """One period of the signal as sent (codes of a looped signal, else its ideal) in LSBs, raised to the grid's rate
    band-limited (its spectrum zero-padded), as the grid's period average holds it."""
    sig = part.sent
    c = "LR".index(ch)
    src = sig.codes if sig.looped else sig.ideal
    s = np.asarray(src, dtype=float)[:, c]
    p = len(s)
    pg = int(part.grid.period)
    S = np.fft.rfft(s)
    if p % 2 == 0:
        S[-1] *= 0.5                       # an even period's top bin splits between its two images
    T = np.zeros(pg // 2 + 1, dtype=complex)
    m = min(len(S), len(T))
    T[:m] = S[:m]
    if p % 2 == 0 and pg > p:
        T[p // 2] = S[-1]                  # the split bin's positive image; the negative one is implied
    return np.fft.irfft(T, pg) * (pg / float(p))


def _shift(x: np.ndarray, lag: float) -> np.ndarray:
    """x moved earlier by lag samples, circularly, band-limited (a fraction of a sample allowed)."""
    n = len(x)
    X = np.fft.rfft(x)
    k = np.arange(len(X))
    return np.fft.irfft(X * np.exp(2j * np.pi * k * lag / n), n)


def _aligned(part: Part, ch: str) -> Dict[str, Any]:
    """The grid's period average aligned with the signal as sent: {"avg" (volts), "sent" (LSB), "lag" (grid samples
    the capture runs late), "scale" (volts per LSB), "inverted", "periods", "noise_v" (scatter of the average per
    sample, volts)}."""
    g = part.grid
    pg, per = int(g.period), int(g.periods)
    x = _x(part, ch)
    avg = _C.period_average(x, pg)
    sent = _sent_up(part, ch)
    a0, s0 = avg - avg.mean(), sent - sent.mean()
    c = np.fft.irfft(np.fft.rfft(a0) * np.conj(np.fft.rfft(s0)), pg)
    # A half-wave symmetric signal (a plain tone) correlates as well inverted as half a period on: the two can't be
    # told apart, so an inversion is claimed only when it correlates clearly better (INVERT_MARGIN).
    inverted = abs(float(c.min())) > INVERT_MARGIN * abs(float(c.max()))
    cc = -c if inverted else c
    i = int(np.argmax(cc))
    y0, y1, y2 = cc[(i - 1) % pg], cc[i], cc[(i + 1) % pg]
    den = y0 - 2.0 * y1 + y2
    frac = 0.5 * (y0 - y2) / den if den < 0 else 0.0
    lag = i + float(np.clip(frac, -0.5, 0.5))
    al = _shift(avg, lag)
    a1 = al - al.mean()
    scale = float(np.dot(a1, s0) / np.dot(s0, s0)) if np.dot(s0, s0) > 0 else float("nan")
    resid = x[: per * pg] - np.tile(avg, per)
    noise = float(np.std(resid)) / math.sqrt(per - 1) if per > 1 else float("nan")
    return {"avg": al, "sent": sent, "lag": lag, "scale": scale, "inverted": inverted, "periods": per,
            "noise_v": noise}


def _ms_axis(part: Part) -> List[float]:
    return [1000.0 * i / part.grid.fs for i in range(int(part.grid.period))]


# ---- X6 the low-level tone as a waveform -------------------------------------------------------------------------------

X6_DEFINED_HZ = 1000.0                 # [design 5.3]: the low-level tone is defined at 1 kHz
#                                        (dac.signals.exact.LOWLEVEL_HZ)


def _x6_frequency_notes(part: Part, ln) -> List[str]:
    """Which frequency the low-level tone was played at: 1 kHz as [design 5.3] defines it, or another (the part's
    spec, else its sent tone); at a USB frame rate [design 5.1], that USB frame noise there averages in with it."""
    f = getattr(part.spec, "freq", None)
    f = float(f) if f is not None else (float(ln.freq) if ln is not None else X6_DEFINED_HZ)
    if abs(f - X6_DEFINED_HZ) < 1e-6:
        out = [f"Played at {_hz(f)}, as specification 5.3 defines the low-level tone."]
    else:
        out = [f"Played at {_hz(f)}, not at the {_hz(X6_DEFINED_HZ)} specification 5.3 defines the low-level tone at."]
    if any(abs(f - u) < 1e-6 for u in _T.USB_FRAME_HZ):
        out.append(f"{_hz(f)} is also a USB frame rate: noise from the USB frames there averages in step with the "
                   f"tone and can't be told from it.")
    return out


def x6_waveform(inp: MeasInput) -> Result:
    """[design 10.2 X6]: the low-level tone (lowtone) as a waveform averaged in step [AP 2700 pp. 276-279], aligned
    with the signal as sent; its level, how far its shape stands from the codes sent (RMS, LSB), and the averages. The
    design takes the measurement from the SBAF posting standards, which have no key in the program's list."""
    res = Result("lowlevel.x6_waveform")
    label = "Low-level tone as a waveform"
    if not inp.has("lowtone"):
        return _absent(res, "lowtone", label, UNIT_DBV, NOT_MEASURED)
    part = inp.part("lowtone")
    why = _not_ready(part, period=True)
    if why:
        return _absent(res, "lowtone", label, UNIT_DBV, why)
    fs_v = _fs_rms_v(inp)
    rec: Dict[str, Any] = {}
    for ch in _driven(part):
        al = _aligned(part, ch)
        scale = al["scale"]
        ln = _tone_line(part, ch)
        A = _exact(al["avg"])
        amp = float(abs(A[int(ln.cycles)])) if ln is not None and 0 < ln.cycles < len(A) else None
        dbv = _db10(amp * amp / 2.0) if amp else None
        notes = [f"Averaged in step over {al['periods']} periods of {int(part.grid.period)} samples on the "
                 f"{_W.num(part.grid.fs, 'Hz')} grid, aligned with the codes sent."] + _x6_frequency_notes(part, ln)
        if al["inverted"]:
            notes.append("The output is inverted against the codes sent: the waveform is shown turned back.")
        res.readings.append(_value("lowtone", label, dbv, UNIT_DBV, ch, reason="no tone seen", notes=notes))
        res.readings.append(_value("lowtoneDbfs", "Low-level tone, level", None if dbv is None or not fs_v
                                   else dbv - 20.0 * math.log10(fs_v), UNIT_DBFS, ch,
                                   reason="the DAC's full-scale output is not known"))
        err = None
        if math.isfinite(scale) and scale != 0:
            w = al["avg"] / scale
            err = float(np.sqrt(np.mean(((w - w.mean()) - (al["sent"] - al["sent"].mean())) ** 2)))
        res.readings.append(_value("lowtoneShape", "Low-level tone, shape against the codes sent (RMS)", err,
                                   UNIT_LSB, ch, reason="no tone seen to scale the waveform by",
                                   notes=("The averaged waveform scaled to the codes sent; what remains is its "
                                          "departure from their band-limited shape, noise included.",)))
        res.readings.append(Reading(key="lowtoneAverages", label="Periods averaged in step", value=float(al["periods"]),
                                    unit="", channel=ch))
        if math.isfinite(scale) and scale != 0:
            t = _ms_axis(part)
            res.series.append(_drawn(Series(key=f"lowtone:{ch}", label=f"Averaged output, {ch}", view="waveform", x=t,
                                            y=[float(v) for v in al["avg"] / scale], x_unit="ms", y_unit=UNIT_LSB,
                                            channel=ch)))
            res.series.append(Series(key=f"lowtoneSent:{ch}", label="As sent", view="waveform", x=t,
                                     y=[float(v) for v in al["sent"]], x_unit="ms", y_unit=UNIT_LSB, channel=ch,
                                     role="as sent"))
        rec[ch] = {"lagSamples": al["lag"], "voltsPerLsb": scale, "periods": al["periods"], "inverted": al["inverted"]}
    res.record = {"lowtone": rec}
    r = res.reading("lowtone")
    res.summary = f"Low-level tone averaged in step: {r.words()}." if r else "Low-level tone."
    return res


# ---- X7 the staircase ---------------------------------------------------------------------------------------------------

def x7_staircase(inp: MeasInput) -> Result:
    """[design 10.2 X7]: the staircase averaged in step, each step's level in LSB (its square wave's half difference,
    read in the middle half of each half-cycle, scaled by the line through all of them) and whether it is monotonic.
    The signal is the Audio Precision's monotonicity waveform, read as it says (unequal steps are non-linearity, a
    reversal is non-monotonicity) [AP 2700 pp. 113-114]; the step reading and the check are the program's own: its
    word is "confirmed" when every step rises by STAIRCASE_SIGMAS of its scatter, "failed" when one falls by that
    much, else "cannot tell"."""
    from dac.signals import exact as _X           # the staircase's definition (steps and cycles)
    res = Result("lowlevel.x7_staircase")
    label = "Staircase, step level"
    if not inp.has("staircase"):
        return _absent(res, "staircaseSmallestStep", label, UNIT_LSB, NOT_MEASURED)
    part = inp.part("staircase")
    why = _not_ready(part, period=True)
    if why:
        return _absent(res, "staircaseSmallestStep", label, UNIT_LSB, why)
    if int(part.grid.periods) < 2:
        return _absent(res, "staircaseSmallestStep", label, UNIT_LSB, "fewer than two periods: no scatter to judge by")
    steps, cycles = _X.STAIRCASE_STEPS, _X.STAIRCASE_CYCLES
    r = _ratio(part)
    rec: Dict[str, Any] = {}
    words = []
    for ch in _driven(part):
        codes = np.asarray(part.sent.codes, dtype=np.int64)[:, "LR".index(ch)]
        h = int(np.argmax(codes != codes[0])) if np.any(codes != codes[0]) else 0
        if h <= 0:
            res.readings.append(dash("staircaseSmallestStep", label, UNIT_LSB, "no square wave in the codes sent",
                                     channel=ch))
            continue
        al = _aligned(part, ch)
        avg = al["avg"] * (-1.0 if al["inverted"] else 1.0)
        hs = h * r
        q0, q1 = hs // 4, hs - hs // 4
        lev = np.zeros((steps, cycles))
        for a in range(steps):
            for j in range(cycles):
                s0 = (a * 2 * cycles + 2 * j) * hs
                up = avg[s0 + q0: s0 + q1]
                dn = avg[s0 + hs + q0: s0 + hs + q1]
                lev[a, j] = 0.5 * (float(up.mean()) - float(dn.mean()))
        lv = lev.mean(axis=1)
        a_idx = np.arange(1, steps + 1, dtype=float)
        scale = float(np.dot(a_idx, lv) / np.dot(a_idx, a_idx))
        if not scale > 0:
            res.readings.append(dash("staircaseSmallestStep", label, UNIT_LSB, "no staircase seen", channel=ch))
            continue
        lsb = lv / scale
        sd = float(np.sqrt(np.mean(np.var(lev, axis=1, ddof=1)))) / math.sqrt(cycles) / scale
        d = np.diff(np.concatenate([[0.0], lsb]))
        sd_d = math.sqrt(2.0) * sd
        for a in range(steps):
            res.readings.append(Reading(key=f"staircase:{a + 1}", label=f"Staircase, step ±{a + 1} LSB",
                                        value=float(lsb[a]), unit=UNIT_LSB, channel=ch))
        res.readings.append(Reading(key="staircaseSmallestStep", label="Staircase, smallest rise between steps",
                                    value=float(d.min()), unit=UNIT_LSB, channel=ch,
                                    notes=(f"Each step's scatter {_W.num(sd, 'LSB')}.",)))
        res.readings.append(Reading(key="staircaseWorstError", label="Staircase, largest step error",
                                    value=float(np.max(np.abs(lsb - a_idx))), unit=UNIT_LSB, channel=ch,
                                    notes=("Against the line through every step (the DAC's gain taken off).",)))
        falls = [a + 1 for a in range(steps) if d[a] < -STAIRCASE_SIGMAS * sd_d]
        unsure = [a + 1 for a in range(steps) if abs(d[a]) <= STAIRCASE_SIGMAS * sd_d]
        if falls:
            word = "failed"
            detail = (f"{ch}: not monotonic: the step to ±{falls[0]} LSB falls by {_W.num(-d[falls[0] - 1], 'LSB')} "
                      f"(scatter {_W.num(sd_d, 'LSB')}).")
        elif unsure:
            word = "cannot tell"
            detail = (f"{ch}: the step to ±{unsure[0]} LSB rises by {_W.num(d[unsure[0] - 1], 'LSB')}, within "
                      f"{_W.num(STAIRCASE_SIGMAS)} times its scatter ({_W.num(sd_d, 'LSB')}).")
        else:
            word = "confirmed"
            detail = (f"{ch}: monotonic: every step rises, the least by {_W.num(float(d.min()), 'LSB')} (scatter "
                      f"{_W.num(sd_d, 'LSB')}).")
        words.append(word)
        res.checks.append(PathCheck(name="staircase monotonic", word=word, detail=detail,
                                    figures={"channel": ch, "levelsLsb": [float(v) for v in lsb],
                                             "risesLsb": [float(v) for v in d], "scatterLsb": sd_d}))
        res.series.append(_A17.linked(Series(key=f"staircase:{ch}", label=f"Step level, {ch}", view="staircase",
                                             x=[float(v) for v in a_idx], y=[float(v) for v in lsb], x_unit="step",
                                             y_unit=UNIT_LSB, channel=ch, kind="points"),
                                      [f"staircase:{a + 1}" for a in range(steps)]))
        res.series.append(Series(key=f"staircaseSent:{ch}", label="As sent", view="staircase",
                                 x=[float(v) for v in a_idx], y=[float(v) for v in a_idx], x_unit="step",
                                 y_unit=UNIT_LSB, channel=ch, role="as sent"))
        res.series.append(_drawn(Series(key=f"staircaseWave:{ch}", label=f"Averaged output, {ch}", view="waveform",
                                        x=_ms_axis(part), y=[float(v) for v in avg / scale], x_unit="ms", y_unit=UNIT_LSB,
                                        channel=ch)))
        rec[ch] = {"levelsLsb": [float(v) for v in lsb], "risesLsb": [float(v) for v in d], "scatterLsb": sd_d,
                   "word": word, "voltsPerLsb": scale, "periods": al["periods"]}
    res.record = {"staircase": rec}
    res.summary = ("Staircase: " + ", ".join(sorted(set(words))) + ".") if words else "Staircase: not read."
    return res


# ---- X8 a small tone on an offset ---------------------------------------------------------------------------------------

def _tone_reading(part: Part, ch: str, edge: float) -> Optional[Dict[str, Any]]:
    """A tone part read from the exact spectrum of whole periods [Dunn AN-5 p. 78]: the tone (V peak), harmonics
    seen, THD (power ratio, or its bound), noise in the band (V^2) without the tone and harmonics. The program's own
    reading."""
    ln = _tone_line(part, ch)
    if ln is None:
        return None
    b = _record_bin(part, ln)
    X = _exact(_x(part, ch))
    if b is None or not 0 < b < len(X):
        return None
    fs, n = part.grid.fs, len(_x(part, ch))
    P = np.abs(X) ** 2 / 2.0
    top = min(_reach(part), edge)
    hb = [h * b for h in range(2, TONE_HARMONICS + 1) if h * b * fs / n < top]
    lines = {b, *hb}
    f = np.arange(len(X)) * fs / n
    band = (f >= LOW_HZ) & (f <= top)
    band[list(lines)] = False
    band[0] = False
    noise = float(np.sum(P[band]))
    npb = noise / max(1, int(np.count_nonzero(band)))
    seen = [(h, float(P[hb_])) for h, hb_ in zip(range(2, TONE_HARMONICS + 1), hb) if P[hb_] > LINE_SEEN_TIMES * npb]
    tone = float(P[b])
    if seen:
        thd, bound = sum(p for _, p in seen) / tone, None
    else:
        thd, bound = LINE_SEEN_TIMES * npb * max(1, len(hb)) / tone, "<"
    return {"tone_v": math.sqrt(2.0 * tone), "tone_dbv": _db10(tone), "thd_db": _db10(thd), "thd_bound": bound,
            "noise_dbv": _db10(noise), "harmonics": {h: _db10(p / tone) for h, p in seen}, "freq": float(ln.freq)}


def _fs_output_v(inp: MeasInput) -> Tuple[Optional[float], str]:
    """The RMS volts of a full-scale sine at the output and where it came from: L2 raised by L1 when this run's record
    holds both (measured, [design 9.1]), else settings dac.fullScaleV (stated); (None, "") when neither is known."""
    if inp.l2_v and inp.l2_v > 0 and inp.l1_dbfs is not None:
        return float(inp.l2_v) / 10.0 ** (float(inp.l1_dbfs) / 20.0), "from L2 at L1"
    v = _dac(inp).get("fullScaleV")
    try:
        if v and float(v) > 0:
            return float(v), "from the full-scale output stated in the settings"
    except (TypeError, ValueError):
        pass
    return None, ""


def _offset_of(part: Part, sfx: str) -> Dict[str, Any]:
    """A part's offset, in fractions of full scale as [AP 2700 p. 106] states it: asked so (spec param 'offset'), else
    offset_lsb over 2**(bits-1), else the part's name (offset:<lsb>); as played, the mean of the signal as sent over its
    period (an offset whose sum with the tone would pass full scale is lowered, dac.signals.exact). {"asked", "played"
    (fractions of full scale), "lsb" (as played), "bits"}."""
    sp = part.spec
    bits = int(getattr(sp, "bits", 24) or 24)
    fs = float(2 ** (bits - 1))
    asked = None
    try:
        if sp.p("offset") is not None:
            asked = float(sp.p("offset"))
        elif sp.p("offset_lsb") is not None:
            asked = float(sp.p("offset_lsb")) / fs
        else:
            asked = float(sfx) / fs
    except (TypeError, ValueError):
        asked = None
    played = asked
    sent = getattr(part, "sent", None)
    ideal = getattr(sent, "ideal", None)
    if ideal is not None and np.size(ideal):
        drv = _driven(part)
        col = np.asarray(ideal, dtype=float)[:, "LR".index(drv[0])]
        played = float(np.mean(col)) / fs
    if played is None:
        played = float("nan")
    return {"asked": asked, "played": played, "lsb": played * fs, "bits": bits}


def _fs_label(f: float) -> str:
    """An offset as words: "+0.5 of full scale"."""
    if not math.isfinite(f):
        return "an offset"
    return f"{'+' if f >= 0 else ''}{_W.num(f)} of full scale"


def x8_offset(inp: MeasInput) -> Result:
    """[design 10.2 X8]: the small tone on each offset (offset:<lsb>), the Sine+Offset signal of [AP 2700 p. 106]: its
    level, distortion and noise in the band at each offset, and how far each moves across the offsets (a low-level
    tone at various DC levels, as [Dunn AN-5 p. 125] suggests for noise modulation). Each offset is labelled in
    fractions of full scale (the Audio Precision's terms, [AP 2700 p. 106]), its LSBs in the notes, and, where the
    full-scale output is known (L2 at L1 in this run, else the settings' dac.fullScaleV), its DC level at the output:
    the offset times the full-scale sine's peak, sqrt(2) times its RMS volts. The analyzer's input is AC-coupled
    [QA403 sheet p. 2], so that DC level is worked out, never read [design 1.2]."""
    res = Result("lowlevel.x8_offset")
    parts = inp.parts_like("offset:")
    if not parts:
        return _absent(res, "offsetToneSpread", "Tone on an offset, level spread", UNIT_DB, NOT_MEASURED)
    edge = _band_edge(inp)
    fs_v, fs_from = _fs_output_v(inp)
    rows: Dict[str, List[Tuple[float, str, Dict[str, Any], Dict[str, Any]]]] = {c: [] for c in CHANNELS}
    for name, part in parts.items():
        sfx = _suffix(name, "offset")
        why = _not_ready(part, period=True)
        off = _offset_of(part, sfx)
        frac = off["played"]
        on = f"Tone on {_fs_label(frac)}"
        notes = [f"The offset: {_W.num(off['lsb'], UNIT_LSB, n=8)} at {off['bits']} bits."]
        if off["asked"] is not None and math.isfinite(frac) and abs(off["asked"] - frac) * 2 ** (off["bits"] - 1) > 0.75:
            notes.append(f"Asked {_fs_label(off['asked'])}: lowered so the tone and the offset fit full scale.")
        dc = frac * math.sqrt(2.0) * fs_v if fs_v is not None and math.isfinite(frac) else None
        off["dcV"] = dc
        if dc is not None:
            notes.append(f"Its DC level at the output: {_W.num(dc, 'V')} ({fs_from}; the analyzer's input is "
                         f"AC-coupled and does not read it).")
        for ch in _driven(part):
            t = None if why else _tone_reading(part, ch, edge)
            if t is None:
                reason = why or "no tone seen"
                for key, lab, u in (("offsetTone", "level", UNIT_DBV), ("offsetThd", "THD", UNIT_DBC),
                                    ("offsetNoise", "noise", UNIT_DBV)):
                    res.readings.append(dash(f"{key}:{sfx}", f"{on}, {lab}", u, reason, channel=ch,
                                             notes=tuple(notes)))
                continue
            rows[ch].append((frac, sfx, t, off))
            res.readings.append(Reading(key=f"offsetTone:{sfx}", label=f"{on}, level",
                                        value=t["tone_dbv"], unit=UNIT_DBV, channel=ch, notes=tuple(notes)))
            res.readings.append(_value(f"offsetThd:{sfx}", f"{on}, THD", t["thd_db"], UNIT_DBC, ch,
                                       reason="nothing in the band", bound=t["thd_bound"],
                                       notes=(f"Harmonics 2 to {TONE_HARMONICS} in the band, each seen at "
                                              f"{_W.num(10 * math.log10(LINE_SEEN_TIMES))} dB over the noise per bin.",)))
            res.readings.append(_value(f"offsetNoise:{sfx}", f"{on}, noise "
                                       f"({_hz(LOW_HZ)} to {_hz(edge)})", t["noise_dbv"], UNIT_DBV, ch,
                                       reason="nothing in the band"))
    rec: Dict[str, Any] = {}
    for ch in CHANNELS:
        rr = sorted(rows[ch], key=lambda r: r[0])
        if not rr:
            continue
        lv = [r[2]["tone_dbv"] for r in rr]
        nz = [r[2]["noise_dbv"] for r in rr if r[2]["noise_dbv"] is not None]
        res.readings.append(Reading(key="offsetToneSpread", label="Tone on an offset, level spread across offsets",
                                    value=float(max(lv) - min(lv)), unit=UNIT_DB, channel=ch))
        res.readings.append(_value("offsetNoiseSpread", "Tone on an offset, noise spread across offsets",
                                   (max(nz) - min(nz)) if nz else None, UNIT_DB, ch, reason="no noise read"))
        xs = [r[0] for r in rr]
        # each level re the first is no reading (the spread across them is), so it is never taken for one
        res.series.append(_A17.linked(Series(key=f"offsetTone:{ch}", label=f"Tone level re the first, {ch}",
                                             view="offsets", x=xs, y=[v - lv[0] for v in lv], x_unit=UNIT_FS,
                                             y_unit=UNIT_DB, channel=ch, kind="points"), [None] * len(xs)))
        res.series.append(_A17.linked(Series(key=f"offsetThd:{ch}", label=f"THD, {ch}", view="offsets", x=xs,
                                             y=[r[2]["thd_db"] for r in rr], x_unit=UNIT_FS, y_unit=UNIT_DBC,
                                             channel=ch, kind="points"), [f"offsetThd:{r[1]}" for r in rr]))
        rec[ch] = [{"offsetFs": r[0], "offsetLsb": r[3]["lsb"], "offsetAskedFs": r[3]["asked"], "dcV": r[3]["dcV"],
                    "part": f"offset:{r[1]}", "toneDbv": r[2]["tone_dbv"],
                    "thdDb": r[2]["thd_db"], "thdBound": r[2]["thd_bound"], "noiseDbv": r[2]["noise_dbv"],
                    "harmonics": {str(h): v for h, v in r[2]["harmonics"].items()}} for r in rr]
    res.record = {"offsets": rec, "fullScaleV": fs_v, "fullScaleFrom": fs_from or None}
    r = res.reading("offsetToneSpread")
    res.summary = f"Tone on {len(parts)} offsets: level spread {r.words()}." if r else "Tone on an offset."
    return res


# ---- X8 idle tones ------------------------------------------------------------------------------------------------------

def _free_fit(x: np.ndarray, fs: float, freqs: Sequence[float]) -> Tuple[np.ndarray, List[Tuple[float, float, float]]]:
    """Sinusoids near the given frequencies fitted with each one's frequency, level and phase free to move slowly (the
    program's own fit, [design 10.2 X8]): a joint least-squares fit of each as a cosine and sine whose complex level is
    a polynomial in time from the record's middle (to IDLE_ENVELOPE_ORDER), the frequency moved by the polynomial's
    slope and the fit made again (IDLE_REFINE_PASSES). The DAC's grid is only as good as the clock's fit: a part in a
    million (or a drift fitted a little wrong) left over on a -60 dBFS tone over a few seconds leaves the tone's own
    line 40 dB over the floor when it is taken off at a fixed frequency. Returns (the fit as a record,
    [(frequency, peak volts, cosine phase at sample 0)])."""
    n = len(x)
    f = np.array([float(v) for v in freqs], dtype=float)
    m = len(f)
    if m == 0:
        return np.zeros(n), []
    q = IDLE_ENVELOPE_ORDER + 1
    half = max(0.5 * (n - 1), 1.0)

    def cols(idx: np.ndarray) -> np.ndarray:
        th = _C._cycles_at(f, fs, idx)
        u = ((idx - half) / half)[:, None]           # -1 to 1 across the record
        c, s = np.cos(th), np.sin(th)
        out = []
        for k in range(q):
            uk = u ** k
            out += [uk * c, uk * s]
        return np.concatenate(out, axis=1)

    def z(sol: np.ndarray, k: int) -> np.ndarray:
        return sol[2 * k * m:(2 * k + 1) * m] - 1j * sol[(2 * k + 1) * m:(2 * k + 2) * m]

    sol = np.zeros(2 * q * m)
    for p in range(IDLE_REFINE_PASSES + 1):
        G = np.zeros((2 * q * m, 2 * q * m))
        b = np.zeros(2 * q * m)
        for s0 in range(0, n, _C.LSQ_CHUNK):
            idx = np.arange(s0, min(n, s0 + _C.LSQ_CHUNK))
            A = cols(idx)
            G += A.T @ A
            b += A.T @ x[idx]
        sol = np.linalg.lstsq(G, b, rcond=None)[0]
        if p == IDLE_REFINE_PASSES or q < 2:
            break
        z0, z1 = z(sol, 0), z(sol, 1)
        # a frequency error d turns z0 e^{i theta} into z0 e^{i theta} (1 + i 2 pi d t): the slope is i 2 pi d z0 per
        # second, and u runs `half` samples per unit
        ok = np.abs(z0) > 0
        d = np.where(ok, np.imag(z1 / np.where(ok, z0, 1.0)), 0.0) * fs / (2.0 * math.pi * half)
        f = f + d
    out = np.zeros(n)
    for s0 in range(0, n, _C.LSQ_CHUNK):
        idx = np.arange(s0, min(n, s0 + _C.LSQ_CHUNK))
        out[idx] = cols(idx) @ sol
    # the level and phase at sample 0 (u = -1)
    z_start = sum(z(sol, k) * (-1.0) ** k for k in range(q))
    return out, [(float(f[k]), float(abs(z_start[k])), float(np.angle(z_start[k]))) for k in range(m)]


def _idle_residual(inp: MeasInput, part: Part, ch: str) -> Dict[str, Any]:
    """What remains of a slow part once the slow sine of [Norsworthy & Rich 1993, section VI], any tone under it and
    their listed products are fitted and taken off, band-limited from IDLE_HIGHPASS_HZ to the reach with the mains
    multiples and USB frame rates out; and the slow sine's offset at each sample, LSB. The lines sent are fitted with
    their frequencies free (_free_fit), so that a clock fitted a little wrong leaves nothing of them; their products on
    the grid's bins."""
    g = part.grid
    fs = int(g.fs)
    x = _x(part, ch)
    n = len(x)
    sent_lines = [ln for ln in part.sent.lines if ln.channel == ch]
    own = [ln for ln in sent_lines if float(ln.amp) > 0 and float(ln.freq) > 0]
    synth, free = _free_fit(x, fs, [float(ln.freq) for ln in own])
    r = x - synth
    own_keys = {round(float(ln.freq), 6) for ln in own}
    lst = [ln for ln in _C.line_list(sent_lines, int(part.spec.rate), fs) if ln.channel == ch
           and round(float(ln.freq), 6) not in own_keys]
    if lst:
        r = r - _C.synthesise(_C.fit_lines(r, fs, lst), fs, n)
    slow = min(sent_lines, key=lambda ln: float(ln.freq))
    sf = next((fr for ln, fr in zip(own, free) if ln is slow), None)
    reach = _reach(part)
    R = np.fft.rfft(r)
    f = np.fft.rfftfreq(n, 1.0 / fs)
    keep = (f >= IDLE_HIGHPASS_HZ) & (f <= reach)
    half = max(IDLE_MAINS_HALF_HZ, 1.5 * fs / n)
    for m in _mains(inp):
        h = np.round(f / m)
        keep &= ~((h >= 1) & (np.abs(f - h * m) <= half))
    for u in _T.USB_FRAME_HZ:
        keep &= np.abs(f - u) > half
    r = np.fft.irfft(R * keep, n)
    amp_lsb = float(slow.amp) * _L.full_scale(int(part.spec.bits))
    t = np.arange(n) / fs
    if sf is not None and sf[1] > 0:
        offset = amp_lsb * np.cos(2.0 * np.pi * sf[0] * t + sf[2])
        v_per_lsb = sf[1] / amp_lsb
    else:
        offset, v_per_lsb = None, None
    # the bins a sent line (other than the slow sine, filtered off anyway) stands on: what is left there after the
    # fit is the line's own, never an idle tone
    own_hz = [fr[0] for ln, fr in zip(own, free) if ln is not slow]
    return {"r": r, "offset": offset, "amp_lsb": amp_lsb, "v_per_lsb": v_per_lsb, "keep": keep, "fs": fs,
            "reach": reach, "ownHz": own_hz}


def _sent_error_moments(part: Part, ch: str, v_per_lsb: float, keep_band: Tuple[float, float]) -> Tuple[float, float]:
    """(variance, fourth moment) in volts of the signal's own quantising error and dither (codes less the ideal) as
    the grid holds it: IDLE_SENT_PASSES passes raised to the grid's rate, band-limited like the residual. The
    program's own: it sets the kurtosis noise and the signal's dither would give [design 10.2 X8]."""
    sig = part.sent
    c = "LR".index(ch)
    p = int(sig.period)
    if sig.looped:
        e = (np.asarray(sig.codes, dtype=float) - sig.ideal)[:, c]
    else:
        e = np.concatenate([(np.asarray(sig.frames(k * p, p), dtype=float) - sig.ideal)[:, c]
                            for k in range(IDLE_SENT_PASSES)])
    r = _ratio(part)
    m = len(e)
    E = np.fft.rfft(e)
    T = np.zeros(m * r // 2 + 1, dtype=complex)
    T[:len(E)] = E
    f = np.fft.rfftfreq(m * r, 1.0 / (part.spec.rate * r))
    T[(f < keep_band[0]) | (f > keep_band[1])] = 0.0
    y = np.fft.irfft(T, m * r) * r * v_per_lsb
    return float(np.mean(y * y)), float(np.mean(y ** 4))


def _runs(mask: np.ndarray) -> List[Tuple[int, int]]:
    d = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return list(zip(np.nonzero(d == 1)[0].tolist(), np.nonzero(d == -1)[0].tolist()))


def _gauss_crest(m: int) -> float:
    """The largest of m samples of Gaussian noise over its RMS, about (its expectation's leading terms: the classical
    extreme-value expansion of the largest of m normal samples, standard statistics with no source in the program's
    list). Printed beside the peak to RMS of [Norsworthy & Rich 1993, section IV]."""
    a = math.sqrt(2.0 * math.log(2.0 * max(m, 2)))
    return a - (math.log(math.log(2.0 * max(m, 2))) + math.log(4.0 * math.pi)) / (2.0 * a) + 0.5772 / a


def _idle_level(inp: MeasInput, part: Part, ch: str) -> Dict[str, Any]:
    """One level (one slow part, one channel) read the three ways of [design 10.2 X8], and the noise across the
    offsets. The spectrum's floor and threshold, the kurtosis against noise plus dither (its scatter sqrt(24 / m) for
    m independent samples) and the autocorrelation against the median of the offsets (its scatter by Bartlett's
    formula, 1 + 2 sum rho^2 over m) are the program's own tests built on standard statistics, which have no source in
    the program's list. Autocorrelation as a tool for idle tones is [Norsworthy & Rich 1993, section III]'s."""
    d = _idle_residual(inp, part, ch)
    r, fs = d["r"], d["fs"]
    n = len(r)
    out: Dict[str, Any] = {}
    # (1) the spectrum to the reach: lines over the running median floor
    nb = 1 << int(round(math.log2(fs / IDLE_SPECTRUM_HZ)))
    while nb > n // 4 and nb > 256:
        nb //= 2
    sp = _S.power_average(r, fs, nb, window=JITTER_WINDOW, overlap=_S.recommended_overlap(JITTER_WINDOW))
    k_eff = max(1.0, sp.effective_averages)
    thr, med = _gamma_times(k_eff, 1e-9)
    # The floor is the running median of the band's own bins (the residual was cut to nothing outside it, which
    # would pull a median taken across its edges down), and a line is looked for a window's lobe inside each edge.
    edge_bins = 2 * _S.LOBE_BINS[JITTER_WINDOW]
    inb = (sp.f >= IDLE_HIGHPASS_HZ) & (sp.f <= d["reach"])
    floor = np.zeros(len(sp.pwr))
    ib = np.nonzero(inb)[0]
    if ib.size:
        floor[ib] = _running_median(sp.pwr[ib], IDLE_FLOOR_BINS) / med
        inb[ib[:edge_bins]] = False
        inb[ib[-edge_bins:]] = False
    for hz in d.get("ownHz", ()):
        inb[np.abs(sp.f - hz) <= edge_bins * sp.bin_hz] = False
    over = np.where(inb & (floor > 0), sp.pwr / np.where(floor > 0, floor, 1.0), 0.0)
    peaks = [i for i in np.nonzero(over > thr)[0] if over[i] >= over[max(0, i - 1)] and over[i] >= over[min(len(over) - 1, i + 1)]]
    lines = []
    for i in peaks:
        if not lines or i - lines[-1] > 2 * _S.LOBE_BINS[JITTER_WINDOW]:
            lines.append(int(i))
    out["spectrum"] = {"lines": [{"hz": float(sp.f[i]), "overDb": _db10(over[i])} for i in lines],
                       "topOverDb": _db10(float(over[inb].max())) if np.any(inb) else None,
                       "thresholdDb": _db10(thr), "binHz": sp.bin_hz, "averages": sp.averages}
    # (2), (3) the waveform and the autocorrelation at each offset
    if d["offset"] is None:
        out["why"] = "the slow sine was not seen, so the offset at each sample is not known"
        return out
    A = d["amp_lsb"]
    edges = np.linspace(-A, A, IDLE_OFFSET_BINS + 1)
    idx = np.clip(np.digitize(d["offset"], edges) - 1, 0, IDLE_OFFSET_BINS - 1)
    lags = max(1, int(round(IDLE_LAGS_S * fs)))
    e_var, e_m4 = _sent_error_moments(part, ch, d["v_per_lsb"], (IDLE_HIGHPASS_HZ, d["reach"]))
    band_share = min(1.0, 2.0 * (d["reach"] - IDLE_HIGHPASS_HZ) / fs)
    bins = []
    for b in range(IDLE_OFFSET_BINS):
        mask = idx == b
        m = int(np.count_nonzero(mask))
        if m < IDLE_MIN_SAMPLES:
            bins.append(None)
            continue
        v = r[mask]
        var = float(np.mean(v * v))
        kurt = float(np.mean(v ** 4)) / var ** 2 if var > 0 else float("nan")
        crest = float(np.max(np.abs(v))) / math.sqrt(var) if var > 0 else float("nan")
        g_var = max(var - e_var, 0.0)
        k_ref = (e_m4 + 6.0 * e_var * g_var + 3.0 * g_var ** 2) / (e_var + g_var) ** 2 if var > 0 else 3.0
        m_eff = m * band_share
        num = np.zeros(lags + 1)
        cnt = np.zeros(lags + 1)
        for a, z in _runs(mask):
            seg = r[a:z]
            for k in range(0, min(lags, len(seg) - 1) + 1):
                num[k] += float(np.dot(seg[:len(seg) - k], seg[k:]))
                cnt[k] += len(seg) - k
        rho = np.where(cnt > 0, num / np.where(cnt > 0, cnt, 1.0), 0.0)
        rho = rho / rho[0] if rho[0] > 0 else rho
        bins.append({"lo": float(edges[b]), "hi": float(edges[b + 1]), "samples": m, "var": var, "kurt": kurt,
                     "kurtRef": k_ref, "kurtZ": (kurt - k_ref) / math.sqrt(24.0 / m_eff), "crest": crest,
                     "crestNoise": _gauss_crest(int(m_eff)), "rho": rho, "mEff": m_eff})
    ok = [bb for bb in bins if bb is not None]
    if len(ok) < 3:
        out["why"] = "too few samples at each offset to read"
        return out
    ref = np.median(np.array([bb["rho"] for bb in ok]), axis=0)
    bart = 1.0 + 2.0 * float(np.sum(ref[1:] ** 2))
    m_mean = float(np.mean([bb["mEff"] for bb in ok]))
    var_ref = (math.pi / 2.0) * bart / (len(ok) * m_mean)
    med_var = float(np.median([bb["var"] for bb in ok]))
    for bb in ok:
        sd = math.sqrt(bart / bb["mEff"] + var_ref)
        dev = np.abs(bb["rho"][1:] - ref[1:]) / sd
        bb["acZ"] = float(dev.max()) if dev.size else 0.0
        bb["acLagS"] = (int(np.argmax(dev)) + 1) / fs if dev.size else 0.0
        bb["waveform"] = abs(bb["kurtZ"]) > IDLE_SIGMAS
        bb["autocorr"] = bb["acZ"] > IDLE_SIGMAS
        sdp = math.sqrt(2.0 * bart / bb["mEff"])
        bb["noiseZ"] = (bb["var"] / med_var - 1.0) / sdp if med_var > 0 else 0.0
    out["bins"] = [None if bb is None else {k: v for k, v in bb.items() if k != "rho"} for bb in bins]
    vs = [bb["var"] for bb in ok]
    out["noiseModDb"] = _db10(max(vs) / min(vs)) if min(vs) > 0 else None
    out["noiseMod"] = any(abs(bb["noiseZ"]) > IDLE_SIGMAS for bb in ok)
    out["waveformFound"] = sum(1 for bb in ok if bb["waveform"])
    out["autocorrFound"] = sum(1 for bb in ok if bb["autocorr"])
    worst = max(ok, key=lambda bb: abs(bb["kurtZ"]))
    out["crestDb"] = 20.0 * math.log10(worst["crest"] / worst["crestNoise"])
    out["kurtWorst"] = worst["kurt"] - worst["kurtRef"]
    out["acWorst"] = max(bb["acZ"] for bb in ok)
    return out


def x8_idle_tones(inp: MeasInput) -> Result:
    """[design 10.2 X8], idle tones [Norsworthy & Rich 1993, section VI; Dunn AN-5 pp. 107-108, 125]: each slow part
    (the slow offset sweep alone, under the -60 dBFS tone, and any other level of it) with the slow sine filtered off,
    what remains read three ways: as a spectrum to the capture's reach, as a waveform at each offset (its shape
    against noise's, the signal's own dither included; peak to RMS beside it, [Norsworthy & Rich 1993, section IV]),
    and as an autocorrelation at each offset (a repeating pattern whose lines are too low to see,
    [Norsworthy & Rich 1993, section III]). Noise that changes with the offset is reported as noise modulation
    [Dunn AN-5 p. 125]; the floor is quoted from a 1 kHz tone at -80 dBFS (part "floor"); the analyzer in loopback is
    the control when the characterisation has it [design 10.2 X8]. The sweep over offsets follows
    [Dunn AN-5 pp. 107-108] (an idle tone found by sweeping DC levels) and [Norsworthy & Rich 1993, section IX] (a
    fixed offset is no guarantee of moving a tone out of the band)."""
    res = Result("lowlevel.x8_idle_tones")
    parts = {k: v for k, v in inp.parts.items() if k == "slow" or k.startswith("slow:")}
    rec: Dict[str, Any] = {}
    if not parts:
        res.readings.append(dash("idleFound", "Idle tones", "", NOT_MEASURED))
    found_any = False
    for name, part in parts.items():
        why = _not_ready(part, period=True)
        lab = f"Idle tones, {name}"
        for ch in _driven(part):
            if why:
                res.readings.append(dash(f"idleFound:{name}", lab, "", why, channel=ch))
                continue
            o = _idle_level(inp, part, ch)
            rec.setdefault(name, {})[ch] = o
            spec = o["spectrum"]
            nl = len(spec["lines"])
            top = max((ln["overDb"] for ln in spec["lines"]), default=None)
            res.readings.append(Reading(key=f"idleLines:{name}", label=f"{lab}: lines over the floor", value=float(nl),
                                        unit="", channel=ch,
                                        notes=(f"Spectrum to {_hz(_reach(part))}, {_W.num(spec['binHz'], 'Hz')} bins, "
                                               f"{spec['averages']} averages; a line stands "
                                               f"{_W.num(spec['thresholdDb'], 'dB')} over the running median.",)))
            res.readings.append(_value(f"idleSpectrum:{name}", f"{lab}: strongest line over the floor",
                                       top if top is not None else spec["thresholdDb"], UNIT_DB, ch,
                                       reason="nothing in the band", bound=None if top is not None else "<"))
            if "bins" not in o:
                for key in ("idleWaveform", "idleAutocorr", "idleNoiseMod"):
                    res.readings.append(dash(f"{key}:{name}", lab, "", o.get("why", "not read"), channel=ch))
                continue
            res.readings.append(Reading(key=f"idleWaveform:{name}", label=f"{lab}: offsets where the waveform departs "
                                        f"from noise", value=float(o["waveformFound"]), unit="", channel=ch,
                                        notes=(f"Of {IDLE_OFFSET_BINS} offset bins; the largest departure in shape "
                                               f"(kurtosis) {_W.num(o['kurtWorst'], signed=True)} against noise's, "
                                               f"peak to RMS {_W.db(o['crestDb'], signed=True)} against noise's.",)))
            res.readings.append(Reading(key=f"idleCrest:{name}", label=f"{lab}: peak to RMS against noise's",
                                        value=float(o["crestDb"]), unit=UNIT_DB, channel=ch))
            res.readings.append(Reading(key=f"idleAutocorr:{name}", label=f"{lab}: offsets where the autocorrelation "
                                        f"departs from noise", value=float(o["autocorrFound"]), unit="", channel=ch,
                                        notes=(f"Lags to {_W.num(IDLE_LAGS_S * 1000.0, 'ms')} against the median of "
                                               f"the offsets; the largest departure {_W.num(o['acWorst'])} times its "
                                               f"scatter (found over {_W.num(IDLE_SIGMAS)}).",)))
            res.readings.append(_value(f"idleNoiseMod:{name}", f"{lab}: noise across the offsets, highest over lowest",
                                       o["noiseModDb"], UNIT_DB, ch, reason="no noise read",
                                       notes=(("Noise changes with the offset: noise modulation [Dunn p.125]."
                                               if o["noiseMod"] else
                                               "Within what unchanging noise gives."),)))
            if nl or o["waveformFound"] or o["autocorrFound"]:
                found_any = True
            xs = [0.5 * (bb["lo"] + bb["hi"]) for bb in o["bins"] if bb is not None]
            res.series.append(_drawn(Series(key=f"idleAutocorr:{name}:{ch}", label=f"Autocorrelation departure, {name}, {ch}",
                                            view="autocorr", x=xs, y=[bb["acZ"] for bb in o["bins"] if bb is not None],
                                            x_unit=UNIT_LSB, y_unit="", channel=ch, kind="points")))
            res.series.append(_drawn(Series(key=f"idleNoise:{name}:{ch}", label=f"Noise at each offset, {name}, {ch}",
                                            view="offsets", x=xs,
                                            y=[_db10(bb["var"]) for bb in o["bins"] if bb is not None], x_unit=UNIT_LSB,
                                            y_unit="dBV", channel=ch, kind="points")))
    # the floor, with a tone playing so that no mute is involved [design 10.2 X8]
    if inp.has(FLOOR_PART):
        fp = inp.part(FLOOR_PART)
        fwhy = _not_ready(fp, split=True)
        fs_v = _fs_rms_v(inp)
        for ch in _driven(fp):
            if fwhy:
                res.readings.append(dash("idleFloor", "Floor under a 1 kHz tone at −80 dBFS", UNIT_DBV, fwhy,
                                         channel=ch))
                continue
            p = _C.band_parts(fp.split, ch, LOW_HZ, min(_band_edge(inp), _reach(fp)), fs=int(fp.grid.fs),
                              lowpass=True)[1]
            if fp.split.method == "period-average" and fp.grid.periods >= 2:
                p *= _C.remainder_noise_factor(int(fp.grid.periods))
            v = _db10(p)
            res.readings.append(_value("idleFloor", "Floor under a 1 kHz tone at −80 dBFS", v, UNIT_DBV, ch,
                                       reason="nothing in the band"))
            res.readings.append(_value("idleFloorDbfs", "Floor under a 1 kHz tone at −80 dBFS", None if v is None or
                                       not fs_v else v - 20.0 * math.log10(fs_v), UNIT_DBFS, ch,
                                       reason="the DAC's full-scale output is not known"))
    else:
        res.readings.append(dash("idleFloor", "Floor under a 1 kHz tone at −80 dBFS", UNIT_DBV, NOT_MEASURED))
    control = (inp.analyzer or {}).get("idleControl") if isinstance(inp.analyzer, dict) else None
    if control:
        res.record["control"] = control
    else:
        res.readings.append(dash("idleControl", "The analyzer in loopback through the same reading", "",
                                 "the characterisation holds no idle-tone reading of the analyzer in loopback"))
    res.record["idle"] = _plain_idle(rec)
    res.summary = ("Idle tones: something stands out of the noise; see the readings." if found_any else
                   "Idle tones: nothing found." if parts else "Idle tones: not measured in this run.")
    return res


def _plain_idle(rec):
    out = {}
    for name, by in rec.items():
        out[name] = {}
        for ch, o in by.items():
            out[name][ch] = {k: v for k, v in o.items()}
    return out


# ---- X14 the J-test ------------------------------------------------------------------------------------------------------
# The signal of [Dunn & Dennis 1994, 2.6]: a tone at a quarter of the rate and a square wave at rate / 192, whose lines
# fall at the tone +- odd multiples of rate / 192 [Dunn AN-5 p. 131].

def _jtest_lines(part: Part, ch: str) -> Optional[Dict[str, Any]]:
    """The J-test (or its control) read beside its tone: each line at the tone +- k times the square wave's rate
    [Dunn AN-5 p. 131], the signal's own lines taken off as vectors (dac.assent.lines_at) [design 10.2 X14], in dBc,
    seen or a bound. Taking the signal's own lines off, and finding the frame shift they agree with, is the program's
    own."""
    sig = part.sent
    rate = int(part.spec.rate)
    period = int(sig.period)
    fs = int(part.grid.fs)
    x = _x(part, ch)
    n = len(x)
    per = int(part.grid.periods)
    X = _exact(x)
    f_t = rate / 4.0
    f_sq = rate / float(period)
    b_t = int(round(f_t * n / fs))
    reach = min(_reach(part), rate / 2.0)          # the signal as sent holds nothing past half its rate
    ks = [k for k in range(1, int(reach // f_sq) + 1) if abs(k * f_sq - f_t) > 1e-9]
    freqs = [k * f_sq for k in ks]
    c_t = complex(_A.lines_at(sig, [f_t], ch)[0])
    M_t = complex(X[b_t])
    if abs(c_t) == 0 or abs(M_t) == 0:
        return None
    G = M_t / c_t
    c = _A.lines_at(sig, freqs, ch)
    M = np.array([X[int(round(f * n / fs))] for f in freqs])
    # The tone fixes the frame at grid sample 0 only modulo its own cycle (4 frames); try each of the period's
    # 4-frame shifts and keep the one the own lines agree with best (harmless where they are under the noise).
    base = (np.angle(G) / (2.0 * np.pi)) * 4.0
    dk = (np.array(freqs) - f_t) / f_sq
    best, best_m = -np.inf, base
    for j in range(period // 4):
        m0 = base + 4.0 * j
        pred = G * c * np.exp(2j * np.pi * dk * m0 / period)
        score = float(np.real(np.sum(np.conj(pred) * M)))
        if score > best:
            best, best_m = score, m0
    pred = G * c * np.exp(2j * np.pi * dk * best_m / period)
    lines = set(int(round(f * n / fs)) for f in freqs) | {b_t}
    P = np.abs(X) ** 2 / 2.0
    tone_p = abs(M_t) ** 2 / 2.0
    out = []
    for k in range(1, JTEST_ORDERS + 1):
        for sgn in (-1, 1):
            f = f_t + sgn * k * f_sq
            if not (LOW_HZ <= f <= reach):
                continue
            i = freqs.index(min(freqs, key=lambda q: abs(q - f)))
            b = int(round(f * n / fs))
            resid = M[i] - pred[i]
            npb = _noise_per_bin(P, b, lines, half=max(NOISE_BINS, 3 * per)) if per > 1 else None
            p_res = abs(resid) ** 2 / 2.0
            seen = npb is None or p_res > LINE_SEEN_TIMES * npb
            val = _db10(p_res / tone_p) if seen else _db10(LINE_SEEN_TIMES * npb / tone_p)
            out.append({"hz": f, "dbc": val, "bound": None if seen else "<",
                        "beforeDbc": _db10(abs(M[i]) ** 2 / 2.0 / tone_p),
                        "ownDbc": _db10(abs(c[i]) ** 2 / abs(c_t) ** 2), "noiseKnown": npb is not None})
    return {"lines": out, "toneDbv": _db10(tone_p), "shiftFrames": float(best_m % period)}


def _jtest_spectrum(part: Part, ch: str) -> Optional[Tuple[List[float], List[Optional[float]]]]:
    """The J-test's spectrum around its tone, in dBc per bin, over the span its lines are read in (the tone +- one
    more than JTEST_ORDERS times the square wave's rate), peak-held down to JTEST_SPECTRUM_POINTS points."""
    rate = int(part.spec.rate)
    fs = float(part.grid.fs)
    x = _x(part, ch)
    n = len(x)
    if n < 4:
        return None
    X = _exact(x)
    f_t = rate / 4.0
    f_sq = rate / float(int(part.sent.period))
    tone_p = abs(complex(X[int(round(f_t * n / fs))])) ** 2 / 2.0
    if not tone_p > 0.0:
        return None
    lo = max(LOW_HZ, f_t - (JTEST_ORDERS + 1) * f_sq)
    hi = min(min(_reach(part), rate / 2.0), f_t + (JTEST_ORDERS + 1) * f_sq)
    b0, b1 = int(math.ceil(lo * n / fs)), int(math.floor(hi * n / fs))
    if b1 <= b0:
        return None
    p = np.abs(X[b0:b1 + 1]) ** 2 / 2.0 / tone_p
    f = np.arange(b0, b1 + 1) * fs / n
    step = max(1, int(math.ceil(len(p) / float(JTEST_SPECTRUM_POINTS))))
    xs: List[float] = []
    ys: List[Optional[float]] = []
    for i in range(0, len(p), step):
        j = i + int(np.argmax(p[i:i + step]))
        xs.append(float(f[j]))
        ys.append(_db10(p[j]))
    return xs, ys


def x14_jtest(inp: MeasInput) -> Result:
    """[design 10.2 X14]: the J-test [Dunn & Dennis 1994, 2.6] and its control, each line beside the tone with and
    without the square wave, the signal's own lines (the square wave's harmonics on the sideband frequencies) taken off
    as vectors from the analysis as sent. Over USB the J-test's cause (an AES3 or S/PDIF cable; its authors used 100 m
    of it, [Dunn & Dennis 1994, 3.3.2]) is absent, so this is the coupling of bit activity into the analogue side, not
    data-jitter susceptibility: the reading the design takes from Audio Science Review, which has no key in the
    program's list. No jitter total is given for this signal [Dunn AN-5 p. 131], and what is in both the J-test and
    its control is not caused by the bit pattern."""
    res = Result("lowlevel.x14_jtest")
    label = "J-test, largest line beside the tone"
    if not inp.has("jtest"):
        return _absent(res, "jtest", label, UNIT_DBC, NOT_MEASURED)
    name_note = ("Audio Science Review's reading: coupling of bit activity into the analogue side (the J-test's "
                 "cable-borne cause is absent over USB); no jitter total is given for this signal [Dunn AN-5 p. 131].")
    got: Dict[str, Dict[str, Any]] = {}
    for key, pname in (("jtest", "jtest"), ("jtestControl", "jtest:control")):
        if not inp.has(pname):
            res.readings.append(dash(key, f"{label}{' (control)' if key != 'jtest' else ''}", UNIT_DBC, NOT_MEASURED))
            continue
        part = inp.part(pname)
        why = _not_ready(part, period=True)
        for ch in _driven(part):
            o = None if why else _jtest_lines(part, ch)
            if o is None:
                res.readings.append(dash(key, label, UNIT_DBC, why or "no tone seen", channel=ch))
                continue
            got.setdefault(key, {})[ch] = o
    rec: Dict[str, Any] = {}
    for key, by in got.items():
        ctrl = key == "jtestControl"
        for ch, o in by.items():
            other = got.get("jtest" if ctrl else "jtestControl", {}).get(ch)
            oth = {round(l["hz"], 3): l for l in other["lines"]} if other else {}
            for ln in o["lines"]:
                notes = [f"Before the signal's own line was taken off: {_W.db(ln['beforeDbc'], UNIT_DBC)}; its own "
                         f"line as sent: {_W.db(ln['ownDbc'], UNIT_DBC) if ln['ownDbc'] is not None else 'none'}."]
                o2 = oth.get(round(ln["hz"], 3))
                if (o2 and ln["bound"] is None and o2["bound"] is None
                        and abs(ln["dbc"] - o2["dbc"]) <= JTEST_SAME_DB):
                    ln["inBoth"] = True
                    notes.append("In both the J-test and its control: not caused by the bit pattern.")
                res.readings.append(Reading(key=f"{key}:{_k(ln['hz'])}",
                                            label=f"{'J-test control' if ctrl else 'J-test'}, line at {_hz(ln['hz'])}",
                                            value=ln["dbc"], unit=UNIT_DBC, channel=ch, bound=ln["bound"],
                                            notes=tuple(notes)))
            seen = [l for l in o["lines"] if l["bound"] is None]
            pool = seen or o["lines"]
            top = max(pool, key=lambda l: l["dbc"]) if pool else None
            notes = [name_note, f"Lines at the tone ± 1 to {JTEST_ORDERS} times {_hz(part_rate(inp, key) / 192.0)}."]
            if top is not None:
                notes.append(f"At {_hz(top['hz'])}.")
            res.readings.append(_value(key, f"{label}{' (control)' if ctrl else ''}", top["dbc"] if top else None,
                                       UNIT_DBC, ch, reason="no line read", bound=None if seen else "<",
                                       notes=notes))
            res.series.append(_A17.linked(Series(key=f"{key}:{ch}", label=f"{'Control' if ctrl else 'J-test'}, {ch}",
                                                 view=VIEW_SIDEBANDS, x=[l["hz"] for l in o["lines"]],
                                                 y=[l["dbc"] for l in o["lines"]], x_unit="Hz", y_unit=UNIT_DBC,
                                                 channel=ch, kind="stem"),
                                          [f"{key}:{_k(l['hz'])}" for l in o["lines"]]))
            if not ctrl:
                res.series.append(Series(key=f"jtestOwn:{ch}", label="Own lines as sent", view=VIEW_SIDEBANDS,
                                         x=[l["hz"] for l in o["lines"]], y=[l["ownDbc"] for l in o["lines"]],
                                         x_unit="Hz", y_unit=UNIT_DBC, channel=ch, kind="stem", role="as sent"))
                sp = _jtest_spectrum(inp.part("jtest"), ch)
                if sp is not None:
                    res.series.append(_drawn(Series(key=f"jtestSpectrum:{ch}", label=f"J-test spectrum, {ch}",
                                                    view=VIEW_SPECTRUM, x=sp[0], y=sp[1], x_unit="Hz", y_unit=UNIT_DBC,
                                                    channel=ch)))
            rec.setdefault(key, {})[ch] = o
    res.record = {"jtest": rec, "reading": "Audio Science Review's: coupling of bit activity into the analogue side"}
    r = res.reading("jtest")
    res.summary = (f"J-test (Audio Science Review's reading of bit activity coupling into the analogue side): "
                   f"{r.words() if r else '—'}.")
    return res


def part_rate(inp: MeasInput, key: str) -> float:
    pname = "jtest" if key == "jtest" else "jtest:control"
    return float(inp.part(pname).spec.rate) if inp.has(pname) else float("nan")


# ---- X15 sidebands and skirts as jitter --------------------------------------------------------------------------------
# [design 10.2 X15]; the conversions are [Dunn AN-5 pp. 23, 71-72, 129-130] and [Dunn & Dennis 1994, 3.1].

def _skirt_spec(x: np.ndarray, fs: float) -> _S.Spec:
    n = len(x)
    nb = 1 << int(round(math.log2(fs / JITTER_BIN_HZ)))
    while nb > n // 2 and nb > 256:
        nb //= 2
    return _S.power_average(x, fs, nb, window=JITTER_WINDOW, overlap=_S.recommended_overlap(JITTER_WINDOW))


def _side_power(sp: _S.Spec, floor: np.ndarray, f: float) -> float:
    """A line's power summed over its lobe, less the floor in those bins (V^2): the program's own reading."""
    lb = _S.LOBE_BINS[JITTER_WINDOW]
    u = f / sp.bin_hz
    k0, k1 = max(0, int(math.ceil(u - lb))), min(len(sp.pwr) - 1, int(math.floor(u + lb)))
    return max(0.0, float(np.sum(sp.pwr[k0:k1 + 1]) - np.sum(floor[k0:k1 + 1])))


def _tone_jitter(inp: MeasInput, part: Part, ch: str) -> Optional[Dict[str, Any]]:
    ln = _tone_line(part, ch)
    if ln is None or part.split is None:
        return None
    f0 = float(ln.freq)
    lf = _fit_of(part, ch, f0, "tone")
    if lf is None or not lf.amp_v > 0:
        return None
    C = lf.amp_v ** 2 / 2.0
    fs = float(part.grid.fs)
    rem = np.asarray(part.split.remainder[ch], dtype=float)
    sp = _skirt_spec(rem, fs)
    thr, med = _gamma_times(max(1.0, sp.effective_averages), JITTER_FALSE)
    floor = _running_median(sp.pwr, JITTER_FLOOR_BINS) / med
    edge = min(_band_edge(inp), _reach(part))
    lo_off = JITTER_FROM_BINS * sp.bin_hz
    top = min(JITTER_SPAN_HZ, f0 - LOW_HZ)
    lb = _S.LOBE_BINS[JITTER_WINDOW]
    over = np.where(floor > 0, sp.pwr / np.where(floor > 0, floor, 1.0), 0.0)
    offs = np.abs(sp.f - f0)
    cand = [i for i in range(1, len(sp.f) - 1) if lo_off <= offs[i] <= top and sp.f[i] <= _reach(part)
            and over[i] > thr and sp.pwr[i] >= sp.pwr[i - 1] and sp.pwr[i] >= sp.pwr[i + 1]]
    deltas: List[float] = []
    for i in sorted(cand, key=lambda i: -sp.pwr[i]):
        k0, k1 = max(0, i - lb), min(len(sp.f) - 1, i + lb)
        w = sp.pwr[k0:k1 + 1]
        fc = float(np.sum(w * sp.f[k0:k1 + 1]) / np.sum(w))
        dlt = abs(fc - f0)
        if all(abs(dlt - d) > 2 * lb * sp.bin_hz for d in deltas):
            deltas.append(dlt)
    pairs = []
    for dlt in sorted(deltas):
        fl, fu = f0 - dlt, f0 + dlt
        pl = _side_power(sp, floor, fl)
        upper_ok = fu <= edge
        pu = _side_power(sp, floor, fu) if fu <= _reach(part) else None
        ldb = _db10(pl / C)
        udb = _db10(pu / C) if pu is not None else None
        usable = [v for v in (ldb, udb if upper_ok else None) if v is not None]
        if not usable:
            continue
        u_use = udb if upper_ok else None
        pairs.append({"offsetHz": dlt, "lowerDbc": ldb, "upperDbc": udb, "upperInBand": upper_ok,
                      "jPeakS": peak_from_pair(f0, dlt, ldb, u_use),
                      "jOwnS": peak_from_pair(f0, dlt, ldb, u_use, own_frequency=True), "sides": len(usable)})
    # the skirt as jitter density, both sides where both are in the band
    k = np.arange(len(sp.f))
    off_bins = k[(k * sp.bin_hz >= lo_off) & (k * sp.bin_hz <= top)]
    offsets = off_bins * sp.bin_hz
    dens_pw = []
    for o in offsets:
        lo_i = int(round((f0 - o) / sp.bin_hz))
        hi_i = int(round((f0 + o) / sp.bin_hz))
        pl = sp.pwr[lo_i] if 0 <= lo_i < len(sp.pwr) else 0.0
        if f0 + o <= edge and hi_i < len(sp.pwr):
            dens_pw.append((pl + sp.pwr[hi_i]) / sp.bin_hz / C)
        else:
            dens_pw.append(2.0 * pl / sp.bin_hz / C)
    dens = jitter_density(f0, np.array(dens_pw)) if offsets.size else np.zeros(0)
    total = running_total(offsets, dens) if offsets.size else np.zeros(0)
    return {"f0": f0, "toneDbv": _db10(C), "pairs": pairs, "offsets": offsets, "density": dens, "total": total,
            "spec": sp, "floor": floor, "thr": thr, "edge": edge, "level": getattr(part.spec, "level", None)}


def _zero_lines(inp: MeasInput, ch: str, freqs: Sequence[float]) -> Optional[List[bool]]:
    """Whether a line stands at each frequency at digital zero (part "zero"), read as the skirt is: jitter makes no
    tones without a signal [Dunn AN-5 p. 25]."""
    if not inp.has("zero"):
        return None
    z = inp.part("zero")
    if _zero_unfit(z) or _not_ready(z, split=True):
        return None
    sp = _skirt_spec(np.asarray(z.split.remainder[ch], dtype=float), float(z.grid.fs))
    thr, med = _gamma_times(max(1.0, sp.effective_averages), JITTER_FALSE)
    floor = _running_median(sp.pwr, JITTER_FLOOR_BINS) / med
    lb = _S.LOBE_BINS[JITTER_WINDOW]
    out = []
    for f in freqs:
        i = int(round(f / sp.bin_hz))
        k0, k1 = max(0, i - lb), min(len(sp.pwr) - 1, i + lb)
        out.append(bool(np.any(sp.pwr[k0:k1 + 1] > thr * floor[k0:k1 + 1])))
    return out


def _tone_parts(inp: MeasInput) -> List[Tuple[str, Part, float, Optional[float]]]:
    """(name, part, frequency asked, level asked or None) of hi:<hz>[:<dB>] and mid:<hz>[:<dB>]."""
    out = []
    for prefix in ("hi:", "mid:"):
        for name, p in inp.parts_like(prefix).items():
            bits = name.split(":")
            try:
                f = float(bits[1])
                lv = float(bits[2]) if len(bits) > 2 else None
            except (IndexError, ValueError):
                continue
            out.append((name, p, f, lv))
    return out


def x15_jitter(inp: MeasInput) -> Result:
    """[design 10.2 X15]: sidebands and skirts as jitter, from a high tone (hi:<hz>, for sensitivity) and a mid-band
    tone (mid:<hz>, for symmetry, [Dunn AN-5 pp. 71, 130]). Each sideband of sinusoidal jitter of peak J on a tone f
    is 20 log10(pi f J) under the tone [Dunn AN-5 p. 23, eq. 8]; the skirt converted bin by bin to seconds per root
    hertz with its running total, an upper bound [Dunn AN-5 pp. 71-72, 129-130]. Before a pair is called jitter: it
    is symmetric (or unequal as their own frequencies, [Dunn & Dennis 1994, 3.1, Model 2], when each side is
    converted with its own frequency), on its own tone or, when its upper side is past the band-edge, on another
    tone's pair at the same offset; it scales with the tone's frequency and level (the same J on another tone or
    level); and nothing remains at digital zero [Dunn AN-5 p. 25] (without part zero nothing is called jitter, and the
    headline says so). These three checks together are the design's rule [design 10.2 X15]. Stated with peak or RMS,
    the span of offsets and the analyzer's bound in time units [design 7.5]. About the clock: the gate of
    [design 8.4] does not apply."""
    res = Result("lowlevel.x15_jitter")
    tparts = _tone_parts(inp)
    if not tparts:
        return _absent(res, "jitter", "Sidebands as jitter, peak", UNIT_NS, NOT_MEASURED)
    cz = _characterisation(inp)
    reads: Dict[str, Dict[str, Any]] = {}
    for name, part, f_ask, lv in tparts:
        why = _not_ready(part, split=True)
        for ch in _driven(part):
            o = None if why else _tone_jitter(inp, part, ch)
            if o is None:
                res.readings.append(dash(f"jitterSkirt:{name}", f"Skirt as jitter, {name}", UNIT_NS,
                                         why or "no tone seen", channel=ch))
                continue
            reads.setdefault(name, {})[ch] = (o, f_ask, lv)
    called_all: Dict[str, List[float]] = {c: [] for c in CHANNELS}
    rec: Dict[str, Any] = {}
    gate_note = "About the clock: the gate of 8.4 does not apply."
    # (1) symmetry, each pair on its own tone: symmetric, or unequal as their own frequencies (then each side is
    # converted with its own frequency), or not symmetric; None when the upper side is past the band-edge
    for name, by in reads.items():
        for ch, (o, f_ask, lv) in by.items():
            f0 = o["f0"]
            for p in o["pairs"]:
                p["symmetryFrom"] = None
                if p["upperInBand"] and p["upperDbc"] is not None and p["lowerDbc"] is not None:
                    diff = p["upperDbc"] - p["lowerDbc"]
                    own = 20.0 * math.log10((f0 + p["offsetHz"]) / (f0 - p["offsetHz"]))
                    if abs(diff) <= JITTER_SYMMETRY_DB:
                        p["symmetric"], p["symmetryKind"] = True, "symmetric"
                        p["symmetry"] = "the pair is symmetric"
                    elif abs(diff - own) <= JITTER_SYMMETRY_DB:
                        p["symmetric"], p["symmetryKind"] = True, "own"
                        p["jPeakS"] = p["jOwnS"]
                        p["symmetry"] = ("the pair is unequal as their own frequencies are (a DAC delivering a "
                                         "charge per sample): each side converted with its own frequency")
                    else:
                        p["symmetric"], p["symmetryKind"] = False, "not"
                        p["symmetry"] = f"the pair is not symmetric ({_W.db(diff, signed=True)})"
                else:
                    p["symmetric"], p["symmetryKind"], p["symmetry"] = None, None, None
    # (2) a pair whose upper side the DAC's filter may cut (the high tone's) takes symmetry from another tone's pair
    # at the same offset ([design 10.2 X15]: the mid-band tone is played for symmetry, [Dunn AN-5 p. 130])
    for name, by in reads.items():
        for ch, (o, f_ask, lv) in by.items():
            f0 = o["f0"]
            for p in o["pairs"]:
                if p["symmetric"] is not None:
                    continue
                for oname, oby in reads.items():
                    if oname == name or ch not in oby:
                        continue
                    q = next((q for q in oby[ch][0]["pairs"] if q.get("symmetryFrom") is None
                              and q["symmetric"] is not None and abs(q["offsetHz"] - p["offsetHz"]) <=
                              JITTER_SAME_OFFSET_BINS * max(o["spec"].bin_hz, oby[ch][0]["spec"].bin_hz)), None)
                    if q is None:
                        continue
                    p["symmetric"], p["symmetryKind"], p["symmetryFrom"] = q["symmetric"], q["symmetryKind"], oname
                    if q["symmetryKind"] == "own":
                        p["jPeakS"] = p["jOwnS"]
                    p["symmetry"] = (f"symmetry from {oname} at the same offset, its upper sideband in the band: "
                                     f"{q['symmetry']}")
                    break
    for name, by in reads.items():
        for ch, (o, f_ask, lv) in by.items():
            f0 = o["f0"]
            zero = _zero_lines(inp, ch, [f0 - p["offsetHz"] for p in o["pairs"]] +
                               [f0 + p["offsetHz"] for p in o["pairs"]])
            for i, p in enumerate(o["pairs"]):
                checks, missing = [], []
                if p["symmetry"] is not None:
                    checks.append(p["symmetry"])
                else:
                    missing.append("symmetry (the upper sideband is past the band-edge and no other tone shows this "
                                   "offset with both sides)")
                # scaling with the tone's frequency and level: the same offset on another tone gives the same J
                p["scales"] = None
                for oname, oby in reads.items():
                    if oname == name or ch not in oby:
                        continue
                    o2, f2, lv2 = oby[ch]
                    q = next((q for q in o2["pairs"] if abs(q["offsetHz"] - p["offsetHz"]) <=
                              JITTER_SAME_OFFSET_BINS * o["spec"].bin_hz), None)
                    if q is None or not p["jPeakS"] or not q["jPeakS"]:
                        continue
                    ok = abs(20.0 * math.log10(p["jPeakS"] / q["jPeakS"])) <= JITTER_SCALE_DB
                    p["scales"] = ok if p["scales"] is None else (p["scales"] and ok)
                if p["scales"] is None:
                    missing.append("scaling with the tone (no other tone shows this offset)")
                elif p["scales"]:
                    checks.append("the lines scale with the tone")
                else:
                    checks.append("the lines do not scale with the tone as jitter's would")
                # nothing at digital zero [Dunn AN-5 p. 25]
                if zero is None:
                    p["atZero"] = None
                    missing.append("digital zero (not played in this measurement)" if not inp.has("zero") else
                                   f"digital zero ({_zero_unfit(inp.part('zero')) or 'its part was not analysed'})")
                else:
                    p["atZero"] = bool(zero[i] or zero[len(o["pairs"]) + i])
                    checks.append("a line remains there at digital zero: not jitter [Dunn p.25]" if p["atZero"]
                                  else "nothing remains at digital zero")
                p["called"] = (p["symmetric"] is True and p["scales"] is True and p["atZero"] is False)
                bound_note = ""
                if cz is not None:
                    a = cz.close_in(p["offsetHz"])
                    bound_note = (f"The analyzer's own skirt at {_hz(p['offsetHz'])}: "
                                  f"{_W.num(a * 1e12, 'ps/√Hz')}." if a else
                                  f"The analyzer's own skirt is not characterised at {_hz(p['offsetHz'])}.")
                else:
                    bound_note = "The analyzer's own skirt (7.5) is not characterised."
                verdict = ("Called jitter: " + "; ".join(checks) + "." if p["called"] else
                           "Not called jitter: " + "; ".join(checks + [f"not judged: {m}" for m in missing]) + ".")
                # whole hertz: the key stays put as the clock's offset moves the offset read by a fraction of a bin;
                # a second level of one tone (hi:<hz>:<dB>) keeps its level in the key
                okey = (f"{_k(round(f_ask))}" + (f":{_k(lv)}" if lv is not None else "")
                        + f":{_k(round(p['offsetHz']))}")
                res.readings.append(Reading(
                    key=f"jitterPeak:{okey}", label=f"Sidebands at ±{_hz(p['offsetHz'])} on {_hz(f0)} as "
                    f"sinusoidal jitter, peak", value=p["jPeakS"] * 1e9, unit=UNIT_NS, channel=ch,
                    notes=(verdict, f"From {p['sides']} sideband{'s' if p['sides'] > 1 else ''} by "
                           + ("20 log10(π (f ∓ offset) J), each side with its own frequency." if
                              p["symmetryKind"] == "own" else "20 log10(π f J)."),
                           bound_note, gate_note)))
                res.readings.append(_value(f"jitterLower:{okey}", f"Lower sideband at {_hz(f0 - p['offsetHz'])}",
                                           p["lowerDbc"], UNIT_DBC, ch, reason="nothing there"))
                res.readings.append(_value(f"jitterUpper:{okey}", f"Upper sideband at {_hz(f0 + p['offsetHz'])}",
                                           p["upperDbc"], UNIT_DBC, ch, reason="beyond the capture's reach",
                                           notes=(() if p["upperInBand"] else
                                                  ("Past the band-edge: the DAC's filter may cut it; not used.",))))
                if p["called"]:
                    called_all[ch].append(p["jPeakS"])
            offs, tot = o["offsets"], o["total"]
            if offs.size:
                span = f"offsets {_hz(float(offs[0]))} to {_hz(float(offs[-1]))}"
                res.readings.append(Reading(
                    key=f"jitterSkirt:{name}", label=f"Skirt on {_hz(f0)} as jitter, RMS", value=float(tot[0]) * 1e9,
                    unit=UNIT_NS, channel=ch, bound="<",
                    notes=(f"An upper bound: everything in the skirt taken as jitter, {span}.", gate_note)))
                res.series.append(_drawn(Series(key=f"jitterDensity:{name}:{ch}", label=f"Skirt as jitter density, {name}",
                                                view=VIEW_SKIRT, x=[float(v) for v in offs],
                                                y=[float(v) * 1e9 for v in o["density"]], x_unit="Hz", y_unit="ns/√Hz",
                                                channel=ch, log_x=True)))
                # (the total from the nearest offset out is the skirt's reading; the others are none)
                res.series.append(_A17.linked(Series(key=f"jitterTotal:{name}:{ch}", label=f"Running total, {name}",
                                                     view=VIEW_SKIRT, x=[float(v) for v in offs],
                                                     y=[float(v) * 1e9 for v in tot], x_unit="Hz", y_unit=UNIT_NS,
                                                     channel=ch, log_x=True),
                                              [f"jitterSkirt:{name}"] + [None] * (len(offs) - 1)))
                if cz is not None and cz.close_in_s_rthz:
                    ys = [cz.close_in(float(v)) for v in offs]
                    res.series.append(Series(key=f"jitterAnalyzer:{name}:{ch}", label="The analyzer's own skirt",
                                             view=VIEW_SKIRT, x=[float(v) for v in offs],
                                             y=[None if v is None else v * 1e9 for v in ys], x_unit="Hz",
                                             y_unit="ns/√Hz", channel=ch, log_x=True, role="analyzer"))
            rec.setdefault(name, {})[ch] = {"toneHz": f0, "pairs": o["pairs"], "binHz": o["spec"].bin_hz,
                                            "averages": o["spec"].averages, "spanHz": [float(offs[0]), float(offs[-1])]
                                            if offs.size else None, "skirtRmsS": float(tot[0]) if offs.size else None}
    for ch in CHANNELS:
        if any(ch in by for by in reads.values()):
            v = max(called_all[ch]) if called_all[ch] else None
            why = "no sideband pair holds every check before being called jitter"
            unfit = _zero_unfit(inp.part("zero")) if inp.has("zero") else "digital zero was not played in this measurement"
            if unfit:
                why += (f"; {unfit}. Sidebands are called jitter only if nothing remains at their frequencies at "
                        "digital zero")
            res.readings.append(_value("jitter", "Sidebands called jitter, the largest, peak",
                                       None if v is None else v * 1e9, UNIT_NS, ch, reason=why, notes=(gate_note,)))
    res.record = {"jitter": rec, "spanHz": JITTER_SPAN_HZ, "note": "peak jitter per pair; skirt totals are RMS"}
    n_called = sum(len(v) for v in called_all.values())
    res.summary = (f"Sidebands as jitter: {n_called} pair{'s' if n_called != 1 else ''} called jitter."
                   if reads else "Sidebands as jitter: not read.")
    return res


# ---- X18 the clock ------------------------------------------------------------------------------------------------------

def _fit_made_from(inp: MeasInput, part: Part) -> Part:
    """The part whose tone gave `part` its clock fit: itself, or the one the session's fit was carried from
    (app.dacanalyse, analysis "fitFrom")."""
    how = (part.capture.meta or {}).get("analysis") or {}
    return inp.parts.get(how.get("fitFrom"), part) if how.get("fit") == "session" else part


def _lent_from(part: Part) -> Optional[str]:
    """The part whose clock fit timed `part` (analysis "fitFrom"); None for a part timed by a fit of its own."""
    how = (part.capture.meta or {}).get("analysis") or {}
    return (how.get("fitFrom") or None) if how.get("fit") == "session" else None


def _part_said(name: str) -> str:
    """A part in a note: "part t20", its code after the word so that the window can put its name there; a reading of the
    gain over time by its number, "reading 5" (stab:4), as all of them play one signal and have one name."""
    m = re.fullmatch(r"stab:(\d+)", name)
    return f"reading {int(m.group(1)) + 1}" if m else f"part {name}"


def _parts_said(names: Sequence[str]) -> str:
    """Parts in a note, "part t0, part t20 and part t60"; three or more readings of the gain in a row as a span,
    "readings 1 to 60"."""
    out: List[str] = []
    k = 0
    while k < len(names):
        j = k
        while (j + 1 < len(names) and names[j].startswith("stab:")
               and _part_said(names[j + 1]) == f"reading {int(_part_said(names[j]).split()[1]) + 1}"):
            j += 1
        if j - k >= 2:
            out.append(f"readings {_part_said(names[k]).split()[1]} to {_part_said(names[j]).split()[1]}")
            k = j + 1
        else:
            out.append(_part_said(names[k]))
            k += 1
    return ", ".join(out[:-1]) + " and " + out[-1] if len(out) > 1 else out[0]


def _drift_note(timed: Sequence[Tuple[str, Part]]) -> str:
    """The note of the drift over the run, a slope through the clock offsets of the parts given, in time order: their
    names, and which were timed by the fit of another part."""
    from dac.clock.fit import OFFSET_LABEL
    lent: Dict[str, List[str]] = {}
    for k, p in timed:
        if _lent_from(p):
            lent.setdefault(_lent_from(p), []).append(k)
    said = "".join(f"; {_parts_said(ks)} {'was' if len(ks) == 1 else 'were'} timed by the clock fit made from {_part_said(of)}"
                   for of, ks in lent.items())
    return (f"Relative to the analyzer's clock, of unknown accuracy ({OFFSET_LABEL}); the slope over time of the clock "
            f"offsets of {_parts_said([k for k, _ in timed])}{said}.")


CLOCK_PREFER = ("t20", "t0", "t1", "t6", "t60", "ladder:-20")


def x18_clock(inp: MeasInput) -> Result:
    """[design 10.2 X18; design 8.4]: the DAC's rate against the analyzer's in parts in a million, and its drift over
    time, from the fits of every part with a grid (the program's own two-clock fit, [design 8.1]); labelled relative
    to the analyzer's clock, of unknown accuracy."""
    from dac.clock.fit import OFFSET_LABEL
    from dac.meas.dsd import _peak_marked
    res = Result("lowlevel.x18_clock")
    label = "Clock offset"
    fits = [(k, p) for k, p in inp.parts.items() if p.grid is not None and p.grid.fit is not None
            and p.grid.fit.source != "unity"]
    if not fits:
        unity = any(p.grid is not None and p.grid.fit is not None for p in inp.parts.values())
        return _absent(res, "clockPpm", label, "ppm", "one clock (loopback): no offset to read" if unity
                       else (NOT_MEASURED if not inp.parts else "no part was fitted onto the DAC's grid"))
    order = sorted(fits, key=lambda kp: (CLOCK_PREFER.index(kp[0]) if kp[0] in CLOCK_PREFER else len(CLOCK_PREFER)))
    head_name, head = order[0]
    f = head.grid.fit
    lent = f", timed by the clock fit made from part {_lent_from(head)}" if _lent_from(head) else ""
    note = f"Relative to the analyzer's clock, of unknown accuracy ({OFFSET_LABEL}); from part {head_name}{lent}."
    res.readings.append(Reading(key="clockPpm", label=label, value=float(f.ppm), unit="ppm", notes=(note,)))
    res.readings.append(Reading(key="clockDrift", label="Clock drift within the record", value=float(f.drift_ppm_per_s),
                                unit="ppm/s", notes=(note,)))
    sig = f.sigma_s
    res.readings.append(_value("clockSigma", "Timing scatter about the fit", None if not math.isfinite(sig)
                               else sig * 1e9, UNIT_NS, "", reason="fewer than two blocks in the record", notes=(note,)))
    _peak_marked(res.readings, -3, [_fit_made_from(inp, head)])    # [SA-CD Part 2 D.3.1]: a DSD stream over its limit
    # the drift over the run from the parts their fit describes: not one timed by a tone over the continuity share of
    # its rate (the rate check's, its image beside it; at 176.4 kHz its fit read 1246 ppm and the drift -9.2 ppm/s)
    from dac.pathcheck import CONTINUITY_TOP_SHARE as _TOP
    times = [(k, (p.capture.meta or {}).get("atS"), p.grid.fit) for k, p in fits
             if not any(ln.role == "tone" and float(ln.freq) > _TOP * float(p.spec.rate)
                        for ln in (getattr(p.sent, "lines", ()) or ()))]
    timed = [(k, float(t), ft) for k, t, ft in times if t is not None]
    if len(timed) >= 2:
        timed.sort(key=lambda r: r[1])
        ts = np.array([t for _, t, _ in timed])
        pp = np.array([ft.ppm for _, _, ft in timed])
        slope = float(np.polyfit(ts, pp, 1)[0]) if np.ptp(ts) > 0 else None
        res.readings.append(_value("clockDriftOverTime", "Clock drift over the run", slope, "ppm/s", "",
                                   reason="the parts were read at one time",
                                   notes=(_drift_note([(k, inp.parts[k]) for k, _, _ in timed]),)))
        _peak_marked(res.readings, -1, [_fit_made_from(inp, inp.parts[k]) for k, _, _ in timed])
        res.series.append(_A17.linked(Series(key="clock", label="Clock offset", view="clock",
                                             x=[float(v) for v in ts], y=[float(v) for v in pp], x_unit="s",
                                             y_unit="ppm", kind="points"),
                                      ["clockPpm" if k == head_name else None for k, _, _ in timed]))
    else:
        res.readings.append(dash("clockDriftOverTime", "Clock drift over the run", "ppm/s",
                                 "the parts carry no times (two or more timed parts are needed)"))
        res.series.append(_A17.linked(Series(key="clock", label="Clock offset by part", view="clock",
                                             x=[float(i) for i in range(len(fits))],
                                             y=[float(p.grid.fit.ppm) for _, p in fits], x_unit="part", y_unit="ppm",
                                             kind="points"),
                                      ["clockPpm" if k == head_name else None for k, _ in fits]))
    res.record = {"clock": {k: {"ppm": float(p.grid.fit.ppm), "driftPpmPerS": float(p.grid.fit.drift_ppm_per_s),
                                "source": p.grid.fit.source} for k, p in fits}, "label": OFFSET_LABEL}
    res.summary = f"Clock: {res.readings[0].words()}, {OFFSET_LABEL}."
    return res


# ---- X22 balanced legs --------------------------------------------------------------------------------------------------

def x22_legs(inp: MeasInput) -> Result:
    """[design 10.2 X22]: each leg of a balanced output against ground on the two inputs (part legs or legs:<x>; the
    hot leg on the left input, the cold on the right): each leg's level, their match, the phase between them (180
    degrees ideally) and what is common to both, against the difference. The program's own reading; the design takes
    it from its independent review, not from a publication."""
    res = Result("lowlevel.x22_legs")
    parts = {k: v for k, v in inp.parts.items() if k == "legs" or k.startswith("legs:")}
    if not parts:
        return _absent(res, "legMatch", "Balanced legs, level match", UNIT_DB, NOT_MEASURED)
    rec = {}
    for name, part in parts.items():
        sfx = _suffix(name, "legs")
        key = (lambda k: f"{k}:{sfx}") if sfx else (lambda k: k)
        ch = _driven(part)[0] if len(_driven(part)) == 1 else ""
        why = _not_ready(part, split=True)
        ln = _tone_line(part, _driven(part)[0])
        hot = cold = None
        if not why and ln is not None:
            h, c = _fit_of(part, "L", float(ln.freq)), _fit_of(part, "R", float(ln.freq))
            if h is not None and c is not None:
                hot, cold = h.amp_v * np.exp(1j * h.phase), c.amp_v * np.exp(1j * c.phase)
        if hot is None or cold is None or abs(hot) == 0 or abs(cold) == 0:
            reason = why or "no tone seen on both inputs"
            for k, u in (("legHot", UNIT_DBV), ("legCold", UNIT_DBV), ("legMatch", UNIT_DB), ("legPhase", "°"),
                         ("legCommon", UNIT_DB)):
                res.readings.append(dash(key(k), f"Balanced legs, {k[3:].lower()}", u, reason, channel=ch))
            continue
        cm, dm = (hot + cold) / 2.0, hot - cold
        res.readings += [
            Reading(key=key("legHot"), label="Hot leg against ground", value=20 * math.log10(abs(hot) / math.sqrt(2)),
                    unit=UNIT_DBV, channel=ch),
            Reading(key=key("legCold"), label="Cold leg against ground",
                    value=20 * math.log10(abs(cold) / math.sqrt(2)), unit=UNIT_DBV, channel=ch),
            Reading(key=key("legMatch"), label="Balanced legs, hot over cold", value=20 * math.log10(abs(hot) / abs(cold)),
                    unit=UNIT_DB, channel=ch),
            Reading(key=key("legPhase"), label="Balanced legs, phase of hot against cold",
                    value=math.degrees(float(np.angle(hot / cold))) % 360.0, unit="°", channel=ch,
                    notes=("180° for legs in opposite phase.",)),
            _value(key("legCommon"), "Balanced legs, common part against the difference",
                   20 * math.log10(abs(cm) / abs(dm)) if abs(cm) > 0 else None, UNIT_DB, ch,
                   reason="nothing common to the legs"),
        ]
        rec[name] = {"hotV": abs(hot) / math.sqrt(2), "coldV": abs(cold) / math.sqrt(2),
                     "phaseDeg": math.degrees(float(np.angle(hot / cold))) % 360.0}
    res.record = {"legs": rec}
    r = res.reading("legMatch") or next((x for x in res.readings if x.key.startswith("legMatch")), None)
    res.summary = f"Balanced legs: match {r.words()}." if r else "Balanced legs."
    return res


# ---- X23 repeatability, X24 rates ---------------------------------------------------------------------------------------

def _level_thdn(inp: MeasInput, part: Part, ch: str) -> Tuple[Optional[float], Optional[float]]:
    """A tone part's level (dBV) and THD+N in the band (dB re the tone), from its split [design 8.3]: everything in
    the band but the tone, over the tone (a short reading for X23 and X24, not [AES17 6.3.1]'s notch)."""
    ln = _tone_line(part, ch)
    if ln is None or part.split is None:
        return None, None
    lf = _fit_of(part, ch, float(ln.freq), "tone")
    if lf is None or not lf.amp_v > 0:
        return None, None
    tone = lf.amp_v ** 2 / 2.0
    tot = _C.band_sum(part.split, ch, LOW_HZ, min(_band_edge(inp), _reach(part)), fs=int(part.grid.fs), lowpass=True)
    return _db10(tone), _db10(max(tot - tone, 0.0) / tone)


def _spread(res: Result, key: str, label: str, vals: List[float], unit: str, ch: str) -> None:
    if len(vals) < 2:
        res.readings.append(dash(f"{key}Spread", f"{label}, spread", unit, "fewer than two readings", channel=ch))
        return
    a = np.array(vals)
    res.readings.append(Reading(key=f"{key}Spread", label=f"{label}, highest less lowest", value=float(np.ptp(a)),
                                unit=unit, channel=ch, notes=(f"{len(vals)} readings.",)))
    res.readings.append(Reading(key=f"{key}Sd", label=f"{label}, standard deviation", value=float(np.std(a, ddof=1)),
                                unit=unit, channel=ch))
    res.readings.append(Reading(key=f"{key}Mean", label=f"{label}, mean", value=float(np.mean(a)), unit=unit,
                                channel=ch))


def x23_repeat(inp: MeasInput) -> Result:
    """[design 10.2 X23; design 11.2]: several readings of a headline figure and their spread, the only statement of
    uncertainty beside the three-times rule [AES17 5.2.11]. From parts rep:<n> (a tone read again: its level and THD+N
    each time), or from record["repeat"] = {"key", "label", "unit", "values": [...]} (or "readings": [Reading JSON])."""
    res = Result("lowlevel.x23_repeat")
    rep = (inp.record or {}).get("repeat")
    if isinstance(rep, dict):
        key = str(rep.get("key") or "figure")
        unit = str(rep.get("unit") or "")
        lab = str(rep.get("label") or key)
        by: Dict[str, List[float]] = {}
        for r in rep.get("readings") or [{"value": v} for v in rep.get("values") or []]:
            if not isinstance(r, dict):
                r = {"value": r}
            v = r.get("value")
            # a dash or a bound is no reading of the figure's spread
            if v is None or r.get("bound") is not None or not math.isfinite(float(v)):
                continue
            by.setdefault(str(r.get("channel") or ""), []).append(float(v))
        for ch, vals in by.items():
            for i, v in enumerate(vals):
                res.readings.append(Reading(key=f"repeat:{key}:{i}", label=f"{lab}, reading {i + 1}", value=v,
                                            unit=unit, channel=ch))
            _spread(res, "repeat", lab, vals, unit, ch)
        if not by:
            res.readings.append(dash("repeatSpread", lab, unit, "no numbers among the readings"))
    parts = inp.parts_like("rep:")
    if parts:
        lv: Dict[str, List[float]] = {c: [] for c in CHANNELS}
        th: Dict[str, List[float]] = {c: [] for c in CHANNELS}
        for name, part in parts.items():
            why = _not_ready(part, split=True)
            for ch in _driven(part):
                l, t = (None, None) if why else _level_thdn(inp, part, ch)
                sfx = _suffix(name, "rep")
                res.readings.append(_value(f"repeatLevel:{sfx}", f"Level, reading {sfx}", l, UNIT_DBV, ch,
                                           reason=why or "no tone seen"))
                res.readings.append(_value(f"repeatThdn:{sfx}", f"THD+N, reading {sfx}", t, UNIT_DB, ch,
                                           reason=why or "no tone seen"))
                if l is not None:
                    lv[ch].append(l)
                if t is not None:
                    th[ch].append(t)
        for ch in CHANNELS:
            if lv[ch] or th[ch]:
                _spread(res, "repeatLevel", "Level", lv[ch], UNIT_DB, ch)
                _spread(res, "repeatThdn", "THD+N", th[ch], UNIT_DB, ch)
    if not res.readings:
        return _absent(res, "repeatSpread", "Repeatability", "", NOT_MEASURED)
    sp = next((r for r in res.readings if r.key.endswith("Spread") and not r.is_dash), None)
    res.summary = f"Repeatability: {sp.label} {sp.words()}." if sp else "Repeatability: not enough readings."
    return res


def x24_rates(inp: MeasInput) -> Result:
    """[design 10.2 X24]: a short pass at every rate, a table by rate (the program's own table). From parts rate:<hz> (a
    tone: level and THD+N) and rate:<hz>:<f> (a second frequency: the response there against the first), or from
    record["byRate"] = {rate: {figure key: value or Reading JSON}} (results gathered by the caller)."""
    res = Result("lowlevel.x24_rates")
    table: Dict[int, Dict[str, Any]] = {}
    # each figure's reading, (key, channel), so its point is linked to it [design 8.4]
    link: Dict[int, Dict[str, Tuple[str, str]]] = {}
    by = (inp.record or {}).get("byRate")
    if isinstance(by, dict):
        for rate, figs in by.items():
            try:
                rk = int(float(rate))
            except (TypeError, ValueError):
                continue
            for key, v in (figs or {}).items():
                val = v.get("value") if isinstance(v, dict) else v
                unit = v.get("unit", "") if isinstance(v, dict) else ""
                res.readings.append(_value(f"rate:{rk}:{key}", f"{key} at {_hz(rk)}", val, unit, "",
                                           reason=(v.get("reason") if isinstance(v, dict) else None) or "no figure",
                                           bound=v.get("bound") if isinstance(v, dict) else None))
                table.setdefault(rk, {})[key] = val
                link.setdefault(rk, {})[key] = (f"rate:{rk}:{key}", "")
    mains = {}
    for name, part in inp.parts_like("rate:").items():
        bits = name.split(":")
        try:
            rk = int(float(bits[1]))
        except (IndexError, ValueError):
            continue
        if len(bits) == 2:
            mains[rk] = part
    for rk, part in sorted(mains.items()):
        why = _not_ready(part, split=True)
        for ch in _driven(part):
            l, t = (None, None) if why else _level_thdn(inp, part, ch)
            res.readings.append(_value(f"rateLevel:{rk}", f"Level at {_hz(rk)}", l, UNIT_DBV, ch,
                                       reason=why or "no tone seen"))
            res.readings.append(_value(f"rateThdn:{rk}", f"THD+N at {_hz(rk)}", t, UNIT_DB, ch,
                                       reason=why or "no tone seen"))
            table.setdefault(rk, {})[f"level{ch}"] = l
            table.setdefault(rk, {})[f"thdn{ch}"] = t
            link.setdefault(rk, {})[f"level{ch}"] = (f"rateLevel:{rk}", ch)
            link.setdefault(rk, {})[f"thdn{ch}"] = (f"rateThdn:{rk}", ch)
            for name2, p2 in inp.parts_like(f"rate:{rk}:").items():
                f2 = _suffix(name2, f"rate:{rk}")
                w2 = _not_ready(p2, split=True)
                l2 = None if (w2 or l is None) else _level_thdn(inp, p2, ch)[0]
                res.readings.append(_value(f"rateResponse:{rk}:{f2}", f"Response at {f2} Hz against the first, "
                                           f"{_hz(rk)}", None if l2 is None else l2 - l, UNIT_DB, ch,
                                           reason=w2 or "no tone seen"))
    if not res.readings:
        return _absent(res, "rateLevel", "A pass at every rate", UNIT_DBV, NOT_MEASURED)
    rates = sorted(table)
    keys = sorted({k for r in rates for k in table[r]})
    for k in keys:
        # a series is on the channel its readings were read on: where the record and the parts give one figure key on
        # two (the record names no channel), a series for each, so every point follows its own reading
        made = [link.get(r, {}).get(k) for r in rates]
        for i, ch in enumerate(dict.fromkeys(m[1] for m in made if m is not None)):
            own = [m is not None and m[1] == ch for m in made]
            res.series.append(_A17.linked(Series(key=f"rates:{k}" + (f":{ch or 'both'}" if i else ""), label=k,
                                                 view="rates", x=[float(r) for r in rates],
                                                 y=[table[r].get(k) if o else None for r, o in zip(rates, own)],
                                                 x_unit="Hz", y_unit="", channel=ch, kind="points"),
                                          [m[0] if o else None for m, o in zip(made, own)]))
    res.record = {"byRate": {str(r): table[r] for r in rates}}
    res.summary = f"A pass at {len(rates)} rate{'s' if len(rates) != 1 else ''}."
    return res


# ---- X26 the DAC's own noise --------------------------------------------------------------------------------------------

def _own_noise(inp: MeasInput, part: Part, ch: str, gain: Optional[float], lo: float, hi: float) -> Dict[str, Any]:
    """Output noise less the signal's own (dither) noise, by power [Dunn AN-5 p. 111], in dB re full scale; its
    scatter (each noise power's relative scatter 1 / sqrt(B T), the program's own estimate)."""
    fs = int(part.grid.fs)
    p_m = _C.band_parts(part.split, ch, lo, hi, fs=fs)[1]
    if part.split.method == "period-average" and part.grid.periods >= 2:
        p_m *= _C.remainder_noise_factor(int(part.grid.periods))
    sig = part.sent
    passes = 1 if sig.looped else int(max(1, min(OWN_NOISE_PASSES, part.grid.periods or 1)))
    a = _A.as_sent(sig, band=(lo, hi), passes=passes)
    s_db = (a.by_channel.get(ch) or {}).get("noiseDbfs")
    S = 10.0 ** (s_db / 10.0) if s_db is not None else 0.0
    M = p_m / (gain * gain / 2.0)
    T = len(part.split.remainder[ch]) / float(fs)
    bt = max(1.0, (hi - lo) * T)
    t_sent = passes * int(sig.period) / float(part.spec.rate)
    sd = math.hypot(M / math.sqrt(bt), (S / math.sqrt(max(1.0, (hi - lo) * t_sent))) if not sig.looped else 0.0)
    own = M - S
    if own > OWN_SIGMAS * sd:
        val, bound = _db10(own), None
    else:
        val, bound = _db10(max(own, 0.0) + OWN_SIGMAS * sd), "<"
    return {"measuredDbfs": _db10(M), "sentDbfs": s_db, "ownDbfs": val, "bound": bound, "own": own, "sd": sd,
            "passes": passes}


def x26_own_noise(inp: MeasInput) -> Result:
    """[design 10.2 X26; Dunn AN-5 pp. 109-112]: the DAC's own noise: output noise less the test signal's own dither
    noise (known exactly from the analysis as sent, where Dunn takes it from the dither's formula [Dunn AN-5 p. 109]),
    by power, both in the same band at the same point [Dunn AN-5 p. 111]; with the -60 dB tone (t60) against digital
    zero (zero). A difference between the two is noise modulation (6.5 dB in Dunn's example, [Dunn AN-5 p. 112])."""
    res = Result("lowlevel.x26_own_noise")
    have = [n for n in ("t60", "zero") if inp.has(n)]
    if not have:
        return _absent(res, "ownNoise", "The DAC's own noise", UNIT_DBFS, NOT_MEASURED)
    lo = LOW_HZ
    cz = _characterisation(inp)
    gains: Dict[str, Optional[float]] = {}
    if inp.has("t60") and not _not_ready(inp.part("t60"), split=True):
        for ch in CHANNELS:
            gains[ch] = _gain_peak(inp.part("t60"), ch)
    fs_v = _fs_rms_v(inp)
    got: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for name in ("t60", "zero"):
        if not inp.has(name):
            res.readings.append(dash(f"ownNoise:{name}", f"The DAC's own noise, {name}", UNIT_DBFS, NOT_MEASURED))
            continue
        part = inp.part(name)
        why = _not_ready(part, split=True) or (_zero_unfit(part) if name == "zero" else None)
        chans = _driven(part) if name == "t60" else list(CHANNELS)
        hi = min(_band_edge(inp), _reach(part)) if not why else 0.0
        for ch in chans:
            g = gains.get(ch) or (fs_v * math.sqrt(2.0) if fs_v else None)
            if why or not g:
                reason = why or "the DAC's volts per full scale are not known (no t60 tone and no full-scale output)"
                res.readings.append(dash(f"ownNoise:{name}", f"The DAC's own noise, {name}", UNIT_DBFS, reason,
                                         channel=ch))
                continue
            o = _own_noise(inp, part, ch, g, lo, hi)
            got.setdefault(name, {})[ch] = o
            notes = [f"Output noise {_W.db(o['measuredDbfs'], UNIT_DBFS)} less the signal's own "
                     f"{_W.db(o['sentDbfs'], UNIT_DBFS)} (as sent, {o['passes']} passes), {_hz(lo)} to {_hz(hi)}, "
                     f"unweighted, by power.", "The analyzer's own noise is in it."]
            r = _value(f"ownNoise:{name}", f"The DAC's own noise, {'with the −60 dB tone' if name == 't60' else 'at digital zero'}",
                       o["ownDbfs"], UNIT_DBFS, ch, reason="nothing in the band", bound=o["bound"], notes=notes)
            own_db = None
            if cz is not None:
                an = cz.own_noise(part.capture.input_range, part.capture.fs, ch)
                if an is not None:
                    own_db = float(an) + 10.0 * math.log10((hi - lo) / (_T.UPPER_BAND_EDGE_HZ - LOW_HZ)) \
                        - 20.0 * math.log10(g / math.sqrt(2.0))
            if not r.is_dash and r.bound is None:
                r = _ST.judged(r, own_db, kind="noise")
            res.readings.append(r)
            res.readings.append(_value(f"outputNoise:{name}", f"Output noise, {name}", o["measuredDbfs"], UNIT_DBFS,
                                       ch, reason="nothing in the band"))
            res.readings.append(_value(f"ditherNoise:{name}", f"The signal's own noise as sent, {name}",
                                       o["sentDbfs"], UNIT_DBFS, ch, reason="the signal carries no noise in the band"))
    for ch in CHANNELS:
        a, b = got.get("t60", {}).get(ch), got.get("zero", {}).get(ch)
        if a is None and b is None:
            continue
        lab = "The DAC's own noise, with signal against idle"
        if a is None or b is None:
            res.readings.append(dash("ownNoiseModulation", lab, UNIT_DB, NOT_MEASURED, channel=ch))
        elif a["bound"] or b["bound"]:
            res.readings.append(dash("ownNoiseModulation", lab, UNIT_DB,
                                     "one of the two is only a bound: the DAC's own noise is under what can be read",
                                     channel=ch))
        else:
            res.readings.append(Reading(key="ownNoiseModulation", label=lab, value=a["ownDbfs"] - b["ownDbfs"],
                                        unit=UNIT_DB, channel=ch,
                                        notes=("A difference is noise modulation [Dunn pp.109-111].",)))
    res.record = {"ownNoise": got}
    r = res.reading("ownNoise:t60") or res.reading("ownNoise:zero")
    res.summary = f"The DAC's own noise: {r.words()}." if r else "The DAC's own noise."
    return res


# ---- X27 truncation inside the DAC --------------------------------------------------------------------------------------

def x27_truncation(inp: MeasInput) -> Result:
    """[design 10.2 X27; Dunn AN-5 p. 67]: 997 Hz at -60 dBFS, dithered (part trunc), averaged in step over its
    periods (where Dunn averages 256 FFT power spectra; averaging in step reaches lower still, [design 7.3]): the lines
    related to the tone (its harmonics, aliased about the DAC's rate included) each seen over the averaged noise per
    bin and given in dBFS and against the integrated noise in the band."""
    res = Result("lowlevel.x27_truncation")
    label = "Truncation: strongest line related to the tone"
    if not inp.has("trunc"):
        return _absent(res, "truncWorst", label, UNIT_DBFS, NOT_MEASURED)
    part = inp.part("trunc")
    why = _not_ready(part, period=True)
    if why:
        return _absent(res, "truncWorst", label, UNIT_DBFS, why)
    edge = min(_band_edge(inp), _reach(part))
    rate = int(part.spec.rate)
    per = int(part.grid.periods)
    period = int(part.sent.period)
    rec = {}
    for ch in _driven(part):
        ln = _tone_line(part, ch)
        x = _x(part, ch)
        n, fs = len(x), part.grid.fs
        X = _exact(x)
        P = np.abs(X) ** 2 / 2.0
        if ln is None or ln.cycles <= 0:
            res.readings.append(dash("truncWorst", label, UNIT_DBFS, "no tone in the signal", channel=ch))
            continue
        bt = int(ln.cycles) * per
        g = float(abs(X[bt])) / float(ln.amp)
        if not g > 0:
            res.readings.append(dash("truncWorst", label, UNIT_DBFS, "no tone seen", channel=ch))
            continue
        if per < 2:
            res.readings.append(dash("truncWorst", label, UNIT_DBFS, "one period only: no noise between its lines to "
                                     "judge them by", channel=ch))
            continue
        # On co-prime cycles every bin of the period is a harmonic of the tone, aliased about the DAC's rate
        # (order k = m / cycles modulo the period): all of them are "related to the tone". What is locked to the
        # period sits on those bins; the noise per bin is read from the bins between them.
        c_t = int(ln.cycles)
        inv = pow(c_t, -1, period) if math.gcd(c_t, period) == 1 else None
        m_top = min(int(edge * period / rate), period // 2)
        m = np.arange(1, m_top + 1)
        m = m[(m * rate / period >= LOW_HZ) & (m != c_t)]
        # With a period of a second or so every bin of it is a harmonic of the tone, so a stray line there would be
        # read as one: the mains multiples and USB frame rates are taken out, as for idle tones.
        fm = m * rate / period
        half = max(IDLE_MAINS_HALF_HZ, 1.5 * rate / period)
        clear = np.ones(len(m), dtype=bool)
        for mh in _mains(inp):
            h = np.round(fm / mh)
            clear &= ~((h >= 1) & (np.abs(fm - h * mh) <= half))
        for u in _T.USB_FRAME_HZ:
            clear &= np.abs(fm - u) > half
        n_out = int(np.count_nonzero(~clear))
        m = m[clear]
        f_bins = np.arange(len(X)) * fs / n
        band = (f_bins >= LOW_HZ) & (f_bins <= edge)
        off = band & ((np.arange(len(X)) % per) != 0)
        w = np.ones(2 * NOISE_BINS * per + 1)
        num = np.convolve(P * off, w, "same")
        den = np.convolve(off.astype(float), w, "same")
        npb = np.where(den > 0, num / np.where(den > 0, den, 1.0), np.inf)
        b = m * per
        hit = m[P[b] > LINE_SEEN_TIMES * npb[b]]
        # a line that stands at digital zero too (when it was played) is not the tone's
        at_zero = _zero_lines(inp, ch, [mm * rate / period for mm in hit.tolist()]) if hit.size else None
        n_zero = 0
        if at_zero is not None:
            n_zero = int(sum(at_zero))
            hit = hit[~np.array(at_zero, dtype=bool)]
        fsp = g * g / 2.0                         # a full-scale sine's power in V^2
        noise = float(np.sum(P[band])) - float(P[bt]) - float(np.sum(P[hit * per]))
        seen = []
        for mm in hit.tolist():
            k = (mm * inv) % period if inv is not None else 0
            k = min(k, period - k) if k else 0
            p = float(P[mm * per])
            seen.append({"order": int(k), "hz": mm * rate / period, "aliased": bool(k and k * ln.freq > rate / 2.0),
                         "dbfs": _db10(p / fsp), "reNoiseDb": _db10(p / noise) if noise > 0 else None})
        seen.sort(key=lambda d: -d["dbfs"])
        avg_note = (f"Averaged in step over {per} periods" + ("" if per >= TRUNC_AVERAGES else
                                                             f" (fewer than the {TRUNC_AVERAGES} asked)") +
                    f"; every line of the period in the band looked at ({len(m)}), each a harmonic of the tone, "
                    f"aliased about {_hz(rate)} or not; {n_out} within {_W.num(half, 'Hz')} of the mains multiples "
                    f"and USB frame rates left out" + ("" if at_zero is None else
                                                      f"; {n_zero} standing at digital zero too left out") + ".")
        cand = m
        if seen:
            top = seen[0]
            res.readings.append(Reading(key="truncWorst", label=label, value=top["dbfs"], unit=UNIT_DBFS, channel=ch,
                                        notes=(f"Order {top['order']} at {_hz(top['hz'])}"
                                               + (", aliased" if top["aliased"] else "") + ".", avg_note)))
        else:
            npb_all = float(np.mean(P[off])) if np.any(off) else noise / max(1, int(np.count_nonzero(band)))
            res.readings.append(Reading(key="truncWorst", label=label, value=_db10(LINE_SEEN_TIMES * npb_all / fsp),
                                        unit=UNIT_DBFS, channel=ch, bound="<",
                                        notes=("No tone-related line stands over the noise per bin.", avg_note)))
        res.readings.append(Reading(key="truncLines", label="Truncation: tone-related lines seen", value=float(len(seen)),
                                    unit="", channel=ch))
        res.readings.append(_value("truncNoise", f"Integrated noise, {_hz(LOW_HZ)} to {_hz(edge)}",
                                   _db10(noise / fsp), UNIT_DBFS, ch, reason="nothing in the band"))
        for d in seen[:TRUNC_SHOWN]:
            res.readings.append(Reading(key=f"trunc:{_k(round(d['hz'], 1))}",
                                        label=f"Tone-related line at {_hz(d['hz'])} (order {d['order']}"
                                              f"{', aliased' if d['aliased'] else ''})",
                                        value=d["dbfs"], unit=UNIT_DBFS, channel=ch,
                                        notes=(f"{_W.db(d['reNoiseDb'])} against the integrated noise.",)))
        if seen:
            res.series.append(_A17.linked(Series(key=f"trunc:{ch}", label=f"Tone-related lines, {ch}",
                                                 view="spectrum", x=[d["hz"] for d in seen],
                                                 y=[d["dbfs"] for d in seen], x_unit="Hz", y_unit=UNIT_DBFS,
                                                 channel=ch, kind="stem"),
                                          [f"trunc:{_k(round(d['hz'], 1))}" if i < TRUNC_SHOWN else None
                                           for i, d in enumerate(seen)]))
        rec[ch] = {"seen": seen, "noiseDbfs": _db10(noise / fsp), "periods": per, "candidates": len(cand),
                   "leftOutMains": n_out, "leftOutAtZero": n_zero}
    res.record = {"truncation": rec}
    r = res.reading("truncWorst")
    res.summary = f"Truncation: {r.words()}." if r else "Truncation."
    return res
