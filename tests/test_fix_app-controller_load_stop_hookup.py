"""A recipe's stop for a load (connect one, or take it off) carries the confirmed hookup across that one change only:
Continue is the person's word that the load is as asked, never a confirmation of anything else changed meanwhile, and
never a confirmation where none was held. Nothing that the hookup's checks name can be changed at a stop: while a sequence
runs every setting of theirs is refused. What still ends a confirmation there, with the run left waiting, is an input past
the analyzer's limit that is first said as the hookup is confirmed again. docs/api.md: a confirmation lapses when the
hookup changes, and only a new confirmation brings it back (the program's own way).

A demo Controller over the simulated analyzer, with a Store in the test's own temporary folder."""
import copy

import pytest

from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from qa403.fake import FakeAnalyzer

QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 16384, "level": -6.0, "range": 6},
         "noise": {"fft": 8192, "range": 0}}
SINE = {"wave": "Sine", "drive": "Output volts", "outV": 0.1, "fft": 8192, "range": "Auto", "xtalk": "Off"}


def _controller(tmp_path, load):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}))
    c.new_project("Stops", {"dut": "device"})
    c.patch_settings(QUICK)
    c.connect()
    # a page that only listens: none of its measurements plays as the page stands
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": load},
                      "thd": {"wave": "Off: listen only"}})
    return c


def _confirm(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")


def _watch_arms(c):
    armed = []
    real = c.qa.arm

    def arm(*a, **k):
        armed.append((a, k))
        return real(*a, **k)
    c.qa.arm = arm
    return armed


def _through(c, job, at_stop):
    """See the job through, calling at_stop(prompt) at each stop before Continue; returns (the job, the prompts)."""
    seen = []
    for _ in range(20):
        j = c.wait_job(job["id"], 120)
        if j["state"] != "waiting":
            return j, seen
        seen.append(dict(j["prompt"]))
        at_stop(j["prompt"])
        c.continue_job(job["id"], by="the test")
    raise AssertionError("the sequence never ended")


# a change of each part of the hookup's key (Controller._hookup_parts), by the setting that decides it
CHANGES = {"out": {"path": {"mode": "Mixed", "out": "Unbalanced"}}, "in": {"path": {"mode": "Mixed", "in": "Unbalanced"}}, "channels": {"path": {"chan": "Left"}},
           "dut": {"session": {"dut": "none"}}, "device": {"session": {"device": "Another amplifier"}}, "load": {"session": {"load": 16.0}},
           "watts": {"session": {"load": 16.0, "loadWatts": 5.0}}, "rs": {"session": {"dut": "jig", "rs": 47.0}}, "ext": {"path": {"extL": 6.0}},
           "ceiling": {"session": {"ceiling": 10.0}}, "pad": {"path": {"pad": 20.0}}, "demo": {"analyzer": {"demo": False}}}


def _refused_at_the_stop(c):
    """Each change of what the hookup's checks name, sent while the run waits: refused, the confirmation as it was."""
    held, before = dict(c.hookup), copy.deepcopy(c.settings)
    assert set(CHANGES) == set(c._hookup_parts(c.settings))
    for part, patch in CHANGES.items():
        moved = ST.validate_patch(before, patch)                  # (taken, it would need another hookup)
        assert c._hookup_parts(moved)[part] != c._hookup_parts(before)[part] and c.hookup_key_of(moved) != held["key"], part
        with pytest.raises(ApiError) as e:
            c.patch_settings(patch, person=True)
        assert (e.value.status, e.value.code) == (409, "busy"), (part, e.value)
    assert c.hookup == held and c.settings == before and c.hookup_info()["confirmed"]


def _input_limit_at_the_stop(c):
    """An input past the limit, not said yet, found as the hookup is confirmed again: the confirmation goes, the run waits on."""
    c.qa.input_over = {"read": "IN L read 40 V peak", "words": "IN L read 40 V peak: the outputs were silenced"}
    with pytest.raises(ApiError) as e:
        _confirm(c)
    assert e.value.code == "input_limit" and c.hookup is None and c.job.state == "waiting"


def _swap(c):
    return c.save_recipe({"name": "Listen, then play into 4", "session": {"dut": "device"}, "steps": [
        {"meas": "noise", "name": "Noise", "settings": {"noise": {"fft": 8192}}, "limit": False},
        {"meas": "thd", "name": "Into 4", "load": 4.0, "settings": {"thd": SINE}, "limit": False}]})["id"]


def _load_off(c):
    # round 2 begins with the 8 ohm load of round 1's last step still on: its first step's stop takes it off
    levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
        {"id": "a", "label": "0.1 V", "short": "0.1 V", "volts": 0.1}, {"id": "b", "label": "0.2 V", "short": "0.2 V", "volts": 0.2}]}}
    return c.save_recipe({"name": "Unloaded, then into 8", "levels": levels, "session": {"dut": "device"}, "steps": [
        {"meas": "thd", "name": "Unloaded at {level}", "settings": {"thd": dict(SINE, outV={"level": "V"})}, "limit": False},
        {"meas": "thd", "name": "Into 8 at {level}", "load": 8.0, "settings": {"thd": dict(SINE, outV={"level": "V"})}, "limit": False}]},
        None, "replace")["id"]


