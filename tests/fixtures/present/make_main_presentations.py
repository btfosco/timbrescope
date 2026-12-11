"""The other eleven pages' presentations of every existing fixture as `main` (0.13.0) gives them, kept as one hash each
(main_presentations.json), so tests/test_present_other_pages.py can hold that 0.14.0's check page changed none of them.
Made again from 0.17.1 as it was built: its words guard changed the words of these pages on purpose (docs/changes.md,
0.17.1); the words guard's own runs (words_*) are not among them. Made again after 0.18.0 by the build that writes a
figure one way and its closing patch (the headline, a level's sign, a pair's place, the full-level crosstalk view, the groups of a step table, a note said once for both channels:
tests/test_present_other_pages.py says which).

Run once against a copy of main's source (nothing else of the repository is read from it):

    git archive main app dac | tar -x -C <folder>
    python -I tests/fixtures/present/make_main_presentations.py <folder>

Each key is "<fixture file>|<page>"; a DAC run's record is drawn on every page that takes one. A list of every
reading's standing ("allRows") is sorted first: its order follows a set's and is not the page's."""
from __future__ import annotations

import gzip
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGES = ("thd", "tvf", "tvl", "xtalk", "noise", "imd", "trend", "nmod", "oob", "lowlevel", "jtest")


def fixtures():
    for p in sorted(HERE.iterdir()):
        n = p.name
        if not (n.endswith(".json.gz") or n.endswith(".json")) or n.startswith(("claims_", "main_tiles_", "check_", "main_presentations", "words_")):
            continue
        r = json.load(gzip.open(p, "rt", encoding="utf-8")) if n.endswith(".gz") else json.loads(p.read_text(encoding="utf-8"))
        if isinstance(r, dict) and "results" in r:
            yield n, r


def pages_of(r):
    return list(PAGES) if (r.get("results") or {}).get("dac") else [r.get("meas")] if r.get("meas") in PAGES else []


def got_of(r):
    return {"results": r["results"], "verdict": r.get("verdict"), "runId": r.get("id") or "r0001",
            "created": r.get("created"), "appVersion": r.get("appVersion"), "settings": r.get("settings")}


def _norm(x):
    if isinstance(x, dict):
        return {k: (sorted(map(str, v)) if k == "allRows" and isinstance(v, list) else _norm(v)) for k, v in x.items()}
    if isinstance(x, list):
        return [_norm(v) for v in x]
    return x


def digest(pr) -> str:
    return hashlib.sha256(json.dumps(_norm(pr), sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()


def table(present):
    out = {}
    for n, r in fixtures():
        for m in pages_of(r):
            pr = present(m, got_of(r))
            if pr is not None:
                out[f"{n}|{m}"] = digest(pr)
    return out


if __name__ == "__main__":
    sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
    from app import present as PR
    import app
    assert Path(app.__file__).resolve().is_relative_to(Path(sys.argv[1]).resolve()), app.__file__
    t = table(PR.present)
    (HERE / "main_presentations.json").write_text(json.dumps(t, indent=0, sort_keys=True) + "\n", encoding="utf-8")
    print(len(t), "presentations")
