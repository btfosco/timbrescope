"""A figure's standing against what limits it: the three-times rule [AES17 5.2.11], intervals near the analyzer's own
[design 11.2], "limited by the analyzer" [design 7.2 item 4] and "limited by the test signal" [design 5.5].

Only the rule itself, equipment three times better than what it verifies (9.54 dB), is the standard's. The standings
built on it (the interval, the bound, the two "limited by" words, the test signal held to the same rule) are the
design's own rules. A harmonic is "limited by the analyzer" (limited_by_analyzer) by the same margin that verifies it,
judged on the margin itself, so the two never disagree; a margin printed beside the rule is never on the wrong side of
it (shown_margin).

Levels here are levels of the same thing in the same decibels, the larger the louder: a harmonic in dBc against the
analyzer's own harmonic in dBc, noise in dBV against the analyzer's noise in dBV. A dynamic range or an SNR (larger is
better) is turned into the level of its noise before it is judged.

Near the analyzer's own, harmonics add as vectors: the reading is the DAC's plus the analyzer's at an unknown phase,
so the DAC's lies between the difference and the sum of the two amplitudes. In the sentences a bound and an interval's
ends are rounded outward, as the reading's own cell rounds them ([design 11.2]; [design errata E20]). A "<" bound is never set at the
analyzer's figure alone: when the reading is no larger than the analyzer's own the bound is their sum.

A verified single harmonic, measured and judged against the analyzer's own harmonic of the same order, is still
uncertain by decibels while what adds to it as a vector (the analyzer's harmonic, and the test signal's own line or its
bound where there is one) totals more than a tenth of it in amplitude (VECTOR_RANGE_DB, 20 dB, for one line). It stays
"verified", and beside it the range the DAC's own lies in (the interval's arithmetic, its ends rounded outward in the
words) is given, in its sentence and as the reading's vector_range, never as its interval (the program's own rule
[design 11.2]). Only a producer that asks for it (ranged=True: a single harmonic with an analyzer's figure measured at
its level, not held from another tone) gets it; a sum of bands, sidebands or noise judged as a harmonic does not, and
its standing is as before. Where what adds totals a tenth of the reading or less, the DAC's own lies within about
1 dB of the reading and nothing is added; where the analyzer's own harmonic is not known, nothing can be.

Noise adds as powers, so within the three-times margin the reading itself bounds the DAC's: its noise is below the
reading, its dynamic range or SNR above it ([design 2.2]: above the verified figure, a figure is a bound). A residual
that holds harmonics as well (THD+N [AES17 6.3.1]) is not noise alone: the analyzer's own harmonics add to the DAC's as
vectors and may cancel them, so its bound is the reading and the analyzer's harmonics summed as amplitudes
(coherent_db), as for a harmonic [design 11.2].

A coherent part of the analyzer's own that is not characterised (a harmonic in band with no loopback figure, or one
held from a quieter tone) has no bound, and it may cancel the DAC's as well: such a residual is never verified, and
within the margin it is "limited by the analyzer" with no bound on the DAC's (harmonics_known False) [design 11.2;
AES17 5.2.11, Table 2: the analyzer's accuracy in THD+N is its noise and distortion together].

The test signal's own figure within the three-times margin marks the reading "limited by the test signal" whatever
the analyzer's standing [design 5.5]; the analyzer's interval or bound still applies to the figure. A harmonic of the
test signal is a line, so it adds to the DAC's as a vector as the analyzer's does: the interval and the bound of a
harmonic take the reading, the analyzer's and the signal's own (signal_db, or signal_bound_db for a line of the
signal's known only as under its floor) summed and differenced as amplitudes [design 5.5, 11.2]."""
from __future__ import annotations

import dataclasses
import math
from typing import Any, Dict, Optional, Sequence, Tuple

from dac import text as T
from dac.model import Reading, Standing
from dac.thresholds import THREE_TIMES_DB, VECTOR_RANGE_DB

KINDS = ("harmonic", "noise")
NOT_KNOWN_WORDS = "The analyzer's own figure is not known here, so this figure is not judged against it."


