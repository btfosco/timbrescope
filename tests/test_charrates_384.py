"""The characterisation at every rate started at 384 kHz (the fix round of 0.37.0): the run plays at the three rates
that play, reads the 384 kHz check's part with nothing playing by the check's own code, and goes back to 384 kHz where
that rate is still offered; where the part fails in the run, 384 kHz capture is withdrawn as the check withdraws it,
the analyzer is left at 192 kHz, and the ending says so in one line. The count of changes of rate the sheet states is
the run's from 384 kHz too.

Demo mode only (the simulated analyzer, unpaced, short records); nothing plays to the computer's audio devices."""
import time

from app import characterise as CH
from tests.test_check384_flow import _native_dir, _short, _wait  # noqa: F401
from tests.test_check384_round import _at_384, _ctl, _pass_both


def _through(c, job):
    asked = []
    while True:
        j = _wait(c, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            return j, asked
        asked.append(j["prompt"]["step"])
        kw = {"choice": "skip"} if j["prompt"].get("needs") == "choice" else {}
        c.continue_job(job["id"], by="test", prompt=j["prompt"]["n"], **kw)
        end = time.monotonic() + 30
        while c.job_info(job["id"])["state"] == "waiting" and c.job_info(job["id"])["prompt"]["n"] == j["prompt"]["n"]:
            assert time.monotonic() < end
            time.sleep(0.01)


def _start(c, **kw):
    from conftest import char_confirm
    return c.characterise(by="test", confirm=char_confirm(c), **kw)


def _changes(c, monkeypatch):
    seen = []
    orig = c._rate_in_job

    def spy(ctx, rate, *a, **k):
        if int(rate) != int(ctx.qa.sample_rate):
            seen.append(int(rate))
        return orig(ctx, rate, *a, **k)
    monkeypatch.setattr(c, "_rate_in_job", spy)
    return seen


def test_started_at_384_it_goes_back_there_and_makes_the_changes_the_sheet_counts(tmp_path, monkeypatch):
    which = {}
    c = _ctl(tmp_path, which)
    try:
        c.connect()
        _pass_both(c)
        _at_384(c)
        seen = _changes(c, monkeypatch)
        j, _ = _through(c, _start(c, steps=["shorted", "loopback", "swap"], check384=True))
        assert j["state"] == "done", j
        assert seen == CH.rate_changes(["unbalanced", "check384"], 384000), (seen, CH.rate_changes(["unbalanced", "check384"], 384000))
        assert c.qa.sample_rate == 384000 and c.settings["analyzer"]["rate"] == 384000
        assert "not at" not in j["results"][0]["ending"]
    finally:
        c.shutdown()


def test_started_at_384_with_the_part_failing_in_the_run_it_is_left_at_192_and_says_so(tmp_path):
    which = {}
    c = _ctl(tmp_path, which)
    try:
        c.connect()
        _pass_both(c)
        _at_384(c)
        c.qa.transport.fault = "noise80"                       # the part with nothing playing now fails
        j, _ = _through(c, _start(c, steps=["shorted"], check384=True))
        assert j["state"] == "done", j
        assert not c.capture_384_state()["available"] and c.capture_384_state()["parts"]["quiet"] == "failed"
        assert c.qa.sample_rate == 192000 and c.settings["analyzer"]["rate"] == 192000
        assert c.settings["analyzer"]["capture384"] == "Off"
        end = j["results"][0]["ending"]
        assert end.endswith("The analyzer is at 192 kHz, not at 384 kHz as before the run: the 384 kHz sample rate is "
                            "no longer offered for it."), end
        assert "384 kHz: part 1 of 2 of the 384 kHz check (nothing playing) failed: Noise, 20 Hz to 80 kHz" in end, end
    finally:
        c.shutdown()
