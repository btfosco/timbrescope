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
             stim: ((t.querySelector('.pc-stim') || {}).textContent || '').replace(/\u00a0/g, ' '),   // (a figure and its unit kept together)
             vals: t.querySelectorAll('.tval').map(function (x) { return x.textContent; }),
             subs: t.querySelectorAll('.tsub').map(function (x) { return x.textContent; }),
             stands: t.querySelectorAll('.stand').map(function (x) { return x.textContent; }),
             chip: (t.querySelector('.fv') || {}).textContent || '' };
  });
  var r = QA.S.results[page];
  return { cards: cards, bad: QA.unreadable(), text: html, gone: QA.present.missing(r.present, QA.tileList(page, r, null)).map(function (x) { return x.id; }) };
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
    none = ans["gone"]                                                       # said in one line, not a card each
    assert set(none) <= {x["id"] for x in p["missing"]}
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
    assert "limit FAIL: THD+N" in ans["text"]                                  # PASS and FAIL: a limit's words
    chipped = [c for c in ans["cards"] if c["chip"]]
    assert chipped and all(c["fig"] == "thdn" for c in chipped) and "FAIL" in chipped[0]["chip"]


def test_every_reading_and_check_opens_in_one_table_without_a_code(tmp_path):
    from test_present_claims import said_wrongly as wrong
    got = _got(load("dac_thd"))
    n = len(got["present"]["figures"])
    ans = _drawn(tmp_path, got, " QA.S.ui.presentDetail = { thd: { run: QA.S.results.thd.runId, fig: '*' } }; QA.S.ui.presentChecks = { thd: true };"
                 " return { html: QA.tiles('thd'), bad: QA.unreadable() };")
    text = re.sub(r"<[^>]*>", " ", ans["html"])
    assert "All results of the run" in text and "Hide all results" in text
    checks = re.sub(r"<[^>]*>", " ", ans["html"][ans["html"].index('<section class="checks'):])
    # a path check listed once in the checks (by its name now: changed on purpose)
    checks = re.sub(r"\s+", " ", checks)
    assert checks.count("Stream continuity") == 1 and "Continuity" not in checks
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
    assert (kind, unit, title) == ("spectrum", "dBFS", "Spectrum") and "−1 dBFS" in hint and "for display only" in hint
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
    assert "fitted tones and leftover noise" in ans["hint"] and "−1 dBFS" in ans["hint"]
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
    # the run and its mode are said once, in the page's head; the page offers the other mode
    assert 'data-v="analysed again"' in a and "Recalculate" in a and got["runId"] not in re.sub(r"<[^>]*>", " ", a)
    got["present"]["mode"]["analysis"] = "analysed again"
    b = _drawn(tmp_path, got, " return QA.tiles('thd');")
    assert "Recalculated under today’s settings" in b and "Show as measured" in b


# -- a card's detail: its tile, or its rows of the record, never a rendering of its own ------------------------------

DETAIL = r"""
function __detail(page, fig) {
  QA.S.ui.presentDetail = { thd: { run: QA.S.results.thd.runId, fig: fig } };
  var html = QA.tiles(page), body = __lay(html);
  var rows = function (t) { return t ? t.querySelectorAll('.trow').map(function (r) { return r.textContent; }) : null; };
  var sec = __select(body, '#tiles section.detail')[0];
  var pc = __select(body, '#tiles .pc[data-fig="' + fig + '"]')[0];
  return { card: rows(pc), figs: pc ? pc.querySelectorAll('.tval').map(function (x) { return x.textContent.replace(/^([<>]) /, '$1'); }).filter(function (v) { return v !== '—'; }) : null,
           detail: rows(sec ? sec.querySelector('.tile') : null),
           text: sec ? sec.textContent : '', cells: sec ? sec.querySelectorAll('td').map(function (x) { return x.textContent; }) : [] };
}
"""


@pytest.mark.parametrize("name,fig", [("analogue_thd_clipped", "gain"), ("analogue_thd_left", "thd"), ("analogue_thd_left", "thdn"),
                                      ("analogue_thd", "match")])
def test_an_analogue_card_s_detail_is_its_tile_with_its_unit_phase_and_reasons(tmp_path, name, fig):
    got = _got(load(name))
    ans = _drawn(tmp_path, got, DETAIL + " return __detail('thd', '" + fig + "');")
    # everything the tile always said is in the card's Detail; the card keeps each channel's figure
    flat = [re.sub(r"\s", "", d) for d in ans["detail"] or []]
    assert flat and ans["figs"] and all(any(re.sub(r"\s", "", v) in d for d in flat) for v in ans["figs"]), (ans["figs"], ans["detail"])
    assert "even and odd below the noise" not in ans["text"] and "Maximum harmonic order" not in ans["text"]


