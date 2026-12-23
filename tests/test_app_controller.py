import copy
import numpy as np
import time

import pytest

from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from qa403 import protocol as P
from qa403 import sweep as SW

QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 16384, "level": -6.0, "range": 6},
         "fr": {"len": 65536, "level": -6.0, "range": 6}, "noise": {"fft": 8192, "range": 0},
         "tvf": {"pts": "1", "fft": 8192, "level": -10.0, "settle": None},
         "tvl": {"from": -30, "to": -10, "step": 10, "fft": 8192}}


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    c.new_project("Test")
    c.patch_settings(QUICK)
    c.connect()
    yield c
    c.shutdown()


def confirm(c):
    n = len(c.hookup_info()["checks"])
    return c.confirm_hookup([True] * n, by="test")


def finish(c, job):
    j = c.wait_job(job["id"], 60)
    assert j["state"] == "done", j
    return j


def test_connect_and_calibration(ctl):
    st = ctl.status()
    assert st["connected"] and st["demo"] and st["rate"] == 48000 and not st["armed"]
    cal = ctl.calibration()
    assert len(cal["inputs"]) == 8 and len(cal["outputs"]) == 4


def test_connecting_at_a_rate_that_is_not_one_is_refused_and_lets_go_of_nothing(ctl):
    with pytest.raises(ApiError) as e:
        ctl.connect(rate=44100)
    assert e.value.status == 400 and e.value.code == "invalid_setting" and e.value.extra == {"group": "analyzer", "key": "rate"}
    assert ctl.status()["connected"] and ctl.status()["rate"] == 48000          # it used to answer 500 with the analyzer let go


def test_no_tone_without_the_hookup_and_the_confirmation_follows_the_wiring(ctl):
    with pytest.raises(ApiError) as e:
        ctl.run("thd")
    assert e.value.code == "hookup_not_confirmed"
    with pytest.raises(ApiError) as e:
        ctl.confirm_hookup([True, True], by="test")
    assert e.value.code == "hookup_incomplete"
    assert confirm(ctl)["confirmed"]
    ctl.patch_settings({"path": {"chan": "Left"}})
    assert not ctl.hookup_info()["confirmed"]                          # another hookup: ask again
    with pytest.raises(ApiError):
        ctl.run("thd")
    ctl.patch_settings({"path": {"chan": "Both"}})
    assert not ctl.hookup_info()["confirmed"]                          # put back: the lapsed confirmation stays lapsed
    with pytest.raises(ApiError):
        ctl.run("thd")
    assert confirm(ctl)["confirmed"]                                   # only a new confirmation brings it back
    finish(ctl, ctl.run("noise"))                                      # no tone: no hookup needed either way


def test_a_run_its_results_and_both_kinds_of_change(ctl):
    confirm(ctl)
    j = finish(ctl, ctl.run("thd"))
    rid = j["runIds"][0]
    r = ctl.results("thd")
    assert r["runId"] == rid and r["results"]["channels"]["L"]["fundamental"] == pytest.approx(-6.0, abs=0.02)
    assert r["verdict"]["metric"] == "THD+N" and r["changes"] == {"run": [], "applied": [], "limits": False, "extras": False}
    assert not ctl.status()["armed"]                                    # disarmed after the run
    out = ctl.patch_settings({"thd": {"win": "Flat top", "fft": 8192}})
    ch = out["changes"]["thd"]
    assert [c["key"] for c in ch["applied"]] == ["win"] and [c["key"] for c in ch["run"]] == ["fft"]
    assert ctl.results("thd")["results"]["window"] == "Flat top"        # worked out again from the recording
    ctl.revert("thd", "applied")
    assert ctl.settings["thd"]["win"] == "Hann" and ctl.results("thd")["results"]["window"] == "Hann"
    ctl.revert("thd", "run")
    assert ctl.settings["thd"]["fft"] == 16384 and ctl.all_changes()["thd"] == {"run": [], "applied": [], "limits": False, "extras": False}
    with pytest.raises(ApiError) as e:
        ctl.patch_settings({"thd": {"level": 3}})
    assert e.value.code == "invalid_setting"


def test_changes_say_when_the_limits_moved_since_the_run_on_show(ctl):
    # the runs list's verdict was graded against the limits kept with the run: `limits` says when today's differ (C2)
    confirm(ctl)
    finish(ctl, ctl.run("thd"))
    assert ctl.all_changes()["thd"]["limits"] is False
    ctl.patch_settings({"limits": {"thd": -50.0}})
    ch = ctl.all_changes()
    assert ch["thd"]["limits"] is True and ch["thd"]["applied"] == [] and ch["thd"]["run"] == []
    assert ctl.results("thd")["changes"]["limits"] is True
    ctl.patch_settings({"limits": {"thd": -100.0}})
    assert ctl.all_changes()["thd"]["limits"] is False
    ctl.patch_settings({"limits": {"on": not ctl.settings["limits"]["on"]}})
    assert ctl.all_changes()["thd"]["limits"] is True
    assert ctl.all_changes()["noise"]["limits"] is False                # nothing on show: nothing to compare with

def test_changes_say_when_what_analysis_takes_beside_the_page_s_settings_moved_since_the_run_on_show(ctl):
    # audit consistency-02-b6-1: the user weighting curve and the bench's mains frequency aren't the page's own settings,
    # yet the page analyses its run on show with today's: `extras` says when they differ from the run's kept ones, so
    # the window gives the runs list's verdict for it only while it is still the page's
    confirm(ctl)
    finish(ctl, ctl.run("thd"))
    assert ctl.all_changes()["thd"]["extras"] is False
    ctl.set_user_weighting("Raised", [[10.0, 80.0], [100000.0, 80.0]])
    ch = ctl.all_changes()["thd"]
    assert ch["extras"] is True and ch["applied"] == [] and ch["limits"] is False
    assert ctl.results("thd")["changes"]["extras"] is True
    finish(ctl, ctl.run("thd"))                                        # a run made with it: nothing moved since
    assert ctl.all_changes()["thd"]["extras"] is False
    mains = ctl.settings["noise"]["mains"]
    ctl.patch_settings({"noise": {"mains": 60.0 if float(mains) == 50.0 else 50.0}})
    assert ctl.all_changes()["thd"]["extras"] is True
    assert ctl.all_changes()["noise"]["extras"] is False               # nothing on show: nothing to compare with


def test_a_sequence_with_verdicts(ctl):
    confirm(ctl)
    j = finish(ctl, ctl.run_sequence(["thd", "noise", "fr"]))
    assert [r["measurement"] for r in j["results"]] == ["thd", "noise", "fr"]
    assert all(r["verdict"] is not None for r in j["results"]) and len(ctl.runs()) == 3
    ctl.patch_settings({"limits": {"thd": -200}})
    assert ctl.results("thd")["verdict"]["pass"] is True  # (changed on purpose, 0.44.0: the run on show keeps its saved verdict; today's limits grade it on request)
    assert ctl.set_analysis("thd", "as measured", regrade=True, run=ctl.current["thd"])["verdict"]["pass"] is False


def test_cancelling_a_sweep(ctl, monkeypatch):
    confirm(ctl)
    ctl.patch_settings({"tvf": {"pts": "12", "fft": 32768}})
    job = ctl.run("tvf")
    time.sleep(0.05)
    ctl.cancel_job(job["id"])
    j = ctl.wait_job(job["id"], 60)
    assert j["state"] == "cancelled" and not ctl.status()["armed"]


def test_live_mode(ctl):
    with pytest.raises(ApiError):
        ctl.live_start("thd")                                           # the hookup first
    confirm(ctl)
    ctl.patch_settings({"thd": {"fft": 8192}})
    ctl.live_start("thd")
    deadline = time.monotonic() + 10
    got = None
    while time.monotonic() < deadline and got is None:
        got = ctl.live_latest(0)
        time.sleep(0.02)
    assert got and got["channels"]["L"]["fundamental"] == pytest.approx(-6.0, abs=0.05)
    assert ctl.status()["armed"] and ctl.state()["analyzer"]["outputOn"].startswith("continuous mode")
    ctl.patch_settings({"thd": {"level": -12.0}})                       # a live change: the generator follows
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        got = ctl.live_latest(got["live"]["seq"]) or got
        if got["tone"]["dbv"] == -12.0:
            break
        time.sleep(0.02)
    assert got["channels"]["L"]["fundamental"] == pytest.approx(-12.0, abs=0.05)
    assert ctl.all_changes()["thd"] == {"run": [], "applied": [], "limits": False, "extras": False}       # live applies every change at once
    kept = ctl.live_keep()
    assert kept["id"].startswith("r") and ctl.results("thd")["runId"] == kept["id"]
    ctl.patch_settings({"path": {"chan": "Left"}})                      # a new hookup: live stops
    assert ctl.live is None and not ctl.status()["armed"] and "Continuous mode stopped" in ctl.error
    ctl.live_start("noise")                                             # no tone: no hookup needed
    ctl.live_stop()


def test_runs_overlays_sessions_and_waiting(ctl):
    confirm(ctl)
    a = finish(ctl, ctl.run("noise"))["runIds"][0]
    b = finish(ctl, ctl.run("noise"))["runIds"][0]
    assert ctl.results("noise")["runId"] == b
    ctl.open_run(a)
    assert ctl.results("noise")["runId"] == a and ctl.view["page"] == "noise"
    assert ctl.set_overlays("noise", [b])["overlays"] == [b]
    with pytest.raises(ApiError):
        ctl.set_overlays("thd", [b])
    ctl.delete_run(b)
    assert ctl.overlays["noise"] == [] and [r["id"] for r in ctl.runs()] == [a]
    rev = ctl.rev
    t0 = time.monotonic()
    assert ctl.wait(rev, 0.2) == rev and time.monotonic() - t0 >= 0.19   # nothing changed: waits out the timeout
    ctl.set_view({"page": "fr"})
    assert ctl.wait(rev, 5) > rev
    first = str(ctl.session.path)
    info = ctl.new_project("Second", {"dut": "device", "device": "Line stage"})
    assert info["name"] == "Second" and info["fields"]["device"] == "Line stage" and ctl.runs() == []
    assert not ctl.hookup_info()["confirmed"]
    ctl.open_project(first)
    assert [r["id"] for r in ctl.runs()] == [a] and ctl.results("noise")["runId"] == a
    assert len(ctl.projects()["projects"]) == 2 and ctl.projects()["recent"][0]["path"] == first


def test_a_live_analysis_change_reaches_the_window_at_once(tmp_path):
    """A setting the live view can apply without restarting (the window) is analysed again at once, under a new
    sequence number, so the window shows it without waiting for the next block."""
    import time as _t
    from app.controller import Controller
    from app.store import Store
    ctl = Controller(Store(tmp_path / "d"), demo=True, fake_realtime=True)
    ctl.new_project("Live")
    try:
        ctl.connect()
        ctl.confirm_hookup([True] * 4, by="test")
        ctl.patch_settings({"thd": {"fft": 8192}})
        ctl.live_start("thd")
        end = _t.monotonic() + 10
        while ctl.live_latest(0) is None and _t.monotonic() < end:
            _t.sleep(0.02)
        seq0 = ctl.live.seq
        ctl.patch_settings({"thd": {"win": "Flat top"}})
        got = ctl.live_latest(seq0)
        assert got is not None and got["window"] == "Flat top" and got["live"]["seq"] > seq0
    finally:
        ctl.shutdown()


def test_an_unplugged_analyzer_is_marked_gone_and_can_be_connected_again(tmp_path):
    from qa403.fake import FakeAnalyzer
    from app.controller import ApiError, Controller
    from app.store import Store
    fakes = []

    def factory():
        f = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, realtime=False)
        if not fakes:
            f.unplug_after_streams = 0                 # the first analyzer goes away during the first run
        fakes.append(f)
        return f
    ctl = Controller(Store(tmp_path / "d"), demo=True, fake_realtime=False, fake_factory=factory)
    ctl.new_project("Unplug")
    try:
        ctl.connect()
        ctl.patch_settings({"thd": {"fft": 16384, "xtalk": "Off", "range": 6}})
        ctl.confirm_hookup([True] * 4, by="test")
        job = ctl.wait_job(ctl.run("thd")["id"], 30)
        assert job["state"] == "failed" and "unplugged" in job["error"]
        st = ctl.status()
        assert st["connected"] is False and "unplugged" in st["error"] and st["outputOn"] is None
        import pytest
        with pytest.raises(ApiError) as e:
            ctl.run("thd")
        assert e.value.code == "not_connected"
        assert ctl.connect()["connected"] is True
        with pytest.raises(ApiError) as e:               # unplugging it withdrew the hookup: the bench isn't as confirmed
            ctl.run("thd")
        assert e.value.code == "hookup_not_confirmed" and st["reconnecting"] is False        # (demo mode: nothing is looked for)
        ctl.confirm_hookup([True] * 4, by="test")
        assert ctl.wait_job(ctl.run("thd")["id"], 30)["state"] == "done"
    finally:
        ctl.shutdown()


def test_a_lost_analyzer_is_looked_for_and_comes_back_by_itself(tmp_path):
    import time
    from qa403.fake import FakeAnalyzer
    from app.controller import ApiError, Controller
    from app.store import Store
    made = []

    def factory():
        n = len(made)
        f = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, realtime=False, present=n not in (1, 2))    # away for two tries
        if n == 0:
            f.unplug_after_streams = 0
        made.append(f)
        return f
    ctl = Controller(Store(tmp_path / "d"), demo=True, fake_realtime=False, fake_factory=factory, reconnect_demo=True)
    ctl.RECONNECT_EVERY_S = 0.05
    ctl.new_project("Back again")
    try:
        ctl.connect()
        ctl.patch_settings({"thd": {"fft": 16384, "xtalk": "Off", "range": 6}})
        ctl.confirm_hookup([True] * 4, by="test")
        job = ctl.wait_job(ctl.run("thd")["id"], 30)
        assert job["state"] == "failed" and "unplugged" in job["error"]
        t0 = time.monotonic()
        while not ctl.status()["connected"] and time.monotonic() - t0 < 10:
            st = ctl.status()
            if not st["connected"]:
                assert st["reconnecting"] and "looking for it" in st["error"]
            time.sleep(0.02)
        st = ctl.status()
        assert st["connected"] and not st["reconnecting"] and st["error"] is None and len(made) == 4      # the third try found it
        assert any("reconnected by itself" in e["text"] for e in ctl.log()) and not ctl.hookup_info()["confirmed"]
        import pytest
        with pytest.raises(ApiError) as e:
            ctl.run("thd")
        assert e.value.code == "hookup_not_confirmed"
        # turned off on the Analyzer page: a loss is only reported; and Disconnect stops the looking
        ctl.patch_settings({"analyzer": {"reconnect": "Off"}})
        with ctl.lock:
            ctl._lost(ctl.qa)
        assert not ctl.status()["reconnecting"] and "connect again" in ctl.status()["error"]
        ctl.patch_settings({"analyzer": {"reconnect": "On"}})
        ctl.RECONNECT_EVERY_S = 30.0
        ctl.connect()
        with ctl.lock:
            ctl._lost(ctl.qa)
        assert ctl.status()["reconnecting"]
        ctl.disconnect()
        assert not ctl.status()["reconnecting"] and ctl.status()["error"] is None
    finally:
        ctl.shutdown()


def test_projects_from_the_welcome_screen_to_delete(tmp_path):
    from app.controller import ApiError, Controller
    from app.store import Store
    store = Store(tmp_path / "d", config_dir=tmp_path / "cfg")
    a = Controller(store, demo=True, fake_realtime=False)
    assert a.session is None and a.state()["project"] is None and a.state()["runs"] == []   # the welcome screen
    a.connect()                                                         # the analyzer needs no project
    with pytest.raises(ApiError) as e:
        a.run("noise")
    assert e.value.code == "no_project"
    a.new_project("Amp rev A", {"dut": "device", "device": "EL84 amp"})
    a.patch_settings({"noise": {"fft": 8192}})
    assert a.wait_job(a.run("noise")["id"], 30)["state"] == "done"
    path = str(a.session.path)
    assert path.endswith("Amp rev A.qa403")
    with pytest.raises(ApiError) as e:
        a.new_project("Amp rev A")                                      # a name already taken is refused
    assert e.value.code == "project_exists"
    tpl = a.save_project_as("Amp rev B", include_runs=False)            # a template: settings and fields, no runs
    assert tpl["name"] == "Amp rev B" and tpl["runs"] == 0 and tpl["fields"]["device"] == "EL84 amp"
    assert a.settings["noise"]["fft"] == 8192
    a.close_project()
    assert a.session is None
    a.open_project(path)
    assert a.project_info()["runs"] == 1
    with pytest.raises(ApiError):
        a.delete_project("wrong name")
    a.delete_project("Amp rev A")
    assert a.session is None and not (tmp_path / "d" / "Amp rev A.qa403").exists()
    a.shutdown()
    b = Controller(store, demo=False, fake_realtime=False)
    assert b.session is None                                            # never reopens the last project by default
    assert [e["name"] for e in b.projects()["recent"]][0] == "Amp rev B"
    b.set_prefs({"openLastAtStart": True})
    c = Controller(store, demo=True, fake_realtime=False)
    assert c.session is not None and c.session.name == "Amp rev B" and c.settings["analyzer"]["demo"] is True
    d = Controller(store, demo=True, fake_realtime=False, project=str(tmp_path / "d" / "Amp rev B.qa403"))
    assert d.session.name == "Amp rev B"


def test_a_clipped_run_raises_a_warning_that_stays_until_cleared_or_the_next_run(tmp_path):
    from qa403.fake import FakeAnalyzer
    ctl = Controller(Store(tmp_path), demo=True, fake_realtime=False,
                     fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, realtime=False))
    ctl.new_project("Clips")
    ctl.patch_settings(QUICK)
    ctl.connect()
    confirm(ctl)
    ctl.patch_settings({"thd": {"range": 6, "level": -6.0, "fft": 8192, "xtalk": "Off"}})  # 20 dB of gain into +6 dBV: clips
    j = finish(ctl, ctl.run("thd"))
    r = ctl.results("thd")["results"]
    assert r["overloaded"]
    al = ctl.state()["alerts"]
    assert al["clipped"]["count"] == 1 and j["runIds"][0] in al["clipped"]["where"]
    time.sleep(0.2)
    assert ctl.state()["alerts"]["clipped"]["count"] == 1                   # it stays after the run, until something clears it
    # the next run starts: the warning left by the run before goes (the owner, 26 November), said in the log; the new
    # run's own clip raises it afresh
    j2 = finish(ctl, ctl.run("thd"))
    al = ctl.state()["alerts"]["clipped"]
    assert al["count"] == 1 and j2["runIds"][0] in al["where"]
    assert any(e["text"].startswith("Cleared as job " + j2["id"]) and "The input clipped" in e["text"] for e in ctl.log())
    ctl.patch_settings({"thd": {"range": "Auto"}})
    finish(ctl, ctl.run("thd"))
    assert "clipped" not in ctl.state()["alerts"]                          # a clean run starts with it cleared
    ctl.patch_settings({"thd": {"range": 6}})
    finish(ctl, ctl.run("thd"))
    with pytest.raises(ApiError):
        ctl.clear_alerts("wrong")
    assert ctl.clear_alerts("clipped") == {} and ctl.state()["alerts"] == {}
    ctl.patch_settings({"thd": {"range": 6}})
    ctl.live_start("thd")                                                    # live blocks raise it too
    t0 = time.time()
    while "clipped" not in ctl.state()["alerts"] and time.time() - t0 < 20:
        time.sleep(0.05)
    ctl.live_stop()
    assert "Level & distortion in continuous mode" in ctl.state()["alerts"]["clipped"]["where"]
    ctl.shutdown()


def test_live_peak_hold_accumulates_and_resets(ctl):
    ctl.patch_settings({"noise": {"fft": 4096, "avg": 2, "peak": "On"}})
    ctl.live_start("noise")
    t0 = time.time()
    got = None
    while time.time() - t0 < 20:
        got = ctl.live_latest(0)
        if got and got["live"]["peakBlocks"] >= 5:
            break
        time.sleep(0.05)
    sp = got["graph"]["spectrum"]
    assert got["live"]["peakBlocks"] >= 5 and all(p >= m for p, m in zip(sp["Lpk"], sp["Lmx"]))
    with ctl.lock:                                   # the simulator streams thousands of blocks a second: hold it still
        ctl.live_peak_reset()
        assert ctl.live.peak is None and ctl.live.peak_blocks == 0
    ctl.live_stop()
    with pytest.raises(ApiError):
        ctl.live_peak_reset()


def test_a_stepped_sweep_previews_each_step(ctl):
    confirm(ctl)
    j = finish(ctl, ctl.run("tvf"))
    rid = j["runIds"][0]
    n = len(ctl.results("tvf")["results"]["steps"])
    p = ctl.step_preview(rid, n - 1)
    assert p["i"] == n - 1 and p["n"] == n and p["f"] > 0 and not p["overloaded"]
    assert len(p["spectrum"]["Lmx"]) == p["spectrum"]["cols"] and p["waveform"]["trigger"]
    with pytest.raises(ApiError) as e:
        ctl.step_preview(rid, n)
    assert e.value.status == 404
    thd = finish(ctl, ctl.run("thd"))["runIds"][0]
    with pytest.raises(ApiError) as e:
        ctl.step_preview(thd, 0)
    assert e.value.status == 400


def test_notes_on_a_graph_and_png_export(ctl):
    from pathlib import Path
    confirm(ctl)
    rid = finish(ctl, ctl.run("thd"))["runIds"][0]
    notes = ctl.set_annotations(rid, [{"view": "Spectrum", "x": 1000.0, "y": -6.0, "text": " the tone "},
                                      {"view": "Waveform", "x": 1.5, "y": 0.2, "text": "a peak"}])
    assert notes[0]["text"] == "the tone" and ctl.results("thd")["annotations"] == notes
    assert ctl.run_record(rid)["annotations"] == notes                          # kept with the run, on disk too
    for bad in ([{"x": "a", "y": 1, "text": "t"}], [{"x": 1, "y": 1, "text": "  "}], [{"x": 1, "y": float("inf"), "text": "t"}],
                [{"x": 1, "y": 1, "text": "t"}] * 41, "nope"):
        with pytest.raises(ApiError):
            ctl.set_annotations(rid, bad)
    with pytest.raises(ApiError):
        ctl.set_annotations("r9999", [])
    pytest.importorskip("matplotlib")
    sizes = {}
    for theme in ("light", "dark", "bw"):
        out = ctl.export_png(rid, None, "Spectrum", theme)
        p = Path(out["path"])
        assert p.exists() and p.read_bytes()[:4] == b"\x89PNG" and p.parent.name == "graphs" and theme in p.name
        sizes[theme] = out["bytes"]
    assert ctl.export_png(None, "thd", "Waveform", "bw")["path"].endswith("_waveform_bw.png")   # the run on show
    with pytest.raises(ApiError):
        ctl.export_png(rid, None, "Spectrum", "sepia")
    from app.report import make_report
    rep = make_report(ctl, "pdf", [rid])
    assert Path(rep["files"][0]).stat().st_size > 10000
    assert ctl.set_annotations(rid, []) == [] and ctl.results("thd")["annotations"] == []


def test_the_report_builder_picks_runs_and_sections(ctl):
    pytest.importorskip("matplotlib")
    from pathlib import Path
    from app.report import make_report
    confirm(ctl)
    a = finish(ctl, ctl.run("thd"))["runIds"][0]
    b = finish(ctl, ctl.run("thd"))["runIds"][0]
    c = finish(ctl, ctl.run("fr"))["runIds"][0]
    assert make_report(ctl, "pdf", scope="all")["runs"] == [a, b, c]
    assert make_report(ctl, "pdf", scope="latest")["runs"] == [b, c]           # the newest of each measurement
    assert make_report(ctl, "pdf")["runs"] == [b, c]                            # the runs on show
    assert make_report(ctl, "pdf", [a])["runs"] == [a]
    full = make_report(ctl, "pdf", scope="all", sections={"log": True}, theme="bw", title="Line stage, unit 1")
    bare = make_report(ctl, "pdf", scope="all", sections={"graph": False, "settings": False, "cover": False})
    assert Path(full["files"][0]).stat().st_size > Path(bare["files"][0]).stat().st_size
    pages = lambda p: Path(p).read_bytes().count(b"/Type /Page\n") or Path(p).read_bytes().count(b"/Type /Page")  # noqa: E731
    assert pages(full["files"][0]) >= 5                                         # cover, 3 runs, the log
    both = make_report(ctl, "both", scope="latest")
    assert sum(f.endswith(".csv") for f in both["files"]) == 2 and both["files"][-1].endswith(".pdf")
    for kw in ({"fmt": "doc"}, {"scope": "some"}, {"theme": "sepia"}, {"sections": {"poems": True}}):
        with pytest.raises(ApiError):
            make_report(ctl, **dict({"fmt": "pdf"}, **kw))


def test_notes_and_the_trash(ctl, tmp_path):
    confirm(ctl)
    a = finish(ctl, ctl.run("thd"))["runIds"][0]
    b = finish(ctl, ctl.run("thd"))["runIds"][0]
    assert ctl.set_note(a, "  swapped V2 for a Mullard  ")["note"] == "swapped V2 for a Mullard"
    assert next(r for r in ctl.runs() if r["id"] == a)["note"] == "swapped V2 for a Mullard"
    assert ctl.run_record(a)["note"] == "swapped V2 for a Mullard"
    path = ctl.session.path
    ctl.delete_run(a)                                                   # to the trash: files moved, not gone
    assert not (path / "runs" / f"{a}.npz").exists() and (path / "trash" / f"{a}.npz").exists()
    assert [r["id"] for r in ctl.runs()] == [b] and [r["id"] for r in ctl.state()["trash"]] == [a]
    with pytest.raises(ApiError):
        ctl.run_record(a)
    info = ctl.restore_run(a)
    assert [r["id"] for r in ctl.runs()] == [a, b] and info["note"] == "swapped V2 for a Mullard"   # in order, note kept
    assert ctl.state()["trash"] == [] and ctl.run_results(a)["results"]["meas"] == "thd"            # analysable again
    ctl.delete_run(b)
    ctl.delete_run(a)
    assert ctl.current["thd"] is None
    ctl.restore_run(b)
    assert ctl.current["thd"] == b                                      # nothing was on show: the restored run is
    assert ctl.empty_trash() == {"deleted": 1}
    assert not (path / "trash" / f"{a}.json").exists() and ctl.state()["trash"] == []
    with pytest.raises(ApiError):
        ctl.restore_run(a)
    assert ctl.set_note(b, "")["note"] == ""
    with pytest.raises(ApiError):
        ctl.set_note("r9999", "x")


def test_setups_templates_and_project_archives(ctl, tmp_path):
    import json
    import zipfile
    ctl.patch_settings({"session": {"dut": "device", "device": "EL84 amp", "serial": "SN-7", "load": 8.0, "operator": "Sam"},
                        "thd": {"freq": 440.0, "fft": 65536}, "noise": {"avg": 16}})
    setup = ctl.setup()
    assert setup["format"] == "qa403-setup" and setup["settings"]["thd"]["freq"] == 440.0
    assert "serial" not in setup["settings"]["session"] and "name" not in setup["settings"]["session"]   # not the unit's identity
    p = ctl.export_setup(str(tmp_path / "el84"))["path"]
    held = json.loads(open(p).read())["settings"]                              # the file: every page, without the device's details
    assert p.endswith(".qa403setup.json") and "session" not in held and held["thd"]["freq"] == 440.0 and setup["settings"]["session"]["load"] == 8.0
    # a template, then a new project from it: the design carries over, the identity doesn't
    assert [t["name"] for t in ctl.save_template("EL84 amp")["templates"]] == ["EL84 amp"]
    ctl.new_project("EL84 amp, unit 2", template="EL84 amp")
    s2 = ctl.get_settings()
    assert s2["thd"]["freq"] == 440.0 and s2["session"]["device"] == "EL84 amp" and s2["session"]["load"] == 8.0
    assert s2["session"]["name"] == "EL84 amp, unit 2" and s2["session"]["serial"] != "SN-7"
    with pytest.raises(ApiError):
        ctl.new_project("unit 3", template="no such")
    # importing a file: what fits is applied, what doesn't is listed
    bad = dict(setup, settings=dict(setup["settings"], thd=dict(setup["settings"]["thd"], fft=12345, freq=1000.0), nonsense={"x": 1}))
    (tmp_path / "bad.json").write_text(json.dumps(bad))
    r = ctl.import_setup(str(tmp_path / "bad.json"))
    assert ctl.get_settings()["thd"]["freq"] == 1000.0 and any(i.startswith("thd.fft") for i in r["ignored"]) and "nonsense" in r["ignored"]
    with pytest.raises(ApiError):
        ctl.apply_setup({"settings": {}})
    assert ctl.delete_template("EL84 amp")["templates"] == []
    # a whole project as a zip, and back under a name of its own
    confirm(ctl)
    finish(ctl, ctl.run("thd"))
    z = ctl.export_project(str(tmp_path / "unit2"))["path"]
    assert z.endswith(".zip") and zipfile.ZipFile(z).namelist()[0].startswith("EL84 amp, unit 2.qa403/")
    info = ctl.import_project(z)
    assert info["name"] == "EL84 amp, unit 2" and info["runs"] == 1 and "(2)" in info["path"]
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("x.qa403/project.json", "{}")
        zf.writestr("x.qa403/../../escape.txt", "no")
    with pytest.raises(ApiError):
        ctl.import_project(str(evil))
    assert not (tmp_path / "escape.txt").exists()


def test_demo_devices_behave_like_their_kind(tmp_path):
    import numpy as np
    from qa403.dut import HighPass
    from qa403.fake import FakeAnalyzer
    # the coupling corner: -3 dB at its frequency, the same in chunks as whole
    fs, n = 48000, 48000
    x = np.sin(2 * np.pi * 8.0 * np.arange(n) / fs)
    hp = HighPass(8.0)
    y = hp.apply(x, fs)
    assert 20 * np.log10(np.std(y[n // 2:]) / np.std(x[n // 2:])) == pytest.approx(-3.01, abs=0.05)
    carry = {}
    yc = np.concatenate([hp.apply(x[i:i + 4096], fs, carry, "k") for i in range(0, n, 4096)])
    assert np.max(np.abs(yc - y)) < 1e-9
    # the knee: straight below it, then rounding off to the clip level
    f = FakeAnalyzer(dut_clip_v=10.0, dut_knee=0.75)
    assert f.dut_knee == 0.75
    ctl = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    ctl.new_project("Demo")
    ctl.patch_settings(QUICK)
    ctl.connect()
    ctl.patch_settings({"analyzer": {"demoDevice": "Push-pull amp"}})
    s = ctl.get_settings()["session"]
    assert s["dut"] == "device" and s["load"] == 8.0 and "EL84" in s["device"]       # the Project page follows
    confirm(ctl)
    ctl.patch_settings({"thd": {"drive": "Output watts", "outW": 1.0, "range": "Auto", "fft": 16384, "xtalk": "Off"},
                        "zout": {"pts": "3", "fft": 8192, "load2": 4.0}})
    finish(ctl, ctl.run("thd"))
    L = ctl.results("thd")["results"]["channels"]["L"]
    h = {x["n"]: x["dbc"] for x in L["harmonics"][:3]}
    assert L["watts"] == pytest.approx(1.0, rel=0.02) and h[3] > h[2] and -65 < L["thd"] < -50      # third first, ~0.1 %
    j = ctl.run("zout")
    t0 = time.time()
    while ctl.job_info(j["id"])["state"] == "running" and time.time() - t0 < 60:
        time.sleep(0.05)
    assert ctl.job_info(j["id"])["state"] == "waiting"
    ctl.continue_job(j["id"], by="test")                    # nobody swaps a simulated load: the simulation does it
    finish(ctl, j)
    assert ctl.results("zout")["results"]["channels"]["L"]["z1k"] == pytest.approx(1.1, abs=0.05)
    assert ctl._demo_stage.load_ohm == 8.0                   # and puts the first one back
    ctl.patch_settings({"analyzer": {"demoDevice": "Loopback"}})
    assert ctl.get_settings()["session"]["dut"] == "none"
    ctl.shutdown()



@pytest.mark.parametrize("device,level,session", [("Line stage", "0.5v", {"load": 10000.0, "rated": 1.0, "ratedUnit": "V"}),
                                                   ("Push-pull amp", "1v", {})])
def test_the_demo_swaps_its_load_only_at_the_output_impedance_step_s_own_stop(tmp_path, device, level, session):
    """The line-stage recipe on a simulated stage: the stops before Output impedance (an instruction, a question) leave the
    simulated load as it is, so the gain step reads the stage (it was refused at the ceiling once the first Continue had put
    the second load on); Output impedance's own stop swaps it, to that step's second load, and the project's goes back."""
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        ctl.new_project("Swap", {"dut": "device", "kind": "line-solid"})
        ctl.connect()
        ctl.patch_settings({"analyzer": {"demoDevice": device, "settle": 0.1}})
        if session:
            ctl.patch_settings({"session": session})
        stage = ctl._demo_stage
        first = stage.load_ohm
        confirm(ctl)
        job = ctl.run_recipe("line-solid", show=False, levels={"level": level})
        swaps = []
        for _ in range(20):
            j = ctl.wait_job(job["id"], 120)
            if j["state"] != "waiting":
                break
            asked = j["prompt"]
            assert stage.load_ohm == first, (device, asked.get("text"))      # nothing swapped before the step's own stop
            ctl.continue_job(job["id"], by="test")
            if asked.get("measurement") == "zout":
                swaps.append((asked["to"], stage.load_ohm))
        assert j["state"] == "done", j.get("error")
        rows = j["results"]
        assert [r["step"] for r in rows] == list(range(9)) and rows[1]["name"] == f"Gain and distortion at {level.replace('v', ' V')}"
        load = ctl.get_settings()["session"]["load"]
        assert swaps == [(10 * load, 10 * load)]                             # the step's second load: ten times the project's
        assert stage.load_ohm == load                                        # and the project's load is back on
        assert [r["graded"] for r in rows] == [True] * 4 + [False] + [True] * 4      # a sweep up to clipping isn't graded
    finally:
        ctl.shutdown()


def _amp_series(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Series", {"dut": "device"})
    c.patch_settings(QUICK)
    c.connect()
    c.patch_settings({"analyzer": {"demoDevice": "Push-pull amp", "settle": 0.1}})
    confirm(c)
    return c


def _through_series(c, job):
    """Carry a job through its stops, noting each: (what it asked, the simulated load before, after the Continue)."""
    stage, seen, progress = c._demo_stage, [], []
    for _ in range(20):
        j = c.wait_job(job["id"], 120)
        if j["state"] != "waiting":
            return j, seen, progress
        before = stage.load_ohm
        progress.append(j["progress"].get("recipe"))
        c.continue_job(job["id"], by="the series test")
        seen.append((j["prompt"].get("step") or j["prompt"].get("measurement"), before, stage.load_ohm))
    raise AssertionError("the series never ended")


def test_a_series_runs_the_steps_that_don_t_follow_the_level_once_and_the_load_swap_after_the_last_round(tmp_path):
    """Decisions W-03 and W-14: in a run at every level, a step whose settings come out the same in every round runs once,
    in the first round; one that changes the bench (Output impedance's second load) runs once, after the last round, so
    the first load never has to come back mid-series; an entry that comes to the same level as one before (2 V into 8 Ω
    is 0.5 W) is left out and said, and the series counts the rounds actually run."""
    c = _amp_series(tmp_path)
    try:
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "half", "choices": [
            {"id": "half", "label": "0.5 W", "short": "0.5 W", "watts": 0.5},
            {"id": "1w", "label": "1 W", "short": "1 W", "watts": 1.0},
            {"id": "2v", "label": "2 V", "short": "2 V", "volts": 2.0}]}}
        rid = c.save_recipe({"name": "Series check", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "noise", "name": "Noise", "settings": {"noise": {"fft": 8192}}},
            {"meas": "thd", "name": "Distortion at {level}", "settings": {"thd": {"drive": "Output watts", "outW": {"level": "W"},
                                                                                   "fft": 8192, "range": "Auto", "xtalk": "Off"}}},
            {"meas": "zout", "name": "Output impedance", "settings": {"zout": {"pts": "3", "fft": 8192, "load2": 4.0}}},
            {"meas": "fr", "name": "Response", "settings": {"fr": {"len": 65536, "level": -20.0}}}]}, None, "replace")["id"]
        job = c.run_recipe(rid, show=False, every="level")
        assert job["series"]["of"] == 2 and job["series"]["entries"] == ["0.5 W", "1 W"]
        assert job["series"]["skipped"] == [{"entry": "2 V", "same": "0.5 W"}]
        assert job["measurements"] == ["noise", "thd", "fr", "thd", "zout"]          # round 1: noise, thd, response; round 2: thd, then the swap
        j, seen, progress = _through_series(c, job)
        assert j["state"] == "done", j.get("error")
        assert seen == [("zout", 8.0, 4.0)]                                          # one swap, at the end: the first load never came back
        # (0.52.0: with the step's row in the table of the recipe's steps, and its status)
        assert progress == [{"name": "Series check", "stepName": "Output impedance", "round": 1, "rounds": 2, "level": "1 W",
                             "step": 3, "steps": 4, "status": "waiting for you"}]
        assert c._demo_stage.load_ohm == 8.0 and not c.hookup_info()["confirmed"]
        assert [(r["pass"], r["step"]) for r in j["results"]] == [(0, 0), (0, 1), (0, 3), (1, 1), (1, 2)]
        assert [r["load"] for r in j["results"]] == [8.0, 8.0, 8.0, 8.0, 8.0]
        runs = c.recipe_runs()[-2:]
        assert [s["state"] for s in runs[0]["steps"]] == ["done", "done", "once", "done"] and runs[0]["steps"][2]["round"] == 1
        assert [s["state"] for s in runs[1]["steps"]] == ["once", "done", "done", "once"]
        assert runs[1]["steps"][0]["round"] == 0 and runs[1]["steps"][3]["round"] == 0
        assert [r["state"] for r in runs] == ["done", "done"] and all(r["series"]["of"] == 2 for r in runs)
        assert j["recipe"]["note"] == "2 V was left out: on this project it comes to the same level as 0.5 W."
        start = next(e["text"] for e in c.log() if e.get("job") == j["id"] and e["text"].startswith("Sequence started"))
        assert "2 rounds of its 3 entries" in start and "steps that don't follow the level run once (3 of 4)" in start
        # a single run keeps the recipe's order: the swap comes third, as written
        confirm(c)
        job = c.run_recipe(rid, show=False, every=False)
        assert job["measurements"] == ["noise", "thd", "zout", "fr"] and "series" not in job
        j, seen, _ = _through_series(c, job)
        assert j["state"] == "done" and [r["step"] for r in j["results"]] == [0, 1, 2, 3]
    finally:
        c.shutdown()


