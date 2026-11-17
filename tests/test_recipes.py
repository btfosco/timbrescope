"""Recipes: a kind of device measured whole, as one job of steps that each set themselves up, ask what they must, and
are graded; the built-in ones, copies and recipes of one's own."""
import time

import pytest

from app import canned
from app import levels as LV
from app import recipes as RC
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from qa403.fake import FakeAnalyzer


def test_the_built_in_recipes_are_sound_and_cover_the_kinds_of_device():
    built = RC.builtin()                                                 # each bound at its default levels
    before = ["analyzer", "line-valve", "line-solid", "amp-valve", "amp-solid", "headphone-valve", "headphone-solid", "phono-valve", "phono-solid", "phono-valve-mc", "phono-solid-mc", "quick"]
    ids = [r["id"] for r in built]
    assert [i for i in ids if i in before] == before and ids == canned.ids()      # those of before, in their order (test_transparency holds the whole list)
    for raw in RC.canned_raw():                                          # as their files have them: checked, then bound
        clean = RC.check(raw)                                            # each passes the check a user's recipe gets
        bound = LV.apply(clean)
        assert clean["steps"] and all(st["meas"] in ST.MEASUREMENTS for st in clean["steps"])
        s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "x", "load": 8.0}})
        for st in bound["steps"]:                                        # and every setting it names exists, with a value that is allowed
            if st["load"] is not None:
                s = ST.validate_patch(s, {"session": {"load": st["load"]}})
            ST.validate_patch(s, RC.step_patch(st, s))
        if raw["id"] != "quick":
            assert clean["steps"][0]["meas"] in ("noise", "thd")         # built up slowly: noise first (the phono ones read the gain first, for the S/N)
    valve = next(r for r in built if r["id"] == "amp-valve")
    assert [st["settings"]["maxout"]["target"] for st in valve["steps"] if st["meas"] == "maxout"] == [1, 3, 10, 3]    # three times, then the power bandwidth
    for amp in (valve, next(r for r in built if r["id"] == "amp-solid")):          # the power bandwidth, asked for first
        pb = [st for st in amp["steps"] if st["name"] == "Power bandwidth"]
        assert len(pb) == 1 and pb[0]["settings"]["maxout"]["mode"] == "Across frequency" and "full power" in pb[0]["ask"]
    assert any(st["note"] for st in valve["steps"]) and "never" in valve["steps"][0]["ask"]
    for rid in ("line-valve", "line-solid", "headphone-valve", "headphone-solid"):       # the input's own limit, the volume turned down
        r = next(x for x in built if x["id"] == rid)
        names = [st["name"] for st in r["steps"]]
        i = names.index("Input overload, the volume turned down")
        assert r["steps"][i - 1]["meas"] == "maxout" and "volume down" in r["steps"][i]["ask"] and r["steps"][i]["limit"] is None
    for amp in (valve, next(r for r in built if r["id"] == "amp-solid")):          # separation, as for every stereo device
        xt = [st for st in amp["steps"] if st["meas"] == "xtalk"]
        assert len(xt) == 1 and xt[0]["settings"]["xtalk"]["drive"] == "Output watts" and xt[0]["limit"] in (-40.0, -60.0)
    assert RC.PLANNED == []                                         # the phono stage, long listed as to come, is built: twice
    by = {r["id"]: r for r in built}
    mm, mc, vmm, vmc = by["phono-solid"], by["phono-solid-mc"], by["phono-valve"], by["phono-valve-mc"]
    assert [st["limit"] for st in vmm["steps"]] == [-45.0, 60.0, 1.0, -40.0, None, -40.0]             # a valve stage's own limits (the gain step first, then noise as S/N ≥ 60 dB)
    assert [st["limit"] for st in mm["steps"]] == [-55.0, 70.0, 0.5, -50.0, None, -50.0]
    assert [st["limit"] for st in vmc["steps"]][:4] == [-35.0, 50.0, 1.0, -30.0] and "warm up" in vmm["steps"][0]["ask"] and "warm up" not in mm["steps"][0]["ask"]
    assert ST.SCHEMA["session"]["kind"].type == "text" and not ST.SCHEMA["session"]["kind"].choices     # any recipe's id: see the kind's own test
    assert [st["meas"] for st in mm["steps"]] == ["thd", "noise", "fr", "tvf", "maxout", "xtalk"] == [st["meas"] for st in mc["steps"]]     # the gain first: the noise step is S/N against it
    assert mm["steps"][0]["settings"]["thd"]["level"] == -46.0 and mc["steps"][0]["settings"]["thd"]["level"] == -66.0      # 5 mV and 0.5 mV
    assert mm["steps"][2]["settings"]["fr"]["emph"] == "RIAA inv" and mm["steps"][2]["settings"]["fr"]["target"] == "RIAA" and mm["steps"][2]["limit"] == 0.5
    assert mm["steps"][3]["settings"]["tvf"]["emph"] == "RIAA inv" and "shorting plugs" in mm["steps"][1]["ask"] and "attenuator" in mc["needs"]


