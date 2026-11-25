"""A job, a Repeat or a recipe, is said to have ended only once what its ending does is done: the outputs disarmed,
the hookup withdrawn where it stopped for the bench to be changed, its recipe run kept, the driver set as the page
says. Until then nothing else may take the analyzer (a new run, Live) or change the project: docs/api.md, a
confirmation lapses when the bench changes, and an old job's disarm never reaches a new one (the program's own way).

Each test holds the ending job's worker in its last disarm, after the measurement failed, and tries what must wait.
A demo Controller over the simulated analyzer, with a Store in the test's own temporary folder."""
import threading

import pytest

from app import engine as E
from app.controller import ApiError, Controller
from app.store import Store
from qa403.fake import FakeAnalyzer

QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "level": -6.0, "range": 6, "xtalk": "Off"},
         "noise": {"fft": 8192, "range": 0}, "fr": {"len": 65536, "level": -6.0, "range": 6}}


def _controller(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}))
    c.new_project("Endings", {"dut": "device"})
    c.patch_settings(QUICK)
    c.connect()
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 8.0}})
    return c


def _confirm(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")


class _Gap:
    """The failing measurement (E.ACQUIRE[m] raising once `calls_before` calls have gone through), and at every disarm
    the worker makes after it, before the disarm goes through, tries(c): what it returns is kept (until something is
    allowed: a new job's disarms are not the old one's)."""

    def __init__(self, c, monkeypatch, m, tries, calls_before=0):
        self.c, self.tries, self.seen = c, tries, []
        self.failed = threading.Event()
        self.seen_new = self.trying = False
        real = E.ACQUIRE[m]
        n = {"calls": 0}

        def acquire(ctx):
            n["calls"] += 1
            if n["calls"] > calls_before:
                self.failed.set()
                raise RuntimeError("the measurement broke")
            return real(ctx)
        monkeypatch.setitem(E.ACQUIRE, m, acquire)
        disarm = c.qa.disarm

        def held_disarm(*a, **k):
            if (self.failed.is_set() and threading.current_thread().name == "qa403-app-job" and not self.seen_new
                    and not self.trying):
                self.trying = True                     # (a disarm of what it tries is not held again)
                try:
                    got = self.tries(c)
                finally:
                    self.trying = False
                self.seen.append(got)
                self.seen_new = "allowed" in (got if isinstance(got, tuple) else (got,))   # a new job: no more held
            return disarm(*a, **k)
        c.qa.disarm = held_disarm


def _refused(fn):
    try:
        fn()
    except ApiError as e:
        return e.code
    return "allowed"


def test_a_failed_run_takes_nothing_new_until_its_ending_is_done(tmp_path, monkeypatch):
    c = _controller(tmp_path)
    try:
        _confirm(c)
        gap = _Gap(c, monkeypatch, "thd", lambda c: _refused(lambda: c.run("thd")))
        job = c.run("thd")
        j = c.wait_job(job["id"], 60)
        assert j["state"] == "failed", j
        assert gap.seen and set(gap.seen) == {"busy"}, gap.seen
    finally:
        c.shutdown()


def test_a_failed_repeat_takes_nothing_new_until_its_ending_is_done(tmp_path, monkeypatch):
    c = _controller(tmp_path)
    try:
        _confirm(c)
        gap = _Gap(c, monkeypatch, "fr", lambda c: _refused(lambda: c.run("thd")), calls_before=1)
        job = c.repeat("fr")
        j = c.wait_job(job["id"], 60)
        assert j["state"] == "failed", j
        assert gap.seen and set(gap.seen) == {"busy"}, gap.seen
    finally:
        c.shutdown()


def test_a_recipe_that_stopped_for_the_bench_lets_nothing_play_or_switch_before_its_hookup_is_withdrawn(tmp_path, monkeypatch):
    c = _controller(tmp_path)
    try:
        rid = c.save_recipe({"name": "Into 4, broken", "session": {"dut": "device"}, "steps": [
            {"meas": "noise", "name": "Noise", "settings": {"noise": {"fft": 8192}}, "limit": False},
            {"meas": "thd", "name": "Into 4", "load": 4.0, "settings": {"thd": {"wave": "Sine", "fft": 8192}}, "limit": False}]})["id"]
        _confirm(c)

        def tries(c):
            return (_refused(lambda: (c.live_start("thd"), c.live_stop())),
                    _refused(lambda: c.new_project("Another")))
        gap = _Gap(c, monkeypatch, "thd", tries)
        job = c.run_recipe(rid, show=False)
        for _ in range(10):
            j = c.wait_job(job["id"], 60)
            if j["state"] != "waiting":
                break
            c.continue_job(job["id"], by="the test")
        assert j["state"] == "failed", j
        assert gap.seen and set(gap.seen) == {("busy", "busy")}, gap.seen
        assert not c.hookup_info()["confirmed"]          # withdrawn as it ended: the bench was changed
        assert c.session.name == "Endings"
    finally:
        c.shutdown()
