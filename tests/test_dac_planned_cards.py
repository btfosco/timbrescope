"""A DAC page shows the DAC's own cards before its first run (the owner and two outside engineers, 19 December 2026):
on a project whose signal source is a DAC, a page with no run yet shows the cards and graph views a DAC run of that
page gives, empty, in the page's words for "not run yet", taken from the lists the DAC presentation takes its cards
from, so the empty set and the measured set cannot differ. An analogue project's pages are untouched."""
import html
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dac_window import window_js, app     # noqa: E402,F401  (app: the fixture)
from test_present_page import _got, load        # noqa: E402

from app import present as PR                   # noqa: E402
from app import present_pages as PP             # noqa: E402


def test_the_empty_set_is_the_measured_set():
    pl = PR.dac_planned("thd")
    measured = [(f["id"], f["name"]) for f in sorted(_got(load("dac_thd"))["present"]["figures"], key=lambda f: f["order"]) if f["card"]]
    assert [(f["id"], f["name"]) for f in pl["figures"]] == measured
    assert [f["id"] for f in pl["figures"]] == ["thdn", "dynamicRange", "enob", "gainMatching", "polarityTwoTone"]
    assert [v["name"] for v in pl["views"]] == ["Spectrum", "Spectral density", "Checks", "Methods", "Clock timing"]
    for m in ("noise", "imd", "trend", "nmod", "oob", "lowlevel", "jtest"):
        pl = PR.dac_planned(m)
        assert [f["id"] for f in pl["figures"]] == [k for k, card in PP.DAC_FIGS[m] if card], m
        assert [f["name"] for f in pl["figures"]] == [PP.dac_name(k) for k, card in PP.DAC_FIGS[m] if card], m
    assert [f["name"] for f in PR.dac_planned("noise")["figures"]][3] == "Largest mains line"
    assert [f["id"] for f in PR.dac_planned("oob", dsd=True)["figures"]] == [k for k, card in PP.DAC_FIGS["oob/dsd"] if card]
    for m in ("tvf", "fr", "wave", "dac"):
        assert PR.dac_planned(m) is None, m


DRAW = """QA.S.results.thd = %s; QA.S.results.noise = %s; QA.S.server.current.thd = null; QA.S.server.current.noise = null;
  return { thd: QA.tiles('thd'), noise: QA.tiles('noise'), views: QA.present.plannedViewSeg('thd') };"""


def test_a_dac_project_s_page_shows_the_dac_cards_empty_before_its_first_run_and_an_analogue_one_is_untouched(app):
    import json
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "player": "This computer"})
    thd, noise = ctl.results("thd"), ctl.results("noise")
    assert thd["runId"] is None and thd["planned"]["figures"][0]["id"] == "thdn"
    got = html.unescape(window_js(tmp, DRAW % (json.dumps(thd), json.dumps(noise)), ctl.state(), c.schema()))
    names = re.findall(r'<span class="pc-name">([^<]*)</span>', got["thd"])
    assert names == ["THD+N", "Dynamic range", "ENOB", "Gain matching", "Polarity"], names
    assert got["thd"].count('class="pc planned"') == 5 and got["thd"].count(">—<") == 5
    feet = re.findall(r'<div class="pc-foot"><span class="muted">([^<]*)</span>', got["thd"])
    assert set(feet) in ({"Not run yet"}, {"Not run yet · the DAC check comes first"}), feet
    assert "Fundamental" not in got["thd"] and "data-tile=" not in got["thd"]           # never the analogue page's tiles
    assert re.findall(r'<span class="pc-name">([^<]*)</span>', got["noise"]) == [PP.dac_name(k) for k, card in PP.DAC_FIGS["noise"] if card]
    assert re.findall(r'role="tab"[^>]*>([^<]*)</button>', got["views"]) == ["Spectrum", "Spectral density", "Checks", "Methods", "Clock timing"]
    # as the window keeps it once fetched: the results none, the planned cards apart (main.js syncResults)
    kept = html.unescape(window_js(tmp, "QA.S.results.thd = null; QA.S.planned = { thd: %s }; QA.S.server.current.thd = null; return QA.tiles('thd');"
                                   % json.dumps(thd["planned"]), ctl.state(), c.schema()))
    assert re.findall(r'<span class="pc-name">([^<]*)</span>', kept) == names
    # the same project with the analyzer's outputs as the source: the analogue page, as before
    c.set(dac={"source": "Analyzer outputs"})
    got = html.unescape(window_js(tmp, DRAW % (json.dumps(ctl.results("thd")), json.dumps(ctl.results("noise"))), ctl.state(), c.schema()))
    assert 'class="pc planned"' not in got["thd"] and 'class="pc planned"' not in got["noise"] and got["views"] == ""
