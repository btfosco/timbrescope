"""Limits beyond a measurement's own: on any reading, and a curve a response must stay within.

A measurement has one limit of its own (THD+N at most, flat within, and so on: settings.limits, engine.verdict). Two
more kinds are kept beside the settings, per project:

Rules. A rule names a measurement, one of its readings by the name the readings table gives it ("Gain", "Output at 1 %
THD+N", "|Z| at 1 kHz"), the channels it holds for, and a least value, a most value or both, in the reading's own unit.
A margin can be given: a reading that passes, but by less than the margin, is marginal.

Curves. For the frequency response, a list of [Hz, lowest dB, highest dB] the response (against its gain at the
reference frequency) must stay between, joined by straight lines on a logarithmic frequency scale: an equalisation's
tolerance, a filter's mask. For the frequency sweep, the same with the highest alone: THD+N at most, frequency by
frequency. Either side of a point may be left open (null).

grade() gives the whole verdict: the measurement's own, with the rules and the curve that apply to it, and one pass or
fail for all of them.

A response's curve is a tolerance in dB about the reference (0 dB, the gain at the reference frequency): +0.5 / −0.5,
or one-sided, +0 / −1. How much of it the response uses is measured point by point. Where the band is plainly about the
reference (centred on it, closed at it on one side, or open on one side), toward the side the reading lies on, from the
reference: −0.6 dB under a +0 / −1 dB curve is 60 % used, and a reading at the reference itself uses none of it,
whichever side is closed. Where the band holds the reference off-centre with both lines away from it (+0.5 / −3 dB as a
specification states it, or ±0.5 dB about a good unit's own response, as "From this run" makes one), the curve doesn't
say whether its nominal is the reference or the band's centre, and the two give the same reading different shares: the
smaller is taken, so a pass reads marginal there only when it is close to a line either way. A side narrower than
TOLERANCE_FLOOR from the reference has no marginal band (a share of it would be the analyzer's own flatness): a
reading there is never marginal. The report grades a pass with more than three quarters used as marginal.
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional

import numpy as np

from . import engine as E
from . import lost as LO
from . import settings as ST
from . import terms as TM
from .compare import _parse
from . import readings as RD
from . import words as W


def channel_words(m: str, ch: str, generic: bool, reading: str = "") -> str:
    """What a limit on a channel judges, in words: on a crosstalk reading, a direction. The analyzer's own sweep's row puts
    L→R under L (driven L); a DAC's crosstalk reading is the channel that heard it, so its L is R→L (heard on L). Any
    other reading (a THD+N at full level, on the same run): Left and Right."""
    way = "→" in reading or reading.startswith(("Crosstalk", "In a third octave", "At the tone", "⅓-octave crosstalk", "Selective crosstalk"))
    if m != "xtalk" or ch not in ("L", "R") or not way:
        return {"L": "Left", "R": "Right"}.get(ch, "Both")
    if generic:
        return "R→L (heard on L)" if ch == "L" else "L→R (heard on R)"
    return "L→R (driven L)" if ch == "L" else "R→L (driven R)"
from .readings import readings_rows

CURVED = ("fr", "tvf")
MAX_RULES = 60
MAX_POINTS = 400
CHANNELS = ("LR", "L", "R")
TOLERANCE_FLOOR = 0.2           # dB: a tolerance tighter than this has no marginal band (it would sit inside the analyzer's flatness)
NOMINAL_EPS = 0.01              # dB: a curve's line this near the reference is at it, and a band whose lines are this near
                                # mirroring each other is centred on it (points are typed, or made, to hundredths of a dB)


class LimitError(ValueError):
    pass


def _num(v, what: str, allow_none: bool = True) -> Optional[float]:
    if v is None or v == "":
        if allow_none:
            return None
        raise LimitError(f"{what}: a number.")
    try:
        x = float(str(v).replace("−", "-")) if not isinstance(v, bool) else float("nan")
    except (TypeError, ValueError):
        x = float("nan")
    if not math.isfinite(x):
        raise LimitError(f"{what}: {v!r} isn't a number.")
    return x


def check_rules(rules, kept=None) -> List[dict]:
    """The rules, checked: [{meas, reading, channel, min, max, margin}]."""
    if not isinstance(rules, list) or len(rules) > MAX_RULES:
        raise LimitError(f"A list of at most {MAX_RULES} limits.")
    out = []
    for i, r in enumerate(rules):
        where = f"Limit {i + 1}"
        if not isinstance(r, dict):
            raise LimitError(f"{where}: {{meas, reading, channel?, min?, max?, margin?}}.")
        m = r.get("meas")
        if m not in ST.MEASUREMENTS:
            raise LimitError(f"{where}: no measurement {m!r}.")
        reading = str(r.get("reading") or "").strip()
        if not reading or len(reading) > 120:
            raise LimitError(f"{where}: which reading (its name in the readings table).")
        # (a NEW rule on a person's typed words is refused; one already stored, in a project, a preset, a setup or a
        # sequence (`kept`: those, or every rule where None), is kept as it is and graded "not read")
        if TM.typed_row(reading) and kept is not None and not any(
                isinstance(k, dict) and k.get("meas") == m and str(k.get("reading") or "").strip() == reading for k in kept):
            raise LimitError(f"{where} ({reading}): your own words, not a figure: no limit reads them.")
        ch = r.get("channel") or "LR"
        ch = {"both": "LR", "Both": "LR"}.get(ch, ch)
        if ch not in CHANNELS:
            raise LimitError(f"{where}: channel is LR, L or R.")
        lo, hi = _num(r.get("min"), f"{where}, at least"), _num(r.get("max"), f"{where}, at most")
        if lo is None and hi is None:
            raise LimitError(f"{where} ({reading}): at least, at most, or both.")
        if lo is not None and hi is not None and lo > hi:
            raise LimitError(f"{where} ({reading}): at least {lo:g} is above at most {hi:g}.")
        margin = _num(r.get("margin"), f"{where}, margin") or 0.0
        if margin < 0:
            raise LimitError(f"{where}: the margin can't be negative.")
        rule = {"meas": m, "reading": reading, "channel": ch, "min": lo, "max": hi, "margin": margin}
        rule.update(_place(r, where, reading))
        out.append(rule)
    return out


MAX_UNDER = 4                   # rows a sub-row can sit under (the readings tables nest two deep at most)


def _place(r: dict, where: str, reading: str) -> dict:
    """A rule's place beyond its row's name (since 0.31.0), checked: `under`, the names of the rows a sub-row sits under,
    outermost first; `nth`, which of the rows of its name (under the same rows) it is, counted from 0, where a result
    shows that name more than once. Both left out: the row of that name at the top level, the last where several are
    (as every rule kept before them reads)."""
    out: dict = {}
    under = r.get("under")
    if under is not None and under != []:
        if not isinstance(under, list) or len(under) > MAX_UNDER or not all(
                isinstance(u, str) and u.strip() and len(u.strip()) <= 120 for u in under):
            raise LimitError(f"{where} ({reading}): under is a list of the rows' names it sits under.")
        out["under"] = [u.strip() for u in under]
    nth = r.get("nth")
    if nth is not None:
        if isinstance(nth, bool) or not isinstance(nth, int) or not 0 <= nth < 1000:
            raise LimitError(f"{where} ({reading}): nth is which of the rows of that name, from 0.")
        out["nth"] = nth
    return out


def row_addresses(rows: List[list]) -> List[Optional[dict]]:
    """Where a limit rule finds each row of a readings table: {reading, under?, nth?} (the members a rule holds for it,
    _place), or None for a row no limit reads (an empty name, a person's typed words). A sub-row is named without the
    spaces it is indented by, and `under` names the rows above it; `nth` is given only where the same name stands more
    than once under the same rows."""
    keys, stack = [], []
    for row in rows:
        label = str(row[0]) if row else ""
        depth = len(label) - len(label.lstrip(" "))
        while stack and stack[-1][0] >= depth:
            stack.pop()
        keys.append((tuple(s[1] for s in stack), label.strip()))
        stack.append((depth, label.strip()))
    seen: Dict[tuple, int] = {}
    count: Dict[tuple, int] = {}
    for k in keys:
        count[k] = count.get(k, 0) + 1
    out: List[Optional[dict]] = []
    for under, name in keys:
        k = (under, name)
        n = seen.get(k, 0)
        seen[k] = n + 1
        if not name or TM.typed_row(name):
            out.append(None)
            continue
        a: dict = {"reading": name}
        if under:
            a["under"] = list(under)
        if count[k] > 1:
            a["nth"] = n
        out.append(a)
    return out


def offered_places(m: str, results: dict, shown: Optional[List[list]] = None) -> List[Optional[dict]]:
    """The places a limit can be put on, as the grading finds rows (one function for both, 0.31.0): row_addresses of the
    rows grading reads (readings_rows_raw, never with the page's display settings), a place beyond the name (under,
    nth) only where the row holds a raw value (a placed rule judges that value, never a rounded figure), and a row only
    where grading reads a number from it (Polarity's words: none; a rule kept on such a row is shown and judged as
    before). `shown`: the
    rows as the window shows them (with its units and external gain): a place for each, None for a row grading never
    finds ("RMS level · in V") or one with no raw value behind it."""
    rows, _raw, raw_rows, least = RD.readings_rows_raw(m, results)

    def figure(i: int, row: list) -> bool:              # (grading reads a number here: a raw value, a figure, a bound)
        if any((i, c) in raw_rows or (row[0], c) in least for c in "LR"):
            return True
        return any(_parse(str(x).strip().lstrip("<>≤≥ "))[0] is not None for x in row[1:3])
    good = [a for i, a in enumerate(row_addresses(rows))
            if a and figure(i, rows[i]) and (not placed(a) or any((i, c) in raw_rows for c in "LR"))]
    return [a if a in good else None for a in row_addresses(shown if shown is not None else rows)]


def place_text(rule: dict, name: Optional[str] = None) -> str:
    """A rule's row in words, as the limits editor's list says it: the rows it sits under, then its name, and which of a
    repeated name it is ("Gain there · re rated output", "THD+N at 1 kHz · 2"): the table's own names joined. `name`:
    the row's name as said today, else the rule's."""
    head = [str(u) for u in (rule.get("under") or [])] + [str(name if name is not None else rule.get("reading") or "")]
    return " · ".join(head) + (f" · {rule['nth'] + 1}" if isinstance(rule.get("nth"), int) and not isinstance(rule.get("nth"), bool) else "")


def placed(rule: dict) -> bool:
    """Whether a rule names its row by more than its name (under, nth: since 0.31.0)."""
    return bool(rule.get("under")) or rule.get("nth") is not None


def rule_row(m: str, rows: List[list], rule: dict) -> Optional[int]:
    """The index of the row a rule with a place (placed) reads in a readings table, or None: the row of its name (today's,
    app.terms.rule_reading) under the rows it names, the nth of them, else the last."""
    addrs = row_addresses(rows)
    # (the rows above it as today's table names them: a rule saved under a parent's earlier name finds the same row)
    under = [TM.rule_reading(m, u) for u in (rule.get("under") or [])]
    names = {a["reading"] for a in addrs if a and (a.get("under") or []) == under}
    name = TM.rule_reading(m, rule.get("reading"), names)
    hits = [i for i, a in enumerate(addrs) if a and a["reading"] == name and (a.get("under") or []) == under]
    if not hits:
        return None
    if rule.get("nth") is None:
        return hits[-1]
    return next((i for i in hits if (addrs[i].get("nth") or 0) == rule["nth"]), None)


def same_rule(a: Any, b: Any) -> bool:
    """Whether two rules are the same rule as kept: measurement, reading, place, channels, least, most and margin, the
    numbers compared as numbers (an edit names the rule it changes by it)."""
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False

    def norm(r):
        def f(v):
            try:
                return None if v is None or v == "" else float(v)
            except (TypeError, ValueError):
                return ("text", str(v))
        return (r.get("meas"), str(r.get("reading") or "").strip(), {"both": "LR", "Both": "LR"}.get(r.get("channel") or "LR", r.get("channel")),
                f(r.get("min")), f(r.get("max")), f(r.get("margin")) or 0.0, list(r.get("under") or []), r.get("nth"))
    return norm(a) == norm(b)


def apply_edit(rules: List[dict], edit: Any) -> List[dict]:
    """The rules with one edit made to them, as the list stands now: {index?, was?, rule?}. `was` is the rule the edit
    was made against, as the editor last knew it; `rule` what it becomes (an explicit null: removed; left out with a
    `was`: LimitError). Two exactly equal rules are the same rule: an edit of one may be made to either. With neither `index`
    nor `was`, `rule` is added. The edit is made to the rule that matches `was`, at `index` where it still stands there,
    else wherever it stands now alone; where no rule is `was` any more (changed or removed meanwhile), LimitError: the
    edit is refused, never made to another rule nor lost without a word. The list given is not changed."""
    if not isinstance(edit, dict):
        raise LimitError("An edit is {index?, was?, rule?}.")
    out = [dict(r) for r in rules]
    was, new, i = edit.get("was"), edit.get("rule"), edit.get("index")
    if was is None and i is None:
        if not isinstance(new, dict):
            raise LimitError("An edit with no rule to change adds one: give the rule.")
        return out + [new]
    if not isinstance(was, dict):
        raise LimitError("An edit names the rule it changes as it was: give was.")
    if "rule" not in edit:                             # (only an explicit null removes: a rule left out is no removal)
        raise LimitError("An edit gives the rule as it becomes, or rule null to remove it.")
    if not isinstance(was.get("under", []), list) or (was.get("nth") is not None and (isinstance(was["nth"], bool) or not isinstance(was["nth"], int))):
        raise LimitError("was is the rule as you last read it: under a list of names, nth a whole number.")
    if not (isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(out) and same_rule(out[i], was)):
        hits = [k for k, r in enumerate(out) if same_rule(r, was)]
        if len(hits) != 1:
            name = str(was.get("reading") or "").strip() or "this result"
            raise LimitError(f"The limit on {name} was changed meanwhile: your edit was not made. It shows as it is now.")
        i = hits[0]
    if new is None:
        del out[i]
    elif isinstance(new, dict):
        out[i] = new
    else:
        raise LimitError("rule is the rule as it becomes, or null to remove it.")
    return out


def check_curve(m: str, curve) -> dict:
    """A limit curve, checked and sorted: {"name", "points": [[Hz, lowest, highest], ...]}."""
    if m not in CURVED:
        raise LimitError("A limit curve belongs to the frequency response (fr) or the frequency sweep (tvf).")
    if not isinstance(curve, dict) or not isinstance(curve.get("points"), list):
        raise LimitError("{name?, points: [[Hz, lowest, highest], ...]}.")
    pts = []
    for p in curve["points"]:
        if not isinstance(p, (list, tuple)) or len(p) not in (2, 3):
            raise LimitError("Each point is [Hz, lowest, highest] (or [Hz, highest]).")
        f = _num(p[0], "A point's frequency", allow_none=False)
        lo, hi = (None, _num(p[1], "highest")) if len(p) == 2 else (_num(p[1], "lowest"), _num(p[2], "highest"))
        if m == "tvf":
            lo = None
        if f <= 0:
            raise LimitError("A point's frequency is above 0 Hz.")
        if lo is None and hi is None:
            raise LimitError(f"The point at {f:g} Hz has neither a lowest nor a highest.")
        if lo is not None and hi is not None and lo > hi:
            raise LimitError(f"At {f:g} Hz the lowest ({lo:g}) is above the highest ({hi:g}).")
        pts.append([f, lo, hi])
    pts.sort(key=lambda p: p[0])
    if len(pts) < 2 or len(pts) > MAX_POINTS:
        raise LimitError(f"A limit curve needs 2 to {MAX_POINTS} points.")
    if any(b[0] == a[0] for a, b in zip(pts, pts[1:])):
        raise LimitError("Two points share a frequency.")
    return {"name": (str(curve.get("name") or "Limit curve").strip() or "Limit curve")[:60], "points": pts}


def parse_curve_text(text: str) -> List[list]:
    """Points from a text file: a line is Hz, lowest, highest (or Hz, highest), separated by spaces, tabs, commas or
    semicolons; a dash or nothing leaves a side open; lines starting # ; * and headings are skipped. A file written with
    decimal commas ("20;-0,5;0,5") is read as such (textnums); a line holding more than three numbers raises LimitError
    rather than be taken as other numbers, as does a line written with the other decimal mark (textnums.mixed). Double
    quotes round cells are taken out."""
    from . import textnums as TN
    why = TN.quoted_comma(text.splitlines())          # before the quotes go: a comma inside a quoted cell is no separator
    if why:
        raise LimitError(why)
    rows = [(n, TN.unquote(ln)) for n, ln in enumerate(text.splitlines(), 1)]
    rows = [(n, ln) for n, ln in rows if ln.strip() and ln.strip()[0] not in "#;*"]
    rows = [(n, ln) for n, ln in rows if TN.as_number(TN.fields(ln, False)[0]) is not None or TN.is_data(ln)]
    dc = TN.decimal_comma([ln for _, ln in rows])
    why = TN.mixed(rows, dc)
    if why:
        raise LimitError(why)
    pts = []
    for n, ln in rows:
        cells = TN.fields(ln, dc)
        f = TN.as_number(cells[0]) if cells else None
        if f is None:
            continue                                              # a heading
        k = 1 + sum(TN.as_number(c) is not None for c in cells[1:])
        if k > 3:
            raise LimitError(TN.too_many(n, k, "Hz, lowest and highest"))
        vals = [TN.as_number(c) for c in cells[1:3]]
        if len(vals) == 1:
            pts.append([f, vals[0]])
        elif len(vals) == 2:
            pts.append([f, vals[0], vals[1]])
    return pts


def curve_at(points: List[list], f: np.ndarray, side: int) -> np.ndarray:
    """The curve's lowest (side 1) or highest (side 2) at each frequency: straight lines on a log frequency scale between
    the points that have that side; NaN outside them."""
    have = [(p[0], p[side]) for p in points if p[side] is not None]
    out = np.full(len(f), np.nan)
    if len(have) == 1:
        out[np.isclose(f, have[0][0], rtol=1e-3)] = have[0][1]
    elif len(have) >= 2:
        x, y = np.log(np.array([h[0] for h in have])), np.array([h[1] for h in have])
        inside = (f >= have[0][0] * 0.999) & (f <= have[-1][0] * 1.001)
        out[inside] = np.interp(np.log(np.maximum(f[inside], 1e-9)), x, y)
    return out


def _about_reference(lo: float, hi: float) -> bool:
    """Whether a curve's band at a point (its lines holding the reference between them) is plainly a tolerance about the
    reference (0 dB): open on one side, closed at the reference on one side (+0 / −1), or centred on it (±0.5). A band
    off-centre with both lines away from the reference (+0.5 / −3, or [−0.9, +0.1] about a good unit's −0.4 dB) isn't:
    its nominal may be the reference or the band's centre."""
    return (math.isnan(lo) or math.isnan(hi) or abs(lo) <= NOMINAL_EPS or abs(hi) <= NOMINAL_EPS
            or abs(lo + hi) <= NOMINAL_EPS)


def _share_from_reference(y: float, below: float, above: float) -> Optional[float]:
    """The share of a tolerance about the reference a reading uses, toward the side it lies on (below, above: each
    side's width from the reference, inf where open): none at the reference itself or on an open side; None where that
    side is narrower than TOLERANCE_FLOOR (too tight to grade a share of: a closed side read past is outside, a fail)."""
    if y == 0:
        return 0.0 if max(below, above) >= TOLERANCE_FLOOR else None
    side = above if y > 0 else below
    if side < TOLERANCE_FLOOR:
        return None
    return 0.0 if math.isinf(side) else abs(y) / side


def tolerance_used(f: np.ndarray, y: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> tuple:
    """How much of a tolerance about the reference (0 dB) a response uses: (the largest share, the frequency there), or
    (None, None) where no point is measured. A point whose band is plainly about the reference (_about_reference) is
    measured from the reference toward the side the reading lies on (y / highest above it, y / lowest below it; an open
    side is no limit, none used; a reading at the reference uses none of either side, so a closed side, +0 dB, isn't
    100 % used by a flat response). A band that holds the reference off-centre is measured both from the reference and
    from its centre (the distance from the centre over the half-width), and the smaller share is taken: marginal there
    only when the reading is close to a line either way, never for a flat unit under +0.5 / −3 dB. A side narrower than
    TOLERANCE_FLOOR from the reference counts as none used there (it has no marginal band from the reference), so a
    reading on it is never marginal: a unit flatter than the good one a curve was made from, on the side where the good
    unit's response leaves less than 0.2 dB to the reference. Left out: a point outside the curve's span, one whose lines
    don't hold the reference (a filter's stopband, a tone control's lifted window: no tolerance about the reference
    there), a band about the reference narrower than TOLERANCE_FLOOR on the reading's side, and a reading that isn't a
    number."""
    best, at = None, None
    for fi, yi, l, h in zip(f, y, lo, hi):
        if not math.isfinite(yi) or (math.isnan(l) and math.isnan(h)):
            continue                                      # no reading there, or outside the curve's span
        if not ((math.isnan(l) or l <= NOMINAL_EPS) and (math.isnan(h) or h >= -NOMINAL_EPS)):
            continue                                      # its lines don't hold the reference
        below = math.inf if math.isnan(l) else max(0.0, -l)
        above = math.inf if math.isnan(h) else max(0.0, h)
        share = _share_from_reference(yi, below, above)
        if not _about_reference(l, h) and (h - l) / 2 >= TOLERANCE_FLOOR:
            # off-centre, both lines closed: the smaller of the two readings. A side too tight to grade from the
            # reference is never marginal from there (none used), so a flat unit under +0.05 / −1 dB isn't marginal
            centre = abs(yi - (h + l) / 2) / ((h - l) / 2)
            share = min(0.0 if share is None else share, centre)
        if share is not None and (best is None or share > best):
            best, at = share, fi
    return best, at


SPAN_STEP = 2 ** (1 / 6)        # a run's end within this ratio of a curve's end (or its own point spacing there) reaches it
SPAN_MOST = 2 ** (1 / 3)        # ... but never further than this, however coarse its points: a third of an octave (ISO 266's
                                # third-octave series). A two-point sweep at 200 Hz and 5 kHz counted as reaching 20 Hz and 20 kHz


def grade_curve(m: str, results: dict, curve: dict) -> Optional[dict]:
    """The curve held against the run: {"name", "pass", "channels": {c: {"pass", "by", "at", "points", "covered",
    "whole"}}, "from", "to", "whole"}; by: the least room left inside the curve in dB (negative: that far outside), at:
    where. None when no point of the run lies under the curve and no step set inside its span went ungraded. from, to: the curve's own ends; covered {from, to}: the
    first and last points of the run graded against it; whole: whether the run reaches both of the curve's ends
    (_reaches). A channel outside the curve anywhere it was graded fails; one inside it everywhere graded passes only
    when whole, else its pass is None (not read in full: the run never measured the rest of the curve). The curve's
    pass: False when a channel fails, else None when one isn't whole, else True. A response's curve (fr) also gives each channel `used`, the largest share of the tolerance about the
    reference it uses (tolerance_used), and `usedAt`, where; null where no point is measured as a tolerance. A stepped
    sweep is graded at its steps' set frequencies, and gives each channel and the curve `ungraded`: the set frequencies
    inside the curve's span with no THD+N figure there (a dash), not graded. A channel with such a step is not read in
    full (its pass None, as one that isn't whole: a pass would read as covering the step); one whose every step inside
    the span is a dash is listed all the same, with no figure (by, at, covered None, points 0), so the curve is never
    left out of the verdict as though it had not been set."""
    chans = {}
    played = results.get("channelsPlayed") or "LR"
    if m == "fr":
        gr = results.get("graph") or {}
        ref_hz = float(results.get("refHz") or 1000.0)
        series = {}
        # with the right input as the reference the device is L over R (the graph's rel series); R is the reference
        # itself, against the generator, and isn't held against the curve
        rel_ref = results.get("reference") == "Right input"
        for c in "LR":
            sr = (gr.get("rel") if c == "L" else None) if rel_ref else (gr.get(c) if c in played else None)
            if sr and sr.get("f"):
                f, g = np.asarray(sr["f"], dtype=float), np.asarray(sr["gain"], dtype=float)
                ref = E._interp(f, g, ref_hz)
                if ref is not None:
                    series[c] = (f, g - ref)
    else:
        steps = [st for st in (results.get("steps") or []) if st.get("f")]
        series = {}
        for c in "LR":
            # each step at its set frequency, the one the curve and the person name (the played one is the FFT bin
            # nearest it): the step set at 20 Hz played 17.6 Hz bin-centred, fell outside a curve from 20 Hz and went
            # ungraded, so the curve passed while that step was over it
            pts = [(_set_hz(st), st[c]["thdn"]) for st in steps if st.get(c) and st[c].get("thdn") is not None]
            if pts:
                series[c] = (np.array([p[0] for p in pts], dtype=float), np.array([p[1] for p in pts], dtype=float))
    c_from, c_to = curve["points"][0][0], curve["points"][-1][0]
    ungraded = {}
    if m != "fr":
        # a step set inside the curve's span with no THD+N figure there (a dash: too few bins up, or nothing read) is not
        # graded, and said so, so a pass is never read as covering it
        for c in E.graded_channels(m, results):
            ungraded[c] = sorted({_set_hz(st) for st in steps if (st.get(c) or {}).get("thdn") is None
                                  and c_from * 0.999 <= _set_hz(st) <= c_to * 1.001})
    for c, (f, y) in series.items():
        lo, hi = curve_at(curve["points"], f, 1), curve_at(curve["points"], f, 2)
        room = np.fmin(np.where(np.isnan(lo), np.inf, y - lo), np.where(np.isnan(hi), np.inf, hi - y))
        covered = np.isfinite(room)
        if not covered.any():
            continue
        k = int(np.argmin(np.where(covered, room, np.inf)))
        fc = f[covered]
        whole = _reaches(f[covered], c_from, True) and _reaches(f[covered], c_to, False)
        inside = bool(room[k] >= 0)
        read = whole and not ungraded.get(c)           # a step inside the span with no figure: not read in full
        chans[c] = {"pass": False if not inside else (True if read else None), "by": E.num(float(room[k]), 3),
                    "at": E.num(float(f[k]), 2), "points": int(covered.sum()), "whole": whole,
                    "covered": {"from": E.num(float(fc.min()), 4), "to": E.num(float(fc.max()), 4)}}
        if m == "fr":
            used, at = tolerance_used(f, y, lo, hi)
            chans[c]["used"] = None if used is None else E.num(float(used), 3)
            chans[c]["usedAt"] = None if at is None else E.num(float(at), 2)
        else:
            chans[c]["ungraded"] = [E.num(h, 4) for h in ungraded.get(c, [])]
    for c in "LR":
        if c not in chans and ungraded.get(c):
            # every step of this channel inside the span is a dash: nothing graded, and said so (not read in full), never
            # dropped, or the run read PASS on its own limit with the curve set and unread
            chans[c] = {"pass": None, "by": None, "at": None, "points": 0, "whole": False, "covered": None,
                        "ungraded": [E.num(h, 4) for h in ungraded[c]]}
    # (0.52.0, G2) a channel the run measured that has nothing to hold against the curve (no series, no reference, no step
    # with a figure on it at all): not judged, never a pass of the curve on the other channel alone
    missing = {}
    for c in E.graded_channels(m, results):
        if c in "LR" and c not in chans and (m == "fr" or not any(st.get(c) for st in steps)):
            missing[c] = f"The limit curve has no figure on {c}."
    if not chans and not missing:
        return None
    passes = [ch["pass"] for ch in chans.values()]
    out = {"name": curve["name"], "pass": False if False in passes else (None if None in passes else True), "channels": chans,
           "from": c_from, "to": c_to, "whole": bool(chans) and all(ch["whole"] for ch in chans.values())}
    if missing:
        out["unsure"] = missing
    if m != "fr":
        out["ungraded"] = sorted({h for ch in chans.values() for h in ch["ungraded"]})
    return out


def _set_hz(st: dict) -> float:
    """A stepped sweep's step at the frequency it was set to (a run kept without it: as played)."""
    v = st.get("set")
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else float(st["f"])


def _reaches(f: np.ndarray, end: float, low: bool) -> bool:
    """Whether a run's points graded against a curve (f) reach the curve's end (its first frequency when low, else its
    last): the outermost one at it, or short of it by no more than the run's own spacing there (the ratio between its
    two outermost points), at least SPAN_STEP and at most SPAN_MOST, so a swept response's last point short of the
    curve's end by less than its spacing, or a third-octave sweep's step a third of an octave in, reaches it, and a
    sweep of 200 Hz and 5 kHz alone reaches neither end of a curve from 20 Hz to 20 kHz. Only points graded count: one
    beyond the curve's end is not held to it."""
    fs = np.sort(np.asarray(f, dtype=float)[np.asarray(f, dtype=float) > 0])
    if not len(fs):
        return False
    edge, nxt = (fs[0], fs[min(1, len(fs) - 1)]) if low else (fs[-1], fs[max(-2, -len(fs))])
    step = min(SPAN_MOST, max(SPAN_STEP, max(edge, nxt) / min(edge, nxt))) * 1.001
    return bool(edge <= end * step) if low else bool(edge * step >= end)


def verdict_now(m: str, v: Optional[dict], results: Optional[dict] = None) -> Optional[dict]:
    """A verdict a run kept, its rules' readings named as the grading names them today (app.terms.rule_reading, by the
    run's own rows): a stored "Level" failure is the row "RMS level", as the rule the editor shows, so the two meet.
    The stored record is not changed."""
    more = (v or {}).get("more") if isinstance(v, dict) else None
    if not more:
        return v
    rows = None
    if isinstance(results, dict):
        try:
            rows = {row[0] for row in RD.readings_rows(m, results)}
        except Exception:                              # (a run its table cannot be made for: today's names alone)
            rows = None
    v = dict(v, more=[dict(x, reading=TM.rule_reading(m, x.get("reading"), rows)) if isinstance(x, dict) and x.get("reading") else x
                      for x in more])
    return _without_retired_rows(m, v)


def _without_retired_rows(m: str, v: dict) -> Optional[dict]:
    """A kept verdict read with its rules on rows this version took out (settings.RETIRED_ROWS) each "not read" (no
    row of today's shows them). Its outcome stays the one recorded (0.44.0: a saved verdict is never worked out again,
    so a saved Fail stays a Fail where the rule it failed on a retired row is no longer shown)."""
    gone = set((ST.RETIRED_ROWS.get(m) or ("", ()))[1])
    more = v.get("more") or []
    if not gone or not any(isinstance(x, dict) and x.get("reading") in gone and x.get("ok") is not None for x in more):
        return v
    more = [dict(x, values={}, passes={}, marginal={}, by={}, bounds={}, least={}, unit="", state="not read", ok=None)
            if isinstance(x, dict) and x.get("reading") in gone else x for x in more]
    return dict(v, more=more)


def _num_words(v: float, unit: str = "") -> str:
    """A limit or a bound in a sentence: as typed, with its unit and the minus sign the window prints."""
    return W.minus(f"{W.sig(float(v), 6)} {unit}".strip())


def _limit_words(r: dict, unit: str) -> str:
    """A rule's limit in words: "at most −80 dB", "at least 6 dB", "between −1 and 1 dB"."""
    if r.get("min") is not None and r.get("max") is not None:
        return f"between {_num_words(r['min'])} and {_num_words(r['max'], unit)}"
    if r.get("max") is not None:
        return "at most " + _num_words(r["max"], unit)
    return "at least " + _num_words(r["min"], unit)


def _unit_word(rest: Optional[str]) -> str:
    """The unit a cell prints after its number ("dB" of "dB (< −78.0 dB …)", of "to −78.0 dB" and of "dB, below …")."""
    rest = str(rest or "").replace("−", "-")
    if rest.startswith("to "):
        rest = re.sub(r"^to\s*[+-]?[\d.]+\s*", "", rest)
    m = re.match(r"^([^\s,;:(]*)", rest)
    return m.group(1) if m else ""


def _end_words(v: float, unit: str = "") -> str:
    """An end of a range in a sentence, to the tenth its cell prints a level in dB to (else six figures), its unit after."""
    t = f"{float(v):.1f}" if unit in ("", "dB", "dBV", "dBu", "dBr", "dBc", "dBFS") else W.sig(float(v), 6)
    return W.minus(f"{t} {unit}".strip())


def _half_step(text: str) -> float:
    """Half the last printed digit of a figure as its cell writes it ("−80.0 dB": 0.05; "2.4 dBV": 0.05; "117 dB": 0.5): how
    far the figure itself may lie from what is printed. None for a figure written with an exponent."""
    num = str(text).replace("−", "-").strip().lstrip("<>≤≥ ")
    _v, _u, dp = _parse(num)
    if "e" in num.split(" ")[0].lower():
        return 0.0
    return 0.5 * 10.0 ** -dp


def side_text(v: float, limit: float, dp: int, unit: str = "") -> Optional[str]:
    """(0.52.0) A graded figure with enough decimals to show on which side of its limit it lies, where its printing to
    `dp` decimals hides that (−79.96 dB printed −80.0 dB against at most −80 dB: "−79.96 dB"); None where the printing
    already shows it, or the figure is the limit itself. At most 6 decimals."""
    v, limit = float(v), float(limit)
    if v == limit:
        return None
    for d in range(max(0, int(dp)), 7):
        p = round(v, d)
        if p != limit and (p > limit) == (v > limit):
            if d == dp:
                return None
            return W.minus(f"{v:.{d}f}" + (f" {unit}" if unit else ""))
    return W.minus(f"{v:.6f}" + (f" {unit}" if unit else ""))


def grade_rules(m: str, results: dict, rules: List[dict]) -> List[dict]:
    """Each rule for this measurement against the run's readings: {reading, channel, min, max, margin, values {c: number},
    unit, pass {c}, marginal {c}, by {c}, bounds {c: true where the value is a bound}, least {c: true where it is only
    what the reading is at least}, ok, state}; state: pass, marginal, fail, or "not read" (the run has no such
    reading, or no number there, or a Level & distortion or Noise run whose input clipped: nothing is failed for it).

    (0.52.0, the rules Three-tone's totals were built with, for every reading of both sources.) A figure is graded
    before rounding: its own value where the run gives one (readings_graded), else as its cell prints it, but not
    judged where the printing's rounding reaches the limit. A reading given as a range is graded by the whole range:
    by its upper end under an "at most", its lower end over an "at least", so a range the limit cuts is no pass. A bound
    settles a rule on its passing side, and fails it where the bound already lies past the limit; otherwise it is not
    judged. A fail on any channel is a fail; else a channel the run measured that could not be judged (a dash beside a
    figure, a bound or a rounding that cannot settle it) makes the rule not judged: `ok` None, state "not read", and
    `unsure` {c: the words naming the channel}, which the verdict says (grade: no verdict, `ungraded`)."""
    mine = [r for r in rules if r["meas"] == m]
    if not mine:
        return []
    if m in ("thd", "noise") and results.get("overloaded") is True:
        # the input clipped: no reading of the run is the device's (as engine.verdict), so no rule is read for it
        return [dict(r, reading=TM.rule_reading(m, r["reading"]), values={}, unit="", passes={}, marginal={}, by={}, bounds={}, least={},
                     state="not read", ok=None) for r in mine]
    rows_, raw, raw_rows, raw_least, ranges, units = RD.readings_graded(m, results)      # this call's own values
    rows = {row[0]: row for row in rows_}
    last = {row[0]: i for i, row in enumerate(rows_)}
    graded = E.graded_channels(m, results)          # a channel that did not play has no figure to grade (as the verdict)
    out = []
    for r in mine:
        # a rule kept under the name an earlier version's readings table gave the row ('Channel match, R−L', 'SNR against
        # 6 dBV'): read as the row's name today, so it judges the same result; the verdict names it as the table does now
        # (and Noise & hum's bare 'SNR', kept from before that row named its reference: the row 'SNR re …', app.terms)
        # a rule with a place (since 0.31.0: a sub-row, or one of rows that share a name) reads that row alone, by its
        # place in the table (rule_row) and the raw value kept there; one without reads the row of its name, as before
        at = rule_row(m, rows_, r) if placed(r) else None
        name = rows_[at][0].strip() if at is not None else TM.rule_reading(m, r["reading"], rows)
        if placed(r):
            row = None if at is None or TM.typed_row(name) else rows_[at]
        else:
            row = None if TM.typed_row(name) else rows.get(name)      # (a person's typed words: never read as a figure)
        idx = at if at is not None else last.get(name)
        item = dict(r, reading=name if not placed(r) or at is not None else r["reading"], values={}, unit="", passes={}, marginal={},
                    by={}, bounds={}, least={})
        unsure: Dict[str, str] = {}
        blank: List[str] = []                           # channels measured with no figure at all (a dash, words)

        nm = str(name).strip()                          # (a sub-row's name in a sentence, its indent dropped)

        def judge(c: str, v: float, unit: str, ok: bool, bound: bool = False, at_least: bool = False) -> None:
            by = min(v - r["min"] if r["min"] is not None else math.inf, r["max"] - v if r["max"] is not None else math.inf)
            item["values"][c], item["unit"] = v, unit
            item["passes"][c], item["by"][c] = bool(ok), round(by, 6)
            item["marginal"][c] = bool(ok) and (not bound) and 0 <= by < r["margin"]
            if bound:
                item["bounds"][c] = True
            if at_least:
                item["least"][c] = True

        for c, k in (("L", 1), ("R", 2)):
            if c not in r["channel"] or row is None or len(row) <= k:
                continue
            # a row with nothing under R holds a figure of the run under L (how many readings, over how long): it is the
            # run's, read whichever channel played, so it is graded though L was silent; a channel's own figure, and one
            # of the pair (R−L, a balance) which needs L, are held back for a silent channel (no part of the verdict)
            run = c == "L" and len(row) > 2 and row[2] == "" and "R−L" not in row[0] and "balance" not in row[0].lower()
            if c not in graded and not run:
                continue
            cell = str(row[k]).strip()
            if not cell:
                continue
            v, unit, _ = _parse(row[k])
            rawv = raw_rows.get((at, c)) if at is not None else raw.get((name, c))
            u = units.get((idx, c)) if idx is not None and (idx, c) in units else _unit_word(unit)
            least = raw_least.get((row[0], c)) if at is not None else raw_least.get((name, c))
            rng = ranges.get((idx, c)) if idx is not None else None
            # (0.52.0) every figure as the span it may lie in, graded by the one rule (engine.span_judged): pass only where
            # the whole span passes, fail only where the whole of it fails, else not judged, with the cause
            lo_open = hi_open = bound = at_least = False
            shown = None                                # the figure the rule's value gives (else the deciding end)
            partial = rng[2] if rng is not None and len(rng) > 2 else None
            if partial is not None:
                # (N7) a sweep's worst or best with a measured step that gave no reading: only known to be at least (the
                # worst) or at most (the best) what the steps read give; it fails where those already fail, and is
                # otherwise not judged, a pass included
                lo, hi = rng[0], rng[1]
                u, bound, at_least = u or "dB", True, lo is not None
                cause = f"{nm} on {c}: {partial}"
            elif cell[:1] == "—" and least is not None:
                # a dash with a lower bound beside it ('— (not given at 8 steps: …; at least -60.4 dB)', a Multitone
                # sweep's worst): it is at least the bound
                lo, hi, u, bound, at_least = least, None, "dB", True, True
                cause = f"{nm} on {c} is only known to be at least {_num_words(least, 'dB')}"
            elif rng is not None:
                # a range (products under the noise can add up to its top), graded by the whole of it (G1)
                lo, hi = rng
                u = u or "dB"
                cause = f"{nm} on {c}: the limit lies inside the range {_end_words(lo)} to {_end_words(hi, u)}"
            elif cell[:1] in ("<", ">"):
                # a bound ('< -95 dB, below the noise'; '> 48.9 dB', an NPR a hum line fills): under it, or over it
                b, bu, _ = _parse(cell[1:])
                if b is None and rawv is None:
                    blank.append(c)
                    continue
                under = cell[0] == "<"
                if (idx, c) not in units:
                    u = _unit_word(bu)
                if rawv is not None:
                    b = rawv
                else:
                    # (no figure behind the cell: the bound as printed may be rounded either way)
                    b = b + (_half_step(cell[1:]) if under else -_half_step(cell[1:]))
                lo, hi = (None, b) if under else (b, None)
                hi_open, lo_open, bound = under, not under, True
                cause = f"{nm} on {c} is only known to be {'under' if under else 'over'} {_num_words(b, u)}"
            elif cell[:1] == "—":
                blank.append(c)                         # (N5) a dash is no figure, whatever value is kept behind it
                continue
            elif rawv is not None:
                lo = hi = rawv                          # the value itself, not its printed rounding
                cause = ""
            elif v is None:
                blank.append(c)                         # a measured channel with no figure (a dash, words)
                continue
            else:
                # no figure behind the cell: the span its printing's rounding covers, so a limit inside it is not judged
                h = _half_step(row[k])
                lo, hi, shown = v - h, v + h, v
                cause = (f"{nm} on {c} is saved only to the digits shown, {W.minus(cell.split(' (')[0])}, and the limit "
                         f"({_limit_words(r, u)}) lies within their rounding")
            ok, end = E.span_judged(lo, hi, r["min"], r["max"], lo_open, hi_open)
            if ok is True and partial is not None:
                ok = None                               # (N7) a pass that leaves a measured step out is no pass
            if ok is None:
                if not cause.endswith("rounding"):
                    cause += f": whether it is {_limit_words(r, u)} can't be told"
                unsure[c] = cause + "."
                continue
            judge(c, shown if shown is not None else end, u, ok, bound=bound, at_least=at_least)
        if blank:
            # (G2) a channel the run measured with no figure: never passed on the other channel's alone
            for c in blank:
                unsure[c] = f"{nm} has no figure on {c}."
        if any(p is False for p in item["passes"].values()):
            item["ok"], item["state"] = False, "fail"
        elif unsure:
            item["ok"], item["state"] = None, "not read"
        elif not item["values"]:
            item["state"], item["ok"] = "not read", None
        else:
            item["ok"] = True
            item["state"] = "marginal" if any(item["marginal"].values()) else "pass"
        if unsure:
            item["unsure"] = {c: unsure[c] for c in "LR" if c in unsure}
        out.append(item)
    return out


def grade(m: str, results: Optional[dict], limits: dict, extra: Optional[dict] = None, marginal: bool = True) -> Optional[dict]:
    """The whole verdict for a run: the measurement's own limit (engine.verdict, unchanged where nothing more applies),
    then the rules and the curve. `pass` is all of them; `own` is the measurement's own alone; `more` the rules;
    `curve` the curve; `marginal` when it passes with a rule inside its margin. marginal False (a recipe's step that
    turns the marginal grade off): `marginal` is false whatever the margins, each rule's state reads pass where it
    would have read marginal (its per-channel marginal false), and `marginalOff` says so, so the page and the report
    grade it pass or fail only."""
    v = _grade(m, results, limits, extra)
    if v is not None and not marginal:
        v = dict(v, marginal=False, marginalOff=True)
        if v.get("more"):                              # each rule too: a pass inside its margin reads pass, on the page as in reports
            v["more"] = [dict(x, state="pass" if x.get("state") == "marginal" else x.get("state"),
                              marginal={c: False for c in (x.get("marginal") or {})}) for x in v["more"]]
    if v is not None:                                  # graded always; shown and counted only where limits were on
        v = dict(v, limitsOn=bool((limits or {}).get("on")))
    return v


def in_force(v: Optional[dict], limits: Optional[dict] = None) -> bool:
    """Whether a verdict is in force: graded against limits that were on. A verdict is always worked out, but only one in
    force is shown, counted or kept in a list. The verdict's own `limitsOn` decides; a verdict kept before it carried
    one is decided by the limits of its own record (`limits`, its settings' limits; on where they don't say)."""
    if not isinstance(v, dict):
        return False
    if "limitsOn" in v:
        return bool(v["limitsOn"])
    return bool((limits or {}).get("on", True))


def _grade(m: str, results: Optional[dict], limits: dict, extra: Optional[dict] = None) -> Optional[dict]:
    out, why = _graded(m, results, limits, extra)
    if why and (out is None or out.get("pass") is not False):
        return None                                    # (G4) not judged: no verdict, and `ungraded` says which channel and why
    return out


def ungraded(m: str, results: Optional[dict], limits: Optional[dict], extra: Optional[dict] = None) -> Optional[Dict[str, str]]:
    """(0.52.0) Where the limits set for this measurement are not judged ({channel: the words naming it}), and grade gives
    no verdict for that reason: nothing failed, and a channel the run measured could not be judged against a limit (no
    figure beside the other channel's, a bound or a range that can't settle it, IMD's and Crosstalk's channel whose
    range straddles the page's own limit). None where a verdict stands or nothing was to be judged. The window says
    "Not judged" with these words where the verdict would stand."""
    if not isinstance(results, dict):
        return None
    out, why = _graded(m, results, limits or {}, extra)
    return why if why and (out is None or out.get("pass") is not False) else None


NOISE_AS = {True: "noise level", False: "SNR"}          # what a noise limit is set as, by whether it is a level in dBV


def noise_as(grade: Any) -> str:
    """What a noise limit set while Noise limit metric is `grade` is: one of NOISE_AS. A reading's own metric likewise (its
    results' `grade`)."""
    return NOISE_AS[grade != "S/N against the reference"]


def judging(limits: Optional[dict], grade: Any) -> Optional[dict]:
    """The one rule of what the noise limit judges, for a run, a sequence's step, live readings, a saved run regraded, the
    report, the CSV and Run history: `limits` as they judge a noise reading whose metric is `grade`. A noise limit judges only
    the metric it was set as: `noiseAs` in `limits` (Controller._limits_now, own_limits), which is taken out here; none
    given, the reading's own (a run's saved limits). For the other metric it judges nothing: `noise` None, and `noiseFor`
    says what it is for (other_metric_words)."""
    if not limits or not ("noiseAs" in limits or "noiseFor" in limits):
        return limits
    out, now = {k: v for k, v in limits.items() if k != "noiseAs"}, noise_as(grade)
    if out.get("noise") is not None and limits.get("noiseAs", now) != now:
        out.update(noise=None, noiseFor=limits["noiseAs"])
    elif out.get("noiseFor") == now:                   # (read for the metric it was for after all: a run saved with no limit)
        del out["noiseFor"]
    return out


def judging_run(m: str, limits: Optional[dict], results: Optional[dict]) -> Optional[dict]:
    """judging() for a run of `m` by its results: the noise limit by the metric they were read for."""
    return judging(limits, results.get("grade") if m == "noise" and isinstance(results, dict) else None)


def own_limits(snap: Optional[dict]) -> dict:
    """A run's saved limits with what its noise limit was set as beside them (`noiseAs`): the metric it was graded by, which
    other settings to read it with don't change."""
    snap = snap or {}
    lim = snap.get("limits") or {}
    return lim if "noiseAs" in lim or lim.get("noise") is None else dict(lim, noiseAs=noise_as((snap.get("noise") or {}).get("grade")))


def other_metric_words(limits: Optional[dict]) -> str:
    """Why Noise & hum's own limit judges nothing where the reading's metric is the other than the limit was set as
    (judging: `noiseFor`), in the words a sequence's step has for it (app/older.py); "" where it judges."""
    is_for = (limits or {}).get("noiseFor")
    return f"The project’s limit is for {is_for}, not for {'SNR' if is_for == 'noise level' else 'noise level'}." if is_for else ""


def _own_unsure(m: str, results: dict, v: dict) -> Dict[str, str]:
    """The page's own limit's channels not judged: those engine.verdict says (a range that straddles it, nothing came
    back), and (G4) a channel the run measured with no figure for it beside a channel that has one, whether the run
    holds an entry for that channel or none."""
    unsure = dict(v.get("unsure") or {})
    for c in E.graded_channels(m, results):
        # (a channel the run measured, its entry there or not: one it did not measure is no part of graded_channels)
        if c in "LR" and c not in (v.get("values") or {}) and c not in unsure:
            unsure[c] = f"{v.get('metric') or 'The reading'} has no figure on {c}."
    return unsure


def _graded(m: str, results: Optional[dict], limits: dict, extra: Optional[dict] = None) -> tuple:
    """(the verdict as every limit graded it, or None; {channel: words} where a channel was not judged)."""
    limits = judging_run(m, limits, results)
    if LO.lossy(results):
        # (a run that went on with a record that lost frames: nothing in it is held against a limit, pass or fail; said
        # once, for the run)
        more = extra or {}
        held = ((limits or {}).get(m) is not None or any(r.get("meas") == m for r in more.get("rules") or [])
                or bool((more.get("curves") or {}).get(m)))
        return None, {"L": LO.UNGRADED} if held else {}
    v = E.verdict(m, results, limits)
    why: Dict[str, str] = {}
    other: Dict[str, str] = {}
    if v is not None:
        own = _own_unsure(m, results, v)
        if own:
            v = dict(v, unsure=own)
            why.update(own)
    elif isinstance(results, dict) and (limits or {}).get(m) is not None:
        why.update(E.ungraded(m, results, limits) or {})
    elif isinstance(results, dict) and m == "noise" and (limits or {}).get("noiseFor") and not E.is_generic(results):
        # a limit set as the other quantity judges nothing, and leaves the limits on readings to judge (said where none does)
        other = {"L": other_metric_words(limits)}
    extra = extra or {}
    if results is None or (not extra.get("rules") and not (extra.get("curves") or {}).get(m)):
        return v, why or other
    more = grade_rules(m, results, extra.get("rules") or [])
    curve = grade_curve(m, results, extra["curves"][m]) if (extra.get("curves") or {}).get(m) and m in CURVED else None
    for x in more + ([curve] if curve and curve.get("unsure") else []):
        for c, w in (x.get("unsure") or {}).items():
            why[c] = f"{why[c]} {w}" if c in why else w
    graded = [x for x in more if x["ok"] is not None]
    if v is None and not graded and curve is None:
        return None, why or other                      # nothing was graded (no own limit, no rule read, no curve): no verdict, never a pass
    out = dict(v) if v else {"metric": "Limits on readings" if graded else "Limit curve", "limit": None, "values": {}, "perChannel": {}}
    # (an own limit passed on some channels and not judged on another is no pass of its own: G4)
    out["own"] = None if v is None or (v["pass"] and v.get("unsure")) else bool(v["pass"])
    if v is not None:                                  # the own limit's channels, kept apart from the rules' and the curve's
        out["ownPerChannel"] = dict(v.get("perChannel") or {})
    # a curve not read in full (its pass None: inside where graded, but the run doesn't reach its ends) is no pass: the
    # run wasn't held to the whole of it, so the verdict doesn't pass it (the curve itself says not read in full)
    ok = (v is None or v["pass"]) and all(x["ok"] for x in graded) and (curve is None or curve["pass"] is True)
    per = dict(out.get("perChannel") or {})
    for x in graded:
        for c, p in x["passes"].items():
            per[c] = per.get(c, True) and p
    for c, ch in ((curve or {}).get("channels") or {}).items():
        per[c] = per.get(c, True) and ch["pass"] is True
    out.update({"pass": ok, "perChannel": per, "more": more, "curve": curve,
                "marginal": bool(ok and any(x["state"] == "marginal" for x in more))})
    return out, why
