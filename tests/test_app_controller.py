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
    assert ctl.hookup_info()["confirmed"]                              # the confirmed hookup again
    finish(ctl, ctl.run("noise"))                                      # no tone: no hookup needed either way


def test_a_run_its_results_and_both_kinds_of_change(ctl):
    confirm(ctl)
    j = finish(ctl, ctl.run("thd"))
    rid = j["runIds"][0]
    r = ctl.results("thd")
    assert r["runId"] == rid and r["results"]["channels"]["L"]["fundamental"] == pytest.approx(-6.0, abs=0.02)
    assert r["verdict"]["metric"] == "THD+N" and r["changes"] == {"run": [], "applied": []}
    assert not ctl.status()["armed"]                                    # disarmed after the run
    out = ctl.patch_settings({"thd": {"win": "Flat top", "fft": 8192}})
    ch = out["changes"]["thd"]
    assert [c["key"] for c in ch["applied"]] == ["win"] and [c["key"] for c in ch["run"]] == ["fft"]
    assert ctl.results("thd")["results"]["window"] == "Flat top"        # worked out again from the recording
    ctl.revert("thd", "applied")
    assert ctl.settings["thd"]["win"] == "Hann" and ctl.results("thd")["results"]["window"] == "Hann"
    ctl.revert("thd", "run")
    assert ctl.settings["thd"]["fft"] == 16384 and ctl.all_changes()["thd"] == {"run": [], "applied": []}
    with pytest.raises(ApiError) as e:
        ctl.patch_settings({"thd": {"level": 3}})
    assert e.value.code == "invalid_setting"


def test_a_sequence_with_verdicts(ctl):
    confirm(ctl)
    j = finish(ctl, ctl.run_sequence(["thd", "noise", "fr"]))
    assert [r["measurement"] for r in j["results"]] == ["thd", "noise", "fr"]
    assert all(r["verdict"] is not None for r in j["results"]) and len(ctl.runs()) == 3
    ctl.patch_settings({"limits": {"thd": -200}})
    assert ctl.results("thd")["verdict"]["pass"] is False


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
    assert ctl.status()["armed"] and ctl.state()["analyzer"]["outputOn"].startswith("live")
    ctl.patch_settings({"thd": {"level": -12.0}})                       # a live change: the generator follows
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        got = ctl.live_latest(got["live"]["seq"]) or got
        if got["tone"]["dbv"] == -12.0:
            break
        time.sleep(0.02)
    assert got["channels"]["L"]["fundamental"] == pytest.approx(-12.0, abs=0.05)
    assert ctl.all_changes()["thd"] == {"run": [], "applied": []}       # live applies every change at once
    kept = ctl.live_keep()
    assert kept["id"].startswith("r") and ctl.results("thd")["runId"] == kept["id"]
    ctl.patch_settings({"path": {"chan": "Left"}})                      # a new hookup: live stops
    assert ctl.live is None and not ctl.status()["armed"] and "Live stopped" in ctl.error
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
        ctl.confirm_hookup([True] * 5, by="test")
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
        ctl.confirm_hookup([True] * 5, by="test")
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
        ctl.confirm_hookup([True] * 5, by="test")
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
        ctl.confirm_hookup([True] * 5, by="test")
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


