"""The tonal signals of [design 5.3]: sine, digital zero, tone pairs, the polarity signals, the signal-modulation
tone, the rate-check tone, the low-level dithered tone, the known-distortion signal and the pilot; and three equal
tones, the analogue Intermodulation page's Three-tone signal made as a test file's signal (the program's own, 0.50.0).

Sources, kind by kind: the sine at 997 Hz [AES17 3.12.1]; digital zero as dither alone [AES17 3.14], or all-zero codes,
on which a DAC may mute [Dunn AN-5 p.106]; the pairs [AES17 6.3.5, 6.3.6] and the design's others [design 5.3]; the
polarity burst and the two-tone [AES17 6.2.8 a, b]; the signal-modulation tone [AES17 6.4.4]; the low-level dithered
tone [Dunn AN-5 pp.124-125; design 6.2]; the known-distortion signal [AP 2700 p.105; design 10.4]. The rate-check
tone [design 6.2] and the pilot [design 4.3, 8.5] are the program's own.

Every one follows [design 5.1]. It loops after a whole number of frames with every component on a bin of the loop, and
each independent tone's cycle count shares no factor with the loop's length, so its samples fall on many codes; a
frequency that can't is moved to the nearest bin that can, and the move is written in the signal's notes. Harmonics
of a tone (the polarity signal's 1994 Hz, the known-distortion harmonic) stay exact multiples of it. Levels are set
from the components' amplitudes, never by scaling to the largest sample: a signal that is not one sine takes the
level of a sine with the same peak by formula [design 9.1; AP 2700 p.102]. The quantiser rounds to nearest, ties to
even [design 5.2], and dither is fresh for every pass of the loop (dac.model.PcmSignal.frames) [AES17 5.1.3]. A
full-level signal is lowered so that its peak, with the dither's peak when dithered, just reaches the highest code
[AES17 3.12.1 NOTE 2].

Every kind with a tone takes the param band_edge_hz, the upper band-edge (default 20 kHz; the signal-modulation tone
also sits at 0.4999 of it): a tone asked at a band-edge, 20 Hz or that one, or within dac.grid's tolerance of it, is
moved only into the band, never past it ([AES17 3.4]: a band sum to the edge would lose it), whether it is one tone or
one of several sharing a loop.

make(spec) builds the signal; dac.signals.make() is the door the program uses, which also applies the library's
refusals. asked(spec) gives the frequencies a description asks for, before any move, for the sub-multiple refusal.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from fractions import Fraction
from typing import List, Optional, Sequence, Tuple

import numpy as np

from dac import dither as _D
from dac import grid as _G
from dac import levels as _L
from dac import model as _M
from dac import text as _W
from dac import thresholds as _T
from dac.errors import SignalRefused
from dac.signals import AES17_PAIRS

KINDS = ("sine", "zero", "pair", "polarity-burst", "polarity-two-tone", "sigmod", "ratecheck", "lowlevel-dithered",
         "known-distortion", "pilot", "three-tone")

DEFAULT_LEVEL_DBFS = -1.0         # [design Decision 7]: the level shown first outside the AES17 set
REF_HZ = _G.AES17_REF_HZ          # [AES17 3.12.1]: 997 Hz, the default tone
POLARITY_ON_CYCLES = 5            # [design 5.3; AES17 6.2.8 a]: the burst is 5 cycles on ...
POLARITY_OFF_CYCLES = 20          # ... and 20 off, from a positive-going zero crossing
SIGMOD_SHARE = 0.4999             # [design 5.3; AES17 6.4.4]: 0.4999 of the upper band-edge (9998 Hz for 20 kHz)
SIGMOD_DBFS = -5.0                # [design 5.3; AES17 6.4.4]: 5 dB under full scale
RATECHECK_BELOW_HZ = 50.0         # [design 5.3, 6.2]: 50 Hz under half the rate, tone and image in the transition band
ZERO_PERIOD_S = 1.0               # digital zero loops after this long (its dither is fresh each pass); program's own
FORMULA_PEAK_POINTS = 1 << 16     # points per cycle when a waveform's peak by formula is found by evaluation
RULE = "nearest-even"             # [design 5.2; Dunn AN-5 p.141]: the quantiser rounds to nearest, ties to even


@dataclass
class _Comp:
    """One component: an independent tone (`of` None, at `asked` Hz) or a multiple `mult` of tone number `of`."""
    asked: float
    rel: float                    # amplitude relative to the others
    phase: float                  # cosine phase at frame 0, radians
    role: str = "tone"
    order: int = 1
    of: Optional[int] = None
    mult: int = 1


@dataclass
class _Plan:
    comps: List[_Comp]
    peak_lsb: float               # the peak by formula asked for, LSBs of the word (before any lowering)
    peak_unit: float              # the peak by formula of the components at their `rel` amplitudes
    notes: List[str] = field(default_factory=list)
    loop: Optional[Tuple[int, List[int]]] = None     # a period and cycles fixed by the kind itself
    gate: Optional[Tuple[int, int]] = None           # burst: (cycles on, cycles in the whole loop)
    zero: bool = False            # digital zero: no components at all
    period: int = 0               # digital zero's period


# ---------------------------------------------------------------------------------------------------------------------
# Frequencies, loops and the peak by formula
# ---------------------------------------------------------------------------------------------------------------------

def _hz(v) -> str:
    """A frequency in words, with as many figures as it takes to see a move of a thousandth of a hertz."""
    v = float(v)
    whole = len(str(int(abs(v)))) if abs(v) >= 1 else 1
    return _W.num(v, "Hz", n=max(3, whole + 3))


def _freq(spec, default: float) -> float:
    return float(spec.freq) if spec.freq is not None else float(default)


def _level_lsb(spec, default_dbfs: float) -> float:
    """The peak in LSBs of a sine at the spec's level (dBFS), or the kind's default."""
    lv = spec.level if spec.level is not None else default_dbfs
    return _L.full_scale(spec.bits) * 10.0 ** (float(lv) / 20.0)


def _check_tone(rate: int, f: float, what: str = "a tone") -> None:
    if not (math.isfinite(f) and 0.0 < f < rate / 2.0):
        raise ValueError(f"{what} must lie above 0 Hz and below half the rate ({_hz(rate / 2.0)}), not {_hz(f)}")


def _edges(spec) -> Tuple[float, float]:
    """(low, upper) band-edges a tone asked at one is never moved past: AES17's 20 Hz [AES17 3.4] and the param
    band_edge_hz (default the 20 kHz of [AES17 4.3]; [AES17 3.3] defines the term)."""
    upper = spec.p("band_edge_hz", _T.UPPER_BAND_EDGE_HZ)
    try:
        upper = float(upper)
    except (TypeError, ValueError):
        upper = math.nan
    if isinstance(spec.p("band_edge_hz"), bool) or not (math.isfinite(upper) and upper > _G.AES17_LOW_HZ):
        raise ValueError(f"band_edge_hz, the upper band-edge, must be a frequency above {_hz(_G.AES17_LOW_HZ)}, "
                         f"not {spec.p('band_edge_hz')!r}")
    return _G.AES17_LOW_HZ, upper


def _shared_loop(rate: int, freqs: Sequence[float], lo: int = 4096, hi: int = 1 << 20,
                 edges: Optional[Tuple[float, float]] = (_G.AES17_LOW_HZ, _T.UPPER_BAND_EDGE_HZ)
                 ) -> Tuple[int, List[int]]:
    """One loop for several independent tones: the period N and each tone's cycles, every one co-prime with N and on
    its own bin [design 5.1]. The frequencies asked when that is possible within lo to hi frames; otherwise the
    shortest loop whose nearest co-prime bins all lie within dac.grid's tolerance (a tenth of the 0.05 % of
    [AES17 5.1.4]), or the loop with the smallest largest move. One tone goes through dac.grid.loop_length itself.
    The search is the program's own.

    Two tones asked at frequencies that are no whole multiple of one another are never given cycle counts that are:
    a move must not put one tone on another's harmonic (the known-distortion signal's other tone, a pair's
    difference products), where the known answer would be wrong.

    edges (low, upper band-edge; None: none), as dac.grid.loop_length takes them: a tone asked at an edge, or within
    LOOP_MOVE_TOL_REL of it, is moved only into the band (the 18 + 20 kHz pair's 20 kHz tone only down)."""
    fs = [float(f) for f in freqs]
    if len(fs) == 1:
        n, k = _G.loop_length(rate, fs[0], min_frames=lo, max_frames=hi, edges=edges)
        return n, [k]
    limits = [_G._edge_limits(f, edges) for f in fs]          # (highest, lowest) each tone may be moved to
    # the pairs (i, j), f_j above f_i, whose cycles must not become a whole multiple: those not asked as one
    lo_hi = [(i, j) if fs[i] < fs[j] else (j, i) for i in range(len(fs)) for j in range(i + 1, len(fs))]
    no_mult = [(i, j) for i, j in lo_hi if abs(fs[j] / fs[i] - round(fs[j] / fs[i])) > 1e-9 * fs[j] / fs[i]]
    fr = [Fraction(f).limit_denominator(1 << 40) / rate for f in fs]
    if all(abs(float(r) * rate - f) <= 1e-9 * f for r, f in zip(fr, fs)):
        n = 1
        for r in fr:
            n = n * r.denominator // math.gcd(n, r.denominator)
        if lo <= n <= hi:
            ks = [int(r * n) for r in fr]
            if all(math.gcd(k, n) == 1 for k in ks) and len(set(ks)) == len(ks):
                return n, ks
    tol = [_G.LOOP_MOVE_TOL_REL * f for f in fs]
    best = None                                       # (largest relative move, N, ks)
    for start in range(lo, hi + 1, _G.LOOP_SCAN_CHUNK):
        N = np.arange(start, min(start + _G.LOOP_SCAN_CHUNK, hi + 1), dtype=np.int64)
        worst = np.zeros(N.size)
        ok_all = np.ones(N.size, dtype=bool)
        kk = []
        for f, t, (top, bottom) in zip(fs, tol, limits):
            x = f * N / rate
            fl = np.floor(x).astype(np.int64)
            moves = np.full(N.size, np.inf)
            ks = np.zeros(N.size, dtype=np.int64)
            # as loop_length: a tone held on one side of an edge has only half its nearest bins, so one more there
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
            ok_all &= moves <= t
            worst = np.maximum(worst, moves / f)
            kk.append(ks)
        distinct = np.ones(N.size, dtype=bool)
        for i in range(len(kk)):
            for j in range(i + 1, len(kk)):
                distinct &= kk[i] != kk[j]
        for i, j in no_mult:
            distinct &= (kk[j] % np.maximum(kk[i], 1)) != 0
        ok_all &= distinct
        hit = np.nonzero(ok_all)[0]
        if hit.size:
            i = int(hit[0])
            return int(N[i]), [int(k[i]) for k in kk]
        worst = np.where(distinct, worst, np.inf)
        i = int(np.argmin(worst))
        if np.isfinite(worst[i]) and (best is None or worst[i] < best[0]):
            best = (float(worst[i]), int(N[i]), [int(k[i]) for k in kk])
    if best is None:
        raise ValueError(f"no loop of {lo} to {hi} frames holds these tones on co-prime bins at {rate} Hz")
    return best[1], best[2]


def _harmonic_peak(terms: Sequence[Tuple[int, float, float]]) -> float:
    """The largest |value| over a cycle of sum rel cos(mult theta + phase): the peak by formula of a tone and its
    harmonics, found by evaluating the formula finely (to well under a millionth) and refined by a parabola through the
    crest: plain numerical arithmetic."""
    th = 2.0 * np.pi * np.arange(FORMULA_PEAK_POINTS) / FORMULA_PEAK_POINTS
    y = np.zeros(FORMULA_PEAK_POINTS)
    for mult, rel, ph in terms:
        y += rel * np.cos(mult * th + ph)
    i = int(np.argmax(np.abs(y)))
    # one parabola through the crest and its neighbours takes the grid's own error off
    a, b, c = (abs(y[(i - 1) % y.size]), abs(y[i]), abs(y[(i + 1) % y.size]))
    den = a - 2.0 * b + c
    return float(b - (a - c) ** 2 / (8.0 * den)) if den < 0 else float(b)


# ---------------------------------------------------------------------------------------------------------------------
# The kinds
# ---------------------------------------------------------------------------------------------------------------------

def _pair_params(spec) -> Tuple[float, float, float, str]:
    name = spec.p("name")
    f1, f2 = spec.p("f1"), spec.p("f2")
    if name is not None:
        if f1 is not None or f2 is not None:
            raise ValueError("a pair is given by its name or by f1 and f2, not both")
        if name not in AES17_PAIRS:
            raise ValueError(f"no pair named {name!r}; the pairs are {', '.join(AES17_PAIRS)}")
        a, b, r = AES17_PAIRS[name]
        return a, b, float(spec.p("ratio", r)), str(name)
    if f1 is None or f2 is None:
        raise ValueError("a pair needs its name (one of " + ", ".join(AES17_PAIRS) + ") or f1 and f2")
    return float(f1), float(f2), float(spec.p("ratio", 1.0)), ""


def asked(spec) -> List[float]:
    """The frequencies a description asks for, in hertz, before the library moves any onto a co-prime bin."""
    k = spec.kind
    if k == "zero":
        return []
    if k == "pair":
        f1, f2, _, _ = _pair_params(spec)
        return [f1, f2]
    if k == "three-tone":
        return list(_three_params(spec))
    if k == "polarity-two-tone":
        f = _freq(spec, REF_HZ)
        return [f, 2.0 * f]
    if k == "sigmod":
        return [_freq(spec, SIGMOD_SHARE * float(spec.p("band_edge_hz", _T.UPPER_BAND_EDGE_HZ)))]
    if k == "ratecheck":
        return [_freq(spec, spec.rate / 2.0 - float(spec.p("below_hz", RATECHECK_BELOW_HZ)))]
    if k == "pilot":
        return [_freq(spec, _T.PILOT_HZ)]
    if k == "known-distortion":
        f = _freq(spec, REF_HZ)
        out = [f, int(spec.p("h", 2)) * f]
        if spec.p("other_hz") is not None:
            out.append(float(spec.p("other_hz")))
        return out
    return [_freq(spec, REF_HZ)]


def _plan_sine(spec) -> _Plan:
    f = _freq(spec, REF_HZ)
    return _Plan([_Comp(f, 1.0, 0.0)], _level_lsb(spec, DEFAULT_LEVEL_DBFS), 1.0)


def _plan_zero(spec) -> _Plan:
    notes = []
    if spec.zero == "dither":
        if spec.dither == "off":
            raise ValueError("digital zero of the kind 'dither' is dither alone, so it needs dither on; "
                             "all-zero codes are zero 'codes'")
        notes.append("Digital zero as AES17-2020 defines it: triangular dither alone (AES17 3.14).")
    else:
        notes.append("Digital zero as all-zero codes, as the 1998 edition of AES17 and much practice use it; "
                     "a DAC that mutes does so on this one.")
    if spec.level is not None or spec.freq is not None:
        notes.append("The level and frequency asked are not used: digital zero has no tone.")
    return _Plan([], 0.0, 1.0, notes, zero=True, period=max(2, int(round(ZERO_PERIOD_S * spec.rate))))


def _plan_pair(spec) -> _Plan:
    if spec.freq is not None:
        raise ValueError("a pair takes its frequencies as the params f1 and f2 (or a name), not freq")
    f1, f2, ratio, name = _pair_params(spec)
    if not (ratio > 0 and math.isfinite(ratio)):
        raise ValueError(f"a pair's amplitude ratio must be above 0, not {ratio!r}")
    if f1 == f2:
        raise ValueError("a pair needs two different frequencies")
    # both cosines at phase 0 peak together on frame 0: the peak by formula, the largest sample and the true peak
    # coincide [design 5.1], and the pair's peak is the sum of its amplitudes
    comps = [_Comp(f1, ratio / (1.0 + ratio), 0.0), _Comp(f2, 1.0 / (1.0 + ratio), 0.0)]
    notes = []
    if name:
        notes.append(f"The pair “{name}”: {_hz(f1)} and {_hz(f2)}, amplitudes {_W.num(ratio)} to 1, its level that "
                     f"of a sine with the same peak (9.1).")
    return _Plan(comps, _level_lsb(spec, DEFAULT_LEVEL_DBFS), 1.0, notes)


def _three_params(spec) -> Tuple[float, float, float]:
    """The three tones asked (f1, f2, f3: the params of those names, rising), by default dac.signals.THREE_TONES's
    first set."""
    from dac.signals import THREE_TONES
    d = next(iter(THREE_TONES.values()))
    fs = tuple(float(spec.p(k, v)) for k, v in zip(("f1", "f2", "f3"), d))
    if not all(math.isfinite(f) and f > 0 for f in fs) or not fs[0] < fs[1] < fs[2]:
        raise ValueError(f"three tones are given rising, f1 < f2 < f3, each above 0 Hz, not {', '.join(_hz(f) for f in fs)}")
    return fs


def _plan_three(spec) -> _Plan:
    """Three equal sine tones [the analogue page's Three-tone; R. Cordell, J. Audio Eng. Soc., 1981, for the first set],
    each a third of the peak: all three cosines at phase 0 peak together on frame 0, so the peak by formula, the largest
    sample and the true peak coincide [design 5.1] and the signal's level is that of a sine with the same peak (9.1),
    each tone 20 log10(3) dB (9.54 dB) under it, as a pair's two tones are 6.02 dB under theirs."""
    if spec.freq is not None:
        raise ValueError("three tones take their frequencies as the params f1, f2 and f3, not freq")
    f1, f2, f3 = _three_params(spec)
    comps = [_Comp(f, 1.0 / 3.0, 0.0) for f in (f1, f2, f3)]
    notes = [f"Three tones, {_hz(f1)}, {_hz(f2)} and {_hz(f3)}, equal amplitudes, its level that of a sine with the same "
             f"peak (9.1)."]
    return _Plan(comps, _level_lsb(spec, DEFAULT_LEVEL_DBFS), 1.0, notes)


def _plan_polarity_burst(spec, rate: int) -> _Plan:
    f = _freq(spec, REF_HZ)
    total = POLARITY_ON_CYCLES + POLARITY_OFF_CYCLES
    _check_tone(rate, f)
    n, m = _burst_loop(rate, f, total)
    notes = [f"A burst of {POLARITY_ON_CYCLES} cycles on and {POLARITY_OFF_CYCLES} off from a positive-going zero "
             f"crossing (AES17 6.2.8), {m} burst{'s' if m > 1 else ''} to the loop; its level is that of the tone "
             f"while on. Its line is the tone as the period carries it, {POLARITY_ON_CYCLES} of every {total} cycles "
             f"({_W.db(20.0 * math.log10(POLARITY_ON_CYCLES / total), 'dB', signed=True)}); the rest of its spectrum "
             f"is the gating's own."]
    # sine phase: a positive-going zero crossing on frame 0
    return _Plan([_Comp(f, 1.0, -math.pi / 2.0)], _level_lsb(spec, DEFAULT_LEVEL_DBFS), 1.0, notes,
                 loop=(n, [total * m]), gate=(POLARITY_ON_CYCLES, total))


def _burst_loop(rate: int, f: float, total: int, hi: int = 1 << 20) -> Tuple[int, int]:
    """The loop of a burst signal: M bursts and their gaps, `total` M whole cycles of the tone in N frames with
    gcd(total M, N) = 1, so the tone moves to total M rate / N. The fewest bursts whose move is within dac.grid's
    tolerance (a tenth of the 0.05 % of [AES17 5.1.4]), or, if none fits in `hi` frames, the smallest move found.
    (N, M). The burst is [AES17 6.2.8 a]'s; the loop search is the program's own."""
    tol = _G.LOOP_MOVE_TOL_REL * f
    best = None                                       # (move, N, M)
    m = 1
    while total * m * rate / f <= hi:
        k = total * m
        n0 = k * rate / f
        for n in range(max(2 * k + 1, int(math.floor(n0)) - 2), int(math.ceil(n0)) + 3):
            if n > hi or math.gcd(k, n) != 1:
                continue
            mv = abs(k * rate / n - f)
            if best is None or mv < best[0]:
                best = (mv, n, m)
        if best is not None and best[0] <= tol:
            break
        m += 1
    if best is None:
        raise ValueError(f"no loop of up to {hi} frames holds a burst of {_hz(f)} at {rate} Hz")
    return best[1], best[2]


def _plan_polarity_two_tone(spec) -> _Plan:
    f = _freq(spec, REF_HZ)
    # [AES17 6.2.8 b]: sin(theta) and sin(2 theta - pi/2), the 1994 Hz tone shifted by minus a quarter of its own
    # cycle, which makes the waveform's positive peak (2) larger than its negative one (1.125), so its polarity can be
    # read
    terms = [(1, 1.0, -math.pi / 2.0), (2, 1.0, -math.pi)]
    comps = [_Comp(f, 1.0, -math.pi / 2.0), _Comp(2.0 * f, 1.0, -math.pi, role="tone", order=1, of=0, mult=2)]
    notes = [f"{_hz(f)} and its second harmonic a quarter cycle behind (AES17 6.2.8), equal amplitudes, the level "
             f"that of a sine with the same peak (9.1)."]
    return _Plan(comps, _level_lsb(spec, DEFAULT_LEVEL_DBFS), _harmonic_peak(terms), notes)


def _plan_sigmod(spec) -> _Plan:
    edge = _edges(spec)[1]
    f = _freq(spec, SIGMOD_SHARE * edge)
    return _Plan([_Comp(f, 1.0, 0.0)], _level_lsb(spec, SIGMOD_DBFS), 1.0)


def _plan_ratecheck(spec) -> _Plan:
    f = _freq(spec, spec.rate / 2.0 - float(spec.p("below_hz", RATECHECK_BELOW_HZ)))
    return _Plan([_Comp(f, 1.0, 0.0)], _level_lsb(spec, DEFAULT_LEVEL_DBFS), 1.0,
                 ["Tone and image both lie in the filter's transition band (6.2)."])


def _plan_lowlevel_dithered(spec) -> _Plan:
    if spec.dither == "off":
        raise ValueError("the low-level dithered tone is dithered by definition; the undithered one is the kind "
                         "'lowlevel-undithered'")
    f = _freq(spec, REF_HZ)
    # [design 5.3, 6.2; Dunn AN-5 pp.124-125]: the tone is 1 LSB peak of the N-bit word, dithered for N bits and again
    # for N + 1. The dither and the codes are of spec.bits; n_bits is N, the word the tone is 1 LSB of. The N + 1 form
    # is spec.bits = N + 1 with n_bits = N: 2 LSBs of the N + 1-bit word, -90.31 dBFS for N = 16, as the truncation
    # rows of [design Appendix B] have it. (Dunn's example is 997 Hz at -90 dBFS dithered for 17 bits into a DAC
    # that keeps 16.)
    nb = spec.p("n_bits", spec.bits)
    if isinstance(nb, bool) or int(nb) != nb or not 4 <= int(nb) <= spec.bits:
        raise ValueError(f"n_bits, the word the tone is 1 LSB peak of, must be a whole number from 4 to the signal's "
                         f"{spec.bits} bits, not {nb!r}")
    nb = int(nb)
    peak = float(1 << (spec.bits - nb))
    notes = [f"1 LSB peak of the {nb}-bit word, {_W.db(20.0 * math.log10(1.0 / _L.full_scale(nb)), 'dBFS')}"
             f", dithered for {spec.bits} bits (Dunn pp.124-125)."]
    if nb < spec.bits:
        notes.append(f"Dithered for {spec.bits - nb} bit{'s' if spec.bits - nb > 1 else ''} more than the tone's "
                     f"{nb}-bit word: a path that keeps {nb} bits shows its rule for ties in the tone's harmonics and "
                     f"level (6.2, Appendix B).")
    if spec.level is not None:
        notes.append("The level asked is not used: this tone is 1 LSB peak of its word by definition.")
    return _Plan([_Comp(f, 1.0, 0.0)], peak, 1.0, notes)


def _plan_known_distortion(spec) -> _Plan:
    f = _freq(spec, REF_HZ)
    h = spec.p("h", 2)
    if isinstance(h, bool) or int(h) != h or int(h) < 2:
        raise ValueError(f"the harmonic h must be a whole number of 2 or more, not {h!r}")
    h = int(h)
    ratio_db = spec.p("ratio_db")
    if ratio_db is None:
        raise ValueError("the known-distortion signal needs ratio_db, the harmonic's level against the tone")
    ph = math.radians(float(spec.p("phase_deg", 0.0)))
    hr = 10.0 ** (float(ratio_db) / 20.0)
    _check_tone(spec.rate, h * f, f"the harmonic {h} x {_hz(f)}")
    comps = [_Comp(f, 1.0, 0.0), _Comp(h * f, hr, ph, role="harmonic", order=h, of=0, mult=h)]
    peak = _harmonic_peak([(1, 1.0, 0.0), (h, hr, ph)])
    notes = [f"Harmonic {h} at {_W.db(float(ratio_db), 'dBc')}, phase {_W.num(float(spec.p('phase_deg', 0.0)), '°')}"
             f" against the tone (AP p.105)."]
    other = spec.p("other_hz")
    if other is not None:
        other = float(other)
        if abs(other / f - round(other / f)) < 1e-6:
            raise ValueError(f"the other tone ({_hz(other)}) must be no harmonic of {_hz(f)}")
        odb = float(spec.p("other_db", ratio_db))
        orl = 10.0 ** (odb / 20.0)
        comps.append(_Comp(other, orl, 0.0, role="tone", order=1))
        # [design 10.4]: a second tone, no harmonic of the first. Incommensurate tones line their crests up sooner or
        # later: the peaks add
        peak += orl
        notes.append(f"A tone at {_hz(other)}, {_W.db(odb, 'dBc')}, no harmonic of the tone: the cleaner known answer.")
    level_of = spec.p("level_of", "peak")
    if level_of == "peak":
        # [design 9.1; AP 2700 p.102]: a signal that is not one sine is set by its peak, as the level of a sine with
        # the same peak
        notes.append("Its level is that of a sine with the same peak (9.1).")
        return _Plan(comps, _level_lsb(spec, DEFAULT_LEVEL_DBFS), peak, notes)
    if level_of == "tone":
        # asked for: the tone's own level, so that stepping the harmonic's phase leaves the tone where it is
        notes.append("Its level is the tone's own, not that of a sine with the same peak (9.1): the tone stays at "
                     "that level as the harmonic's phase is stepped.")
        return _Plan(comps, _level_lsb(spec, DEFAULT_LEVEL_DBFS) * peak, peak, notes)
    raise ValueError(f"level_of is 'peak' (the level of a sine with the same peak, 9.1) or 'tone', not {level_of!r}")


def _plan_pilot(spec) -> _Plan:
    f = _freq(spec, _T.PILOT_HZ)
    return _Plan([_Comp(f, 1.0, 0.0)], _level_lsb(spec, _T.PILOT_DBFS), 1.0,
                 ["The pilot: gives the clock ratio for signals with no strong tone (8.5)."])


# ---------------------------------------------------------------------------------------------------------------------
# Making the codes
# ---------------------------------------------------------------------------------------------------------------------

def _plan(spec) -> _Plan:
    k = spec.kind
    if k == "sine":
        return _plan_sine(spec)
    if k == "zero":
        return _plan_zero(spec)
    if k == "pair":
        return _plan_pair(spec)
    if k == "polarity-burst":
        return _plan_polarity_burst(spec, spec.rate)
    if k == "polarity-two-tone":
        return _plan_polarity_two_tone(spec)
    if k == "sigmod":
        return _plan_sigmod(spec)
    if k == "ratecheck":
        return _plan_ratecheck(spec)
    if k == "lowlevel-dithered":
        return _plan_lowlevel_dithered(spec)
    if k == "known-distortion":
        return _plan_known_distortion(spec)
    if k == "pilot":
        return _plan_pilot(spec)
    if k == "three-tone":
        return _plan_three(spec)
    raise SignalRefused("unknown_kind", f"There is no tonal signal of the kind “{k}”.", kind=k)


def _phase_cycles(k: int, n: int) -> np.ndarray:
    """k n / N as an exact fraction of a cycle (integer arithmetic, then one division), for frames 0 .. N-1."""
    i = np.arange(n, dtype=np.int64)
    return ((int(k) * i) % n).astype(np.float64) / n


def make(spec) -> "_M.PcmSignal":
    """The PcmSignal of a tonal kind [design 5.3]. See the module's docstring; refusals of the library's door
    (dac.signals.make) are applied there, except a level over full scale, refused here before anything is made."""
    if spec.fmt != "pcm":
        raise ValueError("the tonal signals are PCM")
    if spec.kind not in KINDS:
        raise SignalRefused("unknown_kind", f"There is no tonal signal of the kind “{spec.kind}”.", kind=spec.kind)
    if spec.bits < 4:
        raise ValueError(f"a PCM tone needs a word of 4 bits or more, not {spec.bits}")
    rate, bits = spec.rate, spec.bits
    fs = _L.full_scale(bits)
    plan = _plan(spec)
    notes = list(plan.notes)
    dithered = spec.dither != "off"
    driven = [c for c, name in enumerate("LR") if name in spec.channels]

    # the loop
    if plan.zero:
        period, cycles = plan.period, []
    elif plan.loop is not None:
        period, cycles = plan.loop[0], list(plan.loop[1])
    else:
        indep = [c for c in plan.comps if c.of is None]
        for c in indep:
            _check_tone(rate, c.asked)
        period, cycles_ind = _shared_loop(rate, [c.asked for c in indep], edges=_edges(spec))
        cycles, it = [], iter(cycles_ind)
        for c in plan.comps:
            cycles.append(next(it) if c.of is None else None)
        for i, c in enumerate(plan.comps):
            if c.of is not None:
                cycles[i] = c.mult * cycles[c.of]
                if 2 * cycles[i] >= period:
                    raise ValueError(f"{_hz(c.mult * plan.comps[c.of].asked)} is not below half the rate")
        if len(set(cycles)) != len(cycles):
            # two components on one bin would make the known answer wrong; _shared_loop keeps this from happening
            raise ValueError("two of the signal's components would fall on the same bin of the loop; move one")
    for c, k in zip(plan.comps, cycles):
        if c.of is None:
            used = _G.bin_freq(rate, period, k)
            if abs(used - c.asked) > 1e-9 * c.asked:
                notes.append(f"{_hz(c.asked)} moved to {_hz(used)} so the tone falls on many codes "
                             f"({k} cycles in a loop of {period} frames, "
                             f"{_W.num(100.0 * abs(used - c.asked) / c.asked, '%')} off).")

    # the level, and the lowering of a full-level signal [AES17 3.12.1 NOTE 2; design 9.1]
    peak_lsb = float(plan.peak_lsb)
    if peak_lsb > fs * (1.0 + 1e-12):
        raise SignalRefused("over_full_scale",
                            f"The signal's peak would be {_W.db(20.0 * math.log10(peak_lsb / fs), 'dB FS peak', signed=True)}"
                            f", over full scale; lower its level.", peak=peak_lsb / fs)
    ceiling = (fs - 1.0) - (_D.TPDF_PEAK_LSB if dithered else 0.0)
    if ceiling <= 0:
        raise ValueError(f"a {bits}-bit word leaves no room for this signal")
    if peak_lsb > ceiling:
        notes.append(f"Lowered by {_W.db(20.0 * math.log10(peak_lsb / ceiling), 'dB', n=2)} so its "
                     f"{'dithered ' if dithered else ''}peak just reaches the highest code (AES17 3.12.1).")
        peak_lsb = ceiling
    scale = peak_lsb / plan.peak_unit if plan.peak_unit > 0 else 0.0

    # the ideal, in LSBs
    wave = np.zeros(period)
    for c, k in zip(plan.comps, cycles):
        wave += (c.rel * scale) * np.cos(2.0 * np.pi * _phase_cycles(k, period) + c.phase)
    line_of = [(c.rel * scale / fs, float(c.phase)) for c in plan.comps]
    if plan.gate is not None:
        on, total = plan.gate
        # on while the tone's own phase, counted in its cycles from frame 0, lies in the first `on` of each `total`
        # (exact integers: cycles k i / N, taken modulo `total`, against `on`)
        i = np.arange(period, dtype=np.int64)
        wave = np.where((int(cycles[0]) * i) % (total * period) < on * period, wave, 0.0)
        # Line.amp is the line the period carries in its bin (dac.model.Line), about on / total of the tone while on
        X = np.sum(wave * np.exp(-2j * np.pi * _phase_cycles(cycles[0], period))) * 2.0 / period
        line_of = [(float(abs(X)) / fs, float(np.angle(X)))]
    ideal = np.zeros((period, 2))
    for c in driven:
        ideal[:, c] = wave

    # the codes, pass 0: the channels that carry dither get it, as dac.model.PcmSignal.frames makes every pass
    looped = (not dithered) or (plan.zero and spec.zero == "codes")
    if looped:
        codes = _D.clip_codes(_D.quantise(ideal, RULE), bits)
        if plan.zero:
            codes = np.zeros((period, 2), dtype=np.int64)
        if spec.channels != "LR" and spec.zero == "dither" and not plan.zero:
            notes.append("With dither off the undriven channel carries all-zero codes.")
    else:
        q = _D.clip_codes(_D.quantise(ideal + _D.pass_dither(spec.seed, 0, period, 2), RULE), bits)
        codes = np.zeros((period, 2), dtype=np.int64)
        for c, name in enumerate("LR"):
            if spec.zero == "codes" and name not in spec.channels:
                continue
            codes[:, c] = q[:, c]
    codes = codes.astype(np.int32)

    lines = []
    for c, k, (amp, ph) in zip(plan.comps, cycles, line_of):
        for ch in driven:
            lines.append(_M.Line(freq=_G.bin_freq(rate, period, k), cycles=int(k), amp=amp,
                                 phase=ph, channel="LR"[ch], role=c.role, order=int(c.order)))
    figs = _M.LevelFigures(**_L.figures(ideal, codes, bits, peak_lsb / fs if not plan.zero else 0.0))
    return _M.PcmSignal(spec=spec, period=int(period), ideal=ideal, codes=codes, lines=tuple(lines), figures=figs,
                        looped=bool(looped), notes=tuple(notes), rounding=_D.RULE_WORDS[RULE],
                        digest=_M.digest(spec, codes))
