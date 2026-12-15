"""0.11.0's closing patch: each item a test that fails without its fix."""
from __future__ import annotations

import copy
import json
import math
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import present as PR  # noqa: E402
from app import present_sweeps as SW  # noqa: E402
from test_open_and_analyse import saved  # noqa: E402,F401
from test_present_sweeps import rec  # noqa: E402
from test_sweeps_fix2 import _slow, _start  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "app" / "ui" / "js"


def _node(body: str):
    """present.js loaded into node with a stand-in QA, `body` run against it: its JSON."""
    if not shutil.which("node"):
        pytest.skip("node is needed to run the window's words")
    src = ("globalThis.window = globalThis; globalThis.QA = {S: {results: {}, ui: {}, server: {}}, settings: () => ({}), on: () => {},"
           " infoBtn: () => '', topicHover: () => '', keepUnits: (x) => x};\n" + (JS / "present.js").read_text(encoding="utf-8")
           + "\nconsole.log(JSON.stringify((function () {" + body + "})()));")
    p = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


# 1 -------------------------------------------------------------------------------------------------------------------------
def test_a_setting_put_back_during_an_analysis_still_moves_the_page(saved, monkeypatch):
    c, ids = saved
    rid = ids["dc_tvf"]
    c.open_run(rid)
    own = c.session.run_record(rid)["settings"]["dac"]["bandEdge"]
    monkeypatch.setattr(c.session, "raw", lambda r: object())
    c.patch_settings({"dac": {"bandEdge": float(own) - 1000.0}})
    gate = threading.Event()
    _slow(c, monkeypatch, gate, out="stale")
    t, box = _start(c)
    c.patch_settings({"dac": {"bandEdge": own}})        # the run's own value again, while it is at work
    gate.set()
    t.join(5)
    assert (c.results("tvf")["results"] or {}).get("summary") != "stale"


# 2 -------------------------------------------------------------------------------------------------------------------------
def test_a_run_that_kept_no_results_stays_on_show_and_offers_analyse_again(saved, monkeypatch):
    from app import engine as E
    c, ids = saved
    rid = ids["dc_tvf"]
    real = c.session.run_record
    monkeypatch.setattr(c.session, "run_record", lambda r: dict(real(r), results=None) if r == rid else real(r))

    def refuse(*a, **k):
        raise AssertionError("analysed under the lock")
    monkeypatch.setitem(E.ANALYSE, "tvf", refuse)
    got = c.open_run(rid)
    assert got["runId"] == rid and got.get("noResults") is True and got["analysis"] == "as measured", got
    pages = (JS / "pages.js").read_text(encoding="utf-8")
    assert "kept no results" in pages and "noResults" in pages


# 3 -------------------------------------------------------------------------------------------------------------------------
def test_a_limit_s_channel_is_a_direction_only_on_a_crosstalk_reading():
    from app import limits as LM
    assert LM.channel_words("xtalk", "L", True, "THD+N at full level") == "Left"
    assert LM.channel_words("xtalk", "L", True, "Crosstalk from the other channel") == "R→L (heard on L)"
    # (the editor shows a rule's channel by the row it reads today, a rule kept under an earlier name mapped first, so a
    # crosstalk rule kept as "At the tone (1 kHz)" or named now "Selective crosstalk (1 kHz)" offers directions alike)
    pages = (JS / "pages.js").read_text(encoding="utf-8")
    # (0.31.0: a rule with a place takes its row's name, any other today's name of its reading, as before)
    assert ": QA.termReading(page, rule.reading, names.length ? names : null);" in pages and "const rn = placed ?" in pages
    assert "optsOf(rn)" in pages
    assert all(w in pages for w in ("At the tone", "Selective crosstalk", "In a third octave", "⅓-octave crosstalk"))


# 4 -------------------------------------------------------------------------------------------------------------------------
def test_side_by_side_keeps_main_s_name_and_shows_the_direction_beside_it():
    from app import compare as CP
    r = copy.deepcopy(rec("dx_xtalk"))
    t = CP.table("xtalk", [dict(r, id="r0001"), dict(copy.deepcopy(r), id="r0002")])
    xt = [row for row in t["rows"] if row["reading"].startswith("Crosstalk")]
    assert xt and all("R→L" not in row["reading"] for row in xt) and all("R→L" in row.get("shown", "") for row in xt)
    assert all("R→L" not in line for line in CP.to_csv(t).splitlines())


