"""Level & distortion drawn from its run's presentation, as the window draws it: every card's figure, bound and
standing the presentation's (so the run's own), at most eight, each naming its stimulus, the percentage beside a ratio,
nothing cut off; every reading in one table; the checks once, one verdict line. A DAC run's spectrum one tone per
graph through the one spectrum painter, drawn from its raw capture, its fitted tones as stems only when asked; with the
raw capture gone, what the run kept under its true name. The plotted points are the 0.4.0 page's for the same run."""
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from present_claims import FIXTURES, load  # noqa: E402
from test_dac_window_pages import QUICK_DAC, app, dac_checked, run_through, window  # noqa: E402,F401

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="the window's scripts run in JavaScriptCore (macOS)")

CARDS = r"""
function __cards(page) {
  var html = QA.tiles(page), body = __lay(html);
  var cards = __select(body, '#tiles .pc').map(function (t) {
    return { fig: t.getAttribute('data-fig'), head: (t.querySelector('.tile-head span') || {}).textContent || '',
             stim: (t.querySelector('.pc-stim') || {}).textContent || '',
             vals: t.querySelectorAll('.tval').map(function (x) { return x.textContent; }),
             subs: t.querySelectorAll('.tsub').map(function (x) { return x.textContent; }),
             stands: t.querySelectorAll('.stand').map(function (x) { return x.textContent; }),
             chip: (t.querySelector('.fv') || {}).textContent || '' };
  });
  return { cards: cards, bad: QA.unreadable(), text: html };
}
"""


def _got(rec, display=None):
    from app import headline as HL
    from app import present as PR
    got = {"measurement": "thd", "runId": rec.get("id") or "r0001", "results": rec["results"], "verdict": rec.get("verdict"),
           "own": rec.get("own"), "headline": HL.headline("thd", rec["results"], rec.get("own")), "analysis": "as measured"}
    if display:
        got["display"] = display
    got["present"] = PR.present("thd", got, "as measured")
    return got


def _drawn(tmp_path, got, js, ui=None, patch=None):
    from app.client import Client
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    import tempfile
    tmp_path = Path(tempfile.mkdtemp(dir=tmp_path))
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        cl = Client(api_file=tmp_path / "api.json")
        ctl.new_project("Page", {"dut": "none"})
        if got["results"].get("generic"):
            ctl.patch_settings({"dac": {"source": "Audio device"}})
        if patch:
            ctl.patch_settings(patch)
        return window(tmp_path, CARDS + "QA.S.results.thd = " + json.dumps(got) + "; QA.S.server.view.page = 'thd';" + js,
                      ctl.state(), cl.schema(), ui)
    finally:
        ctl.shutdown()
        srv.stop()


@pytest.mark.parametrize("name", FIXTURES)
def test_every_card_is_its_tile_named_by_its_stimulus_with_each_channel_s_standing(tmp_path, name):
    got = _got(load(name))
    p = got["present"]
    ans = _drawn(tmp_path, got, " return __cards('thd');")
    cards = ans["cards"]
    assert ans["bad"] == [], ans["bad"]                                       # nothing cut off or out of its card
    none = [x["id"] for x in p["missing"]]                                   # said in one line, not a card each
    want = [f for f in sorted(p["figures"], key=lambda f: f["order"]) if f["card"] and f["id"] not in none][:8]
    assert [c["fig"] for c in cards] == [f["id"] for f in want] and len(cards) <= 8
    names = {s["id"]: s["name"] for s in p["stimuli"]}
    for c, f in zip(cards, want):
        if f.get("stimulus") is not None:                                    # the stimulus it was read at, by its level
            assert c["stim"] == "· " + names[f["stimulus"]], (f["id"], c["stim"])
        else:
            assert name.startswith("dac_thd_old") and c["stim"] == "", (name, f["id"])   # an older record that can't say
        # each channel's standing apart: one chip where they agree, a chip each where they differ
        words = {x["standing"] for x in f["per"].values()}
        if len(words) > 1:
            assert len(c["stands"]) == len([1 for x in f["per"].values() if x["standing"]]), (f["id"], c["stands"])
            assert all(":" in st for st in c["stands"]), c["stands"]


