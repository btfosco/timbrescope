"""A stepped sweep's figures as its page draws them from its run's presentation (app/present_sweeps.py), for the tests
that held the tiles those pages drew before: each figure by its name, a row a channel ("L +0.21 dB at −40.0 dBV": its
figure, its unit, where it was read and why), and the words of its Detail."""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from app import present as PR


def present(page: str, got: Dict[str, Any]) -> Dict[str, Any]:
    r = got.get("results") if "results" in got else got
    return PR.present(page, {"results": r, "verdict": got.get("verdict") if "results" in got else None,
                             "runId": got.get("runId") or "r0001", "own": got.get("own") if "results" in got else None})


def row(ch: str, c: Dict[str, Any]) -> str:
    """A channel's row as its card shows it: its figure and unit, where, its standing where it is not a plain
    measurement ("[a bound]"), and why."""
    text = str(c.get("text") or "—")
    unit = c.get("unit") or ""
    shown = text + (" " + unit if unit and unit not in text and c.get("kind") not in ("dac", "word") else "")
    st = c.get("standing")
    said = f"[{st}]" if st and st not in ("measured", "not measured") else ""
    return " ".join(x for x in ((ch if ch != "LR" else "L R"), shown, c.get("where") or "", said, c.get("why") or "") if x)


def figures(page: str, got: Dict[str, Any]) -> Dict[str, Tuple[List[str], Dict[str, str]]]:
    """{figure name: ([a row a channel], {detail's what: its words})}."""
    p = present(page, got)
    return {f["name"]: ([row(ch, c or {}) for ch, c in f["per"].items()], {d[0]: d[1] for d in f.get("detail") or []})
            for f in p["figures"]}