def test_a_dac_card_s_detail_is_its_rows_of_the_record_with_the_producer_s_notes(tmp_path):
    got = _got(load("dac_thd"))
    p = got["present"]
    ans = _drawn(tmp_path, got, DETAIL + " return __detail('thd', 'gainMatching');")
    assert "the greater level less the lesser" in ans["text"] and "the left channel the louder" in ans["text"]
    rows = [c for sec in p["record"] for r in sec["rows"] if str(r[0]).startswith("Gain matching") for c in r[1:2]]
    cells = [str(c).replace("\u00a0", " ") for c in ans["cells"]]        # (a figure and its unit kept together)
    assert rows and all(c in cells for c in rows), (rows, ans["cells"])


def test_a_figure_the_stream_has_once_has_one_cell_set_left_and_the_table_says_so_once(tmp_path):
    """A DAC's "other readings" table: a value read once for the run (the gain matching, the stream's clock), as the back
    end names it, is one cell across L and R, set left as its neighbours, with no words in the row; the table says once,
    under its head, what such a cell is. A row whose third cell is merely empty is never taken for one."""
    got = _got(load("dac_thd"))
    sec = [s for f in got["present"]["figures"] for s in f.get("record") or [] if s.get("once")]
    assert sec, "no record section names a figure of the run"
    ans = _drawn(tmp_path, got, DETAIL + " var d = __detail('thd', '*'); var sec = __select(__lay(QA.tiles('thd')), '#tiles section.detail')[0];"
                 " d.stream = sec.querySelectorAll('td').filter(function (x) { return /(^| )stream( |$)/.test(x.getAttribute('class') || ''); })"
                 ".map(function (x) { return [x.getAttribute('colspan'), x.textContent]; });"
                 " d.said = sec.querySelectorAll('td').filter(function (x) { return /once-note/.test(x.getAttribute('class') || ''); }).map(function (x) { return x.textContent; });"
                 " return d;")
    assert ans["stream"] and all(c == "2" and "per channel" not in t for c, t in ans["stream"]), ans["stream"]
    assert ans["said"] and all(t == "A figure across both columns is one figure, not one for each channel." for t in ans["said"]), ans["said"]
    css = (Path(__file__).resolve().parents[1] / "app" / "ui" / "app.css").read_text(encoding="utf-8")
    assert re.search(r"(?m)^td\.stream \{ text-align: left; \}", css) and "td.stream { text-align: center" not in css
    # (a row of the record whose third cell is empty but which the back end does not name as one figure: never marked)
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    assert "onceRows.has(r)" in js and "not per channel" not in js


def test_the_checks_open_only_when_asked_even_when_one_matters(tmp_path):
    got = _got(load("dac_thd"))
    assert any(k["material"] for k in got["present"]["checks"])
    # nothing opens by itself: one line; Show checks opens the tables, Hide checks puts them away
    ans = _drawn(tmp_path, got, " var a = QA.tiles('thd'); QA.S.ui.presentChecks = { thd: true }; var b = QA.tiles('thd');"
                 " QA.S.ui.presentChecks = { thd: false }; var c = QA.tiles('thd');"
                 " return { a: a.indexOf('ck-grid') < 0 && a.indexOf('Show checks') >= 0, b: b.indexOf('ck-grid') >= 0 && b.indexOf('Hide checks') >= 0,"
                 " c: c.indexOf('ck-grid') < 0 };")
    assert ans["a"] and ans["b"] and ans["c"]


# -- one selection: what the graph drew is what a picture or a report is asked for ------------------------------------

PNG = r"""
function __png(page) {
  var sent = []; QA.post = function (p, b) { sent.push([p, b]); return new Promise(function () {}); };
  QA.graph.invalidate(); QA.graph.render(page);
  QA.actions['png']({ dataset: { theme: 'light' }, closest: function () { return null; } });
  return sent.length ? sent[0][1] : null;
}
"""


def test_a_picture_asks_for_the_graph_the_window_drew(tmp_path):
    got = _got(load("dac_thd"))
    ans = _drawn(tmp_path, got, PNG + " QA.S.ui.presentView = { thd: 'density' }; var a = __png('thd');"
                 " QA.S.ui.presentView = { thd: 'kept' }; QA.graph.render('thd'); QA.zoom.push('thd', QA.graph.model(), { x0: 900, x1: 1050 });"
                 " var b = __png('thd'); QA.S.server.overlays.thd = ['r0009']; var c = __png('thd');"
                 " return { a: a, b: b, c: c, sel: QA.graph.selection('thd') };")
    a, b, c = ans["a"], ans["b"], ans["c"]
    assert a["view"] == "density" and a["stimulus"] == "t1"                       # Density saves Density
    assert b["view"] == "spectrum-near" and b["kept"] is True                    # zoomed under the near view's top: its points
    assert c["overlays"] == []                                                   # not drawn on one tone: not asked for
    assert ans["sel"]["view"] == c["view"] and ans["sel"]["stimulus"] == c["stimulus"]
    an = _got(load("analogue_thd"))
    d = _drawn(tmp_path, an, PNG + " QA.S.server.overlays.thd = ['r0009']; return __png('thd');")
    assert d["overlays"] == []                                                   # an overlay the window has not drawn


