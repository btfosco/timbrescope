"""Saved runs in a rendering browser (tests/browser.py), on the simulated analyzer: the window never waits on a run's
recording. While a run is analysed again (held by a test hook) the window's state, another page and back answer at once
and the page says what is shown meanwhile; the new analysis then lands in the same window. While runs are switched,
everything under the run line is the run it names, or nothing. An overlay ends drawn, or with nothing to draw and why,
and is never drawn with an analysis other than the one its legend says. A past run is drawn, card and graph and
overlay alike, with the external gain its figures are said with. A failed analysis is labelled as what is shown. A
request that keeps failing is not asked again on every poll.

The tests never sleep to synchronise: the page tells the test when to let a held read go (a harmless request the test
watches: clearing the "glitch" warning lets go, clearing "ranged" holds again), and the page waits on what it sees."""
from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from browser import Browser, need_browser  # noqa: E402

pytestmark = need_browser


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    with Browser(tmp_path_factory.mktemp("browser")) as b:
        yield b


@pytest.fixture()
def served(tmp_path, monkeypatch):
    """Three Level & distortion runs of a simulated amplifier, the last on show, the limits on; `gate`: an event the page
    sets (clearing the "glitch" warning) and clears (clearing "ranged")."""
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    ctl.new_project("Saved runs", {"dut": "device", "device": "Amplifier"})
    ctl.patch_settings({"analyzer": {"settle": 0.1, "demoDevice": "Push-pull amp"}, "session": {"load": 8},
                        "thd": {"fft": 16384, "level": -20.0}})
    ctl.connect()
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    ids = []
    for lv in (-20.0, -10.0, -14.0):
        ctl.patch_settings({"thd": {"level": lv}})
        assert ctl.wait_job(ctl.run("thd")["id"], 120)["state"] == "done"
        ids.append(ctl.current["thd"])
    ctl.disconnect()
    ctl.patch_settings({"limits": {"on": True, "thd": -20.0}})
    ctl.set_view({"page": "thd"})
    gate, real = threading.Event(), ctl.clear_alerts

    def signal(kind=None):                             # (the page's word to the test: let go, or hold again)
        if kind == "glitch":
            gate.set()
        elif kind == "ranged":
            gate.clear()
        return real(kind)
    monkeypatch.setattr(ctl, "clear_alerts", signal)
    yield ctl, srv, ids, gate
    gate.set()
    ctl.shutdown()
    srv.stop()


def _hold_analysis(monkeypatch, gate):
    from app import engine as E
    real = E.ANALYSE["thd"]

    def slow(raw, s):
        assert gate.wait(60), "never let go"
        return real(raw, s)
    monkeypatch.setitem(E.ANALYSE, "thd", slow)


READY = "!!(window.QA && QA.S && QA.S.results && QA.S.results.thd && QA.page() === 'thd' && document.querySelector('#tiles .pc'))"
LET_GO = "QA.api('POST', '/api/v1/alerts/clear', { kind: 'glitch' })"
HOLD = "QA.api('POST', '/api/v1/alerts/clear', { kind: 'ranged' })"
UNTIL = "var until = async function (f, ms) { var t0 = performance.now(); while (performance.now() - t0 < (ms || 20000)) { var v = f(); if (v) return v; await new Promise(function (r) { requestAnimationFrame(function () { setTimeout(r, 30); }); }); } return null; };"

