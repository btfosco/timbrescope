"""Runs side by side: one measurement's readings as a table with a column for each run, and what changed.

The readings are the ones the report prints (readings.readings_rows), so the table covers every measurement without
knowing any of them: the output at 1, 3 and 10 % distortion of several level sweeps, the output impedance at three
frequencies with two taps, the noise before and after a change. Two runs get a column for the second less the first;
more get the spread between the least and the most. A difference is only worked out where every run has a number in
the same unit.
"""
from __future__ import annotations

import re
from typing import List, Optional

from . import readings as RD
from .readings import readings_rows

_NUM = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*(.*?)\s*$")
# what follows the number, as its unit (the first word) and any words after that ("dB at 1 kHz": dB, then "at 1 kHz"): the
# unit alone says how a difference is put, and the words must be the same in every run
_UNIT = re.compile(r"^([^\s,;(]*)\s*(.*?)$")
DIFF_UNIT = {"dBV": "dB", "dBu": "dB", "dBr": "dB", "dBc": "dB"}
RELATIVE = ("dB", "dBV", "dBu", "dBr", "dBc", "°", "deg")        # units whose difference is already a ratio or an angle


def _parse(text: str):
    m = _NUM.match(str(text).replace("−", "-"))
    if not m:
        return None, None, 0
    num = m.group(1)
    dp = len(num.split(".")[1].split("e")[0].split("E")[0]) if "." in num else 0
    return float(num), m.group(2), dp


def _parse_unit(text: str):
    """(the number, its unit, the words after the unit, its decimal places); None for the number where there is none."""
    v, rest, dp = _parse(text)
    if v is None:
        return None, None, None, 0
    u = _UNIT.match(rest)
    return v, u.group(1), u.group(2), dp


def _circular_spread(vals: List[float]) -> float:
    """The spread of angles on the circle: 360 less the widest gap between them, never negative (178, 179 and -179 are
    3 apart; 0, 170 and -175 are 185 apart)."""
    a = sorted(v % 360.0 for v in vals)
    gaps = [b - x for x, b in zip(a, a[1:])] + [a[0] + 360.0 - a[-1]]
    return 360.0 - max(gaps)


def _delta(cells: List[str], raw=None) -> Optional[str]:
    """The last less the first (two runs), or the spread (more), as text; None where the runs can't be compared."""
    parsed = [_parse_unit(c) for c in cells]
    if len(cells) < 2 or any(p[0] is None for p in parsed) or len({(p[1], p[2]) for p in parsed}) != 1:
        return None
    vals, unit, words, dp = [p[0] for p in parsed], parsed[0][1], parsed[0][2], max(p[3] for p in parsed)
    if raw is not None and all(v is not None for v in raw):
        vals = list(raw)                                           # the values themselves, not their printed rounding
    if unit in ("°", "deg"):
        # angles: 179.9 against -179.9 is +0.2, not -359.8; the spread of more is on the circle
        d = ((vals[-1] - vals[0] + 180.0) % 360.0 - 180.0) if len(vals) == 2 else _circular_spread(vals)
    else:
        d = vals[-1] - vals[0] if len(vals) == 2 else max(vals) - min(vals)
    t = f"{d:+.{dp}f}" if len(vals) == 2 else f"{d:.{dp}f}"
    if float(t) == 0:
        t = t.replace("-", "+") if len(vals) == 2 else t
    out = t + (" " + DIFF_UNIT.get(unit, unit) if unit else "") + (" " + words if words else "")   # two levels in dBV differ by so many dB
    base = vals[0] if len(vals) == 2 else min(vals, key=abs)
    if unit not in RELATIVE and base and len(vals) == 2:
        out += f" ({100 * d / abs(base):+.1f} % relative)"
    return out