def _amp(db: float) -> float:
    return 10.0 ** (float(db) / 20.0)


def _db(a: float) -> float:
    return 20.0 * math.log10(a) if a > 0 else -math.inf


def interval(reading_db: float, own_db: float, *others: float, under: Sequence[bool] = ()) -> Tuple[float, float]:
    """(lo, hi) in the reading's decibels: the truth lies between the difference and the sum of the reading and the
    analyzer's own, as amplitudes. lo is -inf when the two are equal (the DAC's may cancel the analyzer's exactly).
    At a three-times margin the DAC's own lies 3.52 dB under to 2.50 dB over the reading [design 11.2, Appendix B].

    others: more lines that add to the DAC's as vectors (the test signal's own harmonic [design 5.5]): hi is the sum of
    every amplitude, lo the largest less the rest (-inf when the largest is no more than the rest).

    under: for each term in order (the reading, the analyzer's own, then others), True where it is known only as under
    a limit (a floor; a line not seen over its floor): its amplitude lies anywhere from nought to that limit. Terms in
    [l, u] at unknown phases sum to between max(0, l_i less every other u) at the largest and the sum of every u, so
    such a term adds its limit to hi and takes it off lo, and never raises lo itself (the program's own arithmetic,
    [design 5.5, 11.2])."""
    amps = [_amp(reading_db), _amp(own_db)] + [_amp(x) for x in others]
    up = tuple(bool(u) for u in under) + (False,) * (len(amps) - len(tuple(under)))
    total = sum(amps)
    lo = max([2.0 * a - total for a, u in zip(amps, up) if not u] + [0.0])
    return _db(lo), _db(total)


def between(lo: float, hi: float, unit: str = "dB") -> str:
    """An interval's words, its ends rounded outward: "lies between lo and hi", or "is below hi and may be nought" when
    nothing keeps it from nought (lo -inf)."""
    if not math.isfinite(lo):
        return f"is below {T.num(hi, unit, toward=T.UP)} and may be nought"
    return f"lies between {T.num(lo, unit, toward=T.DOWN)} and {T.num(hi, unit, toward=T.UP)}"


def shown_margin(margin: float, rules: Sequence[float] = (THREE_TIMES_DB,)) -> str:
    """A margin as the sentences print it (T.db, three figures), never on the wrong side of a rule judged on the margin
    itself: a margin short of a rule that would print at or over the rule as printed is printed one step under it
    (9.541 dB, short of the three-times rule, as 9.53 dB, never 9.54); a margin at or over a rule never prints under it,
    the rule as printed being rounded to the nearest (9.5424 dB as 9.54). As app.baseline.shown_margin does it to a
    tenth. The rules are judged on the margin, never on this."""
    v = float(margin)
    for rule in rules:
        at = T.round_sig(rule, 3)
        if 0 < v < rule and T.round_sig(v, 3) >= at:
            return T.db(at - 10.0 ** (math.floor(math.log10(abs(at))) - 2))
    return T.db(v)


def _near(margin: float, what: str, beyond: str, only: str = "Only") -> Tuple[str, str]:
    """(lead, tail) of a sentence for a figure less than THREE_TIMES_DB clear of `what`: "Only 4.2 dB clear of" it,
    "less than the three-times margin", while the margin is above nought as printed; "Level with" it at nought; else
    "0.3 dB below" it (`beyond`: the side of `what` the figure lies on when the margin is below nought), tails "with
    none of the three-times margin". The program's own wording [design 11.2]."""
    tail = f"with none of the three-times margin of {T.db(THREE_TIMES_DB)}"
    if float(T.sig(abs(margin), 3, step=T.step_for("dB"))) == 0:
        return f"{'Level' if only[0].isupper() else 'level'} with {what}", tail
    if margin > 0:
        return (f"{only} {shown_margin(margin)} clear of {what}",
                f"less than the three-times margin of {T.db(THREE_TIMES_DB)}")
    return f"{T.db(-margin)} {beyond} {what}", tail


