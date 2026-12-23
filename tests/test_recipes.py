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
        assert clean["steps"] and all(st["meas"] in ST.MEASUREMENTS or st["meas"] == RC.REST for st in clean["steps"])     # (a timed rest since 0.52.0)
        s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "x", "load": 8.0}})
        for st in bound["steps"]:                                        # and every setting it names exists, with a value that is allowed
            if st["load"] is not None:
                s = ST.validate_patch(s, {"session": {"load": st["load"]}})
            ST.validate_patch(s, RC.step_patch(st, s))
        if raw["id"] != "quick":                                         # (a DAC's first: the check that finds the L1 its levels are relative to)
            assert clean["steps"][0]["meas"] in (("dac",) if raw["device"] == "dac" else ("noise", "thd"))         # built up slowly: noise first (the phono ones read the gain first, for the S/N)
    valve = next(r for r in built if r["id"] == "amp-valve")
    assert [st["settings"]["maxout"]["target"] for st in valve["steps"] if st["meas"] == "maxout"] == [1, 3, 10, 3]    # three times, then the power bandwidth
    for amp in (valve, next(r for r in built if r["id"] == "amp-solid")):          # the power bandwidth, asked for first
        pb = [st for st in amp["steps"] if st["name"] == "Power bandwidth"]
        # what it drives the amplifier to is said before the run starts (its `before`), and again at its own stop; the
        # amplifier and its load rest after the steps that drove them hard in a timed rest of 2 minutes before it (0.52.0:
        # the rest was asked of the person at that stop before)
        assert len(pb) == 1 and pb[0]["settings"]["maxout"]["mode"] == "Across frequency" and "full power" in pb[0]["ask"]
        k = amp["steps"].index(pb[0])
        assert "full power" in amp["before"] and amp["steps"][k - 1]["meas"] == RC.REST and amp["steps"][k - 1]["seconds"] == 120.0
    assert any(st["note"] for st in valve["steps"]) and "never" in valve["before"] and "Short" in valve["steps"][0]["ask"]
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
    assert [st["limit"] for st in vmc["steps"]][:4] == [-35.0, 50.0, 1.0, -30.0] and "warm up" in vmm["before"] and "warm up" not in mm["before"]
    assert ST.SCHEMA["session"]["kind"].type == "text" and not ST.SCHEMA["session"]["kind"].choices     # any recipe's id: see the kind's own test
    assert [st["meas"] for st in mm["steps"]] == ["thd", "noise", "fr", "tvf", "maxout", "xtalk"] == [st["meas"] for st in mc["steps"]]     # the gain first: the noise step is S/N against it
    assert mm["steps"][0]["settings"]["thd"]["level"] == -46.0 and mc["steps"][0]["settings"]["thd"]["level"] == -66.0      # 5 mV and 0.5 mV
    assert mm["steps"][2]["settings"]["fr"]["emph"] == "RIAA inv" and mm["steps"][2]["settings"]["fr"]["target"] == "RIAA" and mm["steps"][2]["limit"] == 0.5
    assert mm["steps"][3]["settings"]["tvf"]["emph"] == "RIAA inv" and "shorting plugs" in mm["steps"][1]["ask"] and "attenuator" in mc["needs"]


def test_an_about_saying_the_generator_is_shaped_by_inverse_riaa_names_each_sweep_it_leaves_flat():
    """The audit of 18 Nov 2026 (recipes2-6): the phono recipes' About said that where the generator sweeps it is shaped
    by the inverse RIAA curve, but the crosstalk step has no such setting and plays the cartridge's 1 kHz level flat at
    every tone (19 dB more than a cartridge gives at 20 Hz). An About that speaks of the inverse RIAA curve names every
    step sweeping across the band that isn't so shaped, and says it plays flat."""
    built = RC.builtin()
    by = {r["id"]: r for r in built}
    for rid, level in (("phono-solid", "5 mV"), ("phono-valve", "5 mV"), ("phono-solid-mc", "0.5 mV"), ("phono-valve-mc", "0.5 mV")):
        about = by[rid]["about"]
        assert f"the crosstalk step plays {level} flat at every tone" in about, rid
        assert "Where the generator sweeps it is shaped" not in about, rid
    seen = 0
    for r in built:
        about = r.get("about") or ""
        if "inverse RIAA" not in about:
            continue
        for st in r["steps"]:
            g = st["settings"].get(st["meas"]) or {}
            if "start" not in g or "stop" not in g or g.get("emph") == "RIAA inv":
                continue                            # not a sweep across the band, or one shaped as the About says
            seen += 1
            word = st["name"].split(",")[0].lower()
            assert f"the {word} step plays" in about and "flat at every tone" in about, (r["id"], st["name"])
    assert seen == 4                                # the four phono recipes' crosstalk steps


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


def test_a_step_may_grade_pass_or_fail_only():
    """Marginal false is a step's own (pass or fail only, never marginal); true or left out is the default and isn't
    kept; anything else is refused, naming the step and the field. The file keeps it in its place among the step's keys,
    and a draft's changes say it."""
    c = RC.check({"name": "Production", "steps": [{"meas": "thd", "marginal": False}, {"meas": "thd", "marginal": True},
                                                  {"meas": "fr", "marginal": None}, {"meas": "fr", "limit": 0.5}]})
    assert [st.get("marginal") for st in c["steps"]] == [False, None, None, None] and "marginal" not in c["steps"][1]
    kept = RC.stored(c)["steps"][0]
    assert list(kept) == ["name", "meas", "settings", "load", "ask", "note", "limit", "marginal", "onFail"] and kept["marginal"] is False
    assert RC.check(RC.stored(c))["steps"][0]["marginal"] is False                  # read back as it was written
    for bad in ("no", 0, 1, "false", {"off": True}):
        with pytest.raises(RC.RecipeError) as e:
            RC.check({"name": "x", "steps": [{"meas": "thd"}, {"meas": "thd", "marginal": bad}]})
        assert (e.value.step, e.value.field) == (1, "marginal") and "marginal is false" in str(e.value), bad
    ch = RC._pair_changes({"meas": "thd", "name": "A"}, {"meas": "thd", "name": "A", "marginal": False})
    assert [x["text"] for x in ch] == ["Marginal grade: Off (Was: On)"]
    assert RC._pair_changes({"meas": "thd", "marginal": True}, {"meas": "thd"}) == []      # true is the default, said or not
    away = [e for e in RC.changes({"name": "P", "steps": [{"meas": "thd", "marginal": False}, {"meas": "thd"}]})["fromDefaults"] if e["key"] == "marginal"]
    assert [(e["step"], e["kind"], e["text"]) for e in away] == [(0, "passfail", "Marginal grade: Off (Default: On)")]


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
    """See a recipe's job through, pressing Continue at each stop; returns (the job, the prompts it showed). A stop that
    asks for a note is answered from answers, else with "noted" (a plain Continue is never taken as one)."""
    asked = []
    for _ in range(limit):
        j = c.wait_job(job["id"], 60)
        if j["state"] != "waiting":
            return j, asked
        asked.append(dict(j["prompt"]))
        note = j["prompt"].get("note")
        c.continue_job(j["id"], by="the test", answer=(answers or {}).get(note, "noted" if note else None))
    raise AssertionError("the sequence never ended")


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
    assert rec["recipe"] == {"id": "analyzer", "name": "Analyzer baseline", "run": "q0001", "step": 1, "stepName": "Level and distortion at 0 dBV, the attenuator's release"}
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
        {"meas": "thd", "name": "Asked the impossible", "settings": {"thd": {"drive": "Output watts", "outW": 0.5}}, "limit": -150, "onFail": "stop"},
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
    assert copy_["kind"] == "user" and copy_["id"] == "el84-my-bench" and copy_["from"] == "Valve power amplifier" and len(copy_["steps"]) == 13     # (12 and its rest, since 0.52.0)
    copy_["steps"] = copy_["steps"][:3]
    assert len(c.save_recipe(copy_, copy_["id"])["steps"]) == 3 and len(c.recipe("amp-valve")["steps"]) == 13
    with pytest.raises(ApiError) as e:
        c.delete_recipe("amp-valve")
    assert e.value.code == "builtin_recipe"
    assert c.delete_recipe(copy_["id"]) == {"deleted": "el84-my-bench"} and all(r["id"] != "el84-my-bench" for r in c.recipes())
    c.shutdown()


def test_an_imd_step_s_power_is_what_its_pair_plays_into_the_load(tmp_path):
    """The SBAF recipe's 600 Hz + 1.7 kHz pair at 500 mW in all into a 330 ohm load rated 0.75 W was refused before the
    run as '18.17 V RMS is more than the 0.75 W': 18.17 V is the sine with the pair's peak; the pair plays 12.85 V RMS,
    500 mW. At 1 W it is refused, in the pair's own figures. The load stops' power (_watts_of) is the pair's too."""
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=6.0))
    try:
        c.new_project("SBAF", {"dut": "device"})
        c.connect()
        c.patch_settings({"analyzer": {"settle": 0.1}, "session": {"load": 330.0, "loadWatts": 0.75}})
        c.set_parts({"loads": [{"name": "330", "ohms": 330.0, "watts": 0.75}, {"name": "33", "ohms": 33.0, "watts": 5.0}], "dividers": []})
        confirm(c)
        job = c.run_recipe("headphone-sbaf", show=False, levels={"level": 500.0})
        c.cancel_job(job["id"])
        c.wait_job(job["id"], 60)
        confirm(c)      # a run cancelled once it waits at its first bench stop withdraws the hookup; one cancelled sooner doesn't
        # at 1 W its 1 kHz step is refused first: the pair alone, at 1 W in all, is refused in its own figures
        pair = c.recipe(c.copy_recipe("headphone-sbaf", "The pair alone")["id"], raw=True)
        pair["steps"] = [st for st in pair["steps"] if st["name"] == "600 Hz + 1.7 kHz 1:1 into 330 Ω at {level} in all"]
        pair = c.save_recipe(pair, pair["id"])
        assert len(pair["steps"]) == 1
        with pytest.raises(ApiError) as e:
            c.run_recipe(pair["id"], show=False, levels={"level": 1000.0})
        assert (e.value.status, e.value.code) == (409, "step_unfit"), e.value.message
        assert e.value.message.endswith(": 25.69 V RMS peak as a sine: 18.17 V RMS in all, 1 W, more than the 0.75 W the 330 Ω "
                                        "load is rated for (15.73 V RMS across it). Nothing was played."), e.value.message
        s = ST.defaults()
        s["session"].update(dut="device", device="Amp", load=330.0)
        s["imd"].update(std="CCIF", mode="Single", drive="Output volts", outV=0.8124)
        assert Controller._watts_of("imd", s) == pytest.approx(0.001, rel=1e-4)
        s["imd"].update(std="SMPTE", drive="Output watts", outW=1.0)
        assert Controller._watts_of("imd", s) == pytest.approx(17 / 25)
    finally:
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


def _amp_into_330(tmp_path, parts=None):
    """A 20 dB amplifier with 2 ohm output resistance, clipping at 9 V, its 330 ohm load rated 0.02 W on the Project page
    (2.57 V RMS); the demo's stage swaps its load as the steps do."""
    from qa403.dut import OutputStage
    stage = OutputStage(r_ohm=2.0, l_h=0.0, load_ohm=330.0)
    c = controller(tmp_path, dut_gain_db=20.0, dut_clip_v=9.0, dut_knee=0.9, distortion=(1e-3, 0.0), dut_noise=4e-6, dut_out=stage)
    if parts:
        c.set_parts({"loads": parts, "dividers": []})
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 330.0, "loadWatts": 0.02}})
    c._demo_stage = stage
    confirm(c)
    return c