def test_a_card_never_says_verified_for_both_channels_when_one_is_limited():
    from app import present as PR
    per = {"L": PR.cell(-120.0, "−120", "dB", standing="verified"), "R": PR.cell(-118.0, "−118", "dB", standing="limited by the analyzer")}
    f = {"id": "thdn", "per": PR._merge(per)}
    assert set(f["per"]) == {"L", "R"}


def test_the_checks_line_says_a_failed_limit_and_the_chip_sits_on_the_figure_graded(tmp_path):
    got = _got(load("analogue_thd_failed"))
    ans = _drawn(tmp_path, got, " return __cards('thd');", patch={"limits": {"on": True}})
    assert "limit failed: THD+N" in ans["text"]
    chipped = [c for c in ans["cards"] if c["chip"]]
    assert chipped and all(c["fig"] == "thdn" for c in chipped) and "FAIL" in chipped[0]["chip"]


def test_every_reading_and_check_opens_in_one_table_without_a_code(tmp_path):
    from test_present_claims import said_wrongly as wrong
    got = _got(load("dac_thd"))
    n = len(got["present"]["figures"])
    ans = _drawn(tmp_path, got, " QA.S.ui.presentDetail = { thd: { run: QA.S.results.thd.runId, fig: '*' } }; QA.S.ui.presentChecks = { thd: true };"
                 " return { html: QA.tiles('thd'), bad: QA.unreadable() };")
    text = re.sub(r"<[^>]*>", " ", ans["html"])
    assert "Every reading of the run" in text and "Fewer readings" in text
    checks = re.sub(r"<[^>]*>", " ", ans["html"][ans["html"].index('<section class="checks'):])
    assert checks.count("Continuity") == 1                                   # a path check listed once in the checks
    assert not wrong(text) and ans["bad"] == []


def test_the_dac_spectrum_is_one_tone_drawn_by_the_one_painter_and_the_fitted_tones_only_when_asked(tmp_path):
    rec = load("dac_thd")
    # one tone drawn from a capture, as app.dacdisplay gives it (its shape is the analogue spectrum's)
    sp = {"fmin": 10.0, "fmax": 24000.0, "cols": 4, "lin": False, "binHz": 1.0, "unit": "dBFS", "toneHz": 997.0,
          "window": "Hann", "points": 131072, "averages": 1, "display": True}
    for c in "LR":
        sp[c + "mx"], sp[c + "mn"], sp[c + "av"] = [-1500, -10, -1500, -1500], [-1600, -20, -1600, -1600], [-1550, -15, -1550, -1550]
    got = _got(rec, {"spectrum": {"t1": sp, "t60": dict(sp, Lmx=[-1500, -600, -1500, -1500])}})
    js = (" QA.graph.render('thd'); var a = QA.graph.model(), ha = document.getElementById('graphHead').innerHTML;"
          " QA.S.ui.presentFitted = { thd: true }; QA.graph.invalidate(); QA.graph.render('thd'); var b = QA.graph.model();"
          " QA.present.pickStim('thd', 't60'); QA.graph.invalidate(); QA.graph.render('thd'); var c = QA.graph.model();"
          " return { a: [a.kind, a.yUnit, a.title, a.series.length, a.hint, a.markers.length], b: b.series.length, c: c.hint, head: ha, key: QA.zoomDataKey('thd') };")
    ans = _drawn(tmp_path, got, js)
    kind, unit, title, n, hint, marks = ans["a"]
    assert (kind, unit, title) == ("spectrum", "dBFS", "Spectrum") and "−1 dBFS" in hint and "raw capture" in hint
    assert ans["b"] > n                                                        # the fitted tones, as stems, when asked
    assert ans["c"].startswith("−60 dBFS")                                    # another tone: its own picture
    assert 'data-act="present-stim"' in ans["head"] and "Fitted tones" in ans["head"]
    assert "spectrum-near" not in ans["head"] and "spectrum-log" not in ans["head"]


