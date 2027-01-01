"""The DAC recipes [design 12.5, Decision 9]: the four built-in ones, the `dac` device kind and its rated unit,
the level re L1 (fromL1), the switch that turns AES17's hour of gain stability on, and the run once for each format of
the DAC page's list (everyFormat).

Everything runs in demo mode: a Controller over the simulated analyzer (unpaced) with a Store and a config folder in the
test's own temporary folder. Nothing plays to the computer's audio devices.

Where the expected steps and figures come from: the AES17 set's warm-up [AES17 4.5], its out-of-band steps
[AES17 6.4.3, 6.6.7, 6.6.8; design 10.1], gain stability for an hour at intervals of a minute at most [AES17 6.2.5],
off unless chosen [design Decision 9]; the posting set's 19.1 kHz tone at -1 dBFS [design 10.2 X9, Decision 7];
the DSD recipe's forms [design 10.3, S13, S14]; a level re L1 [design 9.1], re 0 dB SA-CD for DSD [design 9.2];
each format checked first [design 12.6]. The recipes' shape is the program's own [design 12.5]."""
import time

import pytest

import dac.native as N
from dac.run import Plan
from app import canned
from app import dacsource as DS
from app import engine as E
from app import levels as LV
from app import recipes as RC
from app import settings as ST
from app.controller import FORMAT_EVERY, ApiError, Controller
from app.store import Store

DAC_IDS = ("dac-aes17", "dac-quick", "dac-posting", "dac-dsd")
SLOW = "sim-slow-filter"
QUICK = {"analyzer": {"settle": 0.1}, "noise": {"fft": 8192, "range": 0}}


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    """Anything that may build the compiled library builds it in a temporary folder."""
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("DAC sequences")
    c.patch_settings(QUICK)
    c.connect()
    yield c
    c.shutdown()


def digital(c, **dac):
    c.patch_settings({"dac": dict({"source": "Audio device", "device": SLOW}, **dac)})


def checked(c, l1=-0.5, l2=1.99):
    """A `dac` run (the DAC check) kept in the project for the device and format the settings name: its L1 and L2."""
    res = {"summary": "", "checks": [], "channels": {"L": {}, "R": {}},
           "dac": {"record": {"l1Dbfs": l1, "l2V": l2, "l2VByChannel": {"L": l2, "R": l2}}, "paths": [],
                   "sentence": "", "l1Dbfs": l1, "l2V": l2}}
    return c.session.add_run("dac", c.settings, E.Raw("dac", 192000, {}), res, None)["id"]


def raw_of(rid):
    return next(r for r in canned.load() if r["id"] == rid)


# ---- the four built-in recipes ---------------------------------------------------------------------------------------

