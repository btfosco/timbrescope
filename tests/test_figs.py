"""One way to write a figure (app.figs) and the window's twin (QA.fig, app/ui/js/core.js): one table of cases through
both, each answer the one the rule gives, and the two equal. The window's side is run in node with the browser's globals
stubbed (skipped where node is missing)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import figs as F

JS = Path(__file__).resolve().parents[1] / "app" / "ui" / "js"

# a level carries its sign always, nought none, the sign taken once rounded
LEVELS = [((7.7301, 3), "+7.730"), ((-10.0, 1), "−10.0"), ((0.0, 3), "0.000"), ((0.0004, 3), "0.000"),
          ((-0.0004, 3), "0.000"), ((18.155, 2), "+18.16"), ((-0.05, 1), "−0.1"), ((6.0, 0), "+6")]
FIXED = [((7.7301, 3, False, None), "7.730"), ((-91.98, 1, False, "up"), "−91.9"), ((-91.98, 1, False, "down"), "−92.0"),
         ((0.7402, 3, False, "down"), "0.740"), ((None, 2, False, None), "—"), ((2.5, 0, True, None), "+2")]
SIGNED = [("7.730", "+7.730"), ("> 7.7", "> +7.7"), ("< −3.0", "< −3.0"), ("0.000", "0.000"), ("—", "—"), ("+1.0", "+1.0")]
SIGNED_LEVELS = [("2.437 V, 7.73 dBV", "2.437 V, +7.73 dBV"), ("0 dBFS and −3 dBFS", "0 dBFS and −3 dBFS"),
                 ("in 18 dBu, 30.5 dB", "in +18 dBu, 30.5 dB"), ("at 1 dB SA-CD", "at +1 dB SA-CD"),
                 ("2.41 to 2.44 dBV", "+2.41 to +2.44 dBV"), ("−3 to 2 dBFS", "−3 to +2 dBFS"), ("20 to 30 dB", "20 to 30 dB"),
                 ("peak 3.01 dB FS peak", "peak +3.01 dB FS peak")]
# a pair: (cells in, texts and units out)
PAIRS = [
    ([{"text": "0.000007", "value": 7.0e-6, "unit": "%"}, {"text": "0.0000074", "value": 7.4e-6, "unit": "%"}],
     [("0.0000070", "%"), ("0.0000074", "%")]),
    ([{"text": "> 0.74", "value": 0.7402, "unit": "W"}, {"text": "> 0.741", "value": 0.7413, "unit": "W"}],
     [("> 0.740", "W"), ("> 0.741", "W")]),
    ([{"text": "911", "value": 0.91124, "unit": "mV"}, {"text": "1.23", "value": 1.2341, "unit": "V"}],
     [("0.91", "V"), ("1.23", "V")]),
    # (a figure written to three that dropped its trailing nought is read as three)
    ([{"text": "0.19", "value": 0.1901, "unit": "dB"}, {"text": "0.084", "value": 0.0843, "unit": "dB"}],
     [("0.190", "dB"), ("0.084", "dB")]),
    ([{"text": "< −92 dBc (not judged)", "value": -92.04}, {"text": "< −90.9 dBc (not judged)", "value": -90.93}],
     [("< −92.0 dBc (not judged)", None), ("< −90.9 dBc (not judged)", None)]),
    # the place of the larger: never a fourth figure on a three-figure pair
    ([{"text": "−100 dB", "value": -100.12}, {"text": "−98.7 dB", "value": -98.71}], [("−100 dB", None), ("−99 dB", None)]),
    ([{"text": "0.01", "value": 0.0101, "unit": "dB"}, {"text": "0.028", "value": 0.0283, "unit": "dB"}],
     [("0.010", "dB"), ("0.028", "dB")]),
    ([{"text": "7.73", "value": 7.7301, "unit": "dBV"}, {"text": "7.7", "value": 7.7012, "unit": "dBV"}],
     [("+7.73", "dBV"), ("+7.70", "dBV")]),
    ([{"text": "50 kHz", "value": 50000.0}, {"text": "48.9 kHz", "value": 48912.0}], [("50.0 kHz", None), ("48.9 kHz", None)]),
    # each its own: the smaller nought at the larger's place; a dash; a figure its value does not give back; two quantities;
    # already one place
    ([{"text": "12.3", "value": 12.3, "unit": "%"}, {"text": "0.0000074", "value": 7.4e-6, "unit": "%"}],
     [("12.3", "%"), ("0.0000074", "%")]),
    ([{"text": "3.949", "value": 3.9494, "unit": "V"}, {"text": "460", "value": 0.00046, "unit": "µV"}],
     [("3.949", "V"), ("460", "µV")]),
    ([{"text": "—", "value": None, "unit": ""}, {"text": "1.23", "value": 1.234, "unit": "V"}], [("—", ""), ("1.23", "V")]),
    ([{"text": "+2.21", "value": 0.0, "unit": "dBu"}, {"text": "+2.2", "value": 0.0, "unit": "dBu"}],
     [("+2.21", "dBu"), ("+2.2", "dBu")]),
    ([{"text": "1.2", "value": 1.2, "unit": "V"}, {"text": "3.45", "value": 3.45, "unit": "W"}], [("1.2", "V"), ("3.45", "W")]),
    ([{"text": "−113.9", "value": -113.94, "unit": "dB"}, {"text": "< −120", "value": -120.3, "unit": "dB"}],
     [("−113.9", "dB"), ("< −120", "dB")]),
    ([{"text": "−98.1", "value": -98.1, "unit": "dB"}, {"text": "−101.3", "value": -101.3, "unit": "dB"}],
     [("−98.1", "dB"), ("−101.3", "dB")]),
    # a cell's own shown value where its text is in another unit than its value (dBu of a level in dBV)
    ([{"text": "+2.2", "value": 0.0, "unit": "dBu", "shown": 2.2185}, {"text": "+2.213", "value": 0.0, "unit": "dBu", "shown": 2.2134}],
     [("+2.219", "dBu"), ("+2.213", "dBu")]),
]
DIFFER = [(("0.000007 %", "0.0000074 %"), True), (("1.234 V", "911.2 mV"), True), (("−74.9", "−74.9"), False),
          (("> 0.741 W", "> 0.74 W"), True), (("12.3 %", "0.0000074 %"), False), (("3.949 V", "460 µV"), False),
          (("1.2 V", "3.45 W"), False), (("—", "1.23 V"), False), (("< −92 dBc", "< −90.9 dBc"), True),
          (("−100 dB", "−98.7 dB"), True), (("−98.1 dB", "−101.3 dB"), False), (("−100 dB", "−99 dB"), False),
          (("−113.9 dB", "< −120 dB"), False)]


def _python():
    out = {"level": [F.level(*a) for a, _ in LEVELS], "fixed": [F.fixed(*a) for a, _ in FIXED],
           "signed": [F.signed(a) for a, _ in SIGNED], "signedLevels": [F.signed_levels(a) for a, _ in SIGNED_LEVELS],
           "differ": [F.differ(*a) for a, _ in DIFFER], "pair": []}
    for cells, _ in PAIRS:
        cs = [dict(c) for c in cells]
        F.pair(cs)
        out["pair"].append([[c["text"], c.get("unit")] for c in cs])
    return out


def _window():
    script = """
