"""After a prompt, a run allows the outputs again only as they were before it and only on the hookup it started with
(docs/api.md, withdrawing the confirmation; [design 12.3]): a run whose outputs were off before the prompt (one that
only listens, or a DAC run, whose analyzer outputs stay silent) does not have them allowed by the Continue; a run that
played before the prompt has its hookup checked before it plays again, whatever the page's settings now say it would
play; and the characterisation arms the outputs only under the lock a withdrawal takes, so a withdrawal that has
returned leaves nothing armed.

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
from conftest import char_confirm  # noqa: E402


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Rearm")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    yield c
    c.shutdown()


def _confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


def _waiting(c, jid):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and c.job_info(jid)["state"] != "waiting":
        time.sleep(0.02)
    j = c.job_info(jid)
    assert j["state"] == "waiting", j
    return j


def _ended(c, jid):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and c.job_info(jid)["state"] in ("running", "waiting"):
        time.sleep(0.02)
    return c.job_info(jid)


def test_a_continue_leaves_outputs_that_were_off_before_the_prompt_off(ctl, monkeypatch):
    _confirm(ctl)
    seen = {}

    def acquire(ctx):
        seen["before"] = ctx.qa.armed
        ctx.pause("Play the file, then Continue", {"measurement": "noise", "step": "test"})
        seen["after"] = ctx.qa.armed                # what the capture after the prompt is taken with
        raise E.MeasureError("stopped here by the test")
    monkeypatch.setitem(E.ACQUIRE, "noise", acquire)
    job = ctl.run("noise")
    j = _waiting(ctl, job["id"])
    ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
    _ended(ctl, job["id"])
    assert seen == {"before": False, "after": False}, seen


def test_a_hand_stepped_tone_is_not_played_again_on_a_hookup_that_lapsed_while_it_waited(ctl, monkeypatch):
    ctl.patch_settings({"trend": {"signal": "Tone", "level": -20.0, "freq": 1000.0}})
    _confirm(ctl)
    resumed = threading.Event()
    voiced = []
    fake = ctl.qa.transport
    real_stream = fake.stream

    def stream(out, *a, **kw):
        if resumed.is_set():
            left, right = P.deinterleave_out(out)
            if np.any(left) or np.any(right):
                voiced.append(1)
        return real_stream(out, *a, **kw)
    monkeypatch.setattr(fake, "stream", stream)
    seen = {}

    def acquire(ctx):
        ctx.pause("Set the next one and type it, then Continue.", {"measurement": "trend", "step": "hand"})
        seen["after"] = ctx.qa.armed
        chans = ctx.settings["path"].get("channels", "LR")
        E._record_tone(ctx, 8192, 1000.0, -20.0, chans if chans in ("L", "R", "LR") else "LR", False)
        raise E.MeasureError("stopped here by the test")
    monkeypatch.setitem(E.ACQUIRE, "trend", acquire)
    job = ctl.run("trend")
    j = _waiting(ctl, job["id"])
    # meanwhile the page is switched to Listen and the bench changed: the confirmation lapses
    ctl.patch_settings({"trend": {"signal": "Listen"}, "session": {"device": "Another amplifier"}})
    assert not ctl.hookup_info()["confirmed"]
    resumed.set()
    ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
    j = _ended(ctl, job["id"])
    assert voiced == [] and not seen.get("after"), (voiced, seen)
    assert j["state"] in ("cancelled", "failed") and not ctl.qa.armed


def test_the_characterisation_arms_nothing_after_a_withdrawal_has_returned(ctl, monkeypatch):
    ctl.patch_settings({"session": {"dut": "none"}})
    _confirm(ctl)
    withdrawn, started = threading.Event(), threading.Event()
    armed_after = []
    real_arm = type(ctl.qa).arm

    def arm(qa, *a, **kw):
        if threading.current_thread().name == "qa403-app-job":
            if not started.is_set():
                started.set()
                t = threading.Thread(target=lambda: (ctl.revoke_hookup(), withdrawn.set()), daemon=True)
                t.start()
                t.join(1.0)                         # a worker arming under the withdrawal's lock makes it wait
            armed_after.append(withdrawn.is_set())
        return real_arm(qa, *a, **kw)
    monkeypatch.setattr(type(ctl.qa), "arm", arm)
    job = ctl.characterise(by="test", steps=["loopback"], confirm=char_confirm(ctl))
    j = _waiting(ctl, job["id"])
    ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
    assert withdrawn.wait(30)
    j = _ended(ctl, job["id"])
    assert True not in armed_after, armed_after
    assert j["state"] in ("cancelled", "failed") and not ctl.qa.armed