def test_a_dac_run_without_its_raw_capture_draws_the_kept_points_of_0_4_0_s_page_under_their_name(tmp_path):
    rec = load("dac_thd")
    got = _got(rec)
    # the 0.4.0 page: the run's spectrum view, every series; the new page: that tone's series of it, the same points
    # (on a log frequency axis, the page's default, what was kept for the log view; else the linear one's)
    js = (" var log = QA.settings().thd.fscale !== 'Linear', old = QA.graph.dacModel('thd', QA.S.results.thd.results, log ? 'spectrum-log' : 'spectrum');"
          " QA.graph.render('thd'); var now = QA.graph.model();"
          " return { old: old.series.map(function (s) { return s.pts; }), now: now.series.map(function (s) { return s.pts; }),"
          " hint: now.hint, keys: QA.S.results.thd.results.graph.views.spectrum.series.map(function (s) { return s.key; }) };")
    ans = _drawn(tmp_path, got, js)
    assert "remainder floor and fitted lines" in ans["hint"] and "−1 dBFS" in ans["hint"]
    # every floor plotted is one 0.4.0 plotted, point for point (a stem's foot is the axis', which the tone sets)
    floors = [pts for pts in ans["now"] if len(pts) > 10]
    assert floors and all(pts in ans["old"] for pts in floors)
    kept = [k for k in ans["keys"] if ":t1:" in k]
    assert len(ans["now"]) >= len(kept)


def test_the_analogue_spectrum_plots_the_points_0_4_0_s_page_plotted(tmp_path):
    rec = load("analogue_thd")
    got = _got(rec)
    old = dict(got)
    old.pop("present")
    js = (" QA.graph.render('thd'); var now = QA.graph.model(); var a = JSON.stringify(now.series.map(function (s) { return [s.type, s.c, s.pts || null, s.g ? [s.g.Lmx, s.g.Rmx] : null]; }));"
          " QA.S.results.thd = " + json.dumps(old) + "; QA.graph.invalidate(); QA.graph.render('thd'); var was = QA.graph.model();"
          " var b = JSON.stringify(was.series.map(function (s) { return [s.type, s.c, s.pts || null, s.g ? [s.g.Lmx, s.g.Rmx] : null]; }));"
          " return { same: a === b, n: now.series.length, kind: now.kind };")
    ans = _drawn(tmp_path, got, js)
    assert ans["same"] and ans["n"] >= 2 and ans["kind"] == "spectrum"


def test_the_run_line_says_how_the_run_is_shown_and_offers_the_other(tmp_path):
    got = _got(load("analogue_thd"))
    a = _drawn(tmp_path, got, " return QA.tiles('thd');")
    assert "As measured" in a and 'data-v="analysed again"' in a and "Analyse again now" in a
    got["present"]["mode"]["analysis"] = "analysed again"
    b = _drawn(tmp_path, got, " return QA.tiles('thd');")
    assert "Analysed again under today’s settings" in b and "Show as measured" in b


# -- a card's detail: its tile, or its rows of the record, never a rendering of its own ------------------------------

DETAIL = r"""
function __detail(page, fig) {
  QA.S.ui.presentDetail = { thd: { run: QA.S.results.thd.runId, fig: fig } };
  var html = QA.tiles(page), body = __lay(html);
  var rows = function (t) { return t ? t.querySelectorAll('.trow').map(function (r) { return r.textContent; }) : null; };
  var sec = __select(body, '#tiles section.detail')[0];
  return { card: rows(__select(body, '#tiles .pc[data-fig="' + fig + '"] .tile')[0]), detail: rows(sec ? sec.querySelector('.tile') : null),
           text: sec ? sec.textContent : '', cells: sec ? sec.querySelectorAll('td').map(function (x) { return x.textContent; }) : [] };
}
"""


@pytest.mark.parametrize("name,fig", [("analogue_thd_clipped", "gain"), ("analogue_thd_left", "thd"), ("analogue_thd_left", "thdn"),
                                      ("analogue_thd", "match")])
def test_an_analogue_card_s_detail_is_its_tile_with_its_unit_phase_and_reasons(tmp_path, name, fig):
    got = _got(load(name))
    ans = _drawn(tmp_path, got, DETAIL + " return __detail('thd', '" + fig + "');")
    assert ans["card"] and ans["detail"] == ans["card"], (ans["card"], ans["detail"])
    assert "both below the noise" not in ans["text"] and "Harmonics counted" not in ans["text"]


