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


def _shown(p):
    """The cards a measured run gives, by name, in order: those with a figure and those its line of what wasn't measured
    names (a card its run read no figure for), at most four with a figure on a page only a DAC plays."""
    return [f["name"] for f in sorted(p["figures"], key=lambda f: f["order"]) if f["card"]][:4 if p["measurement"] in PR.DAC_ONLY else None]


def test_the_empty_set_is_the_measured_set_pcm_and_dsd():
    from test_present_dacpages import pres
    measured = {("thd", False): _got(load("dac_thd"))["present"]}
    for name, m, dsd in (("dc_oob", "oob", False), ("dc_lowlevel", "lowlevel", False), ("dc_jtest", "jtest", False),
                         ("dc_nmod", "nmod", False), ("dc_oob_dsd", "oob", True), ("dc_lowlevel_dsd", "lowlevel", True),
                         ("dc_noise", "noise", False), ("dc_imd", "imd", False), ("dc_trend", "trend", False)):
        measured[(m, dsd)] = pres(name)
    three = ["Three-tone IMD", "Second-order IMD", "Third-order IMD", "Triple beat"]
    for (m, dsd), p in measured.items():
        pl = PR.dac_planned(m, dsd=dsd)
        names = [f["name"] for f in pl["figures"]]
        if m == "imd":
            # (the measured run is one made before 0.50.0, whose set had no three tones: a run now adds Three-tone's
            # four cards last, and every card of the set shows)
            assert names[-4:] == three and pl["cardsMost"] == len(names)
            names = names[:-4]
        assert names == _shown(p), (m, dsd)
    # (the PCM comparisons as first written, each against a measured run: Level & distortion's cards by id, Noise &
    # hum's mains line, the views by name)
    assert [f["id"] for f in PR.dac_planned("thd")["figures"]] == ["thdn", "dynamicRange", "enob", "gainMatching", "polarityTwoTone"]
    assert [f["id"] for f in PR.dac_planned("thd")["figures"]] == [f["id"] for f in sorted(measured[("thd", False)]["figures"], key=lambda f: f["order"]) if f["card"]]
    assert [f["name"] for f in PR.dac_planned("noise")["figures"]][3] == "Largest mains line"
    assert [v["name"] for v in PR.dac_planned("thd")["views"]] == ["Spectrum", "Spectral density", "Checks", "Methods", "Clock timing"]
    # Level & distortion's views: those a measured run offers before anything of its own is kept
    assert [v["id"] for v in PR.dac_planned("thd")["views"]] == [v["id"] for v in measured[("thd", False)]["views"] if v["id"] != "kept"]
    # a page a format has no form of, and the stepped sweeps: none (the page's own words stand)
    for m, dsd in (("trend", True), ("nmod", True), ("jtest", True), ("impulse", True), ("tvf", False), ("fr", False), ("dac", False)):
        assert PR.dac_planned(m, dsd=dsd) is None, (m, dsd)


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
    assert set(feet) == {"Not run yet · the DAC check comes first"}, feet          # (the DAC is not checked here)
    assert "Fundamental" not in got["thd"] and "data-tile=" not in got["thd"]           # never the analogue page's tiles
    assert len(re.findall(r"<span class=\"pc-name\">", got["noise"])) == 4
    assert re.findall(r'role="tab"[^>]*>([^<]*)</button>', got["views"]) == ["Spectrum", "Spectral density", "Checks", "Methods", "Clock timing"]
    assert got["views"].count(" disabled ") == 5 and "data-act" not in got["views"]      # (nothing to show before a run)
    # as the window keeps it once fetched: the results none, the planned cards apart (main.js syncResults)
    kept = html.unescape(window_js(tmp, "QA.S.results.thd = null; QA.S.server.current.thd = null; QA.S.planned = { thd: { key: QA.resultsKey(QA.S.server, 'thd'), planned: %s } };"
                                   " var a = QA.tiles('thd'); QA.S.planned.thd.key = 'another format'; return a + '|STALE|' + QA.tiles('thd');"
                                   % json.dumps(thd["planned"]), ctl.state(), c.schema()))
    fresh, stale = kept.split("|STALE|")
    assert re.findall(r'<span class="pc-name">([^<]*)</span>', fresh) == names and 'class="pc planned"' not in stale
    # the same project with the analyzer's outputs as the source: the analogue page, with no DAC view. In Stacked columns
    # Level & distortion has its tiles as before; in the ledger it has its own cards, empty
    c.set(dac={"source": "Analyzer outputs"})
    got = html.unescape(window_js(tmp, DRAW % (json.dumps(ctl.results("thd")), json.dumps(ctl.results("noise"))), ctl.state(), c.schema()))
    assert 'class="pc planned"' not in got["thd"] and "data-tile=" in got["thd"] and 'class="pc planned"' not in got["noise"] and got["views"] == ""
    c.set_prefs(resultLayout="ledger")
    got = html.unescape(window_js(tmp, DRAW % (json.dumps(ctl.results("thd")), json.dumps(ctl.results("noise"))), ctl.state(), c.schema()))
    names = [re.sub(r"<[^>]+>", "", x) for x in re.findall(r'<span class="pc-name">(.*?)</span></span>', got["thd"])]
    assert "THD+N" in names and "Polarity" in names and "ENOB" not in names and 'class="pc planned"' not in got["noise"] and got["views"] == ""


def test_the_planned_cards_are_fetched_again_when_the_dac_capture_changes(app):
    c, ctl, tmp = app
    c.set(dac={"source": "Test files", "player": "This computer"})
    keys = window_js(tmp, "var st = QA.S.server; st.current.noise = null; var a = QA.resultsKey(st, 'noise');"
                          " st.settings.dac.capture = st.settings.dac.capture === 96000 ? 192000 : 96000; return [a, QA.resultsKey(st, 'noise')];",
                     ctl.state(), c.schema())
    assert keys[0] != keys[1]                     # (its band's words follow the capture: the empty cards asked again)
