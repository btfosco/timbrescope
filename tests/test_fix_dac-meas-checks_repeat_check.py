"""A Repeat of a DAC measurement plays each pass by the settings it copied, so each pass needs what a first run needs:
the DAC checked for the device and format that copy names (a check counts for one device at one format, handover
decision 13; [design 12.6]'s "the DAC has not been checked"). The rate changed while a pass runs, to one never
checked, must not open the DAC at it nor play.

Demo mode only: a Controller over the simulated analyzer, nothing played to the computer's audio devices."""
import time

from tests.test_dac_controller import (SLOW, _native_dir, _noise_from_dac, checked, confirm, ctl,  # noqa: F401
                                       digital, wait_state)


def test_a_repeat_pass_at_a_format_never_checked_neither_opens_nor_plays(ctl, monkeypatch):
    _noise_from_dac(monkeypatch, keys=("xtalk",))
    digital(ctl, device=SLOW, acquisitionS=0.25, rate=48000)
    checked(ctl)
    confirm(ctl)
    opened = []
    real_ctx = ctl._dac_ctx

    def dac_ctx(job, m, snap, qa, c):
        opened.append(int(snap["dac"]["rate"]))
        if len(opened) == 1:
            ctl.patch_settings({"dac": {"rate": 96000}})            # during the first pass: a rate never checked
        return real_ctx(job, m, snap, qa, c)
    monkeypatch.setattr(ctl, "_dac_ctx", dac_ctx)
    assert ctl.hookup_info()["confirmed"]
    job = ctl.repeat("xtalk", show=False)
    end = time.monotonic() + 30
    while time.monotonic() < end and ctl.job_info(job["id"])["state"] in ("running", "waiting") and len(opened) < 2:
        time.sleep(0.01)
    if ctl.job_info(job["id"])["state"] in ("running", "waiting"):
        ctl.cancel_job(job["id"])
    j = wait_state(ctl, job["id"], ("done", "failed", "cancelled"))
    assert opened == [48000], opened                                 # the second pass never opened the DAC at 96 kHz
    assert j["state"] == "failed" and "not been checked" in j["error"], j
    assert len(j["runIds"]) == 1                                     # the first pass, checked, is kept