def test_a_clipped_run_raises_a_sticky_warning_until_cleared(tmp_path):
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
    finish(ctl, ctl.run("thd"))
    assert ctl.state()["alerts"]["clipped"]["count"] == 2                   # counted, not repeated in the log
    assert sum(e["kind"] == "alert" for e in ctl.log()) == 1
    ctl.patch_settings({"thd": {"range": "Auto"}})
    finish(ctl, ctl.run("thd"))
    assert ctl.state()["alerts"]["clipped"]["count"] == 2                   # a clean run doesn't clear it: it's sticky
    with pytest.raises(ApiError):
        ctl.clear_alerts("wrong")
    assert ctl.clear_alerts("clipped") == {} and ctl.state()["alerts"] == {}
    ctl.patch_settings({"thd": {"range": 6}})
    ctl.live_start("thd")                                                    # live blocks raise it too
    t0 = time.time()
    while "clipped" not in ctl.state()["alerts"] and time.time() - t0 < 20:
        time.sleep(0.05)
    ctl.live_stop()
    assert "live Level & distortion" in ctl.state()["alerts"]["clipped"]["where"]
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
    assert p.endswith(".qa403setup.json") and json.loads(open(p).read())["settings"]["session"]["load"] == 8.0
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
        assert progress == [{"name": "Series check", "stepName": "Output impedance", "round": 1, "rounds": 2, "level": "1 W"}]
        assert c._demo_stage.load_ohm == 8.0 and not c.hookup_info()["confirmed"]
        assert [(r["pass"], r["step"]) for r in j["results"]] == [(0, 0), (0, 1), (0, 3), (1, 1), (1, 2)]
        assert [r["load"] for r in j["results"]] == [8.0, 8.0, 8.0, 8.0, 8.0]
        runs = c.recipe_runs()[-2:]
        assert [s["state"] for s in runs[0]["steps"]] == ["done", "done", "once", "done"] and runs[0]["steps"][2]["round"] == 1
        assert [s["state"] for s in runs[1]["steps"]] == ["once", "done", "done", "once"]
        assert runs[1]["steps"][0]["round"] == 0 and runs[1]["steps"][3]["round"] == 0
        assert [r["state"] for r in runs] == ["done", "done"] and all(r["series"]["of"] == 2 for r in runs)
        assert j["recipe"]["note"] == "2 V was left out: on this project it comes to the same level as 0.5 W."
        start = next(e["text"] for e in c.log() if e.get("job") == j["id"] and e["text"].startswith("Recipe started"))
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
        # the first round (4 W) fails its limit and stops: Noise, planned there, runs in the second (0.5 W)
        j, runs = _stop_series(c, "Stop first", [4.0, 0.5], thd_limit=-55)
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
                                   "and the recipe says to stop there.")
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


