"""The one rule for a verdict (the fix round of 19 December 2026): saved results show the saved verdict, and none if
Limits were off then, everywhere; recalculated results are graded against today's limits and say so; a regrade is for
one showing of one run and never leaks. Also: 384 kHz capture follows the rate, and the hookup sheet starts nothing
after a Cancel. Demo mode only: the simulated analyzer; nothing plays."""
import html
import json
import re

import pytest

from app import limits as LM
from app import settings as ST
from app.client import Client
from app.controller import ApiError, Controller
from app.report import make_report
from app.server import AppServer
from app.store import Store
from test_window_js import window_js, window_js_async


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("Rule", {"dut": "none"})
    c.patch_settings({"analyzer": {"settle": 0.1}, "limits": {"on": True, "thd": -20.0}})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the rule test")
    yield c
    c.shutdown()


def _run(c, m="thd"):
    assert c.wait_job(c.run(m)["id"], 120)["state"] == "done"
    return c.current[m]


def test_a_regrade_belongs_to_one_showing_of_one_run(ctl):
    a = _run(ctl)
    b = _run(ctl)
    ctl.patch_settings({"limits": {"thd": -150.0}})
    with pytest.raises(ApiError) as e:                                     # a request for a run not on show: refused
        ctl.set_analysis("thd", "as measured", regrade=True, run=a)
    assert e.value.status == 409 and e.value.code == "not_on_show" and not ctl._regrade_run
    assert ctl.set_analysis("thd", "as measured", regrade=True, run=b)["gradedNow"] is True
    ctl.open_run(a)                                                        # another run on show, then back: ended
    ctl.open_run(b)
    assert ctl.results("thd")["gradedNow"] is False
    ctl.set_analysis("thd", "as measured", regrade=True, run=b)
    ctl.delete_run(b)
    ctl.restore_run(b)
    ctl.open_run(b)
    assert ctl.results("thd")["gradedNow"] is False                        # deleted and restored: ended
    ctl.set_analysis("thd", "as measured", regrade=True, run=b)
    ctl.set_analysis("thd", "analysed again")
    assert ctl.set_analysis("thd", "as measured")["gradedNow"] is False    # Recalculate, then Show as measured: ended


def test_a_regrade_that_cannot_be_made_says_so_and_leaves_nothing_armed(ctl):
    ctl.patch_settings({"noise": {"grade": "Level"}})
    _run(ctl, "noise")
    ctl.patch_settings({"noise": {"snrRef": -6.0}})                        # unused while the grade is the level: no matter
    ctl.set_analysis("noise", "analysed again")                            # (the change's analysis, let land, then put back)
    ctl.set_analysis("noise", "as measured")
    assert ctl.set_analysis("noise", "as measured", regrade=True, run=ctl.current["noise"])["gradedNow"] is True
    ctl.patch_settings({"noise": {"grade": "S/N against the reference"}})
    with pytest.raises(ApiError) as e:
        ctl.set_analysis("noise", "as measured", regrade=True, run=ctl.current["noise"])
    assert e.value.status == 409 and e.value.code == "regrade_needs_recalculate" and "Recalculate" in e.value.message
    assert "noise" not in ctl._regrade_run and not ctl.results("noise").get("gradedNow")


def test_a_saved_fail_stays_a_fail_where_a_retired_row_is_dropped():
    m = next(iter(ST.RETIRED_ROWS))
    gone = ST.RETIRED_ROWS[m][1][0]
    v = {"pass": False, "own": True, "perChannel": {"L": False}, "limitsOn": True,
         "more": [{"reading": gone, "ok": False, "state": "fail", "passes": {"L": False}}]}
    out = LM._without_retired_rows(m, v)
    assert out["pass"] is False and out["perChannel"] == {"L": False} and out["more"][0]["state"] == "not read"