def _against_analyzer(reading_db: float, own_db: Optional[float], kind: str, larger_is_better: bool,
                      coherent_db: Optional[float] = None, harmonics_known: bool = True,
                      lines: Tuple[float, ...] = ()) -> Standing:
    """The reading's standing against the analyzer's own figure alone. coherent_db (noise): the share of own_db that is the
    analyzer's harmonics, in the reading's terms (for a dynamic range: the one those harmonics alone would leave); None
    when it has none. harmonics_known False (noise): own_db leaves out a harmonic of the analyzer's in band that is
    not characterised, so it is no limit on the analyzer's own: never verified, and no bound within the margin.
    lines (a harmonic): the test signal's own lines, which add as vectors too and are in the interval and bound."""
    if own_db is None:
        return Standing("not judged", None, None, NOT_KNOWN_WORDS)
    own_db = float(own_db)
    margin = own_db - reading_db if larger_is_better else reading_db - own_db
    partial = kind == "noise" and not harmonics_known
    if partial and margin >= THREE_TIMES_DB:
        return Standing("not judged", None, own_db,
                        f"The analyzer's noise and the harmonics of its own that are characterised "
                        f"{'leave' if larger_is_better else 'come to'} {T.db(own_db)}, but not every harmonic of its own in the band is characterised here, so its "
                        f"own figure is not known and the three-times margin is not shown.")
    if margin >= THREE_TIMES_DB:
        return Standing("verified", margin, own_db,
                        f"{shown_margin(margin)} clear of the analyzer's own, {T.db(own_db)}: verified by the "
                        f"three-times rule.")
    beyond = "above" if larger_is_better else "below"
    if partial:
        lead, tail = _near(margin, "the analyzer's noise and the harmonics of its own that are characterised", beyond)
        return Standing("limited by the analyzer", margin, own_db,
                        f"{lead}, {T.db(own_db)}, {tail}: not every harmonic of the analyzer's own in the band is "
                        f"characterised, and those add to the DAC's as vectors and may cancel them, so no bound on the "
                        f"DAC's is given.")
    if kind == "noise":
        # Noise adds as powers, so the analyzer's can only have raised the reading: the DAC's noise is below it, and a
        # dynamic range or SNR above it. A bound at the reading, never at the analyzer's figure.
        which = "above" if larger_is_better else "below"
        lead, tail = _near(margin, "the analyzer's own", beyond)
        if coherent_db is not None and larger_is_better:
            return Standing("limited by the analyzer", margin, own_db,
                            f"{lead}, {T.db(own_db)}, {tail}: the analyzer's noise and harmonics are part of this figure, "
                            f"and its harmonics add to the DAC's as vectors and may cancel them, so the DAC's is above "
                            f"{T.num(_with_coherent(reading_db, coherent_db, True), 'dB', toward=T.DOWN)}, the two summed "
                            f"as amplitudes.")
        if coherent_db is not None:
            hi = _with_coherent(reading_db, coherent_db, False)
            return Standing("limited by the analyzer", margin, own_db,
                            f"{lead}, {T.db(own_db)}, {tail}: the analyzer's noise and harmonics are "
                            f"part of this figure, and its harmonics, {T.db(coherent_db)}, add to the DAC's as "
                            f"vectors and may cancel them, so the DAC's is below {T.num(hi, 'dB', toward=T.UP)}, the "
                            f"two summed as amplitudes.")
        return Standing("limited by the analyzer", margin, own_db,
                        f"{lead}, {T.db(own_db)}, {tail}: the analyzer's noise is part of this figure, so the "
                        f"DAC's is {which} it.")
    lo, hi = interval(reading_db, own_db, *lines, under=_under(lines))
    sig = f" and the test signal's own line, {_line_words(lines)}," if lines else ""
    if margin > 0:
        return Standing("interval", margin, own_db,
                        f"Only {shown_margin(margin)} over the analyzer's own, {T.db(own_db)}: as vectors with "
                        f"it{sig} the DAC's figure {between(lo, hi)}.")
    return Standing("bound", margin, own_db,
                    f"No larger than the analyzer's own, {T.db(own_db)}: as vectors with it{sig} the DAC's figure is "
                    f"below {T.num(hi, 'dB', toward=T.UP)}, the sum of them all, and may be as large as the "
                    f"analyzer's." if lines else
                    f"No larger than the analyzer's own, {T.db(own_db)}: the DAC's figure is below "
                    f"{T.num(hi, 'dB', toward=T.UP)}, the sum of the two, and may be as large as the analyzer's.")


