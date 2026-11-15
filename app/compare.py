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
DIFF_UNIT = {"dBV": "dB", "dBu": "dB", "dBr": "dB", "dBc": "dB"}
RELATIVE = ("dB", "dBV", "dBu", "dBr", "dBc", "°", "deg")        # units whose difference is already a ratio or an angle


def _parse(text: str):
    m = _NUM.match(str(text).replace("−", "-"))
    if not m:
        return None, None, 0
    num = m.group(1)
    dp = len(num.split(".")[1].split("e")[0].split("E")[0]) if "." in num else 0
    return float(num), m.group(2), dp


def _delta(cells: List[str], raw=None) -> Optional[str]:
    """The last less the first (two runs), or the spread (more), as text; None where the runs can't be compared."""
    parsed = [_parse(c) for c in cells]
    if len(cells) < 2 or any(p[0] is None for p in parsed) or len({p[1] for p in parsed}) != 1:
        return None
    vals, unit, dp = [p[0] for p in parsed], parsed[0][1], max(p[2] for p in parsed)
    if raw is not None and all(v is not None for v in raw):
        vals = list(raw)                                           # the values themselves, not their printed rounding
    d = vals[-1] - vals[0] if len(vals) == 2 else max(vals) - min(vals)
    if unit in ("°", "deg"):
        d = (d + 180.0) % 360.0 - 180.0                            # angles: 179.9 against -179.9 is +0.2, not -359.8
    t = f"{d:+.{dp}f}" if len(vals) == 2 else f"{d:.{dp}f}"
    if float(t) == 0:
        t = t.replace("-", "+") if len(vals) == 2 else t
    out = t + (" " + DIFF_UNIT.get(unit, unit) if unit else "")       # two levels in dBV differ by so many dB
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


def table(m: str, recs: List[dict]) -> dict:
    """recs: run records of measurement m, in the order of their columns. {"runs": [{id, label, created, name, load}],
    "rows": [{"reading", "L": [...], "R": [...], "deltaL", "deltaR"}], "delta": "difference" | "spread" | None}."""
    per, raws = [], []
    for r in recs:
        per.append(readings_rows(m, r["results"]))
        raws.append(RD.last_raw())
    order: List[str] = []
    for rows in per:
        for i, row in enumerate(rows):
            if row[0] not in order:
                # a reading only some runs have goes after the one it follows in its own run
                prev = rows[i - 1][0] if i else None
                order.insert(order.index(prev) + 1 if prev in order else len(order), row[0])
    maps = [{row[0]: row for row in rows} for rows in per]
    rows = []
    for name in order:
        cells = {c: [(mp[name][k] if name in mp and len(mp[name]) > k else "") for mp in maps] for c, k in (("L", 1), ("R", 2))}
        rows.append({"reading": name, "L": cells["L"], "R": cells["R"],
                     "deltaL": _delta(cells["L"], raw=[rw.get((name, "L")) for rw in raws]), "deltaR": _delta(cells["R"], raw=[rw.get((name, "R")) for rw in raws])})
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
    w.writerow(["reading"] + [f"{r['label']} ({r['id']}) {c}" for c in "LR" for r in t["runs"]] + ([f"{d} L", f"{d} R"] if d else []))
    for row in t["rows"]:
        w.writerow([row["reading"]] + row["L"] + row["R"] + ([row["deltaL"] or "", row["deltaR"] or ""] if d else []))
    return f.getvalue()
