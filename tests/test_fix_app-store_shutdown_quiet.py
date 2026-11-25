"""Once quitting has begun nothing arms or plays: a run ending under Keep playing starts no tone between runs, live
stops at the first moment (a settings change meanwhile restarts nothing), and the analyzer is not let go under a live
reader that outlived its wait (docs/api.md, shutdown; the program's own way).

A demo Controller over the simulated analyzer, with a Store in the test's own temporary folder."""
import threading
import time

from app import engine as E
from app.controller import ApiError, Controller
from app.store import Store
from qa403.fake import FakeAnalyzer

QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "level": -6.0, "range": 6, "xtalk": "Off"},
         "noise": {"fft": 8192, "range": 0}}


def _controller(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}))
    c.new_project("Quitting", {"dut": "device"})
    c.patch_settings(QUICK)
    c.connect()
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 8.0}})
    return c


def _confirm(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")


def _arms_after_closing(c):
    """Every arm and live session the analyzer is asked for once quitting has begun."""
    seen = []
    arm, live = c.qa.arm, c.qa.live

    def armed(*a, **k):
        if getattr(c, "_closing", False):
            seen.append("arm")
        return arm(*a, **k)

    def lived(*a, **k):
        if getattr(c, "_closing", False):
            seen.append("live")
        return live(*a, **k)
    c.qa.arm, c.qa.live = armed, lived
    return seen


def test_a_run_ending_under_keep_playing_as_the_app_quits_starts_no_tone(tmp_path, monkeypatch):
    c = _controller(tmp_path)
    c.patch_settings({"analyzer": {"idle": "Keep playing"}, "thd": {"wave": "Sine"}})
    _confirm(c)
    seen = _arms_after_closing(c)
    real = E.ANALYSE["thd"]
    quitting = []

    def analyse(raw, s):
        # past the run's last look at Stop: the app starts quitting now, and the run goes on to its end
        if threading.current_thread().name == "qa403-app-job" and not quitting:
            t = threading.Thread(target=c.shutdown, daemon=True)
            quitting.append(t)
            t.start()
            end = time.monotonic() + 5
            while not getattr(c, "_closing", False) and time.monotonic() < end:
                time.sleep(0.005)
            time.sleep(0.05)
        return real(raw, s)
    monkeypatch.setitem(E.ANALYSE, "thd", analyse)
    job = c.run("thd")
    c.jobs[job["id"]].thread.join(30)
    quitting[0].join(30)
    assert seen == [], f"armed or played after quitting began: {seen}"
    assert c.idle is None


def test_live_stops_at_the_first_moment_of_quitting(tmp_path):
    c = _controller(tmp_path)
    c.patch_settings({"thd": {"wave": "Sine"}})
    _confirm(c)
    c.live_start("thd")
    assert c.live is not None
    stop = threading.Event()
    with c.lock:
        c._relocking = stop                              # something still ending, that shutdown waits for

    def ending():
        stop.wait(3)
        time.sleep(0.3)
        with c.lock:
            c._relocking = None
    e = threading.Thread(target=ending, daemon=True)
    e.start()
    seen = _arms_after_closing(c)
    t = threading.Thread(target=c.shutdown, daemon=True)
    t.start()
    end = time.monotonic() + 5
    while not stop.is_set() and time.monotonic() < end:
        time.sleep(0.005)
    try:
        c.patch_settings({"thd": {"fft": 16384}})       # live, were it still on, starts again for this
    except ApiError:
        pass
    t.join(30)
    e.join(10)
    assert seen == [], f"armed or played after quitting began: {seen}"


def test_the_analyzer_is_not_let_go_under_a_live_probe_that_outlives_its_wait(tmp_path, monkeypatch):
    c = _controller(tmp_path)
    c.SHUTDOWN_WAIT_S = 0.3
    c.patch_settings({"thd": {"wave": "Sine", "drive": "Output volts", "outV": 0.5}})
    _confirm(c)
    inside, go = threading.Event(), threading.Event()
    real = E.probe_gain

    def probe(*a, **k):                                   # a probe that doesn't look at Stop for a while
        inside.set()
        go.wait(15)
        return real(*a, **k)
    monkeypatch.setattr(E, "probe_gain", probe)
    c.live_start("thd")
    assert inside.wait(10)
    closed = []
    real_close = c._close_qa
    lv = c.live

    def close(*a, **k):
        closed.append(lv.reader is not None and lv.reader.is_alive())
        return real_close(*a, **k)
    c._close_qa = close
    try:
        c.shutdown()
        assert not any(closed), "the analyzer was let go under a live reader still running"
    finally:
        go.set()
        if lv.reader is not None:
            lv.reader.join(20)

