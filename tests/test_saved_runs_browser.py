"""Saved runs in a rendering browser (tests/browser.py), on the simulated analyzer: the window never waits on a run's
recording. While a run is analysed again (made slow by a test hook: its analysis waits for an event the test sets) the
window's state, another page and back answer at once and the page says it is being analysed again, the last analysis
shown meanwhile; while runs are switched quickly, everything under the run line is the run it names, or nothing; an
overlay ends drawn or with nothing to draw in the view and why, and is never drawn with an analysis other than the one
its legend says; a past run is drawn with the external gain it was measured through, and one that kept none says it
uses today's."""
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
def served(tmp_path):
    """Three Level & distortion runs of a simulated amplifier, the last on show, the limits on."""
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
    yield ctl, srv, ids
    ctl.shutdown()
    srv.stop()


def _hold(monkeypatch, gate):
    from app import engine as E
    real = E.ANALYSE["thd"]

    def slow(raw, s):
        assert gate.wait(60), "never let go"
        return real(raw, s)
    monkeypatch.setitem(E.ANALYSE, "thd", slow)


READY = "!!(window.QA && QA.S && QA.S.results && QA.S.results.thd && QA.page() === 'thd' && document.querySelector('#tiles .pc'))"
RUN_OF_LINE = "((/\\bRun (r\\d+)/.exec((document.querySelector('#titlebar .sub') || {}).textContent || '') || [])[1] || null)"

# a setting that touches the analysis changed from the window while the run's recording is read slowly: the state, another
# page and back, every few hundred ms; what the page says meanwhile; then (the test lets the read go) the new analysis
RESPONSIVE = r"""
(async function () {
  var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  QA.set('thd', 'win', 'Flat top');
  var worst = 0, busySeen = false, lineSeen = '', navs = [];
  for (var i = 0; i < 12; i++) {
    var t0 = performance.now();
    await QA.get('/api/v1/state');
    worst = Math.max(worst, performance.now() - t0);
    var b = document.querySelector('#tiles .mode-busy');
    if (b) { busySeen = true; lineSeen = (document.querySelector('#tiles .cards-bar') || {}).textContent || ''; }
    if (i === 4 || i === 6) {
      var to = i === 4 ? 'noise' : 'thd', t1 = performance.now();
      document.querySelector('#nav [data-act=nav][data-page="' + to + '"]').click();
      while (QA.page() !== to && performance.now() - t1 < 5000) await sleep(20);
      navs.push(Math.round(performance.now() - t1));
    }
    await sleep(150);
  }
  return { worst: Math.round(worst), busy: busySeen, bar: lineSeen, navs: navs, run: RUN_LINE };
})()
""".replace("RUN_LINE", "(document.querySelector('#titlebar .sub') || {}).textContent || ''")
SETTLED = r"""
(async function () {
  var t0 = performance.now();
  while (performance.now() - t0 < 20000 && ((QA.S.server.reading || []).length || !document.querySelector('#tiles .mode-on'))) await new Promise(function (r) { setTimeout(r, 100); });
  return { busy: !!document.querySelector('#tiles .mode-busy'), on: ((document.querySelector('#tiles .mode-on') || {}).textContent || ''), reading: (QA.S.server.reading || []).length };
})()
"""


def test_the_window_answers_while_a_run_is_analysed_again_and_says_so_in_place(browser, served, monkeypatch):
    ctl, srv, ids = served
    ctl.set_analysis("thd", "analysed again")            # (analysed again under today's settings first: not held)
    gate = threading.Event()
    _hold(monkeypatch, gate)
    let_go = threading.Timer(6.0, gate.set)
    let_go.start()
    try:
        out = browser.run(srv.url + "/", 1440, 900, READY, [{"eval": RESPONSIVE}, {"eval": "(function () { return true; })()"}])
        gate.set()
        after = browser.run(srv.url + "/", 1440, 900, READY, [{"eval": SETTLED}])
    finally:
        gate.set()
        let_go.cancel()
    got = out[0]
    assert got["worst"] < 1000, got                     # the state answered at once, every time, while it was read
    assert all(n < 1500 for n in got["navs"]), got       # another page and back
    assert got["busy"] and "Analysing its recording again" in got["bar"] and "showing the analysis before meanwhile" in got["bar"], got
    assert "being analysed again" in got["run"], got["run"]
    assert after[0] == {"busy": False, "on": "Analysed again under today’s settings", "reading": 0}, after[0]