STOPS = {"a load swap": (8.0, _swap, None, lambda p: p.get("step") == "load"),
         "a load taken off": (0.0, _load_off, "level", lambda p: p.get("step") == "restore" and p.get("restore") == "load")}


def _run_with(c, stop, do):
    """The sequence run, `do(c)` at its first stop of the kind; returns (the job, whether anything played after that stop)."""
    _, make, every, here = STOPS[stop]
    rid = make(c)
    _confirm(c)
    armed, after_stop = _watch_arms(c), []

    def at_stop(prompt):
        if here(prompt) and not after_stop:
            do(c)
            after_stop.append(len(armed))
    j, seen = _through(c, c.run_recipe(rid, show=False, every=every), at_stop)
    assert after_stop, [(p.get("step"), p.get("restore")) for p in seen]
    return j, len(armed) > after_stop[0]


@pytest.mark.parametrize("stop", STOPS)
def test_nothing_the_hookup_names_can_be_changed_at_a_load_stop_and_its_confirmation_stands(tmp_path, stop):
    c = _controller(tmp_path, STOPS[stop][0])
    try:
        j, played = _run_with(c, stop, _refused_at_the_stop)
        assert j["state"] == "done" and played, j                 # carried across the load alone, by its Continue
    finally:
        c.shutdown()


@pytest.mark.parametrize("stop", STOPS)
def test_a_confirmation_that_goes_at_a_load_stop_is_not_brought_back_by_its_continue(tmp_path, stop):
    c = _controller(tmp_path, STOPS[stop][0])
    try:
        j, played = _run_with(c, stop, _input_limit_at_the_stop)
        assert not played and j["state"] != "done", j
        assert not c.hookup_info()["confirmed"]
    finally:
        c.shutdown()


def test_a_silent_recipe_started_unconfirmed_stays_unconfirmed_past_a_load_swap(tmp_path):
    c = _controller(tmp_path, 8.0)
    try:
        rid = c.save_recipe({"name": "Noise into two loads", "session": {"dut": "device"}, "steps": [
            {"meas": "noise", "name": "Into 8", "settings": {"noise": {"fft": 8192}}, "limit": False},
            {"meas": "noise", "name": "Into 4", "load": 4.0, "settings": {"noise": {"fft": 8192}}, "limit": False},
            {"meas": "noise", "name": "Shorted", "ask": "Short the inputs.", "settings": {"noise": {"fft": 8192}}, "limit": False}]})["id"]
        assert not c.hookup_info()["confirmed"]
        held = []

        def at_stop(prompt):
            if prompt.get("step") != "load":            # the stop after the swap: what the hookup is now
                held.append(c.hookup_info()["confirmed"])
        j, seen = _through(c, c.run_recipe(rid, show=False), at_stop)
        assert j["state"] == "done", j
        assert [p.get("step") for p in seen][0] == "load" and held == [False], (seen, held)
    finally:
        c.shutdown()
