"""The capture policy [design 7.1, 7.2, 7.4, 7.6]: which input range a part is read on and the reading one
range up, whether the DAC moved between captures, where a level sweep changed range, when a tone is steady, the
capture rate confirmed from the arrival times of blocks, and the analyzer's own figures (its characterisation) with
their lookups.

Plain arithmetic: nothing here talks to the analyzer or reads a clock. The runner that captures (dac.run) and the
procedure that characterises the analyzer (app/characterise.py) call it. The policy is the program's own
[design 7.1 to 7.6]; AES17 is cited where a rule comes from it (the warm-up, the power-line bands, the modulation
distortion signal).

Ranges are the analyzer's input ranges in dBV (dac.thresholds RANGES_DBV). A range named X dBV holds a sine of X dBV
RMS; its clip point is set in the same terms. A peak is therefore given as the dBV of a sine with that peak
(peak_dbv): 20 log10(peak volts / sqrt 2). "Under the range" is the distance from the range's NAME down to the tone,
in dB ([design 2.2]: "tone under the range's full scale by"), so that it does not move when the unit's clip points are
measured.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from dac import filters as _F
from dac import text as _W
from dac import thresholds as _T
from dac.errors import Refused
# [design 7.2 item 4]: re-exported, defined once in dac.standing
from dac.standing import limited_by_analyzer  # noqa: F401

# Aliases bound to the thresholds' own objects (never second copies).
RANGES_DBV = _T.RANGES_DBV
CHANNELS = ("L", "R")
# [design 7.6]: distances under a range and frequencies in the characterisation's keys are kept to a thousandth (of a
# dB, a Hz): finer than any figure is read to, coarse enough that 8 and 8.0000001 are one key.
KEY_DECIMALS = 3

# [AES17 4.5; design 7.4]: the warm-up after a DAC is switched on or loses power when its maker gives none: 5 minutes.
WARM_UP_DEFAULT_S = 300.0

# [design 7.2 item 5]: the words for a check one range up that lands on an attenuator range.
UP_ATTENUATOR_WORDS = ("The reading one range up is on an attenuator range: about 20 dB more noise and harmonics "
                       "not characterised, so the check is weaker.")
# [design 7.2 item 5]: from one attenuator range to the next the noise is alike, but the range up may still not be
# characterised.
UP_NOT_CHARACTERISED_WORDS = "The reading one range up is on an attenuator range whose harmonics are not characterised."
# [design 7.2 item 6]: what the two readings can't see, printed as a limit beside the difference between ranges.
TWO_RANGES_LIMIT_WORDS = ("Not seen by the two readings: anything the same on both ranges, made ahead of the range "
                          "switch or depending on the source's resistance.")
# [design 7.2 item 8, 7.6]: below this the input's own second harmonic rises, so it has figures of its own.
LOW_FREQ_BELOW_HZ = 200.0
# Comparisons at a threshold allow this much rounding, so a figure exactly at its limit lands on the side the
# design's words put it ("within"), whatever level it was read at.
_EDGE_DB = 1e-9
_EDGE_REL = 1e-9

__all__ = [
    "RANGES_DBV", "CHANNELS", "KEY_DECIMALS", "WARM_UP_DEFAULT_S", "UP_ATTENUATOR_WORDS",
    "UP_NOT_CHARACTERISED_WORDS", "TWO_RANGES_LIMIT_WORDS", "LOW_FREQ_BELOW_HZ",
    "peak_dbv", "clip_point_dbv", "held_dbv", "lowest_range", "range_up", "is_attenuator", "under_range_db", "harmonics_allowed",
    "second_range", "refer", "range_difference", "DIFF_SEEN_TIMES_NOISE", "difference_as_printed",
    "limited_on_two_ranges", "measured_at_level", "moved", "limited_by_analyzer", "sweep_range_marks", "steady",
    "steady_from",
    "rate_from_arrivals", "warm_up_s", "rate_change_wait_s", "Characterisation", "characterisation_from",
]


# --- Ranges [design 7.2 items 1, 5, 9] ---------------------------------------------------------------------------------

def _range(rng) -> int:
    if isinstance(rng, bool):
        raise ValueError(f"an input range is one of {RANGES_DBV} dBV, not {rng!r}")
    try:
        r = int(rng)
    except (TypeError, ValueError):
        raise ValueError(f"an input range is one of {RANGES_DBV} dBV, not {rng!r}") from None
    if r != rng or r not in RANGES_DBV:
        raise ValueError(f"an input range is one of {RANGES_DBV} dBV, not {rng!r}")
    return r


def _finite(v, what: str) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a number, not {v!r}") from None
    if not math.isfinite(x):
        raise ValueError(f"{what} must be finite, not {v!r}")
    return x


def peak_dbv(peak_v: float) -> float:
    """The dBV of a sine whose peak is peak_v volts: the terms a range's name and clip point are in. The peak is the
    one the analyzer reports (the largest |volts| of the whole capture, qa403.analyzer.input_peaks), which includes
    whatever is above the audio band [design 7.2 item 1]. Zero gives -inf (the lowest range holds it)."""
    v = abs(_finite(peak_v, "a peak"))
    return 20.0 * math.log10(v / math.sqrt(2.0)) if v > 0 else -math.inf


def clip_point_dbv(rng: int, ch: Optional["Characterisation"] = None) -> float:
    """Where a range clips, as the dBV of a sine [design 7.2 item 1]: the unit's own figure when its characterisation
    has one [design 7.6], else the range's name plus RANGE_CLIP_ABOVE_NAME_DB (a starting value [design 15.2])."""
    r = _range(rng)
    if ch is not None:
        own = ch.clip_point(r)
        if own is not None:
            return own
    return float(r) + _T.RANGE_CLIP_ABOVE_NAME_DB


def _choice_clip_dbv(rng: int, ch: Optional["Characterisation"] = None) -> float:
    """The clip point of a range as the choice of range counts it (held_dbv), dBV of a sine."""
    clip = clip_point_dbv(rng, ch)
    if ch is not None and ch.has_harmonics_at(rng, _T.RANGE_SPARE_DB - _T.RANGE_CLIP_ABOVE_NAME_DB):
        return min(clip, clip_point_dbv(rng))
    return clip


def held_dbv(rng: int, ch: Optional["Characterisation"] = None, spare_db: float = _T.RANGE_SPARE_DB) -> float:
    """The loudest peak (peak_dbv) the choice of range reads on a range, spare_db under its clip point: lowest_range's own
    bound, for whoever sets a level to it (dac.run's pilots).

    A clip point measured on the unit counts here no higher than the range's name plus RANGE_CLIP_ABOVE_NAME_DB, on the
    ranges where the characterisation holds a harmonic RANGE_SPARE_DB less RANGE_CLIP_ABOVE_NAME_DB under the name
    (app/characterise.py, HARMONIC_UNDERS_DB): a louder tone sits nearer the range's top than any of its points, and
    can only be judged on the next range up. Where the record holds no such point, reading the tone one range up
    would add noise and no judging, so the measured clip point stands. That is so on +12 dBV with unbalanced inputs, where the
    generator is not clean loud enough for it, and on +18 dBV and above for any unit: no level plays past +18 dBV,
    so neither that point nor a clip point is ever measured there (_clip_points), and no other figure of the unit,
    its converters' correction included, takes part in the choice."""
    return _choice_clip_dbv(rng, ch) - _finite(spare_db, "the spare")


def lowest_range(peak_dbv: float, ch: Optional["Characterisation"] = None, spare_db: float = _T.RANGE_SPARE_DB) -> int:
    """The lowest range whose clip point stands at least spare_db above the peak [design 7.2 item 1]. peak_dbv is the
    reported peak in the terms of peak_dbv() above (above-band content included); -inf (silence) gives the lowest
    range. A peak no range holds with that much to spare is refused (code "over_range").

    Where a range's clip point counts for this choice: held_dbv. Whatever turns a capture into volts keeps the measured
    point (clip_point_dbv)."""
    p = float(peak_dbv)
    if math.isnan(p) or p == math.inf:
        raise ValueError(f"a peak must be a number in dBV or -inf, not {peak_dbv!r}")
    spare = _finite(spare_db, "the spare")
    for r in RANGES_DBV:
        if _choice_clip_dbv(r, ch) - p >= spare:
            return r
    top = RANGES_DBV[-1]
    raise Refused("over_range",
                  f"The input's peak, {_W.db(p, 'dBV')} as a sine, is more than the highest range "
                  f"({_W.num(top, 'dBV', signed=True)}) holds with {_W.db(spare)} to spare.",
                  peak_dbv=p, spare_db=spare)


