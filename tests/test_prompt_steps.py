"""Prompts as numbered steps: every stop that waits for the person at the bench gives a head line, the things to do in
order (one to a line), what it reads next and about how long, and, where the bench changes, the drawing of the bench
as it is to be; the API's and the command line's plain text stays, and no prompt names a file, a part code or a clause.
What a prompt needs to be answered (its number, its choices, a note, "choice or answer") is as it was."""
import re

import pytest

from app import characterise as CH
from app import cmrr as CM
from app import dacsource as DS
from app import recipes as RC
from app import zout as ZO
from app.controller import Controller
from app.store import Store

FORBIDDEN = re.compile(r"\.wav|\bfile\b|\(\d+\.\d+|\bt\d+\b|\bK\d\b|ladder:|toggle:|zero:codes")


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Prompts", {"dut": "device", "device": "Line stage"})
    yield c
    c.shutdown()


def _words(n: int, line: str) -> bool:
    return len(line.split()) <= n


def test_a_prompt_carries_the_connectors_its_steps_name_for_the_window_to_set_apart():
    p = Controller._prompt_of("Plug it in.", {"steps": ["Plug the DAC's left output into IN R+.", "Leave OUT L− open."],
                                              "head": "swap", "needs": None}, 3)
    assert p["emphasis"] == ["OUT L−", "IN R+"] or sorted(p["emphasis"]) == ["IN R+", "OUT L−"]
    assert p["n"] == 3 and p["text"] == "Plug it in." and p["needs"] is None and p["head"] == "swap"
    # the functional fields as they were: choices, a note that must be typed, choice or answer
    p = Controller._prompt_of("x", {"choices": [{"id": "check", "label": "Check polarity now"}], "steps": ["Have the cell."]}, 1)
    assert p["needs"] == "choice" and p["choices"] == [{"id": "check", "label": "Check polarity now"}] and "emphasis" not in p
    p = Controller._prompt_of("x", {"note": "Mains volts", "noteRequired": True}, 2)
    assert p["needs"] == "answer"
    p = Controller._prompt_of("x", {"needs": "choice or answer", "note": "it", "choices": [{"id": "finish", "label": "Finish"}]}, 4)
    assert p["needs"] == "choice or answer"


def test_a_recipe_s_ask_on_several_lines_is_its_steps_its_first_line_with_a_colon_its_head(ctl):
    parts = ctl._ask_parts("Swap the cables at the analyzer's inputs:\nUnplug both leads.\nPlug the left into IN R+.", None, "tvf", None)
    assert parts["head"] == "Swap the cables at the analyzer's inputs" and parts["steps"] == ["Unplug both leads.", "Plug the left into IN R+."]
    assert parts["reads"] == "Stepped frequency sweep" and parts["next"] == {"meas": "tvf", "share": 1.0}
    one = ctl._ask_parts("Turn the volume down.", "Mains volts", "thd", None)
    assert one["steps"] == ["Turn the volume down.", "Type mains volts to save with the run."] and one["head"]
    assert Controller._flat("A:\nB.\nC.") == "A: B. C."
    # the cable swap drawn: the leads to the analyzer's inputs crossed, drawn heavier
    ctl.patch_settings({"path": {"mode": "Unbalanced"}, "dac": {"source": "Audio device", "device": "sim-sharp-filter"}})
    d = ctl._ask_parts("Swap:\nUnplug both.\nCross them.", None, "tvf", {"bench": "swap"})["drawing"]
    assert [(x["from"], x["to"], x["changed"]) for x in d["leads"]] == [("dac:L", "IN R+", True), ("dac:R", "IN L+", True)]
    assert "next" not in ctl._ask_parts("Swap:\nA.\nB.", None, "tvf", None)          # a DAC run: no estimate is made of it


def test_the_built_in_recipes_asks_are_steps_of_one_action_each_and_the_aes17_swap_is_drawn():
    from app import canned
    seen = 0
    for r in canned.load():
        for st in r["steps"]:
            if not st.get("ask"):
                continue
            lines = [x for x in st["ask"].split("\n") if x.strip()]
            assert not FORBIDDEN.search(st["ask"]), st["ask"]
            if len(lines) > 1:
                seen += 1
                assert lines[0].endswith(":") and all(_words(14, x) for x in lines[1:]), lines
    assert seen >= 10
    aes = next(r for r in canned.load() if r["id"] == "dac-aes17")
    assert [st.get("bench") for st in aes["steps"] if st.get("bench")] == ["swap", "swapBack"]
    with pytest.raises(RC.RecipeError):
        RC.check({"name": "x", "steps": [{"name": "a", "meas": "thd", "ask": "Swap.", "bench": "crossed"}]})


