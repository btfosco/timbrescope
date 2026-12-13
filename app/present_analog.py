"""Frequency response, Output & input impedance, Impedance and CMRR as app.present builds a page: the four pages only a
run from the analyzer's generator plays. Their figures (the cards' and every other), what they read as rows of a table
(the response at the frequencies asked for; a stepped sweep's every step), their checks and their notices. It is
app.present's own adapter for these pages, built on its pieces (cell, the figures, the check table, the verdict line) as
the stepped sweeps' (app.present_sweeps) and Noise & hum's (app.present_pages) are: the window draws what it gives with
the one page code (app/ui/js/present.js).

The rule is app.present's: no claim moves. Every figure is a reading the run stored, copied with its bound, the places
it was printed to and the sign it had; a bound is rounded away from what it bounds, in every unit it is given in. A
channel the run did not read is a dash that says so, never the other channel's figure. A word that cannot be made
true for every run that can show it is left out."""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from dac import names as NM
from dac import text as T

from . import figs as FG
from . import present as PR
from . import present_sweeps as SW

DASH = "—"
MINUS = "−"
PAGES = ("fr", "zout", "imp", "cmrr")
TITLES = {"fr": "Frequency response", "zout": "Output & input impedance", "imp": "Impedance", "cmrr": "Common-mode rejection"}
# why each of these pages is not read on a DAC project, and where instead (the window's ELSEWHERE, word for word)
ELSEWHERE = {
    "fr": "A DAC’s frequency response is read with steady stepped tones, on the Stepped frequency sweep page.",
    "zout": "Output and input impedance play the analyzer’s own outputs into the device, while a DAC project plays test signals "
            "through the DAC: they are read in a project for an analogue device.",
    "imp": "Impedance reads a part on the impedance jig, not a DAC: it is read in a project whose What’s connected is Impedance jig.",
    "cmrr": "Common-mode rejection plays the analyzer’s own outputs into the device’s balanced input, while a DAC project plays "
            "test signals through the DAC: it is read in a project for an analogue device.",
}
CARDS_MOST = 4                 # (two rows of two at 1280 by 800: the run line, the cards and the top of the graph in sight)
PART = "Part"                  # the Impedance page's one column: the part on the jig, never a channel