# a setting that touches the analysis changed from the window while the run's recording is held: the state, another page
# and back, each timed; what the page says meanwhile; then the page lets the read go and waits, here, for the new one
RESPONSIVE = UNTIL + r"""
  QA.set('thd', 'win', 'Flat top');
  await until(function () { return document.querySelector('#tiles .mode-busy'); });
  var worst = 0, navs = [], bar = (document.querySelector('#tiles .cards-bar') || {}).textContent || '', run = (document.querySelector('#titlebar .sub') || {}).textContent || '';
  var tag = (document.querySelector('#panels .row.chg[data-chg="thd.win"] .tag') || {}).textContent || '';
  for (var i = 0; i < 6; i++) { var t0 = performance.now(); await QA.get('/api/v1/state'); worst = Math.max(worst, performance.now() - t0); }
  for (var to of ['noise', 'thd']) {
    var t1 = performance.now();
    document.querySelector('#nav [data-act=nav][data-page="' + to + '"]').click();
    await until(function () { return QA.page() === to; }, 5000);
    navs.push(Math.round(performance.now() - t1));
  }
  var still = !!document.querySelector('#tiles .mode-busy');
  await LET_GO;
  var on = await until(function () { return !(QA.S.server.reading || []).length && document.querySelector('#tiles .mode-on'); });
  return { worst: Math.round(worst), navs: navs, bar: bar, run: run, tag: tag, still: still, after: on ? on.textContent : null,
           busyAfter: !!document.querySelector('#tiles .mode-busy') };
""".replace("LET_GO", LET_GO)


def _async(body):
    return "(async function () {\n" + body + "\n})()"


def test_the_window_answers_while_a_run_is_analysed_again_and_says_so_in_place(browser, served, monkeypatch):
    ctl, srv, ids, gate = served
    ctl.set_analysis("thd", "analysed again")            # (analysed again under today's settings first: not held)
    gate.clear()
    _hold_analysis(monkeypatch, gate)
    got = browser.run(srv.url + "/", 1440, 900, READY, [{"eval": _async(RESPONSIVE)}])[0]
    assert got["worst"] < 1000 and all(n < 1500 for n in got["navs"]), got      # the state, another page and back: at once
    assert got["still"] and "Analysing its recording again" in got["bar"] and "the earlier analysis is shown meanwhile" in got["bar"], got
    assert "being analysed again" in got["run"] and got["tag"] == "Being applied", got
    assert got["after"] == "Analysed again under today’s settings" and not got["busyAfter"], got    # landed, in the same window


FAILED = UNTIL + r"""
  QA.set('thd', 'win', 'Flat top');
  var f = await until(function () { return document.querySelector('#tiles .mode-failed'); });
  return { failed: f ? f.textContent : null, on: !!document.querySelector('#tiles .mode-on'),
           run: (document.querySelector('#titlebar .sub') || {}).textContent || '',
           tag: (document.querySelector('#panels .row.chg[data-chg="thd.win"] .tag') || {}).textContent || '' };
"""


def test_a_failed_analysis_again_is_labelled_as_the_earlier_analysis_and_its_setting_not_applied(browser, served, monkeypatch):
    ctl, srv, ids, gate = served
    from app import engine as E
    ctl.set_analysis("thd", "analysed again")
    monkeypatch.setitem(E.ANALYSE, "thd", lambda raw, s: (_ for _ in ()).throw(ValueError("no tone in the band")))
    got = browser.run(srv.url + "/", 1440, 900, READY, [{"eval": _async(FAILED)}])[0]
    assert got["failed"] and "no tone in the band" in got["failed"] and "the earlier analysis is shown, without the last change" in got["failed"], got
    assert not got["on"] and "analysed again before the last change" in got["run"] and got["tag"] == "Not applied", got


