"""Loop lengths, bins, co-prime cycle counts, mains-clear periods and AES17's stepped frequencies [design 5.1, 5.3;
AES17 5.4].

A signal loops after a whole number of frames, the period N, and every component lies on a bin of it: k whole cycles
in the loop, at k * rate / N Hz. A tone whose k shares a factor with N repeats a handful of sample phases (16 kHz at
48 kHz has three), so [design 5.1] asks for gcd(k, N) = 1 and moves a frequency that would share one to the nearest
bin that doesn't ([AES17 5.2.3] has its meters integrate long enough that "enough codes are exercised"; a tone that
repeats three codes defeats that however long the reading). The loop search and the mains-clear period are the
program's own methods. Plain arithmetic: of the package it imports only dac.thresholds (the constants) and dac.text
(words).
"""
from __future__ import annotations

import math
from fractions import Fraction
from typing import List, Optional, Tuple

import numpy as np

from dac import text as _W
from dac import thresholds as _T

# [design 5.3; AES17 5.1.4]: a moved tone stays far inside AES17's 0.05 % for a generator's frequency. The loop is the
# shortest whose nearest co-prime bin is within a tenth of that (the tenth is the program's choice).
LOOP_MOVE_TOL_REL = 0.05e-2 / 10
LOOP_SCAN_CHUNK = 1 << 16     # periods tried at a time when searching for a loop length

# [design 5.1]: what a period read by averaging keeps clear of. Mains to the fifth harmonic, and the USB frame rates.
# Defined once in dac.thresholds; the names here are kept as aliases of those.
MAINS_HZ = _T.MAINS_HZ
MAINS_ORDERS = _T.MAINS_ORDERS
USB_FRAME_HZ = _T.USB_FRAME_HZ
# "Bins" in mains_clear_period are bins of the record the signal is averaged over, so the caller passes that record's
# length (record_s): there is no default, because one reading's 1.4 s (dac.thresholds ACQUISITION_S_DEFAULT) allows only
# periods of under about 2 800 frames at 48 kHz, and a usual multitone period needs the whole averaged length.
MAINS_CLEAR_SEARCH = 0.5      # how far from near_frames a mains-clear period is looked for, as a fraction of it

# [design 5.3; AES17 5.4, Table 3]: Table 3's nominal frequencies, 20 Hz to 20 kHz, are the series made here from
# these ten values a decade (the same as app/engine.py's ISO3); its octave ones, set in bold in the table, are 31.5,
# 63, 125 ... 16 000 Hz.
_R10 = (10.0, 12.5, 16.0, 20.0, 25.0, 31.5, 40.0, 50.0, 63.0, 80.0)
AES17_LOW_HZ = 20.0
AES17_REF_HZ = 997.0          # AES17's reference frequency, in place of 1 kHz [AES17 3.12.1, 6.2.1, 6.2.3]
# A stepped tone stays under this share of the DAC's rate, as app/dacsource.py bounds its sweeps: a tone at the
# rate's half has no co-prime bin, and the DAC's own filter is falling there. The program's choice.
AES17_TOP_SHARE = 0.49
# A frequency of the standard series this close to a sweep's top is taken as the top (one tone, not two side by side).
# The program's choice, as are the two below.
AES17_SWEEP_SLACK = 0.01
# [AES17 5.4] Table 3's nominal values round the geometric steps: 125 to 160 Hz is 1.28, not 2^(1/3) = 1.26. A step of
# the clause's width allows this share over it, so the table's own series meets the clause.
AES17_STEP_SLACK = 0.02
# ... but 997 Hz is 997 Hz, and a sweep reaches its ends, within [AES17 5.1.4]'s 0.05 % for a generator: 1 kHz is not
# 997 Hz, nor 19 850 Hz a 20 kHz band-edge. It holds every tone as played, moved onto a co-prime bin by under a part in
# 20 000 or off a sub-multiple of the rate by 0.02 %.
AES17_REF_SLACK = 0.05e-2
_SWEEP_STEP_OCTAVES = {"octave": 1.0, "third": 1.0 / 3.0}


def bin_freq(rate: int, period: int, cycles: int) -> float:
    """The frequency of a bin: cycles * rate / period, Hz."""
    return cycles * float(rate) / period


def _check_rate(rate) -> int:
    if isinstance(rate, bool) or not isinstance(rate, (int, np.integer)) or rate <= 0:
        raise ValueError(f"a sample rate must be a whole number of hertz above zero, not {rate!r}")
    return int(rate)


