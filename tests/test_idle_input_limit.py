"""The tone kept between runs (Idle output: Keep playing) is a stream nothing reads. When one of its blocks reads past
what the analyzer's inputs take, the driver's own check disarms the outputs and the stream fades out (qa.input_over);
in 0.40.0 nothing more happened: no alert, no line in the log, and the hookup stayed "confirmed" although nothing would
play until a confirmation cleared the driver's stop. Since 0.41.0 the person gets what a run's stop gives, by the same
function (Controller._input_limit_hit): the alert, the log line, the hookup withdrawn, the stream ended and the
outputs off as the window shows them; nothing plays until the hookup is confirmed again.

Demo mode only: a Controller over the simulated analyzer; the over-limit block is made by the test (the driver's peak
reading), nothing played to the computer's audio devices."""
import time

import pytest

import qa403.analyzer as QAM
from app.controller import ApiError, Controller
from app.store import Store


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path, config_dir=tmp_path), demo=True, fake_realtime=False)
    c.new_project("Idle limit")
    c.patch_settings({"analyzer": {"settle": 0.1, "idle": "Keep playing"}, "thd": {"fft": 8192, "avg": 1, "level": -20.0}})
    c.connect()
    yield c
    c.outputs_off()
    c.shutdown()


def confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")


def trip_next_block(monkeypatch):
    """From now on the driver reads 70 V peak on IN L, once: the next block of whatever plays."""
    real = QAM.input_peaks
    done = []

    def peaks(*a, **kw):
        out = real(*a, **kw)
        if not done:
            done.append(1)
            return ((70.0, False), out[1])
        return out
    monkeypatch.setattr(QAM, "input_peaks", peaks)
    return done


def until(cond, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_a_tone_between_runs_past_the_inputs_limit_is_said_and_withdraws_the_hookup(ctl, monkeypatch):
    confirm(ctl)
    j = ctl.wait_job(ctl.run("thd")["id"], 120)
    assert j["state"] == "done", j
    assert ctl.idle is not None and ctl.idle.running and ctl.qa.armed
    done = trip_next_block(monkeypatch)
    assert until(lambda: "inputLimit" in ctl.alerts), (done, ctl.alerts, ctl.qa.input_over)
    assert done
    a = ctl.alerts["inputLimit"]
    assert a["where"].startswith("The tone between runs: ") and "70" in a["where"], a
    assert ctl.hookup is None and not ctl.hookup_info()["confirmed"]
    assert any(e["kind"] == "hookup" and e["text"].startswith("Hookup withdrawn: ") and "70" in e["text"] for e in ctl.log()), ctl.log()[-5:]
    assert ctl.idle is None and not ctl.qa.armed and ctl.status()["outputOn"] is None
    st = ctl.state()
    assert "inputLimit" in st["alerts"]
    # nothing plays until the hookup is confirmed again
    with pytest.raises(ApiError) as e:
        ctl.run("thd")
    assert e.value.code == "hookup_not_confirmed"
    confirm(ctl)
    assert ctl.qa.input_over is None
    j = ctl.wait_job(ctl.run("thd")["id"], 120)
    assert j["state"] == "done", j
    assert ctl.idle is not None and ctl.idle.running and ctl.qa.armed


def test_a_tone_between_runs_stopped_before_its_watch_said_the_trip_is_still_said(ctl, monkeypatch):
    """The tone stopped (Outputs off, a change to its page, a run starting) after its block tripped but before the
    watch looked: said all the same, as the stream is stopped."""
    confirm(ctl)
    assert ctl.wait_job(ctl.run("thd")["id"], 120)["state"] == "done"
    assert ctl.idle is not None
    monkeypatch.setattr(Controller, "IDLE_WATCH_S", 3600.0, raising=False)        # the watch never looks again on its own
    time.sleep(0.2)                                                # (it is waiting now)
    trip_next_block(monkeypatch)
    assert until(lambda: ctl.qa.input_over is not None)
    assert "inputLimit" not in ctl.alerts
    ctl.patch_settings({"thd": {"freq": 100.0}})                   # the tone's page changed: the tone stops
    assert ctl.idle is None
    assert "inputLimit" in ctl.alerts and ctl.alerts["inputLimit"]["where"].startswith("The tone between runs: ")
    assert ctl.hookup is None
