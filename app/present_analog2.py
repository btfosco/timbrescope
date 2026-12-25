"""Square & triangle, Maximum output, Switching transients (pop), the Signal generator and Wow & flutter as app.present
builds a page: their figures (the cards' and every other), what they read as rows of a table (a maximum search's levels
and frequencies), their checks and their notices. Only the analyzer's own generator, or what reaches its inputs, plays
these pages: their runs are analogue runs alone. It is app.present's own adapter for them, built on its pieces (cell,
the figures, the check table, the verdict line) as the other pages' are (app.present_pages, app.present_check): the
window draws what it gives with the one page code (app/ui/js/present.js).

The rule is app.present's: no claim moves. Every figure is a reading the run stored, copied with its bound and its
standing, to the decimals the page's tiles printed it to before; a figure the run did not read is a dash with why, never
worked out for it; a channel's figure is never made from the other's. Counts are counted from the run's own record."""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import present as PR
from . import present_sweeps as SW
from . import words as W

DASH = "—"
MINUS = "−"
PAGES = ("wave", "maxout", "pop", "gen", "wf")
# why three of these pages are not read on a DAC project, and where a DAC's nearest reading is (the window's ELSEWHERE2,
# word for word); Switching transients and Wow & flutter listen, and are read there
ELSEWHERE = {
    "wave": "Square & triangle response plays the analyzer’s own square or triangle into an analogue device, while a DAC project plays "
            "test signals through the DAC: a DAC’s step response and filter are read on Out-of-band tests.",
    "maxout": "Maximum output raises the analyzer’s own tone until the device distorts, while a DAC project plays test signals "
              "through the DAC: a DAC’s maximum input level is read by its check, DAC: device and path.",
    "gen": "The Signal generator plays from the analyzer’s own outputs, while a DAC project plays test signals through the "
           "DAC: a DAC’s own test tones are played and read on Level & distortion.",
}