def test_the_four_dac_recipes_ship_load_and_check_with_no_problems():
    assert [i for i in canned.ids() if i.startswith("dac-")] == list(DAC_IDS)          # after the quick check, in this order
    built = {r["id"]: r for r in RC.builtin()}
    names = {"dac-aes17": "DAC: AES17", "dac-quick": "DAC: quick look", "dac-posting": "DAC: graphs for a review (SBAF)", "dac-dsd": "DAC: DSD"}
    for rid in DAC_IDS:
        raw = raw_of(rid)
        clean = RC.check(raw)                                       # the check a user's recipe gets
        assert RC.problems(raw) == [] and RC.first_problem(raw) is None
        assert (clean["name"], clean["device"], clean["session"]) == (names[rid], "dac", {"dut": "device"})
        assert clean["steps"][0]["meas"] == "dac"                  # the check first: it finds the L1 the levels are relative to
        assert all(st["limit"] is None for st in clean["steps"])    # no limits built in [design 12.5]
        assert clean["everyFormat"] == ("DSD" if rid == "dac-dsd" else "PCM")
        assert built[rid]["kind"] == "builtin" and len(built[rid]["steps"]) == len(clean["steps"])
        for st in clean["steps"]:                                   # never the person's device, nor the list of formats
            assert not set((st["settings"].get("dac") or {})) & set(RC.NOT_IN_STEPS["dac"])
            assert set(st["settings"]) <= {st["meas"], "dac", "path"}
        s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "A DAC"}})
        for st in LV.apply(clean)["steps"]:                         # every value each step sets is allowed
            s = ST.validate_patch(s, RC.step_patch(st, s))
        stored = RC.stored(clean)                                   # and a copy keeps what makes it a DAC recipe
        assert stored["everyFormat"] == clean["everyFormat"] and RC.check(stored)["steps"] == clean["steps"]
    aes = RC.check(raw_of("dac-aes17"))
    assert [st["meas"] for st in aes["steps"]] == ["dac", "trend", "thd", "tvf", "tvf", "tvl", "noise", "xtalk", "imd", "nmod",
                                                   "oob", "oob", "oob"]
    swap, back = aes["steps"][4], aes["steps"][5]                  # the cable swap through ask, put back right after
    assert "Swap the cables" in swap["ask"] and back.get("askAfterPrevious") and "Put the cables back" in back["ask"]
    # the warm-up and the volume are said before it starts (its `before`), not as a stop once it has begun
    assert "warm up" in aes["before"] and "as AES17 asks" in aes["before"] and "4.5" not in aes["before"] and not aes["steps"][0]["ask"]
    # [AES17 6.4.3, 6.6.7], and [AES17 6.6.8]'s overload, which only the 'Peaks and headroom' entry plays (for an L1
    # 3 dB or more under full scale): [design 10.1] lists it as carried out for such a DAC
    assert [st["settings"]["oob"]["what"] for st in aes["steps"][10:]] == ["Out-of-band noise", "Images", "Peaks and headroom"]
    # named in words the window shows: the overload step and the about say what it is, no clause numbers
    assert "Overload" in aes["steps"][12]["name"] and "overload (only for a DAC" in aes["about"] and "6.6.8" not in aes["about"]
    quick = RC.check(raw_of("dac-quick"))
    assert [st["meas"] for st in quick["steps"]] == ["dac", "thd", "noise", "tvf"]
    assert quick["steps"][0]["settings"]["dac"]["checks"] == "Rate, level and continuity"
    assert len(E.step_points(dict(ST.defaults()["tvf"], **quick["steps"][3]["settings"]["tvf"]), "tvf")) == 6     # a short sweep
    post = RC.check(raw_of("dac-posting"))
    assert [(st["meas"], (st["settings"].get(st["meas"]) or {}).get("what")) for st in post["steps"]] == [
        ("dac", None), ("thd", None), ("oob", "One high tone"), ("oob", "Impulse and step"), ("oob", "Filter response"),
        ("lowlevel", "Low-level tone"), ("jtest", None)]
    assert post["steps"][2]["settings"]["dac"]["level"] == -1.0      # [design 10.2 X9]: −1 dBFS, not re L1
    assert "−1 dBFS" in post["steps"][2]["name"] and "re L1" not in post["steps"][2]["name"]
    dsd = RC.check(raw_of("dac-dsd"))
    assert dsd["steps"][0]["settings"]["dac"]["format"] == "DSD"
    for st in dsd["steps"]:                                         # [design 10.3]: a DSD form each (dacsource's table)
        DS._dsd_plans(st["meas"], DS.dac_settings({"dac": {"format": "DSD"}}), ST.defaults())