# -- every claim main's page made, said as main said it, where it now stands --------------------------------------------------

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "present"))
from make_main_tiles import CLAIMS, VARIANTS  # noqa: E402

MINE = CLAIMS + r"""
function __mine(page) {
  var run = QA.S.results.thd.runId, p = QA.S.results.thd.present;
  QA.S.ui.presentDetail = { thd: { run: run, fig: '*' } }; QA.S.ui.presentChecks = { thd: true };
  var body = __lay(QA.tiles(page));
  // a card's claims: its tile, as its Detail holds it whole
  var cards = __select(body, '#tiles .pc').map(function (pc) {
    var fig = pc.getAttribute('data-fig');
    QA.S.ui.presentDetail = { thd: { run: run, fig: fig } };
    var t = __select(__lay(QA.tiles(page)), '#tiles section.detail .tile')[0];
    if (!t) return null; var c = __claim(t); c.fig = fig; return c;
  }).filter(Boolean);
  QA.S.ui.presentDetail = { thd: { run: run, fig: '*' } };
  var every = [];
  __select(body, '#tiles section.detail').forEach(function (sec) { sec.querySelectorAll('.tile').forEach(function (t) { every.push(__claim(t)); }); });
  var missing = (__select(body, '#tiles .pc-missing')[0] || {}).textContent || '';
  var checks = ((p.checkTable || {}).run || []).map(function (k) {
    QA.S.ui.presentCheck = { thd: { run: run, id: k.id } };
    var b = __lay(QA.tiles(page));
    var row = __select(b, '#tiles .ck-grid tr.ck-open')[0];
    return { family: k.family, name: k.name, verdict: (row && row.querySelector('.vw') || {}).textContent || '',
             rows: __select(b, '#tiles .ck-ev tbody tr').map(function (tr) { return tr.querySelectorAll('th, td').map(function (td) { return td.textContent; }); }) };
  });
  return { cards: cards, every: every, missing: missing, checks: checks };
}
"""

# what this page says otherwise than main's did, on purpose: the standing against the analyzer's own is each channel's
# (main's took one flag from the smaller margin for both rows): the baseline tile's standing and foot, never its figures
CHANGED_TILES = {"baseline"}

# main's words as this page prints them, by rules of the test's own (never the page's code): no clause number, no check
# or procedure code, each part as the stimulus it played, a foot's segment said once
_CLAUSES = (re.compile(r"\s*\((?:clauses? |section |design )?\d+(?:\.\d+)*[a-z]?(?:[;,] \d+(?:\.\d+)*[a-z]?)*\)"),
            re.compile(r"\b(AES17|IEC 60268-3|BS\.468)(-\d+)?\s\d+(?:\.\d+)+[a-z]?(?:(?:,| and) \d+(?:\.\d+)+[a-z]?)*"),
            re.compile(r"\b[KX]\d{1,2}\b\s*"))


def _say(text, named):
    t = _CLAUSES[0].sub("", str(text))
    t = _CLAUSES[1].sub(lambda m: m.group(1) + (m.group(2) or ""), t)
    t = _CLAUSES[2].sub("", t)
    for code in sorted(named, key=len, reverse=True):
        t = re.sub(r"(?<![\w-])" + re.escape(code) + r"(?![\w-])", named[code], t)
    seen = []
    for seg in t.split(" · "):
        if seg not in seen:
            seen.append(seg)
    return " · ".join(seen)


def _main_said(name, variant):
    p = _got(load(name))["present"]
    named = {s["id"]: s["name"] for s in p["stimuli"]} if p["source"] == "dac" else {}
    tiles = json.loads((Path(__file__).resolve().parent / "fixtures" / "present" / f"main_tiles_{name}.json").read_text(encoding="utf-8"))[variant]
    say = lambda t: _say(t, named)          # noqa: E731
    return p, [dict(t, head=say(t["head"]), feet=[say(f) for f in t["feet"]], gradeWhy=say(t["gradeWhy"]),
                    rows=[{k: say(v) for k, v in r.items()} for r in t["rows"]]) for t in tiles]