def _with_coherent(reading_db: float, coherent_db: float, larger_is_better: bool) -> float:
    """The bound on the DAC's noise figure where the analyzer's harmonics (coherent_db) may have cancelled part of it: the
    two summed as amplitudes, a dynamic range taken as what is under it."""
    s = -1.0 if larger_is_better else 1.0
    return s * _db(_amp(s * float(reading_db)) + _amp(s * float(coherent_db)))


def _check(kind: str, larger_is_better: bool, ranged: bool = False) -> None:
    if kind not in KINDS:
        raise ValueError(f"kind is one of {KINDS}, not {kind!r}")
    if larger_is_better and kind != "noise":
        raise ValueError("only a noise figure (a dynamic range or an SNR) is larger-is-better")
    if ranged and kind != "harmonic":
        raise ValueError("only a single harmonic is given the range its own lies in")


class _Lines(tuple):
    """The test signal's own lines, in the reading's decibels, with whether each is known only as under its floor."""
    under: Tuple[bool, ...] = ()


def _signal_lines(kind: str, signal_db: Optional[float], signal_bound_db: Optional[float]) -> "_Lines":
    """The test signal's own lines that add to a harmonic's as vectors [design 5.5, 11.2]; none for noise."""
    got = [] if kind != "harmonic" else [(float(x), u) for x, u in ((signal_db, False), (signal_bound_db, True))
                                          if x is not None and math.isfinite(float(x))]
    out = _Lines(x for x, _ in got)
    out.under = tuple(u for _, u in got)
    return out


def _line_words(lines: Tuple[float, ...]) -> str:
    under = getattr(lines, "under", ()) or (False,) * len(lines)
    return ", ".join(("under " + T.num(x, "dB", toward=T.UP)) if u else T.db(x) for x, u in zip(lines, under))


def _under(lines: Tuple[float, ...]) -> Tuple[bool, ...]:
    """interval()'s under for the reading, the analyzer's own and the test signal's lines: only those lines may be
    known as under a limit here."""
    return (False, False) + tuple(getattr(lines, "under", ()) or (False,) * len(lines))


def _ranged(st: Standing, reading_db: float, lines: Tuple[float, ...], ranged: bool) -> bool:
    """Whether a verified harmonic is given the range the DAC's own lies in: its producer asked for it (ranged), and
    what adds to it as a vector (the analyzer's harmonic and the test signal's own lines, a line known only as under a
    limit at that limit) totals more than a tenth of the reading in amplitude: for one line, less than VECTOR_RANGE_DB
    under it, judged on the margin itself."""
    if not ranged or st.word != "verified" or st.own_db is None or st.margin_db is None:
        return False
    if not lines:
        return st.margin_db < VECTOR_RANGE_DB
    return reading_db - _db(_amp(st.own_db) + sum(_amp(x) for x in lines)) < VECTOR_RANGE_DB


def range_clause(lo: float, hi: float) -> str:
    """The end of a ranged sentence, where the DAC's own lies: ", so the DAC's own lies between lo and hi" (ends
    rounded outward). A headline that prints the ends in its cell leaves this out (app.dacviews.headline)."""
    return f", so the DAC's own {between(lo, hi)}"


def _ranged_text(st: Standing, reading_db: float, lines: Tuple[float, ...]) -> str:
    """A verified harmonic's sentence with the range beside it: verified by the rule, but what adds to it at a phase
    nobody knows (the analyzer's harmonic, and the test signal's own line where it is one of them), and where the
    DAC's own therefore lies."""
    lo, hi = interval(reading_db, float(st.own_db), *lines, under=_under(lines))
    adds = (f"a harmonic of the analyzer's and the test signal's own line, {_line_words(lines)}, add to it at phases "
            f"nobody knows" if lines else "a harmonic of the analyzer's adds to it at a phase nobody knows")
    rules = (THREE_TIMES_DB,) if lines else (THREE_TIMES_DB, VECTOR_RANGE_DB)
    return (f"{shown_margin(st.margin_db, rules)} clear of the analyzer's own, {T.db(float(st.own_db))}: verified by "
            f"the three-times rule, but {adds}{range_clause(lo, hi)}.")