def test_the_dsd_recipe_runs_whose_artefact_and_the_low_level_tones():
    """[design 10.3] S13 (the same tone from two modulator profiles: whose artefact) and S14 (low-level tones) run in
    lowlevel/dsd (app.dacanalyse.PROCEDURES); the DSD recipe has that step, after the level sweep, which plays both
    profiles' tones, and its about no longer lists S13 as not in the set. With it every DSD procedure of
    PROCEDURES runs in some step of the recipe."""
    from app import dacanalyse as DA
    dsd = RC.check(raw_of("dac-dsd"))
    meas = [st["meas"] for st in dsd["steps"]]
    assert meas == ["dac", "thd", "noise", "tvf", "tvl", "lowlevel", "imd", "oob"]
    low = dsd["steps"][meas.index("lowlevel")]
    assert {"dsd.s13_whose", "dsd.s14_low_level"} <= set(DA.PROCEDURES["lowlevel/dsd"])
    parts = {p.name: p for p in DS._dsd_plans("lowlevel", DS.dac_settings({"dac": {"format": "DSD"}}),
                                               dict(ST.defaults(), **low["settings"]))}
    assert "dsd:t0" in parts and "dsd:profile2:t0" in parts
    assert parts["dsd:t0"].spec.profile != parts["dsd:profile2:t0"].spec.profile
    run = {p for m in meas for p in DA.PROCEDURES.get(m + "/dsd", [])}
    every = {p for k, ps in DA.PROCEDURES.items() if k.endswith("/dsd") for p in ps if p.startswith("dsd.")}
    assert every <= run, every - run
    about = dsd["about"]
    not_yet = about[about.index("Not yet in the set:"):]
    assert "two modulator profiles" not in not_yet[:not_yet.index(".")] and "two modulator profiles" in about


def test_the_dsd_recipe_promises_no_dsd_from_the_computers_audio_output():
    """The program sends no DSD to a real audio device: what the sequence says and asks for names the way that works, in
    the names the DAC page's settings have."""
    raw = raw_of("dac-dsd")
    said = raw["about"] + " " + raw["needs"]
    assert "DoP" not in said and "audio output" not in said
    assert ("With a real DAC, set Signal source to File playback and Playback mode to Manual, and use a player that sends "
            "the DSD untouched.") in raw["needs"]


def test_the_dac_device_kind_has_volts_as_its_rated_unit(ctl):
    assert "dac" in RC.DEVICES and Controller.RATED_UNIT_OF["dac"] == "V"
    assert RC.check({"name": "x", "device": "dac", "steps": [{"meas": "thd"}]})["device"] == "dac"
    # a new project whose "What are you testing?" names a DAC recipe takes its rating in volts (the full-scale output)
    assert Controller._unit_for_kind({"kind": "dac-aes17", "rated": 0.0, "ratedUnit": "W"}, None, None) == "V"
    ctl.patch_settings({"session": {"kind": "amp-solid"}})
    assert ctl.settings["session"]["ratedUnit"] == "W"
    ctl.patch_settings({"session": {"kind": "dac-quick"}})
    assert ctl.settings["session"]["ratedUnit"] == "V"


# ---- a level re L1 ---------------------------------------------------------------------------------------------------

