"""A withdrawal of the hookup that has returned leaves nothing to play (docs/api.md, withdrawing the confirmation): a
job that has checked its hookup but not yet armed the outputs must not arm them after the withdrawal, at a
measurement's start nor when it goes on after a prompt. Frequency response plays its first block without a stop
asked for before it, so a disarm that came first is all that keeps it silent.

Demo mode only: a Controller over the simulated analyzer, nothing played to the computer's audio devices."""
import threading
import time

import numpy as np
import pytest

import dac.native as N
from app import engine as E
from app.controller import Controller
from app.store import Store
from qa403 import protocol as P

QUICK = {"analyzer": {"settle": 0.1}, "fr": {"len": 65536, "level": -6.0, "range": 6}}


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Withdraw")
    c.patch_settings(QUICK)
    c.connect()
    yield c
    c.shutdown()


def _confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


def _count_voiced(fake, monkeypatch, after):
    voiced = []
    real_stream = fake.stream

    def stream(out, *a, **kw):
        if after.is_set():
            left, right = P.deinterleave_out(out)
            if np.any(left) or np.any(right):
                voiced.append(1)
        return real_stream(out, *a, **kw)
    monkeypatch.setattr(fake, "stream", stream)
    return voiced


def _withdraw_elsewhere(c, withdrawn, started):
    """The person withdraws the hookup from another thread (the server's); `withdrawn` is set once it has returned. Waits
    up to a second for it: a job holding the lock over its check and its arming makes it wait for both."""
    def go():
        c.revoke_hookup()
        withdrawn.set()
    started.set()
    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(1.0)


def _ended(c, jid):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and c.job_info(jid)["state"] in ("running", "waiting"):
        time.sleep(0.02)
    return c.job_info(jid)


def test_a_withdrawal_after_the_check_and_before_the_arming_plays_nothing(ctl, monkeypatch):
    _confirm(ctl)
    withdrawn, started = threading.Event(), threading.Event()
    voiced = _count_voiced(ctl.qa.transport, monkeypatch, withdrawn)
    real_bench = E.set_bench

    def bench(qa, s):
        # the job has checked its hookup under the lock; the person withdraws it before the outputs are armed
        if threading.current_thread().name == "qa403-app-job" and not started.is_set():
            _withdraw_elsewhere(ctl, withdrawn, started)
        return real_bench(qa, s)
    monkeypatch.setattr(E, "set_bench", bench)
    job = ctl.run("fr")
    assert withdrawn.wait(30)
    j = _ended(ctl, job["id"])
    assert voiced == [], "a block played after the withdrawal had returned"
    assert j["state"] in ("cancelled", "failed") and not ctl.qa.armed


def test_a_withdrawal_as_a_job_goes_on_after_a_prompt_plays_nothing(ctl, monkeypatch):
    _confirm(ctl)
    withdrawn, started = threading.Event(), threading.Event()
    voiced = _count_voiced(ctl.qa.transport, monkeypatch, withdrawn)
    real_acquire = E.ACQUIRE["fr"]

    def acquire(ctx):
        ctx.pause("Change something at the bench", {"measurement": "fr", "step": "test"})
        withdrawn.wait(5)                          # the measurement goes on once the withdrawal has returned
        return real_acquire(ctx)
    monkeypatch.setitem(E.ACQUIRE, "fr", acquire)
    real_arm = type(ctl.qa).arm
    resumed = threading.Event()

    def arm(qa, *a, **kw):
        # the job's check after the prompt has passed; the withdrawal comes before it arms again
        if resumed.is_set() and not started.is_set() and threading.current_thread().name == "qa403-app-job":
            _withdraw_elsewhere(ctl, withdrawn, started)
        return real_arm(qa, *a, **kw)
    monkeypatch.setattr(type(ctl.qa), "arm", arm)
    job = ctl.run("fr")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and ctl.job_info(job["id"])["state"] != "waiting":
        time.sleep(0.02)
    j = ctl.job_info(job["id"])
    assert j["state"] == "waiting"
    resumed.set()
    ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
    assert withdrawn.wait(30)
    j = _ended(ctl, job["id"])
    assert voiced == [], "a block played after the withdrawal had returned"
    assert j["state"] in ("cancelled", "failed") and not ctl.qa.armed