def loop_length(rate: int, freq: float, *, min_frames: int = 4096, max_frames: int = 1 << 20,
                edges: Optional[Tuple[float, float]] = (AES17_LOW_HZ, _T.UPPER_BAND_EDGE_HZ)) -> Tuple[int, int]:
    """The period N (frames) and cycle count k of a loop for a tone of `freq` Hz, with gcd(k, N) = 1 [design 5.1]. The
    search is the program's own.

    The frequency used is k * rate / N (bin_freq). It is the frequency asked whenever that lies on a co-prime bin of a
    loop of min_frames to max_frames (997 Hz at 48 kHz: a loop of a second, 997 cycles). Otherwise the loop is the
    shortest whose nearest co-prime bin is within LOOP_MOVE_TOL_REL of the frequency asked, or, if none is, the one
    whose nearest co-prime bin is nearest; the move is then less than one bin of that loop. 16 kHz at 48 kHz, which
    on any loop of whole hertz shares a factor of three, moves by less than a part in 20 000.

    edges (low, upper band-edge; None: no edge): a tone asked at an edge, or within LOOP_MOVE_TOL_REL of it, is moved
    only into the band, never past the edge (a 20 kHz tone only down, a 20 Hz tone only up). A tone moved past the
    edge leaves the passband every band sum reads [AES17 3.4]: at 96 kHz the nearest co-prime bin to 20 kHz is
    20 000.98 Hz, and a THD+N read from 20 Hz to 20 kHz would then lose its own fundamental.
    """
    rate = _check_rate(rate)
    f = float(freq)
    if not math.isfinite(f) or not 0.0 < f < rate / 2.0:
        raise ValueError(f"a tone must lie above 0 Hz and below half the sample rate, not {freq!r} Hz at {rate} Hz")
    lo, hi = int(min_frames), int(max_frames)
    if lo < 3 or hi < lo:
        raise ValueError(f"no loop can be from {min_frames} to {max_frames} frames")
    top, bottom = _edge_limits(f, edges)

    # exact: f / rate = p / q in lowest terms puts the tone on a bin of N = q j as k = p j, co-prime only for j = 1
    r = Fraction(f).limit_denominator(1 << 40) / rate
    if abs(float(r) * rate - f) <= 1e-9 * f and lo <= r.denominator <= hi and bottom <= f <= top:
        return int(r.denominator), int(r.numerator)

    tol = LOOP_MOVE_TOL_REL * f
    best: Optional[Tuple[float, int, int]] = None          # (move in Hz, N, k)
    for start in range(lo, hi + 1, LOOP_SCAN_CHUNK):
        N = np.arange(start, min(start + LOOP_SCAN_CHUNK, hi + 1), dtype=np.int64)
        x = f * N / rate                                    # where the tone falls, in bins of each period
        fl = np.floor(x).astype(np.int64)
        moves = np.full(N.size, np.inf)
        ks = np.zeros(N.size, dtype=np.int64)
        # the nearest co-prime bin is among these four or none is; a tone held on one side of an edge has only half
        # of them, so one more on that side
        cands = (fl - 1, fl, fl + 1, fl + 2) + ((fl - 2,) if top < math.inf else ()) + \
            ((fl + 3,) if bottom > 0.0 else ())
        for k in cands:
            ok = (k >= 1) & (2 * k < N) & (np.gcd(k, N) == 1)
            # inside the edges, exactly: a band sum counts a line at its ends, never a hair past them
            ok &= (k * float(rate) <= top * N) & (k * float(rate) >= bottom * N)
            mv = np.where(ok, np.abs(k - x) * rate / N, np.inf)
            take = mv < moves
            moves[take] = mv[take]
            ks[take] = k[take]
        hit = np.nonzero(moves <= tol)[0]
        if hit.size:
            i = int(hit[0])
            return int(N[i]), int(ks[i])
        i = int(np.argmin(moves))
        if np.isfinite(moves[i]) and (best is None or moves[i] < best[0]):
            best = (float(moves[i]), int(N[i]), int(ks[i]))
    if best is None:
        raise ValueError(f"no loop of {lo} to {hi} frames holds a tone of {f} Hz at {rate} Hz on a co-prime bin")
    return best[1], best[2]