def _stop_series(c, name, entries, thd_limit=None, noise_limit=None, zout_first=False):
    """A series of Distortion at the level (stopping on a failed limit where one is given), Noise and Output impedance
    (both run once), through its stops: (the job, its kept runs)."""
    steps = [{"meas": "thd", "name": "Distortion at {level}", "settings": {"thd": {"drive": "Output watts", "outW": {"level": "W"},
                                                                                   "fft": 8192, "range": "Auto", "xtalk": "Off"}}},
             {"meas": "noise", "name": "Noise", "settings": {"noise": {"fft": 8192}}},
             {"meas": "zout", "name": "Output impedance", "settings": {"zout": {"pts": "3", "fft": 8192, "load2": 4.0}}}]
    if thd_limit is not None:
        steps[0].update(limit=thd_limit, onFail="stop")
    if noise_limit is not None:
        steps[1].update(limit=noise_limit, onFail="stop")
    if zout_first:
        steps = [steps[2]] + steps[:2]
    levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
        {"id": f"e{k}", "label": f"{w:g} W", "short": f"{w:g} W", "watts": w} for k, w in enumerate(entries)]}}
    levels["level"]["default"] = "e0"
    rid = c.save_recipe({"name": name, "levels": levels, "session": {"dut": "device"}, "steps": steps}, None, "replace")["id"]
    confirm(c)
    j, _, _ = _through_series(c, c.run_recipe(rid, show=False, every="level"))
    assert j["state"] == "done", j.get("error")
    return j, [r for r in c.recipe_runs() if r["job"] == j["id"]]


def test_a_round_that_stops_before_a_step_run_once_hands_it_on_and_the_marks_name_the_round_that_ran_it(tmp_path):
    """W-03 with onFail stop: a step that doesn't follow the level, planned in a round that stopped before it, runs in
    the next round (before, it ran in none, and the other rounds' runs said it ran once in the round that stopped); the
    step run once after the last round still runs there when an earlier round got to it; a step run once that fails
    with stop would in every round, so every round stops there. A run's `once` names the round that ran it."""
    c = _amp_series(tmp_path)
    try:
        # the first round (0.1 mW, the lowest level, its THD+N the noise's) fails its limit and stops: Noise, planned
        # there, runs in the second (0.5 W)
        j, runs = _stop_series(c, "Stop first", [0.5, 0.0001], thd_limit=-55)
        assert [(r["pass"], r["step"]) for r in j["results"]] == [(0, 0), (1, 0), (1, 1), (1, 2)]
        assert [r["state"] for r in runs] == ["stopped", "done"]
        assert [(s["state"], s.get("round")) for s in runs[0]["steps"]] == [("done", None), ("not run", None), ("once", 1)]
        assert [s["state"] for s in runs[1]["steps"]] == ["done", "done", "done"]
        assert any(e["text"] == "Step 2, Noise, which runs once in the series, runs in round 2: round 1 stopped before it."
                   for e in c.log() if e.get("job") == j["id"])
        # the last round stops: Output impedance, at the end of it, still runs, the first round having got to it
        j, runs = _stop_series(c, "Stop last", [0.5, 4.0], thd_limit=-55)
        assert [(r["pass"], r["step"]) for r in j["results"]] == [(0, 0), (0, 1), (1, 0), (1, 2)]
        assert [r["state"] for r in runs] == ["done", "stopped"]
        assert [(s["state"], s.get("round")) for s in runs[0]["steps"]] == [("done", None), ("done", None), ("once", 1)]
        assert [(s["state"], s.get("round")) for s in runs[1]["steps"]] == [("done", None), ("once", 0), ("done", None)]
        assert runs[1]["note"].endswith("Step 3, Output impedance, which runs once at the end of the series, still ran: an earlier round got to it.")
        # every round stops: Noise is handed on to no round, Output impedance runs in none; no run says once
        j, runs = _stop_series(c, "Stop both", [4.0, 0.5], thd_limit=-200)
        assert [(r["pass"], r["step"]) for r in j["results"]] == [(0, 0), (1, 0)]
        assert [[s["state"] for s in r["steps"]] for r in runs] == [["done", "not run", "not run"]] * 2
        # Output impedance first in the recipe, at the end of the last round: the stop at a later step doesn't keep it out
        j, runs = _stop_series(c, "Zout first", [0.5, 4.0], thd_limit=-55, zout_first=True)
        assert [(r["pass"], r["step"]) for r in j["results"]] == [(0, 1), (0, 2), (1, 1), (1, 0)]
        assert [s["state"] for s in runs[1]["steps"]] == ["done", "done", "once"]
        # a step run once (Noise) fails with stop: it would in every round, so the second round stops there too
        j, runs = _stop_series(c, "Stop once", [0.5, 1.0], noise_limit=-200)
        assert [(r["pass"], r["step"]) for r in j["results"]] == [(0, 0), (0, 1), (1, 0)]
        assert [r["state"] for r in runs] == ["stopped", "stopped"]
        assert [[(s["state"], s.get("round")) for s in r["steps"]] for r in runs] == [
            [("done", None), ("done", None), ("not run", None)], [("done", None), ("once", 0), ("not run", None)]]
        assert runs[1]["note"] == ("Stopped at step 2, Noise, which runs once in the series: it failed its limit in round 1, "
                                   "and the sequence says to stop there.")
    finally:
        c.shutdown()


def _plan_of(c, rid):
    """A run at every level's plan, then the job cancelled before it asks anything."""
    confirm(c)
    job = c.run_recipe(rid, show=False, every="level")
    plan, once = list(c.jobs[job["id"]].plan), job["series"]["once"]
    c.cancel_job(job["id"])
    c.wait_job(job["id"], 60)
    return plan, once, job


def test_steps_that_drive_the_device_to_its_limits_run_once_after_the_last_round_and_a_step_s_series_places_it(tmp_path):
    """Round three, R3 as revised: a step that doesn't follow the level runs once, in the first round, in the recipe's
    order, unless it drives the device to its limits (a maximum output search; a level sweep, or intermodulation
    against level, that runs to a distortion stop, to the inputs' limit or the ceiling): those run once after the last
    round, in the recipe's order, as a step that changes the bench does. A step's `series` places it itself. With one
    round left (every entry the same level), the recipe's order stands, but for a step whose `series` is "last"."""
    c = _amp_series(tmp_path)
    try:
        sweep = {"fft": 8192, "step": 6.0, "plan": "Steps"}
        steps = [
            {"meas": "noise", "name": "Noise", "settings": {"noise": {"fft": 8192}}},                                        # 0: first
            {"meas": "thd", "name": "Distortion at {level}", "settings": {"thd": {"drive": "Output watts", "outW": {"level": "W"}, "fft": 8192}}},  # 1: every round
            {"meas": "tvl", "name": "To 3 %", "settings": {"tvl": dict(sweep, drive="Output volts", fromV=0.1, toV=2.0, stopAt=3)}},   # 2: last (a stop)
            {"meas": "tvl", "name": "To 2 V", "settings": {"tvl": dict(sweep, drive="Output volts", fromV=0.1, toV=2.0, stopAt="Off")}},  # 3: first
            {"meas": "maxout", "name": "Clipping", "settings": {"maxout": {"fft": 8192}}},                                   # 4: last
            {"meas": "imd", "name": "IMD", "settings": {"imd": {"mode": "Single", "level": -20.0}}},                          # 5: first
            {"meas": "imd", "name": "IMD to 1 %", "settings": {"imd": {"mode": "Sweep", "from": -40.0, "to": -20.0, "stopAt": 1}}},     # 6: last (a stop)
            {"meas": "tvl", "name": "To the ceiling", "settings": {"tvl": dict(sweep, drive="Generator", stopAt="Off", **{"from": -40.0, "to": 0.0})}},   # 7: last
            {"meas": "tvl", "name": "To -20 dBV", "settings": {"tvl": dict(sweep, drive="Generator", stopAt="Off", **{"from": -40.0, "to": -20.0})}},   # 8: first
            {"meas": "noise", "name": "Noise again", "series": "last", "settings": {"noise": {"fft": 8192}}},                # 9: last (said)
            {"meas": "maxout", "name": "Clipping first", "series": "first", "settings": {"maxout": {"fft": 8192}}},           # 10: first (said)
            {"meas": "tvl", "name": "To the inputs' limit", "settings": {"tvl": dict(sweep, drive="Output volts", fromV=0.1, stopAt="Off",
                                                                                      toV={"inputMax": True, "dB": -0.5})}},  # 11: last
        ]
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
            {"id": "a", "label": "0.5 W", "short": "0.5 W", "watts": 0.5}, {"id": "b", "label": "1 W", "short": "1 W", "watts": 1.0}]}}
        rid = c.save_recipe({"name": "Limits", "levels": levels, "session": {"dut": "device"}, "steps": steps}, None, "replace")["id"]
        assert c.recipe(rid, raw=True)["steps"][9]["series"] == "last" and "series" not in c.recipe(rid, raw=True)["steps"][0]
        plan, once, _ = _plan_of(c, rid)
        first, after = [0, 3, 5, 8, 10], [2, 4, 6, 7, 9, 11]
        assert plan == [(0, i) for i in sorted(first + [1])] + [(1, 1)] + [(1, i) for i in after]
        assert once == [None if i == 1 else {"round": 1 if i in after else 0, "after": i in after} for i in range(12)]
        # one round left: 2 V into 8 Ω is 0.5 W, so the recipe's order stands but for the step said to run last
        levels["level"]["choices"][1] = {"id": "b", "label": "2 V", "short": "2 V", "volts": 2.0}
        rid = c.save_recipe({"name": "Limits once", "levels": levels, "session": {"dut": "device"}, "steps": steps}, None, "replace")["id"]
        plan, once, job = _plan_of(c, rid)
        assert job["series"]["of"] == 1 and job["series"]["skipped"] == [{"entry": "2 V", "same": "0.5 W"}]
        assert plan == [(0, i) for i in range(12) if i != 9] + [(0, 9)]
    finally:
        c.shutdown()


def test_an_ask_that_undoes_the_step_before_is_put_only_right_after_it(tmp_path):
    """Round three, R3 as revised: a step's askAfterPrevious ask is put only when the step before it ran just before it
    in the run: in a single run always, as before; in a run at every level where the step before runs once, in the round
    that runs it, and in none other (the log says it wasn't shown); and where a round stopped before that step and handed
    it on to the next round, in that round, after it."""
    c = _amp_series(tmp_path)
    try:
        def recipe(name, entries, limit=None):
            gain = {"meas": "thd", "name": "Distortion at {level}", "settings": {"thd": {"drive": "Output watts", "outW": {"level": "W"}, "fft": 8192}}}
            if limit is not None:
                gain.update(limit=limit, onFail="stop")
            again = dict(gain, name="Again at {level}", ask="Connect the outputs again.", askAfterPrevious=True)
            again.pop("limit", None)
            again.pop("onFail", None)
            levels = {"level": {"label": "Measurement level", "side": "output", "default": "e0", "choices": [
                {"id": f"e{k}", "label": f"{w:g} W", "short": f"{w:g} W", "watts": w} for k, w in enumerate(entries)]}}
            return c.save_recipe({"name": name, "levels": levels, "session": {"dut": "device"}, "steps": [
                gain, {"meas": "noise", "name": "Noise, inputs shorted", "ask": "Short the inputs.", "settings": {"noise": {"fft": 8192}}}, again]},
                None, "replace")["id"]

        def run(rid, every):
            confirm(c)
            job = c.run_recipe(rid, show=False, every=every)
            texts = []
            for _ in range(20):
                j = c.wait_job(job["id"], 120)
                if j["state"] != "waiting":
                    break
                texts.append(j["prompt"]["text"])
                c.continue_job(job["id"], by="the paired-ask test")
            assert j["state"] == "done", j.get("error")
            return j, texts

        rid = recipe("Paired", [0.5, 1.0])
        j, texts = run(rid, False)                         # a single run: the recipe's order, the ask put as ever
        assert texts == [_reads("Short the inputs.", "noise"), _reads("Connect the outputs again.")]
        j, texts = run(rid, "level")                       # noise runs once, in the first round: "again" right after it, once
        assert [(r["pass"], r["step"]) for r in j["results"]] == [(0, 0), (0, 1), (0, 2), (1, 0), (1, 2)]
        assert texts == [_reads("Short the inputs.", "noise"), _reads("Connect the outputs again.")]
        assert [e["text"] for e in c.log() if e.get("job") == j["id"] and "wasn't shown" in e["text"]] == [
            "Step 3, Again at 1 W: its instruction (“Connect the outputs again.”) wasn't shown: it undoes what step 2 changed on "
            "the bench, and that step didn't run just before it."]
        # the first round (0.1 mW: the lowest level runs first) fails its limit and stops: noise is handed on to the
        # second, and "again" follows it there
        rid = recipe("Paired stop", [0.5, 0.0001], limit=-55)
        j, texts = run(rid, "level")
        assert [(r["pass"], r["step"]) for r in j["results"]] == [(0, 0), (1, 0), (1, 1), (1, 2)]
        assert texts == [_reads("Short the inputs.", "noise"), _reads("Connect the outputs again.")]
    finally:
        c.shutdown()


def test_an_ask_that_undoes_the_step_before_is_shown_right_after_it_wherever_the_series_runs_either(tmp_path):
    """Round three, R3 (from the reviews of its first build): a series that splits a marked pair keeps the bench as the
    recipe has it. The shorting step runs once in the first round, and the step that puts it back drives the device to
    its limits (after the last round): its ask is shown right after the shorting step, before the round's next step,
    and the step itself runs without it (before, the rounds ran on shorted inputs). The shorting step placed after the
    last round ("series": "last") while the step that puts it back follows the level: shown right after it there,
    before the clipping search that comes next. A shorting step that ends the run: the log says the bench stays as it
    left it. An ask of its own not marked as undoing the step before (a recipe made before the field), on a step that
    would go after the last round, right after a step with an ask run once in the first round: kept there, right after
    it, as before the field, and the start of the run says so."""
    c = _amp_series(tmp_path)
    try:
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
            {"id": "a", "label": "0.5 W", "short": "0.5 W", "watts": 0.5}, {"id": "b", "label": "1 W", "short": "1 W", "watts": 1.0}]}}
        short = {"meas": "noise", "name": "Noise, inputs shorted", "ask": "Short the inputs.", "settings": {"noise": {"fft": 8192}}}
        clip = {"meas": "maxout", "name": "Clipping", "ask": "Connect the outputs again.", "settings": {"maxout": {"fft": 8192}}}
        gain = {"meas": "thd", "name": "Distortion at {level}", "settings": {"thd": {"drive": "Output watts", "outW": {"level": "W"}, "fft": 8192}}}
        again = dict(gain, name="Again at {level}", ask="Connect the outputs again.", askAfterPrevious=True)

        def run(name, steps):
            """(the plan, each ask with how many steps had run before it, the steps as they ran, the job's log)."""
            rid = c.save_recipe({"name": name, "levels": levels, "session": {"dut": "device"}, "steps": steps}, None, "replace")["id"]
            confirm(c)
            job = c.run_recipe(rid, show=False, every="level")
            asked = []
            for _ in range(20):
                j = c.wait_job(job["id"], 120)
                if j["state"] != "waiting":
                    break
                asked.append((len(j["results"]), j["prompt"]["text"]))
                c.continue_job(job["id"], by="the carried-ask test")
            assert j["state"] == "done", j.get("error")
            return (c.jobs[job["id"]].plan, asked, [(r["pass"], r["step"]) for r in j["results"]],
                    [e["text"] for e in c.log() if e.get("job") == j["id"]])

        # the step that puts it back runs after the last round: its ask is shown right after the shorting step
        plan, asked, ran, log = run("Pair split", [short, dict(clip, askAfterPrevious=True), gain])
        assert plan == ran == [(0, 0), (0, 2), (1, 2), (1, 1)]
        # (shown before step 3: what that step reads, next)
        assert asked == [(0, _reads("Short the inputs.", "noise")), (1, _reads("Connect the outputs again."))]
        assert ("Step 2's instruction (“Connect the outputs again.”) is shown before step 3, Distortion at 0.5 W: it undoes what "
                "step 1 changed on the bench, and step 2 doesn't run next.") in log
        assert ("Step 2, Clipping: its instruction (“Connect the outputs again.”) wasn't shown: it undoes what step 1 changed on "
                "the bench, and that step didn't run just before it.") in log
        # the shorting step placed after the last round: put back right after it there, before the search that follows
        plan, asked, ran, log = run("Shorted last", [gain, dict(short, series="last"), again, dict(clip, ask="")])
        assert plan == ran == [(0, 0), (0, 2), (1, 0), (1, 2), (1, 1), (1, 3)]
        assert asked == [(4, _reads("Short the inputs.", "noise")), (5, _reads("Connect the outputs again.", "maxout"))]
        assert sum("is shown before step 4, Clipping" in t for t in log) == 1
        # ... and where it ends the run, nothing comes after it to put back: said
        plan, asked, ran, log = run("Shorted at the end", [gain, dict(short, series="last"), again])
        assert asked == [(4, _reads("Short the inputs.", "noise"))] and plan[-1] == (1, 1)
        assert ("Step 3's instruction (“Connect the outputs again.”) wasn't shown: the run ended after step 2, which changed the "
                "bench, so it stays as that step left it.") in log
        # not marked (a recipe made before the field): the search keeps its place right after the shorting step
        plan, asked, ran, log = run("Unmarked", [short, clip, gain])
        assert plan == ran == [(0, 0), (0, 1), (0, 2), (1, 2)]
        assert asked == [(0, _reads("Short the inputs.", "noise")), (1, _reads("Connect the outputs again.", "maxout"))]
        start = next(t for t in log if t.startswith("Sequence started"))
        assert ("Step 2, Clipping, stays in the first round, right after step 1, whose change to the bench its instruction may "
                "put back (in the sequence editor, “The instruction undoes the step before” or “Once, after the last round” moves it "
                "after the rounds)") in start
        # ... and placed by its own series, it goes where that says (the ask with it, as the recipe has it)
        plan, _, _, _ = run("Unmarked, last", [short, dict(clip, series="last"), gain])
        assert plan == [(0, 0), (0, 2), (1, 2), (1, 1)]
    finally:
        c.shutdown()


def test_after_the_last_round_the_steps_on_the_load_it_left_connected_run_first(tmp_path):
    """Round three, R3 (from the reviews of its first build): a recipe on two loads, each with a clipping search (run
    once, after the last round). The rounds end on the second load, so its search runs first after them, then the first
    load's: three swaps, 8 Ω to 330 Ω, to 33 Ω, back to 330 Ω once (before, in the recipe's order, the 33 Ω load was taken
    off for the 330 Ω search and then put straight back for the 33 Ω one: four)."""
    c = _amp_series(tmp_path)
    try:
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
            {"id": "a", "label": "0.5 V", "short": "0.5 V", "volts": 0.5}, {"id": "b", "label": "1 V", "short": "1 V", "volts": 1.0}]}}
        thd = {"fft": 8192, "range": "Auto", "xtalk": "Off"}
        rid = c.save_recipe({"name": "Two loads, two searches", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Distortion into 330 Ω", "load": 330.0, "settings": {"thd": dict(thd, drive="Generator", level=-20.0)}},
            {"meas": "maxout", "name": "Clipping into 330 Ω", "settings": {"maxout": {"fft": 8192}}},
            {"meas": "thd", "name": "Distortion at {level} into 33 Ω", "load": 33.0,
             "settings": {"thd": dict(thd, drive="Output volts", outV={"level": "V"})}},
            {"meas": "maxout", "name": "Clipping into 33 Ω", "settings": {"maxout": {"fft": 8192}}}]}, None, "replace")["id"]
        job = c.run_recipe(rid, show=False, every="level")
        assert c.jobs[job["id"]].plan == [(0, 0), (0, 2), (1, 2), (1, 3), (1, 1)]
        assert c.jobs[job["id"]].after == [3, 1] and job["series"]["once"][1] == job["series"]["once"][3] == {"round": 1, "after": True}
        j, seen, _ = _through_series(c, job)
        assert j["state"] == "done", j.get("error")
        assert [x[0] for x in seen] == ["load", "load", "load"]
        swaps = [e["text"].split(" during")[0] for e in c.log() if e.get("job") == j["id"] and e["text"].startswith("Load changed to")]
        assert swaps == ["Load changed to 330 Ω", "Load changed to 33 Ω", "Load changed to 330 Ω"]
        assert [r["load"] for r in j["results"]] == [330.0, 33.0, 33.0, 33.0, 330.0]
    finally:
        c.shutdown()


def test_the_steps_after_the_rounds_are_never_grouped_by_load_across_a_step_that_asks_something_of_the_bench(tmp_path):
    """The final pass's runs check: the steps run once after the last round were grouped by load, which moved them across
    the steps that ask something of the bench. A recipe on two loads, each with a clipping search and an input overload
    search with the volume turned down, ran the second load's steps first, so the first load's clipping search ran with
    the volume left down by the second's, and "Turn the volume down" was asked twice with nothing between to put it
    back (in the recipe's order, the second load's noise step does). A step with an instruction of its own keeps its
    place among them, with the steps after it up to the next; grouping by load holds between such steps."""
    from app.controller import Controller as K
    st = [{"ask": ""}, {"ask": ""}, {"ask": "Turn the volume down."}, {"ask": "Short the inputs, with the volume where it will be used."},
          {"ask": "Connect again.", "askAfterPrevious": True}, {"ask": ""}, {"ask": "Turn the volume down."}, {"ask": ""}]
    into = {1: 8.0, 2: 8.0, 3: 4.0, 4: 4.0, 5: 4.0, 6: 4.0, 7: 8.0}.get
    assert K._grouped_by_load([1, 2, 3, 5, 6], st, into, 4.0) == [1, 2, 3, 5, 6]            # every step after its ask, as written
    assert K._grouped_by_load([1, 5, 7], st, into, 4.0) == [5, 1, 7]                         # no ask between: grouped, 4 Ω first
    assert K._grouped_by_load([3, 7, 5], st, into, 4.0) == [3, 5, 7]                         # after an ask: its own load first
    assert K._grouped_by_load([1, 4, 5], st, into, 4.0) == [4, 5, 1]                         # one undoing the step before: no stop
    c = _amp_series(tmp_path)
    try:
        thd = dict(THD_OUT, outV={"level": "V"})
        down = "Turn the volume down until the output is about a third of what it reached in the step before."
        used = "Short the amplifier's inputs, with its volume where it will be used."
        rid = c.save_recipe({"name": "Two loads, volume turned down on each", "levels": _two_levels(0.5, 1.0), "session": {"dut": "device"},
                             "steps": [
            {"meas": "thd", "name": "Distortion at {level} into 8 Ω", "load": 8.0, "settings": {"thd": thd}},
            {"meas": "maxout", "name": "Clipping into 8 Ω", "settings": {"maxout": {"fft": 8192}}},
            {"meas": "maxout", "name": "Input overload into 8 Ω", "ask": down, "settings": {"maxout": {"fft": 8192}}},
            {"meas": "noise", "name": "Noise into 4 Ω", "load": 4.0, "ask": used, "settings": {"noise": {"fft": 8192}}},
            {"meas": "thd", "name": "Distortion at {level} into 4 Ω", "ask": "Connect the analyzer's outputs again.",
             "askAfterPrevious": True, "settings": {"thd": thd}},
            {"meas": "maxout", "name": "Clipping into 4 Ω", "settings": {"maxout": {"fft": 8192}}},
            {"meas": "maxout", "name": "Input overload into 4 Ω", "ask": down, "settings": {"maxout": {"fft": 8192}}}]},
            None, "replace")["id"]
        job = c.run_recipe(rid, show=False, every="level")
        J = c.jobs[job["id"]]
        assert J.plan == [(0, 0), (0, 4), (1, 0), (1, 4), (1, 1), (1, 2), (1, 3), (1, 5), (1, 6)] and J.after == [1, 2, 3, 5, 6]
        j, seen = _prompts(c, job)
        assert j["state"] == "done", j.get("error")
        asked = [(x[1], x[2], x[3]) for x in seen if x[2] in J.after]
        assert [(p, k) for p, k, _ in asked] == [("load", 1), ("prompt", 2), ("load", 3), ("prompt", 3), ("prompt", 5), ("prompt", 6)]
        assert [t for _, _, t in asked][1:] == [_reads(down, "maxout"), asked[2][2], _reads(used, "noise"),
                                                _reads("Connect the analyzer's outputs again.", "maxout"), _reads(down, "maxout")]
        assert asked[0][2].startswith("Connect the 8 Ω load") and asked[2][2].startswith("Connect the 4 Ω load")
        assert [(r["step"], r["load"]) for r in j["results"] if r["measurement"] == "maxout"] == [(1, 8.0), (2, 8.0), (5, 4.0), (6, 4.0)]
    finally:
        c.shutdown()


def test_a_step_that_follows_the_level_and_swaps_the_load_puts_the_first_load_back_before_the_next_round(tmp_path):
    """W-03, where the swap can't run once: an Output impedance step that follows the level runs in every round, and the
    next round begins by asking for the first load back, so no round measures into the second one."""
    c = _amp_series(tmp_path)
    try:
        levels = {"level": {"label": "Input level", "side": "input", "default": "low", "choices": [
            {"id": "low", "label": "-30 dBV", "short": "-30 dBV", "dbv": -30.0},
            {"id": "high", "label": "-24 dBV", "short": "-24 dBV", "dbv": -24.0}]}}
        rid = c.save_recipe({"name": "Every swap", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Distortion at {level}", "settings": {"thd": {"drive": "Generator", "level": {"level": "dBV"},
                                                                                   "fft": 8192, "range": "Auto", "xtalk": "Off"}}},
            {"meas": "zout", "name": "Output impedance at {level}", "settings": {"zout": {"pts": "3", "fft": 8192, "load2": 4.0,
                                                                                          "level": {"level": "dBV"}}}}]}, None, "replace")["id"]
        job = c.run_recipe(rid, show=False, every="level")
        assert job["measurements"] == ["thd", "zout", "thd", "zout"]
        j, seen, _ = _through_series(c, job)
        assert j["state"] == "done", j.get("error")
        assert seen == [("zout", 8.0, 4.0), ("restore", 4.0, 8.0), ("zout", 8.0, 4.0)]
        restore = next(e["text"] for e in c.log() if e.get("job") == j["id"] and e["text"].startswith("Waiting: Put the 8 Ω load back"))
        assert "in place of the 4 Ω load" in restore
        thd = [c.run_record(r["runId"])["results"]["channels"]["L"]["fundamental"] for r in j["results"] if r["measurement"] == "thd"]
        assert thd[1] - thd[0] == pytest.approx(6.0, abs=0.2)                   # the second round's tone into the first load again
        assert c._demo_stage.load_ohm == 8.0
    finally:
        c.shutdown()


def _loads_at_play(c, monkeypatch, *meas):
    """The simulated load on the bench each time one of these measurements starts to play: [(measurement, ohms)]."""
    from app import engine as E
    seen = []
    for m in meas:
        def wrap(ctx, f=E.ACQUIRE[m], m=m):
            seen.append((m, c._demo_stage.load_ohm))
            return f(ctx)
        monkeypatch.setitem(E.ACQUIRE, m, wrap)
    return seen


ZOUT_1W = {"side": "Output", "pts": "1", "start": 100.0, "stop": 10000.0, "fft": 8192, "drive": "Output watts", "outW": 1.0}
WATTS = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
    {"id": "a", "label": "1 W", "short": "1 W", "watts": 1.0}, {"id": "b", "label": "2 W", "short": "2 W", "watts": 2.0}]}}


def test_the_step_after_output_impedance_has_the_first_load_put_back_in_the_same_run(tmp_path, monkeypatch):
    """Final pass, L1 (a safety fault, older than round three): Output impedance leaves its second load on, and the app
    asked for the first back only at the next round, so a later step of the same run played a level worked out for the
    first load into the second (1 W into 8 Ω is 2.83 V: 4 W into 2 Ω). The next step that runs gets the put-back stop
    first, wherever it runs; one that connects a load of its own gets no put-back, and its own stop names the load
    actually on as the one it replaces (L2): the second load, never the Project page's; where that second load is the
    value the step wants, the stop asks for one rated for this step's power and says the one on can stay if it is rated
    for that."""
    c = _amp_series(tmp_path)
    try:
        played = _loads_at_play(c, monkeypatch, "thd")
        thd = dict(THD_OUT, drive="Output watts", outW={"level": "W"})

        def run(name, load2, then):
            rid = c.save_recipe({"name": name, "levels": WATTS, "session": {"dut": "device"}, "steps": [
                {"meas": "zout", "name": "Output impedance at 1 W", "settings": {"zout": dict(ZOUT_1W, load2=load2)}},
                dict({"meas": "thd", "name": "Distortion at {level}", "settings": {"thd": thd}}, **then)]}, None, "replace")["id"]
            c.patch_settings({"session": {"load": 8.0}})
            confirm(c)
            played.clear()
            j, seen = _prompts(c, c.run_recipe(rid, show=False, every=False))
            assert j["state"] == "done", j.get("error")
            return [(x[1], x[3]) for x in seen], list(played)
        # the next step measures into the Project page's load: the first load put back before it plays
        seen, at = run("Zout, then distortion", 2.0, {})
        assert [x[0] for x in seen] == [None, "restore"]
        assert seen[1][1] == ("Put the 8 Ω load back. Put the 8 Ω load back on each measured output in place of the 2 Ω load, "
                              "as the hookup has it. Then it reads: Level & distortion.")
        assert at == [("thd", 8.0)]                                       # 1 W into 8 Ω, never 4 W into 2 Ω
        # the next step connects a load of its own: no put-back, its stop goes in place of the second load, the one on
        seen, at = run("Zout, then into 4 ohm", 2.0, {"load": 4.0})
        assert [x[0] for x in seen] == [None, "load"]
        assert seen[1][1] == _load_said("4 Ω", "the power this step reaches", ", in place of the 2 Ω one")
        assert at == [("thd", 4.0)]
        # ... and where the second load is the value it wants: one rated for its power, the one on staying if it is
        seen, at = run("Zout, then into 4 ohm again", 4.0, {"load": 4.0})
        assert [x[0] for x in seen] == [None, "load"]
        assert seen[1][1] == _load_said("4 Ω", "the power this step reaches",
                                        ": the 4 Ω one put on for Output impedance can stay if it is rated for that")
        assert at == [("thd", 4.0)]
        assert c.settings["session"]["load"] == 4.0
        log = [e["text"] for e in c.log() if e.get("job") == c.job.id]
        assert any("wasn't asked: Step 2, Distortion at 1 W, connects the 4 Ω load in its place" in t for t in log)
    finally:
        c.shutdown()


def test_a_load_stop_asks_for_the_power_of_every_step_run_into_that_load(tmp_path):
    """The final pass's runs check: a load stays on for every step after the one that connects it until another is
    connected or it is taken off, with nothing asked again, but its stop asked for one "rated for the power this step
    reaches". A noise step (the inputs shorted, nothing played) connecting the 4 Ω load let Output impedance's 4 Ω
    second load, chosen for that step's 2 W, stay for the level steps and a clipping search after it. The stop names
    the steps run into the load and the first that drives the device to its limit; and in a run at every level, the
    rounds it stays on through."""
    c = _amp_series(tmp_path)
    try:
        thd = dict(THD_OUT, drive="Output watts", outW={"level": "W"})
        rid = c.save_recipe({"name": "Zout, then a quiet step into 4 ohm", "levels": WATTS, "session": {"dut": "device"}, "steps": [
            {"meas": "zout", "name": "Output impedance at 1 W", "settings": {"zout": dict(ZOUT_1W, load2=4.0)}},
            {"meas": "noise", "name": "Noise into 4 Ω", "load": 4.0, "settings": {"noise": {"fft": 8192}}},
            {"meas": "thd", "name": "Distortion into 4 Ω at {level}", "settings": {"thd": thd}},
            {"meas": "maxout", "name": "Clipping into 4 Ω", "settings": {"maxout": {"fft": 8192}}},
            {"meas": "thd", "name": "Distortion into 8 Ω at {level}", "load": 8.0, "settings": {"thd": thd}}]}, None, "replace")["id"]
        c.patch_settings({"session": {"load": 8.0}})
        confirm(c)
        j, seen = _prompts(c, c.run_recipe(rid, show=False, every=False))
        assert j["state"] == "done", j.get("error")
        assert [x[3] for x in seen if x[1] == "load"] == [
            _load_said("4 Ω", "the most power steps 2 to 4 reach (step 4, Clipping into 4 Ω, drives the device to its limit)",
                       ": the 4 Ω one put on for Output impedance can stay if it is rated for that", "noise"),
            _load_said("8 Ω", "the power this step reaches", ", in place of the 4 Ω one")]
        # a run at every level, one step into another load than the page's: it stays on through both rounds
        rid = c.save_recipe({"name": "Into 4 ohm at each level", "levels": WATTS, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Into 4 Ω at {level}", "load": 4.0, "settings": {"thd": thd}}]}, None, "replace")["id"]
        c.patch_settings({"session": {"load": 8.0}})
        confirm(c)
        j, seen = _prompts(c, c.run_recipe(rid, show=False, every="level"))
        assert j["state"] == "done", j.get("error")
        assert [x[3] for x in seen if x[1] == "load"] == [
            _load_said("4 Ω", "the most power this step reaches in rounds 1 and 2", ", in place of the 8 Ω one")]
    finally:
        c.shutdown()


def test_a_load_stop_for_a_lone_clipping_search_says_it_drives_the_device_to_its_limit(tmp_path):
    """The follow-up pass, N6: a stop for a lone step on its load said only "rated for the power this step reaches", even
    where that step is a clipping search (a two-load headphone recipe's last search, into its first load again). It says
    so, as a stop for several steps does; a lone step that doesn't keeps the words it had."""
    c = _amp_series(tmp_path)
    try:
        thd = dict(THD_OUT, drive="Output watts", outW=1.0)
        rid = c.save_recipe({"name": "A lone clipping search into 4 ohm", "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Distortion into 8 Ω", "settings": {"thd": thd}},
            {"meas": "thd", "name": "Distortion into 2 Ω", "load": 2.0, "settings": {"thd": thd}},
            {"meas": "maxout", "name": "Clipping into 4 Ω", "load": 4.0, "settings": {"maxout": {"fft": 8192}}}]}, None, "replace")["id"]
        c.patch_settings({"session": {"load": 8.0}})
        confirm(c)
        j, seen = _prompts(c, c.run_recipe(rid, show=False, every=False))
        assert j["state"] == "done", j.get("error")
        assert [x[3] for x in seen if x[1] == "load"] == [
            _load_said("2 Ω", "the power this step reaches", ", in place of the 8 Ω one"),
            _load_said("4 Ω", "the most power this step reaches (it drives the device to its limit)", ", in place of the 2 Ω one",
                       "maxout")]
    finally:
        c.shutdown()


def test_the_steps_after_the_rounds_have_the_bench_put_back_between_them(tmp_path, monkeypatch):
    """Final pass, L1, after the last round: Output impedance and a clipping search run once there, in the recipe's
    order; the search drove the device to its limits into Output impedance's second load (2 Ω) for a level worked out for
    8 Ω. The first load is put back between them, and the series ends with it on."""
    c = _amp_series(tmp_path)
    try:
        played = _loads_at_play(c, monkeypatch, "thd", "maxout")
        rid = c.save_recipe({"name": "Rounds, then Zout and clipping", "levels": _two_levels(0.5, 1.0), "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Distortion at {level}", "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}},
            {"meas": "zout", "name": "Output impedance", "settings": {"zout": dict(ZOUT_1W, load2=2.0)}},
            {"meas": "maxout", "name": "Clipping", "settings": {"maxout": {"fft": 8192}}}]}, None, "replace")["id"]
        job = c.run_recipe(rid, show=False, every="level")
        assert c.jobs[job["id"]].plan == [(0, 0), (1, 0), (1, 1), (1, 2)]
        j, seen = _prompts(c, job)
        assert j["state"] == "done", j.get("error")
        assert [(x[0], x[1]) for x in seen] == [(1, None), (1, "restore")]
        assert played == [("thd", 8.0), ("thd", 8.0), ("maxout", 8.0)]
    finally:
        c.shutdown()


def test_the_steps_after_the_rounds_start_on_the_load_actually_on_as_the_rounds_end(tmp_path, monkeypatch):
    """Final pass, L2: the steps run once after the last round were grouped by load from the one the plan expected the
    rounds to end on, the last step's (8 Ω). At 12 W the step into 8 Ω can't run (above the ceiling with the gain read
    in round 1), so round 2 ends with the 4 Ω load on: the clipping search into 8 Ω went first, then the one into 4 Ω,
    connecting the 4 Ω load twice. They are grouped from the load actually on: 4 Ω first, then 8 Ω, each load once."""
    c = _amp_series(tmp_path)
    try:
        played = _loads_at_play(c, monkeypatch, "maxout")
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
            {"id": "a", "label": "1 W", "short": "1 W", "watts": 1.0}, {"id": "b", "label": "12 W", "short": "12 W", "watts": 12.0}]}}
        thd = dict(THD_OUT, drive="Output watts", outW={"level": "W"})
        rid = c.save_recipe({"name": "Two loads, clipping on each", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Into 4 Ω at {level}", "load": 4.0, "settings": {"thd": thd}},
            {"meas": "thd", "name": "Into 8 Ω at {level}", "load": 8.0, "settings": {"thd": thd}},
            {"meas": "maxout", "name": "Clipping into 8 Ω", "settings": {"maxout": {"fft": 8192}}},
            {"meas": "maxout", "name": "Clipping into 4 Ω", "load": 4.0, "settings": {"maxout": {"fft": 8192}}}]}, None, "replace")["id"]
        job = c.run_recipe(rid, show=False, every="level")
        J = c.jobs[job["id"]]
        assert J.plan[-2:] == [(1, 2), (1, 3)]                          # as planned: from the 8 Ω the last step runs into
        j, seen = _prompts(c, job)
        assert j["state"] == "done", j.get("error")
        assert (1, 1) in J.couldnt and "above the" in J.couldnt[(1, 1)]
        assert J.plan[-2:] == [(1, 3), (1, 2)] and J.after == [3, 2]
        swaps = [e["text"].split(" during")[0] for e in c.log() if e.get("job") == j["id"] and e["text"].startswith("Load changed to")]
        assert swaps == ["Load changed to 4 Ω", "Load changed to 8 Ω", "Load changed to 4 Ω", "Load changed to 8 Ω"]
        assert played == [("maxout", 4.0), ("maxout", 8.0)]
        assert [x[3] for x in seen if x[1] == "load"][-1] == _load_said(
            "8 Ω", "the most power this step reaches (it drives the device to its limit)", ", in place of the 4 Ω one", "maxout")
        assert any(e["text"].startswith("After the last round, the steps run once start with those into 4 Ω") for e in c.log()
                   if e.get("job") == j["id"])
    finally:
        c.shutdown()


def test_the_steps_after_the_rounds_keep_the_planned_order_where_another_would_play_a_level_a_round_left(tmp_path):
    """Final pass, L2, against the check before the run: grouped from the load actually on (4 Ω), the step after the
    rounds that leaves its level to the page (placed last, into 4 Ω) would come first and play what the last round's
    step left on the page (12 W, a round's level, never its own). The check before the run is made again for that
    order and refuses it, so the steps run as planned: the 2 V the step before them sets, the log saying why."""
    c = _amp_series(tmp_path)
    try:
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
            {"id": "a", "label": "1 W", "short": "1 W", "watts": 1.0}, {"id": "b", "label": "12 W", "short": "12 W", "watts": 12.0}]}}
        thd = dict(THD_OUT, drive="Output watts", outW={"level": "W"})
        rid = c.save_recipe({"name": "Two loads, a step leaving its level to the page", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Into 4 Ω at {level}", "load": 4.0, "settings": {"thd": thd}},
            {"meas": "thd", "name": "Into 8 Ω at {level}", "load": 8.0, "settings": {"thd": thd}},
            {"meas": "thd", "name": "2 V into 8 Ω", "settings": {"thd": dict(THD_OUT, outV=2.0)}},
            {"meas": "thd", "name": "As the page has it, into 4 Ω", "load": 4.0, "series": "last", "settings": {"thd": {"fft": 8192}}}]},
            None, "replace")["id"]
        job = c.run_recipe(rid, show=False, every="level")
        J = c.jobs[job["id"]]
        assert J.plan[-2:] == [(1, 2), (1, 3)]
        j, seen = _prompts(c, job)
        assert j["state"] == "done", j.get("error")
        assert (1, 1) in J.couldnt                                      # 12 W into 8 Ω: the rounds end on the 4 Ω load
        assert J.plan[-2:] == [(1, 2), (1, 3)]                          # as planned
        log = [e["text"] for e in c.log() if e.get("job") == j["id"]]
        assert any(t.startswith("After the last round, the steps run once run as planned, though the load on as the rounds ended "
                                "is 4 Ω: in another order Step 4, As the page has it, into 4 Ω:") for t in log)
        last = c.run_record(j["runIds"][-1])
        assert last["recipe"]["stepName"] == "As the page has it, into 4 Ω"
        assert (last["settings"]["thd"]["drive"], last["settings"]["thd"]["outV"]) == ("Output volts", 2.0)
    finally:
        c.shutdown()