# runs switched quickly from the window while each run's answer is slow to come (a test hook on the presentation): at
# every sampled moment, whatever is under the run line is the run it names, or nothing
SWITCH = r"""
(async function () {
  var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  var ids = IDS, samples = [], t0 = performance.now(), k = 0, next = 0;
  while (performance.now() - t0 < 6000) {
    if (performance.now() >= next && k < 9) { QA.post('/api/v1/runs/' + ids[k % ids.length] + '/open', { wait: false }); k++; next = performance.now() + 450; }
    var line = (/\bRun (r\d+)/.exec((document.querySelector('#titlebar .sub') || {}).textContent || '') || [])[1] || null;
    var shown = function (id) { var e = document.getElementById(id); return e && !e.classList.contains('hidden') ? e : document.createElement('div'); };
    var heads = Array.prototype.map.call(shown('steps').querySelectorAll('.card-head b'), function (b) { return b.textContent; });
    var box = shown('moreLimits').querySelector('.own-limit .verdict'), card = document.querySelector('#tiles .pc .fv');
    samples.push({ line: line, res: (QA.S.results.thd || {}).runId || null, cur: QA.S.server.current.thd,
                   peaks: heads.indexOf('Other peaks') >= 0, harmonics: heads.some(function (h) { return /^Harmonics/.test(h); }),
                   box: box ? box.textContent : null, card: card ? card.textContent : null, cards: document.querySelectorAll('#tiles .pc').length });
    await sleep(40);
  }
  return samples;
})()
"""


def test_while_runs_are_switched_quickly_nothing_under_the_run_line_is_another_run_s(browser, served, monkeypatch):
    ctl, srv, ids = served
    import app.present as PR
    real = PR.present
    held = threading.Event()

    def slow(*a, **k):                                    # (each answer a little late: the moments between are sampled)
        held.wait(0.35)
        return real(*a, **k)
    monkeypatch.setattr(PR, "present", slow)
    out = browser.run(srv.url + "/", 1440, 900, READY, [{"eval": SWITCH.replace("IDS", repr(ids))}], timeout=180)
    samples = out[0]
    between = [s for s in samples if s["line"] and s["res"] and s["line"] != s["res"]]
    assert between, "no moment between two runs was sampled"
    for s in samples:
        if s["line"] != s["res"]:
            # the run line names a run whose results are not here yet: nothing of the run before under it
            assert not s["peaks"] and not s["harmonics"] and s["box"] is None and s["cards"] == 0, s
        if s["box"] is not None and s["card"] is not None:
            assert s["box"] == s["card"], s               # one wording for the verdict, in the box and on the card