def test_an_input_level_within_a_tenth_of_a_db_above_the_ceiling_plays_at_it(tmp_path):
    """Decision W-07: a level the generator plays straight into the device, 1.005 V (+0.04 dBV), is taken as at the 0 dBV
    ceiling and plays there (before, the settings' check refused it and the step couldn't run); 1.02 V (+0.17 dBV) is
    still refused, kept as couldn't run."""
    c = _amp_series(tmp_path)
    try:
        levels = {"level": {"label": "Input level", "side": "input", "default": "a", "choices": [
            {"id": "a", "label": "1.005 V", "short": "1.005 V", "volts": 1.005}, {"id": "b", "label": "1.02 V", "short": "1.02 V", "volts": 1.02}]}}
        rid = c.save_recipe({"name": "Input ceiling", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Distortion at {level} in", "settings": {"thd": {"drive": "Generator", "level": {"level": "dBV"},
                                                                                       "fft": 8192, "range": "Auto", "xtalk": "Off"}}}]},
                            None, "replace")["id"]
        confirm(c)
        j, _, _ = _through_series(c, c.run_recipe(rid, show=False, levels={"level": "a"}, every=False))
        kept = [r for r in c.recipe_runs() if r["job"] == j["id"]][-1]
        assert kept["steps"][0]["state"] == "done" and j["state"] == "done", kept
        assert c.run_record(j["runIds"][0])["settings"]["thd"]["level"] == 0.0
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
    ctl.patch_settings({"thd": {"fft": 8192}, "noise": {"fft": 8192}, "limits": {"thd": -100.0, "noise": -200.0}})
    a = finish(ctl, ctl.run("thd"))["runIds"][0]
    b = finish(ctl, ctl.run("thd"))["runIds"][0]
    c = finish(ctl, ctl.run("noise"))["runIds"][0]
    pages = lambda p: len(__import__("re").findall(rb"/Type /Page[^s]", Path(p).read_bytes()))  # noqa: E731
    plain = RP.make_report(ctl, "pdf", scope="all", sections={"grades": False})
    assert plain["pages"] == pages(plain["files"][0]) >= 4 and plain["views"][a] == ["spectrum"]      # the summary and a page per run (and readings that ran over)
    full = RP.make_report(ctl, "pdf", scope="all", views="all", sections={"contents": True, "harmonics": True, "combined": True})
    # thd: 8 views (1 + 7 more on 4 pages) and a harmonics page; noise: 6 views (1 + 5 more on 3 pages); thd's two runs
    # together, and side by side
    assert full["views"][a] == ["spectrum", "bands", "waveform", "residual", "xy", "transfer", "envelope", "spectrogram"] and full["views"][c][0] == "spectrum" and len(full["views"][c]) == 6
    assert full["pages"] == pages(full["files"][0]) == plain["pages"] + 1 + 2 * (4 + 1) + 3 + 2    # contents; more views, harmonics; together, side by side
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
    assert (fmt, chans, rate, bits) == (3, 2, 48000, 32) and len(wav) == 44 + info["frames"] * 8
    x = np.frombuffer(wav[44:], "<f4").reshape(-1, 2)
    assert float(np.sqrt(np.mean(x[:, 0].astype(float) ** 2))) == pytest.approx(10 ** (-6 / 20), rel=0.01)     # volts: 1.0 is 1 V
    assert info["peakV"] == pytest.approx(float(np.abs(x).max()), rel=1e-4) and info["fullScaleV"] == 1.0
    assert {"main", "n", "d"} <= set(info["parts"])                    # the noise passes it kept as well
    quiet, qi = ctl.run_audio(rid, "n")
    assert qi["part"] == "n" and float(np.abs(np.frombuffer(quiet[44:], "<f4")).max()) < 0.01
    loud, li = ctl.run_audio(rid, normalise=True)
    assert float(np.abs(np.frombuffer(loud[44:], "<f4")).max()) == pytest.approx(1.0, rel=1e-5) and li["fullScaleV"] == pytest.approx(info["peakV"], rel=1e-4)
    out = ctl.export_run_audio(rid)
    assert Path(out["path"]).parent.name == "recordings" and Path(out["path"]).name == f"{rid}_thd.wav" and Path(out["path"]).read_bytes() == wav
    assert ctl.export_run_audio(rid, str(Path(out["path"]).parent / "mine"), part="n")["path"].endswith("mine.wav")
    for bad in (lambda: ctl.run_audio(rid, "nope"), lambda: ctl.run_audio("r9999")):
        with pytest.raises(ApiError):
            bad()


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


def test_384_khz_capture_is_greyed_out_until_it_is_confirmed_for_the_analyzer(ctl, tmp_path):
    assert ST.CAPTURE_384_AVAILABLE is False and ctl.state()["capture384Available"] is False
    for patch in ({"analyzer": {"capture384": "On"}}, {"analyzer": {"rate": 384000}}, {"analyzer": {"capture384": "On", "rate": 384000}}):
        with pytest.raises(ApiError) as e:
            ctl.patch_settings(patch)
        assert e.value.code == "not_available" and e.value.status == 409 and "greyed out" in str(e.value)
    a = ctl.get_settings()["analyzer"]
    assert a["capture384"] == "Off" and a["rate"] == 48000 and not ctl.qa.capture_only
    # a project saved with it on (by a build that offered it) comes up with it off, at 192 kHz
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
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False, capture_384=True)     # as it will be once confirmed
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
    assert ctl.outputs_off() == {"job": None, "live": False, "idle": False, "outputOn": ctl.status()["outputOn"]}   # nothing to stop: no harm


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
    ctl.patch_settings({"maxout": {"fft": 8192, "startLevel": -20.0, "top": -10.0}, "fr": {"len": 65536, "level": -6.0}, "limits": {"fr": 0.5}})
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