def test_from_l1_is_re_the_last_dac_check_s_l1_else_0_dbfs_and_re_0_db_sacd_in_dsd(ctl):
    step = {"meas": "oob", "settings": {"oob": {"what": "One high tone"}, "dac": {"level": {"fromL1": -20.0}}}}
    digital(ctl, rate=48000, bits=24)
    prior = {"l1Dbfs": ctl._l1_of}                                  # as the run gives it: looked up as the step is worked out
    assert RC.step_patch(step, ctl.settings, prior)["dac"]["level"] == -20.0               # no DAC check: re 0 dBFS
    checked(ctl, l1=-6.0)
    assert RC.step_patch(step, ctl.settings, prior)["dac"]["level"] == -26.0               # re the check's L1
    digital(ctl, rate=96000)                                        # another format of the same DAC: its L1 isn't known
    assert RC.step_patch(step, ctl.settings, prior)["dac"]["level"] == -20.0
    # the format the step plays counts, its own dac settings in: the 48 kHz check's L1 again
    own = {"meas": "oob", "settings": {"dac": {"rate": 48000, "level": {"fromL1": -20.0}}}}
    assert RC.step_patch(own, ctl.settings, prior)["dac"] == {"rate": 48000, "level": -26.0}
    digital(ctl, rate=48000, format="DSD")                          # DSD: re 0 dB SA-CD, whatever PCM's L1 is
    checked(ctl, l1=-6.0)                                           # even with a DAC check in DSD giving an L1: re L1 is −26
    assert ctl._l1_of(ctl.settings) == -6.0
    assert RC.step_patch(step, ctl.settings, prior)["dac"]["level"] == -20.0
    # the posting set's 19.1 kHz tone: −1 dBFS [design 10.2 X9, Decision 7], whatever L1 the project holds
    digital(ctl, rate=48000, format="PCM")
    wide = LV.apply(RC.check(raw_of("dac-posting")))["steps"][2]
    assert ctl._l1_of(dict(ctl.settings, dac=dict(ctl.settings["dac"], rate=44100, bits=16))) is None
    digital(ctl, rate=44100, bits=16)
    checked(ctl, l1=-6.0)
    assert RC.step_patch(wide, ctl.settings, prior)["dac"]["level"] == -1.0
    assert RC.step_patch(wide, ctl.settings, None)["dac"]["level"] == -1.0
    # the bottom of fromL1's range under an L1 below full scale: held at the least dac.level takes, never refused there
    lo = ST.SCHEMA["dac"]["level"].lo
    assert RC.from_l1(RC.FROM_L1_DB[0], {"dac": {"format": "PCM"}}, {"l1Dbfs": -0.5}) == lo
    assert RC.from_l1(-139.0, {"dac": {"format": "PCM"}}, {"l1Dbfs": -0.5}) == -139.5
    assert RC.from_l1(-139.0, {"dac": {"format": "PCM"}}, {"l1Dbfs": -6.0}) == lo
    assert RC.from_l1(-20.0, {"dac": {"format": "PCM"}}, {"l1Dbfs": -0.5}) == -20.5
    ST.validate_patch(ST.defaults(), {"dac": {"level": RC.from_l1(RC.FROM_L1_DB[0], {"dac": {}}, {"l1Dbfs": -0.5})}})
    assert "never under −140 dBFS" in RC.token_words({"fromL1": -140.0})
    assert "never under" not in RC.token_words({"fromL1": -20.0})
    # said in the step's words, and refused where it can't stand
    assert RC.token_words({"fromL1": -20.0}).startswith("20 dB under L1 (the DAC's maximum input level, from the project's last DAC check")
    assert "0 dBFS when none has found it" in RC.token_words({"fromL1": -20.0}) and "0 dB SA-CD" in RC.token_words({"fromL1": -20.0})
    with pytest.raises(RC.RecipeError, match="fromL1 gives a level in dBFS"):
        RC.check({"name": "x", "steps": [{"meas": "thd", "settings": {"thd": {"level": {"fromL1": -1}}}}]})
    with pytest.raises(RC.RecipeError, match="fromL1 is a number of dB from −140 to 0"):
        RC.check({"name": "x", "steps": [{"meas": "thd", "settings": {"dac": {"level": {"fromL1": 3}}}}]})
    with pytest.raises(RC.RecipeError, match="dac.device can't be set in a step, because the audio device"):
        RC.check({"name": "x", "steps": [{"meas": "thd", "settings": {"dac": {"device": SLOW}}}]})


# ---- gain stability, switched on [design Decision 9; AES17 6.2.5] ----------------------------------------------------

