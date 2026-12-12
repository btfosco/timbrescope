"""What a run stores and what its CSV gives, for every fixture the presentation tests keep (main_stored.json): the flags
a new run stores (app.engine.run_flags, for each page it is made for), a hash of the CSV (app.readings.write_csv) and a
hash of each block of the CSV's numbers (numeric_blocks: every cell that is a number, block by block, as written), so
tests/test_stored_as_main.py can hold that what a run stores is main's, the CSV the one this version writes, and every
number of it main's.

The flags and the numbers are main's (0.19.1, as 0.18.0 gave them); the CSV's hash this version's, its words changed on
purpose in 0.20.0 (docs/api.md says what moved). Run against a copy of main's source for the first, then of this
version's for the second (nothing else of the repository is read from it):

    git archive v0.19.1 app dac qa403 | tar -x -C <main folder>
    python -I tests/fixtures/present/make_main_stored.py <main folder>
    git archive HEAD app dac qa403 | tar -x -C <this folder>
    python -I tests/fixtures/present/make_main_stored.py <this folder> --csv

main_keyed.json.gz, every number of main's CSVs with its block, row and column (keyed_numbers), likewise from main's:

    python -I tests/fixtures/present/make_main_stored.py <main folder> --keyed"""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGES = ("tvf", "tvl", "xtalk", "noise", "imd", "trend", "thd")