def test_a_recipe_of_one_s_own_is_checked():
    ok = {"name": "Mine", "steps": [{"meas": "thd"}, {"meas": "thd", "settings": {"thd": {"freq": 50.0}}, "limit": -60, "onFail": "stop"},
                                    {"meas": "tvl", "limit": False, "load": 4, "ask": "Swap", "note": "Bias, mA"}]}
    c = RC.check(ok)
    assert [st["name"] for st in c["steps"]] == ["Level & distortion", "Level & distortion", "Stepped level sweep"]
    assert c["steps"][1]["limit"] == -60.0 and c["steps"][2]["limit"] is False and c["steps"][2]["load"] == 4.0
    for bad, why in (({"name": "", "steps": [{"meas": "thd"}]}, "name"), ({"name": "x", "steps": []}, "at least one step"),
                     ({"name": "x", "steps": [{"meas": "nope"}]}, "no measurement"),
                     ({"name": "x", "steps": [{"meas": "thd", "settings": {"thd": {"nope": 1}}}]}, "no setting thd.nope"),
                     ({"name": "x", "steps": [{"meas": "thd", "settings": {"session": {"load": 4}}}]}, "can't set"),
                     ({"name": "x", "steps": [{"meas": "thd", "load": "big"}]}, "ohms"),
                     ({"name": "x", "steps": [{"meas": "zout", "limit": -3}]}, "no limit to set"),
                     ({"name": "x", "steps": [{"meas": "thd", "onFail": "explode"}]}, "onFail"),
                     ({"name": "x", "steps": [{"meas": "imp"}]}, "jig"),
                     ({"name": "x", "steps": [{"meas": "thd", "wrong": 1}]}, "no such field")):
        with pytest.raises(RC.RecipeError) as e:
            RC.check(bad)
        assert why in str(e.value)
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "x", "load": 8.0, "ceiling": 6.0}})
    assert RC.resolve({"timesLoad": 0.5}, s) == 4.0 and RC.resolve({"ceiling": True}, s) == 6.0 and RC.resolve(3, s) == 3


def controller(tmp_path, **fake_kw):
    make = (lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw)) if fake_kw else None
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False, fake_factory=make)
    c.new_project("Recipes")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    return c


def confirm(c, by="test"):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by=by)


def through(c, job, answers=None, limit=40):
    """See a recipe's job through, pressing Continue at each stop; returns (the job, the prompts it showed)."""
    asked = []
    for _ in range(limit):
        j = c.wait_job(job["id"], 60)
        if j["state"] != "waiting":
            return j, asked
        asked.append(dict(j["prompt"]))
        c.continue_job(j["id"], by="the test", answer=(answers or {}).get(j["prompt"].get("note")))
    raise AssertionError("the recipe never ended")


