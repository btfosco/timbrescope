"""Frequency response, Output & input impedance, Impedance and CMRR measured where they are drawn, in a rendering browser
(tests/browser.py), at 1280 by 800 and 1440 by 900: a run of each page kept by 0.14.0, one of one channel, one whose
input clipped and one near the floor. Nothing runs past the box that holds it (QA.unreadable) as opened, with its checks
open, with every reading open and with a card's detail open; at 1280 by 800 the run's line, its cards and the top of
the graph on the first screen; every card's name and every check's with its hover line (at most twelve words, reached
by the keyboard) and its (i); the card chooser named "Cards"; no old tile drawn. And on a converter project: each page
says in one line why it is not read there and where it is, the Frequency response page the latest sweep's response and
one button to that page, its settings folded, its run line and the list saying nothing of an analogue device."""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import Browser, need_browser  # noqa: E402
from test_present_analog import pres, rec  # noqa: E402
from test_present_sweeps_browser import CLICK, MEASURE, ready, serve_sweep  # noqa: E402

pytestmark = need_browser
SIZES = ((1280, 800), (1440, 900))
RUNS = ("fr", "fr_clipped", "fr_ref", "fr_loop", "zout", "zout_one", "zout_spk", "zout_input", "imp", "imp_mass", "cmrr_lower", "cmrr_iec")
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b


def _measured(browser, tmp_path, name, size, steps):
    r = rec(name)
    ctl, srv = serve_sweep(tmp_path, r)
    try:
        return browser.run(srv.url + "/", size[0], size[1], ready(r["meas"]), steps)
    finally:
        ctl.shutdown()
        srv.stop()


MEASURE_CK = MEASURE.replace("return { bad:", "return { checkRows: document.querySelectorAll('#tiles .checks th.ck-name').length, bad:")


LOOK = r"""
(function () {
  var bar = document.querySelector('#tiles [data-act=tiles-edit]'), g = document.getElementById('graph');
  return { chooser: bar ? bar.textContent.trim() : '', tiles: !!document.querySelector('#tiles .tile, #tiles .headline'),
           graphTop: g ? Math.round(g.getBoundingClientRect().top) : null, cardsBottom: Math.round(Math.max.apply(null,
             Array.prototype.map.call(document.querySelectorAll('#tiles .pc'), function (x) { return x.getBoundingClientRect().bottom; }))),
           vh: window.innerHeight, line: (document.querySelector('#titlebar .sub') || {}).textContent || '' };
})()
"""


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("name", RUNS)
def test_each_page_opened_and_each_of_its_tables_opened_is_read_whole(browser, tmp_path, name, size):
    steps = [{"eval": MEASURE}, {"eval": LOOK},
             {"eval": CLICK % "[data-act=present-checks]"}, {"wait": 400}, {"eval": MEASURE_CK},
             {"eval": CLICK % '[data-act=present-detail][data-fig="*"]'}, {"wait": 400}, {"eval": MEASURE}, {"eval": EVERY},
             {"eval": CLICK % "#tiles .pc [data-act=present-detail]"}, {"wait": 400}, {"eval": MEASURE}]
    if rec(name)["meas"] in ("zout", "cmrr"):                                        # (and every tone, alone)
        steps += [{"eval": CLICK % '[data-act=present-detail][data-fig="#steps"]'}, {"wait": 400}, {"eval": MEASURE}, {"eval": EVERY}]
    out = [x for x in _measured(browser, tmp_path, name, size, steps) if isinstance(x, dict)]
    evs = [x for x in out if "everyChars" in x]
    every = evs[0]
    got = [x for x in out if "everyChars" not in x]
    assert len(got) == (6 if len(evs) > 1 else 5)
    assert 0 < every["everyChars"] < 15000 and every["rows"] > 5, (name, every)          # (folds closed, the usual run)
    for e in evs:                                                       # (no table scrolls sideways, at 1280 either)
        assert e["sideways"] == [], (name, size, e["sideways"])
    if len(evs) > 1:
        assert got[5]["steps"] > 0 and got[5]["bad"] == [], (name, got[5]["bad"][:4])
    look = got[1]
    for g in [got[0]] + got[2:]:
        assert g["bad"] == [], (name, size, g["bad"][:5])
        assert all(n <= 2 for n in g["notices"]), (name, size, g["notices"])
    assert look["chooser"] == "Cards" and not look["tiles"], look
    assert look["line"].startswith("Run ") and "as measured" in look["line"], look["line"]
    if size == (1280, 800):
        assert look["graphTop"] is not None and look["graphTop"] < look["vh"] and look["cardsBottom"] <= look["vh"], (name, look)
    for n in got[2]["names"]:
        assert n["tip"] and len(n["tip"].split()) <= 12 and n["keys"] >= 0 and n["info"], (name, n)
    want = len(pres(rec(name))["checkTable"]["run"])
    assert got[2]["checkRows"] == want, (name, got[2]["checkRows"], want)       # (every check the run kept, a named row)
    # Every reading's tables as drawn: each row as many cells as its head, "How it stands" in its own column, a figure and
    # where it was read on one line, a count across the columns (never under R)
    assert every["cellsOff"] == [] and every["ownLine"] == 0, (name, size, every["cellsOff"][:3], every["ownLine"])