def _thd_into(load, volts, name=None):
    return {"name": name or f"1 kHz into {load}", "meas": "thd", "load": load, "base": "defaults", "limit": False,
            "settings": {"thd": {"drive": "Output volts", "outV": volts, "fft": 8192}}}


def test_the_load_the_project_page_named_keeps_its_rating_when_a_step_connects_it_again(tmp_path):
    """A load's rating belongs to the load. A recipe going 330 ohm, 33 ohm, then 330 ohm again used to take the 330 ohm
    load's rating from Saved loads only (none listed: none), forgetting the 0.02 W typed on the Project page that the
    confirmed hookup promised to keep: its clipping search drove the load to 120 mW (6.29 V RMS)."""
    c = _amp_into_330(tmp_path)
    rid = c.save_recipe({"name": "Load and back", "session": {"dut": "device"}, "steps": [
        _thd_into(330, 0.5), _thd_into(33, 0.2),
        {"name": "Clipping into 330", "meas": "maxout", "load": 330, "base": "defaults", "limit": None,
         "settings": {"maxout": {"fft": 16384, "freq": 1000.0, "metric": "THD+N", "mode": "One frequency", "range": "Auto",
                                 "startLevel": -30.0, "target": 1, "top": {"ceiling": True}}}}]})["id"]
    j, _ = through(c, c.run_recipe(rid))
    assert j["state"] == "done", j
    rec = c.run_record([r for r in j["results"] if r["measurement"] == "maxout"][0]["runId"])
    assert rec["settings"]["session"]["loadWatts"] == 0.02
    ch = rec["results"]["channels"]["L"]
    assert not ch["reached"] and ch["why"] == "the load's rating"
    assert 10 ** (ch["dbv"] / 20) <= 2.57                                          # never past the 20 mW (2.569 V RMS)
    assert c.get_settings()["session"]["load"] == 330.0 and c.get_settings()["session"]["loadWatts"] == 0.02
    c.shutdown()


def test_the_load_the_project_page_named_takes_the_smaller_of_its_rating_and_your_loads(tmp_path):
    """Saved loads rating 330 ohm at 0.75 W does not loosen the 0.02 W typed for the load named on the Project page: the
    smaller is the one kept, whenever a step connects it again."""
    c = _amp_into_330(tmp_path, parts=[{"ohms": 330, "watts": 0.75}, {"ohms": 33, "watts": 5}])
    rid = c.save_recipe({"name": "Load and back", "session": {"dut": "device"},
                         "steps": [_thd_into(330, 0.5), _thd_into(33, 0.2), _thd_into(330, 0.5, "1 kHz into 330 again")]})["id"]
    j, _ = through(c, c.run_recipe(rid))
    assert j["state"] == "done", j
    recs = [c.run_record(r)["settings"]["session"] for r in j["runIds"]]
    assert [(r["load"], r["loadWatts"]) for r in recs] == [(330.0, 0.02), (33.0, 5.0), (330.0, 0.02)]
    assert c.get_settings()["session"]["loadWatts"] == 0.02
    c.shutdown()


def test_a_level_past_the_named_load_s_rating_is_refused_up_front_when_a_step_connects_it_again(tmp_path):
    """The check before a run takes the rating as the run will: 3 V into the 330 ohm load rated 0.02 W (27.3 mW) after a
    step into 33 ohm is refused before anything is asked at the bench."""
    c = _amp_into_330(tmp_path)
    rid = c.save_recipe({"name": "Load and back", "session": {"dut": "device"},
                         "steps": [_thd_into(33, 0.2), _thd_into(330, 3.0)]})["id"]
    with pytest.raises(ApiError) as e:
        c.run_recipe(rid)
    assert e.value.status == 409 and e.value.code == "step_unfit" and e.value.extra.get("step") == 1
    assert "0.02 W" in e.value.message, e.value.message
    assert c.job is None or c.job.state != "waiting"
    c.shutdown()


def _noise_into(load, name):
    return {"name": name, "meas": "noise", "load": load, "base": "defaults", "limit": False, "settings": {"noise": {"fft": 8192}}}


def _lower_at_the_33_stop(c, job, watts):
    """See a recipe's job through, typing `watts` as the rating on the Project page at the stop that connects 33 ohm (the
    page still naming the 330 ohm load then); returns the job."""
    typed = False
    for _ in range(40):
        j = c.wait_job(job["id"], 60)
        if j["state"] != "waiting":
            return j
        if j["prompt"].get("load") == 33 and not typed:
            typed = True
            c.patch_settings({"session": {"loadWatts": watts}})
            assert c.get_settings()["session"]["load"] == 330.0 and c.get_settings()["session"]["loadWatts"] == watts
        c.continue_job(j["id"], by="the test")
    raise AssertionError("the sequence never ended")


def test_a_rating_lowered_by_hand_during_a_run_is_the_one_a_step_connecting_that_load_again_takes(tmp_path):
    """The person's last word on a load's rating stands. Lowered from 0.02 W to 0.01 W at the stop for the 33 ohm load,
    the 330 ohm load's rating used to come back as the 0.02 W the run began with when a step connected it again: on the
    page, in that step's record and in the hookup Continue confirmed. Raised during the run, it is still never above the
    rating the run began with (its plan was checked against that)."""
    for typed, kept in ((0.01, 0.01), (0.05, 0.02)):
        c = _amp_into_330(tmp_path / str(typed))
        rid = c.save_recipe({"name": "Load and back", "session": {"dut": "device"},
                             "steps": [_noise_into(330, "Noise into 330"), _noise_into(33, "Noise into 33"), _noise_into(330, "Noise into 330 again")]})["id"]
        j = _lower_at_the_33_stop(c, c.run_recipe(rid), typed)
        assert j["state"] == "done", j
        recs = [c.run_record(r)["settings"]["session"] for r in j["runIds"]]
        assert [(r["load"], r["loadWatts"]) for r in recs] == [(330.0, 0.02), (33.0, 0.0), (330.0, kept)]
        assert c.get_settings()["session"]["load"] == 330.0 and c.get_settings()["session"]["loadWatts"] == kept
        c.shutdown()


def test_a_rating_changed_by_hand_while_a_playing_recipe_waits_ends_it_before_anything_more_plays(tmp_path):
    """The rating is part of the hookup: changed at a stop of a recipe that plays, the run ends there (nothing more is
    played into the 330 ohm load at the rating it began with) and the page keeps the rating typed."""
    c = _amp_into_330(tmp_path)
    rid = c.save_recipe({"name": "Load and back", "session": {"dut": "device"}, "steps": [
        _thd_into(330, 0.5), _thd_into(33, 0.2),
        {"name": "Clipping into 330", "meas": "maxout", "load": 330, "base": "defaults", "limit": None,
         "settings": {"maxout": {"fft": 16384, "freq": 1000.0, "metric": "THD+N", "mode": "One frequency", "range": "Auto",
                                 "startLevel": -30.0, "target": 1, "top": {"ceiling": True}}}}]})["id"]
    j = _lower_at_the_33_stop(c, c.run_recipe(rid), 0.01)
    assert j["state"] == "failed" and "hookup" in j["error"], j
    assert [r["measurement"] for r in j["results"]] == ["thd"]                   # the first step only: nothing more played
    assert c.get_settings()["session"]["load"] == 330.0 and c.get_settings()["session"]["loadWatts"] == 0.01
    assert not c.status()["armed"]
    c.shutdown()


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
    # (0.52.0) every step but the timed rest before the power bandwidth, which measures nothing (on the unpaced simulation
    # it rests at once): a run each
    rest = [i for i, st in enumerate(c.recipe(rid)["steps"]) if st["meas"] == RC.REST]
    n = len(c.recipe(rid)["steps"]) - len(rest)
    assert len(rest) == 1 and j["recipe"]["steps"][rest[0]]["status"] == "rested"
    assert j["state"] == "done" and not j.get("error") and len(j["runIds"]) == n, (j["state"], j.get("error"), j["recipe"].get("note"))
    kept = c.recipe_runs()[-1]
    assert kept["state"] == "done" and [s["state"] for k, s in enumerate(kept["steps"]) if k not in rest] == ["done"] * n
    sweep = c.run_record(j["runIds"][4])
    assert sweep["meas"] == "tvl" and sweep["settings"]["tvl"]["toW"] == 88.92
    assert sweep["results"]["drive"]["target"] == 88.92 and sweep["results"]["drive"]["loadOhms"] == 8.0
    # the power bandwidth asked first, as ever: the amplifier and its load rest after the steps that drove them hard
    assert any("driven to" in a["text"] for a in asked) and "power bandwidth" in (j["recipe"]["before"] or "")
    c.shutdown()


@pytest.mark.parametrize("rid", ["amp-valve", "amp-solid"])
def test_an_amplifier_recipe_at_every_level_shorts_its_inputs_once_and_drives_it_to_its_limits_after_the_rounds(tmp_path, rid):
    """Round three, R3 as revised: on the demo amplifier, rated 3 W into 8 ohms (a third of it is 1 W again, and so is
    2.83 V: two rounds, 1 W and the rated 3 W), the steps that don't follow the level run once: noise and the distortion across the
    band in the first round, in the recipe's order; the level sweep to its distortion stop, the maximum output searches
    and the output impedance's load swap after the last round, so no clean round follows a clipping run. The inputs are
    shorted once, and "connect again" is asked once, right after it: the gain step of the second round, whose step
    before ran once in the first, runs without it."""
    c = controller(tmp_path, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.9)
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 8.0, "rated": 3.0, "ratedUnit": "W"}})
    confirm(c)
    steps = c.recipe(rid)["steps"]
    n = len(steps)
    hard = [i for i, st in enumerate(steps) if st["meas"] in ("maxout", "tvl")]
    follow = [i for i, st in enumerate(steps) if st["meas"] in ("thd", "fr", "imd", "xtalk")]
    first = [i for i, st in enumerate(steps) if st["meas"] in ("noise", "tvf")]
    swap = [i for i, st in enumerate(steps) if st["meas"] == "zout"]
    rest = [i for i, st in enumerate(steps) if st["meas"] == RC.REST]          # (0.52.0) the rest before the power bandwidth
    assert sorted(hard + follow + first + swap + rest) == list(range(n))
    job = c.run_recipe(rid, every=True)
    assert job["series"]["of"] == 2 and job["series"]["entries"] == ["1 W", "rated power"]
    assert [x["entry"] for x in job["series"]["skipped"]] == ["a third of rated power", "2.83 V"]
    after = sorted(hard + swap)
    # (a timed rest runs before the step after it, outside the plan: none of its own)
    assert job["series"]["once"] == [None if i in follow or i in rest else {"round": 1 if i in after else 0, "after": i in after} for i in range(n)]
    plan = [(0, i) for i in sorted(first + follow)] + [(1, i) for i in follow] + [(1, i) for i in after]
    assert c.jobs[job["id"]].plan == plan
    j, asked = through(c, job)
    assert j["state"] == "done" and not j.get("error"), (j["state"], j.get("error"), j["recipe"].get("note"))
    assert [(r["pass"], r["step"]) for r in j["results"]] == plan                 # every step ran, in that order
    texts = [a["text"] for a in asked]
    short = [k for k, t in enumerate(texts) if "Short the amplifier's inputs" in t]
    again = [k for k, t in enumerate(texts) if "Connect the analyzer's outputs to the amplifier's inputs again" in t]
    assert len(short) == 1 and again == [short[0] + 1], texts
    rows = [r for r in j["results"] if r["measurement"] == "maxout"]
    last_round = max(k for k, r in enumerate(j["results"]) if r["step"] in follow)
    assert rows and all(r["pass"] == 1 for r in rows) and j["results"].index(rows[0]) > last_round
    skipped = [e["text"] for e in c.log() if e.get("job") == j["id"] and "wasn't shown" in e["text"]]
    assert skipped == [f"Step 2, Gain and distortion at rated power: its instruction (“Connect the amplifier again: Take the shorting "
                       "plugs out. Connect the analyzer's outputs to the amplifier's inputs again.”) wasn't shown: it undoes what step 1 "
                       "changed on the bench, and that step didn't run just before it."]
    assert not any("is shown before step" in e["text"] for e in c.log() if e.get("job") == j["id"])     # never carried: it came next
    runs = [r for r in c.recipe_runs() if r["job"] == j["id"]]
    assert [r["state"] for r in runs] == ["done", "done"]
    one, two = runs[0]["steps"], runs[1]["steps"]
    assert all(one[i]["state"] == "once" and one[i]["round"] == 1 and one[i]["after"] is True for i in after)
    assert all(two[i]["state"] == "done" and two[i]["after"] is True for i in after)
    assert all(two[i]["state"] == "once" and two[i]["round"] == 0 and "after" not in two[i] for i in first)
    assert all("after" not in one[i] and "after" not in two[i] for i in follow + first if one[i]["state"] == "done")
    c.shutdown()


