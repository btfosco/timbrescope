"""What a run stores and what its CSV gives, for every fixture the presentation tests keep, as `main` (0.18.0) gives
them (main_stored.json): the flags a new run stores (app.engine.run_flags, for each page it is made for) and a hash of
the CSV (app.readings.write_csv), so tests/test_stored_as_main.py can hold that the build that writes a figure one way
changed neither.

Run once against a copy of main's source (nothing else of the repository is read from it):

    git archive main app dac | tar -x -C <folder>
    python -I tests/fixtures/present/make_main_stored.py <folder>"""
from __future__ import annotations

import gzip
import hashlib
import json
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
        except Exception as e:  # noqa: BLE001
            out[f"{n}|csv"] = type(e).__name__
    return out


if __name__ == "__main__":
    sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
    import app
    assert Path(app.__file__).resolve().is_relative_to(Path(sys.argv[1]).resolve()), app.__file__
    with tempfile.TemporaryDirectory() as d:
        t = table(Path(d))
    (HERE / "main_stored.json").write_text(json.dumps(t, indent=0, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(len(t), "entries")
