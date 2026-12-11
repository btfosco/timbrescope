"""One way to write a figure (app.figs) and the window's twin (QA.fig, and QA.m and QA.sg, app/ui/js/core.js): one table
of cases through both, each answer the one the rule gives, and the two equal. The window's side is run in node with the
browser's globals stubbed; where node is missing the comparison FAILS (it is never passed over in silence)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import figs as F
from app import present as PR

JS = Path(__file__).resolve().parents[1] / "app" / "ui" / "js"

# a level carries its sign always, nought none, the sign taken once rounded
LEVELS = [((7.7301, 3), "+7.730"), ((-10.0, 1), "−10.0"), ((0.0, 3), "0.000"), ((0.0004, 3), "0.000"),
          ((-0.0004, 3), "0.000"), ((18.155, 2), "+18.16"), ((-0.05, 1), "−0.1"), ((6.0, 0), "+6")]
# (ties to the even digit, on the figure's exact value; 1e21 and more a dash; decimals counted from 0 to 20)
FIXED = [((7.7301, 3, False, None), "7.730"), ((-91.98, 1, False, "up"), "−91.9"), ((-91.98, 1, False, "down"), "−92.0"),
         ((0.7402, 3, False, "down"), "0.740"), ((None, 2, False, None), "—"), ((2.5, 0, True, None), "+2"),
         ((2.5, 0, False, None), "2"), ((3.5, 0, False, None), "4"), ((-2.5, 0, False, None), "−2"), ((0.125, 2, False, None), "0.12"),
         ((0.375, 2, False, None), "0.38"), ((1e21, 0, False, None), "—"), ((-1e21, 0, False, None), "—"),
         ((9.99e20, 0, False, None), "999000000000000000000"), ((5e-100, 99, False, None), "0." + "0" * 20),
         ((5.01e-100, 99, False, "up"), "0." + "0" * 19 + "1"), ((1.0, 101, False, None), "1." + "0" * 20),
         ((1.0, -3, False, None), "1"), ((-0.0004, 3, True, None), "0.000"), ((0.0004, 3, True, None), "0.000"),
         ((-0.04, 1, False, "up"), "0.0"), ((-0.06, 1, False, "up"), "0.0")]
SIGNED = [("7.730", "+7.730"), ("> 7.7", "> +7.7"), ("< −3.0", "< −3.0"), ("0.000", "0.000"), ("—", "—"), ("+1.0", "+1.0"),
          ("−0.00", "0.00"), ("+0.000", "0.000"), ("< −0.0", "< 0.0")]
SIGNED_LEVELS = [("2.437 V, 7.73 dBV", "2.437 V, +7.73 dBV"), ("0 dBFS and −3 dBFS", "0 dBFS and −3 dBFS"),
                 ("in 18 dBu, 30.5 dB", "in +18 dBu, 30.5 dB"), ("at 1 dB SA-CD", "at +1 dB SA-CD"),
                 ("2.41 to 2.44 dBV", "+2.41 to +2.44 dBV"), ("−3 to 2 dBFS", "−3 to +2 dBFS"), ("20 to 30 dB", "20 to 30 dB"),
                 ("peak 3.01 dB FS peak", "peak +3.01 dB FS peak"),
                 # (never after an en dash, a "±" or a hyphen-minus; never a density, a step or a figure already signed)
                 ("–3 dBV", "–3 dBV"), ("±2 dBV", "±2 dBV"), ("0–20 dBV", "0–20 dBV"), ("0-20 dBV", "0-20 dBV"),
                 ("10 dBV/√Hz", "10 dBV/√Hz"), ("6 dBV step", "6 dBV step"), ("in 3 dBV steps", "in 3 dBV steps"),
                 ("+2 dBV", "+2 dBV"), ("+2 dBV, +2 dBV", "+2 dBV, +2 dBV"), ("v2.0 dBV", "v2.0 dBV"),
                 ("± 2 dBV", "± 2 dBV"), ("±\u00a02 dBV", "±\u00a02 dBV"), ("Δ2 dBV", "Δ2 dBV"), ("é2 dBV", "é2 dBV"), ("x 2 dBV", "x +2 dBV"),
                 ("level 2\u00a0dBV", "level +2\u00a0dBV")]
# a person's own words in a line are never changed: (line, their words, the line as written)
KEEP = [("Model 2 dBV into 8 Ω at 2 dBV", ["Model 2 dBV"], "Model 2 dBV into 8 Ω at +2 dBV"),
        ("r0003 · My amp 6 dBV mod · 1 kHz at 6 dBV", ["My amp 6 dBV mod"], "r0003 · My amp 6 dBV mod · 1 kHz at +6 dBV")]
# a pair: (cells in, texts and units out)
PAIRS = [
    ([{"text": "0.000007", "value": 6.96e-6, "unit": "%"}, {"text": "0.0000074", "value": 7.38e-6, "unit": "%"}],
     [("0.0000070", "%"), ("0.0000074", "%")]),
    ([{"text": "> 0.74", "value": 0.7402, "unit": "W"}, {"text": "> 0.741", "value": 0.7413, "unit": "W"}],
     [("> 0.740", "W"), ("> 0.741", "W")]),
    # (to the larger's prefix, at the finer of the two places there, never coarser than either)
    ([{"text": "911", "value": 0.91124, "unit": "mV"}, {"text": "1.23", "value": 1.2341, "unit": "V"}],
     [("0.911", "V"), ("1.234", "V")]),
    ([{"text": "600", "value": 6e-4, "unit": "µV"}, {"text": "1", "value": 1e-3, "unit": "mV"}], [("0.600", "mV"), ("1.000", "mV")]),
    ([{"text": "999", "value": 9.99e-4, "unit": "µV"}, {"text": "1.0", "value": 1.01e-3, "unit": "mV"}], [("0.999", "mV"), ("1.010", "mV")]),
    ([{"text": "0.001", "value": 1.04e-3, "unit": "V"}, {"text": "1.2", "value": 1.234e-3, "unit": "mV"}], [("1.0", "mV"), ("1.2", "mV")]),
    ([{"text": "−100 dB", "value": -100.4}, {"text": "−99.6 dB", "value": -99.6}], [("−100.4 dB", None), ("−99.6 dB", None)]),
    ([{"text": "0.19", "value": 0.1901, "unit": "dB"}, {"text": "0.084", "value": 0.0843, "unit": "dB"}],
     [("0.190", "dB"), ("0.084", "dB")]),
    ([{"text": "< −92 dBc (not judged)", "value": -92.04}, {"text": "< −90.9 dBc (not judged)", "value": -90.93}],
     [("< −92.0 dBc (not judged)", None), ("< −90.9 dBc (not judged)", None)]),
    ([{"text": "7.73", "value": 7.7301, "unit": "dBV"}, {"text": "7.7", "value": 7.7012, "unit": "dBV"}],
     [("+7.73", "dBV"), ("+7.70", "dBV")]),
    ([{"text": "50 kHz", "value": 50000.0}, {"text": "48.9 kHz", "value": 48912.0}], [("50.0 kHz", None), ("48.9 kHz", None)]),
    ([{"text": "+8.4 dB SA-CD", "value": 8.4}, {"text": "+8.45 dB SA-CD", "value": 8.45}], [("+8.40 dB SA-CD", None), ("+8.45 dB SA-CD", None)]),
    # (every bound outward at the shared place, never to a nought its value is not)
    ([{"text": "≥ 0.74", "value": 0.7406, "unit": "W"}, {"text": "≥ 0.741", "value": 0.7413, "unit": "W"}], [("≥ 0.740", "W"), ("≥ 0.741", "W")]),
    ([{"text": "≤1.3", "value": 1.2604, "unit": "V"}, {"text": "≤1.234", "value": 1.2339, "unit": "V"}], [("≤1.261", "V"), ("≤1.234", "V")]),
    ([{"text": "> 0.009", "value": 0.0099, "unit": "W"}, {"text": "> 1.2", "value": 1.21, "unit": "W"}], [("> 0.009", "W"), ("> 1.210", "W")]),
    ([{"text": "at least 9.5 dB", "value": 9.56}, {"text": "at least 10.04 dB", "value": 10.04}],
     [("at least 9.56 dB", None), ("at least 10.04 dB", None)]),
    # (a cell's own shown value where its text is in another unit than its value: dBu of a level in dBV)
    ([{"text": "+2.2", "value": 0.0, "unit": "dBu", "shown": 2.2185}, {"text": "+2.213", "value": 0.0, "unit": "dBu", "shown": 2.2134}],
     [("+2.219", "dBu"), ("+2.213", "dBu")]),
    # each its own: nought (it never rescales its partner); a dash; a word; a figure its value does not give back; two
    # quantities; a reading beside a bound; bounds of two kinds; a figure that would gain more than three decimals
    ([{"text": "0.0", "value": 4e-5, "unit": "mV"}, {"text": "1.23", "value": 1.23e-3, "unit": "mV"}], [("0.0", "mV"), ("1.23", "mV")]),
    ([{"text": "—", "value": None, "unit": ""}, {"text": "1.2", "value": 1.234, "unit": "V"}], [("—", ""), ("1.2", "V")]),
    ([{"text": "NaN", "value": float("nan"), "unit": "V"}, {"text": "1.2", "value": 1.234, "unit": "V"}], [("NaN", "V"), ("1.2", "V")]),
    ([{"text": "+2.21", "value": 0.0, "unit": "dBu"}, {"text": "+2.2", "value": 0.0, "unit": "dBu"}], [("+2.21", "dBu"), ("+2.2", "dBu")]),
    ([{"text": "1.2", "value": 1.2, "unit": "V"}, {"text": "3.45", "value": 3.45, "unit": "W"}], [("1.2", "V"), ("3.45", "W")]),
    ([{"text": "−113.9", "value": -113.94, "unit": "dB"}, {"text": "< −120", "value": -120.3, "unit": "dB"}], [("−113.9", "dB"), ("< −120", "dB")]),
    ([{"text": "< 1.2", "value": 1.2, "unit": "V"}, {"text": "> 1.25", "value": 1.25, "unit": "V"}], [("< 1.2", "V"), ("> 1.25", "V")]),
    ([{"text": "12.3", "value": 12.3, "unit": "%"}, {"text": "0.0000074", "value": 7.4e-6, "unit": "%"}], [("12.3", "%"), ("0.0000074", "%")]),
    ([{"text": "3.949", "value": 3.9494, "unit": "V"}, {"text": "460", "value": 0.00046, "unit": "µV"}], [("3.949", "V"), ("460", "µV")]),
    ([{"text": "< 0.04", "value": 0.0396, "unit": "V"}, {"text": "< 1", "value": 1.0, "unit": "V"}], [("< 0.04", "V"), ("< 1.00", "V")]),
    # (a unit that takes no prefix never stands a power of ten from its value: "1.2 dB" of 12.34 is no figure of it)
    ([{"text": "1.2 dB", "value": 12.34}, {"text": "1.234 dB", "value": 1.234}], [("1.2 dB", None), ("1.234 dB", None)]),
    ([{"text": "1.2", "value": 0.012, "unit": "%"}, {"text": "1.234", "value": 1.234, "unit": "%"}], [("1.2", "%"), ("1.234", "%")]),
    # (a prefixed unit only a power of 1000 from its value)
    ([{"text": "9.11", "value": 0.0911, "unit": "V"}, {"text": "1.234", "value": 1.234, "unit": "V"}], [("9.11", "V"), ("1.234", "V")]),
]
DIFFER = [(("0.000007 %", "0.0000074 %"), True), (("1.234 V", "911.2 mV"), True), (("−74.9", "−74.9"), False),
          (("> 0.741 W", "> 0.74 W"), True), (("12.3 %", "0.0000074 %"), False), (("3.949 V", "460 µV"), False),
          (("1.2 V", "3.45 W"), False), (("—", "1.23 V"), False), (("< −92 dBc", "< −90.9 dBc"), True),
          (("−100 dB", "−98.7 dB"), True), (("−98.1 dB", "−101.3 dB"), False), (("−100 dB", "−99 dB"), False),
          (("−113.9 dB", "< −120 dB"), False), (("0.0 mV", "1.23 mV"), False), (("≥ 0.74 W", "≥ 0.741 W"), True)]


def _python():
    out = {"level": [F.level(*a) for a, _ in LEVELS], "fixed": [F.fixed(*a) for a, _ in FIXED],
           "signed": [F.signed(a) for a, _ in SIGNED], "signedLevels": [F.signed_levels(a, ()) for a, _ in SIGNED_LEVELS],
           "keep": [F.signed_levels(t, k) for t, k, _ in KEEP], "differ": [F.differ(*a) for a, _ in DIFFER], "pair": [],
           # (the window's own two-figure writers, QA.m and QA.sg, round as the presentation's do)
           "m": [PR._m(*a[:2]) for a, _ in FIXED if a[0] is not None and abs(a[0]) < 1e21 and 0 <= a[1] <= 20 and a[3] is None],
           "sg": [PR._sg(*a[:2]) for a, _ in FIXED if a[0] is not None and abs(a[0]) < 1e21 and 0 <= a[1] <= 20 and a[3] is None]}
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
const QA = ctx.window.QA, F = QA.fig, out = {};
const num = (x) => (x === 'nan' ? NaN : x);
out.level = cases.level.map((a) => F.level(a[0], a[1]));
out.fixed = cases.fixed.map((a) => F.fixed(a[0], a[1], a[2], a[3] || undefined));
out.signed = cases.signed.map((a) => F.signed(a));
out.signedLevels = cases.signedLevels.map((a) => F.signedLevels(a, []));
out.keep = cases.keep.map((a) => F.signedLevels(a[0], a[1]));
out.differ = cases.differ.map((a) => F.differ(a[0], a[1]));
out.pair = cases.pair.map((cells) => { const cs = cells.map((c) => Object.assign({}, c, { value: num(c.value) })); F.pair(cs); return cs.map((c) => [c.text, c.unit === undefined ? null : c.unit]); });
out.m = cases.m.map((a) => QA.m(a[0], a[1]));
out.sg = cases.sg.map((a) => QA.sg(a[0], a[1]));
process.stdout.write(JSON.stringify(out));
"""
    tame = [a for a, _ in FIXED if a[0] is not None and abs(a[0]) < 1e21 and 0 <= a[1] <= 20 and a[3] is None]
    nan = lambda c: dict(c, value="nan") if isinstance(c.get("value"), float) and c["value"] != c["value"] else c   # noqa: E731
    cases = {"level": [list(a) for a, _ in LEVELS], "fixed": [list(a) for a, _ in FIXED], "signed": [a for a, _ in SIGNED],
             "signedLevels": [a for a, _ in SIGNED_LEVELS], "keep": [[t, k] for t, k, _ in KEEP], "differ": [list(a) for a, _ in DIFFER],
             "pair": [[nan(c) for c in cells] for cells, _ in PAIRS], "m": [list(a) for a in tame], "sg": [list(a) for a in tame]}
    p = subprocess.run(["node", "-e", script, str(JS), json.dumps(cases)], capture_output=True, text=True, timeout=60, check=True)
    return json.loads(p.stdout)