@pytest.mark.parametrize("rated, refused", [(10.0, "probe"), (9.7703, "level")])
def test_the_valve_amplifier_recipe_s_rated_round_asks_nothing_for_a_step_the_device_can_t_reach(tmp_path, rated, refused):
    """Round three, R3's second pass, (c), on the built-in valve amplifier recipe at every level: the demo push-pull
    amplifier gives 18.9 dB from a quiet probe and sags about 0.1 dB at its rated power. Rated 10 W, the rated round's
    gain step needs +0.15 dBV at the device by the probe's gain, past the ceiling's tenth of a dB: worked out with the
    gain the job's latest probe read into 8 Ω, nothing is asked for it (before, the gain at a third of rated power
    stood in, +0.06, the mains volts were asked for, and its probe refused it). Rated 9.77 W, the probe's gain says
    +0.05 and the sag makes it +0.15 once the level is set: its note waits until the level is set, so it isn't asked
    either. The earlier rounds ask it, and keep it with their runs."""
    c = controller(tmp_path)
    c.patch_settings({"analyzer": {"demoDevice": "Push-pull amp"}})
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 8.0, "rated": rated, "ratedUnit": "W"}})
    confirm(c)
    job = c.run_recipe("amp-valve", every=True)
    assert job["series"]["entries"] == ["1 W", "a third of rated power", "rated power"]
    note = c.recipe("amp-valve")["steps"][1]["note"]
    asked = []
    for k in range(40):
        j = c.wait_job(job["id"], 120)
        if j["state"] != "waiting":
            break
        asked.append((j["series"]["index"], j["prompt"].get("recipeStep"), j["prompt"].get("note")))
        c.continue_job(job["id"], by="the test", answer="230 V" if j["prompt"].get("note") else None)
    assert j["state"] == "done", j.get("error")
    assert [(r, s) for r, s, n in asked if n == note] == [(0, 1), (1, 1)]
    assert not any(r == 2 and s == 1 for r, s, _ in asked)
    why = c.jobs[job["id"]].couldnt[(2, 1)]
    if refused == "probe":
        assert "as the gain measured so far reads +18.88 dB" in why and why.endswith("Nothing was asked for it, and nothing played."), why
    else:
        assert "reaching it takes" in why and why.endswith("Nothing louder was played. Nothing was asked for it."), why
    runs = [r for r in c.recipe_runs() if r["job"] == j["id"]]
    assert [r["answers"] for r in runs] == [{note: "230 V"}, {note: "230 V"}, {}]
    c.shutdown()


def test_a_phono_recipe_at_every_level_puts_the_shorting_plugs_in_and_takes_them_out_once(tmp_path):
    """Round three, R3 and its second pass: the phono stage's noise step asks for shorting plugs, and the step after it
    to take them out (askAfterPrevious). The noise follows the cartridge level only in how it is read (the SNR against
    the output for it, an analysis setting): it is recorded once, in the first round, and the other round keeps a run of
    that recording referred to its own level, worked out from its own gain (a). So the plugs go in once and come out
    once, right after (the second round's "take them out" isn't shown: nothing went in). The recipe's first step's ask
    is its setup (connect the stage, as it will be used), shown in the first round only (b). The rounds run from the
    lowest cartridge level to the highest, whatever the entries' order (d). The overload search starts 6 dB under the
    cartridge level, but where a search starts doesn't change the maximum it finds: it runs once, after the last round,
    so no clean round follows it."""
    import copy
    import math
    c = controller(tmp_path, dut_gain_db=40.0, dut_clip_v=12.0, dut_knee=0.9)
    c.patch_settings({"session": {"dut": "device", "device": "Test phono stage"}})
    confirm(c)
    raw = copy.deepcopy(next(r for r in RC.canned_raw() if r["id"] == "phono-solid"))
    for k in ("id", "kind", "file", "order", "builtin"):
        raw.pop(k, None)
    raw["name"] = "Two cartridges"
    raw["levels"]["level"]["choices"].append({"id": "2.5mv", "label": "2.5 mV at 1 kHz", "short": "2.5 mV", "mv": 2.5, "dbv": -52.0})
    assert raw["steps"][2]["askAfterPrevious"] is True and "shorting plugs" in raw["steps"][1]["ask"]
    rid = c.save_recipe(raw)["id"]
    job = c.run_recipe(rid, every="level")
    assert job["series"]["of"] == 2 and job["series"]["entries"] == ["2.5 mV", "5 mV"]           # the lower level first
    assert job["series"]["once"][1] is None and job["series"]["referred"][1] == {"round": 0, "after": False}
    assert job["series"]["once"][2] is None and job["series"]["referred"][2] is None              # the response follows the level
    assert raw["steps"][4]["meas"] == "maxout" and job["series"]["once"][4] == {"round": 1, "after": True}
    j, asked = through(c, job)
    assert j["state"] == "done", (j.get("error"), j["recipe"].get("note"))
    texts = [a["text"] for a in asked]
    # the gain and loading (and a valve stage's warm-up) are said before it starts: the first stop is the plugs going in
    assert not raw["steps"][0]["ask"] and "gain and loading" in raw["before"]
    flat = Controller._flat                                                    # an ask's lines, as the prompt's text joins them
    # (each followed by what its step reads next)
    assert texts == [flat(raw["steps"][1]["ask"]) + " Then it reads: Noise & hum.",
                     flat(raw["steps"][2]["ask"]) + " Then it reads: Frequency response."], texts   # each once, the plugs out right after in
    assert [(r["pass"], r["step"]) for r in j["results"]] == [(p, i) for p in (0, 1) for i in (0, 1, 2, 3, 5)] + [(1, 4)]
    log = [e["text"] for e in c.log() if e.get("job") == j["id"]]
    assert not any("is the sequence's setup" in t for t in log) and any(t.startswith("Before it started: ") for t in log)
    assert any(t.startswith("Step 3, RIAA accuracy: its instruction") and "step 2 wasn't recorded again in this round" in t for t in log), log
    noise = [r for r in j["results"] if r["step"] == 1]
    assert "referred" not in noise[0] and noise[1]["referred"] == {"round": 0, "run": noise[0]["runId"]}
    rec, ref = c.run_record(noise[0]["runId"]), c.run_record(noise[1]["runId"])
    assert ref["recipe"]["referred"] == {"round": 0, "run": noise[0]["runId"]} and ref["recipe"]["pass"] == 1
    # each SNR against the output its own round's gain gives for its cartridge level: 2.5 mV, then 5 mV, 6 dB apart
    gains = [c.run_record(r["runId"])["results"]["channels"]["L"]["gain"] for r in j["results"] if r["step"] == 0]
    assert abs(rec["settings"]["noise"]["snrRef"] - (20 * math.log10(2.5e-3) + gains[0])) < 0.01
    assert abs(ref["settings"]["noise"]["snrRef"] - (20 * math.log10(5e-3) + gains[1])) < 0.01
    snr = [x["results"]["channels"]["L"]["snr"] for x in (rec, ref)]
    assert abs((snr[1] - snr[0]) - (ref["settings"]["noise"]["snrRef"] - rec["settings"]["noise"]["snrRef"])) < 0.01
    assert any(x["text"].startswith(f"The noise recorded in round 1 (run {noise[0]['runId']}), referred to this round's level")
               for x in ref["results"]["checks"])
    kept = [r for r in c.recipe_runs() if r["job"] == j["id"]]
    assert [s["state"] for s in kept[1]["steps"]][:3] == ["done", "done", "done"] and kept[1]["steps"][1]["referred"]["round"] == 0
    c.shutdown()


def test_the_line_stage_recipe_at_every_level_shorts_its_inputs_once_and_runs_from_the_lowest_level(tmp_path):
    """Round three, R3's second pass, as the check found it on the built-in line stage: its noise step follows the level
    only through its SNR reference, so it is recorded once, in the first round, and referred to each other round's
    level (a): the inputs are shorted once and connected again once, right after (before, once in every round). Its
    rounds run from the lowest level to the highest (d): 0.5 V, 1 V, 2 V, then 3 dB under the rated 4 V, whatever the
    entries' order (1 V, 0.5 V, 2 V, 3 dB under rated)."""
    c = controller(tmp_path, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.9)
    c.patch_settings({"session": {"dut": "device", "device": "Test line stage", "load": 10000.0, "rated": 4.0, "ratedUnit": "V"}})
    confirm(c)
    job = c.run_recipe("line-solid", every=True)
    assert job["series"]["entries"] == ["0.5 V", "1 V", "2 V", "3 dB under rated"]
    assert job["series"]["once"][0] is None and job["series"]["referred"][0] == {"round": 0, "after": False}
    j, asked = through(c, job)
    assert j["state"] == "done" and not j["recipe"].get("note"), (j.get("error"), j["recipe"].get("note"))
    texts = [a["text"] for a in asked]
    short = [k for k, t in enumerate(texts) if "Short the stage's inputs" in t]
    again = [k for k, t in enumerate(texts) if t.startswith("Connect the stage again: Take the shorting plugs out. Connect the "
                                                             "analyzer's outputs to the stage's inputs again. Then it reads: ")]
    assert len(short) == 1 and again == [short[0] + 1], texts
    noise = [r for r in j["results"] if r["step"] == 0]
    assert [r["pass"] for r in noise] == [0, 1, 2, 3] and all(r["referred"]["run"] == noise[0]["runId"] for r in noise[1:])
    assert [c.run_record(r["runId"])["settings"]["noise"]["snrRef"] for r in noise] == pytest.approx([-6.02, 0.0, 6.02, 9.04], abs=0.01)
    c.shutdown()