def _ok(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _m(v: float, dp: int) -> str:
    t = PR._m(v, dp)
    return t.replace(MINUS, "") if float(t.replace(MINUS, "-")) == 0 else t          # (never "−0.000")


def _sg(v: float, dp: int) -> str:
    s = PR._sg(v, dp)
    return s.lstrip("+").replace(MINUS, "") if float(s.replace(MINUS, "-").lstrip("+") or 0) == 0 else s


def _hz(f: Any, bound: Optional[str] = None) -> str:
    """A frequency as these pages have always written it (core.js QA.hzShort): to 10 Hz in kHz from 1 kHz (21.82 kHz),
    to 0.1 Hz below (10.6 Hz); a bound rounded away from what it bounds ("<" up, ">" down)."""
    if not _ok(f):
        return DASH
    f = float(f)
    k, unit, step = (100.0, "kHz", 1000.0) if f >= 1000 else (10.0, "Hz", 1.0)
    x = f / step * k
    r = (math.ceil(x - 1e-9) if bound == "<" else math.floor(x + 1e-9) if bound in (">", "≥") else _half_up(x)) / k
    t = f"{r:.2f}" if unit == "kHz" else f"{r:.1f}"
    return t.rstrip("0").rstrip(".") + " " + unit


def _half_up(x: float) -> int:
    """JavaScript's Math.round: halves round up."""
    return math.floor(x + 0.5)


def dash(why: str, standing: str = "not measured") -> Dict[str, Any]:
    return PR.cell(None, DASH, why=why, standing=standing)


def idle() -> None:
    """A channel the run did not play: no cell (the run line says which channels played), so a card, a row of Every
    reading and a table stand by the channel that played, never a dash under the other's name."""
    return None


def _fig(fid: str, name: str, per: Dict[str, Dict[str, Any]], card: bool, order: float, *, detail=None, short: str = "",
         table: Optional[str] = None, rows: Sequence[int] = (), graded: bool = False) -> Dict[str, Any]:
    per = {k: v for k, v in per.items() if v is not None} or {k: dash("not playing") for k in per}
    f = PR._figure(fid, name, per, card, order, None, graded)
    f["detail"] = [list(d) for d in detail or []]          # [what, said] rows the Detail shows under the figure
    f["table"], f["rows"] = table, sorted(set(rows))       # the table it was read in, and its rows there
    if short:
        f["short"] = short
    return f


def _cnt(f: Dict[str, Any]) -> Dict[str, Any]:
    f["count"] = True
    return f


def _played(res: Dict[str, Any]) -> str:
    """The channels the run played: an older record kept them under tone.channels (as the old tiles read them)."""
    return str(res.get("channelsPlayed") or ((res.get("tone") or {}).get("channels") if isinstance(res.get("tone"), dict) else None) or "LR")


def _prec(x: float, n: int) -> str:
    """x to n significant figures, trailing zeros kept (the window's toPrecision), a minus sign as a minus."""
    if x == 0:
        return f"{0:.{max(0, n - 1)}f}"
    dp = n - 1 - math.floor(math.log10(abs(x)))
    t = f"{x:.{max(0, dp)}f}"
    if dp < 0:
        t = f"{round(x, dp):.0f}"
    return t.replace("-", MINUS)


def ohms(z: Any, n: int = 4, big: bool = False) -> Tuple[str, str]:
    """A resistance with its prefix, n significant figures (the old tiles' ohm(): kΩ from 1000, mΩ under 1; MΩ from a
    million where an input's impedance may reach it), a negative one by its size with its sign kept."""
    if not _ok(z):
        return DASH, ""
    z = float(z)
    steps = ((1e6, "MΩ"), (1e3, "kΩ"), (1.0, "Ω"), (1e-3, "mΩ")) if big else ((1e3, "kΩ"), (1.0, "Ω"), (1e-3, "mΩ"))
    k, u = next(((k, u) for k, u in steps if abs(z) >= k), steps[-1])
    if abs(float(_prec(z / k, n).replace(MINUS, "-"))) >= 1000 and k < steps[0][0]:     # (999.97 Ω reads 1.000 kΩ)
        k, u = next((a, b) for a, b in steps if a == k * 1000)
    return _prec(z / k, n), u


def _ohm_cell(z: Any, n: int = 4, big: bool = False, **kw: Any) -> Dict[str, Any]:
    t, u = ohms(z, n, big)
    return PR.cell(float(z), t, u, "ohm", standing="measured", **kw) if _ok(z) else dash(kw.get("why") or "no reading")


def _col_ohms(vals: Sequence[Any], big: bool = False):
    """One prefix and one number of decimals for a column of resistances (both channels): the prefix of its largest,
    four significant figures there; each figure with its unit."""
    have = [abs(float(v)) for v in vals if _ok(v)]
    if not have:
        return lambda v: DASH
    top = max(have)
    steps = ((1e6, "MΩ"), (1e3, "kΩ"), (1.0, "Ω"), (1e-3, "mΩ")) if big else ((1e3, "kΩ"), (1.0, "Ω"), (1e-3, "mΩ"))
    k, u = next(((k, u) for k, u in steps if top >= k), steps[-1])
    dp = max(0, 3 - math.floor(math.log10(top / k))) if top > 0 else 3
    return lambda v: (_m(float(v) / k, dp) + " " + u) if _ok(v) else DASH


def _db(v: Any, dp: int = 1, signed: bool = False, unit: str = "dB") -> str:
    return SW._db(v, dp, signed, unit)


def _dp_both(vals: Sequence[Any], big: int, small: int, at: float) -> int:
    """One number of decimals for both channels of a card: the finer where either channel is under `at`."""
    have = [abs(float(v)) for v in vals if _ok(v)]
    return small if have and min(have) < at else big


def _retake_words(res: Dict[str, Any]) -> List[List[str]]:
    """The points a stepped run read again or left out, as rows of a figure's Detail (the old pages' "Retaken and left
    out" tile): each by its frequency."""
    again = [_hz(x) for x in res.get("retaken") or [] if _ok(x)]
    left = [_hz(x.get("f")) + (f" ({x['why']})" if x.get("why") else "") for x in res.get("missing") or []
            if isinstance(x, dict) and _ok(x.get("f"))]
    out = []
    if again:
        out.append(["Read again", f"{len(again)}: " + ", ".join(again) + "; each kept from its second take"])
    if left:
        out.append(["Left out", f"{len(left)}: " + ", ".join(left) + "; not in the curve, nor graded"])
    return out


def _points_figure(res: Dict[str, Any], n: int, order: float, what: str = "tones") -> Dict[str, Any]:
    """How many tones a stepped run read: a count, never a standing; its reason the tones read again or left out,
    counted from the run's own record (the old pages' "Retaken and left out")."""
    left = len([x for x in res.get("missing") or [] if isinstance(x, dict)])
    again = len([x for x in res.get("retaken") or [] if _ok(x)])
    why = ", ".join(x for x in ((f"{again} read again" if again else ""), (f"{left} left out" if left else "")) if x)
    c = PR.cell(n, str(n), "", "count", why=why, word=str(n))
    return _cnt(_fig("steps", "Tones", {"LR": c}, False, order, detail=_retake_words(res)))


# == the analogue source =====================================================================================================

def analogue(m: str, res: Dict[str, Any], got: Dict[str, Any], limits: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    out = {"fr": _fr, "zout": _zout, "imp": _imp, "cmrr": _cmrr}[m](res, dict(got, _limits=limits))
    for f in out["figures"]:
        hover, topic = help_of(m, f["id"], res.get("side") == "input")
        f.setdefault("hover", hover)
        f.setdefault("topic", topic)
        f.setdefault("tile", f["id"])
    SW._merge_shown(out["figures"])
    checks = [PR._analogue_check(i, _plain_check(c), m) for i, c in enumerate(res.get("checks") or [])]
    _said_like_rows(checks, res)
    for k in checks:                                 # (what a check of these pages kept without an id bears on)
        cid = str(k["id"]).rsplit(":", 1)[0]
        if cid in AFFECTS and not k.get("affects"):
            k["affects"] = list(AFFECTS[cid])
        if k["label"] != "confirmed" and not k.get("whyWords") and (k.get("evidence") or {}).get("words"):
            # (a check whose result has no reason of its own, a note above all: its own first sentence says why)
            k["whyWords"] = PR._first_sentence(k["evidence"]["words"])
    steps = out.get("steps")
    axis = (steps or {}).pop("_place", None) or (steps or {}).get("axis") or []
    for k, c in zip(checks, res.get("checks") or []):
        if steps is not None:
            rows_at = [SW._match(axis, float(a)) for a in (c.get("at") or []) if _ok(a)]
            k["atRows"] = sorted({i for i in rows_at if i is not None})
            k["at"] = k["atNames"] = [steps["said"][i] for i in k["atRows"]]
            k["evidence"] = SW._check_evidence(k, steps)
        aff = [str(a).split(":")[0] for a in k.get("affects") or []]
        k["bears"] = [f["id"] for f in out["figures"] if not f.get("count") and ("*" in aff or f["id"] in aff or f.get("quantity") in aff)]
        k["material"] = k["verdict"] == "failed" or (k["label"] not in ("noted", "confirmed", "none") and (
            any(f["card"] for f in out["figures"] if f["id"] in k["bears"]) or bool(k.get("do"))))
    for k in checks:                                 # a failed check by its fault, never "… failed"
        cid = str(k["id"]).rsplit(":", 1)[0]
        if k["verdict"] == "failed" and cid in NOTICE_HEAD:
            k["fault"] = NOTICE_HEAD[cid]
    if any(str(k["id"]).rsplit(":", 1)[0] in CLIPPED_RUN and k["verdict"] == "failed" for k in checks):
        # the analyzer's input clipped while the run read: no figure of it is the device's, each said so (its value kept,
        # as the page always gave it, its standing the clipping's)
        for f in out["figures"]:
            for c in f["per"].values():
                if isinstance(c, dict) and c.get("standing") in ("measured", "a bound", "below the noise"):
                    c["standing"] = "clipped"          # (its sign and its reason kept: "<10.7 Hz", beyond the sweep)
                    if str(c.get("why") or "").startswith("the device adds"):
                        c["why"] = ""                  # (never a claim about the device under "no figure here is the device's")
            if not f.get("count") and any((c or {}).get("standing") == "clipped" for c in f["per"].values()):
                f["standing"] = "clipped"
        for k in checks:
            ev = k.get("evidence") or {}
            for key in ("whyWords",):
                if isinstance(k.get(key), str):
                    k[key] = k[key].replace("The device's gain at", "The gain read at")
            if isinstance(ev.get("words"), str):
                ev["words"] = ev["words"].replace("The device's gain at", "The gain read at")
        # (said once, in the run's notice, never on every row)
    # a run of one channel: Every reading's figures under that channel's column alone
    pl = _played(res) if m != "fr" else str(res.get("channelsRead") or _played(res))
    if m != "imp" and len([c for c in "LR" if c in pl]) == 1 and "columns" not in out:
        out["columns"] = [[pl.strip()[0], pl.strip()[0]]]
    # Every reading in its compact form: where each figure was read under it, its standing and reason in one column, so
    # its table fits the page 1280 wide with no sideways scroll
    out.update(source="analogue", checks=checks, stimuli=[], compact=True)
    out["missing"] = [{"id": f["id"], "name": f["name"], "why": PR._one_why(f)} for f in out["figures"] if f["card"] and all(
        (x or {}).get("value") is None and (x or {}).get("standing") == "not measured" and not (x or {}).get("word")
        for x in f["per"].values())]
    _cards(out["figures"], {x["id"] for x in out["missing"]})
    return out


def _said_like_rows(checks: List[Dict[str, Any]], res: Dict[str, Any]) -> None:
    """A tone a check names as moved ("63 Hz → 68.9 Hz") said as its row says it: the frequency the run kept for it (the
    check's `at`), rounded as everywhere else ("68.8 Hz"), never the check's own four figures rounded again."""
    for k, c in zip(checks, res.get("checks") or []):
        at = [float(x) for x in c.get("at") or [] if _ok(x)]
        ev = k.get("evidence") or {}
        words = ev.get("words")
        if not at or not isinstance(words, str) or " → " not in words:
            continue
        it = iter(at)

        def sub(mm):
            nxt = next(it, None)
            return f"{mm.group(1)} → {_hz(nxt)}" if nxt is not None else mm.group(0)
        new = re.sub(r"(\d+(?:\.\d+)? k?Hz) → (\d+(?:\.\d+)? k?Hz)", sub, words)
        ev["words"] = new
        if k.get("whyWords") == words:
            k["whyWords"] = new


def _plain_check(c: Dict[str, Any]) -> Dict[str, Any]:
    """A check's own words as the page prints them: the program's name for a series in brackets left out (the record
    keeps it)."""
    t = c.get("text")
    if not isinstance(t, str):
        return c
    t = t.replace(" (cmrrBalanced)", "")
    t = re.sub(r"(?<![\w.])-(?=\d)", MINUS, t)
    t = re.sub(r"(?<![\w.])[−+](0(?:\.0+)?)(?![\d.])", r"\1", t)               # (never "−0.000": nought has no sign)
    t = t.replace(", to the nearest bin 6 or more from it, clear of the hum line itself (a strong line's skirt reaching "
                  "further is checked tone by tone)", ", far enough from it to read clear of the hum")
    t = re.sub(r"(\d+(?:\.\d+)?) → (\d+(?:\.\d+)?) Hz", lambda m: f"{_hz(float(m.group(1)))} → {_hz(float(m.group(2)))}", t)
    return dict(c, text=t) if t != c.get("text") else c


def _cards(figs: List[Dict[str, Any]], unread=frozenset()) -> None:
    """At most four cards, in their order: the first four the page offers (a figure the run read none of is said in the
    line of what was not measured, never a card of dashes, and holds no card's place)."""
    n = 0
    for f in sorted(figs, key=lambda x: x["order"]):
        if not f["card"] or f["id"] in unread:
            continue
        n += 1
        if n > CARDS_MOST:
            f["card"] = False


# -- Frequency response ----------------------------------------------------------------------------------------------------

def _flat_span(res: Dict[str, Any]) -> str:
    """The part of 20 Hz to 20 kHz the points cover, which flatness, the match and the coherence are read over (a run
    kept before it was kept: the band)."""
    sp = res.get("flatSpan")
    if isinstance(sp, (list, tuple)) and len(sp) == 2 and all(_ok(x) for x in sp):
        return f"{_hz(sp[0])} to {_hz(sp[1])}"
    return "20 Hz to 20 kHz"


def riaa_curve(res: Dict[str, Any]) -> Optional[str]:
    """The target curve a response was read against, in words (tiles.js QA.riaaCurve): None when flat."""
    t = str(res.get("target") or "")
    return ("the RIAA + IEC curve" if t.startswith("RIAA + IEC") else "the RIAA curve") if t.startswith("RIAA") else None


def _fr(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    pl = str(res.get("channelsRead") or _played(res))
    rel = res.get("reference") == "Right input" or bool(res.get("referenceMissing"))
    ref_hz = float(res.get("refHz") or 1000.0)
    span = _flat_span(res)
    riaa = riaa_curve(res)
    figs: List[Dict[str, Any]] = []

    def on(c: str) -> bool:
        return c in pl and isinstance(C.get(c), dict)

    def per(fn, why_off: str = "not playing") -> Dict[str, Dict[str, Any]]:
        return {c: (fn(c, C[c]) if on(c) else dash("no reading") if c in pl else idle()) for c in "LR"}

    # -- the loop's margins, where the run read the loop gain: a key the label the loop was read as (L over R)
    LP = res.get("loop") or {}
    order = 0.0
    if isinstance(LP, dict) and LP:
        keys = list(LP)

        def lab(c):
            return "L over R" if (LP[c] or {}).get("label") not in (None, c) else c

        def pm(k):
            def cell(c):
                x, s = LP[c] or {}, (LP[c] or {}).get(k) or {}
                if not x.get("above"):
                    return dash("the loop gain never reaches 0 dB")
                if _ok(s.get("pm")):
                    return PR.cell(s["pm"], _m(s["pm"], 0) + "°", "°", "deg", standing="measured", where="at " + _hz(s.get("crossHz")))
                return dash(f"the crossover is beyond the sweep: still {_sg(s.get('endDb'), 1)} dB at {_hz(s.get('endHz'))}"
                            if _ok(s.get("endDb")) else "the crossover is beyond the sweep")
            return {lab(c): cell(c) for c in keys}

        def gm(k):
            def cell(c):
                s = (LP[c] or {}).get(k) or {}
                if _ok(s.get("gm")):
                    return PR.cell(s["gm"], _m(s["gm"], 1), "dB", "db", standing="measured", where="at " + _hz(s.get("gmHz")))
                return dash("the phase never reaches " + ("−" if k == "hf" else "+") + "180°")
            return {lab(c): cell(c) for c in keys}
        figs.append(_fig("pmHigh", "Phase margin, above the band", pm("hf"), True, 1,
                         detail=[["Comfortable", "45° or more"]]))
        figs.append(_fig("gmHigh", "Gain margin, above the band", gm("hf"), True, 2,
                         detail=[["Where", "where the phase reaches −180°"], ["Comfortable", "6 dB or more"]]))
        figs.append(_fig("pmLow", "Phase margin, below the band", pm("lf"), True, 3,
                         detail=[["Small", "means motorboating"]]))
        figs.append(_fig("gmLow", "Gain margin, below the band", gm("lf"), True, 4,
                         detail=[["Where", "where the phase reaches +180°"], ["Safest", "none: the phase never gets there"]]))
        inv = (LP[keys[0]] or {})
        read_as = ("read as −T, the inversion taken out" if inv.get("inverted") else "read as T: a broken loop") + (
            "; unclear: the band's phase sits near ±90°, so the inversion may be read wrong" if inv.get("inversionUnclear") else "")
        figs.append(_fig("loop1k", "Loop gain at 1 kHz", {lab(c): (PR.cell(LP[c]["loop1k"], _sg(LP[c]["loop1k"], 2), "dB", "db", standing="measured")
                                                                    if _ok((LP[c] or {}).get("loop1k")) else dash("no reading")) for c in keys},
                         False, 5, detail=[["The loop", read_as]]))
        figs.append(_fig("feedback1k", "Feedback at 1 kHz", {lab(c): (PR.cell(LP[c]["feedback1k"], _m(LP[c]["feedback1k"], 1), "dB", "db", standing="measured")
                                                                     if _ok((LP[c] or {}).get("feedback1k")) else dash("no reading")) for c in keys},
                         False, 5.1, detail=[["The loop", read_as]]))
        figs.append(_fig("closest", "Closest to −1", {lab(c): (PR.cell(LP[c]["closest"]["dist"], _m(LP[c]["closest"]["dist"], 2), "", "ratio", standing="measured",
                                                                       where=f"at {_hz(LP[c]['closest'].get('hz'))}")
                                                               if _ok(((LP[c] or {}).get("closest") or {}).get("dist")) else dash("no reading")) for c in keys},
                         False, 6, detail=[["Comfortable", "over 0.7; under 0.4 rings"]]))
        figs.append(_fig("peaking", "Peaking at the closest point", {lab(c): (PR.cell(LP[c]["closest"]["peakingDb"], _sg(LP[c]["closest"]["peakingDb"], 0), "dB", "db",
                                                                                      standing="measured", where=f"at {_hz(LP[c]['closest'].get('hz'))}")
                                                                              if _ok(((LP[c] or {}).get("closest") or {}).get("peakingDb")) else dash("no reading")) for c in keys},
                         False, 6.1))
        order = 6.0

    # -- the gain, or L over R: what the response is read against
    mt = res.get("match") if isinstance(res.get("match"), dict) else None
    both = rel or ("L" in _played(res) and "R" in _played(res))
    mt = mt if both else None                       # (an older run's match against a silent input: not shown)
    order3 = order + 1 if not LP else order + 20
    og = order3 - 0.5                               # (the gain first: the cards a bench user reads first)
    if rel and res.get("referenceMissing"):
        figs.append(_fig("lOverR1k", "L over R at 1 kHz", {"L over R": dash(str(res["referenceMissing"]))}, False, og,
                         detail=[["Read", "the right input as the reference; the readings are against the generator"]]))
    elif rel:
        c = (PR.cell(-float(mt["at1kDb"]), _sg(-float(mt["at1kDb"]), _rel_dp(mt["at1kDb"])), "dB", "db", standing="measured")
             if mt and _ok(mt.get("at1kDb")) else dash("no reading"))
        figs.append(_fig("lOverR1k", "L over R at 1 kHz", {"L over R": c}, not LP, og,
                         detail=[["Read", "the right input as the reference"]]))
        if mt and _ok(mt.get("bandMaxDb")):
            figs.append(_fig("lOverRMax", "L over R, largest", {"L over R": PR.cell(-float(mt["bandMaxDb"]), _sg(-float(mt["bandMaxDb"]), _rel_dp(mt["bandMaxDb"])), "dB", "db",
                                                                                     standing="measured", where="at " + _hz(mt.get("bandMaxAt")) if _ok(mt.get("bandMaxAt")) else "")},
                             False, og + 0.1, detail=[["Read over", span], ["Read", "the right input as the reference"]]))
    else:
        figs.append(_fig("gain1k", "Gain at 1 kHz", per(lambda c, x: PR.cell(x["gain1k"], _sg(x["gain1k"], 2), "dB", "db", standing="measured")
                                                       if _ok(x.get("gain1k")) else dash("no reading")),
                         not LP, og, detail=[["Against", f"the generator at {_m(res.get('level'), 1)} dBV" if _ok(res.get("level")) else "the generator"]]))

    # -- the corners: where the response falls 3 dB (1 dB) from the passband, outward from the reference
    def corner(key):
        def cell(c, x):
            k = (x.get("corners") or {}).get(key) or {}
            if not _ok(k.get("hz")):
                return dash("no reading")
            b = (">" if key.startswith("hi") else "<") if k.get("beyond") else None
            return PR.cell(float(k["hz"]), (b or "") + _hz(k["hz"], b), "", "hz", bound=b,
                           standing="a bound" if b else "measured", why="beyond the sweep" if b else "")
        return per(cell)
    kept = [((C.get(c) or {}).get("corners") or {}).get("against") for c in "LR" if (C.get(c) or {}).get("corners")]
    run_set = ((got.get("settings") or {}).get("fr") or {}).get("bwRef") if isinstance(got.get("settings"), dict) else None
    by_ref = any(a == "1 kHz" for a in kept) or (not any(kept) and run_set == "1 kHz")
    against = (f"the gain at {_hz((((C.get('L') or C.get('R') or {}).get('corners')) or {}).get('refHz') or ref_hz)}"
               if by_ref else "the passband's median")
    figs.append(_fig("lo3", "−3 dB, low end", corner("lo3"), not LP, order3 + 0.6, detail=[["Against", against], ["Read", "outward from the reference frequency"]]))
    figs.append(_fig("hi3", "−3 dB, high end", corner("hi3"), not LP, order3 + 0.7, detail=[["Against", against], ["Read", "outward from the reference frequency"]]))
    figs.append(_fig("lo1", "±1 dB, low end", corner("lo1"), False, order3 + 4, detail=[["Against", against], ["Read", "where the gain first strays 1 dB, either way"]]))
    figs.append(_fig("hi1", "±1 dB, high end", corner("hi1"), False, order3 + 5, detail=[["Against", against], ["Read", "where the gain first strays 1 dB, either way"]]))

    # -- flatness, lowest and highest, against the reference frequency: graded by the page's limit
    smoothed = f"the curve smoothed to 1/{res['smoothing']} octave" if res.get("smoothing") and res.get("smoothing") != "None" else ""
    def fdp(x):
        """A channel's flatness to three places, to one where it strays a decibel or more (each channel its own)."""
        return 1 if any(_ok(v) and abs(float(v)) >= 1 for v in (x.get("flatMin"), x.get("flatMax"))) else 3
    against_ref = f"the gain at {_hz(ref_hz)}" + (f", on {riaa}" if riaa else "")
    V = got.get("verdict") if isinstance(got.get("verdict"), dict) else {}
    lim = V.get("limit") if _ok(V.get("limit")) else None
    # (the page's own limit alone, as its chip says it: never another limit's channels; nothing marked with limits off)
    from . import limits as LM
    now = got.get("_limits")
    in_force = bool(V) and LM.in_force(V, now) and (now is None or bool(now.get("on", True)))
    pc = V.get("ownPerChannel") if "ownPerChannel" in V else (V.get("perChannel") if not V.get("more") and not V.get("curve") else None)
    pc = pc if isinstance(pc, dict) and in_force else {}
    partial = bool(pc) and any(v is False for v in pc.values()) and any(v is True for v in pc.values())
    rel_ok = res.get("reference") == "Right input" and not res.get("referenceMissing")

    def flat(key):
        def cell(c, x):
            v = x.get(key)
            if not _ok(v):
                return dash("no reading")
            return PR.cell(float(v), _sg(float(v), fdp(x)), "dB", "db", standing="measured")
        return per(cell)

    def departure(c, x):
        lo, hi = x.get("flatMin"), x.get("flatMax")
        if not (_ok(lo) and _ok(hi)):
            return dash("no reading")
        v = float(lo) if abs(float(lo)) >= abs(float(hi)) else float(hi)
        over = partial and pc.get(c) is False and lim is not None
        return PR.cell(v, _sg(v, fdp(x)), "dB", "db", standing="measured", why=f"over the ±{T.sig(lim)} dB limit" if over else "")
    detail = [["Read over", span]] + ([["Smoothed", smoothed]] if smoothed else []) + (
        [["L and R", "L is L over R; R is the reference itself, against the generator"]] if res.get("reference") == "Right input" and not res.get("referenceMissing") else [])
    detail = [["Against", against_ref]] + detail
    dep = per(departure)
    if rel_ok:                                      # (read against the right input only L is graded: R, the reference, is not shown under its verdict)
        dep = {"L": dep.get("L") or dash("no reading")}
    figs.append(_fig("departure", f"Largest departure from {_hz(ref_hz)}", dep, not LP, order3, short=f"over {span}",
                     detail=detail + [["Signed", "the lowest or the highest, whichever lies further from it; the run keeps no frequency for it"]],
                     graded=True))
    figs.append(_fig("flatMin", f"Response against {_hz(ref_hz)}, lowest", flat("flatMin"), False, order3 + 2, detail=detail))
    figs.append(_fig("flatMax", f"Response against {_hz(ref_hz)}, highest", flat("flatMax"), False, order3 + 3, detail=detail))

    # -- inside the limit, where a limit was set and graded: the band each channel stays within it
    v = got.get("verdict") if isinstance(got.get("verdict"), dict) else None
    W = (v or {}).get("within") if v else None
    if isinstance(W, dict) and W:
        lim = v.get("limit")
        name = f"Inside the ±{T.sig(float(lim))} dB limit" if _ok(lim) else "Inside the limit"

        def edge(k, hi):
            if not isinstance(k, dict) or not _ok(k.get("hz")):
                return None
            b = (">" if hi else "<") if k.get("beyond") else None
            return PR.cell(float(k["hz"]), (b or "") + _hz(k["hz"], b), "", "hz", bound=b, standing="a bound" if b else "measured",
                           why="beyond the sweep" if b else "")

        def within(hi):
            out = {}
            for c in "LR":
                if c in W and isinstance(W[c], dict):
                    out[c] = edge(W[c].get("hi" if hi else "lo"), hi) or dash("no reading")
                elif c == "R" and res.get("reference") == "Right input":
                    out[c] = dash("the reference: not judged", "not judged")
                elif on(c):
                    out[c] = dash(f"not within it, even at {_hz(ref_hz)}")
                else:
                    out[c] = idle()
            return out
        lim_detail = [["The limit", f"the flatness limit, on the curve as drawn: of the gain at {_hz(ref_hz)}, outward from it"]]
        figs.append(_fig("withinLo", name + ", low end", within(False), False, order3 + 7, detail=lim_detail))
        figs.append(_fig("withinHi", name + ", high end", within(True), False, order3 + 8, detail=lim_detail))
        figs[-1]["whenGraded"] = figs[-2]["whenGraded"] = True

    mo = order3 + 12
    if not both and not rel:
        figs.append(_fig("match1k", "Channel match at 1 kHz", {"R−L": dash("needs both channels")}, False, mo))
    if mt is not None or both:
        if not (rel and res.get("referenceMissing")):
            figs.append(_fig("match1k", "Channel match at 1 kHz", {"R−L": PR.cell(mt["at1kDb"], _sg(mt["at1kDb"], _rel_dp(mt["at1kDb"]) if rel else 3), "dB", "db", standing="measured")
                                                                     if mt and _ok(mt.get("at1kDb")) else dash("needs both channels" if not mt else "no reading")},
                             False, mo, detail=[["Read", "right against left"]]))
            figs.append(_fig("matchMax", "Channel match, largest", {"R−L": PR.cell(mt["bandMaxDb"], _sg(mt["bandMaxDb"], _rel_dp(mt["bandMaxDb"]) if rel else 3), "dB", "db", standing="measured",
                                                                                   where="at " + _hz(mt.get("bandMaxAt")))
                                                                      if mt and _ok(mt.get("bandMaxDb")) else dash("needs both channels" if not mt else "no reading")},
                             False, mo + 0.1, detail=[["Read over", span]]))
        if mt and _ok(mt.get("phaseDevDeg")):
            figs.append(_fig("phaseApart", "Phase between the channels, largest", {"R−L": PR.cell(mt["phaseDevDeg"], _sg(mt["phaseDevDeg"], 2) + "°", "°", "deg",
                                                                                               standing="measured", where="at " + _hz(mt.get("phaseDevAt")))},
                             False, mo + 0.2, detail=[["Read", f"right against left, over {span}: what sets the stereo image"]]))
            figs.append(_fig("phaseApart10k", "Phase between the channels at 10 kHz", {"R−L": PR.cell(mt["phase10kDeg"], _sg(mt["phase10kDeg"], 2) + "°", "°", "deg", standing="measured")
                                                                                     if _ok(mt.get("phase10kDeg")) else dash("no reading")},
                             False, mo + 0.3))

    # -- phase and group delay at the band's ends, where they were read
    def read_at(c, key):
        ra = (C.get(c) or {}).get("readAt") or {}
        return f"read at {_hz(ra[key])}" if _ok(ra.get(key)) else ""

    def phase(key, rkey):
        def cell(c, x):
            if not _ok(x.get(key)):
                return dash("no reading")
            where = read_at(c, rkey)
            return PR.cell(x[key], _sg(x[key], 2) + "°", "°", "deg", standing="measured", where=where)
        return per(cell)
    ph_against = ("against " + riaa + ": the deviation's phase, delay removed") if riaa else "against the generator, the analyzer's delay removed"
    if res.get("reference") == "Right input" and not res.get("referenceMissing"):
        ph_against = "L: against R, the reference; R: " + ph_against
    figs.append(_fig("phase20", "Phase at 20 Hz", phase("phase20", "20"), False, order3 + 9, detail=[["Against", ph_against]]))
    figs.append(_fig("phase20k", "Phase at 20 kHz", phase("phase20k", "20000"), False, order3 + 10, detail=[["Against", ph_against]]))

    def gd(c, x):
        if _ok(x.get("gd20us")):
            return PR.cell(float(x["gd20us"]) / 1000, _m(float(x["gd20us"]) / 1000, 2), "ms", "ms", standing="measured", where=read_at(c, "20"))
        f0 = ((res.get("graph") or {}).get(c) or {}).get("f") or []
        return dash(f"the sweep is read from {_hz(f0[0])}" if f0 and _ok(f0[0]) and float(f0[0]) > 20 else "no reading")
    figs.append(_fig("gd20", "Group delay at 20 Hz", per(gd), False, order3 + 11, detail=[["From", "the phase's slope"]]))

    # -- the harmonics the log sweep carries, at 1 kHz
    if any((C.get(c) or {}).get("sweepThd1k") is not None or "sweepThd1k" in (C.get(c) or {}) for c in "LR" if on(c)):
        def thd(c, x):
            v, fl = x.get("sweepThd1k"), x.get("sweepFloor1k")
            if not _ok(v):
                if _ok(fl):
                    return PR.cell(float(fl), "<" + _m(PR._outward(float(fl), 0, True), 0), "dB", "ratio", bound="<",
                                   standing="below the noise", why="H2 to H5 all below this sweep's noise")
                return dash("no reading")
            bound = x.get("sweepThdBound1k")
            up = (f"up to {_m(bound, 1)} dB with the harmonics unseen" if _ok(bound) and float(bound) - float(v) >= 1 else "")
            return PR.cell(float(v), _m(float(v), 1), "dB", "ratio", standing="measured", alt=PR._pct(v), why=up)
        pct = "; ".join(f"{c} {PR._pct(C[c]['sweepThd1k'])}" for c in "LR" if on(c) and _ok(C[c].get("sweepThd1k")))
        figs.append(_fig("sweepThd", "THD from the sweep, at 1 kHz", per(thd), False, order3 + 13,
                         detail=([["In per cent", pct]] if pct else []) + [["Counts", "H2 to H5; the Harmonics view shows every frequency"],
                                 ["A bound", "the sum of what each harmonic could hide under the noise"]]))
        if any(_ok(((C.get(c) or {}).get("sweepThdMax") or {}).get("db")) for c in "LR" if on(c)):
            def thd_max(c, x):
                w = x.get("sweepThdMax") or {}
                return (PR.cell(float(w["db"]), _m(w["db"], 1), "dB", "ratio", standing="measured", alt=PR._pct(w["db"]), where="at " + _hz(w.get("hz")))
                        if _ok(w.get("db")) else dash("no reading"))
            pmx = "; ".join(f"{c} {PR._pct(C[c]['sweepThdMax']['db'])}" for c in "LR" if on(c) and _ok(((C[c].get("sweepThdMax")) or {}).get("db")))
            figs.append(_fig("sweepThdMax", "THD from the sweep, highest", per(thd_max), False, order3 + 13.1,
                             detail=([["In per cent", pmx]] if pmx else []) + [["Counts", "H2 to H5, across the sweep"]]))
    if any("cohMean" in (C.get(c) or {}) for c in "LR"):
        figs.append(_fig("coherence", "Coherence, mean", per(lambda c, x: PR.cell(x["cohMean"], _m(x["cohMean"], 3), "", "ratio", standing="measured")
                                                     if _ok(x.get("cohMean")) else dash("no reading")),
                         False, order3 + 14, detail=[["Read over", span], ["1", "the output is all response"]]))
        figs.append(_fig("coherenceMin", "Coherence, lowest", per(lambda c, x: PR.cell(x["cohMin"], _m(x["cohMin"], 2), "", "ratio", standing="measured",
                                                                                   where="at " + _hz(x.get("cohMinAt")))
                                                          if _ok(x.get("cohMin")) else dash("no reading")),
                         False, order3 + 14.1, detail=[["Read over", span]]))
    if _ok(res.get("stepRiseFloorUs")):
        def rise(c, x):
            if not _ok(x.get("stepRiseUs")):
                return dash("no settled step: the response is far from flat")
            return PR.cell(x["stepRiseUs"], _m(x["stepRiseUs"], 1), "µs", "us", standing="measured")
        flat_dev = f"{_m(res['stepRiseFloorUs'], 1)} µs" + (f" and {_m(res['stepOvershootFloorPct'], 1)} % overshoot"
                                                          if _ok(res.get("stepOvershootFloorPct")) and float(res["stepOvershootFloorPct"]) >= 0.5 else "")
        step_detail = [["Read", "10 % to 90 %" + (f", against {riaa}" if riaa else "")], ["A flat device reads", flat_dev + " here"]] + (
            [["L", "L over R"]] if res.get("reference") == "Right input" else [])
        figs.append(_fig("stepRise", "Step response, rise time", per(rise), False, order3 + 15, detail=step_detail))

        def step_part(key, unit, dp, keep):
            def cell(c, x):
                if not _ok(x.get("stepRiseUs")):
                    return dash("no settled step: the response is far from flat")
                v = x.get(key)
                return PR.cell(float(v), _m(v, dp), unit, "pct", standing="measured") if _ok(v) and keep(float(v)) else dash(
                    "no ringing found" if key == "ringKhz" else "under 1 %" if key == "stepSagPct" else "no reading")
            return per(cell)
        if any(_ok((C.get(c) or {}).get("stepRiseUs")) for c in "LR"):
            figs.append(_fig("stepOvershoot", "Step response, overshoot", step_part("stepOvershootPct", "%", 1, lambda v: True), False, order3 + 15.1, detail=step_detail))
            if any(_ok((C.get(c) or {}).get("ringKhz")) and (C.get(c) or {}).get("ringKhz") for c in "LR"):
                figs.append(_fig("stepRing", "Step response, rings at", step_part("ringKhz", "kHz", 1, lambda v: v > 0), False, order3 + 15.2, detail=step_detail))
            if any(_ok((C.get(c) or {}).get("stepSagPct")) and abs(float(C[c]["stepSagPct"])) >= 1 for c in "LR" if C.get(c)):
                figs.append(_fig("stepSag", "Step response, sag", step_part("stepSagPct", "%", 1, lambda v: True), False, order3 + 15.3, detail=step_detail))

    # -- the delay from the outputs back to the inputs, as the sweep found it
    stepped = res.get("method") == "Stepped"
    fs = res.get("fs")

    def delay(c, x):
        found = None if stepped or not _ok(x.get("fittedDelayFrames")) or not _ok(fs) else float(x["fittedDelayFrames"]) / float(fs) * 1000
        v = found if found is not None else x.get("delayMs")
        if not _ok(v):
            return dash("no reading")
        extra = x.get("extraDelayUs")
        where = ("the analyzer's own, not measured" if found is None else "" if not _ok(extra) else "the device adds none" if abs(float(extra)) < 2
                 else "the device adds " + (f"{_sg(extra, 0)} µs" if abs(float(extra)) < 1000 else f"{_sg(float(extra) / 1000, 3)} ms"))
        return PR.cell(float(v), _m(float(v), 3), "ms", "ms", standing=None if found is None else "measured", why=where)
    dl = C.get("L") or C.get("R") or {}
    how = ("the stepped method takes the analyzer's own delay as known and doesn't measure the device's" if stepped else
           f"found by the {'noise' if res.get('method') == 'Noise' else 'sweep'} where the impulse response peaks, from the outputs to the inputs"
           + (f"; {_m(dl['delayMs'], 3)} ms of it is the analyzer's own, which is what the phase has taken out" if _ok(dl.get("delayMs")) else ""))
    figs.append(_fig("delay", "Delay, outputs to inputs", per(delay), False, order3 + 16, detail=[["How", how]]))

    # -- the noise method's averaging: each channel's blocks, their overlap and the averages in effect
    if any(_ok((C.get(c) or {}).get("effectiveAverages")) for c in "LR"):
        figs.append(_fig("averages", "Averages in effect", per(lambda c, x: PR.cell(x["effectiveAverages"], T.sig(x["effectiveAverages"]), "", "count", standing="measured",
                                                                                   why=_overlap(x))
                                                               if _ok(x.get("effectiveAverages")) else dash("no reading")),
                         False, order3 + 17, detail=[["Read", "blocks' overlap, and the averages in effect: overlapping blocks count for fewer"]]))
    if stepped and _ok(res.get("tonesPlayed")):
        figs.append(_points_figure(res, int(res["tonesPlayed"]), order3 + 18))
    elif res.get("retaken") or res.get("missing"):
        figs.append(_points_figure(res, len((res.get("graph") or {}).get("L", {}).get("f") or []), order3 + 18))

    table = _marks_table(res, pl, riaa, ref_hz)
    _no_empty_note(table)
    for f in figs:
        if f["id"] in ("flatMin", "flatMax", "gain1k", "lOverR1k", "phase20", "phase20k"):
            f["table"] = "marks"
    _gain_rows(figs, table)
    out = {"figures": figs, "kind": "tables", "tables": [table] if table["rows"] else [], "gradeFigure": "departure"}
    if res.get("reference") == "Right input" and not res.get("referenceMissing"):
        # (read against the right input: L is L over R, R the reference itself; said once, over the columns and on the
        # cards of both channels, never on every row)
        out["columns"] = [["L", "L over R"], ["R", "R, the reference"]]
        out["pageNote"] = "Read against the right input: L is L over R; R is the reference itself, against the generator."
    return out


def _rel_dp(v: Any) -> int:
    """L over R's places, and the match's read against the right input: two, as the run's own check gives them; four
    where two would read nought, so its sign shows (−0.0014 dB, never 0.00 dB beside its opposite)."""
    return 4 if _ok(v) and 0 < abs(float(v)) < 0.005 else 2


def _between(a: float, b: float) -> str:
    """Two tones a reading lies between, short enough for a narrow column: "6.3–10 kHz", "630 Hz–1.26 kHz"."""
    x, y = _hz(a), _hz(b)
    if x.endswith(" kHz") and y.endswith(" kHz"):
        return x[:-4] + "–" + y
    if x.endswith(" Hz") and y.endswith(" Hz") and not x.endswith("kHz"):
        return x[:-3] + "–" + y
    return x + "–" + y


def _overlap(x: Dict[str, Any]) -> str:
    """The blocks' overlap beside the averages in effect, in the words the readings print (app.readings.averaging_text,
    as the old tile said them)."""
    from . import readings as RD
    return "overlap " + RD.averaging_text(x.get("overlapPct"), x.get("effectiveAverages"), int(x["averages"]) if _ok(x.get("averages")) else x.get("averages"),
                                          x.get("overlapRangePct"))


def _gain_rows(figs: List[Dict[str, Any]], table: Dict[str, Any]) -> None:
    """The figures read at one of the table's frequencies: their rows (the gain at 1 kHz, the phase at the ends)."""
    want = {"gain1k": 1000.0, "lOverR1k": 1000.0, "phase20": 20.0, "phase20k": 20000.0}
    for f in figs:
        if f["id"] in want:
            f["rows"] = [i for i, hz in enumerate(table.get("axis") or []) if _ok(hz) and abs(float(hz) - want[f["id"]]) < 1e-6]


def _marks_table(res: Dict[str, Any], pl: str, riaa: Optional[str], ref_hz: float) -> Dict[str, Any]:
    """The response at the frequencies the Display panel's "Read at" names (the old table under the graph): a row a
    frequency, against the reference frequency's gain, as it stands against the generator, and its phase; a frequency
    read at the point nearest it, or not read where the points either side are too far apart, said in its row."""
    C = res.get("channels") or {}
    L = (C.get("L") or {}).get("at") or []
    R = (C.get("R") or {}).get("at") or []
    n = max(len(L), len(R))
    rel = res.get("reference") == "Right input" and not res.get("referenceMissing")
    gain_head = "Gain" + (", L over R" if rel else "")
    groups = [(f"Against {riaa}" if riaa else f"Against {_hz(ref_hz)}", "gain", 3), (gain_head, "abs", 2), ("Phase", "phase", 2)]
    chans = [c for c in "LR" if c in pl] or ["L", "R"]
    head, top, numeric = ["Frequency"], [["", 1]], []
    for g, _, _ in groups:
        top.append([g, len(chans)])
        for c in chans:
            numeric.append(len(head))
            head.append(c)
    head.append("Note")
    top.append(["", 1])
    rows, axis = [], []
    for i in range(n):
        a, b = (L[i] if i < len(L) else {}) or {}, (R[i] if i < len(R) else {}) or {}
        hz = a.get("hz") if _ok(a.get("hz")) else b.get("hz")
        row = [_hz(hz)]
        for _, key, dp in groups:
            for c, x in (("L", a), ("R", b)):
                v = x.get(key)
                if c not in chans:
                    continue
                if c not in pl:
                    row.append(DASH)
                elif key == "phase":
                    row.append(_sg(v, dp) + "°" if _ok(v) else DASH)
                else:
                    row.append(_db(v, dp, signed=True) if _ok(v) else DASH)
        notes = []
        rd = a.get("readHz") if _ok(a.get("readHz")) else b.get("readHz")
        if _ok(rd):
            notes.append(f"read at {_hz(rd)}")
        btw = a.get("between") or b.get("between")
        if isinstance(btw, (list, tuple)) and len(btw) == 2:
            notes.append(f"not read: the nearest points, {_hz(btw[0])} and {_hz(btw[1])}, are too far apart")
        row.append("; ".join(notes))
        rows.append(row)
        axis.append(hz)
    note = ("Against: " + (f"{riaa}, relative to {_hz(ref_hz)}" if riaa else f"the gain at {_hz(ref_hz)}") + ". Gain: "
            + ("L over R; R the reference, against the generator" if rel else "against the generator")
            + ". Phase: " + ("against the curve, " if riaa else "") + "the analyzer's delay removed.")
    note += " In the order of the frequencies named under Display, Read at: not sorted."
    return {"id": "marks", "title": "The response at your frequencies", "head": head, "top": top, "numeric": numeric,
            "rows": rows, "axis": axis, "note": note, "empty": "No frequency was named under Read at."}


# -- Output & input impedance ----------------------------------------------------------------------------------------------

def _zout(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    pl = _played(res)
    G = res.get("graph") or {}
    zf = [x for x in G.get("f") or []]
    E = res.get("ends") if isinstance(res.get("ends"), dict) else None
    inp = res.get("side") == "input"
    figs: List[Dict[str, Any]] = []

    def on(c):
        return c in pl and isinstance(C.get(c), dict)

    def per(fn):
        return {c: (fn(c, C[c]) if on(c) else dash("no reading") if c in pl else idle()) for c in "LR"}

    def has(key):
        return any(_ok((C.get(c) or {}).get(key)) for c in "LR")
    lo_hz = E["lo"] if E and _ok(E.get("lo")) else (20.0 if has("z20") or not zf else zf[0])
    hi_hz = E["hi"] if E and _ok(E.get("hi")) else (20000.0 if has("z20k") or not zf else zf[-1])

    def end(c, key, i):
        named = C[c].get("zHi" if i < 0 else "zLo")
        if E and _ok(named):
            return named
        if _ok(C[c].get(key)):
            return C[c][key]
        mag = (G.get(c) or {}).get("mag") or []
        return mag[i] if mag and zf and _ok(mag[i]) else None

    # (an end is named for the tone it was read at: 25 Hz of the series played as 26.4 Hz is "at 26.4 Hz", as the row of
    # Every tone it points at says; the series' own name for it in its Detail)
    if E and zf and _ok(zf[0]) and _ok(E.get("lo")) and abs(float(zf[0]) / float(E["lo"]) - 1) < 0.1:
        lo_hz, lo_named = float(zf[0]), float(E["lo"])
    else:
        lo_named = None
    if E and zf and _ok(zf[-1]) and _ok(E.get("hi")) and abs(float(zf[-1]) / float(E["hi"]) - 1) < 0.1:
        hi_hz, hi_named = float(zf[-1]), float(E["hi"])
    else:
        hi_named = None

    def played(named):
        return [["In the series", f"the tone named {_hz(named)}"]] if named is not None and _hz(named) != _hz(lo_hz if named == lo_named else hi_hz) else []

    def rs_words(v):
        t, u = ohms(v, 4, True)
        return T.sig(float(t.replace(MINUS, "-")), 4) + " " + u
    loads = [x for x in res.get("loads") or []]
    loads_said = " then ".join(f"{T.sig(x)} Ω" if _ok(x) and x > 0 else "no load" for x in loads)
    if inp:
        rs = res.get("rs")
        tot = res.get("rsTotal")
        through = (f"{rs_words(rs)} in series" + (f", each leg ({rs_words(tot)} in all)" if _ok(tot) and tot != rs else "")) if _ok(rs) else ""
        figs.append(_fig("z1k", "Input impedance at 1 kHz", per(lambda c, x: _ohm_cell(x.get("z1k"), 4, True)), True, 1,
                         detail=[["Through", through]], table="steps", rows=_rows_near(zf, 1000.0)))
        figs.append(_fig("rp", "Input resistance", per(lambda c, x: _ohm_cell(x.get("rp"), 4, True)), True, 2,
                         detail=[["Read as", "the best fit: a resistance with a capacitance in parallel"]]))
        figs.append(_fig("cp", "Capacitance across it", per(lambda c, x: PR.cell(x["cpPf"], _m(x["cpPf"], 0), "pF", "pf", standing="measured")
                                                             if _ok(x.get("cpPf")) else dash("no capacitance to read")), True, 3,
                         detail=[["Read as", "the best fit: a resistance with a capacitance in parallel"]]))
        figs.append(_fig("zLo", f"Input impedance at {_hz(lo_hz)}", per(lambda c, x: _ohm_cell(end(c, "z20", 0), 4, True)), False, 5,
                         detail=played(lo_named), table="steps", rows=[0] if zf else []))
        figs.append(_fig("zHi", f"Input impedance at {_hz(hi_hz)}", per(lambda c, x: _ohm_cell(end(c, "z20k", -1), 4, True)), True, 4,
                         detail=played(hi_named) + [["Falling toward", f"{_hz(hi_hz)}: the capacitance across it"]], table="steps", rows=[len(zf) - 1] if zf else []))
        figs.append(_fig("change1k", "Level change at 1 kHz", per(lambda c, x: PR.cell(x["change1k"], _sg(x["change1k"], 3), "dB", "db", standing="measured")
                                                                   if _ok(x.get("change1k")) else dash("no reading")), False, 6,
                         detail=[["Read", "with the resistor in, at 1 kHz: about −6 dB is ideal"]]))
    else:
        figs.append(_fig("z1k", "Output impedance at 1 kHz", per(lambda c, x: _ohm_cell(x.get("z1k"))), True, 1,
                         detail=[["From", loads_said]], table="steps", rows=_rows_near(zf, 1000.0), short=f"from {loads_said}" if loads_said else ""))
        nom = res.get("nominal")
        ddp = _dp_both([(C.get(c) or {}).get("df1k") for c in pl], 1, 2, 10.0)
        mdp = 2

        def df(c, x):
            v = x.get("df1k")
            if not _ok(v):
                return dash("no reading")
            return PR.cell(float(v), _m(float(v), ddp), "", "ratio", standing="measured")
        form = {"complex": "the complex |Z|", "scalar": "the two levels alone, the scalar form"}
        forms = {form.get(str((C.get(c) or {}).get("dfForm")), "") for c in pl if on(c)}
        figs.append(_fig("df1k", "Damping factor at 1 kHz", per(df), True, 2, short=f"against {T.sig(nom)} Ω" if _ok(nom) else "",
                         detail=[["Against", f"{T.sig(nom)} Ω" if _ok(nom) else "the nominal load"]]
                         + ([["From", next(iter(forms))]] if len(forms) == 1 and "" not in forms else [])))
        figs.append(_fig("dfMin", "Damping factor, lowest", per(lambda c, x: PR.cell(x["dfMin"], _m(x["dfMin"], mdp), "", "ratio", standing="measured")
                                                                if _ok(x.get("dfMin")) else dash("no reading")), False, 4.5,
                         detail=[["Read over", "the sweep"], ["Against", f"{T.sig(nom)} Ω" if _ok(nom) else "the nominal load"]]))
        figs.append(_fig("worst", "Output impedance, largest", per(lambda c, x: _ohm_cell(x.get("worst"), where="at " + _hz(x.get("worstAt")))),
                         True, 3, detail=[["Read over", "the sweep"]], table="steps", rows=_rows_at(zf, [(C.get(c) or {}).get("worstAt") for c in pl])))
        figs.append(_fig("zLo", f"Output impedance at {_hz(lo_hz)}", per(lambda c, x: _ohm_cell(end(c, "z20", 0))), False, 5,
                         detail=played(lo_named), table="steps", rows=[0] if zf else []))
        figs.append(_fig("zHi", f"Output impedance at {_hz(hi_hz)}", per(lambda c, x: _ohm_cell(end(c, "z20k", -1))), False, 6,
                         detail=played(hi_named), table="steps", rows=[len(zf) - 1] if zf else []))
        spk = res.get("speaker") if isinstance(res.get("speaker"), dict) else None
        if spk:
            ref = spk.get("refHz") or 1000

            def sp(c, x):
                s = x.get("spk") if isinstance(x.get("spk"), dict) else None
                if not s or not _ok(s.get("span")):
                    return dash("no reading")
                return PR.cell(float(s["span"]), _m(s["span"], 2), "dB", "db", standing="measured")
            spk_detail = [["Against", f"{_hz(ref)}"], ["The loudspeaker", str(spk.get("name") or "")], ["Read", "from highest to lowest"]]
            figs.append(_fig("speaker", "Into a loudspeaker, span", per(sp), True, 2.5, detail=spk_detail))

            def sp_end(key):
                def cell(c, x):
                    s_ = x.get("spk") if isinstance(x.get("spk"), dict) else None
                    if not s_ or not _ok(s_.get(key)):
                        return dash("no reading")
                    return PR.cell(float(s_[key]), _sg(s_[key], 2), "dB", "db", standing="measured", where="at " + _hz(s_.get(key + "At")))
                return per(cell)
            figs.append(_fig("speakerMax", "Into a loudspeaker, highest", sp_end("max"), False, 8.1, detail=spk_detail))
            figs.append(_fig("speakerMin", "Into a loudspeaker, lowest", sp_end("min"), False, 8.2, detail=spk_detail))
        fit = [["Read as", "the best fit of the output impedance across the sweep to a resistance in series with an inductance, R + j2πfL"]]
        figs.append(_fig("seriesR", "Series resistance", per(lambda c, x: _ohm_cell(x.get("seriesR"))), False, 7, detail=fit))
        figs.append(_fig("seriesL", "Series inductance", per(lambda c, x: PR.cell(x["seriesLuH"], _m(x["seriesLuH"], 1), "µH", "uh", standing="measured")
                                                           if _ok(x.get("seriesLuH")) else dash("no reading")), False, 8, detail=fit))
        w2 = [x.get("watts2") for c in pl if on(c) for x in [C[c]] if _ok(x.get("watts2"))]
        figs.append(_fig("change1k", "Level change at 1 kHz", per(lambda c, x: PR.cell(x["change1k"], _sg(x["change1k"], 3), "dB", "db", standing="measured")
                                                                   if _ok(x.get("change1k")) else dash("no reading")), not spk, 4 if not spk else 9,
                         detail=[["Read", "the second load against the first, at 1 kHz"]]
                         + ([["Into the second load", "at most " + " ".join(_watts(max(w2)))]] if w2 else [])))
    table = _zout_table(res, pl)
    SW._with_missing(table, res, "f", _hz)
    SW._said_once(table)
    _no_empty_note(table)
    if table["rows"]:
        figs.append(_points_figure(res, len(zf), 20))
    return {"figures": figs, "steps": table, "kind": "sweep", "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}


def _no_empty_note(t: Dict[str, Any]) -> None:
    """A table whose notes are all empty has no Note column (it fits the page 1280 wide)."""
    if t["rows"] and all(not str(r[-1]).strip() for r in t["rows"]) and t["head"][-1] == "Note":
        t["head"] = t["head"][:-1]
        t["top"] = t["top"][:-1]
        t["rows"] = [r[:-1] for r in t["rows"]]


def _watts(w: float) -> Tuple[str, str]:
    """A power with its prefix, as the old tile wrote it (core.js QA.wParts)."""
    w = float(w)
    return ((f"{w:.1f}", "W") if w >= 100 else (f"{w:.3f}", "W") if w >= 1 else (_prec(w * 1000, 4), "mW") if w >= 0.001
            else (PR._plain(w * 1e6, 3), "µW"))


def _rows_near(f: Sequence[Any], hz: float) -> List[int]:
    """The step nearest hz where one lies within 6 %: the row a figure read at hz between steps was read from."""
    have = [(abs(math.log(float(x) / hz)), i) for i, x in enumerate(f) if _ok(x) and float(x) > 0]
    best = min(have, default=None)
    return [best[1]] if best and best[0] < math.log(1.06) else []


def _rows_at(f: Sequence[Any], want: Sequence[Any]) -> List[int]:
    out = []
    for w in want:
        if _ok(w):
            i = SW._match(f, float(w))
            if i is not None:
                out.append(i)
    return out


def _zout_table(res: Dict[str, Any], pl: str) -> Dict[str, Any]:
    """Every tone a row: the impedance each channel read, its phase, the damping factor and the level change between the
    passes; the tone's frequency as played (the response into a loudspeaker is its graph's view and its figures)."""
    G = res.get("graph") or {}
    f = G.get("f") or []
    inp = res.get("side") == "input"
    mags = [v for c in "LR" for v in ((G.get(c) or {}).get("mag") or [])]
    zcol = _col_ohms(mags, big=inp)
    groups = [("|Z|", "mag", None), ("Phase", "phase", 1)]
    if not inp:
        groups.append(("Damping factor", "df", 2))
    groups.append(("Level change", "change", 3))
    chans = [c for c in "LR" if c in pl] or ["L", "R"]
    head, top, numeric = ["Frequency"], [["", 1]], []
    for g, _, _ in groups:
        top.append([g, len(chans)])
        for c in chans:
            numeric.append(len(head))
            head.append(c)
    head.append("Note")
    top.append(["", 1])
    rows, flags = [], []
    again = [float(x) for x in res.get("retaken") or [] if _ok(x)]
    for i, hz in enumerate(f):
        row = [_hz(hz)]
        for _, key, dp in groups:
            for c in chans:
                arr = (G.get(c) or {}).get(key) or []
                v = arr[i] if i < len(arr) else None
                if c not in pl or not _ok(v):
                    row.append(DASH)
                elif key == "mag":
                    row.append(zcol(v))
                elif key == "phase":
                    row.append(_sg(v, dp) + "°")
                elif key == "df":
                    row.append(_m(v, dp))
                else:
                    row.append(_db(v, dp, signed=True))
        notes = ["read again"] if _ok(hz) and any(abs(a - float(hz)) <= max(1e-3 * float(hz), 0.01) for a in again) else []
        row.append("; ".join(notes))
        rows.append(row)
        flags.append(notes)
    return {"title": "Every tone", "head": head, "top": top, "numeric": numeric, "rows": rows, "flags": flags,
            "axis": list(f), "said": [_hz(x) for x in f], "unit": "Hz"}


# -- Impedance -------------------------------------------------------------------------------------------------------------

def _imp(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    Z = ((res.get("channels") or {}).get("Z")) or None
    ts = res.get("ts") if isinstance(res.get("ts"), dict) else None
    figs: List[Dict[str, Any]] = []
    part = str(res.get("part") or "The part")
    rs = res.get("rs")
    through = f"{part} through {T.sig(rs)} Ω" if _ok(rs) else part

    def one(c: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        return {PART: c}
    off1k = Z is not None and not _ok(Z.get("z1k"))
    order = 10.0
    if ts is not None:
        how = ts.get("how") or {}
        if not ts.get("found"):
            figs.append(_fig("fs", "Resonance, fs", one(dash(str(ts.get("why") or "no resonance read"))), True, 1))
        else:
            mass = ts.get("massG")
            kHz = _ok(ts.get("fs")) and float(ts["fs"]) >= 1000
            s3 = lambda v: T.sig(v, 3) if _ok(v) else DASH          # noqa: E731
            figs.append(_fig("fs", "Resonance, fs", one(PR.cell(ts["fs"], s3(float(ts["fs"]) / 1000 if kHz else ts["fs"]), "kHz" if kHz else "Hz", "hz",
                                                               standing="measured")),
                             True, 1, detail=[["Read as", str(how.get("fs") or "")], ["f1 and f2", str(how.get("f1f2") or "")]]
                             + ([["On the cone", f"{T.sig(mass)} g: the added-mass run"]] if _ok(mass) and mass else [["Read", "as a driver in free air"]])))
            for k, nm, o in (("f1", "f1, below fs", 1.1), ("f2", "f2, above fs", 1.2)):
                figs.append(_fig(k, nm, one(PR.cell(ts[k], _hz(ts[k]).split(" ")[0], _hz(ts[k]).split(" ")[1], "hz", standing="measured")
                                            if _ok(ts.get(k)) else dash("no reading")), False, 8 + o, detail=[["Read as", str(how.get("f1f2") or "")]]))
            for k, nm, o in (("qms", "Mechanical Q, Qms", 1.3), ("qes", "Electrical Q, Qes", 1.4)):
                figs.append(_fig(k, nm, one(PR.cell(ts[k], s3(ts[k]), "", "ratio", standing="measured")
                                            if _ok(ts.get(k)) else dash("not given: the peak spans too few of the sweep's steps")),
                                 False, 8 + o, detail=[["Read as", str(how.get(k) or "")]]))
            figs.append(_fig("qts", "Total Q, Qts", one(PR.cell(ts["qts"], s3(ts["qts"]), "", "ratio", standing="measured")
                                                          if _ok(ts.get("qts")) else dash("not given: the peak spans too few of the sweep's steps")),
                             True, 2, detail=[["Read as", str(how.get("qts") or "")], ["Qms", str(how.get("qms") or "")], ["Qes", str(how.get("qes") or "")]]
                             + ([["On the cone", f"{T.sig(mass)} g; the free-air run gives the driver's own"]] if _ok(mass) and mass else [])))
            t, u = _ohm3(ts.get("re"))
            figs.append(_fig("re", "DC resistance, Re", one(PR.cell(ts["re"], t, u, "ohm", standing=None if ts.get("reTyped") else "measured",
                                                                       why="as typed" if ts.get("reTyped") else "the lowest |Z|")
                                                               if _ok(ts.get("re")) else dash("no reading")),
                             True, 3, detail=[["Read as", str(how.get("re") or "")]]))
            t, u = _ohm3(ts.get("zmax"))
            figs.append(_fig("r0", "Zmax over Re, r0", one(PR.cell(ts["r0"], s3(ts["r0"]), "", "ratio", standing="measured") if _ok(ts.get("r0")) else dash("no reading")),
                             False, 9.5, detail=[["Read as", str(how.get("r0") or "")]]))
            free = not (_ok(mass) and mass)
            figs.append(_fig("zmax", "|Z| at resonance, Zmax", one(PR.cell(ts["zmax"], t, u, "ohm", standing="measured")
                                                                    if _ok(ts.get("zmax")) else dash("not given: the peak spans too few of the sweep's steps")),
                             free, 4 if free else 5, detail=[["Read as", str(how.get("zmax") or "")], ["r0", str(how.get("r0") or "")]]))
            if _ok(mass) and mass:
                if ts.get("pairedWith"):
                    if _ok(ts.get("sdCm2")):
                        figs.append(_fig("sd", "Cone area, Sd", one(PR.cell(ts["sdCm2"], s3(ts["sdCm2"]), "cm²", "cm2", standing=None, why="as typed")),
                                         False, 7.5))
                    figs.append(_fig("vas", "Equivalent volume, Vas", one(PR.cell(ts["vas"], s3(ts["vas"]), "litres", "litres", standing="measured")
                                                                           if _ok(ts.get("vas")) else dash("type the cone's area, Sd")),
                                     True, 4, detail=[["Paired with", f"{ts['pairedWith']}, free air: fs {_hz(ts.get('freeFs'))}"]]))
                    figs.append(_fig("mms", "Moving mass, Mms", one(PR.cell(ts["mms"], s3(ts["mms"]), "g", "g", standing="measured") if _ok(ts.get("mms")) else dash("no reading")),
                                     False, 6, detail=[["Paired with", f"{ts['pairedWith']}, free air"]]))
                    figs.append(_fig("cms", "Compliance, Cms", one(PR.cell(ts["cms"], s3(ts["cms"]), "mm/N", "mmn", standing="measured") if _ok(ts.get("cms")) else dash("no reading")),
                                     False, 7, detail=[["Paired with", f"{ts['pairedWith']}, free air"]]))
                else:
                    figs.append(_fig("vas", "Equivalent volume, Vas", one(dash(str(ts.get("unpaired") or "not paired with a free-air run"))), True, 4))
            if _ok(ts.get("departure")):
                figs.append(_fig("departure", "f1 × f2 ÷ fs²", one(PR.cell(ts["departure"], _m(ts["departure"], 3), "", "ratio", standing="measured")),
                                 False, 8, detail=[["An inductance-free driver", "gives 1"]]))
    order = 10.0 if ts is not None and ts.get("found") else 1.0
    figs.append(_fig("z1k", "|Z| at 1 kHz", one(dash("1 kHz not in the sweep") if off1k or Z is None else
                                                _ohm_cell(Z.get("z1k"), 4, True)),
                     True, order, detail=[["Through", through]]))
    figs.append(_fig("phase1k", "Phase at 1 kHz", one(dash("1 kHz not in the sweep") if off1k or Z is None or not _ok(Z.get("phase1k")) else
                                                      PR.cell(Z["phase1k"], _sg(Z["phase1k"], 1) + "°", "°", "deg", standing="measured")),
                     False, order + 0.5, detail=[["Through", through]]))
    a = (Z or {}).get("at1k") if isinstance((Z or {}).get("at1k"), dict) else None
    if a is not None or Z is not None:
        figs.append(_fig("r1k", "Series resistance at 1 kHz", one(dash("1 kHz not in the sweep") if a is None else
                                                                  _ohm_cell(a.get("r"), int(a.get("rFigures") or 4), True)),
                         True, order + 1, detail=[["Read as", "R plus a reactance as L or C"]]))
        if a is None:
            xc = dash("1 kHz not in the sweep")
            xname = "Reactance at 1 kHz"
        elif _ok(a.get("lH")):
            xc, xname = PR.cell(a["lH"], *_si(a["lH"], "H"), "si", standing="measured"), "Inductance at 1 kHz"
        elif _ok(a.get("cF")):
            xc, xname = PR.cell(a["cF"], *_si(a["cF"], "F"), "si", standing="measured"), "Capacitance at 1 kHz"
        elif _ok(a.get("xBoundOhm")):
            t, u = ohms(a["xBoundOhm"])
            xc, xname = PR.cell(a["xBoundOhm"], "<" + t, u, "ohm", bound="<", standing="a bound", why="no reactance measurable"), "Reactance at 1 kHz"
        else:
            xc, xname = dash("not read: " + str(a.get("xWhy")) if a.get("xWhy") else "no reading"), "Reactance at 1 kHz"
        figs.append(_fig("x1k", xname, one(xc), True, order + 2, detail=[["Read as", "R plus a reactance as L or C"]]))
    if Z is not None:
        mn, mx = Z.get("min") or {}, Z.get("max") or {}
        figs.append(_fig("zMin", "|Z|, lowest", one(_ohm_cell(mn.get("ohm"), 4, True, where="at " + _hz(mn.get("hz")))), True, order + 3))
        figs.append(_fig("zMax", "|Z|, highest", one(_ohm_cell(mx.get("ohm"), 4, True, where="at " + _hz(mx.get("hz")))), False, order + 4,
                         detail=[["A loudspeaker's peak", "is its resonance"]]))
        figs.append(_fig("z20", "|Z| at 20 Hz", one(_ohm_cell(Z.get("z20"), 4, True)), False, order + 5))
        figs.append(_fig("z20k", "|Z| at 20 kHz", one(_ohm_cell(Z.get("z20k"), 4, True)), False, order + 6))
    return {"figures": figs, "kind": "tables", "tables": [], "columns": [[PART, "The part"]]}


def _ohm3(z: Any) -> Tuple[str, str]:
    """Ohms with a prefix to three significant figures, as the driver's tiles gave them (2400 as 2.4 kΩ)."""
    if not _ok(z):
        return DASH, ""
    r = float(f"{float(z):.3g}")
    k, u = (1e6, "MΩ") if r >= 1e6 else (1e3, "kΩ") if r >= 1000 else (1.0, "Ω") if r >= 1 else (1e-3, "mΩ")
    return T.sig(r / k, 3), u


def _si(v: float, unit: str) -> Tuple[str, str]:
    """A value with an SI prefix (core.js QA.si): 3 significant figures."""
    v = float(v)
    steps = ((1.0, ""), (1e-3, "m"), (1e-6, "µ"), (1e-9, "n"), (1e-12, "p"))
    i = next((j for j, (k, _) in enumerate(steps) if abs(v) >= k), len(steps) - 1)
    if i > 0 and abs(float(T.sig(v / steps[i][0], 3).replace(MINUS, "-"))) >= 1000:      # (0.9998 µF reads 1 µF, never 1000 nF)
        i -= 1
    return T.sig(v / steps[i][0], 3), steps[i][1] + unit


# -- Common-mode rejection -------------------------------------------------------------------------------------------------

def _mains_of(got: Dict[str, Any], res: Dict[str, Any]) -> float:
    """The mains frequency the run was made on (its own Noise & hum setting), else the one set now."""
    s = got.get("settings") if isinstance(got.get("settings"), dict) else {}
    m = ((s or {}).get("noise") or {}).get("mains")
    if _ok(m):
        return float(m)
    return float(got.get("mains") or 60)


def _cmrr(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    pl = _played(res)
    G = res.get("graph") or {}
    f = G.get("f") or []
    figs: List[Dict[str, Any]] = []
    iec = str(res.get("method") or "").startswith("IEC")

    def on(c):
        return c in pl and isinstance(C.get(c), dict)

    def per(fn):
        return {c: (fn(c, C[c]) if on(c) else dash("no reading") if c in pl else idle()) for c in "LR"}

    def hummed(c, hz):
        g = G.get(c) or {}
        return any(_ok(h) and _ok(hz) and abs(float(h) - float(hz)) < 0.01 for h in list(g.get("hum") or []) + list(g.get("mainsOther") or []))

    def more(v):
        return ">" + _m(PR._outward(float(v), 0, False), 0)

    def lowest(c, x):
        w = x.get("worst") if isinstance(x.get("worst"), dict) else None
        if w is None:
            if _ok(x.get("floorWorst")):
                return PR.cell(float(x["floorWorst"]), more(x["floorWorst"]), "dB", "db", bound=">", standing="a bound",
                               why="the leak is below the noise")
            return dash("no reading")
        if w.get("bound"):
            if w.get("nearFloor"):
                k = w.get("counted") or 1
                why = f"near the floor: the lowest of {k} readings, ±2 dB each" if k > 1 else "near the floor: one reading, ±2 dB"
                return PR.cell(float(w["db"]), more(w["db"]), "dB", "db", bound=">", standing="a bound", why=why)
            if w.get("noneClear"):
                why = f"no one tone stands clear: the lowest of {w.get('counted')} readings, ±{float(w.get('spread') or 0):.1f} dB each"
                return PR.cell(float(w["db"]), more(w["db"]), "dB", "db", bound=">", standing="a bound", why=why)
            hum = hummed(c, w.get("hz"))
            return PR.cell(float(w["db"]), more(w["db"]), "dB", "db", bound=">", standing="a bound",
                           why="a bound: the hum there" if hum else "nothing came through there", where="at " + _hz(w.get("hz")))
        dp = int(w["dp"]) if _ok(w.get("dp")) else 1
        return PR.cell(float(w["db"]), _m(w["db"], dp), "dB", "db", standing="measured", where="at " + _hz(w.get("hz")))

    AT_HZ = {"at50": 50.0, "at60": 60.0, "at1k": 1000.0, "at10k": 10000.0, "at20k": 20000.0}

    def at(key):
        def cell(c, x):
            a = x.get(key) if isinstance(x.get(key), dict) else None
            if a is None:
                hz = AT_HZ.get(key)
                inside = bool(f) and hz is not None and float(f[0]) / 1.06 <= hz <= float(f[-1]) * 1.06
                return dash("not read: a tone beside it was left out" if inside else "outside the sweep")
            if not _ok(a.get("db")):
                if not _ok(a.get("floor")):
                    return dash("no reading")
                if a.get("hum") or any(hummed(c, t) for t in a.get("tones") or []):
                    return PR.cell(float(a["floor"]), more(a["floor"]), "dB", "db", bound=">", standing="a bound", why="a bound: the hum at a tone beside it")
                if a.get("mixed"):
                    return PR.cell(float(a["floor"]), more(a["floor"]), "dB", "db", bound=">", standing="a bound",
                                   why="the leak at one tone beside it is below the noise")
                return PR.cell(float(a["floor"]), more(a["floor"]), "dB", "db", bound=">", standing="a bound", why="the leak is below the noise")
            dp = int(a["dp"]) if _ok(a.get("dp")) else 1
            tones = [t for t in a.get("tones") or [] if _ok(t)]
            hz = AT_HZ.get(key)
            on_it = [t for t in tones if hz and abs(float(t) / hz - 1) < 0.005]
            return PR.cell(float(a["db"]), _m(a["db"], dp), "dB", "db", standing="measured",
                           where=("at " + _hz(on_it[0])) if on_it else _between(*tones) if len(tones) == 2 else "")
        return per(cell)
    mains = _mains_of(got, res)
    method = ("IEC 60268-3's: 10 Ω in series with each leg in turn, the lower rejection of the two" if iec else "a balanced source")
    # the kinds of bound the channels' lowest readings are, each said (the old tile's footnote)
    kinds = []
    for c in pl:
        w = (C.get(c) or {}).get("worst") if isinstance((C.get(c) or {}).get("worst"), dict) else None
        k = ("floor" if w is None and _ok((C.get(c) or {}).get("floorWorst")) else None if w is None or not w.get("bound") else
             "near" if w.get("nearFloor") else "clear" if w.get("noneClear") else "hum" if hummed(c, w.get("hz")) else "floor")
        if k and k not in kinds:
            kinds.append(k)
    bound_said = {"floor": "the floor there with the threshold on it", "hum": "the reading where the hum there was in it",
                  "near": "near the floor, the lowest reading less its scatter",
                  "clear": "where no one tone stands clear, the lowest reading less its scatter"}
    worst_detail = [["Read over", "the sweep: the least the input rejects"], ["Method", method]] + (
        [["A bound, “>”", "; or ".join(bound_said[k] for k in ("floor", "hum", "near", "clear") if k in kinds)]] if kinds else [])
    ws = [((C.get(c) or {}).get("worst") or {}) for c in pl if on(c)]
    short = ("near the floor, ±2 dB each" if ws and all(w.get("nearFloor") for w in ws) else
             "no one tone stands clear" if ws and all(w.get("noneClear") for w in ws) else "")
    band = f"{_hz(f[0])} to {_hz(f[-1])}" if f and _ok(f[0]) and _ok(f[-1]) else "the sweep"
    worst_detail[0] = ["Read over", f"{band}: the least the input rejects"]
    short = "; ".join(x for x in (short, f"over {band}" if f else "", "IEC's 10 Ω imbalance" if iec else "") if x)
    figs.append(_fig("worst", "CMRR, lowest", per(lowest), True, 1, detail=worst_detail, short=short,
                     table=None, rows=_rows_at(f, [((C.get(c) or {}).get("worst") or {}).get("hz") for c in pl if not ((C.get(c) or {}).get("worst") or {}).get("noneClear") and not ((C.get(c) or {}).get("worst") or {}).get("nearFloor")])))
    mkey = "at50" if mains == 50 else "at60"
    figs.append(_fig("atMains", f"CMRR at {T.sig(mains)} Hz", at(mkey), True, 2,
                     detail=[["The mains frequency", "what hum on the cable meets"], ["Read", "between the tones either side, or at a tone where one lies on it"], ["Method", method]]))
    figs.append(_fig("at1k", "CMRR at 1 kHz", at("at1k"), True, 3, detail=[["Read", "between the tones either side, or at a tone where one lies on it"], ["Method", method]]))
    figs.append(_fig("at10k", "CMRR at 10 kHz", at("at10k"), True, 4,
                     detail=[["Read", "between the tones either side, or at a tone where one lies on it"], ["Electronically balanced inputs", "fall 6 dB an octave up here"], ["Method", method]]))
    figs.append(_fig("at20k", "CMRR at 20 kHz", at("at20k"), False, 5, detail=[["Read", "between the tones either side, or at a tone where one lies on it"], ["Method", method]]))
    other = "at60" if mkey == "at50" else "at50"
    figs.append(_fig("atOther", f"CMRR at {'60' if other == 'at60' else '50'} Hz", at(other), False, 6,
                     detail=[["Read", "between the tones either side, or at a tone where one lies on it"], ["Method", method]]))
    figs.append(_fig("counted", f"Tones that came through, of {len(f)}", per(lambda c, x: PR.cell(x.get("counted"), str(int(x["counted"])), "", "count", standing="measured")
                                                                         if _ok(x.get("counted")) else dash("no reading")), False, 7,
                     detail=[["Came through", "clear of the floor in the common-mode pass; the rest are bounds"]] + _retake_words(res)))
    if _ok(res.get("cmDriveDb")):
        figs.append(_cnt(_fig("cmDrive", "Common-mode drive, against the differential", {"LR": PR.cell(float(res["cmDriveDb"]), _sg(res["cmDriveDb"], 2) + " dB", "", "word",
                                                                             word=_sg(res["cmDriveDb"], 2) + " dB")},
                              False, 8, detail=[["Against", "the differential pass's input: taken into account"]])))
    table = _cmrr_table(res, pl, iec)
    SW._with_missing(table, res, "f", _hz)
    SW._said_once(table)
    _no_empty_note(table)
    return {"figures": figs, "steps": table, "kind": "sweep", "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}


def _cmrr_table(res: Dict[str, Any], pl: str, iec: bool) -> Dict[str, Any]:
    """Every tone a row: the rejection (a bound, "more than", where nothing came through clear of the floor or the hum
    was in the reading), and the two passes' gains it was worked out from; with IEC's method, the balanced source's
    rejection and each leg's beside it."""
    G = res.get("graph") or {}
    f = G.get("f") or []
    groups = [("CMRR", "cmrr"), ("Differential gain", "gainDiff"), ("Common-mode gain", "gainCm")]
    if iec:
        groups = [("CMRR, lower leg", "cmrr"), ("Balanced source", "cmrrBalanced"), ("10 Ω in +", "cmrrPlus"), ("10 Ω in −", "cmrrMinus")]
    chans = [c for c in "LR" if c in pl] or ["L", "R"]
    head, top, numeric = ["Frequency"], [["", 1]], []
    for g, _ in groups:
        top.append([g, len(chans)])
        for c in chans:
            numeric.append(len(head))
            head.append(c)
    head.append("Note")
    top.append(["", 1])
    rows, flags = [], []
    again = [float(x) for x in res.get("retaken") or [] if _ok(x)]
    for i, hz in enumerate(f):
        row = [_hz(hz)]
        notes = []
        for g, key in groups:
            at = len(row)
            for c in chans:
                g_c = G.get(c) or {}
                arr = g_c.get(key) or []
                v = arr[i] if i < len(arr) else None
                if c not in pl:
                    row.append(DASH)
                elif key == "cmrr" and not _ok(v):
                    fl = (g_c.get("floor") or [None] * (i + 1))[i] if i < len(g_c.get("floor") or []) else None
                    row.append(("> " + _db(PR._outward(float(fl), 0, False), 0)) if _ok(fl) else DASH)
                    hum = any(_ok(h) and abs(float(h) - float(hz)) < 0.01 for h in list(g_c.get("hum") or []) + list(g_c.get("mainsOther") or []))
                    if hum and f"{c}: a bound, the hum in it" not in notes:
                        notes.append(f"{c}: a bound, the hum in it")
                elif _ok(v):
                    dp = ((g_c.get("dp") or [None] * (i + 1))[i] if i < len(g_c.get("dp") or []) else None) if key in ("cmrr", "cmrrBalanced", "cmrrPlus", "cmrrMinus") else 2
                    row.append(_db(v, 1 if dp is None else int(dp), signed=key.startswith("gain")))
                elif key in ("cmrrBalanced", "cmrrPlus", "cmrrMinus") and isinstance(g_c.get(key), list):
                    # (a pass that read nothing clear of its floor: the run keeps no floor of that pass, so no bound
                    # can be printed; said so, never a bare dash)
                    row.append("nothing through")
                else:
                    row.append(DASH)
            # (the channels of one reading written to one place: app.figs)
            vals = [((G.get(c) or {}).get(key) or [None] * (i + 1))[i] if i < len((G.get(c) or {}).get(key) or []) else None for c in chans]
            row[at:] = FG.pair_texts(row[at:], vals)
        if _ok(hz) and any(abs(a - float(hz)) <= max(1e-3 * float(hz), 0.01) for a in again):
            notes.append("read again")
        row.append("; ".join(notes))
        rows.append(row)
        flags.append(notes)
    return {"title": "Every tone", "head": head, "top": top, "numeric": numeric, "rows": rows, "flags": flags,
            "axis": list(f), "said": [_hz(x) for x in f], "unit": "Hz"}


# == hover lines (at most twelve words) and each figure's (i): two or three sentences about it only, from the code =========
HELP = {
    "pmHigh": ("The loop's phase short of 180° where its gain crosses 0 dB.", "card_fr_margins"),
    "pmLow": ("The same margin below the band, where the gain crosses 0 dB.", "card_fr_margins"),
    "gmHigh": ("The loop gain under 0 dB where its phase reaches −180°.", "card_fr_margins"),
    "gmLow": ("The loop gain under 0 dB where its phase reaches +180°.", "card_fr_margins"),
    "loop1k": ("The loop gain at 1 kHz, and the feedback it gives.", "card_fr_loop"),
    "closest": ("The loop gain's nearest approach to −1: both margins in one figure.", "card_fr_loop"),
    "gain1k": ("The output over what the generator played, at 1 kHz.", "card_fr_gain"),
    "lOverR1k": ("The left input over the right, at 1 kHz.", "card_fr_gain"),
    "lo3": ("Where it falls 3 dB at the bottom, or past the sweep.", "card_fr_corners"),
    "hi3": ("Where it falls 3 dB at the top, or past the sweep.", "card_fr_corners"),
    "lo1": ("Where it strays 1 dB at the bottom, or past the sweep.", "card_fr_corners"),
    "hi1": ("Where it strays 1 dB at the top, or past the sweep.", "card_fr_corners"),
    "departure": ("The response's furthest point from the reference frequency, signed.", "card_fr_flat"),
    "flatMin": ("The lowest the response falls against the reference frequency.", "card_fr_flat"),
    "flatMax": ("The highest the response rises against the reference frequency.", "card_fr_flat"),
    "withinLo": ("The lowest frequency the response stays inside the limit.", "card_fr_within"),
    "withinHi": ("The highest frequency the response stays inside the limit.", "card_fr_within"),
    "match1k": ("Right against left at 1 kHz.", "card_fr_match"),
    "matchMax": ("The largest difference between the channels, and where.", "card_fr_match"),
    "phaseApart": ("The largest phase difference between the channels, and where.", "card_fr_match"),
    "phaseApart10k": ("The phase difference between the channels at 10 kHz.", "card_fr_match"),
    "phase20": ("The phase at 20 Hz, the analyzer's delay taken out.", "card_fr_phase"),
    "phase20k": ("The phase at 20 kHz, the analyzer's delay taken out.", "card_fr_phase"),
    "gd20": ("How late 20 Hz arrives, from the phase's slope.", "card_fr_phase"),
    "sweepThd": ("H2 to H5 at 1 kHz, from the log sweep's own harmonics.", "card_fr_thd"),
    "coherence": ("How much of the output answers the noise played: 1 is all.", "card_fr_coherence"),
    "stepRise": ("The step response's rise time, 10 % to 90 %.", "card_fr_step"),
    "delay": ("The time from the analyzer's outputs back to its inputs.", "card_fr_delay"),
    "averages": ("The noise method's averages in effect, its blocks' overlap counted.", "card_fr_averages"),
    "steps": ("How many tones the run read; any read again or left out.", "card_points"),
    "z1k": ("The output's impedance at 1 kHz, from the two loads.", "card_zout_z"),
    "df1k": ("The nominal load over the output impedance, at 1 kHz.", "card_zout_df"),
    "worst": ("The highest output impedance across the sweep, and where.", "card_zout_z"),
    "zLo": ("The output impedance at the sweep's lowest tone.", "card_zout_z"),
    "zHi": ("The output impedance at the sweep's highest tone.", "card_zout_z"),
    "speaker": ("How far the response into the loudspeaker moves, highest to lowest.", "card_zout_speaker"),
    "seriesR": ("The output as R in series with L: its resistance.", "card_zout_rl"),
    "seriesL": ("The output as R in series with L: its inductance.", "card_zout_rl"),
    "change1k": ("How much the level moved between the two loads, at 1 kHz.", "card_zout_change"),
}
HELP_INPUT = {
    "z1k": ("The input's impedance at 1 kHz, through the series resistor.", "card_zin_z"),
    "rp": ("The input as R with C across it: its resistance.", "card_zin_rc"),
    "cp": ("The input as R with C across it: its capacitance.", "card_zin_rc"),
    "zLo": ("The input's impedance at the sweep's lowest tone.", "card_zin_z"),
    "zHi": ("The input's impedance at the sweep's highest tone.", "card_zin_z"),
    "change1k": ("How much the level fell with the resistor in, at 1 kHz.", "card_zin_change"),
}
HELP.update({
    "f1": ("Where |Z| has fallen to √r0 × Re below the resonance.", "card_ts"),
    "f2": ("Where |Z| has fallen to √r0 × Re above the resonance.", "card_ts"),
    "qms": ("The driver's mechanical damping, Qms.", "card_ts"),
    "qes": ("The driver's electrical damping, Qes.", "card_ts"),
    "r0": ("Zmax over Re, from which the Qs are read.", "card_ts"),
    "sd": ("The cone's area, as typed, for Vas.", "card_ts_mass"),
    "phase1k": ("The part's phase at 1 kHz.", "card_imp_z"),
    "dfMin": ("The damping factor's lowest across the sweep.", "card_zout_df"),
    "speakerMax": ("The response into the loudspeaker at its highest, and where.", "card_zout_speaker"),
    "speakerMin": ("The response into the loudspeaker at its lowest, and where.", "card_zout_speaker"),
    "feedback1k": ("The feedback the loop gives at 1 kHz.", "card_fr_loop"),
    "peaking": ("How far the response peaks where the loop comes closest to −1.", "card_fr_loop"),
    "lOverRMax": ("The left input over the right, at its largest across the band.", "card_fr_gain"),
    "sweepThdMax": ("The sweep's own H2 to H5 at their highest, and where.", "card_fr_thd"),
    "coherenceMin": ("The coherence at its lowest, and where.", "card_fr_coherence"),
    "stepOvershoot": ("How far the step response overshoots.", "card_fr_step"),
    "stepRing": ("The frequency the step response rings at.", "card_fr_step"),
    "stepSag": ("How far the step response's top sags.", "card_fr_step"),
    "fs": ("The driver's resonance: the |Z| peak, where the phase crosses zero.", "card_ts"),
    "qts": ("The driver's total damping, mechanical and electrical together.", "card_ts"),
    "re": ("The driver's DC resistance: typed, or the curve's lowest |Z|.", "card_ts"),
    "zmax": ("|Z| at the resonance, and its ratio to Re.", "card_ts"),
    "vas": ("The air volume as stiff as the suspension, from the added mass.", "card_ts_mass"),
    "mms": ("The cone's moving mass, from the added mass.", "card_ts_mass"),
    "cms": ("The suspension's compliance, from the added mass.", "card_ts_mass"),
    "departure": ("How far the curve's sides depart from an inductance-free driver's.", "card_ts"),
    "r1k": ("The part at 1 kHz: its series resistance.", "card_imp_series"),
    "x1k": ("The part at 1 kHz: its series reactance, as L or C.", "card_imp_series"),
    "zMin": ("The lowest |Z| across the sweep, and where.", "card_imp_z"),
    "zMax": ("The highest |Z| across the sweep, and where.", "card_imp_z"),
    "z20": ("|Z| at 20 Hz.", "card_imp_z"),
    "z20k": ("|Z| at 20 kHz.", "card_imp_z"),
})
# the Impedance page's |Z| at 1 kHz is the part's, not an output's
IMP_HELP = {"z1k": ("The part's |Z| at 1 kHz, and its phase.", "card_imp_z")}
CMRR_HELP = {
    "worst": ("The least the input rejects, anywhere in the sweep.", "card_cmrr"),
    "atMains": ("The rejection at the mains frequency: what hum on the cable meets.", "card_cmrr"),
    "at1k": ("The rejection at 1 kHz, read between the tones either side.", "card_cmrr"),
    "at10k": ("The rejection at 10 kHz, read between the tones either side.", "card_cmrr"),
    "at20k": ("The rejection at 20 kHz, read between the tones either side.", "card_cmrr"),
    "atOther": ("The rejection at the other mains frequency.", "card_cmrr"),
    "counted": ("How many tones came through clear of the floor.", "card_cmrr_counted"),
    "cmDrive": ("The common-mode pass's input against the differential one's.", "card_cmrr_counted"),
}


def help_of(m: str, fid: str, inp: bool = False) -> Tuple[str, Optional[str]]:
    base = re.sub(r"[:#].*$", "", fid)
    if m == "cmrr":
        return CMRR_HELP.get(base) or HELP.get(base) or ("", None)
    if m == "imp":
        return IMP_HELP.get(base) or HELP.get(base) or ("", None)
    if m == "zout" and inp:
        return HELP_INPUT.get(base) or HELP.get(base) or ("", None)
    return HELP.get(base) or ("", None)


CARD_TOPICS = {
    "card_fr_margins": ("Phase and gain margins", "Where the loop gain falls through 0 dB, how far its phase still is from "
                        "±180°: the phase margin, read above the band and again below it. Where the phase reaches ±180°, how "
                        "far under 0 dB the gain is: the gain margin. 45° and 6 dB or more are comfortable; a small margin "
                        "below the band means motorboating."),
    "card_fr_loop": ("Loop gain", "The loop gain at 1 kHz and the feedback it gives, read from the response measured as the "
                     "loop's own gain (the inversion taken out where the loop inverts). Closest to −1 sums up both margins: "
                     "over 0.7 is comfortable, under 0.4 rings."),
    "card_fr_gain": ("Gain at 1 kHz", "The output over what the generator played, at 1 kHz, the analyzer's own path taken "
                     "out. With the right input as the reference it is the left input over the right instead."),
    "card_fr_corners": ("Bandwidth corners", "Where the response has fallen 3 dB below the passband (its median, or the "
                        "gain at the reference frequency as Bandwidth reference says), read outward from the reference frequency at each end; "
                        "and where it first strays 1 dB either way. A corner past the sweep's end is a bound: beyond the "
                        "first or last frequency played."),
    "card_fr_flat": ("Response, lowest and highest", "How far the gain moves from its value at the reference frequency, "
                     "lowest and highest, over the part of 20 Hz to 20 kHz the run covers, on the curve as drawn. The "
                     "largest departure is whichever lies further, signed, and is what a limit set on it grades."),
    "card_fr_within": ("Inside the limit", "The frequencies between which the response stays within the flatness limit of "
                       "its gain at the reference frequency, read outward from it on the curve as drawn. A bound is past "
                       "the sweep's end."),
    "card_fr_match": ("Channel match", "Right against left from the same run: the gain at 1 kHz and the largest "
                      "difference across the band, with where; and the phase between them, largest and at 10 kHz, what sets "
                      "the stereo image. Each needs both channels played."),
    "card_fr_phase": ("Phase and group delay", "The phase at the band's ends, the analyzer's own delay taken out, and how "
                      "late 20 Hz arrives from the phase's slope. Where the sweep's points don't reach 20 Hz or 20 kHz, "
                      "the reading is taken at the nearest point and says where."),
    "card_fr_thd": ("THD from the sweep", "A log sweep carries its own harmonics, each landing ahead of the response after "
                    "deconvolution: H2 to H5 at 1 kHz, added. Where none stands above the sweep's noise the figure is a "
                    "bound, the sum of what each could hide there."),
    "card_fr_coherence": ("Coherence", "With noise as the stimulus, how much of the output is a response to what went in, "
                          "from 0 to 1: its mean over the band, and its lowest with where. Less than 1 is noise, hum or "
                          "distortion the stimulus does not explain."),
    "card_fr_step": ("Step response", "The response to a step worked out from the log sweep: its rise from 10 % to 90 %, "
                     "how far it overshoots, any ringing and sag. A flat device reads the figure given beside it here, set by "
                     "the sweep's own bandwidth."),
    "card_fr_delay": ("Delay, outputs to inputs", "The time from the analyzer's outputs back to its inputs as the sweep or "
                      "noise finds it, where the impulse response peaks; what the device adds beyond the analyzer's own. "
                      "The stepped method takes the analyzer's own as known and doesn't measure it."),
    "card_fr_averages": ("Averages in effect", "The noise method's blocks are averaged; overlapping blocks count for fewer "
                         "than their number. Each channel's averages in effect, with the overlap."),
    "card_points": ("Tones", "How many tones the stepped run read. A tone whose first reading missed what was asked for is "
                    "read again after a longer dwell, or left out of the curve and of any grade."),
    "card_zout_z": ("Output impedance", "The output's Thevenin impedance, from how far the level moves between the "
                    "passes' loads (one may be no load), the analyzer's input across them taken into account. It is given at 1 kHz, at the sweep's lowest "
                    "and highest tones, and at its largest, with where."),
    "card_zout_df": ("Damping factor", "The nominal load over the output impedance at 1 kHz, and its lowest across the sweep. It is worked "
                    "out from the complex |Z| or from the two levels alone, as the run's Damping factor from says."),
    "card_zout_speaker": ("Into a loudspeaker", "The divider this output's impedance makes with the loudspeaker chosen, the output's own response in. "
                         "The figure is how far the level into it moves across the sweep, highest to lowest, against its value "
                         "at 1 kHz or the frequency named."),
    "card_zout_rl": ("Series R and L", "The output as a resistor in series with an inductor, the best fit to the sweep. R is the median "
                    "resistance up to 2 kHz, L from the reactance across the whole sweep."),
    "card_zout_change": ("Level change", "How much the level moved when the load was swapped, at 1 kHz: what every other "
                         "figure is worked out from. Hundredths of a dB mean an impedance too small for these loads."),
    "card_zin_z": ("Input impedance", "What a source driving the device's input sees, from how far the level falls with the series resistor "
                  "in. It is given at 1 kHz and at the sweep's ends, falling toward the top as the capacitance across "
                  "it takes over."),
    "card_zin_rc": ("Input resistance and capacitance", "The input as a resistance with a capacitance across it, the best fit to the sweep. The resistance "
                   "comes from the low frequencies, the capacitance from how the impedance falls."),
    "card_zin_change": ("Level change", "How much the level fell with the series resistor in, at 1 kHz. About −6 dB is ideal; a few "
                       "hundredths, or tens of dB, want a resistor nearer the input's impedance."),
    "card_ts": ("A driver's parameters", "A driver's parameters, read from the impedance curve where it shows a resonance. The resonance fs is the |Z| peak, "
               "where the phase crosses zero; Re is typed or the curve's lowest |Z|; Zmax, r0 = Zmax ÷ Re, f1 and f2 "
               "either side of fs give Qms, Qes and Qts."),
    "card_ts_mass": ("From the added mass", "A run with a mass on the cone, paired with the project's last free-air run before it. Together they "
                    "give the moving mass, the compliance and, with the cone's area typed, the equivalent volume Vas."),
    "card_imp_z": ("Impedance", "The part's |Z| through the series resistor, the analyzer's input across it taken off. It is given at "
                  "1 kHz with its phase, at 20 Hz and 20 kHz, and at its lowest and highest across the sweep, with "
                  "where."),
    "card_imp_series": ("As a series circuit at 1 kHz", "The part at 1 kHz as a resistance in series with an inductance or a "
                        "capacitance. A reactance within its own noise is named neither: a bound it lies below."),
    "card_cmrr": ("Common-mode rejection", "How much less comes out for the same voltage on both legs than across them: the "
                  "lowest across the sweep, and at the mains, 1 kHz and 10 kHz, read between the tones either side. Where "
                  "nothing came through clear of the floor, or the hum was in the reading, the figure is a bound."),
    "card_cmrr_counted": ("The common-mode pass", "How many tones came through clear of the floor in the common-mode pass; the others are bounds. "
                         "Beside it, how much lower that pass drives the input than the differential one, which is taken into "
                         "account."),
}


def card_topics() -> Dict[str, Dict[str, Any]]:
    """Every card topic of these pages as app/ui/help.json holds it (a test holds the two the same), titled by its page."""
    page = lambda k: ("Frequency response" if k.startswith("card_fr") else "Output impedance" if k.startswith("card_zout")
                      else "Input impedance" if k.startswith("card_zin") else "Impedance" if k.startswith(("card_imp", "card_ts"))
                      else "Common-mode rejection" if k.startswith("card_cmrr") else "Stepped runs")      # noqa: E731
    return {k: {"title": f"{page(k)}: {t}", "paras": [p]} for k, (t, p) in CARD_TOPICS.items()}


# what a check of these pages kept without an id bears on, by the id its words are read as: the figures it can move
AFFECTS = {"fr.clipped": ["*"], "zout.clipped": ["*"], "imp.clipped": ["*"], "cmrr.clipped": ["*"],
           "fr.clipped_tones": ["flatMin", "flatMax", "lo3", "hi3", "lo1", "hi1"], "fr.reference_missing": ["*"],
           "fr.late": ["*"], "fr.late_averages": ["*"], "fr.phase_unfollowed": ["gd20"],
           "fr.short_sweep": ["flatMin", "flatMax", "lo3", "lo1"], "fr.cal_missing": ["*"], "fr.cal_other": ["*"],
           "fr.corr_missing": ["*"], "fr.corr_cancels": ["*"], "fr.ref_outside": ["flatMin", "flatMax", "lo3", "hi3", "lo1", "hi1"],
           "fr.stopped": ["*"], "zin.small_drop": ["*"], "zin.large_drop": ["*"], "zout.no_speaker": ["speaker"],
           "zout.speaker_cover": ["speaker"], "zout.speaker_ref": ["speaker"], "zout.capacitance": ["zHi", "worst"],
           "zout.load_unchanged": ["*"], "zout.loads_reversed": ["*"], "imp.capacitance": ["z20k", "zMax"], "imp.far": [],
           "ts.resolution": ["qts", "zmax"], "ts.inductance": ["qts"], "ts.re_low": ["qts", "re"],
           "cmrr.hum": ["worst", "atMains", "at1k", "at10k", "at20k", "atOther"], "cmrr.not_rewired": ["*"],
           "cmrr.nothing_through": [], "cmrr.iec": []}


# the checks that say the analyzer's input clipped for the whole run (a stepped response's tones that clipped are left
# out of its curve: its other figures stand)
CLIPPED_RUN = ("fr.clipped", "zout.clipped", "imp.clipped", "cmrr.clipped")


# == notices: one a cause, most severe first, each the fault found, the run's own figures, the one thing that helps ======
NOTICE_HEAD = {
    "fr.clipped": "The input clipped during the sweep", "zout.clipped": "The input clipped in a pass",
    "imp.clipped": "The input clipped", "cmrr.clipped": "The input clipped",
    "fr.reference_missing": "No L over R: the readings are of L against the generator",
    "fr.late": "The device's response outlasted the recording", "zout.loads_reversed": "The level moved the wrong way for the second load",
    "fr.clipped_tones": "Tones that clipped the input are left out of the curve",
    "fr.phase_unfollowed": "The phase turns too far between two tones", "fr.short_sweep": "The sweep is too short to gate its harmonics out",
    "zin.large_drop": "The level fell a great deal with the resistor in", "zout.load_unchanged": "The level barely moved between the loads",
    "zout.capacitance": "No capacitance typed for a high output impedance", "imp.capacitance": "No capacitance typed for the jig's node",
    "ts.resolution": "The resonance's peak spans few of the sweep's steps", "cmrr.not_rewired": "The second pass read about what the first did",
    "mains.other": "Hum at another mains frequency than the one set", "sweep.points_left_out": "Tones left out of the curve",
}


def notices(m: str, table: Dict[str, Any], checks: List[Dict[str, Any]], p: Dict[str, Any], res: Dict[str, Any],
            names: Dict[str, str]) -> List[Dict[str, Any]]:
    """These pages' notices, one a cause, failed first: a failed check, by the fault it found and what to do first; a
    check that is not confirmed and has one thing that helps, by its fault and that thing. A note that changes nothing a
    person can act on is its row in the checks, never a notice."""
    rows = table["run"] + table["tone"]
    out: List[Dict[str, Any]] = []

    def row_of(k):
        return next((r for r in rows if k["id"] in r["members"]), None)
    for k in checks:
        cid = str(k["id"]).rsplit(":", 1)[0]
        if k["label"] in ("confirmed", "noted", "none"):
            continue
        failed = k["verdict"] == "failed"
        if not failed and not k.get("do"):
            continue
        head = NOTICE_HEAD.get(cid) or (str(k.get("whyWords") or "").split(":")[0].rstrip(".") or k["name"])
        if cid == "sweep.points_left_out":
            n = len([x for x in res.get("missing") or [] if isinstance(x, dict)])
            head = f"{n} tone{'s' if n != 1 else ''} left out of the curve" if n else head
        nid = "notice:" + cid
        if any(x["id"] == nid for x in out):
            continue
        do = str(k.get("do") or "")
        r = row_of(k)
        said = f"{head}: no figure here is the device's" if cid in CLIPPED_RUN and failed else head   # (said once, here)
        out.append({"id": nid, "level": "bad" if failed else "warn", "cause": "failed" if failed else cid, "head": head,
                    "text": PR._shorten(f"{said}. {do}" if do else f"{said}."), "rows": [r["id"]] if r else [], "action": None})
    out.sort(key=lambda n: 0 if n["level"] == "bad" else 1)
    covered = {i for x in out for i in x["rows"]}
    for r in rows:
        r["notice"] = r["id"] in covered
    return out
