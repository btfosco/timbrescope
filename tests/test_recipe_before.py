"""A recipe asks before it starts, not after (the owner, 26 November): what the person must know or set beforehand (a
warm-up, the volume, the tone controls) is the recipe's `before`, shown on one sheet when Run is pressed and confirmed
once; a step's `ask` stays a stop only where the bench must physically change (a cable swap, shorting plugs, a load).
Older recipe files, without `before`, read as they always did.

Demo mode only: a Controller over the simulated analyzer; nothing is played to the computer's audio devices."""
import json

import pytest

from app import canned
from app import recipes as RC
from app.controller import ApiError  # noqa: F401
from test_recipes import confirm, controller, through  # noqa: F401

# What each built-in recipe now says before it starts (its `before`), and which steps still stop to ask (a physical
# change at the bench, or the rest a hot power amplifier and its load need before the power bandwidth), by step index.
# (0.52.0: the power bandwidth's stop one step later in the power amplifier sequences, after the timed rest put before it)
BEFORE = {"amp-solid": [0, 1, 7], "amp-valve": [0, 1, 9], "headphone-solid": [0, 1, 5], "headphone-valve": [0, 1, 6],
          "line-solid": [0, 1, 6], "line-valve": [0, 1, 6], "headphone-sbaf": [], "phono-solid": [1, 2],
          "phono-solid-mc": [1, 2], "phono-valve": [1, 2], "phono-valve-mc": [1, 2], "dac-aes17": [4, 5],
          "dac-dsd": [], "dac-posting": [], "dac-quick": []}
INFO = ("warm up", "volume", "tone controls", "loudness", "gain and loading")


def test_each_built_in_recipe_says_beforehand_what_is_information_and_stops_only_for_the_bench():
    for r in canned.load():
        asks = [i for i, st in enumerate(r["steps"]) if st.get("ask")]
        if r["id"] in BEFORE:
            assert asks == BEFORE[r["id"]], (r["id"], asks)
            assert r.get("before"), r["id"]
            assert any(w in r["before"].lower() for w in INFO), (r["id"], r["before"])
        else:
            assert asks == [] and not r.get("before"), r["id"]
        for st in r["steps"]:
            # what stays a stop changes the bench, and says nothing of warming up or the volume at the start
            assert "warm up" not in (st.get("ask") or "").lower() and "maximum, or to its fixed line mode" not in (st.get("ask") or ""), (r["id"], st["name"])
        assert RC.check(r)                                            # each still a recipe the app takes


def test_before_is_kept_through_check_and_store_and_an_older_file_without_it_reads_as_before():
    mine = {"name": "Warm first", "before": "Let it warm up for ten minutes.", "steps": [{"meas": "noise"}]}
    clean = RC.check(mine)
    assert clean["before"] == "Let it warm up for ten minutes."
    assert RC.stored(clean)["before"] == "Let it warm up for ten minutes."
    old = RC.check({"name": "Old", "steps": [{"meas": "noise", "ask": "Short the inputs."}]})
    assert "before" not in old and "before" not in RC.stored(old) and old["steps"][0]["ask"] == "Short the inputs."
    with pytest.raises(RC.RecipeError):
        RC.check({"name": "Bad", "before": 3, "steps": [{"meas": "noise"}]})


def test_a_dac_recipe_runs_without_stopping_at_its_start(tmp_path):
    """The DAC quick look stopped at its first step for the warm-up and the volume: now it says so before it starts, in
    the job's recipe and the log, and runs without a stop."""
    c = controller(tmp_path)
    r = c.save_recipe({"name": "Before, then noise", "before": "Set any volume control to maximum.",
                       "steps": [{"meas": "noise", "name": "Noise"}]})
    confirm(c)
    job = c.run_recipe(r["id"])
    assert job["recipe"]["before"] == "Set any volume control to maximum."
    j, asked = through(c, job)
    assert j["state"] == "done" and asked == []
    assert any("Before it started" in e["text"] and "volume control to maximum" in e["text"]
               for e in c.log() if e.get("job") == job["id"])
    assert json.dumps(c.recipe(r["id"])).count("Set any volume control to maximum.") == 1


def test_a_copy_keeps_before_the_check_says_it_and_a_script_reads_it_for_the_level_picked(tmp_path):
    c = controller(tmp_path)
    cp = c.copy_recipe("dac-aes17")
    assert c.recipe(cp["id"])["before"] == c.recipe("dac-aes17")["before"]
    lv = {"level": {"label": "Level", "default": "a", "choices": [{"id": "a", "label": "1 V", "volts": 1.0},
                                                                   {"id": "b", "label": "2 V", "volts": 2.0}]}}
    r = c.save_recipe({"name": "Warm at a level", "levels": lv, "before": "Set the volume for {level}.",
                       "steps": [{"meas": "noise", "name": "Noise"}]})
    assert c.recipe(r["id"])["before"] == "Set the volume for 1 V."
    assert c.recipe(r["id"], levels={"level": "b"})["before"] == "Set the volume for 2 V."      # the level picked, before it starts
    chk = c.check_recipe(c.recipe(r["id"]))
    assert chk["text"]["before"] == "Set the volume for 1 V."
