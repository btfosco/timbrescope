"""The characterisation plays in bare loopback [design 7.6]: nothing between the outputs and the inputs, so the driver
must not carry an attenuator a run before it set (E.set_bench). With a 10 dB pad left on the driver every tone would
leave the outputs 10 dB louder than asked, past the 0 dBV ceiling (1.41 V peak) the bare loopback was confirmed for.

Demo mode only: a Controller over the simulated analyzer; the samples are read as they leave for the simulated
outputs, before the simulated bench's own attenuator."""
import time

import numpy as np
import pytest

import dac.native as N
from app.controller import Controller
from app.store import Store
from qa403 import protocol as P
from conftest import char_confirm  # noqa: E402

QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "level": -12.0, "range": 6}}
CEILING_PEAK_V = np.sqrt(2.0)              # a sine at 0 dBV, the project's ceiling, at its peak


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Bare")
    c.patch_settings(QUICK)
    c.connect()
    yield c
    c.shutdown()


def _confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


def _wait(c, jid, states, timeout=60.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never reached {states}: {c.job_info(jid)}")


def test_the_characterisation_after_a_padded_run_plays_no_louder_than_the_bare_ceiling(ctl, monkeypatch):
    ctl.patch_settings({"path": {"mode": "Unbalanced", "pad": 10.0}})
    _confirm(ctl)
    j = _wait(ctl, ctl.run("thd")["id"], ("done", "failed", "cancelled"))
    assert j["state"] == "done", j
    assert ctl.qa.pad_db == 10.0                                   # the padded run left its attenuator on the driver
    ctl.patch_settings({"path": {"pad": 0.0}})                      # the pad taken out: bare loopback
    _confirm(ctl)
    fake = ctl.qa.transport
    peaks = []
    real_stream = fake.stream

    def stream(out, *a, **kw):
        left, right = P.deinterleave_out(out)
        rng = P.OUTPUT_RANGES_DBV[fake.registers.get(P.REG_OUTPUT_RANGE, 0)]
        slot0, slot1 = fake.cal.dac_db[rng]
        peaks.append(max(float(np.max(np.abs(P.dac_to_volts(left, rng, slot1)), initial=0.0)),
                         float(np.max(np.abs(P.dac_to_volts(right, rng, slot0)), initial=0.0))))
        return real_stream(out, *a, **kw)
    monkeypatch.setattr(fake, "stream", stream)
    ctl.qa.settle_s = 0.0
    job = ctl.characterise(by="test at the bench", steps=["loopback"], confirm=char_confirm(ctl))
    while True:
        j = _wait(ctl, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            break
        ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        _wait(ctl, job["id"], ("running", "done", "failed", "cancelled"))
    assert j["state"] == "done", j
    assert peaks and max(peaks) > 0.1                               # it played
    assert max(peaks) <= CEILING_PEAK_V * 1.01, f"{max(peaks):.3f} V peak left the outputs, over the ceiling's 1.41 V"
