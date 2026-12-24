"""A recipe's stop for a load (connect one, or take it off) carries the confirmed hookup across that one change only:
Continue is the person's word that the load is as asked, never a confirmation of anything else changed meanwhile (the
device named otherwise at the stop: of what the hookup covers, the one thing that can be changed while a sequence runs), and never a confirmation where none was held. docs/api.md: a
confirmation lapses when the hookup changes, and only a new confirmation brings it back (the program's own way).

A demo Controller over the simulated analyzer, with a Store in the test's own temporary folder."""
import pytest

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


def test_another_device_named_at_a_load_swap_is_not_confirmed_by_its_continue(tmp_path):
    c = _controller(tmp_path, 8.0)
    try:
        rid = c.save_recipe({"name": "Listen, then play into 4", "session": {"dut": "device"}, "steps": [
            {"meas": "noise", "name": "Noise", "settings": {"noise": {"fft": 8192}}, "limit": False},
            {"meas": "thd", "name": "Into 4", "load": 4.0, "settings": {"thd": SINE}, "limit": False}]})["id"]
        _confirm(c)
        armed = _watch_arms(c)
        after_stop = []

        def at_stop(prompt):
            if prompt.get("step") == "load":
                with pytest.raises(ApiError):                     # (an attenuator fitted while it waits: refused)
                    c.patch_settings({"path": {"pad": 20.0}})
                c.patch_settings({"session": {"device": "Another amplifier"}})
                after_stop.append(len(armed))
        j, seen = _through(c, c.run_recipe(rid, show=False), at_stop)
        assert [p.get("step") for p in seen] == ["load"], seen
        assert len(armed) == after_stop[0], "the step played after the stop: " + repr(armed[after_stop[0]:])
        assert j["state"] != "done" and len(j["runIds"]) == 1, j
        assert not c.hookup_info()["confirmed"]
    finally:
        c.shutdown()


def test_another_device_named_at_a_load_off_stop_is_not_confirmed_by_its_continue(tmp_path):
    c = _controller(tmp_path, 0.0)
    try:
        levels = {"level": {"label": "Measurement level", "side": "output", "default": "a", "choices": [
            {"id": "a", "label": "0.1 V", "short": "0.1 V", "volts": 0.1}, {"id": "b", "label": "0.2 V", "short": "0.2 V", "volts": 0.2}]}}
        # round 2 begins with the 8 ohm load of round 1's last step still on: its first step's stop takes it off
        rid = c.save_recipe({"name": "Unloaded, then into 8", "levels": levels, "session": {"dut": "device"}, "steps": [
            {"meas": "thd", "name": "Unloaded at {level}", "settings": {"thd": dict(SINE, outV={"level": "V"})}, "limit": False},
            {"meas": "thd", "name": "Into 8 at {level}", "load": 8.0, "settings": {"thd": dict(SINE, outV={"level": "V"})}, "limit": False}]},
            None, "replace")["id"]
        _confirm(c)
        armed = _watch_arms(c)
        after_stop = []

        def at_stop(prompt):
            if prompt.get("step") == "restore" and prompt.get("restore") == "load" and not after_stop:
                c.patch_settings({"session": {"device": "Another amplifier"}})
                after_stop.append(len(armed))
        j, seen = _through(c, c.run_recipe(rid, show=False, every="level"), at_stop)
        assert after_stop, [(p.get("step"), p.get("restore")) for p in seen]
        assert len(armed) == after_stop[0], "the step played after the stop: " + repr(armed[after_stop[0]:])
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