EVERY = r"""
(function () {
  var d = document.querySelector('#tiles section.detail[aria-label="All results"]');
  var wide = Array.prototype.filter.call(document.querySelectorAll('#tiles .table-scroll'), function (b) { return b.scrollWidth > b.clientWidth + 1; })
    .map(function (b) { return (b.getAttribute('data-name') || '') + ' ' + b.scrollWidth + '>' + b.clientWidth; });
  var heads = d ? Array.prototype.map.call(d.querySelectorAll('table.dt.every'), function (t) {
      var n = Array.prototype.reduce.call(t.querySelectorAll('thead tr:last-child th'), function (a, th) { return a + (+th.getAttribute('colspan') || 1); }, 0);
      return Array.prototype.filter.call(t.querySelectorAll('tbody tr'), function (r) {
        return Array.prototype.reduce.call(r.children, function (a, c) { return a + (+c.getAttribute('colspan') || 1); }, 0) !== n; })
        .map(function (r) { return r.textContent.slice(0, 40); }); }) : [];
    return { everyChars: d ? d.innerText.length : 0, rows: d ? d.querySelectorAll('tbody tr').length : 0, sideways: wide,
             cellsOff: [].concat.apply([], heads), ownLine: d ? Array.prototype.filter.call(d.querySelectorAll('table.dt.every .ev-at-in'), function (x) { var td = x.closest('td'), lh = parseFloat(getComputedStyle(td).lineHeight) || 18; return x.getBoundingClientRect().top - td.getBoundingClientRect().top > lh; }).length + d.querySelectorAll('table.dt.every .ev-at').length : 0 };
})()
"""


CONVERTER = r"""
(function () {
  var t = document.getElementById('tiles'), e = t.querySelector('.elsewhere'), nav = document.querySelector('#nav [data-page="%s"]');
  var panels = document.getElementById('panels'), open = panels.cloneNode(true);
  Array.prototype.forEach.call(open.querySelectorAll('details.panel-unused'), function (x) { x.remove(); });
  return { said: e ? e.textContent : '', button: !!t.querySelector('[data-act=present-sweep]'), nav: nav ? nav.textContent : '',
           folded: (panels.querySelector('details.panel-unused > summary') || {}).textContent || '', open: open.innerHTML,
           run: (function (b) { return b ? { off: b.disabled, tip: b.title } : null; })(document.querySelector('.bar [data-act="run"]')),
           check: (function (b) { return b ? { off: b.disabled, tip: b.title } : null; })(document.querySelector('.bar [data-act="check"]')),
           graph: !document.getElementById('graph').classList.contains('hidden') && document.getElementById('graph').offsetParent !== null,
           limits: !!document.querySelector('[data-set="limits.on"]'),
           title: document.getElementById('titlebar').textContent, bad: QA.unreadable(), banners: document.getElementById('banners').textContent,
           empty: (document.getElementById('plotEmpty') || {}).textContent || '' };
})()
"""


def _converter(tmp_path, sweep: bool):
    from app import engine as E
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    ctl.connect()
    ctl.new_project("DAC", {"dut": "none"})
    ctl.patch_settings({"path": {"mode": "Unbalanced"}, "dac": {"source": "Test files", "player": "This computer"}})
    if sweep:
        with gzip.open(ROOT / "tests" / "fixtures" / "present" / "sweep_dc_tvf.json.gz", "rt", encoding="utf-8") as f:
            r = json.load(f)
        ctl.session.add_run("tvf", ctl.settings, E.Raw("tvf", 48000, {}), r["results"], r.get("verdict"))
    return ctl, srv