def _same(mine, main):
    """Every claim of main's tile on this page's copy: the title, each row whole, every foot, the grade and its why; the
    baseline's figures only (its standing and foot are each channel's now). (Changed on purpose: a Detail says the
    standing as its card does, "limited by the analyzer's own THD+N", a departure as "in part" beside the method, and a
    level re L1 as what L1 is; and since 0.18.1 a level carries its sign always, "+2.917 dBV": a sign before a figure
    is read on neither side.)"""
    # (renamed on purpose in 0.24.0, by the list of names: main's words put as the list names them now, main's side
    # alone, and compared with this page's words as they are)
    from app import terms as TM
    # (whole titles, the list's results; a former name also a setting's, "Level", taken as the result's)
    renamed = {TM.norm(w): e["name"] for e in TM.load()["terms"] if e.get("kind") == "result" and e.get("built", True)
               for w in e.get("was") or [] if TM.norm(w) != TM.norm(e["name"])}
    main = dict(main, head=renamed.get(TM.norm(main["head"]), TM.shown_label(main["head"])))
    main_now = lambda t: (str(t).replace("maximum usable level", "maximum input level").replace('"Tone ', '"Fundamental ')    # noqa: E731
                          .replace("highest side lobe", "peak sidelobe level").replace(" noise bandwidth ", " ENBW ")
                          .replace("below what this reading can show", "below noise floor")
                          # (0.29.0: the prose says results where it said readings)
                          .replace("the window the readings were read through", "the window the acquisitions were read through"))
    said = lambda t: re.sub(r"(?<![\w+])\+(?=\d)", "", re.sub(r"limited by the analyzer's own (?:THD\+N|noise)", "limited by the analyzer",  # noqa: E731
                            str(t).replace("\u00a0", " ")).replace(" in part", "").replace(
        "at the maximum input level", "at 0 dB re L1").replace("the maximum input level", "0 dB re L1"))
    mine = json.loads(said(json.dumps(mine, ensure_ascii=False)))
    main = json.loads(said(main_now(json.dumps(main, ensure_ascii=False))))
    if not mine["head"].startswith(main["head"]) or mine["grade"] != main["grade"] or mine["gradeWhy"] != main["gradeWhy"]:
        return False
    if main["key"] in CHANGED_TILES:
        fig = lambda rows: [(r["ch"], r["val"], r["unit"]) for r in rows]          # noqa: E731
        return fig(mine["rows"]) == fig(main["rows"])
    return len(mine["rows"]) == len(main["rows"]) and all(_row_same(a, b) for a, b in zip(mine["rows"], main["rows"])) \
        and _feet(mine["feet"]) == _feet(main["feet"])


def _feet(feet):
    """A tile's feet with the standard named without its clause numbers and a departure without what it says: the window
    names AES17 without clauses and says in words what a figure departed from. (Changed on purpose.)"""
    def one(t):
        t = re.sub(r"Departs (?:in part )?from AES17: [^·]*?(?= \((?:left|right) channel only\)| ·|$)", "Departs from AES17", str(t))
        segs = re.sub(r"\b(AES17)(?:-\d{4})? \d+(?:\.\d+)*[a-z]?", r"\1", t).split(" · ")
        return " · ".join(s for i, s in enumerate(segs) if i == 0 or s != segs[i - 1])
    return [one(f) for f in feet]


def _row_same(mine, main):
    """A row whole; a percentage bound rounded outward now (main's rounded to nearest, and could say less than it
    knew): the same bound, its last place up by at most one, never down."""
    if mine == main:
        return True
    lt = lambda v: re.fullmatch(r"<\u2009?(\d+\.(\d+))", v)          # noqa: E731
    a, b = lt(mine["val"]), lt(main["val"])
    if not (a and b and main["unit"] == "%" and dict(mine, val="") == dict(main, val="") and len(a.group(2)) == len(b.group(2))):
        return False
    step = 10 ** -len(b.group(2))
    return 0 <= float(a.group(1)) - float(b.group(1)) <= step * 1.000001


