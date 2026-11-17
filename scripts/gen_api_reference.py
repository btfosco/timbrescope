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
from app.server import BODY, RECIPE_READ_BACK, ROUTES, Family  # noqa: E402

OUT = ROOT / "docs" / "api-reference.md"
PARAMS = [("([A-Za-z0-9_-]+)", "{id}"), ("(" + "|".join(ST.MEASUREMENTS) + ")", "{measurement}"), (r"(r[0-9]+)", "{runId}"), (r"(x[0-9]+)", "{refId}"), (r"([A-Za-z0-9]+)", "{jobId}"),
          (r"([A-Za-z0-9_.\-]+)", "{sessionId}"), (r"(.+)", "{name}")]


def path_of(pattern: str) -> str:
    p = pattern
    for rx, name in PARAMS:
        p = p.replace(rx, name)
    return p.replace("/?", "").replace("\\.", ".")


def body(handler: str) -> str:
    """A route's body fields, from the table the server checks them by (app.server.BODY)."""
    fields = BODY.get(handler, ())
    if not fields:
        return "none"
    if isinstance(fields, Family):
        return fields.words + ": " + ", ".join(f"`{f}`" for f in fields)
    own = [f for f in fields if f not in RECIPE_READ_BACK] if set(RECIPE_READ_BACK) <= set(fields) else list(fields)
    text = ", ".join(f"`{f}`" for f in own)
    if len(own) < len(fields):
        text += "; taken back and ignored (a recipe as GET gives it): " + ", ".join(f"`{f}`" for f in RECIPE_READ_BACK)
    return text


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


def errors() -> dict:
    """{code: (statuses, the first message said with it)} for every refusal the app's code spells out."""
    found: dict = {}
    rx = re.compile(r'(?:ApiError|_error)\(\s*(\d{3}),\s*"([a-z_0-9]+)"\s*,\s*f?("(?:[^"\\\\]|\\\\.)*"|\'(?:[^\'\\\\]|\\\\.)*\')')
    for path in sorted((ROOT / "app").glob("*.py")):
        for status, code, text in rx.findall(path.read_text(encoding="utf-8")):
            text = text[1:-1].replace("\\\"", '"').replace("|", "\\|").strip()
            text = re.sub(r"\{\{|\}\}", "", re.sub(r"(?<!\{)\{[^{}]*\}(?!\})", "…", text))
            st, first = found.get(code, ([], text))
            if status not in st:
                st.append(status)
            found[code] = (st, first)
    return {code: (", ".join(sorted(st)), text) for code, (st, text) in found.items()}


def render() -> str:
    L = ["# Timbrescope: API reference", "",
         "Generated from the code by `scripts/gen_api_reference.py`; don't edit it by hand (tests/test_docs.py checks it).",
         "How to use the API, the safety rules and worked examples are in [api.md](api.md).", "",
         "## Endpoints", "", f"All under `http://127.0.0.1:8403` (or the port in `~/.timbrescope/api.json`), every one needing `Authorization: Bearer <token>`. {len(ROUTES)} in all.",
         "Body lists the fields each one's JSON body takes: any other is refused (400 `bad_request`, naming it), and nothing is done.", "",
         "| Method | Path | Body | What it does |", "|---|---|---|---|"]
    for m, pattern, handler, doc in ROUTES:
        L.append(f"| {m} | `{path_of(pattern)}` | {body(handler) if m not in ('GET', 'HEAD') else ''} | {doc.replace('|', '/')} |")
    L += ["", "## Settings", "",
          "Change them with `PATCH /api/v1/settings` and a body `{group: {key: value}}`; several at once is fine, and the whole patch is",
          "checked before any of it applies. `kind` says what a change does after a run:", "",
          "- **run**: needs a new acquisition. The window marks it amber (Next run) until the next run.",
          "- **analysis**: worked out again at once from the run on show's stored recordings. The window marks it blue (Applied).",
          "- **view**: what is shown or checked (graph, limits). Not marked.",
          "- **label**: describes the project. Not marked.", "",
          "A value may be sent as its JSON type or as text (`\"131072\"`, `\"-6\"`, `\"null\"`). Levels in dBV at the device are capped at "
          f"{ST.CEILING_DBV:+.1f} dBV; a project that raises its ceiling (`session.ceiling`) lets a level set at the device's output go higher.", ""]
    for group, fields in ST.SCHEMA.items():
        L += [f"### `{group}`", "", "| Key | Label | Values | Default | Unit | Kind | Matters when |", "|---|---|---|---|---|---|---|"]
        for k, f in fields.items():
            d = "null" if f.default is None else json.dumps(f.default)
            L.append(f"| `{k}` | {f.label} | {values(f)} | `{d}` | {f.unit} | {f.kind} | {when(f.relevant)} |")
        L.append("")
    L += ["## Errors", "",
          "Every refusal is JSON, `{\"error\": {\"code\", \"message\", ...}}`, with the status below. The message is written to be shown",
          "to a person and says what to do; the code is for a script. Gathered from the code: each code with its status and the",
          "first message that goes with it (… stands for what is filled in when it is said).", "",
          "| Code | Status | For example |", "|---|---|---|"]
    for code, (status, text) in sorted(errors().items()):
        L.append(f"| `{code}` | {status} | {text} |")
    L.append("")
    return "\n".join(L).rstrip() + "\n"


if __name__ == "__main__":
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(render(), encoding="utf-8")
    print(f"wrote {OUT}")