def _with_signal_words(reading_db: float, own_db: float, lines: Tuple[float, ...]) -> str:
    lo, hi = interval(reading_db, own_db, *lines, under=_under(lines))
    return (f"The test signal's own line, {_line_words(lines)}, adds to the DAC's as a vector too: with the "
            f"analyzer's, the DAC's figure {between(lo, hi)}.")


def standing(reading_db: Optional[float], own_db: Optional[float], signal_db: Optional[float] = None, *,
             kind: str = "harmonic", larger_is_better: bool = False,
             coherent_db: Optional[float] = None, harmonics_known: bool = True,
             signal_bound_db: Optional[float] = None, ranged: bool = False) -> Standing:
    """The standing of a reading against the analyzer's own figure (own_db) and the test signal's own (signal_db).

    - "limited by the test signal": the signal's own figure is within the three-times margin (9.54 dB) of the reading
      [design 5.5], whatever the analyzer's standing; the sentence gives the analyzer's standing as well;
    - "not judged": the analyzer's own figure is not known (own_db None) or there is no reading;
    - "verified": the reading stands THREE_TIMES_DB or more clear of the analyzer's own [AES17 5.2.11];
    - nearer, for a harmonic (kind "harmonic", vectors): "interval" while the reading is over the analyzer's own,
      "bound" (below the sum of the two) when it is not;
    - nearer, for noise (kind "noise", powers): "limited by the analyzer", and the figure is a bound (judged()).

    larger_is_better (noise only): the reading is a dynamic range or an SNR, and own_db and signal_db are the
    analyzer's and the signal's own in the same terms (the analyzer's own dynamic range is dr_limits()'s equal_db).
    coherent_db (noise): the analyzer's harmonics within own_db, which add as vectors, in the same terms as own_db.
    harmonics_known (noise): False when a harmonic of the analyzer's in band is not characterised.
    signal_bound_db (a harmonic): the signal's own line known only as under its floor; it widens the interval.
    ranged (a single measured harmonic whose analyzer's figure was measured at its level): a verified one near what
    adds to it says the range the DAC's own lies in (_ranged); without it the standing is as it always was."""
    _check(kind, larger_is_better, ranged)
    if reading_db is None or not math.isfinite(float(reading_db)):
        return Standing("not judged", None, own_db, "There is no figure to judge.")
    reading_db = float(reading_db)
    lines = _signal_lines(kind, signal_db, signal_bound_db)
    st = _against_analyzer(reading_db, own_db, kind, larger_is_better, coherent_db, harmonics_known, lines)
    if signal_db is None and kind == "harmonic" and lines and lines.under[-1]:
        # [design 5.5]: a line of the signal's known only as under a limit within the three-times margin is not
        # shown three times clear of the reading: the figure may be the signal's
        bound = lines[-1]
        sig_margin = reading_db - bound
        if sig_margin < THREE_TIMES_DB:
            text = (f"The test signal's own line is known here only as under {T.num(bound, 'dB', toward=T.UP)}, "
                    f"not the three-times margin of {T.db(THREE_TIMES_DB)} under this one: the figure may be the "
                    f"signal's. Against the analyzer ({st.word}): {st.text}")
            if own_db is not None and st.word not in ("interval", "bound", "not judged"):
                text += f" {_with_signal_words(reading_db, float(own_db), lines)}"
            return Standing("limited by the test signal", sig_margin, bound, text)
    if signal_db is not None:
        signal_db = float(signal_db)
        sig_margin = signal_db - reading_db if larger_is_better else reading_db - signal_db
        if sig_margin < THREE_TIMES_DB:
            # the signal's own past the reading toward the worse figure: above a level, below a dynamic range
            lead, tail = _near(sig_margin, "this one", "below" if larger_is_better else "above", only="only")
            text = (f"The test signal's own figure, {T.db(signal_db)}, is {lead}, {tail}: the figure may be the "
                    f"signal's. Against the analyzer ({st.word}): {st.text}")
            if lines and own_db is not None and st.word not in ("interval", "bound", "not judged"):
                text += f" {_with_signal_words(reading_db, float(own_db), lines)}"
            return Standing("limited by the test signal", sig_margin, signal_db, text)
    if _ranged(st, reading_db, lines, ranged):
        return dataclasses.replace(st, text=_ranged_text(st, reading_db, lines))
    return st