def test_the_analyzer_s_own_recipe_runs_through_on_a_loopback(tmp_path):
    c = controller(tmp_path)
    listed = c.recipes()
    assert [r["kind"] for r in listed].count("builtin") == len(canned.ids()) and all(r["kind"] != "planned" for r in listed)
    with pytest.raises(ApiError) as e:
        c.run_recipe("analyzer")
    assert e.value.code == "hookup_not_confirmed"
    confirm(c)
    j, asked = through(c, c.run_recipe("analyzer"))
    assert j["state"] == "done" and not asked and j["kind"] == "recipe" and j["recipe"]["id"] == "analyzer"
    assert [r["measurement"] for r in j["results"]] == ["noise", "thd", "fr", "wave", "xtalk"] and len(j["runIds"]) == 5
    graded = [r for r in j["results"] if r["measurement"] != "wave"]                       # the square is read, not graded
    assert all(r["verdict"] and r["verdict"]["pass"] for r in graded), [(r["name"], r["verdict"]) for r in j["results"]]
    assert [r["verdict"]["limit"] for r in graded] == [-112.0, -102.0, 0.1, -100.0]        # the sheet's figures, 3 dB to spare
    s = c.get_settings()
    assert s["thd"]["fft"] == 131072 and s["limits"]["thd"] == -102.0 and s["limits"]["noise"] == -112.0     # the steps set the pages
    rec = c.run_record(j["runIds"][1])
    assert rec["recipe"] == {"id": "analyzer", "name": "Check the analyzer", "run": "q0001", "step": 1, "stepName": "Level and distortion at 0 dBV, the attenuator's release"}
    kept = c.recipe_runs()
    assert len(kept) == 1 and kept[0]["id"] == "q0001" and kept[0]["state"] == "done" and kept[0]["passed"] == 4 and kept[0]["failed"] == 0
    assert [s["runId"] for s in kept[0]["steps"]] == j["runIds"] and c.state()["recipeRuns"][-1]["id"] == "q0001"
    assert c.hookup_info()["confirmed"]                                  # nothing was asked: the bench is as it was
    c.patch_settings({"session": {"dut": "device", "device": "An amplifier", "load": 8.0}})
    confirm(c)
    with pytest.raises(ApiError) as e:
        c.run_recipe("analyzer")                                         # cables only: not with a device declared
    assert e.value.code == "wrong_bench" and "cables only" in str(e.value)
    c.shutdown()


