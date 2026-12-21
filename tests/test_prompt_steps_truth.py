"""A stepped prompt loses nothing its paragraph had, says first what must be known first, and draws the bench it really
asks for: the cable swap's steps made from the pins (both legs, the return, the caps that stay) with the recipe's own
words kept; the second imbalance moves the resistor; the short and reconnect stops draw their targets; a stop that
only asks for a reading draws nothing; the restores mark only what moves; each Continue is named for what was done;
the file a person plays never reaches the project's log."""
import threading
import time

import pytest

from app import characterise as CH
from app import cmrr as CM
from app import zout as ZO
from app.controller import Controller, Job
from app.store import Store

M = "−"
DEVICE = "sim-sharp-filter"


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Prompts", {"dut": "device", "device": "Line stage"})
    yield c
    c.shutdown()


def test_the_cable_swap_names_every_conductor_that_moves_and_keeps_the_recipe_s_words(ctl):
    ctl.patch_settings({"path": {"mode": "Balanced"}, "dac": {"source": "Audio device", "device": DEVICE, "output": "Unbalanced"}})
    words = ("Swap the cables at the analyzer's inputs: the DAC's left output to IN R, its right output to IN L. This run "
             "beside the one before takes the analyzer's own difference between its inputs out of the channels' gain "
             "matching and phase.")
    p = ctl._ask_parts(words, None, "tvf", {"bench": "swap"})
    assert p["steps"][0] == f"Unplug the leads from IN L+, IN L{M}, IN R+ and IN R{M}."
    assert f"Connect Sharp-filter DAC's OUT L shield (its return) to IN R{M}." in p["steps"]
    assert "Connect Sharp-filter DAC's OUT R centre to IN L+." in p["steps"]
    # the recipe's own words above the steps made from the pins, in their order
    assert p["caution"] == [words] and "notes" not in p and p["continueLabel"] == "Done: cables swapped"
    assert p["head"] == "swap the cables at the analyzer's inputs, left for right"
    back = ctl._ask_parts("Put the cables back: the DAC's left output to IN L, its right output to IN R.", None, "tvl",
                          {"bench": "swapBack"})
    assert "Connect Sharp-filter DAC's OUT L centre to IN L+." in back["steps"] and back["continueLabel"] == "Done: cables put back"
    assert all(x["changed"] for x in back["drawing"]["leads"])
    # unbalanced inputs: the caps that stay are said
    ctl.patch_settings({"path": {"mode": "Unbalanced"}})
    p = ctl._ask_parts(words, None, "tvf", {"bench": "swap"})
    assert p["steps"][-1] == f"Leave the 50 Ω caps on IN L{M} and IN R{M}."


def test_a_stop_that_only_asks_for_a_reading_draws_nothing(ctl):
    p = ctl._ask_parts("", "Mains volts", "thd", {"bench": "swap"})
    assert "drawing" not in p and p["steps"] == ["Type mains volts to save with the run."]


def test_the_short_and_reconnect_stops_draw_their_targets(ctl):
    ctl.patch_settings({"path": {"mode": "Unbalanced"}})
    page = dict(ctl.settings, noise=dict(ctl.settings["noise"], input="Shorted"))
    p = ctl._ask_parts("Short the stage's inputs:\nTake the analyzer's outputs off the stage's inputs.\nPut shorting plugs in "
                       "the stage's inputs.", None, "noise", {"meas": "noise"}, page)
    labels = {q["id"]: q["label"] for b in p["drawing"]["blocks"] for q in b["pins"]}
    assert labels["dev:iL"] == "in L · shorted to its shell" and p["continueLabel"] == "Done: inputs shorted"
    prev = {"meas": "noise", "settings": {"noise": {"input": "Shorted"}}}
    p = ctl._ask_parts("Connect the stage again:\nTake the shorting plugs out.\nConnect the analyzer's outputs to the stage's "
                       "inputs again.", None, "thd", {"askAfterPrevious": True}, None, prev)
    changed = {(x["from"], x["to"]) for x in p["drawing"]["leads"] if x["changed"]}
    assert changed == {("OUT L+", "dev:iL"), ("OUT R+", "dev:iR")} and p["continueLabel"] == "Done: connected again"


def test_a_rewired_step_that_swaps_draws_the_swap_on_its_new_wiring(ctl):
    was = dict(ctl.settings)
    ctl.patch_settings({"path": {"mode": "Unbalanced"}})
    d = Controller._drawing_moved(was, ctl.settings, {"swap": True})
    assert {(x["from"], x["to"]) for x in d["leads"] if x["to"].startswith("IN")} == {("dev:oL", "IN R+"), ("dev:oR", "IN L+")}