OVERLAYS = r"""
(async function () {
  var t0 = performance.now(), states = {};
  while (performance.now() - t0 < 20000) {
    states = {};
    document.querySelectorAll('#graphHead [data-act="overlay-remove"]').forEach(function (b) { states[b.dataset.id] = { state: b.dataset.ov, text: b.textContent }; });
    var ids = Object.keys(states);
    if (ids.length === 2 && ids.every(function (k) { return ['drawn', 'none', 'failed'].indexOf(states[k].state) >= 0; })) break;
    await new Promise(function (r) { setTimeout(r, 100); });
  }
  var M = QA.graph.model();
  return { states: states, laid: M ? M.series.filter(function (s) { return String(s.color).indexOf('--ov') === 0; }).length : -1 };
})()
"""
# the page put to "analysed again" with its analysis held: the overlay is fetched again, analysed as the page now is;
# meanwhile it is said to be read and never drawn with the analysis it had
AGAIN = r"""
(async function () {
  var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  QA.actions['present-mode']({ dataset: { v: 'analysed again' } });
  var seen = [], t0 = performance.now();
  while (performance.now() - t0 < 3000) {
    var b = document.querySelector('#graphHead [data-act="overlay-remove"][data-id="ID"]'), M = QA.graph.model();
    seen.push({ state: b ? b.dataset.ov : null, text: b ? b.textContent : '', laid: M ? M.series.filter(function (s) { return String(s.color).indexOf('--ov') === 0; }).length : -1 });
    await sleep(100);
  }
  return seen;
})()
"""


def test_an_overlay_ends_drawn_or_with_nothing_to_draw_and_why_and_is_never_drawn_with_an_earlier_analysis(browser, served, monkeypatch):
    ctl, srv, ids = served
    ctl.session.update_run(ids[1], results=None)          # a run that kept no results (as a record can be)
    ctl.set_overlays("thd", [ids[0], ids[1]])
    out = browser.run(srv.url + "/", 1440, 900, READY, [{"eval": OVERLAYS}])
    st = out[0]["states"]
    assert st[ids[0]]["state"] == "drawn" and out[0]["laid"] > 0, out[0]
    assert st[ids[1]]["state"] == "none" and "nothing to draw in this view: it kept no results" in st[ids[1]]["text"], st
    assert "…" not in st[ids[1]]["text"]
    gate = threading.Event()
    _hold(monkeypatch, gate)
    let_go = threading.Timer(8.0, gate.set)
    let_go.start()
    try:
        seen = browser.run(srv.url + "/", 1440, 900, READY, [{"eval": OVERLAYS}, {"eval": AGAIN.replace("ID", ids[0])}, {"wait": 6000}, {"eval": OVERLAYS}], timeout=180)
    finally:
        gate.set()
        let_go.cancel()
    during, end = seen[1], seen[2]
    reading = [s for s in during if s["state"] == "reading"]
    assert reading and all(s["laid"] == 0 for s in reading), during      # said, and not drawn with the analysis before
    assert all("reading its recording" in s["text"] for s in reading)
    assert end["states"][ids[0]]["state"] == "drawn" and end["laid"] > 0, end


HINT = "(function () { var M = QA.graph.model(); return { hint: M ? M.hint : '', flags: ((document.querySelector('#titlebar .run-flags') || {}).textContent || ''), info: !!document.querySelector('#titlebar .run-flags .rf.today .info') }; })()"


def test_a_past_run_is_drawn_with_its_own_external_gain_and_one_that_kept_none_says_it_uses_today_s(browser, served):
    ctl, srv, ids = served
    ctl.patch_settings({"thd": {"extGain": 6.0}})
    ctl.set_analysis("thd", "as measured")                # (the run as measured: through the 0 dB it was measured with)
    out = browser.run(srv.url + "/", 1440, 900, READY, [{"wait": 500}, {"eval": HINT}])
    assert "external gain" not in out[0]["hint"] and "today" not in out[0]["flags"], out[0]
    rec = ctl.session.run_record(ids[2])
    rec["settings"]["thd"].pop("extGain")                 # a run saved before it kept one
    ctl.session.update_run(ids[2], settings=rec["settings"])
    ctl.open_run(ids[2])
    out = browser.run(srv.url + "/", 1440, 900, READY, [{"wait": 500}, {"eval": HINT}])
    assert "less 6.0 dB external gain" in out[0]["hint"] or "less 6 dB external gain" in out[0]["hint"], out[0]
    assert "External gain: today’s, +6.0 dB" in out[0]["flags"] and out[0]["info"], out[0]