def test_a_recipe_asks_notes_swaps_the_load_repeats_a_measurement_and_stops_at_a_fail(tmp_path):
    c = controller(tmp_path, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.9)
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 8.0}})
    for bad in ("analyzer", "phono-valve"):
        with pytest.raises(ApiError):
            c.save_recipe({"name": "x", "steps": [{"meas": "thd"}]}, bad)        # the built-in and the planned can't be replaced
    mine = c.save_recipe({"name": "My amplifier", "about": "A test", "steps": [
        {"meas": "thd", "name": "At 1 W", "settings": {"thd": {"drive": "Output watts", "outW": 1.0, "fft": 8192, "range": "Auto", "xtalk": "Off"}},
         "limit": -40, "ask": "Connect the generator", "note": "Mains volts"},
        {"meas": "maxout", "name": "Power at 1 %", "settings": {"maxout": {"target": 1, "fft": 8192, "startLevel": -20.0}}},
        {"meas": "maxout", "name": "Power at 10 %", "settings": {"maxout": {"target": 10, "fft": 8192, "startLevel": -20.0}}},
        {"meas": "tvl", "name": "Into 4 Ω, to clipping", "load": 4,
         "settings": {"tvl": {"drive": "Output watts", "fromW": 0.1, "toW": 30.0, "step": 3.0, "stopAt": 10, "fft": 8192}}, "limit": False},
        {"meas": "thd", "name": "Asked the impossible", "settings": {"thd": {"outW": 0.5}}, "limit": -150, "onFail": "stop"},
        {"meas": "noise", "name": "Never reached"}]})
    assert mine["id"] == "my-amplifier" and mine["kind"] == "user" and len(mine["steps"]) == 6
    confirm(c)
    j, asked = through(c, c.run_recipe(mine["id"]), answers={"Mains volts": "121 V"})
    assert j["state"] == "done" and "Stopped after step 5" in j["recipe"]["note"]
    # it asked first for the generator and the mains voltage, then for the 4 ohm load
    assert asked[0]["text"].startswith("Connect the generator") and "mains volts" in asked[0]["text"] and asked[0]["note"] == "Mains volts"
    assert asked[1]["step"] == "load" and asked[1]["load"] == 4.0 and "4 Ω load" in asked[1]["text"] and len(asked) == 2
    res = j["results"]
    assert [r["name"] for r in res] == ["At 1 W", "Power at 1 %", "Power at 10 %", "Into 4 Ω, to clipping", "Asked the impossible"]
    assert res[0]["verdict"]["pass"] and res[0]["answers"] == {"Mains volts": "121 V"}
    assert res[1]["verdict"] is None and res[3]["verdict"] is None and res[4]["verdict"]["pass"] is False      # ungraded; and the fail that ended it
    one, ten = (c.run_record(r["runId"]) for r in res[1:3])
    assert one["settings"]["maxout"]["target"] == 1 and ten["settings"]["maxout"]["target"] == 10          # the same measurement, set two ways
    assert c.results("maxout")["results"]["channels"]["L"]["volts"] > 0
    w1, w10 = (rr["results"]["channels"]["L"]["watts"] for rr in (one, ten))
    assert 1.0 < w1 < w10 < 12.0
    assert c.run_record(res[0]["runId"])["answers"] == {"Mains volts": "121 V"}
    assert [r["load"] for r in res] == [8.0, 8.0, 8.0, 4.0, 4.0]
    assert c.get_settings()["session"]["load"] == 4.0                    # the Project page follows the bench
    assert not c.hookup_info()["confirmed"]                              # it stopped to ask: confirm the bench again
    assert any("Load changed to 4 Ω" in e["text"] for e in c.log())
    kept = c.recipe_runs()[-1]
    assert kept["name"] == "My amplifier" and kept["passed"] == 1 and kept["failed"] == 1 and kept["answers"] == {"Mains volts": "121 V"}
    assert [s["state"] for s in kept["steps"]] == ["done"] * 5 + ["not run"] and kept["steps"][3]["graded"] is False
    # a copy of a built-in is one's own to change; the built-in stays
    copy_ = c.copy_recipe("amp-valve", "EL84, my bench")
    assert copy_["kind"] == "user" and copy_["id"] == "el84-my-bench" and copy_["from"] == "Valve power amplifier" and len(copy_["steps"]) == 12
    copy_["steps"] = copy_["steps"][:3]
    assert len(c.save_recipe(copy_, copy_["id"])["steps"]) == 3 and len(c.recipe("amp-valve")["steps"]) == 12
    with pytest.raises(ApiError) as e:
        c.delete_recipe("amp-valve")
    assert e.value.code == "builtin_recipe"
    assert c.delete_recipe(copy_["id"]) == {"deleted": "el84-my-bench"} and all(r["id"] != "el84-my-bench" for r in c.recipes())
    c.shutdown()