def test_every_place_gives_the_saved_verdict_and_says_which_case(ctl, tmp_path):
    a = _run(ctl)                                                          # PASS against -20 dB, saved
    ctl.patch_settings({"limits": {"thd": -150.0}})
    b = _run(ctl)                                                          # FAIL against -150 dB, saved
    ctl.patch_settings({"limits": {"on": False}})
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        cl = Client(api_file=tmp_path / "api.json")
        rd = cl.readings("thd")
        assert rd["verdict"]["pass"] is False and rd["gradedNow"] is False and rd["analysis"] == "as measured"
        assert cl.request("GET", f"/api/v1/runs/{a}/results")["analysis"] == "analysed again"
        assert cl.request("GET", f"/api/v1/runs/{a}/results", query={"analysis": "measured"})["verdict"]["pass"] is True
        csv = cl.request("GET", f"/api/v1/runs/{a}/data.csv", raw=True).decode()
        assert "Recalculated" not in csv                                   # (as the window shows it: as measured)
        # the navigator: the saved verdict with Limits off now
        st = ctl.state()
        nav = window_js(tmp_path, "QA.S.results.thd = %s; QA.S.resultsKey.thd = QA.resultsKey(QA.S.server, 'thd'); return QA.shownVerdict('thd');"
                        % json.dumps(cl.results("thd")), st, cl.schema())
        assert nav is False
    finally:
        srv.stop()
    # a report as the window shows each run: a run not on show, as measured with its saved verdict
    ctl.patch_settings({"limits": {"on": True}})
    r = make_report(ctl, "csv", [a, b], analysis="now")
    assert sorted((g["runId"], g["grade"], g["basis"]) for g in r["grades"]) == [(a, "pass", "saved"), (b, "fail", "saved")]


MORE = """QA.S.results.thd = %s; QA.S.server.current.thd = QA.S.results.thd.runId; QA.S.server.settings.limits.on = true;
  QA.S.server.settings.moreLimits = %s; return QA.pages.moreLimits('thd');"""


def test_the_limits_card_shows_no_saved_outcome_of_limits_off_nor_against_a_changed_rule(ctl, tmp_path):
    ctl.patch_settings({"limits": {"on": False}})
    ctl.set_limit_rules([{"meas": "thd", "reading": "Gain", "min": -0.1, "max": 0.1}])
    _run(ctl)                                                              # saved with Limits off
    ctl.patch_settings({"limits": {"on": True}})
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        cl = Client(api_file=tmp_path / "api.json")
        res = cl.results("thd")
        assert res["verdict"]["limitsOn"] is False
        h = html.unescape(window_js(tmp_path, MORE % (json.dumps(res), json.dumps(ctl.settings.get("moreLimits"))), ctl.state(), cl.schema()))
        assert not re.search(r'class="verdict (pass|fail|marginal)"', h), h
        assert "not in its saved verdict: Regrade against current limits grades it" in h
    finally:
        srv.stop()


def test_384_capture_follows_the_rate_and_a_step_back_sends_both(tmp_path):
    s = ST.defaults()
    with pytest.raises(ST.SettingsError):                                  # the rate alone, capture Off: refused, as on main
        ST.validate_patch(s, {"analyzer": {"rate": 384000}}, capture_384=True)
    out = ST.validate_patch(s, {"analyzer": {"rate": 384000, "capture384": "On"}}, capture_384=True)
    back = ST.validate_patch(out, {"analyzer": {"rate": 48000}}, capture_384=True)
    assert back["analyzer"]["capture384"] == "Off" and back["analyzer"]["rate"] == 48000
    with pytest.raises(ST.Refused384):                                     # where the choice is greyed: refused, as before
        ST.validate_patch(back, {"analyzer": {"rate": 384000}}, capture_384=False)
    with pytest.raises(ST.SettingsError):                                  # both named, at odds: still refused
        ST.validate_patch(back, {"analyzer": {"rate": 384000, "capture384": "Off"}}, capture_384=True)


SHEET = """
  var started = []; var answer = null;
  QA.post = function (p, b) { if (/hookup\\/confirm/.test(p)) return new Promise(function (r) { answer = r; }); started.push(p); return Promise.resolve({}); };
  QA.settled = async function () {};
  var hk = QA.S.server.hookup;
  QA.S.ui.sheet = { action: 'run', meas: 'thd', checks: hk.checks.map(function () { return true; }), why: false, key: hk.key };
  var sh = QA.S.ui.sheet;
  var p = QA.actions['hookup-confirm']();
  for (var i = 0; i < 5; i++) await Promise.resolve();
  QA.actions['hookup-cancel']();                                           // dismissed while the confirmation is sent
  answer(Object.assign({}, hk, { confirmed: true }));
  await p;
  done({ started: started, open: !!QA.S.ui.sheet });"""


def test_the_hookup_sheet_starts_nothing_after_a_cancel(ctl, tmp_path):
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        cl = Client(api_file=tmp_path / "api.json")
        got = window_js_async(tmp_path, SHEET, ctl.state(), cl.schema())
    finally:
        srv.stop()
    assert got == {"started": [], "open": False}, got


