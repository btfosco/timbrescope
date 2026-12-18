"""The analyzer's input limit is stated one way everywhere a person reads it (since 0.40.0).

What the program holds to is 40 V at the peak, DC included, on an input (qa403.analyzer.INPUT_PEAK_LIMIT_V: a run stops
past it). The window, the Guide, the hookup sheets, the README and docs/ say that line ("Nothing over ±40 V (peak, DC
included) reaches the analyzer except through a divider rated for it."); where a text also gives the maker's own
limits (40 V RMS, ±40 V DC, ±56 V of peak and DC together) it gives them as the hardware's, beside the program's line,
never as a rule of their own. No text states another input limit (the ±50 V that stood before 0.40.0)."""
import ast
import glob
import json
import re
from pathlib import Path

import pytest

from app.controller import Controller
from app.store import Store
from qa403.analyzer import INPUT_PEAK_LIMIT_V

ROOT = Path(__file__).resolve().parents[1]
SHORT = "Nothing over ±40 V (peak, DC included) reaches the analyzer except through a divider rated for it."     # what a tick affirms
INSTR = "Connect nothing over ±40 V (peak, DC included) to the analyzer, except through a divider rated for it."  # what the window instructs
# an input limit other than the program's 40 V or the hardware's ±56 V, said with ± or +/-
OTHER = re.compile(r"(±|\+/-)\s?(?!40\b|56\b)\d+(\.\d+)?\s?V\b")
# the limit of earlier versions said without a sign
FIFTY = re.compile(r"(?<![\d.,])50 ?V\b(?! (RMS|DC))")
# the maker's limits, which stand only beside the program's own line
HARDWARE = re.compile(r"(?<![\d.])56 V|(?<![\d.])40 V RMS|±40 V DC")
PROGRAM = re.compile(r"±40 V \(peak, DC included\)|(?<![\d.])40(\.5)? V peak|40 V at the peak")


def _strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for v in o.values():
            yield from _strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from _strings(v)


def _py_strings(f: Path):
    """Each string a Python file holds, an f-string whole (a value it formats as {…}, the program's own limit as 40)."""
    tree = ast.parse(f.read_text())
    inside = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in ast.walk(n) if v is not n}
    for node in ast.walk(tree):
        if id(node) in inside:
            continue
        if isinstance(node, ast.JoinedStr):
            yield "".join(v.value if isinstance(v, ast.Constant) else
                          ("40" if "INPUT_PEAK_LIMIT_V" in ast.unparse(v) else "{}") for v in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value


_JS_STR = re.compile(r"'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"|`(?:[^`\\]|\\.)*`")


def _texts():
    """Every text a person can meet, with where it is: each help and name string; each string of the window's code and
    of the program's and scripts' Python (messages included), string by string; the README and docs/ a paragraph at a
    time. docs/changes.md, the history of earlier versions, is the one exception."""
    for f in ("app/ui/help.json", "app/ui/terms.json"):
        for s in _strings(json.loads((ROOT / f).read_text())):
            yield f, s
    for f in [ROOT / "README.md"] + [Path(p) for p in sorted(glob.glob(str(ROOT / "docs/*.md"))) if not p.endswith("changes.md")]:
        for para in f.read_text().split("\n\n"):
            yield f.name, para
    for f in [Path(p) for p in sorted(glob.glob(str(ROOT / "app/ui/js/*.js")))] + [ROOT / "app/ui/index.html"]:
        for s in _JS_STR.findall(f.read_text()):
            yield f.name, s
    for f in sorted(glob.glob(str(ROOT / "app/*.py"))) + sorted(glob.glob(str(ROOT / "scripts/*.py"))):
        for s in _py_strings(Path(f)):
            yield Path(f).name, s


def test_the_program_holds_40_v_at_the_peak():
    assert INPUT_PEAK_LIMIT_V == 40.0


def _code_whole():
    """The window's code and page a paragraph at a time, whatever quotes it: text inside markup a template builds (or
    between nested templates) that the string-by-string reading can miss."""
    for f in [Path(p) for p in sorted(glob.glob(str(ROOT / "app/ui/js/*.js")))] + [ROOT / "app/ui/index.html"]:
        for para in f.read_text().split("\n\n"):
            yield f.name, para


def test_no_text_states_another_input_limit():
    every = list(_texts()) + list(_code_whole())
    bad = [(f, (OTHER.search(t) or FIFTY.search(t)).group(0), t[:160]) for f, t in every if OTHER.search(t) or FIFTY.search(t)]
    assert not bad, bad
    for f, t in _texts():
        assert "50 V the inputs" not in t and "above +/-50" not in t and "above ±50" not in t, (f, t[:200])


def test_the_makers_limits_stand_only_beside_the_programs_line():
    bad = [(f, t[:200]) for f, t in _texts() if HARDWARE.search(t) and not PROGRAM.search(t)]
    assert not bad, bad


def test_the_short_form_is_in_the_guide_the_panel_and_the_help():
    js = (ROOT / "app/ui/js/help.js").read_text() + (ROOT / "app/ui/js/panels.js").read_text()
    assert js.count(INSTR) == 2 and SHORT not in js                   # the Guide's warning and Signal path's High voltage
    helps = list(_strings(json.loads((ROOT / "app/ui/help.json").read_text())))
    assert any(s.startswith("Connect nothing over ±40 V (peak, DC included) to the analyzer’s inputs") and "last resort, not a protection" in s
               and "+30 dBV ranges and above" in s and "common to both input legs" in s and "the hardware’s" in s for s in helps)


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Limit")
    yield c
    c.shutdown()


@pytest.mark.parametrize("patch", [{}, {"session": {"dut": "device", "device": "Amp"}},
                                   {"session": {"dut": "jig", "device": "Part"}},
                                   {"dac": {"source": "Audio device"}}, {"dac": {"source": "Test files"}},
                                   {"session": {"ceiling": 6}}, {"path": {"mode": "Unbalanced"}}])
def test_every_hookup_sheet_states_the_short_form_and_no_other(ctl, patch):
    if patch:
        ctl.patch_settings(patch)
    checks = ctl.hookup_info()["checks"]
    said = [k for k in checks if "±40 V (peak, DC included)" in k]
    assert len(said) == 1, checks
    assert said[0] == SHORT or said[0].endswith(", and n" + SHORT[1:]), said
    assert not any(OTHER.search(k) or HARDWARE.search(k) for k in checks), checks