def test_aes17_puts_gain_stability_first_and_leaves_it_off_unless_chosen(ctl):
    clean = RC.check(raw_of("dac-aes17"))
    lv = clean["levels"]["stability"]
    assert LV.is_switch(lv) and lv["default"] == "skip" and [c["on"] for c in lv["choices"]] == [False, True]
    assert "side" not in lv and LV.steppable(clean["levels"]) == []           # a switch, never a level to step through
    st = clean["steps"]
    # first of the measurements, straight after the DAC check that finds the L1 its tone plays relative to
    # ([AES17 6.2.5]: at least an hour, at intervals of a minute at most)
    assert st[1]["meas"] == "trend" and st[1]["switch"] == "stability" and st[1]["settings"]["trend"]["duration"] == 3600
    assert not any(x.get("switch") for i, x in enumerate(st) if i != 1)
    off, on = LV.apply(clean), LV.apply(clean, {"stability": "hour"})
    assert [i for i, x in enumerate(off["steps"]) if x.get("off")] == [1] and not any(x.get("off") for x in on["steps"])
    assert off["levelText"] == {"stability": "skipped"} and on["levelText"] == {"stability": "an hour first"}
    with ctl.lock:                                                  # the run's plan: left out unless chosen, first when it is
        assert [i for _, i in ctl._plan_rounds([off], None)[1]] == [0] + list(range(2, 13))
        assert [i for _, i in ctl._plan_rounds([on], None)[1]] == list(range(13))
    with pytest.raises(ApiError) as e:                              # a run at each entry in turn never goes through a switch
        ctl._every_of(clean["levels"], "stability")
    assert e.value.code == "bad_level" and "is a switch" in e.value.message
    with pytest.raises(RC.RecipeError, match="every is the name of the level"):
        RC.check(dict(raw_of("dac-aes17"), every="stability", everyFormat=None))
    pub = RC.public(raw_of("dac-aes17"))                            # read and sent back as the window and the API have it
    assert pub["steps"][1]["off"] is True and RC.check(pub)["steps"] == clean["steps"]
    with pytest.raises(RC.RecipeError, match="switch names a level of the sequence that is a switch"):
        RC.check({"name": "x", "steps": [{"meas": "thd", "switch": "level"}],
                  "levels": {"level": {"label": "L", "default": "a", "choices": [{"id": "a", "label": "1 V", "volts": 1.0}]}}})
    with pytest.raises(LV.LevelError, match="is a switch: it turns steps on or off"):
        LV.check_tokens({"levels": clean["levels"], "steps": [{"meas": "thd", "settings": {"thd": {"outV": {"level": "V", "param": "stability"}}}}]})


# ---- once for each format [design 12.5] ------------------------------------------------------------------------------