@pytest.mark.parametrize("variant", list(VARIANTS))
@pytest.mark.parametrize("name", FIXTURES)
def test_every_claim_main_s_page_made_is_said_as_main_said_it_where_it_now_stands(tmp_path, name, variant):
    p, main = _main_said(name, variant)
    # (changed on purpose, 0.44.0: a run shown as measured shows the verdict saved with it whatever the limits are now,
    # so with Limits off today a verdict saved with Limits on is said as main said it with Limits on)
    if variant != "limits" and (load(name).get("verdict") or {}).get("limitsOn") and "limits" in VARIANTS:
        on = {t["key"]: t for t in _main_said(name, "limits")[1]}
        main = [dict(t, grade=on[t["key"]]["grade"], gradeWhy=on[t["key"]]["gradeWhy"]) if t["key"] in on else t for t in main]
    ans = _drawn(tmp_path, _got(load(name)), MINE + " return __mine('thd');", patch=VARIANTS[variant])
    cards = {c["key"]: c for c in ans["cards"]}
    figs = {f["tile"]: f for f in p["figures"] if f.get("tile")}
    for t in main:
        if t["key"].startswith("dac_path_words"):
            # a path check: in the checks, by its identity, its word and each pilot's row as main drew it
            k = next((k for k in ans["checks"] if k["family"] == t["head"].lower()), None)
            assert k and k["verdict"].endswith(t["rows"][0]["val"]), (name, t["head"], k)
            for r in t["rows"][1:]:
                # (its result now carries its mark: "✓ confirmed")
                # (what was found is a few words now, the whole of it on demand: changed on purpose)
                # (and a figure and its unit kept together by a no-break space where the page prints them)
                # (the window's table now: what was found in a few words, the producer's whole finding on demand in
                # its last cell; changed on purpose)
                # (and the tones that time a record called timing tones, as the Guide names them: changed on purpose)
                whole = lambda x: re.sub(r"\bpilot(s?)\b", r"timing tone\1", str(x).replace("\u00a0", " "))      # noqa: E731
                # (a record a row, its tone and the range it was read on in columns of their own: changed on purpose)
                assert any(r["ch"] == row[2] and row[3].split(None, 1)[-1] == r["val"] and whole(r["sub"]) in whole(row[-1])
                           for row in k["rows"] if len(row) == 6), (name, r, k["rows"])
            continue
        if t["key"] in cards:                                   # a card: main's tile, every claim
            assert _same(cards[t["key"]], t), (name, variant, "card", t, cards[t["key"]])
        if p["source"] == "analogue":                           # every reading: every tile main drew, every claim
            assert any(x["key"] == t["key"] and _same(x, t) for x in ans["every"]), (name, variant, "every reading", t)
            continue
        if t["key"] in cards:
            continue
        # nothing read: said in the line of what wasn't, each reason beside its own reading (a tile with a foot is a card)
        assert all(r["val"] == "—" for r in t["rows"]) and not any(f.strip() for f in t["feet"]), (name, t, "not on the page")
        f = figs.get(t["key"])
        entry = next((x for x in p["missing"] if f and x["id"] == f["id"]), None)
        assert entry and f"{entry['name']} (" in ans["missing"], (name, t["key"], ans["missing"])
        said = ans["missing"].split(f"{entry['name']} (", 1)[1]
        assert all(r["sub"] in said[:len(entry["why"]) + 1] for r in t["rows"]), (name, t, entry)


# -- the DAC graph keyed by its selection ----------------------------------------------------------------------------------

def test_an_older_run_s_series_kept_under_its_procedures_are_drawn_and_said_so(tmp_path):
    got = _got(load("dac_thd_old_series"))
    ans = _drawn(tmp_path, got, " QA.graph.render('thd'); var M = QA.graph.model();"
                 " return M ? { n: M.series.length, hint: M.hint, kind: M.kind } : null;")
    assert ans and ans["n"] > 0 and "fitted tones and leftover noise" in ans["hint"]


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
    assert ans["a"] != ans["b"] and ans["b"] == "spectrum:t60" and ans["k1"] != ans["k2"]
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


def test_a_note_s_place_is_one_short_id_the_window_and_every_writer_match_and_an_older_note_still_shows(tmp_path):
    import matplotlib
    matplotlib.use("Agg")
    from app import plots
    got = _got(load("dac_thd"))
    js = (" var out = [], legacy = { view: QA.viewLabel('thd') };"
          " [['spectrum', 't60'], ['kept', 't60'], ['density', 't1'], ['checks', null]].forEach(function (x) {"
          "   QA.S.ui.presentView = { thd: x[0] }; if (x[1]) QA.present.pickStim('thd', x[1]);"
          "   out.push([x[0], QA.present.stim('thd') ? QA.present.stim('thd').id : null, QA.noteView('thd'), QA.noteHere('thd', legacy)]); });"
          " return out;")
    ans = _drawn(tmp_path, got, js)
    for view, part, place, legacy in ans:
        assert len(place) <= 40 and place == plots.note_place(view, part), (view, part, place)
        assert legacy == place.startswith("spectrum")                        # a note kept as "Spectrum" before still shows
    assert [x[2] for x in ans] == ["spectrum:t60", "spectrum:t60", "density:t1", "checks"]


def test_the_open_marker_closes_on_another_run_or_mode(tmp_path):
    got = _got(load("dac_thd"))
    ans = _drawn(tmp_path, got, " QA.S.ui.mk = 'H2'; QA.markerAt('thd'); var a = QA.markerOpen('thd');"
                 " QA.S.results.thd.present.mode.analysis = 'analysed again'; var b = QA.markerOpen('thd');"
                 " return { a: a, b: b };")
    assert ans["a"] == "H2" and ans["b"] is None