def test_the_restores_mark_only_the_leads_that_move(ctl):
    d = Controller._marked(ctl.hookup_drawing_of(ctl.settings))
    assert {x["from"] for x in d["leads"] if x["changed"]} == {"OUT L+", f"OUT L{M}", "OUT R+", f"OUT R{M}"}
    assert not any(x["changed"] for x in d["leads"] if x["to"].startswith("IN "))


def test_the_second_imbalance_moves_the_resistor_and_says_so_in_both_words():
    side = {"L": "left", "R": "right"}
    for chans in ("L", "LR"):
        p = CM.imbalance_prompt(M, "device", chans)
        for k, c in enumerate(chans):
            tee = "the tee" if len(chans) == 1 else f"the {side[c]} channel's tee"
            whose = "the device's " + (f"{side[c]} input's " if len(chans) > 1 else "")
            assert p["steps"][2 * k] == (f"Take the 10 Ω resistor out of the cable to {whose}+ leg (pin 2 on an XLR) and "
                                         f"connect that leg straight to {tee}.")
            assert p["steps"][2 * k + 1] == f"Put it in the cable from {tee} to {whose}{M} leg (pin 3 on an XLR)."
        assert len(p["steps"]) == 2 * len(chans) and "Leave" not in " ".join(p["steps"])
        assert p["continueLabel"].endswith("moved") and p["head"].endswith("only")
        text = CM.imbalance_text(M, "device", chans)
        assert all(x[1:] in text for x in p["steps"]) and text.endswith(" Then Continue.")
    assert "Put a 10 Ω resistor" in CM.imbalance_prompt("+", "none", "L")["steps"][0]


def test_the_series_resistor_on_unbalanced_wiring_goes_in_the_signal_conductor():
    assert "in the signal conductor of each channel" in ZO.series_prompt(100, False)["steps"][0]
    assert "one in OUT+ and one in OUT− of each channel" in ZO.series_prompt(100, True)["steps"][0]
    sw = ZO.swap_prompt(4, 8, 5.0, "amp", 30)
    rating = sw["caution"][1]
    assert "up to 20 W" in rating and "rated for at least 40 W" in rating and "the 30 W Saved loads rates it for" in rating
    assert rating in ZO.swap_text(4, 8, 5.0, "amp", 30)                                            # one calculation, both words


def test_the_characterisation_says_before_what_the_hookup_check_left_and_what_the_plan_reads():
    # the shorted inputs come first: nothing is said of what the hookup check before them left on the inputs
    st = CH._step_of("shorted")
    assert "caution" not in st and st["do"][0] == "Take whatever is on the inputs off them: cables or caps."
    assert st["done"] == "Done: inputs shorted"
    asked = []

    class Ctx:
        def pause(self, text, info):
            asked.append(info)
    CH._ask(Ctx(), "loopback", CH.LOOPBACK_READS["swap"])
    assert asked[0]["reads"].startswith("The straight reading for the swap") and asked[0]["continueLabel"] == "Done: loopback connected"
    assert asked[0]["steps"][-1] == "Fit shorting caps on IN L− and IN R−."                     # nothing shorted them before
    src = " ".join(open(CH.__file__, encoding="utf-8").read().split())       # (the call may run over two lines)
    # (since 0.51.0 the call names the wiring the run is for: its balanced prompt where it is for balanced inputs)
    assert '_ask(ctx, "loopback", None if "loopback" in keys else LOOPBACK_READS["swap" if "swap" in keys else "rate-wait"], wiring)' in src


def test_the_file_a_person_plays_stays_in_the_live_prompt_and_never_reaches_the_log(ctl):
    class QA:
        ceiling_dbv = None
        armed_channels = "LR"

        def disarm(self):
            pass

        def arm(self, *a, **k):
            pass
    job = Job("j1", "run", ["thd"])
    with ctl.lock:
        ctl.jobs["j1"] = job
    def wait():
        try:
            ctl._pause(job, QA(), "unbalanced", "Play track 1, Rate check, on the player now",
                       {"file": "/Volumes/Bench/files/0001-ratecheck.wav", "number": 1, "name": "ratecheck",
                        "head": "play track 1 on your player", "steps": ["Play track 1, Rate check, on your player."]}, rearm=False)
        except Exception:                              # the Stop below ends the wait
            pass
    t = threading.Thread(target=wait)
    t.start()
    end = time.monotonic() + 5
    while job.state != "waiting" and time.monotonic() < end:
        time.sleep(0.01)
    assert job.prompt["file"] == "/Volumes/Bench/files/0001-ratecheck.wav"          # the live prompt has it
    waiting = [e for e in ctl.log() if e.get("job") == "j1" and e["text"].startswith("Waiting:")]
    assert waiting and all("file" not in e and "0001-ratecheck" not in e["text"] for e in waiting)
    job.cancel.set()
    t.join(5)
