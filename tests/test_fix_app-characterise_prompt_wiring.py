"""The characterisation's prompts name the wiring it is made with. The characterisation is kept strictly per wiring
(the hand-over's decision 11), and the program makes it in unbalanced loopback only, whatever wiring the project
names: the controller sets the inputs' wiring to unbalanced and arms the outputs unbalanced for it, and its figures
are kept under unbalanced (a balanced-input characterisation is not built). So the prompts' unbalanced cabling,
OUT+ to IN+ with shorting caps on IN−, is the cabling the figures are labelled with, for a balanced project too.

Demo mode only: a Controller over the simulated analyzer; nothing played to the computer's audio devices."""
import threading
import time

import pytest

import dac.native as N
from app import characterise as CH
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
    c.new_project("Balanced bench")
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}, "path": {"mode": "Balanced"}})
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


def test_with_a_balanced_project_the_prompts_and_the_run_are_both_unbalanced(ctl, monkeypatch):
    assert ctl.characterisation()["wiring"] == "balanced"
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    seen, asked, step = [], {}, {"at": None}
    cls = type(ctl.qa)
    real_record = cls.record

    def record(qa, *a, **kw):
        if threading.current_thread().name == "qa403-app-job":
            seen.append((step["at"], qa.input_wiring, qa.output_wiring if qa.armed else None))
        return real_record(qa, *a, **kw)
    monkeypatch.setattr(cls, "record", record)
    job = ctl.characterise(by="test at the bench", steps=["swap"], confirm=char_confirm(ctl))
    while True:
        j = _wait(ctl, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            break
        step["at"] = j["prompt"].get("step")
        asked[step["at"]] = j["prompt"]["text"]
        ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        _wait(ctl, job["id"], ("running", "done", "failed", "cancelled"))
    assert j["state"] == "done", j
    # the person was asked for the unbalanced cabling, word for word as the steps hold it ...
    # (the loopback from a bench no step set: whatever is on the inputs off first, the caps fitted; the swap reading next)
    # (as the banners say them: the head, the steps, then what is read next)
    loop, swap = CH._step_of("loopback"), CH._step_of("swap")
    assert asked == {"loopback": " ".join(["Connect the loopback, unbalanced."] + CH.bench_do("loopback", None)
                                          + ["Then it reads: " + CH.LOOPBACK_READS["swap"]]),
                     "swap": " ".join(["Swap the cables at the inputs, left for right."] + swap["do"] + ["Then it reads: " + swap["reads"]])}
    assert loop["head"] == "connect the loopback, unbalanced"
    assert "unbalanced" in asked["loopback"] and "IN L−" in asked["loopback"]
    # ... and every record was taken with the inputs labelled unbalanced and the outputs played unbalanced
    assert seen and {(w_in, w_out) for _, w_in, w_out in seen} == {("unbalanced", "unbalanced")}, seen[:5]
    # nothing is kept for the balanced wiring the project names: the figures are not labelled with a wiring not made
    assert ctl.characterisation()["figures"] is None