def test_each_case_is_written_by_the_rule():
    got = _python()
    assert got["level"] == [w for _, w in LEVELS]
    assert got["fixed"] == [w for _, w in FIXED]
    assert got["signed"] == [w for _, w in SIGNED]
    assert got["signedLevels"] == [w for _, w in SIGNED_LEVELS]
    assert got["keep"] == [w for _, _, w in KEEP]
    assert got["differ"] == [w for _, w in DIFFER]
    assert got["pair"] == [[list(x) for x in w] for _, w in PAIRS]


def test_the_window_writes_every_case_as_the_program_does():
    if shutil.which("node") is None:
        pytest.fail("node is not installed: the window's formatter cannot be compared with the program's")
    assert _window() == _python()


def test_the_test_sees_the_two_formatters_differ(monkeypatch):
    """The control: a Python side that writes one pair another way no longer matches the table."""
    monkeypatch.setattr(F, "MAX_GAIN", 0)
    assert _python()["pair"] != [[list(x) for x in w] for _, w in PAIRS]


HTML = [('<span title="2 dBV">2&nbsp;dBV</span>', '<span title="2 dBV">+2&nbsp;dBV</span>'),
        ("<b>2.9</b> dBV beside 3 dBV", "<b>+2.9</b> dBV beside +3 dBV"),      # (a figure and its unit in neighbouring nodes)
        ("<b>2</b> dBV", "<b>+2</b> dBV"), ('<span title="± 2 dBV">± 2 dBV</span>', '<span title="± 2 dBV">± 2 dBV</span>'),
        ("x&nbsp;4.5&nbsp;dBu", "x&nbsp;+4.5&nbsp;dBu"), ("&#8211;3 dBV", "&#8211;3 dBV"), ("<i>Amp 2 dBV</i> at 2 dBV", "<i>Amp 2 dBV</i> at +2 dBV")]


def test_the_window_signs_the_words_of_markup_never_its_tags_or_a_name():
    if shutil.which("node") is None:
        pytest.fail("node is not installed: the window's formatter cannot be run")
    script = """
const fs = require('fs'), vm = require('vm');
const doc = { addEventListener() {}, querySelector() { return null; }, getElementById() { return null; } };
const win = { addEventListener() {}, document: doc, location: { search: '' }, setTimeout, clearTimeout, localStorage: { getItem() { return null; }, setItem() {} } };
win.window = win;
const ctx = Object.assign({ console }, win, { window: win });
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1] + '/core.js', 'utf8'), ctx);
process.stdout.write(JSON.stringify(JSON.parse(process.argv[2]).map((h) => ctx.window.QA.fig.signedHtml(h, ['Amp 2 dBV']))));
"""
    got = json.loads(subprocess.run(["node", "-e", script, str(JS), json.dumps([h for h, _ in HTML])], capture_output=True, text=True,
                                    timeout=60, check=True).stdout)
    assert got == [w for _, w in HTML]