@pytest.mark.parametrize("rid,session,entries", [
    ("line-valve", {"load": 10000.0, "rated": 4.0, "ratedUnit": "V"}, ["0.5 V", "1 V", "2 V", "3 dB under rated"]),
    ("headphone-valve", {"load": 32.0, "rated": 100.0, "ratedUnit": "mW"}, ["1 mW", "10 mW", "1 V"]),
    ("headphone-solid", {"load": 32.0, "rated": 100.0, "ratedUnit": "mW"}, ["1 mW", "10 mW", "1 V"])])
def test_the_built_in_noise_steps_are_recorded_once_in_a_run_at_every_level(tmp_path, rid, session, entries):
    """Round three, R3's second pass, (a) and (d): the other line and headphone recipes plan their noise step as the line
    stage's (recorded in the first round, referred to in every other), and their rounds from the lowest level to the
    highest (1 mW into 32 Ω is 0.179 V, 10 mW 0.566 V, then 1 V)."""
    c = controller(tmp_path, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.9)
    c.patch_settings({"session": dict({"dut": "device", "device": "Test device"}, **session)})
    confirm(c)
    job = c.run_recipe(rid, every=True)
    try:
        assert job["series"]["entries"] == entries
        assert job["series"]["once"][0] is None and job["series"]["referred"][0] == {"round": 0, "after": False}
        assert [r for r, i in c.jobs[job["id"]].plan if i == 0] == list(range(len(entries)))
    finally:
        c.cancel_job(job["id"])
        c.wait_job(job["id"], 60)
        c.shutdown()


def test_an_amplifier_recipe_at_every_level_runs_its_rounds_from_the_lowest_level_to_rated_power(tmp_path):
    """Round three, R3's second pass, (d), as the check found it: rated 5 W into 4 Ω, where 2.83 V isn't 1 W, the rounds ran
    in the entries' order, the rated power round before the 2.83 V one. They run from the lowest level to the highest,
    as the project works them out (1 W is 2 V into 4 Ω, a third of the rating 2.58 V, then 2.83 V, then rated power,
    4.47 V), so no clean round follows a round at rated power: in the preview, the job and its first round."""
    c = controller(tmp_path, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.9)
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 4.0, "rated": 5.0, "ratedUnit": "W", "ratedLoad": 4.0}})
    confirm(c)
    order = ["1 W", "a third of rated power", "2.83 V", "rated power"]
    assert [x["entry"] for x in c.recipe_levels("amp-solid")["series"]["order"]] == order
    assert [x["entry"] for x in c.state()["recipeSeries"]["amp-valve"]["order"]] == order
    job = c.run_recipe("amp-solid", every=True)
    try:
        assert job["series"]["entries"] == order and job["recipe"]["levels"]["level"] == "1 W"
        assert [c.jobs[job["id"]].passes[r]["levelText"]["level"] for r in range(4)] == order
    finally:
        c.cancel_job(job["id"])
        c.wait_job(job["id"], 60)
        c.shutdown()


def test_a_sweep_top_the_analyzer_s_inputs_set_says_so_where_the_sweep_reached_it(tmp_path):
    """Round three, R11: where {"inputMax": true} comes out below the recipe's own cap (sixteen times a 50 W rating is
    800 W; the inputs allow 88.9 W into 8 ohms), the step's summary, its row in the job and the recipe run, and a check
    on the run say what capped the sweep, and that a divider would reach further; where the cap comes first (a 2 W
    amplifier: 31.7 W), nothing is said. A sweep stopped short of its top (its distortion stop, an overload, the ceiling)
    isn't capped by the inputs, and says nothing of them."""
    from app import engine as E
    c = controller(tmp_path, dut_gain_db=30.0, dut_clip_v=60.0, dut_knee=0.9)
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 8.0, "rated": 50.0, "ratedUnit": "W"}})
    rid = c.save_recipe({"name": "Sweep to the inputs", "session": {"dut": "device"}, "steps": [
        {"meas": "tvl", "name": "Distortion against power", "limit": False,
         "settings": {"tvl": {"drive": "Output watts", "plan": "Steps", "fromW": 10.0, "step": 6.0, "stopAt": "Off", "fft": 8192,
                              # the top in volts too, not played while the drive is in watts: the words are the watts top's
                              "toV": {"inputMax": True, "dB": -6.0}, "toW": {"inputMax": True, "dB": -0.5, "rated": 12.0}}}}]}, None, "replace")["id"]
    words = "sweep top 26.7 V (88.9 W): the analyzer's 40 V peak input; a divider in Signal path reaches further"
    confirm(c)
    j, _ = through(c, c.run_recipe(rid))
    assert j["state"] == "done", j.get("error")
    rec = c.run_record(j["runIds"][0])
    assert rec["settings"]["tvl"]["toW"] == 88.92 and rec["results"]["summary"].endswith(" · " + words)
    # (each check also says what it bears on, beside its words)
    assert {"level": "ok", "text": "S" + words[1:] + "."} in [{"level": x["level"], "text": x["text"]} for x in rec["results"]["checks"]]
    assert j["results"][0]["summary"].endswith(words) and c.recipe_runs()[-1]["steps"][0]["summary"].endswith(words)
    assert E.ANALYSE["tvl"](c.session.raw(j["runIds"][0]), rec["settings"])["summary"].endswith(words)     # analysed again: the same
    c.patch_settings({"session": {"rated": 2.0}})                    # sixteen times 2 W, 31.7 W, comes first: the recipe's own cap
    confirm(c)
    j, _ = through(c, c.run_recipe(rid))
    rec = c.run_record(j["runIds"][0])
    assert rec["settings"]["tvl"]["toW"] == 31.69 and "sweep top" not in rec["results"]["summary"]
    assert not any("peak input" in x["text"] for x in rec["results"]["checks"])
    c.shutdown()
    top = {"volts": 26.67, "watts": 88.92, "extDb": -20.0, "sweep": True, "peakV": 40.0}
    checks, tail = E.step_notes({"inputTop": top})
    assert tail == " · sweep top 26.7 V (88.9 W): the analyzer's 40 V peak input; a larger divider in Signal path reaches further"
    for stopped in ({"stopped": "THD+N reached 3 % at step 9"}, {"note": "The sweep's last step aims at 40 W"}, {"cancelled": True}):
        assert E.step_notes(dict(stopped, inputTop=top)) == ([], "")
    checks, tail = E.step_notes({"inputTop": dict(top, watts=None, sweep=False, extDb=0.0)})
    assert tail == " · level 26.7 V: the analyzer's 40 V peak input; a divider in Signal path reaches further"
    # the top step kept (aimed at 26.67 V, 28.52 dBV), the words said; left out of the curve (its block didn't hold the
    # tone), the sweep's highest reading is a step short of the top and nothing is said of it
    reached = [{"target": 16.52}, {"target": 22.52}, {"target": 28.52}]
    assert E.step_notes({"inputTop": top, "steps": reached})[1].startswith(" · sweep top 26.7 V")
    short = {"inputTop": top, "steps": reached[:2], "missing": [{"dbv": 1.0, "target": 28.52, "why": "no tone"}]}
    assert E.step_notes(short) == ([], "")


@pytest.mark.parametrize("rid", ["amp-valve", "amp-solid"])
def test_an_amplifier_recipe_into_8_ohms_with_a_4_ohm_step_plays_the_same_power_into_both(tmp_path, rid):
    """R1 of the outside review (17 Nov 2026, a safety fault): a level taken from a rating in watts is that power into
    whatever load a step connects. End to end on the demo amplifier rated 12 W into 8 Ω, at a third of the rated power:
    the built-in recipe as it is, into 8 Ω, then its level-following steps again after a step that connects 4 Ω. A
    third is 4 W into each (5.66 V, then 4 V: before, 5.66 V into 4 Ω, 8 W), half the rated power across the band 6 W
    into each, and the level sweep's cap of four (or sixteen) times the rating that power into 4 Ω as into 8 Ω, where
    the inputs' limit doesn't come first; the S/N is still against the rating's own voltage, and the rating still reads
    "12 W into 8 Ω"."""
    import copy
    import math
    c = controller(tmp_path, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.9)
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 8.0, "rated": 12.0, "ratedUnit": "W"}})
    confirm(c)
    raw = c.recipe(rid, raw=True)
    mine = {k: copy.deepcopy(raw[k]) for k in ("device", "about", "needs", "session", "levels", "steps") if k in raw}
    again = {"thd": "Gain and distortion at {level} into 4 Ω", "tvf": "Half the rated power across the band into 4 Ω",
             "tvl": "Distortion against power into 4 Ω"}
    for i, m in enumerate(again):
        st = copy.deepcopy(next(x for x in raw["steps"] if x["meas"] == m))
        st.pop("askAfterPrevious", None)                                    # the copy asks nothing, so it undoes nothing
        mine["steps"].append(dict(st, name=again[m], ask="", load=4.0 if i == 0 else None))
    mine["name"] = f"{raw['name']}, then into 4 Ω"
    saved = c.save_recipe(mine)
    rest = [i for i, st in enumerate(mine["steps"]) if st["meas"] == RC.REST]   # (0.52.0) a timed rest: no run of its own
    n = len(mine["steps"]) - len(rest)
    j, asked = through(c, c.run_recipe(saved["id"], levels={"level": "third"}))
    assert j["state"] == "done" and not j.get("error") and len(j["runIds"]) == n, (j["state"], j.get("error"), j["recipe"].get("note"))
    assert [s["state"] for k, s in enumerate(c.recipe_runs()[-1]["steps"]) if k not in rest] == ["done"] * n
    assert any("Connect the 4 Ω load" in a["text"] for a in asked)
    recs = [c.run_record(x) for x in j["runIds"]]
    by = {(r["meas"], r["settings"]["session"]["load"]): r for r in recs if r["meas"] in again}
    assert by[("thd", 8.0)]["settings"]["thd"]["outW"] == by[("thd", 4.0)]["settings"]["thd"]["outW"] == 4.0
    for load in (8.0, 4.0):                                                  # 4 W into each, as played
        assert by[("thd", load)]["results"]["channels"]["L"]["watts"] == pytest.approx(4.0, rel=0.05), load
    assert by[("tvf", 8.0)]["settings"]["tvf"]["outW"] == by[("tvf", 4.0)]["settings"]["tvf"]["outW"] == 6.0
    times = 10 ** (12.0 / 10) if rid == "amp-valve" else 10 ** (6.0 / 10)    # sixteen times the rating, or four
    top8, top4 = by[("tvl", 8.0)]["settings"]["tvl"]["toW"], by[("tvl", 4.0)]["settings"]["tvl"]["toW"]
    inputs8, inputs4 = 88.92, 177.8                                          # 0.5 dB under the inputs' 40 V peak into each load
    assert top8 == pytest.approx(min(12.0 * times, inputs8), abs=0.02) and top4 == pytest.approx(min(12.0 * times, inputs4), abs=0.02)
    assert top4 < 12.0 * times * 2 * 0.99                                    # never the rating's voltage into 4 Ω (twice the power)
    noise = next(r for r in recs if r["meas"] == "noise")
    assert noise["settings"]["noise"]["snrRef"] == pytest.approx(round(10 * math.log10(12.0 * 8.0), 3), abs=0.001)
    assert noise["results"]["rated"] == "12 W into 8 Ω" and c.settings["session"]["ratedLoad"] == 8.0
    c.shutdown()


def _demo(tmp_path, device=None, dut="device"):
    """A demo controller with its own config folder, on a simulated device of the demo (None: the loopback)."""
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Outcomes", {"dut": dut})
    c.connect()
    c.patch_settings({"analyzer": dict({"settle": 0.1}, **({"demoDevice": device} if device else {}))})
    return c


