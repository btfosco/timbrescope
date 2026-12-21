"""A run's verdict is the one saved with it (the owner and two outside engineers, 19 December 2026): its card, its page
and its report show the verdict saved when it was measured (none if Limits were off then), whatever the limits are
now. "Regrade against current limits" on its page grades it against today's limits on request, shown as such and
never saved; "Show the saved verdict" puts the saved one back. Demo mode only: the simulated analyzer."""
import html
import re
from pathlib import Path

import pytest

from app.controller import Controller
from app.report import make_report
from app.store import Store
from test_window_js import window_js


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("Saved verdicts", {"dut": "none"})
    c.patch_settings({"analyzer": {"settle": 0.1}, "limits": {"on": True, "thd": -20.0}})      # a loopback passes this
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the saved verdict test")
    assert c.wait_job(c.run("thd")["id"], 120)["state"] == "done"
    yield c
    c.shutdown()


def test_the_page_shows_the_saved_verdict_whatever_the_limits_now_and_today_s_only_on_request(ctl):
    rid = ctl.current["thd"]
    saved = ctl.session.run_record(rid)["verdict"]
    assert saved["pass"] is True and saved["limitsOn"] is True
    ctl.patch_settings({"limits": {"thd": -150.0}})                     # tightened after the run: it would fail now
    got = ctl.results("thd")
    assert got["verdict"]["pass"] is True and got["gradedNow"] is False and got["present"]["grade"]["inForce"]
    ctl.patch_settings({"limits": {"on": False}})                       # Limits off now: the saved verdict all the same
    got = ctl.results("thd")
    assert got["verdict"]["pass"] is True and got["present"]["grade"]["inForce"]
    ctl.patch_settings({"limits": {"on": True}})
    got = ctl.set_analysis("thd", "as measured", regrade=True, run=ctl.current["thd"])          # on request: today's, said so
    assert got["gradedNow"] is True and got["verdict"]["pass"] is False and got["present"]["grade"]["inForce"]
    assert ctl.results("thd")["gradedNow"] is True                      # it stays so while that run is on show
    assert ctl.session.run_record(rid)["verdict"] == saved              # and nothing stored changed
    assert next(r for r in ctl.state()["runs"] if r["id"] == rid)["verdict"] is True
    got = ctl.set_analysis("thd", "as measured", regrade=False, run=ctl.current["thd"])         # Show the saved verdict
    assert got["gradedNow"] is False and got["verdict"]["pass"] is True
    ctl.set_analysis("thd", "as measured", regrade=True, run=ctl.current["thd"])
    assert ctl.wait_job(ctl.run("thd")["id"], 120)["state"] == "done"   # another run on show: its own saved verdict
    assert ctl.results("thd")["gradedNow"] is False and ctl.results("thd")["verdict"]["pass"] is False
    ctl.open_run(rid)
    assert ctl.results("thd")["gradedNow"] is False and ctl.results("thd")["verdict"]["pass"] is True
    with pytest.raises(Exception):
        ctl.set_analysis("thd", "as measured", regrade="yes")


def test_a_run_saved_with_limits_off_shows_none_and_the_report_gives_the_saved_verdict(ctl):
    rid = ctl.current["thd"]
    ctl.patch_settings({"limits": {"on": False}})
    assert ctl.wait_job(ctl.run("thd")["id"], 120)["state"] == "done"
    off = ctl.current["thd"]
    ctl.patch_settings({"limits": {"on": True}})
    got = ctl.results("thd")
    assert got["verdict"]["limitsOn"] is False and not got["present"]["grade"]["inForce"] and got["gradedNow"] is False
    ctl.patch_settings({"limits": {"thd": -150.0}})
    ctl.open_run(rid)
    ctl.set_analysis("thd", "as measured", regrade=True, run=ctl.current["thd"])
    # (0.52.0: regraded in the window, the report gives today's verdict and says so, as the window does; shown with its
    # saved verdict, the saved one)
    r = make_report(ctl, "csv", [rid], analysis="now")
    assert [(g["runId"], g["grade"], g["basis"]) for g in r["grades"]] == [(rid, "fail", "today")]
    ctl.set_analysis("thd", "as measured", regrade=False, run=rid)
    r = make_report(ctl, "csv", [rid], analysis="now")
    assert [(g["runId"], g["grade"], g["basis"]) for g in r["grades"]] == [(rid, "pass", "saved")]
    text = "".join(Path(f).read_text(encoding="utf-8") for f in r["files"])
    assert not re.search(r"\bgraded again\b", text)
    assert not make_report(ctl, "csv", [off], analysis="measured")["grades"]      # saved with Limits off: none


BAR = """QA.S.results.thd = %s; QA.S.server.current.thd = QA.S.results.thd.runId; QA.S.server.settings.limits.on = %s;
  var h = QA.tiles('thd'); var bar = (h.match(/<div class="cards-bar">([\\s\\S]*?)<\\/div><\\/div>/) || [])[1] || '';
  return bar;"""


def test_the_page_offers_the_regrade_and_says_what_it_shows(tmp_path, ctl):
    import json
    from app.server import AppServer
    from app.client import Client
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        schema = Client(api_file=tmp_path / "api.json").schema()
        saved = ctl.results("thd")
        bar = html.unescape(window_js(tmp_path, BAR % (json.dumps(saved), "true"), ctl.state(), schema))
        assert re.search(r'data-act="present-regrade" data-v="on"[^>]*>Regrade against current limits</button>', bar), bar
        assert "Graded against today’s limits" not in bar
        # with Limits off there is nothing to regrade against
        assert "present-regrade" not in window_js(tmp_path, BAR % (json.dumps(saved), "false"), ctl.state(), schema)
        ctl.patch_settings({"limits": {"thd": -150.0}})
        now = ctl.set_analysis("thd", "as measured", regrade=True, run=ctl.current["thd"])
        bar = html.unescape(window_js(tmp_path, BAR % (json.dumps(now), "true"), ctl.state(), schema))
        assert "Graded against today’s limits" in bar and re.search(r'data-act="present-regrade" data-v="off"[^>]*>Show the saved verdict</button>', bar)
    finally:
        srv.stop()
