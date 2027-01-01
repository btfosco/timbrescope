"""What a DAC check stands for in later runs [design 6, 9.1; handover decision 13; AES17 3.7, 5.1.3, 6.7.3 b; design
errata E8].

A check that failed a path check (a channel swap) stops the DAC measurements that depend on it, run alone or after it
in a sequence; a word length it found does not, being carried as the DAC's input word length. A check counts for the
DAC that was checked: on the test-file route in demo another simulated DAC is another DAC, and a check made on the
simulated analyzer never stands for the bench. The toggle's count is carried only where every channel's count is the
word length found: one channel failed at 20 bits beside another that could only show 17 carries none.

Everything runs in demo mode, as tests/test_dac_controller.py does (its helpers); nothing plays to the computer's audio
devices, and the bench (demo off) is only ever a settings dict handed to the controller's own lookups."""
import pytest

from app import dacsource as DS
from app import engine as E
from test_dac_controller import (SHARP, SLOW, _native_dir, _register_like, checked, confirm, ctl,  # noqa: F401
                                 digital, wait_state)

TOGGLE = "word length (toggle)"


def _stub(monkeypatch, played):
    """DAC runs of `dac` and `thd` that each play one short part; the `dac` run analysed to a check whose channels
    failed (left and right swapped), the `thd` run to a stub; `played` gets each measurement as it plays."""
    _register_like(monkeypatch)
    plans = DS.plans
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: [p for p in plans(meas, s, l1_dbfs=l1_dbfs)
                                                                    if p.name == "t60"])
    for m in ("dac", "thd"):
        def acquire(ctx, m=m):
            played.append(m)
            return DS.acquire(ctx, "noise")
        monkeypatch.setitem(E.ACQUIRE, m, acquire)
    swapped = {"summary": "DAC check", "checks": [], "channels": {"L": {}, "R": {}},
               "dac": {"record": {"l1Dbfs": -0.5, "l2V": 2.0},
                       "paths": [{"name": "rate", "word": "confirmed"},
                                 {"name": "channels", "word": "failed", "detail": "Left and right are swapped."}]}}
    monkeypatch.setitem(E.ANALYSE, "dac", lambda raw, s: swapped)
    monkeypatch.setitem(E.ANALYSE, "thd", lambda raw, s: {"summary": "DAC run", "checks": [],
                                                          "channels": {"L": {}, "R": {}}})


def test_a_failed_device_check_stops_thd_alone_and_in_a_sequence(ctl, monkeypatch):
    played = []
    _stub(monkeypatch, played)
    digital(ctl, device=SLOW, acquisitionS=0.25)
    confirm(ctl)
    checked(ctl)                                                     # a good check first
    j = wait_state(ctl, ctl.run_sequence(["dac", "thd"], show=False)["id"], ("done", "failed", "cancelled"), 60)
    assert played == ["dac"], (played, j)                            # the check played, THD did not
    with pytest.raises(Exception) as e:                              # THD alone, after the failed check
        ctl.run("thd")
    assert getattr(e.value, "code", None) == "dac_not_checked" and "Channel identification" in str(e.value)
    assert played == ["dac"]
    checked(ctl)                                                     # checked again and good: THD may play
    with ctl.lock:
        assert ctl._dac_not_checked("thd", ctl.settings) is None


def test_a_word_length_found_by_the_check_does_not_stop_later_runs(ctl):
    digital(ctl, device=SLOW)
    checked(ctl, paths=[{"name": TOGGLE, "word": "failed", "figures": {"bitsInUse": 20}}])
    with ctl.lock:
        assert ctl._dac_not_checked("thd", ctl.settings) is None
        assert ctl._dac_levels()["bitsInUse"] == 20


def test_a_check_counts_only_for_the_dac_and_the_analyzer_it_was_made_with(ctl):
    digital(ctl, device=SHARP)                                       # the 2 V DAC, then the files' route
    ctl.patch_settings({"dac": {"source": "Test files"}})
    checked(ctl, l1=-0.5, l2=2.0)
    with ctl.lock:
        assert ctl._dac_levels()["l2V"] == 2.0 and ctl._dac_not_checked("thd", ctl.settings) is None
    digital(ctl, device="sim-dsd")                                   # the 3 V DAC plays the files now
    ctl.patch_settings({"dac": {"source": "Test files"}})
    with ctl.lock:
        assert ctl._dac_levels() is None and ctl._dac_not_checked("thd", ctl.settings)
    assert ctl.dac_info()["l2V"] is None and "Not checked" in ctl.dac_info()["checkedWords"]
    digital(ctl, device=SHARP)
    ctl.patch_settings({"dac": {"source": "Test files"}})
    with ctl.lock:
        assert ctl._dac_levels()["l2V"] == 2.0
        bench = dict(ctl.settings, analyzer=dict(ctl.settings["analyzer"], demo=False))
        assert ctl._dac_levels(bench) is None                        # the same project on the bench: not checked
        assert ctl._dac_not_checked("thd", bench)
        other = dict(ctl.settings, dac=dict(ctl.settings["dac"], output="Balanced"))
        assert ctl._dac_levels(other) is None                        # nor at the other output


def test_a_toggle_failed_on_one_channel_and_unsure_on_the_other_carries_no_word_length(ctl):
    digital(ctl, device=SLOW, acquisitionS=0.25)
    per = {"L": {"bitsInUse": 20, "word": "failed"}, "R": {"bitsInUse": 17, "word": "cannot tell"}}
    checked(ctl, paths=[{"name": TOGGLE, "word": "failed", "figures": {"bitsInUse": 17, "bits": 24, "channels": per}}])
    with ctl.lock:
        levels, s = ctl._dac_levels(), ctl.settings
    assert levels["bitsInUse"] is None and DS.input_word_length(s, levels) == (None, "")
    bits = {p.spec.bits for p in DS.plans("noise", s, l1_dbfs=levels["l1Dbfs"],
                                          input_bits=DS.input_word_length(s, levels)[0])}
    assert 17 not in bits and bits == {24}, bits
    # found on both channels: the shorter is carried
    per = {"L": {"bitsInUse": 20, "word": "failed"}, "R": {"bitsInUse": 24, "word": "confirmed"}}
    checked(ctl, paths=[{"name": TOGGLE, "word": "failed", "figures": {"bitsInUse": 20, "bits": 24, "channels": per}}])
    with ctl.lock:
        assert ctl._dac_levels()["bitsInUse"] == 20