def test_a_step_run_at_more_than_one_level_fails_if_any_of_them_failed_and_stops_where_it_says(tmp_path):
    """A step that nests a second level (Nested sweep levels) makes a run at each: it is graded on every one of them (a fail at one is the step's fail, and onFail stop stops there), and its
    result names each level's, never only the last's."""
    c = _demo(tmp_path, "Push-pull amp")
    c.patch_settings({"session": {"load": 8.0}})
    confirm(c)
    r = c.save_recipe({"name": "Nest check", "session": {"dut": "device"},
                       "steps": [{"name": "Band sweep", "meas": "tvf", "limit": -50, "onFail": "stop", "settings": {"tvf": {
                                     "drive": "Generator", "level": -20.0, "nest": "0", "pts": "1", "start": 1000.0, "stop": 2000.0, "fft": 16384}}},
                                 {"name": "Then distortion", "meas": "thd", "settings": {"thd": {"drive": "Generator", "level": -20.0}}}]})
    j, _ = through(c, c.run_recipe(r["id"], show=False))
    rows = [x for x in j["results"] if x["step"] == 0]
    assert [x["verdict"]["pass"] for x in rows] == [False, True]          # +0 dBV clips the amplifier, -20 dBV doesn't
    assert not any(x["step"] == 1 for x in j["results"])                  # stopped after the step, as the recipe says
    assert "Stopped after step 1" in j["recipe"]["note"]
    kept = c.recipe_runs()[-1]
    st = kept["steps"][0]
    assert kept["state"] == "stopped" and st["pass"] is False and kept["failed"] == 1 and kept["passed"] == 0
    assert st["runs"] == [x["runId"] for x in rows] and st["runId"] == rows[-1]["runId"]
    assert st["summary"].startswith("+0 dBV: ") and "; -20 dBV: " in st["summary"]
    assert kept["steps"][1]["state"] == "not run"
    c.shutdown()


def test_a_step_that_passed_inside_its_margin_is_kept_marginal(tmp_path):
    """A step whose run passed inside a margin (a limit on the Gain reading, ±0.1 dB with 0.5 dB of margin, on a
    loopback) is kept marginal, as its run's own page heads it; counted among the passed, and as marginal."""
    c = _demo(tmp_path, dut="none")
    confirm(c)
    c.set_limit_rules([{"meas": "thd", "reading": "Gain", "min": -0.1, "max": 0.1, "margin": 0.5}])
    r = c.save_recipe({"name": "Marginal check", "steps": [
        {"name": "Distortion", "meas": "thd", "limit": -60, "settings": {"thd": {"drive": "Generator", "level": -10.0}}},
        {"name": "Pass or fail only", "meas": "thd", "limit": -60, "marginal": False, "settings": {"thd": {"drive": "Generator", "level": -10.0}}}]})
    j, _ = through(c, c.run_recipe(r["id"], show=False))
    assert j["results"][0]["verdict"]["marginal"] is True
    kept = c.recipe_runs()[-1]
    assert [(s["pass"], s.get("marginal")) for s in kept["steps"]] == [(True, True), (True, None)]
    assert kept["passed"] == 2 and kept["marginal"] == 1 and kept["failed"] == 0
    c.shutdown()


def test_a_step_keeps_its_run_s_warnings(tmp_path):
    """The warnings a step's run carries (its checks at warn or bad) go with the step in the kept recipe run, so the card
    can say them: here an amplifier's output read on an input range too low for it, which clips."""
    c = controller(tmp_path, dut_gain_db=20.0)
    c.patch_settings({"session": {"dut": "device", "device": "Test amplifier", "load": 8.0}})
    confirm(c)
    r = c.save_recipe({"name": "Too low a range", "steps": [
        {"name": "Clipped", "meas": "thd", "settings": {"thd": {"drive": "Generator", "level": -10.0, "range": 0, "fft": 8192}}}]})
    j, _ = through(c, c.run_recipe(r["id"], show=False))
    run_checks = [x for x in j["results"][0]["checks"] if x["level"] in ("warn", "bad")]
    assert any("input clipped" in x["text"] for x in run_checks)
    st = c.recipe_runs()[-1]["steps"][0]
    assert st["checks"] == [{"level": x["level"], "text": x["text"]} for x in run_checks]
    c.shutdown()


def test_a_noise_step_graded_on_its_s_n_never_takes_the_project_s_noise_level_for_its_floor(tmp_path):
    """The project's noise limit is a level in dBV while its page grades the level (Noise at most −110 dBV): a step that
    grades the S/N and leaves its limit to the project isn't graded against it (an S/N of at least −110 dB passes every
    device), and reads no limit. Where the page grades the S/N too, the project's limit is an S/N floor, and is taken."""
    c = _demo(tmp_path, dut="none")
    confirm(c)
    c.patch_settings({"limits": {"on": True}})                            # the project's limits shown: taken where they fit
    snr = {"name": "Noise as S/N", "meas": "noise", "settings": {"noise": {"grade": "S/N against the reference", "snrRef": 0.0}}}
    r = c.save_recipe({"name": "S/N, the project's limit", "steps": [snr]})
    j, _ = through(c, c.run_recipe(r["id"], show=False))
    assert c.get_settings()["limits"]["noise"] == -110.0
    assert j["results"][0]["verdict"] is None
    st = c.recipe_runs()[-1]["steps"][0]
    assert st["pass"] is None and st["graded"] is True                    # the card's "No limit"
    # the page grading the S/N, its limit an S/N floor: the step takes it
    c.patch_settings({"noise": {"grade": "S/N against the reference"}, "limits": {"noise": 130.0}})
    j, _ = through(c, c.run_recipe(r["id"], show=False))
    v = j["results"][0]["verdict"]
    assert v["limit"] == 130.0 and v["atLeast"] is True and v["pass"] is False
    # and the other way about: a step grading the level, with the page's limit an S/N floor, isn't graded against it
    lvl = c.save_recipe({"name": "Level, the project's limit", "steps": [{"name": "Noise level", "meas": "noise", "settings": {"noise": {"grade": "Level"}}}]})
    c.patch_settings({"noise": {"grade": "S/N against the reference"}, "limits": {"noise": 90.0}})
    j, _ = through(c, c.run_recipe(lvl["id"], show=False))
    assert j["results"][0]["verdict"] is None
    c.shutdown()


def test_a_noise_step_after_one_that_switched_the_grade_never_takes_the_project_s_floor_for_a_level(tmp_path):
    """The project's noise limit means what the page graded by when it was set, not what the step before left the page
    grading: an S/N floor of 90 dB, a step that switches the page to the level, and a step after it that leaves the grade
    and the limit as the page stands: neither is graded "noise at most 90 dBV". A limit a step sets itself, on the level,
    is a level, and the step after it takes it."""
    c = _demo(tmp_path, dut="none")
    confirm(c)
    c.patch_settings({"noise": {"grade": "S/N against the reference", "snrRef": 0.0}, "limits": {"noise": 90.0, "on": True}})
    r = c.save_recipe({"name": "Level, then as it stands", "steps": [
        {"name": "Noise level", "meas": "noise", "settings": {"noise": {"grade": "Level"}}},
        {"name": "As the page stands", "meas": "noise", "settings": {"noise": {"avg": 2}}}]})
    j, _ = through(c, c.run_recipe(r["id"], show=False))
    assert [x["verdict"] for x in j["results"]] == [None, None]
    assert c.get_settings()["noise"]["grade"] == "Level" and c.get_settings()["limits"]["noise"] == 90.0
    assert [(s["pass"], s["graded"]) for s in c.recipe_runs()[-1]["steps"]] == [(None, True), (None, True)]
    # a level limit set by a step on the level: the step after it, grading the level as the page stands, takes it
    c.patch_settings({"noise": {"grade": "S/N against the reference"}, "limits": {"noise": 90.0}})
    r = c.save_recipe({"name": "Level with a limit, then as it stands", "steps": [
        {"name": "Noise level", "meas": "noise", "limit": -100.0, "settings": {"noise": {"grade": "Level"}}},
        {"name": "As the page stands", "meas": "noise", "settings": {"noise": {"avg": 2}}}]})
    j, _ = through(c, c.run_recipe(r["id"], show=False))
    v = [x["verdict"] for x in j["results"]]
    assert v[0]["limit"] == -100.0 and v[1]["limit"] == -100.0 and v[1]["atLeast"] is False
    c.shutdown()


def test_the_project_keeps_what_its_noise_limit_was_set_as_across_runs_and_a_grade_switched_since(tmp_path):
    """What the project's noise limit was set as lasts beyond one run: an S/N floor of 90 dB, a run whose step switches the
    page to the level (No limit), and the same recipe run again with nothing touched in between: still No limit, never
    "noise at most 90 dBV". The same where the grade was switched by hand after the floor was set, and in the project
    opened again. Setting the limit by hand while the page grades the level makes it a level, and a level step takes it."""
    c = _demo(tmp_path, dut="none")
    confirm(c)
    c.patch_settings({"noise": {"grade": "S/N against the reference", "snrRef": 0.0}, "limits": {"noise": 90.0, "on": True}})
    r = c.save_recipe({"name": "Level, then as it stands", "steps": [
        {"name": "Noise level", "meas": "noise", "settings": {"noise": {"grade": "Level"}}},
        {"name": "As the page stands", "meas": "noise", "settings": {"noise": {"avg": 2}}}]})
    for _ in range(2):                                 # run again: the page left grading the level, its limit still 90
        j, _x = through(c, c.run_recipe(r["id"], show=False))
        assert [x["verdict"] for x in j["results"]] == [None, None]
        assert [(s["pass"], s["graded"]) for s in c.recipe_runs()[-1]["steps"]] == [(None, True), (None, True)]
    assert c.get_settings()["noise"]["grade"] == "Level" and c.get_settings()["limits"]["noise"] == 90.0
    # the floor set by hand, then the grade switched by hand, the limit untouched: still a floor
    lvl = c.save_recipe({"name": "Level", "steps": [{"name": "Noise level", "meas": "noise", "settings": {"noise": {"grade": "Level"}}}]})
    c.patch_settings({"noise": {"grade": "S/N against the reference"}, "limits": {"noise": 80.0}})
    c.patch_settings({"noise": {"grade": "Level"}})
    j, _x = through(c, c.run_recipe(lvl["id"], show=False))
    assert j["results"][0]["verdict"] is None
    # and in the project opened again
    where = c.project_info()["path"]
    c.shutdown()
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.open_project(where)
    c.connect()
    confirm(c)
    j, _x = through(c, c.run_recipe(lvl["id"], show=False))
    assert j["results"][0]["verdict"] is None
    # set by hand while the page grades the level: a level in dBV, and the level step takes it
    c.patch_settings({"limits": {"noise": -100.0}})
    j, _x = through(c, c.run_recipe(lvl["id"], show=False))
    v = j["results"][0]["verdict"]
    assert v["limit"] == -100.0 and v["atLeast"] is False and v["pass"] is True
    c.shutdown()