def test_a_measurement_s_own_stops_say_what_to_do_one_thing_a_line():
    w = {"out": "unbalanced", "in": "unbalanced", "channels": "L"}
    tee = CM.rewire_prompt(w, "device", "L")
    assert tee["head"] and tee["bench"] == {"tee": True} and all(_words(16, x) for x in tee["steps"])
    assert "Put a BNC tee on OUT L." in tee["steps"]
    assert "Cable one side of the tee to the device's + leg (pin 2 on an XLR)." in tee["steps"]
    assert "Cable the other side to the device's − leg (pin 3 on an XLR)." in tee["steps"]
    imb = CM.imbalance_prompt("+", "none", "LR")
    assert imb["bench"] == {"imbalance": "+"} and imb["steps"][:2] == ["Put a 10 Ω resistor in the cable from the left channel's tee to IN L+.",
                                                                        "Put a 10 Ω resistor in the cable from the right channel's tee to IN R+."]
    ser = ZO.series_prompt(100, True)
    assert ser["bench"] == {"series": 100} and "one in OUT+ and one in OUT−" in ser["steps"][0]
    sw = ZO.swap_prompt(8, 4, 2.0, "amp")
    assert sw["bench"] == {"load": 4, "sense": True} and sw["steps"][0] == "Swap the 8 Ω load for the 4 Ω load on each measured output."
    # before the swap: what the result rests on, the rating (from the same calculation as the words), how the inputs sense
    assert sw["caution"][0].startswith("The result uses the loads as given")
    assert sw["caution"][1].startswith("The 4 Ω load must be rated for at least 4 W: it takes at most 2 W")
    assert "amplifier's own output terminals" in sw["caution"][2] and "amplifier's own output terminals" in sw["steps"][1]
    assert "notes" not in sw
    assert sw["continueLabel"] == "Done: load swapped"
    assert ZO.swap_prompt(8, 0, None)["bench"] == {"load": 0.0}


def test_the_characterisation_s_steps_are_short_and_the_cell_goes_on_after_continue():
    for st in CH.STEPS:
        assert st["head"] and all(_words(12, x) for x in st["do"]), st["do"]
    assert all(_words(12, x) for x in CH.BALANCED_DO)
    src = open(CH.__file__, encoding="utf-8").read()
    pol = src[src.index('_pause(job.ctx, f"polarity:{c}"'):src.index("qa = job.qa", src.index('_pause(job.ctx, f"polarity:{c}"'))]
    assert "after=[" in pol and "Press Done" not in pol and "continueLabel" in pol


def test_a_test_signal_the_person_plays_is_named_by_its_track_and_its_test_never_its_file():
    assert DS.PLAY_FILE_WORDS.format(number=3, name=DS.part_words("ladder:-20")) == "Play track 3, Level step −20 dBFS, on the player now"
    assert "file" not in DS.PLAY_AGAIN_WORDS and "file" not in DS.NOT_HEARD_AGAIN_WORDS


def test_a_recipe_s_load_stop_shows_its_steps_its_reading_and_the_bench_drawn(ctl):
    """A recipe that connects a load: its stop's head, steps, what it reads next, and the drawing of the bench with the
    load, the change marked."""
    ctl.patch_settings({"path": {"mode": "Unbalanced"}, "session": {"load": 0}})
    d = ctl.hookup_drawing_of(ctl.settings, {"load": 8.0})
    dev = next(b for b in d["blocks"] if b["id"] == "dev")
    assert dev["changed"] and dev["sub"].startswith("8 Ω load")
    parts = ctl._bench_prompt("connect the 8 Ω load", ["Connect the 8 Ω load across each measured output.",
                                                      "Use a load rated for 10 W."], meas="thd", drawing=d)
    assert parts["reads"] == "Level & distortion" and parts["next"] == {"meas": "thd", "share": 1.0} and parts["drawing"] is d
    left = ctl._bench_left({"measurement": "zout", "from": 8.0, "to": 4.0}, ctl.settings)
    assert left["head"] == "put the 8 Ω load back" and left["steps"] and left["text"].endswith("then Continue.")
    for info in ({"measurement": "zout", "step": "series"}, {"measurement": "cmrr"}):
        left = ctl._bench_left(info, ctl.settings)
        assert left["head"] and all(_words(14, x) for x in left["steps"])


def test_a_measurement_s_stop_in_the_app_carries_its_steps_its_drawing_and_how_long_what_follows_takes(tmp_path):
    """Common-mode rejection's rewiring, as the app asks for it: head, steps, what it reads next and its share of the
    run, the drawing with both input legs fed from the one output leg (the tee), the connectors named; the text and the
    answer's rules as they were, the outputs off while it waits."""
    import time
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    try:
        c.new_project("Test")
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
        c.patch_settings({"cmrr": {"pts": "1", "fft": 8192}})
        job = c.run("cmrr")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and c.job_info(job["id"])["state"] != "waiting":
            time.sleep(0.01)
        p = c.job_info(job["id"])["prompt"]
        assert "Tie the two legs" in p["text"] and p["needs"] is None and p["n"] == 1 and not c.status()["armed"]
        assert p["head"] == "tie the two legs of the input together" and p["reads"] == "the common-mode pass"
        assert p["next"] == {"meas": "cmrr", "share": 0.5} and "OUT L+" in p["emphasis"]
        tee = [x for x in p["drawing"]["leads"] if x["changed"]]
        assert {x["from"] for x in tee} == {"OUT L+", "OUT R+"} and len(tee) == 4       # each channel's leg to both of its inputs
        assert not FORBIDDEN.search(" ".join(p["steps"]) + " " + p["text"])
        c.continue_job(job["id"], by="test: rewired", prompt=p["n"])
        assert c.wait_job(job["id"], 60)["state"] == "done"
    finally:
        c.shutdown()