HELD = """
  var sent = [];
  QA.set = function (g, k, v) { sent.push([g, k, v]); return Promise.resolve(true); };
  var hk = QA.S.server.hookup;
  QA.S.ui.sheet = { action: 'recipe', meas: 'thd', checks: hk.checks.map(function () { return false; }), why: false, key: hk.key, before: 'Warm it up.', beforeOk: false };
  var box = { tagName: 'INPUT', type: 'text', value: '30', dataset: { set: 'dac.warmupMin', unit: 'min' },
              closest: function (sel) { return /#sheet \\.conds/.test(sel) ? {} : null; } };
  var out = {};
  QA.S.ui.cancelHeld = Date.now(); QA.onFieldChange({ target: box });            // the mouse down on Cancel: the edit held
  out.held = sent.length === 0 && QA.S.ui.heldEdit === box;
  QA.actions['hookup-cancel']();                                           // Cancel clicked: dropped
  out.dropped = sent.length === 0 && !QA.S.ui.heldEdit && !QA.S.ui.sheet;
  QA.S.ui.sheet = { action: 'recipe', meas: 'thd', checks: [], why: false, key: hk.key, before: 'Warm it up.', beforeOk: false };
  QA.S.ui.cancelHeld = Date.now(); QA.onFieldChange({ target: box });
  QA.S.ui.cancelHeld = false; QA.onFieldChange({ target: QA.S.ui.heldEdit });   // let go elsewhere: saved after all
  out.saved = sent;
  done(out);"""


def test_a_warm_up_entry_survives_a_press_on_cancel_let_go_elsewhere(ctl, tmp_path):
    ctl.patch_settings({"dac": {"source": "Test files", "player": "This computer"}})
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        cl = Client(api_file=tmp_path / "api.json")
        got = window_js_async(tmp_path, HELD, ctl.state(), cl.schema())
    finally:
        srv.stop()
    assert got["held"] and got["dropped"] and got["saved"] and got["saved"][-1][:2] == ["dac", "warmupMin"], got


def test_an_older_run_saved_with_limits_off_whose_verdict_has_no_flag_shows_none(ctl, tmp_path):
    ctl.patch_settings({"limits": {"on": False}})
    rid = _run(ctl)                                                        # saved with Limits off
    p = ctl.session.path / "runs" / f"{rid}.json"
    rec = json.loads(p.read_text(encoding="utf-8"))
    assert rec["verdict"] and rec["verdict"].pop("limitsOn") is False      # as an older version saved it: no flag
    p.write_text(json.dumps(rec), encoding="utf-8")
    ctl.patch_settings({"limits": {"on": True}})
    ctl._measured_cache.clear()
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        cl = Client(api_file=tmp_path / "api.json")
        res = cl.results("thd")
        assert res["verdict"]["limitsOn"] is False                         # the flag on the copy returned, from its saved limits
        assert cl.request("GET", f"/api/v1/runs/{rid}/results", query={"analysis": "measured"})["verdict"]["limitsOn"] is False
        nav = window_js(tmp_path, "QA.S.results.thd = %s; QA.S.resultsKey.thd = QA.resultsKey(QA.S.server, 'thd'); return QA.shownVerdict('thd');"
                        % json.dumps(res), ctl.state(), cl.schema())
        assert nav in (None, False)
    finally:
        srv.stop()
    assert "limitsOn" not in json.loads(p.read_text(encoding="utf-8"))["verdict"]     # nothing stored is rewritten


HEAD = """QA.S.results.fr = %s; QA.S.server.current.fr = QA.S.results.fr.runId; QA.S.server.view.page = 'fr';
  QA.S.server.settings.fr.view = 'Gain'; document.getElementById('plot').clientWidth = 0; QA.graph.render('fr');
  return document.getElementById('graphHead').innerHTML;"""


def test_the_graph_says_the_saved_curve_outcome_only_beside_the_curve_it_was_graded_with(ctl, tmp_path):
    ctl.set_limit_curve("fr", {"name": "Flat ±3", "points": [[20, -3, 3], [20000, -3, 3]]})
    _run(ctl, "fr")                                                        # graded with Flat ±3: held
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        cl = Client(api_file=tmp_path / "api.json")
        res = cl.results("fr")
        assert res["verdict"]["curve"]["pass"] is True
        same = html.unescape(window_js(tmp_path, HEAD % json.dumps(res), ctl.state(), cl.schema()))
        assert "curve held" in same and "not the one in its saved verdict" not in same
        ctl.set_limit_curve("fr", {"name": "Tight", "points": [[20, -0.001, 0.001], [20000, -0.001, 0.001]]})
        res = cl.results("fr")                                             # the saved verdict, beside today's (other) curve
        other = html.unescape(window_js(tmp_path, HEAD % json.dumps(res), ctl.state(), cl.schema()))
        assert "curve held" not in other and "curve broken" not in other
        assert "the curve shown is not the one in its saved verdict" in other
    finally:
        srv.stop()


