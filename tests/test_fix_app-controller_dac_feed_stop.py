"""docs/api.md (cancel, outputs off, withdrawing the hookup): whatever stops a job stops what it plays at once. A DAC
measurement plays on the held stream to the DAC [design 12.3, 12.6], not from the analyzer's outputs, so disarming
the analyzer alone leaves the DAC's feed running through a capture under way. Each stop must have stopped that feed
before it returns.

Demo mode, the simulated DAC: a capture is held part way while the feed plays, and each stop is asked then."""
import threading

import pytest

from tests.test_dac_controller import SLOW, _native_dir, checked, confirm, ctl, digital, wait_state  # noqa: F401


@pytest.mark.parametrize("how", ("cancel", "outputs off", "withdraw"))
def test_each_stop_ends_the_dac_feed_before_it_returns(ctl, monkeypatch, how):
    digital(ctl, device=SLOW, acquisitionS=0.25)
    checked(ctl)
    confirm(ctl)
    inside, release = threading.Event(), threading.Event()
    kind = type(ctl.qa)                                # (the run may open the analyzer again at the DAC's capture rate)
    real = kind.record

    def record(self, *a, **k):
        job = ctl.job
        st = getattr(job, "dac_stream", None) if job is not None else None
        if st is not None and st.status().playing and not inside.is_set():
            inside.set()
            release.wait(10.0)                         # a capture under way while the feed plays
        return real(self, *a, **k)
    monkeypatch.setattr(kind, "record", record)
    job = ctl.run("noise")
    try:
        assert inside.wait(30.0), ctl.job_info(job["id"])
        stream = ctl.jobs[job["id"]].dac_stream
        assert stream is not None and stream.status().playing
        if how == "cancel":
            ctl.cancel_job(job["id"])
        elif how == "outputs off":
            ctl.outputs_off()
        else:
            ctl.revoke_hookup()
        assert not stream.status().playing, how       # stopped before the call returned
    finally:
        release.set()
    j = wait_state(ctl, job["id"], ("done", "failed", "cancelled"))
    assert j["state"] == "cancelled", j
