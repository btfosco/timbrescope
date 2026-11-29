"""The outputs are armed only while something is allowed to play (docs/api.md): the characterisation's shorted-input
noise and its polarity check play nothing, so their records are taken with the outputs disarmed, the Continue before
them allowing nothing, even with the project's ceiling raised; the loopback step's tones are still armed to the
ceiling [design 7.6].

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
    c.new_project("Silent")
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


def _through(ctl, steps, monkeypatch):
    """Run the characterisation's steps, Continuing every prompt (yes to the polarity check): each record taken on
    the job's thread, with its step and whether the outputs were armed."""
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    seen, step = [], {"at": None}
    cls = type(ctl.qa)
    real_record = cls.record

    def record(qa, *a, **kw):
        if threading.current_thread().name == "qa403-app-job":
            seen.append((step["at"], bool(qa.armed), qa.ceiling_dbv))
        return real_record(qa, *a, **kw)
    monkeypatch.setattr(cls, "record", record)
    job = ctl.characterise(by="test at the bench", steps=steps, level=16.5,
                           confirm=char_confirm(ctl, 16.5))
    while True:
        j = _wait(ctl, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            return j, seen
        step["at"] = j["prompt"].get("step")
        ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"],
                         choice="check" if step["at"] == "polarity" else None)
        _wait(ctl, job["id"], ("running", "done", "failed", "cancelled"))


def test_the_shorted_and_polarity_steps_are_read_with_the_outputs_disarmed(ctl, monkeypatch):
    j, seen = _through(ctl, ["shorted", "polarity"], monkeypatch)
    assert j["state"] == "done", j
    assert {s for s, _, _ in seen} >= {"shorted", "polarity:L", "polarity:R"}, seen
    armed = [(s, c) for s, a, c in seen if a]
    assert armed == [], f"records taken with the outputs armed during silent steps: {armed[:5]}"
    assert not ctl.qa.armed


def test_the_loopback_step_is_still_armed_to_the_ceiling(ctl, monkeypatch):
    j, seen = _through(ctl, ["loopback"], monkeypatch)
    assert j["state"] == "done", j
    assert seen and all(a and c == pytest.approx(16.5) for s, a, c in seen if s == "loopback"), seen[:5]
    assert not ctl.qa.armed
