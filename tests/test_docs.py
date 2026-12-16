"""The API reference is generated from the code; it must be up to date, and the guide must name every endpoint."""
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_the_api_reference_is_up_to_date():
    sys.path.insert(0, str(ROOT / "scripts"))
    import gen_api_reference as G
    assert (ROOT / "docs" / "api-reference.md").read_text(encoding="utf-8") == G.render(), \
        "docs/api-reference.md is out of date: run python scripts/gen_api_reference.py"


def test_the_guide_mentions_every_endpoint():
    sys.path.insert(0, str(ROOT / "scripts"))
    import gen_api_reference as G
    from app.server import ROUTES
    guide = (ROOT / "docs" / "api.md").read_text(encoding="utf-8")
    missing = []
    for _, pattern, _, _ in ROUTES:
        path = G.path_of(pattern)
        tail = path.replace("/api/v1", "") or "/api/v1"
        probe = re.sub(r"\{\w+\}", "{", tail).split("{")[0].rstrip("/") or tail
        if probe not in guide:
            missing.append(path)
    assert not missing, f"docs/api.md doesn't mention {missing}"


def test_every_view_a_setting_offers_has_a_report_plot():
    import pytest
    pytest.importorskip("matplotlib")
    from app import plots
    from app import settings as ST
    for m in ST.MEASUREMENTS:
        for key in ("view", "show"):
            f = ST.SCHEMA[m].get(key)
            if f is None or f.kind != "view":
                continue
            for choice in f.choices:
                s = ST.defaults()
                s[m][key] = choice
                assert plots.default_view(m, s) in plots.VIEWS[m], (m, key, choice)


def test_every_client_method_says_what_it_does_and_is_listed_in_the_guide():
    import ast
    src = (ROOT / "app" / "client.py").read_text(encoding="utf-8")
    cls = next(n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == "Client")
    methods = [f for f in cls.body if isinstance(f, ast.FunctionDef) and not f.name.startswith("_") and f.name not in ("request", "get")]
    assert [f.name for f in methods if not ast.get_docstring(f)] == []
    guide = (ROOT / "docs" / "api.md").read_text(encoding="utf-8")
    table = guide[guide.index("| For | Methods |"):guide.index("From the shell, `python -m app.client --help`")]
    listed = set(re.findall(r"`([a-z_][a-z_0-9]*)`", table))         # (a name may hold a figure: check384)
    assert listed == {f.name for f in methods}


def test_the_command_line_explains_every_command():
    import argparse
    from app import client as CL
    seen = {}
    real = argparse.ArgumentParser.parse_args

    def grab(self, argv=None):                               # the parser as main() builds it, without running a command
        seen["parser"] = self
        raise SystemExit(0)
    argparse.ArgumentParser.parse_args = grab
    try:
        with pytest.raises(SystemExit):
            CL.main(["status"])
    finally:
        argparse.ArgumentParser.parse_args = real
    sub = next(a for a in seen["parser"]._actions if isinstance(a, argparse._SubParsersAction))
    assert len(sub.choices) >= 40 and {c.dest for c in sub._choices_actions} == set(sub.choices)      # every command has its help line
    for name, p in sub.choices.items():
        for act in p._actions:
            if act.dest != "help":
                assert act.help or act.choices, (name, act.dest)                                    # and every argument says what it is, or lists its choices


def test_cannot_undo_is_described_as_it_is_said():
    """A recipe's run answers Undo with 409 busy (before the stack is looked at), so the guide's cannot_undo sentence
    names only a measurement and the relock; and the reference's row covers a step kept and a step dropped alike."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import gen_api_reference as G
    guide = " ".join((ROOT / "docs" / "api.md").read_text(encoding="utf-8").split())
    said = guide.split("409 `cannot_undo`", 1)[1].split(";", 1)[0]
    assert "recipe" not in said and "measurement or the relock" in said
    assert "kept" not in G.errors()["cannot_undo"][1] and "dropped" not in G.errors()["cannot_undo"][1]


def _slug(heading: str) -> str:
    """A heading's anchor as GitHub makes it: lower case, punctuation but hyphens left out, each space a hyphen."""
    import re as _re
    t = _re.sub(r"`", "", heading.strip().lower())
    t = _re.sub(r"[^\w\- ]", "", t, flags=_re.UNICODE)
    return t.replace(" ", "-")


def test_every_in_page_anchor_of_the_docs_has_its_heading():
    """A link to #something inside a docs page leads to a heading of that page (a heading renamed takes its links with it)."""
    import re as _re
    root = Path(__file__).resolve().parents[1]
    bad = []
    for f in sorted((root / "docs").glob("*.md")):
        text = f.read_text(encoding="utf-8")
        body = _re.sub(r"^```.*?^```", "", text, flags=_re.S | _re.M)
        heads = {_slug(m.group(1)) for m in _re.finditer(r"^#{1,6}\s+(.+?)\s*$", body, _re.M)}
        for m in _re.finditer(r"\]\(#([^)\s]+)\)", body):
            if m.group(1) not in heads:
                bad.append(f"{f.name}: #{m.group(1)}")
    assert not bad, "\n".join(sorted(set(bad)))
