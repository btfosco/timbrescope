"""Runs side by side: one measurement's readings as a table with a column for each run, and what changed.

The readings are the ones the report prints (readings.readings_rows), so the table covers every measurement without
knowing any of them: the output at 1, 3 and 10 % distortion of several level sweeps, the output impedance at three
frequencies with two taps, the noise before and after a change. Two runs get a column for the second less the first;
more get the spread between the least and the most. A difference is only worked out where every run has a number in
the same unit.
"""
from __future__ import annotations

import math
import re
from typing import Dict, List, Optional

from . import readings as RD
from . import terms as TM
from . import words as W
from .readings import readings_rows

_NUM = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*(.*?)\s*$")
# what follows the number, as its unit (the first word) and any words after that ("dB at 1 kHz": dB, then "at 1 kHz"): the
# unit alone says how a difference is put, and the words must be the same in every run
# a verified harmonic's range beside its word, "(verified; between −104 and −97.5 dBc)": each cell keeps its own, and
# the figures are compared as two verified figures
# a cross-correlated figure's one-sigma beside it, "± 0.3 dB": each cell keeps its own, the figures compared
_SIGMA = re.compile(r"^± \S+ dB$")
_RANGE = re.compile(r"^\(verified; (?:between \S+ and \S+|at most \S+)(?: [^\s,;()]+)?(?:, perhaps nothing)?\)$")
_UNIT = re.compile(r"^([^\s,;:(]*)\s*(.*?)$")      # (a colon ends a unit: "0 %: 1 average" is 0 %)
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


# SI prefixes the readings print and the base units that take them: 880 Hz and 1.02 kHz are one quantity
_PREFIX = {"k": 1e3, "M": 1e6, "m": 1e-3, "µ": 1e-6, "u": 1e-6, "n": 1e-9, "p": 1e-12}
_BASE = {"Hz": W.hz, "Ω": W.ohms, "V": W.volts, "W": W.power, "s": W.seconds,
         "H": lambda v: W.si(v, "H"), "F": lambda v: W.si(v, "F")}       # Impedance's series L or C


def _scale(unit: str):
    """(base unit, its factor) for a unit with or without an SI prefix ("kHz": ("Hz", 1000)); (unit, 1) for any other."""
    if unit in _BASE:
        return unit, 1.0
    if len(unit) > 1 and unit[0] in _PREFIX and unit[1:] in _BASE:
        return unit[1:], _PREFIX[unit[0]]
    return unit, 1.0


def _prefixed(d: float, base: str, signed: bool) -> str:
    """A change in a base unit, to 3 significant figures with the prefix its size takes: +60.2 Hz, +1.2 kHz, -4 mV."""
    t = "0 " + base if d == 0 else _BASE[base](abs(d))
    return (("-" if d < 0 else "+") if signed else "") + t


def _agrees(raw, v: float, dp: int, scale: float) -> bool:
    """Whether a raw value is the figure printed as v (in the base unit) to within its printing: half a step of its last
    digit, or of its third significant figure for a figure rounded to significant figures (1203.8 printed as 1200 Hz).
    A unit prefix apart is a factor of 1000 and never agrees."""
    if not isinstance(raw, (int, float)) or isinstance(raw, bool) or not math.isfinite(raw):
        return False
    tol = 0.51 * 10 ** -dp * scale
    if v:
        tol = max(tol, 0.51 * 10 ** (math.floor(math.log10(abs(v))) - 2))
    return abs(raw - v) <= tol + 1e-9 * abs(v)


