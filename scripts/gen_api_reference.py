"""Write docs/api-reference.md from the code: every endpoint (app/server.py) and every setting (app/settings.py).

    python scripts/gen_api_reference.py          tests/test_docs.py fails when the file is out of date"""
from __future__ import annotations

import inspect
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import settings as ST  # noqa: E402
from app.server import ROUTES  # noqa: E402

OUT = ROOT / "docs" / "api-reference.md"
PARAMS = [("([A-Za-z0-9_-]+)", "{id}"), ("(" + "|".join(ST.MEASUREMENTS) + ")", "{measurement}"), (r"(r[0-9]+)", "{runId}"), (r"(x[0-9]+)", "{refId}"), (r"([A-Za-z0-9]+)", "{jobId}"),
          (r"([A-Za-z0-9_.\-]+)", "{sessionId}"), (r"(.+)", "{name}")]


def path_of(pattern: str) -> str:
    p = pattern
    for rx, name in PARAMS:
        p = p.replace(rx, name)
    return p.replace("/?", "").replace("\\.", ".")


def when(fn) -> str:
    """The condition under which a setting matters, from its `relevant` lambda, in plain terms."""
    if fn is None:
        return "always"
    if getattr(fn, "when", None):
        return fn.when
    try:
        src = inspect.getsource(fn)
    except (OSError, TypeError):
        return "sometimes"
    m = re.search(r"lambda g: (.+?)(\),?)?\s*(#.*)?$", src.strip().splitlines()[0] if "relevant=" not in src else src[src.index("relevant="):].splitlines()[0])
    text = m.group(1) if m else "sometimes"
    text = re.sub(r'g\["(\w+)"\]', r"\1", text)
    return text.replace(" and ", " and ")


def values(f: ST.Field) -> str:
    if f.choices:
        return ", ".join("null" if c is None else json.dumps(c) for c in f.choices)
    if f.type == "number":
        return f"{f.lo:g} … {f.hi:g}" if f.lo is not None and f.hi is not None else "any number"
    if f.type == "text":
        return "text, up to 500 characters"
    return "true, false"


def render() -> str:
    L = ["# Timbrescope: API reference", "",
         "Generated from the code by `scripts/gen_api_reference.py`; don't edit it by hand (tests/test_docs.py checks it).",
         "How to use the API, the safety rules and worked examples are in [api.md](api.md).", "",
         "## Endpoints", "", f"All under `http://127.0.0.1:8403` (or the port in `~/.timbrescope/api.json`), every one needing `Authorization: Bearer <token>`. {len(ROUTES)} in all.", "",
         "| Method | Path | What it does |", "|---|---|---|"]
    for m, pattern, _, doc in ROUTES:
        L.append(f"| {m} | `{path_of(pattern)}` | {doc.replace('|', '/')} |")
    L += ["", "## Settings", "",
          "Change them with `PATCH /api/v1/settings` and a body `{group: {key: value}}`; several at once is fine, and the whole patch is",
          "checked before any of it applies. `kind` says what a change does after a run:", "",
          "- **run**: needs a new acquisition. The window marks it amber (Next run) until the next run.",
          "- **analysis**: worked out again at once from the run on show's stored recordings. The window marks it blue (Applied).",
          "- **view**: what is shown or checked (graph, limits, the sequence's ticks). Not marked.",
          "- **label**: describes the session. Not marked.", "",
          "A value may be sent as its JSON type or as text (`\"131072\"`, `\"-6\"`, `\"null\"`). Levels in dBV at the device are capped at "
          f"{ST.CEILING_DBV:+.1f} dBV.", ""]
    for group, fields in ST.SCHEMA.items():
        L += [f"### `{group}`", "", "| Key | Label | Values | Default | Unit | Kind | Matters when |", "|---|---|---|---|---|---|---|"]
        for k, f in fields.items():
            d = "null" if f.default is None else json.dumps(f.default)
            L.append(f"| `{k}` | {f.label} | {values(f)} | `{d}` | {f.unit} | {f.kind} | {when(f.relevant)} |")
        L.append("")
    return "\n".join(L).rstrip() + "\n"


if __name__ == "__main__":
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(render(), encoding="utf-8")
    print(f"wrote {OUT}")