def test_undo_and_redo_put_back_what_the_noise_limit_was_set_as_with_it(tmp_path):
    """Undo putting the noise limit back puts back what it was set as: an S/N floor of 90 dB set by hand, the grade
    switched to the level, a level of −100 dBV set, then Undo: the 90 is a floor again, and a level step that leaves its
    limit to the project reads No limit, never "noise at most 90 dBV". Redo brings the −100 dBV ceiling back as a level."""
    c = _demo(tmp_path, dut="none")
    confirm(c)
    c.patch_settings({"noise": {"grade": "S/N against the reference", "snrRef": 0.0}})
    c.patch_settings({"limits": {"noise": 90.0, "on": True}})
    c.patch_settings({"noise": {"grade": "Level"}})
    c.patch_settings({"limits": {"noise": -100.0}})
    lvl = c.save_recipe({"name": "Level", "steps": [{"name": "Noise level", "meas": "noise", "settings": {"noise": {"grade": "Level"}}}]})
    c.undo()
    assert c.get_settings()["noise"]["grade"] == "Level" and c.get_settings()["limits"]["noise"] == 90.0
    j, _x = through(c, c.run_recipe(lvl["id"], show=False))
    assert j["results"][0]["verdict"] is None
    c.redo()
    assert c.get_settings()["limits"]["noise"] == -100.0
    j, _x = through(c, c.run_recipe(lvl["id"], show=False))
    v = j["results"][0]["verdict"]
    assert v["limit"] == -100.0 and v["atLeast"] is False
    c.shutdown()


def test_a_closed_projects_noise_limit_and_what_it_was_set_as_stay_out_of_a_new_one(tmp_path):
    """The settings stay on when a project is closed, and with them what its noise limit was set as: an S/N floor of
    90 dB, the grade switched to the level by hand. A new project takes neither (0.59.0): its limit is the default, set as
    a level, and a level step that leaves its limit to the project is judged by it, never by "noise at most 90 dBV"."""
    c = _demo(tmp_path, dut="none")
    c.patch_settings({"noise": {"grade": "S/N against the reference", "snrRef": 0.0}})
    c.patch_settings({"limits": {"noise": 90.0, "on": True}})
    c.patch_settings({"noise": {"grade": "Level"}})
    c.close_project()
    assert c.get_settings()["limits"]["noise"] == 90.0 and c._no_project["noiseLimitAs"] == {"limit": 90.0, "level": False}
    c.new_project("Next", {"dut": "none"})
    c.patch_settings({"limits": {"on": True}})                            # limits start off in a new project
    confirm(c)
    assert c.get_settings()["noise"]["grade"] == "Level" and c.get_settings()["limits"]["noise"] == -110.0
    assert c.session.data["noiseLimitAs"] == {"limit": -110.0, "level": True}
    lvl = c.save_recipe({"name": "Level", "steps": [{"name": "Noise level", "meas": "noise", "settings": {"noise": {"grade": "Level"}}}]})
    j, _x = through(c, c.run_recipe(lvl["id"], show=False))
    assert j["results"][0]["verdict"] is not None
    c.shutdown()


def test_the_change_summary_marks_no_effect_only_where_the_step_s_own_settings_make_it_so():
    """'No effect as set' is said where the app's defaults, which every step starts from, and the step's own settings leave
    the setting unused. `base`, of a file before 0.57.0, changes nothing."""
    def mark(st):
        e = next(x for x in RC.changes(RC.check({"name": "x", "steps": [st]}))["fromDefaults"] if x["key"] == "outV")
        return e["inEffect"], e["text"].endswith(" · No effect as set)")
    assert mark({"meas": "thd", "settings": {"thd": {"outV": 2.0}}}) == (False, True)                          # the default's drive: Generator
    assert mark({"meas": "thd", "base": "page", "settings": {"thd": {"outV": 2.0, "drive": "Generator"}}}) == (False, True)
    assert mark({"meas": "thd", "base": "defaults", "settings": {"thd": {"outV": 2.0}}}) == (False, True)       # the defaults' drive: Generator
    assert mark({"meas": "thd", "base": "page", "settings": {"thd": {"outV": 2.0, "drive": "Output volts"}}}) == (True, False)


def test_every_built_in_step_name_is_whole_and_says_what_it_measures():
    """A step's name is cut to 80 characters when a recipe is checked: a built-in name never is (the analyzer's first
    step lost its last word). The amplifiers' noise step names the reference it falls back to with no rating given, as
    their across-the-band step does; the power bandwidth's instruction doesn't promise octaves the sample rate and band can't read."""
    for raw in RC.canned_raw():
        for st in raw["steps"]:
            assert len(st["name"]) <= 80, (raw["id"], st["name"])
            assert len(st.get("ask") or "") <= 300, (raw["id"], st["name"])
    by = {r["id"]: r for r in RC.canned_raw()}
    assert by["analyzer"]["steps"][0]["name"].endswith("the inputs' settling")
    for rid in ("amp-solid", "amp-valve"):
        noise = by[rid]["steps"][0]
        assert noise["settings"]["noise"]["snrRef"]["else"] == pytest.approx(9.03) and noise["name"].endswith("(2.83 V if none is given)")
        pb = next(st for st in by[rid]["steps"] if st["name"] == "Power bandwidth")
        # the rate alone doesn't reach the top octaves: the band must be widened too, and the ask says so (and so does
        # the recipe's before)
        assert "10 and 20 kHz need 96 or 192 kHz and a band past 20 kHz, 20 Hz – 80 kHz for both" in pb["ask"]
        assert "10 and 20 kHz need 96 or 192 kHz and a band past 20 kHz, 20 Hz – 80 kHz for both" in by[rid]["before"]


def test_no_built_in_step_reads_or_grades_by_what_another_built_in_left():
    """A built-in recipe reads and grades the same whichever built-in ran before it (a new project carries the pages
    too): Check the analyzer graded its noise as an S/N after a device recipe, the line recipes read their response
    against the RIAA curve after a phono one, and the device recipes read every range's floor after Check the analyzer.
    For each built-in X, the pages as X's steps leave them (the session put back: the load a step connects is the
    project's by design); every step of every other built-in but the quick check (whose steps take each page as it
    stands) is worked out there and on a fresh page: no run or analysis setting that counts on either side may differ.
    The mains frequency and the external gains are facts of the bench, which no step should put back."""
    import copy
    fresh = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "load": 8.0, "loadWatts": 0.0, "rated": 10.0,
                                                           "ratedUnit": "W", "ratedLoad": 8.0}})
    prior = {"gainDb": 20.0, "gainTopDb": 20.0}
    bench = {("noise", "mains"), ("noise", "extGain"), ("thd", "extGain")}

    def steps(raw):
        return LV.apply(raw, None)["steps"] if raw.get("levels") else raw["steps"]

    def run(s, st):                                                      # the settings a step runs with, as the job works them out
        if st.get("load") is not None:
            s = LV.with_load(s, st["load"])
        if st.get("base") == "defaults":
            s = ST.validate_patch(s, RC.defaults_patch(st["meas"]))
        p = RC.step_patch(st, s, prior)
        if st.get("limit") not in (None, False):
            p = dict(p, limits={st["meas"]: st["limit"], "on": True})
        return ST.validate_patch(s, p)

    raws = {r["id"]: r for r in RC.canned_raw()}
    left = {}
    for x, raw in raws.items():
        s = copy.deepcopy(fresh)
        for st in steps(raw):
            s = run(s, st)
        left[x] = dict(s, session=copy.deepcopy(fresh["session"]))
    leaks = []
    for y, raw in raws.items():
        if y == "quick":
            continue
        for i, st in enumerate(steps(raw)):
            m = st["meas"]
            if m == RC.REST:                           # (a timed rest sets nothing)
                continue
            own = run(copy.deepcopy(fresh), st)[m]
            for x, s in left.items():
                if x == y:
                    continue
                after = run(copy.deepcopy(s), st)[m]
                for k, f in ST.SCHEMA[m].items():
                    if f.kind not in ("run", "analysis") or (m, k) in bench or own.get(k) == after.get(k):
                        continue
                    if f.relevant is None or f.relevant(own) or f.relevant(after):
                        leaks.append(f"{y} step {i + 1} ({st['name']}) {m}.{k}: {after.get(k)!r} after {x}, {own.get(k)!r} fresh")
    assert not leaks, "\n".join(leaks)


@pytest.mark.parametrize("rate,band,left", [(48000, "20-20k", ["10 kHz", "20 kHz"]), (96000, "20-20k", ["10 kHz", "20 kHz"]),
                                             (96000, "20-80k", []), (192000, "20-80k", [])])
def test_the_power_bandwidth_step_reaches_its_top_octaves_as_its_ask_says(rate, band, left):
    """The Power bandwidth step's ask: 10 and 20 kHz need 96 or 192 kHz and a band past 20 kHz, 20-80k for both. A higher
    rate alone (the step leaves the band to the page, 20-20k by default) still leaves them out."""
    from app import engine as E, maxout as MO
    from qa403 import QA403
    st = next(x for x in next(r for r in RC.canned_raw() if r["id"] == "amp-solid")["steps"] if x["name"] == "Power bandwidth")
    g = dict(st["settings"]["maxout"], top=17.0, fft=8192, band=band)
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=12.0)
    qa = QA403(fake, relock_s=0, sample_rate=rate)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "Test amp", "load": 8.0}, "analyzer": {"rate": rate}, "maxout": g})
    r = MO.analyse(MO.acquire(E.Ctx(qa, s)), s)
    said = r["summary"].split(" · left out: ")[1].split(" (")[0].split(", ") if " · left out: " in r["summary"] else []
    assert said == left, r["summary"]


def test_the_change_summary_against_the_original_states_a_limit_with_its_unit():
    def said(o, d):
        return [x["text"] for x in RC._pair_changes(o, d) if x["field"] == "limit"]
    assert said({"meas": "thd", "limit": -80}, {"meas": "thd", "limit": -70}) == ["Limit: −70 dB (Was: −80 dB)"]
    assert said({"meas": "wave", "limit": 10}, {"meas": "wave", "limit": 5}) == ["Limit: 5 % (Was: 10 %)"]
    snr = {"noise": {"grade": "S/N against the reference"}}
    assert said({"meas": "noise", "limit": -110}, {"meas": "noise", "limit": 90, "settings": snr}) == ["Limit: 90 dB (Was: −110 dBV)"]
    assert said({"meas": "thd", "limit": None}, {"meas": "thd", "limit": False}) == ["Limit: not checked (Was: the project’s)"]


def _wired_device(tmp_path):
    """A 6 dB device with 2 ohm output resistance into its 32 ohm load, wired balanced on both channels, the hookup confirmed."""
    from qa403.dut import OutputStage
    stage = OutputStage(r_ohm=2.0, l_h=0.0, load_ohm=32.0)
    c = controller(tmp_path, dut_gain_db=6.0, dut_out=stage)
    c.patch_settings({"session": {"dut": "device", "device": "Test device", "load": 32.0}})
    c._demo_stage = stage
    confirm(c)
    return c


def _thd_wired(name, path, level=-20.0):
    return {"name": name, "meas": "thd", "base": "defaults", "limit": False,
            "settings": {"thd": {"drive": "Generator", "level": level, "fft": 8192}, "path": path}}