def test_a_step_that_cannot_run_ends_the_recipe_saying_which_and_why(tmp_path):
    c = controller(tmp_path, dut_gain_db=20.0)
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 8.0}})
    # 15 V out of a 20 dB amplifier asks +3.5 dBV of the generator, above the ceiling: found when the step runs, after its
    # probe (a kilowatt into 8 Ω, past the inputs' 40 V, is refused before anything is asked: decision 10, W-18)
    big = c.save_recipe({"name": "A kilowatt", "steps": [{"meas": "noise"}, {"meas": "thd", "name": "A kilowatt", "settings": {"thd": {"drive": "Output watts", "outW": 1000.0}}}]})
    confirm(c)
    with pytest.raises(ApiError) as e:
        c.run_recipe(big["id"])
    assert (e.value.status, e.value.code) == (409, "step_unfit") and e.value.message.startswith("Step 2, A kilowatt: 1000 W into 8 Ω is 126.5 V peak")
    assert e.value.extra["step"] == 1 and c.state()["job"] is None
    r = c.save_recipe({"name": "Too much", "steps": [{"meas": "noise"}, {"meas": "thd", "name": "Fifteen volts", "settings": {"thd": {"drive": "Output volts", "outV": 15.0}}},
                                                   {"meas": "fr"}]})
    j, _ = through(c, c.run_recipe(r["id"]))
    # decision W-07: the step that can't run is kept as such, with its reason, and the rest of the recipe goes on
    assert j["state"] == "done" and j["error"] is None and len(j["runIds"]) == 2
    assert j["recipe"]["note"].startswith("1 of 3 steps couldn't run: Step 2, Fifteen volts: ")     # a kilowatt is refused up front now
    kept = c.recipe_runs()[-1]
    assert kept["state"] == "done" and [s["state"] for s in kept["steps"]] == ["done", "failed", "done"]
    assert kept["note"] == j["recipe"]["note"] and kept["steps"][1]["why"] and "Step 2" not in kept["steps"][1]["why"]
    assert not c.status()["armed"]
    c.shutdown()


def test_a_load_a_step_has_connected_takes_its_rating_from_the_parts_list_not_the_last_load_s(tmp_path):
    """The rating is the load's own. A step that swaps the load used to leave the rating typed for the load before it:
    a 4 ohm resistor of 10 W measured as if it were the 8 ohm one of 100 W."""
    c = controller(tmp_path, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.9)
    c.set_parts({"loads": [{"ohms": 8, "watts": 100}, {"ohms": 4, "watts": 10}], "dividers": []})
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 8.0, "loadWatts": 100.0}, "noise": {"fft": 8192}})
    mine = c.save_recipe({"name": "Three loads", "steps": [{"meas": "noise", "name": "Into 4", "load": 4}, {"meas": "noise", "name": "Into 16", "load": 16},
                                                           {"meas": "noise", "name": "Into 8 again", "load": 8}]})
    confirm(c)
    seen = []
    job = c.run_recipe(mine["id"])
    for _ in range(10):
        j = c.wait_job(job["id"], 60)
        if j["state"] != "waiting":
            break
        c.continue_job(j["id"], by="the test")
        time.sleep(0.05)
        seen.append((c.get_settings()["session"]["load"], c.get_settings()["session"]["loadWatts"]))
    assert j["state"] == "done", j
    assert seen == [(4.0, 10.0), (16.0, 0.0), (8.0, 100.0)]          # listed: its rating; not listed: none given; never the last one's
    recs = [c.run_record(r)["settings"]["session"] for r in j["runIds"]]
    assert [(r["load"], r["loadWatts"]) for r in recs] == [(4.0, 10.0), (16.0, 0.0), (8.0, 100.0)]


def test_a_project_s_kind_is_any_recipe_s_id(tmp_path):
    """What it is (session.kind) takes the built-in recipes' ids and the user's own, and refuses an id that is no recipe."""
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    c.new_project("Kinds", fields={"kind": "phono-valve"})
    assert c.get_settings()["session"]["kind"] == "phono-valve"
    c.patch_settings({"session": {"kind": "phono-solid"}})
    mine = c.save_recipe({"name": "My own", "steps": [{"meas": "thd"}]})
    c.patch_settings({"session": {"kind": mine["id"]}})
    assert c.get_settings()["session"]["kind"] == "my-own"
    with pytest.raises(ApiError) as e:
        c.patch_settings({"session": {"kind": "no-such-recipe"}})
    assert e.value.code == "invalid_setting" and e.value.extra == {"group": "session", "key": "kind"}
    with pytest.raises(ApiError):
        c.new_project("Kinds 2", fields={"kind": "no-such-recipe"})
    c.patch_settings({"session": {"kind": ""}})
    c.shutdown()