@pytest.mark.parametrize("sweep", (True, False), ids=("with a sweep", "no sweep yet"))
@pytest.mark.parametrize("page", ("fr", "zout", "imp", "cmrr"))
def test_on_a_converter_project_each_page_says_why_it_is_not_read_there_and_where_it_is(browser, tmp_path, page, sweep):
    ctl, srv = _converter(tmp_path, sweep)
    try:
        ctl.set_view({"page": page})
        steps = [{"eval": CONVERTER % page}]
        if page == "fr":
            steps += [{"eval": CLICK % "[data-act=present-sweep]"}, {"wait": 2000},
                      {"eval": "({ page: QA.page(), view: QA.present.view('tvf') })"}]
        got = [x for x in browser.run(srv.url + "/", 1280, 800, f"QA.page() === '{page}' && !!document.querySelector('#tiles .elsewhere')", steps)
               if isinstance(x, dict)]
    finally:
        ctl.shutdown()
        srv.stop()
    g = got[0]
    assert g["said"].startswith("Not read on a DAC project.") and "DAC" in g["said"], g["said"]
    assert g["bad"] == [], g["bad"][:4]
    assert g["folded"].startswith("Not used on a DAC project: ") and 'data-set="' not in g["open"], g["folded"]
    assert "Not read on a DAC project" in g["title"] and "Next run" not in g["title"] and "will play" not in g["title"]
    assert "characterised" not in g["banners"]
    # Run and Check hookup offered disabled, each with the page's own line as its hover; no graph, no limit
    assert g["run"]["off"] and g["run"]["tip"].startswith("Not read on a DAC project.") and g["check"]["off"], (g["run"], g["check"])
    assert not g["graph"] and not g["limits"], (g["graph"], g["limits"])
    if page == "fr":
        assert g["button"] and "For a DAC: Stepped frequency sweep" in g["nav"]
        assert ("Latest sweep, run r0001" in g["said"] and "Frequency response flatness" in g["said"]) if sweep else "No frequency sweep in this project yet." in g["said"]
        assert got[1]["page"] == "tvf" and (got[1]["view"] == "response" or not sweep), got[1]   # (opens the page, with or without a sweep)
    else:
        assert not g["button"] and "Not for a DAC" in g["nav"]


ROW_DETAIL = r"""
(function () {
  var b = Array.prototype.find.call(document.querySelectorAll('#tiles section.detail[aria-label="All results"] th .ev-name'), function (x) {
    return x.getAttribute('data-fig') === '%s'; });
  if (!b) return { found: false };
  b.focus();
  return { found: true, focused: document.activeElement === b };
})()
"""
DETAIL_OF = r"""
(function () {
  var d = document.querySelector('#tiles section.detail[aria-label^="Detail of"]');
  return { name: d ? d.getAttribute('aria-label') : '', text: d ? d.textContent : '' };
})()
"""


@pytest.mark.parametrize("name,fid,said", [("fr_loop", "loop1k", "−T, inversion taken out"), ("fr", "stepRise", "A flat device reads"),
                                          ("zout", "change1k", "at most 153.8 mW"), ("fr_noise", "coherenceMin", "Read over"),
                                          ("cmrr", "counted", "Came through")])
def test_a_row_of_every_reading_opens_its_figure_s_detail(browser, tmp_path, name, fid, said):
    # (focused, then Enter alone, pressed as a person presses it: never a click beside it)
    steps = [{"eval": CLICK % '[data-act=present-detail][data-fig="*"]'}, {"wait": 400}, {"eval": ROW_DETAIL % fid},
             {"key": "Enter", "vk": 13, "text": "\r"}, {"wait": 400}, {"eval": DETAIL_OF}]
    got = [x for x in _measured(browser, tmp_path, name, (1280, 800), steps) if isinstance(x, dict)]
    assert got[0]["found"] and got[0]["focused"], got[0]
    assert got[1]["name"].startswith("Detail of ") and said in got[1]["text"], got[1]


def test_before_the_impedance_s_first_run_its_planned_ends_are_said(browser, tmp_path):
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    try:
        ctl.connect()
        ctl.new_project("Amp", {"dut": "device"})
        ctl.set_view({"page": "zout"})
        got = [x for x in browser.run(srv.url + "/", 1280, 800, "QA.page() === 'zout' && !!document.querySelector('#tiles .planned')",
                                      [{"eval": "(document.querySelector('#tiles .planned') || {}).textContent"}]) if isinstance(x, str)]
    finally:
        ctl.shutdown()
        srv.stop()
    assert got and got[0] == "No run yet. The next run plays up to 15 tones. Its low and high end results are given at 25 Hz and 16 kHz.", got


