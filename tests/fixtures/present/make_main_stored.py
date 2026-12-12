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
    python -I tests/fixtures/present/make_main_stored.py <this folder> --csv"""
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
            cur = {"head": row[0], "nums": [], "skip": first or row[0] in TEXT_BLOCKS}
            blocks.append(cur)
        if not cur["skip"]:
            cur["nums"] += [c for c in row if NUMBER.fullmatch(c)]
    for k, b in enumerate(x for x in blocks if not x["skip"] and x["nums"]):
        out[f"{k}:{b['head']}"] = b["nums"]
    return out


def numbers_digest(text: str) -> dict:
    return {k: hashlib.sha256(json.dumps(v).encode("utf-8")).hexdigest() for k, v in numeric_blocks(text).items()}


def table(where: Path):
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
        except Exception as e:  # noqa: BLE001
            out[f"{n}|csv"] = type(e).__name__
            out[f"{n}|numbers"] = type(e).__name__
    return out


if __name__ == "__main__":
    sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
    import app
    assert Path(app.__file__).resolve().is_relative_to(Path(sys.argv[1]).resolve()), app.__file__
    with tempfile.TemporaryDirectory() as d:
        t = table(Path(d))
    f = HERE / "main_stored.json"
    if "--csv" in sys.argv[2:]:                    # this version's CSV: its hash taken, main's flags and numbers kept
        kept = json.loads(f.read_text(encoding="utf-8"))
        t = {k: (t[k] if k.endswith("|csv") else v) for k, v in kept.items()}
    f.write_text(json.dumps(t, indent=0, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(len(t), "entries")