def test_a_dac_card_s_detail_is_its_rows_of_the_record_with_the_producer_s_notes(tmp_path):
    got = _got(load("dac_thd"))
    p = got["present"]
    ans = _drawn(tmp_path, got, DETAIL + " return __detail('thd', 'gainMatching');")
    assert "the greater level less the lesser" in ans["text"] and "the left channel the louder" in ans["text"]
    rows = [c for sec in p["record"] for r in sec["rows"] if str(r[0]).startswith("Gain matching") for c in r[1:2]]
    assert rows and all(c in ans["cells"] for c in rows), (rows, ans["cells"])


def test_hide_checks_hides_them_even_when_one_matters(tmp_path):
    got = _got(load("dac_thd"))
    assert any(k["material"] for k in got["present"]["checks"])
    ans = _drawn(tmp_path, got, " var a = QA.tiles('thd'); QA.S.ui.presentChecks = { thd: false }; var b = QA.tiles('thd');"
                 " return { a: a.indexOf('ck-grid') >= 0 && a.indexOf('Hide checks') >= 0, b: b.indexOf('ck-grid') < 0 && b.indexOf('Show checks') >= 0 };")
    assert ans["a"] and ans["b"]


# -- every tile main's page drew, said as main said it ------------------------------------------------------------------

TILES = r"""
function __allTiles(page) {
  QA.S.ui.presentDetail = { thd: { run: QA.S.results.thd.runId, fig: '*' } };
  var html = QA.tiles(page), body = __lay(html);
  var read = function (t) {
    var head = t.querySelector('.tile-head span');
    return { key: t.getAttribute('data-tile'), head: head ? head.textContent : '',
             rows: t.querySelectorAll('.trow').map(function (r) { return { ch: (r.querySelector('.ch') || {}).textContent || '', val: (r.querySelector('.tval') || {}).textContent || '',
               unit: (r.querySelector('.tunit') || {}).textContent || '', sub: (r.querySelector('.tsub') || {}).textContent || '' }; }),
             foot: (t.querySelector('.tfoot') || {}).textContent || '' };
  };
  return { tiles: __select(body, '#tiles .tile').map(read), text: html, checks: (QA.S.results.thd.present.checks || []).map(function (k) { return [k.family, k.verdict]; }) };
}
"""

# what this page says otherwise than main's did, on purpose: the standing against the analyzer's own is each channel's
# (main's took one flag from the smaller margin for both rows)
CHANGED_TILES = {"baseline"}


def _main_said(name):
    from app import present as PR
    p = _got(load(name))["present"]
    named = {s["id"]: s["name"] for s in p["stimuli"]} if p["source"] == "dac" else {}
    said = lambda t: PR._by_name(PR.public(t), named)          # noqa: E731
    tiles = json.loads((Path(__file__).resolve().parent / "fixtures" / "present" / f"main_tiles_{name}.json").read_text(encoding="utf-8"))
    return [dict(t, head=said(t["head"]), foot=said(t["foot"]), rows=[{k: said(v) for k, v in r.items()} for r in t["rows"]]) for t in tiles]


@pytest.mark.parametrize("name", FIXTURES)
def test_every_figure_main_s_page_showed_is_said_as_main_said_it(tmp_path, name):
    got = _got(load(name))
    ans = _drawn(tmp_path, got, TILES + " return __allTiles('thd');")
    mine = {}
    for t in ans["tiles"]:
        mine.setdefault(t["key"], []).append(t)
    for t in _main_said(name):
        if t["key"] in CHANGED_TILES:
            continue
        if t["key"].startswith("dac_path_words"):           # a path check: its word in the checks, never dropped
            fam = t["head"].lower()
            assert any(k[1] == t["rows"][0]["val"] for k in ans["checks"]), (name, t["head"], ans["checks"])
            continue
        here = mine.get(t["key"]) or []
        if not here and all(r["val"] == "—" for r in t["rows"]):     # nothing read: said in the line of what wasn't
            text = re.sub(r"<[^>]+>", " ", ans["text"]).replace("&amp;", "&")
            assert "Not measured in this run" in text and all(r["sub"] in text for r in t["rows"]), (name, t)
            continue
        assert here, (name, t["key"], "not on the page")
        same = [x for x in here if x["rows"] == t["rows"] and x["foot"] == t["foot"] and x["head"].startswith(t["head"])]
        assert same, (name, t["key"], t, here[0])


