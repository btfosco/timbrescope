"""The scripts in scripts/ by their text alone: none is imported or run here, since some open a real analyzer.

Loading one does nothing: what it does stands under main(). And none leads a person to save a real analyzer's results
inside the repository."""
import ast
from pathlib import Path

import pytest

SCRIPTS = sorted((Path(__file__).resolve().parents[1] / "scripts").glob("*.py"))
# What a script may call as it loads: finding its own folder, and making constants.
HARMLESS = {"Path", "Path(__file__).resolve", "sys.path.insert", "os.path.join", "os.path.dirname", "os.path.abspath",
            "str", "dict", "list", "range", "re.compile", "'|'.join"}
OWN_FOLDER = ("hw_check", "live_check", "loopback_sweeps", "stepped_check")      # save somewhere without being told where


def _is_the_guard(node):
    return isinstance(node, ast.If) and ast.unparse(node.test) == "__name__ == '__main__'"


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.stem)
def test_loading_a_script_does_no_work(path):
    body = ast.parse(path.read_text(encoding="utf-8")).body
    assert _is_the_guard(body[-1]), f"{path.name} does not end in its __main__ guard"
    did = []
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) or _is_the_guard(node):
            continue
        if isinstance(node, (ast.Try, ast.While, ast.For, ast.With, ast.If)):
            did.append(f"line {node.lineno}: {type(node).__name__}")
        did += [f"line {c.lineno}: {ast.unparse(c.func)}()" for c in ast.walk(node)
                if isinstance(c, ast.Call) and ast.unparse(c.func) not in HARMLESS]
    assert not did, f"{path.name} works as it is loaded: {did}"


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.stem)
def test_no_script_saves_or_suggests_to_save_inside_the_repository(path):
    text = path.read_text(encoding="utf-8")
    assert "captures/" not in text, f"{path.name} names the repository's folder of kept results"
    named = [ast.unparse(n) for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Assign)
             and any(isinstance(c, ast.Constant) and c.value == "captures" for c in ast.walk(n))]
    # (stepped_check.py reads one kept recording, to compare with)
    assert all(n.startswith("REF = ") for n in named), named


@pytest.mark.parametrize("name", OWN_FOLDER)
def test_a_script_given_no_folder_saves_under_the_home_folder(name):
    text = next(p for p in SCRIPTS if p.stem == name).read_text(encoding="utf-8")
    out = [ast.unparse(n.value) for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Assign)
           and getattr(n.targets[0], "id", "") == "OUT"]
    assert len(out) == 1 and "os.path.expanduser(" in out[0] and "~/timbrescope-checks/" in out[0], out
