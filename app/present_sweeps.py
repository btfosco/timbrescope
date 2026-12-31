"""The three stepped sweeps (Frequency sweep, Level sweep, Crosstalk sweep) as app.present builds a page: their figures
(the cards' and every other), every step as a row of one table, their checks and their notices, from either source (a
run from the analyzer's generator, or a DAC fed test signals). It is app.present's own adapter for these pages, built
on its pieces (cell, _figure, the check table, the verdict line): the window draws what it gives with the one page code
(app/ui/js/present.js).

The rule is app.present's: no claim moves. Every figure is a reading the run stored, copied with its bound and its
standing; where a card quotes a step (the worst THD+N, the gain's lowest), it is that step's stored reading. Counts are
counted from the run's figures. A word that cannot be made true for every run that can show it is left out."""
from __future__ import annotations

import contextvars
import math
import re
from decimal import ROUND_FLOOR, Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from dac import names as NM
from dac import text as T

from . import baseline as BL
from . import present as PR

DASH = "—"
MINUS = "−"


def _ok(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _m(v: float, dp: int) -> str:
    return PR._m(v, dp)


def _sg(v: float, dp: int) -> str:
    return PR._sg(v, dp)


def _db(v: Any, dp: int = 1, signed: bool = False, unit: str = "dB") -> str:
    """A figure with its unit, a fixed number of decimals (a column's), never "−0.0"."""
    if not _ok(v):
        return DASH
    t = (_sg if signed else _m)(float(v), dp)
    if float(t.replace(MINUS, "-").lstrip("+")) == 0:
        t = f"{0:.{dp}f}"
    return t + (" " + unit if unit else "")


def _lt(v: float, dp: int = 0, unit: str = "dB") -> str:
    """A bound, "<" and its figure rounded up (outward)."""
    return "< " + _db(PR._outward(float(v), dp, True), dp, unit=unit)


def _hz(f: Any) -> str:
    return PR._hz(f) if _ok(f) else DASH


def _hz_col(f: Any) -> str:
    """A step's frequency in a table's column: hertz to one decimal (one number of decimals a column)."""
    return (f"{float(f):.1f}" + " Hz") if _ok(f) else DASH


def _dbv(v: Any) -> str:
    return _db(v, 1, signed=True, unit="dBV")


def dash(why: str, standing: str = "not measured") -> Dict[str, Any]:
    return PR.cell(None, DASH, why=why, standing=standing)


def _figure(fid: str, name: str, per: Dict[str, Dict[str, Any]], card: bool, order: float, rows: Sequence[Any] = (),
            graded: bool = False, detail: Optional[List[List[str]]] = None, short: str = "",
            test_signal: str = "") -> Dict[str, Any]:
    f = PR._figure(fid, name, per, card, order, None, graded)
    f["rows"] = sorted(set(rows))                          # the steps this figure was read at (rows of the step table)
    f["detail"] = detail or []                              # [what, L, R] rows the Detail shows above the step table
    if short or test_signal:
        f["short"] = short or test_signal
    if test_signal:
        f["testSignal"] = test_signal                      # said on the card, and with the reasons in the figure's row
    return f


def _played(res: Dict[str, Any]) -> str:
    return str(res.get("channelsPlayed") or "LR")


# -- the steps a check was found at, as rows of the step table ------------------------------------------------------------

def step_tol(lists: Sequence[Sequence[Any]]) -> float:
    """The tolerance within which a point of one crosstalk direction and a point of the other are one step: a quarter
    of the closest two steps of either direction, relative, from 0.2 % to 1 %."""
    r = math.inf
    for xs in lists:
        v = sorted(float(x) for x in xs or [] if _ok(x) and float(x) > 0)
        r = min([r] + [b / a - 1 for a, b in zip(v, v[1:]) if b > a])
    return max(2e-3, min(0.01, r / 4))


def xtalk_rows(lr: Sequence[Any], rl: Sequence[Any], nominal: Sequence[Any] = ()) -> List[Dict[str, Any]]:
    """The rows of a crosstalk sweep, the one place that decides them (the table, the window's graph and the picture
    draw what it gives): [{"f", "lr", "rl"}], "lr" and "rl" the index of each direction's point on the row or None. A
    point of one direction is paired with at most one of the other, the closest within step_tol; two points of one
    direction are never one row. A row's frequency is the run's nominal step where it has one within the tolerance, else
    the L→R point's, else the R→L point's; rows in order of frequency."""
    a = [float(x) if _ok(x) and float(x) > 0 else None for x in lr or []]
    b = [float(x) if _ok(x) and float(x) > 0 else None for x in rl or []]
    tol = step_tol([[x for x in a if x], [x for x in b if x]])
    near = sorted((abs(x - y) / max(x, y), i, j) for i, x in enumerate(a) if x for j, y in enumerate(b) if y
                  and abs(x - y) <= tol * max(x, y))
    used_a, used_b, rows = set(), set(), []
    for _, i, j in near:
        if i not in used_a and j not in used_b:
            used_a.add(i)
            used_b.add(j)
            rows.append({"lr": i, "rl": j})
    rows += [{"lr": i, "rl": None} for i, x in enumerate(a) if x and i not in used_a]
    rows += [{"lr": None, "rl": j} for j, y in enumerate(b) if y and j not in used_b]
    noms = [float(x) for x in nominal or [] if _ok(x) and float(x) > 0]
    for r in rows:
        own = a[r["lr"]] if r["lr"] is not None else b[r["rl"]]
        hit = min(noms, key=lambda n: abs(n - own)) if noms else None
        r["f"] = hit if hit is not None and abs(hit - own) <= tol * max(hit, own) else own
    rows.sort(key=lambda r: (r["f"], r["lr"] is None))
    return rows


def _match(values: Sequence[float], want: float, rel: float = 2e-3) -> Optional[int]:
    """The index of the step whose value is `want` (a frequency to 0.2 %, a level to 0.01 dB)."""
    best = None
    for i, v in enumerate(values):
        if not _ok(v):
            continue
        tol = max(abs(float(v)) * rel, 0.01)
        if abs(float(v) - float(want)) <= tol and (best is None or abs(float(v) - want) < abs(float(values[best]) - want)):
            best = i
    return best


# == the analogue source ====================================================================================================

def analogue(m: str, res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    out = {"tvf": _tvf, "tvl": _tvl, "xtalk": _xtalk}[m](res, got)
    with_help(out["figures"])
    for f in out["figures"]:                           # (a hover this run's own figure needs: where it was read)
        if f.get("_hover"):
            f["hover"] = f.pop("_hover")
        if f.get("_topic"):
            f["topic"] = f.pop("_topic")
    for f in out["figures"]:
        f["quantity"] = QUANTITY.get(re.sub(r"[-\d]+$", "", f["id"]), f["id"])
    checks = [PR._analogue_check(i, c) for i, c in enumerate(res.get("checks") or [])]
    axis = out["steps"].pop("_place", None) or out["steps"].get("axis") or []      # (a left-out step's row too)
    # the steps whose rows say a harmonic is outside the band: the harmonics checks' evidence, as their notice counts them
    reach_rows = [i for i, fl in enumerate(out["steps"].get("flags") or [])
                  if (out["steps"].get("allRows") and any(re.match(r"H\d (outside|out of)", x) for x in out["steps"]["allRows"]))
                  or any(re.match(r"H\d (outside|out of)", x) for x in fl)]
    reach_given = False
    for k, c in zip(checks, res.get("checks") or []):
        rows_at = [_match(axis, float(a)) for a in (c.get("at") or []) if _ok(a)]
        extra = set(reach_rows) if k.get("family") == "reach" and not reach_given else set()
        reach_given = reach_given or bool(extra)       # (the rows once, on the first of them: a merged row shows each once)
        k["atRows"] = sorted({i for i in rows_at if i is not None} | extra)
        k["at"] = k["atNames"] = [out["steps"]["said"][i] for i in k["atRows"]]
        # what it bears on: a figure the producer named, read at one of the steps it names (a check of the whole run,
        # every step: where it names none)
        k["bears"] = [f["id"] for f in out["figures"] if _bears(c, k, f)]
        # (a note kept before notes said what they bear on: it may bear on any figure)
        k["material"] = c.get("level") == "bad" or k["verdict"] == "failed" or (
            k["verdict"] == "cannot tell" and any(f["card"] for f in out["figures"] if f["id"] in k["bears"])) or (
            c.get("level") == "warn" and not c.get("id")) or (
            # a warning that bears on no one figure is the whole run's (a lost block, a drive that fell short)
            c.get("level") == "warn" and not k["bears"] and k["verdict"] not in ("noted", "confirmed", "not applicable"))
        k["evidence"] = _check_evidence(k, out["steps"])
    _one_percent(out["figures"])
    _merge_shown(out["figures"])
    out.update(source="analogue", kind="sweep", checks=checks, stimuli=[])
    out["missing"] = [{"id": f["id"], "name": f["name"], "why": PR._one_why(f)} for f in out["figures"] if f["card"] and all(
        (x or {}).get("value") is None and (x or {}).get("standing") == "not measured" and not (x or {}).get("word")
        for x in f["per"].values())]
    return out


# the quantity a figure is a reading of, as a check's producer names what it bears on
QUANTITY = {"worstThdn": "thdn", "bestThdn": "thdn", "bestThdnAll": "thdn", "lowestThdn": "thdn", "thdnAt": "thdn",
            "worstTopThdn": "thdn", "thdnAtOne": "thdn", "thdFirst": "thd", "gainMin": "gain", "gainMax": "gain",
            "phaseFirst": "phase", "phaseLast": "phase", "levelFirst": "level", "gainDeparture": "gain", "worst": "xtalk",
            "at1k": "xtalk", "at10k": "xtalk", "near1k": "xtalk", "near10k": "xtalk", "worstFull": "xtalk", "top": "xtalk", "outAt": "level", "maxOut": "level", "ratio": "gain"}


def _bears(c: Dict[str, Any], k: Dict[str, Any], f: Dict[str, Any]) -> bool:
    """Whether a check bears on a figure: the producer named the figure, or the quantity it is a reading of, and where
    the check names its steps, the figure was read at one of them."""
    aff = [str(a).split(":")[0] for a in c.get("affects") or []]      # ("worst:L→R": the worst figure, one direction)
    if not aff or f.get("count"):
        return False
    if "*" not in aff and f["id"] not in aff and f.get("quantity") not in aff:
        return False
    if c.get("at") is None or not f.get("rows"):
        return True
    return bool(set(f["rows"]) & set(k.get("atRows") or []))


def _check_evidence(k: Dict[str, Any], steps: Dict[str, Any]) -> Dict[str, Any]:
    """A check's evidence: the steps it was found at, each a row of the step table (its first columns and its note),
    and its own words where it is of the whole run."""
    ev = dict(k.get("evidence") or {})
    if k.get("atRows"):
        ev["shown"] = {"head": list(steps["head"]), "top": steps.get("top"), "numeric": list(steps.get("numeric") or []),
                       "rows": [list(steps["rows"][r]) for r in k["atRows"]]}
        ev["head"], ev["rows"] = ev["shown"]["head"], ev["shown"]["rows"]
    return ev


# -- the frequency sweep ------------------------------------------------------------------------------------------------------

def _out(res: Dict[str, Any], st: Dict[str, Any], k: int) -> bool:
    """Whether a step's harmonic k is not wholly inside the band THD+N reads: app.engine's own test (its window's lobe
    across either edge)."""
    from . import engine as E
    if not _ok(st.get("f")):
        return False
    band = res.get("band") or [20.0, 20000.0]
    return E.harmonic_out_of_band({"f": float(st["f"]), "fft": st.get("fft")}, k, int(res.get("fs") or 48000), band,
                                  str(res.get("window") or "Hann"), int(st.get("fft") or 32768))


def _step_notes_tvf(res: Dict[str, Any], st: Dict[str, Any], played: str) -> List[str]:
    """What a step's row says beside its figures, from the step's own record."""
    notes = []
    reach = 0.45 * float(res.get("fs") or 48000)
    f = float(st.get("f") or 0)
    if st.get("overloaded"):
        notes.append("input overloaded: set aside")
    if st.get("settled") is False:
        notes.append("never settled")
    elif isinstance(st.get("tries"), int) and isinstance(st.get("_leastTries"), int) and st["tries"] > st["_leastTries"]:
        notes.append(f"read {st['tries']} times")
    prev = st.get("_prevRange")
    if _ok(prev) and _ok(st.get("inputRange")) and float(prev) != float(st["inputRange"]):
        notes.append(f"input range {_sg(st['inputRange'], 0)} dBV")
    if f and any(_ok(x) and abs(float(x) - f) <= max(1e-3 * f, 0.01) for x in res.get("retaken") or []):
        notes.append("read again")
    if f and 2 * f > reach:
        notes.append("H2 out of reach")
    elif f and _out(res, st, 2):
        notes.append("H2 outside the band")
    elif f and 3 * f > reach:
        notes.append("H3 out of reach")
    elif f and _out(res, st, 3):
        notes.append("H3 outside the band")
    if any((st.get(c) or {}).get("harmonicsUnread") and not (st.get(c) or {}).get("harmonicsBeside") for c in played):
        notes.append("too few FFT bins")
    if any((st.get(c) or {}).get("harmonicsBeside") for c in played):
        notes.append("skirt over harmonics")
    return notes


def _in_band(res: Dict[str, Any], st: Any) -> bool:
    """Whether a step's second and third harmonics both lie wholly in the band THD+N reads (app.engine's test)."""
    st = st if isinstance(st, dict) else {"f": st}
    return _ok(st.get("f")) and not _out(res, st, 2) and not _out(res, st, 3)


def _tvf(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    steps = [st for st in res.get("steps") or [] if isinstance(st, dict)]
    played = _played(res)
    outside = res.get("outside")
    figs: List[Dict[str, Any]] = []
    fs_ = [st.get("f") for st in steps]

    def at_row(f):
        return _match(fs_, f) if _ok(f) else None

    def per(fn) -> Dict[str, Dict[str, Any]]:
        return {c: (fn(c, C.get(c) or {}) if c in played and C.get(c) else dash("no reading") if c in played else dash("not playing"))
                for c in "LR"}

    # Worst THD+N: its step's own reading, where on the curve
    rows: List[int] = []

    def worst(c, x):
        v, f = x.get("worstThdn"), x.get("worstAt")
        if not _ok(v):
            return dash("no step read THD+N")
        i = at_row(f)
        if i is not None:
            rows.append(i)
        return PR.cell(v, _m(v, 1), "dB", "ratio", standing="measured", alt=PR._pct(v), where="at " + _hz(f))
    figs.append(_figure("worstThdn", "Worst THD+N", per(worst), True, 1, rows, graded=True))

    # Best THD+N: among the steps whose H2 and H3 lie in the band THD+N reads (a step whose harmonics leave the band
    # reads the noise alone there); the best over every step stays in "All results", said so
    rows = []

    def best(c, x):
        cand = [(st[c]["thdn"], i) for i, st in enumerate(steps) if isinstance(st.get(c), dict) and _ok(st[c].get("thdn"))
                and not st.get("overloaded") and _in_band(res, st)]
        if not cand:
            if steps and all(st.get("overloaded") for st in steps):
                return dash("every step overloaded the input", "clipped")
            if not any(_in_band(res, st) for st in steps):
                return dash("no step has H2 and H3 in the band")
            return dash("no step read THD+N")
        v, i = min(cand)
        rows.append(i)
        return PR.cell(v, _m(v, 1), "dB", "ratio", standing="measured", alt=PR._pct(v), where="at " + _hz(steps[i].get("f")))
    band = res.get("band") or [20, 20000]
    figs.append(_figure("bestThdn", "Best THD+N", per(best), True, 2, rows, short="where H2 and H3 are in the band",
                        detail=[["Read among", f"the steps whose H2 and H3 lie wholly in the band, {_hz(band[0])} to {_hz(band[1])}", ""]]))
    rows = []

    def best_all(c, x):
        v, f = x.get("bestThdn"), x.get("bestAt")
        if not _ok(v):
            return dash("no step read THD+N")
        i = at_row(f)
        if i is not None:
            rows.append(i)
        st = steps[i] if i is not None else {"f": f}
        why = "its H2 or H3 lies outside the band" if not _in_band(res, st) else ""
        return PR.cell(v, _m(v, 1), "dB", "ratio", standing="measured", alt=PR._pct(v), where="at " + _hz(f), why=why)
    figs.append(_figure("bestThdnAll", "Best THD+N, over every step", per(best_all), False, 30, rows))

    # Gain (or the response, from an outside source), lowest and highest: the steps that read them
    for fid, key, name, oname, order in (("gainMin", "gainMin", "Gain, lowest", "Response, lowest", 3),
                                         ("gainMax", "gainMax", "Gain, highest", "Response, highest", 4)):
        rows = []

        def gain(c, x, key=key):
            v = x.get(key)
            if not _ok(v):
                return dash("no reading")
            i = next((j for j, st in enumerate(steps) if isinstance(st.get(c), dict) and _ok(st[c].get("gain"))
                      and abs(float(st[c]["gain"]) - float(v)) < 5e-4 and not st.get("overloaded")), None)
            if i is not None:
                rows.append(i)
            return PR.cell(v, _sg(v, 3), "dB", "db", standing="measured", where=("at " + _hz(steps[i].get("f"))) if i is not None else "")
        ref = ((outside or {}).get("ref") or {}).get("hz") if outside else None
        f_ = _figure(fid, oname if outside else name, per(gain), True, order, rows,
                     detail=[["Against", (f"the tone at {_hz(ref)}" if _ok(ref) else "the reference tone") if outside else "the generator", ""]])
        if outside:                                      # (a level against the reference tone, never a gain)
            f_["_hover"] = f"The source's {'lowest' if key == 'gainMin' else 'highest'} level against its reference tone, and where."
            f_["_topic"] = "st_outside"
        figs.append(f_)

    first = steps[0] if steps else None
    last = steps[-1] if steps else None
    if outside:
        figs.append(_figure("levelFirst", "Level, first tone", {c: (PR.cell(first[c]["fundamental"], _m(first[c]["fundamental"], 2), "dBV", "level",
                                                                                 standing="measured", where="at " + _hz(first.get("f")))
                                                                       if c in played and first and isinstance(first.get(c), dict) and _ok(first[c].get("fundamental"))
                                                                       else dash("no reading") if c in played else dash("not playing")) for c in "LR"},
                            True, 5, [0] if first else []))
    else:
        for fid, key, name, st, order, row in (("phaseFirst", "phaseFirst", "Phase, first step", first, 5, 0),
                                               ("phaseLast", "phaseLast", "Phase, last step", last, 6, len(steps) - 1)):
            def ph(c, x, key=key, st=st):
                v = x.get(key)
                if not _ok(v):
                    return dash("no reading")
                return PR.cell(v, _sg(v, 2) + "°", "°", "deg", standing="measured", where=("at " + _hz(st.get("f"))) if st else "")
            figs.append(_figure(fid, name, per(ph), False, order, [row] if steps else [],
                                detail=[["Against", "the generator, the analyzer's delay taken out", ""]]))

    # THD at the first step: its reading, or its bound, or why there is none
    def thd_first(c, x):
        s0 = (first or {}).get(c) or {}
        v = x.get("thdFirst")
        lo = x.get("thdFirstLeftOut") or []
        if _ok(v):
            return PR.cell(v, _m(v, 1), "dB", "ratio", standing="measured", alt=PR._pct(v),
                           why=("H" + ", H".join(str(h) for h in lo) + " left out: on the mains") if lo else "")
        if s0.get("harmonicsUnread"):
            return dash("too few FFT bins at this step", "not measured")
        if lo:
            return dash("H" + ", H".join(str(h) for h in lo) + " left out: on the mains")
        if _ok(s0.get("thdBound")):
            b = float(s0["thdBound"])
            return PR.cell(b, "<" + _m(PR._outward(b, 1, True), 1), "dB", "ratio", bound="<", standing="below the noise",
                           why="no harmonic above the noise")
        return dash("no harmonic above the noise", "below the noise")
    figs.append(_figure("thdFirst", "THD, first step", per(thd_first), False, 7, [0] if steps else []))

    figs.append(_steps_figure(res, steps, 8, "frequencies"))
    figs.append(_band_figure(res, 31))
    table = _tvf_table(res, steps, played)
    _with_missing(table, res, "f", _hz_col)
    _said_once(table)
    _tries_once(table, steps)
    _rows_to_table(figs, table)
    _all_overloaded(figs, steps)
    return {"figures": figs, "steps": table, "gradeFigure": "worstThdn",
            "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}


def _steps_figure(res: Dict[str, Any], steps: List[dict], order: float, what: str) -> Dict[str, Any]:
    """How many steps the run read: a count, never a standing; its reason the steps that need a word (left out, read
    again, never settled), counted from the run's own record."""
    n = len(steps)
    left = len(res.get("missing") or [])
    again = len(res.get("retaken") or [])
    loose = sum(1 for st in steps if st.get("settled") is False)
    said = [x for x in ((f"{left} left out" if left else ""), (f"{again} read again" if again else ""),
                        (f"{loose} never settled" if loose else "")) if x]
    floor = res.get("stopped") == PR.FLOOR_CANCELLED
    why = ", ".join(said) if said else ("floor left out" if floor else "stopped early" if res.get("stopped") else "")
    c = PR.cell(n, str(n), "", "count", why=why, word=str(n))
    detail = []
    if res.get("meas") == "tvl":
        plan = _plan_words(res)
        if plan:
            detail.append(["How it stepped", plan, ""])
    settled = _settled_words(res, steps)
    if settled:
        detail.append(["Settling", settled, ""])
    # each step read again and each left out, by name, with the way it was driven (crosstalk) or the output it aimed at
    unit = "dBV" if res.get("meas") == "tvl" else "Hz"
    name = (lambda v: _dbv(v)) if unit == "dBV" else (lambda v: _hz(v))
    again_ways = list(res.get("retakenDriven") or [])
    again_said = [name(v) + (f" {WAY_OF_DRIVEN[again_ways[i]]}" if i < len(again_ways) and again_ways[i] in WAY_OF_DRIVEN else "")
                  for i, v in enumerate(res.get("retaken") or []) if _ok(v)]
    if again_said:
        detail.append(["Read again", ", ".join(again_said), ""])
    left_said = [name(x.get("dbv" if unit == "dBV" else "f")) + (f" {WAY_OF_DRIVEN[x['driven']]}" if x.get("driven") in WAY_OF_DRIVEN else "")
                 for x in res.get("missing") or [] if isinstance(x, dict) and _ok(x.get("dbv" if unit == "dBV" else "f"))]
    if left_said:
        detail.append(["Left out", ", ".join(left_said) + ": not in the curve, nor graded", ""])
    f = _figure("steps", "Steps", {"LR": c}, False, order, detail=detail)          # (the run line says how many)
    f["count"] = True
    return f


def _band_figure(res: Dict[str, Any], order: float) -> Dict[str, Any]:
    """The band and weighting the run's THD+N was read in, as the run kept them (never today's settings)."""
    band = res.get("band") or []
    w = res.get("weighting")
    words = {None: "unweighted", "None": "unweighted", "A": "A-weighted", "C": "C-weighted", "468": "ITU-R 468",
             "ARM": "CCIR-ARM", "CCIR-RMS": "CCIR-RMS", "RIAA": "RIAA playback", "RIAA inv": "Inverse RIAA"}
    said = (f"{_hz(band[0])} to {_hz(band[1])}" if len(band) == 2 and all(_ok(x) for x in band) else "") + (
        ", " + (str(res.get("weightingUserName") or "your curve") if w == "User" else words.get(w, str(w))) if band else "")
    if res.get("weightingUser") is True and w != "User":
        said += ", with " + str(res.get("weightingUserName") or "your curve")
    f = _figure("band", "Band and weighting", {"LR": PR.cell(None, said or DASH, "", "word", word=said or DASH, standing=None)}, False, order)
    f["count"] = True
    return f


def _settled_words(res: Dict[str, Any], steps: List[dict]) -> str:
    """Whether the run's own steps settled (never the page's Settling as it stands now)."""
    loose = sum(1 for st in steps if st.get("settled") is False)
    if loose:
        return f"{loose} never settled"
    if steps and all(st.get("settled") is True for st in steps):
        return "every step settled"
    if (res.get("retaken") or []) or not all(st.get("settled") is None for st in steps):
        return ""
    return "every step read once" if steps else ""


def tvl_tone(res: Dict[str, Any]) -> str:
    """A level sweep's tone as it was played: the bin nearest the frequency set, named beside it where they are more
    than 1 % apart (20 Hz is played at 17.6 Hz at 192 kHz on 32768 points)."""
    f, played = res.get("freq"), res.get("freqPlayed")
    if _ok(played) and _ok(f) and abs(float(played) - float(f)) > 0.01 * float(f):
        return f"{_hz(played)} (set {_hz(f)})"
    return _hz(f) if _ok(f) else ""


def _plan_words(res: Dict[str, Any]) -> str:
    """A level sweep's own plan, as the run made it: its step, its tone and its stop."""
    step = res.get("stepDb")
    if not _ok(step):                                # a list of its own: the spacing its steps show, where even
        lv = [st.get("dbv") for st in res.get("steps") or [] if _ok(st.get("dbv"))]
        d = [b - a for a, b in zip(lv, lv[1:])]
        if d and all(abs(x - d[0]) < 0.05 for x in d):
            step = round(abs(d[0])) if abs(abs(d[0]) - round(abs(d[0]))) < 0.05 else round(abs(d[0]), 1)
    stop = res.get("stopAt")
    return " · ".join(x for x in ((f"{float(step):g} dB apart" if _ok(step) else ""), tvl_tone(res)) if x) + (
        "" if stop in (None, "Off") else f" · stops above {stop} %")


WAY_OF_DRIVEN = {"L": "L→R", "R": "R→L"}


def _aimed(x: Dict[str, Any], aim: Optional[dict]) -> str:
    """A level sweep set at its output: the output a left-out step aimed at, in the sweep's own unit."""
    tg = x.get("target")
    if not aim or not _ok(tg):
        return ""
    v = 10 ** (float(tg) / 20)
    load = aim.get("loadOhms")
    if aim.get("unit") == "W" and _ok(load) and float(load) > 0:
        return f", aimed at {_out_text(v * v / float(load), 'W')}"
    return f", aimed at {_out_text(v, 'V')}"


def _with_missing(table: Dict[str, Any], res: Dict[str, Any], key: str, fmt, aim: Optional[dict] = None) -> None:
    """The steps left out of the curve, each a row of its own in its place (the sweep's own order, rising or falling),
    saying so, with the direction it was driven in (crosstalk) or the output it aimed at (a level sweep set at its
    output); a crosstalk step the other direction read keeps its row, the note on it. Where each row was: table
    "_place"; a row's step: table "index" (None for a left-out one)."""
    table.setdefault("_place", list(table["axis"]))
    have = [a for a in table["axis"] if _ok(a)]
    rising = len(have) < 2 or have[0] <= have[-1]
    for x in res.get("missing") or []:
        if not isinstance(x, dict) or not _ok(x.get(key)):
            continue
        v = float(x[key])
        way = WAY_OF_DRIVEN.get(str(x.get("driven") or ""), "")
        note = (f"{way} left out: " if way else "left out: ") + str(x.get("why") or "it missed the tone, read again") + _aimed(x, aim)
        same = _match(table["_place"], v) if way else None
        if same is not None:                              # the other direction read it: the note on its row
            table["rows"][same][-1] = "; ".join(s for s in (table["rows"][same][-1], note) if s)
            table["flags"][same] = list(table["flags"][same]) + ["left out"]
            continue
        row = [fmt(v)] + [""] * (len(table["head"]) - 2) + [note]
        i = next((j for j, a in enumerate(table["_place"]) if _ok(a) and (a > v if rising else a < v)), len(table["_place"]))
        table["rows"].insert(i, row)
        table["axis"].insert(i, None)                     # (a row no figure is read at)
        table["_place"].insert(i, v)
        if "index" in table:
            table["index"].insert(i, None)
        table["flags"].insert(i, ["left out"])
        table["said"].insert(i, _hz(v) if key == "f" else fmt(v))       # (named as the other steps are)


SHOWN = ("text", "unit", "bound", "interval", "standing", "why", "alt", "kind", "where")


def _merge_shown(figs: List[Dict[str, Any]]) -> None:
    """One rule on a sweep page, either source: L and R are one figure where all that is shown of them agrees (a value
    that differs below what is shown is shown once, its comparison with the analyzer's own alike too)."""
    for f in figs:
        per = f.get("per") or {}
        if set(per) == {"L", "R"} and all(isinstance(per[c], dict) for c in "LR"):
            a, b = per["L"], per["R"]
            if all(a.get(k) == b.get(k) for k in SHOWN) and (a.get("own") or {}).get("margin") == (b.get("own") or {}).get("margin"):
                from . import present as PR
                f["per"] = PR.merged(a, b)             # (each channel's own number kept beside it: PR.Merged)


def _one_percent(figs: List[Dict[str, Any]]) -> None:
    """A THD+N in dB on a card has its percentage beside it: every one on the page to three significant figures (1.12 %
    beside 0.896 %, never 1.12 % beside 0.8962 %); a bound rounded outward."""
    cells = [c for f in figs for c in (f.get("per") or {}).values()
             if isinstance(c, dict) and _ok(c.get("value")) and c.get("unit") == "dB" and str(c.get("alt") or "").endswith("%")]
    pct = lambda v: 100 * 10 ** (float(v) / 20)          # noqa: E731
    for c in cells:
        p, b = pct(c["value"]), c.get("bound")
        n = min(8, max(0, 2 - math.floor(math.log10(p)))) if p > 0 else 3
        v = (math.ceil(p * 10 ** n) if b == "<" else math.floor(p * 10 ** n) if b == ">" else round(p * 10 ** n)) / 10 ** n
        c["alt"] = (f"{b} " if b in ("<", ">") else "") + f"{v:.{n}f} %"


# a DAC sweep's figure and the decimals its kind has on the page (its step table's column too)
DAC_DP = {"responseDeparture": (3, True), "worstThdn": (1, False), "phaseBetween": (3, True), "lowestThdn": (1, False),
          "topThdn": (1, False), "gainNonlinearity": (3, True), "worst": (1, False), "near1k": (1, False),
          "near10k": (1, False), "worstFull": (1, False)}


DAC_QUANTITY = {"responseDeparture": "response", "worstThdn": "thdn", "lowestThdn": "thdn", "topThdn": "thdn",
                "gainNonlinearity": "linearity", "phaseBetween": "phase", "worst": "xtalk", "near1k": "xtalk",
                "near10k": "xtalk", "worstFull": "xtalk", "frequencies": "steps", "levels": "steps"}


def _dac_decimals(m: str, figs: List[Dict[str, Any]]) -> None:
    """A DAC sweep's cards as the analogue ones print their figures: the number, its unit beside it, to the decimals of
    its kind (its step table's column); a bound whole dB rounded outward, with its sign. A figure the run gave no
    standing has one: "a bound" for a bound, "measured" for a reading (every card a standing, or none)."""
    for f in figs:
        for c in (f.get("per") or {}).values() if not f.get("count") else ():
            if isinstance(c, dict) and c.get("value") is not None and not c.get("standing") and c.get("kind") != "count":
                c["standing"] = "a bound" if c.get("bound") in ("<", ">") else "measured"
                if c.get("bound") in ("<", ">") and not c.get("why"):
                    c["why"] = "under the noise there"
    for f in figs:
        dp, signed = DAC_DP.get(re.sub(r":-?\d+(?:\.\d+)?$", "", f["id"]), (None, False))
        if dp is None:
            continue
        for c in (f.get("per") or {}).values():
            if not isinstance(c, dict) or c.get("kind") != "dac" or not _ok(c.get("value")) or c.get("unit") not in ("dB", "°"):
                continue
            v, b = float(c["value"]), c.get("bound")
            if b in ("<", ">"):
                c["text"] = f"{b}" + _m(PR._outward(v, 0, b == "<"), 0)
            else:
                c["text"] = (_sg if signed else _m)(v, dp) if round(v, dp) != 0 else f"{0:.{dp}f}"     # (never "−0.000")
            if c["unit"] == "°":
                c["text"] += "°"
            c["kind"] = "deg" if c["unit"] == "°" else "db"


def _all_overloaded(figs: List[Dict[str, Any]], steps: List[dict]) -> None:
    """Every step overloaded the input: no figure the steps give is the device's, each said so (never "measured")."""
    if not steps or not all(st.get("overloaded") for st in steps):
        return
    for f in figs:
        for c in (f.get("per") or {}).values():
            if isinstance(c, dict) and c.get("standing") == "measured":
                c.update(standing="clipped", why="every step overloaded the input")


def _tries_once(table: Dict[str, Any], steps: List[dict]) -> None:
    """Every step took more than one reading: said once above the table (a row says only more than that)."""
    tries = [st["tries"] for st in steps if isinstance(st.get("tries"), int)] or [1]
    if min(tries) > 1:
        said = f"read {tries[0]} times" if len(set(tries)) == 1 else f"read more than once ({min(tries)} to {max(tries)} times)"
        if any(a is None for a in table.get("axis") or []):
            said += ", every step but those left out"      # (a step left out was never read: not "every step")
        table["allRows"] = [said] + list(table.get("allRows") or [])


def _said_once(table: Dict[str, Any]) -> None:
    """What every row's note says alike is said once above the table (table "allRows"), each row's note left with only
    what is its own; a note some rows lack (a row that did not read that quantity among them) stays on the rows that
    say it, said once for a run of neighbouring rows where there is one (_said_by_run)."""
    flags = table.get("flags") or []
    table.pop("_have", None)
    if len(flags) < 2:
        return
    every = {x for f in flags for x in f}
    def shared(x):
        # (every row says it: a row that did not read that quantity is not "every step", and keeps the rest their notes)
        return all(x in flags[i] for i in range(len(flags)))
    common = {x for x in every if shared(x) and "left out" not in x and "read again" not in x and "not read" not in x}
    if common:
        # (in the order the rows say them: the first row that says one, then its place in that row's notes; never a
        # set's order, which differs from one run of the program to the next)
        order = sorted(common, key=lambda x: next(((i, list(f).index(x)) for i, f in enumerate(flags) if x in f), (0, 0)))
        table["allRows"] = order
        for i, f in enumerate(flags):
            own = [x for x in f if x not in common]
            table["flags"][i] = own
            table["rows"][i][-1] = "; ".join(own)
    _said_by_run(table)


GROUP_LEAST = 3                                        # a note on this many neighbouring rows or more is said once for them


def _said_by_run(table: Dict[str, Any]) -> None:
    """What neighbouring rows' notes say alike, GROUP_LEAST rows or more, said once for the rows it covers (table
    "groups": [{"text", "rows", "where"}], "12 steps from −70 dBFS down"). The rows and their flags keep it as they were
    (what a program reads of them is unchanged; the notices count by the flags): the window leaves it out of the rows it
    covers where it says it once above them."""
    flags, rows, said = table.get("flags") or [], table.get("rows") or [], table.get("said") or []
    if len(flags) < GROUP_LEAST or len(said) != len(rows):
        return
    notes = [[x for x in str(r[-1] or "").split("; ") if x] if isinstance(r, list) and r else [] for r in rows]
    axis = list(table.get("axis") or [])
    w = "tones" if "tone" in str(table.get("title") or "").lower() else "steps"      # (as the table names its rows)
    groups = []
    for x in dict.fromkeys(n for ns in notes for n in ns):
        if "left out" in x or "read again" in x:
            continue
        at = [i for i, ns in enumerate(notes) if x in ns]
        runs, cur = [], []
        for i in at:
            if cur and i != cur[-1] + 1:
                runs.append(cur)
                cur = []
            cur.append(i)
        runs.append(cur)
        for run in (r for r in runs if len(r) >= GROUP_LEAST):
            a, b = run[0], run[-1]
            # ("from … down" only where the steps it covers really fall, step after step; "up" where they rise)
            v = [axis[i] if i < len(axis) and _ok(axis[i]) else None for i in run]
            way = ("down" if all(y < x for x, y in zip(v, v[1:])) else "up" if all(y > x for x, y in zip(v, v[1:])) else None) \
                if None not in v else None
            where = (f"{len(run)} {w} from {said[a]} {way}" if way and b == len(rows) - 1 and a > 0 else
                     f"{len(run)} {w} {way} to {said[b]}" if way and a == 0 and b < len(rows) - 1 else
                     f"{len(run)} {w}, {said[a]} to {said[b]}")
            groups.append({"text": x, "rows": run, "where": where})
            for i in run:
                notes[i] = [n for n in notes[i] if n != x]
    if groups:
        table["groups"] = groups


def _rows_to_table(figs: List[Dict[str, Any]], table: Dict[str, Any]) -> None:
    """The figures' rows, read as steps, set to the rows of the whole table (left-out steps among them)."""
    pos = {i: r for r, i in enumerate(table.get("index") or []) if i is not None}
    for f in figs:
        f["rows"] = sorted({pos[i] for i in f.get("rows") or [] if i in pos})


def _ch(x: Any) -> Dict[str, Any]:
    return x if isinstance(x, dict) else {}


def _tvf_table(res: Dict[str, Any], steps: List[dict], played: str) -> Dict[str, Any]:
    groups = [("THD+N", "thdn", 1, False), ("THD", "thd", 1, False), ("Response" if res.get("outside") else "Gain", "gain", 3, True),
              ("Phase", "phase", 2, True)]
    head, top, numeric = ["Frequency"], [["", 1]], []
    for g, _, _, _ in groups:
        top.append([g, 2])
        for c in "LR":
            numeric.append(len(head))
            head.append(c)
    head.append("Note")
    top.append(["", 1])
    rows, flags = [], []
    least = min([st["tries"] for st in steps if isinstance(st.get("tries"), int)] or [1])   # (what every step takes: unsaid)
    for k, st in enumerate(steps):
        st = dict(st, _prevRange=steps[k - 1].get("inputRange") if k else None, _leastTries=least)
        row = [_hz_col(st.get("f"))]
        for g, key, dp, signed in groups:
            for c in "LR":
                x = _ch(st.get(c))
                v = x.get(key)
                if key == "phase" and _ok(v):
                    row.append(_sg(v, dp) + "°")
                elif _ok(v):
                    row.append(_db(v, dp, signed=signed))
                elif key == "thd" and _ok(x.get("thdBound")) and c in played:
                    row.append(_lt(x["thdBound"], 0))
                else:
                    row.append(DASH)
        notes = _step_notes_tvf(res, st, played)
        row.append("; ".join(notes))
        rows.append(row)
        flags.append(notes)
    return {"title": "Sweep data", "head": head, "top": top, "numeric": numeric, "rows": rows, "flags": flags,
            "axis": [st.get("f") for st in steps], "said": [_hz(st.get("f")) for st in steps], "unit": "Hz", "index": list(range(len(steps)))}


# -- the level sweep ------------------------------------------------------------------------------------------------------

def _out_text(v: Any, unit: str) -> str:
    """An output in watts or volts as the window has always printed it (core.js QA.wParts, QA.vParts)."""
    if not _ok(v):
        return DASH
    x = float(v)
    if unit == "W":
        return (f"{x:.1f} W" if x >= 100 else f"{x:.3f} W" if x >= 1 else f"{PR._plain(x * 1e3, 4)} mW" if x >= 1e-3
                else f"{PR._plain(x * 1e6, 3)} µW")
    return f"{x:.3f} V" if x >= 1 else f"{PR._plain(x * 1e3, 4)} mV" if x >= 1e-3 else f"{PR._plain(x * 1e6, 3)} µV"


def _tvl(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    steps = [st for st in res.get("steps") or [] if isinstance(st, dict)]
    played = _played(res)
    d = res.get("drive") or None
    unit = (d or {}).get("unit")
    figs: List[Dict[str, Any]] = []
    lv = [st.get("dbv") for st in steps]

    def per(fn) -> Dict[str, Dict[str, Any]]:
        return {c: (fn(c, C.get(c) or {}) if c in played and C.get(c) else dash("no reading") if c in played else dash("not playing"))
                for c in "LR"}

    order = 1
    load = res.get("loadOhms") or (d or {}).get("loadOhms")
    into = f"into {float(load):g} Ω" if unit == "W" and _ok(load) else ""
    if d:
        U = "W" if unit == "W" else "V"
        for pct in ("1", "3", "10"):
            def mark(c, x, pct=pct):
                v = (x.get("outAt") or {}).get(pct)
                if _ok(v):
                    return PR.cell(float(v), _out_text(v, unit), "", "watts" if U == "W" else "volts", standing="measured", where=into)
                why = (x.get("outAtWhy") or {}).get(pct)
                return dash(f"over {pct} % from the first step" if why == "over" else "not reached in this sweep")
            figs.append(_figure(f"outAt{pct}", f"Output at {pct} % THD+N", per(mark), pct == "1", order))
            order += 1
        one = "1 W" if unit == "W" else "1 V"

        def at_one(c, x):
            v = x.get("thdnAtOne")
            return PR.cell(v, _m(v, 1), "dB", "ratio", standing="measured", alt=PR._pct(v)) if _ok(v) else dash("outside the sweep")
        figs.append(_figure("thdnAtOne", f"THD+N at {one}", per(at_one), False, order))
        order += 1
    else:
        spacing = [abs(b - a) for a, b in zip(lv, lv[1:]) if _ok(a) and _ok(b) and abs(b - a) > 0.05]
        near = max(1.0, 0.5 * min(spacing)) if spacing else 1.0        # half the sweep's least step, 1 dB at least
        for k in ("0", "-10", "-20", "-40"):
            def at(c, x, k=k):
                y = (x.get("thdnAt") or {}).get(k)
                if not isinstance(y, dict) or not _ok(y.get("thdn")) or not _ok(y.get("dbv")):
                    return dash("no step at this level")
                if abs(float(y["dbv"]) - float(k)) > near:          # (a sweep that never came near it reads nothing there)
                    return dash(f"no step near it: the nearest at {_dbv(y['dbv'])}")
                where = "" if abs(float(y["dbv"]) - float(k)) <= 0.01 else "read at " + _dbv(y["dbv"])
                return PR.cell(y["thdn"], _m(y["thdn"], 1), "dB", "ratio", standing="measured", alt=PR._pct(y["thdn"]), where=where)
            ys = [(C.get(c) or {}).get("thdnAt", {}).get(k) for c in played]
            rows = sorted({i for y in ys if isinstance(y, dict) and _ok(y.get("dbv")) and abs(float(y["dbv"]) - float(k)) <= near
                           for i in [_match(lv, float(y["dbv"]))] if i is not None})
            figs.append(_figure(f"thdnAt{k}", f"THD+N at {_m(float(k), 0)} dBV", per(at), k in ("0", "-20"), order, rows,
                                detail=[["Tone", tvl_tone(res), ""]] if tvl_tone(res) else []))
            order += 1

    # the worst THD+N the limit grades, over the window the run says
    window = next((str(C[c].get("worstTopWindow")) for c in played if C.get(c) and C[c].get("worstTopWindow")), "")

    def worst(c, x):
        v = x.get("worstTopThdn")
        if not _ok(v):
            return dash("nothing read in its window")
        i = next((j for j, st in enumerate(steps) if isinstance(st.get(c), dict) and _ok(st[c].get("thdn"))
                  and abs(float(st[c]["thdn"]) - float(v)) < 5e-4), None)
        if i is not None:
            w_rows.append(i)
        where = ("at " + (_out_text(steps[i][c].get("watts" if unit == "W" else "volts"), unit) if d and isinstance(steps[i].get(c), dict)
                          and _ok(steps[i][c].get("watts" if unit == "W" else "volts")) else _dbv(steps[i].get("dbv")))) if i is not None else ""
        return PR.cell(v, _m(v, 1), "dB", "ratio", standing="measured", alt=PR._pct(v), where=where)
    w_rows: List[int] = []
    over_n = sum(1 for st in steps if st.get("overloaded"))
    over = f", {over_n} overloaded step{'s' if over_n != 1 else ''} aside" if over_n and over_n < len(steps) else ""
    w_detail = [["Over", (T.minus(window) if window else ("every step" if not res.get("stopReason") == "thdn" else "the steps below the one that stopped it")) + over, ""]]
    w_per = per(worst)
    figs.append(_figure("worstTopThdn", "Worst THD+N", w_per, True, order, w_rows, graded=True, detail=w_detail,
                        short=("over " + T.minus(window)) if window and not d else ""))
    order += 1
    if d:
        def big(c, x):
            v = x.get("maxOut")
            return PR.cell(float(v), _out_text(v, unit), "", "watts" if unit == "W" else "volts", standing="measured", where=into) if _ok(v) else dash("no reading")
        figs.append(_figure("maxOut", "Largest output", per(big), True, order))
        order += 1

    def dep(c, x):
        v = x.get("gainDeparture")
        if not _ok(v):
            return dash("every step in the noise" if x.get("departureLeftOut") else "no reading")
        return PR.cell(v, _sg(v, 2), "dB", "db", standing="measured",
                       where=("at " + _dbv(x.get("departureAt"))) if _ok(x.get("departureAt")) and not d else "")
    figs.append(_figure("gainDeparture", "Gain, largest change", per(dep), True, order,
                        detail=[["Against", "the gain where the sweep is cleanest" + _dep_across(C, played, len(steps)), ""]]))
    order += 1
    # the lowest THD+N of the steps: each step's own reading
    rows: List[int] = []

    def lowest(c, x):
        cand = [(st[c]["thdn"], i) for i, st in enumerate(steps) if isinstance(st.get(c), dict) and _ok(st[c].get("thdn")) and not st.get("overloaded")]
        if not cand:
            return dash("no step read THD+N")
        v, i = min(cand)
        rows.append(i)
        return PR.cell(v, _m(v, 1), "dB", "ratio", standing="measured", alt=PR._pct(v), where="at " + _dbv(steps[i].get("dbv")))
    figs.append(_figure("lowestThdn", "Lowest THD+N", per(lowest), False, 20, rows))       # (its step in every step)
    # the static curve and the noise's movement: figures of their own in "All results"
    figs += _tvl_more(res, C, played)
    figs.append(_steps_figure(res, steps, 9, "levels"))
    figs.append(_band_figure(res, 31))
    if d and isinstance(d.get("gainDb"), dict):        # the gain the probe read, that the levels were set from
        g = d["gainDb"]
        at = " ".join(x for x in (("at " + _hz(d.get("probeHz"))) if _ok(d.get("probeHz")) else "",
                                  (_dbv(d.get("probeDbv")) + " in") if _ok(d.get("probeDbv")) else "") if x)
        figs.append(_figure("probeGain", "Gain at the probe", {c: (PR.cell(float(g[c]), _sg(g[c], 2), "dB", "db", standing="measured", where=at)
                                                                 if _ok(g.get(c)) else dash("no reading")) for c in "LR"}, False, 32))
    table = _tvl_table(res, steps, played, d)
    _with_missing(table, res, "dbv", _dbv, aim=d)
    _said_once(table)
    _tries_once(table, steps)
    _rows_to_table(figs, table)
    _all_overloaded(figs, steps)
    return {"figures": figs, "steps": table, "gradeFigure": "worstTopThdn",
            "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}


def _dep_across(C: Dict[str, Any], played: str, total: int) -> str:
    """The steps the largest gain change was taken over, of the sweep's: across all of them only where every step
    counted on every channel that played; nothing said where none counted, or the run kept no count."""
    n = [(c, (C.get(c) or {}).get("departureSteps")) for c in "LR" if c in played and C.get(c)]
    if not n or any(not isinstance(x, int) for _, x in n) or all(x == 0 for _, x in n):
        return ""
    if all(x == n[0][1] for _, x in n):
        return f", across all {total} levels" if n[0][1] == total else f", across {n[0][1]} of {total} levels"
    return ", across " + ", ".join(f"{c} {x}" for c, x in n) + f" of {total} levels"


_KNEE = {"expansion": ("1 : {r}", "expands below"), "upward expansion": ("1 : {r}", "expands above"),
         "upward compression": ("{r} : 1", "compresses below"), "limiting": ("{r} : 1", "limits above")}


def _tvl_more(res: Dict[str, Any], C: Dict[str, Any], played: str) -> List[Dict[str, Any]]:
    out = []
    per = {}
    for c in "LR":
        x = (C.get(c) or {}).get("dynamics") if c in played else None
        if c not in played or not C.get(c):
            per[c] = dash("not playing")
        elif not isinstance(x, dict):
            per[c] = dash("too few steps above the noise to fit")
        elif x.get("clipping"):
            per[c] = dash("clips above " + _knee_at(x) + ": no ratio")
        elif _ok(x.get("ratio")):
            r = ("≥ " if x.get("ratioAtLeast") else "") + _m(x["ratio"], 2)
            if x.get("kind") == "linear":
                per[c] = PR.cell(float(x["ratio"]), f"{r} : 1", "", "word", standing="measured", word=f"{r} : 1", where="no knee: linear")
            else:
                form, how = _KNEE.get(str(x.get("kind")), ("{r} : 1", "compresses above"))
                per[c] = PR.cell(float(x["ratio"]), form.format(r=r), "", "word", standing="measured", word=form.format(r=r),
                                 where=f"{how} {_knee_at(x)}")
        else:
            per[c] = dash("no reading")
    out.append(_figure("ratio", "Compression ratio", per, False, 21))
    nm = res.get("noiseMod") or {}
    per = {}
    n_steps = len([st for st in res.get("steps") or [] if isinstance(st, dict)])
    for c in "LR":
        x = nm.get(c) if isinstance(nm, dict) else None
        if c not in played:
            per[c] = dash("not playing")
        elif n_steps < 2:
            per[c] = dash("needs two steps or more")
        elif not isinstance(x, dict):
            per[c] = dash("not read")
        elif not x.get("worst"):
            per[c] = dash("too few FFT bins in every band")
        elif nm.get("rangesChanged"):
            rs = ", ".join(("+" if r >= 0 else MINUS) + str(abs(r)) for r in nm.get("ranges") or [])
            per[c] = dash(f"not judged: the input range changed ({rs} dBV)" if rs else "not judged: the input range changed", "not judged")
        else:
            w = x["worst"]
            over = ((f"{_m(w['excessDb'], 1)} dB over chance" if float(w["excessDb"]) > 0 else "within chance")
                    + (f", from {_dbv(w['from'])}" if _ok(w.get("from")) else "")) if _ok(w.get("excessDb")) else ""
            per[c] = PR.cell(float(w["db"]), _m(w["db"], 2), "dB", "db", standing="measured", where="at " + _hz(w.get("hz")), why=over)
    out.append(_figure("noiseMod", "Noise modulation, largest", per, False, 22))
    return out


def _knee_at(x: Dict[str, Any]) -> str:
    """The static curve's knee: its input, and the output there beside it."""
    return (_sg(x["thresholdIn"], 1) + " dBV in" if _ok(x.get("thresholdIn")) else "the knee") + (
        f" ({_sg(x['thresholdOut'], 1)} dBV out)" if _ok(x.get("thresholdOut")) else "")


def _tvl_table(res: Dict[str, Any], steps: List[dict], played: str, d: Optional[dict]) -> Dict[str, Any]:
    unit = (d or {}).get("unit")
    out_key, out_unit = ("watts", "W") if unit == "W" or (d and res.get("loadOhms")) else ("volts", "V")
    level_col = not d                                   # (not set at its output: the level each channel read, in dBV)
    head, top, numeric = ["Generator"], [["", 1]], []
    groups = [("Level", "level", 2) if level_col else ("Output", out_key, None), ("THD+N", "thdn", 1), ("Gain", "gain", 3)]
    for g, _, _ in groups:
        top.append([g, 2])
        for c in "LR":
            numeric.append(len(head))
            head.append(c)
    head += ["Input range", "Note"]
    top += [["", 1], ["", 1]]
    # (one unit and three decimals down the output column: the unit the smallest output can be read in)
    smallest = min([abs(float((st.get(c) or {}).get(out_key))) for st in steps for c in "LR"
                    if isinstance(st.get(c), dict) and _ok(st[c].get(out_key)) and float(st[c][out_key]) > 0] or [1.0])
    out_scale, out_shown = ((1.0, out_unit) if smallest >= 0.01 else (1e3, "m" + out_unit) if smallest >= 1e-5 else (1e6, "µ" + out_unit))
    rows, flags = [], []
    least = min([st["tries"] for st in steps if isinstance(st.get("tries"), int)] or [1])
    for k, st in enumerate(steps):
        row = [_dbv(st.get("dbv"))]
        for g, key, dp in groups:
            for c in "LR":
                x = _ch(st.get(c))
                v = x.get(key)
                if key == "level":
                    row.append(_db(v, 2, signed=True, unit="dBV"))
                elif key == out_key:
                    row.append(_db(_ok(v) and float(v) * out_scale, 3, unit=out_shown) if _ok(v) else DASH)
                elif key == "gain":
                    row.append(_db(v, dp, signed=True))
                else:
                    row.append(_db(v, dp))
        row.append(_dbv(st.get("inputRange")).replace(".0 dBV", " dBV") if _ok(st.get("inputRange")) else DASH)
        notes = []
        if st.get("overloaded"):
            notes.append("input overloaded: set aside")
        if st.get("settled") is False:
            notes.append("never settled")
        elif isinstance(st.get("tries"), int) and st["tries"] > least:
            notes.append(f"read {st['tries']} times")
        if k and _ok(st.get("inputRange")) and st.get("inputRange") != steps[k - 1].get("inputRange"):
            notes.append("input range changed")
        if any(_ok(x) and abs(float(x) - float(st.get("dbv") or 0)) <= 0.01 for x in res.get("retaken") or []):
            notes.append("read again")
        if st.get("refine"):
            notes.append("an extra step near a THD+N threshold")
        row.append("; ".join(notes))
        rows.append(row)
        flags.append(notes)
    return {"title": "Sweep data", "head": head, "top": top, "numeric": numeric + [len(head) - 2], "rows": rows, "flags": flags,
            "axis": [st.get("dbv") for st in steps], "said": [_dbv(st.get("dbv")) for st in steps], "unit": "dBV", "index": list(range(len(steps)))}


# -- the crosstalk sweep -------------------------------------------------------------------------------------------------

WAYS = (("L→R", "LR", "L"), ("R→L", "RL", "R"))


def _own_step(own: Optional[dict], d: str, j: Optional[int]) -> Optional[Dict[str, Any]]:
    """The analyzer's own loopback crosstalk at a direction's step j, as app.baseline gave it for that step: its
    figure, whether it is only a bound there, and the margin as shown (baseline.shown_margin, on the right side of each
    rule); None where the baseline has none there (its curve doesn't reach that far, or no figure)."""
    dd = ((own or {}).get("directions") or {}).get(d) or {}
    owns = dd.get("own") or []
    if j is None or j >= len(owns) or owns[j] is None:
        return None
    at = lambda k: (dd.get(k) or [None] * len(owns))[j] if j < len(dd.get(k) or []) else None      # noqa: E731
    return {"value": owns[j], "bound": bool(at("ownBound")), "margin": at("above"), "raw": at("aboveRaw")}


def _standing_own(o: Dict[str, Any]) -> Tuple[str, str]:
    """A counted point's standing and its words against the analyzer's own there, by app.baseline's rules on the margin
    it shows (THREE_TIMES_DB, SAME_DB): (standing, why)."""
    m, own_t = o.get("margin"), ("< " if o["bound"] else "") + _db(o["value"], 1)
    if m is None:
        return "", ""
    if o["bound"] and m < BL.THREE_TIMES_DB:
        return "not judged", f"the analyzer's own here is only a bound ({own_t})"
    if m < BL.SAME_DB:
        return "limited by the analyzer", f"{_m(m, 1)} dB above the analyzer's own: can't be told from it"
    if m < BL.THREE_TIMES_DB:
        return "limited by the analyzer", f"only {_m(m, 1)} dB above the analyzer's own"
    if o["bound"]:
        # (over a bound of the analyzer's: at least, rounded down once, at the end, from the margin itself, exactly (never
        # over it); where its tenth would read under the three-times rule its standing keeps, to its hundredth. A baseline
        # that gave only the margin as shown, to its tenth, the tenth under it)
        if _ok(o.get("raw")):
            raw = Decimal(repr(float(o["raw"])))
            least, dp = (raw * 10).to_integral_value(rounding=ROUND_FLOOR) / 10, 1
            if float(least) < BL.THREE_TIMES_DB <= float(raw):
                least, dp = (raw * 100).to_integral_value(rounding=ROUND_FLOOR) / 100, 2
            return "measured", f"at least {_m(float(least), dp)} dB above the analyzer's own"
        return "measured", f"at least {_m(math.floor((float(m) - 0.05) * 10 + 1e-9) / 10, 1)} dB above the analyzer's own"
    return "measured", f"{_m(m, 1)} dB above the analyzer's own"


_RANK = {"limited by the analyzer": 0, "not judged": 1, "measured": 2}


def _against_own(c: Dict[str, Any], counted: bool, own: Optional[dict], d: str, fs_: Sequence[float], hz: Any) -> None:
    """A point's standing against the analyzer's own loopback curve, the baseline's at its step; a point read between
    two steps stands as the less clear of the two (each the baseline's); a point that is itself a bound keeps its
    bound, the comparison said beside it, no standing from it."""
    if not _ok(hz):
        return
    j = _match(fs_, float(hz), rel=1e-2)
    if j is not None:
        o = _own_step(own, d, j)
        if not o:
            return
        c["own"] = {k: v for k, v in o.items() if k != "raw"}
        if not counted:
            c["why"] = "; ".join(x for x in (c.get("why"), f"the analyzer's own here: {('< ' if o['bound'] else '') + _db(o['value'], 1)}") if x)
            return
        st, why = _standing_own(o)
        if st:
            c.update(standing=st, why=why, **({"limitOf": "crosstalk"} if st == "limited by the analyzer" else {}))
        return
    # between two steps: each neighbour's own standing, the less clear one said
    lo = max((k for k, f in enumerate(fs_) if _ok(f) and f < float(hz)), default=None)
    hi = min((k for k, f in enumerate(fs_) if _ok(f) and f > float(hz)), default=None)
    both = [(k, _own_step(own, d, k)) for k in (lo, hi) if k is not None]
    both = [(k, o) for k, o in both if o and o.get("margin") is not None]
    if not counted or len(both) < 2:
        return
    said = sorted(((_standing_own(o), k, o) for k, o in both), key=lambda t: (_RANK.get(t[0][0], 3), t[2]["margin"]))
    (st, why), k, o = said[0]
    c["own"] = dict({k2: v for k2, v in o.items() if k2 != "raw"}, at=fs_[k])
    c.update(standing=st, why=f"at {_hz(fs_[k])}, the step beside it: {why}",
             **({"limitOf": "crosstalk"} if st == "limited by the analyzer" else {}))


def _between_not_noise(X: Optional[dict], fs_: Sequence[float], hz: Any) -> bool:
    """A point read between two steps, a step beside it set aside for another cause than the input's noise (the mains,
    a lone band, a driven input that heard nothing): its bound is "a bound", not the noise's. Without the direction's
    own points: its noise, as the producer said."""
    if not X or not _ok(hz) or not fs_ or _match(fs_, float(hz), rel=1e-2) is not None:
        return False
    aside = [float(f) for k in ("hum", "mainsOther", "lone", "unheard") for f in X.get(k) or [] if _ok(f)]
    near = [f for f in fs_ if _ok(f) and (f < float(hz) and f == max((g for g in fs_ if _ok(g) and g < float(hz)), default=None)
                                         or f > float(hz) and f == min((g for g in fs_ if _ok(g) and g > float(hz)), default=None))]
    return any(any(abs(f - a) <= 2e-3 * f for a in aside) for f in near)


def _xt_cell(x: Optional[dict], own: Optional[dict], d: str, fs_: Sequence[float], hum: Sequence[float],
             X: Optional[dict] = None) -> Dict[str, Any]:
    """One direction's point (worst, at 1 kHz, ...): its reading to the places it carries, a bound in whole dB rounded
    up, its standing against the analyzer's own."""
    if not isinstance(x, dict):
        return dash("not read")
    hz = x.get("hz")
    if _ok(x.get("db")) and not x.get("bound"):
        # one decimal, as every crosstalk reading on the page (whole dB only for a bound, rounded outward, with "<")
        c = PR.cell(float(x["db"]), _m(x["db"], 1), "dB", "db", standing="measured", where=("at " + _hz(hz)) if _ok(hz) else "")
        _against_own(c, True, own, d, fs_, hz)
        return c
    b = x.get("db") if _ok(x.get("db")) else x.get("bound") if _ok(x.get("bound")) else x.get("floor")
    if not _ok(b):
        return dash("below the noise", "below the noise")
    # what made it a bound, its standing saying the same: the hum beside it, the steps either side, an uncounted step
    # (each "a bound"), or the listening input's noise ("below the noise")
    hum_in = x.get("hum") or (_ok(hz) and any(abs(float(h) - float(hz)) < 0.01 for h in hum))
    why, standing = (("the hum beside it was in its reading", "a bound") if hum_in
                     else ("a bound, from the steps either side", "a bound") if x.get("mixed")
                     else ("an uncounted step could hold this much", "a bound") if x.get("bound") is True and x.get("floor") is None
                     else ("a bound, from the steps either side", "a bound") if _between_not_noise(X, fs_, hz)
                     else ("below the listening input's noise", "below the noise"))
    c = PR.cell(float(b), "<" + _m(PR._outward(float(b), 0, True), 0), "dB", "db", bound="<", standing=standing, why=why,
                where=("at " + _hz(hz)) if _ok(hz) else "")
    _against_own(c, False, own, d, fs_, hz)
    return c


def _xtalk(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    D = res.get("directions") or {}
    own = (got or {}).get("own") or None
    if own and not (own.get("directions")):
        own = None
    figs: List[Dict[str, Any]] = []
    rows: List[int] = []
    per = {}
    for lbl, d, c in WAYS:
        X = D.get(d) or {}
        fs_ = X.get("f") or []
        hum = list(X.get("hum") or []) + list(X.get("mainsOther") or [])
        ch = (res.get("channels") or {}).get(c) or {}
        if X.get("unheard") and not _ok(ch.get("worst")) and not _ok(ch.get("under")):
            # (as the run's own check says: the response came past the sweep's gate, or the driven input held no tone)
            per[lbl] = dash("not read: the response came too late" if _ok(X.get("late"))
                            else "not read: no tone on the driven input" if len(X["unheard"]) == len(fs_) else "not read above 100 Hz")
            continue
        w = X.get("worst")
        if isinstance(w, dict) and (w.get("nearFloor") or w.get("noneClear")):
            # the largest of readings none of which stands clear of the rest: a bound at its upper edge, no tone named,
            # with the readings' own scatter (near the floor, about 2 dB each)
            n = int(w.get("counted") or 1)
            near = bool(w.get("nearFloor")) or not _ok(w.get("spread"))
            spread = "2" if near else f"{float(w['spread']):.1f}"
            what = ("near the floor: " if near else "no one tone stands clear: ") + (
                f"the largest of {n} readings, ±{spread} dB each" if n > 1 else f"one reading, ±{spread} dB")
            per[lbl] = PR.cell(float(w["db"]), "<" + _m(PR._outward(float(w["db"]), 0, True), 0), "dB", "db", bound="<",
                               standing="a bound", why=what)
        elif isinstance(w, dict):
            per[lbl] = _xt_cell(dict(w, bound=bool(w.get("bound"))), own, d, fs_, hum)
            if _ok(w.get("hz")):
                rows.append(float(w["hz"]))
        else:
            b = X.get("boundMax") if _ok(X.get("boundMax")) else X.get("floorBest")
            per[lbl] = (PR.cell(float(b), "<" + _m(PR._outward(float(b), 0, True), 0), "dB", "db", bound="<", standing="below the noise",
                                why="below the noise at every step") if _ok(b) else dash("below the noise", "below the noise"))
    figs.append(_figure("worst", "Worst crosstalk", per, True, 1, rows, graded=True,
                        detail=[["What", "the most of one channel heard in the other", ""]]))
    for fid, key, name, order in (("at1k", "at1k", "At 1 kHz", 2), ("at10k", "at10k", "At 10 kHz", 3)):
        per, rows, between = {}, [], False
        for lbl, d, c in WAYS:
            X = D.get(d) or {}
            fs_ = X.get("f") or []
            x = X.get(key)
            per[lbl] = _xt_cell(x, own, d, fs_, list(X.get("hum") or []) + list(X.get("mainsOther") or []), X)
            per[lbl].pop("where", None)                  # (the card's name says where)
            hz = (x or {}).get("hz") if isinstance(x, dict) else None
            if _ok(hz):
                j = _match(fs_, float(hz), rel=1e-2)          # (a step within 1 %: the bin the tone was set nearest)
                if j is not None:
                    rows.append(float(fs_[j]))
                else:                                    # read between two steps: which, on the card
                    lo = max((f for f in fs_ if _ok(f) and f < float(hz)), default=None)
                    hi = min((f for f in fs_ if _ok(f) and f > float(hz)), default=None)
                    if lo is not None and hi is not None:
                        per[lbl]["where"] = f"between {_hz(lo)} and {_hz(hi)}"
                        rows += [float(lo), float(hi)]
                        between = True
        # read between two steps: said once on the card, under its figures (never squeezed beside each)
        betweens = {c.pop("where", None) for c in per.values() if isinstance(c, dict) and str(c.get("where") or "").startswith("between")}
        f_ = _figure(fid, name, per, True, order, rows, short=next(iter(betweens)) if len(betweens) == 1 else "")
        f_["_hover"] = (f"Crosstalk each way at {name[3:]}, read between the steps either side." if between
                        else f"Crosstalk each way at the {name[3:]} step.")
        figs.append(f_)
    # a point card that shows what Worst shows (the same step, the same figures): Worst says it, the card is in All
    # results
    w_fig = next((f for f in figs if f["id"] == "worst"), None)
    for f in figs:
        if f["id"] in ("at1k", "at10k") and w_fig and all(
                (f["per"].get(k) or {}).get("text") == (w_fig["per"].get(k) or {}).get("text")
                and (f["per"].get(k) or {}).get("value") is not None for k in ("L→R", "R→L")) and set(f["rows"]) <= set(w_fig["rows"]):
            f["card"] = False
    # the top end as measured: the series' top tone where the run reads its ends, else 20 kHz
    per = {}
    top_hz = None
    for lbl, d, c in WAYS:
        X = D.get(d) or {}
        x = X.get("atHi") if res.get("ends") and X.get("atHi") else X.get("at20k") or _last_tone(X)
        top_hz = top_hz or (x or {}).get("hz")
        per[lbl] = _xt_cell(x, own, d, X.get("f") or [], list(X.get("hum") or []) + list(X.get("mainsOther") or []))
        per[lbl].pop("where", None)
    if not (_ok(top_hz) and any(abs(float(top_hz) - h) <= 0.02 * h for h in (1000.0, 10000.0))):   # (never a card twice)
        figs.append(_figure("top", "At " + (_hz(top_hz) if _ok(top_hz) else "the top"), per, True, 4,
                            [float(top_hz)] if _ok(top_hz) else []))
    table = _xtalk_table(res, own)
    figs.append(_steps_figure(res, [{"f": f} for f in table["axis"]], 5, "frequencies"))
    _with_missing(table, res, "f", _hz_col)
    _said_once(table)
    for f in figs:                                       # (its rows are frequencies: the table's rows that read them)
        f["rows"] = sorted({i for i in (_match(table["_place"], hz) for hz in f.get("rows") or []) if i is not None})
    return {"figures": figs, "steps": table, "gradeFigure": "worst", "ownSaid": bool(own),
            "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}


def _last_tone(X: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A series that does not reach 20 kHz (an ISO 2/3-octave series ends at 16 kHz): its top tone as read, its reading
    or the bound it is under; nothing where its driven input held no tone."""
    f = X.get("f") or []
    if not f:
        return None
    i = len(f) - 1
    if f[i] in (X.get("unheard") or []):
        return None
    at = lambda k: (X.get(k) or [None] * len(f))[i] if i < len(X.get(k) or []) else None      # noqa: E731
    if _ok(at("db")):
        return {"hz": f[i], "db": at("db"), "dp": at("dp")}
    b = at("bound") if _ok(at("bound")) else at("floor")
    return {"hz": f[i], "db": None, "floor": b, "bound": True} if _ok(b) else None


def _xtalk_table(res: Dict[str, Any], own: Optional[dict]) -> Dict[str, Any]:
    """Every frequency either direction read a row, each direction's figures from its own points at that frequency
    (a direction that lacks one is a dash there, never another frequency's reading)."""
    D = res.get("directions") or {}
    # (the two directions' frequencies are one step where they lie within the sweep's own rounding of each other)
    # (the rows, one function's: each direction's own point on each, never two of one direction)
    align = xtalk_rows((D.get("LR") or {}).get("f") or [], (D.get("RL") or {}).get("f") or [], res.get("nominal") or [])
    fs_ = [r["f"] for r in align]
    head, top, numeric = ["Frequency"], [["", 1]], []
    for lbl, d, c in WAYS:
        top.append([f"{lbl} (driven {c}, heard on {'R' if c == 'L' else 'L'})", 3 if own else 1])
        numeric.append(len(head))
        head.append("Crosstalk")
        if own:
            numeric += [len(head), len(head) + 1]
            head += ["Analyzer's loopback", "Margin over loopback"]
    head.append("Note")
    top.append(["", 1])
    # a direction's column to the places its least precise point carries: a bound, or a reading near its floor, is
    # whole dB, and then so is the column (one number of decimals a column)
    def at(X, k, j):
        v = X.get(k) or []
        return v[j] if j is not None and j < len(v) else None
    rows, flags = [], []
    # (a mark belongs to the point it was made for: the point of its direction nearest the frequency it names, within
    # its tolerance, never every point near that frequency)
    def marked(fs: Sequence[Any], at_hz: Sequence[Any], within) -> set:
        out = set()
        for u in at_hz or []:
            if not _ok(u):
                continue
            near = [(abs(float(f) - float(u)), j) for j, f in enumerate(fs or []) if _ok(f) and abs(float(f) - float(u)) <= within(float(f))]
            if near:
                out.add(min(near)[1])
        return out
    unheard = {d: marked((D.get(d) or {}).get("f"), (D.get(d) or {}).get("unheard"), lambda f: 2e-3 * f) for d in ("LR", "RL")}
    hummed = {d: marked((D.get(d) or {}).get("f"), list((D.get(d) or {}).get("hum") or []) + list((D.get(d) or {}).get("mainsOther") or []),
                        lambda f: 0.01) for d in ("LR", "RL")}
    rways = list(res.get("retakenDriven") or [])
    again: Dict[str, set] = {"LR": set(), "RL": set()}
    for k, x in enumerate(res.get("retaken") or []):
        w = WAY_OF_DRIVEN.get(rways[k]) if k < len(rways) else None
        for lbl, d, c in WAYS:
            if w in (None, lbl):
                again[d] |= {(j, w) for j in marked((D.get(d) or {}).get("f"), [x], lambda f: 1e-3 * f)}
    tips = []
    for rw in align:
        f = rw["f"]
        row, notes = [_hz_col(f)], []
        owns = {}
        for lbl, d, c in WAYS:
            X = D.get(d) or {}
            j = rw["lr" if d == "LR" else "rl"]
            fj = float((X.get("f") or [])[j]) if j is not None else None      # (this direction's own frequency here)
            if fj is not None:
                owns[lbl] = fj
            db, bd = at(X, "db", j), at(X, "bound", j)
            if j is not None and j in unheard[d]:
                row.append(DASH)
                notes.append(f"{lbl}: driven input heard no tone")
            elif _ok(db):
                row.append(_db(db, 1))                    # (one decimal, as its cards; a bound whole dB, with "<")
            elif _ok(bd):
                row.append(_lt(bd, 0))
                if j in hummed[d]:
                    notes.append(f"{lbl}: a bound, the hum beside it")
            else:
                row.append(DASH)
            if own:
                o = _own_step(own, d, j)
                row.append((_lt(o["value"], 0) if o["bound"] else _db(o["value"], 1)) if o else DASH)
                # a margin only where the point was counted: a bound's comparison settles nothing (the baseline's
                # margin as it shows it, its standing by the baseline's rules: the card's own)
                counted = o and _ok(db) and o.get("margin") is not None
                row.append(_db(o["margin"], 1, signed=True) if counted and not o["bound"] else DASH)
                if counted:
                    st, _ = _standing_own(o)
                    if st == "limited by the analyzer":
                        notes.append(f"{lbl}: limited by the analyzer")
        # (both directions limited: said once, both ways)
        lim = [n for n in notes if n.endswith(": limited by the analyzer")]
        if len(lim) == 2:
            notes = [n for n in notes if n not in lim] + ["limited by the analyzer, both ways"]
        for lbl, d, c in WAYS:                           # (read again: the point of the direction read again)
            j = rw["lr" if d == "LR" else "rl"]
            for jj, w in sorted(again[d], key=lambda t: str(t[1])):
                if jj == j:
                    notes.append(f"{w} read again" if w else "read again")
        row.append("; ".join(dict.fromkeys(notes)))
        rows.append(row)
        flags.append(notes)
        # (where the two directions were read at frequencies apart, both, on the row's frequency)
        tips.append(", ".join(f"{k} read at {_hz(v)}" for k, v in owns.items()) if len({round(v, 6) for v in owns.values()}) > 1 else "")
    out = {"title": "Sweep data", "head": head, "top": top, "numeric": numeric, "rows": rows, "flags": flags,
           "axis": list(fs_), "said": [_hz(f) for f in fs_], "unit": "Hz",
           "align": [{"f": r["f"], "lr": r["lr"], "rl": r["rl"]} for r in align]}
    if any(tips):
        out["rowTips"] = tips
    return out


# == the DAC source =========================================================================================================

_FREQ_KEY = re.compile(r"^(?P<q>[A-Za-z]+):(?P<f>\d+(?:\.\d+)?)(?::(?P<lv>-?\d+(?:\.\d+)?))?$")
_LEVEL_KEY = re.compile(r"^(?P<q>[A-Za-z]+):(?P<lv>-?\d+(?:\.\d+)?)$")
# the readings of a DAC sweep that are its steps, by the code before the first colon: a frequency sweep's by frequency
# (and level), a level sweep's by level, a crosstalk sweep's by frequency
STEP_CODES = {"tvf": {"response": ("Response", "dB", 3, True), "thdn": ("THD+N", "dB", 1, False),
                      "phaseBetween": ("Phase, L−R", "°", 3, True)},
              "tvl": {"thdnLevel": ("THD+N", "dB", 1, False), "thdnLevelDbv": ("Residual", "dBV", 1, False),
                      "gainNonlinearity": ("Gain non-linearity", "dB", 3, True)},
              "xtalk": {"crosstalk": ("Crosstalk", "dB", 1, False), "crosstalkBand": ("⅓-octave crosstalk", "dB", 1, False),
                        "crosstalkFull": ("Selective crosstalk", "dB", 1, False)}}
XTALK_DB, XTALK_FULL_DB = -20.0, 0.0                     # app.dacsource: the two levels re L1 a DAC's crosstalk is read at
CHECK_PROCS = ("checks.", "turnback.", "path.")             # their readings are the checks' evidence


# the format of the DAC sweep being presented: a DSD sweep's levels are dB SA-CD as they were played, never dBFS
_DSD = contextvars.ContextVar("present_sweeps_dsd", default=False)


def _level_unit() -> str:
    return "dB SA-CD" if _DSD.get() else "dBFS"


def _level_name(lv: Any, l1: Optional[float]) -> str:
    """A level re L1 (a key's code) as the page names it: its real level in dBFS; a DSD sweep's its level in dB SA-CD
    as played (its codes are that level already)."""
    if _DSD.get():
        return NM.level_name(float(lv), "dsd")
    v = float(lv) + (float(l1) if _ok(l1) else 0.0)
    return NM.level_name(v)


def dac(m: str, res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    token = _DSD.set(PR.is_dsd(res))
    try:
        return _dac(m, res, got)
    finally:
        _DSD.reset(token)


def _dac(m: str, res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    from . import dacviews as DV
    d = res.get("dac") or {}
    record = d.get("record") or {}
    tests = record.get("testLevels") or {}
    l1 = d.get("l1Dbfs")
    levels = DV._Levels(res)
    results = d.get("results") or []
    unverified = any((p.get("record") or {}).get("polarityRelativeToUnverifiedInput") for p in results)
    codes = STEP_CODES[m]
    # every step reading: {code: {(x, level): {channel: reading}}}
    by: Dict[str, Dict[Tuple[float, Optional[float]], Dict[str, dict]]] = {}
    other: List[Tuple[str, List[dict]]] = []
    for p in results:
        proc = str(p.get("procedure") or "")
        keyed: Dict[str, List[dict]] = {}
        for r in p.get("readings") or []:
            k = str(r.get("key") or "")
            code = k.split(":")[0]
            mt = (_LEVEL_KEY if m == "tvl" else _FREQ_KEY).match(k)
            if code in codes and mt:
                x = float(mt.group("lv") if m == "tvl" else mt.group("f"))
                lv = None if m == "tvl" else (float(mt.group("lv")) if mt.groupdict().get("lv") else None)
                if code == "crosstalkFull":
                    lv = XTALK_FULL_DB
                elif code in ("crosstalk", "crosstalkBand"):
                    lv = XTALK_DB
                cell_ = by.setdefault(code, {}).setdefault((x, lv), {})
                cell_.setdefault(str(r.get("channel") or "LR"), r)
            elif not proc.startswith(CHECK_PROCS):
                keyed.setdefault(k, []).append(r)
        if keyed:
            other.append((proc, [r for rs in keyed.values() for r in rs]))
    figs = {"tvf": _dac_tvf, "tvl": _dac_tvl, "xtalk": _dac_xtalk}[m](res, by, levels, unverified, l1, tests)
    with_help(figs)
    for f in figs:                                     # (a DAC's figure opens its own topic: no generator, no tries)
        base = re.sub(r":-?\d+(?:\.\d+)?$", "", f["id"])
        f["topic"] = DAC_TOPIC.get(f"{m}:{base}") or DAC_TOPIC.get(base) or f["topic"]
    for f in figs:                                     # the quantity each is a reading of, as an analogue sweep's figures
        f["quantity"] = DAC_QUANTITY.get(re.sub(r":-?\d+(?:\.\d+)?$", "", f["id"]), f["id"])
    _dac_decimals(m, figs)
    _one_percent(figs)
    _merge_shown(figs)
    table = _dac_table(m, by, levels, unverified, l1)
    _said_once(table)
    for f in figs:                                     # (its rows are steps by frequency or level: the table's rows)
        f["rows"] = sorted({i for i in (_match(table["axis"], x) for x in f.get("rows") or []) if i is not None})
    # the record's other readings, procedure by procedure, as "All results" prints them (the checks' own are their
    # evidence)
    named = {x: _part_name(x, tests, l1) for x in tests}
    rec = []
    for proc, rs in other:
        keys = list(dict.fromkeys(str(r.get("key")) for r in rs))
        xt = [k for k in keys if m == "xtalk" and k.startswith("crosstalk")]      # (a crosstalk reading: by its direction)
        rows, once = [], []
        for k in keys:
            if k in xt:
                continue
            here: List[int] = []
            got = DV._rows_of([r for r in rs if str(r.get("key")) == k], levels, True, here)
            once += [len(rows) + i for i in here]
            rows += [[PR._by_name(str(x), named) for x in row] for row in got]
        if rows:
            rec.append({"title": PR._section_title(DV._procedure_title(proc)), "rows": rows, **({"once": once} if once else {}),
                        "notes": [PR._by_name(PR._tones_said(str(x), named, record.get("ranges") or {}), named) for x in DV._notes_of(rs)]})
        if xt:
            # each reading is the channel that heard it: R's (L→R) first, then L's (R→L), as the cards and the table
            ways = [[PR._by_name(str(row[0]), named)] + ([row[2], row[1]] if len(row) == 3 and row[2] != "" else list(row[1:]))
                    for k in xt for row in DV._rows_of([r for r in rs if str(r.get("key")) == k], levels, True)]
            rec.append({"title": PR._section_title(DV._procedure_title(proc)) + ", by direction", "rows": ways, "notes": [], "ways": True})
    # (the DAC's answers, as a single-level run's record gives them: the rows of a person's typed words marked, never
    # split, worded or counted; since 0.29.0)
    from . import terms as TM
    answers = DV.answer_rows(res)
    if answers:
        rec.append({"title": "The record", "rows": [[TM.Typed(x) if TM.is_typed(x) else str(x) for x in row] for row in answers],
                    "notes": [], **({"typed": [i for i, row in enumerate(answers) if any(TM.is_typed(x) for x in row[1:])]}
                                    if any(TM.is_typed(x) for row in answers for x in row[1:]) else {})})
    rec, shared = PR.hoist_shared(rec)
    stimuli = _dac_levels(m, res, by, l1)
    parts = [{"id": x, "name": named[x], "kind": ((record.get("signals") or {}).get(x) or {}).get("spec", {}).get("kind")}
             for x in tests]
    return {"source": "dac", "kind": "sweep", "figures": figs, "steps": table, "stimuli": stimuli, "parts": parts,
            "views": _dac_sweep_views(res, stimuli, l1, m), "record": rec, "recordShared": shared, "stimWord": "Level",
            "gradeFigure": None}


def _part_name(part: str, tests: Dict[str, Any], l1: Optional[float]) -> str:
    """A part of a sweep as a step names it: its frequency and level ("997 Hz, −20 dBFS"), crosstalk's with the channel
    driven ("997 Hz, L driven, −20 dBFS"), a level sweep's by its level; digital zero as such."""
    t = tests.get(part) or {}
    lvl = t.get("level")
    level = NM.level_name(lvl, "dsd" if str(t.get("unit") or "").endswith("SA-CD") or part.startswith("dsd:") else "pcm") if lvl is not None else "digital zero"
    bits = part.split(":")
    if bits[0] in ("f", "xt") and len(bits) >= 2:
        try:
            hz = PR._hz(float(bits[1]))
        except ValueError:
            return level
        ch = f", {bits[2]} driven" if bits[0] == "xt" and len(bits) > 2 and bits[2] in ("L", "R") else ""
        return f"{hz}{ch}, {level}"
    if bits[0] == "lin":
        return f"{level}, linearity"
    return level


def _dac_levels(m: str, res: Dict[str, Any], by: Dict[str, Any], l1: Optional[float]) -> List[Dict[str, Any]]:
    """The levels a DAC sweep read its curve at, for the graph's selector (a frequency sweep's THD+N at two levels);
    the highest the default. A view drawn at one level has none to choose."""
    if m != "tvf":
        return []
    lvs = sorted({lv for (x, lv) in (by.get("thdn") or {}) if lv is not None}, reverse=True)
    return [{"id": _nm(lv), "name": _level_name(lv, l1), "level": {"value": float(lv) + (0.0 if _DSD.get() else float(l1 or 0)), "unit": _level_unit()},
             "kind": "sine", "default": i == 0} for i, lv in enumerate(lvs)]


def _nm(v: float) -> str:
    return f"{float(v):g}"


def _dac_sweep_views(res: Dict[str, Any], stimuli: List[Dict[str, Any]], l1: Optional[float] = None, m: str = "") -> List[Dict[str, Any]]:
    """The run's own views of its curve (the graph data stays where it is), each with the levels it draws one at a
    time: a view whose series carry a level's code offers those levels; any other draws its one."""
    views = ((res.get("graph") or {}).get("views")) or {}
    # plain, distinct names: what each draws against what (never L1 or L2)
    names = {"response": "Response", "thdn-frequency": "THD+N vs frequency", "phase": "Interchannel phase",
             "thdn-level": "THD+N vs input level", "thdn-level-db-re-l2-db": "THD+N vs output level",
             "thdn-level-db-re-l1-dbv": "THD+N level", "thdn-level-db-sa-cd-dbc": "Harmonics vs level, in dBc", "linearity-dbfs-db": "Gain non-linearity vs dBFS",
             "linearity": "Gain non-linearity", "crosstalk": f"Crosstalk at {_level_name(XTALK_DB, l1)}, through the low-pass",
             "methods": "Two methods compared", "clock": "Clock timing", "checks": "Path checks",
             "impulse": "Impulse response", "density": "Spectral density", "mtdist": "Multitone TD+N vs frequency"}
    from . import dacviews as DV
    full = DV.full_crosstalk_view(res) if DV.FULL_XTALK_VIEW not in views else None
    names[DV.FULL_XTALK_VIEW] = f"Crosstalk at {_level_name(XTALK_FULL_DB, l1)}, at the tone"
    out = []
    for vid, v in list(views.items()) + ([(DV.FULL_XTALK_VIEW, full)] if full else []):
        keys = [str(s.get("key") or "") for s in v.get("series") or []]
        per = {s["id"]: ("reduced" if any(f":{s['id']}:" in f":{k}:" for k in keys) else "none") for s in stimuli}
        have = [k for k, x in per.items() if x != "none"]
        out.append({"id": vid, "name": names.get(vid) or str(v.get("title") or vid).split(":")[0], "trace": "reduced",
                    "stimuli": have if len(have) > 1 else None, "per": per if len(have) > 1 else None})
        if vid == DV.FULL_XTALK_VIEW and v is full:
            # (the readings at full level, drawn from what the run kept: the view and its series given here, the run's
            # own graph data unchanged)
            out[-1]["series"], out[-1]["axes"] = v["series"], {"title": v["title"], "x": v["x"], "y": v["y"]}
        # (a view of one step quantity: the places its column of the table writes it to, for the cursor, so that one
        # reading reads one way on the page: "−98.1 dB", a bound "< −142 dB")
        cs = {str(s0.get("key") or "").split(":")[0] for s0 in v.get("series") or []}
        specs = {STEP_CODES.get(m, {}).get(c) for c in cs}
        if len(specs) == 1 and None not in specs:
            _, unit, dp, signed = next(iter(specs))
            out[-1]["places"] = {"dp": dp, "boundDp": 0 if unit in ("dB", "dBV") else dp, "signed": bool(signed)}
        ways = _xtalk_view_rows(res, v)
        if ways:
            out[-1]["align"] = ways                      # (the window draws these rows: xtalk_rows, never its own matching)
    return out


def _xtalk_view_rows(res: Dict[str, Any], v: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A DAC crosstalk view's rows (xtalk_rows over its two series, each the channel that heard it: L→R is heard on R),
    the run's nominal steps from its readings' keys: {"keys": {"L", "R"}, "rows": [{"f", "L", "R"}]}, each index into
    that series' points; None for a view with no crosstalk series of both channels."""
    by: Dict[str, dict] = {}
    for s0 in v.get("series") or []:
        if str(s0.get("key") or "").startswith("crosstalk") and s0.get("channel") in ("L", "R") and s0["channel"] not in by:
            by[s0["channel"]] = s0
    if len(by) < 2:
        return None
    nominal = sorted({float(m.group("f")) for p in (res.get("dac") or {}).get("results") or [] for r in p.get("readings") or []
                      for m in [_FREQ_KEY.match(str(r.get("key") or ""))] if m and m.group("q").startswith("crosstalk")})
    rows = xtalk_rows(by["R"].get("x") or [], by["L"].get("x") or [], nominal)
    return {"keys": {c: str(by[c].get("key")) for c in "LR"}, "rows": [{"f": r["f"], "R": r["lr"], "L": r["rl"]} for r in rows]}


# a DAC reading's reason for having no value, in a card's few words, by the words its producer begins it with
SHORT_WHY = {"the capture was not brought onto the DAC's grid": "tone too weak to time the DAC's clock",
             "the part was not analysed onto the DAC's grid": "tone too weak to time the DAC's clock"}


def _short_reason(whole: str, st: str) -> str:
    """Why a reading was withheld or clipped, in a row note's few words: never the standing said twice."""
    rest = whole[len(st) + 1:].strip() if whole.lower().startswith(st + ":") else ""
    if "slip in the stream" in rest:
        return "a dropout in its record"
    head = re.split(r"[:;(]", rest)[0].strip()
    return head if 0 < len(head.split()) <= PR.CARD_WORDS + 2 else ""


def _dac_cell(r: Dict[str, Any], levels: Any, unverified: bool) -> Dict[str, Any]:
    """A DAC step reading as a card shows it (app.present's, copied); a dash's reason in a few words on the card, its
    whole reason in the figure's Detail."""
    m = REF_UNREAD.match(str(r.get("reason") or ""))
    if m and r.get("value") is None:
        # (a DSD response whose reference tone could not be read: said in words, never the part's code)
        rest = m.group(1).strip().rstrip(".")
        tail = re.sub(r"^the tone (?:was )?", "", rest) if rest.startswith("the tone ") else None
        r = dict(r, reason=f"its reference tone {tail}" if tail else f"its reference tone could not be read ({rest})")
    c = PR._dac_cell(r, levels, unverified)
    why = str(c.get("why") or "")
    st = str(c.get("standing") or "")
    if why.strip().lower() in (st.lower(), PR.STANDING_WORDS(st, c.get("limitOf")).lower()):
        # (its why the standing again: the reading's own reason in its place, or nothing)
        said = str((r.get("standing") or {}).get("text") or "").strip()
        head = said.split(",")[0].rstrip(".")
        if said:
            c["whyWhole"] = said
        why = (head[:1].lower() + head[1:]) if head and len(head.split()) <= PR.CARD_WORDS + 2 else ""
        c["why"] = why
    if c.get("value") is None and len(why.split()) > PR.CARD_WORDS:
        c["whyWhole"] = why
        head = why.split(":")[0].strip()
        if head == "not given":                          # (what stands after it is the reason)
            head = re.sub(r"^the time (?=would )", "", why.split(":", 1)[1].strip())
        # (its own words, cut to a card's few at a word: never "see its Detail")
        short = " ".join(head.split()[:PR.CARD_WORDS])
        c["why"] = head if len(head.split()) <= PR.CARD_WORDS else SHORT_WHY.get(head) or (short + "…")
    return c


def _extreme(cand: List[Tuple[float, dict]], fn, key=lambda v: v) -> Optional[Tuple[float, dict]]:
    """The step reading fn picks (max or min of key(value)) among a channel's: a reading over a bound beyond it (a
    bound only where none was read); where none has a value, the first that says why (withheld, clipped), so its card
    keeps that standing; None where there is no reading at all."""
    read = [(x, r) for x, r in cand if _ok(r.get("value")) and r.get("bound") not in ("<", ">")]
    bounds = [(x, r) for x, r in cand if _ok(r.get("value")) and r.get("bound") in ("<", ">")]
    pool = read or bounds
    if pool:
        return fn(pool, key=lambda t: key(float(t[1]["value"])))
    said = lambda r: 0 if str(r.get("reason") or "").startswith(("withheld", "clipped")) else 1      # noqa: E731
    return min(cand, key=lambda t: said(t[1])) if cand else None


def _pick(by: Dict[Tuple[float, Optional[float]], Dict[str, dict]], lv: Optional[float], ch: str, fn) -> Optional[Tuple[float, dict]]:
    """The step reading of one channel that fn picks (max or min of its value), at one level (_extreme's rule)."""
    return _extreme(sorted(((x, rs[ch]) for (x, l), rs in by.items() if l == lv and ch in rs), key=lambda t: t[0]), fn)


REF_UNREAD = re.compile(r"^the reference \S+ could not be read: (.+)$", re.S)     # (dac.meas.dsd.s7_response's dash)


def response_ref(readings) -> Optional[str]:
    """The frequency a converter's stepped response was read against, as its readings say: a PCM run's "dB re the 997 Hz
    tone's level"; a DSD run's "against dsd:f:<hz>" (that tone), "against dsd:t20" (the 1 kHz reference tone), else
    None (nothing read)."""
    for r in readings:
        for n in (r or {}).get("notes") or []:
            n = str(n)
            m = re.search(r"\bdB re the (\d+(?:\.\d+)? k?Hz) tone's level", n)
            if m:
                return m.group(1)
            m = re.search(r"\bagainst dsd:f:(\d+(?:\.\d+)?)\b", n)
            if m:
                return _hz(float(m.group(1)))
            if re.search(r"\bagainst dsd:t\d+\b", n):
                return _hz(1000.0)                      # (a DSD tone at the reference level is played at 1 kHz: dac.meas.dsd.REF_HZ)
    return None


def _dac_tvf(res, by, levels, unverified, l1, tests) -> List[Dict[str, Any]]:
    figs = []
    resp = by.get("response") or {}
    xs = sorted({x for (x, lv) in resp})
    per = {}
    rows = []
    for c in ("L", "R"):
        got = _extreme(sorted(((x, rs[c]) for (x, lv), rs in resp.items() if c in rs), key=lambda t: t[0]), max, abs)
        if not got:
            per[c] = dash("no reading")
            continue
        x, r = got
        cl = _dac_cell(r, levels, unverified)
        if _ok(r.get("value")):
            cl["where"] = "at " + _hz(x)
            rows.append(x)
        per[c] = cl
    # (Frequency response flatness, as the analogue page names it: its reference frequency, as the run read it, in the
    # line under the figure where every channel has its reading; a channel without one keeps its own reason there)
    every = [r for rs in resp.values() for r in rs.values()]
    ref = response_ref(every)
    unread = any(REF_UNREAD.match(str(r.get("reason") or "")) for r in every)
    if ref is None and not unread and not PR.is_dsd(res):
        ref = _hz(997.0)          # (a PCM run that says nothing of it, kept by an earlier version: read against its 997 Hz tone)
    read = bool(per) and all(_ok((per.get(c) or {}).get("value")) for c in ("L", "R") if c in per)
    # (the Detail's reference: the frequency where the run gives one, "not read" only where the run says so, else no row)
    against = ([["Against", f"{ref}, the tone every point is read against", ""]] if ref else
               [["Against", "the reference tone, not read", ""]] if unread else [])
    figs.append(_figure("responseDeparture", "Frequency response flatness", per, True, 1, rows, detail=against,
                        short=f"re {ref}" if ref and read and rows else ""))
    th = by.get("thdn") or {}
    lvs = sorted({lv for (x, lv) in th if lv is not None}, reverse=True)
    for i, lv in enumerate(lvs):
        per, xs_at = {}, []
        for c in ("L", "R"):
            got = _pick(th, lv, c, max)
            if not got:
                per[c] = dash("no reading")
                continue
            cl = _dac_cell(got[1], levels, unverified)
            if _ok(got[1].get("value")):
                cl["where"] = "at " + _hz(got[0])
                xs_at.append(got[0])
            per[c] = cl
        f = _figure(f"worstThdn:{_nm(lv)}", f"Worst THD+N · {_level_name(lv, l1)}", per, True, 2 + i, xs_at)
        figs.append(f)
    ph = by.get("phaseBetween") or {}
    per = {}
    got = _extreme(sorted(((x, rs.get("LR") or next(iter(rs.values()))) for (x, lv), rs in ph.items() if rs), key=lambda t: t[0]), max, abs)
    rows = []
    if got:
        x, r = got
        cl = _dac_cell(r, levels, unverified)
        if _ok(r.get("value")):
            cl["where"] = "at " + _hz(x)
            rows.append(x)
        per["L−R"] = cl
    else:
        per["L−R"] = dash("no reading")
    figs.append(_figure("phaseBetween", "Interchannel phase, largest", per, True, 5, rows))
    figs.append(_figure("frequencies", "Frequencies", {"LR": PR.cell(len(xs), str(len(xs)), "", "count", word=str(len(xs)))}, False, 6))
    figs[-1]["count"] = True
    return figs


def peak_said(readings: Dict[str, Any]) -> str:
    """What a row or a card says of the readings on it ({channel: reading}) made with a DSD test signal over the Scarlet
    Book's peak modulation limit, with its share as the reading's own departure gives it; "" where none was. The channel
    first where only one of several was; each channel's own share where they differ."""
    from dac.meas.dsd import peak_limit, peak_share
    got = {}
    for c, r in readings.items():
        share = next((s for d in (r or {}).get("departures") or () if (s := peak_share(d))), None)
        if share:
            got[c] = share
    if not got:
        return ""
    shares = list(dict.fromkeys(got.values()))
    one = f"{', '.join(got)}: " if len(got) < len(readings) and len(shares) == 1 else ""
    each = shares[0] if len(shares) == 1 else ", ".join(f"{c} {s}" for c, s in got.items())
    return f"{one}test signal at {each} peak modulation, over the Scarlet Book limit of {peak_limit()}"


def _dac_tvl(res, by, levels, unverified, l1, tests) -> List[Dict[str, Any]]:
    figs = []
    th = by.get("thdnLevel") or {}
    xs = sorted({x for (x, lv) in th}, reverse=True)
    per, rows, on = {}, [], {}
    for c in ("L", "R"):
        got = _extreme(sorted(((x, rs[c]) for (x, lv), rs in th.items() if c in rs), key=lambda t: -t[0]), min)
        if not got:
            per[c] = dash("no reading")
            continue
        x, r = got
        on[c] = r
        cl = _dac_cell(r, levels, unverified)
        if _ok(r.get("value")):
            cl["where"] = "at " + _level_name(x, l1)
            rows.append(x)
        per[c] = cl
    figs.append(_figure("lowestThdn", "Lowest THD+N", per, True, 1, rows, test_signal=peak_said(on)))
    if xs:
        top = xs[0]
        per = {c: (_dac_cell(th[(top, None)][c], levels, unverified) if c in th.get((top, None), {}) else dash("no reading"))
               for c in ("L", "R")}
        low = figs[0]["per"] if figs and figs[0]["id"] == "lowestThdn" else {}
        same = all((per.get(c) or {}).get("text") == (low.get(c) or {}).get("text") and (per.get(c) or {}).get("value") is not None
                   for c in ("L", "R"))
        figs.append(_figure("topThdn", f"THD+N at {_level_name(top, l1)}", per, not same, 2, [top],
                            test_signal=peak_said(th.get((top, None), {}))))
    gn = by.get("gainNonlinearity") or {}
    per, rows = {}, []
    for c in ("L", "R"):
        got = _extreme(sorted(((x, rs[c]) for (x, lv), rs in gn.items() if c in rs), key=lambda t: -t[0]), max, abs)
        if not got:
            per[c] = dash("no reading")
            continue
        x, r = got
        cl = _dac_cell(r, levels, unverified)
        if _ok(r.get("value")):
            cl["where"] = "at " + _level_name(x, l1)
            rows.append(x)
        per[c] = cl
    figs.append(_figure("gainNonlinearity", "Gain non-linearity, largest", per, True, 3, rows))
    n = len(sorted({x for code in by for (x, lv) in by[code]}))
    figs.append(_figure("levels", "Levels", {"LR": PR.cell(n, str(n), "", "count", word=str(n))}, False, 4))
    figs[-1]["count"] = True
    return figs


def _dac_xtalk(res, by, levels, unverified, l1, tests) -> List[Dict[str, Any]]:
    """A DAC's crosstalk: each reading is of the channel that heard it (undriven), so L→R (driven L) is the R
    channel's reading."""
    figs = []
    d = res.get("dac") or {}
    worst = {}
    for p in d.get("results") or []:
        for r in p.get("readings") or []:
            if r.get("key") == "crosstalk" and r.get("channel") in ("L", "R"):
                worst.setdefault(r["channel"], r)
    per = {}
    for lbl, heard in (("L→R", "R"), ("R→L", "L")):
        per[lbl] = _dac_cell(worst[heard], levels, unverified) if heard in worst else dash("no reading")
    band = by.get("crosstalk") or {}
    xs = sorted({x for (x, lv) in band})
    rows = []
    for lbl, heard in (("L→R", "R"), ("R→L", "L")):          # the step each worst was read at
        got = _pick(band, XTALK_DB, heard, max)
        if got and _ok(got[1].get("value")) and heard in worst and abs(float(got[1]["value"]) - float(worst[heard].get("value") or 0)) < 1e-6:
            rows.append(got[0])
            per[lbl]["where"] = "at " + _hz(got[0])
    figs.append(_figure("worst", "Crosstalk, worst · " + _level_name(XTALK_DB, l1), per, True, 1, rows))
    for fid, want, order in (("near1k", 1000.0, 2), ("near10k", 10000.0, 3)):
        if not xs:
            continue
        x = min(xs, key=lambda v: abs(math.log(v / want)))
        if abs(math.log(x / want)) > math.log(1.2):
            continue
        per = {}
        for lbl, heard in (("L→R", "R"), ("R→L", "L")):
            r = (band.get((x, XTALK_DB)) or {}).get(heard)
            per[lbl] = _dac_cell(r, levels, unverified) if r else dash("no reading")
        figs.append(_figure(fid, f"Crosstalk at {_hz(x)} · {_level_name(XTALK_DB, l1)}", per, True, order, [x]))
    full = by.get("crosstalkFull") or {}
    if full:
        per, rows_full = {}, []
        for lbl, heard in (("L→R", "R"), ("R→L", "L")):
            got = _pick(full, XTALK_FULL_DB, heard, max)
            if not got:
                per[lbl] = dash("no reading")
                continue
            cl = _dac_cell(got[1], levels, unverified)
            if _ok(got[1].get("value")):
                cl["where"] = "at " + _hz(got[0])
                rows_full.append(got[0])
            per[lbl] = cl
        figs.append(_figure("worstFull", "Selective crosstalk, worst · " + _level_name(XTALK_FULL_DB, l1), per, True, 4, rows_full))
    figs.append(_figure("frequencies", "Frequencies", {"LR": PR.cell(len(xs), str(len(xs)), "", "count", word=str(len(xs)))}, False, 5))
    figs[-1]["count"] = True
    return figs


def _fixed_cell(r: Dict[str, Any], spec: Tuple[str, str, int, bool]) -> str:
    """A step reading in its column: the column's number of decimals and unit, a bound rounded outward."""
    name, unit, dp, signed = spec
    v = r.get("value")
    if not _ok(v):
        return DASH
    b = r.get("bound") if r.get("bound") in ("<", ">") else None
    if b:                                              # (a bound whole dB, rounded outward, as its card)
        bdp = 0 if unit in ("dB", "dBV") else dp
        return f"{b} " + _db(PR._outward(float(v), bdp, b == "<"), bdp, signed=signed, unit=unit)
    if unit == "°":
        return _db(v, dp, signed=signed, unit="") + "°"
    return _db(v, dp, signed=signed, unit=unit)


def _dac_table(m: str, by: Dict[str, Any], levels: Any, unverified: bool, l1: Optional[float]) -> Dict[str, Any]:
    """Every step a row: its frequency (or level), then each quantity's figure per channel, at each level read; a cell
    the run did not read is a dash; a step whose figures are bounds, limited or not judged, or whose DSD test signal passes
    the Scarlet Book's peak modulation limit, says so in its note."""
    codes = STEP_CODES[m]
    cols = []                                       # (code, level, channel, header group, sub)
    for code, (name, unit, dp, signed) in codes.items():
        got = by.get(code) or {}
        lvs = sorted({lv for (x, lv) in got}, key=lambda v: -(v if v is not None else 1e9))
        # (crosstalk's channel is the one that heard it: L→R, heard on R, first)
        chans = sorted({c for rs in got.values() for c in rs}, key=lambda c: ("RL" if m == "xtalk" else "LR").index(c) if c in "LR" else 9)
        for lv in lvs:
            group = name + (f" · {_level_name(lv, l1)}" if lv is not None else "")
            for c in chans:
                sub = {"L": "L", "R": "R"}.get(c, c)
                if m == "xtalk":
                    sub = "L→R" if c == "R" else "R→L"
                cols.append((code, lv, c, group, sub))
    xs = sorted({x for code in codes for (x, lv) in (by.get(code) or {})}, reverse=(m == "tvl"))
    # (a crosstalk sweep: its rows as xtalk_rows gives them, each direction its own frequency on each row; the readings'
    # keys are the run's nominal steps)
    own_x: List[Dict[str, float]] = [{"L": x, "R": x} for x in xs]
    if m == "xtalk":
        per = {c: sorted({x for code in codes for (x, lv), rs in (by.get(code) or {}).items() if c in rs}) for c in "LR"}
        align = xtalk_rows(per["R"], per["L"], xs)
        xs = [r["f"] for r in align]
        own_x = [{"R": per["R"][r["lr"]] if r["lr"] is not None else None, "L": per["L"][r["rl"]] if r["rl"] is not None else None}
                 for r in align]
    head = ["Level" if m == "tvl" else "Frequency"]
    top = [["", 1]]
    for col in cols:
        if top[-1][0] == col[3]:
            top[-1][1] += 1
        else:
            top.append([col[3], 1])
        head.append("L−R" if col[4] == "LR" else col[4])
    head.append("Note")
    top.append(["", 1])
    rows, flags, have = [], [], []
    for xi, x in enumerate(xs):
        row = [_level_name(x, l1) if m == "tvl" else _hz_col(x)]
        said: List[str] = []
        xc = lambda c: own_x[xi].get(c, x) if c in "LR" else x          # noqa: E731  (a channel's own step on the row)
        have.append({codes[code][0] for code, lv, c, group, sub in cols
                     if _ok((((by.get(code) or {}).get((xc(c), lv)) or {}).get(c) or {}).get("value"))})
        missing: Dict[str, List[str]] = {}               # why a cell is no reading: the readings and channels it took
        for code, lv, c, group, sub in cols:
            r = ((by.get(code) or {}).get((xc(c), lv)) or {}).get(c)
            if not r:
                row.append(DASH)                         # (no reading kept there: not played, or a record lost, as 0.17.0 said it)
                continue
            cl = _dac_cell(r, levels, unverified)
            row.append(_fixed_cell(r, codes[code]))
            st = cl.get("standing")
            # a cell that is not a reading as measured: its channel (a direction), its reading and why, the run's own
            # words; a standing every row shares is said once above the table
            who = (sub + " " if sub not in ("LR",) and len(cols) > 1 else "") + codes[code][0] + (f" · {_level_name(lv, l1)}" if lv is not None and m != "xtalk" else "")
            if st in ("not measured", "withheld", "clipped"):
                why = str(cl.get("why") or "").split(":")[0].strip() or "no reading"
                if why.lower() == st:                  # (the standing again: the reading's own reason in its place)
                    why = _short_reason(str(cl.get("whyWhole") or cl.get("why") or ""), st)
                key = (f"not read: {why}" if st == "not measured" else f"{st}: {why}" if why else st)
                missing.setdefault(key, []).append((sub if m == "xtalk" else "") + "|" + codes[code][0])
            elif st and st not in ("measured", "verified", "between"):
                said.append(f"{codes[code][0]}: {PR.STANDING_WORDS(st, None)}")
        # each reason once, with what it cost: every reading of the row, or the readings (and directions) named
        cells = sum(1 for code, lv, c, group, sub in cols if ((by.get(code) or {}).get((xc(c), lv)) or {}).get(c))
        for key, who in missing.items():
            if len(who) == cells:
                said.append(key)
            else:
                ways = list(dict.fromkeys(w.split("|")[0] for w in who if w.split("|")[0]))
                names = list(dict.fromkeys(w.split("|")[1] for w in who))
                said.append(" ".join(x for x in (", ".join(ways), ", ".join(names)) if x) + ": " + key)
        # a DSD step played over the peak modulation limit: its share as the reading's own departure gives it
        over = next((w for code, lv, c, group, sub in cols
                     if (w := peak_said({c: ((by.get(code) or {}).get((xc(c), lv)) or {}).get(c)}))), "")
        if over:
            said.append(over)
        said = list(dict.fromkeys(said))
        row.append("; ".join(said))
        rows.append(row)
        flags.append(said)
    numeric = list(range(1, len(head) - 1))
    return {"title": "Sweep data", "head": head, "top": top, "numeric": numeric, "rows": rows, "flags": flags, "_have": have,
            # (the axis is each step's level as its code holds it: a PCM step's from the maximum input level, a DSD step's in
            # dB SA-CD; `said` names each in dBFS)
            "axis": xs, "said": [_level_name(x, l1) if m == "tvl" else _hz(x) for x in xs],
            "unit": ("dB SA-CD" if _DSD.get() else "dB from the maximum input level") if m == "tvl" else "Hz"}


# == what each figure's name says on hover (at most twelve words) and the Guide's topic its (i) opens =======================

HELP = {"worstThdn": ("worst", "The highest THD+N of any step, and where it was read."),
        "bestThdn": ("best", "Lowest THD+N of the steps whose H2 and H3 lie in band."),
        "bestThdnAll": ("best", "Lowest THD+N of any step, its harmonics in the band or not."),
        "gainMin": ("gainspread", "The device's lowest gain over the steps, and where."),
        "gainMax": ("gainspread", "The device's highest gain over the steps, and where."),
        "phaseFirst": ("phband", "Phase at the first step, the analyzer's own delay taken out."),
        "phaseLast": ("phband", "Phase at the last step, the analyzer's own delay taken out."),
        "levelFirst": ("st_outside", "The first tone's level as the outside source played it."),
        "thdFirst": ("thd20", "THD at the sweep's first step."),
        "steps": ("steps", "How many steps the sweep read."),
        "outAt1": ("outat", "The output where THD+N first rises through 1 %."),
        "outAt3": ("outat", "The output where THD+N first rises through 3 %."),
        "outAt10": ("outat", "The output where THD+N first rises through 10 %."),
        "thdnAtOne": ("thdnone", "THD+N where the output is 1 W, or 1 V."),
        "worstTopThdn": ("worst", "The highest THD+N over the steps the limit grades."),
        "maxOut": ("maxout", "The largest output any step reached."),
        "gainDeparture": ("gainlvl", "How far the gain strays from where the sweep is cleanest."),
        "thdnAt0": ("at0", "THD+N at the step at 0 dBV."), "thdnAt-10": ("at10", "THD+N at the step at −10 dBV."),
        "thdnAt-20": ("at20", "THD+N at the step at −20 dBV."), "thdnAt-40": ("at40", "THD+N at the step at −40 dBV."),
        "lowestThdn": ("steps_table", "The lowest THD+N of any step, and where it was read."),
        "ratio": ("dynamics", "dB of input change for each dB of output past the knee."),
        "noiseMod": ("noise_mod", "How far a third octave's noise moved over the levels."),
        "worst": ("xtalk", "The most of one channel heard in the other, each way."),
        "at1k": ("xtalk", "Crosstalk each way at 1 kHz, read between the steps either side."),
        "at10k": ("xtalk", "Crosstalk each way at 10 kHz, read between the steps either side."),
        "near1k": ("xtalk", "Crosstalk each way at the step nearest 1 kHz."),
        "near10k": ("xtalk", "Crosstalk each way at the step nearest 10 kHz."),
        "top": ("xtalk", "Crosstalk each way at the sweep's top frequency."),
        "worstFull": ("xtalk", "The most of one channel heard in the other, at full level."),
        "responseDeparture": ("gainspread", "The response's largest departure from its level at the reference frequency."),
        "phaseBetween": ("phband", "The largest phase difference between the channels, and where."),
        "frequencies": ("steps", "How many frequencies the sweep read."),
        "topThdn": ("at0", "THD+N at the sweep's loudest level."),
        "gainNonlinearity": ("gainlvl", "The gain's largest departure from a straight line, and where."),
        "levels": ("steps", "How many levels the sweep read."),
        "band": ("band", "The band and weighting the run's THD+N was read in."),
        "probeGain": ("maxout", "The gain the probe read, that set each step's level.")}


# the tile an analogue sweep's figure was drawn in before 0.11.0, by its key (docs/api.md's `tile` keys: the window's
# `tile` command still takes them, every card of a key at once)
SWEEP_TILE = {"worstThdn": "worst", "bestThdn": "best", "gainMin": "gainspread", "gainMax": "gainspread", "phaseFirst": "phband",
              "phaseLast": "phband", "thdFirst": "thd20", "steps": "steps", "outAt1": "outat", "outAt3": "outat", "outAt10": "outat",
              "thdnAtOne": "thdnone", "maxOut": "maxout", "gainDeparture": "gainlvl", "thdnAt0": "at0", "thdnAt-10": "at10",
              "thdnAt-20": "at20", "thdnAt-40": "at40", "ratio": "dynamics", "noiseMod": "noise_mod", "worstTopThdn": "worst",
              "levelFirst": "st_outside", "worst": "xtalk", "at1k": "xtalk#2", "at10k": "xtalk#3", "top": "xtalk#4"}


# a DAC sweep's figures and the Guide topics their (i) opens (the analogue ones name the generator, the tries, a level)
DAC_TOPIC = {"responseDeparture": "dac_sweep_response", "worstThdn": "dac_sweep_thdn", "tvl:lowestThdn": "dac_sweep_thdn",
             "topThdn": "dac_sweep_thdn", "gainNonlinearity": "dac_sweep_linearity", "phaseBetween": "dac_sweep_phase",
             "xtalk:worst": "dac_xtalk", "near1k": "dac_xtalk", "near10k": "dac_xtalk", "worstFull": "dac_xtalk",
             "frequencies": "dac_steps", "levels": "dac_steps"}


def with_help(figs: List[Dict[str, Any]]) -> None:
    for f in figs:
        topic, hover = HELP.get(f["id"]) or HELP.get(re.sub(r":-?\d+(?:\.\d+)?$", "", f["id"]).replace(":", "")) or (None, "")
        if f["id"].startswith("worstThdn:"):
            topic, hover = "worst", "The highest THD+N of any frequency at this level."
        f["topic"], f["hover"] = topic, hover


# == the notices: one a cause, counted from the run's figures ===============================================================

# what a notice says of a check by its id: (its head with the steps counted, the one thing that helps as the page names
# it); a check of an id not here makes no notice of its own (its row in the checks says it)
NOTICE = {
    "sweep.harmonics_unread": ("Too few FFT bins to read harmonics at {n}", "Raise FFT size, then measure again."),
    "sweep.harmonics_beside": ("The tone's skirt covers its harmonics at {n}", "Hann or Blackman-Harris, under Window, reads them."),
    "sweep.points_left_out": ("Left out of the curve: {n}", "Give the device a longer Dwell time."),
    "sweep.never_settled": ("Never settled: {n}", ""),
    "tvl.range_changed": ("The input range changed: noise modulation not judged", "Set the Analyzer input range to the loudest step's range."),
    "sweep.left_off_mains": ("No bin clear of the mains at {n}", "Raise FFT size, then measure again."),
    "xtalk.late": ("Response too late for the sweep's gate", "Use the Stepped method."),
}
SHORT_NOTICE = 120                 # a notice longer than this wraps to three lines in a column 1280 wide allows
NOTICE_REACH = ("sweep.h2_beyond_reach", "sweep.h3_beyond_reach", "sweep.h2_past_band", "sweep.h3_past_band",
                "tvl.h2_beyond_reach", "tvl.h3_beyond_reach", "tvl.h2_past_band", "tvl.h3_past_band")


def _steps_said(n: int, axis_said: Sequence[str], what: str = "step") -> str:
    """'1 step (10 kHz)', '2 steps (17.6 Hz and 23.4 Hz)', '4 steps (10 kHz to 20 kHz)': counted, their ends named."""
    if not axis_said:
        return f"{n} {what}{'' if n == 1 else 's'}"
    if n == 1:
        return f"1 {what} ({axis_said[0]})"
    return f"{n} {what}s ({axis_said[0]} {'and' if n == 2 else 'to'} {axis_said[-1]})"


def notices(m: str, table: Dict[str, Any], checks: List[Dict[str, Any]], p: Dict[str, Any], res: Dict[str, Any],
            names: Dict[str, str], again: bool = False) -> List[Dict[str, Any]]:
    """A sweep's notices, most severe first, one a cause: each failed check (what failed, where, the first step); the
    harmonics a step's band or rate cannot read, as one notice; the other causes a person can act on; for a crosstalk
    sweep, the points that read no more than the analyzer's own loopback. A note that changes nothing a person can act
    on is its row in the checks, never a notice."""
    rows = table["run"] + table["tone"]
    out: List[Dict[str, Any]] = []
    if p.get("source") == "dac":
        out = PR._notices(table, checks, names, p.get("figures") or [], again, res)
        steps = p.get("steps") or {}
        for n in out:                              # (two lines at most at 1280 wide: what to look at is in its row)
            if len(n["text"]) > SHORT_NOTICE and "; if it fails there again" in n["text"]:
                n["text"] = n["text"].split("; if it fails there again")[0] + "."
            if n.get("level") != "bad":
                continue
        return out
    by_id = {}
    for k in checks:
        by_id.setdefault(str(k["id"]).split(":")[0], []).append(k)

    def row_of(k):
        return next((r for r in rows if k["id"] in r["members"]), None)
    for r in rows:
        if r["label"] != "failed":
            continue
        ms = [k for k in checks if k["id"] in r["members"] and k["label"] == "failed"]
        at = [s for k in ms for s in k.get("atNames") or []]
        where = (" at " + at[0]) if len(at) == 1 else f" at {len(at)} steps" if at else ""
        # the fault, never the check's name ("Response inside the sweep's gate" is what passed): its notice's words, or
        # the producer's own first sentence
        cid = str(ms[0]["id"]).split(":")[0] if ms else ""
        if cid in NOTICE:
            head, do = NOTICE[cid][0].replace(" at {n}", "").replace("{n}", "") + where, NOTICE[cid][1]
        else:
            first = re.split(r"(?<=[.:])\s", str(((ms[0].get("evidence") or {}).get("words")) if ms else "").strip())[0].rstrip(".:")
            head, do = (first or r["name"]) + where, r.get("do") or ""
        text = f"{head}." + (f" {do}" if do else "")
        out.append({"id": NM.notice_id(r.get("family"), r["name"]), "level": "bad", "cause": "failed", "text": PR._shorten(text),
                    "head": head, "rows": [r["id"]], "action": None})
    # the harmonics the band or the rate cannot read: one cause, its steps counted once
    reach = [k for cid in NOTICE_REACH for k in by_id.get(cid, [])]
    every = [x for x in p["steps"].get("allRows") or [] if re.match(r"H\d (outside the band|out of reach)", x)]
    marked = [i for i, fl in enumerate(p["steps"].get("flags") or []) if every or any(re.match(r"H\d (outside the band|out of reach)", x) for x in fl)]
    if reach or marked:
        idx = sorted({i for k in reach for i in k.get("atRows") or []} | set(marked))
        said = [p["steps"]["said"][i] for i in idx]
        beyond = any(str(k["id"]).split(":")[0].endswith("beyond_reach") for k in reach) or any(
            "out of reach" in x for i in marked for x in p["steps"]["flags"][i])
        at = (f" at {_steps_said(len(idx), said)}" if idx else " at every step" if m == "tvl" else "")
        text = (f"Harmonics outside the band{at}: THD+N reads low. "
                + ("Raise Analyzer sample rate (Analyzer page) and Measurement bandwidth." if beyond
                   else "Widen Measurement bandwidth, at an Analyzer sample rate that offers it."))
        out.append({"id": "do:reach", "level": "warn", "cause": "reach", "text": PR._shorten(text),
                    "head": f"Harmonics outside the band{at}".split(" (")[0],
                    "rows": list(dict.fromkeys(row_of(k)["id"] for k in reach if row_of(k))), "action": None, "steps": idx})
    for cid, (head, do) in NOTICE.items():
        if cid in NOTICE_REACH:
            continue
        ks = [k for k in by_id.get(cid, []) if k["label"] not in ("failed", "confirmed", "noted", "none")]
        if not ks:
            continue
        idx = sorted({i for k in ks for i in k.get("atRows") or []})
        said = [p["steps"]["said"][i] for i in idx]
        h = head.format(n=_steps_said(len(idx), said)) if idx else re.sub(r"(?: at|:) \{n\}", "", head).format(n="")
        if cid == "tvl.range_changed":
            loud = max((st.get("inputRange") for st in res.get("steps") or [] if isinstance(st, dict) and _ok(st.get("inputRange"))), default=None)
            do = (f"Set the Analyzer input range to {_sg(loud, 0)} dBV, the loudest step's, then measure again." if _ok(loud) else do)
        h = h[:1].upper() + h[1:]
        text = h + "." + (f" {do}" if do else "")
        out.append({"id": "do:" + cid, "level": "warn", "cause": cid, "text": PR._shorten(text), "head": h,
                    "rows": list(dict.fromkeys(row_of(k)["id"] for k in ks if row_of(k))), "action": None, "steps": idx})
    steps = [st for st in res.get("steps") or [] if isinstance(st, dict)]
    if m in ("tvf", "tvl") and steps and all(st.get("overloaded") for st in steps):
        out.insert(0, {"id": "do:overloaded", "level": "bad", "cause": "overloaded", "head": "Every step overloaded the input",
                       "text": "Every step overloaded the analyzer's input: no figure is the device's. Raise the Analyzer input range, then measure again.",
                       "rows": [], "action": None, "steps": list(range(len(steps)))})
    if m == "xtalk":
        out += _own_notice(p)
    covered = {i for x in out for i in x["rows"]}
    for r in rows:
        r["notice"] = r["id"] in covered
    return out


def _own_notice(p: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Crosstalk points that stand less than three times (9.54 dB) clear of the analyzer's own loopback curve: what
    is read there is partly the analyzer's, or its cabling's. Counted from the step table's own comparison."""
    t = p.get("steps") or {}
    if "Margin over loopback" not in (t.get("head") or []):
        return []
    every = any("limited by the analyzer" in x for x in t.get("allRows") or [])     # (said once above the table)
    idx = [i for i, fl in enumerate(t.get("flags") or []) if every or any("limited by the analyzer" in x for x in fl)]
    if not idx:
        return []
    said = [t["said"][i] for i in idx]
    text = (f"Not clear of the analyzer's own crosstalk at {_steps_said(len(idx), said)}: partly the analyzer's or its leads'. "
            "Try separate screened leads.")
    return [{"id": "own", "level": "warn", "cause": "own", "text": PR._shorten(text),
             "head": f"Near the analyzer's own crosstalk at {len(idx)} step{'s' if len(idx) != 1 else ''}", "rows": [], "action": "steps",
             "steps": idx}]