def range_up(rng: int) -> Optional[int]:
    """The next range up [design 7.2 item 2], or None above the highest."""
    r = _range(rng)
    i = RANGES_DBV.index(r)
    return RANGES_DBV[i + 1] if i + 1 < len(RANGES_DBV) else None


def is_attenuator(rng: int) -> bool:
    """Whether a range has the attenuator in (ATTENUATOR_FROM_DBV and up [design 2.2, 7.2 item 5])."""
    return _range(rng) >= _T.ATTENUATOR_FROM_DBV


def under_range_db(tone_dbv: float, rng: int) -> float:
    """How far a tone sits under a range: the range's name less the tone's level, dB [design 2.2, 7.6]."""
    return float(_range(rng)) - _finite(tone_dbv, "a tone's level")


def harmonics_allowed(tone_dbv: float, rng: int) -> bool:
    """[design 7.2 item 1]: harmonics are never reported from a range the tone sits more than
    HARMONICS_RANGE_MAX_UNDER_DB under while a lower range exists. (A peak raised by content above the band can put the
    tone that far under.)"""
    r = _range(rng)
    return r == RANGES_DBV[0] or under_range_db(tone_dbv, r) <= _T.HARMONICS_RANGE_MAX_UNDER_DB


def second_range(rng: int, ch: Optional["Characterisation"] = None) -> Dict[str, Any]:
    """The reading one range up [design 7.2 items 2, 5 and 6]: {"up": range or None, "weaker": bool, "upCharacterised":
    bool or None (None without a characterisation), "words": str, "limit": str}.

    "weaker" when the range up is an attenuator range and the first is not (20 dB more noise, harmonics not
    characterised), with UP_ATTENUATOR_WORDS. From one attenuator range to the next the noise is alike, so the check
    is not called weaker, but the words still say when the range up has no harmonics in the unit's characterisation.
    "limit" is what the two readings can't see [design 7.2 item 6], printed beside the difference between ranges."""
    r = _range(rng)
    up = range_up(r)
    if up is None:
        return {"up": None, "weaker": False, "upCharacterised": None,
                "words": "No reading one range up: the part is read on the highest range.", "limit": ""}
    weaker = is_attenuator(up) and not is_attenuator(r)
    known = None if ch is None else ch.has_harmonics(up)
    if weaker:
        words = UP_ATTENUATOR_WORDS
    elif is_attenuator(up) and not known:
        words = UP_NOT_CHARACTERISED_WORDS
    else:
        words = ""
    return {"up": up, "weaker": weaker, "upCharacterised": known, "words": words, "limit": TWO_RANGES_LIMIT_WORDS}


def sweep_range_marks(levels_db: Sequence[float], ranges: Sequence[int]) -> List[Dict[str, Any]]:
    """Where a level sweep changed range [design 7.2 item 9], to mark on its graph: one mark per change, at the first
    point read on the new range. Each {"index", "levelDb" (that point's level), "betweenDb" (midway from the point
    before), "fromRange", "toRange", "attenuator" (the change crosses into or out of the attenuator), "words"}."""
    if len(levels_db) != len(ranges):
        raise ValueError(f"a sweep needs one range per level: {len(levels_db)} levels, {len(ranges)} ranges")
    lv = [_finite(v, "a sweep's level") for v in levels_db]
    rs = [_range(r) for r in ranges]
    marks: List[Dict[str, Any]] = []
    for i in range(1, len(rs)):
        if rs[i] == rs[i - 1]:
            continue
        a, b = rs[i - 1], rs[i]
        marks.append({
            "index": i, "levelDb": lv[i], "betweenDb": (lv[i - 1] + lv[i]) / 2.0, "fromRange": a, "toRange": b,
            "attenuator": is_attenuator(a) != is_attenuator(b),
            "words": f"Range {_W.num(a, 'dBV', signed=a > 0)} to {_W.num(b, 'dBV', signed=b > 0)}",
        })
    return marks


# --- Two ranges and a reading again [design 7.2 items 2 to 4] ----------------------------------------------------------

def _amp_db(v: float, ref: float) -> float:
    return 20.0 * math.log10(v / ref) if v > 0 else -math.inf