def test_the_formats_a_recipe_repeats_over_follow_the_dac_page_s_list_and_its_kind(ctl):
    digital(ctl, formats="44.1k/16, DSD64, 48k/24, DSD128")
    with ctl.lock:
        assert [f["words"] for f in ctl._recipe_formats({"everyFormat": True})] == [
            "PCM 44.1 kHz 16-bit", "DSD64 (2.8224 MHz) over DoP", "PCM 48 kHz 24-bit", "DSD128 (5.6448 MHz) over DoP"]
        assert [f["dac"] for f in ctl._recipe_formats({"everyFormat": "PCM"})] == [
            {"format": "PCM", "rate": 44100, "bits": 16}, {"format": "PCM", "rate": 48000, "bits": 24}]
        assert [f["dac"] for f in ctl._recipe_formats({"everyFormat": "DSD"})] == [
            {"format": "DSD", "dsdRate": 2822400}, {"format": "DSD", "dsdRate": 5644800}]
        assert ctl._recipe_formats({}) == []
    digital(ctl, formats="")
    with ctl.lock:
        assert ctl._recipe_formats({"everyFormat": True}) == []     # an empty list: once, as the page stands
    with pytest.raises(RC.RecipeError, match="not both"):
        RC.check({"name": "x", "every": "level", "everyFormat": True, "steps": [{"meas": "thd", "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}}}}],
                  "levels": {"level": {"label": "L", "default": "a", "choices": [{"id": "a", "label": "1 V", "volts": 1.0},
                                                                                  {"id": "b", "label": "2 V", "volts": 2.0}]}}})
    for bad in (1, "pcm", "Both"):
        with pytest.raises(RC.RecipeError, match="everyFormat is true"):
            RC.check({"name": "x", "everyFormat": bad, "steps": [{"meas": "thd"}]})


def wait_state(c, jid, states, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never reached {states}: {c.job_info(jid)}")


def test_a_recipe_with_every_format_runs_a_round_for_each_format_at_its_rate(ctl, monkeypatch):
    """A one-step recipe with everyFormat, run in demo with quick settings and dac.formats '44.1k/16, 48k/24': two rounds,
    the first at 44.1 kHz 16-bit and the second at 48 kHz 24-bit, each kept as a recipe run of its own naming its format."""
    plans, played = DS.plans, []

    def one_part(meas, s, l1_dbfs=None):                           # one short part per run, the format it is made at kept
        d = DS.dac_settings(s)
        ps = [p for p in plans(meas, s, l1_dbfs=l1_dbfs) if p.name == "t60"]
        played.append((d["rate"], d["bits"], ps[0].spec.rate, ps[0].spec.bits, l1_dbfs))
        return ps
    monkeypatch.setattr(DS, "plans", one_part)
    monkeypatch.setitem(E.ANALYSE, "noise", lambda raw, s: {"summary": "DAC run", "checks": [], "channels": {"L": {}, "R": {}}})
    ctl.patch_settings({"session": {"dut": "device", "device": "A DAC"}})
    for rate, bits, l1 in ((44100, 16, -0.5), (48000, 24, -1.5)):   # each checked [design 12.6], an L1 its own
        digital(ctl, rate=rate, bits=bits, acquisitionS=0.25)
        checked(ctl, l1=l1)
    digital(ctl, formats="44.1k/16, 48k/24")
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    rid = ctl.save_recipe({"name": "Noise at each format", "session": {"dut": "device"}, "everyFormat": True,
                           "steps": [{"meas": "noise", "name": "Noise", "settings": {"dac": {"zero": "Dither alone (AES17)"}}}]},
                          None, "replace")["id"]
    assert ctl.recipe(rid, raw=True)["everyFormat"] is True
    j = wait_state(ctl, ctl.run_recipe(rid, show=False)["id"], ("done", "failed", "cancelled"))
    assert j["state"] == "done", j
    assert played == [(44100, 16, 44100, 16, -0.5), (48000, 24, 48000, 24, -1.5)]   # each round its rate, word length and L1
    rows = [r for r in j["results"] if r.get("runId")]
    assert [ctl.run_record(r["runId"])["settings"]["dac"]["rate"] for r in rows] == [44100, 48000]
    assert [ctl.run_record(r["runId"])["settings"]["dac"]["zero"] for r in rows] == ["Dither alone (AES17)"] * 2     # the step's own, applied
    assert [r.get("pass") for r in rows] == [0, 1]
    kept = [r for r in ctl.recipe_runs() if r["recipe"] == rid]
    assert [k["format"] for k in kept] == ["PCM 44.1 kHz 16-bit", "PCM 48 kHz 24-bit"]
    assert [k["series"]["level"] for k in kept] == [FORMAT_EVERY] * 2 and [k["series"]["index"] for k in kept] == [0, 1]
    assert ctl.settings["dac"]["rate"] == 48000 and ctl.settings["dac"]["zero"] == ST.SCHEMA["dac"]["zero"].default      # the page as before the run


def test_in_a_run_over_formats_a_dac_check_counts_only_at_its_own_format(ctl):
    """A DAC check in round 1 (at 44.1 kHz 16-bit) is not round 2's (at 48 kHz 24-bit): a step there that comes before
    its own round's check is refused before anything plays, naming that format [design 12.6; 9.1]."""
    ctl.patch_settings({"session": {"dut": "device", "device": "A DAC"}})
    digital(ctl, rate=44100, bits=16, acquisitionS=0.25)
    checked(ctl, l1=-0.5)                                           # only the first format has a check in the project
    digital(ctl, formats="44.1k/16, 48k/24")
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    rid = ctl.save_recipe({"name": "Noise then the check, each format", "session": {"dut": "device"}, "everyFormat": True,
                           "steps": [{"meas": "noise", "name": "Noise"}, {"meas": "dac", "name": "DAC check"}]},
                          None, "replace")["id"]
    with pytest.raises(ApiError) as e:
        ctl.run_recipe(rid, show=False)
    assert e.value.code == "dac_not_checked" and e.value.status == 409 and e.value.extra.get("step") == 0
    assert "PCM 48 kHz 24-bit" in e.value.message and "44.1 kHz" not in e.value.message
    assert ctl.job is None or ctl.job.state in ("done", "failed", "cancelled")       # nothing started
    # each round's own check first (the built-in shape): taken
    rid2 = ctl.save_recipe({"name": "The check then noise, each format", "session": {"dut": "device"}, "everyFormat": True,
                            "steps": [{"meas": "dac", "name": "DAC check"}, {"meas": "noise", "name": "Noise"}]},
                           None, "replace")["id"]
    with ctl.lock:
        clean = RC.check(ctl.recipe(rid2, raw=True))
        passes = [ctl._format_pass(LV.apply(clean), f) for f in ctl._recipe_formats(clean)]
        _, plan, *_ = ctl._plan_rounds(passes, FORMAT_EVERY)
        runs: list = []
        assert ctl._recipe_unfit(clean, passes, plan, ctl.settings, dac_runs=runs) is None
        ctl._recipe_dac_start(passes, plan, runs)                   # no refusal
        ctl._dac_settle_hold()


def test_dac_quick_runs_over_two_formats_each_round_checked_first_at_its_own_format(ctl, monkeypatch):
    """The built-in DAC: quick look in demo over '44.1k/16, 48k/24' with no DAC check in the project: two rounds of its
    four steps, each round's DAC check first and at its own rate and word length, every step run, none refused."""
    plans, played = DS.plans, []

    def one_part(meas, s, l1_dbfs=None):
        # one short part per run, on one range and without pilots (the quickest the simulated bench reads), the format
        # it is made at kept
        d = DS.dac_settings(s)
        ps = plans(meas, s, l1_dbfs=l1_dbfs)
        p = next((x for x in ps if "997" in x.name), ps[0])         # the sweep's reference tone: a 20 Hz one reads longer
        played.append((meas, d["rate"], d["bits"], p.spec.rate, p.spec.bits))
        return [Plan(p.name, p.spec, seconds=p.seconds, ranges="one", pilots=False)]

    def analysed(meas):
        def f(raw, s):
            res = {"summary": "DAC run", "checks": [], "channels": {"L": {}, "R": {}}}
            if meas == "dac":                                       # the check finds L1 and L2
                res["dac"] = {"record": {"l1Dbfs": -0.5, "l2V": 2.0, "l2VByChannel": {"L": 2.0, "R": 2.0}}, "paths": [],
                              "sentence": "", "l1Dbfs": -0.5, "l2V": 2.0}
            return res
        return f
    monkeypatch.setattr(DS, "plans", one_part)
    for m in ("dac", "thd", "noise", "tvf"):
        monkeypatch.setitem(E.ANALYSE, m, analysed(m))
    ctl.patch_settings({"session": {"dut": "device", "device": "A DAC"}})
    digital(ctl, acquisitionS=0.25, formats="44.1k/16, 48k/24")
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    with ctl.lock:
        assert ctl._dac_last() is None                              # no check in the project at either format
    jid = ctl.run_recipe("dac-quick", show=False)["id"]
    assert ctl.jobs[jid].plan == [(0, 0), (0, 1), (0, 2), (0, 3), (1, 0), (1, 1), (1, 2), (1, 3)]
    end = time.monotonic() + 30.0
    while ctl.job_info(jid)["state"] not in ("done", "failed", "cancelled"):
        if ctl.job_info(jid)["state"] == "waiting":                # the step's ask: set the volume
            ctl.continue_job(jid, by="test")
        assert time.monotonic() < end, ctl.job_info(jid)
        time.sleep(0.1)                                             # polled seldom: job_info takes the run's own time
    j = ctl.job_info(jid)
    assert j["state"] == "done", j
    assert played == [(m, rate, bits, rate, bits) for rate, bits in ((44100, 16), (48000, 24))
                      for m in ("dac", "thd", "noise", "tvf")]
    rows = [r for r in j["results"] if r.get("runId")]
    assert len(rows) == 8 and not [r for r in j["results"] if r.get("error")]
    assert [(ctl.run_record(r["runId"])["meas"], ctl.run_record(r["runId"])["settings"]["dac"]["rate"]) for r in rows] == [
        (m, rate) for rate in (44100, 48000) for m in ("dac", "thd", "noise", "tvf")]
    kept = [k for k in ctl.recipe_runs() if k["recipe"] == "dac-quick"]
    assert [k["format"] for k in kept] == ["PCM 44.1 kHz 16-bit", "PCM 48 kHz 24-bit"]
    assert all(s["state"] == "done" for k in kept for s in k["steps"])
    assert "couldn't run" not in str((j.get("recipe") or {}).get("note") or "")