def test_a_series_starts_on_the_load_the_recipe_s_first_step_runs_into(tmp_path):
    """W-14: the load a series starts on is the one the recipe's first step runs into (its own, here 330 Ω), not the
    Project page's (8 Ω): the opening step at 330 Ω runs once in the first round, and only the step at 33 Ω that doesn't
    follow the level waits for the end, so the loads are swapped as the recipe has them, once each (before, the 330 Ω
    step was taken for one that changes the bench and moved after the last round: three swaps)."""
    c = _amp_series(tmp_path)
    try:
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
            {"id": "a", "label": "1 V", "short": "1 V", "volts": 1.0}, {"id": "b", "label": "2 V", "short": "2 V", "volts": 2.0}]}}
        rid = c.save_recipe({"name": "Two loads", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "noise", "name": "Noise into 330 Ω", "load": 330.0, "settings": {"noise": {"fft": 8192}}},
            {"meas": "thd", "name": "Distortion at {level} into 33 Ω", "load": 33.0,
             "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192, "range": "Auto", "xtalk": "Off"}}},
            {"meas": "noise", "name": "Noise into 33 Ω", "settings": {"noise": {"fft": 8192}}}]}, None, "replace")["id"]
        assert c.get_settings()["session"]["load"] == 8.0
        job = c.run_recipe(rid, show=False, every="level")
        assert c.jobs[job["id"]].plan == [(0, 0), (0, 1), (1, 1), (1, 2)]
        j, seen, _ = _through_series(c, job)
        assert j["state"] == "done", j.get("error")
        assert [x[0] for x in seen] == ["load", "load"]                       # two swaps, 330 Ω then 33 Ω: each load once
        assert [r["load"] for r in j["results"]] == [330.0, 33.0, 33.0, 33.0]
        swaps = [e["text"] for e in c.log() if e.get("job") == j["id"] and e["text"].startswith("Load changed to")]
        assert [x.split(" during")[0] for x in swaps] == ["Load changed to 330 Ω", "Load changed to 33 Ω"]
    finally:
        c.shutdown()


def test_rounds_into_two_loads_with_powers_and_voltages_mixed_run_by_the_most_power_each_puts_in(tmp_path):
    """The final pass's runs check: a power keeps its power into each load and a voltage its voltage, so with a level's
    steps into 8 Ω and 4 Ω, entries that mix the two rise in another order at each load. The rounds were ordered at the
    first load alone: on an amplifier rated 1.5 W into 8 Ω, 2.83 V (1 W into 8 Ω, 2 W into 4 Ω) ran before the rated
    power, past the rating into 4 Ω, and the clean round at rated power came after it. They run by the most power each
    round puts into any of its loads, so the round that works the device hardest runs last: in the preview, the job and
    what plays. Where one order rises at every load (powers only), it is that order."""
    c = _amp_series(tmp_path)
    try:
        c.patch_settings({"session": {"load": 8.0, "rated": 1.5, "ratedUnit": "W"}})
        confirm(c)
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "third", "choices": [
            {"id": "third", "label": "A third of the rated power", "short": "a third of rated power", "rated": -4.7712},
            {"id": "1w", "label": "1 W", "short": "1 W", "watts": 1.0},
            {"id": "v", "label": "2.83 V", "short": "2.83 V", "volts": 2.83},
            {"id": "rated", "label": "The rated power", "short": "rated power", "rated": 0.0}]}}
        thd = dict(THD_OUT, outV={"level": "V"})
        rid = c.save_recipe({"name": "Into 8 and 4 ohm", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Into 8 Ω at {level}", "settings": {"thd": thd}},
            {"meas": "thd", "name": "Into 4 Ω at {level}", "load": 4.0, "settings": {"thd": thd}}]}, None, "replace")["id"]
        order = ["a third of rated power", "1 W", "rated power", "2.83 V"]
        assert [x["entry"] for x in c.recipe_levels(rid)["series"]["order"]] == order
        job = c.run_recipe(rid, show=False, every="level")
        assert job["series"]["entries"] == order
        j, _ = _prompts(c, job)
        assert j["state"] == "done", j.get("error")
        watts = [c.run_record(r["runId"])["results"]["channels"]["L"]["watts"] for r in j["results"] if r["step"] == 1]
        assert watts == sorted(watts) and watts == [pytest.approx(w, rel=0.05) for w in (0.5, 1.0, 1.5, 2.0)]
        # powers only: the same order at both loads, as ever
        levels["level"]["choices"] = [{"id": "1w", "label": "1 W", "short": "1 W", "watts": 1.0},
                                      {"id": "half", "label": "0.5 W", "short": "0.5 W", "watts": 0.5}]
        levels["level"]["default"] = "1w"
        rid = c.save_recipe({"name": "Into 8 and 4 ohm, powers", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Into 8 Ω at {level}", "settings": {"thd": dict(THD_OUT, drive="Output watts", outW={"level": "W"})}},
            {"meas": "thd", "name": "Into 4 Ω at {level}", "load": 4.0,
             "settings": {"thd": dict(THD_OUT, drive="Output watts", outW={"level": "W"})}}]}, None, "replace")["id"]
        assert [x["entry"] for x in c.recipe_levels(rid)["series"]["order"]] == ["0.5 W", "1 W"]
    finally:
        c.shutdown()


def _reads(text: str, meas: str = "thd") -> str:
    """A recipe's instruction as its stop says it: its words, then what the stop reads next."""
    return f"{text} Then it reads: {ST.TITLES[meas]}."


def _load_said(ohms: str, rated: str, instead: str = "", meas: str = "thd") -> str:
    """A load stop's words: its head, the rating to know first, then connecting it and leaving the inputs, then what
    is read next."""
    return (f"Connect the {ohms} load. The load must be rated for {rated}. Connect the {ohms} load across each measured "
            f"output{instead}. Keep the analyzer's inputs across the outputs. Then it reads: {ST.TITLES[meas]}.")


def _again_said(ohms: str, words: str, meas: str = "thd") -> str:
    """The stop that asks for a load's rating again: its head, then its words."""
    return f"Check the {ohms} load's rating. {words} Then it reads: {ST.TITLES[meas]}."


def _prompts(c, job, by="the series test"):
    """Carry a job through its stops: (the job, [(round, prompt step, recipe step, text)])."""
    seen = []
    for _ in range(30):
        j = c.wait_job(job["id"], 120)
        if j["state"] != "waiting":
            return j, seen
        p = j["prompt"]
        seen.append(((j.get("series") or {}).get("index", 0), p.get("step"), p.get("recipeStep"), p["text"]))
        c.continue_job(job["id"], by=by)
    raise AssertionError("the series never ended")


def test_a_step_that_differs_between_rounds_only_in_how_it_is_read_is_recorded_once_and_referred_to_each_round(tmp_path):
    """Round three, R3's second pass, (a) and (d): a step follows the level only where what it plays or records changes
    between rounds. A noise step whose rounds differ only in its SNR reference (an analysis setting, applied to the same
    recording) is recorded once, in the first round, and each other round keeps a run of that same recording analysed
    against its own level, its record saying so, however often it is analysed again: so the inputs are shorted once and
    the outputs connected again once, right after. The rounds run from the lowest level to the highest, whatever the
    entries' order: in the preview, the job and the records."""
    from app import engine as E
    c = _amp_series(tmp_path)
    try:
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
            {"id": "a", "label": "1 V", "short": "1 V", "volts": 1.0}, {"id": "b", "label": "0.5 V", "short": "0.5 V", "volts": 0.5},
            {"id": "c", "label": "2 V", "short": "2 V", "volts": 2.0}]}}
        rid = c.save_recipe({"name": "Noise against the level", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "noise", "name": "Noise, as SNR against {level}", "ask": "Short the inputs.",
             "settings": {"noise": {"fft": 8192, "grade": "S/N against the reference", "snrRef": {"level": "dBV"}}}},
            {"meas": "thd", "name": "Gain at {level}", "ask": "Connect the outputs again.", "askAfterPrevious": True,
             "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192, "range": "Auto", "xtalk": "Off"}}}]},
            None, "replace")["id"]
        assert [x["entry"] for x in c.recipe_levels(rid)["series"]["order"]] == ["0.5 V", "1 V", "2 V"]
        confirm(c)
        job = c.run_recipe(rid, show=False, every="level")
        assert job["series"]["entries"] == ["0.5 V", "1 V", "2 V"] and job["recipe"]["levels"]["level"] == "0.5 V"
        assert job["series"]["once"] == [None, None] and job["series"]["referred"] == [{"round": 0, "after": False}, None]
        assert c.jobs[job["id"]].plan == [(r, i) for r in range(3) for i in (0, 1)]
        j, seen = _prompts(c, job, "the referral test")
        assert j["state"] == "done", j.get("error")
        assert [x[3] for x in seen] == [_reads("Short the inputs.", "noise"), _reads("Connect the outputs again.")]   # once each
        noise = [r for r in j["results"] if r["step"] == 0]
        first = noise[0]["runId"]
        assert [r["pass"] for r in noise] == [0, 1, 2] and "referred" not in noise[0]
        assert all(r["referred"] == {"round": 0, "run": first} for r in noise[1:])
        recs = [c.run_record(r["runId"]) for r in noise]
        assert [x["settings"]["noise"]["snrRef"] for x in recs] == pytest.approx([-6.02, 0.0, 6.02], abs=0.01)
        snr = [x["results"]["channels"]["L"]["snr"] for x in recs]          # each against its own round's level
        assert snr[1] - snr[0] == pytest.approx(6.02, abs=0.01) and snr[2] - snr[0] == pytest.approx(12.04, abs=0.01)
        raws = [c.session.raw(r["runId"]) for r in noise]                  # one recording, kept with each round's run
        assert all(np.array_equal(raws[0].arrays[k], x.arrays[k]) for x in raws[1:] for k in raws[0].arrays)
        words = f"The noise recorded in round 1 (run {first}), referred to this round's level"
        for x in recs[1:]:
            assert x["recipe"]["referred"] == {"round": 0, "run": first}
            assert any(ch["text"].startswith(words) for ch in x["results"]["checks"])
            assert x["results"]["summary"].endswith(" · recorded in round 1")
        assert not any(ch["text"].startswith("The noise recorded") for ch in recs[0]["results"]["checks"])
        again = E.ANALYSE["noise"](c.session.raw(noise[1]["runId"]), recs[1]["settings"])        # analysed again: said still
        assert any(ch["text"].startswith(words) for ch in again["checks"])
        runs = [r for r in c.recipe_runs() if r["job"] == j["id"]]
        assert [r["levels"]["level"] for r in runs] == ["0.5 V", "1 V", "2 V"] and [r["series"]["index"] for r in runs] == [0, 1, 2]
        assert [s["state"] for r in runs for s in r["steps"]] == ["done"] * 6
        assert [r["steps"][0].get("referred") for r in runs] == [None, {"round": 0, "run": first}, {"round": 0, "run": first}]
        log = [e["text"] for e in c.log() if e.get("job") == j["id"]]
        assert (f"Round 2 of 3, at 1 V: Step 1, Noise, as SNR against 1 V: the noise recorded in round 1 ({first}), referred to "
                "this round's level; nothing was asked or played.") in log
        assert ("Step 2, Gain at 1 V: its instruction (“Connect the outputs again.”) wasn't shown: it undoes what step 1 changed on "
                "the bench, and step 1 wasn't recorded again in this round (round 1's recording is referred to this round's level).") in log
        start = next(t for t in log if t.startswith("Sequence started"))
        assert "the first at 0.5 V" in start and ("step 1, Noise, as SNR against 0.5 V, is recorded once, in the first round, and each "
                                                  "other round refers that recording to its own level") in start
        # a single run: recorded as ever, nothing referred
        confirm(c)
        j, seen = _prompts(c, c.run_recipe(rid, show=False, every=False), "the referral test")
        assert [x[3] for x in seen] == [_reads("Short the inputs.", "noise"), _reads("Connect the outputs again.")]
        assert not any(r.get("referred") for r in j["results"])
    finally:
        c.shutdown()


def test_a_noise_step_whose_saved_setup_grades_the_s_n_is_graded_so_in_every_round_it_is_referred_to(tmp_path):
    """A noise step with a limit of its own grades the level unless its settings or its saved setup set the S/N. One whose
    saved setup sets the S/N was graded so in the round that recorded it, but as a level in dBV (noise at most +60 dBV,
    which every device passes) in the rounds referred to it: those worked the step out without its saved setup. Every
    round now grades it as an S/N floor in dB, as the creator and the change summary give its unit."""
    from app import recipes as RC
    c = _amp_series(tmp_path)
    try:
        c.save_preset("noise", "SNR", {"grade": "S/N against the reference"})
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
            {"id": "a", "label": "1 V", "short": "1 V", "volts": 1.0}, {"id": "b", "label": "0.5 V", "short": "0.5 V", "volts": 0.5}]}}
        recipe = {"name": "S/N by its preset", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "noise", "name": "Noise against {level}", "ask": "Short the inputs.", "preset": "SNR", "limit": 60,
             "settings": {"noise": {"fft": 8192, "snrRef": {"level": "dBV"}}}},
            {"meas": "thd", "name": "Gain at {level}", "ask": "Connect the outputs again.", "askAfterPrevious": True,
             "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192, "range": "Auto", "xtalk": "Off"}}}]}
        rid = c.save_recipe(recipe, None, "replace")["id"]
        confirm(c)
        j, _ = _prompts(c, c.run_recipe(rid, show=False, every="level"), "the preset test")
        assert j["state"] == "done", j.get("error")
        noise = [r for r in j["results"] if r["step"] == 0]
        assert len(noise) == 2 and "referred" in noise[1]
        assert [(r["verdict"]["metric"].startswith("S/N"), r["verdict"]["atLeast"], r["verdict"]["limit"]) for r in noise] == [(True, True, 60.0)] * 2
        # the change summary gives the limit the same unit
        away = RC.changes(RC.check(recipe), None, c.store.presets())["fromDefaults"]
        assert next(e for e in away if e["key"] == "limit" and e["step"] == 0)["unit"] == "dB"
    finally:
        c.shutdown()


def test_a_step_recorded_after_the_last_round_is_referred_to_each_earlier_round_s_level_there(tmp_path):
    """Round three, R3's second pass, (a), where the step recorded once changes the bench (a load of its own: it runs once,
    after the last round, so the load is swapped once): right after it is recorded, each earlier round gets its run of
    that recording, referred to its own level, and that round's kept run holds it."""
    c = _amp_series(tmp_path)
    try:
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
            {"id": "a", "label": "0.5 V", "short": "0.5 V", "volts": 0.5}, {"id": "b", "label": "1 V", "short": "1 V", "volts": 1.0}]}}
        rid = c.save_recipe({"name": "Noise into 4 Ω", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Gain at {level}", "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192,
                                                                           "range": "Auto", "xtalk": "Off"}}},
            {"meas": "noise", "name": "Noise into 4 Ω, as SNR against {level}", "load": 4.0, "ask": "Short the inputs.",
             "settings": {"noise": {"fft": 8192, "grade": "S/N against the reference", "snrRef": {"level": "dBV"}}}}]},
            None, "replace")["id"]
        confirm(c)
        job = c.run_recipe(rid, show=False, every="level")
        assert c.jobs[job["id"]].plan == [(0, 0), (1, 0), (1, 1)]
        assert job["series"]["referred"] == [None, {"round": 1, "after": True}] and job["series"]["once"] == [None, None]
        j, seen = _prompts(c, job, "the referral test")
        assert j["state"] == "done", j.get("error")
        assert [(x[0], x[1]) for x in seen] == [(1, "load"), (1, "prompt")]             # the 4 Ω load once, the inputs shorted once
        assert [(r["pass"], r["step"]) for r in j["results"]] == [(0, 0), (1, 0), (1, 1), (0, 1)]
        rec = j["results"][2]["runId"]
        assert j["results"][3]["referred"] == {"round": 1, "run": rec} and j["results"][3]["load"] == 4.0
        twin = c.run_record(j["results"][3]["runId"])
        assert twin["settings"]["noise"]["snrRef"] == pytest.approx(-6.02, abs=0.01) and twin["recipe"]["pass"] == 0
        runs = [r for r in c.recipe_runs() if r["job"] == j["id"]]
        assert twin["recipe"]["run"] == runs[0]["id"]
        one = runs[0]["steps"][1]
        assert (one["state"], one["runId"], one["referred"], one["after"]) == ("done", j["results"][3]["runId"], {"round": 1, "run": rec}, True)
        assert runs[1]["steps"][1]["state"] == "done" and runs[1]["steps"][1]["runId"] == rec and "referred" not in runs[1]["steps"][1]
        log = [e["text"] for e in c.log() if e.get("job") == j["id"]]
        assert any(t.startswith(f"Round 1 of 2, at 0.5 V: Step 2, Noise into 4 Ω, as SNR against 0.5 V: the noise recorded in round 2 ({rec})")
                   for t in log), log
    finally:
        c.shutdown()


def test_a_step_recorded_after_the_last_round_keeps_its_marginal_grade_in_each_earlier_round(tmp_path):
    """A step recorded once after the last round and referred to each earlier round's level is graded there as in the
    last: a run that passes inside its margin reads marginal in every round, and each round counts it."""
    c = _amp_series(tmp_path)
    try:
        # a limit on the noise run's DC that every run passes inside its margin: each noise run is marginal (limits on:
        # a step graded with them off has no verdict in force, and counts neither way)
        c.patch_settings({"limits": {"on": True}})
        c.set_limit_rules([{"meas": "noise", "reading": "DC", "min": -1000, "max": 1000, "margin": 5000}])
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
            {"id": "a", "label": "0.5 V", "short": "0.5 V", "volts": 0.5}, {"id": "b", "label": "1 V", "short": "1 V", "volts": 1.0}]}}
        rid = c.save_recipe({"name": "Noise into 4 Ω, marginal", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Gain at {level}", "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192,
                                                                           "range": "Auto", "xtalk": "Off"}}},
            {"meas": "noise", "name": "Noise into 4 Ω, as SNR against {level}", "load": 4.0, "ask": "Short the inputs.",
             "settings": {"noise": {"fft": 8192, "grade": "S/N against the reference", "snrRef": {"level": "dBV"}}}}]},
            None, "replace")["id"]
        confirm(c)
        job = c.run_recipe(rid, show=False, every="level")
        j, _ = _prompts(c, job, "the marginal test")
        assert j["state"] == "done", j.get("error")
        noise = [r for r in j["results"] if r["step"] == 1]
        assert all(r["verdict"]["pass"] is True and r["verdict"]["marginal"] is True for r in noise)
        runs = [r for r in c.recipe_runs() if r["job"] == j["id"]]
        assert runs[0]["steps"][1].get("referred") and runs[0]["steps"][1]["state"] == "done"
        for r in runs:
            assert r["steps"][1]["pass"] is True and r["steps"][1].get("marginal") is True, r["steps"][1]
            assert r["marginal"] == 1, r
    finally:
        c.shutdown()


def test_a_step_recorded_once_that_its_round_stopped_before_is_recorded_in_the_next_round(tmp_path):
    """Round three, R3's second pass, (a), with a stop: the first round (30 mV, the lowest level, its THD+N the noise's)
    fails its limit and stops before the noise step it was to record; the next round records it in its place, and the
    round after refers that recording to its own level. The first round's run reads not run for it; a referred step
    has a verdict of each round's own, so its failing never stops every round."""
    c = _amp_series(tmp_path)
    try:
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
            {"id": "a", "label": "1 V", "short": "1 V", "volts": 1.0}, {"id": "b", "label": "30 mV", "short": "30 mV", "volts": 0.03},
            {"id": "c", "label": "2 V", "short": "2 V", "volts": 2.0}]}}
        rid = c.save_recipe({"name": "Stop, then refer", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Distortion at {level}", "limit": -55, "onFail": "stop",
             "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192, "range": "Auto", "xtalk": "Off"}}},
            {"meas": "noise", "name": "Noise, as SNR against {level}",
             "settings": {"noise": {"fft": 8192, "grade": "S/N against the reference", "snrRef": {"level": "dBV"}}}}]},
            None, "replace")["id"]
        confirm(c)
        job = c.run_recipe(rid, show=False, every="level")
        assert job["series"]["entries"] == ["30 mV", "1 V", "2 V"]
        j, _ = _prompts(c, job)
        assert j["state"] == "done", j.get("error")
        assert [(r["pass"], r["step"]) for r in j["results"]] == [(0, 0), (1, 0), (1, 1), (2, 0), (2, 1)]
        noise = [r for r in j["results"] if r["step"] == 1]
        assert "referred" not in noise[0] and noise[1]["referred"] == {"round": 1, "run": noise[0]["runId"]}
        assert j["series"]["referred"][1] == {"round": 1, "after": False}
        runs = [r for r in c.recipe_runs() if r["job"] == j["id"]]
        assert [r["state"] for r in runs] == ["stopped", "done", "done"] and runs[0]["steps"][1]["state"] == "not run"
        assert any(e["text"] == "Step 2, Noise, as SNR against 30 mV, which is recorded once in the series, is recorded in round 2: "
                                "round 1 stopped before it." for e in c.log() if e.get("job") == j["id"])
    finally:
        c.shutdown()


def test_a_step_run_once_that_a_stopped_round_hands_on_runs_only_as_the_check_before_the_run_had_it(tmp_path, monkeypatch):
    """The final pass's levels check: a step run once that leaves its level to the page, planned in round 1 after a step
    run once that sets a level of its own (1 V), was handed to round 2 when round 1 stopped at a failed step before it,
    and nothing checked that order: it played the 2 V the round's first step set from its entry, where the check before
    the run said 1 V. The check is made again for the order the run now takes; a step it no longer fits is kept as
    couldn't run there, saying why, with nothing asked or played. One that still fits runs there, as before."""
    c = _amp_series(tmp_path)
    try:
        played = _loads_at_play(c, monkeypatch, "tvf")
        tvf = {"pts": "1", "start": 1000.0, "stop": 2000.0, "range": "Auto"}

        def recipe(s4):
            return c.save_recipe({"name": "A stopped round hands a step on", "levels": _two_levels(0.03, 2.0), "session": {"dut": "device"},
                                  "steps": [
                {"meas": "tvf", "name": "Across the band at {level}", "settings": {"tvf": dict(tvf, drive="Output volts", outV={"level": "V"})}},
                {"meas": "tvf", "name": "Across the band at 1 V", "settings": {"tvf": dict(tvf, drive="Output volts", outV=1.0)}},
                {"meas": "thd", "name": "Distortion at {level}", "limit": -55, "onFail": "stop",
                 "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}},
                dict({"meas": "tvf", "name": "Across the band again"}, **s4)]}, None, "replace")["id"]
        # its level left to the page: as checked, 1 V after step 2; in round 2 it would find step 1's 2 V
        rid = recipe({"settings": {"tvf": dict(tvf)}})
        confirm(c)
        job = c.run_recipe(rid, show=False, every="level")
        J = c.jobs[job["id"]]
        assert J.plan == [(0, 0), (0, 1), (0, 2), (0, 3), (1, 0), (1, 2)]
        played.clear()
        j, _ = _prompts(c, job)
        assert j["state"] == "done", j.get("error")
        assert [(r["pass"], r["step"]) for r in j["results"]] == [(0, 0), (0, 1), (0, 2), (1, 0), (1, 2)]   # step 4 never played
        assert len(played) == 3
        why = J.couldnt[(1, 3)]
        assert why.startswith("round 1 stopped before it, and in round 2 it no longer fits as the check before the run worked it "
                              "out: tvf.outV"), why
        assert "this step doesn't follow the level and runs once" in why and why.endswith("Nothing was asked for it, and nothing played.")
        assert any("Step 4, Across the band again, which runs once in the series, was to run in round 2, as round 1 stopped before "
                   "it, and doesn't run there" in e["text"] for e in c.log() if e.get("job") == j["id"])
        # a level of its own: it fits in round 2 as well, and runs there
        rid = recipe({"settings": {"tvf": dict(tvf, drive="Output volts", outV=1.0)}})
        confirm(c)
        j, _ = _prompts(c, c.run_recipe(rid, show=False, every="level"))
        assert j["state"] == "done", j.get("error")
        assert [(r["pass"], r["step"]) for r in j["results"]] == [(0, 0), (0, 1), (0, 2), (1, 0), (1, 2), (1, 3)]
        assert any(e["text"] == "Step 4, Across the band again, which runs once in the series, runs in round 2: round 1 stopped "
                                "before it." for e in c.log() if e.get("job") == j["id"])
    finally:
        c.shutdown()


def test_a_round_after_the_first_asks_nothing_for_a_step_that_can_t_run(tmp_path):
    """Round three, R3's second pass, (c): in a round after the first, before anything is asked for a step (its own
    instruction, one owed by the step before, a load to connect), the step is worked out with the gain measured so far;
    one whose level would take the generator above the ceiling is kept as couldn't run, saying so, and nothing is asked
    for it; an instruction owed by the step before waits for the next step that can run; a round none of whose steps
    can run asks nothing (the demo amplifier's 19 dB of gain: 12 V out needs +2.7 dBV)."""
    c = _amp_series(tmp_path)
    try:
        thd = {"drive": "Output volts", "fft": 8192, "range": "Auto", "xtalk": "Off"}
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
            {"id": "a", "label": "1 V", "short": "1 V", "volts": 1.0}, {"id": "b", "label": "12 V", "short": "12 V", "volts": 12.0}]}}
        rid = c.save_recipe({"name": "Too loud for round two", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "noise", "name": "Noise", "ask": "Short the inputs.", "settings": {"noise": {"fft": 8192}}},
            {"meas": "thd", "name": "Gain at {level}", "ask": "Connect the outputs again.", "askAfterPrevious": True,
             "settings": {"thd": dict(thd, outV={"level": "V"})}},
            {"meas": "thd", "name": "Quiet at {level}, 20 dB down", "ask": "Fit the network.",
             "settings": {"thd": dict(thd, outV={"level": "V", "dB": -20.0})}},
            {"meas": "thd", "name": "Loud at {level}", "ask": "Take the network out.", "askAfterPrevious": True,
             "settings": {"thd": dict(thd, outV={"level": "V"})}},
            {"meas": "thd", "name": "Quiet again at {level}, 20 dB down", "settings": {"thd": dict(thd, outV={"level": "V", "dB": -20.0})}},
            {"meas": "thd", "name": "Into 4 Ω at {level}", "load": 4.0, "settings": {"thd": dict(thd, outV={"level": "V"})}}]},
            None, "replace")["id"]
        confirm(c)
        job = c.run_recipe(rid, show=False, every="level")
        j, seen = _prompts(c, job, "the bench-change test")
        assert j["state"] == "done", j.get("error")
        first = [x[3] for x in seen if x[0] == 0]
        assert first[:4] == [_reads("Short the inputs.", "noise"), _reads("Connect the outputs again."), _reads("Fit the network."),
                             _reads("Take the network out.")]
        assert len(first) == 5 and first[4].startswith("Connect the 4 Ω load")
        # round 2, at 12 V: the 8 Ω load back for the quiet step only, its own ask, then the owed "take it out" before
        # the next step that can run; nothing for the loud steps or the 4 Ω one
        assert [(x[1], x[2]) for x in seen if x[0] == 1] == [("load", 2), ("prompt", 2), ("prompt", 4)]
        assert [x[3] for x in seen if x[0] == 1][1:] == [_reads("Fit the network."), _reads("Take the network out.")]
        assert [r["step"] for r in j["results"] if r["pass"] == 1] == [2, 4]
        couldnt = {s: why for (p, s), why in c.jobs[job["id"]].couldnt.items() if p == 1}
        assert sorted(couldnt) == [1, 3, 5]
        for why in couldnt.values():
            assert "12 V RMS (+21.58 dBV) takes" in why and "as the gain measured so far reads +1" in why
            assert why.endswith("ceiling. Nothing was asked for it, and nothing played."), why
        log = [e["text"] for e in c.log() if e.get("job") == j["id"]]
        assert ("Step 4's instruction (“Take the network out.”) is shown before step 5, Quiet again at 12 V, 20 dB down: it undoes "
                "what step 3 changed on the bench, and step 4 couldn't run.") in log
        # a round none of whose steps can run asks nothing (its step without a question is tried, and refused at the probe)
        rid = c.save_recipe({"name": "Nothing in round two", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "noise", "name": "Noise", "ask": "Short the inputs.", "settings": {"noise": {"fft": 8192}}},
            {"meas": "thd", "name": "Gain at {level}", "ask": "Connect the outputs again.", "askAfterPrevious": True,
             "settings": {"thd": dict(thd, outV={"level": "V"})}},
            {"meas": "thd", "name": "Flat at {level}", "ask": "Set the tone controls flat.", "settings": {"thd": dict(thd, outV={"level": "V"})}}]},
            None, "replace")["id"]
        confirm(c)
        j, seen = _prompts(c, c.run_recipe(rid, show=False, every="level"), "the bench-change test")
        assert j["state"] == "done", j.get("error")
        assert [x[0] for x in seen] == [0, 0, 0] and not any(r["pass"] == 1 for r in j["results"])
        assert "Nothing was asked for it" in c.recipe_runs()[-1]["steps"][2]["why"]
    finally:
        c.shutdown()


def test_with_no_load_on_the_project_page_a_round_takes_the_load_left_connected_off_first(tmp_path):
    """Round three, R3's second pass, (e): with no load named on the Project page, a step with no load of its own (none
    connected by a step before it either) measures into none, in every round: the next round, finding the load a later
    step connected still on, asks for it to be taken off first (the restore stop), and the step runs into no load."""
    c = _amp_series(tmp_path)
    try:
        c.patch_settings({"session": {"load": 0.0}})
        thd = {"drive": "Output volts", "fft": 8192, "range": "Auto", "xtalk": "Off"}
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
            {"id": "a", "label": "0.5 V", "short": "0.5 V", "volts": 0.5}, {"id": "b", "label": "1 V", "short": "1 V", "volts": 1.0}]}}
        rid = c.save_recipe({"name": "Unloaded, then 8 Ω", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Unloaded at {level}", "settings": {"thd": dict(thd, outV={"level": "V"})}},
            {"meas": "thd", "name": "Into 8 Ω at {level}", "load": 8.0, "settings": {"thd": dict(thd, outV={"level": "V"})}}]},
            None, "replace")["id"]
        confirm(c)
        job = c.run_recipe(rid, show=False, every="level")
        j, seen, _ = _through_series(c, job)
        assert j["state"] == "done", j.get("error")
        assert [x[0] for x in seen] == ["load", "restore", "load"] and seen[1][1] == 8.0 and seen[1][2] is None
        log = [e for e in c.log() if e.get("job") == j["id"]]
        assert ("Waiting: Take the 8 Ω load off. Take the 8 Ω load off each measured output. Leave the analyzer's inputs across "
                "the outputs, as the hookup has them. Then it reads: Level & distortion." in [e["text"] for e in log])
        assert any(e["kind"] == "hookup" and e["text"].startswith("Load taken off during Unloaded, then 8 Ω, for step 1") for e in log)
        assert [r["load"] for r in j["results"]] == [None, 8.0, None, 8.0]
        rec = c.run_record(j["results"][2]["runId"])
        assert not rec["settings"]["session"]["load"] and "load" not in rec
    finally:
        c.shutdown()


def _series_on(tmp_path, device, session=None):
    """A demo controller on `device`, the hookup confirmed, ready for a run at every level."""
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Series", {"dut": "device"})
    c.patch_settings(QUICK)
    c.connect()
    c.patch_settings({"analyzer": {"demoDevice": device, "settle": 0.1}})
    if session:
        c.patch_settings({"session": session})
    confirm(c)
    return c


def _two_levels(*volts):
    return {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
        {"id": chr(97 + k), "label": f"{v:g} V", "short": f"{v:g} V", "volts": v} for k, v in enumerate(volts)]}}


THD_OUT = {"drive": "Output volts", "fft": 8192, "range": "Auto", "xtalk": "Off"}