def test_a_marker_at_a_quieter_tone_quotes_what_the_run_recorded_there(tmp_path):
    sp = {"fmin": 10.0, "fmax": 24000.0, "cols": 4, "lin": False, "binHz": 1.0, "unit": "dBFS", "toneHz": 997.0,
          "window": "Hann", "points": 131072, "averages": 1, "display": True}
    for c in "LR":
        sp[c + "mx"], sp[c + "mn"], sp[c + "av"] = [-1500, -600, -1500, -1500], [-1600, -620, -1600, -1600], [-1550, -610, -1550, -1550]
    got = _got(load("dac_thd"), {"spectrum": {"t60": sp}})
    ans = _drawn(tmp_path, got, " QA.present.pickStim('thd', 't60'); QA.graph.invalidate(); QA.graph.render('thd'); var M = QA.graph.model();"
                 " return { tone: M.markerWords({ id: 'tone' }), h2: M.markerWords({ id: 'H2' }), chip: M.chip };")
    assert "−58.2" in ans["tone"]["rows"][0]["t"] and "not read" not in ans["tone"]["rows"][0]["t"]
    assert all("not read" not in r["t"] for r in ans["h2"]["rows"]) and ans["h2"]["rows"][0]["t"].startswith("<")
    assert "not read on their own" not in ans["chip"]


# -- what the window hands a picture or a report: the view by its id, now; the channels; a Detail only with something --

def test_the_selection_is_the_page_s_now_its_view_by_its_id_and_its_channels(tmp_path):
    got = _got(load("analogue_thd"))
    ans = _drawn(tmp_path, got, PNG + " QA.graph.render('thd'); var a = QA.graph.selection('thd');"
                 " QA.S.server.view.page = 'session'; QA.S.results.thd.present.mode.analysis = 'analysed again';"
                 " var b = QA.graph.selection('thd'); QA.S.server.view.page = 'thd';"
                 " QA.S.ui.showR = false; var c = __png('thd'); QA.S.ui.showL = false; var d = __png('thd');"
                 " return { a: a, b: b, c: c, d: d };", patch={"thd": {"view": "Waveform"}})
    assert ans["a"]["view"] == "waveform" and ans["a"]["channels"] == "LR"
    assert ans["b"]["analysis"] == "analysed again"                      # asked from another page: never a stale one
    assert ans["c"]["channels"] == "L" and ans["d"] is None              # no channel on show: nothing asked for


def test_the_quick_report_asks_for_the_screen_s_view_and_tone(tmp_path):
    got = _got(load("dac_thd"))
    ans = _drawn(tmp_path, got, " QA.graph.render('thd'); var sent = []; QA.post = function (p, b) { sent.push(b); return new Promise(function () {}); };"
                 " QA.actions['report']({ dataset: {} }); return sent[0];")
    assert ans["tones"] == "shown" and ans["selection"]["thd"]["stimulus"] == "t1"


def test_an_older_run_s_card_offers_its_tile_as_its_detail_where_it_has_one(tmp_path):
    import copy as _copy
    rec = _copy.deepcopy(load("dac_thd_old_readings"))
    res = rec["results"]
    res["checks"] = []                                               # no check bears on any figure
    for proc in res["dac"]["results"]:
        proc["checks"] = []
    got = _got(rec)
    p = got["present"]
    assert not p["figures"][0].get("record")                        # its readings kept only per channel
    ans = _drawn(tmp_path, got, " var b = __lay(QA.tiles('thd'));"
                 " return __select(b, '#tiles .pc').map(function (c) { return [c.getAttribute('data-fig'), !!c.querySelector('.pc-detail')]; });")
    # what the card does not say (its tile's foot: the method, the repeatability) is in its Detail: offered for both
    offered = dict(ans)
    assert offered.get("thdn") is True and offered.get("polarityTwoTone") is True, ans


def test_a_note_an_earlier_version_kept_shows_on_the_view_its_label_drew(tmp_path):
    from app import plots
    got = _got(load("dac_thd"))
    ans = _drawn(tmp_path, got, " QA.present.pickStim('thd', 't60'); var out = {};"
                 " ['Spectrum', 'Bands', 'Spectrum · −60 dBFS', 'spectrum:t60', 'density:t60'].forEach(function (v) { out[v] = QA.noteHere('thd', { view: v }); });"
                 " return out;")
    assert ans == {"Spectrum": True, "Bands": True, "Spectrum · −60 dBFS": False, "spectrum:t60": True, "density:t60": False}
    assert {"Spectrum", "Bands"} <= plots.older_places("thd", got["results"], "spectrum:t60")


def test_a_dac_run_folds_the_panels_it_does_not_read_under_one_line(tmp_path):
    """On a DAC run the page's own generator, input, band and LTspice panels are read by nothing (a DAC's Level &
    distortion plays from the DAC page's settings): kept, folded under one line that says so. Its Analysis and Display
    stay open: its spectrum for display takes their FFT size, window and markers."""
    dac = _drawn(tmp_path, _got(load("dac_thd")), " return QA.panels('thd');")
    m = re.search(r'<details class="panel-unused"[^>]*><summary>Settings a DAC run does not take: ([^<]*)</summary>', dac)
    assert m and m.group(1) == "Generator, Analyzer input, Bandwidth &amp; weighting, LTspice", m and m.group(1)
    head = re.split(r'<details class="panel-unused"[^>]*>', dac)[0]
    assert ">Analysis</b>" in head and ">Display</b>" in head
    assert "panel-unused" not in _drawn(tmp_path, _got(load("analogue_thd")), " return QA.panels('thd');")