def judged(reading: Reading, own_db: Optional[float], signal_db: Optional[float] = None, *,
           kind: str = "harmonic", larger_is_better: bool = False,
           coherent_db: Optional[float] = None, harmonics_known: bool = True,
           signal_bound_db: Optional[float] = None, ranged: bool = False) -> Reading:
    """The reading with its standing, and with what the analyzer's own figure makes of it: an interval (a harmonic
    near it), a "<" bound at the sum (a harmonic no larger than it), or a bound at the reading (noise within the
    three-times margin: "<" on a level, ">" on a dynamic range or SNR; for one holding the analyzer's harmonics,
    coherent_db, at the reading and those harmonics summed as amplitudes; none when harmonics_known is False, a
    harmonic of the analyzer's in band not being characterised). The analyzer's interval or bound is applied also when
    the standing is "limited by the test signal". For a harmonic the signal's own line (signal_db, signal_bound_db)
    adds as a vector too: it is in the interval and the bound, and gives an interval wherever the signal limits the
    reading [design 5.5, 11.2]. A reading no larger than the analyzer's own, standing "a bound", keeps the upper end of
    its interval and no lower end. ranged: as standing()'s; the range is the reading's vector_range. A dash stays a
    dash."""
    _check(kind, larger_is_better, ranged)
    if reading.is_dash:
        return reading
    st = standing(reading.value, own_db, signal_db, kind=kind, larger_is_better=larger_is_better,
                  coherent_db=coherent_db, harmonics_known=harmonics_known, signal_bound_db=signal_bound_db,
                  ranged=ranged)
    lines = _signal_lines(kind, signal_db, signal_bound_db)
    own = _against_analyzer(float(reading.value), own_db, kind, larger_is_better, coherent_db, harmonics_known, lines)
    if own.word == "interval" or (lines and own_db is not None and st.word == "limited by the test signal"
                                  and own.word != "bound"):
        return dataclasses.replace(reading, standing=st, interval=interval(reading.value, own_db, *lines,
                                                                           under=_under(lines)))
    if own.word == "bound":
        # under "a bound" no lower end: the DAC's may be as large as the analyzer's, or nothing at all, and a lower end
        # stored or exported beside it would say a harmonic the program can't know the DAC has. Where the test signal
        # limits the reading its interval is said as before, both ends
        lo, hi = interval(reading.value, own_db, *lines, under=_under(lines))
        return dataclasses.replace(reading, standing=st, value=hi, bound="<",
                                   interval=(-math.inf if st.word == "bound" else lo, hi))
    if own.word == "limited by the analyzer" and not (kind == "noise" and not harmonics_known):
        at = reading.value if coherent_db is None else _with_coherent(reading.value, coherent_db, larger_is_better)
        return dataclasses.replace(reading, standing=st, value=at, bound=">" if larger_is_better else "<")
    if _ranged(st, float(reading.value), lines, ranged):
        # a verified harmonic near the analyzer's own: the range the DAC's own lies in, beside the figure, never as
        # its interval (the standing stays "verified") [design 11.2]
        return dataclasses.replace(reading, standing=st, vector_range=interval(reading.value, own_db, *lines,
                                                                               under=_under(lines)))
    return dataclasses.replace(reading, standing=st)