def test_a_regrade_ends_before_a_recalculation_s_read_starts_even_one_that_fails(ctl, monkeypatch):
    a = _run(ctl)
    ctl.patch_settings({"limits": {"thd": -150.0}})
    assert ctl.set_analysis("thd", "as measured", regrade=True, run=a)["gradedNow"] is True

    def unreadable(rid):
        raise OSError("gone")
    monkeypatch.setattr(ctl.session, "raw", unreadable)
    with pytest.raises(ApiError) as e:                                     # Recalculate, its read failing
        ctl.set_analysis("thd", "analysed again")
    assert e.value.code == "no_recording"
    got = ctl.results("thd")
    assert got["analysis"] == "as measured" and got["gradedNow"] is False and not ctl._regrade_run


def test_a_regrade_belongs_to_one_showing_also_in_the_project_opened_at_launch(tmp_path):
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("At launch", {"dut": "none"})
    c.patch_settings({"analyzer": {"settle": 0.1}, "limits": {"on": True, "thd": -20.0}})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the rule test")
    a, b = _run(c), _run(c)
    path = c.session.path
    c.shutdown()
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False, project=str(path))
    try:
        c.patch_settings({"limits": {"thd": -150.0}})
        assert c.current["thd"] == b
        assert c.set_analysis("thd", "as measured", regrade=True, run=b)["gradedNow"] is True
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the rule test")
        d = _run(c)                                                        # another run put on show, then deleted: b back
        c.delete_run(d)
        assert c.current["thd"] == b
        assert c.results("thd")["gradedNow"] is False and not c._regrade_run
    finally:
        c.shutdown()


def test_a_regrade_and_its_end_name_the_run_on_show_or_are_refused(ctl):
    a = _run(ctl)
    b = _run(ctl)
    ctl.patch_settings({"limits": {"thd": -150.0}})
    for on in (True, False):                                               # unnamed: refused, in plain words
        with pytest.raises(ApiError) as e:
            ctl.set_analysis("thd", "as measured", regrade=on)
        assert e.value.status == 400 and e.value.code == "bad_request" and "names the run" in e.value.message
    assert ctl.set_analysis("thd", "as measured", regrade=True, run=b)["gradedNow"] is True
    ctl.set_analysis("thd", "analysed again", wait=True)                   # (a recalculation on show)
    with pytest.raises(ApiError) as e:                                     # a stale end for another run: refused
        ctl.set_analysis("thd", "as measured", regrade=False, run=a)
    assert e.value.status == 409 and e.value.code == "not_on_show"
    assert ctl.results("thd")["analysis"] == "analysed again"              # (the page on show is not reset by it)


def test_a_refused_regrade_leaves_nothing_armed_and_a_dac_noise_run_ignores_the_analogue_grade(ctl):
    a = _run(ctl)
    b = _run(ctl)
    ctl.patch_settings({"limits": {"thd": -150.0}})
    assert ctl.set_analysis("thd", "as measured", regrade=True, run=b)["gradedNow"] is True
    with pytest.raises(ApiError):
        ctl.set_analysis("thd", "as measured", regrade=True, run=a)        # refused: the request cleared
    assert not ctl._regrade_run and ctl.results("thd")["gradedNow"] is False
    # a digital Noise & hum run does not read the analogue grade setting: changing it is no other rule for it
    snap = ST.defaults()
    snap["dac"]["source"] = next(iter(ST.DAC_DIGITAL))
    snap["noise"]["grade"] = "Level"
    ctl.patch_settings({"noise": {"grade": "S/N against the reference"}})
    assert ctl._other_rule("noise", snap) is False
    analogue = ST.defaults()
    analogue["noise"]["grade"] = "Level"
    assert ctl._other_rule("noise", analogue) is True


NAV_ON = """var st = QA.S.server, rid = st.current.thd, row = st.runs.filter(function (x) { return x.id === rid; })[0];
  row.verdict = true; row.limitsOn = true; delete row.passOn;
  var p = %s; p.verdict = { pass: true, limitsOn: true, perChannel: { L: true }, unsure: { R: 'its range straddles the limit' } };
  QA.S.results.thd = p; QA.S.resultsKey.thd = QA.resultsKey(st, 'thd');
  return [QA.shownVerdict('thd'), QA.shownPassOn('thd')];"""