def test_while_another_run_measures_the_run_on_show_keeps_its_mode_and_drops_its_notices(tmp_path):
    """A new run clears the last run's notices: while this page measures, the readings on show are the run before (said
    so), its notices and flags are not drawn; the mode it is shown in stays offered."""
    import gzip
    rec = json.load(gzip.open(Path(__file__).resolve().parent / "fixtures" / "present" / "ux_a.json.gz", "rt"))
    got = _got(rec)
    js = (" var a = QA.tiles('thd'), fa = QA.present.flags('thd').length;"
          " QA.S.server.job = { id: 'j1', kind: 'run', state: 'running', measurements: ['thd'], progress: { measurement: 'thd', k: 1, n: 3 } };"
          " var b = QA.tiles('thd');"
          " return { a: a.indexOf('class=\"notice ') >= 0, b: b.indexOf('class=\"notice ') >= 0, fa: fa,"
          " stale: b.indexOf('from the run before') >= 0, mode: b.indexOf('data-act=\"present-mode\"') >= 0 };")
    ans = _drawn(tmp_path, got, js)
    assert ans["a"] and ans["fa"] == 2 and not ans["b"] and ans["stale"] and ans["mode"], ans


def test_the_readability_check_reads_the_cards(tmp_path):
    """QA.unreadable reads Level & distortion's cards as it reads the tiles: a card whose figure is a word is found; the
    run's own cards pass."""
    got = _got(load("dac_thd"))
    assert _drawn(tmp_path, got, " return __cards('thd');")["bad"] == []
    f = next(f for f in got["present"]["figures"] if f.get("card") and f["per"])
    ch = next(iter(f["per"]))
    f["per"][ch] = dict(f["per"][ch], text="nothing here", unit="")
    bad = _drawn(tmp_path, got, " return __cards('thd');")["bad"]
    assert any("a word where a figure belongs" in b and "nothing here" in b for b in bad), bad


@pytest.mark.parametrize("state", ("current", "skipped", "outOfDate", "none"))
def test_today_s_characterisation_never_changes_what_the_run_s_notices_say(tmp_path, state):
    """Whatever the analyzer holds today, for these inputs or another wiring, the run's notices are what the run
    recorded; the next run's notice is added only where the run has none of its own and today's would not judge it."""
    got = _got(load("dac_thd"))
    # (since 0.37.0 the next run's notice reads the state at the rate DAC measurements capture at, dacJudged)
    js = (" QA.S.char = { connected: true, wirings: [{ wiring: 'unbalanced', state: '%s' }, { wiring: 'balanced', state: 'current' }],"
          " dacJudged: { kind: 'dac', wiring: 'unbalanced', rate: 192000, state: '%s' } };"
          " return QA.present.notices('thd').map(function (x) { return x.text; });" % (state, state))
    said = _drawn(tmp_path, got, js)
    own = [x["text"] for x in got["present"]["notices"]]
    assert said[:len(own)] == own, said
    extra = said[len(own):]
    assert all("next run" in t for t in extra) and (not extra or state in ("outOfDate", "none")), extra


@pytest.mark.parametrize("text,drawn", (("−0.125", "−0.125"), ("> −0.125", "> −0.125"), ("< −0.05", "< −0.05"),
                                        ("−0.0005", "−0.0005"), ("−0.000", "0.000"), ("> −0.00", "> 0.00"), ("−0", "0")))
def test_a_card_draws_the_reading_s_text_and_never_takes_a_sign_from_a_figure(tmp_path, text, drawn):
    """A card draws a reading's text as the presentation gives it. The one thing it drops is the sign of a figure that
    is all zeros ("−0.000" is drawn "0.000", as the tile draws it); a figure with any other digit keeps its sign."""
    got = _got(load("analogue_thd"))
    f = next(f for f in got["present"]["figures"] if f.get("card") and f["per"])
    ch = next(iter(f["per"]))
    f["per"][ch] = dict(f["per"][ch], text=text, unit="dB", bound=None)
    vals = _drawn(tmp_path, got, " return __cards('thd');")["cards"]
    got_vals = [v.replace(" ", "") for c in vals if c["fig"] == f["id"] for v in c["vals"]]
    assert drawn.replace(" ", "") in got_vals and (drawn == text or text.replace(" ", "") not in got_vals), got_vals


def test_a_card_s_second_figure_drops_the_sign_of_a_zero_only(tmp_path):
    """The smaller figure beside a card's reading (a phase, a percentage) follows the same rule."""
    got = _got(load("analogue_thd"))
    f = next(f for f in got["present"]["figures"] if f.get("card") and f["per"])
    chans = list(f["per"])
    f["per"][chans[0]] = dict(f["per"][chans[0]], alt="phase −0.0°")
    f["per"][chans[-1]] = dict(f["per"][chans[-1]], alt="−0.05°" if len(chans) > 1 else "phase −0.0°")
    text = _drawn(tmp_path, got, " return __cards('thd');")["text"]
    assert "phase 0.0°" in text and "phase −0.0°" not in text and (len(chans) == 1 or "−0.05°" in text), text