def labels(recs: List[dict]) -> List[str]:
    """A short name for each run's column: its name if it has one; else its load, where the loads differ; else its
    number and time."""
    loads = [(r.get("results") or {}).get("loadOhms") for r in recs]
    by_load = len({l for l in loads}) == len(recs) and all(l for l in loads)
    out = []
    for r, l in zip(recs, loads):
        if r.get("name"):
            out.append(str(r["name"]))
        elif by_load:
            out.append(f"{l:g} Ω")
        else:
            out.append(f"{r['id']} · {str(r.get('created', ''))[11:16]}")
    return out


def row_keys(rows: List[list]) -> List[tuple]:
    """Each row's place in its run: (the rows it sits under, its label, how many rows of that label came before it under
    the same parent). A label a run repeats keeps each its own row: the "  phase" under each "At 20 Hz", "At 1 kHz" of a
    frequency response, the "  a flat device's, here" under the rise and under the overshoot."""
    keys, stack, seen = [], [], {}
    for row in rows:
        label = str(row[0])
        depth = len(label) - len(label.lstrip(" "))
        while stack and stack[-1][0] >= depth:
            stack.pop()
        base = (tuple(x[1] for x in stack), label)
        k = seen.get(base, 0)
        seen[base] = k + 1
        keys.append(base + (k,))
        stack.append((depth, (label, k)))
    return keys


def table(m: str, recs: List[dict]) -> dict:
    """recs: run records of measurement m, in the order of their columns. {"runs": [{id, label, created, name, load}],
    "rows": [{"reading", "L": [...], "R": [...], "deltaL", "deltaR"}], "delta": "difference" | "spread" | None}. Every
    reading is a row of its own, under its own parent, in the runs' order: rows are matched by their place (row_keys),
    not by their label alone."""
    per, raws = [], []
    for r in recs:
        rows_ = readings_rows(m, r["results"])
        raw = RD.last_raw_rows()
        keys = row_keys(rows_)
        per.append(list(zip(keys, rows_)))
        raws.append({(keys[i], c): v for (i, c), v in raw.items()})
    order: List[tuple] = []
    for rows_ in per:
        for i, (key, row) in enumerate(rows_):
            if key not in order:
                # a reading only some runs have goes after the one it follows in its own run
                prev = rows_[i - 1][0] if i else None
                order.insert(order.index(prev) + 1 if prev in order else len(order), key)
    maps = [dict(rows_) for rows_ in per]
    rows = []
    for key in order:
        cells = {c: [(mp[key][k] if key in mp and len(mp[key]) > k else "") for mp in maps] for c, k in (("L", 1), ("R", 2))}
        rows.append({"reading": key[1], "L": cells["L"], "R": cells["R"],
                     "deltaL": _delta(cells["L"], raw=[rw.get((key, "L")) for rw in raws]), "deltaR": _delta(cells["R"], raw=[rw.get((key, "R")) for rw in raws])})
    lab = labels(recs)
    return {"measurement": m,
            "runs": [{"id": r["id"], "label": lab[i], "created": r.get("created"), "name": r.get("name"),
                      "load": (r.get("results") or {}).get("loadOhms"), "summary": (r.get("results") or {}).get("summary")}
                     for i, r in enumerate(recs)],
            "rows": rows, "delta": None if len(recs) < 2 else "difference" if len(recs) == 2 else "spread"}


def to_csv(t: dict) -> str:
    import csv
    import io
    f = io.StringIO()
    w = csv.writer(f)
    d = {"difference": "second less first", "spread": "spread"}.get(t["delta"])
    if t.get("analysisWords"):                     # first: how the runs were analysed, and any run given otherwise
        w.writerow(["analysis", t["analysisWords"]] + [f"{r['id']}: {r['note']}" for r in t["runs"] if r.get("note")])
    w.writerow(["reading"] + [f"{r['label']} ({r['id']}) {c}" for c in "LR" for r in t["runs"]] + ([f"{d} L", f"{d} R"] if d else []))
    for row in t["rows"]:
        w.writerow([row["reading"]] + row["L"] + row["R"] + ([row["deltaL"] or "", row["deltaR"] or ""] if d else []))
    return f.getvalue()