def _edge_limits(f: float, edges: Optional[Tuple[float, float]]) -> Tuple[float, float]:
    """(highest, lowest) frequency a tone asked at f may be moved to: at or within LOOP_MOVE_TOL_REL of the upper
    band-edge, no higher than the edge or f; at or within it of the low edge, no lower than the edge or f; else
    unbounded (inf, 0)."""
    top, bottom = math.inf, 0.0
    if edges is None:
        return top, bottom
    low, upper = edges
    if upper is not None and abs(f - float(upper)) <= LOOP_MOVE_TOL_REL * float(upper):
        top = min(f, float(upper))
    if low is not None and abs(f - float(low)) <= LOOP_MOVE_TOL_REL * float(low):
        bottom = max(f, float(low))
    return top, bottom


def distinct_phases(period: int, cycles: int) -> int:
    """How many different sample phases a tone of `cycles` cycles in a loop of `period` frames visits: period / gcd."""
    return int(period) // math.gcd(int(period), int(cycles))


def _keep_clear_hz(rate: int) -> List[float]:
    out = [m * h for m in MAINS_HZ for h in range(1, MAINS_ORDERS + 1)] + list(USB_FRAME_HZ)
    return sorted(f for f in set(out) if f < rate / 2.0)


def _check_record(record_s) -> float:
    ok = isinstance(record_s, (int, float, np.integer, np.floating)) and not isinstance(record_s, bool)
    r = float(record_s) if ok else math.nan
    if not math.isfinite(r) or r <= 0.0:
        raise ValueError(f"the averaged record must be a length in seconds above zero, not {record_s!r}")
    return r