def test_fewer_readings_closes_every_reading_whatever_opened_it(tmp_path):
    """Every reading opened from the tiles (their own "all readings") or from the page: Fewer readings closes it."""
    got = _got(load("dac_thd"))
    js = (" if (typeof CSS === 'undefined') globalThis.CSS = { escape: function (x) { return String(x); } };"   # (the stand-in has none)
          " QA.S.ui.tilesAll = { thd: true }; var a = QA.present.everyOpen('thd');"
          " QA.actions['present-detail']({ dataset: { fig: '*' } }); var b = QA.present.everyOpen('thd');"
          " QA.actions['present-detail']({ dataset: { fig: '*' } }); var c = QA.present.everyOpen('thd');"
          " return [a, b, c];")
    assert _drawn(tmp_path, got, js) == [True, False, True]


def test_no_next_run_notice_when_the_analyzer_s_own_outputs_play_the_next_run(tmp_path):
    got = _got(load("dac_thd"))
    got["present"]["notices"] = [x for x in got["present"]["notices"] if x["cause"] != "characterisation"]
    js = (" QA.S.char = { connected: true, wirings: [{ wiring: 'unbalanced', state: 'none' }, { wiring: 'balanced', state: 'none' }],"
          " dacJudged: { kind: 'dac', wiring: 'unbalanced', rate: 192000, state: 'none' } };"
          " var a = QA.present.notices('thd').map(function (x) { return x.id; });"
          " var s = QA.settings(); s.dac.source = 'Analyzer outputs';"
          " return [a, QA.present.notices('thd').map(function (x) { return x.id; }), s.dac.source, (QA.settings().dac || {}).source];")
    a, b, src, again = _drawn(tmp_path, got, js)
    assert again == "Analyzer outputs", (src, again)
    assert "next" in a and "next" not in b, (a, b)


def _at_capture(got, hz):
    """A DAC result as its analysis gives it (dac_thd: a real DAC run's record, no `fs` in it), its record's own
    capture rate set to hz, as a run captured at that rate records it (results.dac.record.capture)."""
    assert "fs" not in got["results"]
    cap = got["results"]["dac"]["record"]["capture"]
    cap["nominalHz"] = hz
    if isinstance(cap.get("confirmed"), dict):
        cap["confirmed"]["nominalHz"] = hz
    return got


def test_a_saved_result_s_notice_speaks_of_the_rate_it_was_captured_at(tmp_path):
    """(0.37.0) The next run's notice reads the state at the rate the result on the page was captured at (its record's
    own capture, results.dac.record.capture.nominalHz), from that rate's own record; a result captured at 384 kHz is
    offered nothing to characterise (nothing is ever made there) and its own notice says why, without a
    "Characterise the analyzer…" that leads nowhere."""
    got = _at_capture(_got(load("dac_thd")), 96000)
    chars = "{ unbalanced: { dac: [{ kind: 'dac', wiring: 'unbalanced', rate: 96000, state: 'none' }] } }"
    js = (" QA.S.char = { connected: true, wirings: [], chars: %s,"
          " dacJudged: { kind: 'dac', wiring: 'unbalanced', rate: 192000, state: 'current' } };"
          " return QA.present.notices('thd').map(function (x) { return x.text; });" % chars)
    got["present"]["notices"] = [x for x in got["present"]["notices"] if x["cause"] != "characterisation"]
    said = _drawn(tmp_path, got, js)
    assert any("at 96 kHz" in t for t in said), said
    got = _at_capture(_got(load("dac_thd")), 384000)
    js = (" QA.S.char = { connected: true, wirings: [], chars: {},"
          " dacJudged: { kind: 'dac', wiring: 'unbalanced', rate: 192000, state: 'current' } };"
          " return JSON.stringify(QA.present.page('thd'));")
    page = _drawn(tmp_path, got, js)
    # (the run's own notice: since 0.39.0 it offers no button where its characterisation was saved and used, fix 2 item 18)
    own = [x for x in got["present"]["notices"] if x.get("cause") == "characterisation"]
    assert own
    assert "Characterise the analyzer…" not in page and "never characterised at" in page, page[:400]
    js = (" QA.S.char = { connected: true, wirings: [], chars: {},"
          " dacJudged: { kind: 'dac', wiring: 'unbalanced', rate: 192000, state: 'current' } };"
          " return QA.present.notices('thd').map(function (x) { return [x.text, x.action]; });")
    got["present"]["notices"] = [x for x in got["present"]["notices"] if x["cause"] != "characterisation"]
    said = _drawn(tmp_path, got, js)
    assert any("at 384 kHz" in t and a is None for t, a in said), said
