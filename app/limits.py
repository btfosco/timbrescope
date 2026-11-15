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
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional

import numpy as np

from . import engine as E
from . import settings as ST
from .compare import _parse
from . import readings as RD
from .readings import readings_rows

CURVED = ("fr", "tvf")
MAX_RULES = 60
MAX_POINTS = 400
CHANNELS = ("LR", "L", "R")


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


def check_rules(rules) -> List[dict]:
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
        out.append({"meas": m, "reading": reading, "channel": ch, "min": lo, "max": hi, "margin": margin})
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
    semicolons; a dash or nothing leaves a side open; lines starting # ; * and headings are skipped."""
    pts = []
    for ln in text.splitlines():
        s = ln.strip()
        if not s or s[0] in "#;*":
            continue
        cells = [c.strip() for c in s.replace(";", ",").replace("\t", ",").split(",")] if ("," in s or ";" in s or "\t" in s) else s.split()
        try:
            f = float(cells[0])
        except (ValueError, IndexError):
            continue                                              # a heading
        vals = []
        for c in cells[1:3]:
            try:
                vals.append(float(c.replace("−", "-")))
            except ValueError:
                vals.append(None)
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


def grade_curve(m: str, results: dict, curve: dict) -> Optional[dict]:
    """The curve held against the run: {"name", "pass", "channels": {c: {"pass", "by", "at", "points"}}}; by: the least
    room left inside the curve in dB (negative: that far outside), at: where. None when no point of the run lies under
    the curve."""
    chans = {}
    played = results.get("channelsPlayed") or "LR"
    if m == "fr":
        gr = results.get("graph") or {}
        ref_hz = float(results.get("refHz") or 1000.0)
        series = {}
        for c in "LR":
            if c in played and gr.get(c) and gr[c].get("f"):
                f, g = np.asarray(gr[c]["f"], dtype=float), np.asarray(gr[c]["gain"], dtype=float)
                ref = E._interp(f, g, ref_hz)
                if ref is not None:
                    series[c] = (f, g - ref)
    else:
        steps = [st for st in (results.get("steps") or []) if st.get("f")]
        series = {}
        for c in "LR":
            pts = [(st["f"], st[c]["thdn"]) for st in steps if st.get(c) and st[c].get("thdn") is not None]
            if pts:
                series[c] = (np.array([p[0] for p in pts], dtype=float), np.array([p[1] for p in pts], dtype=float))
    for c, (f, y) in series.items():
        lo, hi = curve_at(curve["points"], f, 1), curve_at(curve["points"], f, 2)
        room = np.fmin(np.where(np.isnan(lo), np.inf, y - lo), np.where(np.isnan(hi), np.inf, hi - y))
        covered = np.isfinite(room)
        if not covered.any():
            continue
        k = int(np.argmin(np.where(covered, room, np.inf)))
        chans[c] = {"pass": bool(room[k] >= 0), "by": E.num(float(room[k]), 3), "at": E.num(float(f[k]), 2), "points": int(covered.sum())}
    if not chans:
        return None
    return {"name": curve["name"], "pass": all(ch["pass"] for ch in chans.values()), "channels": chans,
            "from": curve["points"][0][0], "to": curve["points"][-1][0]}


def grade_rules(m: str, results: dict, rules: List[dict]) -> List[dict]:
    """Each rule for this measurement against the run's readings: {reading, channel, min, max, margin, values {c: number},
    unit, pass {c}, marginal {c}, by {c}, ok, state}; state: pass, marginal, fail, or "not read" (the run has no such
    reading, or no number there: nothing is failed for it)."""
    mine = [r for r in rules if r["meas"] == m]
    if not mine:
        return []
    rows = {row[0]: row for row in readings_rows(m, results)}
    raw = RD.last_raw()
    out = []
    for r in mine:
        row = rows.get(r["reading"])
        item = dict(r, values={}, unit="", passes={}, marginal={}, by={}, bounds={})
        for c, k in (("L", 1), ("R", 2)):
            if c not in r["channel"] or row is None or len(row) <= k:
                continue
            v, unit, _ = _parse(row[k])
            if (r["reading"], c) in raw:
                v = raw[(r["reading"], c)]              # the value itself, not its printed rounding
            if v is None and str(row[k]).strip().startswith("<"):
                # a bound ('< -95 dB, below the noise'): on the passing side of an 'at most' it settles the rule
                b, unit, _ = _parse(str(row[k]).strip()[1:])
                if b is not None and r["max"] is not None and r["min"] is None and b <= r["max"]:
                    item["values"][c], item["unit"], item["bounds"][c] = b, unit, True
                    item["passes"][c], item["by"][c], item["marginal"][c] = True, round(r["max"] - b, 6), False
                continue
            if v is None:
                continue
            by = min(v - r["min"] if r["min"] is not None else math.inf, r["max"] - v if r["max"] is not None else math.inf)
            item["values"][c], item["unit"] = v, unit
            item["passes"][c], item["by"][c] = by >= 0, round(by, 6)
            item["marginal"][c] = 0 <= by < r["margin"]
        if not item["values"]:
            item["state"], item["ok"] = "not read", None
        else:
            item["ok"] = all(item["passes"].values())
            item["state"] = "fail" if not item["ok"] else "marginal" if any(item["marginal"].values()) else "pass"
        out.append(item)
    return out


def grade(m: str, results: Optional[dict], limits: dict, extra: Optional[dict] = None) -> Optional[dict]:
    """The whole verdict for a run: the measurement's own limit (engine.verdict, unchanged where nothing more applies),
    then the rules and the curve. `pass` is all of them; `own` is the measurement's own alone; `more` the rules;
    `curve` the curve; `marginal` when it passes with a rule inside its margin."""
    v = E.verdict(m, results, limits)
    extra = extra or {}
    if results is None or (not extra.get("rules") and not (extra.get("curves") or {}).get(m)):
        return v
    more = grade_rules(m, results, extra.get("rules") or [])
    curve = grade_curve(m, results, extra["curves"][m]) if (extra.get("curves") or {}).get(m) and m in CURVED else None
    graded = [x for x in more if x["ok"] is not None]
    if v is None and not graded and curve is None:
        return None if not more else {"metric": "Limits on readings", "limit": None, "values": {}, "pass": True, "perChannel": {},
                                      "own": None, "more": more, "curve": None, "marginal": False, "nothingRead": True}
    out = dict(v) if v else {"metric": "Limits on readings" if graded else "Limit curve", "limit": None, "values": {}, "perChannel": {}}
    out["own"] = None if v is None else bool(v["pass"])
    ok = (v is None or v["pass"]) and all(x["ok"] for x in graded) and (curve is None or curve["pass"])
    per = dict(out.get("perChannel") or {})
    for x in graded:
        for c, p in x["passes"].items():
            per[c] = per.get(c, True) and p
    for c, ch in ((curve or {}).get("channels") or {}).items():
        per[c] = per.get(c, True) and ch["pass"]
    out.update({"pass": ok, "perChannel": per, "more": more, "curve": curve,
                "marginal": bool(ok and any(x["state"] == "marginal" for x in more))})
    return out