# runs switched from the window while each answer of the page is held by the test: the page samples the moment between
# two runs, then lets the answer go and samples again; at every sampled moment, whatever is under the run line is the
# run it names, or nothing
SWITCH = UNTIL + r"""
  var ids = IDS, samples = [];
  var shown = function (id) { var e = document.getElementById(id); return e && !e.classList.contains('hidden') ? e : document.createElement('div'); };
  var look = function () {
    var line = (/\bRun (r\d+)/.exec((document.querySelector('#titlebar .sub') || {}).textContent || '') || [])[1] || null;
    var heads = Array.prototype.map.call(shown('steps').querySelectorAll('.card-head b'), function (b) { return b.textContent; });
    var box = shown('moreLimits').querySelector('.own-limit .verdict'), card = document.querySelector('#tiles .pc .fv');
    samples.push({ line: line, res: (QA.S.results.thd || {}).runId || null, peaks: heads.indexOf('Other peaks') >= 0,
                   harmonics: heads.some(function (h) { return /^Harmonics/.test(h); }), box: box ? box.textContent : null,
                   card: card ? card.textContent : null, cards: document.querySelectorAll('#tiles .pc').length,
                   views: document.querySelectorAll('#graphHead [data-set="thd.view"]').length,
                   drag: /drag its handle/.test(shown('moreLimits').textContent), hints: /shows as/.test((document.getElementById('panels') || {}).textContent || '') && !QA.resultsOn('thd') });
  };
  for (var k = 0; k < 4; k++) {
    var to = ids[k % ids.length];
    await HOLD;
    QA.post('/api/v1/runs/' + to + '/open', { wait: false });
    await until(function () { return QA.S.server.current.thd === to; });
    for (var i = 0; i < 4; i++) { look(); await new Promise(function (r) { requestAnimationFrame(function () { r(); }); }); }
    await LET_GO;
    await until(function () { return (QA.S.results.thd || {}).runId === to && document.querySelector('#tiles .pc'); });
    look();
  }
  await LET_GO;
  return samples;
""".replace("LET_GO", LET_GO).replace("HOLD", HOLD)


def test_while_runs_are_switched_nothing_under_the_run_line_is_another_run_s(browser, served, monkeypatch):
    ctl, srv, ids, gate = served
    import app.present as PR
    real = PR.present

    def held(*a, **k):                                    # (each answer of a page waits for the page's word)
        assert gate.wait(60)
        return real(*a, **k)
    gate.set()
    monkeypatch.setattr(PR, "present", held)
    samples = browser.run(srv.url + "/", 1440, 900, READY, [{"eval": _async(SWITCH.replace("IDS", repr(ids)))}], timeout=180)[0]
    between = [s for s in samples if s["line"] and s["line"] != s["res"]]
    assert len(between) >= 4, samples                     # the moments between two runs were sampled, each switch
    for s in samples:
        if s["line"] != s["res"]:
            assert not s["peaks"] and not s["harmonics"] and s["box"] is None and s["cards"] == 0, s
            assert s["views"] == 0 and not s["drag"] and not s["hints"], s
        if s["box"] is not None and s["card"] is not None:
            assert s["box"] == s["card"], s               # one wording for the verdict, in the box and on the card


OVERLAYS = UNTIL + r"""
  var settled = function () {
    var st = {};
    document.querySelectorAll('#graphHead [data-act="overlay-remove"]').forEach(function (b) { st[b.dataset.id] = { state: b.dataset.ov, text: b.textContent }; });
    var ks = Object.keys(st);
    return ks.length === __N__ && ks.every(function (k) { return ['drawn', 'none', 'failed'].indexOf(st[k].state) >= 0; }) ? st : null;
  };
  var laid = function () { var M = QA.graph.model(); return M ? M.series.filter(function (s) { return String(s.color).indexOf('--ov') === 0; }).length : -1; };
  var first = await until(settled), n0 = laid();
  // an overlay fetched again (after a change): its legend says it is on its way, and the graph never keeps its old trace
  var id = Object.keys(first).filter(function (k) { return first[k].state === 'drawn'; })[0];
  QA.S.overlayData[id] = Object.assign({}, QA.S.overlayData[id], { loading: 'a change since' });
  QA.render(); QA.renderNow();
  var during = { state: document.querySelector('#graphHead [data-id="' + id + '"]').dataset.ov, laid: laid() };
  delete QA.S.overlayData[id].loading;
  QA.graph.invalidate(); QA.render(); QA.renderNow();
  // the page put to "analysed again" with its analysis held: the overlay is fetched again; said read, not drawn
  QA.actions['present-mode']({ dataset: { v: 'analysed again' } });
  var reading = await until(function () { var b = document.querySelector('#graphHead [data-id="' + id + '"]'); return b && b.dataset.ov === 'reading' ? { text: b.textContent, laid: laid() } : null; });
  await LET_GO;
  var end = await until(function () { var s = settled(); return s && s[id].state === 'drawn' && laid() > 0 ? s : null; });
  return { first: first, n0: n0, during: during, reading: reading, end: end, laidEnd: laid() };
""".replace("LET_GO", LET_GO)