def test_the_first_step_s_ask_that_the_second_undoes_is_asked_in_every_round_the_first_step_runs(tmp_path):
    """Round three, R3's second pass, (b) against askAfterPrevious: the recipe's first step's ask is its setup, shown in
    the first round only, unless the second step's ask is marked as undoing it. Then it is a change to the bench that
    the second step puts back, so it is asked in every round the first step runs, right before it, and its undo right
    after (before, round 2 measured step 1 with the lead still on, then asked for it back)."""
    c = _amp_series(tmp_path)
    try:
        rid = c.save_recipe({"name": "Right channel off then back", "levels": _two_levels(0.5, 1.0), "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Left alone at {level}", "ask": "Take the right channel's input lead off.",
             "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}},
            {"meas": "thd", "name": "Both at {level}", "ask": "Put the right channel's input lead back.", "askAfterPrevious": True,
             "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}}]}, None, "replace")["id"]
        job = c.run_recipe(rid, show=False, every="level")
        j, seen = _prompts(c, job)
        assert j["state"] == "done", j.get("error")
        off, back = _reads("Take the right channel's input lead off."), _reads("Put the right channel's input lead back.")
        assert [(x[0], x[2], x[3]) for x in seen] == [(0, 0, off), (0, 1, back), (1, 0, off), (1, 1, back)]
        assert [(r["pass"], r["step"]) for r in j["results"]] == [(0, 0), (0, 1), (1, 0), (1, 1)]
        assert not any("sequence's setup" in e["text"] for e in c.log() if e.get("job") == j["id"])
        # a first step whose ask the second doesn't undo: its setup, in the first round only, as before
        rid = c.save_recipe({"name": "Warm up, then measure", "levels": _two_levels(0.5, 1.0), "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "First at {level}", "ask": "Let the amplifier warm up.", "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}},
            {"meas": "thd", "name": "Second at {level}", "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}}]}, None, "replace")["id"]
        confirm(c)
        j, seen = _prompts(c, c.run_recipe(rid, show=False, every="level"))
        assert j["state"] == "done" and [(x[0], x[3]) for x in seen] == [(0, _reads("Let the amplifier warm up."))]
    finally:
        c.shutdown()


def test_a_setup_whose_step_runs_after_the_rounds_is_shown_before_the_first_step_that_runs(tmp_path):
    """Round three, R3's second pass, (b): a recipe's first step that drives the device to its limits (a clipping
    search) runs after the last round; its ask, the recipe's setup, is shown before the first step the series runs, in
    the first round, and the search runs later without it (before, both rounds played with nothing asked and the setup
    came only after them, just before the search)."""
    c = _amp_series(tmp_path)
    try:
        mo = {"fft": 16384, "freq": 1000.0, "metric": "THD+N", "mode": "One frequency", "range": "Auto", "startLevel": -30.0, "target": 1}
        setup = "Connect the amplifier as it will be used and let it warm up for 20 minutes."
        rid = c.save_recipe({"name": "Clipping first", "levels": _two_levels(0.5, 1.0), "session": {"dut": "device"}, "steps": [
            {"meas": "maxout", "name": "Clipping", "ask": setup, "settings": {"maxout": mo}},
            {"meas": "thd", "name": "THD at {level}", "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}}]}, None, "replace")["id"]
        job = c.run_recipe(rid, show=False, every="level")
        assert c.jobs[job["id"]].plan == [(0, 1), (1, 1), (1, 0)]
        seen, results_at = [], []
        for _ in range(10):
            j = c.wait_job(job["id"], 120)
            if j["state"] != "waiting":
                break
            seen.append((j["series"]["index"], j["prompt"].get("recipeStep"), j["prompt"].get("setup"), j["prompt"]["text"]))
            results_at.append(len(j["results"]))
            c.continue_job(job["id"], by="the setup test")
        assert j["state"] == "done", j.get("error")
        assert seen == [(0, 1, True, _reads(setup))] and results_at == [0]   # once, before anything played
        assert [(r["pass"], r["step"]) for r in j["results"]] == [(0, 1), (1, 1), (1, 0)]
        log = [e["text"] for e in c.log() if e.get("job") == j["id"]]
        assert (f"Step 1's instruction (“{setup}”) is the sequence's setup: it is shown before step 2, THD at 0.5 V, the first step "
                "the series runs, and step 1 runs later without it.") in log
        assert f"Step 1, Clipping: its instruction (“{setup}”) is the sequence's setup, shown in the first round only." in log
    finally:
        c.shutdown()


TVF_ONE = {"pts": "1", "start": 1000.0, "stop": 2000.0, "fft": 8192, "settle": None}


def test_a_step_that_sets_its_own_level_plays_it_alone_flat_and_from_the_analyzer(tmp_path):
    """Final pass, the levels check: a step that sets its level but leaves the rest to the page took the page's "Also at
    these levels" (tvf.nest: 9 and 11 W played before a built-in recipe's 6 W, a phono stage's −20 dBV beside its
    −46), its "Generator EQ" (the inverse RIAA curve: 20 dB more toward 20 kHz than the level says) and an
    outside source. A step that sets its own level plays it alone, flat and from the analyzer: unless it sets them
    itself, nest is empty, emph None and source the analyzer for it; one it sets itself, or its saved setup sets, stays."""
    c = _amp_series(tmp_path)
    try:
        c.patch_settings({"tvf": dict(TVF_ONE, drive="Output volts", outV=0.3, nest="0.2", emph="RIAA inv", source="Outside source"),
                          "fr": {"emph": "RIAA inv"}, "tvl": {"nest": "100"}})
        c.save_preset("tvf", "Nested", dict(TVF_ONE, drive="Output volts", nest="0.25", source="The analyzer", emph="None"))
        confirm(c)
        rid = c.save_recipe({"name": "Alone", "levels": _two_levels(0.5, 1.0), "session": {"dut": "device"}, "steps": [
            {"meas": "tvf", "name": "Across the band at {level}", "settings": {"tvf": dict(TVF_ONE, drive="Output volts", outV={"level": "V"})}},
            {"meas": "fr", "name": "Response at {level}", "settings": {"fr": {"drive": "Output volts", "outV": {"level": "V"}}}},
            {"meas": "tvl", "name": "Up to {level}", "settings": {"tvl": {"drive": "Output volts", "fromV": 0.1, "toV": {"level": "V"},
                                                                          "step": 6.0, "fft": 8192}}},
            {"meas": "tvf", "name": "Its own other level", "settings": {"tvf": dict(TVF_ONE, drive="Output volts", outV=0.4, nest="0.3")}},
            {"meas": "tvf", "name": "Its preset's", "preset": "Nested", "settings": {"tvf": {"outV": {"level": "V"}}}}]},
            None, "replace")["id"]
        j = finish(c, c.run_recipe(rid, show=False, levels={"level": "a"}, every=False))
        recs = [c.run_record(x) for x in j["runIds"]]
        per = {}
        for r in recs:
            per.setdefault(r["recipe"]["step"], []).append(r["settings"])
        tvf = per[0][0]["tvf"]
        assert (tvf["nest"], tvf["emph"], tvf["source"], tvf["outV"]) == ("", "None", "The analyzer", 0.5)
        assert len(per[0]) == 1                                         # its own level alone: no run at 0.2 V
        assert per[1][0]["fr"]["emph"] == "None" and per[2][0]["tvl"]["nest"] == ""
        assert [s["tvf"]["nest"] for s in per[3]] == ["0.3", "0.3"] and len(per[3]) == 2      # its own: 0.4 V, then 0.3 V
        assert per[4][0]["tvf"]["nest"] == "0.25" and len(per[4]) == 2                      # its saved setup's
    finally:
        c.shutdown()
    # a step that leaves its level to the page plays the page's, with all that goes with it
    from app import recipes as RC
    assert RC.alone({"meas": "tvf", "settings": {"tvf": {"pts": "1"}}}) == {}
    assert RC.alone({"meas": "tvf", "settings": {"tvf": {"outW": 1.0, "emph": "RIAA inv"}}}) == {"nest": "", "source": "The analyzer"}
    assert RC.alone({"meas": "fr", "settings": {"fr": {"level": {"level": "dBV"}}}}, keep={"emph"}) == {}


def test_a_level_sweep_s_top_from_the_level_with_your_own_list_of_levels_is_refused(tmp_path):
    """Final pass, the levels check: with Levels "Custom" a level sweep plays its own list, not From and To, yet the
    schema said To depends only on the drive, so a top from the recipe's level (toV, toW) passed every check and the
    sweep played the list (6 W for a 1 W level). From and To are in force with the even steps only: a token on them
    with the list in force is refused, at the check when the step sets the plan, before anything plays when it leaves
    it to the page."""
    assert not ST.SCHEMA["tvl"]["toW"].relevant({"drive": "Output watts", "plan": "Custom"})
    assert ST.SCHEMA["tvl"]["toW"].relevant({"drive": "Output watts", "plan": "Steps"})
    assert not ST.SCHEMA["tvl"]["to"].relevant({"drive": "Generator", "plan": "Custom"})
    c = _amp_series(tmp_path)
    try:
        c.patch_settings({"tvl": {"plan": "Custom", "list": "0.1, 0.3, 2"}})
        confirm(c)
        sweep = {"drive": "Output volts", "fromV": 0.1, "toV": {"level": "V"}, "step": 6.0, "fft": 8192}
        rec = {"name": "Sweep to the level", "levels": _two_levels(0.5, 1.0), "session": {"dut": "device"}, "steps": [
            {"meas": "tvl", "name": "Up to {level}", "settings": {"tvl": sweep}}]}
        rid = c.save_recipe(rec, None, "replace")["id"]
        with pytest.raises(ApiError) as e:
            c.run_recipe(rid, show=False, levels={"level": "a"}, every=False)
        assert (e.value.status, e.value.code) == (409, "step_unfit") and e.value.message == (
            "Step 1, Up to 0.5 V: tvl.toV (Stop DUT output level) follows the sequence's level, but has no effect as the page stands "
            "then: Sweep levels is “Custom list” (it takes effect with anything but “Custom list”). Set it in the sequence's step, or on the page.")
        with pytest.raises(ApiError) as e:
            c.save_recipe(dict(rec, steps=[dict(rec["steps"][0], settings={"tvl": dict(sweep, plan="Custom")})]), None, "replace")
        assert e.value.code == "bad_recipe" and "tvl.toV (Stop DUT output level) follows the sequence's level, but has no effect as the step " \
                                                "sets it: Sweep levels is “Custom list”" in e.value.message
        c.patch_settings({"tvl": {"plan": "Steps"}})
        confirm(c)
        j = finish(c, c.run_recipe(rid, show=False, levels={"level": "a"}, every=False))
        assert c.run_record(j["runIds"][0])["settings"]["tvl"]["toV"] == 0.5
    finally:
        c.shutdown()


def test_a_level_a_step_leaves_to_the_page_after_a_step_set_it_from_the_level_must_be_its_level_too(tmp_path):
    """Final pass, the levels check: a step with no level of its own after a step that set the level from the recipe's
    level played that step's value: 1 W as 2.83 V for 8 Ω played into the 4 Ω it connects is 2 W, and in a run at
    every level it ran once, after the rounds, at the last round's. The up-front check refuses it where the value as left
    isn't this step's level (a power stated in volts into another load; in a series, a step run once after one that
    follows the level), naming the step that set it; where it is (a power in watts, or the same load) it runs."""
    c = _amp_series(tmp_path)
    try:
        c.patch_settings({"session": {"load": 8.0}, "thd": {"drive": "Generator", "level": -20.0}})
        confirm(c)
        lv = {"level": {"label": "Measurement level", "default": "lo", "choices": [
            {"id": "lo", "label": "0.25 W", "short": "0.25 W", "watts": 0.25}, {"id": "hi", "label": "1 W", "short": "1 W", "watts": 1.0}]}}
        volts = {"name": "Volts left", "levels": lv, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Volts at {level}", "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}},
            {"meas": "thd", "name": "Into 4 Ω, the page's level", "load": 4.0, "settings": {"thd": dict(THD_PAGE)}}]}
        rid = c.save_recipe(volts, None, "replace")["id"]
        with pytest.raises(ApiError) as e:
            c.run_recipe(rid, show=False, levels={"level": "hi"}, every=False)
        assert (e.value.code, e.value.extra["step"]) == ("step_unfit", 1) and e.value.message == (
            "Step 2, Into 4 Ω, the page's level: thd.outV (DUT output voltage (RMS)) is left to the page, where step 1, Volts at 1 W, sets it "
            "from the sequence's level as it works it out for itself: here it would play 2.83 V into 4 Ω, where the level is 2 V. "
            "Give this step the sequence's level too, or a level of its own.")
        assert c.recipe_runs() == []
        watts = dict(volts, name="Watts left", steps=[
            {"meas": "thd", "name": "Watts at {level}", "settings": {"thd": dict(THD_OUT, drive="Output watts", outW={"level": "W"})}},
            volts["steps"][1]])
        wid = c.save_recipe(watts, None, "replace")["id"]
        j, _, _ = _through_series(c, c.run_recipe(wid, show=False, levels={"level": "hi"}, every=False))
        played = [(r["settings"]["session"]["load"], r["settings"]["thd"]["drive"], r["settings"]["thd"]["outW"])
                  for r in map(c.run_record, j["runIds"])]
        assert j["state"] == "done" and played == [(8.0, "Output watts", 1.0), (4.0, "Output watts", 1.0)]    # 1 W into each
        c.patch_settings({"session": {"load": 8.0}})
        confirm(c)
        with pytest.raises(ApiError) as e:                                 # in a series it would run once, at one round's level
            c.run_recipe(wid, show=False, every="level")
        assert e.value.message == (
            "Step 2, Into 4 Ω, the page's level: thd.outW (DUT output power) is left to the page, where step 1, Watts at 1 W, sets it "
            "from the sequence's level: this step doesn't follow the level and runs once, so it would play one round's level as its "
            "own. Give it the sequence's level too (it then runs in every round), or a level of its own. (a step run once in a run "
            "at every level, after the rounds)")
        same = dict(volts, name="Volts kept", levels=_two_levels(0.5, 1.0), steps=[volts["steps"][0], {"meas": "thd", "name": "Again", "settings": {"thd": dict(THD_PAGE)}}])
        sid = c.save_recipe(same, None, "replace")["id"]
        j = finish(c, c.run_recipe(sid, show=False, levels={"level": "b"}, every=False))   # a voltage into the same load: its level
        assert [c.run_record(x)["settings"]["thd"]["outV"] for x in j["runIds"]] == [1.0, 1.0]
        # a step that follows the level and comes before the one that sets it: in round 2 it would take round 1's
        tvl = {"drive": "Output volts", "step": 6.0, "fft": 8192}
        sweeps = dict(volts, name="Sweeps", levels=_two_levels(0.5, 1.0), steps=[
            {"meas": "tvl", "name": "Up to {level}", "settings": {"tvl": dict(tvl, toV={"level": "V"})}},
            {"meas": "tvl", "name": "From 20 dB under {level}", "settings": {"tvl": dict(tvl, fromV={"level": "V", "dB": -20.0}, toV={"level": "V"})}}])
        wid = c.save_recipe(sweeps, None, "replace")["id"]
        confirm(c)
        with pytest.raises(ApiError) as e:
            c.run_recipe(wid, show=False, every="level")
        assert e.value.message == (
            "Step 1, Up to 1 V: tvl.fromV (Start DUT output level) is left to the page, where step 2, From 20 dB under 0.5 V, sets "
            "it from the sequence's level in round 1: in round 2 this step would play that round's level as its own. Give it the "
            "sequence's level too, or a level of its own. (the entry '1 V' of a run at every level, round 2 of 2)")
    finally:
        c.shutdown()


def test_an_up_front_refusal_of_a_step_run_once_says_where_it_runs_not_a_round_s_entry(tmp_path):
    """The final pass's review (S2): a step that runs once after the rounds doesn't follow the level, yet its up-front
    refusal named the last round's entry and round, "(the entry '1 V' of a run at every level, round 2 of 2)", tying its
    fault to the 1 V round. It says where the step runs."""
    c = _amp_series(tmp_path)
    try:
        c.patch_settings({"session": {"load": 8.0}})
        confirm(c)
        rid = c.save_recipe({"name": "After", "levels": _two_levels(0.5, 1.0), "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "At {level}", "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}},
            {"meas": "thd", "name": "Into 4 Ω, fixed", "load": 4.0, "settings": {"thd": dict(THD_OUT, outV=40.0)}}]}, None, "replace")["id"]
        with pytest.raises(ApiError) as e:
            c.run_recipe(rid, show=False, every="level")
        assert e.value.extra["step"] == 1 and e.value.message.startswith("Step 2, Into 4 Ω, fixed: ")
        assert e.value.message.endswith("(a step run once in a run at every level, after the rounds)") and "the entry" not in e.value.message
    finally:
        c.shutdown()


def test_a_round_none_of_whose_own_steps_could_run_is_done_once_it_gets_its_referred_run_after_the_rounds(tmp_path):
    """Round three, R3's second pass, (a), with a round whose own step couldn't run (12 V and 13 V on the demo
    amplifier's 19 dB need more than the ceiling): the noise into 4 Ω is recorded once, after the last round, and each
    earlier round gets its run of it. A round kept as failed (not one step could run) is then done, its note counting
    the step it got ("1 of 2 steps couldn't run", not "1 of 1"), the series' note and the end line the same, and each
    round's count of steps is of its two (before, "run 2 of 1")."""
    c = _amp_series(tmp_path)
    try:
        rid = c.save_recipe({"name": "Noise into 4 Ω after", "levels": _two_levels(0.5, 12.0, 13.0), "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Gain at {level}", "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}},
            {"meas": "noise", "name": "Noise into 4 Ω, as SNR against {level}", "load": 4.0,
             "settings": {"noise": {"fft": 8192, "grade": "S/N against the reference", "snrRef": {"level": "dBV"}}}}]},
            None, "replace")["id"]
        job = c.run_recipe(rid, show=False, every="level")
        assert c.jobs[job["id"]].plan == [(0, 0), (1, 0), (2, 0), (2, 1)]
        j, _ = _prompts(c, job)
        assert j["state"] == "done", j.get("error")
        runs = [r for r in c.recipe_runs() if r["job"] == j["id"]]
        assert [r["state"] for r in runs] == ["done", "done", "done"]
        assert [[s["state"] for s in r["steps"]] for r in runs] == [["done", "done"], ["failed", "done"], ["failed", "done"]]
        for r in runs[1:]:
            assert r["note"].startswith("1 of 2 steps couldn't run: Step 1, Gain at "), r["note"]
        kept = c.jobs[j["id"]].kept
        assert [(x["state"], x["run"], x["of"]) for x in kept] == [("done", 2, 2), ("done", 1, 2), ("done", 1, 2)]
        assert j["recipe"]["note"].startswith("2 of 3 rounds went on past steps that couldn't run: Round 2 of 3, at 12 V: 1 of 2 steps couldn't run")
        assert "couldn't run through" not in j["recipe"]["note"]                # each ran a step: done, as the card counts it
        end = [e["text"] for e in c.log() if e.get("job") == j["id"] and e["text"].startswith("Sequence done")]
        assert end and "q0002 at 12 V, done" in end[0] and "failed;" not in end[0] and "1 of 1 step" not in end[0]
    finally:
        c.shutdown()


def test_a_round_s_run_of_a_recording_taken_out_of_the_project_since_couldn_t_run_and_the_series_goes_on(tmp_path):
    """A noise step recorded once, in the first round, and referred to each other round's level: the recording moved to
    the trash while the second round waits (here at the gain step's note, asked once that step has set its level)
    leaves the second and third rounds' runs of it as couldn't run, saying so, and the series ends done. The note asked
    in a round after the first is kept with that round's run."""
    c = _amp_series(tmp_path)
    try:
        rid = c.save_recipe({"name": "Trash the noise", "levels": _two_levels(0.5, 1.0, 2.0), "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Gain at {level}", "note": "Mains volts", "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}},
            {"meas": "noise", "name": "Noise, as SNR against {level}",
             "settings": {"noise": {"fft": 8192, "grade": "S/N against the reference", "snrRef": {"level": "dBV"}}}}]},
            None, "replace")["id"]
        job = c.run_recipe(rid, show=False, every="level")
        trashed = None
        for k in range(10):
            j = c.wait_job(job["id"], 120)
            if j["state"] != "waiting":
                break
            if j["series"]["index"] == 1 and trashed is None:
                trashed = next(r["runId"] for r in j["results"] if r["measurement"] == "noise")
                c.delete_run(trashed)
            c.continue_job(job["id"], by="the trash test", answer=f"23{k} V")
        assert j["state"] == "done", j.get("error")
        assert trashed is not None
        runs = [r for r in c.recipe_runs() if r["job"] == j["id"]]
        why = (f"the recording made in round 1 ({trashed}) is no longer in the project, so there is nothing to refer to this "
               "round's level.")
        assert [r["state"] for r in runs] == ["done", "done", "done"]
        assert [(s["state"], s.get("why")) for s in runs[0]["steps"]] == [("done", None), ("done", None)]
        for r in runs[1:]:
            assert [(s["state"], s.get("why")) for s in r["steps"]] == [("done", None), ("failed", why)]
        gains = [c.run_record(r["runId"]) for r in j["results"] if r["step"] == 0]
        assert [g["answers"] for g in gains] == [{"Mains volts": "230 V"}, {"Mains volts": "231 V"}, {"Mains volts": "232 V"}]
    finally:
        c.shutdown()


def test_taking_the_load_off_for_a_step_that_measures_into_none_keeps_the_rating_s_load(tmp_path):
    """With no load on the Project page and a rating stated into 8 Ω, a round that takes off the load a later step
    connected (for a step that measures into none) keeps the rating into 8 Ω: before, the change of load reset it, so a
    level from the rating could no longer be worked out."""
    c = _amp_series(tmp_path)
    try:
        c.patch_settings({"session": {"load": 0.0, "rated": 10.0, "ratedUnit": "W", "ratedLoad": 8.0}})
        rid = c.save_recipe({"name": "Unloaded, then 8 Ω", "levels": _two_levels(0.5, 1.0), "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Unloaded at {level}", "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}},
            {"meas": "thd", "name": "Into 8 Ω at {level}", "load": 8.0, "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}}]},
            None, "replace")["id"]
        confirm(c)
        j, seen = _prompts(c, c.run_recipe(rid, show=False, every="level"))
        assert j["state"] == "done", j.get("error")
        assert [x[1] for x in seen] == ["load", "restore", "load"]
        unloaded = c.run_record(j["results"][2]["runId"])              # round 2's first step, after the take-off
        assert unloaded["settings"]["session"]["load"] == 0.0 and unloaded["settings"]["session"]["ratedLoad"] == 8.0
        assert c.settings["session"]["ratedLoad"] == 8.0
    finally:
        c.shutdown()


def test_a_load_connected_where_none_was_is_asked_for_without_one_to_take_off(tmp_path):
    """Round three, R3's second pass, (e): with no load on the Project page, the step that connects one asks for it
    plainly in every round; it never says it goes in place of a 0 Ω load (a short)."""
    c = _amp_series(tmp_path)
    try:
        c.patch_settings({"session": {"load": 0.0}})
        rid = c.save_recipe({"name": "Unloaded, then 8 Ω", "levels": _two_levels(0.5, 1.0), "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Unloaded at {level}", "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}},
            {"meas": "thd", "name": "Into 8 Ω at {level}", "load": 8.0, "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}}]},
            None, "replace")["id"]
        confirm(c)
        j, seen = _prompts(c, c.run_recipe(rid, show=False, every="level"))
        assert j["state"] == "done", j.get("error")
        plain = _load_said("8 Ω", "the power this step reaches")
        assert [(x[0], x[3]) for x in seen if x[1] == "load"] == [(0, plain), (1, plain)]
        # with a load connected before it, the words say what it goes in place of, as ever
        c.patch_settings({"session": {"load": 4.0}})
        confirm(c)
        j, seen = _prompts(c, c.run_recipe(rid, show=False, every=False))
        assert [x[3] for x in seen] == [_load_said("8 Ω", "the power this step reaches", ", in place of the 4 Ω one")]
    finally:
        c.shutdown()


THD_PAGE = {"fft": 8192, "range": "Auto"}                 # a step that leaves its drive to the page


def test_a_step_that_leaves_its_drive_to_the_page_is_worked_out_from_the_page_the_steps_before_leave(tmp_path):
    """Final pass, F1 (a safety fault, older than round three): a step holding a level token but leaving its drive to
    the page took the drive an earlier step set, and played that step's level, not its own. Step 1 follows the level in
    output volts, its drive left to the page (Output volts); step 2 sets the generator itself and doesn't follow the
    level, so runs once, in round 1. Round 2's step 1 found the generator in force and played step 2's −30 dBV, never
    its 1 V, though the check had passed it (each round was worked out from the Project page as it stood). The check
    works each step out from the page as the steps before leave it, the round before's included: refused before
    anything plays, naming the step that leaves it so. A single run at either entry from that page runs, and the series
    with the drive set in the step plays each entry's own level."""
    c = _amp_series(tmp_path)
    try:
        c.patch_settings({"thd": {"drive": "Output volts", "outV": 2.0}})
        confirm(c)
        rec = {"name": "Drive left to the page", "levels": _two_levels(0.5, 1.0), "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Volts at {level}", "settings": {"thd": dict(THD_PAGE, outV={"level": "V"})}},
            {"meas": "thd", "name": "The generator at -30 dBV", "settings": {"thd": dict(THD_PAGE, drive="Generator", level=-30.0)}}]}
        rid = c.save_recipe(rec, None, "replace")["id"]
        with pytest.raises(ApiError) as e:
            c.run_recipe(rid, show=False, every="level")
        assert (e.value.status, e.value.code, e.value.extra["step"]) == (409, "step_unfit", 0)
        assert e.value.message == ("Step 1, Volts at 1 V: thd.outV (DUT output voltage (RMS)) follows the sequence's level, but has no effect as "
                                   "the page stands then: Level control is “Generator”, as step 2, The generator at -30 dBV, "
                                   "leaves it in round 1 (it takes effect with “DUT output voltage”). Set it in this step. (the entry "
                                   "'1 V' of a run at every level, round 2 of 2)")
        assert c.recipe_runs() == [] and c.settings["thd"]["drive"] == "Output volts"        # nothing ran
        for pick, volts in (("a", 0.5), ("b", 1.0)):                                         # once, from the page: its own level
            c.patch_settings({"thd": {"drive": "Output volts"}})
            confirm(c)
            j = finish(c, c.run_recipe(rid, show=False, levels={"level": pick}, every=False))
            played = c.run_record(j["results"][0]["runId"])["settings"]["thd"]
            assert (played["drive"], played["outV"]) == ("Output volts", volts)
        # from the page step 2 left, a single run is refused too, saying the page is so (no step of its own leaves it)
        assert c.settings["thd"]["drive"] == "Generator"
        confirm(c)
        with pytest.raises(ApiError) as e:
            c.run_recipe(rid, show=False, levels={"level": "a"}, every=False)
        assert e.value.code == "step_unfit" and e.value.message.endswith(
            "Level control is “Generator” (it takes effect with “DUT output voltage”). Set it in the sequence's step, or on the page.")
        rec["steps"][0]["settings"]["thd"]["drive"] = "Output volts"                         # the step sets its drive
        c.save_recipe(rec, rid, "replace")
        confirm(c)
        j = finish(c, c.run_recipe(rid, show=False, every="level"))
        played = [(r["recipe"]["pass"], r["recipe"]["step"], r["settings"]["thd"]["drive"], r["settings"]["thd"]["outV"])
                  for r in map(c.run_record, j["runIds"])]
        assert [x for x in played if x[1] == 0] == [(0, 0, "Output volts", 0.5), (1, 0, "Output volts", 1.0)]
        assert [x[:3] for x in played if x[1] == 1] == [(0, 1, "Generator")]
    finally:
        c.shutdown()


def test_a_step_whose_level_token_does_nothing_as_the_page_stands_when_it_runs_is_kept_as_couldn_t_run(tmp_path):
    """Final pass, F1, at run time: the page can change after the check (here the drive is changed by hand while the
    run waits at an instruction). A step whose level token has no effect as the page then stands is kept as couldn't
    run, with the reason, and never plays another level than its own: found before its instruction is shown, nothing is
    asked for it; found once its settings are set (the drive changed at its own instruction), nothing plays for it. The
    rest of the run goes on."""
    c = _amp_series(tmp_path)
    try:
        c.patch_settings({"thd": {"drive": "Output volts", "outV": 2.0}})
        confirm(c)
        rid = c.save_recipe({"name": "Drive left to the page", "levels": _two_levels(0.5, 1.0), "session": {"dut": "device"}, "steps": [
            {"meas": "noise", "name": "Noise first", "ask": "Short the inputs.", "settings": {}},
            {"meas": "thd", "name": "Volts at {level}", "ask": "Connect the outputs again.", "settings": {"thd": dict(THD_PAGE, outV={"level": "V"})}},
            {"meas": "thd", "name": "Generator at -30 dBV", "settings": {"thd": dict(THD_PAGE, drive="Generator", level=-30.0)}}]},
            None, "replace")["id"]
        idle = ("thd.outV (DUT output voltage (RMS)) follows the sequence's level, but has no effect as the page stands now, so the step would "
                "play another level than its own: Level control is “Generator” (it takes effect with “DUT output voltage”). Set it in "
                "the sequence's step, or on the page. ")
        for at, end in ((0, "Nothing was asked for it, and nothing played."), (1, "Nothing played for it.")):
            c.patch_settings({"thd": {"drive": "Output volts"}})
            confirm(c)
            job = c.run_recipe(rid, show=False, levels={"level": "b"}, every=False)
            asked = []
            for _ in range(5):
                j = c.wait_job(job["id"], 60)
                if j["state"] != "waiting":
                    break
                asked.append(j["prompt"]["text"])
                if len(asked) == at + 1:                                                     # the drive changed by hand here
                    c.patch_settings({"thd": {"drive": "Generator"}})
                c.continue_job(job["id"], by="the test")
            assert j["state"] == "done", j
            assert asked == [_reads("Short the inputs.", "noise"), _reads("Connect the outputs again.")][:at + 1]
            kept = c.recipe_runs()[-1]
            assert [x["state"] for x in kept["steps"]] == ["done", "failed", "done"]
            assert kept["steps"][1]["why"] == idle + end
            assert [(r["step"], r["measurement"]) for r in j["results"]] == [(0, "noise"), (2, "thd")]    # step 2 never played
    finally:
        c.shutdown()


def test_a_step_s_fit_before_its_ask_takes_the_gain_read_at_its_own_frequency(tmp_path):
    """Round three, R3's second pass, (c): a step's fit before its ask is worked out with a gain the job read into the
    same load at the frequency the step's own probe reads it. The demo single-ended amplifier reads 1.9 dB less at 20 Hz
    (its coupling) than at 1 kHz: a 1 kHz step asking to check the bias after a 20 Hz step 6 dB down plays 5.15 V in
    the second round, within the ceiling by its own 1 kHz gain. Before, the 20 Hz gain, the latest, said it couldn't
    (+0.9 dBV at the device): it was kept as couldn't run, with nothing asked."""
    c = _series_on(tmp_path, "Single-ended amp", {"load": 8.0})
    try:
        rid = c.save_recipe({"name": "Low, then the bias", "levels": _two_levels(1.0, 5.15), "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "20 Hz, 6 dB under {level}", "settings": {"thd": dict(THD_OUT, fft=16384, freq=20.0, outV={"level": "V", "dB": -6.0})}},
            {"meas": "thd", "name": "1 kHz at {level}", "ask": "Check the bias.", "settings": {"thd": dict(THD_OUT, freq=1000.0, outV={"level": "V"})}}]},
            None, "replace")["id"]
        j, seen = _prompts(c, c.run_recipe(rid, show=False, every="level"))
        assert j["state"] == "done", j.get("error")
        assert [(x[0], x[2], x[3]) for x in seen] == [(0, 1, _reads("Check the bias.")), (1, 1, _reads("Check the bias."))]
        assert [(r["pass"], r["step"]) for r in j["results"]] == [(0, 0), (0, 1), (1, 0), (1, 1)]
        assert not c.jobs[j["id"]].couldnt
        gains = c.jobs[j["id"]].gains
        assert [g["hz"] < 30 for g in gains] == [True, False, True, False] and gains[0]["gain"] < gains[1]["gain"] - 1.5
    finally:
        c.shutdown()


def test_a_step_s_fit_before_its_ask_takes_a_gain_its_probe_read_where_the_level_couldn_t_be_reached(tmp_path):
    """Round three, R3's second pass, (c): a probe's reading is a gain read whether or not the level it was read for
    could be reached. On the demo line stage (300 Ω out: -20 dB into 33 Ω, -5.6 dB into 330 Ω) a step into 33 Ω is
    refused at its probe in the first round; in the second the job knows that gain, so nothing is asked for it (before,
    the 330 Ω gain stood in for it, the 33 Ω load was asked for and the step refused, then the 330 Ω one asked back).
    A gain read into another load is never taken for one into this load. The 330 Ω load, asked for in round 1 for its
    step there alone, stays on into round 2, whose step plays more into it: it is asked for again (the follow-up pass,
    N4)."""
    c = _series_on(tmp_path, "Line stage", {"load": 330.0})
    try:
        rid = c.save_recipe({"name": "Two loads", "levels": _two_levels(0.2, 0.4), "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Into 33 Ω at {level}", "load": 33.0, "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}},
            {"meas": "thd", "name": "Into 330 Ω at {level}", "load": 330.0, "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}}]},
            None, "replace")["id"]
        j, seen = _prompts(c, c.run_recipe(rid, show=False, every="level"))
        assert j["state"] == "done", j.get("error")
        assert [(x[0], x[1], x[2]) for x in seen] == [(0, "load", 0), (0, "load", 1), (1, "load", 1)]   # nothing asked for step 1 in round 2
        assert seen[2][3].startswith("Check the 330 Ω load's rating. The 330 Ω load on now will also take step 2, Into 330 Ω at "
                                     "0.4 V, in round 2, at ")
        assert seen[2][3].endswith(", more than the steps it was connected for: make sure it is rated for the power this step "
                                   "reaches. Then it reads: Level & distortion.")
        assert [(r["pass"], r["step"], r["load"]) for r in j["results"]] == [(0, 1, 330.0), (1, 1, 330.0)]
        why = c.jobs[j["id"]].couldnt[(1, 0)]
        assert "as the gain measured so far reads -20.0" in why and why.endswith("Nothing was asked for it, and nothing played.")
        assert "Only the probe played" in c.jobs[j["id"]].couldnt[(0, 0)]
    finally:
        c.shutdown()


def test_a_square_wave_s_fit_before_a_load_is_asked_for_it_is_worked_out_too(tmp_path):
    """Round three, R3's second pass, (c), for a square wave set in output volts: in the second round, at 500 mW into
    330 Ω (25.7 V peak to peak at the output, more than the demo amplifier's 19 dB gives from the ceiling's 2.83 V),
    nothing is asked for it: the 330 Ω load the round before took off isn't asked for, and the 33 Ω step after it runs
    on the load already there (before, the wave had no check before its ask: the 330 Ω load was asked for, the wave
    refused, and the 33 Ω load asked back). The 33 Ω load, asked for in round 1 for its step there alone, takes more in
    round 2: it is asked for again (the follow-up pass, N4)."""
    c = _series_on(tmp_path, "Push-pull amp", {"load": 330.0})
    try:
        levels = {"level": {"label": "Level into 330 Ω", "default": "a", "choices": [
            {"id": "a", "label": "1 mW", "short": "1 mW", "mw": 1.0}, {"id": "b", "label": "500 mW", "short": "500 mW", "mw": 500.0}]}}
        wave = {"avg": 1, "drive": "Output volts", "fft": 16384, "freq": 10.0, "outVpp": {"level": "V", "times": 2.0}, "range": "Auto", "shape": "Square"}
        rid = c.save_recipe({"name": "Square, then 33 Ω", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "wave", "name": "10 Hz square into 330 Ω at {level}", "load": 330.0, "settings": {"wave": wave}},
            {"meas": "thd", "name": "Into 33 Ω, 20 dB under {level}", "load": 33.0,
             "settings": {"thd": dict(THD_OUT, outV={"level": "V", "dB": -20.0})}}]}, None, "replace")["id"]
        j, seen = _prompts(c, c.run_recipe(rid, show=False, every="level"))
        assert j["state"] == "done", j.get("error")
        assert [(x[0], x[1], x[2]) for x in seen] == [(0, "load", 1), (1, "load", 1)]           # nothing asked for the wave in round 2
        assert seen[1][3].startswith("Check the 33 Ω load's rating. The 33 Ω load on now will also take step 2, Into 33 Ω, 20 dB "
                                     "under 500 mW, in round 2, at ")
        assert [(r["pass"], r["step"], r["load"]) for r in j["results"]] == [(0, 0, 330.0), (0, 1, 33.0), (1, 1, 33.0)]
        why = c.jobs[j["id"]].couldnt[(1, 0)]
        assert why.startswith("25.69 V peak to peak at the device's output takes") and "as the gain measured so far reads" in why
        assert why.endswith("ceiling allows (it is a peak). Nothing was asked for it, and nothing played."), why
    finally:
        c.shutdown()


def test_a_note_in_a_round_after_the_first_is_asked_once_the_step_has_set_its_level(tmp_path):
    """Round three, R3's second pass, (c), for a step whose only question is a note to type: in a round after the first
    it is asked once the step's probe and level setting are done, before anything is recorded, so a step whose level
    the device can't reach asks nothing. The demo amplifier's gain sags about 0.1 dB at 8.84 V (a probe-read gain says
    the generator needs +0.05 dBV, which the ceiling's tenth of a dB takes; at the level it needs +0.15): before, the
    mains volts were asked for, then the step was refused. A round that reaches its level asks it there and keeps it
    with the run."""
    c = _amp_series(tmp_path)
    try:
        rid = c.save_recipe({"name": "Gain, then mains", "levels": _two_levels(1.0, 2.0, 8.8435), "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Gain at {level}", "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}},
            {"meas": "thd", "name": "With mains at {level}", "note": "Mains volts", "settings": {"thd": dict(THD_OUT, outV={"level": "V"})}}]},
            None, "replace")["id"]
        job = c.run_recipe(rid, show=False, every="level")
        seen = []
        for k in range(10):
            j = c.wait_job(job["id"], 120)
            if j["state"] != "waiting":
                break
            seen.append((j["series"]["index"], j["prompt"]["text"], j["progress"]["message"]))
            c.continue_job(job["id"], by="the note test", answer=f"23{k} V")
        assert j["state"] == "done", j.get("error")
        assert [x[:2] for x in seen] == [(0, _reads("Type mains volts to save with the run.")),
                                         (1, _reads("Type mains volts to save with the run."))]
        assert seen[1][2].startswith("Setting the level")              # the second round's: once the level was set
        runs = [c.run_record(r["runId"]) for r in j["results"] if r["step"] == 1]
        assert [r["answers"] for r in runs] == [{"Mains volts": "230 V"}, {"Mains volts": "231 V"}]
        why = c.jobs[j["id"]].couldnt[(2, 1)]
        assert "reaching it takes" in why and why.endswith("Nothing louder was played. Nothing was asked for it."), why
        assert [p for p, _ in c.jobs[j["id"]].couldnt] == [2, 2]
    finally:
        c.shutdown()


def test_an_input_level_within_a_tenth_of_a_db_above_the_ceiling_plays_at_it(tmp_path):
    """Decision W-07: a level the generator plays straight into the device, 1.005 V (+0.04 dBV), is taken as at the 0 dBV
    ceiling and plays there (before, the settings' check refused it and the step couldn't run); 1.02 V (+0.17 dBV) is
    still refused, kept as couldn't run. Round three, R12: the run's settings carry the level as played, and the run
    says it was held, however often it is analysed again (a gain read from it is never taken for one at 1.005 V)."""
    from app import engine as E
    c = _amp_series(tmp_path)
    try:
        levels = {"level": {"label": "Input level", "side": "input", "default": "a", "choices": [
            {"id": "a", "label": "1.005 V", "short": "1.005 V", "volts": 1.005}, {"id": "b", "label": "1.02 V", "short": "1.02 V", "volts": 1.02},
            {"id": "c", "label": "0.5 V", "short": "0.5 V", "volts": 0.5}]}}
        rid = c.save_recipe({"name": "Input ceiling", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Distortion at {level} in", "settings": {"thd": {"drive": "Generator", "level": {"level": "dBV"},
                                                                                       "fft": 8192, "range": "Auto", "xtalk": "Off"}}}]},
                            None, "replace")["id"]
        confirm(c)
        j, _, _ = _through_series(c, c.run_recipe(rid, show=False, levels={"level": "a"}, every=False))
        kept = [r for r in c.recipe_runs() if r["job"] == j["id"]][-1]
        assert kept["steps"][0]["state"] == "done" and j["state"] == "done", kept
        rec = c.run_record(j["runIds"][0])
        assert rec["settings"]["thd"]["level"] == 0.0
        said = "The level was held to the 0 dBV ceiling (asked 1.005 V, played 1 V): a level within 0.1 dB above the ceiling plays at it"
        assert [x["level"] for x in rec["results"]["checks"] if x["text"].startswith(said)] == ["ok"]
        again = E.ANALYSE["thd"](c.session.raw(j["runIds"][0]), rec["settings"])
        assert any(x["text"].startswith(said) for x in again["checks"])
        assert any(x["text"].startswith(said) for x in j["results"][0]["checks"])
        confirm(c)
        j, _, _ = _through_series(c, c.run_recipe(rid, show=False, levels={"level": "c"}, every=False))     # under the ceiling: nothing said
        assert not any("held to" in x["text"] for x in c.run_record(j["runIds"][0])["results"]["checks"])
        confirm(c)
        with pytest.raises(ApiError) as e:        # 1.02 V (+0.17 dBV): an input level is known up front, so it is refused before anything is asked (W-18)
            c.run_recipe(rid, show=False, levels={"level": "b"}, every=False)
        assert e.value.code == "step_unfit" and "at most 0 dBV" in str(e.value)
    finally:
        c.shutdown()


def test_the_stop_that_puts_the_first_load_back_names_the_loads_readably():
    """The restore stop's loads read as the output impedance's own stop has them (10 kΩ, 1 MΩ, never 1e+06 Ω), and with
    no first load it asks for the second one off."""
    def text(r1, r2):
        left = Controller._bench_left(None, {"measurement": "zout", "from": r1, "to": r2}, {})
        return left and left["text"]
    assert text(10000.0, 1e6) == ("Put the 10 kΩ load back on each measured output in place of the 1 MΩ load, as the hookup "
                                  "has it, then Continue.")
    assert text(100000.0, 8.0) == "Put the 100 kΩ load back on each measured output in place of the 8 Ω load, as the hookup has it, then Continue."
    assert text(0.0, 8.0) == "Take the 8 Ω load off each measured output, as the hookup has it, then Continue."
    assert text(8.0, 0.0) == "Put the 8 Ω load back on each measured output, as the hookup has it, then Continue."
    assert text(0.0, 0.0) is None


def test_the_demo_rewires_for_common_mode_only_at_that_step_s_own_stop(tmp_path):
    """A recipe that holds Common-mode rejection: a stop before it (a step's instruction) leaves the simulated input as
    it is, so the step before reads the tone and not what common-mode rejection lets through."""
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        c.new_project("Common mode")
        c.patch_settings(QUICK)
        c.connect()
        confirm(c)
        rid = c.save_recipe({"name": "Then common mode", "steps": [
            {"meas": "thd", "name": "First", "ask": "Nothing to change."},
            {"meas": "cmrr", "name": "Common mode", "settings": {"cmrr": {"pts": "1", "fft": 8192}}}]}, None, "replace")["id"]
        job = c.run_recipe(rid, show=False)
        fake, seen = c.qa.transport, []
        for _ in range(10):
            j = c.wait_job(job["id"], 60)
            if j["state"] != "waiting":
                break
            before = fake.cm_wired
            c.continue_job(job["id"], by="test")
            seen.append((j["prompt"].get("step"), before, fake.cm_wired))
        assert j["state"] == "done", j.get("error")
        assert seen == [("prompt", False, False), ("common mode", False, True)]
        first = c.run_record(j["results"][0]["runId"])["results"]["channels"]["L"]["fundamental"]
        assert first == pytest.approx(-6.0, abs=0.1) and not fake.cm_wired             # the tone itself; put back at the end
    finally:
        c.shutdown()


def test_job_ids_go_on_from_the_project_s_own_after_a_restart_and_another_project_s_ended_job_is_left_behind(tmp_path):
    def launch():
        c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
        c.patch_settings(QUICK)
        return c
    ctl = launch()
    p = ctl.new_project("Ids")
    ctl.connect()
    ids = [finish(ctl, ctl.run("noise"))["id"] for _ in range(3)]
    assert ids == ["j0001", "j0002", "j0003"] and ctl.state()["job"]["id"] == "j0003"
    ctl.new_project("Other")                                 # another project: the ended job was the last one's
    assert ctl.state()["job"] is None and ctl.job_info("j0003")["state"] == "done"
    ctl.shutdown()
    ctl = launch()                                           # a new launch: the count starts again, but not in the project
    ctl.connect()
    ctl.open_project(p["path"])
    assert finish(ctl, ctl.run("noise"))["id"] == "j0004"
    ctl.shutdown()
    import json
    from pathlib import Path
    f = Path(p["path"]) / "project.json"                     # a project kept before it had a count: its log says how far it went
    d = json.loads(f.read_text())
    d.pop("jobCount")
    d["log"].append({"n": 999, "at": "2026-11-16T09:00:00", "kind": "job", "text": "Cancelled", "job": "j0041"})
    f.write_text(json.dumps(d))
    ctl = launch()
    ctl.connect()
    ctl.open_project(p["path"])
    assert finish(ctl, ctl.run("noise"))["id"] == "j0042"
    ctl.shutdown()