def fixtures():
    for d in (HERE, HERE / "analog"):
        for p in sorted(d.iterdir()):
            n = p.name
            if not n.endswith((".json", ".json.gz")) or n.startswith(("claims_", "main_")):
                continue
            try:
                r = json.load(gzip.open(p, "rt", encoding="utf-8")) if n.endswith(".gz") else json.loads(p.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            if isinstance(r, dict) and isinstance(r.get("results"), dict):
                yield f"{d.name}/{n}", r


# the blocks of a CSV that hold words for people, never numbers a program reads: the readings as the window says them,
# the page's tables, the checks and their evidence, notes (each block starts after an empty row, by its first cell)
TEXT_BLOCKS = ("reading", "check", "evidence", "table", "note", "notice")
NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|[+-]?(?:inf|nan)")


def analogue_full(rows: list) -> bool:
    """A block of an analogue run's readings at full precision (new in 0.20.0: its rows' procedure "figure" or
    "reading"): main had none, so its numbers are held to the run's own values (tests/test_stored_as_main.py), and it
    takes no place among the blocks numbered as main's."""
    return bool(rows) and rows[0][:1] == ["readings at full precision"] and len(rows) > 2 and rows[2][:1] in (["figure"], ["reading"])


def numeric_blocks(text: str) -> dict:
    """{"<k>:<first cell>": [every number of the block, as written]}: each block of a CSV after its first (the run's
    details), blocks of words left out (TEXT_BLOCKS), in order; a block with no number left out."""
    out, cur, first = {}, None, True
    blocks = []
    for row in csv.reader(io.StringIO(text)):
        if not row or all(c == "" for c in row):
            cur, first = None, False
            continue
        if cur is None:
            cur = {"head": row[0], "nums": [], "skip": first or row[0] in TEXT_BLOCKS, "rows": []}
            blocks.append(cur)
        cur["rows"].append(row)
        if not cur["skip"]:
            cur["nums"] += [c for c in row if NUMBER.fullmatch(c)]
    for k, b in enumerate(x for x in blocks if not x["skip"] and x["nums"] and not analogue_full(x["rows"])):
        out[f"{k}:{b['head']}"] = b["nums"]
    return out


def _blocks(text: str) -> list:
    """The CSV's blocks after its first (the run's details): each its rows, as read."""
    out, cur = [], None
    for row in csv.reader(io.StringIO(text)):
        if not row or all(c == "" for c in row):
            cur = None
            continue
        if cur is None:
            cur = []
            out.append(cur)
        cur.append(row)
    return out[1:]


_FIGURE = re.compile(r"([+\-\u2212]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+\-]?\d+)?)(?:[ \u00a0]?([pnµumkM]?(?:s|V|W|Hz|Ω|A)|dBV|dBu)(?![\w/]))?")


# a cell that is a figure: a bound or approximation mark, a number with its unit, a bracket after it (a percentage, a
# phase), or two figures "L→R …; R→L …"; never a sentence that holds numbers
FIGURE_CELL = re.compile(r"^(?:(?:[LR]→[LR]|R[−-]L) )?[<>≤≥~]?\s?[+\-\u2212]?\d[\d.,]*(?:e[+\-]?\d+)?(?: ?[^\s,;()]+){0,2}(?: \([^()]*\))?"
                         r"(?:; (?:[LR]→[LR] )?[<>≤≥~]?\s?[+\-\u2212]?\d[\d.]*(?: ?[^\s,;()]+){0,2}(?: \([^()]*\))?)?$")


def _figures(cell: str) -> list:
    """The numbers a cell of words writes, as written, each with its unit where it is one a figure is scaled by (a
    minus sign of either kind taken as the minus): ["-0.8 dBV", "2747 µs", "62"]."""
    return [(x + (" " + u if u else "")).replace("\u2212", "-") for x, u in _FIGURE.findall(cell)]


_SCALE = {"p": 1e-12, "n": 1e-9, "µ": 1e-6, "u": 1e-6, "m": 1e-3, "k": 1e3, "M": 1e6}


def _value(t: str) -> tuple:
    """(value in the unit's base, the most its rounding hides, the base unit) of a number as _figures writes it; a
    level in dBV or dBu as volts."""
    num, _, unit = t.partition(" ")
    x = float(num)
    dec = len(num.split("e")[0].split("E")[0].split(".")[1]) if "." in num else 0
    half = 0.5 * 10 ** -dec
    if "." not in num and "e" not in num.lower():      # (a whole number to three figures: "20800" is to the hundred)
        digits = num.lstrip("+-").lstrip("0")
        if len(digits) > 3 and digits.endswith("0"):
            half = 0.5 * 10 ** (len(digits) - len(digits.rstrip("0")))
    if unit in ("dBV", "dBu"):
        ref = 1.0 if unit == "dBV" else 0.7745966692
        v = ref * 10 ** (x / 20)
        return v, v * (10 ** (half / 20) - 1), "V"
    k = _SCALE.get(unit[:1], 1.0) if len(unit) > 1 and unit[:1] in _SCALE and unit[1:] in ("s", "V", "W", "Hz", "Ω", "A") else 1.0
    base = unit[1:] if k != 1.0 else unit
    return x * k, half * k, base


def keyed_numbers(text: str) -> dict:
    """{"<block>|<row>|<column>": [the numbers of that cell, as written]}: each number with its block, its row's name
    (a reading at full precision by its procedure, key and channel; a row of numbers alone by its place in its block)
    and its column's head. The blocks of numbers by their place (as numeric_blocks names them); the readings table
    ("reading") and each page table ("table|<title>") by name, their cells of words read for their numbers."""
    out: dict = {}
    k = 0
    seen: dict = {}
    for rows in _blocks(text):
        first = rows[0][0]
        if first in ("reading", "table"):
            name = "reading" if first == "reading" else "table|" + (rows[0][1] if len(rows[0]) > 1 else "")
            seen[name] = seen.get(name, 0) + 1
            name += "" if seen[name] == 1 else f"#{seen[name]}"
            body = rows if first == "reading" else rows[1:]
            body = [r for r in body if r[:1] != ["note"]]
            if not body:
                continue
            head, data = body[0], body[1:]
            names: dict = {}
            for r in data:
                key = r[0]
                names[key] = names.get(key, 0) + 1
                key += "" if names[key] == 1 else f"#{names[key]}"
                for j, c in enumerate(r[1:], 1):
                    nums = _figures(c) if FIGURE_CELL.match(c.replace("\u00a0", " ")) else []      # (a cell of words: not a figure)
                    if nums and j < len(head) and head[j] not in ("how it stands", "table"):
                        out[f"{name}|{key}|{head[j]}"] = nums
            continue
        if analogue_full(rows):                    # (an analogue run's readings at full precision: by key and channel)
            for r in rows[2:]:
                if len(r) > 5 and NUMBER.fullmatch(r[4]):
                    out[f"full|{r[1]}|{r[2]}"] = [r[4] + (" " + r[5] if r[5] else "")]
            continue
        if first in TEXT_BLOCKS:
            continue
        nums_in = [c for r in rows for c in r if NUMBER.fullmatch(c)]
        if not nums_in:
            continue
        name, k = f"{k}:{first}", k + 1
        head: list = []
        full = False
        names = {}
        i = 0
        for r in rows:
            if not any(NUMBER.fullmatch(c) for c in r):
                head, full = r, r[:1] == ["procedure"]
                continue
            key = "|".join(r[:3]) if full else (r[0] if r and not NUMBER.fullmatch(r[0]) else f"#{i}")
            i += 1
            names[key] = names.get(key, 0) + 1
            key += "" if names[key] == 1 else f"#{names[key]}"
            for j, c in enumerate(r):
                if NUMBER.fullmatch(c) and not (full and j < 3):
                    out[f"{name}|{key}|{head[j] if j < len(head) else j}"] = [c]
    return out


def same_figure(a: str, b: str) -> bool:
    """Two numbers as written the same value, to the rounding the coarser of them is written to (each with its unit,
    where it has one, brought to the same base: "2747 µs" is "2.75 ms", "-0.8 dBV" is "911.0 mV")."""
    try:
        (x, hx, ux), (y, hy, uy) = _value(a), _value(b)
    except ValueError:
        return a == b
    if x != x or y != y or abs(x) == float("inf") or abs(y) == float("inf"):
        return a.lstrip("+") == b.lstrip("+")
    if ux != uy and ux and uy:
        return False
    return abs(x - y) <= hx + hy + 1e-12 * max(1.0, abs(x))           # (each within its own rounding of the value)


def same_cell(a: list, b: list) -> bool:
    """A cell's numbers main's: its first (the reading) the same value, and every other where both cells write as many."""
    if not a or not b:
        return a == b
    return same_figure(a[0], b[0]) and (len(a) != len(b) or all(same_figure(x, y) for x, y in zip(a[1:], b[1:])))


def numbers_digest(text: str) -> dict:
    return {k: hashlib.sha256(json.dumps(v).encode("utf-8")).hexdigest() for k, v in numeric_blocks(text).items()}


def table(where: Path, keyed: dict = None):
    """The table (flags, CSV hash, numbers' digests) of every fixture; keyed: filled with each fixture's keyed_numbers."""
    from app import engine as E
    from app import readings as RD
    out = {}
    for n, r in fixtures():
        res = r["results"]
        for m in sorted(set(PAGES) | ({r["meas"]} if r.get("meas") else set())):
            try:
                out[f"{n}|{m}|flags"] = E.run_flags(m, res)
            except Exception as e:  # noqa: BLE001
                out[f"{n}|{m}|flags"] = type(e).__name__
        m = r.get("meas") or ("thd" if res.get("dac") else None)
        f = where / (n.replace("/", "_") + ".csv")
        try:
            RD.write_csv(f, m, dict(r, results=res))
            out[f"{n}|csv"] = hashlib.sha256(f.read_bytes()).hexdigest()
            out[f"{n}|numbers"] = numbers_digest(f.read_text(encoding="utf-8"))
            if keyed is not None:
                keyed[n] = keyed_numbers(f.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            out[f"{n}|csv"] = type(e).__name__
            out[f"{n}|numbers"] = type(e).__name__
    return out


if __name__ == "__main__":
    sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
    import app
    assert Path(app.__file__).resolve().is_relative_to(Path(sys.argv[1]).resolve()), app.__file__
    keyed: dict = {}
    with tempfile.TemporaryDirectory() as d:
        t = table(Path(d), keyed)
    if "--keyed" in sys.argv[2:]:                  # main's numbers, each with its block, row and column (main_keyed.json.gz)
        with gzip.open(HERE / "main_keyed.json.gz", "wt", encoding="utf-8") as g:
            json.dump(keyed, g, sort_keys=True, ensure_ascii=False)
        print(len(keyed), "fixtures keyed")
        sys.exit(0)
    f = HERE / "main_stored.json"
    if "--csv" in sys.argv[2:]:                    # this version's CSV: its hash taken, main's flags and numbers kept
        kept = json.loads(f.read_text(encoding="utf-8"))
        t = {k: (t[k] if k.endswith("|csv") else v) for k, v in kept.items()}
    f.write_text(json.dumps(t, indent=0, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(len(t), "entries")
