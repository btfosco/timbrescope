"""The window's word passes in the program (app.shown) and in the window (app/ui/js/present.js: P.public, P.plain,
P.named): every string of the presentations of a converter's and an analogue project's runs (the words fixtures, every
page), and a table of cases that holds each rule, through both, each giving the same words. The window's side is run in
node with the browser's globals stubbed; where node is missing the comparison FAILS (it is never passed over)."""
from __future__ import annotations

import gzip
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import present as PR
from app import shown as SH

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "tests" / "fixtures" / "present"
# (a person's own words, a stimulus code, each kind of rule: the cases with their pages, the run's stimuli given)
CASES = [("thd", "THD+N (by the method of AES17 6.3.1), at 0 dB re L1"), ("thd", "Spectrum to 24 kHz, −1 dB re L1 (−1 dBFS), L"),
         ("dac", "Maximum input level (L1): 0 dBFS; L2 at L1 2 V"), ("thd", "K2 two ranges (t1) cannot tell: L: no harmonic stood"),
         ("thd", "In this run, confirmed: level; failed: continuity."), ("thd", "Continuity failed: Continuity: left: a splice"),
         ("thd", "the pilots can't tell, 20-30k, -3 dB"), ("thd", "read on t1 and t60, the record of t20 at lvl:-20"),
         ("noise", "1, 2, 3, 4, 5 and the floor"), ("thd", "relative to an unverified input"),
         # (a no-break space before a figure, digits that are not ASCII, nothing at all; JavaScript's \s takes the first,
         # its \d and \b neither of the others)
         ("thd", "THD+N at\u00a0−1 dB re L1 (AES17 6.3.1)"), ("thd", "AES17 6.3.\u0661 and \u0663 tones (6.3.1)"),
         ("thd", "K\u0662 two ranges cannot tell, read on t\u0661"), ("thd", ""), ("dac", "clause\u00a06.3.1 and t1"),
         # (a person's own words with a code-like and a clause-like word in them, more than one of them: kept as written)
         ("thd", "The device My DAC K2 (6.3.1) t1 on Bench 2 at 0 dB re L1; K2 two ranges cannot tell",
          ["My DAC K2 (6.3.1) t1", "Bench 2"]),
         ("dac", "Run Level (L1) at t60 and Run Level (L1) again, In this run, confirmed: level.", ["Run Level (L1)", "at t60"]),
         # (a person's words that hold a "keep" word an earlier version stored: never put in today's, 0.38.0)
         ("thd", "Reading at Nothing was kept.: the readings so far are kept", ["Nothing was kept."])]


def _strings(p, out):
    if isinstance(p, str):
        if p.strip():
            out.add(p)
    elif isinstance(p, dict):
        for v in p.values():
            _strings(v, out)
    elif isinstance(p, list):
        for v in p:
            _strings(v, out)


def _cases():
    out = []
    for f in sorted(HERE.glob("words_w[ac]_*.json.gz")):
        r = json.load(gzip.open(f, "rt", encoding="utf-8"))
        got = {k: r.get(k) for k in ("results", "verdict", "settings", "appVersion", "name", "note")}
        pres = PR.present(r["meas"], got)
        if not pres:
            continue
        strs: set = set()
        _strings(pres, strs)
        out.append({"page": r["meas"], "pres": pres, "strs": sorted(strs)})
    dac = next(c["pres"] for c in out if c["page"] == "thd" and c["pres"].get("source") == "dac")
    for page, s, *typed in CASES:                      # (the converter's Level & distortion run's stimuli name the codes)
        out.append({"page": page, "pres": dict(dac, measurement=page), "strs": [s], "typed": typed[0] if typed else []})
    return out


def _window(cases):
    if shutil.which("node") is None:
        pytest.fail("node is not installed: the window's word passes cannot be compared with the program's")
    js = (ROOT / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    src = ("globalThis.window = globalThis; globalThis.QA = {S: {results: {}, ui: {}, server: {current: {}, runs: []}}, settings: () => ({}),"
           " on: () => {}, infoBtn: () => '', topicHover: () => '', keepUnits: (x) => x, esc: (x) => x};\n" + js + """
const fs = require('fs'); const cases = JSON.parse(fs.readFileSync(0, 'utf8')); const out = [];
for (const c of cases) { QA.S.results = {}; QA.S.results[c.page] = {present: c.pres, runId: 'r1'}; QA.S.server = {current: {[c.page]: 'r1'}, runs: (c.typed || []).map((n) => ({name: n}))};
  out.push(c.strs.map((s) => [QA.present.public(s), QA.present.plain(s), QA.present.named(c.page, s), QA.present.named(c.page, QA.present.plain(QA.present.public(s)))])); }
process.stdout.write(JSON.stringify(out));""")
    for c in cases:                                    # (the window draws a presentation only for its own page)
        c["pres"] = dict(c["pres"], measurement=c["page"], v=PR.V)
    p = subprocess.run(["node", "-e", src], input=json.dumps(cases), capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout)


def test_the_program_says_every_string_as_the_window_says_it():
    cases = _cases()
    got = _window(cases)
    n, changed, differ = 0, 0, []
    for c, rows in zip(cases, got):
        w = SH.Words(c["page"], c["pres"], c.get("typed") or ())
        for s, js in zip(c["strs"], rows):
            mine = [w.public(s), w.plain(s), w.named(s), w.shown(s)]
            n += 1
            changed += js[3] != s
            differ += [(c["page"], k, s, a, b) for k, (a, b) in enumerate(zip(mine, js)) if a != b]
    assert n > 5000 and changed > 500, (n, changed)             # (the passes change many of them: the test reads them)
    assert differ == [], differ[:5]


def test_each_rule_of_the_table_says_what_it_should():
    dac = next(c for c in _cases() if c["page"] == "thd" and c["pres"].get("source") == "dac")["pres"]
    w = SH.Words("thd", dac)
    assert w.shown("THD+N (by the method of AES17 6.3.1), at 0 dB re L1") == "THD+N (by the method of AES17), at the maximum input level"
    assert w.shown("K2 two ranges (t1) cannot tell: L: no harmonic stood") == "two ranges (−1 dBFS) inconclusive: L: no harmonic stood"
    assert w.plain("K2 two ranges (t1) cannot tell: L: x").startswith("Same harmonics on two input ranges (t1) cannot tell")
    assert w.plain("In this run, confirmed: level; failed: continuity.") == "In this run, confirmed: Output level vs maker and past runs; failed: Stream continuity."
    assert w.named("read on t1 and t60") == "read on −1 dBFS and −60 dBFS"
    assert SH.Words("dac", dac).named("Maximum input level (L1): 0 dBFS") == "Maximum input level: 0 dBFS"
    # a person's own words are never changed
    w2 = SH.Words("thd", dac, ["My DAC (L1) at t1"])
    assert w2.shown("The device My DAC (L1) at t1, at 0 dB re L1") == "The device My DAC (L1) at t1, at the maximum input level"