def test_an_overlay_ends_drawn_or_with_nothing_to_draw_and_why_and_is_never_drawn_with_an_earlier_analysis(browser, served, monkeypatch):
    ctl, srv, ids, gate = served
    ctl.session.update_run(ids[1], results=None)          # a run whose record keeps no curves
    ctl.set_overlays("thd", [ids[0], ids[1]])
    gate.clear()
    _hold_analysis(monkeypatch, gate)
    got = browser.run(srv.url + "/", 1440, 900, READY, [{"eval": _async(OVERLAYS.replace("__N__", "2"))}], timeout=180)[0]
    st = got["first"]
    assert st[ids[0]]["state"] == "drawn" and got["n0"] > 0, got
    assert st[ids[1]]["state"] == "none" and "nothing to draw in this view: its record keeps only its summary figures, no curves" in st[ids[1]]["text"], st
    assert got["during"] == {"state": "fetching", "laid": 0}, got["during"]                  # never its old trace
    assert got["reading"] and got["reading"]["laid"] == 0 and "reading its recording" in got["reading"]["text"], got
    assert got["end"] and got["end"][ids[0]]["state"] == "drawn" and got["laidEnd"] > 0, got


# the plotted ordinate of the tone, for the run on show and for an overlay, against the figure each is said with
ORDINATE = r"""
(function () {
  var M = QA.graph.model(), peak = function (s) { var g = s.g, v = Math.max.apply(null, g.Lmx) / 10; return v + (s.off || 0); };
  var main = M.series.filter(function (s) { return s.type === 'cols' && s.c === 'L' && String(s.color).indexOf('--ov') !== 0; })[0];
  var ov = M.series.filter(function (s) { return s.type === 'cols' && s.c === 'L' && String(s.color).indexOf('--ov') === 0; })[0];
  var card = Array.prototype.find.call(document.querySelectorAll('#tiles .pc'), function (e) { return e.dataset.fig === 'level'; });
  return { main: main ? peak(main) : null, ov: ov ? peak(ov) : null, card: card ? card.textContent : '',
           flags: ((document.querySelector('#titlebar .run-flags') || {}).textContent || ''), note: ((document.querySelector('#tiles .pc-page-note') || {}).textContent || ''),
           hint: M.hint };
})()
"""


def test_a_past_run_and_its_overlay_are_drawn_with_the_external_gain_their_figures_are_said_with(browser, served):
    ctl, srv, ids, gate = served
    main, other = ids[0], ids[2]
    rec = ctl.session.run_record(main)
    rec["settings"]["thd"]["extGain"] = 6.0               # measured through +6 dB (its readings are the analyzer's own)
    ctl.session.update_run(main, settings=rec["settings"])
    ctl.open_run(main)
    ctl.patch_settings({"thd": {"extGain": 6.0}})
    ctl.set_analysis("thd", "as measured")
    ctl.set_overlays("thd", [other])                      # an overlay measured with none
    lvA = ctl.session.run_record(main)["results"]["channels"]["L"]["level"]
    lvB = ctl.session.run_record(other)["results"]["channels"]["L"]["level"]
    got = browser.run(srv.url + "/", 1440, 900, READY + " && (QA.S.overlayData['" + other + "'] || {}).res", [{"eval": ORDINATE}])[0]
    assert abs(got["main"] - (lvA - 6.0)) < 0.5, (got, lvA)                # the spectrum less its own +6 dB
    assert abs(got["ov"] - lvB) < 0.5, (got, lvB)                          # the overlay with ITS 0 dB, not the run's 6
    assert ("−" if lvA - 6 < 0 else "") + f"{abs(lvA - 6.0):.3f}" in got["card"], (got, lvA)     # the card says the same
    assert "less the +6.0 dB external gain" in got["note"] and "less 6" in got["hint"], got
    # a run that kept no gain: drawn at the analyzer's inputs (nothing was taken off), and said so
    rec["settings"]["thd"].pop("extGain")
    ctl.session.update_run(main, settings=rec["settings"])
    ctl.set_overlays("thd", [])
    ctl.open_run(main)
    got = browser.run(srv.url + "/", 1440, 900, READY, [{"eval": ORDINATE}])[0]
    assert abs(got["main"] - lvA) < 0.5 and "External gain: none kept, levels at the analyzer’s inputs" in got["flags"], (got, lvA)
    assert ("−" if lvA < 0 else "") + f"{abs(lvA):.3f}" in got["card"], got


