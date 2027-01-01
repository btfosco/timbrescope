"""Messages worded for what happened (the owner, at the bench, 25-26 November): the hookup withdrawn after a run that
stopped for the person says why in the words of that run (a DAC run has no load to swap), and "The DAC has not been
checked" names which check it means and when it was made.

Demo mode only, as tests/test_dac_controller.py (its helpers); nothing plays to the computer's audio devices."""
import pytest

from app.controller import Controller, Job
from test_dac_controller import _native_dir, checked, ctl, digital  # noqa: F401


def _job(kind="run", ms=("thd",), step=None, key=None, prompt=None):
    j = Job("j0099", kind, list(ms))
    j.asked, j.asked_step, j.hookup_key = True, step, key
    j.last_prompt = prompt
    return j


def test_each_withdrawal_says_what_the_run_stopped_for(ctl):
    w = lambda job: ctl._withdrawn_words(job)                         # noqa: E731
    assert "load was swapped" in w(_job(ms=["zout"], step=None))
    assert "series" in w(_job(ms=["zout"], step="series"))
    assert "rewired" in w(_job(ms=["cmrr"], step="common mode"))
    assert "stopped for the bench to be changed" in w(_job(kind="recipe", ms=["thd"], step="load"))
    # a DAC run has no loads: what stopped it is said, never a swap
    dac = w(_job(ms=["thd"], step=None, key="dac|x", prompt={"number": 1, "name": "zero", "text": "Play file 1"}))
    assert "load" not in dac and "swapped" not in dac and "DAC" in dac
    hand = w(_job(ms=["trend"], step="hand", prompt={"note": "Volume, o'clock", "text": "Reading 1"}))
    assert "load" not in hand and "volume, o'clock" in hand.lower()
    other = w(_job(ms=["thd"], step="prompt", prompt={"text": "Is it warm?"}))
    assert "load" not in other and "Is it warm?" in other


def test_a_failed_path_check_is_named_with_its_run_and_when(ctl):
    digital(ctl)
    rid = checked(ctl, paths=[{"name": "rate", "word": "confirmed"}, {"name": "channels", "word": "failed"}])
    with ctl.lock:
        why = ctl._dac_not_checked("thd", ctl.settings)
        made = ctl._dac_last(ctl.settings)[1]
    assert why and "failed its path check (Channel identification)" in why
    assert f"run {rid}" in why, why                                   # which check: its run
    day = Controller._when_words(made)
    assert day and day in why, (day, why)                              # and when it was made
    assert "DAC check" in why


# ---- the previous run's messages clear when a new run starts (the owner, 26 November) -----------------------------------

def test_a_new_run_clears_the_last_runs_error_and_warnings_keeping_them_in_the_log(ctl):
    ctl.patch_settings({"dac": {"source": "Analyzer outputs"}, "session": {"dut": "none"}})
    with ctl.lock:
        ctl.error = "Level & distortion failed: The DAC has not been checked: the last DAC check failed."
        ctl._alert("clipped", "Level & distortion, r0001")
        ctl._alert("dacRestored", "a DAC")                              # not a run's: it stays
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    job = ctl.run("noise")
    assert ctl.status()["error"] is None and "clipped" not in ctl.alerts and "dacRestored" in ctl.alerts
    said = [e["text"] for e in ctl.log() if e.get("job") == job["id"] and e["text"].startswith("Cleared as")]
    assert any("The DAC has not been checked" in t for t in said), said
    assert any("The input clipped" in t for t in said), said
    ctl.wait_job(job["id"], 60)


def test_the_results_on_show_say_when_their_run_was_made(ctl):
    """The window hides the checks of a run made before the job now running (they are that run's, not the new one's)."""
    ctl.patch_settings({"dac": {"source": "Analyzer outputs"}, "session": {"dut": "none"}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    j = ctl.wait_job(ctl.run("noise")["id"], 60)
    r = ctl.results("noise")
    assert r["runId"] == j["runIds"][0] and r["created"] and r["created"] >= j["created"]


def test_what_a_projects_settings_left_out_is_not_cleared_by_a_run(ctl):
    ctl.patch_settings({"dac": {"source": "Analyzer outputs"}, "session": {"dut": "none"}})
    with ctl.lock:
        ctl._left_said = ctl.error = "Left out of this project's settings, as it couldn't be used: x."
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    job = ctl.run("noise")
    assert ctl.error == "Left out of this project's settings, as it couldn't be used: x."
    ctl.wait_job(job["id"], 60)