def test_job_ids_go_on_from_the_project_s_own_when_it_opens_at_launch(tmp_path):
    """A project opened as the app starts (named at launch, or the last one when the preference says so) goes on from its
    own count too, and the count it keeps is never lowered."""
    import json
    from pathlib import Path

    def launch(**kw):
        c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, **kw)
        c.patch_settings(QUICK)
        return c

    ctl = launch()
    p = ctl.new_project("Ids at launch")
    ctl.connect()
    assert [finish(ctl, ctl.run("noise"))["id"] for _ in range(3)] == ["j0001", "j0002", "j0003"]
    ctl.shutdown()
    f = Path(p["path"]) / "project.json"
    ctl = launch(project=p["path"])                          # straight into the project, as the command line's --project does
    ctl.connect()
    assert finish(ctl, ctl.run("noise"))["id"] == "j0004"
    ctl.shutdown()
    assert json.loads(f.read_text())["jobCount"] == 4
    Store(tmp_path / "data", config_dir=tmp_path / "cfg").set_prefs({"openLastAtStart": True})
    ctl = launch()                                           # the last project, opened at start
    assert ctl.session is not None and ctl.session.name == "Ids at launch"
    ctl.connect()
    assert finish(ctl, ctl.run("noise"))["id"] == "j0005"
    ctl.shutdown()
    d = json.loads(f.read_text())
    assert d["jobCount"] == 5
    d["jobCount"] = 2                                        # a count behind what the log names: the log wins
    f.write_text(json.dumps(d))
    ctl = launch(project=p["path"])
    ctl.connect()
    assert finish(ctl, ctl.run("noise"))["id"] == "j0006"
    ctl.shutdown()
    assert json.loads(f.read_text())["jobCount"] == 6


def test_a_live_error_stops_the_stream_and_silences_the_outputs(ctl):
    from qa403 import TransferError
    confirm(ctl)
    ctl.live_start("thd")
    t0 = time.time()
    while ctl.live_latest(0) is None and time.time() - t0 < 20:
        time.sleep(0.02)
    session = ctl.live.session

    def late(timeout=None):                     # a block that never comes in time: the stream itself is still going
        raise TransferError("no live block within 1.0 s")
    session.next_block = late
    t0 = time.time()
    while not ctl.live.error and time.time() - t0 < 20:
        time.sleep(0.02)
    assert "no live block" in ctl.live.error
    t0 = time.time()
    while session.running and time.time() - t0 < 10:
        time.sleep(0.02)
    assert not session.running and not ctl.qa.armed     # stopped and disarmed, not left playing until someone clicks
    ctl.live_stop()


def test_live_glitches_the_recorder_and_the_diagnostics_bundle(tmp_path):
    import zipfile
    import numpy as np
    from qa403.fake import FakeAnalyzer
    fakes = []

    def make():
        # paced as the real analyzer is: unpaced, the simulator outruns the analysis and drops most blocks
        f = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, realtime=True)
        f.pops = [(100000, 0.004)]                                          # one crackle, on both inputs, 2 s in
        fakes.append(f)
        return f
    ctl = Controller(Store(tmp_path), demo=True, fake_realtime=False, fake_factory=make)
    ctl.new_project("Diag")
    ctl.patch_settings(QUICK)
    ctl.connect()
    confirm(ctl)
    ctl.patch_settings({"thd": {"fft": 16384, "avg": 1, "liveHop": "Faster", "range": 6}})
    ctl.live_start("thd")
    t0 = time.time()
    while ctl.live_latest(0) is None and time.time() - t0 < 20:
        time.sleep(0.02)
    rec = ctl.live_record(1.0)
    assert rec["path"].endswith("_thd.wav") and not rec["done"]
    t0 = time.time()
    while not ctl.live.recording()["done"] and time.time() - t0 < 30:
        time.sleep(0.02)
    t0 = time.time()
    while "glitch" not in ctl.state()["alerts"] and time.time() - t0 < 30:
        time.sleep(0.02)
    live = ctl.state()["live"]
    ctl.live_stop()
    al = ctl.state()["alerts"]["glitch"]
    assert al["count"] == 2 and "4 mV" in al["where"]                    # once per input, though eight blocks saw it
    assert live["glitches"] and live["glitches"][-1]["peakV"] == pytest.approx(0.004, rel=0.15)
    raw = open(rec["path"], "rb").read()
    assert raw[:4] == b"RIFF" and raw[8:12] == b"WAVE" and int.from_bytes(raw[20:22], "little") == 3   # float
    data = np.frombuffer(raw[44:], dtype="<f4").reshape(-1, 2)
    assert len(data) == 48000 and int.from_bytes(raw[40:44], "little") == len(raw) - 44
    d = np.abs(np.diff(data[:, 0]))
    assert d.max() < 2 * np.pi * 1000 / 48000 * np.abs(data[:, 0]).max() * 1.2 + 0.0045   # continuous: no repeats, no gaps
    with pytest.raises(ApiError):
        ctl.live_record(1.0)                                                 # not live
    b = ctl.diagnostics_bundle({"inflight": {}, "done": [("12:00:00", "GET", "/api/v1/state", 0.01)]})
    names = zipfile.ZipFile(b["path"]).namelist()
    for n in ("about.json", "status.json", "settings.json", "project.json", "requests.json", "alerts.json"):
        assert n in names
    ctl.shutdown()


def test_a_user_weighting_curve(ctl, tmp_path):
    import numpy as np
    from qa403 import measure as M
    ctl.patch_settings({"noise": {"fft": 16384, "avg": 2, "weight": "None"}})
    finish(ctl, ctl.run("noise"))
    flat = ctl.results("noise")["results"]["channels"]["L"]["rms"]
    ctl.patch_settings({"noise": {"weight": "User"}})
    j = ctl.wait_job(ctl.run("noise")["id"], 60)                           # no curve yet: the run says so
    assert j["state"] == "failed" and "no curve" in j["error"]
    ctl.patch_settings({"noise": {"weight": "None"}})
    ctl.set_user_weighting("minus 20", [[10, -20.0], [30000, -20.0]])
    ctl.patch_settings({"noise": {"weight": "User"}})                      # a curve imported after the run applies to it
    assert ctl.results("noise")["results"]["channels"]["L"]["rms"] == pytest.approx(flat - 20, abs=0.05)
    finish(ctl, ctl.run("noise"))
    r = ctl.results("noise")["results"]
    assert r["channels"]["L"]["rms"] == pytest.approx(flat - 20, abs=0.6) and r["weighting"] == "User"
    # the A curve as a table reads as A-weighting does
    f = np.geomspace(10, 24000, 400)
    a_tab = [[float(x), float(10 * np.log10(M.a_weighting(np.array([x]))[0]))] for x in f]
    (tmp_path / "a.txt").write_text("Hz\tdB\n" + "\n".join(f"{x:.3f}\t{g:.4f}" for x, g in a_tab))
    assert len(ctl.set_user_weighting(path=str(tmp_path / "a.txt"))["userWeighting"]["points"]) == 400
    finish(ctl, ctl.run("noise"))
    L = ctl.results("noise")["results"]["channels"]["L"]
    assert L["rms"] == pytest.approx(L["a"], abs=0.1)
    rid = ctl.current["noise"]
    assert ctl.run_record(rid)["settings"]["userWeighting"]["name"] == "a"   # the run keeps the curve it was made with
    assert ctl.setup()["userWeighting"]["name"] == "a"
    path = ctl.session.path
    ctl.close_project()
    ctl.open_project(str(path))
    assert ctl.get_settings()["userWeighting"]["name"] == "a"                # saved with the project
    assert ctl.set_user_weighting(points=None)["userWeighting"] is None
    with pytest.raises(ApiError):
        ctl.set_user_weighting("bad", [[1000, 0]])


def test_a_user_weighting_file_is_read_as_written_or_refused(ctl, tmp_path):
    pts = [(20, -50.5), (50, -30.2), (100, -19.1), (200, -10.9), (500, -3.2), (1000, 0.0), (2000, 1.2), (5000, 0.5), (10000, -2.5), (20000, -9.3)]
    want = [[float(f), float(d)] for f, d in pts]
    kept = {"tab": "\n".join(f"{f}\t{d}" for f, d in pts),
            "units": "\n".join(f"{f} Hz, {d} dB" for f, d in pts),
            "commas": "Hz;dB\n" + "\n".join(f"{f:.1f};{d:.1f}".replace(".", ",") for f, d in pts),
            "title": "A-weighting, 20 Hz to 20 kHz\nHz\tdB\n" + "\n".join(f"{f}\t{d}" for f, d in pts)}
    for name, text in kept.items():
        (tmp_path / "c.txt").write_text(text, encoding="utf-8")
        assert ctl.set_user_weighting(path=str(tmp_path / "c.txt"))["userWeighting"]["points"] == want, name
    refused = {"three columns": ("\n".join(f"{i + 1}, {f}, {d}" for i, (f, d) in enumerate(pts)), "3 numbers"),
               "thousands with a space": ("\n".join(f"{f:,}".replace(",", " ") + f"\t{d}" for f, d in pts), "3 numbers"),
               # a line led by a number with words among the points isn't read as one
               "words among the points": ("\n".join(f"{f}\t{d}" for f, d in pts[:3]) + "\n48 kHz 24 bit\n"
                                          + "\n".join(f"{f}\t{d}" for f, d in pts[3:]), "Line 4 holds words"),
               # an index column then Hz: 'gains' of 20 to 20000 dB, which overflowed every reading through the curve
               "index and Hz": ("\n".join(f"{i + 1}\t{f}" for i, (f, d) in enumerate(pts)), "±120 dB"),
               "below 1 Hz": ("0.5\t-80\n" + "\n".join(f"{f}\t{d}" for f, d in pts), "1 Hz to 200 kHz")}
    for name, (text, words) in refused.items():
        (tmp_path / "c.txt").write_text(text, encoding="utf-8")
        with pytest.raises(ApiError) as e:
            ctl.set_user_weighting(path=str(tmp_path / "c.txt"))
        assert e.value.code == "bad_curve" and words in e.value.message, (name, e.value.message)
        assert ctl.get_settings()["userWeighting"]["points"] == want, name          # the curve before stays
    with pytest.raises(ApiError):
        ctl.set_user_weighting("big", [[20, 20000.0], [20000, 0.0]])
    assert max(abs(p[1]) for p in ctl.get_settings()["userWeighting"]["points"]) <= 120


def test_a_curve_file_title_led_by_numbers_is_no_point_and_khz_is_read_in_hz_tones2_16(ctl, tmp_path):
    """tones2-16-again: a title line led by a number ('48 kHz 24 bit', '1 kHz = 0 dB', '2 mics, 3 positions') was kept
    as a point (48 Hz, +24 dB) without a word, and '1 kHz' was read as 1 Hz. The title is now refused, naming its line."""
    pts = [(20, -50.5), (100, -19.1), (1000, 0.0), (10000, -2.5), (20000, -9.3)]
    want = [[float(f), float(d)] for f, d in pts]
    body = "\n".join(f"{f}\t{d}" for f, d in pts)
    (tmp_path / "c.txt").write_text("# 48 kHz 24 bit\n" + body, encoding="utf-8")
    assert ctl.set_user_weighting(path=str(tmp_path / "c.txt"))["userWeighting"]["points"] == want
    # A title led by a number can't be told from a point with a note ('1000 Hz 0 dB ref', '20 -50.5 (lower limit)'):
    # skipped as a title, a curve's first point went without a word and the curve was drawn through where it had been.
    # Either is refused, naming the line, and the curve before stays.
    for first, rest in (("48 kHz 24 bit", body), ("1 kHz = 0 dB", body), ("2 mics, 3 positions", body),
                        ("20 Hz to 20 kHz", body), ("3 points", body),
                        ("1000 Hz 0 dB ref", "20\t-50.5\n100\t-19.1\n10000\t-2.5\n20000\t-9.3"),
                        ("20\t-50.5\t(lower limit)", "\n".join(f"{f}\t{d}" for f, d in pts[1:]))):
        (tmp_path / "c.txt").write_text(first + "\n" + rest, encoding="utf-8")
        with pytest.raises(ApiError) as e:
            ctl.set_user_weighting(path=str(tmp_path / "c.txt"))
        assert e.value.code == "bad_curve" and e.value.message.startswith("Line 1 holds words"), (first, e.value.message)
        assert "a title or a point" in e.value.message and "with #" in e.value.message, e.value.message
        assert ctl.get_settings()["userWeighting"]["points"] == want, first
    # a note after # on a point's line is passed over, as the refusal advises
    (tmp_path / "c.txt").write_text("\n".join(f"{f}\t{d}\t# point {i}, 48 kHz" for i, (f, d) in enumerate(pts)), encoding="utf-8")
    assert ctl.set_user_weighting(path=str(tmp_path / "c.txt"))["userWeighting"]["points"] == want
    # '1k2' (a resistor's way of writing 1200) was read as 1000.02 Hz: refused, naming the line
    (tmp_path / "c.txt").write_text("20\t-50.5\n100\t-19.1\n1k2\t0\n10k\t-2.5\n20k\t-9.3", encoding="utf-8")
    with pytest.raises(ApiError) as e:
        ctl.set_user_weighting(path=str(tmp_path / "c.txt"))
    assert e.value.code == "bad_curve" and e.value.message.startswith("Line 3 holds words"), e.value.message
    # units a curve file is written with, after its numbers on every line: read, not taken for titles
    for hz, db in (("Hz", "dBA"), ("Hertz", "dB"), ("Hz", "dB(A)"), ("Hz", "dB SPL"), ("Hz", "dBSPL")):
        (tmp_path / "c.txt").write_text("\n".join(f"{f} {hz}\t{d} {db}" for f, d in pts), encoding="utf-8")
        assert ctl.set_user_weighting(path=str(tmp_path / "c.txt"))["userWeighting"]["points"] == want, (hz, db)
    for text in ("20 Hz\t-50.5\n100 Hz\t-19.1\n1 kHz\t0\n10 kHz\t-2.5\n20 kHz\t-9.3",
                 "20\t-50.5\n100\t-19.1\n1k\t0\n10k\t-2.5\n20k\t-9.3",
                 "20 Hz, -50.5 dB\n100 Hz, -19.1 dB\n1 kHz, 0 dB\n10 kHz, -2.5 dB\n20 kHz, -9.3 dB"):
        (tmp_path / "c.txt").write_text(text, encoding="utf-8")
        assert ctl.set_user_weighting(path=str(tmp_path / "c.txt"))["userWeighting"]["points"] == want, text
    (tmp_path / "c.txt").write_text("1000\t-20\n" + body, encoding="utf-8")
    with pytest.raises(ApiError) as e:
        ctl.set_user_weighting(path=str(tmp_path / "c.txt"))
    assert "two gains at 1000 Hz" in e.value.message and "title" not in e.value.message



def test_a_divider_before_the_inputs_is_taken_out_everywhere(tmp_path):
    from qa403.fake import FakeAnalyzer
    # a device with 26 dB of gain read through 20 dB dividers on both inputs (the simulator's "device" has +6 in all)
    ctl = Controller(Store(tmp_path), demo=True, fake_realtime=False,
                     fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=6.0, realtime=False))
    ctl.new_project("Divider")
    ctl.patch_settings(QUICK)
    ctl.connect()
    key0 = ctl.hookup_info()["key"]
    ctl.patch_settings({"path": {"extL": -20.0, "extR": -20.0}, "thd": {"range": "Auto", "level": -6.0, "xtalk": "Off"},
                        "session": {"dut": "device", "device": "amp", "load": 8.0}})
    hk = ctl.hookup_info()
    assert hk["key"] != key0 and any("-20 dB" in c for c in hk["checks"])
    confirm(ctl)
    finish(ctl, ctl.run("thd"))
    r = ctl.results("thd")["results"]
    assert r["channels"]["L"]["gain"] == pytest.approx(26.0, abs=0.05) and r["channels"]["L"]["level"] == pytest.approx(20.0, abs=0.05)
    assert r["inputRange"] == 6                       # +20 dBV at the device is 0 dBV at the analyzer: the +6 range, not +24
    assert r["channels"]["L"]["watts"] == pytest.approx(100.0 / 8.0, rel=0.02)
    ctl.patch_settings({"thd": {"drive": "Output volts", "outV": 5.0}})           # set at the device's output: 5 V there
    finish(ctl, ctl.run("thd"))
    assert ctl.results("thd")["results"]["channels"]["L"]["volts"] == pytest.approx(5.0, rel=0.01)
    assert ctl.all_changes()["thd"]["run"] == []
    ctl.patch_settings({"path": {"extL": 0.0}})
    assert any(c["key"] == "extL" for c in ctl.all_changes()["thd"]["run"])       # a run setting: shown as changed
    ctl.shutdown()


def test_a_cancelled_sweep_keeps_its_steps(ctl):
    confirm(ctl)
    ctl.patch_settings({"tvf": {"pts": "12", "fft": 32768}, "limits": {"on": True, "tvf": 0.0}})      # a limit every step passes
    job = ctl.run("tvf")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and ctl.job_info(job["id"])["progress"].get("k", 0) < 4:
        time.sleep(0.005)
    ctl.cancel_job(job["id"])
    j = ctl.wait_job(job["id"], 60)
    assert j["state"] == "cancelled" and not ctl.status()["armed"]
    assert len(j["runIds"]) == 1 and len(ctl.runs()) == 1
    r = ctl.results("tvf")["results"]
    assert r["stopped"].startswith("cancelled") and 2 <= len(r["steps"]) < 121
    assert r["floors"] is None                              # no silent pass after a cancel
    assert any("cancelled" in c["text"] for c in r["checks"])
    # kept with no verdict (decision F9): graded on the steps it reached, it would read as passed
    assert ctl.run_record(j["runIds"][0])["verdict"] is None
    assert j["results"][0]["verdict"] is None and j["results"][0]["cancelled"] is True
    # and none on show or as an overlay either: the page doesn't grade it again
    assert ctl.results("tvf")["verdict"] is None and ctl.run_results(j["runIds"][0])["verdict"] is None
    ctl.open_run(j["runIds"][0])
    assert ctl.results("tvf")["verdict"] is None


def test_a_family_of_sweeps_from_one_run(ctl):
    confirm(ctl)
    with pytest.raises(ApiError):
        ctl.patch_settings({"tvf": {"nest": "-20, x"}})
    with pytest.raises(ApiError):
        ctl.patch_settings({"tvf": {"nest": "-50, -40, -30, -20, -15"}})         # four at most
    ctl.patch_settings({"tvf": {"pts": "1", "fft": 8192, "level": -10.0, "nest": "-30, -20, -10", "floor": "Off"}})
    j = finish(ctl, ctl.run("tvf"))
    assert len(j["runIds"]) == 3 and [r["summary"].split(":")[0] for r in j["results"]] == ["-30 dBV", "-20 dBV", "-10 dBV"]
    assert ctl.state()["overlays"]["tvf"] == j["runIds"][:2] and ctl.state()["current"]["tvf"] == j["runIds"][2]
    levels = [ctl.run_results(rid)["results"]["level"] for rid in j["runIds"]]
    assert levels == [-30.0, -20.0, -10.0]
    assert ctl.run_record(j["runIds"][0])["nest"] == {"label": "-30 dBV", "index": 0, "of": 3}
    assert ctl.runs()[0]["nest"]["label"] == "-30 dBV"
    assert not ctl.all_changes()["tvf"]["run"]                                    # the last run is the one in the settings
    ctl.patch_settings({"tvf": {"nest": ""}, "tvl": {"from": -30, "to": -10, "step": 10, "fft": 8192, "nest": "100", "floor": "Off"}})
    j = finish(ctl, ctl.run("tvl"))
    assert [ctl.run_results(rid)["results"]["freq"] for rid in j["runIds"]] == pytest.approx([100.0, 1000.0], rel=0.01)


def test_a_stored_calibration_and_a_correction_curve(ctl, tmp_path):
    confirm(ctl)
    ctl.patch_settings({"fr": {"len": 65536, "level": -10.0}})
    with pytest.raises(ApiError):
        ctl.set_fr_calibration()                                            # nothing measured yet
    j = finish(ctl, ctl.run("fr"))
    r0 = ctl.results("fr")["results"]
    assert r0["corrected"] == {"cal": None, "curve": None}
    info = ctl.set_fr_calibration()
    assert info["cal"]["runId"] == j["runIds"][0] and info["cal"]["rate"] == 48000 and info["cal"]["channels"] == ["L", "R"]
    ctl.patch_settings({"fr": {"cal": "On"}})                               # the run against itself: nothing left
    r = ctl.results("fr")["results"]
    assert r["corrected"]["cal"]["runId"] == j["runIds"][0]
    L = r["channels"]["L"]
    assert abs(L["gain1k"]) < 1e-3 and abs(L["flatMin"]) < 2e-3 and abs(L["flatMax"]) < 2e-3 and abs(L["phase20k"]) < 0.01
    # a curve: 6 dB down everywhere, 10 degrees of lag
    c = ctl.set_fr_curve("pad", [[10, -6.0, -10.0], [30000, -6.0, -10.0]])
    assert c["curve"] == {"name": "pad", "points": 2, "from": 10.0, "to": 30000.0, "phase": True}
    ctl.patch_settings({"fr": {"corr": "On"}})
    L = ctl.results("fr")["results"]["channels"]["L"]
    assert L["gain1k"] == pytest.approx(6.0, abs=1e-3) and L["phase20k"] == pytest.approx(10.0, abs=0.02)
    (tmp_path / "mic.frd").write_text("* a microphone file\n20 1.5\n1000 0.0\n20000 -2.0\n")
    assert ctl.set_fr_curve(path=str(tmp_path / "mic.frd"))["curve"] == {"name": "mic", "points": 3, "from": 20.0, "to": 20000.0, "phase": False}
    r = ctl.results("fr")["results"]
    assert r["corrected"]["curve"] == "mic" and r["channels"]["L"]["gain1k"] == pytest.approx(0.0, abs=0.01)
    assert r["channels"]["L"]["flatMax"] == pytest.approx(2.0, abs=0.05)    # 20 kHz, 2 dB taken out, reads 2 dB up
    path = ctl.session.path
    assert ctl.setup()["frCorrection"]["curve"]["name"] == "mic"
    ctl.close_project()
    ctl.open_project(str(path))
    assert ctl.fr_correction()["cal"]["runId"] == j["runIds"][0] and ctl.fr_correction()["curve"]["name"] == "mic"
    assert ctl.clear_fr_calibration()["cal"] is None and ctl.set_fr_curve(points=None)["curve"] is None
    ctl.patch_settings({"fr": {"cal": "On", "corr": "On"}})
    assert sum("is on but" in c["text"] for c in ctl.results("fr")["results"]["checks"]) == 2
    with pytest.raises(ApiError):
        ctl.set_fr_curve("bad", [[1000, 0]])


def test_repeat_runs_again_and_again_and_keeps_the_last_pass(ctl):
    confirm(ctl)
    for m in ("thd", "zout", "trend"):
        with pytest.raises(ApiError):
            ctl.repeat(m)
    ctl.patch_settings({"wave": {"fft": 16384}})
    job = ctl.repeat("wave")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and ctl.job_info(job["id"])["cycle"] < 3:
        time.sleep(0.01)
    j = ctl.job_info(job["id"])
    assert j["kind"] == "repeat" and j["cycle"] >= 3 and j["state"] == "running"
    r = ctl.results("wave")
    assert r["runId"] is None and r["results"]["meas"] == "wave" and len(ctl.runs()) == 0      # on show, not saved yet
    ctl.patch_settings({"wave": {"freq": 500.0}})                                              # the next pass uses it
    seen = j["cycle"]
    while time.monotonic() < deadline and ctl.job_info(job["id"])["cycle"] < seen + 2:
        time.sleep(0.01)
    ctl.cancel_job(job["id"])
    j = ctl.wait_job(job["id"], 60)
    assert j["state"] == "done" and len(j["runIds"]) == 1 and len(ctl.runs()) == 1 and not ctl.status()["armed"]
    r = ctl.results("wave")
    assert r["runId"] == j["runIds"][0] and r["results"]["freq"] == pytest.approx(500.0, rel=0.01)
    assert ctl.run_record(j["runIds"][0])["repeat"] == j["cycle"]


def test_a_repeat_that_ends_in_an_error_keeps_its_last_full_pass_and_shows_no_result_without_a_run(ctl, monkeypatch):
    import threading
    from app import engine as E
    confirm(ctl)
    r0 = finish(ctl, ctl.run("fr"))["runIds"][0]
    real = E.ANALYSE["fr"]
    passes = []
    held = {n: (threading.Event(), threading.Event()) for n in (2, 4)}

    def held_after(raw, s):                                    # a pass ends: the page is changed before the next starts
        passes.append(1)
        if len(passes) in held:
            held[len(passes)][0].set()
            assert held[len(passes)][1].wait(20)
        return real(raw, s)
    monkeypatch.setitem(E.ANALYSE, "fr", held_after)
    job = ctl.repeat("fr")
    for n, change in ((2, {"fr": {"level": -30.0}}), (4, {"session": {"dut": "device", "device": "A device"}})):
        assert held[n][0].wait(30)
        ctl.patch_settings(change)                             # the level, then what's connected: the hookup lapses
        held[n][1].set()
    j = ctl.wait_job(job["id"], 60)
    assert j["state"] == "failed" and "hookup" in j["error"] and j["cycle"] == 4
    assert len(j["runIds"]) == 1 and j["runIds"][0] != r0
    rid = j["runIds"][0]
    assert ctl.results("fr")["runId"] == rid and ctl.state()["current"]["fr"] == rid
    assert ctl.run_record(rid)["repeat"] == 4
    before, stamp = ctl.results("fr")["results"]["summary"], ctl.state()["stamps"].get("fr")
    ctl.patch_settings({"fr": {"norm": "Absolute", "smooth": "3"}})     # the kept run is worked out again as now set
    assert ctl.state()["stamps"].get("fr") != stamp and ctl.results("fr")["results"]["summary"] != before


def test_a_repeat_whose_hookup_is_withdrawn_mid_pass_keeps_the_pass_before(ctl, monkeypatch):
    import threading
    from app import engine as E
    confirm(ctl)
    real = E.ACQUIRE["fr"]
    passes, entered, go = [], threading.Event(), threading.Event()

    def third_held(ctx):
        passes.append(1)
        if len(passes) == 3:
            entered.set()
            assert go.wait(20)
        return real(ctx)
    monkeypatch.setitem(E.ACQUIRE, "fr", third_held)
    job = ctl.repeat("fr")
    assert entered.wait(30)
    ctl.revoke_hookup()
    go.set()
    j = ctl.wait_job(job["id"], 60)
    assert j["state"] == "cancelled" and j["cycle"] == 2 and len(j["runIds"]) == 1
    assert ctl.results("fr")["runId"] == j["runIds"][0] == ctl.state()["current"]["fr"]


def test_a_repeat_that_keeps_no_pass_puts_the_run_before_back_on_show(ctl, monkeypatch):
    confirm(ctl)
    r0 = finish(ctl, ctl.run("fr"))["runIds"][0]

    def cannot_keep(job, m, last):
        raise OSError("disk full")
    monkeypatch.setattr(ctl, "_keep_repeat_pass", cannot_keep)
    job = ctl.repeat("fr")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and ctl.job_info(job["id"])["cycle"] < 2:
        time.sleep(0.01)
    ctl.cancel_job(job["id"])
    j = ctl.wait_job(job["id"], 60)
    assert j["state"] == "failed" and "disk full" in j["error"] and j["runIds"] == []
    assert ctl.results("fr")["runId"] == r0 == ctl.state()["current"]["fr"]


def test_a_picture_with_overlays_zoom_title_and_stamp(ctl):
    pytest.importorskip("matplotlib")
    confirm(ctl)
    ctl.patch_settings({"wave": {"fft": 16384}, "tvl": {"from": -30, "to": -10, "step": 10, "fft": 8192, "floor": "Off"}})
    a = finish(ctl, ctl.run("tvl"))["runIds"][0]
    ctl.patch_settings({"tvl": {"freq": 3000.0}})
    b = finish(ctl, ctl.run("tvl"))["runIds"][0]
    w1 = finish(ctl, ctl.run("wave"))["runIds"][0]
    w2 = finish(ctl, ctl.run("wave"))["runIds"][0]
    plain = ctl.export_png(b, None, None)
    both = ctl.export_png(b, None, None, overlays=[a], zoom={"x0": -25.0, "x1": -12.0}, title="Before and after", stamp=True)
    assert both["path"].endswith(f"{b}_tvl_light_with_{a}.png") and both["bytes"] != plain["bytes"]
    ctl.set_overlays("wave", [w1])
    assert ctl.export_png(w2, None, None, overlays=True, stamp="bench 2")["path"].endswith(f"_with_{w1}.png")      # a graph with no overlays of its own
    with pytest.raises(ApiError):
        ctl.export_png(b, None, None, overlays=[w1])                    # another measurement's run
    from app import plots
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots()
    rb, ra = ctl.run_results(b)["results"], ctl.run_results(a)["results"]
    plots.draw(ax, "tvl", rb, ctl.get_settings(), "thdn")
    n0 = len(ax.lines)
    plots.draw_overlays(ax, "tvl", [("r1", ra)], ctl.get_settings(), "thdn", "bw")
    assert len(ax.lines) == n0 + 2 and ax.lines[-1].get_linestyle() != "-"     # both channels of the overlay, dashed
    plt.close(fig)


def test_a_spectrum_at_full_resolution(ctl):
    confirm(ctl)
    ctl.patch_settings({"thd": {"fft": 65536, "freq": 1000.0, "level": -10.0}})
    j = finish(ctl, ctl.run("thd"))
    whole = ctl.results("thd")["results"]["graph"]["spectrum"]
    z = ctl.spectrum_zoom("thd", 900.0, 1100.0)
    sp = z["spectrum"]
    assert z["runId"] == j["runIds"][0] and sp["fmin"] == 900.0 and sp["fmax"] == 1100.0 and sp["cols"] == whole["cols"]
    assert sp["binHz"] == pytest.approx(48000 / 65536, rel=1e-4)
    f = [sp["fmin"] * (sp["fmax"] / sp["fmin"]) ** ((i + 0.5) / sp["cols"]) for i in range(sp["cols"])]
    i = max(range(sp["cols"]), key=lambda k: sp["Lmx"][k])
    assert abs(f[i] - 1000.0) < 1.0 and sp["Lmx"][i] / 10 == pytest.approx(-10.0, abs=0.2)       # the tone, where it is
    # bin by bin: 200 Hz hold 273 bins, so most columns repeat a neighbour's bin, and the lobe's skirt is resolved
    assert len(set(sp["Lmx"])) < sp["cols"] and sp["Lmx"][i] - sp["Lmx"][i + 40] > 40
    for bad in ((1000.0, 900.0), (0.0, 100.0)):
        with pytest.raises(ApiError):
            ctl.spectrum_zoom("thd", *bad)
    with pytest.raises(ApiError):
        ctl.spectrum_zoom("fr", 100.0, 200.0)


def test_a_note_can_be_a_box(ctl):
    confirm(ctl)
    ctl.patch_settings({"thd": {"fft": 8192}})
    rid = finish(ctl, ctl.run("thd"))["runIds"][0]
    out = ctl.set_annotations(rid, [{"view": "Spectrum", "x": 1000.0, "y": -10.0, "text": "the tone"},
                                    {"view": "Spectrum", "x": 2000.0, "y": -100.0, "x2": 6000.0, "y2": -140.0, "text": "harmonics"}])
    assert "x2" not in out[0] and out[1]["x2"] == 6000.0 and out[1]["y2"] == -140.0
    assert ctl.results("thd")["annotations"][1]["text"] == "harmonics"
    with pytest.raises(ApiError):
        ctl.set_annotations(rid, [{"view": "Spectrum", "x": 1.0, "y": 1.0, "x2": 5.0, "text": "half a box"}])
    plots = pytest.importorskip("app.plots")
    pytest.importorskip("matplotlib")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots()
    plots.draw(ax, "thd", ctl.results("thd")["results"], ctl.get_settings(), "spectrum", "light", out)
    assert len(ax.patches) == 1 and [t.get_text() for t in ax.texts if t.get_text()[:2] in ("1.", "2.")] == ["1. the tone", "2. harmonics"]
    plt.close(fig)


def test_nothing_is_ticked_any_more_and_what_an_earlier_version_saved_still_opens(ctl):
    """Ticked measurements, their list of loads and their questions are gone: a recipe has steps with loads and
    questions of their own. A list of measurements still runs as one job; settings saved with the old groups load."""
    s = ctl.get_settings()
    assert "sequence" not in s and "prompts" not in s and "loadList" not in s["session"]
    assert "mode" not in ctl.state()["view"]
    for patch in ({"sequence": {"thd": True}}, {"prompts": {"noise": "Short the input"}}, {"session": {"loadList": "8, 4"}}):
        with pytest.raises(ApiError):
            ctl.patch_settings(patch)
    for nothing in (None, [], "thd", [1, 2]):
        with pytest.raises(ApiError) as e:
            ctl.run_sequence(nothing)
        assert e.value.code == "empty_sequence"
    # a project saved by an earlier version: what is gone is dropped, the rest is kept
    old = dict(copy.deepcopy(s), sequence={"thd": True, "noise": True}, prompts={"noise": "Short the input"})
    old["session"] = dict(old["session"], loadList="8, 4", device="an amplifier")
    merged = ctl._merge_defaults(old)
    assert "sequence" not in merged and "prompts" not in merged and "loadList" not in merged["session"] and merged["session"]["device"] == "an amplifier"
    # and a setup file from then applies without a complaint about them
    setup = dict(ctl.setup(), settings={"sequence": {"thd": True}, "prompts": {"noise": "x"}, "session": {"loadList": "8, 4"}, "thd": {"freq": 2000.0}})
    r = ctl.apply_setup(setup)
    assert r["ignored"] == [] and ctl.get_settings()["thd"]["freq"] == 2000.0
    ctl.patch_settings({"thd": {"fft": 8192}, "noise": {"fft": 8192}})
    confirm(ctl)
    j = ctl.wait_job(ctl.run_sequence(["thd", "noise"])["id"], 60)
    assert j["state"] == "done" and j["kind"] == "sequence" and len(j["runIds"]) == 2 and ctl.hookup is not None      # nothing asked: the hookup stands
    assert [ctl.run_record(r).get("sequence") for r in j["runIds"]] == [j["id"], j["id"]]


def test_a_report_with_every_view_graded_results_contents_and_the_runs_together(ctl):
    pytest.importorskip("matplotlib")
    from pathlib import Path
    from app import report as RP
    confirm(ctl)
    ctl.patch_settings({"thd": {"fft": 8192}, "noise": {"fft": 8192}, "limits": {"thd": -100.0, "noise": -200.0, "on": True}})
    a = finish(ctl, ctl.run("thd"))["runIds"][0]
    b = finish(ctl, ctl.run("thd"))["runIds"][0]
    c = finish(ctl, ctl.run("noise"))["runIds"][0]
    pages = lambda p: len(__import__("re").findall(rb"/Type /Page[^s]", Path(p).read_bytes()))  # noqa: E731
    plain = RP.make_report(ctl, "pdf", scope="all", sections={"grades": False})
    assert plain["pages"] == pages(plain["files"][0]) >= 4 and plain["views"][a] == ["spectrum"]      # the summary and a page per run (and readings that ran over)
    full = RP.make_report(ctl, "pdf", scope="all", views="all", sections={"contents": True, "harmonics": True, "combined": True})
    # thd: 8 views (1 + 7 more, about three to a page as they flow) and a harmonics page; noise: 6 views (1 + 5 more);
    # thd's two runs together, and side by side
    assert full["views"][a] == ["spectrum", "bands", "waveform", "residual", "xy", "transfer", "envelope", "spectrogram"] and full["views"][c][0] == "spectrum" and len(full["views"][c]) == 6
    assert full["pages"] == pages(full["files"][0]) >= plain["pages"] + 1 + 2 * (2 + 1) + 1 + 2    # contents; more views, harmonics; together, side by side
    assert Path(full["files"][0]).stat().st_size > Path(plain["files"][0]).stat().st_size
    g = {x["runId"]: x for x in full["grades"]}
    assert g[a]["grade"] == "pass" and g[a]["byDb"] > 3 and g[a]["unit"] == "dB" and g[c]["grade"] == "fail" and g[c]["byDb"] < 0
    close = RP.make_report(ctl, "pdf", [a], margin_db=40.0)["grades"][0]
    assert close["grade"] == "marginal" and close["byDb"] == g[a]["byDb"]
    # named views: by the plot's name or the setting's label; a list applies wherever it fits
    assert RP.make_report(ctl, "pdf", scope="all", views={"thd": ["Waveform", "spectrum"]})["views"] == {a: ["waveform", "spectrum"], b: ["waveform", "spectrum"], c: ["spectrum"]}
    assert RP.make_report(ctl, "pdf", scope="all", views=["hum"])["views"] == {a: ["spectrum"], b: ["spectrum"], c: ["hum"]}
    for kw in ({"views": "some"}, {"views": {"thd": ["nope"]}}, {"views": {"nope": ["spectrum"]}}, {"margin_db": -1}, {"margin_db": "x"}, {"views": 3}):
        with pytest.raises(ApiError):
            RP.make_report(ctl, "pdf", scope="all", **kw)
    # grading: a limit in % or volts is compared as a ratio
    assert RP.grade("wave", {"metric": "Overshoot", "limit": 10.0, "values": {"L": 5.0}})["byDb"] == pytest.approx(6.02, abs=0.01)
    assert RP.grade("pop", {"metric": "Pop, peak", "limit": 0.1, "values": {"L": 0.2, "R": 0.05}})["grade"] == "fail"
    assert RP.grade("thd", {"metric": "THD+N", "limit": -80.0, "values": {"L": -81.0}})["grade"] == "marginal" and RP.grade("thd", None) is None


def test_runs_take_names_and_measurements_keep_setups_under_names(ctl):
    confirm(ctl)
    ctl.patch_settings({"thd": {"fft": 8192}})
    rid = finish(ctl, ctl.run("thd"))["runIds"][0]
    assert ctl.set_run_name(rid, "  before the   bypass cap ") == {"id": rid, "name": "before the bypass cap"}
    assert ctl.run_record(rid)["name"] == "before the bypass cap" and ctl.state()["runs"][-1]["name"] == "before the bypass cap"
    assert ctl.set_run_name(rid, "")["name"] == "" and ctl.state()["runs"][-1]["name"] == ""
    with pytest.raises(ApiError):
        ctl.set_run_name("r9999", "x")
    # setups: this page's settings and its limit, under a name
    ctl.patch_settings({"thd": {"freq": 3000.0, "level": -12.0}, "limits": {"thd": -90.0}})
    out = ctl.save_preset("thd", " Quiet  3 k ")
    assert [p["name"] for p in out["presets"]] == ["Quiet 3 k"] and out["presets"][0]["settings"]["freq"] == 3000.0 and out["presets"][0]["limit"] == -90.0
    ctl.patch_settings({"thd": {"freq": 1000.0, "level": 0.0}, "limits": {"thd": -100.0}, "fr": {"level": -3.0}})
    got = ctl.apply_preset("thd", "Quiet 3 k")
    assert got["changed"] == 3 and got["ignored"] == []
    s = ctl.get_settings()
    assert s["thd"]["freq"] == 3000.0 and s["thd"]["level"] == -12.0 and s["limits"]["thd"] == -90.0 and s["fr"]["level"] == -3.0
    assert ctl.apply_preset("thd", "Quiet 3 k")["changed"] == 0
    # one saved from given settings: checked, not applied
    ctl.save_preset("thd", "Loud", {"level": -1.0})
    assert ctl.get_settings()["thd"]["level"] == -12.0 and {p["name"]: p["settings"]["level"] for p in ctl.presets("thd")} == {"Loud": -1.0, "Quiet 3 k": -12.0}
    assert ctl.state()["presets"]["thd"][0]["name"] == "Loud" and ctl.presets()["fr"] == []
    for bad in (lambda: ctl.save_preset("thd", "  "), lambda: ctl.save_preset("thd", "x", {"level": 99.0}), lambda: ctl.save_preset("nope", "x"),
                lambda: ctl.apply_preset("thd", "nope"), lambda: ctl.delete_preset("fr", "Loud"), lambda: ctl.presets("nope")):
        with pytest.raises(ApiError):
            bad()
    # a setup from an older app: a setting that no longer exists or no longer fits is left out, the rest applied
    saved = ctl.store.presets()
    saved["thd"]["Old"] = {"made": "2026-01-01T00:00:00", "settings": {"freq": 2000.0, "gone": 1, "level": 99.0}, "limit": None}
    ctl.store.save_presets(saved)
    got = ctl.apply_preset("thd", "Old")
    assert got["changed"] == 1 and len(got["ignored"]) == 2 and ctl.get_settings()["thd"]["freq"] == 2000.0
    assert [p["name"] for p in ctl.delete_preset("thd", "Old")["presets"]] == ["Loud", "Quiet 3 k"]