# -- the amplifier recipes into 8 ohms (W-01, the owner's answer of 16 Nov 2026: the sweep's top set from the load) -------
# A solid-state amplifier is past 3 % soon after its 1 % power, so four times its rating is room enough; a single-ended
# valve amplifier's 10 % can be five to ten times its 1 % power, so its recipe allows sixteen times (+12 dB).
SWEEP_TOP = {"amp-valve": ({"inputMax": True, "dB": -0.5, "rated": 12.0}, 10, "up to 10 %"),
             "amp-solid": ({"inputMax": True, "dB": -0.5, "rated": 6.0}, 3, "up to 3 %")}


def test_the_amplifier_recipes_level_sweep_tops_out_at_what_the_inputs_allow_into_the_load():
    """Never a fixed 200 W (56.6 V peak into 8 ohms, refused before anything played): 0.5 dB under the 40 V peak the
    inputs are driven to, into the load connected (88.9 W into 8 ohms, 178 W into 4, 44.5 W into 16), or, where that is
    less, four times the rated output for the solid-state recipe (39.8 W for a 10 W amplifier) and sixteen times for the
    valve one (31.7 W for a 2 W amplifier, the inputs' top for a 10 W one); a 50 W amplifier keeps the inputs' top.
    Whatever it comes to, the level check passes it."""
    import math
    from app import engine as E
    cases = {"amp-valve": ((8.0, 0.0, 88.92), (4.0, 0.0, 177.8), (16.0, 0.0, 44.46), (8.0, 2.0, 31.69), (8.0, 10.0, 88.92), (8.0, 50.0, 88.92)),
             "amp-solid": ((8.0, 0.0, 88.92), (4.0, 0.0, 177.8), (16.0, 0.0, 44.46), (8.0, 10.0, 39.81), (8.0, 50.0, 88.92))}
    for rid, (top_form, stop, words) in SWEEP_TOP.items():
        st = LV.apply(next(r for r in RC.canned_raw() if r["id"] == rid))["steps"][4]
        assert st["meas"] == "tvl" and st["settings"]["tvl"]["toW"] == top_form and st["settings"]["tvl"]["stopAt"] == stop
        assert st["name"] == f"Distortion against power, {words} or what the analyzer's input allows"     # 80 characters at most
        for load, rated, top in cases[rid]:
            s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "x", "load": load, "rated": rated, "ratedUnit": "W"}})
            s = ST.validate_patch(s, RC.step_patch(st, s))
            assert s["tvl"]["toW"] == top, (rid, load, rated)
            d = E.drive_of("tvl", s)                                        # raises above 40 V peak at the inputs
            assert d["target"] == top and math.sqrt(2 * top * load) < E.INPUT_PEAK_LIMIT_V


@pytest.mark.parametrize("rid", ["amp-valve", "amp-solid"])
def test_an_amplifier_recipe_runs_every_step_into_8_ohms(tmp_path, rid):
    """End to end on the demo amplifier into 8 ohms, the commonest speaker load: every step runs (before, the level
    sweep was refused at 200 W and the run ended four steps in), the sweep's top worked out from the load."""
    c = controller(tmp_path, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.9)
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 8.0}})
    confirm(c)
    j, asked = through(c, c.run_recipe(rid))
    n = len(c.recipe(rid)["steps"])
    assert j["state"] == "done" and not j.get("error") and len(j["runIds"]) == n, (j["state"], j.get("error"), j["recipe"].get("note"))
    kept = c.recipe_runs()[-1]
    assert kept["state"] == "done" and [s["state"] for s in kept["steps"]] == ["done"] * n
    sweep = c.run_record(j["runIds"][4])
    assert sweep["meas"] == "tvl" and sweep["settings"]["tvl"]["toW"] == 88.92
    assert sweep["results"]["drive"]["target"] == 88.92 and sweep["results"]["drive"]["loadOhms"] == 8.0
    assert any("driven to" in a["text"] for a in asked)                     # the power bandwidth asked first, as ever
    c.shutdown()
