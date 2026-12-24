"""Write docs/api-reference.md from the code: every endpoint (app/server.py) and every setting (app/settings.py).

    python scripts/gen_api_reference.py          tests/test_docs.py fails when the file is out of date"""
from __future__ import annotations

import ast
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
        text += "; taken back and ignored (a sequence as GET gives it): " + ", ".join(f"`{f}`" for f in RECIPE_READ_BACK)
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


def plain(x: float) -> str:
    """A bound written out in full, never in exponent notation (a seed's 2147483647, not 2.14748e+09; 0.00001, not 1e-05)."""
    return str(int(x)) if float(x).is_integer() else f"{x:.10f}".rstrip("0").rstrip(".")


def values(f: ST.Field) -> str:
    if f.choices:
        return ", ".join("null" if c is None else json.dumps(c) for c in f.choices)
    if f.type == "number":
        return f"{plain(f.lo)} … {plain(f.hi)}" if f.lo is not None and f.hi is not None else "any number"
    if f.type == "text":
        return "text, up to 500 characters"
    return "true, false"


def _tidy(text: str) -> str:
    """A message as the table shows it: what is filled in when it is said as …, a | escaped."""
    text = text.replace("|", "\\|").strip()
    return re.sub(r"\{\{|\}\}", "", re.sub(r"(?<!\{)\{[^{}]*\}(?!\})", "…", text))


# Functions of app/reanalyse.py that only its command line calls: their refusals are never an API answer.
REANALYSE_COMMAND_LINE_ONLY = ("main", "analyse_file", "parse_sets")


def reanalyse_refusals() -> list:
    """[(status, code, message)] for each Refused app/reanalyse.py raises on the way to POST /api/v1/runs/{id}/analyse,
    which for_app answers as an error of the same code and status (400 unless it says otherwise). The message is the
    literal, f-string or module-level words (as WORDS or WORDS.format(...)) it is made from; a message made otherwise
    (str(e)) is left for another place to give."""
    src = (ROOT / "app" / "reanalyse.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    words = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
             and isinstance(n.value.value, str) for t in n.targets if isinstance(t, ast.Name)}

    def message(node) -> str:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.JoinedStr):
            return "".join(v.value if isinstance(v, ast.Constant) else "{x}" for v in node.values)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
            node = node.func.value
        return words.get(node.id, "") if isinstance(node, ast.Name) else ""

    out = []

    def visit(node, inside: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            inside = node.name if node.name in REANALYSE_COMMAND_LINE_ONLY else inside
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Refused" and not inside
                and len(node.args) >= 2 and isinstance(node.args[0], ast.Constant)):
            status = next((k.value.value for k in node.keywords if k.arg == "status"), 400)
            out.append((str(status), node.args[0].value, message(node.args[1])))
        for child in ast.iter_child_nodes(node):
            visit(child, inside)

    visit(tree, "")
    return out


# a code whose first message in the code is not the one a person usually meets: the example is the first message that
# begins so (busy: the quitting check comes first in Controller._need_idle_analyzer, a running measurement is the usual;
# project_changed: the wait for an archive being written comes first in the controller, a run analysed again is the usual;
# dac_source_needed: a sequence's step comes first, its message put together from its name and the words the others give)
USUAL = {"busy": "A measurement is running", "project_changed": "The project was closed or opened again",
         "dac_source_needed": "… measures a DAC"}


def errors() -> dict:
    """{code: (statuses, the first message said with it, or for a code in USUAL the first that begins as it says)} for
    every refusal the app's code spells out: the controller's and the server's ApiErrors, and the re-analysis refusals
    the API answers with (reanalyse_refusals)."""
    found: dict = {}
    rx = re.compile(r'(?:ApiError|_error)\(\s*(\d{3}),\s*"([a-z_0-9]+)"\s*,\s*f?("(?:[^"\\\\]|\\\\.)*"|\'(?:[^\'\\\\]|\\\\.)*\')')
    said = []
    for path in sorted((ROOT / "app").glob("*.py")):
        said += [(s, c, t[1:-1].replace("\\\"", '"')) for s, c, t in rx.findall(path.read_text(encoding="utf-8"))]
    for status, code, text in said + reanalyse_refusals():
        text = _tidy(text)
        st, first = found.get(code, ([], text))
        if status not in st:
            st.append(status)
        usual = USUAL.get(code)
        if usual and not (first or "").startswith(usual) and text.startswith(usual):
            first = text
        found[code] = (st, first or text)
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
          "- **run**: needs a new acquisition. The window tints its row amber in the settings column (Next run) until the next run.",
          "- **analysis**: worked out again at once from the run on show's stored recordings. The window tints its row blue (Applied).",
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
          "first message that goes with it, or the usual one where the first is a rarer case (… stands for what is filled in when it is said).", "",
          "| Code | Status | For example |", "|---|---|---|"]
    for code, (status, text) in sorted(errors().items()):
        L.append(f"| `{code}` | {status} | {text} |")
    L.append("")
    return "\n".join(L).rstrip() + "\n"


if __name__ == "__main__":
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(render(), encoding="utf-8")
    print(f"wrote {OUT}")