def test_a_step_that_sets_the_wiring_it_needs_stops_for_it_and_continue_confirms_it(tmp_path):
    """A recipe whose steps set the wiring they need (path, as docs/api.md offers: both channels, then the left alone)
    used to fail at every other step, its own path withdrawing the hookup ("confirm the hookup, then run the recipe
    again", which could never help). It stops before the step whose hookup is another, the outputs off, saying what
    changes and the new hookup's own lines, and the Continue is the person's word for it: the run goes through."""
    c = _wired_device(tmp_path)
    rid = c.save_recipe({"name": "Wiring by step", "session": {"dut": "device"},
                         "steps": [_thd_wired("Both channels", {"chan": "Both"}), _thd_wired("Left alone", {"chan": "Left"})]})["id"]
    j, asked = through(c, c.run_recipe(rid, show=False))
    assert j["state"] == "done", (j.get("error"), j["recipe"].get("note"))
    assert [(a["step"], a["recipeStep"]) for a in asked] == [("wiring", 1)], asked
    text = asked[0]["text"]
    assert text.startswith("Change the wiring for this step: the channels, from both to left.")
    assert text.endswith(" Then it reads: Level & distortion.")
    assert "OUT L+" in text and "OUT R" not in text, text
    kept = c.recipe_runs()[-1]
    assert kept["state"] == "done" and [s["state"] for s in kept["steps"]] == ["done", "done"]
    assert c.get_settings()["path"]["chan"] == "Left"
    assert [c.run_record(r)["settings"]["path"]["chan"] for r in j["runIds"]] == ["Both", "Left"]
    log = [e for e in c.log(everything=True) if e.get("job") == j["id"] and e.get("kind") == "hookup"]
    assert any(e["text"].startswith("Wiring changed during Wiring by step, for step 2 (the channels, from both to left)") for e in log)
    assert not c.hookup_info()["confirmed"]                 # as after any stop: withdrawn at the run's end
    # again, the hookup confirmed for the left channel alone: the first step stops to have both wired, and the run goes through
    confirm(c)
    j, asked = through(c, c.run_recipe(rid, show=False))
    assert j["state"] == "done", (j.get("error"), j["recipe"].get("note"))
    assert [(a["step"], a["recipeStep"]) for a in asked] == [("wiring", 0), ("wiring", 1)], asked
    assert "from left to both" in asked[0]["text"] and "OUT R+" in asked[0]["text"]
    c.shutdown()


def test_a_step_that_fits_an_attenuator_asks_for_it_once_with_its_own_instruction(tmp_path):
    """A step that sets an attenuator after the outputs (path.pad 20) on a project with none, its own instruction to fit
    it: one stop, naming the 20 dB attenuator, the instruction with it; the run goes through and the earlier step ran
    without the pad."""
    c = _wired_device(tmp_path)
    st = dict(_thd_wired("Through the pad", {"pad": 20.0}), ask="Fit the 20 dB attenuator after the outputs.")
    rid = c.save_recipe({"name": "Padded", "session": {"dut": "device"},
                         "steps": [_thd_wired("As it is", {}), st]})["id"]
    j, asked = through(c, c.run_recipe(rid, show=False))
    assert j["state"] == "done", (j.get("error"), j["recipe"].get("note"))
    assert len(asked) == 1 and asked[0]["step"] == "wiring" and asked[0]["recipeStep"] == 1, asked
    assert "An attenuator of 20 dB is between each output that plays and the device" in asked[0]["text"]
    # the step's own words first, then the wiring
    assert asked[0]["text"].startswith("Fit the 20 dB attenuator after the outputs. Change the wiring for this step: ")
    assert [c.run_record(r)["settings"]["path"]["pad"] for r in j["runIds"]] == [0.0, 20.0]
    c.shutdown()


