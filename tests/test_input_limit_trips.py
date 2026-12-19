"""No block past the analyzer's inputs' limit is lost or erased (0.41.0): whatever ends what played it (live mode stopped,
restarted by a setting, the output light, a run starting, a connect, the stream failing, the probe cancelled; the
analyzer let go; a confirmation given before the trip was said; the 384 kHz check with a DAC; a DAC run whose feed
can't be put back; the tone kept between runs), the person gets the alert, the log line and the hookup withdrawn,
once, and nothing plays until the hookup is confirmed anew.

The trip is made at the worst moment by the test: the driver's latch (qa._inputs_read, as a block past the limit sets
it) set while the controller's lock is held, so the reader that would say it can't, and the stop comes first.

Demo mode only: a Controller over the simulated analyzer, unpaced; nothing reaches the computer's audio devices."""
import threading
import time

import pytest

import dac.native as N
from app.controller import ApiError, Controller
from app.store import Store

OVER = ((70.0, False), (0.0, False))            # what input_peaks gives for a block that read 70 V peak on IN L


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "p", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("Trips")
    c.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "avg": 1, "level": -20.0}})
    c.connect()
    yield c
    c.outputs_off()
    c.shutdown()


def confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")


def until(cond, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def said_once(c, where):
    """The alert (its place), one log line of the hookup withdrawn, the confirmation gone, and nothing plays until the
    hookup is confirmed again."""
    a = c.alerts.get("inputLimit")
    assert a and a["count"] == 1 and a["where"].startswith(where) and "70" in a["where"], (a, c.alerts)
    lines = [e for e in c.log() if e["kind"] == "hookup" and e["text"].startswith("Hookup withdrawn: IN L read 70")]
    assert len(lines) == 1, [e["text"] for e in c.log()[-8:]]
    assert c.hookup is None and not c.hookup_info()["confirmed"]
    with pytest.raises(ApiError) as e:
        c.run("thd")
    assert e.value.code == "hookup_not_confirmed"
    with pytest.raises(ApiError):
        c.live_start("thd")


def live_tone(c):
    confirm(c)
    c.live_start("thd")
    assert until(lambda: c.live is not None and c.live.session is not None and c.live.session.running and c.qa.armed)


def trip_then(c, stop):
    """The latch set, then `stop` (a teardown), both under the controller's lock: the reader can't say it first."""
    with c.lock:
        c.qa._inputs_read(OVER)
        stop()


@pytest.mark.parametrize("how", ["stop", "outputs off", "setting", "connect"])
def test_live_stopped_just_as_it_trips_says_it(ctl, how):
    live_tone(ctl)
    stops = {"stop": ctl.live_stop, "outputs off": ctl.outputs_off,
             "setting": lambda: ctl.patch_settings({"thd": {"fft": 16384}}),      # live restarts for a new FFT size
             "connect": lambda: ctl.connect(demo=True)}
    trip_then(ctl, stops[how])
    said_once(ctl, "Level & distortion in continuous mode" if how != "connect" else "Level & distortion in continuous mode")
    confirm(ctl)
    assert ctl.qa.input_over is None


def test_a_run_started_just_as_live_trips_says_it_and_plays_nothing(ctl):
    """(Waited for outside the lock the job needs: under it, a job still running looked like one that didn't finish.)"""
    live_tone(ctl)
    fake, voiced = ctl.qa.transport, []
    real = fake._process
    got = {}
    with ctl.lock:
        ctl.qa._inputs_read(OVER)
        try:
            got["job"] = ctl.run("thd")
        except ApiError as e:
            got["refused"] = e.code
        voiced.clear()
        fake._process = lambda out, *a, **kw: (voiced.append(1) if out.count(0) != len(out) else None, real(out, *a, **kw))[1]
    try:
        if "job" in got:
            j = ctl.wait_job(got["job"]["id"], 60)
            assert j["state"] in ("failed", "cancelled"), j
        else:
            assert got["refused"] == "hookup_not_confirmed"
        assert voiced == []                                  # nothing played after the trip
    finally:
        fake._process = real
    said_once(ctl, "Level & distortion in continuous mode")


def test_a_trip_latched_while_a_confirmation_is_given_is_said_and_not_erased(ctl, monkeypatch):
    """The driver latches without the controller's lock: one latched between the confirmation's first look and its
    recording is not cleared by it: said, and the confirmation not recorded (409)."""
    confirm(ctl)
    real = Controller._dac_source_now

    def latching(self, s):
        self.qa._inputs_read(OVER)
        return real(self, s)
    monkeypatch.setattr(Controller, "_dac_source_now", latching)
    with pytest.raises(ApiError) as e:
        confirm(ctl)
    monkeypatch.setattr(Controller, "_dac_source_now", real)
    assert e.value.code == "input_limit"
    said_once(ctl, "The analyzer")
    confirm(ctl)
    assert ctl.hookup is not None and ctl.qa.input_over is None


def test_live_torn_down_by_a_failing_stop_still_says_the_trip_and_silences(ctl):
    live_tone(ctl)
    s = ctl.live.session
    real = s.stop

    def failing(*a, **kw):
        real(*a, **kw)
        raise RuntimeError("the stream's stop failed")
    s.stop = failing
    trip_then(ctl, ctl.live_stop)
    assert not ctl.qa.armed
    said_once(ctl, "Level & distortion in continuous mode")


def test_an_old_told_trip_is_not_said_again_by_listening_live(ctl):
    """A trip told before live listened (it plays nothing, so it may start with the driver's stop still set): its
    restart, its stop and its errors neither say it again nor take its words for live's own."""
    confirm(ctl)
    with ctl.lock:
        ctl.qa._inputs_read(OVER)
        ctl._input_limit_hit(ctl.qa, "The analyzer")
    ctl.patch_settings({"thd": {"wave": "Off: listen only"}})
    ctl.live_start("thd")
    assert until(lambda: ctl.live is not None and ctl.live.session is not None and ctl.live.session.running)
    ctl.patch_settings({"thd": {"fft": 16384}})                    # restarts live
    assert until(lambda: ctl.live.session is not None and ctl.live.session.running)
    assert ctl.live.error is None and ctl.live.public()["running"]
    ctl.live_stop()
    assert ctl.alerts["inputLimit"]["count"] == 1
    assert (ctl.frozen is None or ctl.frozen["why"] == "Stopped")


def test_a_live_reader_that_can_t_start_leaves_no_stream_and_is_refused(ctl, monkeypatch):
    import app.controller as C
    real = C.threading.Thread

    class NoReader(real):
        def start(self):
            if self.name == "qa403-app-live":
                raise RuntimeError("can't start a thread")
            return super().start()
    confirm(ctl)
    monkeypatch.setattr(C.threading, "Thread", NoReader)
    with pytest.raises(ApiError) as e:
        ctl.live_start("thd")
    monkeypatch.setattr(C.threading, "Thread", real)
    assert e.value.code == "live_failed" and ctl.live is None and not ctl.qa.armed


def test_live_started_over_a_tone_that_tripped_is_refused_properly(ctl):
    """Stopping what played before live starts says a trip it read: the hookup withdrawn, live refused with words
    (409), not a failure of the program."""
    idle_on(ctl)
    with ctl.lock:
        ctl.qa._inputs_read(OVER)
        with pytest.raises(ApiError) as e:
            ctl.live_start("thd")
    assert e.value.code == "hookup_not_confirmed" and e.value.status == 409
    said_once(ctl, "The tone between runs")


def test_live_s_stream_failing_as_it_trips_says_it(ctl):
    live_tone(ctl)
    session, qa = ctl.live.session, ctl.qa

    def failing(*a, **kw):
        qa._inputs_read(OVER)
        raise RuntimeError("the stream failed")
    session.next_block = failing
    assert until(lambda: "inputLimit" in ctl.alerts)
    said_once(ctl, "Level & distortion in continuous mode")


def test_live_s_probe_cancelled_as_it_trips_says_it(ctl):
    ctl.patch_settings({"thd": {"drive": "Output volts", "outV": 0.5}})
    confirm(ctl)
    ctl.live_start("thd")
    assert until(lambda: ctl.live is not None and ctl.live.probing)
    trip_then(ctl, ctl.live_stop)
    said_once(ctl, "Level & distortion in continuous mode")


def test_the_analyzer_let_go_with_a_trip_not_yet_said_says_it(ctl):
    """A reconnect makes a new driver, which starts clear: the old one's trip is said first, and the hookup goes."""
    confirm(ctl)
    trip_then(ctl, lambda: ctl.connect(demo=True))
    assert ctl.qa.input_over is None
    said_once(ctl, "The analyzer")


def test_a_confirmation_given_before_a_trip_was_said_is_not_recorded(ctl):
    confirm(ctl)
    with ctl.lock:
        ctl.qa._inputs_read(OVER)
        with pytest.raises(ApiError) as e:
            confirm(ctl)
    assert e.value.code == "input_limit" and "confirm the hookup again" in e.value.message
    said_once(ctl, "The analyzer")
    confirm(ctl)                                              # given again, after it was said: recorded
    assert ctl.hookup is not None and ctl.qa.input_over is None


def test_a_confirmation_over_the_tone_between_runs_tripping_stops_it_and_says_it(ctl):
    ctl.patch_settings({"analyzer": {"idle": "Keep playing"}})
    confirm(ctl)
    assert ctl.wait_job(ctl.run("thd")["id"], 120)["state"] == "done"
    assert ctl.idle is not None
    with ctl.lock:
        ctl.qa._inputs_read(OVER)
        with pytest.raises(ApiError):
            confirm(ctl)
    assert ctl.idle is None and not ctl.qa.armed and ctl.status()["outputOn"] is None
    said_once(ctl, "The tone between runs")


# -- the watch of the tone between runs ------------------------------------------------------------------------------------

def watches():
    return [t for t in threading.enumerate() if t.name == "qa403-app-idle-watch" and t.is_alive()]


def idle_on(c):
    c.patch_settings({"analyzer": {"idle": "Keep playing"}})
    confirm(c)
    assert c.wait_job(c.run("thd")["id"], 120)["state"] == "done"
    assert c.idle is not None and c.idle.running


def test_the_watch_is_woken_when_the_tone_stops_and_ends(ctl, monkeypatch):
    monkeypatch.setattr(Controller, "IDLE_WATCH_S", 3600.0)
    before = set(watches())
    idle_on(ctl)
    assert until(lambda: set(watches()) - before)
    ctl.outputs_off()
    assert until(lambda: not (set(watches()) - before), 5.0)


def test_the_watch_ends_with_its_stream_after_a_last_look(ctl):
    before = set(watches())
    idle_on(ctl)
    s, qa = ctl.idle, ctl.qa
    with ctl.lock:                      # the stream ends on its own (an error, say) with a trip latched as it did
        qa._inputs_read(OVER)
        s.stop()
    assert until(lambda: not (set(watches()) - before), 5.0)
    said_once(ctl, "The tone between runs")


def test_the_watch_ends_with_a_stream_that_ended_without_a_trip(ctl):
    before = set(watches())
    idle_on(ctl)
    ctl.idle.stop()                     # the stream ended on its own (an error, say), the tone still the controller's
    assert until(lambda: not (set(watches()) - before), 5.0)
    assert "inputLimit" not in ctl.alerts and ctl.hookup is not None


def test_a_watch_that_can_t_start_leaves_no_tone_playing(ctl, monkeypatch):
    import app.controller as C
    real = C.threading.Thread

    class NoWatch(real):
        def start(self):
            if self.name == "qa403-app-idle-watch":
                ctl.qa._inputs_read(OVER)          # (and the tone's first block had tripped)
                raise RuntimeError("can't start a thread")
            return super().start()
    monkeypatch.setattr(C.threading, "Thread", NoWatch)
    ctl.patch_settings({"analyzer": {"idle": "Keep playing"}})
    confirm(ctl)
    assert ctl.wait_job(ctl.run("thd")["id"], 120)["state"] == "done"
    assert ctl.idle is None and not ctl.qa.armed and ctl.status()["outputOn"] is None
    said_once(ctl, "The tone between runs")
