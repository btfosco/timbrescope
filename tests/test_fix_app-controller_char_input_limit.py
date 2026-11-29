"""A block of the characterisation that reads past what the analyzer's inputs take (docs/api.md, the rules, item 3:
more than 40.5 V peak) stops the outputs there and then (the driver's latch); the job then says so as every run does:
the inputLimit alert, the line in the log and the hookup withdrawn. Also when the capture rate is changed after it,
which makes the driver again.

Demo mode only: a Controller over the simulated analyzer; the over-limit block is made by the test (the driver's peak
reading), nothing played to the computer's audio devices."""
import threading
import time

import pytest

import dac.native as N
import qa403.analyzer as QAM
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
    c.new_project("Limit")
    c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"dut": "none"}})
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


def _over_on(monkeypatch, when):
    """The driver reads 70 V peak on IN L for the first playing block for which when() is true."""
    real = QAM.input_peaks
    done = []

    def peaks(*a, **kw):
        out = real(*a, **kw)
        if not done and threading.current_thread().name == "qa403-app-job" and when():
            done.append(1)
            return ((70.0, False), out[1])
        return out
    monkeypatch.setattr(QAM, "input_peaks", peaks)
    return done


def _run(ctl, steps):
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    job = ctl.characterise(by="test at the bench", steps=steps, confirm=char_confirm(ctl))
    while True:
        j = _wait(ctl, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            return j
        ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        _wait(ctl, job["id"], ("running", "done", "failed", "cancelled"))


def _said(ctl):
    assert "inputLimit" in ctl.alerts, ctl.alerts
    assert ctl.hookup is None
    assert any("Hookup withdrawn" in e.get("text", "") and "70" in e.get("text", "") for e in ctl.log()), ctl.log()[-5:]


def test_an_over_limit_tone_block_is_alerted_and_withdraws_the_hookup(ctl, monkeypatch):
    done = _over_on(monkeypatch, lambda: True)
    j = _run(ctl, ["loopback"])
    assert done, "no block was read over the limit"
    assert j["state"] in ("failed", "cancelled", "done"), j
    _said(ctl)


def test_an_over_limit_block_before_a_change_of_rate_is_still_alerted(ctl, monkeypatch):
    monkeypatch.setattr(CH, "RATE_WAIT_S", 1.2)
    monkeypatch.setattr(CH, "CHAR_RATES", (48000, 96000))
    rate0 = int(ctl.qa.sample_rate)
    done = _over_on(monkeypatch, lambda: int(ctl.qa.sample_rate) != rate0)   # in the rate wait, at the other rate
    j = _run(ctl, ["rate-wait"])
    assert done, "no block was read over the limit"
    _said(ctl)