def _part(cells: List[str], raw=None):
    """One figure of each run's cell, differenced: (the change as text, its unit, the base for a relative share, the
    values in the unit's base); None where they can't be compared."""
    parsed = [_parse_unit(c) for c in cells]
    if any(p[0] is None for p in parsed):
        return None
    units, words = [p[1] for p in parsed], [_SIGMA.sub("±", _RANGE.sub("(verified)", p[2])) for p in parsed]
    if len(set(words)) != 1:
        return None                                                # a figure at another place, or another kind of reading
    scales = [_scale(u) for u in units]
    if len({s[0] for s in scales}) != 1:
        return None                                                # another unit, not another prefix of the same one
    base = scales[0][0]
    prefixed = len(set(units)) != 1 or scales[0][1] != 1.0       # the figures carry a prefix: work in the base unit
    vals = [p[0] * s[1] for p, s in zip(parsed, scales)]
    dp = max(p[3] for p in parsed)
    if raw is not None and all(v is not None for v in raw) and all(_agrees(r, v, p[3], s[1]) for r, v, p, s in zip(raw, vals, parsed, scales)):
        # the values themselves, not their printed rounding, but only where each is the figure printed (in the base
        # unit): a raw value in another unit or prefix is left out rather than given the cell's unit
        vals = [float(r) for r in raw]
    two = len(vals) == 2
    if base in ("°", "deg"):
        # angles: 179.9 against -179.9 is +0.2, not -359.8; the spread of more is on the circle
        d = ((vals[-1] - vals[0] + 180.0) % 360.0 - 180.0) if two else _circular_spread(vals)
    else:
        d = vals[-1] - vals[0] if two else max(vals) - min(vals)
    if prefixed and base in _BASE:
        t = _prefixed(d, base, two)
    else:
        t = f"{d:+.{dp}f}" if two else f"{d:.{dp}f}"
        if float(t) == 0:
            t = t.replace("-", "+") if two else t
        t += (" " + DIFF_UNIT.get(base, base)) if base else ""   # two levels in dBV differ by so many dB
    w = words[0]
    if w.startswith("at "):
        t += " " + w                                               # the place the figure is read at; other words are the run's own
    return t, base, (vals[0] if two else min(vals, key=abs)), d


def _delta(cells: List[str], raw=None) -> Optional[str]:
    """The last less the first (two runs), or the spread (more), as text; None where the runs can't be compared. A cell
    of several figures ("-7.2 ° / -72.0 ° / -144.0 °") is differenced figure by figure; the words after a figure are
    not part of its change, save the place it is read at ("at 1 kHz")."""
    if len(cells) < 2:
        return None
    split = [str(c).split(" / ") for c in cells]
    n = len(split[0])
    if any(len(s) != n for s in split):
        return None
    got = [_part([s[i] for s in split], raw if n == 1 else None) for i in range(n)]
    if any(g is None for g in got):
        return None
    out = " / ".join(g[0] for g in got)
    if n == 1 and len(cells) == 2:
        _t, unit, base, d = got[0]
        if unit not in RELATIVE and unit != "%" and base:
            r = f"{100 * d / abs(base):+.1f}"
            out += f" ({'+0.0' if float(r) == 0 else r} % relative)"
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


EVERY_READING = "Departs from the standard, for the whole run"


def _once_per_run(rows: List[dict]) -> List[dict]:
    """A departure from the standard that a DAC run's readings carry alike (the supply not stated, the room's
    temperature) is one row at the end, said once per run, never again under each reading; one a single reading
    carries stays under it."""
    dep = [r for r in rows if str(r["reading"]).strip() == "departs from"]
    if not dep:
        return rows
    count: Dict[tuple, int] = {}
    for r in dep:
        k = (tuple(r["L"]), tuple(r["R"]))
        count[k] = count.get(k, 0) + 1
    common = [k for k, n in count.items() if n > 1]
    if not common:
        return rows
    out = [r for r in rows if not (str(r["reading"]).strip() == "departs from" and (tuple(r["L"]), tuple(r["R"])) in common)]
    for k in common:
        first = next(r for r in dep if (tuple(r["L"]), tuple(r["R"])) == k)
        out.append(dict(first, reading=EVERY_READING))
    return out