EVERY_TEXT = "(function () { var d = document.querySelector('#tiles section.detail[aria-label=\"All results\"]'); return d ? d.innerText : ''; })()"


@pytest.mark.parametrize("name,said", [("fr_loop", ["Modulus margin\t0.24 at 5 kHz", "Peaking at the closest point\t+12 dB at 5 kHz",
                                                    "L: measured: the device adds +62 µs; R: measured: the device adds −6 µs"]),
                                       ("fr", ["Gain matching, largest\t+0.002 dB at "]),
                                       ("cmrr_lower", ["L: at least this: the leak at one tone beside it is below the noise; R: measured"])])
def test_every_reading_says_where_a_figure_lies_and_each_channel_s_own_standing(browser, tmp_path, name, said):
    steps = [{"eval": CLICK % '[data-act=present-detail][data-fig="*"]'}, {"wait": 400}, {"eval": EVERY_TEXT}]
    t = [x for x in _measured(browser, tmp_path, name, (1440, 900), steps) if isinstance(x, str) and x][-1]
    for w in said:
        assert w in t, (name, w, t[:3000])


def test_a_loudspeaker_taken_from_an_impedance_run_by_the_window_leaves_the_run_on_show_as_measured(browser, tmp_path):
    """The window's own route (Your loudspeaker, from the Impedance run): the curve is chosen as Imported, the Output
    impedance run on show stays as measured, nothing of its recording read, and the panel says the curve is used from
    "Analyse again now" or the next run, never that the run on show worked it out."""
    from app import engine as E
    z, im = rec("zout"), rec("imp")
    ctl, srv = serve_sweep(tmp_path, z)
    seen = []
    try:
        a = ctl.session.add_run("imp", im["settings"], E.Raw("imp", 48000, {}), im["results"], im.get("verdict"))
        zid = ctl.current["zout"]
        ctl.open_run(a["id"])
        ctl.open_run(zid)
        ctl.set_view({"page": "zout"})
        ctl.session.raw = lambda rid: seen.append(rid) or (_ for _ in ()).throw(AssertionError("read"))
        steps = [{"eval": CLICK % "[data-act=speaker-run]"}, {"wait": 2500},
                 {"eval": "({ spk: QA.settings().zout.spk, mode: QA.S.results.zout.analysis, said: document.getElementById('panels').textContent })"}]
        got = [x for x in browser.run(srv.url + "/", 1440, 900, ready("zout"), steps) if isinstance(x, dict)][-1]
        res = ctl.results("zout")
    finally:
        ctl.shutdown()
        srv.stop()
    assert got["spk"] == "Imported" and got["mode"] == "as measured", got
    assert "Not in this run, shown as measured: Recalculate works it out, or the next run." in got["said"].replace("\u00a0", " "), got["said"][-600:]
    assert res["analysis"] == "as measured" and not res["results"].get("speaker") and not seen, (res["analysis"], seen)


GRAPH_OF = r"""
(function () {
  var M = QA.graph.model() || {};
  return { today: { ref: QA.settings().fr.ref, method: QA.settings().fr.method }, legend: document.querySelector('#graph') ? document.querySelector('#graph').textContent : '',
           title: M.title || '', hint: M.hint || '', coherence: !!document.querySelector('#graph [data-set="fr.view"][data-v="Coherence"]') };
})()
"""


@pytest.mark.parametrize("name", ("fr_ref", "fr_noise"))
def test_a_saved_response_s_graph_follows_the_run_not_today_s_reference_or_method(browser, tmp_path, name):
    """A run read against the right input, opened with Generator chosen today, draws L over R, as its figures give it; a
    noise run opened with the log sweep chosen today still offers its Coherence."""
    got = [x for x in _measured(browser, tmp_path, name, (1440, 900), [{"wait": 600}, {"eval": GRAPH_OF}]) if isinstance(x, dict)][-1]
    assert got["today"] == {"ref": "Generator", "method": "Chirp"}, got["today"]          # (today's settings the other way)
    if name == "fr_ref":
        assert "IN L over IN R" in got["legend"] and "IN R (" not in got["legend"] and "relative to" not in got["hint"], got
    else:
        assert got["coherence"], got