def _ok(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _m(v: float, dp: int) -> str:
    t = PR._m(v, dp)
    return t.replace(MINUS, "") if float(t.replace(MINUS, "-")) == 0 else t          # (never "−0.00")


def _sg(v: float, dp: int) -> str:
    s = PR._sg(v, dp)
    return s.lstrip("+").replace(MINUS, "") if float(s.replace(MINUS, "-").lstrip("+") or 0) == 0 else s


def dash(why: str, standing: str = "not measured") -> Dict[str, Any]:
    return PR.cell(None, DASH, why=why, standing=standing)


def _clip(cl: Dict[str, Any], why: str = "") -> Dict[str, Any]:
    """The analyzer's input clipped while this was read (as the four pages of app.present_analog say it): a figure read,
    a bound or one under the noise has the standing "clipped", its value, its sign and its own reason kept ("not settled
    before the next edge"), the clipping said once, in the run's notice; a dash keeps its own reason (not playing, not
    seen at the rate). `why`: what the clipping does to this figure, where it says more ("the peak is larger")."""
    if cl.get("value") is None and not (cl.get("kind") == "word" and cl.get("text") not in (None, DASH)):
        return cl                                       # (a dash; a word read, as a polarity, is a reading too)
    if cl.get("standing") in (None, "measured", "a bound", "below the noise"):
        cl["standing"] = "clipped"
    if why:
        cl["why"] = "; ".join(x for x in (cl.get("why"), why) if x)
    return cl


_NUM = re.compile(r"([+−-]?)(\d+(?:\.\d+)?)")
_PREFIX = {"": 1.0, "m": 1e3, "µ": 1e6, "n": 1e9, "p": 1e12}


def _away(text: str, raw: float, up: bool) -> str:
    """`text` with its first figure rounded away from what it bounds, at the decimals it shows (up for an "at most",
    down for an "at least"), its sign as it was written: a bound never claims more than what was read."""
    m = _NUM.search(text)
    if not m or not _ok(raw):
        return text
    dp = len(m.group(2).split(".")[1]) if "." in m.group(2) else 0
    v = PR._outward(float(raw), dp, up)
    s = f"{abs(v):.{dp}f}"
    sign = MINUS if v < 0 and float(s) != 0 else ("+" if m.group(1) == "+" and float(s) != 0 else "")
    return text[:m.start()] + sign + s + text[m.end():]


def _scaled(raw: float, unit: str) -> float:
    """A value in volts or watts in the unit it is shown in (mW, µV, …)."""
    return float(raw) * _PREFIX.get(unit[:-1] if len(unit) > 1 and unit[-1] in "VW" else "", 1.0)


def _dbv(v: float, dp: int) -> str:
    """A level in dBV with its sign, as every level on these pages: +8.909, −10.00, 0.000."""
    return _sg(float(v), dp)


def _fig(fid: str, name: str, per: Dict[str, Dict[str, Any]], card: bool, order: float, *, detail=None, short: str = "",
         table: Optional[str] = None, rows: Sequence[int] = (), graded: bool = False, note: str = "") -> Dict[str, Any]:
    f = PR._figure(fid, name, per, card, order, None, graded)
    f["detail"] = [list(d) for d in detail or []]
    f["table"], f["rows"] = table, sorted(set(rows))
    if short:
        f["short"] = short
    if note:
        f["note"] = note
    return f


def _hz(f: Any) -> str:
    """A frequency as the tiles wrote one (QA.hzShort): 1 kHz, 999.8 Hz, 12.5 kHz."""
    if not _ok(f):
        return DASH
    f = float(f)
    return f"{round(f / 10) / 100:g} kHz" if f >= 1000 else f"{round(f * 10) / 10:g} Hz"


def _nb(text: str) -> str:
    """A name a card's head carries beside its title: each figure kept on one line with its unit."""
    return re.sub(r"(\d) (?=(?:k?Hz|dBV|V|W)\b|%)", "\\1\u00a0", text)


def _played(res: Dict[str, Any]) -> str:
    return str(res.get("channelsPlayed") or "LR")


def _v(v: float) -> Tuple[str, str]:
    """A voltage as the tiles printed it (QA.vParts): 1.234 V, 911.2 mV, 13.5 µV; (figure, unit)."""
    t = SW._out_text(v, "V")
    return tuple(t.rsplit(" ", 1)) if t != DASH else (DASH, "")


def _w(w: float) -> Tuple[str, str]:
    t = SW._out_text(w, "W")
    return tuple(t.rsplit(" ", 1)) if t != DASH else (DASH, "")


def _signed_v(v: float) -> Tuple[str, str]:
    """A signed voltage, the sign on the figure: −2.000 V, +350.3 mV."""
    t, u = _v(abs(float(v)))
    return ((MINUS if float(v) < 0 else "+") + t, u)


def _si(v: float, unit: str) -> Tuple[str, str]:
    """Three significant figures and a prefix, as QA.si (an energy: 12.3 mJ)."""
    if float(v) == 0:
        return "0", unit
    for k, p in ((1.0, ""), (1e-3, "m"), (1e-6, "µ"), (1e-9, "n"), (1e-12, "p")):
        if abs(float(v)) >= k or p == "p":
            t = W.sig(float(v) / k, 3)
            if p and abs(float(t.replace(MINUS, "-"))) >= 1000:
                continue
            return t, p + unit
    return W.sig(float(v), 3), unit


def _not_playing(res: Dict[str, Any], c: str) -> bool:
    return c not in _played(res)


def _missing(figs: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{"id": f["id"], "name": f["name"], "why": PR._one_why(f)} for f in figs if f["card"] and all(
        (x or {}).get("value") is None and (x or {}).get("standing") == "not measured" and not (x or {}).get("word")
        for x in f["per"].values())]


# == Square & triangle (app.wave) ============================================================================================

def _beyond(v: float) -> str:
    """A settling not reached by the next edge: the time it was read to, rounded down (never more than it was), one way."""
    return _m(PR._outward(float(v), 1, False), 1)


def _wave(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    sq = res.get("shape") == "Square"
    st = res.get("stimulus") or {}
    clipped = res.get("overloaded") is True
    f0 = res.get("freq")
    figs: List[Dict[str, Any]] = []

    def per(fn) -> Dict[str, Dict[str, Any]]:
        out = {}
        for c in "LR":
            x = C.get(c)
            if _not_playing(res, c) or not isinstance(x, dict):
                out[c] = dash("not playing")
            elif x.get("noSignal"):
                out[c] = dash("no wave came back")
            else:
                cl = fn(x, c)
                out[c] = _clip(cl) if clipped else cl     # (the analyzer's input clipped: added to what it read)
        return out

    def num(key: str, dp: int, unit: str, signed: bool = False, why_none: str = "no reading", **kw):
        def fn(x, c):
            v = x.get(key)
            if not _ok(v):
                return dash(why_none)
            return PR.cell(float(v), (_sg if signed else _m)(float(v), dp), unit, "db" if unit in ("dB", "%") else "plain",
                           standing="measured", **{k: (w(x) if callable(w) else w) for k, w in kw.items()})
        return fn
    edge = f"{_m(st['riseUs'], 2)} µs" if _ok(st.get("riseUs")) else ""         # (one figure, as All results has it)
    fs_k = f"{float(res['fs']) / 1000:g} kHz" if _ok(res.get("fs")) else ""
    drive = res.get("drive") if isinstance(res.get("drive"), dict) else None
    level_d = [["Played", f"a {str(res.get('shape') or 'wave').lower()} at {_hz(f0)}, "
                + (f"{drive.get('text')} (the generator at {W.sig(res['vpp'], 4)} V peak to peak)" if drive and drive.get("text") and _ok(res.get("vpp"))
                   else f"{W.sig(res['vpp'], 4)} V peak to peak at the device's input" if _ok(res.get("vpp")) else DASH)]]
    if sq:
        # the overshoot, graded where a limit was set: against the flat top's own line, its undershoot beside it
        figs.append(_fig("overshoot", "Overshoot", per(num("overshootPct", 2, "%", alt=lambda x: f"undershoot {_m(x['undershootPct'], 2)} %"
                                                            if _ok(x.get("undershootPct")) else "")), True, 1, graded=True,
                         detail=[["Against", "the flat top's own line"],
                                 ["The edge", (f"the stimulus's own, {edge} at {fs_k}: " if edge else "the stimulus's own: ")
                                  + "a resonance above about 0.15 × the rate is barely excited by it"]]))
        figs.append(_fig("rise", "Rise time, 10 to 90 %", per(num("riseUs", 2, "µs", alt=lambda x: f"fall {_m(x['fallUs'], 2)} µs" if _ok(x.get("fallUs")) else "")),
                         True, 2, note=f"The stimulus's own rise time is {edge}: a rise near it is the stimulus's" if edge else "",
                         detail=[["The stimulus's own", (edge + f" at {fs_k}") if edge else DASH],
                                 ["Read", "on the averaged period, lined up on its own rising edge"]]))

        def ring(x, c):
            settle = (f"settles in {_m(x['settleUs'], 1)} µs" if _ok(x.get("settleUs")) else
                      f"not settled in {_beyond(x['settleBeyondUs'])} µs" if _ok(x.get("settleBeyondUs")) and x.get("settleBeyondUs") else "")
            if not _ok(x.get("ringKhz")):
                # (read, and none found: no ring as large as 0.5 % of the step, a bound on its size; its settling beside it)
                cl = dash("no ringing over 0.5 % of the step", "a bound")
                if settle:
                    cl["alt"] = settle
                return cl
            return PR.cell(float(x["ringKhz"]), _m(x["ringKhz"], 1), "kHz", "plain", standing="measured", alt=settle)
        rang = any(_ok((C.get(c) or {}).get("ringKhz")) for c in "LR" if not _not_playing(res, c))
        figs.append(_fig("ring", "Ringing", per(ring), rang, 3 if rang else 20,
                         detail=[["Read", "over the half period after the rising edge, to within 1 %"]]))

        def tilt(x, c):
            if not _ok(x.get("tiltPct")):
                return dash("not settled" if x.get("settled") is False else "half period too short")
            where = ("the top rises: a boost or slow settling" if x.get("topRises") else
                     f"corner ≈ {_m(x['lfCornerHz'], 2 if float(x['lfCornerHz']) < 10 else 1)} Hz" if _ok(x.get("lfCornerHz")) else "")
            return PR.cell(float(x["tiltPct"]), _m(x["tiltPct"], 2), "%", "db", standing="measured", alt=where)
        figs.append(_fig("tilt", "Tilt", per(tilt), True, 4,
                         detail=[["What", "the flat tops' sag, the stimulus's own taken off: the bass corner shows here"]]))
        settle_ = lambda x, c: (PR.cell(float(x["settleUs"]), _m(x["settleUs"], 1), "µs", "plain", standing="measured") if _ok(x.get("settleUs")) else    # noqa: E731
                                PR.cell(float(x["settleBeyondUs"]), "> " + _beyond(x["settleBeyondUs"]), "µs", "plain", bound=">",
                                        standing="a bound", why="not settled before the next edge") if _ok(x.get("settleBeyondUs")) and x.get("settleBeyondUs")
                                else dash("no reading"))
        figs.append(_fig("settle", "Settling time (1 %)", per(settle_), False, 21))
        figs.append(_fig("undershoot", "Undershoot", per(num("undershootPct", 2, "%")), False, 22))
        figs.append(_fig("fall", "Fall time", per(num("fallUs", 2, "µs")), False, 23))
        figs.append(_fig("corner", "Low corner, from the tilt", per(num("lfCornerHz", 2, "Hz", why_none="none worked out")), False, 24))
        slew_dp = 3
    else:
        figs.append(_fig("linearity", "Linearity error", per(num("linearityPct", 3, "%")), True, 1,
                         detail=[["What", "the ramps' largest bend from a straight line"]]))
        stim_flat = f"the stimulus's own {_m(st['flatPct'], 1)} %" if _ok(st.get("flatPct")) else ""
        figs.append(_fig("flat", "Flat at the peaks", per(num("flatPct", 1, "%", alt=stim_flat)), True, 2,
                         detail=[["What", "the share of the period the peaks stay flat: more than the stimulus's is clipping or slew limiting"]]))
        figs.append(_fig("symmetry", "Ramp asymmetry", per(num("symmetryPct", 2, "%", signed=True)), True, 4,
                         detail=[["What", "of the period: 0 is symmetrical"]]))
        slew_dp = 4
    figs.append(_fig("slew", "Slew rate", per(num("slewVus", slew_dp, "V/µs",
                                                  alt=lambda x: (f"up {_m(x['slewRiseVus'], slew_dp)} · down {_m(x['slewFallVus'], slew_dp)}"
                                                                   if _ok(x.get("slewRiseVus")) and _ok(x.get("slewFallVus")) else ""))),
                     not sq or not rang, 3 if not sq or not rang else 10,
                     detail=[["The stimulus's own", f"{_m(st['slewVus'], slew_dp)} V/µs" if _ok(st.get("slewVus")) else DASH],
                             ["What", "the fastest slope" if sq else "the ramps' slope, rising and falling"]]))
    figs.append(_fig("slewRise", "Slew rate, rising", per(num("slewRiseVus", slew_dp, "V/µs")), False, 25))
    figs.append(_fig("slewFall", "Slew rate, falling", per(num("slewFallVus", slew_dp, "V/µs")), False, 26))

    # the level and gain: the step between the flat tops (a square's) or the peak to peak (a triangle's)
    def vpp(x, c):
        if not _ok(x.get("vpp")):
            return dash("no reading")
        t, u = _v(float(x["vpp"]))
        return PR.cell(float(x["vpp"]), t, u, "volts", standing="measured")
    figs.append(_fig("vpp", "Peak-to-peak level", per(vpp), False, 11, detail=level_d))
    figs.append(_fig("gain", "Gain against the stimulus", per(num("gainDb", 2, "dB", signed=True)), False, 12,
                     detail=[["Of", "the step between the flat tops" if sq else "the peak to peak"]]))
    if any((C.get(c) or {}).get("polarity") for c in "LR"):
        half = PR._secs(1 / (2 * float(f0))) if _ok(f0) and float(f0) > 0 else ""
        words = {"same": "normal", "inverted": "inverted, or half a cycle late", "unclear": "unclear"}

        def pol(x, c):
            p = x.get("polarity")
            if not p:
                return dash("no reading")
            return PR.cell(None, words.get(p, p), kind="word", standing="measured", word=words.get(p, p),
                           alt=f"phase {_sg(x['phaseDeg'], 1)}°" if _ok(x.get("phaseDeg")) else "")
        figs.append(_fig("polarity", "Polarity", per(pol), False, 13,
                         detail=[["Read", "from the fundamental's phase against the stimulus's: an inversion and a delay of half a cycle read alike"
                                  + (f" (half a cycle at {_hz(f0)} is {half})" if half else "")],
                                 ["The graph", "each trace is lined up on its own rising edge, so the graph doesn't show it"]]))
    # the stimulus's own figures: one of both channels, against which the device's are read
    stim = [("riseUs", "The stimulus's own rise time", 2, "µs"), ("slewVus", "The stimulus's own slew rate", slew_dp, "V/µs")] if sq else \
        [("flatPct", "The stimulus's own flat at the peaks", 1, "%"), ("slewVus", "The stimulus's own slew rate", slew_dp, "V/µs")]
    for i, (k, name, dp, u) in enumerate(stim):
        if _ok(st.get(k)):
            f = _fig("stim:" + k, name, {"LR": PR.cell(float(st[k]), _m(st[k], dp), u, "plain", standing="measured")}, False, 30 + i,
                     detail=[["Of", f"the wave played, as the analyzer made it at {fs_k}" if fs_k else "the wave played"]])
            f["both"] = True
            figs.append(f)
    figs.append(_fig("blocks", "Averages", {"LR": PR.cell(int(res["averages"]), str(int(res["averages"])), "", "count", word=str(int(res["averages"])))}
                     if _ok(res.get("averages")) else {"LR": dash("not recorded")}, False, 40,
                     detail=[["Read", "every period of every block averaged into one" + (f", on the +{int(res['inputRange'])} dBV input range" if _ok(res.get("inputRange")) else "")]]))
    figs[-1]["count"] = True
    stim = [{"id": "wave", "name": _nb(f"{str(res.get('shape') or 'wave').lower()}, {_hz(f0)}"), "hz": None, "default": True}]
    for f in figs:                                     # (every card's figure is read against the wave played)
        if f["card"]:
            f["stimulus"] = "wave"
    return {"figures": figs, "tables": [], "gradeFigure": "overshoot" if sq else None, "stimuli": stim,
            "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}


# == Maximum output (app.maxout) =============================================================================================

AT_MOST = ("compression", "THD floor")


def _bound_of(x: Dict[str, Any]) -> str:
    """The point's own bound (its `bound`, else from its `why` as the tile read it): eq, le (at most), ge (more than),
    none (over the target at every level)."""
    b = x.get("bound")
    if b:
        return b
    if x.get("reached"):
        return "eq"
    why = str(x.get("why") or "")
    return "le" if why in AT_MOST else "none" if why.startswith("over") else "ge"


def _out_cell(x: Optional[Dict[str, Any]], load: Optional[float], rated: Optional[Tuple[str, Any]] = None) -> Dict[str, Any]:
    """A maximum (or a burst's) in watts into the run's load, else volts, with its bound as the search found it: "≤" at
    most (the gain fell, or THD's floor), ">" more than (a limit stopped the search), a dash where over the target at
    every level or nothing came back."""
    if not isinstance(x, dict) or not _ok(x.get("dbv")):
        why = str((x or {}).get("why") or "")
        return dash("no signal at any level tried" if why == "no signal" else
                    "over the target at every level tried" if why.startswith("over") else why or "no reading",
                    "below the noise" if why == "no signal" else "not measured")
    b = _bound_of(x)
    if b == "none":
        return dash("over the target at every level tried")
    w = load and _ok(x.get("watts"))
    t, u = _w(float(x["watts"])) if w else _v(float(x["volts"])) if _ok(x.get("volts")) else (DASH, "")
    val = float(x["watts"] if w else x["volts"]) if t != DASH else None
    where = f"{_dbv(x['dbv'], 2)} dBV"
    if b == "eq":
        cl = PR.cell(val, t, u, "watts" if w else "volts", standing="measured", alt=where)
        if rated and _ok(x.get("againstRatedDb")):
            cl["alt"] = where + f" · {_sg(x['againstRatedDb'], 1)} dB on {rated[0]}"
        return cl
    sign = "≤" if b == "le" else ">"
    up = sign == "≤"
    if val is not None:                                 # (rounded away from what it bounds, in watts or volts and in dBV)
        t = _away(t, _scaled(val, u), up)
    where = _away(where, float(x["dbv"]), up)
    why = str(x.get("why") or "")
    reason = (f"the gain fell {W.sig(x['compressedDb'], 3)} dB first" if why == "compression" and _ok(x.get("compressedDb")) else
              "THD's floor lay over the target" if why == "THD floor" else ("stopped: " + why) if why else "")
    # (its bound in every unit it is given in, the one sign in each: "≤ 8.19 W" and "≤ +18.16 dBV", the bound "≤")
    return PR.cell(val, f"{sign} {t}", u, "watts" if w else "volts", bound=sign, standing="a bound",
                   why=reason, alt=f"{sign} {where}")


def json_same(a: Optional[Dict[str, Any]], b: Optional[Dict[str, Any]]) -> bool:
    keys = ("text", "unit", "bound", "alt", "why")
    return all((a or {}).get(k) == (b or {}).get(k) for k in keys)


def _edge(e: Optional[Dict[str, Any]], side: str) -> str:
    """A half-power edge as the tile marked it: "<" or ">" beyond the sweep, "≥" or "≤" read off a point only at most a
    figure, "?" where the walk ended unknown."""
    if not e or not _ok(e.get("hz")):
        return DASH
    mark = ("<" if side == "lo" else ">") if e.get("beyond") else ("≥" if side == "lo" else "≤") if e.get("atMost") else ""
    f = float(e["hz"])
    if mark:                                            # (a bound rounded away from what it bounds: "<" and "≤" up)
        up = mark in ("<", "≤")
        txt = f"{PR._outward(f / 1000, 2, up):g} kHz" if f >= 1000 else f"{PR._outward(f, 1, up):g} Hz"
    else:
        txt = _hz(f)
    return mark + txt + ("?" if e.get("unknown") else "")


def _maxout(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    load = float(res["loadOhms"]) if _ok(res.get("loadOhms")) and float(res["loadOhms"]) > 0 else None
    tgt = f"{W.sig(res.get('target'), 3)} % {res.get('metric') or 'THD+N'}" if _ok(res.get("target")) else str(res.get("metric") or "")
    across = res.get("mode") == "Across frequency"
    rated_v = res.get("ratedVoltsText") if res.get("ratedByVolts") else None
    rated = (f"the rated {rated_v}" if rated_v else "rated", None)
    figs: List[Dict[str, Any]] = []

    def per(fn) -> Dict[str, Dict[str, Any]]:
        return {c: (fn(C[c], c) if isinstance(C.get(c), dict) and not _not_playing(res, c) else dash("not playing")) for c in "LR"}
    at = f"at {tgt}, {_hz(res.get('freq'))}" + (f", into {W.ohms(load)}" if load else "")
    search = ["Search", "up in 3 dB steps, then halving to 0.1 dB, each channel to its own target"
              + ("; THD+N judged where THD could not be resolved" if res.get("judgedByThdn") else "")]
    held = ("each level held " + W.sig(res["holdS"], 3) + " s before it was read") if _ok(res.get("holdS")) and float(res["holdS"]) > 0 else \
        "short-term: each level played once, one block of it read, none held first"
    reached = all(_bound_of(C[c]) == "eq" for c in "LR" if isinstance(C.get(c), dict) and not _not_playing(res, c))
    figs.append(_fig("max", "Maximum output", per(lambda x, c: _out_cell(x, load, rated)), True, 1, table="steps" if not across else "points",
                     detail=[["Found" if reached else "Searched for", at + (" (the reference of the sweep across frequency)" if across else "")],
                             ["In", "watts into the run's load" if load else "volts: the run named no load"], search, ["Each level", held]]))

    def inp(x, c):
        # (the level the generator played, exactly: never a bound, whatever the maximum is; as the tile gave it)
        if not _ok(x.get("genDbv")):
            return dash("no reading")
        vv = 10 ** (float(x["genDbv"]) / 20)
        t, u = _v(vv)
        b = _bound_of(x)
        return PR.cell(vv, t, u, "volts", standing="measured",
                       why={"eq": "", "none": "the lowest level tried: already over the target"}.get(b, "the level the maximum was read at"),
                       alt=f"{_dbv(x['genDbv'], 2)} dBV" + (f" · gain {_sg(x['gain'], 2)} dB" if _ok(x.get("gain")) else ""))
    figs.append(_fig("input", "DUT input sensitivity", per(inp), True, 2,
                     detail=[["What", "the generator's level at the device's input that gave the maximum: its sensitivity"],
                             ["Searched for", f"{tgt}, {_hz(res.get('freq'))}"]]))
    if any(_ok((C.get(c) or {}).get("againstRatedDb")) for c in "LR"):
        figs.append(_fig("rated", "Maximum output re " + ("rated " + rated_v if rated_v else "rated output"),
                         per(lambda x, c: PR.cell(float(x["againstRatedDb"]), _sg(x["againstRatedDb"], 1), "dB", "db", standing="measured")
                             if _ok(x.get("againstRatedDb")) else dash("only for a maximum found" if not x.get("reached") else "no reading")),
                         False, 12, detail=[["Rated", "as the Project page states it" + (f": its voltage, {rated_v}, as the load differs" if rated_v else "")]]))
    figs.append(_fig("gainMax", "Gain at the level found", per(lambda x, c: PR.cell(float(x["gain"]), _sg(x["gain"], 2), "dB", "db", standing="measured",
                                                                                    why="" if _bound_of(x) == "eq" else "where the search stopped, short of the target")
                                                               if _ok(x.get("gain")) else dash("no reading")), False, 13))
    b = res.get("burst") if isinstance(res.get("burst"), dict) else None
    if b:
        hz = b.get("hz")
        lasts = ""
        if _ok(hz) and float(hz) > 0 and _ok(b.get("cyclesOn")):
            t = float(b["cyclesOn"]) / float(hz)
            lasts = f"{W.sig(1000 * t, 3)} ms" if t < 1 else f"{W.sig(t, 3)} s"
        played = (f"{b.get('cyclesOn')} cycles" + (f" at {_hz(hz)}" if _ok(hz) else "")
                  + (f" after {b['cyclesBefore']} at −{W.sig(b.get('downDb'), 3)} dB" if b.get("cyclesBefore") else f", one a block, {W.sig(b.get('downDb'), 3)} dB down between")
                  + " (after CEA-2006)")
        figs.append(_fig("burst", "Burst output", per(lambda x, c: _out_cell(x.get("burst"), load)), True, 3,
                         detail=[["Played", played]] + ([["The device's own delay", f"{W.sig(b['deviceDelayMs'], 3)} ms"]] if _ok(b.get("deviceDelayMs")) else [])))

        def head(x, c):
            bx = x.get("burst") or {}
            if not _ok(bx.get("headroomDb")):
                return dash("needs both reached")
            return PR.cell(float(bx["headroomDb"]), _sg(bx["headroomDb"], 2), "dB", "db", standing="measured",
                           alt=(f"{_sg(bx['headroomRatedDb'], 2)} dB on {rated[0]}" if _ok(bx.get("headroomRatedDb")) else ""))
        figs.append(_fig("headroom", "Dynamic headroom", per(head), True, 4,
                         detail=[["What", "burst over steady: what the supply gives" + (f" for {lasts}" if lasts else " for the burst")]]))
    if across:
        def under(x, bb):
            ref = x.get("refHz") or x.get("hz")
            return dash(f"already {_m(float(bb['refDbv']) - float(bb['atRefDbv']), 1)} dB under at {_hz(ref)}" if _ok(bb.get("refDbv")) and _ok(bb.get("atRefDbv"))
                        else "already under at the reference")

        def edge_cell(e: Optional[Dict[str, Any]], side: str, alt: str = "") -> Dict[str, Any]:
            # an edge with its mark as the tile wrote it, the mark its bound ("<", ">", "≤", "≥"), and why beside it
            s = _edge(e, side)
            m = re.match(r"^([<>≥≤]?)([\d.]+) (k?Hz)(\??)$", s)
            if s == DASH or not m:
                return dash("no reading")
            bound = m.group(1) or None
            return PR.cell(float(e["hz"]), (m.group(1) + " " if m.group(1) else "") + m.group(2) + m.group(4), m.group(3), "hz",
                           standing="a bound" if bound or m.group(4) else "measured", bound=bound, alt=alt,
                           why=("beyond the sweep" if bound in ("<", ">") else "read off a point only at most a figure" if bound in ("≤", "≥")
                                else "unknown beyond: a limit ended the search there" if m.group(4) else ""))

        def bw(key):
            def fn(x, c):
                bb = x.get(key)
                if not bb:
                    return dash("needs the reference reached" if key == "bandwidth" else "not measured")
                if bb.get("underAtRef"):
                    return under(x, bb)
                return edge_cell(bb.get("hi"), "hi", alt="from " + _edge(bb.get("lo"), "lo"))
            return fn
        ref = next((C[c].get("refHz") for c in "LR" if isinstance(C.get(c), dict) and _ok(C[c].get("refHz"))), None)

        def marks(cells_: Dict[str, Dict[str, Any]]) -> List[List[str]]:
            # the key to a sign only where an edge carries it (the tile's foot said no more)
            shown = " ".join(f"{(x or {}).get('text') or ''} {(x or {}).get('alt') or ''}" for x in cells_.values())
            return ([["<, >", "beyond the sweep"]] if re.search(r"[<>]", shown) else []) + \
                ([["≥, ≤", "read off a point that is only at most a figure, so no further out"]] if re.search(r"[≥≤]", shown) else []) + \
                ([["?", "a limit, or a point only at most a figure, ended the search there: unknown beyond"]] if "?" in shown else [])
        # the half-power band, low to high, one card: its high end the figure, its low end beside it ("from <20.1 Hz")
        hp = per(bw("bandwidth"))
        figs.append(_fig("halfPower", "Half-power band, high end", hp, True, 5,
                         detail=[["What", f"where maximum output is 3 dB under its value at {_hz(ref) if ref else '1 kHz'}, read outward from it"]] + marks(hp)))

        def lo_of(key):
            # the low end, a row of its own in All results, with its mark, its bound and why, as the high end
            def fn(x, c):
                bb = x.get(key)
                if not bb:
                    return dash("needs the reference reached" if key == "bandwidth" else "not measured")
                if bb.get("underAtRef"):
                    return under(x, bb)
                return edge_cell(bb.get("lo"), "lo")
            return fn
        figs.append(_fig("halfPowerLo", "Half-power band, low end", per(lo_of("bandwidth")), False, 14))
        if any((C.get(c) or {}).get("ratedBandwidth") for c in "LR"):
            figs.append(_fig("powerBwLo", "Power bandwidth, low end", per(lo_of("ratedBandwidth")), False, 15))
            pb = per(bw("ratedBandwidth"))
            # (a card only where it differs from the half-power band: the same edges said twice tell nothing)
            same = all(json_same(hp.get(c), pb.get(c)) for c in "LR")
            figs.append(_fig("powerBw", "Power bandwidth, high end", pb, not same, 6,
                             detail=[["What", (f"where maximum output falls 3 dB under the rated output's voltage ({rated_v})" if rated_v
                                               else "where maximum output falls to half the rated power")]] + marks(pb)))
    steps = res.get("steps") or []
    bsteps = (b or {}).get("steps") or [] if b else []
    n = len(steps)
    figs.append(_fig("levels", "Levels tried", {"LR": PR.cell(n, str(n), "", "count", word=str(n))}, False, 30,
                     table="steps" if not across else None, detail=[search]))
    figs[-1]["count"] = True
    if bsteps:                                         # (the burst's own search, counted apart: one count, one number)
        figs.append(_fig("burstLevels", "Levels tried in bursts", {"LR": PR.cell(len(bsteps), str(len(bsteps)), "", "count", word=str(len(bsteps)))},
                         False, 31, detail=[["Played", "the same search again, each level a burst"]]))
        figs[-1]["count"] = True
    tables = [_points_table(res, load)] if across else [_steps_table(res)]
    # what the maximum is read against: the distortion asked for, at its frequency (beside each card's title)
    stim = [{"id": "target", "name": _nb(f"{tgt}, {_hz(res.get('freq'))}" + (f", {W.ohms(load)}" if load else "")), "hz": None, "default": True}]
    for f in figs:
        if f["id"] in ("max", "burst", "headroom"):    # (the input's card carries no output load: its Detail says what was searched for)
            f["stimulus"] = "target"
    return {"figures": figs, "tables": tables, "gradeFigure": None, "stimuli": stim, "stimWord": "Target",
            "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}


def _steps_table(res: Dict[str, Any]) -> Dict[str, Any]:
    """Each level the search played a row: the generator's level, then each channel's output and its distortion; a
    channel the search did not play has no column (never a column of dashes), and the title says which one played."""
    key = "thdn" if res.get("metric", "THD+N") == "THD+N" else "thd"
    name = "THD+N" if key == "thdn" else "THD"
    played = [c for c in "LR" if c in _played(res)] or ["L", "R"]
    rows = []
    for st in res.get("steps") or []:
        outs, dist = [], []
        for c in played:
            x = st.get(c) if isinstance(st.get(c), dict) else {}
            outs.append(SW._dbv(x.get("level")))
            dist.append(SW._db(x.get(key), 1))
        rows.append([SW._dbv(st.get("dbv"))] + outs + dist + ["input clipped" if st.get("overloaded") else ""])
    n = len(played)
    one = {"L": "the left channel", "R": "the right channel"}.get(played[0], "") if n == 1 else ""
    return {"id": "steps", "title": "The levels tried, one by one" + (f", {one} played alone" if one else ""),
            "head": ["Generator"] + played + played + ["Note"],
            "top": [["", 1], ["Output", n], [name, n], ["", 1]], "numeric": list(range(1, 2 * n + 1)), "rows": rows,
            "empty": "No level was played."}


def _points_table(res: Dict[str, Any], load: Optional[float]) -> Dict[str, Any]:
    """Across frequency: each frequency a row, each channel's maximum with its bound."""
    rows = []
    for p in res.get("points") or []:
        cells = []
        for c in "LR":
            x = p.get(c) if isinstance(p.get(c), dict) else None
            cl = _out_cell(x, load) if x else dash("not playing")
            cells.append(cl["text"] + ((" " + cl["unit"]) if cl.get("unit") and cl["text"] != DASH else ""))
        rows.append([_hz(p.get("played") or p.get("f"))] + cells)
    # (the key to the signs only for those the table holds: none, no key)
    keys = [k for sign, k in (("≤", "≤: at most (the gain fell, or THD's floor)"), (">", ">: more than (a limit stopped the search)"))
            if any(str(c).startswith(sign) for r in rows for c in r[1:])]
    return {"id": "points", "title": "The maximum at each frequency", "head": ["Frequency", "L", "R"], "numeric": [1, 2],
            "rows": rows, "empty": "No frequency was read.", "note": "; ".join(keys)}


# == Switching transients (app.pop) ==========================================================================================

def _pop(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    clipped = res.get("overloaded") is True
    load = float(res["loadOhms"]) if _ok(res.get("loadOhms")) and float(res["loadOhms"]) > 0 else None
    figs: List[Dict[str, Any]] = []
    rng = (f"+{int(res['inputRange'])}" if int(res["inputRange"]) else "0") + " dBV" if _ok(res.get("inputRange")) else ""
    listened = [["Listened", (f"{_m(res['duration'], 1)} s" if _ok(res.get("duration")) else DASH) + (f" on the {rng} input range" if rng else "")]]

    def per(fn, need_found: bool = True, clip_why: str = "", quiet_too: bool = False, key: str = ""):
        # (found is None: parts missing left no quiet to hold a peak against; key: a reading a join of the recording can make)
        # need_found: a figure only a pop has (how long it lasts, its energy): a dash where none stood out. Otherwise
        # the figure as read, a channel with no pop "below the noise" (under ten times its quietest quarter second)
        out = {}
        for c in "LR":
            x = C.get(c) if isinstance(C.get(c), dict) else None
            if not x:
                out[c] = dash("no reading")
            elif need_found and not x.get("found"):
                out[c] = dash("no pop", "not measured") if not unjudged(x) else dash("too much of the recording is missing")
            else:
                cl = fn(x, c)
                if not x.get("found") and not quiet_too and cl.get("value") is not None:
                    cl.update(standing="not judged", why="too much of the recording is missing") if unjudged(x) else \
                        cl.update(standing="below the noise", why="under ten times the quiet")
                if key and key in (x.get("atJoin") or ()) and cl.get("value") is not None:
                    cl.update(standing="not judged", why="part of it may be missing" if key == "duration" else
                              "may come from a gap in the recording")
                out[c] = _clip(cl, clip_why) if clipped and not quiet_too else cl
        return out

    def unjudged(x):
        return "found" in x and x["found"] is None

    def peak(x, c):
        if not _ok(x.get("peakV")):
            return dash("no reading")
        t, u = _signed_v(float(x["peakV"]))
        return PR.cell(float(x["peakV"]), t, u, "volts", standing="measured", where=f"{_m(x['atS'], 2)} s in" if _ok(x.get("atS")) else "")
    none = not any(isinstance(C.get(c), dict) and C[c].get("found") for c in "LR")
    figs.append(_fig("peak", "Largest peak", per(peak, need_found=False, clip_why="the peak is larger"), True, 1, graded=True,
                     detail=listened + [["Read", "the largest sample, the analyzer's resting level taken off; its sign is the way it went"]]))

    def apk(x, c):
        if not _ok(x.get("peakADbv")):
            return dash("not read by this run's version" if "peakADbv" not in x else "no reading")
        cl = PR.cell(float(x["peakADbv"]), _dbv(x["peakADbv"], 1), "dBV", "level", standing="measured")
        if _ok(x.get("peakAV")):
            cl["alt"] = " ".join(_v(float(x["peakAV"])))
        return cl
    # (no pop found on either input: the largest peak as read, under the threshold, what it stood out of and how long
    # it listened the cards; what only a pop has, how long it lasts and its energy, a dash in All results)
    figs.append(_fig("aPeak", "A-weighted peak", per(apk, need_found=False, key="peakAV"), not none, 2,
                     detail=[["Read", "20 Hz to 20 kHz, A-weighted: how click-and-pop figures are quoted (1 mV is −60 dBV)"]]))

    def width(x, c):
        if not _ok(x.get("widthMs")):
            return dash("no reading")
        return PR.cell(float(x["widthMs"]), _m(x["widthMs"], 2 if float(x["widthMs"]) < 10 else 1), "ms", "plain", standing="measured")
    figs.append(_fig("width", "Transient duration", per(width, key="duration"), not none, 3,
                     detail=[["Read", "from the first sample to the last over a tenth of the peak"]]))
    if load:
        def energy(x, c):
            if not _ok(x.get("energyJ")):
                return dash("no reading")
            t, u = _si(float(x["energyJ"]), "J")
            return PR.cell(float(x["energyJ"]), t, u, "plain", standing="measured")
        figs.append(_fig("energy", f"Energy into {W.ohms(load)}", per(energy), not none, 4,
                         detail=[["Into", f"the {W.ohms(load)} load the run named, over the time the pop lasts"]]))

    def quiet(x, c):
        if not _ok(x.get("quietDbv")):
            return dash("too much of the recording is missing" if unjudged(x) else "no reading")
        cl = PR.cell(float(x["quietDbv"]), _dbv(x["quietDbv"], 1), "dBV", "level", standing="measured")
        if _ok(x.get("quietRms")):
            cl["alt"] = " ".join(_v(float(x["quietRms"])))
        return cl
    figs.append(_fig("quiet", "Quietest quarter second", per(quiet, need_found=False, quiet_too=True), not load or none, 4 if not load else 2 if none else 11,
                     detail=[["What", "the RMS of the quietest stretch: what the pop stands out of"]]))

    def tpeak(x, c):
        if not _ok(x.get("truePeakV")):
            return dash("not read by this run's version" if "truePeakV" not in x else "no reading")
        t, u = _signed_v(float(x["truePeakV"]))
        return PR.cell(float(x["truePeakV"]), t, u, "volts", standing="measured")
    figs.append(_fig("truePeak", "Largest peak, between the samples", per(tpeak, need_found=False, key="truePeakV"), False, 12,
                     detail=[["Read", "round the sample peak: a switch's edge sharper than the inputs' band rings over it there"]]))

    def rest(x, c):
        if not _ok(x.get("restV")):
            return dash("not read by this run's version" if "restV" not in x else "too much of the recording is missing" if unjudged(x) else "no reading")
        return PR.cell(float(x["restV"]) * 1000, _sg(float(x["restV"]) * 1000, 3), "mV", "plain", standing="measured")
    figs.append(_fig("rest", "The analyzer's resting level, taken off", per(rest, need_found=False, quiet_too=True), False, 13,
                     detail=[["What", "the mean of the quietest stretch: steady, the analyzer's own (the inputs are AC-coupled)"]]))
    figs.append(_fig("listened", "Listened for", {"LR": PR.cell(float(res["duration"]), _m(res["duration"], 1), "s", "plain", standing="measured",
                                                                alt=f"on the {rng} range" if rng else "")}
                     if _ok(res.get("duration")) else {"LR": dash("not recorded")}, none, 3 if none else 20,
                     detail=[["On", f"the {rng} input range, fixed for the run" if rng else "a fixed input range"]]
                     + ([["Asked", f"{W.sig(res['asked'], 3)} s"]] if _ok(res.get("asked")) else [])))
    figs[-1]["both"] = True
    # what the peak is read in: how long it listened, on which range (the tile's foot)
    fig0 = next(f for f in figs if f["id"] == "peak")
    if _ok(res.get("duration")) and not none:          # (with no pop, its own card says it)
        fig0["note"] = f"In {_m(res['duration'], 1)} s of listening" + (f" on the {rng} input range" if rng else "")
    return {"figures": figs, "tables": [], "gradeFigure": "peak",
            "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}


# == Wow & flutter (app.flutter) =============================================================================================

def _pct_text(v: Any) -> str:
    """A percentage as the page has always printed it: three decimals to 0.01 %, four to 0.001 %, then two significant
    figures (app.flutter.pct_text)."""
    from .flutter import pct_text
    return pct_text(float(v)).replace("-", MINUS)


def _wf(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    clipped = res.get("overloaded") is True
    figs: List[Dict[str, Any]] = []
    from .flutter import FLUTTER, PEAK_WORDS, PEAKS
    pw = res.get("peakHow") or PEAK_WORDS[PEAKS.get(res.get("peak"), "p95")]
    fb = res.get("flutterBand") or list(FLUTTER)
    carrier = res.get("carrier")

    def per(fn, timed: bool = False):
        # timed: how long the tone was counted, never "clipped" (a time, not a reading of the input)
        out = {}
        for c in "LR":
            x = C.get(c)
            if not isinstance(x, dict):
                out[c] = dash("no test tone")
            else:
                cl = fn(x, c)
                out[c] = _clip(cl) if clipped and not timed else cl
        return out

    def pc(key, alt_=None):
        def fn(x, c):
            v = x.get(key)
            if not _ok(v):
                return dash("no reading")
            return PR.cell(float(v), _pct_text(v), "%", "plain", standing="measured", alt=alt_(x) if alt_ else "")
        return fn
    std = str(res.get("standard") or "IEC/DIN")
    tone = [["Test tone", f"{W.sig(carrier, 4)} Hz" + (", the analyzer's own" if res.get("plays") else ", played into the inputs")]] if _ok(carrier) else []
    figs.append(_fig("reading", f"Wow & flutter, {std}", per(pc("reading")), True, 1, graded=True,
                     detail=[["Quoted as", f"{std}: {res.get('how')}" if res.get("how") else std],
                             ] + ([["Reported", "with its sign, ± the figure, as AES6 has it"]] if std in ("IEC/DIN", "Unweighted") else []) + tone))
    # the second card: the peak statistic the other way (unweighted beside a weighted figure, weighted beside the
    # unweighted one), never the first card's figure again; under NAB or JIS (an average) it is a peak, said so
    unw = std == "Unweighted"
    other = "weightedPeak" if unw else "unweightedPeak"
    figs.append(_fig("unweighted", f"{'Weighted' if unw else 'Unweighted'}, {pw}", per(pc(other)), True, 2,
                     detail=[["What", f"the speed's swing {'through the weighting' if unw else 'with no weighting'}, {pw}"
                              + ("" if std in ("IEC/DIN", "Unweighted") else f": a peak, where {std} quotes an average")]]))
    figs[-1]["hover"] = ("The speed's swing through the weighting, as a peak." if unw else "The speed's swing with no weighting, as a peak.")

    def speed(x, c):
        if not _ok(x.get("speedErrorPct")):
            return dash("no reading")
        return PR.cell(float(x["speedErrorPct"]), _sg(x["speedErrorPct"], 4), "%", "plain", standing="measured",
                       alt=(f"{_m(x['carrierHz'], 2)} Hz against {W.sig(res.get('nominal'), 4)}" if _ok(x.get("carrierHz")) and _ok(res.get("nominal")) else ""))
    figs.append(_fig("speed", "Speed error", per(speed), True, 3,
                     detail=[["What", "the tone's mean against the test tone's own frequency"]]))

    def line(k: int):
        def fn(x, c):
            L = x.get("lines") or []
            if len(L) <= k:
                # (read, and none stood above the rest: a dash of what was measured, never "not measured")
                return dash("no line above the rest" if k == 0 else "no second line", "below the noise")
            return PR.cell(float(L[k]["pct"]), _pct_text(L[k]["pct"]), "%", "plain", standing="measured", where=f"at {_hz(L[k]['hz'])}")
        return fn
    figs.append(_fig("line", "Largest line in the speed", per(line(0)), True, 4,
                     detail=[["What", "in the speed's spectrum: a line at f Hz is a speed change f times a second"
                              + (", here the flutter the analyzer added" if res.get("plays") else ": something turning that often")]]))
    figs.append(_fig("line2", "Next line in the speed", per(line(1)), False, 5))
    for i, (key, name) in enumerate((("weightedPeak", f"Weighted, {pw}"), ("weightedRms", "Weighted, RMS"), ("weightedAvg", "Weighted, average"),
                                     ("unweightedRms", "Unweighted, RMS"), ("wowRms", "Wow, 0.5 to 6 Hz, RMS"),
                                     ("flutterRms", f"Flutter, {W.sig(fb[0], 3)} to {W.sig(fb[1], 3)} Hz, RMS"), ("driftRms", "Drift, 0.05 to 0.5 Hz, RMS"))):
        if unw and key == "weightedPeak":
            continue                                   # (the second card's own figure)
        figs.append(_fig("w:" + key, name, per(pc(key)), False, 10 + i,
                         detail=[["Read", "average-responding, RMS-calibrated: the meter NAB and JIS quote"]] if key == "weightedAvg" else None))
    figs.append(_fig("carrier", "Measured carrier frequency", per(lambda x, c: PR.cell(float(x["carrierHz"]), _m(x["carrierHz"], 2), "Hz", "hz", standing="measured")
                                                     if _ok(x.get("carrierHz")) else dash("no reading")), False, 20))
    figs.append(_fig("level", "The tone's level", per(lambda x, c: PR.cell(float(x["level"]), _dbv(x["level"], 1), "dBV", "level", standing="measured")
                                                      if _ok(x.get("level")) else dash("no reading")), False, 21))
    figs.append(_fig("seconds", "Counted for", per(lambda x, c: PR.cell(float(x["seconds"]), _m(x["seconds"], 1), "s", "plain", standing="measured")
                                                   if _ok(x.get("seconds")) else dash("no reading"), timed=True), False, 22,
                     detail=[["What", "the stretch the tone was there, its first and last half second left out"]]))
    stim = [{"id": "tone", "name": _nb(f"{W.sig(carrier, 4)} Hz" + (", the analyzer's own" if res.get("plays") else "")), "hz": None, "default": True}] \
        if _ok(carrier) else []
    for f in figs:
        if f["card"] and stim:
            f["stimulus"] = "tone"
    return {"figures": figs, "tables": [], "gradeFigure": "reading", "stimuli": stim, "stimWord": "Test tone",
            "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}


# == the Signal generator (app.gen): what came back, read as Level & distortion reads it ======================================

def _level_in_units(dbv: float, res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    """The level that came back in the page's units, as the tile drew it (tiles.js QA.fmtLevel): dBV with its volts
    beside it, dBu, V (four figures, its dBV beside it), dBr (against the left channel's level or the reference typed)
    or watts into the run's load, the external gain taken off (the figure beside it then the same level at the
    analyzer's inputs, less the gain)."""
    units = str(got.get("units") or "dBV")
    eg = float(got["extGain"]) if _ok(got.get("extGain")) else 0.0
    ref = float(dbv) - eg
    if units == "dBu":
        return PR.cell(float(dbv), _dbv(ref + 2.2185, 3), "dBu", "level", standing="measured", alt=f"{_dbv(ref, 3)} dBV", shown=ref + 2.2185,
                       altShown=ref)
    if units == "V":
        v = 10 ** (ref / 20)
        t, u = ((f"{v:.4f}", "V") if v >= 1 else (f"{v * 1e3:.3f}", "mV") if v >= 1e-3 else (f"{v * 1e6:.3f}", "µV"))
        return PR.cell(float(dbv), t, u, "level", standing="measured", alt=f"{_dbv(ref, 3 if v >= 1e-3 else 1)} dBV",
                       shown=v if v >= 1 else v * 1e3 if v >= 1e-3 else v * 1e6, altShown=ref)
    if units == "dBr":
        if str(got.get("dbrRef") or "Left level") == "Typed":
            r0, of = float(got.get("dbrVal") or 0.0) + eg, f"{_dbv(float(got.get('dbrVal') or 0.0), 1)} dBV typed"
        else:
            L = ((res.get("channels") or {}).get("L") or {}).get("level")
            r0, of = (float(L) if _ok(L) else 0.0), "the left channel's level"
        return PR.cell(float(dbv), _dbv(float(dbv) - r0, 3), "dBr", "level", standing="measured", alt=f"{_dbv(ref, 3)} dBV · 0 dBr is {of}",
                       shown=float(dbv) - r0, altShown=ref, againstLeft=of == "the left channel's level")
    if units == "W":
        r = res.get("loadOhms")
        load = float(r) if _ok(r) and float(r) > 0 else 0.0 if "loadOhms" in res and r is None else float(got.get("load") or 0.0)
        if load <= 0:
            return dash("the run named no load" if "loadOhms" in res and r is None else "name the load first")
        w = 10 ** ((ref - 10 * math.log10(load)) / 10)
        from . import present_pages as PP
        t, u = PP._watts(w)
        return PR.cell(float(dbv), t, u, "watts", standing="measured", alt=f"{_m(ref - 10 * math.log10(load), 1)} dBW",
                       shown=w * {"W": 1, "mW": 1e3, "µW": 1e6, "nW": 1e9, "pW": 1e12}.get(u, 1), altShown=ref - 10 * math.log10(load))
    from . import present_pages as PP
    alt = PP._volts(ref)
    return PR.cell(float(dbv), _dbv(ref, 3), "dBV", "level", standing="measured", alt=alt, shown=ref,
                   altShown=_scaled(10 ** (ref / 20), alt.split()[-1]))


def _gen(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    # (a clipped run: every figure read as the tiles read it, the clipping added to each; the level a bound, as read)
    clipped = res.get("overloaded") is True
    base = PR._analogue(dict(res, overloaded=False) if clipped else res, got)
    sig = res.get("signal") if isinstance(res.get("signal"), dict) else {}
    keep = [f for f in base["figures"] if f["id"] not in ("gain", "match", "xtalk", "polarity", "output")]
    noted = bool(res.get("toneless") or res.get("notOneTone"))
    order = {"level": 1, "thd": 2, "thdn": 3, "snr": 4}
    toneless = "no tone in this signal" if res.get("toneless") else "not one steady tone" if res.get("notOneTone") else ""
    for f in keep:
        f["stimulus"] = None
        f["tile"] = None
        if f["id"] in order:
            f["order"] = order[f["id"]]
        if noted and f["id"] in ("thd", "thdn", "snr"):
            f["card"] = False
        if noted and f["id"] in ("rmsWide", "crest"):
            f["card"], f["order"] = True, {"rmsWide": 2, "crest": 3}[f["id"]]
        if toneless:                                   # (each reading against a tone: a dash, and why, never "no reading")
            for c, x in (f.get("per") or {}).items():
                if (x or {}).get("value") is None and (x or {}).get("why") == "no reading" and f["id"] in ("thd", "thdn", "snr", "sinad", "enob", "noiseLevel",
                                                                                                              "thdnLevel", "thdEven", "thdOdd", "thdGroup"):
                    x["why"] = toneless
    played = (sig.get("text") or "a signal") + (f" at {_dbv(sig['dbv'], 1)} dBV" + (", peak as a sine" if sig.get("kind") != "Sine" else "")
                                                if _ok(sig.get("dbv")) else "")
    C0 = res.get("channels") or {}
    eg = float(got["extGain"]) if _ok(got.get("extGain")) else 0.0
    # the strongest line, where the signal is not one tone: a level of its own, never the level's name for it
    lines = [f"{c}: {_dbv(C0[c]['fundamental'], 3)} dBV" for c in "LR" if _ok((C0.get(c) or {}).get("fundamental"))]
    strongest = ([["The strongest line", " · ".join(lines) + (f", at {W.hz(res['fundamentalHz'], 6)}" if _ok(res.get("fundamentalHz")) else "")]]
                 if lines and res.get("notOneTone") else [])
    detail = {"level": [["Played", played], ["Read", "the RMS of what came back, everything in the band" + (", no tone in it" if res.get("toneless") else "")]]
                       + strongest + [["At", ("the DUT input: the analyzer's inputs less the DUT gain of " + _sg(eg, 1) + " dB") if eg else "the analyzer's inputs"]],
              "thd": [["Harmonics", _harmonics(res, got)], ["Weighting", "never weighted: the weighting shapes THD+N and SNR"]],
              "thdn": [["Band", _band(res)]],
              "snr": [["What", "the tone against the noise, harmonics left out"]],
              "rmsWide": [["What", "everything, no band or weighting: RMS"]], "crest": [["What", "the true peak between samples over the RMS"]]}
    chans = str(sig.get("channels") or "LR")
    for f in keep:
        f["detail"] = detail.get(f["id"], f.get("detail") or [])
        f["table"], f["rows"] = None, []
        # a channel the generator left silent: what it holds is crosstalk and noise, no reading against a tone (as the
        # tiles said: "not playing"); its level stands, as read
        per = f.get("per") or {}
        if "LR" in per and len(chans) == 1:
            per = {"L": dict(per["LR"]), "R": dict(per["LR"])}
        for c in "LR":
            if c not in chans and c in per and (per[c] or {}).get("value") is None and f["id"] not in ("level",):
                per[c] = dash("not playing")
            elif c not in chans and c in per and f["id"] == "level" and (per[c] or {}).get("value") is not None:
                per[c] = dict(per[c], why="not played into: crosstalk and noise")
                f["note"] = f"{c}: not played into, so crosstalk and noise"
        g = PR._figure(f["id"], f["name"], per, f["card"], f["order"], None, f.get("graded"))
        f.update(per=g["per"], standing=g["standing"], why=g["why"])
    figs = keep
    C = res.get("channels") or {}
    thd_pct = str(got.get("thdUnit") or "dB") == "%"
    for f in figs:
        if f["id"] == "level":
            # the level in the page's units, its second form beside it (the tile's); a clipped one what it was at least,
            # in both forms; and a channel that held little of a noise played: said
            per = {"L": dict(f["per"]["LR"]), "R": dict(f["per"]["LR"])} if "LR" in f["per"] else dict(f["per"])
            for c in "LR":
                x = per.get(c) or {}
                lv = (C.get(c) or {}).get("level")
                if x.get("value") is None or not _ok(lv):
                    continue
                cl = dict(_level_in_units(float(lv), res, got), **{k: x[k] for k in ("why",) if x.get(k)})
                shown, alt_shown, left = cl.pop("shown", None), cl.pop("altShown", None), cl.pop("againstLeft", False)
                if clipped and cl.get("value") is not None and _ok(shown) and left:
                    # (in dBr against the left channel's own level, itself clipped: a ratio of two bounds, no bound)
                    cl.update(standing="clipped", why="against the left channel's level, itself clipped")
                elif clipped and cl.get("value") is not None and _ok(shown):
                    # (rounded down at the decimals shown, in both forms: the bound never claims more than what was read)
                    cl.update(text="> " + _away(cl["text"], float(shown), False).lstrip(), bound=">", standing="clipped",
                              why="at least what it read", alt=("> " + _away(cl["alt"], float(alt_shown), False)) if cl.get("alt") and _ok(alt_shown) else "")
                per[c] = cl
            f["per"] = PR._merge(per)
            for c in "LR":
                ch = C.get(c) or {}
                if res.get("toneless") and _ok(ch.get("repeats")) and float(ch["repeats"]) < 50:
                    per = dict(f["per"]) if "LR" not in f["per"] else {"L": dict(f["per"]["LR"]), "R": dict(f["per"]["LR"])}
                    if (per.get(c) or {}).get("value") is not None:
                        per[c] = dict(per[c], why="little of the noise played came back")
                    f["per"] = PR._merge(per)
        if f["id"] == "asym":
            # each channel's own peaks beside its figure (never one channel's under both)
            per = {"L": dict(f["per"]["LR"]), "R": dict(f["per"]["LR"])} if "LR" in f["per"] else dict(f["per"])
            for c in "LR":
                ch, x = C.get(c) or {}, per.get(c) or {}
                if x.get("value") is not None and _ok(ch.get("peakPos")) and _ok(ch.get("peakNeg")):
                    per[c] = dict(x, alt="+" + " ".join(_v(float(ch["peakPos"]))) + " / −" + " ".join(_v(-float(ch["peakNeg"]))))
            f["per"] = PR._merge(per)
        if f["id"] == "thdGroup" and isinstance(res.get("harmonicGroup"), (list, tuple)) and len(res["harmonicGroup"]) == 2:
            f["name"] = f"Harmonics H{res['harmonicGroup'][0]} to H{res['harmonicGroup'][1]}"
        if f["id"] in ("thd", "thdn") and thd_pct:
            # THD and THD+N in per cent where the page asks it (the tile's): the percentage the figure, its dB beside it
            for x in f["per"].values():
                if (x or {}).get("value") is not None and x.get("alt") and str(x["alt"]).endswith("%"):
                    x["text"], x["unit"], x["alt"] = str(x["alt"])[:-1].strip(), "%", f"{x['text']} dB"
        if f["id"] == "snrMeasured":
            # the noise read with the generator off beside it, the input's own noise in its Detail (the tile's)
            for c, x in f["per"].items():
                ch = C.get(c) if c in ("L", "R") else (C.get("L") or {})
                if (x or {}).get("value") is not None and _ok((ch or {}).get("noiseOff")):
                    x["alt"] = f"noise {_dbv(ch['noiseOff'], 1)} dBV"
            ein = [f"{c}: {_dbv(C[c]['ein'], 1)} dBV" for c in "LR" if _ok((C.get(c) or {}).get("ein"))]
            f["detail"] = [["Read", "with the generator off"]] + ([["Input noise", " · ".join(ein)]] if ein else [])
        if f["id"] == "dynamicRange":
            for c, x in f["per"].items():
                ch = C.get(c) if c in ("L", "R") else (C.get("L") or {})
                if (x or {}).get("value") is not None and _ok((ch or {}).get("dynamicRangeRef")):
                    x["alt"] = f"re {_dbv(ch['dynamicRangeRef'], 1)} dBV"
            f["detail"] = [["Read", "the tone 60 dB down, measured from the tone's own level, not the device's maximum"]]
        if clipped and f["id"] != "level":
            # (the clipping added to every figure read then, never put in its place: a dash keeps its own reason)
            for x in f["per"].values():
                _clip(x)
    # what THD+N is made of: its largest share, the other two beside it (the tile's)
    if any(isinstance((C.get(c) or {}).get("made"), dict) for c in "LR"):
        def made(c):
            d = (C.get(c) or {}).get("made")
            if not isinstance(d, dict) or d.get("most") not in (d.get("share") or {}):
                return dash("not playing" if c not in str(sig.get("channels") or "LR") else toneless or "no reading")
            names = PR.MADE_COARSE if d.get("humCoarse") or d.get("humOther") else PR.MADE
            sh = d.get("share") or {}
            rest = " · ".join(f"{names[k]} {PR._made_pct(sh[k])} %" for k in names if k != d["most"] and _ok(sh.get(k)))
            cl = PR.cell(float(sh[d["most"]]) * 100, PR._made_pct(sh[d["most"]]), "%", "plain", standing="measured",
                         alt=f"{names.get(d['most'], d['most'])}" + (f" · {rest}" if rest else ""))
            return _clip(cl) if clipped else cl
        md = [(C.get(c) or {}).get("made") for c in "LR" if isinstance((C.get(c) or {}).get("made"), dict)]
        other = next((d for d in md if d.get("humOther")), None)
        kind = next((d["humKind"]["name"] for d in md if isinstance(d.get("humKind"), dict) and d["humKind"].get("name")), None)
        foot = ([["The mains", f"reads {50 if abs(float(other['humOther']) - 50) <= abs(float(other['humOther']) - 60) else 60} Hz, not the project's "
                                f"{other.get('mains')}: hum is given with the noise"]] if other and _ok(other.get("humOther")) else
                [["The hum", str(kind)]] if kind else
                [["The bins", "too coarse to tell hum from noise: a larger FFT size parts them"]] if any(d.get("humCoarse") for d in md) else [])
        figs.append(_fig("made", "THD+N breakdown", {c: made(c) for c in "LR"}, False, 18,
                         detail=[["What", "the shares of THD+N's power in the band: distortion, hum and noise"]] + foot))
    # what lies above the audio band, as far as the rate shows (the tile's)
    if any(isinstance((C.get(c) or {}).get("oob"), dict) for c in "LR") or _ok(res.get("fs")):
        def oob(c):
            o = (C.get(c) or {}).get("oob")
            if not isinstance(o, dict) or not _ok(o.get("rms")):
                return dash(f"not seen at {_m(float(res.get('fs') or 48000) / 1000, 0)} kHz: 96 or 192 kHz looks further" if float(res.get("fs") or 48000) <= 48000 else "nothing above the band")
            pk = o.get("peak") or {}
            cl = PR.cell(float(o["rms"]), _dbv(o["rms"], 1), "dBV", "level", standing="measured",
                         why="a strong tone up there: oscillation?" if o.get("suspect") else "",
                         alt=(f"peak {_dbv(pk['dbv'], 1)} dBV at {_hz(pk.get('hz'))}" if _ok(pk.get("hz")) and _ok(pk.get("dbv")) else "no peak stands clear"))
            return _clip(cl) if clipped else cl
        oo = next(((C.get(c) or {}).get("oob") for c in "LR" if isinstance((C.get(c) or {}).get("oob"), dict)), None) or {}
        figs.append(_fig("oob", "Out-of-band noise", {c: oob(c) for c in "LR"}, False, 35,
                         detail=[["From", f"{_hz(oo.get('from'))} to {_hz(oo.get('to'))}"]] if _ok(oo.get("from")) and _ok(oo.get("to")) else []))
    # the true peak between the samples, beside the wideband level (the tile's)
    if any(_ok((C.get(c) or {}).get("peakV")) for c in "LR"):
        def tp(c):
            v = (C.get(c) or {}).get("peakV")
            if not _ok(v):
                return dash("no reading")
            t_, u = _v(float(v))
            cl = PR.cell(float(v), t_, u, "volts", standing="measured")
            return _clip(cl) if clipped else cl
        figs.append(_fig("truePeak", "True peak, between the samples", {c: tp(c) for c in "LR"}, False, 27,
                         detail=[["What", "the wideband peak, between the samples"]]))
    # the window the readings were read through, and the averages in effect (the tiles')
    w = res.get("windowCosts") if isinstance(res.get("windowCosts"), dict) else None
    if w:
        bins = lambda b: f"{W.sig(b, 3)} bins" if _ok(b) else DASH          # noqa: E731
        side = f"{_m(w['highestSideLobeDb'], 1)} dB" if _ok(w.get("highestSideLobeDb")) else DASH
        f = _fig("window", f"The window: {res.get('window') or w.get('window') or ''}".rstrip(": "),
                 {"LR": PR.cell(None, side, "", "word", standing="measured", word=side,
                                alt=f"main lobe {bins(w.get('mainLobeBins'))} wide · ENBW {bins(w.get('enbwBins'))}"
                                      + (f" · worst error between bins {_m(w['betweenBinsDb'], 2)} dB" if _ok(w.get("betweenBinsDb")) else ""))}, False, 50,
                 detail=[["What", "the window's peak sidelobe level, at the length in use" + (f", {int(w['n']) // 1024}k points" if _ok(w.get("n")) else "")]])
        f["both"] = True
        figs.append(f)
    if not _ok(res.get("effectiveAverages")) and any(_ok((C.get(c) or {}).get("effectiveAverages")) for c in "LR"):
        # (an older record: each channel's own averages, as the tile gave them)
        from . import readings as RD

        def avg(c):
            x = C.get(c) or {}
            if not _ok(x.get("effectiveAverages")):
                return dash("not playing")
            return PR.cell(float(x["effectiveAverages"]), W.sig(x["effectiveAverages"], 3), "", "count", word=W.sig(x["effectiveAverages"], 3),
                           alt="overlap " + RD.averaging_text(x.get("overlapPct"), x.get("effectiveAverages"), x.get("averages")))
        figs.append(_fig("averages", "Averages in effect", {c: avg(c) for c in "LR"}, False, 51,
                         detail=[["What", "the blocks' overlap, and the averages in effect: overlapping blocks count for fewer"]]))
    if _ok(res.get("effectiveAverages")):
        from . import readings as RD
        txt = RD.averaging_text(res.get("overlapPct"), res.get("effectiveAverages"), res.get("blocksAveraged") or res.get("averages"))
        f = _fig("averages", "Averages in effect", {"LR": PR.cell(float(res["effectiveAverages"]), W.sig(res["effectiveAverages"], 3), "", "count",
                                                                    word=W.sig(res["effectiveAverages"], 3), alt="overlap " + txt)}, False, 51,
                 detail=[["What", "the blocks' overlap, and the averages in effect: overlapping blocks count for fewer"]])
        f["count"] = True
        figs.append(f)
    rv = res.get("recovery") if isinstance(res.get("recovery"), dict) else None
    if rv:
        timed = bool(rv.get("overloaded") or rv.get("slowReturn"))
        chans = rv.get("channels") or {}

        def rec(c):
            x = chans.get(c)
            if not isinstance(x, dict):
                return dash("not playing")
            if x.get("squashed"):
                return dash(f"squashed flat: the burst comes back {_sg(x['stands'], 1)} dB over the quiet tone, nothing to time" if _ok(x.get("stands")) else "squashed flat")
            if timed:
                if not _ok(x.get("recoveryMs")):
                    return dash("no reading")
                return PR.cell(float(x["recoveryMs"]), _m(x["recoveryMs"], 1 if float(x["recoveryMs"]) < 10 else 0), "ms", "plain", standing="measured",
                               alt=(f"squashed {_m(x['compression'], 1)} dB · dip {_sg(x['dip'], 1)} dB" if _ok(x.get("compression")) and _ok(x.get("dip")) else "")
                               + (f" · mean {_sg(1000 * float(x['baselineV']), 1)} mV, {_m(x['baselineMs'], 0)} ms" if x.get("baselineMs") and _ok(x.get("baselineV")) else ""))
            if not _ok(x.get("compression")):
                return dash("no reading")
            return PR.cell(float(x["compression"]), _m(x["compression"], 2), "dB", "db", standing="measured", alt="the burst as played: not overloaded")
        figs.append(_fig("recovery", "Back within 1 dB after" if timed else "Burst compression", {c: _clip(rec(c)) if clipped else rec(c) for c in "LR"}, True, 5,
                         detail=[["Read", "after the burst ends: the Recovery graph shows it" if timed else
                                  "raise the level until the burst is squashed to read its recovery"]]))
        if timed and any(_ok((chans.get(c) or {}).get("attackMs")) for c in "LR"):
            rule = rv.get("rule") or "Within 1 dB"

            def att(c):
                x = chans.get(c)
                if not isinstance(x, dict):
                    return dash("not playing")
                if not _ok(x.get("attackMs")):
                    return dash("no change to time" if rule == "Time constant" else "the burst is too short to settle")
                return PR.cell(float(x["attackMs"]), _m(x["attackMs"], 1 if float(x["attackMs"]) < 10 else 0), "ms", "plain", standing="measured",
                               alt=f"overshoot {_sg(x['overshootDb'], 1)} dB" if _ok(x.get("overshootDb")) else "")
            figs.append(_fig("attack", "Attack, time constant" if rule == "Time constant" else "Attack, within 3 dB" if rule == "ANSI S3.22" else "Burst within 1 dB after",
                             {c: _clip(att(c)) if clipped else att(c) for c in "LR"}, True, 6,
                             detail=[["Read", "after the burst starts: a compressor's attack" + ("" if rule == "Within 1 dB" else f", by {rule}")]]
                             + ([["Release", " / ".join(f"{c}: {_m(chans[c]['releaseMs'], 0)} ms" for c in "LR" if _ok((chans.get(c) or {}).get("releaseMs")))]]
                                if rule != "Within 1 dB" else [])))
    if sum(1 for f in figs if f["card"]) > 4:
        for f in figs:                                 # (four cards at most: the recovery's before the crest factor)
            if f["id"] == "crest":
                f["card"] = False
    # what the generator played, named under the graph as the signal it was
    kind = str(sig.get("kind") or "")
    short = (f"two tones, {_hz(sig.get('hz'))} and {_hz(sig.get('hz2'))}" if kind == "Two tones" else kind.lower() if "noise" in kind.lower()
             else "a file" if kind == "File" else f"{('burst' if kind == 'Burst' else kind if kind in ('AM', 'FM') else kind.lower())}, {_hz(sig.get('hz'))}"
             if _ok(sig.get("hz")) else kind.lower() or "what played")
    stim = [{"id": "tone", "name": _nb(short), "hz": None, "default": True}]
    for f in figs:
        if f["card"]:
            f["stimulus"] = "tone"
    return {"figures": figs, "tables": [], "gradeFigure": None, "stimuli": stim,
            "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}], "checks0": base.get("checks")}


def _band(res: Dict[str, Any]) -> str:
    """The band, and the weighting by its name: a user's curve named as the run kept it, never "unweighted" for it."""
    b = res.get("band")
    w = PR._hz
    t = f"{w(b[0])} to {w(b[1])}" if isinstance(b, (list, tuple)) and len(b) == 2 and all(_ok(x) for x in b) else DASH
    wt, user = res.get("weighting"), res.get("weightingUser") is True
    mine = "through your curve" + (f" ({res['weightingUserName']})" if res.get("weightingUserName") else "")
    if wt == "User" or (user and wt in (None, "None")):
        return f"{t}, {mine}"
    return t + (f", {wt}-weighted" + (f" and {mine}" if user else "") if wt not in (None, "None") else ", unweighted")


def _harmonics(res: Dict[str, Any], got: Dict[str, Any]) -> str:
    """The harmonics THD counts: the run's own count, else (an older record) the engine's rule from its band and rate
    (tiles.js QA.harmTop); none where the band holds no harmonic."""
    C = res.get("channels") or {}
    tops = [int(C[c]["thdTop"]) for c in "LR" if _ok((C.get(c) or {}).get("thdTop")) and not (C.get(c) or {}).get("harmonicsUnread")]
    if tops:
        top = max(tops)
    else:
        f, fs = res.get("fundamentalHz"), float(res.get("fs") or 48000)
        if not _ok(f) or float(f) <= 0:
            return DASH
        # (the run's own stored setting, never today's; a record that kept none names no top)
        harm = ((got.get("settings") or {}).get("gen") or {}).get("harm")
        if harm not in ("H5", "H10", "Band"):
            return "from H2: no count of them was saved in this run's record"
        hi = float((res.get("band") or [0, 20000])[1] or 20000)
        top = (int(min(hi, 0.45 * fs) / float(f) + 1e-9) if harm == "Band" else min(5 if harm == "H5" else 10, int(0.45 * fs / float(f) + 1e-9)))
    return "none in the band" if top < 2 else f"H2 to H{top}"


# == the page =================================================================================================================

# the tile each figure was drawn in before (the window's `tile` keys: a card is still chosen by the key it had)
OLD_TILE = {"wave": {"vpp": "wave_level", "gain": "wave_level", "polarity": "wave_level", "rise": "wave_rise", "fall": "wave_rise",
                     "overshoot": "wave_over", "undershoot": "wave_over", "ring": "wave_ring", "settle": "wave_ring", "tilt": "wave_tilt",
                     "corner": "wave_tilt", "slew": "wave_slew", "slewRise": "wave_slew", "slewFall": "wave_slew", "linearity": "wave_lin",
                     "symmetry": "wave_lin", "flat": "wave_lin"},
            "maxout": {"max": "maxout", "input": "maxout", "rated": "maxout", "gainMax": "maxout", "levels": "maxout", "burstLevels": "maxout_mode", "burst": "maxout_mode",
                       "headroom": "maxout_mode", "halfPower": "maxout_mode", "halfPowerLo": "maxout_mode", "powerBw": "rated", "powerBwLo": "rated"},
            "pop": {"peak": "pop", "aPeak": "pop", "width": "pop", "energy": "pop", "quiet": "pop"},
            "wf": {"reading": "wf_standard", "unweighted": "wf_standard", "w:weightedPeak": "wf_standard", "w:weightedRms": "wf_standard",
                   "w:weightedAvg": "wf_standard", "w:unweightedRms": "wf_standard", "w:wowRms": "wf", "w:flutterRms": "wf", "w:driftRms": "wf",
                   "speed": "wf_speed", "carrier": "wf_speed", "line": "wf_view", "line2": "wf_view"},
            "gen": dict(PR.FIGURE_TILE, recovery="recovery", attack="recovery")}


# a failed check of these pages, named by its fault where the counts and the notices name it
FAULTS = {"wftone": "No steady test tone heard", "heard": "An input heard no signal", "runclip": "The input clipped",
          "clipped": "The input clipped"}


def analogue(m: str, res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    out = {"wave": _wave, "maxout": _maxout, "pop": _pop, "gen": _gen, "wf": _wf}[m](res, got)
    for f in out["figures"]:
        f["tile"] = OLD_TILE[m].get(f["id"])
        topic, hover = HELP.get(f"{m}:{f['id']}") or HELP.get(f"{m}:{f['id'].split(':')[0]}") or (None, "")
        f.setdefault("hover", hover)
        f["topic"] = topic
        f.pop("hover_extra", None)
    for f in out["figures"]:
        for x in (f.get("per") or {}).values():
            if not isinstance(x, dict) or not isinstance(x.get("text"), str):
                continue
            tx = x["text"]
            if re.fullmatch(r"[+−]0(?:\.0+)?", tx):
                x["text"] = tx[1:]                     # (no sign on a zero: "0.00 dB", never "+0.00")
            elif x.get("unit") == "dBV" and re.fullmatch(r"\d[\d.]*", tx) and float(tx) > 0:
                x["text"] = "+" + tx                   # (a level in dBV with its sign, one rule on these pages)
    SW._merge_shown(out["figures"])
    checks = [PR._analogue_check(i, c, m) for i, c in enumerate(res.get("checks") or [])]
    for k in checks:
        aff = [str(a) for a in k.get("affects") or []]
        k["bears"] = [f["id"] for f in out["figures"] if f["id"] in aff or "*" in aff]
        k["material"] = k["verdict"] == "failed" or (k["label"] not in ("noted", "confirmed", "none") and (
            any(f["card"] for f in out["figures"] if f["id"] in k["bears"]) or bool(k.get("do"))))
        if k["verdict"] == "failed" and k.get("family") in FAULTS:
            k["fault"] = FAULTS[k["family"]]               # (a failed check named by what it found, never "… failed")
    out.pop("checks0", None)
    _fail_on_channel(m, out, got)
    for f in out["figures"]:
        # (each second form a figure has, said in its Detail, which a row of All results opens: none out of reach)
        alts = [(c, str((x or {}).get("alt") or "")) for c, x in (f.get("per") or {}).items() if (x or {}).get("alt")]
        if alts and not any(d[0] == "Beside it" for d in f.get("detail") or []):
            pre = len(f["per"]) > 1
            f["detail"] = list(f.get("detail") or []) + [["Beside it", " · ".join((f"{c}: " if pre and c in ("L", "R") else "") + a for c, a in alts)]]
    # All results in its compact form, as the four pages only the analyzer's generator plays have it (present.js
    # analogueRow): each figure with where it lies on its line, its standing and reason in one column, its name opening
    # its Detail; a run of one channel under that channel's column alone, where the other holds nothing
    out.update(source="analogue", kind="tables", checks=checks, stimuli=out.get("stimuli") or [], compact=True)
    pl = _played(res)
    if m in ("wave", "maxout") and len([c for c in "LR" if c in pl]) == 1:
        one = pl.strip()[0]
        out["columns"] = [[one, one]]
        # (no cell for the channel that did not play: the run line says which played, never a row of "not playing")
        for f in out["figures"]:
            per = f.get("per") or {}
            if "LR" in per:                            # (the stimulus's own and a count too: of the one channel played)
                per = {one: per["LR"]}
            else:
                per = {c: x for c, x in per.items() if c == one or (x or {}).get("why") != "not playing"}
            g = PR._figure(f["id"], f["name"], per, f["card"], f["order"], None, f.get("graded"))
            f.update(per=g["per"], standing=g["standing"], why=g["why"])
    out["missing"] = _missing(out["figures"])
    return out


def _fail_on_channel(m: str, out: Dict[str, Any], got: Dict[str, Any]) -> None:
    """The limit's FAIL on the reading and the channel that fail it (by the page's own limit alone, ownPerChannel, never
    another's; nothing marked with the limits off or the verdict not in force): where one channel fails and the other
    passes or is not graded, the failing channel's cell says so, and the card's note names it (a card draws no reason
    beside a figure); the limit given to as many figures as it was set to, in the figure's own unit."""
    from . import limits as LM
    V = got.get("verdict") if isinstance(got.get("verdict"), dict) else {}
    fid = out.get("gradeFigure")
    if not V or not fid or not _ok(V.get("limit")):
        return
    now = got.get("_limits")
    if not (LM.in_force(V, now) and (now is None or bool(now.get("on", True)))):
        return
    pc = V.get("ownPerChannel") if "ownPerChannel" in V else (V.get("perChannel") if not V.get("more") and not V.get("curve") else None)
    if not isinstance(pc, dict):
        return
    failing = [c for c in "LR" if pc.get(c) is False]
    if not failing or len(failing) == len([c for c in "LR" if c in pc]) and all(pc.get(c) is not None for c in "LR" if c in pc):
        return                                          # (none failed, or every channel did: the chip says it)
    f = next((x for x in out["figures"] if x["id"] == fid), None)
    if f is None:
        return
    unit = PR.RULE_UNIT.get(m, "")
    if unit == "V":                                     # (80.05 mV, never "0.1 V" over a figure of 0.080 V)
        a = abs(float(V["limit"]))
        lim = f"{W.sig(a * 1e3, 6)} mV" if a < 1 else f"{W.sig(a, 6)} V"
    else:
        lim = PR._plain_sig(float(V["limit"])) + (f" {unit}" if unit else "")
    per = {"L": dict(f["per"]["LR"]), "R": dict(f["per"]["LR"])} if "LR" in f["per"] else dict(f["per"])
    for c, ok_ in pc.items():
        if ok_ is False and c in per and (per[c] or {}).get("value") is not None:
            per[c]["why"] = "; ".join(x for x in (f"over the {lim} limit", per[c].get("why")) if x)
    g = PR._figure(f["id"], f["name"], per, f["card"], f["order"], None, f.get("graded"))
    f.update(per=g["per"], standing=g["standing"], why=g["why"])
    said = " and ".join(failing) + f": over the {lim} limit"
    f["note"] = "; ".join(x for x in (said, f.get("note")) if x)


def stopped_words(m: str, res: Dict[str, Any]) -> Optional[str]:
    """What the run line says of a run stopped before its end (after "Stopped before its end: "), from its record."""
    if str(res.get("stopped") or "") != "cancelled":
        return None
    if m == "pop":
        return (f"after {W.sig(res['duration'], 3)} s of {W.sig(res['asked'], 3)} s; what was recorded is saved" if _ok(res.get("duration")) and _ok(res.get("asked"))
                else "what was recorded is saved")
    if m == "wf":
        return "what was read is saved, with no verdict"
    if m == "gen":
        return "the last blocks are saved"
    return "what was read is saved"


# the notices: one a cause, from the checks by the id their words are read as (dac.names.UNNAMED_CHECKS), each the fault it
# found, with the one thing that helps as the page names it; a note that changes nothing a person can act on is a row


def notices(m: str, table: Dict[str, Any], checks: List[Dict[str, Any]], p: Dict[str, Any], res: Dict[str, Any],
            names: Dict[str, str], again: bool = False) -> List[Dict[str, Any]]:
    rows = table["run"] + table["tone"]
    out: List[Dict[str, Any]] = []

    def row_of(k):
        return next((r for r in rows if k["id"] in r["members"]), None)
    for k in checks:
        cid = str(k["id"]).rsplit(":", 1)[0]
        text = str((k.get("evidence") or {}).get("words") or "")
        level = "bad" if k["verdict"] == "failed" else "warn"
        head = do = None
        # (every input a check of this kind names, from all of them: never the second dropped)
        ins = sorted({mm.group(1) for x in checks if str(x["id"]).rsplit(":", 1)[0] == cid
                      for mm in [re.match(r"IN ([LR])", str((x.get("evidence") or {}).get("words") or ""))] if mm})
        named = " and ".join(f"IN {c}" for c in ins)
        if cid in ("run.clipped", "thd.clipped"):
            head = "The input clipped"
            # (what the clipping touches, as each page reads it: a search leaves the levels that clipped out of it)
            touch = {"maxout": "The levels that clipped are left out of the search.", "pop": "The peak is larger than this range reads."}.get(
                m, "What it read is the clipped input, not the device.")
            do = f"{touch} Choose a higher Input range, then measure again."
        elif cid == "wave.unheard":
            head = f"{named} heard no wave of {'its' if len(ins) == 1 else 'their'} own" if ins else "An input heard no wave"
            do = f"Check the lead{'s' if len(ins) > 1 else ''} to {named}, then measure again." if ins else "Check the leads, then measure again."
        elif cid == "maxout.unheard":
            head = f"{named} heard no signal at any level" if ins else "An input heard no signal"
            do = f"Check the lead{'s' if len(ins) > 1 else ''} to {named}, then measure again." if ins else "Check the leads, then measure again."
        elif cid == "wf.no_tone":
            mm = re.search(r"near ([\d.]+) Hz", text)
            head = f"No steady {mm.group(1)} Hz tone heard" if mm else "No steady test tone heard"
            do = ("Check the leads to the inputs, then measure again." if res.get("plays") else
                  "Play the test tone while it listens, then measure again.")
        elif cid == "wf.other_tone":
            mm = re.search(r"looks like (\d+) Hz", text)
            head = f"The tone looks like {mm.group(1)} Hz" if mm else "The tone is not the test tone chosen"
            do = f"Set Carrier frequency to {mm.group(1)} Hz, then measure again." if mm else None
        elif cid == "pop.none":
            head = "No pop stood out of the noise"
            do = "Switch the device while it listens; a small pop may need a more sensitive Input range."
        elif cid == "pop.lost":
            # (its own words, app.pop.loss_words: how much, at how many places and the first of them; what it means for the
            # times where they may be off; what to do. Where they are too long together, without the first place, without the
            # "about" of a length that "may be", or without what may help)
            head, _, rest = text.partition(". ")
            early = re.search(r"Times after [\d.]+ s may be .*?too early", rest)
            # (one thing beside what is missing, the worst: no reading of a pop, a peak that may not be the device's, the times)
            means = ("A pop can't be told from the noise. " if "can't be told from the noise" in rest else
                     "A peak there may not come from the device. " if "may come from the gap" in rest else
                     f"{early.group(0)}. " if early else "")
            from .pop import AGAIN as again
            less = re.sub(r", the first at [\d.]+ s$", "", head)
            head, do = next(((h, w + a) for a in (again, again.split(". ")[0] + ".") for w in (means, means.replace(" about ", " "))
                             for h in (head, less) if len(f"{h}. {w}{a}") <= PR.NOTICE_MAX), (less, means + again))
        elif cid == "pop.not_stopped":
            head = "The analyzer's stream could not be stopped after the recording"
            do = "If the next run fails, unplug the analyzer, plug it back in and connect again."
        elif cid == "wave.unsettled":
            head = (named if ins else "An input") + " had not settled when the next edge came"
            do = "A lower square frequency gives it room."
        elif cid == "wave.on_mains":
            head = "The square's harmonics sit on mains multiples"
            mm = re.search(r"A ([\d.]+) Hz square misses them", text)
            do = f"A {mm.group(1)} Hz square misses them." if mm else "A larger FFT size narrows the bins."
        elif cid == "maxout.short" and "the project's ceiling" in text:
            head = "The search stopped at the project's ceiling"
            do = ("Raise the ceiling on the Project page and Stop generator level, then measure again." if "the At most you set" in text
                  else "Raise the ceiling on the Project page, then measure again.")
        elif cid == "maxout.short" and "the At most you set" in text:
            head = "The search stopped at the Stop generator level you set"
            do = "Raise Stop generator level, then measure again."
        elif cid == "maxout.short" and "rating" in text:
            head = "The search stopped at a part's rating"
            do = "Check the rating on the Project page, then measure again."
        if not head or (level == "warn" and not do) or k["label"] in ("confirmed", "noted", "none"):
            continue
        r = row_of(k)
        nid = "notice:" + cid
        if any(n["id"] == nid for n in out):
            continue
        out.append({"id": nid, "level": level, "cause": cid, "head": head, "text": PR._shorten(f"{head}. {do}" if do else f"{head}."),
                    "rows": [r["id"]] if r else [], "action": None})
    out.sort(key=lambda n: 0 if n["level"] == "bad" else 1)
    covered = {i for x in out for i in x["rows"]}
    for r in rows:
        r["notice"] = r["id"] in covered
    return out


# == what each figure's name says on hover (at most twelve words) and the Guide's topic its (i) opens ======================
HELP = {
    "wave:overshoot": ("card_wave_over", "How far the edge overshoots the flat top, against the step."),
    "wave:rise": ("card_wave_rise", "The rising edge's time from 10 to 90 % of the step."),
    "wave:ring": ("card_wave_ring", "The frequency the edge rings at, and how soon it settles."),
    "wave:tilt": ("card_wave_tilt", "How far the flat top sags across the half period."),
    "wave:settle": ("card_wave_ring", "How soon the output stays within 1 % of the flat top."),
    "wave:undershoot": ("card_wave_over", "How far the edge swings back under the flat top."),
    "wave:fall": ("card_wave_rise", "The falling edge's time from 90 % to 10 %."),
    "wave:corner": ("card_wave_tilt", "The low-frequency corner the tilt points to."),
    "wave:linearity": ("card_wave_lin", "The ramps' largest bend from a straight line."),
    "wave:flat": ("card_wave_lin", "How much of the period the peaks stay flat."),
    "wave:symmetry": ("card_wave_lin", "The rising ramp's share of the period against the falling one's."),
    "wave:slew": ("card_wave_slew", "The fastest slope of the output, in volts a microsecond."),
    "wave:slewRise": ("card_wave_slew", "The fastest rising slope."), "wave:slewFall": ("card_wave_slew", "The fastest falling slope."),
    "wave:vpp": ("card_wave_level", "The output's peak to peak, averaged over every period."),
    "wave:gain": ("card_wave_level", "The output against the stimulus, in dB."),
    "wave:polarity": ("card_wave_level", "Whether the output is the stimulus's way up."),
    "wave:stim": ("card_wave_rise", "The stimulus's own figure: the device's is read against it."),
    "wave:blocks": ("card_wave_level", "How many blocks were averaged into the one period."),
    "maxout:max": ("card_max_out", "The most the device gives before distortion reaches the target."),
    "maxout:input": ("card_max_input", "The level the generator played at the device's input there."),
    "maxout:rated": ("card_max_out", "The maximum against the rated output the Project page states."),
    "maxout:gainMax": ("card_max_input", "The device's gain at the level the search found or stopped at."),
    "maxout:burst": ("card_max_burst", "The most it gives in a short burst, at the same distortion."),
    "maxout:headroom": ("card_max_burst", "The burst's maximum over the steady one: dynamic headroom."),
    "maxout:halfPower": ("card_max_band", "The band where the maximum stays within 3 dB of the reference's."),
    "maxout:powerBw": ("card_max_band", "Where the maximum falls to half the rated power."),
    "maxout:halfPowerLo": ("card_max_band", "The low end: where the maximum falls 3 dB under the reference."),
    "maxout:powerBwLo": ("card_max_band", "The low end: where the maximum falls to half the rated power."),
    "maxout:levels": ("card_max_out", "How many levels the search played."),
    "maxout:burstLevels": ("card_max_burst", "How many levels the search played as bursts."),
    "pop:peak": ("card_pop_peak", "The largest excursion while it listened, and when."),
    "pop:aPeak": ("card_pop_peak", "The pop through A-weighting, as click-and-pop figures are quoted."),
    "pop:width": ("card_pop_peak", "How long the disturbance lasts round the peak."),
    "pop:energy": ("card_pop_energy", "The energy the pop puts into the load named."),
    "pop:quiet": ("card_pop_quiet", "The quietest stretch: what the pop stands out of."),
    "pop:truePeak": ("card_pop_peak", "The peak between the samples round the largest one."),
    "pop:rest": ("card_pop_quiet", "The analyzer's own resting level, taken off first."),
    "pop:listened": ("card_pop_quiet", "How long it listened, on one fixed input range."),
    "wf:reading": ("card_wf_reading", "Wow and flutter as the standard chosen quotes it."),
    "wf:unweighted": ("card_wf_reading", "The speed's swing with no weighting, as a peak."),
    "wf:speed": ("card_wf_speed", "How far the tone's mean frequency is from the test tone's."),
    "wf:line": ("card_wf_line", "The strongest line in the speed's spectrum."),
    "wf:line2": ("card_wf_line", "The next strongest line in the speed's spectrum."),
    "wf:w": ("card_wf_reading", "One statistic of the speed's swing."),
    "wf:carrier": ("card_wf_speed", "The tone's mean frequency as heard."),
    "wf:level": ("card_wf_speed", "The test tone's level at the input."),
    "wf:seconds": ("card_wf_speed", "How long the tone was counted for."),
    "gen:level": ("card_gen_level", "Everything that came back in the band, read RMS."),
    "gen:thd": ("card_gen_dist", "The harmonics of what came back, against its tone."),
    "gen:thdn": ("card_gen_dist", "Everything but the tone, against the tone."),
    "gen:snr": ("card_gen_dist", "The tone against the noise, harmonics left out."),
    "gen:rmsWide": ("card_gen_level", "Everything that came back, no band or weighting, RMS."),
    "gen:crest": ("card_gen_level", "The true peak over the RMS."),
    "gen:recovery": ("card_gen_recovery", "How soon the device recovers after the burst ends."),
    "gen:attack": ("card_gen_recovery", "How soon the device settles after the burst starts."),
    "gen:sinad": ("card_gen_dist", "The tone against everything else."),
    "gen:enob": ("card_gen_dist", "The bits SINAD amounts to."),
    "gen:noiseLevel": ("card_gen_level", "The noise as a level, at the analyzer's inputs."),
    "gen:thdnLevel": ("card_gen_level", "THD+N as a level, at the analyzer's inputs."),
    "gen:asym": ("card_gen_level", "The positive peak over the negative one."),
    "gen:thdEven": ("card_gen_dist", "The even harmonics together, against the tone."),
    "gen:thdOdd": ("card_gen_dist", "The odd harmonics together, against the tone."),
    "gen:thdGroup": ("card_gen_dist", "A group of harmonics together, against the tone."),
    "gen:snrMeasured": ("card_gen_dist", "The tone against the noise read with the generator off."),
    "gen:dynamicRange": ("card_gen_dist", "The noise read with the tone 60 dB down."),
    "gen:density": ("card_gen_level", "The noise in one hertz at 1 kHz."),
    "gen:made": ("card_gen_dist", "THD+N's power by its parts: distortion, hum and noise."),
    "gen:oob": ("card_gen_level", "What lies above the audio band, as far as the rate shows."),
    "gen:truePeak": ("card_gen_level", "The wideband peak, between the samples."),
    "gen:window": ("card_gen_level", "The window the acquisitions were read through, and its costs."),
    "gen:averages": ("card_gen_level", "How many averages the blocks amount to."),
}

# the (i) of each card: two or three sentences about that figure only, written from the code that reads it (the Guide holds
# each as a topic of its own: app/ui/help.json, kept the same as this list by a test)
CARD_TOPICS = {
    "card_wave_over": ("Overshoot", "How far the output's edge goes past its flat top, against the step between the flat tops, "
                       "and how far it swings back under it. The stimulus's edge is smoothed so it doesn't ring of its own: "
                       "a resonance above about 0.15 times the sample rate is barely excited by it."),
    "card_wave_rise": ("Rise time", "The time the rising edge takes from 10 % to 90 % of the step, read on the period averaged "
                       "over every block; the falling edge's beside it. The stimulus rise time is given too: a rise time near "
                       "it is the stimulus's, not the device's."),
    "card_wave_ring": ("Ringing", "The frequency the output rings at over the half period after the rising edge, and the time "
                       "it takes to stay within 1 % of the flat top. A ring that doesn't die is too little stability margin."),
    "card_wave_tilt": ("Tilt", "How far the flat top sags across the half period, the stimulus's own taken off, and the "
                       "low-frequency corner that sag points to. A top that rises instead is a bass boost or a slow settling."),
    "card_wave_lin": ("The triangle's ramps", "How far the ramps bend from a straight line, how much of the period the peaks "
                      "stay flat against the stimulus's own, and the rising ramp's share against the falling one's. Flat "
                      "peaks beyond the stimulus's are clipping or slew limiting."),
    "card_wave_slew": ("Slew rate", "The fastest slope of the output in volts a microsecond, rising and falling. The "
                       "stimulus's own is given beside it: an output that only follows the stimulus reads near it."),
    "card_wave_level": ("Level and gain", "The output's peak to peak, and its gain against the stimulus: of the step between "
                        "the flat tops on a square, of the peak to peak on a triangle. Its polarity is read from the "
                        "fundamental's phase, so an inversion and a delay of half a cycle read alike."),
    "card_max_out": ("Maximum output", "The output where the distortion chosen first reaches the target, in watts into the "
                     "run's load or in volts, found by a search up in 3 dB steps and then halving to 0.1 dB. Where the "
                     "search stopped short it is a bound: at most, where the gain fell first; more than, where a limit stopped it."),
    "card_max_input": ("Input for the maximum", "The generator's level at the device's input that gave the maximum: the "
                       "device's sensitivity, and its gain there. It is the level played, never a bound: where the maximum is "
                       "a bound, it is the level the search stopped at."),
    "card_max_burst": ("Burst output and dynamic headroom", "The search again with short bursts after a quieter stretch "
                       "(after CEA-2006): the most the device gives for the burst's length. Dynamic headroom is the burst's "
                       "maximum over the steady one, read only where both were reached."),
    "card_max_band": ("Half-power band and power bandwidth", "Across frequency the search runs at each frequency; the half-power "
                      "band runs from where the maximum falls 3 dB under its value at the reference, below it, to where it "
                      "does above it, and the power bandwidth where it falls to half the rated power. Each edge says where the "
                      "search could not tell."),
    "card_pop_peak": ("The pop", "The largest excursion while it listened, the analyzer's resting level taken off, with its "
                      "sign and when it came; how long the disturbance lasted, and the same peak through A-weighting as "
                      "click-and-pop figures are quoted. A peak only where it stands ten times over the quietest stretch."),
    "card_pop_energy": ("Energy into the load", "The pop's energy into the load the run named, over its Transient duration: what "
                        "a loudspeaker has to take. Without a load named it is not read."),
    "card_pop_quiet": ("The quiet round it", "The RMS of the quietest quarter second of the recording: what a pop has to stand "
                       "out of. The analyzer's own resting level there is taken off the recording first."),
    "card_wf_reading": ("Wow and flutter", "The speed's swing as the standard chosen quotes it, weighted or not, read from the "
                        "test tone's frequency over the time it was there. The other statistics are given too, and wow (0.5 to "
                        "6 Hz) and flutter apart."),
    "card_wf_speed": ("Speed error", "The tone's mean frequency against the test tone's own: a source that runs fast reads "
                      "above nought. A tone far off may be the other test tone, which the checks say."),
    "card_wf_line": ("A line in the speed", "The strongest line in the speed's spectrum, and the next: a line at f Hz is a "
                     "speed change f times a second, from whatever turns or is made that often. A line is named only where "
                     "it stands clear of its own floor."),
    "card_gen_level": ("RMS level", "The level of what came back from the generator's signal: the RMS of everything in "
                       "the band, in the page's units. Beside it are the wideband level, its crest factor and the peaks; where "
                       "the signal is not one tone, its strongest line is a level of its own."),
    "card_gen_dist": ("THD, THD+N and SNR", "Read as Level & distortion reads a tone, against its fundamental: "
                      "THD, THD+N and SNR. A signal that is not one steady tone (a burst, two tones, noise) leaves them "
                      "blank, as they would mean nothing."),
    "card_gen_recovery": ("Recovery from a burst", "A burst with a quieter tone between: how soon the device is back within the "
                          "rule chosen after the burst ends, and how soon it settles after the burst starts. A burst the device "
                          "does not squash has nothing to time."),
}


def card_topics() -> Dict[str, Dict[str, Any]]:
    """Every card topic of these pages as app/ui/help.json holds it, titled by its page."""
    page = lambda k: ("Square & triangle response" if k.startswith("card_wave") else "Maximum output" if k.startswith("card_max")
                      else "Switching transients" if k.startswith("card_pop") else "Wow & flutter" if k.startswith("card_wf")
                      else "Signal generator")       # noqa: E731
    return {k: {"title": f"{page(k)}: {t}", "paras": [p]} for k, (t, p) in CARD_TOPICS.items()}