def dr_limits(full_scale_v: float, noise_dbv: float) -> Tuple[float, float]:
    """(equal_db, verified_db) for a DAC of full_scale_v (volts RMS of a full-scale sine) read where the analyzer's
    own noise is noise_dbv: the dynamic range at which the DAC's noise equals the analyzer's, and the highest the
    three-times rule verifies [design 2.2; AES17 5.2.11]. Above verified_db a dynamic range is a bound."""
    if not full_scale_v > 0:
        raise ValueError("the full-scale output must be above 0 V")
    equal = 20.0 * math.log10(float(full_scale_v)) - float(noise_dbv)
    return equal, equal - THREE_TIMES_DB


def limited_by_analyzer(harm_dbc: float, diff_dbc: Optional[float], loopback_dbc: Optional[float]) -> bool:
    """[design 7.2 item 4]: a harmonic is limited by the analyzer when it stands less than the three-times margin
    (THREE_TIMES_DB [AES17 5.2.11]) over the larger of the difference between ranges and the analyzer in loopback: the
    margin that verifies it, compared as standing() compares it (the margin itself, unrounded), so a harmonic verified
    against the loopback is never also limited by it. With neither known it is not marked (its standing says "not
    judged")."""
    known = [float(v) for v in (diff_dbc, loopback_dbc) if v is not None and math.isfinite(float(v))]
    if not known:
        return False
    return float(harm_dbc) - max(known) < THREE_TIMES_DB


# --- a standing in words beside its figure ---------------------------------------------------------------------------

STANDING_WORDS = {"verified": "verified", "bound": "a bound", "limited by the analyzer": "limited by the analyzer",
                  "limited by the test signal": "limited by the test signal", "not judged": "not judged"}


def _finite(v: Any) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _ends_words(lo: Optional[float], hi: float, unit: str) -> str:
    """Two ends in the cell's words, each rounded outward [design errata E20], the unit once at the end: "between −104
    and −97.5 dBc"; with nothing keeping it from nought, "at most −97.5 dBc, perhaps nothing"."""
    return (f"between {T.sig(lo, step=T.step_for(unit), toward=T.DOWN)} and {T.num(hi, unit, toward=T.UP)}"
            if lo is not None else f"at most {T.num(hi, unit, toward=T.UP)}, perhaps nothing")


def standing_words(r: Dict[str, Any]) -> Optional[str]:
    """A reading's standing in words beside its figure, from the reading as JSON: "verified", "a bound", "between −117
    and −106 dBc" (an interval), "verified; between −104 and −97.5 dBc" (a verified harmonic with the range its own
    lies in, vectorRange), "limited by the test signal; between …". The one formatter for the record, the report,
    the page and the checks' evidence; the window's tiles say the same (tiles.js QA.dacStanding). Not under "a bound":
    a reading no larger than the analyzer's own is only known to be under the sum of the two, and a lower end printed
    there would say the device has a harmonic the program cannot know it has. None when there is no standing."""
    st = r.get("standing") or {}
    word = st.get("word")
    if not word:
        return None
    unit = str(r.get("unit") or "")
    iv = r.get("interval")
    between = None
    if iv and word in ("interval", "limited by the test signal"):
        # the interval said whatever the bound beside it: a reading can carry both, and each is a claim of its own
        # [design 11.2]: the truth lies between the difference and the sum of the reading and the analyzer's own; with
        # the two equal the difference may be nothing at all
        lo = _finite(iv[0]) if iv[0] is not None else None
        hi = _finite(iv[1]) if len(iv) > 1 and iv[1] is not None else None
        if hi is not None:
            between = _ends_words(lo, hi, unit)
        elif lo is not None:
            between = f"at least {T.num(lo, unit, toward=T.DOWN)}"
    vr = r.get("vectorRange")
    if word == "verified" and vr and len(vr) > 1 and _finite(vr[1]) is not None:
        # a verified harmonic near what adds to it: the range the DAC's own lies in, beside the word
        between = _ends_words(_finite(vr[0]) if vr[0] is not None else None, _finite(vr[1]), unit)
    if word == "interval":
        return between or "an interval"
    words = STANDING_WORDS.get(word, word)
    return f"{words}; {between}" if between else words