# 5 -------------------------------------------------------------------------------------------------------------------------
def test_the_plain_words_take_only_the_clause_numbers_the_program_writes():
    # (since 0.17.1 a number in brackets alone is taken out only where earlier releases wrote it as a section, from the
    # list present.STORED_SECTIONS: a version alone in brackets, or a number no release wrote, stays)
    got = _node("return ['Take (1.2.3.wav)', 'built by version 0.11.0', 'at 1.25 kHz (6.4.4)', '(5.5.3: or in words for it)',"
                " '6.3.7 allows 500 Hz at most', 'saved by (1.0.0)', 'at 1.25 kHz (2.5.1)'].map(QA.present.plain);")
    assert got[0] == "Take (1.2.3.wav)" and got[1] == "built by version 0.11.0", got
    assert got[2] == "at 1.25 kHz" and got[3] == "(or in words for it)" and got[4].startswith("the standard allows"), got
    assert got[5] == "saved by (1.0.0)" and got[6] == "at 1.25 kHz (2.5.1)", got


# 6 -------------------------------------------------------------------------------------------------------------------------
def test_a_lost_crosstalk_step_breaks_the_picture_s_line_and_the_window_keeps_every_array_in_step():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from app import dacviews as DV
    r = copy.deepcopy(rec("dx_xtalk"))
    ss = r["results"]["graph"]["views"]["crosstalk"]["series"]
    ss[0].update(x=[100.0, 1000.0, 10000.0], y=[-90.0, -91.0, -92.0])
    ss[1].update(x=[100.0, 10000.0], y=[-80.0, -82.0])        # one direction lost 1 kHz
    fig, ax = plt.subplots()
    try:
        DV.draw(ax, r["results"], "crosstalk")
        ys = [list(ln.get_ydata()) for ln in ax.get_lines() if not ln.get_label().startswith("_") and len(ln.get_ydata()) == 3]
    finally:
        plt.close(fig)
    assert any(math.isnan(y[1]) for y in ys), ys
    graph = (JS / "graph.js").read_text(encoding="utf-8")
    assert "inStep(" in graph


# 7 -------------------------------------------------------------------------------------------------------------------------
def test_a_margin_over_a_bound_of_the_analyzer_s_rounds_down():
    st, why = SW._standing_own({"value": -120.0, "bound": True, "margin": 9.6})
    assert "at least 9.5 dB" in why, why


# 8 -------------------------------------------------------------------------------------------------------------------------
def test_the_documented_gain_key_sorts_an_outside_source_s_response_column():
    t = {"head": ["Frequency", "L", "R", "L", "R", "Note"], "top": [["", 1], ["THD+N", 2], ["Response", 2], ["", 1]], "numeric": [1, 2, 3, 4]}
    got = _node("QA.S.results.tvf = {present: {v: QA.present.V || 2, measurement: 'tvf', steps: " + json.dumps(t) + "}};"
                " var p = QA.S.results.tvf.present; if (QA.present.of('tvf') === null) p.v = (function () { for (var v = 1; v < 9; v++) { p.v = v; if (QA.present.of('tvf')) return v; } })();"
                " return QA.present.stepColumn('tvf', 'Lgain');")
    assert got == 3, got


# 9 -------------------------------------------------------------------------------------------------------------------------
def test_a_crosstalk_sweep_limited_at_every_step_keeps_its_loopback_notice():
    p = {"steps": {"head": ["Frequency", "Crosstalk", "Analyzer's loopback", "Margin over loopback", "Note"], "flags": [[], []],
                   "said": ["1 kHz", "2 kHz"], "allRows": ["limited by the analyzer, both ways"]}}
    assert SW._own_notice(p), "no notice"


# 10 ------------------------------------------------------------------------------------------------------------------------
def test_tries_are_said_once_only_as_they_were():
    t = {"allRows": []}
    SW._tries_once(t, [{"tries": 2}, {"tries": 4}])
    assert t["allRows"] and "2 times" not in t["allRows"][0].replace("2 to 4 times", "") and "more than once" in t["allRows"][0], t
    t = {"allRows": []}
    SW._tries_once(t, [{"tries": 2}, {"tries": 2}])
    assert t["allRows"] == ["read 2 times"]


# 11 ------------------------------------------------------------------------------------------------------------------------
def test_the_beyond_reach_words_are_true_at_every_step_they_name():
    from dac import names as NM
    why = NM.REASONS["beyond-reach"]["why"]
    assert "read without it" not in why and "leave it out" in why, why