def test_runs_go_out_to_an_archive_and_come_into_another_project(ctl, tmp_path):
    import zipfile
    from pathlib import Path
    confirm(ctl)
    ctl.patch_settings({"thd": {"fft": 8192}, "noise": {"fft": 8192}})
    a = finish(ctl, ctl.run("thd"))["runIds"][0]
    b = finish(ctl, ctl.run("noise"))["runIds"][0]
    c = finish(ctl, ctl.run("thd"))["runIds"][0]
    ctl.set_run_name(a, "the first")
    ctl.set_note(a, "as built")
    first = Path(ctl.session.path)
    out = ctl.export_runs([a, b], str(tmp_path / "two"))
    assert out["path"].endswith("two.qa403runs.zip") and out["runs"] == [a, b] and out["bytes"] > 1000
    with zipfile.ZipFile(out["path"]) as z:
        assert sorted(z.namelist()) == sorted(["runs.json", f"runs/{a}.json", f"runs/{a}.npz", f"runs/{b}.json", f"runs/{b}.npz"])
    listed = ctl.runs_in(out["path"])
    assert [r["id"] for r in listed["runs"]] == [a, b] and listed["from"] == "Test" and listed["runs"][0]["name"] == "the first"
    whole = ctl.export_project(str(tmp_path / "whole.zip"))["path"]
    level = ctl.run_record(a)["results"]["channels"]["L"]["thdn"]
    # another project: one run from the archive, then one straight from the first project's folder, then from its export
    ctl.new_project("Second")
    assert ctl.state()["runs"] == []
    got = ctl.import_runs(out["path"], [a])
    assert got["from"] == "Test" and got["imported"] == [{"id": "r0001", "from": a, "measurement": "thd"}]
    rec = ctl.run_record("r0001")
    assert rec["importedFrom"] == {"project": "Test", "id": a} and rec["name"] == "the first" and rec["note"] == "as built"
    assert rec["results"]["channels"]["L"]["thdn"] == level
    info = ctl.state()["runs"][0]
    assert info["importedFrom"]["id"] == a and info["name"] == "the first" and info["meas"] == "thd"
    assert ctl.run_results("r0001")["results"]["channels"]["L"]["thdn"] == pytest.approx(level, abs=0.01)    # its recording came too
    assert [d["from"] for d in ctl.import_runs(str(first), [c, b])["imported"]] == [c, b]
    assert [r["id"] for r in ctl.runs_in(whole)["runs"]] == [a, b, c] and len(ctl.import_runs(whole)["imported"]) == 3
    assert [r["id"] for r in ctl.state()["runs"]] == ["r0001", "r0002", "r0003", "r0004", "r0005", "r0006"]
    ctl.open_run("r0002")
    assert ctl.results("thd")["runId"] == "r0002"
    # what can't be imported says so, and writes nothing
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("runs/r0001.json", "{}")
        z.writestr("runs/r0001.npz", "PK nonsense")
        z.writestr("../../etc/evil", "x")
    for call in (lambda: ctl.import_runs(str(bad)), lambda: ctl.import_runs(out["path"], ["r0042"]), lambda: ctl.import_runs(str(tmp_path / "nothing.zip")),
                 lambda: ctl.import_runs(str(ctl.session.path)), lambda: ctl.import_runs(out["path"], []), lambda: ctl.export_runs(["r0099"], str(tmp_path / "x")),
                 lambda: ctl.export_runs([], str(tmp_path / "x")), lambda: ctl.runs_in(str(tmp_path))):
        with pytest.raises(ApiError):
            call()
    assert len(ctl.state()["runs"]) == 6 and ctl.runs_in(str(bad))["runs"] == []


def test_a_picture_s_stamp_names_the_project(ctl, monkeypatch):
    pytest.importorskip("matplotlib")
    from app import plots
    confirm(ctl)
    rid = finish(ctl, ctl.run("thd"))["runIds"][0]
    seen = {}
    real = plots.render_png
    monkeypatch.setattr(plots, "render_png", lambda *a, **kw: seen.update(kw) or real(*a, **kw))
    ctl.export_png(rid, None, None, stamp=True)
    assert seen["stamp"].endswith(f"· {rid} · Test")


def test_suspect_runs_are_flagged_and_listed(ctl):
    from app import engine as E
    confirm(ctl)
    ctl.patch_settings({"thd": {"fft": 8192, "level": 0.0, "range": 6}})
    clean = finish(ctl, ctl.run("thd"))["runIds"][0]
    assert "flags" not in ctl.run_record(clean) and "flags" not in ctl.state()["runs"][-1] and ctl.runs(suspect=True) == []
    ctl.patch_settings({"thd": {"range": 0}})                        # 0 dBV on the 0 dBV range: nothing to spare
    tight = finish(ctl, ctl.run("thd"))["runIds"][0]
    flags = ctl.run_record(tight)["flags"]
    assert [f["code"] for f in flags] == ["near-clip", "near-clip"] and flags[0]["level"] == "warn" and "0 dBV range" in flags[0]["text"]
    assert ctl.state()["runs"][-1]["flags"] == flags and [r["id"] for r in ctl.runs(suspect=True)] == [tight]
    # the rules, on results made up for the purpose
    base = {"tone": {"channels": "LR"}, "inputRange": 6, "overloaded": False, "checks": [],
            "channels": {"L": {"fundamental": 0.0, "peakV": 1.414}, "R": {"fundamental": 0.0, "peakV": 1.414}}}
    assert E.run_flags("thd", base) == []
    quiet = dict(base, channels={"L": {"fundamental": 0.0, "peakV": 1.414}, "R": {"fundamental": -120.0, "peakV": 1e-6}})
    assert [f["code"] for f in E.run_flags("thd", quiet)] == ["no-signal"] and "IN R" in E.run_flags("thd", quiet)[0]["text"]
    apart = dict(base, channels={"L": {"fundamental": 0.0, "peakV": 1.414}, "R": {"fundamental": -2.5, "peakV": 1.06}})
    assert [f["code"] for f in E.run_flags("thd", apart)] == ["imbalance"] and "2.5 dB" in E.run_flags("thd", apart)[0]["text"]
    assert E.run_flags("thd", dict(base, tone={"channels": "L"}, channels=quiet["channels"])) == []        # the right isn't playing
    clipped = dict(base, overloaded=True, checks=[{"level": "bad", "text": "The input clipped: choose a higher input range."}])
    assert [(f["level"], f["code"]) for f in E.run_flags("thd", clipped)] == [("bad", "clipped")]
    swept = {"checks": [{"level": "ok", "text": "fine"}, {"level": "warn", "text": "3 step(s) never settled."},
                        {"level": "warn", "text": "The sweep stopped early: cancelled."}]}
    assert [f["code"] for f in E.run_flags("tvf", swept)] == ["unsettled", "stopped"]
    assert [f["code"] for f in E.run_flags("fr", {"checks": [{"level": "warn", "text": "A device is named, but this reads like a bare loopback (gain +0.000 dB): is the device in the loop?"}]})] == ["loopback"]


def test_a_run_s_recording_as_a_wav_file(ctl):
    import struct
    from pathlib import Path
    import numpy as np
    confirm(ctl)
    ctl.patch_settings({"thd": {"fft": 8192, "level": -6.0, "avg": 2, "snr": "Measured"}})
    rid = finish(ctl, ctl.run("thd"))["runIds"][0]
    wav, info = ctl.run_audio(rid)
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE" and info["rate"] == 48000 and info["frames"] == 2 * 8192 and info["part"] == "main"
    fmt, chans, rate, _, _, bits = struct.unpack("<HHIIHH", wav[20:36])
    assert (fmt, chans, rate, bits) == (3, 2, 48000, 32) and wav[40:44] == (info["frames"] * 8).to_bytes(4, "little")   # the export's notes follow the data (F10)
    x = np.frombuffer(wav[44:44 + info["frames"] * 8], "<f4").reshape(-1, 2)
    assert float(np.sqrt(np.mean(x[:, 0].astype(float) ** 2))) == pytest.approx(10 ** (-6 / 20), rel=0.01)     # volts: 1.0 is 1 V
    assert info["peakV"] == pytest.approx(float(np.abs(x).max()), rel=1e-4) and info["fullScaleV"] == 1.0
    assert {"main", "n", "d"} <= set(info["parts"])                    # the noise passes it kept as well
    quiet, qi = ctl.run_audio(rid, "n")
    assert qi["part"] == "n" and float(np.abs(np.frombuffer(quiet[44:44 + qi["frames"] * 8], "<f4")).max()) < 0.01
    loud, li = ctl.run_audio(rid, normalise=True)
    assert float(np.abs(np.frombuffer(loud[44:44 + li["frames"] * 8], "<f4")).max()) == pytest.approx(1.0, rel=1e-5) and li["fullScaleV"] == pytest.approx(info["peakV"], rel=1e-4)
    out = ctl.export_run_audio(rid)
    assert Path(out["path"]).parent.name == "recordings" and Path(out["path"]).name == f"{rid}_thd.wav" and Path(out["path"]).read_bytes() == wav
    assert ctl.export_run_audio(rid, str(Path(out["path"]).parent / "mine"), part="n")["path"].endswith("mine.wav")
    for bad in (lambda: ctl.run_audio(rid, "nope"), lambda: ctl.run_audio("r9999")):
        with pytest.raises(ApiError):
            bad()
    assert info["extDb"] == [0.0, 0.0]
    # audit reports-4: behind a gain before the inputs (a 10:1 divider before IN L) the samples are volts at the device, as
    # the readings are, not at the analyzer's input; the info names the gain taken out
    ctl.patch_settings({"path": {"extL": -20.0}})
    confirm(ctl)
    rid = finish(ctl, ctl.run("thd"))["runIds"][0]
    wav, info = ctl.run_audio(rid)
    x = np.frombuffer(wav[44:44 + info["frames"] * 8], "<f4").reshape(-1, 2).astype(float)
    level = ctl.run_record(rid)["results"]["channels"]["L"]["level"]
    assert 20 * np.log10(np.sqrt(np.mean(x[:, 0] ** 2))) == pytest.approx(level, abs=0.1) and level > 10.0
    assert info["extDb"] == [-20.0, 0.0]


def test_logs_are_kept_as_they_grow(tmp_path, monkeypatch):
    import app.store as store_mod
    monkeypatch.setattr(Controller, "APP_LOG_BYTES", 2000)
    (tmp_path / "cfg").mkdir()
    (tmp_path / "cfg" / "app.log").write_text("printed by the app\n" * 200)           # the console log Timbrescope.app's launcher appends to
    (tmp_path / "cfg" / "app.log.1").write_text("older\n")
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    assert (tmp_path / "cfg" / "app.log").read_text() == "" and (tmp_path / "cfg" / "app.log.1").read_text().startswith("printed by the app")
    assert (tmp_path / "cfg" / "app.log.2").read_text() == "older\n"                   # emptied in place, the old ones moved up
    try:
        c.new_project("Logs")
        n0 = len(c.log())
        for k in range(620):
            c._log("test", f"entry {k}")
        kept = c.log()
        assert len(kept) <= store_mod.LOG_KEEP and kept[-1]["text"] == "entry 619"
        every = c.log(everything=True)
        assert len(every) == n0 + 620 and [e["n"] for e in every] == list(range(every[0]["n"], every[0]["n"] + len(every)))
        assert (c.session.path / "log.old.jsonl").exists() and c.log(after=every[-1]["n"] - 1, everything=True) == [every[-1]]
        # the old file is turned over when it is full, and the oldest dropped after four
        monkeypatch.setattr(store_mod, "LOG_BYTES", 500)
        for k in range(1200):
            c._log("test", f"more {k}")
        files = sorted(p.name for p in c.session.path.glob("log.old*.jsonl"))
        assert files == ["log.old.1.jsonl", "log.old.2.jsonl", "log.old.3.jsonl", "log.old.jsonl"]
        assert c.log(everything=True)[-1]["text"] == "more 1199"
        # the app's own log file, across projects, turned over as well
        logs = sorted(p.name for p in (tmp_path / "cfg").glob("events.log*"))
        assert logs == ["events.log", "events.log.1", "events.log.2", "events.log.3"]
        last = (tmp_path / "cfg" / "events.log").read_text(encoding="utf-8").splitlines()[-1]
        assert last.endswith("test: more 1199") and "[Logs]" in last
        import zipfile
        with zipfile.ZipFile(c.diagnostics_bundle()["path"]) as z:
            assert "more 1199" in z.read("events.log").decode("utf-8") and "app.log" in z.namelist()
    finally:
        c.shutdown()


def test_384_khz_capture_is_greyed_out_until_the_analyzer_s_own_check_has_passed(ctl, tmp_path):
    # (the check itself, each of its cases: tests/test_check384_flow.py)
    assert ctl.state()["capture384Available"] is False and ctl.state()["capture384"]["case"] == "notChecked"
    for patch in ({"analyzer": {"capture384": "On"}}, {"analyzer": {"rate": 384000}}, {"analyzer": {"capture384": "On", "rate": 384000}}):
        with pytest.raises(ApiError) as e:
            ctl.patch_settings(patch)
        assert e.value.code == "not_available" and e.value.status == 409 and "greyed out: not checked on this analyzer" in str(e.value)
    a = ctl.get_settings()["analyzer"]
    assert a["capture384"] == "Off" and a["rate"] == 48000 and not ctl.qa.capture_only
    # a project saved with it on (where it was offered) comes up with it off, at 192 kHz, on an analyzer not checked
    ok = Controller(Store(tmp_path / "was"), demo=True, fake_realtime=False, capture_384=True)
    ok.new_project("Had 384")
    ok.patch_settings({"analyzer": {"capture384": "On"}})
    ok.patch_settings({"analyzer": {"rate": 384000}})
    path = ok.session.path
    ok.shutdown()
    now = Controller(Store(tmp_path / "was"), demo=True, fake_realtime=False, project=str(path))
    try:
        a = now.get_settings()["analyzer"]
        assert a["capture384"] == "Off" and a["rate"] == 192000
        now.connect()
        assert now.qa.sample_rate == 192000 and not now.qa.capture_only
        assert now.qa.transport.registers.get(P.REG_SAMPLE_RATE) != 3            # the register that selects 384 kHz: never written
    finally:
        now.shutdown()


@pytest.fixture
def ctl384(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False, capture_384=True)     # offered without the check: tests only
    c.new_project("Test 384")
    c.patch_settings(QUICK)
    c.connect()
    yield c
    c.shutdown()


def test_384_khz_capture_listens_and_refuses_to_play(ctl384):
    ctl = ctl384
    with pytest.raises(ApiError):
        ctl.patch_settings({"analyzer": {"rate": 384000}})                       # off until it is turned on
    ctl.patch_settings({"analyzer": {"capture384": "On"}})
    ctl.patch_settings({"analyzer": {"rate": 384000}, "noise": {"fft": 16384}})
    assert ctl.status()["connected"] and ctl.qa.sample_rate == 384000 and ctl.qa.capture_only
    confirm(ctl)
    j = finish(ctl, ctl.run("noise"))                                            # a measurement that listens
    res = ctl.results("noise")["results"]
    assert ctl.run_record(j["runIds"][0])["analyzer"]["rate"] == 384000 and res["graph"]["spectrum"]["fmax"] > 150000
    for m in ("thd", "fr", "tvf", "imd"):                                        # ones that play
        with pytest.raises(ApiError) as e:
            ctl.run(m)
        assert e.value.code == "capture_only"
    with pytest.raises(ApiError):
        ctl.run_sequence(["noise", "thd"])
    ctl.patch_settings({"thd": {"wave": "Off: listen only", "fft": 16384}})
    assert finish(ctl, ctl.run("thd"))["state"] == "done"                        # Level & distortion, listening
    assert ctl.qa.transport.voiced_at_384 == 0
    ctl.patch_settings({"analyzer": {"capture384": "Off"}})                      # off while in use: back to 192 kHz
    assert ctl.get_settings()["analyzer"]["rate"] == 192000 and ctl.qa.sample_rate == 192000 and not ctl.qa.capture_only
    assert j["runIds"]


def test_recordings_are_found_whatever_a_measurement_calls_them():
    import numpy as np
    from app import engine as E
    z = np.zeros((2, 64), dtype=np.float32)
    parts = Controller._audio_parts
    assert parts(E.Raw("thd", 48000, {"L": z, "R": z, "nL": z, "nR": z, "xLL": z, "xLR": z, "xRL": z, "xRR": z}, {})) == \
        {"main": ("L", "R"), "n": ("nL", "nR"), "xL": ("xLL", "xLR"), "xR": ("xRL", "xRR")}
    assert parts(E.Raw("xtalk", 48000, {"LL": z, "LR": z, "RL": z, "RR": z}, {})) == {"L": ("LL", "LR"), "R": ("RL", "RR")}     # by the channel driven
    assert parts(E.Raw("zout", 48000, {"L1": z, "R1": z, "L2": z, "R2": z}, {})) == {"1": ("L1", "R1"), "2": ("L2", "R2")}      # by the load
    assert parts(E.Raw("fr", 48000, {"L": z[0], "R": z[0], "Ls": z, "Rs": z, "stim": z[0]}, {})) == {"main": ("L", "R"), "sweeps": ("Ls", "Rs")}
    assert parts(E.Raw("trend", 48000, {"t": z[0], "level": z}, {})) == {}
    assert parts(E.Raw("thd", 48000, {"L": z, "R": z[:1]}, {})) == {}                    # not a pair: different lengths


def test_live_with_the_range_on_auto_follows_the_signal(tmp_path):
    # A device with 20 dB of gain: -6 dBV in is +14 dBV out. Live used to sit on the 0 dBV range and clip.
    from qa403.fake import FakeAnalyzer
    ctl = Controller(Store(tmp_path), demo=True, fake_realtime=False,
                     fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0))
    ctl.new_project("Live range")
    ctl.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "device", "device": "An amplifier"},
                        "thd": {"fft": 8192, "avg": 1, "liveHop": "Every block", "range": "Auto", "level": -6.0, "xtalk": "Off"}})
    ctl.connect()
    confirm(ctl)

    def reading(want_range, timeout=30):
        t0 = time.time()
        while time.time() - t0 < timeout:
            r = ctl.live_latest(0)
            if r is not None and r.get("inputRange") == want_range and not r.get("overloaded"):
                return r
            time.sleep(0.02)
        raise AssertionError(f"never read on +{want_range} dBV: {ctl.live_latest(0) and ctl.live_latest(0).get('inputRange')}, {ctl.state()['alerts']}")
    ctl.live_start("thd")
    r = reading(18)                                                    # +14 dBV with 3 dB to spare: the +18 dBV range
    assert r["channels"]["L"]["level"] == pytest.approx(14.0, abs=0.05) and "clipped" not in ctl.state()["alerts"]
    ctl.patch_settings({"thd": {"level": -30.0}})                      # -10 dBV out: down to 0 dBV, after a moment
    r = reading(0)
    assert r["channels"]["L"]["level"] == pytest.approx(-10.0, abs=0.05)
    ctl.patch_settings({"thd": {"level": -6.0}})                       # and up again at once: it clips, the top range, then +18
    r = reading(18)
    assert r["channels"]["L"]["level"] == pytest.approx(14.0, abs=0.05)
    ctl.patch_settings({"thd": {"range": 24}})                         # pinned: it stays where it is put
    assert reading(24)["inputRange"] == 24
    ctl.live_stop()
    ctl.shutdown()


def test_outputs_off_silences_whatever_plays(ctl):
    confirm(ctl)
    ctl.patch_settings({"analyzer": {"idle": "Keep playing"}, "thd": {"xtalk": "Off"}})
    finish(ctl, ctl.run("thd"))
    assert ctl.idle is not None and ctl.status()["outputOn"]             # the tone carries on between runs
    out = ctl.outputs_off()
    assert out["idle"] and not out["live"] and out["job"] is None
    assert ctl.idle is None and not ctl.status()["outputOn"] and not ctl.status()["armed"]
    assert any(e.get("kind") == "outputs" for e in ctl.log())
    finish(ctl, ctl.run("thd"))
    assert ctl.idle is not None
    ctl.patch_settings({"analyzer": {"idle": "Off"}})                    # the setting itself, turned off: at once
    assert ctl.idle is None and not ctl.status()["outputOn"]
    ctl.live_start("thd")
    assert ctl.outputs_off()["live"] and ctl.live is None
    job = ctl.repeat("fr")                                               # and a job that is running
    time.sleep(0.3)
    assert ctl.outputs_off()["job"] == job["id"]
    assert ctl.wait_job(job["id"], 60)["state"] in ("done", "cancelled") and not ctl.status()["armed"]
    assert ctl.outputs_off() == {"job": None, "live": False, "idle": False, "relock": False, "outputOn": ctl.status()["outputOn"]}   # nothing to stop: no harm


def test_the_sweeps_harmonics_do_not_move_with_a_correction_curve_or_calibration(ctl):
    confirm(ctl)
    ctl.patch_settings({"fr": {"len": 65536, "level": -10.0, "corr": "Off", "cal": "Off"}})
    finish(ctl, ctl.run("fr"))
    before = ctl.results("fr")["results"]["graph"]["harm"]["L"]
    ctl.set_fr_curve("pad", [[10, -6.0], [30000, -6.0]])
    ctl.patch_settings({"fr": {"corr": "On"}})
    after = ctl.results("fr")["results"]["graph"]["harm"]["L"]
    assert ctl.results("fr")["results"]["channels"]["L"]["gain1k"] == pytest.approx(6.0, abs=1e-3)      # the curve is applied
    for k in ("h2", "h3", "thd", "floor"):
        assert after[k] == before[k], k                                                                  # the harmonics are not
    ctl.set_fr_calibration()                                                  # a calibration stored from the corrected run
    ctl.patch_settings({"fr": {"cal": "On"}})
    assert ctl.results("fr")["results"]["graph"]["harm"]["L"]["thd"] == before["thd"]


def test_a_run_is_re_analysed_against_its_own_project_page(ctl):
    # a run made with a rated output of 100 W into 8 ohms keeps that frame when the Project page later says otherwise
    confirm(ctl)
    ctl.patch_settings({"session": {"dut": "device", "device": "Amp", "load": 8.0, "rated": 100.0, "ratedUnit": "W"}, "noise": {"fft": 16384, "avg": 1}})
    finish(ctl, ctl.run("noise"))
    before = ctl.results("noise")["results"]["snrRated"]["L"]
    assert before is not None
    ctl.patch_settings({"session": {"load": 4.0, "rated": 10.0}})
    ctl.patch_settings({"limits": {"noise": -90.0}})                  # a limit change re-analyses the run on show
    after = ctl.results("noise")["results"]["snrRated"]["L"]
    assert after == pytest.approx(before, abs=0.01)
    ctl.patch_settings({"session": {"dut": "none"}})                  # the analyzer check's setting: still the run's own
    ctl.patch_settings({"limits": {"noise": -95.0}})
    assert ctl.results("noise")["results"]["snrRated"]["L"] == pytest.approx(before, abs=0.01)


def test_a_calibration_is_taken_flat_and_says_when_the_wiring_differs(ctl):
    confirm(ctl)
    ctl.patch_settings({"fr": {"len": 65536, "level": -10.0, "target": "RIAA"}})     # a run read against RIAA
    j = finish(ctl, ctl.run("fr"))
    info = ctl.set_fr_calibration()
    cal = ctl.settings["frCorrection"]["cal"]
    assert info["cal"]["runId"] == j["runIds"][0] and cal["target"] == "Flat" and cal["inWiring"] in ("balanced", "unbalanced")
    f, g = np.asarray(cal["f"]), np.asarray(cal["L"]["gain"])
    assert abs(float(np.median(g[(f > 20) & (f < 100)])) - float(np.median(g[(f > 10000) & (f < 20000)]))) < 1.0    # flat, not -RIAA
    ctl.patch_settings({"fr": {"cal": "On", "target": "Flat"}})
    r = ctl.results("fr")["results"]
    assert abs(r["channels"]["L"]["flatMax"]) < 0.05 and not any("calibration was made" in c["text"] for c in r["checks"])
    # the same calibration applied under other wiring: a check says so
    ctl.patch_settings({"path": {"mode": "Unbalanced"}})
    confirm(ctl)
    finish(ctl, ctl.run("fr"))
    r = ctl.results("fr")["results"]
    assert any("calibration was made with" in c["text"] and "wiring" in c["text"].lower() or "Store one with this wiring" in c["text"] for c in r["checks"])


def test_flags_allow_for_the_gain_before_the_inputs():
    from app import engine as E
    # a 2 V output through a -20 dB divider: 14 dB clear of clipping on the 0 dBV range, which read 'within 1 dB' before
    base = {"tone": {"channels": "LR"}, "inputRange": 0, "overloaded": False, "checks": [], "extDb": [-20.0, -20.0],
            "channels": {"L": {"fundamental": 6.0, "peakV": 2.83, "noiseLevel": -90.0}, "R": {"fundamental": 6.0, "peakV": 2.83, "noiseLevel": -90.0}}}
    assert E.run_flags("thd", base) == []
    hot = dict(base, channels={c: {"fundamental": 21.5, "peakV": 16.8, "noiseLevel": -90.0} for c in "LR"})   # +21.5 dBV out: 1.5 dBV at the analyzer
    assert [f["code"] for f in E.run_flags("thd", hot)] == ["near-clip", "near-clip"]
    # behind a +40 dB preamp a quiet device output is still a tone, read against the band's noise, not a fixed -80 dBV
    pre = dict(base, extDb=[40.0, 40.0], channels={c: {"fundamental": -85.0, "peakV": 8e-5, "noiseLevel": -120.0} for c in "LR"})
    assert E.run_flags("thd", pre) == []
    gone = dict(base, channels={"L": {"fundamental": 6.0, "peakV": 2.83, "noiseLevel": -90.0}, "R": {"fundamental": -88.0, "peakV": 5e-5, "noiseLevel": -90.0}})
    assert [f["code"] for f in E.run_flags("thd", gone)] == ["no-signal"]


def test_reports_grade_from_the_verdict_and_survive_rules_only_runs(ctl):
    from app import report as RP
    from pathlib import Path
    confirm(ctl)
    ctl.patch_settings({"maxout": {"fft": 8192, "startLevel": -20.0, "top": -10.0}, "fr": {"len": 65536, "level": -6.0}, "limits": {"fr": 0.5, "on": True}})
    ctl.set_limit_rules([{"meas": "maxout", "reading": "Gain there", "max": -1.0}])    # a rule the loopback (0 dB) fails
    mo = finish(ctl, ctl.run("maxout"))["runIds"][0]                                   # a run graded by that rule alone
    v = ctl.results("maxout")["verdict"]
    assert v and v["limit"] is None and not v["pass"]
    rep = RP.make_report(ctl, "pdf", [mo])                                 # crashed on the None limit before
    assert Path(rep["files"][0]).stat().st_size > 1000
    g = rep["grades"][0]
    assert g["grade"] == "fail" and g["byDb"] is None and g["failed"] == ["Gain there"]
    ctl.set_limit_rules([])
    fr = finish(ctl, ctl.run("fr"))["runIds"][0]
    g = RP.make_report(ctl, "pdf", [fr])["grades"][0]
    dev = max(abs(ctl.results("fr")["results"]["channels"][c]["flatMax"]) for c in "LR")
    assert g["grade"] in ("pass", "marginal") and g["byDb"] == pytest.approx(0.5 - max(float(v) for v in g["values"].values()), abs=0.01)   # dB of tolerance left, not 20 log(0.5/dev)
    ctl.set_limit_curve("fr", {"name": "lifted", "points": [[20, 2.5, 3.5], [20000, 2.5, 3.5]]})     # wants 3 dB of lift: the loopback fails it
    fr = finish(ctl, ctl.run("fr"))["runIds"][0]                            # a run made under the curve
    g = RP.make_report(ctl, "pdf", [fr])["grades"][0]
    assert g["grade"] == "fail" and "the limit curve" in g["failed"]       # the verdict fails on the curve: so does the grade
    ctl.set_limit_curve("fr", None)


def test_csv_spectrum_frequencies_follow_the_axis(ctl):
    import csv, io
    confirm(ctl)
    ctl.patch_settings({"thd": {"fft": 8192, "fscale": "Linear"}})
    rid = finish(ctl, ctl.run("thd"))["runIds"][0]
    r = ctl.results("thd")["results"]
    assert r["graph"]["spectrum"].get("lin")
    text = ctl.run_csv(rid)
    rows = list(csv.reader(io.StringIO(text)))
    i = next(k for k, row in enumerate(rows) if row and row[0] == "column centre Hz")
    f = [float(row[0]) for row in rows[i + 1:i + 1 + r["graph"]["spectrum"]["cols"]]]
    assert abs((f[1] - f[0]) - (f[-1] - f[-2])) < 1e-3                     # evenly spaced: a linear axis
    assert f[-1] > 20000


def test_a_capture_in_progress_is_on_the_job_and_cleared_when_the_block_ends(tmp_path):
    """A long block looks hung without this: the analyzer tells the controller when a block starts streaming and how
    long it should take, the job carries capture {s, of}, and the end of the block clears it."""
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        ctl.new_project("Capture", {"dut": "none"})
        ctl.connect()
        assert ctl.qa.on_capture == ctl._on_capture                                # wired at connect, for every block recorded
        ctl.patch_settings({"analyzer": {"settle": 0.1}})
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
        rid = ctl.save_recipe({"name": "Asks", "steps": [{"meas": "thd", "ask": "Connect it.", "settings": {"thd": {"fft": 8192}}}]}, None, "replace")["id"]
        job = ctl.run_recipe(rid, show=False)
        assert ctl.wait_job(job["id"], 30)["state"] == "waiting"
        ctl._on_capture(21.9)
        cap = ctl.job_info(job["id"])["progress"]["capture"]
        assert cap["of"] == 21.9 and 0 <= cap["s"] <= 1.0
        ctl._on_capture(None)
        assert "capture" not in ctl.job_info(job["id"])["progress"]
        ctl.cancel_job(job["id"])
        ctl.wait_job(job["id"], 30)
    finally:
        ctl.shutdown()


def test_a_demo_device_fills_only_the_project_page_s_empty_fields(tmp_path):
    """Decision W-22: choosing a demo device never overwrites a typed device, load or rating; it fills the fields that
    are empty, or that still hold what the demo device before put there."""
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        c.new_project("Typed", {"dut": "device", "device": "My amplifier", "load": 4.0, "rated": 20.0, "ratedUnit": "W", "kind": "amp-solid"})
        c.connect()
        c.patch_settings({"analyzer": {"demoDevice": "Push-pull amp"}})
        s = c.get_settings()["session"]
        assert (s["dut"], s["device"], s["model"], s["tubes"], s["load"], s["rated"]) == ("device", "My amplifier", "", "", 4.0, 20.0)
        c.patch_settings({"analyzer": {"demoDevice": "Loopback"}})                 # a device of one's own is named: still a device
        s = c.get_settings()["session"]
        assert (s["dut"], s["device"], s["load"]) == ("device", "My amplifier", 4.0) and s["kind"] == "amp-solid"
        # an empty project: the demo device's details go in, and the next one's replace them, as they were the demo's
        c.new_project("Empty")
        c.patch_settings({"analyzer": {"demoDevice": "Push-pull amp"}})
        s = c.get_settings()["session"]
        assert (s["dut"], s["device"], s["model"], s["load"]) == ("device", "Simulated EL84 push-pull amp", "8 ohm tap", 8.0)
        c.patch_settings({"analyzer": {"demoDevice": "Line stage"}})
        s = c.get_settings()["session"]
        assert (s["device"], s["model"], s["tubes"], s["load"]) == ("Simulated line stage", "unity gain", "6SN7", 0.0)
        c.patch_settings({"session": {"load": 600.0}})                              # typed: it stays from now on
        c.patch_settings({"analyzer": {"demoDevice": "Single-ended amp"}})
        s = c.get_settings()["session"]
        assert s["device"] == "Simulated 300B single-ended amp" and s["load"] == 600.0
        c.patch_settings({"analyzer": {"demoDevice": "Loopback"}})
        s = c.get_settings()["session"]
        assert (s["dut"], s["device"], s["model"], s["tubes"], s["load"]) == ("none", "", "", "", 600.0)
        # sent with the same change, a field is the person's
        c.patch_settings({"analyzer": {"demoDevice": "Push-pull amp"}, "session": {"device": "Bench amp"}})
        assert c.get_settings()["session"]["device"] == "Bench amp"
    finally:
        c.shutdown()


def test_the_rated_output_s_unit_follows_the_kind_of_device_until_a_rating_is_given(tmp_path):
    """Decision W-36: W for a power amplifier, mW for a headphone amplifier, V for a line or phono stage."""
    from app import engine as E
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        c.new_project("Phones", {"dut": "device", "kind": "headphone-solid"})
        unit = lambda: c.get_settings()["session"]["ratedUnit"]            # noqa: E731
        assert unit() == "mW"
        for kind, want in (("line-valve", "V"), ("amp-valve", "W"), ("phono-solid-mc", "V"), ("headphone-sbaf", "mW"), ("quick", "mW"), ("", "mW")):
            c.patch_settings({"session": {"kind": kind}})
            assert unit() == want, kind                                    # a kind that names no device leaves it
        c.patch_settings({"session": {"kind": "amp-solid", "ratedUnit": "V"}})      # sent with the change: as sent
        assert unit() == "V"
        c.patch_settings({"session": {"kind": "headphone-valve", "rated": 100.0, "ratedUnit": "mW", "load": 32.0}})
        c.patch_settings({"session": {"kind": "line-solid"}})                       # a rating given: its unit stays
        assert unit() == "mW"
        s = c.get_settings()
        assert E.rated_dbv(s) == pytest.approx(10 * np.log10(0.1 * 32.0)) and E.rated_text(s) == "100 mW into 32 Ω"
        c.new_project("Amp", {"dut": "device", "kind": "amp-solid", "ratedUnit": "V"})
        assert unit() == "V"
        c.new_project("Line", {"dut": "device", "kind": "line-solid"})
        assert unit() == "V"
        # a new project's unit nobody chose: a rating sent with the kind and no unit is in the kind's (2 V, not 2 W)
        c.new_project("Line rated", {"dut": "device", "kind": "line-solid", "rated": 2.0})
        assert unit() == "V" and E.rated_text(c.get_settings()) == "2 V"
        c.new_project("Phones rated", {"dut": "device", "kind": "headphone-solid", "rated": 100.0, "load": 32.0})
        assert unit() == "mW" and E.rated_text(c.get_settings()) == "100 mW into 32 Ω"
        c.new_project("Amp rated", {"dut": "device", "kind": "amp-solid", "rated": 2.0, "ratedUnit": "V"})
        assert unit() == "V"                                              # sent: as sent
    finally:
        c.shutdown()


def _edit_at(c, job, at, edit, by="the mid-run test"):
    """Carry a job through its stops, making `edit()` once at the first whose words start with `at`: (the job, the words
    of every stop)."""
    seen, done = [], False
    for _ in range(30):
        j = c.wait_job(job["id"], 120)
        if j["state"] != "waiting":
            return j, seen
        seen.append(j["prompt"]["text"])
        if not done and j["prompt"]["text"].startswith(at):
            edit()
            done = True
        c.continue_job(job["id"], by=by)
    raise AssertionError("the sequence never ended")


THIRD = {"level": {"label": "Measurement level", "side": "output", "default": "t", "choices": [
    {"id": "t", "label": "A third of rated", "short": "a third of rated", "rated": -4.7712}]}}


def test_a_step_whose_page_or_saved_setup_was_changed_while_the_recipe_ran_is_kept_as_couldn_t_run(tmp_path, monkeypatch):
    """The follow-up pass, N1: the settings a step leaves to its measurement's page, and the saved setup it takes, could
    be changed while the recipe waited at a stop, and the step then played other than the check before the run worked
    it out: Output impedance's second load left to the page, 4 Ω at the check (8 W at a third of 12 W into 8 Ω), set to
    1 Ω by hand at the step before's stop, put 29 W into it; a frequency response's saved setup saved again with the
    generator shaped by the inverse RIAA curve played 1 W into 8 Ω as 92 W at 20 kHz. Before anything is asked for a
    step, the run works it out again as the check did, the page as the steps before left it and the saved setup as it
    stands now: one that would play otherwise is kept as couldn't run, saying what changed and where, and nothing is
    asked for it or played."""
    c = _amp_series(tmp_path)
    try:
        c.patch_settings({"session": {"load": 8.0, "rated": 12.0, "ratedUnit": "W"}, "zout": {"load2": 4.0, "side": "Output"}})
        confirm(c)
        played = _loads_at_play(c, monkeypatch, "zout", "fr")
        thd = dict(THD_OUT, drive="Output watts", outW={"level": "W"})
        rid = c.save_recipe({"name": "Second load left to the page", "levels": THIRD, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Distortion at {level}", "ask": "Ready for step 1? Then Continue.", "settings": {"thd": thd}},
            {"meas": "zout", "name": "Output impedance at {level}", "ask": "Ready for step 2? Then Continue.",
             "settings": {"zout": dict(ZOUT_1W, outW={"level": "W"})}}]}, None, "replace")["id"]
        j, seen = _edit_at(c, c.run_recipe(rid, show=False, every=False), "Ready for step 1",
                           lambda: c.patch_settings({"zout": {"load2": 1.0}}))
        assert j["state"] == "done" and seen == [_reads("Ready for step 1? Then Continue.")]   # nothing asked for step 2
        assert played == []
        assert j["recipe"]["note"] == (
            "1 of 2 steps couldn't run: Step 2, Output impedance at a third of rated: zout.load2 (Second load) is 1 Ω here, where "
            "the check before the run worked out 4 Ω: it was changed on the Output & input impedance page while the sequence "
            "ran. Nothing was asked for it, and nothing played.")
        # the saved setup a step takes, saved again with the generator shaped by the inverse RIAA curve
        c.save_preset("fr", "Flat", {"method": "Stepped", "ppo": "1", "start": 1000.0, "stop": 20000.0, "emph": "None", "range": "Auto"})
        rid = c.save_recipe({"name": "Response from a preset", "levels": THIRD, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Distortion at {level}", "ask": "Ready for step 1? Then Continue.", "settings": {"thd": thd}},
            {"meas": "fr", "name": "Response at {level}", "preset": "Flat",
             "settings": {"fr": {"drive": "Output watts", "outW": {"level": "W"}}}}]}, None, "replace")["id"]
        confirm(c)
        j, seen = _edit_at(c, c.run_recipe(rid, show=False, every=False), "Ready for step 1",
                           lambda: c.save_preset("fr", "Flat", {"method": "Stepped", "ppo": "1", "start": 1000.0, "stop": 20000.0,
                                                                "emph": "RIAA inv", "range": "Auto"}))
        assert j["state"] == "done" and played == []
        assert j["recipe"]["note"] == (
            "1 of 2 steps couldn't run: Step 2, Response at a third of rated: fr.emph (Generator EQ) is “RIAA inv” here, "
            "where the check before the run worked out “None”: the preset “Flat” for Frequency response was changed while "
            "the sequence ran. Nothing was asked for it, and nothing played.")
        # taken out
        c.save_preset("fr", "Flat", {"method": "Stepped", "ppo": "1", "start": 1000.0, "stop": 20000.0, "emph": "None", "range": "Auto"})
        confirm(c)
        j, seen = _edit_at(c, c.run_recipe(rid, show=False, every=False), "Ready for step 1", lambda: c.delete_preset("fr", "Flat"))
        assert j["state"] == "done" and played == []
        assert j["recipe"]["note"] == (
            "1 of 2 steps couldn't run: Step 2, Response at a third of rated: no preset “Flat” for Frequency response: it was "
            "taken out while the sequence ran. Nothing was asked for it, and nothing played.")
        # unchanged, it runs as the check worked it out
        c.save_preset("fr", "Flat", {"method": "Stepped", "ppo": "1", "start": 1000.0, "stop": 20000.0, "emph": "None", "range": "Auto"})
        confirm(c)
        j, seen = _edit_at(c, c.run_recipe(rid, show=False, every=False), "Ready for step 1", lambda: None)
        assert j["state"] == "done" and j["recipe"]["note"] is None and played == [("fr", 8.0)]
    finally:
        c.shutdown()


