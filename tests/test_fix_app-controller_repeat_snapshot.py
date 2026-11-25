"""A Repeat pass plays by the settings it copied, so the confirmed hookup must be the one that copy needs as well as
the page's (docs/api.md: nothing plays on an output, or from a source, the confirmed hookup doesn't name). A page
changed after the copy and confirmed for itself (Left in place of Right; a DAC in place of the analyzer's outputs)
must not let the copied pass play.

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
    c.new_project("Repeat")
    c.patch_settings(QUICK)
    c.connect()
    yield c
    c.shutdown()


def _confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


@pytest.mark.parametrize("change", [{"path": {"chan": "Left"}}, {"dac": {"source": "Audio device"}}])
def test_a_repeat_pass_copied_before_the_page_changed_does_not_play_under_the_new_confirmation(ctl, monkeypatch, change):
    ctl.patch_settings({"path": {"chan": "Right"}})
    _confirm(ctl)
    fake = ctl.qa.transport
    voiced = []                                    # buffers sent with any output not silent, once the page changed
    changed = threading.Event()
    real_stream = fake.stream

    def stream(out, *a, **kw):
        if changed.is_set():
            left, right = P.deinterleave_out(out)
            if np.any(left) or np.any(right):
                voiced.append(1)
        return real_stream(out, *a, **kw)
    monkeypatch.setattr(fake, "stream", stream)
    real_bench = E.set_bench

    def bench(qa, s):
        # the pass has copied the page (Right, from the analyzer's outputs); before it is checked the page changes and
        # its own hookup is confirmed, as a person could do between the two
        if threading.current_thread().name == "qa403-app-job" and not changed.is_set():
            ctl.patch_settings(change)
            _confirm(ctl)
            changed.set()
        return real_bench(qa, s)
    monkeypatch.setattr(E, "set_bench", bench)
    job = ctl.repeat("fr")
    assert changed.wait(30)
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and not voiced and ctl.job_info(job["id"])["state"] in ("running", "waiting"):
        time.sleep(0.02)
    if ctl.job_info(job["id"])["state"] in ("running", "waiting"):
        ctl.cancel_job(job["id"])
    j = ctl.wait_job(job["id"], 60)
    assert voiced == [], "the copied pass played under a hookup confirmed for other settings"
    assert j["state"] == "failed" and "hookup" in j["error"].lower() and j["runIds"] == []