def test_a_series_whose_step_needs_other_wiring_rewires_once_after_the_rounds(tmp_path):
    """In a run at every level, a step run once on other wiring than the recipe's first step's changes the bench, as a
    load of its own does: it runs after the last round, so the wiring is changed once, and every round's steps run on the
    wiring the first round had (the step after it sets both channels again, as the recipe has it)."""
    c = _wired_device(tmp_path)
    levels = {"level": {"label": "Measurement level", "side": "output", "default": "e0", "choices": [
        {"id": "e0", "label": "0.1 V", "short": "0.1 V", "volts": 0.1}, {"id": "e1", "label": "0.3 V", "short": "0.3 V", "volts": 0.3}]}}
    rid = c.save_recipe({"name": "Series rewired", "levels": levels, "session": {"dut": "device"}, "steps": [
        {"name": "At {level}", "meas": "thd", "limit": False,
         "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192}}},
        _thd_wired("Left alone", {"chan": "Left"}),
        {"name": "Again at {level}, both channels", "meas": "thd", "limit": False,
         "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192}, "path": {"chan": "Both"}}}]})["id"]
    job = c.run_recipe(rid, show=False, every="level")
    assert c.jobs[job["id"]].plan == [(0, 0), (0, 2), (1, 0), (1, 2), (1, 1)]
    j, asked = through(c, job)
    assert j["state"] == "done", (j.get("error"), j["recipe"].get("note"))
    assert [(a["step"], a["recipeStep"]) for a in asked] == [("wiring", 1)], asked
    assert [(r["pass"], r["step"], c.run_record(r["runId"])["settings"]["path"]["chan"]) for r in j["results"]] == [
        (0, 0, "Both"), (0, 2, "Both"), (1, 0, "Both"), (1, 2, "Both"), (1, 1, "Left")]
    c.shutdown()


def test_a_quick_check_with_limits_off_grades_nothing(tmp_path):
    """A step that leaves its limit to the project is graded only while the project's limits are shown: Quick check on a
    fresh project (Show limits off, the analyzer-class figures) gives no verdict, counts nothing passed or failed, and its
    card reads No limit, as every page shows the same runs."""
    c = _demo(tmp_path, "Line stage")
    c.patch_settings({"session": {"load": 10000.0}})
    assert c.settings["limits"]["on"] is False
    confirm(c)
    j, _ = through(c, c.run_recipe("quick", show=False))
    assert j["state"] == "done" and j["results"]
    assert all(r["verdict"] is None for r in j["results"]), [r["verdict"] for r in j["results"]]
    kept = c.recipe_runs()[-1]
    assert kept["passed"] == 0 and kept["failed"] == 0 and all(s["pass"] is None for s in kept["steps"])
    assert c.settings["limits"]["on"] is False
    c.shutdown()


def test_a_step_without_its_own_limit_is_graded_while_limits_were_on_at_the_start(tmp_path):
    """With Show limits on as the run starts, a step that leaves its limit to the project is graded against it (the
    simulated line stage fails THD+N -100 dB); with it off, step 2 has no verdict although step 1's own limit turned
    Show limits on."""
    c = _demo(tmp_path, "Line stage")
    c.patch_settings({"session": {"load": 10000.0}})
    confirm(c)
    thd = {"thd": {"drive": "Generator", "level": -10.0}}
    r = c.save_recipe({"name": "Own then project's", "session": {"dut": "device"}, "steps": [
        {"name": "Own limit", "meas": "thd", "limit": -20, "settings": thd},
        {"name": "Project's limit", "meas": "thd", "settings": thd}]})
    j, _ = through(c, c.run_recipe(r["id"], show=False))
    assert j["results"][0]["verdict"]["pass"] is True and j["results"][1]["verdict"] is None
    assert c.settings["limits"]["on"] is True                              # step 1's own limit turned them on
    c.patch_settings({"limits": {"thd": -100.0}})
    one = c.save_recipe({"name": "Project's only", "session": {"dut": "device"}, "steps": [
        {"name": "Project's limit", "meas": "thd", "settings": thd}]})
    j, _ = through(c, c.run_recipe(one["id"], show=False))
    v = j["results"][0]["verdict"]
    assert v["pass"] is False and v["metric"] == "THD+N" and v["limit"] == -100.0
    c.shutdown()


def test_a_step_left_ungraded_with_limits_off_is_kept_as_graded_with_them_off(tmp_path):
    """Limits off as the run starts: step 1's own limit turns them on, step 2 takes the project's limit and isn't graded.
    Its run was kept as graded with limits on (the runs list said limitsOn true, no verdict: no limit), and its card read
    No limit, while its page, the limits now on, graded the run against the project's. Its run is now kept as graded with
    limits off, as a run made with them off is, and the job's row and the kept step say limitsOff (the card's Limits off)."""
    c = _demo(tmp_path, "Line stage")
    c.patch_settings({"session": {"load": 10000.0}})
    confirm(c)
    assert c.settings["limits"]["on"] is False
    thd = {"thd": {"drive": "Generator", "level": -10.0}}
    r = c.save_recipe({"name": "Own then project's", "session": {"dut": "device"}, "steps": [
        {"name": "Own limit", "meas": "thd", "limit": -20, "settings": thd},
        {"name": "Project's limit", "meas": "thd", "settings": thd}]})
    j, _ = through(c, c.run_recipe(r["id"], show=False))
    one, two = j["results"]
    assert one["verdict"]["pass"] is True and "limitsOff" not in one
    assert two["verdict"] is None and two["limitsOff"] is True and two["graded"] is True
    steps = c.recipe_runs()[-1]["steps"]
    assert "limitsOff" not in steps[0] and steps[1]["limitsOff"] is True and steps[1]["pass"] is None
    listed = {x["id"]: x for x in c.runs()}
    assert listed[one["runId"]]["limitsOn"] is True and listed[one["runId"]]["verdict"] is True
    assert listed[two["runId"]]["limitsOn"] is False and listed[two["runId"]]["verdict"] is None
    assert c.run_record(two["runId"])["settings"]["limits"]["on"] is False
    assert c.settings["limits"]["on"] is True                              # the project's limits as step 1 left them
    c.shutdown()


def test_a_noise_step_taking_a_project_limit_set_as_the_other_quantity_with_limits_off_at_start_says_limits_off(tmp_path):
    """Limits off as the run starts, step 1's own limit turns them on, and step 2, a noise step grading the S/N, takes
    the project's noise limit, which was set as a level: it isn't graded, and as the run started with limits off its job
    row and kept step say limitsOff (the card's Limits off) and its run is kept with limits off, as the docs say."""
    c = _demo(tmp_path, "Line stage")
    c.patch_settings({"session": {"load": 10000.0}})
    confirm(c)
    c.patch_settings({"noise": {"grade": "Level"}})
    c.patch_settings({"limits": {"on": False, "noise": -150.0}})          # set while the page grades the level
    r = c.save_recipe({"name": "Unfit, limits off", "session": {"dut": "device"}, "steps": [
        {"name": "Own limit", "meas": "thd", "settings": {"thd": {"drive": "Generator", "level": -10.0}}, "limit": -40.0},
        {"name": "Noise, project's", "meas": "noise", "settings": {"noise": {"grade": "S/N against the reference"}}}]})
    j, _ = through(c, c.run_recipe(r["id"], show=False))
    one, two = j["results"]
    assert one["verdict"]["pass"] is True and "limitsOff" not in one
    assert two["verdict"] is None and two["limitsOff"] is True and two["graded"] is True
    steps = c.recipe_runs()[-1]["steps"]
    assert "limitsOff" not in steps[0] and steps[1]["limitsOff"] is True and steps[1]["pass"] is None
    assert c.run_record(two["runId"])["settings"]["limits"]["on"] is False
    c.shutdown()


def test_a_step_taking_the_project_s_limit_after_limits_were_turned_off_mid_run_is_not_graded_and_doesn_t_stop(tmp_path):
    """gate-b8-n2: Show limits on as the run starts, turned off while the recipe waits at a step that takes the project's
    limit (one it would fail) and stops on a fail: the step isn't graded, so it doesn't stop the recipe, and its job row
    and kept step say limitsOff (the card's Limits off), not No limit."""
    c = _demo(tmp_path, "Line stage")
    c.patch_settings({"session": {"load": 10000.0}})
    confirm(c)
    c.patch_settings({"limits": {"on": True, "thd": -150.0}})
    thd = {"thd": {"drive": "Generator", "level": -10.0}}
    r = c.save_recipe({"name": "Off mid-run", "session": {"dut": "device"}, "steps": [
        {"name": "Before", "meas": "thd", "settings": thd},
        {"name": "Project's limit", "meas": "thd", "settings": thd, "ask": "Ready?", "onFail": "stop"},
        {"name": "After", "meas": "thd", "settings": thd}]})
    job = c.run_recipe(r["id"], show=False)
    j = c.wait_job(job["id"], 60)
    assert j["state"] == "waiting"
    c.patch_settings({"limits": {"on": False}})
    j, _ = through(c, c.continue_job(j["id"], by="the test"))
    before, step, after = j["results"]
    assert before["verdict"]["pass"] is False and "limitsOff" not in before       # graded while they were on
    assert step["verdict"] is None or not step["verdict"].get("limitsOn")
    assert step["limitsOff"] is True and step["graded"] is True and after["limitsOff"] is True
    steps = c.recipe_runs()[-1]["steps"]
    assert [s["state"] for s in steps] == ["done", "done", "done"]                  # no stop: the step never failed
    assert steps[1]["pass"] is None and steps[1]["limitsOff"] is True
    c.shutdown()


def test_a_noise_step_s_own_limit_is_a_level_unless_its_settings_grade_the_s_n(tmp_path):
    """A noise step's own limit is a level in dBV (as the creator shows it), whatever grade the page was left at; with
    The limit grades set to the S/N in its settings it is an S/N floor in dB."""
    assert RC.step_patch({"meas": "noise", "limit": -100}, ST.defaults())["noise"]["grade"] == "Level"
    assert "noise" not in RC.step_patch({"meas": "noise", "limit": -100}, ST.defaults(), keep={"grade"})
    assert "noise" not in RC.step_patch({"meas": "noise"}, ST.defaults())
    c = _demo(tmp_path, dut="none")
    confirm(c)
    c.patch_settings({"noise": {"grade": "S/N against the reference", "snrRef": -46.0}})
    r = c.save_recipe({"name": "Noise level", "steps": [{"name": "Noise", "meas": "noise", "limit": -100}]})
    j, _ = through(c, c.run_recipe(r["id"], show=False))
    v = j["results"][0]["verdict"]
    assert v["metric"] == "Noise" and v["atLeast"] is False and v["limit"] == -100.0
    assert c.settings["noise"]["grade"] == "Level"
    r = c.save_recipe({"name": "Noise S/N", "steps": [{"name": "S/N", "meas": "noise", "limit": 85,
                                                         "settings": {"noise": {"grade": "S/N against the reference"}}}]})
    j, _ = through(c, c.run_recipe(r["id"], show=False))
    v = j["results"][0]["verdict"]
    assert v["metric"].startswith("S/N") and v["atLeast"] is True and v["limit"] == 85.0
    c.shutdown()


def test_the_help_names_wow_and_flutter_among_the_graded_measurements():
    import json
    from pathlib import Path
    import app
    h = json.loads((Path(app.__file__).resolve().parent / "ui" / "help.json").read_text(encoding="utf-8"))
    topics = h.get("topics", h)
    assert "Wow & flutter" in " ".join(topics["recipe_step"]["paras"])


def _hp_into_330(tmp_path):
    """A 6 dB headphone amplifier with 2 ohm output resistance, into 330 ohms on the Project page; the demo's stage swaps its
    load as the steps do."""
    from qa403.dut import OutputStage
    stage = OutputStage(r_ohm=2.0, l_h=0.0, load_ohm=330.0)
    c = controller(tmp_path, dut_gain_db=6.0, dut_clip_v=9.0, dut_knee=0.9, distortion=(1e-3, 0.0), dut_noise=4e-6, dut_out=stage)
    c.patch_settings({"session": {"dut": "device", "device": "Test headphone amplifier", "load": 330.0}})
    c._demo_stage = stage
    confirm(c)
    return c


def _two_loads_with_noise(limit):
    """Noise as S/N against a level in milliwatts into its own 330 ohm load, then distortion into 330 and into 33 ohms:
    each round ends on 33 ohms."""
    return {"name": "Two loads with noise", "device": "headphone", "session": {"dut": "device"},
            "levels": {"level": {"label": "Level", "default": "1mw", "choices": [{"id": "1mw", "label": "1 mW", "mw": 1.0},
                                                                                {"id": "2mw", "label": "2 mW", "mw": 2.0}]}},
            "steps": [{"name": "Noise as S/N against {level} into 330", "meas": "noise", "load": 330, "base": "defaults", "limit": limit,
                       "settings": {"noise": {"grade": "S/N against the reference", "snrRef": {"level": "dBV"}, "fft": 8192, "avg": 2}}},
                      {"name": "1 kHz into 330 at {level}", "meas": "thd", "base": "defaults", "limit": False,
                       "settings": {"thd": {"drive": "Output watts", "outW": {"level": "W"}, "fft": 8192}}},
                      {"name": "1 kHz into 33 at {level}", "meas": "thd", "load": 33, "base": "defaults", "limit": False,
                       "settings": {"thd": {"drive": "Output watts", "outW": {"level": "W"}, "fft": 8192}}}]}


def test_a_noise_step_referred_to_a_level_in_watts_takes_it_into_its_own_load_not_the_one_the_round_ended_on(tmp_path):
    """A noise step recorded once into its own 330 ohm load and referred to the next round's level, 2 mW: its S/N is
    against 2 mW into 330 ohms (0.812 V, -1.80 dBV), 3 dB more than round 1's against 1 mW, not against 2 mW into the
    33 ohms the round before left connected (-11.8 dBV, a false Fail under a 100 dB limit)."""
    import math
    c = _hp_into_330(tmp_path)
    rid = c.save_recipe(_two_loads_with_noise(100))["id"]
    j, _ = through(c, c.run_recipe(rid, show=False, every="level"))
    assert j["state"] == "done", (j.get("error"), j["recipe"].get("note"))
    noise = [r for r in j["results"] if r["measurement"] == "noise"]
    assert [r["pass"] for r in noise] == [0, 1] and noise[1]["referred"]["round"] == 0
    recs = [c.run_record(r["runId"]) for r in noise]
    refs = [x["results"]["snrRef"] for x in recs]
    assert abs(refs[0] - 20 * math.log10(math.sqrt(1e-3 * 330.0))) < 0.01
    assert abs(refs[1] - 20 * math.log10(math.sqrt(2e-3 * 330.0))) < 0.01          # -1.80 dBV, not -11.8
    snr = [x["results"]["channels"]["L"]["snr"] for x in recs]
    assert abs((snr[1] - snr[0]) - 10 * math.log10(2.0)) < 0.01
    assert [x["verdict"]["pass"] for x in recs] == [True, True]
    c.shutdown()


def test_a_step_graded_pass_or_fail_only_stays_so_in_the_rounds_its_recording_is_referred_to(tmp_path):
    """A noise step marked marginal false, recorded once and referred to the next round's level, with a rule on its Noise
    reading passing inside its margin: the referred round's verdict is pass or fail only too (marginal false,
    marginalOff), the rule reads pass, and its record keeps recipe.marginal false, so it is regraded so wherever."""
    c = _hp_into_330(tmp_path)
    r = _two_loads_with_noise(90)
    r["name"] = "Marginal off"
    r["steps"][0] = dict(r["steps"][0], marginal=False, load=None, name="Noise as S/N against {level}")
    rid = c.save_recipe(r)["id"]
    c.set_limit_rules([{"meas": "noise", "reading": "Noise (band, weighting)", "max": 0.0, "margin": 500.0}])
    j, _ = through(c, c.run_recipe(rid, show=False, every="level"))
    assert j["state"] == "done", (j.get("error"), j["recipe"].get("note"))
    noise = [x for x in j["results"] if x["step"] == 0]
    assert [x["pass"] for x in noise] == [0, 1] and noise[1]["referred"]["round"] == 0
    for x in noise:
        rec = c.run_record(x["runId"])
        v = rec["verdict"]
        assert v["pass"] is True and v["marginal"] is False and v.get("marginalOff") is True, (x["pass"], v)
        assert [m["state"] for m in v["more"]] == ["pass"]
        assert rec["recipe"]["marginal"] is False
    c.shutdown()


def _phono_gain_then_noise():
    """The first two steps of the solid-state phono recipe, as a recipe of one's own: gain at 5 mV, then the noise with
    the inputs shorted as S/N against the output for 5 mV (snrRef fromGain)."""
    import json
    from pathlib import Path
    phono = json.loads((Path(RC.__file__).parent / "recipes" / "phono-solid.json").read_text())
    steps = phono["steps"][:2]
    for st in steps:
        for m in ("thd", "noise"):
            if m in st["settings"]:
                st["settings"][m].update(fft=8192, avg=2)
    return {"name": "Phono gain then noise", "device": "phono", "session": {"dut": "device"},
            "levels": phono["levels"], "steps": steps}


@pytest.mark.parametrize("chan", ["Both", "Left"])
def test_a_noise_step_s_reference_from_the_gain_counts_only_the_channels_played(tmp_path, chan):
    """A flat 40 dB stage, 5 mV in (-46.02 dBV): the output for it is -6.02 dBV, and the S/N about 90 dB, whether both
    channels are wired or only the left (Signal path: Left). The right input, carrying no tone, reads a 'gain' of about
    -83 dB: counted in, the reference was -67.6 dBV and the S/N 28.5 dB, a false Fail against 70 dB."""
    c = controller(tmp_path, dut_gain_db=40.0, dut_noise=20e-6)
    c.patch_settings({"session": {"dut": "device", "device": "Flat 40 dB stage"}, "path": {"chan": chan}})
    confirm(c)
    rid = c.save_recipe(_phono_gain_then_noise())["id"]
    j, _ = through(c, c.run_recipe(rid, show=False))
    assert j["state"] == "done", (j.get("error"), j["recipe"].get("note"))
    thd = c.run_record(j["results"][0]["runId"])["results"]
    assert abs(thd["channels"]["L"]["gain"] - 40.0) < 0.05
    rec = c.run_record(j["results"][1]["runId"])
    assert abs(rec["results"]["snrRef"] - (-6.02)) < 0.05, rec["results"]["snrRef"]
    assert abs(rec["results"]["channels"]["L"]["snr"] - 90.0) < 1.0
    assert rec["verdict"]["pass"] is True
    c.shutdown()


def test_the_gain_a_later_step_takes_is_of_the_channels_the_level_and_distortion_step_played(tmp_path):
    """_recipe_prior on a Level & distortion record whose tone played the left channel alone: the right input's reading
    (-83 dB, no tone in it) is not a gain of the device."""
    from types import SimpleNamespace
    c = controller(tmp_path)
    recs = {"r1": {"results": {"tone": {"channels": "L"}, "channels": {"L": {"gain": 40.0}, "R": {"gain": -83.07}}}},
            "r2": {"results": {"channelsPlayed": "LR", "channels": {"L": {"gain": 40.0}, "R": {"gain": 38.0}}}}}
    c.run_record = lambda rid: recs[rid]
    prior = c._recipe_prior(SimpleNamespace(results=[{"measurement": "thd", "runId": "r1", "pass": 0}]))
    assert prior == {"gainDb": 40.0, "gainTopDb": 40.0}
    prior = c._recipe_prior(SimpleNamespace(results=[{"measurement": "thd", "runId": "r2", "pass": 0}]))
    assert prior == {"gainDb": 39.0, "gainTopDb": 40.0}
    c.shutdown()