def test_a_step_changed_by_hand_at_its_own_stop_is_checked_again_once_set_up(tmp_path, monkeypatch):
    """The follow-up pass, N1: a change made at the step's own stop (its instruction), after the run worked it out again,
    is found once its settings are set: a step that plays the level an earlier step left on the page (4 W, a third of
    12 W into 8 Ω, as the check allowed), with that level typed as 12 W by hand at its own stop, played 12 W. It is
    kept as couldn't run, and nothing plays for it."""
    c = _amp_series(tmp_path)
    try:
        c.patch_settings({"session": {"load": 8.0, "rated": 12.0, "ratedUnit": "W"}})
        confirm(c)
        played = []
        from app import engine as E
        real = E.ACQUIRE["thd"]
        monkeypatch.setitem(E.ACQUIRE, "thd", lambda ctx: (played.append(ctx.settings["thd"]["outW"]), real(ctx))[1])
        rid = c.save_recipe({"name": "Its level as the step before left it", "levels": THIRD, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Distortion at {level}", "settings": {"thd": dict(THD_OUT, drive="Output watts", outW={"level": "W"})}},
            {"meas": "thd", "name": "Distortion at 2 kHz, as step 1 left it", "ask": "Ready for step 2? Then Continue.",
             "settings": {"thd": {"freq": 2000.0, "fft": 8192, "range": "Auto", "xtalk": "Off"}}}]}, None, "replace")["id"]
        j, seen = _edit_at(c, c.run_recipe(rid, show=False, every=False), "Ready for step 2",
                           lambda: c.patch_settings({"thd": {"outW": 12.0}}))
        assert j["state"] == "done" and played == [4.0]
        assert j["recipe"]["note"] == (
            "1 of 2 steps couldn't run: Step 2, Distortion at 2 kHz, as step 1 left it: thd.outW (DUT output power) is 12 W here, "
            "where the check before the run worked out 4 W: it was changed on the Level & distortion page while the sequence "
            "ran. Nothing played for it.")
    finally:
        c.shutdown()


def test_a_step_changed_by_hand_at_its_note_asked_after_it_is_set_up_doesn_t_play(tmp_path, monkeypatch):
    """The follow-up pass, N1, its last stop: in a round after the first, a step whose only question is its note, and
    whose level the generator sets (it finds no level of its own first), has the note asked once its settings are set
    and checked. The run copied the page for it only after that stop, so a level typed by hand there played: round 2's
    -20 dBV (0.1 V in) as -3 dBV. The page is checked again as the run copies it, after every stop asked for the step:
    the step is kept as couldn't run, saying it was changed after the step set the page up, and nothing plays."""
    c = _series_on(tmp_path, "Push-pull amp", {"load": 8.0, "rated": 12.0, "ratedUnit": "W"})
    try:
        from app import engine as E
        played = []
        real = E.ACQUIRE["thd"]
        monkeypatch.setitem(E.ACQUIRE, "thd", lambda ctx: (played.append(ctx.settings["thd"]["level"]), real(ctx))[1])
        levels = {"level": {"label": "Input level", "side": "input", "default": "a", "choices": [
            {"id": "a", "label": "50 mV in", "short": "50 mV", "volts": 0.05}, {"id": "b", "label": "100 mV in", "short": "100 mV", "volts": 0.1}]}}
        rid = c.save_recipe({"name": "A note in round 2", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Distortion at {level}", "note": "Mains volts",
             "settings": {"thd": {"drive": "Generator", "level": {"level": "dBV"}, "fft": 8192, "range": "Auto", "xtalk": "Off"}}}]},
            None, "replace")["id"]
        job = c.run_recipe(rid, show=False, every="level")
        seen = []
        for _ in range(10):
            j = c.wait_job(job["id"], 120)
            if j["state"] != "waiting":
                break
            seen.append(((j.get("series") or {}).get("index", 0), j["prompt"]["text"]))
            if seen[-1][0] == 1:
                c.patch_settings({"thd": {"level": -3.0}})
            c.continue_job(job["id"], by="the note test", answer="230 V")
        assert j["state"] == "done" and seen == [(0, _reads("Type mains volts to save with the run.")),
            (1, _reads("Type mains volts to save with the run."))]
        assert played == [pytest.approx(-26.02, abs=0.01)]                    # round 2 never played
        assert c.jobs[job["id"]].couldnt[(1, 0)] == (
            "thd.level (Generator level) is -3 dBV here, where the check before the run worked out -20 dBV: it was changed on "
            "the Level & distortion page while the sequence ran, after the step had set the page up. Nothing played for it.")
    finally:
        c.shutdown()


def test_a_change_through_the_api_after_a_step_is_set_up_and_before_it_plays_is_found(tmp_path, monkeypatch):
    """The follow-up pass, N1: the run set a step up and checked it, then let go of the page before it took its copy for
    the measurement, so a change through the API landing in between played unchecked (1 W typed as 12 W). The page is
    checked under the same hold the copy is taken in: the step is kept as couldn't run, and nothing plays."""
    c = _amp_series(tmp_path)
    try:
        c.patch_settings({"session": {"load": 8.0, "rated": 12.0, "ratedUnit": "W"}})
        confirm(c)
        from app import engine as E
        played = []
        real = E.ACQUIRE["thd"]
        monkeypatch.setitem(E.ACQUIRE, "thd", lambda ctx: (played.append(ctx.settings["thd"]["outW"]), real(ctx))[1])
        rid = c.save_recipe({"name": "One step at 1 W", "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Distortion at 1 W", "settings": {"thd": dict(THD_OUT, drive="Output watts", outW=1.0)}}]},
            None, "replace")["id"]
        setup = c._recipe_step_setup

        def then_typed(job, qa, i, st):                # set up and checked: a change through the API lands just after
            setup(job, qa, i, st)
            c.patch_settings({"thd": {"outW": 12.0}})
        monkeypatch.setattr(c, "_recipe_step_setup", then_typed)
        j, seen = _prompts(c, c.run_recipe(rid, show=False, every=False))
        assert j["state"] == "failed" and seen == [] and played == []
        assert c.jobs[j["id"]].couldnt[(0, 0)] == (
            "thd.outW (DUT output power) is 12 W here, where the check before the run worked out 1 W: it was changed on the Level & "
            "distortion page while the sequence ran, after the step had set the page up. Nothing played for it.")
    finally:
        c.shutdown()


def test_a_load_left_on_by_a_step_that_couldn_t_run_is_asked_for_again_where_it_takes_more(tmp_path, monkeypatch):
    """The follow-up pass, N4: a load stop's words were worked out once, from the plan as it stood then; a step that was
    to take the load off, kept as couldn't run with nothing asked (R3's second pass, (c)), left it on for steps it didn't
    name. Here round 1 connects the 4 Ω load for step 2 alone (1 W); in round 2 (12 W) step 1, into 8 Ω, can't reach its
    level, so the 4 Ω load stays on, and step 2 played 12 W into the load asked for 1 W. Before it, the load on now is
    asked for again, saying for what."""
    c = _amp_series(tmp_path)
    try:
        played = _loads_at_play(c, monkeypatch, "thd")
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
            {"id": "a", "label": "1 W", "short": "1 W", "watts": 1.0}, {"id": "b", "label": "12 W", "short": "12 W", "watts": 12.0}]}}
        thd = dict(THD_OUT, drive="Output watts", outW={"level": "W"})
        rid = c.save_recipe({"name": "Into 8 then 4 ohm", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Into 8 Ω at {level}", "load": 8.0, "settings": {"thd": thd}},
            {"meas": "thd", "name": "Into 4 Ω at {level}", "load": 4.0, "settings": {"thd": thd}}]}, None, "replace")["id"]
        c.patch_settings({"session": {"load": 8.0}})
        confirm(c)
        job = c.run_recipe(rid, show=False, every="level")
        j, seen = _prompts(c, job)
        assert j["state"] == "done", j.get("error")
        assert (1, 0) in c.jobs[job["id"]].couldnt                     # round 2's step into 8 Ω: above the ceiling
        assert [(x[0], x[2], x[3]) for x in seen if x[1] == "load"] == [
            (0, 1, _load_said("4 Ω", "the power this step reaches", ", in place of the 8 Ω one")),
            (1, 1, _again_said("4 Ω", "The 4 Ω load on now will also take step 2, Into 4 Ω at 12 W, in round 2, at 12 W, more than "
                                      "the steps it was connected for: make sure it is rated for the power this step reaches."))]
        assert played == [("thd", 8.0), ("thd", 4.0), ("thd", 4.0)]
    finally:
        c.shutdown()


def _load_left_on(c, step3, first=None, also=None):
    """A recipe whose step into 8 Ω, between steps into 4 Ω, is kept as couldn't run with nothing asked (its saved setup
    saved again at step 1's stop), so the 4 Ω load connected for step 1 (and `also`, a step after it into 4 Ω) stays on
    for `step3`: (the job, its load stops (recipe step, words))."""
    c.save_preset("thd", "P", {"freq": 1000.0, "outW": 1.0, "drive": "Output watts"})
    steps = [first or {"meas": "thd", "name": "Into 4 Ω at 1 W", "load": 4.0, "ask": "Ready for step 1? Then Continue.",
                       "settings": {"thd": dict(THD_OUT, drive="Output watts", outW=1.0)}}]
    steps += [also] if also else []
    steps += [{"meas": "thd", "name": "Into 8 Ω, its preset", "load": 8.0, "preset": "P",
               "settings": {"thd": {"fft": 8192, "range": "Auto", "xtalk": "Off"}}}, step3]
    rid = c.save_recipe({"name": "A load left on", "session": {"dut": "device"}, "steps": steps}, None, "replace")["id"]
    c.patch_settings({"session": {"load": 8.0}})                       # the run starts on the 8 Ω load
    confirm(c)
    j, seen = _edit_at(c, c.run_recipe(rid, show=False, every=False), "Ready for step 1",
                       lambda: c.save_preset("thd", "P", {"freq": 1000.0, "outW": 3.0, "drive": "Output watts"}))
    assert j["state"] == "done", j.get("error")
    return j, [x for x in seen if "load" in x and "Ready" not in x]


def test_a_load_left_on_is_asked_for_again_where_a_step_s_extra_levels_take_more(tmp_path, monkeypatch):
    """The follow-up pass, N4: the power a step reaches, for whether a load left on is asked for again, was its own level
    only, leaving out a stepped frequency sweep's Nested sweep levels (tvf.nest), which it plays as well: the 4 Ω load
    asked for a 1 W step took a 0.5 W sweep nested at 5 W unasked. Its extra levels count: it is asked for again, at 5 W."""
    c = _amp_series(tmp_path)
    try:
        c.patch_settings({"session": {"load": 8.0, "rated": 12.0, "ratedUnit": "W"}})
        played = _loads_at_play(c, monkeypatch, "thd", "tvf")
        j, loads = _load_left_on(c, {"meas": "tvf", "name": "Across the band into 4 Ω at 0.5 W, also 5 W", "load": 4.0, "settings": {
            "tvf": {"pts": "1", "fft": 8192, "settle": None, "drive": "Output watts", "outW": 0.5, "nest": "5"}}})
        assert (0, 1) in c.jobs[j["id"]].couldnt
        assert loads == [
            _load_said("4 Ω", "the power this step reaches", ", in place of the 8 Ω one"),
            _again_said("4 Ω", "The 4 Ω load on now will also take step 3, Across the band into 4 Ω at 0.5 W, also 5 W, at 5 W, "
                               "more than the steps it was connected for: make sure it is rated for the power this step reaches.",
                        "tvf")]
        assert played == [("thd", 4.0), ("tvf", 4.0), ("tvf", 4.0)]
    finally:
        c.shutdown()


def test_a_load_asked_for_again_never_compares_with_a_power_not_known_before_it_played(tmp_path, monkeypatch):
    """The follow-up pass, N4's words: where the steps a load stop named had their level set by the generator, their
    power wasn't known before they played, yet a later step the stop didn't name was said to play "more than the steps it
    was connected for" (0.2 W, where step 1 had played about 1.5 W). It says their power wasn't known; and where only
    some of them were, that it is more than those whose power was."""
    c = _amp_series(tmp_path)
    try:
        c.patch_settings({"session": {"load": 8.0, "rated": 12.0, "ratedUnit": "W"}})
        gen = {"meas": "thd", "name": "Into 4 Ω, the generator at -10 dBV", "load": 4.0, "ask": "Ready for step 1? Then Continue.",
               "settings": {"thd": {"drive": "Generator", "level": -10.0, "fft": 8192, "range": "Auto", "xtalk": "Off"}}}
        last = {"meas": "thd", "name": "Into 4 Ω at 0.2 W", "load": 4.0, "settings": {"thd": dict(THD_OUT, drive="Output watts", outW=0.2)}}
        j, loads = _load_left_on(c, last, first=gen)
        assert loads[-1] == _again_said("4 Ω", "The 4 Ω load on now will also take step 3, Into 4 Ω at 0.2 W, at 0.2 W, where the "
                                               "power of the steps it was connected for wasn't known before they played: make sure "
                                               "it is rated for the power this step reaches.")
        also = {"meas": "thd", "name": "Into 4 Ω at 0.1 W", "settings": {"thd": dict(THD_OUT, drive="Output watts", outW=0.1)}}
        j, loads = _load_left_on(c, dict(last, name="Into 4 Ω at 0.2 W, after"), first=gen, also=also)
        assert loads[0].startswith("Connect the 4 Ω load. The load must be rated for the most power steps 1 and 2 reach")
        assert loads[-1] == _again_said("4 Ω", "The 4 Ω load on now will also take step 4, Into 4 Ω at 0.2 W, after, at 0.2 W, more "
                                               "than the steps it was connected for whose power was known before they played: make "
                                               "sure it is rated for the power this step reaches.")
    finally:
        c.shutdown()


def test_the_steps_after_the_rounds_regrouped_onto_a_load_are_asked_for_where_one_drives_to_the_limit(tmp_path, monkeypatch):
    """The follow-up pass, N4: the steps after the last round are regrouped from the load actually on (L2), so a round
    whose step into another load couldn't run leaves its load on for a clipping search its stop never named. Round 2
    connects the 4 Ω load for its step 1 alone; its step 2, into 8 Ω, can't reach 12 W, so the search into 4 Ω runs
    first after the rounds, on that load: the load on now is asked for again before it, as one the device's limit goes
    into. The search into 8 Ω then has a stop of its own, which says it drives the device to its limit too (N6)."""
    c = _amp_series(tmp_path)
    try:
        played = _loads_at_play(c, monkeypatch, "maxout")
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
            {"id": "a", "label": "1 W", "short": "1 W", "watts": 1.0}, {"id": "b", "label": "12 W", "short": "12 W", "watts": 12.0}]}}
        thd = dict(THD_OUT, drive="Output watts", outW={"level": "W"})
        rid = c.save_recipe({"name": "Two loads, clipping on each, asked for", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Into 4 Ω at {level}", "load": 4.0, "settings": {"thd": thd}},
            {"meas": "thd", "name": "Into 8 Ω at {level}", "load": 8.0, "settings": {"thd": thd}},
            {"meas": "maxout", "name": "Clipping into 8 Ω", "settings": {"maxout": {"fft": 8192}}},
            {"meas": "maxout", "name": "Clipping into 4 Ω", "load": 4.0, "settings": {"maxout": {"fft": 8192}}}]}, None, "replace")["id"]
        c.patch_settings({"session": {"load": 8.0}})
        confirm(c)
        job = c.run_recipe(rid, show=False, every="level")
        j, seen = _prompts(c, job)
        assert j["state"] == "done", j.get("error")
        assert c.jobs[job["id"]].after == [3, 2]
        loads = [(x[0], x[2], x[3]) for x in seen if x[1] == "load"]
        assert loads[-3:] == [
            (1, 0, _load_said("4 Ω", "the power this step reaches", ", in place of the 8 Ω one")),
            (1, 3, _again_said("4 Ω", "The 4 Ω load on now will also take step 4, Clipping into 4 Ω, after the rounds, which "
                                      "drives the device to its limit: make sure it is rated for that.", "maxout")),
            (1, 2, _load_said("8 Ω", "the most power this step reaches (it drives the device to its limit)",
                              ", in place of the 4 Ω one", "maxout"))]
        assert played == [("maxout", 4.0), ("maxout", 8.0)]
    finally:
        c.shutdown()


def test_a_two_load_headphone_recipe_copied_with_more_entries_asks_for_a_load_left_on_again(tmp_path):
    """The follow-up pass, N5: the two-load headphone recipe copied with two entries (10 mW and 1 mW) on a stage of unity
    gain: in round 2 (10 mW) its steps into 330 Ω can't reach their level and nothing is asked for them, so the 33 Ω load
    connected in round 1 for steps 9 to 15 stays on, and after the rounds the clipping search into 33 Ω ran on it
    unsaid. Before it, the 33 Ω load on now is asked for again as one the device's limit goes into; the search into
    330 Ω then has its own stop, which says so too (N6)."""
    from app import recipes as RC
    c = _series_on(tmp_path, "Line stage", {"load": 330.0})
    try:
        raw = copy.deepcopy(next(r for r in RC.canned_raw() if r["id"] == "headphone-sbaf"))
        for k in ("id", "kind", "file", "order", "builtin"):
            raw.pop(k, None)
        raw["name"] += " (two entries)"
        raw["levels"]["level"]["choices"] = [{"id": f"mw{x:g}", "label": f"{x:g} mW", "short": f"{x:g} mW", "mw": float(x)} for x in (10, 1)]
        raw["levels"]["level"]["default"] = "mw10"
        rid = c.save_recipe(raw)["id"]
        job = c.run_recipe(rid, show=False, every="level")
        j, seen = _prompts(c, job)
        assert j["state"] == "done", j.get("error")
        loads = [(x[0], x[2], x[3].split(" Then it reads: ")[0]) for x in seen if x[1] == "load"]
        assert loads == [
            (0, 8, _load_said("33 Ω", "the most power steps 9 to 15 reach", ", in place of the 330 Ω one").split(" Then it reads: ")[0]),
            (1, 15, "Check the 33 Ω load's rating. The 33 Ω load on now will also take step 16, Clipping (1 % THD+N) into 33 Ω, "
                    "after the rounds, which drives the device to its limit: make sure it is rated for that."),
            (1, 7, _load_said("330 Ω", "the most power this step reaches (it drives the device to its limit)",
                              ", in place of the 33 Ω one").split(" Then it reads: ")[0])]
    finally:
        c.shutdown()


# -- the analyzer plays and records by the settings a run is recorded with (state2-9, state2-11, state2-13, state2-14) ----
def _until(pred, timeout=60.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if pred():
            return True
        time.sleep(0.01)
    return False


def _on_loopback(tmp_path, realtime=False, factory=None, name="P"):
    from qa403.fake import FakeAnalyzer
    if factory is None:
        factory = lambda: FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, realtime=realtime)      # noqa: E731
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=realtime, fake_factory=factory)
    c.new_project(name)
    c.patch_settings({"analyzer": {"settle": 0.1}, "path": {"mode": "Unbalanced"}})
    c.connect(demo=True)
    confirm(c)
    return c


@pytest.mark.parametrize("pin", [-12, 18])
def test_the_output_range_set_while_a_sweep_runs_waits_for_it_to_end(tmp_path, pin):
    """state2-9: Output range pinned mid-sweep went to the driver at once: on -12 dBV the sweep failed and its steps were
    lost; on +18 dBV the rest played there while its record said Auto. It applies when the run ends."""
    c = _on_loopback(tmp_path, realtime=4)
    try:
        job = c.run("tvl")
        assert _until(lambda: len(c.job.points) >= 6)
        c.patch_settings({"analyzer": {"outRange": pin}})
        assert c.qa.output_pin is None                                   # the run plays by what it is recorded with
        j = c.wait_job(job["id"], 120)
        assert j["state"] == "done", j
        rec = c.run_record(j["runIds"][-1])
        assert rec["settings"]["analyzer"]["outRange"] == "Auto"
        if pin == 18:                                                    # no step on a range its record denies
            assert 18 not in {s.get("outputRange") for s in c.results("tvl")["results"]["steps"]}
        assert c.qa.output_pin == pin                                    # and the change is in force once it ended
    finally:
        c.shutdown()


def test_the_output_range_set_during_a_floor_pass_is_not_lost(tmp_path):
    """state2-9: set while the sweep read its noise floor, the pin was put back to the one saved: the page said +18 and
    the next run played on -12."""
    c = _on_loopback(tmp_path, realtime=4)
    try:
        job = c.run("tvl")
        assert _until(lambda: "Noise floor" in (c.job.step.get("message") or "") or c.job.state != "running", 120)
        assert c.job.state == "running"
        c.patch_settings({"analyzer": {"outRange": 18}})
        assert c.wait_job(job["id"], 120)["state"] == "done"
        assert c.qa.output_pin == 18
        confirm(c)
        c.patch_settings({"thd": {"level": -30.0, "fft": 8192}})
        j = finish(c, c.run("thd"))
        assert c.run_record(j["runIds"][0])["settings"]["analyzer"]["outRange"] == 18
        assert c.results("thd")["results"]["outputRange"] == 18
    finally:
        c.shutdown()


def test_the_wait_after_a_range_change_set_while_a_run_runs_applies_when_it_ends(tmp_path):
    from app import baseline as BL
    c = _on_loopback(tmp_path, realtime=4)
    try:
        before = c.qa.settle_s
        job = c.run("tvl")
        assert _until(lambda: len(c.job.points) >= 3)
        c.patch_settings({"analyzer": {"settle": 1.0}})
        assert c.qa.settle_s == before
        assert c.wait_job(job["id"], 120)["state"] == "done"
        assert c.qa.settle_s == BL.settle_wait(1.0, c.qa.unit) != before
    finally:
        c.shutdown()


def test_opening_a_project_puts_the_analyzer_on_its_rate_output_range_and_wait(tmp_path):
    """state2-11: a project opened while connected left the analyzer at the last project's 96 kHz, +18 dBV pinned and
    1.0 s, while the page and the run's record said 48 kHz, Auto and 0.1 s."""
    from app import baseline as BL
    c = _on_loopback(tmp_path, name="A at 48k")
    try:
        a_path = c.project_info()["path"]
        c.new_project("B at 96k")
        c.patch_settings({"analyzer": {"rate": 96000, "outRange": 18, "settle": 1.0}})
        assert (c.qa.sample_rate, c.qa.output_pin, c.qa.settle_s) == (96000, 18, 1.0)
        c.open_project(a_path)
        assert c.status()["rate"] == 48000 and c.qa.sample_rate == 48000
        assert c.qa.output_pin is None and c.qa.settle_s == BL.settle_wait(0.1, c.qa.unit)
        confirm(c)
        j = finish(c, c.run("thd"))
        rec = c.run_record(j["runIds"][0])
        assert rec["settings"]["analyzer"]["rate"] == rec["analyzer"]["rate"] == c.results("thd")["results"]["fs"] == 48000
        with pytest.raises(ApiError) as e:                               # A's Nyquist, and the analyzer really is at 48 kHz
            c.patch_settings({"thd": {"freq": 40000.0}})
        assert e.value.code == "invalid_setting" and c.qa.sample_rate == 48000
    finally:
        c.shutdown()


def test_opening_a_project_puts_the_simulation_on_its_demo_device(tmp_path):
    """api2-5 (e): a project whose page says Loopback, opened after one on the line stage, was still measured through
    the simulated line stage."""
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        c.new_project("Straight")
        c.patch_settings(QUICK)
        c.patch_settings({"analyzer": {"demoDevice": "Loopback"}})
        straight = c.project_info()["path"]
        c.connect()
        assert c._demo_stage is None
        c.new_project("Stage")
        c.patch_settings({"analyzer": {"demoDevice": "Line stage"}})
        assert c._demo_stage is not None
        c.open_project(straight)
        assert c.get_settings()["analyzer"]["demoDevice"] == "Loopback" and c._demo_stage is None
        assert c.status()["connected"]
        confirm(c)
        finish(c, c.run("thd"))
        assert c.results("thd")["results"]["channels"]["L"]["gain"] == pytest.approx(0.0, abs=0.05)
    finally:
        c.shutdown()


def test_opening_a_project_at_a_higher_rate_plays_its_tone_not_an_alias(tmp_path):
    """state2-11, the converse: a 96 kHz project with a 30 kHz tone opened on an analyzer at 48 kHz played the 18 kHz
    alias while the pill said 30000 Hz, and its run failed."""
    c = _on_loopback(tmp_path, name="B at 96k")
    try:
        c.patch_settings({"analyzer": {"rate": 96000}})
        c.patch_settings({"thd": {"freq": 30000.0, "level": -10.0, "fft": 32768, "band": "20-20k"}})
        b_path = c.project_info()["path"]
        c.new_project("A at 48k")
        c.patch_settings({"thd": {"freq": 1000.0}})
        c.patch_settings({"analyzer": {"rate": 48000}})
        assert c.qa.sample_rate == 48000
        c.open_project(b_path)
        assert c.status()["rate"] == 96000
        confirm(c)
        j = finish(c, c.run("thd"))
        assert c.results("thd")["results"]["tone"]["hz"] == pytest.approx(30000.0, abs=5)
        assert c.run_record(j["runIds"][0])["analyzer"]["rate"] == 96000
        c.live_start("thd")
        assert c.status()["outputOn"].startswith("continuous mode · 30000 Hz") and c.qa.sample_rate == 96000
        c.live_stop()
    finally:
        c.shutdown()


def test_a_project_whose_rate_cant_be_opened_leaves_the_analyzer_disconnected_and_says_why(tmp_path):
    from qa403.errors import AnalyzerNotFound
    from qa403.fake import FakeAnalyzer
    away = [False]

    def factory():
        if away[0]:
            raise AnalyzerNotFound("No QA403 found: is it plugged in?")
        return FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, realtime=False)
    c = _on_loopback(tmp_path, factory=factory, name="A at 48k")
    try:
        a_path = c.project_info()["path"]
        c.new_project("B at 96k")
        c.patch_settings({"analyzer": {"rate": 96000}})
        away[0] = True
        c.open_project(a_path)                                           # the project opens all the same
        st = c.status()
        assert c.project_info()["name"] == "A at 48k" and not st["connected"] and st["error"]
        confirm(c)
        with pytest.raises(ApiError) as e:
            c.run("thd")
        assert e.value.status == 409 and e.value.code == "not_connected"
    finally:
        c.shutdown()


def test_nothing_plays_or_records_at_a_rate_the_settings_do_not_name(tmp_path):
    c = _on_loopback(tmp_path)
    try:
        c.qa.sample_rate = 96000                                         # as if the analyzer were left at another rate
        for start in (lambda: c.run("thd"), lambda: c.live_start("thd")):
            with pytest.raises(ApiError) as e:
                start()
            assert e.value.status == 409 and e.value.code == "rate_mismatch"
            assert "96 kHz" in e.value.message and "48 kHz" in e.value.message
        assert c.live is None and not c.status()["armed"]
    finally:
        c.qa.sample_rate = 48000
        c.shutdown()


def test_a_new_project_starts_without_the_last_project_s_alerts_and_error(tmp_path):
    """state2-13: 'The input clipped once, last in Level & distortion, run r0001' showed in a new project with no runs,
    and the last project's error line with it. One about the analyzer itself (lost, not connected) stays: it is true."""
    from qa403.fake import FakeAnalyzer
    c = _on_loopback(tmp_path, name="A", factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"},
                                                                      dut_gain_db=20.0, realtime=False))
    try:
        c.patch_settings({"thd": {"level": 0.0, "range": 0, "fft": 8192}})
        confirm(c)
        finish(c, c.run("thd"))                                          # 20 dB of gain into the 0 dBV range: clips
        assert "clipped" in c.state()["alerts"]
        with c.lock:
            c.error = "Level & distortion failed: as a run of A's might"
        c.new_project("B")
        st = c.state()
        assert st["alerts"] == {} and st["error"] is None and c.status()["connected"]
        c.patch_settings({"session": {"dut": "none"}})
        confirm(c)
        c.qa.transport.unplug_during_next_stream()
        assert c.wait_job(c.run("fr")["id"], 60)["state"] == "failed"
        lost = c.state()["error"]
        assert "stopped answering" in lost and not c.status()["connected"]
        c.new_project("C")
        assert c.state()["error"] == lost                                # about the analyzer: still so
    finally:
        c.shutdown()


def test_a_job_s_error_goes_with_its_project_also_when_the_analyzer_was_disconnected(ctl):
    """api2-12-again: a run's failure stayed on show in the next project and on the welcome screen when the analyzer had
    been disconnected by hand in between. Only what says why the analyzer isn't connected stays."""
    with ctl.lock:
        ctl.error = "Level & distortion failed: as a run of Test's might"
    ctl.disconnect()
    assert ctl.state()["error"]
    ctl.new_project("B")
    assert ctl.state()["error"] is None
    with ctl.lock:
        ctl.error = "Noise & hum failed: as a run of B's might"
    ctl.close_project()
    assert ctl.state()["error"] is None

    def fails():
        raise RuntimeError("no such device")
    ctl.fake_factory = fails
    with pytest.raises(ApiError):
        ctl.connect()
    said = ctl.state()["error"]
    assert "couldn't be opened" in said
    ctl.new_project("C")
    assert ctl.state()["error"] == said                                   # about the analyzer: still so


def test_a_project_s_limit_that_fails_its_check_is_left_out_alone_and_the_window_says_so(ctl):
    """gate-b6-n2: opening a project, one limit on a reading that failed its check dropped every limit and the limit
    curves with them, and only the log said so: runs then passed that the other limits fail."""
    import json as _json
    good = {"meas": "thd", "reading": "THD+N", "channel": "LR", "max": -60}
    curve = {"name": "Flat", "points": [[20, -1, 1], [20000, -1, 1]]}
    path = ctl.session.path
    ctl.close_project()
    f = path / "project.json"
    data = _json.loads(f.read_text())
    data["settings"]["moreLimits"] = {"rules": [good, {"meas": "nothing", "reading": "x", "max": 1}],
                                      "curves": {"fr": curve, "thd": curve}}
    f.write_text(_json.dumps(data))
    ctl.open_project(str(path))
    ml = ctl.settings["moreLimits"]
    assert [r["reading"] for r in ml["rules"]] == ["THD+N"] and list(ml["curves"]) == ["fr"]
    err = ctl.state()["error"]
    assert "Limit 2" in err and "Level & distortion" in err and "THD+N" not in err
    assert any("Limit 2" in e["text"] for e in ctl.log())
    # a setup: the limit that fails is listed, and the list in force stays (api-f02-b7-1)
    su = ctl.setup()
    su["moreLimits"] = {"rules": [{"meas": "nothing"}, dict(good, max=-70)], "curves": {}}
    r = ctl.apply_setup(su)
    assert any(x.startswith("limits on readings: Limit 1") for x in r["ignored"])
    assert [r["max"] for r in ctl.settings["moreLimits"]["rules"]] == [-60]


def test_a_project_at_another_rate_still_says_in_the_window_what_was_left_out(ctl):
    """api-f02-b7-2, api-f02-b7-3: a project opened at another sample rate connected the analyzer again, and that cleared
    the error saying which limits were left out (only the log said it); the line also ended '..' and joined '.;'."""
    import json as _json
    good = {"meas": "thd", "reading": "THD+N", "channel": "LR", "max": -60}
    bad = {"meas": "thd", "reading": "THD+N", "channel": "LR", "min": 5, "max": 1}
    path = ctl.session.path
    ctl.close_project()
    f = path / "project.json"
    data = _json.loads(f.read_text())
    data["settings"]["moreLimits"] = {"rules": [good, bad], "curves": {"fr": {"points": [[20, 1, -1], [30, 0, 0]]}}}
    data["settings"]["analyzer"]["rate"] = 96000
    f.write_text(_json.dumps(data))
    ctl.new_project("Other")
    assert ctl.qa.connected and ctl.qa.sample_rate == 48000
    ctl.open_project(str(path))
    assert ctl.qa.connected and ctl.qa.sample_rate == 96000
    err = ctl.state()["error"]
    assert err and err.startswith("Left out of this project's settings, as they couldn't be used: ")
    assert "Limit 2" in err and "limit curve of Frequency response" in err
    assert ".." not in err and ".;" not in err and err.endswith(".")


def test_a_damaged_project_opened_at_start_up_says_what_was_left_out(tmp_path):
    """api-05-b6-2: the project opened at start-up (Controller(project=...), as openLastAtStart opens it) dropped a
    weighting curve and a limit that failed their checks with no log line and nothing in the window."""
    import json as _json
    store = Store(tmp_path / "data", config_dir=tmp_path / "cfg")
    c = Controller(store, demo=True, fake_realtime=False)
    c.new_project("Damaged")
    path = c.session.path
    c.close_project()
    c.shutdown()
    f = path / "project.json"
    data = _json.loads(f.read_text())
    data["settings"]["userWeighting"] = {"name": "Mine", "points": [[20, float("nan")], [1000, 0], [20000, -10]]}
    data["settings"]["moreLimits"] = {"rules": [{"meas": "thd", "reading": "THD", "channel": "LR", "max": "lots"}],
                                      "curves": {}}
    f.write_text(_json.dumps(data))
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, project=str(path))
    try:
        assert c.session is not None and c.settings.get("userWeighting") is None
        said = [e["text"] for e in c.log() if e["text"].startswith("Left out of the project's settings")]
        assert any("userWeighting" in t for t in said) and any("Limit 1" in t for t in said)
        err = c.state()["error"]
        assert err and err.startswith("Left out of this project's settings, as they couldn't be used: ")
        assert "userWeighting" in err and "Limit 1" in err
    finally:
        c.shutdown()


def test_what_a_project_left_out_at_start_up_stays_on_show_through_the_launch_connect(tmp_path):
    """api-f03-b17-1: the line saying what the project opened at start-up left out was wiped by the Connect every launch
    makes (and by any Connect that succeeded later), so only the log said it, though docs/api.md says `error` does too."""
    import json as _json
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Damaged")
    path = c.session.path
    c.close_project()
    c.shutdown()
    f = path / "project.json"
    data = _json.loads(f.read_text())
    data["settings"]["userWeighting"] = [[20, 0], [20000, 0]]
    f.write_text(_json.dumps(data))
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, project=str(path))
    try:
        said = c.state()["error"]
        assert said and said.startswith("Left out of this project's settings, as it couldn't be used: userWeighting")
        c.connect(demo=True)                           # as app/__main__.py connects at launch
        assert c.qa.connected and c.state()["error"] == said
        c.disconnect()
        c.connect(demo=True)
        assert c.state()["error"] == said
        c.new_project("Healthy")                       # another project: its own, nothing left out
        assert c.state()["error"] is None
        c.disconnect()
        c.connect(demo=True)
        assert c.state()["error"] is None
    finally:
        c.shutdown()


def test_what_a_project_left_out_isnt_given_as_why_the_analyzer_isnt_connected(tmp_path):
    """api-f07-b18-1: launch on a project that left a setting out, connect, Disconnect: the analyzer's error was the
    left-out line, so the not-connected banner, the status bar and the Link row gave it as the analyzer's state. The
    line is the project's: the state's error keeps it, the analyzer's doesn't."""
    import json as _json
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Damaged")
    path = c.session.path
    c.close_project()
    c.shutdown()
    f = path / "project.json"
    data = _json.loads(f.read_text())
    data["settings"]["userWeighting"] = [[20, 0], [20000, 0]]
    f.write_text(_json.dumps(data))
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, project=str(path))
    try:
        said = c.state()["error"]
        assert said and said.startswith("Left out of this project's settings")
        assert c.status()["error"] is None and c.state()["analyzer"]["error"] is None      # a --no-connect launch
        c.connect(demo=True)
        c.disconnect()
        st = c.state()
        assert not st["analyzer"]["connected"] and st["analyzer"]["error"] is None and st["error"] == said
        # a Connect that fails is the analyzer's: said as such
        c.qa = None
        c._connect_said = c.error = "The analyzer couldn't be opened: test"
        assert c.status()["error"] == c.error
    finally:
        c.shutdown()


def test_a_setup_s_curve_or_limits_that_are_not_an_object_are_listed_as_ignored(ctl):
    """api-05-b6-3: a setup whose frCorrection, userWeighting or moreLimits was neither an object nor null (5, a bare
    list of points) was left out in silence: 200 with ignored [] said it had all been taken."""
    for key, value, said in (("frCorrection", 5, "frCorrection: "),
                             ("userWeighting", [[20, 0], [20000, 0]], "userWeighting: "),
                             ("moreLimits", [], "limits on readings: ")):
        su = ctl.setup()
        su[key] = value
        r = ctl.apply_setup(su)
        assert any(x.startswith(said) for x in r["ignored"]), (key, r["ignored"])
    su = ctl.setup()
    su["userWeighting"] = su["frCorrection"] = su["moreLimits"] = None     # null: no curve, left alone in silence
    assert ctl.apply_setup(su)["ignored"] == []