def mains_clearance_bins(rate: int, period: int, *, record_s: float) -> float:
    """The least distance, in bins of the averaged record, from mains to its fifth harmonic and the USB frame
    rates to the nearest bin of the period.

    record_s is the length the signal is averaged over in step (all the periods averaged, not one reading's 1.4 s).
    The record is the whole number of periods in it (at least one); its bins are rate / (P N) apart and the
    period's bins every P of them, so averaging in step passes what lies near a period's bin and rejects the rest.
    """
    rate = _check_rate(rate)
    record_s = _check_record(record_s)
    N = int(period)
    if N < 1:
        raise ValueError(f"a period must be a whole number of frames, not {period!r}")
    P = max(1, int(record_s * rate // N))
    worst = math.inf
    for f in _keep_clear_hz(rate):
        y = f * P * N / rate                        # in record bins
        d = abs(y - P * round(y / P))               # to the nearest bin of the period
        worst = min(worst, d)
    return worst


def mains_clear(rate: int, period: int, *, record_s: float, bins: int = _T.MAINS_CLEAR_BINS) -> bool:
    """True when nothing of [design 5.1]'s list (50 and 60 Hz to the fifth harmonic, 1 kHz and 8 kHz) lies within
    `bins` bins of the averaged record (record_s seconds) of a bin of the period, at the nominal rate."""
    return mains_clearance_bins(rate, period, record_s=record_s) > bins


def mains_clear_period(rate: int, *, near_frames: int, record_s: float, bins: int = _T.MAINS_CLEAR_BINS) -> int:
    """The period nearest `near_frames` that keeps clear of the mains [design 5.1], for signals read by averaging over
    their period (noise, multitones, low-level waveforms). The program's own search.

    record_s is the length the signal will be averaged over in step, seconds: the number of periods averaged times
    the period. "Within `bins` bins" is counted in bins of that record, since a bin of the period itself is wider
    than any distance a tone can be from one; see mains_clearance_bins. A period of a whole second can't obey the
    rule: every hertz is one of its bins. Keeping all twelve frequencies `bins` bins clear needs a record of a few
    dozen periods (with bins = 3, about 24 or more): at 48 kHz, one reading of 1.4 s finds 2 749 frames for 4 096
    asked, and 65 536 frames needs about 40 s. Raises ValueError when no period within half of near_frames either
    side keeps clear in the record given.
    """
    rate = _check_rate(rate)
    record_s = _check_record(record_s)
    n0 = int(near_frames)
    if n0 < 2:
        raise ValueError(f"a period must be at least two frames, not {near_frames!r}")
    reach = max(1, int(n0 * MAINS_CLEAR_SEARCH))
    for d in range(reach + 1):
        for N in ((n0,) if d == 0 else (n0 - d, n0 + d)):
            if N >= 2 and mains_clear(rate, N, bins=bins, record_s=record_s):
                return N
    raise ValueError(f"no period near {n0} frames at {rate} Hz keeps the mains {bins} bins clear of its own bins in "
                     f"an averaged record of {_W.num(record_s, 's')}; a longer record allows a longer period")


def is_exact_submultiple(rate: int, freq: float) -> bool:
    """True when the sample rate is a whole number of cycles of the tone (12 kHz or 1 kHz at 48 kHz), so that an
    undithered tone repeats the same few samples and its quantisation error piles up on harmonics [design 5.2], as
    Kester's tutorial MT-013 (Analog Devices, 2008), p.6, says of integer ratios between clock and tone."""
    rate = _check_rate(rate)
    f = float(freq)
    if not math.isfinite(f) or f <= 0.0:
        raise ValueError(f"a tone's frequency must be above 0 Hz, not {freq!r}")
    ratio = rate / f
    return abs(ratio - round(ratio)) <= 1e-9 * ratio


def _r10_series(top_hz: float) -> List[float]:
    out = []
    decade = 1.0
    while True:
        for m in _R10:
            v = round(m * decade, 6)
            if v > top_hz * (1 + 1e-9):
                return out
            if v >= AES17_LOW_HZ * (1 - 1e-9):
                out.append(v)
        decade *= 10.0


def aes17_frequencies(kind: str = "octave", top_hz: float = 20000.0) -> List[float]:
    """The standard frequencies of [AES17 5.4, Table 3], from 20 Hz to top_hz (before loop_length moves each onto a
    co-prime bin).

    Table 3's series, 20, 25, 31.5 ... 16 000, 20 000 Hz, made here from its ten values a decade (the table itself
    refers to IEC 61260-1). "third" is all of them, as Table 3 asks for third-octave-spaced measurements; "octave" is
    the ones Table 3 sets in bold for octave-spaced ones, every third centre anchored on 1 kHz (31.5, 63, 125 ...
    16 000 Hz: no 20 Hz and no 20 kHz). 997 Hz stands in place of 1 kHz, as the clauses that name a tone ask
    [AES17 3.12.1, 6.2.3]. Above 20 kHz, past Table 3, the same series continues (25 000, 31 500, 40 000 Hz) for wider
    band-edges: the program's extension. A clause that sweeps "from 20 Hz to the upper band-edge" needs its end points
    as well: aes17_sweep [design errata E5].
    """
    if kind not in ("octave", "third"):
        raise ValueError(f"kind must be 'octave' or 'third', not {kind!r}")
    top = float(top_hz)
    if not math.isfinite(top) or top < AES17_LOW_HZ:
        raise ValueError(f"the band-edge must be at least {_W.num(AES17_LOW_HZ, 'Hz')}, not {top_hz!r}")
    thirds = _r10_series(top)
    if kind == "octave":
        # an R10 centre v is the nominal of 10**(i/10) Hz; octaves are the i three apart from 1 kHz's i = 30
        thirds = [v for v in thirds if (round(10.0 * math.log10(v)) - 30) % 3 == 0]
    return [AES17_REF_HZ if v == 1000.0 else float(v) for v in thirds]


def aes17_top(top_hz: float = 20000.0, rate: Optional[int] = None) -> float:
    """The highest tone of a sweep to top_hz, the upper band-edge [AES17 3.3, 4.3]: top_hz itself, or under
    AES17_TOP_SHARE of the DAC's rate when that is lower (what app/dacsource.py plays to)."""
    top = float(top_hz)
    if rate is not None:
        top = min(top, AES17_TOP_SHARE * _check_rate(rate))
    if not math.isfinite(top) or top < AES17_LOW_HZ:
        raise ValueError(f"a sweep's top must be at least {_W.num(AES17_LOW_HZ, 'Hz')}, not {_W.num(top, 'Hz')}")
    return top


def aes17_sweep(step: str = "octave", top_hz: float = 20000.0, rate: Optional[int] = None) -> List[float]:
    """The tones of a clause that varies the frequency from 20 Hz to the upper band-edge ([AES17 6.2.3, 6.2.7, 6.3.2,
    6.5.2, 6.5.5] and the optional sweeps of [AES17 6.2.1, 6.2.6] in steps of no more than an octave; [AES17 6.6.7] in
    steps of no more than a third of an octave), as asked for (before loop_length moves each onto a co-prime bin).

    The end points are 20 Hz and the top (aes17_top: top_hz, or under AES17_TOP_SHARE of `rate` when that is lower);
    between them Table 3's octave or third-octave series (aes17_frequencies), 997 Hz among them. A series value
    within AES17_SWEEP_SLACK of the top is the top. At 44.1 or 48 kHz and a 20 kHz band-edge, by octaves: 20, 31.5,
    63, 125, 250, 500, 997, 2000, 4000, 8000, 16 000 and 20 000 Hz. The end points follow [design errata E5].
    """
    if step not in _SWEEP_STEP_OCTAVES:
        raise ValueError(f"step must be 'octave' or 'third', not {step!r}")
    top = aes17_top(top_hz, rate)
    inner = [f for f in aes17_frequencies(step, top)
             if AES17_LOW_HZ * (1 + 1e-9) < f < top * (1.0 - AES17_SWEEP_SLACK)]
    return [AES17_LOW_HZ] + inner + ([top] if top > AES17_LOW_HZ * (1 + 1e-9) else [])


def aes17_sweep_shortfalls(freqs, step: str = "octave", top_hz: float = 20000.0, rate: Optional[int] = None,
                           ref_hz: Optional[float] = None) -> List[str]:
    """Where the frequencies swept fall short of a clause that sweeps from 20 Hz to the upper band-edge in steps of
    no more than an octave or a third of one (the sweeps of aes17_sweep), in words for a departure after the clause
    ("AES17 6.2.3: " + each): the lowest above 20 Hz, the highest under top_hz, the upper band-edge [AES17 3.3, 4.3],
    a step wider than the clause's, and, with ref_hz ([AES17 6.2.3]'s 997 Hz), that frequency missing (it and the ends
    within AES17_REF_SLACK, a step within AES17_STEP_SLACK). Finer steps and a wider range meet the
    clause [AES17 5.3]. Empty when the sweep meets it.

    The end is judged against the band-edge itself, not aes17_top: a band-edge above AES17_TOP_SHARE of `rate` is one
    the program cannot play to, and the sweep then falls short of the clause [design errata E5]: with `rate`, an end under
    the band-edge where that share of the rate is under it departs even inside AES17_REF_SLACK (the slack is for
    tones moved onto a bin, not for a top the program cannot reach), and the words give the reason."""
    if step not in _SWEEP_STEP_OCTAVES:
        raise ValueError(f"step must be 'octave' or 'third', not {step!r}")
    if rate is not None:
        _check_rate(rate)
    fs = sorted(float(f) for f in freqs if f is not None and float(f) > 0.0)
    if not fs:
        return ["no frequency was swept"]
    top = aes17_top(top_hz)
    capped = rate is not None and aes17_top(top_hz, rate) < top
    slack = AES17_REF_SLACK
    out = []
    if fs[0] > AES17_LOW_HZ * (1.0 + slack):
        n = 3 if fs[0] > AES17_LOW_HZ * 1.05 else 4                              # (20.15 Hz, not "20.1 Hz")
        out.append(f"the sweep starts at {_W.num(fs[0], 'Hz', n=n)}, not {_W.num(AES17_LOW_HZ, 'Hz')}")
    if fs[-1] < top * (1.0 - slack) or (capped and fs[-1] < top):
        n = 4 if _W.num(fs[-1], "Hz", n=4) != _W.num(top, "Hz", n=4) else 6     # two figures that differ in print
        end = f"the sweep ends at {_W.num(fs[-1], 'Hz', n=n)}, under {_W.num(top, 'Hz', n=n)}"
        if capped:
            end += (f": tones are played only to {_W.num(AES17_TOP_SHARE, n=2)} of the DAC's rate, "
                    f"{_W.num(aes17_top(top_hz, rate), 'Hz', n=4)}")
        out.append(end)
    most = _SWEEP_STEP_OCTAVES[step]
    widest = max((math.log2(b / a) for a, b in zip(fs, fs[1:])), default=0.0)
    if widest > most + math.log2(1.0 + AES17_STEP_SLACK):
        if step == "octave":
            out.append(f"the sweep steps by up to {_W.num(widest)} octaves, not one at most")
        else:
            out.append(f"the sweep steps by up to {_W.num(widest * 3.0)} third octaves, not one at most")
    if ref_hz is not None and not any(abs(f - ref_hz) <= AES17_REF_SLACK * ref_hz for f in fs):
        out.append(f"{_W.num(ref_hz, 'Hz')} is not among the frequencies")
    return out
