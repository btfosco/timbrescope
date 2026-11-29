"""The outputs are armed only while something is allowed to play (docs/api.md): a characterisation made of silent
steps only (the shorted inputs, the polarity check) never arms the analyzer's outputs, not even once at its start,
before the first prompt; one with a tone step arms them only after that step's prompt [design 7.6].

Demo mode only: a Controller over the simulated analyzer; nothing played to the computer's audio devices."""
import threading
import time

import pytest

import dac.native as N
from app.controller import Controller
from app.store import Store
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
    c.new_project("Silent start")
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none", "ceiling": 16.5}})
    c.connect()
    yield c
    c.shutdown()


def _wait(c, jid, states, timeout=120.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never reached {states}: {c.job_info(jid)}")


def _arms(ctl, steps, monkeypatch):
    """Run the steps, Continuing every prompt (yes to the polarity check); every arm call made on the job's thread,
    with the prompt last answered (None: before the first prompt)."""
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    arms, step = [], {"at": None}
    cls = type(ctl.qa)
    real_arm = cls.arm

    def arm(qa, *a, **kw):
        if threading.current_thread().name == "qa403-app-job":
            arms.append(step["at"])
        return real_arm(qa, *a, **kw)
    monkeypatch.setattr(cls, "arm", arm)
    job = ctl.characterise(by="test at the bench", steps=steps, level=16.5,
                           confirm=char_confirm(ctl, 16.5))
    while True:
        j = _wait(ctl, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            return j, arms
        step["at"] = j["prompt"].get("step")
        ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"],
                         choice="check" if step["at"] == "polarity" else None)
        _wait(ctl, job["id"], ("running", "done", "failed", "cancelled"))


@pytest.mark.parametrize("steps", [["shorted"], ["polarity"], ["shorted", "polarity"]])
def test_a_silent_only_characterisation_never_arms_the_outputs(ctl, monkeypatch, steps):
    j, arms = _arms(ctl, steps, monkeypatch)
    assert j["state"] == "done", j
    assert arms == [], f"the outputs were armed during a characterisation that plays nothing: {arms}"
    assert not ctl.qa.armed


def test_a_tone_step_is_armed_only_after_its_prompt(ctl, monkeypatch):
    j, arms = _arms(ctl, ["shorted", "loopback"], monkeypatch)
    assert j["state"] == "done", j
    assert arms and None not in arms and "shorted" not in arms, arms
    assert "loopback" in arms, arms
    assert not ctl.qa.armed