def test_a_setup_s_refused_limit_or_limit_curve_leaves_the_one_in_force(ctl):
    """api-f02-b7-1: a setup whose limit curve, or one of its limits on readings, failed its check took the one in force
    with it: frequency response runs were then graded against no curve, and a setup whose only limit was refused left
    none."""
    good1 = {"meas": "thd", "reading": "THD+N", "channel": "LR", "max": -200.0}
    good2 = {"meas": "thd", "reading": "THD+N", "channel": "LR", "min": -400.0}
    bad = {"meas": "thd", "reading": "THD+N", "channel": "LR", "min": 5, "max": 1}
    curve = {"name": "c", "points": [[20, -1, 1], [20000, -1, 1]]}
    ctl.set_limit_rules([good1, good2])
    ctl.set_limit_curve("fr", curve)
    su = ctl.setup()
    su["moreLimits"] = {"rules": [bad], "curves": {}}
    r = ctl.apply_setup(su)
    assert any("Limit 1" in x for x in r["ignored"]) and any("in force stay" in x for x in r["ignored"])
    ml = ctl.settings["moreLimits"]
    assert [(x["min"], x["max"]) for x in ml["rules"]] == [(None, -200.0), (-400.0, None)]
    assert ml["curves"] == {}                          # the setup says no curve, and that one is applied
    ctl.set_limit_curve("fr", curve)
    su["moreLimits"] = {"rules": [good1, bad], "curves": {"fr": {"points": [[20, 1, -1], [30, 0, 0]]}}}
    r = ctl.apply_setup(su)
    assert any("limit curve of Frequency response" in x for x in r["ignored"])
    ml = ctl.settings["moreLimits"]
    assert [(x["min"], x["max"]) for x in ml["rules"]] == [(None, -200.0), (-400.0, None)]
    assert [p[:3] for p in ml["curves"]["fr"]["points"]] == curve["points"]
    # one with nothing refused is applied as it is
    su["moreLimits"] = {"rules": [good1], "curves": {}}
    assert ctl.apply_setup(su)["ignored"] == []
    assert len(ctl.settings["moreLimits"]["rules"]) == 1 and ctl.settings["moreLimits"]["curves"] == {}


def test_a_setup_with_too_many_limits_on_readings_says_none_were_kept(ctl):
    """api-f04-b8-1: a setup with 61 good limits on readings was told 'limits 61 to 61: at most 60 are kept' and 'as one
    couldn't be used', though none was applied (the list in force stays) and none failed its check."""
    good1 = {"meas": "thd", "reading": "THD+N", "channel": "LR", "max": -200.0}
    good2 = {"meas": "thd", "reading": "THD+N", "channel": "LR", "min": -400.0}
    g3 = {"meas": "thd", "reading": "THD+N", "channel": "LR", "max": 0.0}
    bad = {"meas": "thd", "reading": "THD+N", "channel": "LR", "min": 5, "max": 1}
    ctl.set_limit_rules([good1, good2])
    su = ctl.setup()
    su["moreLimits"] = {"rules": [g3] * 61, "curves": {}}
    ign = [x for x in ctl.apply_setup(su)["ignored"] if x.startswith("limits on readings")]
    assert ign == ["limits on readings: the new limits were not applied because there are 61, more than "
                   "the 60 a list can hold: the ones in force stay"]
    assert [(x["min"], x["max"]) for x in ctl.settings["moreLimits"]["rules"]] == [(None, -200.0), (-400.0, None)]
    # too many and one of them refused: both reasons, the refused one named
    su["moreLimits"] = {"rules": [g3, bad] + [g3] * 60, "curves": {}}
    ign = [x for x in ctl.apply_setup(su)["ignored"] if x.startswith("limits on readings")]
    assert not any("are kept" in x for x in ign) and any(x.startswith("limits on readings: Limit 2") for x in ign)
    assert ign[-1].endswith("because there are 62, more than the 60 a list can hold and one couldn't be used: the ones in force stay")
    assert len(ctl.settings["moreLimits"]["rules"]) == 2


def test_the_sample_rate_changed_while_live_stops_live_and_says_so(tmp_path):
    """state2-14: live ended without a word (liveStopped null): it was started again on the old connection, which
    connecting at the new rate then closed."""
    c = _on_loopback(tmp_path, realtime=8)
    try:
        c.patch_settings({"thd": {"fft": 8192}})
        c.live_start("thd")
        assert _until(lambda: c.live is not None and c.live.seq > 2, 30)
        out = c.patch_settings({"analyzer": {"rate": 96000}})
        st = c.state()
        assert out["liveStopped"] and "sample rate" in out["liveStopped"]
        assert st["live"] is None and st["error"].startswith("Continuous mode stopped:") and "sample rate" in st["error"]
        assert c.status()["rate"] == 96000 and c.status()["outputOn"] is None
        assert any(e["text"].startswith("Continuous mode stopped:") for e in c.log())
    finally:
        c.shutdown()


def _noise_l(c):
    return c.results("noise")["results"]["channels"]["L"]["rms"]


def test_a_setup_bringing_another_weighting_curve_works_the_run_on_show_out_again(ctl):
    """api2-7: a setup carrying only another weighting curve left the run on show made with the old one (20 dB off),
    with neither the rev nor the stamp moved."""
    ctl.patch_settings({"noise": {"weight": "User"}})
    ctl.set_user_weighting("Flat", [[20, 0], [1000, 0], [20000, 0]])
    confirm(ctl)
    finish(ctl, ctl.run("noise"))
    was = _noise_l(ctl)
    setup = ctl.setup()
    setup["userWeighting"] = {"name": "Minus 20", "points": [[20, -20], [1000, -20], [20000, -20]]}
    rev, stamp = ctl.rev, ctl.state()["stamps"]["noise"]
    r = ctl.apply_setup(setup)
    assert r["changed"] == 0 and r["ignored"] == []
    assert ctl.rev > rev and ctl.state()["stamps"]["noise"] > stamp
    assert _noise_l(ctl) == pytest.approx(was - 20, abs=0.2)
    assert ctl.session.data["settings"]["userWeighting"]["name"] == "Minus 20"        # the project keeps it


def test_a_curve_taken_through_with_the_user_curve_is_worked_out_again_when_the_curve_changes(ctl):
    """api-05-b6-1: Noise & hum with Weighting A and With the user curve On kept the figure of the old curve on show
    (20 dB off) after a setup, or PUT /weighting, brought another; the stepped sweeps couldn't take the curve at all."""
    flat, down = [[20, 0], [1000, 0], [20000, 0]], [[20, -20], [1000, -20], [20000, -20]]
    ctl.patch_settings({"noise": {"weight": "A", "weightUser": "On"}, "tvl": {"weight": "User"}})
    ctl.set_user_weighting("Flat", flat)
    confirm(ctl)
    finish(ctl, ctl.run("noise"))
    finish(ctl, ctl.run("tvl"))

    def tvl():
        return ctl.results("tvl")["results"]["steps"][-1]["L"]["noise"]
    was, was_tvl = _noise_l(ctl), tvl()
    setup = ctl.setup()
    setup["userWeighting"] = {"name": "Minus 20", "points": down}
    st = ctl.state()["stamps"]
    assert ctl.apply_setup(setup)["ignored"] == []
    assert ctl.state()["stamps"]["noise"] > st["noise"] and ctl.state()["stamps"]["tvl"] > st["tvl"]
    assert _noise_l(ctl) == pytest.approx(was - 20, abs=0.2)
    assert tvl() == pytest.approx(was_tvl - 20, abs=0.2)
    st = ctl.state()["stamps"]
    ctl.set_user_weighting("Flat", flat)
    assert ctl.state()["stamps"]["noise"] > st["noise"]
    assert _noise_l(ctl) == pytest.approx(was, abs=0.2) and tvl() == pytest.approx(was_tvl, abs=0.2)


def test_the_mains_frequency_changed_works_out_again_the_runs_on_show_of_every_page(tmp_path):
    """state2-6: Mains changed on Noise & hum left a Level & distortion run on show read against the old mains (its hum
    lines plain 'spur', THD+N made of noise), though the same run opened again reads them as the mains'."""
    from qa403.fake import FakeAnalyzer
    hum = [(50.0, 300e-6), (100.0, 500e-6), (150.0, 200e-6), (250.0, 100e-6)]
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, realtime=False, hum=hum))
    try:
        c.new_project("Mains")
        c.patch_settings(QUICK)
        c.patch_settings({"noise": {"mains": 60}, "thd": {"fft": 65536, "avg": 4, "level": -10.0}})
        c.connect()
        confirm(c)
        finish(c, c.run("thd"))
        ch = c.results("thd")["results"]["channels"]["L"]
        assert ch["made"]["share"]["hum"] < 0.5
        stamp = c.state()["stamps"]["thd"]
        c.patch_settings({"noise": {"mains": 50}})
        assert c.state()["stamps"]["thd"] > stamp
        ch = c.results("thd")["results"]["channels"]["L"]
        what = {round(s["hz"]): s.get("what") for s in ch["spurs"]}
        assert [what.get(f) for f in (50, 100, 150, 250)] == ["mains × 1", "mains × 2", "mains × 3", "mains × 5"], what
        assert ch["made"]["share"]["hum"] > 0.99
    finally:
        c.shutdown()


def test_a_setup_bringing_a_response_correction_works_the_response_on_show_out_again_and_is_kept(ctl):
    """state2-7: a setup carrying a correction curve and a weighting curve, and no plain setting other than the
    project's, left the runs on show as they were and the project file without them."""
    ctl.set_user_weighting("Flat", [[10.0, 0.0], [100000.0, 0.0]])
    ctl.patch_settings({"fr": {"corr": "On", "norm": "Absolute"}, "noise": {"weight": "User"}})
    confirm(ctl)
    finish(ctl, ctl.run("fr"))
    finish(ctl, ctl.run("noise"))

    def gain():
        g = ctl.results("fr")["results"]["graph"]["L"]
        return g["gain"][min(range(len(g["f"])), key=lambda k: abs(g["f"][k] - 1000))]
    was_fr, was_noise = gain(), _noise_l(ctl)
    setup = ctl.setup()
    setup["frCorrection"] = {"curve": {"name": "Mic", "points": [[10.0, 6.0], [100000.0, 6.0]]}}
    setup["userWeighting"] = {"name": "Minus 20", "points": [[10.0, -20.0], [100000.0, -20.0]]}
    assert ctl.apply_setup(setup)["changed"] == 0
    # (since 0.15.0 the response's page is drawn from its run's presentation: a setup's correction leaves it as
    # measured, never analysed under the lock, until "Analyse again now", as for the other such pages)
    assert ctl.results("fr")["analysis"] == "as measured" and gain() == pytest.approx(was_fr, abs=1e-9)
    ctl.set_analysis("fr", "analysed again")
    assert gain() == pytest.approx(was_fr - 6.0, abs=0.05)
    assert ctl.results("fr")["results"]["corrected"]["curve"] == "Mic"
    assert _noise_l(ctl) == pytest.approx(was_noise - 20.0, abs=0.2)
    import json
    from pathlib import Path
    kept = json.loads((Path(ctl.session.path) / "project.json").read_text())["settings"]
    assert kept["frCorrection"]["curve"]["name"] == "Mic" and kept["userWeighting"]["name"] == "Minus 20"


def test_a_user_curve_set_works_out_again_a_response_sweep_taken_with_the_user_curve(ctl):
    """state2-7: a stepped response sweep with With the user curve On reads the curve: one set works it out again."""
    ctl.set_user_weighting("Flat", [[10.0, 0.0], [100000.0, 0.0]])
    ctl.patch_settings({"tvf": {"weightUser": "On"}})
    confirm(ctl)
    finish(ctl, ctl.run("tvf"))
    stamp = ctl.state()["stamps"]["tvf"]
    ctl.set_user_weighting("Minus 20", [[10.0, -20.0], [100000.0, -20.0]])
    assert ctl.state()["stamps"]["tvf"] > stamp


def test_whether_analysis_differs_counts_every_input_taken_from_the_settings_in_force(ctl):
    """state2-6, state2-7: the mains, the frequency axis and what rides beside the settings are analysis inputs, for the
    pages that read them (a run kept at a job's end is worked out again with today's where one differs)."""
    s = copy.deepcopy(ctl.settings)

    def moved(m, **kw):
        t = copy.deepcopy(s)
        for k, v in kw.items():
            g, _, key = k.partition("__")
            if key:
                t[g][key] = v
            else:
                t[g] = v
        return ctl._analysis_changed(m, s, t)
    assert not moved("thd")
    for m in ("thd", "noise", "imd", "tvf"):
        assert moved(m, noise__mains=50 if s["noise"]["mains"] != 50 else 60), m
    assert moved("thd", thd__fscale="Linear" if s["thd"]["fscale"] == "Log" else "Log")
    corr = {"curve": {"name": "Mic", "points": [[10.0, 6.0], [100000.0, 6.0]]}}
    assert moved("fr", frCorrection=corr) and moved("tvf", frCorrection=corr) and not moved("thd", frCorrection=corr)
    uw = {"name": "U", "points": [[10.0, -20.0], [100000.0, -20.0]]}
    assert not moved("noise", userWeighting=uw)
    s["noise"]["weight"] = "User"
    assert moved("noise", userWeighting=uw)
    assert moved("zout", speaker={"name": "S", "points": [[20.0, 8.0], [20000.0, 8.0]]}) and not moved("thd", speaker={"name": "S"})


def test_what_a_setup_carries_beside_the_settings_is_checked_and_a_damaged_project_still_opens(tmp_path):
    """api2-8: a setup's weighting curve and response correction were taken unchecked; one NaN had GET /state answer 500
    for good, also after the project was opened again."""
    import json as _json
    from app.client import Client
    from app.server import AppServer
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Test")
    c.patch_settings(QUICK)
    c.patch_settings({"noise": {"weight": "User"}})
    c.connect()
    srv = AppServer(c, port=0, api_file=tmp_path / "api.json").start()
    assert srv.port != 8403
    try:
        cl = Client(srv.url, srv.token)
        c.set_user_weighting("Flat", [[20, 0], [20000, 0]])
        good = copy.deepcopy(c.settings["userWeighting"])
        bad = {"userWeighting": [{"name": "Text", "points": "20 0\n20000 0"}, {"name": "One", "points": [[1000, 0]]},
                                 {"name": "NaN", "points": [[20, float("nan")], [20000, 0]]}],
               "frCorrection": [{"cal": 5}, {"cal": {"f": [20, 1000], "L": {"gain": [0, 0], "phase": [0, 0]}}},
                                {"curve": {"name": "x", "points": "nope"}}]}
        for k, vals in bad.items():
            for v in vals:
                su = c.setup()
                su[k] = v
                r = cl.request("POST", "/api/v1/setup", {"setup": su})
                assert any(x.startswith(k) for x in r["ignored"]), (k, v, r)
                assert c.settings.get("userWeighting") == good
                cl.state()
                cl.request("GET", "/api/v1/fr/correction")
        confirm(c)
        finish(c, c.run("noise"))
        # a NaN written into project.json by hand: the project opens, the curve is left out, and the state answers
        path = c.session.path
        c.close_project()
        f = path / "project.json"
        data = _json.loads(f.read_text())
        data["settings"]["userWeighting"] = {"name": "NaN", "points": [[20, float("nan")], [20000, 0]]}
        data["settings"]["frCorrection"] = {"cal": {"f": "x"}}
        f.write_text(_json.dumps(data))
        c.open_project(str(path))
        assert "userWeighting" not in c.settings and "frCorrection" not in c.settings
        assert cl.state()["settings"] and cl.request("GET", "/api/v1/fr/correction") == {"cal": None, "curve": None}
        assert any("couldn't be used: userWeighting" in e["text"] for e in c.log())
    finally:
        c.shutdown()
        srv.stop()


def test_a_new_project_starts_with_limits_off_their_figures_kept(tmp_path):
    """Limits start off in each new project (the help's word), their figures carried over; a template keeps its own."""
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        c.new_project("first")
        c.patch_settings({"limits": {"on": True, "noise": -112.0}})
        c.new_project("x")
        assert c.settings["limits"]["on"] is False and c.settings["limits"]["noise"] == -112.0
        c.patch_settings({"limits": {"on": True, "thd": -90.0}})
        c.save_template("graded")
        c.patch_settings({"limits": {"on": False}})
        c.new_project("from the template", template="graded")
        assert c.settings["limits"]["on"] is True and c.settings["limits"]["thd"] == -90.0
    finally:
        c.shutdown()


def test_weighting_and_correction_files_with_decimal_commas_are_read_as_written_or_refused_reports2_18(ctl, tmp_path):
    # a weighting file saved with decimal commas: -39.4 dB at 31.5 Hz, not +5 dB at 31 Hz
    (tmp_path / "w.csv").write_text("Hz;dB\n20,0;-50,5\n31,5;-39,4\n1000,0;0,0\n20000,0;-9,3\n")
    assert ctl.set_user_weighting(path=str(tmp_path / "w.csv"))["userWeighting"]["points"] == \
        [[20.0, -50.5], [31.5, -39.4], [1000.0, 0.0], [20000.0, -9.3]]
    # a microphone file with tabs and decimal commas: -1.25 dB at 20 Hz, and no phase
    (tmp_path / "mic.txt").write_text("20,00\t-1,25\n1000,00\t0,00\n20000,00\t2,50\n")
    assert ctl.set_fr_curve(path=str(tmp_path / "mic.txt"))["curve"]["phase"] is False
    assert ctl.settings["frCorrection"]["curve"]["points"] == [[20.0, -1.25], [1000.0, 0.0], [20000.0, 2.5]]
    # decimal points on one line and decimal commas on another: refused, the line named, the curves set stay
    (tmp_path / "mixed.csv").write_text("Hz;dB\n1.5;-60.0\n31,5;-39,4\n1000;0\n")
    for put in (ctl.set_user_weighting, ctl.set_fr_curve):
        with pytest.raises(ApiError) as e:
            put(path=str(tmp_path / "mixed.csv"))
        assert e.value.status == 400 and e.value.code == "bad_curve" and "Line 3 has a decimal comma" in e.value.message
    assert ctl.settings["userWeighting"]["points"][1] == [31.5, -39.4]
    assert ctl.settings["frCorrection"]["curve"]["points"][0] == [20.0, -1.25]
    # commas between whole numbers still separate, with a decimal point elsewhere in the file
    (tmp_path / "w2.csv").write_text("20,-50\n1000 0.0\n20000,-9\n")
    assert ctl.set_user_weighting(path=str(tmp_path / "w2.csv"))["userWeighting"]["points"] == [[20.0, -50.0], [1000.0, 0.0], [20000.0, -9.0]]


def test_curve_files_with_two_decimal_marks_are_refused_and_quoted_cells_read_reports_f03(ctl, tmp_path):
    """reports-05-b9-1, gate-b9-n5: a decimal comma on some lines of a file with decimal points was read as two numbers
    where a 2-column line then held 3 (-1 dB and 25 degrees for -1.25 dB). Refused, naming the line, whatever the count.
    reports-05-b9-2: a weighting file with every cell quoted was refused as having no points; it is read."""
    (tmp_path / "w.csv").write_text('"Hz","dB"\n"20","-50.5"\n"1000","0.0"\n"20000","-9.3"\n')
    assert ctl.set_user_weighting(path=str(tmp_path / "w.csv"))["userWeighting"]["points"] == \
        [[20.0, -50.5], [1000.0, 0.0], [20000.0, -9.3]]
    (tmp_path / "c.txt").write_text("20\t-1.25\n1000\t0.0\n")
    ctl.set_fr_curve(path=str(tmp_path / "c.txt"))
    cases = {"tab.txt": ("20\t-1,25\n1000\t0.0\n20000\t2,5\n", "Line 1 has a decimal comma"),
             "semi.csv": ("20;-50.5\n31,5;-39\n1000;0\n", "Line 2 has a decimal comma"),
             "thousands.csv": ("20;-1,25\n10.000;0,75\n", "Line 1 has a decimal comma"),
             "space.txt": ("20 -50.5\n31 -39,4\n1000 0\n", "Line 2 has a decimal comma"),
             "commas.csv": ("20,-50.5\n31,5,-39.4\n1000,0.0\n", "Line 2 has 3 fields"),
             # the quotes are what keep a comma inside a cell from being a separator: with them taken out first, a
             # spreadsheet's export with decimal commas was read as other numbers (20 Hz, -1 dB, 25 degrees)
             "quoted.csv": ('"Hz","dB"\n"20","-1,25"\n"1000","0,0"\n"20000","2,5"\n', 'Line 2 has a comma inside a quoted number ("-1,25")'),
             "partly.csv": ('Hz,dB\n20,-1\n1000,0\n20000,"2,5"\n', 'Line 4 has a comma inside a quoted number ("2,5")'),
             "thousand.csv": ('20,-1.5\n"1,000",0.0\n', 'Line 2 has a comma inside a quoted number ("1,000")')}
    for name, (text, words) in cases.items():
        (tmp_path / name).write_text(text)
        for put in (ctl.set_user_weighting, ctl.set_fr_curve):
            with pytest.raises(ApiError) as e:
                put(path=str(tmp_path / name))
            assert e.value.status == 400 and e.value.code == "bad_curve" and words in e.value.message, (name, put)
    assert ctl.settings["userWeighting"]["points"][0] == [20.0, -50.5]           # the curves set stay
    from app import limits as LM
    for text in ('Hz,highest\n20,"0,5"\n1000,"0,5"\n', 'Hz,lowest,highest\n20,"-0,5","0,5"\n1000,"-0,5","0,5"\n'):
        with pytest.raises(LM.LimitError) as e:
            LM.parse_curve_text(text)
        assert "Line 2 has a comma inside a quoted number" in str(e.value)
    assert LM.parse_curve_text('"Hz","lowest","highest"\n"20","-0.5","0.5"\n"1000","-0.5","0.5"\n')    # plain quoted cells are read
    assert ctl.settings["frCorrection"]["curve"]["points"][0] == [20.0, -1.25]
    # a microphone file's quoted note is still skipped, and commas that separate are still read as separators
    (tmp_path / "mic.txt").write_text('"Sens Factor =-1.378dB, AGain =18dB"\n20.000\t-1.250\n1000.000\t0.000\n')
    ctl.set_fr_curve(path=str(tmp_path / "mic.txt"))
    assert ctl.settings["frCorrection"]["curve"]["points"] == [[20.0, -1.25], [1000.0, 0.0]]
    (tmp_path / "plain.csv").write_text("20, -1, 3\n1000,0, 0\n20000,2.5,1\n")
    ctl.set_fr_curve(path=str(tmp_path / "plain.csv"))
    assert ctl.settings["frCorrection"]["curve"]["points"] == [[20.0, -1.0, 3.0], [1000.0, 0.0, 0.0], [20000.0, 2.5, 1.0]]


@pytest.mark.parametrize("m,patch", [("tvf", {}), ("tvl", {}), ("imd", {"mode": "Sweep"})])
def test_a_stop_during_the_noise_floor_keeps_the_sweep_cut_short(tmp_path, m, patch):
    """state2-8: a Stop while a stepped sweep read its noise floor, every step measured, threw the whole sweep away. It
    is kept, as a Stop part-way is: on show, stopped ("cancelled …"), no verdict, and no floor (a pair read so far would
    stand in for the others' output ranges)."""
    c = _on_loopback(tmp_path, realtime=4)
    try:
        if patch:
            c.patch_settings({m: patch})
            confirm(c)
        job = c.run(m)
        assert _until(lambda: "Noise floor" in (c.job.step.get("message") or "") or c.job.state != "running", 120)
        assert c.job.state == "running"
        c.cancel_job(job["id"])
        j = c.wait_job(job["id"], 120)
        assert j["state"] == "cancelled" and len(j["runIds"]) == 1, j
        shown = c.results(m)
        assert shown["runId"] == j["runIds"][0] and shown["verdict"] is None
        res = shown["results"]
        assert res["stopped"].startswith("cancelled") and "noise floor" in res["stopped"]
        assert "fL" not in c.session.raw(j["runIds"][0]).arrays
        texts = [ch["text"] for ch in res["checks"]]
        assert any("noise floor" in t for t in texts) and not any("stopped early" in t.lower() for t in texts)
        assert not any("missing" in t.lower() for t in texts)
    finally:
        c.shutdown()


def test_wow_and_flutter_stopped_part_way_is_kept_stopped_with_no_verdict(tmp_path):
    """state2-5: a Stop a few seconds into wow & flutter was graded Pass on show with no word of the stop. It is
    stopped, ungraded, and says what was read; a whole run keeps its verdict."""
    c = _on_loopback(tmp_path, realtime=8)
    try:
        c.patch_settings({"limits": {"on": True, "wf": 0.1}, "wf": {"source": "The analyzer", "duration": 30.0, "depth": 0.05, "rate": 4.0}})
        confirm(c)
        job = c.run("wf")
        assert _until(lambda: "Listening" in (c.job.step.get("message") or ""), 60)
        time.sleep(4.0 / 8)
        c.cancel_job(job["id"])
        j = c.wait_job(job["id"], 120)
        assert j["state"] == "cancelled" and len(j["runIds"]) == 1
        shown = c.results("wf")
        assert shown["verdict"] is None and shown["results"]["stopped"] == "cancelled"
        said = [ch["text"] for ch in shown["results"]["checks"] if ch["text"].startswith("Stopped early")]
        assert len(said) == 1 and "of the 30 s asked were read" in said[0] and "AES6" in said[0]
        c.patch_settings({"wf": {"duration": 8.0}})
        confirm(c)
        j = c.wait_job(c.run("wf")["id"], 120)
        assert j["state"] == "done"
        shown = c.results("wf")
        assert shown["results"]["stopped"] is None and shown["verdict"] is not None and shown["verdict"]["pass"]
    finally:
        c.shutdown()


# -- live follows Round to FFT bin, reads an off-bin tone as a run does, and a restart starts the peak hold again
# (state2-16, state2-17) ----------------------------------------------------------------------------------------------
def _live_thd(c, n=4, timeout=30.0):
    seq0 = c.live.seq
    assert _until(lambda: c.live is not None and c.live.seq >= seq0 + n, timeout)
    with c.lock:
        return c.live_latest(0)


def test_round_to_the_fft_changed_while_live_restarts_it_at_the_frequency_typed(tmp_path):
    """state2-16: Round to FFT bin set Off while live did nothing: the page said 1000.0 Hz while 1001.95 Hz played."""
    c = _on_loopback(tmp_path, realtime=16)
    try:
        c.patch_settings({"thd": {"fft": 8192, "level": -10.0, "freq": 1000.0, "round": "On"}})
        c.live_start("thd")
        assert abs(_live_thd(c)["tone"]["hz"] - 1001.9531) < 0.01
        assert c.patch_settings({"thd": {"round": "Off"}}).get("liveStopped") is None
        res = _live_thd(c)
        assert res["tone"]["hz"] == 1000.0 and c.live.session.round_to_bin is False
        c.live_stop()
    finally:
        c.shutdown()


def test_a_live_tone_off_the_bins_is_resampled_as_a_run_reads_it(tmp_path):
    """state2-16: live started with Round Off read the tone through the window (THD a dash) where a run resampled it."""
    c = _on_loopback(tmp_path, realtime=16)
    try:
        c.patch_settings({"thd": {"freq": 1000.0, "level": -10.0, "fft": 32768, "avg": 8, "round": "Off",
                                  "liveHop": "Every block"}})
        run = finish(c, c.run("thd"))
        assert run["state"] == "done"
        ran = c.results("thd")["results"]
        assert ran["fit"]["how"] == "Resampled" and ran["channels"]["L"]["thdFloor"] is not None
        c.live_start("thd")
        assert _until(lambda: c.live.seq >= 2 and len(c.live.blocks) == c.live.blocks.maxlen, 60)
        res = _live_thd(c, 2, 60)
        assert res["fit"]["how"] == "Resampled"
        for k in ("thd", "thdFloor", "thdn"):         # THD a figure or a bound below the floor, as the run reads it
            a_, b_ = res["channels"]["L"][k], ran["channels"]["L"][k]
            assert (a_ is None) == (b_ is None) and (a_ is None or abs(a_ - b_) < 1.0), (k, a_, b_)
        c.live_stop()
    finally:
        c.shutdown()


def test_a_restart_of_live_starts_the_peak_hold_again(tmp_path):
    """state2-17: the signal turned off while live restarted it with the old tone's peak hold still over the spectrum."""
    c = _on_loopback(tmp_path, realtime=16)
    try:
        c.patch_settings({"thd": {"fft": 8192, "level": -10.0, "freq": 1000.0, "peak": "On"}})
        c.live_start("thd")
        sp = _live_thd(c, 6)["graph"]["spectrum"]
        assert max(sp["Lpk"]) > -200                  # tenths of a dB: the tone's peak, at -10 dBV
        off = [ch for ch in ST.SCHEMA["thd"]["wave"].choices if str(ch).startswith("Off")][0]
        c.patch_settings({"thd": {"wave": off}})
        res = _live_thd(c, 6)
        sp = res["graph"]["spectrum"]
        assert res["tone"] is None
        pk = max(sp.get("Lpk") or sp["Lmx"])
        assert pk < -1000 and pk - max(sp["Lmx"]) < 60    # the noise's peaks, a few dB over one block's: no tone left
        c.live_stop()
    finally:
        c.shutdown()


@pytest.mark.parametrize("win", ["Hann", "Rectangle"])
def test_live_and_kept_read_a_tone_off_the_bins_as_a_run_does_through_any_window(tmp_path, win):
    """tones2-7: live with Round to FFT bin Off read the tone by Window whatever 'Read the tone by' said: Rectangle read
    THD+N -36.6 dB for -82.9 with no warning, and Keep stored it so. Live and its kept run resample it as a run does."""
    from qa403.fake import FakeAnalyzer
    fac = lambda: FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, realtime=False, distortion=(2e-4, 1e-4))  # noqa: E731
    c = _on_loopback(tmp_path, factory=fac)
    try:
        c.patch_settings({"thd": {"fft": 32768, "freq": 1000.3, "round": "Off", "level": -6.0, "range": 6, "avg": 1,
                                  "xtalk": "Off", "win": win}})
        assert c.settings["thd"]["fit"] == "Resample"
        ran = finish(c, c.run("thd"))
        assert ran["state"] == "done"
        run_ = c.results("thd")["results"]
        c.live_start("thd")
        live = _live_thd(c, 2, 60)
        kept = c.live_keep()
        c.live_stop()
        stored = c.results("thd")["results"]
        assert kept["id"] and stored["fit"]["how"] == "Resampled"
        for res in (live, stored):
            L = res["channels"]["L"]
            assert res["fit"]["how"] == "Resampled"
            assert L["thdn"] is not None and abs(L["thdn"] - run_["channels"]["L"]["thdn"]) < 0.3, (L["thdn"], run_["channels"]["L"]["thdn"])
            assert L["density"]["at"]["1000"] is not None and L["density"]["at"]["1000"] < 25.0, L["density"]["at"]
    finally:
        c.shutdown()


def test_a_level_and_distortion_or_noise_run_whose_input_clipped_has_no_verdict_and_never_passes_a_recipe_step(tmp_path):
    """window2-8: a 12 dB device at Level & distortion's defaults clipped the analyzer's input, and the run was graded FAIL
    on the analyzer's clipped THD+N as though it were the device's. A clipped reading is not the device's: no verdict,
    wherever it is shown, and a recipe step on it is never counted as passed (nor failed)."""
    from qa403.fake import FakeAnalyzer
    ctl = Controller(Store(tmp_path), demo=True, fake_realtime=False,
                     fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, realtime=False))
    try:
        ctl.new_project("Clips")
        ctl.patch_settings(QUICK)
        ctl.connect()
        confirm(ctl)
        ctl.patch_settings({"limits": {"on": True, "thd": 0.0, "noise": 100.0},
                            "thd": {"range": 6, "level": -6.0, "fft": 8192, "xtalk": "Off"}})   # 20 dB of gain into +6 dBV: clips
        finish(ctl, ctl.run("thd"))
        r = ctl.results("thd")
        assert r["results"]["overloaded"] is True and r["verdict"] is None, r["verdict"]
        assert ctl.runs()[-1].get("verdict") is None
        rid = ctl.save_recipe({"name": "Clipped step", "steps": [
            {"meas": "thd", "name": "Distortion", "settings": {"thd": {"range": 6, "level": -6.0, "fft": 8192, "xtalk": "Off"}}}]}, None, "replace")["id"]
        confirm(ctl)
        j = finish(ctl, ctl.run_recipe(rid, show=False))
        run = ctl.recipe_runs()[-1]
        assert [s.get("pass") for s in run["steps"]] == [None], run["steps"]
        assert run.get("passed", 0) == 0 and run.get("failed", 0) == 0, run
        assert all(x.get("verdict") is None for x in j["results"]), j["results"]
    finally:
        ctl.shutdown()


@pytest.mark.parametrize("first, why", [
    ({"thd": {"range": 6, "level": -6.0, "fft": 8192, "xtalk": "Off"}}, "the analyzer's input clipped"),
    ({"thd": {"wave": "Off: listen only", "fund": "Strongest peak", "range": 0, "fft": 8192, "xtalk": "Off"}}, "no signal was found")])
def test_a_step_that_stops_on_a_fail_stops_where_it_couldnt_be_graded(tmp_path, first, why):
    """A Level & distortion run that clipped the analyzer's input, or found no signal, has no verdict (its figures are
    not the device's). Graded FAIL before, it stopped a recipe whose step says stop; with no verdict the stop never
    fired, and the recipe went on to play the louder steps after it. It stops, and says why; a step that carries on
    still carries on."""
    from qa403.fake import FakeAnalyzer
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, realtime=False))
    try:
        c.new_project("Clip")
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.connect()

        def run(name, on_fail):
            step = {"meas": "thd", "name": "First", "settings": first, "limit": -40}
            if on_fail:
                step["onFail"] = on_fail
            rid = c.save_recipe({"name": name, "steps": [step, {"meas": "thd", "name": "Louder", "settings": {
                "thd": {"range": 24, "level": 0.0, "fft": 8192, "xtalk": "Off"}}}]})["id"]
            c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
            j = c.run_recipe(rid, show=False)
            for _ in range(20):
                j = c.wait_job(j["id"], 120)
                if j["state"] != "waiting":
                    break
                c.continue_job(j["id"], by="the test")
            assert j["state"] == "done", j.get("error")
            return j
        j = run("Stops", "stop")
        assert [r["name"] for r in j["results"]] == ["First"] and j["results"][0]["verdict"] is None
        assert j["recipe"]["note"] == (f"Stopped after step 1, First: {why}, so it couldn't be graded, and the sequence says "
                                       "to stop at a step that fails.")
        j = run("Carries on", None)
        assert [r["name"] for r in j["results"]] == ["First", "Louder"] and j["results"][0]["verdict"] is None
    finally:
        c.shutdown()


@pytest.mark.parametrize("fft,win", [(4096, "Hann"), (8192, "Blackman-Harris")])
def test_a_low_tone_on_a_short_fft_runs_and_keeps_its_results_under_a_wide_window(tmp_path, fft, win):
    """tones2-4: a 100 Hz tone at FFT 4096 (or 8192 with a wide window) failed with 'StopIteration' (the hum check found
    no clear frequency to suggest); a good 8192 run lost its results when the window changed to Blackman-Harris."""
    c = _on_loopback(tmp_path)
    try:
        c.patch_settings({"thd": {"fft": fft, "freq": 100.0, "win": win, "level": -6.0, "range": 6, "xtalk": "Off"}})
        j = c.wait_job(c.run("thd")["id"], 60)
        assert j["state"] == "done", j.get("error")
        r = c.results("thd")["results"]
        assert r is not None and any("larger FFT" in ch["text"] for ch in r["checks"])
        if win == "Blackman-Harris":
            c.patch_settings({"thd": {"win": "Hann"}})
            assert c.wait_job(c.run("thd")["id"], 60)["state"] == "done"
            c.patch_settings({"thd": {"win": "Blackman-Harris"}})                  # analysis: the run on show is read again
            assert (c.results("thd")["results"] or {}).get("window") == "Blackman-Harris"
    finally:
        c.shutdown()


def test_a_live_analysis_error_with_no_message_names_its_kind(ctl, monkeypatch):
    """tones2-4: live showed 'analysis failed: ' with nothing after it for an exception with no message."""
    from app import engine as E
    confirm(ctl)
    ctl.patch_settings({"thd": {"fft": 8192}})
    def boom(raw, s):
        raise StopIteration()
    monkeypatch.setitem(E.ANALYSE, "thd", boom)
    ctl.live_start("thd")
    assert _until(lambda: ctl.live is not None and ctl.live.error, 10)
    assert ctl.live.error == "analysis failed: StopIteration"
    ctl.live_stop()


def test_a_clipped_level_and_distortion_step_hands_no_gain_on(tmp_path):
    """gate-b16-n1: a 20 dB device clipping the +6 dBV range reads a gain of 14.4 dB (a clipped tone reads less than the
    device gave: a lower bound). A step that carried on handed that gain to the steps after it as the job's gain
    (job.gains, for a later step's fit; fromGain's output, which then came out lower than the device gives; a level
    worked out from such a gain comes out louder than meant). A clipped run hands no gain on: a step needing one says
    it isn't known."""
    from qa403.fake import FakeAnalyzer
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, realtime=False))
    try:
        c.new_project("Clip")
        c.patch_settings({"analyzer": {"settle": 0.1}})
        c.connect()
        rid = c.save_recipe({"name": "Clips, then the SNR", "steps": [
            {"meas": "thd", "name": "First", "settings": {"thd": {"range": 6, "level": -6.0, "fft": 8192, "xtalk": "Off"}}},
            {"meas": "noise", "name": "SNR", "settings": {"noise": {"snrRef": {"fromGain": {"mv": 5}}}}}]})["id"]
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
        j = c.run_recipe(rid, show=False)
        for _ in range(20):
            j = c.wait_job(j["id"], 120)
            if j["state"] != "waiting":
                break
            c.continue_job(j["id"], by="the test")
        assert c.run_record(j["results"][0]["runId"])["results"]["overloaded"] is True
        assert c.jobs[j["id"]].gains == []                          # nothing read for a later step's fit (_gain_so_far)
        assert [r["name"] for r in j["results"]] == ["First"], [r["name"] for r in j["results"]]     # the SNR step couldn't run
        why = c.recipe_runs()[-1]["steps"][1]["why"]
        assert "clipped the analyzer's input: its gain is only a lower bound, so it isn't known" in why, why
    finally:
        c.shutdown()


def test_a_clipped_level_and_distortion_run_s_summary_gives_no_figure_of_the_device_s(tmp_path):
    """gate-b16-n1: the summary of a run whose input clipped ('THD+N −11.4 / −11.4 dB · gain +14.4 dB' for a 20 dB device
    on the +6 dBV range) gave the analyzer's clipped figures as the device's in the run list, the film strip, the log
    and a recipe's step. It says the input clipped and gives none; an unclipped run keeps its figures."""
    from qa403.fake import FakeAnalyzer
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, realtime=False))
    try:
        c.new_project("Clip")
        c.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"range": 6, "level": -6.0, "fft": 8192, "xtalk": "Off"}})
        c.connect()
        confirm(c)
        finish(c, c.run("thd"))
        r = c.results("thd")
        assert r["results"]["overloaded"] is True
        assert r["results"]["summary"] == c.runs()[-1]["summary"] == "The input clipped: no reading of the device's"
        assert [e["text"] for e in c.log() if e.get("run") == r["runId"] and e["kind"] == "run"] == [
            "Level & distortion: The input clipped: no reading of the device's"]
        c.patch_settings({"thd": {"range": 30}})
        confirm(c)
        finish(c, c.run("thd"))
        r = c.results("thd")
        assert r["results"]["overloaded"] is False and r["results"]["summary"].startswith("THD+N ")
    finally:
        c.shutdown()
