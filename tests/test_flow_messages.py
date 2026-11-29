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
    assert why and "failed its path check (channels)" in why
    assert f"run {rid}" in why, why                                   # which check: its run
    day = Controller._when_words(made)
    assert day and day in why, (day, why)                              # and when it was made
    assert "DAC check" in why
