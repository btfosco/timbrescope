"""The controller's shutdown: nothing new starts once it has begun; the job running is stopped and its outputs
silenced at once, a job waiting at a prompt woken to end, the relock measurement stopped; and the analyzer is let go
only once they have ended. A worker still running after the wait keeps what it uses: the analyzer is not closed under
it, and nothing new is started on it (the program's own way).

A demo Controller over the simulated analyzer, with a Store in the test's own temporary folder."""
import threading
import time

import pytest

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
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")
    return c


def _watch_close(c):
    """Each time the analyzer is let go: (the job's worker alive then, the relock still measured then)."""
    seen = []
    real = c._close_qa

    def close(*a, **k):
        job = c.job
        seen.append((bool(job is not None and job.thread is not None and job.thread.is_alive()), c._relocking is not None))
        return real(*a, **k)
    c._close_qa = close
    return seen


def _hold_acquire(monkeypatch, m="thd"):
    """E.ACQUIRE[m] held, armed and playing, until `go` is set (whatever a cancel says): (inside, go)."""
    inside, go = threading.Event(), threading.Event()
    real = E.ACQUIRE[m]

    def acquire(ctx):
        inside.set()
        go.wait(20)
        return real(ctx)
    monkeypatch.setitem(E.ACQUIRE, m, acquire)
    return inside, go


def test_shutdown_silences_a_playing_job_at_once(tmp_path, monkeypatch):
    c = _controller(tmp_path)
    inside, go = _hold_acquire(monkeypatch)
    job = c.run("thd")
    assert inside.wait(10) and c.qa.armed
    t = threading.Thread(target=c.shutdown)
    try:
        t.start()
        end = time.monotonic() + 5
        while not c.jobs[job["id"]].cancel.is_set() and time.monotonic() < end:
            time.sleep(0.01)
        time.sleep(0.05)
        assert not c.qa.armed, "the outputs still armed while the app quits"
    finally:
        go.set()
        t.join(30)


def test_shutdown_wakes_a_job_waiting_at_a_prompt(tmp_path):
    c = _controller(tmp_path)
    rid = c.save_recipe({"name": "Into 4", "session": {"dut": "device"}, "steps": [
        {"meas": "noise", "name": "Noise", "settings": {"noise": {"fft": 8192}}, "limit": False},
        {"meas": "thd", "name": "Into 4", "load": 4.0, "settings": {"thd": {"wave": "Sine", "fft": 8192}}, "limit": False}]})["id"]
    job = c.run_recipe(rid, show=False)
    assert c.wait_job(job["id"], 60)["state"] == "waiting"
    t0 = time.monotonic()
    c.shutdown()
    assert time.monotonic() - t0 < 5
    assert c.jobs[job["id"]].state == "cancelled" and c.jobs[job["id"]].done.is_set()


def test_the_analyzer_is_not_let_go_under_a_worker_that_outlives_the_wait(tmp_path, monkeypatch):
    c = _controller(tmp_path)
    seen = _watch_close(c)
    c.SHUTDOWN_WAIT_S = 0.3
    inside, go = _hold_acquire(monkeypatch)
    job = c.run("thd")
    assert inside.wait(10)
    try:
        c.shutdown()
        assert all(not alive for alive, _ in seen), seen
    finally:
        go.set()
        c.jobs[job["id"]].thread.join(30)
    assert c.jobs[job["id"]].state in ("cancelled", "done", "failed")
    with pytest.raises(ApiError):                       # quitting: nothing new starts on the analyzer left open
        c.run("thd")
    assert not c.qa or not c.qa.armed


def test_the_relock_is_stopped_and_awaited_before_the_analyzer_is_let_go(tmp_path):
    c = _controller(tmp_path)
    seen = _watch_close(c)
    stop = threading.Event()
    with c.lock:
        c._relocking = stop                              # the relock measured, as measure_relock holds it

    def relock():                                        # its loop: ends once stopped, and lets the analyzer go after
        stop.wait(3)
        time.sleep(0.2)
        with c.lock:
            c._relocking = None
    t = threading.Thread(target=relock)
    t.start()
    c.shutdown()
    t.join(10)
    assert stop.is_set()
    assert seen and not any(relocking for _, relocking in seen), seen