# -- the DAC graph keyed by its selection ----------------------------------------------------------------------------------

def test_an_older_run_s_series_kept_under_its_procedures_are_drawn_and_said_so(tmp_path):
    got = _got(load("dac_thd_old_series"))
    ans = _drawn(tmp_path, got, " QA.graph.render('thd'); var M = QA.graph.model();"
                 " return M ? { n: M.series.length, hint: M.hint, kind: M.kind } : null;")
    assert ans and ans["n"] > 0 and "remainder floor and fitted lines" in ans["hint"]


def test_what_the_run_kept_is_a_view_of_its_own_and_zoomed_under_the_near_view_s_top_draws_its_finer_points(tmp_path):
    got = _got(load("dac_thd"))
    assert any(v["id"] == "kept" for v in got["present"]["views"])
    ans = _drawn(tmp_path, got, " QA.S.ui.presentView = { thd: 'kept' }; QA.graph.render('thd'); var a = QA.graph.model();"
                 " var n0 = a.series.reduce(function (t, s) { return t + (s.pts || []).length; }, 0);"
                 " QA.zoom.push('thd', a, { x0: 900, x1: 1100 }); QA.graph.invalidate(); QA.graph.render('thd'); var b = QA.graph.model();"
                 " var inBox = b.series.reduce(function (t, s) { return t + (s.pts || []).filter(function (p) { return p && p[0] >= 900 && p[0] <= 1100; }).length; }, 0);"
                 " return { kind: a.kind, title: a.title, n0: n0, inBox: inBox, hint: b.hint };")
    assert ans["kind"] == "dac" and ans["title"] == "Spectrum" and ans["inBox"] >= 40 and "zoomed past" not in ans["hint"]


def test_notes_pins_zoom_and_the_open_marker_belong_to_one_tone(tmp_path):
    got = _got(load("dac_thd"))
    ans = _drawn(tmp_path, got, " var a = QA.noteView('thd'), k1 = QA.present.key('thd'); QA.present.pickStim('thd', 't60');"
                 " var b = QA.noteView('thd'), k2 = QA.present.key('thd');"
                 " QA.S.ui.presentView = { thd: 'checks' }; var none = QA.present.stimuli('thd').length;"
                 " return { a: a, b: b, k1: k1, k2: k2, none: none };")
    assert ans["a"] != ans["b"] and ans["b"].endswith("−60 dBFS") and ans["k1"] != ans["k2"]
    assert ans["none"] == 0                                          # a view that draws every tone offers no tone selector


def test_the_second_pane_and_overlays_are_not_drawn_on_one_tone_and_say_so(tmp_path):
    got = _got(load("dac_thd"))
    ans = _drawn(tmp_path, got, " QA.S.server.overlays.thd = ['r0009']; QA.graph.render('thd');"
                 " var M = QA.graph.model(); return { left: M.ovLeftOut || [], bar: QA.present.stimBar('thd') };")
    assert ans["left"] and ans["left"][0]["why"] == "not drawn on one tone of a DAC run"
    assert "not drawn on one tone of a DAC run" in ans["bar"]


def test_a_marker_on_one_tone_quotes_that_tone_s_own_cells(tmp_path):
    sp = {"fmin": 10.0, "fmax": 24000.0, "cols": 4, "lin": False, "binHz": 1.0, "unit": "dBFS", "toneHz": 997.0,
          "window": "Hann", "points": 131072, "averages": 1, "display": True}
    for c in "LR":
        sp[c + "mx"], sp[c + "mn"], sp[c + "av"] = [-1500, -10, -1500, -1500], [-1600, -20, -1600, -1600], [-1550, -15, -1550, -1550]
    got = _got(load("dac_thd"), {"spectrum": {"t1": sp}})
    ans = _drawn(tmp_path, got, " QA.graph.render('thd'); var M = QA.graph.model();"
                 " return { tone: M.markerWords({ id: 'tone' }), h2: M.markerWords({ id: 'H2' }) };")
    assert "THD+N" in ans["tone"]["rows"][0]["t"] and "−1 dBFS" in ans["tone"]["sub"]
    assert ans["h2"]["rows"][0]["t"].startswith("<") and "not measured" not in ans["h2"]["rows"][0]["t"]