def _complex(v, what: str) -> complex:
    try:
        z = complex(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a number, not {v!r}") from None
    if not (math.isfinite(z.real) and math.isfinite(z.imag)):
        raise ValueError(f"{what} must be finite, not {v!r}")
    return z


def _fundamental(v, what: str) -> complex:
    f = _complex(v, what)
    if f == 0:
        raise ValueError(f"{what} must be above zero volts")
    return f


def _order(h) -> int:
    try:
        k = int(h)
    except (TypeError, ValueError):
        raise ValueError(f"a harmonic's order is a whole number, not {h!r}") from None
    if k != float(h) or k < 2:
        raise ValueError(f"a harmonic's order is 2 or more, not {h!r}")
    return k


def refer(harmonic: complex, fundamental: complex, h: int) -> complex:
    """A harmonic referred to its own capture's fundamental: turned back by h times the fundamental's phase, so that
    two captures started at different points of the signal give comparable vectors [design 7.2 items 2 and 3]. Volts
    kept."""
    f = _fundamental(fundamental, "the fundamental")
    return _complex(harmonic, "a harmonic") / (f / abs(f)) ** _order(h)


def range_difference(low: complex, up: complex, noise_low_v: float, noise_up_v: float,
                     fund_low: complex, fund_up: complex, h: int) -> Dict[str, Any]:
    """The difference between ranges for one harmonic [design 7.2 item 2]: the harmonic read one range up less the same
    harmonic read on the first range, as vectors, in dBc, with its noise.

    low, up: harmonic h as complex amplitudes from the two captures; fund_low, fund_up: each capture's fundamental as
    a complex amplitude in the same volts. The two captures start at different points of the signal and the ranges'
    gains differ a little, so each harmonic is referred to its own capture's fundamental (refer(), then divided by
    |F|) before they are compared: a harmonic that is the same on both ranges then differs by nothing. noise_low_v,
    noise_up_v: the noise in that harmonic's bin on each capture, same volts, each against its own |F|; the
    difference's noise adds the two as powers (independent). Returns {"dbc", "phaseDeg", "noiseDbc", "overNoiseDb",
    "lowDbc", "upDbc", "label"}; the label is "difference between ranges": this is never called the analyzer's share
    (near the top of a range the lower range's own term is three to four times it; at low level the range above
    carries the larger term)."""
    fl = _fundamental(fund_low, "the fundamental on the first range")
    fu = _fundamental(fund_up, "the fundamental one range up")
    nl, nu = _finite(noise_low_v, "the noise on the first range"), _finite(noise_up_v, "the noise one range up")
    if nl < 0 or nu < 0:
        raise ValueError("noise in a bin cannot be negative")
    k = _order(h)
    lo = refer(low, fl, k) / abs(fl)          # in fractions of the fundamental
    hi = refer(up, fu, k) / abs(fu)
    d = hi - lo
    noise = math.hypot(nl / abs(fl), nu / abs(fu))
    dbc = _amp_db(abs(d), 1.0)
    ndbc = _amp_db(noise, 1.0)
    return {
        "dbc": dbc, "phaseDeg": math.degrees(math.atan2(d.imag, d.real)) if d != 0 else None,
        "noiseDbc": ndbc, "overNoiseDb": (dbc - ndbc) if math.isfinite(dbc) and math.isfinite(ndbc) else None,
        "lowDbc": _amp_db(abs(lo), 1.0), "upDbc": _amp_db(abs(hi), 1.0), "label": "difference between ranges",
    }


# [design 7.2 item 2]: a difference between ranges is "seen" when it stands this many times over its own noise, as
# vectors; the same test [design 7.2 item 3] applies to a harmonic read again (bound to the threshold's own object).
# A starting value of the build [design 15.2].
DIFF_SEEN_TIMES_NOISE = _T.REREAD_HARMONIC_TIMES_NOISE


def difference_as_printed(d: Optional[Dict[str, Any]]) -> Tuple[Optional[float], bool]:
    """(figure, seen): the difference between ranges (range_difference's) as the two-ranges check prints it. Seen (it
    stands DIFF_SEEN_TIMES_NOISE times or more over its noise): its own figure. Not seen: its "<" bound, the larger of
    the figure and that many times its noise; the raw figure, lost in the noise, proves nothing [design 7.2 items 2
    and 4]. The figure is None where there is no difference or it is not finite."""
    if not d:
        return None, False
    over = _amp_db(DIFF_SEEN_TIMES_NOISE, 1.0)
    seen = d.get("overNoiseDb") is not None and float(d["overNoiseDb"]) >= over
    v = float(d["dbc"]) if seen else max(float(d["dbc"]), float(d["noiseDbc"]) + over)
    return (v if math.isfinite(v) else None), seen


def measured_at_level(loopback: Optional[Dict[str, Any]]) -> bool:
    """Whether the analyzer's figure in loopback (Characterisation.loopback's) was measured at the tone's level
    (at a distance measured, or the larger of its two neighbours'), not held from one side alone: only then is a
    verified harmonic given the range its own lies in (dac.standing's ranged). Whether a harmonic is judged against it
    at all is decided elsewhere and is not changed by this."""
    return bool(loopback) and loopback.get("heldFromDb") is None


def limited_on_two_ranges(harm_dbc: float, difference: Optional[Dict[str, Any]],
                          loopback: Optional[Dict[str, Any]]) -> Optional[bool]:
    """Whether a harmonic (dBc) is limited by the analyzer on the two-ranges check [design 7.2 items 2 and 4; 2.2,
    11.2]: True when it stands less than the three-times margin (limited_by_analyzer) over the larger of the difference
    between ranges as printed (difference_as_printed) and the analyzer in loopback (Characterisation.loopback's; one
    held from a quieter tone counts here, the analyzer's own being at least it); False when it stands clear of both and
    the loopback figure applies at its level; None (not known) when it stands clear but no loopback figure applies (none,
    or one held from a quieter tone): the difference between ranges is not the analyzer's share, so it clears nothing.
    The one answer the two-ranges check (dac.meas.checks) and the run's record (dac.run) both give."""
    diff_db = difference_as_printed(difference)[0]
    lim_db = float(loopback["dbc"]) if loopback else None
    if limited_by_analyzer(harm_dbc, diff_db, lim_db):
        return True
    return False if loopback and not loopback.get("heldNearerTop") else None


def moved(first: Dict[str, Any], again: Dict[str, Any]) -> Dict[str, Any]:
    """Whether the DAC moved between the first reading on a range and the reading again on it after the range up
    [design 7.2 item 3, 15.2 B2].

    Each reading is {"level_db": the tone's level (any dB, the same on both), "fundamental": the fundamental as a
    complex amplitude, "harmonics": {h: complex amplitude}, "noise_v": {h: the noise in that harmonic's bin, same
    volts}}; harmonics and noise_v may be left out, and "fundamental" is needed only with harmonics. Each harmonic is
    referred to its own reading's fundamental (refer()) before the two are compared, since the captures start at
    different points of the signal.

    The two differ when the level moves by more than REREAD_LEVEL_TOL_DB, or when a harmonic read in both moves, as a
    vector, by more than REREAD_HARMONIC_TIMES_NOISE times the noise in its bin ([design 15.2]'s words taken literally:
    three times one bin's noise, the larger of the two readings' where they differ, not three times the noise of the
    difference, which would be the square root of two larger). A change exactly at a limit is within it. Then the
    difference between ranges means less, and the result says so.

    Returns {"moved": bool, "levelDb": the change in level, "levelTolDb", "harmonics": {h: {"changeV", "limitV",
    "moved"}}, "words"}."""
    l1, l2 = _finite(first["level_db"], "the first level"), _finite(again["level_db"], "the level read again")
    dl = l2 - l1
    level_moved = abs(dl) > _T.REREAD_LEVEL_TOL_DB + _EDGE_DB
    harm: Dict[str, Dict[str, Any]] = {}
    h1, h2 = first.get("harmonics") or {}, again.get("harmonics") or {}
    n1, n2 = first.get("noise_v") or {}, again.get("noise_v") or {}
    for h in h1:
        k = str(h)
        other = h2.get(h, h2.get(k))
        if other is None:
            continue
        na, nb = n1.get(h, n1.get(k)), n2.get(h, n2.get(k))
        if na is None or nb is None:
            raise ValueError(f"harmonic {k} needs the noise in its bin on both readings")
        if first.get("fundamental") is None or again.get("fundamental") is None:
            raise ValueError("a harmonic read again needs each reading's fundamental to refer it to")
        change = abs(refer(other, again["fundamental"], k) - refer(h1[h], first["fundamental"], k))
        limit = _T.REREAD_HARMONIC_TIMES_NOISE * max(_finite(na, "noise"), _finite(nb, "noise"))
        harm[k] = {"changeV": change, "limitV": limit, "moved": change > limit * (1.0 + _EDGE_REL)}
    which = [k for k, v in harm.items() if v["moved"]]
    is_moved = level_moved or bool(which)
    if not is_moved:
        words = "The first range read again agrees: the DAC held still between captures."
    else:
        why = []
        if level_moved:
            why.append(f"its level moved by {_W.db(dl, signed=True)}")
        if which:
            why.append("harmonic " + ", ".join(which) + " moved by more than "
                       f"{_W.num(_T.REREAD_HARMONIC_TIMES_NOISE)} times the noise in its bin")
        words = ("The first range read again differs (" + "; ".join(why) + "): the DAC moved between captures, so "
                 "the difference between ranges means less.")
    return {"moved": is_moved, "levelDb": dl, "levelTolDb": _T.REREAD_LEVEL_TOL_DB, "harmonics": harm,
            "words": _W.minus(words)}


# --- Waiting [design 7.4] ----------------------------------------------------------------------------------------------

def _steady_at(lv: np.ndarray, tm: np.ndarray, end: int, threshold_s: float) -> bool:
    a = end - _T.STEADY_BLOCKS
    w_l, w_t = lv[a:end], tm[a:end]
    # Level: the spread over the blocks. Timing: each block's own departure from the fit, as [design 7.3] defines the
    # block threshold. Both exactly at their limits count as within.
    return (float(w_l.max() - w_l.min()) <= _T.STEADY_LEVEL_DB + _EDGE_DB
            and float(np.abs(w_t).max()) <= threshold_s * (1.0 + _EDGE_REL))


def _steady_args(levels_db, times_s, threshold_s) -> Tuple[np.ndarray, np.ndarray, float]:
    lv = np.asarray(levels_db, dtype=float)
    tm = np.asarray(times_s, dtype=float)
    if lv.ndim != 1 or lv.shape != tm.shape:
        raise ValueError("steady needs one timing per block's level")
    if not (np.all(np.isfinite(lv)) and np.all(np.isfinite(tm))):
        raise ValueError("block levels and timings must be finite")
    th = _finite(threshold_s, "the block threshold")
    if th < 0:
        raise ValueError("the block threshold cannot be negative")
    return lv, tm, th


def steady(levels_db: Sequence[float], times_s: Sequence[float], threshold_s: float) -> bool:
    """Steady from block to block [design 7.4]: over the last STEADY_BLOCKS blocks running, the tone's level within
    STEADY_LEVEL_DB (largest less smallest) and its timing within threshold_s, the block threshold of [design 7.3]: each
    block's tone timing (seconds, its departure from the fit) no further from the fit than that. A figure exactly at
    its limit is within. Fewer blocks than that: not yet steady."""
    lv, tm, th = _steady_args(levels_db, times_s, threshold_s)
    return len(lv) >= _T.STEADY_BLOCKS and _steady_at(lv, tm, len(lv), th)


def steady_from(levels_db: Sequence[float], times_s: Sequence[float], threshold_s: float) -> Optional[int]:
    """The first block from which the tone is steady by steady()'s rule (the first of STEADY_BLOCKS blocks running that
    agree), or None when it never settles: a step of a sweep that never settles is flagged
    [design 7.4; AP 2700 pp. 433-434]."""
    lv, tm, th = _steady_args(levels_db, times_s, threshold_s)
    for end in range(_T.STEADY_BLOCKS, len(lv) + 1):
        if _steady_at(lv, tm, end, th):
            return end - _T.STEADY_BLOCKS
    return None


def warm_up_s(maker_s: Optional[float] = None) -> float:
    """The warm-up after a DAC is switched on or loses power [AES17 4.5; design 7.4]: the maker's time, or 5
    minutes."""
    if maker_s is None:
        return WARM_UP_DEFAULT_S
    m = _finite(maker_s, "the maker's warm-up")
    if m < 0:
        raise ValueError("a warm-up cannot be negative")
    return m


def rate_change_wait_s(rate: int, ch: Optional["Characterisation"] = None) -> Optional[float]:
    """The wait after a change into a capture rate, from the unit's table [design 7.4, 7.6]; None when it has not been
    measured for this rate (the caller then keeps the program's existing relock wait). Whether a DAC measurement needs
    it at all is for the bench [design 15.2 B3]."""
    return None if ch is None else ch.wait(rate)


# --- The capture rate from arrivals [design 7.1] -----------------------------------------------------------------------

def _lower_hull(x: np.ndarray, y: np.ndarray) -> List[int]:
    """Indices of the lower convex hull of points sorted by x (Andrew's monotone chain, a textbook algorithm)."""
    hull: List[int] = []
    for i in range(len(x)):
        while len(hull) >= 2:
            a, b = hull[-2], hull[-1]
            # b is on or above the segment a..i: drop it
            if (x[b] - x[a]) * (y[i] - y[a]) - (y[b] - y[a]) * (x[i] - x[a]) <= 0:
                hull.pop()
            else:
                break
        hull.append(i)
    return hull


def rate_from_arrivals(arrival_s: Sequence[float], frames: Sequence[int],
                       nominal_hz: Optional[float] = None) -> Dict[str, float]:
    """The capture rate in force, from when each block of input arrived [design 7.1]. The method (a line on the lower
    convex hull of the arrivals, and its uncertainty) is the program's own.

    arrival_s: the time each block arrived, seconds on one steady clock; frames: the frames received up to and
    including that block (strictly increasing). A block can be late, never early, so each arrival lies on or above
    the line t = t0 + frames / rate. The line taken is the edge of the arrivals' lower convex hull over the middle of
    the frames: of all lines on or under every arrival it is the one nearest the arrivals on the whole (least total
    lateness), so it rests on the earliest arrivals and ignores how late the others were. A plain fit through all
    arrivals is pulled by every late block, and timing a whole call reads up to 1 % low [design 7.1, Appendix A].

    How well the run knows the rate: the line touches one arrival in each half of the run (split at the mean frame
    count); how late the third-earliest arrival in each half is shows how sharply the earliest arrivals mark the floor
    there. The two together, over the time between the halves' centres, give "uncertaintyPpm", a rough bound on the
    rate's error: over exponential, uniform and bursty lateness and runs of 20 to 1200 blocks it covered the error in 93
    to 97 runs in a hundred, at about five times the typical error (in the program's own simulations). A run with fewer
    than three arrivals in a half cannot say: infinity. A caller confirms the rate only to within that figure.

    Returns {"rateHz", "offsetS" (t0), "lateMeanS" and "lateMaxS" (the blocks' lateness against the line), "blocks",
    "hullPoints", "uncertaintyPpm"} and "ppm" against nominal_hz when given."""
    t = np.asarray(arrival_s, dtype=float)
    f = np.asarray(frames, dtype=float)
    if t.ndim != 1 or t.shape != f.shape:
        raise ValueError("rate_from_arrivals needs one frame count per arrival")
    if len(t) < 2:
        raise ValueError("the rate needs at least two arrivals")
    if not (np.all(np.isfinite(t)) and np.all(np.isfinite(f))):
        raise ValueError("arrivals and frame counts must be finite")
    if np.any(np.diff(f) <= 0):
        raise ValueError("frame counts must rise from block to block")
    # Measured from the first point, so the cross products keep their precision on long runs.
    x, y = f - f[0], t - t[0]
    hull = _lower_hull(x, y)
    xm = float(x.mean())
    # The hull edge spanning the mean frame count: the line under every point with the most at the mean, which is the
    # one with the least total lateness (the sum of y - line is n times (mean y - line at the mean)).
    j = 0
    while j + 2 < len(hull) and x[hull[j + 1]] <= xm:
        j += 1
    a, b = hull[j], hull[j + 1]
    slope = (y[b] - y[a]) / (x[b] - x[a])
    if not slope > 0:
        raise ValueError("arrivals must come later as frames rise")
    line = lambda xx: y[a] + slope * (xx - x[a])   # noqa: E731  (relative time on the line at relative frames xx)
    t0 = float(t[0] + line(-f[0]))                  # the line's time at frame count 0
    late = y - line(x)
    first, second = x <= xm, x > xm
    if first.sum() < 3 or second.sum() < 3:
        unc = math.inf
    else:
        d1 = float(np.partition(late[first], 2)[2])
        d2 = float(np.partition(late[second], 2)[2])
        apart_s = float(x[second].mean() - x[first].mean()) * slope
        unc = (max(d1, 0.0) + max(d2, 0.0)) / apart_s * 1e6
    out = {"rateHz": 1.0 / slope, "offsetS": t0, "lateMeanS": float(late.mean()),
           "lateMaxS": float(late.max()), "blocks": float(len(t)), "hullPoints": float(len(hull)),
           "uncertaintyPpm": unc}
    if nominal_hz is not None:
        nom = _finite(nominal_hz, "the nominal rate")
        if nom <= 0:
            raise ValueError("the nominal rate must be above zero")
        out["ppm"] = (out["rateHz"] / nom - 1.0) * 1e6   # parts per million
    return out


# --- The analyzer's own figures [design 7.6] ---------------------------------------------------------------------------

# The analyzer's own noise above the audio band [AES17 6.4.3, 5.2.11], from the shorted-input records its noise in the
# band is read from: levels in bands this wide, from this frequency up to the capture's reach (dac.filters.highpass_top;
# the last band ends there). Bands, not one sum, since where the reading starts follows the band-edge set (1.3 times it
# [AES17 5.2.6], 13 kHz for the lowest the settings take). Both figures are the program's own.
HIGH_NOISE_FROM_HZ = 12000.0
HIGH_NOISE_BAND_HZ = 2000.0


def high_noise_bands(rate: float) -> List[Tuple[float, float]]:
    """The bands (Hz) the analyzer's noise above the audio band is read in at a capture rate; none where its reach is no
    higher than HIGH_NOISE_FROM_HZ."""
    top = _F.highpass_top(float(rate))
    n = max(0, math.ceil((top - HIGH_NOISE_FROM_HZ) / HIGH_NOISE_BAND_HZ - 1e-9))
    edges = [HIGH_NOISE_FROM_HZ + HIGH_NOISE_BAND_HZ * k for k in range(n)] + [top]
    return list(zip(edges, edges[1:]))


def _num_key(x) -> str:
    """A number as a key: whole numbers without a decimal point ("8", "192000"), others to a thousandth ("8.5")."""
    v = _finite(x, "a key's number")
    v = round(v, KEY_DECIMALS)
    return str(int(v)) if v.is_integer() else repr(v)


def _channel(c) -> str:
    if c not in CHANNELS:
        raise ValueError(f"a channel is 'L' or 'R', not {c!r}")
    return c


def _by_under(points: Dict[float, float], u: float, hold_further: bool) -> Tuple[Optional[float], Optional[float]]:
    """A figure at u dB under the range from figures measured at some distances under it: (value, held_from).

    At a distance measured, its figure; between two, the larger of theirs (how the analyzer's harmonics go in between
    was not measured, so a figure read off a line between them could be too low: larger_between says so). Nearer the
    range's name than any (a tone lowest_range allows sits as little as half a decibel under, while a grid like
    [design 2.2]'s starts at 2 dB), the nearest figure is held and held_from says from where. Such a figure comes from
    a quieter tone, and the analyzer's own harmonics are usually larger nearer the range's top [design 2.2], so it is
    context only: no upper limit on the analyzer's own there, and nothing is verified or bounded against it
    (held_nearer_top; [design 11.2]). Further under than any: held likewise when hold_further (the low-frequency
    second harmonic falls with level [design 2.2], so holding is the cautious side and the figure stays a limit), else
    None (the 1 kHz harmonics rise again far under [design 2.2], so a held figure could be too low)."""
    if not points:
        return None, None
    lo, hi = min(points), max(points)
    if u < lo:
        return points[lo], lo
    if u > hi:
        return (points[hi], hi) if hold_further else (None, None)
    return max(points[max(x for x in points if x <= u)], points[min(x for x in points if x >= u)]), None


def larger_between(points: Dict[float, float], u: float) -> str:
    """The words for a figure _by_under took from the larger of its two neighbours; "" where u is a distance measured or
    lies outside them all."""
    if u in points or not points or not min(points) < u < max(points):
        return ""
    a, b = max(x for x in points if x < u), min(x for x in points if x > u)
    return _W.minus(f"The larger of the figures at {_W.db(a)} and {_W.db(b)} below the range. No level between them was "
                    f"measured.")


def held_nearer_top(held_from: Optional[float], u: float) -> bool:
    """Whether a figure _by_under gave for a tone u dB under the range was held from a tone further under it (a
    quieter one): then it is no upper limit on the analyzer's own at u [design 2.2, 11.2]."""
    return held_from is not None and float(held_from) > float(u)


def _interp(xs: Sequence[float], ys: Sequence[float], x: float) -> Optional[float]:
    """Straight-line interpolation inside the measured span; None outside it (never extrapolated)."""
    if not xs:
        return None
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    xs = [xs[i] for i in order]
    ys = [ys[i] for i in order]
    if x < xs[0] or x > xs[-1]:
        return None
    for i in range(len(xs) - 1):
        if xs[i] <= x <= xs[i + 1]:
            if xs[i + 1] == xs[i]:
                return max(ys[i], ys[i + 1])
            w = (x - xs[i]) / (xs[i + 1] - xs[i])
            return ys[i] + w * (ys[i + 1] - ys[i])
    return ys[-1]


def gain_before(settings: Optional[Dict[str, Any]], ch: str) -> Optional[float]:
    """The signed gain set before channel ch's input, dB (settings path.extL, path.extR: under 0 for an attenuator or a
    divider), which the driver takes off every sample: a level read is this much higher at the input than at the device.
    None where the settings do not hold it."""
    path = (settings or {}).get("path")
    v = path.get("ext" + ch) if isinstance(path, dict) else None
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


@dataclass
class Characterisation:
    """The analyzer's own figures for one unit and wiring [design 7.6], kept with the program's data
    (app/characterise.py).

    Keys are strings so the figures go to JSON as they are: ranges and rates as whole numbers ("0", "192000"),
    distances under a range as numbers ("8", "8.5", see _num_key). Levels are dBV, harmonics dBc, steps dB.

    noise_dbv:       "<range>|<rate>" -> {"L", "R"}: the input's noise with the inputs shorted, 20 Hz to 20 kHz.
    harmonics:       "<range>|<under_db>" -> {"L"|"R": {"<h>": dBc}}: the analyzer in loopback, by the tone's
                     distance under the range's name.
    harmonics_generator: "<range>|<under_db>" -> {"L"|"R": [{"outputRangeDbv", "genUnderDb"}]}: the analyzer's
                     generator's output range and its distance under its converter's full scale for those figures
                     (kept 8 to 18 dB under, on a recorded output range [design 7.6]), each setting seen once.
    low_freq:        "<range>|<under_db>|<freq Hz>" -> {"L": dBc, "R": dBc}: the second harmonic below 200 Hz, by
                     the tone's distance under the range as for the harmonics ([design 2.2]: it falls with level).
    imd_baseline:    "<range>|<under_db>" -> {"L"|"R": {"<sideband offset Hz>": dBc}}: AES17's modulation
                     distortion test (41 Hz with 7993 Hz [AES17 6.3.6]) in loopback.
    loopback_tol_db: "<range>" -> dB: the tolerance of the loopback figure on that range, from B1's three pairs
                     [design 15.2];
                     until measured, LOOPBACK_TOL_DB.
    waits_s:         "<rate>" -> seconds after a change into that capture rate until a reading is right.
    range_steps_db:  "<r1>|<r2>" (adjacent ranges, r2 the higher) -> the level read on r2 less that read on r1, dB.
    close_in_s_rthz: [(offset Hz, seconds per root hertz)], the lowest skirt seen from any source, offsets rising.
    polarity_known:  the input's absolute polarity was checked [design 7.5].
    channel_diff:    the analyzer's own difference between its inputs from the cable swap of [design 7.5], as
                     measured.
    made:            when the figures were made, as the caller wrote it (nothing here reads a clock).
    clip_dbv:        "<range>" -> the unit's clip point as the dBV of a sine (the lower of the two inputs), once
                     measured [design 7.2 item 1]; until then the starting value applies.
    mains_dbv:       "<range>|<rate>" -> {"<mains Hz>": {"L"|"R": [dBV at M = 1 to 5]}}: the analyzer's own power-line
                     figure (the bands of [AES17 6.5.1], at most half the mains frequency wide, at M times it), read
                     from the same shorted-input record as noise_dbv, for each mains frequency. A characterisation made
                     before it was read has none; its JSON key is written only when held.
    high_noise_dbv:  "<range>|<rate>" -> {"L"|"R": [dBV in each band of high_noise_bands(rate)]}: the input's noise above
                     the audio band [AES17 6.4.3], read from the same shorted-input record as noise_dbv. A
                     characterisation made before it was read has none; its JSON key is written only when held."""
    noise_dbv: Dict[str, Dict[str, float]] = field(default_factory=dict)
    harmonics: Dict[str, Dict[str, Dict[str, float]]] = field(default_factory=dict)
    harmonics_generator: Dict[str, Dict[str, List[Dict[str, Optional[float]]]]] = field(default_factory=dict)
    low_freq: Dict[str, Any] = field(default_factory=dict)
    imd_baseline: Dict[str, Any] = field(default_factory=dict)
    waits_s: Dict[str, float] = field(default_factory=dict)
    range_steps_db: Dict[str, float] = field(default_factory=dict)
    close_in_s_rthz: List[Tuple[float, float]] = field(default_factory=list)
    polarity_known: bool = False
    channel_diff: Dict[str, Any] = field(default_factory=dict)
    made: str = ""
    clip_dbv: Dict[str, float] = field(default_factory=dict)
    loopback_tol_db: Dict[str, float] = field(default_factory=dict)
    mains_dbv: Dict[str, Dict[str, Dict[str, List[float]]]] = field(default_factory=dict)
    high_noise_dbv: Dict[str, Dict[str, List[float]]] = field(default_factory=dict)
    # the gain before each input, dB, once the figures are put at the device (at_device); None: they are at the inputs,
    # as read. Never in the JSON: it is the run's, not the unit's
    before_db: Optional[Dict[str, Optional[float]]] = None

    # -- where the figures stand --
    def at_device(self, settings: Optional[Dict[str, Any]]) -> "Characterisation":
        """These figures put where a run's readings are, at the device: the driver takes the gain set before each input
        (settings path.extL, path.extR: under 0 for an attenuator or a divider) off every sample, so the analyzer's own is
        to be read through it too. Its noise is that much higher at the device behind an attenuator; behind a gain it stays
        as read at the inputs, since the noise of what gives the gain is not known (_at_device). Its distortion is looked up
        at the level the tone has at the input (_looked_up). A channel whose gain the settings do not hold has no figure
        (gain_known)."""
        return replace(self, before_db={c: gain_before(settings, c) for c in CHANNELS})

    def gain_known(self, ch) -> bool:
        """Whether a figure of this channel's can be put at the device (or stands at the inputs, as read)."""
        return self.before_db is None or self.before_db.get(_channel(ch)) is not None

    def before(self, ch) -> float:
        """The gain before channel ch's input, dB: 0 where none is set, or none is known."""
        return float((self.before_db or {}).get(_channel(ch)) or 0.0)

    def _at_device(self, dbv: Optional[float], ch) -> Optional[float]:
        """A level of the analyzer's own at its input, at the device: up by an attenuator's loss, never down by a gain."""
        return None if dbv is None or not self.gain_known(ch) else float(dbv) - min(self.before(ch), 0.0)

    def _looked_up(self, ch, under_db: float, look) -> Optional[Dict[str, Any]]:
        """A distortion figure of the analyzer's own (look: under_db to {"dbc", "heldFromDb", "heldNearerTop", ...}) for a
        tone whose level at the device is under_db under the range: at its level at the input, that less the gain before
        it. Never less strict than at the level at the device, where such a figure was once looked up: the larger
        of the two is taken, and one that would be the first limit there is shown, not judged against ("beforeDb"), as the
        figures were read with nothing before the inputs. None where the gain is not known."""
        if not self.gain_known(ch):
            return None
        b, plain = self.before(ch), look(under_db)
        if b == 0.0:
            return plain
        got = look(under_db - b)
        if got is None or got["heldNearerTop"]:
            return got
        if plain is None or plain["heldNearerTop"]:
            return {**got, "heldFromDb": None, "heldNearerTop": True, "beforeDb": b, "words": _W.minus(
                f"At this tone's input level, measured with nothing connected before the inputs. This input has a Probe / "
                f"preamp gain of {_W.db(b, signed=True)}, so the figure is shown but not used to judge the reading.")}
        return got if got["dbc"] >= plain["dbc"] else plain

    # -- lookups --
    def own_noise(self, rng, rate, ch) -> Optional[float]:
        """The input's own noise on a range at a capture rate for one channel, dBV; None when not measured."""
        row = self.noise_dbv.get(f"{_range(rng)}|{_num_key(rate)}")
        v = None if row is None else row.get(_channel(ch))
        return self._at_device(v, ch)

    def own_mains(self, rng, rate, ch, mains_hz) -> Optional[List[float]]:
        """The input's own power-line figure on a range at a capture rate for one channel and mains frequency: the
        levels (dBV) in the five bands of [AES17 6.5.1], M = 1 to 5; None when not measured."""
        row = (self.mains_dbv.get(f"{_range(rng)}|{_num_key(rate)}") or {}).get(_num_key(mains_hz)) or {}
        v = row.get(_channel(ch))
        return None if v is None or not self.gain_known(ch) else [self._at_device(x, ch) for x in v]

    def own_high_noise(self, rng, rate, ch, lo, hi) -> Optional[float]:
        """The input's own noise from lo to hi hertz, above the audio band, on a range at a capture rate for one channel,
        dBV: its bands (high_noise_bands) summed as powers, one that lo or hi cuts counted whole: where in it its noise
        lies was not saved, and a line of the analyzer's own may lie in the part inside. None when not measured, or when
        they do not span lo to hi."""
        v = (self.high_noise_dbv.get(f"{_range(rng)}|{_num_key(rate)}") or {}).get(_channel(ch))
        bands = high_noise_bands(rate)
        if v is None or len(v) != len(bands) or not bands or not hi > lo:
            return None
        if lo < bands[0][0] - 1e-6 or hi > bands[-1][1] + 1e-6:
            return None
        p = sum(10.0 ** (float(x) / 10.0) for x, (a, b) in zip(v, bands) if min(b, hi) - max(a, lo) > 1e-6)
        return self._at_device(10.0 * math.log10(p), ch) if p > 0 and math.isfinite(p) else None

    def has_harmonics(self, rng) -> bool:
        """Whether the loopback harmonics of a range were characterised at all [design 7.2 item 5]."""
        r = _range(rng)
        return any(int(k.split("|")[0]) == r and any(v for v in row.values()) for k, row in self.harmonics.items())

    def has_harmonics_at(self, rng, under_db) -> bool:
        """Whether the loopback harmonics of a range were characterised at just this distance under its name."""
        return any(v for v in (self.harmonics.get(f"{_range(rng)}|{_num_key(under_db)}") or {}).values())

    def _grid(self, r: int, h: str, c: str) -> Dict[float, float]:
        pts: Dict[float, float] = {}
        for key, row in self.harmonics.items():
            kr, ku = key.split("|")
            if int(kr) == r:
                v = (row.get(c) or {}).get(h)
                if v is not None:
                    pts[float(ku)] = float(v)
        return pts

    def furthest_under(self, rng) -> float:
        """The furthest distance under a range at which any loopback harmonic of any channel was characterised, dB;
        minus infinity when none was."""
        r = _range(rng)
        return max((float(k.split("|")[1]) for k, row in self.harmonics.items()
                    if int(k.split("|")[0]) == r and any(row.values())), default=-math.inf)

    def low_freq_h2(self, rng, under_db, freq_hz, ch) -> Optional[Dict[str, Any]]:
        """The input's own second harmonic below 200 Hz [design 7.6, 7.2 item 8], dBc: {"dbc", "heldFromDb"}, or None.

        At each distance under the range measured, interpolated in log frequency inside the frequencies measured at
        that distance; then across distances as _by_under, the larger of two neighbours and held at either end (the
        cautious side, as it falls with level). None when nothing measured at this range and channel spans the
        frequency."""
        r, c = _range(rng), _channel(ch)
        u = _finite(under_db, "the distance under the range")
        f = _finite(freq_hz, "a frequency")
        if f <= 0:
            return None
        by_u: Dict[float, Dict[float, float]] = {}
        for key, row in self.low_freq.items():
            kr, ku, kf = key.split("|")
            v = row.get(c)
            if int(kr) == r and v is not None and float(kf) > 0:
                by_u.setdefault(float(ku), {})[float(kf)] = float(v)
        pts: Dict[float, float] = {}
        for uu, fs in by_u.items():
            xs = list(fs)
            v = _interp([math.log(x) for x in xs], [fs[x] for x in xs], math.log(f))
            if v is not None:
                pts[uu] = v
        val, held = _by_under(pts, u, hold_further=True)
        return None if val is None else {"dbc": val, "heldFromDb": held, "heldNearerTop": held_nearer_top(held, u),
                                         "words": larger_between(pts, u)}

    def imd_baseline_dbc(self, rng, under_db, offset_hz, ch) -> Optional[Dict[str, Any]]:
        """The modulation distortion test's baseline in loopback [design 7.6; AES17 6.3.6]: the sideband at offset_hz
        from the high tone, dBc, at a distance under the range: {"dbc", "heldFromDb", "heldNearerTop"}, or None.
        Between two distances measured, the larger of their figures; held nearer the top than any (context only,
        heldNearerTop: no limit on the baseline there, see _by_under), never further under (how it goes there is not
        known)."""
        r, c, ok = _range(rng), _channel(ch), _num_key(offset_hz)
        pts: Dict[float, float] = {}
        for key, row in self.imd_baseline.items():
            kr, ku = key.split("|")
            v = (row.get(c) or {}).get(ok)
            if int(kr) == r and v is not None:
                pts[float(ku)] = float(v)

        def at(u: float) -> Optional[Dict[str, Any]]:
            val, held = _by_under(pts, u, hold_further=False)
            return None if val is None else {"dbc": val, "heldFromDb": held, "heldNearerTop": held_nearer_top(held, u)}
        return self._looked_up(c, _finite(under_db, "the distance under the range"), at)

    def loopback_tolerance_db(self, rng) -> float:
        """The tolerance of the loopback figure on a range [design 7.2 item 4], dB: the unit's own (the spread of B1's
        three pairs [design 15.2]) when measured, else the starting value LOOPBACK_TOL_DB."""
        v = self.loopback_tol_db.get(str(_range(rng)))
        return _T.LOOPBACK_TOL_DB if v is None else float(v)

    def loopback(self, rng, under_db, h, ch, freq_hz: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """The analyzer in loopback beside a harmonic [design 7.2 item 4]: harmonic h, dBc, on a range for a tone
        under_db under the range's name, with its tolerance. None when that range, harmonic or channel was not
        characterised (the attenuator ranges usually are not) or the tone sits further under than any distance measured.

        From the 1 kHz grid: at a distance under the range measured its figure, between two the larger of theirs, held
        nearer the top than any (_by_under). For the second harmonic of a tone below LOW_FREQ_BELOW_HZ [design 7.2
        item 8], the low-frequency figure too, and the larger of the two is taken. Returns {"dbc", "tolDb", "tolFrom"
        ("unit" or "starting value"), "source" ("grid" or "lowFreq"), "heldFromDb" (None, or the distance a held
        figure comes from), "heldNearerTop" (a figure used was held from a quieter tone: context only, no limit on the
        analyzer's own here, so nothing is to be verified or bounded against it [design 2.2, 11.2]; the figure, source
        and heldFromDb are then that held one's), "words"}. Figures put at the device (at_device): _looked_up, "beforeDb"
        the gain before the input where the figure is shown for it and not judged against."""
        r, c, k = _range(rng), _channel(ch), _order(h)
        return self._looked_up(c, _finite(under_db, "the distance under the range"),
                               lambda u: self._loopback_at(r, u, k, c, freq_hz))

    def _loopback_at(self, r: int, u: float, k: int, c: str, freq_hz: Optional[float]) -> Optional[Dict[str, Any]]:
        """loopback()'s figure for a tone u dB under range r at the input."""
        found: List[Tuple[float, Optional[float], str]] = []
        between = {"grid": larger_between(self._grid(r, str(k), c), u)}
        g, g_held = _by_under(self._grid(r, str(k), c), u, hold_further=False)
        if g is not None:
            found.append((g, g_held, "grid"))
        if k == 2 and freq_hz is not None and _finite(freq_hz, "a frequency") < LOW_FREQ_BELOW_HZ:
            lf = self.low_freq_h2(r, u, freq_hz, c)
            if lf is not None:
                found.append((lf["dbc"], lf["heldFromDb"], "lowFreq"))
                between["lowFreq"] = lf["words"]
        if not found:
            return None
        dbc, held, source = max(found, key=lambda x: x[0])
        nearer_found = [x for x in found if held_nearer_top(x[1], u)]
        nearer = bool(nearer_found)
        tol_from = "unit" if str(r) in self.loopback_tol_db else "starting value"
        if nearer:
            # the figure reported is the held one, with where it was held from, even where another source (a 1 kHz
            # grid figure at this level) is louder: the held one is what is not known here
            dbc, held, source = max(nearer_found, key=lambda x: x[0])
            words = _W.minus(
                f"Held from the figure at {_W.db(held)} under the range: none was measured nearer the range's top, "
                "where the analyzer's own harmonics are usually larger, so it is no limit on the analyzer's own here "
                "and nothing is judged against it.")
        elif held is not None:
            words = _W.minus(f"Held from the figure at {_W.db(held)} under the range: none was measured further under, "
                             "where this harmonic is smaller.")
        else:
            words = between[source]
        return {"dbc": dbc, "tolDb": self.loopback_tolerance_db(r), "tolFrom": tol_from, "source": source,
                "heldFromDb": held, "heldNearerTop": nearer, "words": words}

    def loopback_harmonic(self, rng, under_db, h, ch, freq_hz: Optional[float] = None) -> Optional[float]:
        """loopback()'s figure alone, dBc, or None: for limited_by_analyzer."""
        lb = self.loopback(rng, under_db, h, ch, freq_hz)
        return None if lb is None else lb["dbc"]

    def range_step(self, r1, r2) -> Optional[float]:
        """The level read on r2 less the level read on r1 for one steady tone, dB [design 7.2 item 7], summed over the
        adjacent steps between them; 0 for the same range; None when a step between them was not measured."""
        a, b = _range(r1), _range(r2)
        if a == b:
            return 0.0
        lo, hi = min(a, b), max(a, b)
        i, j = RANGES_DBV.index(lo), RANGES_DBV.index(hi)
        total = 0.0
        for k in range(i, j):
            s = self.range_steps_db.get(f"{RANGES_DBV[k]}|{RANGES_DBV[k + 1]}")
            if s is None:
                return None
            total += float(s)
        return total if b > a else -total

    def clip_point(self, rng) -> Optional[float]:
        """The unit's own clip point of a range, dBV of a sine, when measured."""
        v = self.clip_dbv.get(str(_range(rng)))
        return None if v is None else float(v)

    def wait(self, rate) -> Optional[float]:
        """Seconds after a change into a capture rate until a reading is right [design 7.4], when measured."""
        v = self.waits_s.get(_num_key(rate))
        return None if v is None else float(v)

    def close_in(self, offset_hz: float) -> Optional[float]:
        """The close-in bound at an offset from a tone, seconds per root hertz [design 7.5]: the lowest skirt seen,
        interpolated in log offset and log level inside the offsets measured; None outside them."""
        off = _finite(offset_hz, "an offset")
        pts = [(float(o), float(s)) for o, s in self.close_in_s_rthz if o > 0 and s > 0]
        if off <= 0 or not pts:
            return None
        v = _interp([math.log(o) for o, _ in pts], [math.log(s) for _, s in pts], math.log(off))
        return None if v is None else math.exp(v)

    # -- JSON --
    def to_json(self) -> Dict[str, Any]:
        return {
            "noiseDbv": {k: dict(v) for k, v in self.noise_dbv.items()},
            "harmonics": {k: {c: dict(hs) for c, hs in v.items()} for k, v in self.harmonics.items()},
            "harmonicsGenerator": _plain(self.harmonics_generator),
            "lowFreq": _plain(self.low_freq), "imdBaseline": _plain(self.imd_baseline),
            "waitsS": {k: float(v) for k, v in self.waits_s.items()},
            "rangeStepsDb": {k: float(v) for k, v in self.range_steps_db.items()},
            "closeInSRtHz": [[float(o), float(s)] for o, s in self.close_in_s_rthz],
            "polarityKnown": bool(self.polarity_known), "channelDiff": _plain(self.channel_diff),
            "made": self.made, "clipDbv": {k: float(v) for k, v in self.clip_dbv.items()},
            "loopbackTolDb": {k: float(v) for k, v in self.loopback_tol_db.items()},
            # written only when held, so a characterisation without it reads as it always did
            **({"mainsDbv": _plain(self.mains_dbv)} if self.mains_dbv else {}),
            **({"highNoiseDbv": _plain(self.high_noise_dbv)} if self.high_noise_dbv else {}),
        }

    @staticmethod
    def from_json(d: Dict[str, Any]) -> "Characterisation":
        return Characterisation(
            noise_dbv={k: {c: float(x) for c, x in v.items()} for k, v in (d.get("noiseDbv") or {}).items()},
            harmonics={k: {c: {h: float(x) for h, x in hs.items()} for c, hs in v.items()}
                       for k, v in (d.get("harmonics") or {}).items()},
            harmonics_generator=_plain(d.get("harmonicsGenerator") or {}),
            low_freq=_plain(d.get("lowFreq") or {}), imd_baseline=_plain(d.get("imdBaseline") or {}),
            waits_s={k: float(v) for k, v in (d.get("waitsS") or {}).items()},
            range_steps_db={k: float(v) for k, v in (d.get("rangeStepsDb") or {}).items()},
            close_in_s_rthz=[(float(o), float(s)) for o, s in (d.get("closeInSRtHz") or [])],
            polarity_known=bool(d.get("polarityKnown", False)), channel_diff=_plain(d.get("channelDiff") or {}),
            made=str(d.get("made", "")), clip_dbv={k: float(v) for k, v in (d.get("clipDbv") or {}).items()},
            loopback_tol_db={k: float(v) for k, v in (d.get("loopbackTolDb") or {}).items()},
            mains_dbv={k: {m: {c: [float(x) for x in v] for c, v in by.items()} for m, by in row.items()}
                       for k, row in (d.get("mainsDbv") or {}).items()},
            high_noise_dbv={k: {c: [float(x) for x in v] for c, v in row.items()}
                            for k, row in (d.get("highNoiseDbv") or {}).items()},
        )


# why nothing is judged against them where the gain before an input is not in the run's settings
NOT_PLACED_WORDS = ("This figure is not judged. The analyzer's own figures are known only at its inputs, and this run did not "
                    "save whether a preamplifier or an attenuator was connected before them.")


def own_figures(analyzer: Any, settings: Optional[Dict[str, Any]]) -> Optional[Characterisation]:
    """The analyzer's own figures a run's readings are judged against, at the device (Characterisation.at_device): the one
    way every procedure gets them. analyzer: a Characterisation or its JSON; None without one."""
    if not analyzer:
        return None
    cz = analyzer if isinstance(analyzer, Characterisation) else Characterisation.from_json(analyzer)
    return cz.at_device(settings)


def _plain(v: Any) -> Any:
    """A deep copy of nested dicts and lists of plain values (tuples become lists, numbers floats or ints)."""
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, (bool, str)) or v is None:
        return v
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return float(v)
    raise ValueError(f"a characterisation figure must be a plain value, not {type(v).__name__}")


def _louder(old: Optional[float], new: float) -> float:
    """Of two readings of the analyzer's own figure, the larger: the cautious one, which marks more as near it."""
    return new if old is None else max(old, new)


def _skirt_floor(skirts: Iterable[Sequence[Sequence[float]]]) -> List[Tuple[float, float]]:
    """The lowest of several skirts ([design 7.5]: "no larger than the lowest skirt seen from any source so far"): at
    every offset any skirt has, the least of the skirts that reach it (each interpolated in log-log inside its own
    span)."""
    cleaned: List[List[Tuple[float, float]]] = []
    for sk in skirts:
        pts = sorted((_finite(o, "an offset"), _finite(s, "a skirt's level")) for o, s in sk)
        if any(o <= 0 or s <= 0 for o, s in pts):
            raise ValueError("a skirt's offsets and levels must be above zero")
        if pts:
            cleaned.append(pts)
    offsets = sorted({o for pts in cleaned for o, _ in pts})
    out: List[Tuple[float, float]] = []
    for off in offsets:
        vals = []
        for pts in cleaned:
            exact = [s for o, s in pts if o == off]
            if exact:                       # a point of this skirt: its own figure, not a round trip through logs
                vals.append(min(exact))
                continue
            v = _interp([math.log(o) for o, _ in pts], [math.log(s) for _, s in pts], math.log(off))
            if v is not None:
                vals.append(math.exp(v))
        out.append((off, min(vals)))
    return out


def characterisation_from(readings: Dict[str, Any]) -> Characterisation:
    """The figures of [design 7.6] from raw readings, as app/characterise.py gathers them. Every key is optional:

    {
      "made": "2026-11-23T10:00:00Z",                       when, as the caller writes it
      "noise": [{"range": 0, "rate": 192000, "L": -116.0, "R": -116.3}, ...],
                    dBV, 20 Hz to 20 kHz unweighted, inputs shorted; per range and capture rate
      "harmonics": [{"range": 0, "toneDbv": -8.0, "channel": "L", "dbc": {"2": -131.0, "3": -122.0},
                     "outputRangeDbv": 8, "genUnderDb": 12.0}, ...],
                    loopback, generator 8 to 18 dB under its converter's full scale on a recorded output range
                    (both optional, kept beside the figure); "underDb" may stand in for "toneDbv" (under = range -
                    tone). Include a distance at or near the closest a tone can sit under a range, half a decibel
                    (RANGE_SPARE_DB - RANGE_CLIP_ABOVE_NAME_DB): nearer than the grid's top the top figure is held
      "lowFreq": [{"range": 0, "freqHz": 50.0, "toneDbv": -2.0, "L": -114.0, "R": -113.0}, ...],
                    the second harmonic below 200 Hz, dBc ("underDb" may stand in for "toneDbv"), at one level or more
      "imdBaseline": [{"range": 0, "toneDbv": -2.0, "L": {"41": -125.0, "82": -115.0}, "R": {...}}, ...],
                    41 Hz with 7993 Hz in loopback [AES17 6.3.6]: sidebands by their offset from 7993 Hz in Hz, dBc
      "loopbackTol": [{"range": 12, "pairsDbc": [-121.0, -120.2, -122.1]}, {"range": 18, "tolDb": 0.4}, ...],
                    B1 [design 15.2]: the differences between ranges of its three pairs (the tolerance is their
                    spread), or the tolerance itself
      "waits": [{"rate": 48000, "rightFromS": 46.5}, ...],  after a change into the rate (87 s read block by block)
      "rangeSteps": [{"from": 0, "to": 6, "fromDbv": -3.010, "toDbv": -3.052}, ...],
                    one steady tone read on two adjacent ranges (either order)
      "closeIn": [[[offset Hz, s per root Hz], ...], ...],  each skirt seen from any source
      "clip": [{"range": 0, "L": 0.46, "R": 0.48}, ...],    where each range clipped, dBV of a sine
      "mains": [{"range": 0, "rate": 192000, "mainsHz": 50, "L": [-139.0, ...], "R": [...]}, ...],
                    the five bands of [AES17 6.5.1] (M = 1 to 5) read from the shorted-input record, dBV
      "highNoise": [{"range": 0, "rate": 192000, "L": [-126.0, ...], "R": [...]}, ...],
                    the bands of high_noise_bands(rate) read from the shorted-input record, dBV
      "polarityKnown": false,
      "channelDiff": {"levelDb": 0.003, "phaseDeg": {"1000": 0.02, "20000": 0.4}}   the swap of [design 7.5]
    }

    The same figure read more than once keeps the larger (the cautious choice for the analyzer's own figure; so does
    a tolerance); waits keep the longest; a range step read more than once keeps the mean; the close-in bound is the
    lowest skirt."""
    if not isinstance(readings, dict):
        raise ValueError("characterisation readings are a dict")
    ch = Characterisation(made=str(readings.get("made", "")),
                          polarity_known=bool(readings.get("polarityKnown", False)),
                          channel_diff=_plain(readings.get("channelDiff") or {}))

    for row in readings.get("noise") or []:
        key = f"{_range(row['range'])}|{_num_key(row['rate'])}"
        dst = ch.noise_dbv.setdefault(key, {})
        for c in CHANNELS:
            if row.get(c) is not None:
                dst[c] = _louder(dst.get(c), _finite(row[c], "a noise reading"))

    def under_of(row) -> float:
        if row.get("underDb") is not None:
            return _finite(row["underDb"], "a distance under the range")
        return under_range_db(row["toneDbv"], row["range"])

    for row in readings.get("harmonics") or []:
        r = _range(row["range"])
        key = f"{r}|{_num_key(under_of(row))}"
        dst = ch.harmonics.setdefault(key, {}).setdefault(_channel(row["channel"]), {})
        for h, v in (row.get("dbc") or {}).items():
            if v is not None:
                hk = str(int(h))
                if int(hk) < 2:
                    raise ValueError("a harmonic's order is 2 or more")
                dst[hk] = _louder(dst.get(hk), _finite(v, "a harmonic"))
        if row.get("outputRangeDbv") is not None or row.get("genUnderDb") is not None:
            gen = {n: (None if row.get(n) is None else _finite(row[n], n)) for n in ("outputRangeDbv", "genUnderDb")}
            seen = ch.harmonics_generator.setdefault(key, {}).setdefault(row["channel"], [])
            if gen not in seen:
                seen.append(gen)

    for row in readings.get("lowFreq") or []:
        key = f"{_range(row['range'])}|{_num_key(under_of(row))}|{_num_key(row['freqHz'])}"
        dst = ch.low_freq.setdefault(key, {})
        for c in CHANNELS:
            if row.get(c) is not None:
                dst[c] = _louder(dst.get(c), _finite(row[c], "a second harmonic"))

    for row in readings.get("imdBaseline") or []:
        key = f"{_range(row['range'])}|{_num_key(under_of(row))}"
        dst = ch.imd_baseline.setdefault(key, {})
        for c in CHANNELS:
            for off, v in (row.get(c) or {}).items():
                if v is not None:
                    side = dst.setdefault(c, {})
                    ok = _num_key(off)
                    side[ok] = _louder(side.get(ok), _finite(v, "a sideband"))

    for row in readings.get("waits") or []:
        key = _num_key(row["rate"])
        w = _finite(row["rightFromS"], "a wait")
        if w < 0:
            raise ValueError("a wait cannot be negative")
        ch.waits_s[key] = _louder(ch.waits_s.get(key), w)

    steps: Dict[str, List[float]] = {}
    for row in readings.get("rangeSteps") or []:
        a, b = _range(row["from"]), _range(row["to"])
        la, lb = _finite(row["fromDbv"], "a level"), _finite(row["toDbv"], "a level")
        if a > b:
            a, b, la, lb = b, a, lb, la
        if a == b or RANGES_DBV.index(b) != RANGES_DBV.index(a) + 1:
            raise ValueError(f"a range step is read on two adjacent ranges, not {a} and {b} dBV")
        steps.setdefault(f"{a}|{b}", []).append(lb - la)
    ch.range_steps_db = {k: float(np.mean(v)) for k, v in steps.items()}

    ch.close_in_s_rthz = _skirt_floor(readings.get("closeIn") or [])

    for row in readings.get("loopbackTol") or []:
        key = str(_range(row["range"]))
        if row.get("tolDb") is not None:
            tol = _finite(row["tolDb"], "a tolerance")
        else:
            pairs = [_finite(v, "a difference between ranges") for v in (row.get("pairsDbc") or [])]
            if len(pairs) < 2:
                raise ValueError("a loopback tolerance needs B1's pairs (two or more differences) or tolDb")
            tol = max(pairs) - min(pairs)
        if tol < 0:
            raise ValueError("a tolerance cannot be negative")
        ch.loopback_tol_db[key] = _louder(ch.loopback_tol_db.get(key), tol)

    for row in readings.get("clip") or []:
        key = str(_range(row["range"]))
        vals = [_finite(row[c], "a clip point") for c in CHANNELS if row.get(c) is not None]
        if vals:
            # the lower input clips first; read more than once, the lowest
            low = min(vals)
            ch.clip_dbv[key] = low if key not in ch.clip_dbv else min(ch.clip_dbv[key], low)

    for row in readings.get("mains") or []:
        key = f"{_range(row['range'])}|{_num_key(row['rate'])}"
        dst = ch.mains_dbv.setdefault(key, {}).setdefault(_num_key(row["mainsHz"]), {})
        for c in CHANNELS:
            if row.get(c) is not None:
                vals = [_finite(v, "a power-line band") for v in row[c]]
                old = dst.get(c)
                if old is not None and len(old) != len(vals):
                    raise ValueError("a power-line figure read twice must have the same bands")
                dst[c] = vals if old is None else [_louder(a, b) for a, b in zip(old, vals)]

    for row in readings.get("highNoise") or []:
        dst = ch.high_noise_dbv.setdefault(f"{_range(row['range'])}|{_num_key(row['rate'])}", {})
        for c in CHANNELS:
            if row.get(c) is not None:
                vals = [_finite(v, "a noise band") for v in row[c]]
                if len(vals) != len(high_noise_bands(row["rate"])):
                    raise ValueError("the noise above the band is read in the bands of high_noise_bands")
                dst[c] = vals if c not in dst else [_louder(a, b) for a, b in zip(dst[c], vals)]
    return ch