const fs = require('fs'), vm = require('vm');
const [dir, cases] = [process.argv[1], JSON.parse(process.argv[2])];
const doc = { addEventListener() {}, querySelector() { return null; }, getElementById() { return null; } };
const win = { addEventListener() {}, document: doc, location: { search: '' }, setTimeout, clearTimeout,
              localStorage: { getItem() { return null; }, setItem() {} } };
win.window = win;
const ctx = Object.assign({ console }, win, { window: win });
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(dir + '/core.js', 'utf8'), ctx, { filename: 'core.js' });
const F = ctx.window.QA.fig, out = {};
out.level = cases.level.map((a) => F.level(a[0], a[1]));
out.fixed = cases.fixed.map((a) => F.fixed(a[0], a[1], a[2], a[3] || undefined));
out.signed = cases.signed.map((a) => F.signed(a));
out.signedLevels = cases.signedLevels.map((a) => F.signedLevels(a));
out.differ = cases.differ.map((a) => F.differ(a[0], a[1]));
out.pair = cases.pair.map((cells) => { const cs = cells.map((c) => Object.assign({}, c)); F.pair(cs); return cs.map((c) => [c.text, c.unit === undefined ? null : c.unit]); });
process.stdout.write(JSON.stringify(out));
"""
    cases = {"level": [list(a) for a, _ in LEVELS], "fixed": [list(a) for a, _ in FIXED], "signed": [a for a, _ in SIGNED],
             "signedLevels": [a for a, _ in SIGNED_LEVELS], "differ": [list(a) for a, _ in DIFFER], "pair": [c for c, _ in PAIRS]}
    p = subprocess.run(["node", "-e", script, str(JS), json.dumps(cases)], capture_output=True, text=True, timeout=60, check=True)
    return json.loads(p.stdout)


def test_each_case_is_written_by_the_rule():
    got = _python()
    assert got["level"] == [w for _, w in LEVELS]
    assert got["fixed"] == [w for _, w in FIXED]
    assert got["signed"] == [w for _, w in SIGNED]
    assert got["signedLevels"] == [w for _, w in SIGNED_LEVELS]
    assert got["differ"] == [w for _, w in DIFFER]
    assert got["pair"] == [[list(x) for x in w] for _, w in PAIRS]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed: the window's formatter is not run")
def test_the_window_writes_every_case_as_the_program_does():
    assert _window() == _python()


def test_the_test_sees_the_two_formatters_differ(monkeypatch):
    """The control: a Python side that writes one pair another way no longer matches the table."""
    monkeypatch.setattr(F, "_place", lambda nums, digits, unit="", finest=None: 6)
    assert _python()["pair"] != [[list(x) for x in w] for _, w in PAIRS]
