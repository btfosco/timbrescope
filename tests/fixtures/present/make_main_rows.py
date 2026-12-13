"""Every kept fixture's readings-table row names (app.readings.readings_rows: what a limit rule names) as main gave them
(main_rows.json.gz), so tests/test_limits.py can hold that a rule kept under any of main's names reads the same row
today, its name mapped by the list (app.terms). Run once against a copy of main's source (nothing else of the repository
is read from it):

    git archive dca59a12 app dac qa403 | tar -x -C <main folder>
    python -I tests/fixtures/present/make_main_rows.py <main folder>"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def table():
    sys.path.insert(0, str(HERE))
    import make_main_stored as MS
    from app import readings as RD
    out = {}
    for n, r in MS.fixtures():
        m = r.get("meas") or ("thd" if r["results"].get("dac") else None)
        if not m:
            continue
        try:
            out[f"{n}|{m}"] = [row[0] for row in RD.readings_rows(m, r["results"], (r.get("settings") or {}).get(m))]
        except Exception as e:  # noqa: BLE001
            out[f"{n}|{m}"] = type(e).__name__
    return out


if __name__ == "__main__":
    sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
    import app
    assert Path(app.__file__).resolve().is_relative_to(Path(sys.argv[1]).resolve()), app.__file__
    t = table()
    with gzip.open(HERE / "main_rows.json.gz", "wt", encoding="utf-8") as g:
        json.dump(t, g, sort_keys=True, ensure_ascii=False)
    print(len(t), "fixtures")