def table(m: str, recs: List[dict], g: Optional[dict] = None) -> dict:
    """recs: run records of measurement m, in the order of their columns; g: the page's settings of m where every run is
    analysed as the page is set now, so the level reading as the tile shows it (units, less the External gain) is a row
    of its own, as the page's readings have it; None as each was made. {"runs": [{id, label, created, name, load}],
    "rows": [{"reading", "L": [...], "R": [...], "deltaL", "deltaR"}], "delta": "difference" | "spread" | None}. Every
    reading is a row of its own, under its own parent, in the runs' order: rows are matched by their place (row_keys),
    not by their label alone."""
    per, raws = [], []
    for r in recs:
        rows_, _, raw, _ = RD.readings_rows_raw(m, r["results"], g)     # this call's own values, never another request's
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
        # (a person's typed words, marked where made: no difference made of them, said as typed, never worded)
        typed = any(TM.is_typed(x) for x in cells["L"] + cells["R"]) or TM.typed_row(key[1])
        rows.append({"reading": key[1], "L": cells["L"], "R": cells["R"], **({"typed": True} if typed else {}),
                     "deltaL": None if typed else _delta(cells["L"], raw=[rw.get((key, "L")) for rw in raws]),
                     "deltaR": None if typed else _delta(cells["R"], raw=[rw.get((key, "R")) for rw in raws])})
    rows = _once_per_run(rows)
    if m == "xtalk" and recs and all(((r.get("results") or {}).get("generic")) for r in recs):
        # a DAC's crosstalk reading is the channel that heard it: its L is R→L, its R L→R, said on its row
        for row in rows:
            if str(row["reading"]).startswith(("Crosstalk", "In a third octave", "At the tone", "⅓-octave crosstalk", "Selective crosstalk")):
                row["shown"] = row["reading"] + " (L: R→L, heard on L; R: L→R, heard on R)"
    lab = labels(recs)
    return {"measurement": m,
            "runs": [{"id": r["id"], "label": lab[i], "created": r.get("created"), "name": r.get("name"),
                      "load": (r.get("results") or {}).get("loadOhms"), "summary": TM.shown_words((r.get("results") or {}).get("summary"))}
                     for i, r in enumerate(recs)],
            "rows": rows, "delta": None if len(recs) < 2 else "difference" if len(recs) == 2 else "spread"}


def shown_table(t: dict, words=None) -> dict:
    """The table as the window's "Runs side by side" shows it (pages.js compare): each reading's name and each run's
    cell in the page's words (words: the run on show's page's, app.shown.Words: P.named over P.public), the changes as
    worked out. The table itself (what the API gives) is left as it is; None: as it is."""
    if words is None:
        return t
    said = words.said
    out = dict(t, rows=[dict(r, reading=said(r["reading"]), **({"shown": said(r["shown"])} if r.get("shown") else {}),
                             L=[said(x) if x and not r.get("typed") else x for x in r["L"]],
                             R=[said(x) if x and not r.get("typed") else x for x in r["R"]]) for r in t["rows"]])
    out["runs"] = [dict(x, summary=said(x["summary"])) if x.get("summary") else x for x in t["runs"]]
    return out


def to_csv(t: dict, words=None) -> str:
    """The table as a CSV: its heads as before, each reading's name and each cell in the page's words (words: as
    shown_table); the changes as worked out."""
    import csv
    import io
    from .readings import AsciiWriter
    t = shown_table(t, words)
    f = io.StringIO()
    # (and the cells of a row of typed words, marked where made: as typed)
    w = AsciiWriter(csv.writer(f), [r.get("label") for r in t.get("runs") or []] + list(getattr(words, "typed", None) or [])
                    + [x for r in t["rows"] if r.get("typed") for x in r["L"] + r["R"] if x])
    # (signs a program and a spreadsheet read: "-", no leading "+"; a person's own words as typed)
    d = {"difference": "second less first", "spread": "spread"}.get(t["delta"])
    if t.get("analysisWords"):                     # first: how the runs were analysed, and any run given otherwise
        w.writerow(["analysis", t["analysisWords"]] + [f"{r['id']}: {r['note']}" for r in t["runs"] if r.get("note")])
    w.writerow(["reading"] + [f"{r['label']} ({r['id']}) {c}" for c in "LR" for r in t["runs"]] + ([f"{d} L", f"{d} R"] if d else []))
    for row in t["rows"]:
        w.writerow([row["reading"]] + row["L"] + row["R"] + ([row["deltaL"] or "", row["deltaR"] or ""] if d else []))
    return f.getvalue()