LOAD = "(function () { return ((document.querySelector('#titlebar .run-flags') || {}).textContent || ''); })()"


def test_a_past_run_that_kept_no_load_says_its_watts_use_today_s(browser, served):
    ctl, srv, ids, gate = served
    rec = ctl.session.run_record(ids[2])
    rec["results"].pop("loadOhms", None)                  # a run saved before it kept its load
    ctl.session.update_run(ids[2], results=rec["results"])
    ctl.patch_settings({"thd": {"units": "W"}})
    ctl.open_run(ids[2])
    got = browser.run(srv.url + "/", 1440, 900, READY, [{"eval": LOAD}])[0]
    assert "Watts into today’s load, 8 Ω" in got, got
    ctl.patch_settings({"thd": {"units": "dBV"}})
    assert "Watts into" not in browser.run(srv.url + "/", 1440, 900, READY, [{"eval": LOAD}])[0]


# a page whose results keep failing: asked again at most a few times, never on every state poll; the readings' rows are
# asked without waiting for a read
LOOP = r"""
(async function () {
  var n = 0, readings = [], get = QA.get;
  QA.get = function (p, q) { if (/\/results\/thd$/.test(p)) n++; if (/\/readings$/.test(p)) readings.push(q || null); return get(p, q); };
  for (var i = 0; i < 14; i++) { QA.S.resultsKey.thd = null; await QA.syncResults('thd'); }
  var asked = n;
  QA.get = get;
  return { asked: asked, readings: readings };
})()
"""


def test_a_results_request_that_keeps_failing_is_not_asked_again_on_every_poll(browser, served, monkeypatch):
    ctl, srv, ids, gate = served
    real = ctl.results

    def failing(m, wait=True):
        if m == "thd" and not ctl.lock._is_owned():
            raise RuntimeError("cannot be read")
        return real(m, wait=wait)
    monkeypatch.setattr(ctl, "results", failing)
    ctl.set_view({"page": "noise"})
    ctl.set_view({"page": "thd"})
    got = browser.run(srv.url + "/", 1440, 900, "!!(window.QA && QA.S && QA.S.server && QA.page() === 'thd')", [{"eval": LOOP}])[0]
    assert 1 <= got["asked"] <= 7, got                    # asked, its five tries and the first, then nothing till it changes
    monkeypatch.setattr(ctl, "results", real)
    got = browser.run(srv.url + "/", 1440, 900, READY, [{"eval": "(function () { var r = []; var g = QA.get; QA.get = function (p, q) { if (/readings$/.test(p)) r.push(q || null); return g(p, q); }; QA.S.resultsKey.thd = null; return QA.syncResults('thd').then(function () { return new Promise(function (ok) { requestAnimationFrame(function () { ok(r); }); }); }); })()"}])[0]
    assert len(got) >= 1 and all(q and str(q.get("wait")) == "0" for q in got), got
