"""The characterisation's ending (docs/api.md, the characterisation's completion): the job ends, its outputs disarmed
and a prompted run's hookup withdrawn, even when putting the page's run settings back on the driver fails in that
cleanup; the controller is then not left busy for good. Demo mode only: a Controller over the simulated analyzer."""
import threading
import time

import pytest

import dac.native as N
from app.controller import ApiError, Controller
from app.store import Store
from conftest import char_confirm  # noqa: E402

QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "level": -12.0, "range": 6}}


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Ending")
    c.patch_settings(QUICK)
    c.patch_settings({"path": {"mode": "Unbalanced"}})
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
    c.qa.settle_s = 0.0
    yield c
    c.shutdown()


def _wait(c, jid, states, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never reached {states}: {c.job_info(jid)}")


def test_a_failing_cleanup_still_ends_the_characterisation(ctl, monkeypatch):
    real = ctl._driver_from
    seen = {}

    def driver_from(qa, s=None):
        job = next((j for j in ctl.jobs.values() if j.kind == "characterise"), None)
        if job is not None and threading.current_thread() is job.thread and job.results:     # in its cleanup
            seen["raised"] = True
            raise ValueError("the measured settings could not be read")
        return real(qa, s)
    monkeypatch.setattr(ctl, "_driver_from", driver_from)
    job = ctl.characterise(by="test", steps=["loopback"], confirm=char_confirm(ctl))
    while True:
        j = _wait(ctl, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            break
        ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        _wait(ctl, job["id"], ("running", "done", "failed", "cancelled"))
    assert seen.get("raised"), "the cleanup never put the settings back"
    assert j["state"] == "done", j
    # the controller is free: the next job is refused for the hookup the characterisation withdrew, not as busy
    assert ctl.hookup is None
    with pytest.raises(ApiError) as e:
        ctl.run("thd")
    assert e.value.code == "hookup_not_confirmed", e.value.code