def test_the_navigator_s_channels_come_from_the_saved_verdict_as_its_pass_does(ctl, tmp_path):
    _run(ctl)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        cl = Client(api_file=tmp_path / "api.json")
        res = cl.results("thd")
        # a recalculation's: not the saved verdict, the runs list's pass, on both channels
        got = window_js(tmp_path, NAV_ON % json.dumps(dict(res, analysis="analysed again")), ctl.state(), cl.schema())
        assert got == [True, None], got
        # (0.52.0, G-b) a regrade on its page: the navigator follows the page's verdict, so no reader sees two
        got = window_js(tmp_path, NAV_ON % json.dumps(dict(res, gradedNow=True)), ctl.state(), cl.schema())
        assert got[0] is True and got[1]["on"] == "L", got
        got = window_js(tmp_path, NAV_ON % json.dumps(res), ctl.state(), cl.schema())
        assert got[0] is True and got[1]["on"] == "L"                      # the saved verdict's own, partly
    finally:
        srv.stop()


def test_a_run_s_csv_never_joins_two_projects(ctl, monkeypatch):
    a_path = ctl.session.path
    rid = _run(ctl)                                                        # r0001 of the first project
    ctl.new_project("Other", {"dut": "none"})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the rule test")
    assert _run(ctl) == rid                                                # the other project's own r0001
    b_path = ctl.session.path
    ctl.open_project(str(a_path))
    real = ctl.run_results

    def switching(*a, **k):                                                # another project opened between its reads
        if ctl.session.path != b_path:
            ctl.open_project(str(b_path))
        return real(*a, **k)
    monkeypatch.setattr(ctl, "run_results", switching)
    with pytest.raises(ApiError) as e:
        ctl.run_csv(rid)
    assert e.value.status == 409 and e.value.code == "project_changed"


HOLD_PRE = ("var __ls = {}; document.addEventListener = function (k, f) { (__ls[k] = __ls[k] || []).push(f); };"
            " var __timers = []; setTimeout = function (f) { __timers.push(f); return __timers.length; };")
HOLD = """
  var started = [], answer = null, out = {};
  QA.post = function (p, b) { if (/hookup\\/confirm/.test(p)) return new Promise(function (r) { answer = r; }); started.push(p); return Promise.resolve({}); };
  QA.settled = async function () {};
  var hk = QA.S.server.hookup, onCancel = { closest: function (sel) { return /hookup-cancel/.test(sel) ? {} : null; } };
  var fire = function (k, e) { (__ls[k] || []).forEach(function (f) { f(e); }); };
  for (var k = 0; k < 2; k++) {
    started = [];
    QA.S.ui.sheet = { action: 'run', meas: 'thd', checks: hk.checks.map(function () { return true; }), why: false, key: hk.key };
    var p = QA.actions['hookup-confirm']();
    for (var i = 0; i < 5; i++) await Promise.resolve();
    fire('mousedown', { target: onCancel, button: 0 });                    // the mouse down on Cancel ...
    answer(Object.assign({}, hk, { confirmed: true }));                    // ... as the confirmation's answer comes
    for (var i = 0; i < 10; i++) await Promise.resolve();
    var waiting = started.length === 0 && !!QA.S.ui.sheet;                 // nothing starts while the press is held
    var n = __timers.length;
    fire('mouseup', {});
    if (k === 0) QA.actions['hookup-cancel']();                            // let go on Cancel: its click
    __timers.splice(n).forEach(function (f) { f(); });
    await p;
    out[k === 0 ? 'onCancel' : 'elsewhere'] = { waiting: waiting, started: started.length > 0, open: !!QA.S.ui.sheet };
  }
  done(out);"""


def test_the_hookup_sheet_held_down_on_cancel_starts_nothing_until_the_press_resolves(ctl, tmp_path):
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        cl = Client(api_file=tmp_path / "api.json")
        got = window_js_async(tmp_path, HOLD, ctl.state(), cl.schema(), pre=HOLD_PRE)
    finally:
        srv.stop()
    assert got["onCancel"] == {"waiting": True, "started": False, "open": False}, got      # released on Cancel: nothing runs
    assert got["elsewhere"] == {"waiting": True, "started": True, "open": False}, got      # released elsewhere: it goes on
