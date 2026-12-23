"""Level choices: the built-in recipes' levels (each kind's default and alternatives, the owner's answers of 15 Nov 2026),
every choice of every one sound and taken by the settings, the figures they work out to, the SBAF set as specified, and
the level module's own refusals."""
import copy
import json
import math

import pytest

from app import canned
from app import engine  # noqa: F401  (imd is imported after the engine, as the app does)
from app import imd as I
from app import levels as LV
from app import recipes as RC
from app import settings as ST

RAW = {r["id"]: r for r in canned.load()}
A_MERGED = "timesRate" in getattr(RC, "RELATIVE_TOKENS", ())       # the recipe model that reads level tokens (package A)
NOT_YET = "until package A is merged: the sequence model that binds and resolves level tokens"

# Each kind's levels: (default, the choices in order, the unit of a value of one's own).
EXPECTED = {
    "analyzer": None,                                              # 0 dBV: no choice
    "quick": {"level": ("100mv", ["100mv", "1v"], "V")},            # the generator's level, quiet to start with (0.57.0)
    "line-valve": {"level": ("1v", ["1v", "0.5v", "2v", "rated-3"], "V")},
    "line-solid": {"level": ("1v", ["1v", "0.5v", "2v", "rated-3"], "V")},
    "amp-valve": {"level": ("1w", ["1w", "third", "rated", "2.83v"], "W")},
    "amp-solid": {"level": ("1w", ["1w", "third", "rated", "2.83v"], "W")},
    "headphone-valve": {"level": ("1mw", ["1mw", "1v", "10mw"], "mW")},
    "headphone-solid": {"level": ("1mw", ["1mw", "1v", "10mw"], "mW")},
    "headphone-sbaf": {"level": ("1mw", ["1mw"], "mW"), "level33": ("same-power", ["same-power", "same-voltage"], None)},
    "phono-valve": {"level": ("5mv", ["5mv"], "mV")},
    "phono-solid": {"level": ("5mv", ["5mv"], "mV")},
    "phono-valve-mc": {"level": ("0.5mv", ["0.5mv"], "mV")},
    "phono-solid-mc": {"level": ("0.5mv", ["0.5mv"], "mV")},
    # the DAC recipes: levels re L1 are no choice; DAC: AES17's hour of gain stability is a switch, off unless chosen
    "dac-aes17": {"stability": ("skip", ["skip", "hour"], None)}, "dac-quick": None, "dac-posting": None, "dac-dsd": None,
}
CUSTOM_IN = {"V": 0.5}                                             # ... of an input level, which the Generator level limit (1 V) bounds
CUSTOM = {"V": 1.5, "W": 5.0, "mV": 10.0, "mW": 2.0}               # a value of one's own, one per unit


def device(**session):
    """A device project, as the recipe model's tests use: an 8 ohm load and a 50 W rating unless told otherwise."""
    s = {"dut": "device", "device": "x", "load": 8.0, "rated": 50.0, "ratedUnit": "W"}
    s.update(session)
    return ST.validate_patch(ST.defaults(), {"session": s})


def every_pick():
    """(recipe id, picks) for each choice of each level of each canned recipe (the others at their defaults), and a
    value of one's own for each level that takes one."""
    for rid, r in RAW.items():
        for pid, p in (r.get("levels") or {}).items():
            for c in p["choices"]:
                yield rid, {pid: c["id"]}
            if p.get("custom"):
                yield rid, {pid: (CUSTOM_IN if p.get("side") == "input" else {}).get(p["custom"], CUSTOM[p["custom"]])}


PICKS = list(every_pick())


def walk(v, fn):
    if LV.is_token(v):
        return fn(v)
    if isinstance(v, dict):
        return {k: walk(x, fn) for k, x in v.items()}
    return v


def relative(v):
    """A value worked out by the recipe model, not the level module ({"timesLoad"}, {"ceiling"}, {"rated"}, ...)."""
    return isinstance(v, dict) and not LV.is_token(v)


# -- the files ---------------------------------------------------------------------------------------------------------------
def test_each_canned_file_is_written_as_every_recipe_file_is():
    orders = []
    for p in canned.files():
        text = p.read_text(encoding="utf-8")
        d = json.loads(text)
        assert text == canned.dumps(d), p.name                               # one space of indent, the text as it is
        assert (d["format"], d["version"], d["builtin"]) == (canned.FORMAT, canned.VERSION, True) and "id" not in d
        assert list(d)[:4] == ["format", "version", "builtin", "order"] and list(d)[-1] == "steps"
        for st in d["steps"]:
            # a reconnect ask marked as undoing the step before carries its flag last, as RC.stored() writes every step
            keys = ["name", "meas", "settings", "load", "ask", "note", "limit", "onFail"] + (["askAfterPrevious"] if "askAfterPrevious" in st else []) \
                + (["switch"] if "switch" in st else []) \
                + (["bench"] if "bench" in st else [])                         # a step a switch turns on, its switch last as well; a bench change after it
            keys += ["seconds"] if st.get("meas") == "rest" else []        # (0.52.0) a timed rest's length, last
            keys += ["usesPrevious"] if "usesPrevious" in st else []        # (0.52.0) a step that uses the step before it
            assert list(st) == keys, (p.name, st["name"])
        orders.append(d["order"])
    assert len(set(orders)) == len(orders) == 17


def test_each_kind_offers_its_levels_with_the_canonical_default():
    """Line 1 V, amplifier 1 W, headphone 1 mW (1 V and 10 mW offered), phono its IEC 60098 level; every level of these
    also takes a value of one's own, and so does Quick check, at the generator, from 100 mV; Check the analyzer offers none."""
    assert set(RAW) == set(EXPECTED)
    for rid, want in EXPECTED.items():
        lv = RAW[rid].get("levels")
        if want is None:
            assert lv is None and not LV.tokens(RAW[rid])
            continue
        assert LV.check(lv) and list(lv) == list(want)
        for pid, (default, ids, custom) in want.items():
            assert (lv[pid]["default"], [c["id"] for c in lv[pid]["choices"]], lv[pid].get("custom")) == (default, ids, custom), rid
        LV.check_tokens(RAW[rid])
        switched = {st["switch"] for st in RAW[rid]["steps"] if st.get("switch")}          # a switch is used by the steps it turns on
        assert {t.get("param", "level") for _, _, _, t in LV.tokens(RAW[rid])} | switched == set(want)       # every level is used


def test_a_level_from_the_rated_output_is_refused_when_the_project_gives_none():
    """The owner's answer: refused before the recipe starts, naming the Project page's field (Rated output); no level
    falls back to another."""
    for rid in ("line-valve", "line-solid", "amp-valve", "amp-solid"):
        rated = [c for c in RAW[rid]["levels"]["level"]["choices"] if "rated" in c]
        assert rated and all("else" not in c for c in rated)
        for c in rated:
            bound = LV.apply(RAW[rid], {"level": c["id"]})
            why = LV.unmet(bound, device(rated=0.0))
            assert why.startswith("Step ") and "rated output" in why and "Project page" in why
            assert LV.unmet(bound, device()) is None
    assert ST.SCHEMA["session"]["rated"].label == "DUT rated output"


# -- every choice ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("rid,picks", PICKS, ids=[f"{r}-{json.dumps(p)}" for r, p in PICKS])
def test_every_choice_binds_and_its_words_read(rid, picks):
    bound = LV.apply(RAW[rid], picks)
    texts = [bound["about"], bound["needs"]] + [st[k] for st in bound["steps"] for k in ("name", "ask")]
    assert not any("{" + pid + "}" in t for t in texts for pid in RAW[rid]["levels"])              # every placeholder made words
    assert len(bound["about"]) <= 1000                                                           # what the recipe model keeps
    assert len(bound["needs"]) <= 300 or bound["needs"] == RAW[rid]["needs"]       # (the phono needs were longer at fd63fee: as they were)
    assert all(len(st["name"]) <= 80 and len(st["ask"]) <= 300 for st in bound["steps"])
    assert set(bound["picks"]) == set(RAW[rid]["levels"]) and set(bound["levelText"]) == set(RAW[rid]["levels"])


@pytest.mark.parametrize("rid,picks", PICKS, ids=[f"{r}-{json.dumps(p)}" for r, p in PICKS])
def test_every_choice_gives_values_the_settings_take(rid, picks):
    """Each step's level values at this choice, worked out against a device project with the loads the recipe connects,
    are values its settings accept (the rest of the step, the values the recipe model works out, is the next test's)."""
    bound = LV.apply(RAW[rid], picks)
    s = device()
    assert LV.unmet(bound, s) is None
    for st in bound["steps"]:
        if st["load"] is not None:
            s = ST.validate_patch(s, {"session": {"load": st["load"]}})
        patch = {g: {k: walk(v, lambda t: LV.resolve(t, s) if LV.is_bound(t) else t) for k, v in kv.items()}
                 for g, kv in st["settings"].items()}
        patch = {g: {k: v for k, v in kv.items() if not relative(v)} for g, kv in patch.items()}
        ST.validate_patch(s, patch)


@pytest.mark.skipif(not A_MERGED, reason=NOT_YET)
@pytest.mark.parametrize("rid,picks", PICKS, ids=[f"{r}-{json.dumps(p)}" for r, p in PICKS])
def test_every_choice_runs_through_the_recipe_model(rid, picks):
    """DESIGN 12.1 test 4, in its order: the file as written passes the check a user's recipe gets, is bound at the
    choice, and each step's patch, worked out by the recipe model against a device project with the loads the recipe
    connects (and, for the phono stages' S/N, with and without a gain measured before it), is taken by the settings."""
    clean = RC.check(copy.deepcopy(RAW[rid]))
    bound = LV.apply(clean, picks)
    s = device()
    for st in bound["steps"]:
        if st["load"] is not None:
            s = ST.validate_patch(s, {"session": {"load": st["load"]}})
        for prior in (None, {"gainDb": 40.0}):
            ST.validate_patch(s, RC.step_patch(st, s, prior))


@pytest.mark.skipif(not A_MERGED, reason=NOT_YET)
def test_the_app_s_built_in_recipes_are_the_files_bound_at_their_defaults():
    built = {r["id"]: r for r in RC.builtin()}
    assert list(built) == canned.ids()
    for rid, raw in RAW.items():
        b = LV.apply(raw)
        assert built[rid]["steps"] == b["steps"] and built[rid]["about"] == b["about"] and built[rid]["picks"] == b["picks"]


# -- the figures ---------------------------------------------------------------------------------------------------------------
def test_a_line_stage_at_each_level():
    r = RAW["line-solid"]
    b = LV.apply(r, {"level": "0.5v"})
    assert b["steps"][1]["name"] == "Gain and distortion at 0.5 V" and b["steps"][1]["settings"]["thd"]["outV"] == 0.5
    assert b["steps"][0]["name"] == "Noise and hum, as SNR re 0.5 V" and b["steps"][0]["settings"]["noise"]["snrRef"] == -6.021
    assert b["steps"][2]["settings"]["fr"]["outV"] == 0.5 == b["steps"][7]["settings"]["xtalk"]["outV"] and "at 0.5 V out" in b["about"]
    assert "0.01 % THD+N at 1 V" in b["about"]                                           # where the limit comes from stays said
    two = LV.apply(RAW["line-valve"], {"level": "2v"})
    assert two["steps"][1]["settings"]["thd"]["outV"] == 2.0 and two["steps"][0]["settings"]["noise"]["snrRef"] == 6.021
    own = LV.apply(r, {"level": 1.5})
    assert own["steps"][1]["settings"]["thd"]["outV"] == 1.5 and own["steps"][1]["name"] == "Gain and distortion at 1.5 V"
    r3 = LV.apply(r, {"level": "rated-3"})
    t = r3["steps"][1]["settings"]["thd"]["outV"]
    assert LV.is_bound(t) and r3["steps"][1]["name"] == "Gain and distortion at 3 dB under rated" and "at 3 dB under rated out into the load" in r3["about"]
    two_v = device(load=10000.0, rated=2.0, ratedUnit="V")
    assert LV.resolve(t, two_v) == 1.416 and LV.resolve(r3["steps"][0]["settings"]["noise"]["snrRef"], two_v) == round(20 * math.log10(2) - 3, 3)
    for st, was in zip(r3["steps"], LV.apply(r)["steps"]):                               # the steps that don't follow the level don't move
        if st["meas"] in ("tvf", "tvl", "maxout", "zout"):
            assert st == was


def test_a_power_amplifier_at_each_level():
    r = RAW["amp-solid"]
    b = LV.apply(r, {"level": "2.83v"})
    eight = device(load=8.0, rated=60.0)
    # "at 2.83 V": the noise step names 2.83 V too, as the reference it falls back to with no rating
    assert [st["name"] for st in b["steps"] if "at 2.83 V" in st["name"]] == [
        "Gain and distortion at 2.83 V", "Response at 2.83 V", "IMD at 2.83 V",
        "High-frequency intermodulation at 2.83 V", "Crosstalk at 2.83 V"]
    assert LV.resolve(b["steps"][1]["settings"]["thd"]["outW"], eight) == 1.001                 # 2.83 V into 8 ohms
    # (0.52.0: the steps after the power bandwidth one later, after the timed rest put before it)
    third = LV.apply(r, {"level": "third"})
    assert LV.resolve(third["steps"][8]["settings"]["imd"]["outW"], eight) == 20.0                  # a third of 60 W
    rated = LV.apply(RAW["amp-valve"], {"level": "rated"})
    assert LV.resolve(rated["steps"][11]["settings"]["xtalk"]["outW"], eight) == 60.0
    assert rated["steps"][2]["name"] == "Response at rated power"
    own = LV.apply(r, {"level": 5})
    assert [own["steps"][i]["settings"][g]["outW"] for i, g in ((1, "thd"), (2, "fr"), (8, "imd"), (9, "imd"), (10, "xtalk"))] == [5.0] * 5
    assert "a reading at 1 W, the response at 1 W, distortion across the band at half the rated power" in LV.apply(r)["about"]
    for amp in ("amp-valve", "amp-solid"):                                              # the modest level and the rated ones stay
        z = LV.apply(RAW[amp], {"level": "rated"})["steps"][-1]["settings"]["zout"]
        assert z["outW"] == 0.5
        n = LV.apply(RAW[amp], {"level": "rated"})["steps"][0]["settings"]["noise"]["snrRef"]
        assert n == {"else": 9.03, "ratedDbv": 0.0}


def test_a_phono_stage_at_its_level_and_at_one_s_own():
    for rid, mv, dbv in (("phono-valve", 5.0, -46.0), ("phono-solid", 5.0, -46.0), ("phono-valve-mc", 0.5, -66.0), ("phono-solid-mc", 0.5, -66.0)):
        b = LV.apply(RAW[rid])
        st = b["steps"]
        assert [st[0]["settings"]["thd"]["level"], st[2]["settings"]["fr"]["level"], st[3]["settings"]["tvf"]["level"],
                st[5]["settings"]["xtalk"]["level"]] == [dbv] * 4
        assert st[1]["settings"]["noise"]["snrRef"] == {"fromGain": {"else": dbv + 40.0, "mv": mv}}
        assert st[4]["settings"]["maxout"]["startLevel"] == dbv - 6.0 and st[4]["settings"]["maxout"]["top"] == dbv + 40.0
        assert st[0]["name"] == f"Gain and distortion at {mv:g} mV" and f"level, {mv:g} mV at 1 kHz" in b["about"]
        own = LV.apply(RAW[rid], {"level": 10})
        st = own["steps"]
        assert st[0]["settings"]["thd"]["level"] == -40.0 and st[1]["settings"]["noise"]["snrRef"] == {"fromGain": {"else": 0.0, "mv": 10.0}}
        assert st[4]["settings"]["maxout"]["startLevel"] == -46.0 and st[4]["settings"]["maxout"]["top"] == dbv + 40.0
        assert st[1]["name"] == "Noise and hum, inputs shorted, as SNR re the output for 10 mV"


# -- the SBAF set -----------------------------------------------------------------------------------------------------------------
SBAF = RAW["headphone-sbaf"]


def test_the_sbaf_set_is_the_one_asked_for():
    r = SBAF
    assert (r["name"], r["device"], r["session"]) == ("Headphone amplifier, 330 Ω and 33 Ω (SBAF)", "headphone", {"dut": "device"})
    ids = canned.ids()
    assert ids.index("headphone-sbaf") == ids.index("headphone-solid") + 1 == ids.index("phono-valve") - 1
    st = r["steps"]
    assert len(st) == 16 and [s["load"] for s in st] == [330.0] + [None] * 7 + [33.0] + [None] * 7
    assert [s["meas"] for s in st[:8]] == ["thd", "thd", "thd", "imd", "imd", "wave", "fr", "maxout"] == [s["meas"] for s in st[8:]]
    assert [s["limit"] for s in st] == ([False] * 7 + [None]) * 2                      # not graded; the clip level has no limit
    for s in st:
        g = s["settings"][s["meas"]]
        assert g["range"] == "Auto" and (s["meas"] == "maxout" or g["drive"] == "Output volts")
        assert "preset" not in s and (s["note"], s["onFail"]) == ("", "continue")
    unparam = lambda v: walk(v, lambda t: {k: x for k, x in t.items() if k != "param"})
    for a, b in zip(st[:8], st[8:]):                                                    # the 33 ohm set repeats all eight
        assert unparam(b["settings"]) == a["settings"]
        assert all(t.get("param") == "level33" for _, _, _, t in LV.tokens({"steps": [b]}))
        assert not any("param" in t for _, _, _, t in LV.tokens({"steps": [a]}))
    thd = [s["settings"]["thd"] for s in st[:3]]
    assert [g["freq"] for g in thd] == [1000.0, 20.0, 50.0] and all(g["band"] == "20-20k" and g["weight"] == "None" for g in thd)
    one, two = st[3]["settings"]["imd"], st[4]["settings"]["imd"]
    assert (one["std"], one["f1"], one["f2"], one["ratio"], one["kind"]) == ("Custom", 600.0, 1700.0, 1.0, "Difference")
    assert (two["std"], two["f1"], two["f2"], two["ratio"], two["kind"]) == ("Custom", 50.0, 7000.0, 2.0, "Sidebands")
    assert one["ccifRef"] == "Both, RMS" and "ccifRef" not in two                      # difference tones against both, RMS, whatever the page stands at
    w = st[5]["settings"]["wave"]
    assert (w["shape"], w["freq"]) == ("Square", 10.0)
    assert st[6]["settings"]["fr"]["stop"] == {"timesRate": 0.48} and 0.48 < 0.49
    m = st[7]["settings"]["maxout"]
    assert (m["mode"], m["metric"], m["target"], m["top"]) == ("One frequency", "THD+N", 1, {"ceiling": True})     # clip: 1 % THD+N
    b = LV.apply(r)
    assert "not graded" in b["about"] and "about 0.3 Hz, which tilts a 10 Hz square by about 9 %" in b["about"]
    assert "Marv" not in r["name"] and "SBAF" in r["name"]
    assert [s["name"] for s in b["steps"]][:2] == ["1 kHz into 330 Ω at 1 mW", "20 Hz into 330 Ω at 1 mW"]
    assert b["steps"][8]["name"] == "1 kHz into 33 Ω at 1 mW (same power as 330 Ω)" and b["steps"][15]["name"] == "Clipping (1 % THD+N) into 33 Ω"
    assert "into a 330 Ω resistor at 1 mW and then a 33 Ω one at 1 mW (same power as 330 Ω), the same eight steps" in b["about"]
    assert "which is what “in all” means in their names" in b["about"]


def test_the_sbaf_levels_work_out_as_the_owner_answered():
    """1 mW worked out from the 330 ohm load (0.574 V, not a fixed 0.548 V); into 33 ohms the same power by default
    (0.18 V), the same voltage offered; the square's RMS the level (2 x it peak to peak)."""
    b = LV.apply(SBAF)
    s330, s33 = device(load=330.0), device(load=33.0)
    st = b["steps"]
    v = lambda i, g, k, s: LV.resolve(st[i]["settings"][g][k], s)
    assert v(0, "thd", "outV", s330) == v(1, "thd", "outV", s330) == v(6, "fr", "outV", s330) == 0.5745
    assert (v(3, "imd", "outV", s330), v(4, "imd", "outV", s330), v(5, "wave", "outVpp", s330)) == (0.8124, 0.7707, 1.149)
    assert v(8, "thd", "outV", s33) == v(14, "fr", "outV", s33) == 0.1817 and v(13, "wave", "outVpp", s33) == 0.3633
    assert LV.unmet(b, device(load=0.0)) is None                                            # the steps connect their own loads
    sv = LV.apply(SBAF, {"level33": "same-voltage"})
    assert sv["steps"][8]["settings"]["thd"]["outV"] == 0.5745 and sv["steps"][11]["settings"]["imd"]["outV"] == 0.8124   # needs no load
    assert sv["steps"][8]["name"] == "1 kHz into 33 Ω at 0.574 V (same V as 330 Ω)"
    own = LV.apply(SBAF, {"level": 2})
    assert LV.resolve(own["steps"][0]["settings"]["thd"]["outV"], s330) == 0.8124 and own["steps"][0]["name"] == "1 kHz into 330 Ω at 2 mW"
    assert LV.resolve(own["steps"][8]["settings"]["thd"]["outV"], s33) == 0.2569                     # 2 mW into 33 ohms
    assert own["steps"][8]["name"] == "1 kHz into 33 Ω at 2 mW (same power as 330 Ω)"
    assert SBAF["levels"]["level"]["choices"][0]["label"] == "1 mW"


# The owner's naming of the SBAF set (Scheme B, 17 Nov 2026): one skeleton for all sixteen, the load first and the level
# second; an entry held the same as the 330 ohm level says what it comes to, then the rule.
SBAF_NAMES = ["1 kHz into {load} at {lv}", "20 Hz into {load} at {lv}", "50 Hz into {load} at {lv}",
              "600 Hz + 1.7 kHz 1:1 into {load} at {lv} in all", "50 Hz + 7 kHz 2:1 into {load} at {lv} in all",
              "10 Hz square into {load} at {lv}", "Response into {load} at {lv}", "Clipping (1 % THD+N) into {load}"]


@pytest.mark.parametrize("asked,a,b", [
    (None, "1 mW", "1 mW (same power as 330 Ω)"),
    ({"level33": "same-voltage"}, "1 mW", "0.574 V (same V as 330 Ω)"),
    ({"level": 5}, "5 mW", "5 mW (same power as 330 Ω)"),
    ({"level": 5, "level33": "same-voltage"}, "5 mW", "1.28 V (same V as 330 Ω)"),
])
def test_the_sbaf_names_say_the_load_then_the_level_and_what_the_33_ohm_level_comes_to(asked, a, b):
    """Scheme B: every step named "<test> into <load> at <level>"; the 33 ohm level's words are the 330 ohm level's power
    (or its voltage into 330 ohms) worked out, then the rule in brackets (never a comma: the CSV), following a level of
    one's own typed into 330 ohms. Under 80 characters, the response under 50."""
    r = LV.apply(SBAF, asked)
    assert r["levelText"] == {"level": a, "level33": b}
    want = [n.format(load="330 Ω", lv=a) for n in SBAF_NAMES] + [n.format(load="33 Ω", lv=b) for n in SBAF_NAMES]
    assert [s["name"] for s in r["steps"]] == want
    assert all(len(s["name"]) < 80 and "," not in s["name"] for s in r["steps"])
    assert len(r["steps"][6]["name"]) < 50 and len(r["steps"][14]["name"]) < 50
    lv = LV.check(SBAF["levels"])
    assert LV.short(lv, "level33", r["picks"]["level33"], r["picks"]) == b


def test_the_sbaf_steps_9_and_12_read_as_the_owner_wrote_them():
    power, volts = LV.apply(SBAF), LV.apply(SBAF, {"level33": "same-voltage"})
    assert power["steps"][8]["name"] == "1 kHz into 33 Ω at 1 mW (same power as 330 Ω)"
    assert volts["steps"][8]["name"] == "1 kHz into 33 Ω at 0.574 V (same V as 330 Ω)"
    assert power["steps"][11]["name"] == "600 Hz + 1.7 kHz 1:1 into 33 Ω at 1 mW (same power as 330 Ω) in all"
    assert volts["steps"][11]["name"] == "600 Hz + 1.7 kHz 1:1 into 33 Ω at 0.574 V (same V as 330 Ω) in all"


def test_an_entry_held_the_same_as_another_level_falls_back_to_its_rule():
    """Words that can't be worked out without the project (the other level from the rated output) are the rule alone,
    or the recipe's own short words for the entry; without the picks, the same."""
    lv = LV.check({"level": {"label": "L", "default": "third", "choices": [{"id": "third", "label": "A third", "rated": -4.7712},
                                                                          {"id": "1w", "label": "1 W", "watts": 1}]},
                   "level4": {"label": "Into 4 Ω", "default": "p", "choices": [
                       {"id": "p", "label": "Same power as 8 Ω", "same": "level", "keep": "W", "at": 8},
                       {"id": "v", "label": "Same voltage as 8 Ω", "short": "the 8 Ω volts", "same": "level", "keep": "V", "at": 8}]}})
    assert [c["short"] for c in lv["level4"]["choices"]] == ["same power as 8 Ω", "the 8 Ω volts"]
    third = LV.picks(lv)
    assert (LV.short(lv, "level4", "p", third), LV.short(lv, "level4", "v", third)) == ("same power as 8 Ω", "the 8 Ω volts")
    assert LV.short(lv, "level4", "p") == "same power as 8 Ω"
    one = LV.picks(lv, {"level": "1w"})
    assert (LV.short(lv, "level4", "p", one), LV.short(lv, "level4", "v", one)) == ("1 W (same power as 8 Ω)", "2.83 V (same V as 8 Ω)")


@pytest.mark.parametrize("i,load", [(3, 330.0), (4, 330.0), (11, 33.0), (12, 33.0)])
def test_the_sbaf_two_tones_play_at_the_single_tone_s_power(i, load):
    """1:1, each tone 3 dB under the single tone; 2:1, the low tone about 1 dB under it: their power together is the
    single tone's (the level is the composite's peak given as a sine's, as the IMD page sets it)."""
    st = LV.apply(SBAF)["steps"]
    s = device(load=load)
    single = LV.resolve(st[0 if i < 8 else 8]["settings"]["thd"]["outV"], s)            # the set's 1 kHz tone
    g = st[i]["settings"]["imd"]
    a1, a2 = I.amplitudes(20 * math.log10(LV.resolve(g["outV"], s)), g["ratio"])
    assert abs(10 * math.log10((a1 * a1 + a2 * a2) / 2 / (single * single))) < 0.005      # dB, the values rounded to 4 figures
    low = 20 * math.log10(a1 / math.sqrt(2) / single)
    assert abs(low - {1.0: -3.0103, 2.0: -0.9691}[g["ratio"]]) < 0.01


# -- the module's refusals and words ------------------------------------------------------------------------------------------
def test_what_the_level_module_refuses():
    for bad, why in (({"level": {"label": "L", "default": "x", "choices": [{"id": "a", "label": "A", "volts": 1}]}}, "default"),
                     ({"level": {"label": "L", "default": "a", "choices": [{"id": "a", "label": "A", "volts": 1, "watts": 1}]}}, "not both"),
                     ({"level": {"label": "L", "default": "a", "choices": [{"id": "a", "label": "A", "mv": 5, "dbv": -40}]}}, "aren't the same"),
                     ({"Level": {"label": "L", "default": "a", "choices": [{"id": "a", "label": "A", "volts": 1}]}}, "lower-case"),
                     ({"level": {"label": "L", "default": "a", "choices": [{"id": "a", "label": "A", "same": "level", "keep": "V", "at": 8}]}}, "another level")):
        with pytest.raises(LV.LevelError) as e:
            LV.check(bad)
        assert why in str(e.value)
    line = RAW["line-solid"]
    for steps, why in (([{"meas": "thd", "settings": {"thd": {"outV": {"level": "V", "param": "nope"}}}}], "no level named"),
                       ([{"meas": "thd", "settings": {"thd": {"level": {"level": "dBV", "times": 2}}}}], "times goes with"),
                       ([{"meas": "thd", "settings": {"thd": {"outV": {"level": "V", "is": {}}}}}], "not 'is'")):
        with pytest.raises(LV.LevelError) as e:
            LV.apply({"name": "x", "levels": line["levels"], "steps": steps})
        assert why in str(e.value)
    with pytest.raises(LV.LevelError) as e:
        LV.apply(line, {"level": "9v"})
    assert "no entry" in str(e.value)
    with pytest.raises(LV.LevelError) as e:
        LV.apply(SBAF, {"level33": 1.0})
    assert "takes no value of one's own" in str(e.value)
    with pytest.raises(LV.LevelError) as e:
        LV.apply(line, {"level": 500})
    assert "outside" in str(e.value)
    assert LV.describe({"level": "V", "dB": -6}, line["levels"]) == "measurement level, in volts, 6 dB down"
    assert LV.describe({"level": "V", "times": 2, "param": "level33"}, SBAF["levels"]) == "level into 33 Ω, in volts, times 2"


def test_the_same_power_as_a_rated_watts_level_is_that_power_into_the_other_load():
    """A level "the same power as {level} gives into 8 Ω" where {level} is a third of the rated output. A level taken
    from a rating in watts is that power into whatever load (R1 of the outside review, 17 Nov 2026, which undid decision
    22's "50 W into 8 Ω is that voltage into any load"): rated 6 W into 4 Ω, a third is 2 W, into 8 Ω as into 4 Ω, and
    that power is held into the load connected. A level held at the same voltage is that power's voltage into 8 Ω, 4 V.
    A rating in volts is a voltage: a third of the power of 4 V is 2.31 V, 2/3 W into 8 Ω, held into the 4 Ω."""
    from app import levels as LV
    from app import settings as ST
    lv = {"level": {"label": "L", "default": "third", "choices": [{"id": "third", "label": "A third", "short": "a third", "rated": -4.7712}]},
          "level4": {"label": "Into 4", "default": "same", "choices": [{"id": "same", "label": "Same power", "short": "same", "same": "level", "keep": "W", "at": 8},
                                                                    {"id": "volts", "label": "Same voltage", "short": "same V", "same": "level", "keep": "V", "at": 8}]}}
    recipe = {"name": "x", "levels": lv, "steps": [{"name": "s", "meas": "thd", "settings": {"thd": {"outW": {"level": "W", "param": "level4"}}}}]}
    tok = LV.apply(recipe)["steps"][0]["settings"]["thd"]["outW"]
    same_v = LV.apply(dict(recipe, steps=[{"name": "s", "meas": "thd", "settings": {"thd": {"outV": {"level": "V", "param": "level4"}}}}]),
                      {"level4": "volts"})["steps"][0]["settings"]["thd"]["outV"]
    s = ST.defaults()
    s["session"].update({"dut": "device", "rated": 6.0, "ratedUnit": "W", "load": 4.0})
    assert LV.resolve(tok, s) == 2.0                                        # a third of 6 W, held as 2 W into the 4 Ω connected
    assert LV.resolve(tok, LV.with_load(s, 8.0)) == 2.0                     # a step connects 8 Ω: still 2 W
    assert LV.resolve(same_v, s) == LV.resolve(same_v, LV.with_load(s, 8.0)) == 4.0     # 2 W into 8 Ω is 4 V, into any load
    s["session"]["load"] = 8.0                                              # the Project page names 8 Ω: 6 W into 8 Ω
    assert LV.resolve(tok, s) == 2.0
    s["session"].update({"rated": 4.0, "ratedUnit": "V", "load": 4.0})      # rated 4 V: a third of its power into 8 Ω is 2/3 W, held into 4 Ω
    assert abs(LV.resolve(tok, s) - 4.0 * 4.0 / 8.0 / 3.0) < 0.002
    assert LV.resolve(same_v, s) == pytest.approx(2.309, abs=0.001)         # and its voltage the same into any load


def test_a_level_has_a_side_and_an_input_level_is_a_voltage():
    """A level is the device's output level (the default) or its input level; an input level can't be a power."""
    from app import levels as LV
    lv = {"level": {"label": "L", "default": "a", "side": "input", "choices": [{"id": "a", "label": "5 mV", "short": "5 mV", "mv": 5.0}]}}
    assert LV.check(lv)["level"]["side"] == "input"
    assert "side" not in LV.check({"level": {"label": "L", "default": "a", "choices": [{"id": "a", "label": "1 V", "short": "1 V", "volts": 1.0}]}})["level"]
    with pytest.raises(LV.LevelError, match="is a power"):
        LV.check({"level": {"label": "L", "default": "a", "side": "input", "choices": [{"id": "a", "label": "1 W", "short": "1 W", "watts": 1.0}]}})
    with pytest.raises(LV.LevelError, match="typed in V, mV or dBV"):
        LV.check({"level": {"label": "L", "default": "a", "side": "input", "custom": "W", "choices": [{"id": "a", "label": "1 V", "short": "1 V", "volts": 1.0}]}})
    with pytest.raises(LV.LevelError, match="side is"):
        LV.check({"level": {"label": "L", "default": "a", "side": "sideways", "choices": [{"id": "a", "label": "1 V", "short": "1 V", "volts": 1.0}]}})


def test_the_side_of_every_built_in_level_is_worked_out_from_its_steps():
    """The amplifier, line and headphone recipes' levels are the device's output; the phono recipes' are its input (the
    cartridge's level, bound through the gain); every setting a built-in binds is one a level can set."""
    from app import recipes as RC
    sides = {}
    for raw in RC.canned_raw():
        if raw.get("levels"):
            sides[raw["id"]] = RC.level_sides(RC.check(raw)["levels"], raw["steps"])
    assert sides["line-solid"] == {"level": "output"} and sides["amp-valve"] == {"level": "output"}
    assert sides["headphone-sbaf"] == {"level": "output", "level33": "output"}
    assert sides["phono-solid"] == {"level": "input"} and sides["phono-valve-mc"] == {"level": "input"}
    assert all(RC.public(raw)["levels"][n].get("side") == sd for raw in RC.canned_raw() if raw.get("levels") for n, sd in sides[raw["id"]].items())


# -- a token's unit against its setting's (the owner's rule of 16 Nov 2026) ----------------------------------------------------
SIDED = sorted(gk for gk in ST.LEVEL_SIDE if gk[0] != "imp")      # every setting a level can set in a step (Impedance is never one)


def in_force(g, k):
    """The settings of group g that put g.k in force where the app's defaults, which every step starts from, don't (its
    Level control, its mode)."""
    f = ST.SCHEMA[g][k]
    whole = {x: y.default for x, y in ST.SCHEMA[g].items()}
    out = {}
    for clause in (getattr(f.relevant, "when", "") if f.relevant is not None and not f.relevant(whole) else "").split(" and "):
        m = RC._CLAUSE.match(clause)
        if m and m.group(2) == "==" and whole.get(m.group(1)) != m.group(3):
            out[m.group(1)] = m.group(3)
    return out


def one_step(g, k, v, levels, meas=None, **step):
    return {"name": "Units", "levels": levels, "steps": [dict({"meas": meas or g, "settings": {g: dict(in_force(g, k), **{k: v})}}, **step)]}


def volts(x=0.5, **lv):
    return {"level": dict({"label": "Measurement level", "default": "a", "choices": [{"id": "a", "label": "The level", "volts": x}]}, **lv)}


def watts(x=2.0, **lv):
    return {"level": dict({"label": "Measurement level", "default": "a", "choices": [{"id": "a", "label": "The level", "watts": x}]}, **lv)}


def kind_of(unit):
    return "V" if unit in ("V", "mV", "dBV", "Vpp") else "W" if unit in ("W", "mW") else None


@pytest.mark.parametrize("g,k", SIDED, ids=[f"{g}.{k}" for g, k in SIDED])
@pytest.mark.parametrize("unit", LV.UNITS)
def test_a_token_of_the_setting_s_kind_plays_in_the_setting_s_unit_and_one_across_kinds_is_refused(g, k, unit):
    """Every (setting, token unit) pair: a token of the setting's kind (V, mV and dBV among themselves; W and mW) is
    accepted and plays the level converted into the setting's unit, the same as a token in the setting's own unit; one
    across kinds is refused at check, naming the step, the setting and both units. A peak-to-peak setting takes V or mV
    with times (the waveform's peak to peak over its RMS)."""
    su = ST.SCHEMA[g][k].unit
    tok = {"level": unit} if su != "Vpp" else {"level": unit, "times": 2.0} if unit != "dBV" else {"level": unit}
    lv = volts() if kind_of(su) == "V" else watts()
    ok = (kind_of(unit) == kind_of(su)) and not (su == "Vpp" and unit == "dBV")
    r = one_step(g, k, tok, lv)
    if su == "Vpp":                                   # times 2 is a square's peak to peak over its RMS: the step says square
        r["steps"][0]["settings"][g]["shape"] = "Square"
    if not ok:
        with pytest.raises(RC.RecipeError) as e:
            RC.check(r)
        assert (e.value.step, e.value.field) == (0, "settings")
        assert str(e.value).startswith(f"step 1: {g}.{k}: it is in {su}") and f"not {unit}" in str(e.value)
        return
    clean = RC.check(r)
    got = LV.apply(clean)["steps"][0]["settings"][g][k]
    own = {"V": "V", "dBV": "dBV", "W": "W", "Vpp": "V"}[su]
    r2 = one_step(g, k, dict(tok, level=own), lv)
    r2["steps"][0]["settings"][g].update({"shape": "Square"} if su == "Vpp" else {})
    same = LV.apply(RC.check(r2))["steps"][0]["settings"][g][k]
    assert got == pytest.approx(same, rel=1e-3, abs=1e-3)
    want = {"V": 0.5, "dBV": 20 * math.log10(0.5), "W": 2.0, "Vpp": 1.0}[su]
    assert got == pytest.approx(want, rel=1e-3, abs=1e-3)


def test_a_vpp_setting_takes_a_volts_token_only_with_times():
    with pytest.raises(RC.RecipeError, match=r"step 1: wave.outVpp: it is in Vpp: .* not V without times"):
        RC.check(one_step("wave", "outVpp", {"level": "V"}, volts()))
    r = one_step("wave", "outVpp", {"level": "mV", "times": 2}, {"level": {"label": "L", "default": "a", "choices": [{"id": "a", "label": "5 mV", "mv": 5}]}})
    r["steps"][0]["settings"]["wave"]["shape"] = "Square"
    assert LV.apply(RC.check(r))["steps"][0]["settings"]["wave"]["outVpp"] == 0.01


@pytest.mark.parametrize("shape,times,ok", [(None, 2.0, False), (None, 3.4641, False), ("Square", 2.8284, False), ("Square", 3.46, False),
                                            ("Triangle", 2.0, False), ("Square", 2.0, True), ("Triangle", 3.46, True), ("Triangle", 3.4641, True)])
@pytest.mark.parametrize("key", ["outVpp", "vpp"])
def test_a_level_on_a_peak_to_peak_is_the_shape_s_own_times_with_the_shape_set_in_the_step(key, shape, times, ok):
    """Final pass, the levels check: a token's times on a peak-to-peak setting turns the level's RMS into the wave's peak
    to peak, and the check took any times, the shape left to the page (whose default is Square). A times written for a
    triangle (3.46) or a sine (2.83) played a square at 1.73 or 1.41 times the level's RMS: 3 W for 1 W into 8 Ω. The
    step sets the shape itself, and times is that shape's peak to peak over its RMS (2 for a square, 3.46 for a
    triangle, within 0.03 dB), refused at the check otherwise, naming the step and the setting; dB moves the level."""
    g = {key: {"level": "V", "times": times}, "drive": "Output volts" if key == "outVpp" else "Generator"}
    if shape:
        g["shape"] = shape
    r = {"name": "Shapes", "levels": volts(1.0), "steps": [{"meas": "wave", "settings": {"wave": g}}]}
    if ok:
        vpp = LV.apply(RC.check(r))["steps"][0]["settings"]["wave"][key]
        assert vpp == pytest.approx(times, abs=1e-3)                        # 1 V RMS: the shape's own peak to peak
        return
    with pytest.raises(RC.RecipeError) as e:
        RC.check(r)
    assert (e.value.step, e.value.field) == (0, "settings") and str(e.value).startswith(f"step 1: wave.{key} (")
    if shape is None:
        assert "set the shape (Shape, wave.shape) in this step" in str(e.value)
    else:
        want = "2" if shape == "Square" else "3.46"
        assert f"isn't a {shape.lower()}'s peak to peak over its RMS ({want})" in str(e.value) and f"Make times {want}" in str(e.value)
    if (shape, times) == ("Square", 2.8284):
        assert "the square would play 1.41 times the level's RMS (+3.0 dB)" in str(e.value)


def test_offsets_and_bound_tokens_convert_the_same_way_and_the_words_say_the_unit_played():
    """dB and times are kept through the conversion (times becomes dB in dBV); a token worked out against the project
    (a watts level on a volts setting) is bound in the setting's unit; the check's words name that unit."""
    lv = volts()
    get = lambda g, k, t, l=lv: LV.apply(RC.check(one_step(g, k, t, l)))["steps"][0]["settings"][g][k]   # noqa: E731
    assert get("thd", "level", {"level": "V", "times": 2}) == 0.0                     # 1 V: 0 dBV
    assert get("thd", "outV", {"level": "mV", "dB": -6}) == pytest.approx(0.5 * 10 ** (-6 / 20), rel=1e-3)
    assert get("thd", "outV", {"level": "dBV", "dB": 6.0206}) == pytest.approx(1.0, rel=1e-3)
    bound = get("thd", "outV", {"level": "mV"}, watts())                              # 2 W: needs the load, so bound in V
    assert LV.is_bound(bound) and bound["level"] == "V" and LV.resolve(bound, device(load=8.0)) == 4.0
    snr = get("noise", "snrRef", {"level": "V"}, watts())
    assert snr["level"] == "dBV" and LV.resolve(snr, device(load=8.0)) == pytest.approx(20 * math.log10(4.0), abs=1e-3)
    assert RC.token_words({"level": "mV"}, lv, "V") == "measurement level, in volts"
    assert RC.token_words({"level": "V", "times": 2}, lv, "dBV") == "measurement level, in dBV, 6.02 dB up"
    assert RC.token_words({"level": "V"}, lv) == "measurement level, in volts"


def test_the_rated_form_takes_w_or_v_of_its_setting_s_kind():
    """{"rated": dB, "unit": ...}: "W" or "V" only, of the setting's kind; V on a dBV setting is given in dBV."""
    for unit, g, k, why in (("mW", "tvf", "outW", "unit is \"W\" or \"V\""), ("w", "thd", "outV", "unit is \"W\" or \"V\""),
                            ("dBV", "noise", "snrRef", "unit is \"W\" or \"V\""), ("W", "thd", "outV", "in W can't set a setting in V"),
                            ("V", "thd", "outW", "in V can't set a setting in W")):
        with pytest.raises(RC.RecipeError, match=why):
            RC.check(one_step(g, k, {"rated": 0, "unit": unit}, {}))
    snr = RC.check(one_step("noise", "snrRef", {"rated": -3, "unit": "V", "else": 0.0}, {}))["steps"][0]["settings"]["noise"]["snrRef"]
    assert RC.resolve(snr, device(rated=2.0, ratedUnit="V"), None, "dBV") == pytest.approx(20 * math.log10(2.0) - 3, abs=1e-3)
    assert RC.resolve(snr, device(rated=0.0), None, "dBV") == 0.0                      # the else, in the setting's unit
    assert RC.resolve({"rated": -3.0103, "unit": "W", "else": 1.0}, device(), None, "W") == pytest.approx(25.0, rel=1e-3)


LOAD_MISSING = "1 W needs the load on the device's output: name it on the Project page, or choose a level in volts"


def test_with_nothing_connected_no_load_is_left_over():
    """A load named for a device before stays in the project; with nothing connected it is no load: a watts level on a
    volts setting, and timesLoad, are refused as with a device and no load, in the one missing-load message (decision
    28: "1 mW needs the load on the device's output: name it on the Project page, or choose a level in volts")."""
    tok = LV.apply(RC.check(one_step("thd", "outV", {"level": "V"}, watts(1.0))))["steps"][0]["settings"]["thd"]["outV"]
    none = device(dut="none", load=8.0)
    assert LV.resolve(tok, device(load=8.0)) == pytest.approx(2.828, abs=1e-3)
    for s in (none, device(load=0.0)):                                                  # nothing connected, or a device and no load: one message
        with pytest.raises(LV.LevelError) as e:
            LV.resolve(tok, s)
        assert str(e.value) == LOAD_MISSING
    bound = LV.apply(RC.check(one_step("thd", "outV", {"level": "V"}, watts(1.0))))
    assert LV.unmet(bound, none) == f"Step 1, {bound['steps'][0]['name']}: " + LOAD_MISSING and LV.unmet(bound, device(load=8.0)) is None
    with pytest.raises(RC.RecipeError) as e:
        RC.resolve({"timesLoad": 2}, none)
    assert str(e.value) == "a value of twice the load needs the load on the device's output: name it on the Project page"
    with pytest.raises(RC.RecipeError) as e:                                            # on a step: the setting named
        RC.step_patch({"settings": {"zout": {"load2": {"timesLoad": 10}}}}, none)
    assert str(e.value) == "“Second load” (10 times the load) needs the load on the device's output: name it on the Project page"
    assert RC.resolve({"timesLoad": 2}, device(load=8.0)) == 16.0
    v = LV.apply(RC.check(one_step("thd", "outW", {"level": "W"}, {"level": {"label": "L", "default": "a", "choices": [
        {"id": "a", "label": "2 V", "short": "2 V", "volts": 2.0}]}})))["steps"][0]["settings"]["thd"]["outW"]
    with pytest.raises(LV.LevelError, match=r"^2 V needs the load on the device's output: name it on the Project page, or choose a level in watts$"):
        LV.resolve(v, device(load=0.0))


def test_a_rating_in_watts_with_no_load_says_the_load_is_missing():
    third = {"level": {"label": "L", "default": "t", "choices": [{"id": "t", "label": "A third", "short": "a third", "rated": -4.7712}]}}
    bound = LV.apply(RC.check(one_step("thd", "outW", {"level": "W"}, third)))
    assert "gives it in watts and names no load" in LV.unmet(bound, device(rated=6.0, load=0.0))
    assert "the Project page gives none" in LV.unmet(bound, device(rated=0.0))
    with pytest.raises(RC.RecipeError, match="gives it in watts and names no load"):
        RC.resolve({"ratedDbv": 0}, device(rated=6.0, load=0.0))


# -- what check() looks at inside a relative value, and where a token may sit --------------------------------------------------
MALFORMED = [("zout", "load2", {"timesLoad": "x"}, "timesLoad is a number over 0"),
             ("zout", "load2", {"timesLoad": -2}, "timesLoad is a number over 0"),
             ("noise", "snrRef", {"fromGain": {"mv": 0}}, "mv is a number of millivolts over 0"),
             ("noise", "snrRef", {"fromGain": {"else": -6}}, "fromGain needs mv"),
             ("noise", "snrRef", {"fromGain": 5}, "fromGain is an object"),
             ("noise", "snrRef", {"fromGain": {"mv": 5, "gain": 3}}, "not 'gain'"),
             ("tvf", "outV", {"rated": "lots"}, "rated is a number"),
             ("noise", "snrRef", {"ratedDbv": "lots"}, "ratedDbv is a number"),
             ("fr", "stop", {"timesRate": "half"}, "timesRate is a number over 0"),
             ("thd", "outV", {"nonsense": 1}, "a setting's value is a plain value"),
             ("maxout", "top", {"ceiling": False}, "ceiling is true"),
             ("tvf", "outV", {"rated": -3, "else": None}, "else is a number"),
             ("thd", "freq", {"timesLoad": 2}, "timesLoad is for a setting in ohms"),
             ("thd", "freq", {"fromGain": {"mv": 5}}, "it goes on an output level in dBV"),
             ("thd", "freq", {"rated": -3}, "it goes on an output level in V, W or dBV"),
             ("noise", "snrRef", {"ceiling": True}, "goes on a level at the device's input"),
             ("thd", "outV", {"timesRate": 0.5}, "timesRate is for a setting in Hz")]


@pytest.mark.parametrize("g,k,v,why", MALFORMED, ids=[f"{g}.{k}-{json.dumps(v)}" for g, k, v, _ in MALFORMED])
def test_a_malformed_or_misplaced_relative_value_is_refused_naming_its_step_and_setting(g, k, v, why):
    with pytest.raises(RC.RecipeError) as e:
        RC.check(one_step(g, k, v, {}))
    assert str(e.value).startswith(f"step 1: {g}.{k}: ") and why in str(e.value) and (e.value.step, e.value.field) == (0, "settings")


@pytest.mark.parametrize("v", [{"timesLoad": "x"}, {"fromGain": {"mv": 0}}, {"fromGain": {"else": -6}}, {"fromGain": 5},
                               {"rated": "lots"}, {"ratedDbv": "lots"}, {"timesRate": "half"}, {"nonsense": 1}])
def test_resolve_says_what_it_can_t_work_out_as_a_recipe_error(v):
    with pytest.raises(RC.RecipeError):
        RC.resolve(v, device(rated=50.0), {"gainDb": 20.0})


NESTED = [("thd", "outW", {"timesLoad": {"level": "W"}}), ("thd", "outV", {"rated": {"level": "dBV"}, "unit": "V", "else": 1}),
          ("zout", "load2", {"timesLoad": {"level": "V"}}), ("fr", "stop", {"timesRate": {"level": "V"}}),
          ("maxout", "top", {"ceiling": {"level": "V"}}), ("noise", "snrRef", {"fromGain": {"mv": {"timesLoad": {"level": "mV"}}}})]


@pytest.mark.parametrize("g,k,v", NESTED, ids=[f"{g}.{k}-{json.dumps(v)}" for g, k, v in NESTED])
def test_a_token_nested_where_none_can_sit_is_refused(g, k, v):
    with pytest.raises(RC.RecipeError) as e:
        RC.check(one_step(g, k, v, volts()))
    assert str(e.value) == f"step 1: {g}.{k}: {RC.TOKEN_PLACES}"


def test_a_token_sits_as_the_value_in_fromgain_or_as_rated_s_else():
    for g, k, v, lv in (("thd", "outV", {"level": "V"}, volts()), ("noise", "snrRef", {"fromGain": {"mv": {"level": "mV"}, "else": {"level": "dBV", "dB": 40}}}, volts(side="input")),
                        ("tvf", "outV", {"rated": -3, "unit": "V", "else": {"level": "V"}}, volts()),
                        ("noise", "snrRef", {"ratedDbv": 0, "else": {"level": "dBV"}}, volts())):
        assert RC.check(one_step(g, k, v, lv))["steps"][0]["settings"][g][k] == v
    with pytest.raises(RC.RecipeError, match="fromGain's mv is in millivolts: a level token in it is in V, mV or dBV, not W"):
        RC.check(one_step("noise", "snrRef", {"fromGain": {"mv": {"level": "W"}}}, watts()))
    with pytest.raises(RC.RecipeError, match="else: the setting is in V: a level token on it is in V, mV or dBV"):
        RC.check(one_step("tvf", "outV", {"rated": -3, "unit": "V", "else": {"level": "W"}}, watts()))


# -- a level worked out as the input, and the words of levels and texts ---------------------------------------------------------
def test_a_level_worked_out_as_the_input_that_offers_a_power_is_refused_saying_where_its_side_came_from():
    lv = {"level": {"label": "Measurement level", "default": "v", "choices": [{"id": "v", "label": "1 V", "volts": 1}, {"id": "1w", "label": "1 W", "watts": 1}]}}
    r = {"name": "A5", "session": {"dut": "device"}, "levels": lv,
         "steps": [{"meas": "thd", "settings": {"thd": {"drive": "Generator", "level": {"level": "dBV"}}}}]}
    with pytest.raises(RC.RecipeError) as e:
        RC.check(r)
    assert e.value.field == "levels" and "the entry “1 W” is a power" in str(e.value)
    assert "its side was worked out as the device's input from step 1 (Generator level)" in str(e.value)
    for other in ({"custom": "W"}, ):
        with pytest.raises(RC.RecipeError, match="worked out as the device's input"):
            RC.check(dict(r, levels={"level": dict(lv["level"], choices=lv["level"]["choices"][:1], **other)}))


def test_level_words_read_plainly_and_each_kind_has_one_range():
    """No exponent notation in a level's words or its bounds (10 µV, 1 µW, 1000 W); a dBV value of one's own to 2
    decimals; V, mV and dBV span the same volts, W and mW the same watts."""
    for unit, (lo, hi) in LV.BOUNDS.items():
        for x in (lo, hi, lo * 3.3, hi / 7):
            assert "e" not in LV.fmt(x, unit).replace("µ", ""), (x, unit)
    assert LV.fmt(1e-5, "V") == "10 µV" and LV.fmt(1e-6, "W") == "1 µW" and LV.fmt(1e6, "mW") == "1000 W" and LV.fmt(0.75, "V") == "0.75 V"
    to_v = {"V": lambda x: x, "mV": lambda x: x / 1000, "dBV": lambda x: 10 ** (x / 20)}
    assert len({tuple(round(to_v[u](b), 9) for b in LV.BOUNDS[u]) for u in ("V", "mV", "dBV")}) == 1
    assert len({(LV.BOUNDS["W"][0], LV.BOUNDS["W"][1]), (LV.BOUNDS["mW"][0] / 1000, LV.BOUNDS["mW"][1] / 1000)}) == 1
    assert LV.picks(LV.check(volts(custom="mV")), {"level": 0.005})["level"] == 0.005          # 5 µV in mV, as in dBV
    with pytest.raises(LV.LevelError) as e:
        LV.picks(LV.check(volts(custom="V")), {"level": 500})
    assert str(e.value) == "Measurement level: 500 V is outside 1 µV to 100 V"
    dbv = LV.check(volts(custom="dBV"))
    assert LV.short(dbv, "level", -105.7363) == "-105.74 dBV" and LV.short(dbv, "level", -46.0) == "-46.00 dBV"


def test_the_level_module_s_messages_name_what_the_person_reads():
    lv = {"level": {"label": "Measurement level", "default": "1w", "custom": "W", "choices": [
        {"id": "1w", "label": "1 W", "short": "1 W", "watts": 1}, {"id": "2.83v", "label": "2.83 V", "short": "2.83 V", "volts": 2.83}]}}
    with pytest.raises(LV.LevelError) as e:
        LV.picks(LV.check(lv), {"level": "1,5"})
    assert str(e.value) == "Measurement level: no entry '1,5': one of 1w (1 W), 2.83v (2.83 V), or a number in W (with a decimal point)"
    same = lambda o: {"level": {"label": "Measurement level", "default": "s", "choices": [{"id": "s", "label": "The same", "same": o, "keep": "V", "at": 8}]}}   # noqa: E731
    with pytest.raises(LV.LevelError, match="same names this level itself"):
        LV.check(same("level"))
    with pytest.raises(LV.LevelError, match="same names 'nope', and the sequence has no level of that name"):
        LV.check(same("nope"))
    with pytest.raises(LV.LevelError, match="level “Measurement level”: an input level is a voltage .*the entry “1 W” is a power"):
        LV.check({"level": dict(lv["level"], side="input")})


def test_a_step_is_named_once_where_a_level_s_side_is_said():
    raw = copy.deepcopy(RAW["phono-solid"])
    raw["levels"]["level"]["side"] = "output"
    with pytest.raises(RC.RecipeError) as e:
        RC.check(raw)
    assert str(e.value).count("step 2 (SNR reference level)") == 1


def test_placeholders_that_name_no_level_and_texts_that_aren_t_text_are_refused():
    lv = volts()
    base = one_step("thd", "outV", {"level": "V"}, lv)
    for change, field, why in (({"steps": [dict(base["steps"][0], name="At {levle}")]}, "name", "step 1: its name has {levle}, and the sequence has no level of that name: {level}"),
                               ({"steps": [dict(base["steps"][0], note="Volts at {level}")]}, "note", "step 1: the reading asked for has {level}, and it isn't filled in there"),
                               ({"about": "At {nope}"}, "about", "about has {nope}, and the sequence has no level of that name"),
                               ({"levels": None, "steps": [{"meas": "thd", "name": "At {level}"}]}, "name", "it has no levels"),
                               ({"about": {"level": "V"}}, "about", "about is text"), ({"name": {"x": 1}}, "name", "name is text"),
                               ({"needs": 5}, "needs", "needs is text"), ({"steps": [dict(base["steps"][0], ask=["x"])]}, "ask", "is text"),
                               ({"session": ["device"]}, "session", "session is an object")):
        with pytest.raises(RC.RecipeError) as e:
            RC.check(dict(base, **change))
        assert why in str(e.value) and e.value.field == field, (change, str(e.value))
    long = "A sequence with a very long name " * 10
    cut = RC.check(dict(base, name=long, steps=[dict(base["steps"][0], name=long)]))
    assert len(cut["name"]) <= 80 and long.startswith(cut["name"]) and long[len(cut["name"])] == " " and cut["steps"][0]["name"] == cut["name"]


def test_a_bound_value_sent_back_unchanged_keeps_its_template_whatever_else_was_edited():
    """A recipe read bound (not raw) whose level is worked out against the project (2.83 V on outW: a bound token) sent
    back with a choice's value edited, or with only its picks changed: the setting's token is as its template makes it,
    so it follows the level again, and the step's name with it (the name never says a level that isn't played); a
    bound token whose own dB or unit was edited is kept as a token of one's own; a plain value that was edited is kept
    as sent."""
    lv = {"level": {"label": "Measurement level", "default": "2.83v", "choices": [
        {"id": "2.83v", "label": "2.83 V", "short": "2.83 V", "volts": 2.83}, {"id": "1w", "label": "1 W", "short": "1 W", "watts": 1.0}]}}
    raw = {"name": "Bound", "about": "Measured at {level}", "levels": lv,
           "steps": [{"meas": "thd", "name": "At {level}", "settings": {"thd": {"drive": "Output watts", "outW": {"level": "W"}, "fft": 8192}}}]}
    pub = RC.public(dict(RC.check(raw), id="bound", kind="user"))
    assert LV.is_bound(pub["steps"][0]["settings"]["thd"]["outW"]) and pub["steps"][0]["name"] == "At 2.83 V"
    edited = copy.deepcopy(pub)
    edited["levels"]["level"]["choices"][0]["volts"] = 3.0
    back = RC.check(edited)
    assert back["steps"][0]["settings"]["thd"]["outW"] == {"level": "W"} and back["steps"][0]["name"] == "At {level}"
    assert back["levels"]["level"]["choices"][0]["volts"] == 3.0 and back["about"] == "Measured at {level}"
    worded = copy.deepcopy(pub)                                                            # its words edited too: the name reads the new ones
    worded["levels"]["level"]["choices"][0].update(volts=3.0, label="3 V", short="3 V")
    back = RC.check(worded)
    assert back["steps"][0]["name"] == "At {level}" and back["about"] == "Measured at {level}"
    assert LV.apply(back)["steps"][0]["name"] == "At 3 V"
    picked = dict(copy.deepcopy(pub), picks={"level": "1w"})
    back = RC.check(picked)
    assert back["steps"][0]["settings"]["thd"]["outW"] == {"level": "W"} and back["steps"][0]["name"] == "At {level}"
    run = LV.apply(back, {"level": "1w"})["steps"][0]                                      # run at 1 W: named for what it plays
    assert run["name"] == "At 1 W" and RC.step_patch(run, device())["thd"]["outW"] == 1.0
    no_words = copy.deepcopy(picked)
    del no_words["levelText"]
    assert RC.check(no_words)["steps"][0]["name"] == "At {level}"
    for change, kept in (({"dB": -3}, {"level": "W", "dB": -3}), ({"level": "mW"}, {"level": "mW"})):
        own = copy.deepcopy(pub)
        own["steps"][0]["settings"]["thd"]["outW"].update(change)
        back = RC.check(own)
        assert back["steps"][0]["settings"]["thd"]["outW"] == kept, change                 # an edit of the token itself is kept as sent, without "is"
        assert back["steps"][0]["name"] == "At {level}"
    plain = copy.deepcopy(pub)
    plain["steps"][0]["settings"]["thd"]["outW"] = 5.0
    assert RC.check(plain)["steps"][0]["settings"]["thd"]["outW"] == 5.0                  # an edit is kept as sent


def test_a_bound_form_sent_back_keeps_its_names_and_values_together():
    """Plain values: a choice's value and words edited leave the name and the value as sent (neither follows), and only
    the picks changed leaves both following; a token of a second level edited keeps its level; every built-in recipe
    read at any choice and sent back, with its picks changed or not, is its file again (read at a value of one's own,
    sent back at it)."""
    lv = {"level": {"label": "Measurement level", "default": "2.83v", "choices": [
        {"id": "2.83v", "label": "2.83 V", "short": "2.83 V", "volts": 2.83}, {"id": "5v", "label": "5 V", "short": "5 V", "volts": 5.0}]}}
    raw = {"name": "Plain", "levels": lv, "steps": [{"meas": "thd", "name": "At {level}", "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}}}}]}
    pub = RC.public(dict(RC.check(raw), id="plain", kind="user"))
    worded = copy.deepcopy(pub)
    worded["levels"]["level"]["choices"][0].update(volts=3.0, label="3 V", short="3 V")
    back = RC.check(worded)["steps"][0]
    assert (back["name"], back["settings"]["thd"]["outV"]) == ("At 2.83 V", 2.83)
    back = RC.check(dict(copy.deepcopy(pub), picks={"level": "5v"}))["steps"][0]
    assert (back["name"], back["settings"]["thd"]["outV"]) == ("At {level}", {"level": "V"})
    sbaf = RC.public(dict(RC.check(RAW["headphone-sbaf"]), id="s", kind="user"))
    i = next(i for i, st in enumerate(sbaf["steps"]) if (st.get("settingsTpl") or {}).get("thd", {}).get("outV", {}).get("param") == "level33")
    sbaf["steps"][i]["settings"]["thd"]["outV"]["dB"] = -3
    assert RC.check(sbaf)["steps"][i]["settings"]["thd"]["outV"] == {"level": "V", "dB": -3, "param": "level33"}
    picks = {rid: [{}] for rid in RAW}
    for rid, pk in PICKS:
        picks[rid].append(pk)
    for rid, r in RAW.items():
        stored = RC.check(r)
        for p0 in picks[rid]:
            pub = RC.public(dict(stored, id=rid, kind="user"), p0)
            for p1 in picks[rid] if all(isinstance(x, str) for x in p0.values()) else [p0]:   # a value of one's own: sent back at it
                assert RC.check(dict(copy.deepcopy(pub), picks=p1) if stored.get("levels") else copy.deepcopy(pub)) == stored, (rid, p0, p1)


# -- 16 Nov 2026: decisions 1, 4, 14, 22, 23, 26, 28, 64 --------------------------------------------------
def test_input_max_is_the_most_the_inputs_allow_into_the_load_connected():
    """{"inputMax": true, "dB"?: margin, "rated"?: dB} (decision 1, W-01): the most the analyzer's inputs allow at the
    device's output (40 V at the peak, a hair under), into the load connected, a margin under it, or the rated output
    that many dB up where that is lower; a level sweep's top that follows the load. 200 W fixed into 8 Ω was refused."""
    from app import engine as E
    W, V = {"inputMax": True}, {"inputMax": True, "dB": -0.5}
    assert RC.resolve(W, device(load=8.0), None, "W") == 99.77                         # 40 V peak is 28.3 V RMS: 100 W into 8 Ω
    assert RC.resolve(W, device(load=4.0), None, "W") == 199.5
    assert RC.resolve(V, device(load=8.0), None, "W") == 88.92                         # half a dB under
    assert RC.resolve(V, device(load=8.0), None, "V") == 26.67                         # in volts, whatever the load
    capped = {"inputMax": True, "dB": -0.5, "rated": 6.0}                              # four times the rated output, where that is less
    assert RC.resolve(capped, device(load=8.0, rated=10.0), None, "W") == 39.81
    assert RC.resolve(capped, device(load=8.0, rated=50.0), None, "W") == 88.92
    assert RC.resolve(capped, device(load=8.0, rated=0.0), None, "W") == 88.92         # no rating: the inputs' most
    assert RC.resolve(capped, device(load=8.0, rated=10.0, dut="none"), None, "V") == 26.67   # no device: no rating either
    volts = LV.with_load(device(load=0.0, rated=5.0, ratedUnit="V"), 4.0)          # a rating in volts needs no load named
    assert RC.resolve(capped, volts, None, "W") == 24.88 and RC.resolve(capped, volts, None, "V") == 9.976
    divided = ST.validate_patch(device(load=8.0), {"path": {"extL": -20.0, "extR": -20.0}})
    assert RC.resolve(W, divided, None, "W") == 1000.0                                 # behind a divider: never more than the setting takes
    for load in (8.0, 4.0, 2.0, 600.0):                                                # and never over the inputs' line
        s = ST.validate_patch(device(load=load), {"tvl": {"drive": "Output watts", "toW": RC.resolve(W, device(load=load), None, "W")}})
        assert E.drive_problem("tvl", s) is None, load
    with pytest.raises(RC.RecipeError) as e:
        RC.resolve(W, device(load=0.0), None, "W")
    assert str(e.value) == "the most the analyzer's inputs allow in watts needs the load on the device's output: name it on the Project page"
    with pytest.raises(RC.RecipeError) as e:                                            # fixed by the recipe: no level to choose instead
        RC.step_patch({"settings": {"tvl": {"toW": W}}}, device(load=0.0))
    assert str(e.value) == ("“Stop DUT output level” (the most the analyzer's inputs allow in watts) needs the load on the device's "
                            "output: name it on the Project page")
    ok = RC.check(one_step("tvl", "toW", dict(capped), {}, meas="tvl"))
    assert ok["steps"][0]["settings"]["tvl"]["toW"] == capped
    assert "the most the analyzer’s inputs allow into the load, 0.5 dB under it (or the rated output 6 dB up" in RC.token_words(capped, None, "W")
    for v, words in (({"inputMax": False}, "inputMax is true"), ({"inputMax": True, "dB": 1}, "between −20 and 0$"),
                     ({"inputMax": True, "rated": "x"}, "between −60 and \\+20"), ({"inputMax": True, "unit": "W"}, "not 'unit'"),
                     ({"inputMax": True, "dB": {"level": "dBV"}}, "a level token sits only")):
        with pytest.raises(RC.RecipeError, match=words):
            RC.check(one_step("tvl", "toW", v, {}, meas="tvl"))
    for g, k in (("thd", "level"), ("zout", "load2"), ("noise", "snrRef")):             # an output level in V or W only
        with pytest.raises(RC.RecipeError, match="inputMax gives a level at the device's output in volts or watts"):
            RC.check(one_step(g, k, dict(W), {}))


def test_an_input_level_is_never_taken_from_the_rated_output_or_an_output_level():
    """Decision 23 (F6): an input level is what the generator plays: an entry from the rated output, or held the same as
    a level of the device's output, is refused at check; one the same as another input level is fine."""
    rated = {"level": {"label": "In", "default": "a", "side": "input", "choices": [
        {"id": "a", "label": "50 mV", "mv": 50.0}, {"id": "r", "label": "Rated less 40 dB", "rated": -40.0, "else": {"mv": 5.0}}]}}
    with pytest.raises(LV.LevelError, match="taken from the rated output"):
        LV.check(rated)
    two = {"level": {"label": "Out", "default": "a", "choices": [{"id": "a", "label": "1 V", "volts": 1.0}]},
           "level2": {"label": "In", "default": "s", "side": "input", "choices": [
               {"id": "s", "label": "As the output", "same": "level", "keep": "V", "at": 8.0}]}}
    r = {"name": "Sides", "levels": two, "steps": [{"meas": "thd", "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}}}},
                                                   {"meas": "fr", "settings": {"fr": {"drive": "Generator", "level": {"level": "dBV", "param": "level2"}}}}]}
    with pytest.raises(RC.RecipeError, match="the same as “Out”, a level of the device's output"):
        RC.check(r)
    worked = copy.deepcopy(r)                                                            # the side worked out from the steps: refused the same
    del worked["levels"]["level2"]["side"]
    with pytest.raises(RC.RecipeError, match="the same as “Out”.*its side was worked out as the device's input from step 2"):
        RC.check(worked)
    both_in = copy.deepcopy(r)
    both_in["levels"]["level"]["side"] = "input"
    both_in["steps"][0]["settings"]["thd"] = {"drive": "Generator", "level": {"level": "dBV"}}
    assert RC.check(both_in)["levels"]["level2"]["side"] == "input"


def test_two_levels_can_t_share_a_label_and_a_key_given_twice_is_refused():
    """Decision 26 (F21): two pulldowns with the same words can't be told apart; JSON read last-wins can't either."""
    from app import jsonin
    lv = {"level": {"label": "Measurement level", "default": "a", "choices": [{"id": "a", "label": "1 V", "volts": 1.0}]},
          "level2": {"label": "measurement level ", "default": "a", "choices": [{"id": "a", "label": "2 V", "volts": 2.0}]}}
    with pytest.raises(LV.LevelError, match="'level' and 'level2' are both labelled “measurement level”"):
        LV.check(lv)
    with pytest.raises(jsonin.TwiceError, match='the key "level" is given twice in one object'):
        jsonin.loads('{"levels": {"level": {"label": "A"}, "level": {"label": "B"}}}')
    assert jsonin.loads('{"a": {"x": 1}, "b": {"x": 2}}') == {"a": {"x": 1}, "b": {"x": 2}}     # the same key in two objects is fine
    assert [r["id"] for r in canned.load()] == canned.ids()                              # the built-in files read the same way


def test_a_step_sets_only_its_own_group_and_path():
    """Decision 64 (R18): a step may set its own measurement's settings and the wiring it needs, nothing else."""
    assert RC.check({"name": "x", "steps": [{"meas": "thd", "settings": {"thd": {"fft": 8192}, "path": {"chan": "Left"}}}]})
    for g in ("fr", "session", "analyzer", "limits", "nope"):
        with pytest.raises(RC.RecipeError, match=f"settings can't set '{g}': a step sets only its own measurement's settings \\('thd'\\) and \"path\""):
            RC.check({"name": "x", "steps": [{"meas": "thd", "settings": {g: {}}}]})
    for r in canned.load():                                                              # the built-in recipes keep to it
        assert RC.check(r)


def test_a_level_token_with_no_effect_as_the_step_sets_it_is_refused():
    """Decision 4 (W-06): a token on a setting the drive in force doesn't use is refused at check, naming the step, the
    setting and what is in force: the step's own setting, or the app's default, which every step starts from (0.57.0)."""
    lv = volts(0.5)
    with pytest.raises(RC.RecipeError) as e:
        RC.check({"name": "x", "levels": lv, "steps": [{"meas": "thd", "settings": {"thd": {"drive": "Output volts", "level": {"level": "dBV"}}}}]})
    assert str(e.value) == ("step 1: thd.level (" + ST.SCHEMA["thd"]["level"].label + ") follows the sequence's level, but has no effect as the step "
                            "sets it: Level control is “DUT output voltage” (it takes effect with “Generator”)") and e.value.step == 0
    with pytest.raises(RC.RecipeError, match="Level control is “Generator” \\(it takes effect with “DUT output voltage”\\)"):
        RC.check({"name": "x", "levels": lv, "steps": [{"meas": "thd", "settings": {"thd": {"outV": {"level": "V"}}}}]})     # the app's defaults: Generator
    with pytest.raises(RC.RecipeError, match=ST.SCHEMA["imd"]["mode"].label + " is “Level sweep” \\(it takes effect with anything but “Level sweep”\\)"):
        RC.check({"name": "x", "levels": lv, "steps": [{"meas": "imd", "settings": {"imd": {"mode": "Sweep", "drive": "Output volts", "outV": {"level": "V"}}}}]})
    assert RC.check(one_step("thd", "outV", {"level": "V"}, lv))                         # the step sets the drive
    with pytest.raises(RC.RecipeError, match="Generator signal is “Square” \\(it takes effect with “Sine”\\)"):
        RC.check({"name": "x", "levels": lv, "steps": [{"meas": "thd", "settings": {"thd": {"wave": "Square", "outV": {"level": "V"}}}}]})
    assert RC.no_effect("thd", "outV", {"outV": {"level": "V"}}, page=dict(ST.defaults()["thd"], drive="Generator"))
    assert RC.no_effect("thd", "outV", {"outV": {"level": "V"}}, page=dict(ST.defaults()["thd"], drive="Output volts")) is None
    for r in canned.load():
        assert RC.check(r)


def test_entries_worked_out_from_the_project_say_what_they_come_to():
    """Decision 14 (W-34): an entry from the rated output, or the same as another level, comes to a figure as the
    project stands ("a third of rated power (3.33 W)"), or says what it needs."""
    amp = RAW["amp-solid"]["levels"]
    assert LV.worked(amp, device(rated=10.0)) == {"level": {"third": "3.33 W", "rated": "10 W"}}
    assert LV.worked(amp, device(rated=10.0, load=0.0)) == {"level": {"third": "needs the load", "rated": "needs the load"}}
    assert LV.worked(amp, device(rated=0.0)) == {"level": {"third": "needs the rated output", "rated": "needs the rated output"}}
    assert LV.worked(amp, device(rated=2.0, ratedUnit="V")) == {"level": {"third": "1.15 V", "rated": "2 V"}}
    assert LV.worked(RAW["line-solid"]["levels"], device(rated=2.0, ratedUnit="V")) == {"level": {"rated-3": "1.42 V"}}
    sbaf = RAW["headphone-sbaf"]["levels"]
    held = {"level": {"1mw": "0.574 V"}}                         # the entry the 33 ohm level is held to: its voltage into 330 ohms
    assert LV.worked(sbaf, device(load=32.0)) == dict(held, level33={"same-power": "1 mW", "same-voltage": "0.574 V"})
    assert LV.worked(sbaf, device(load=32.0), {"level": 10.0}) == dict(held, level33={"same-power": "10 mW", "same-voltage": "1.82 V"})
    assert LV.worked(RAW["quick"].get("levels"), device()) == {} and LV.worked({"bad": 1}, device()) == {}


@pytest.mark.parametrize("asked,power,volts", [
    (None, "1 mW (0.182 V)", "0.574 V (10 mW)"),
    ({"level": 5.0}, "5 mW (0.406 V)", "1.28 V (50 mW)"),
])
def test_the_sbaf_card_words_carry_both_units(asked, power, volts):
    """Scheme B on the card: each entry of the 33 ohm level says what it comes to in both units, into the 33 ohms its
    steps connect, whatever load the Project page names; the 330 ohm entry its voltage into 330 ohms."""
    loads = LV.level_loads(SBAF["steps"])
    assert loads == {"level": 330.0, "level33": 33.0}
    for s in (device(load=32.0), device(load=0.0), ST.defaults()):
        assert LV.worked(SBAF["levels"], s, asked, loads) == {"level": {"1mw": "0.574 V"}, "level33": {"same-power": power, "same-voltage": volts}}
    pub = RC.public(dict(SBAF, id="headphone-sbaf", kind="builtin"))                  # the steps as the window has them
    assert LV.level_loads(pub["steps"]) == loads
    assert LV.level_loads([{"load": 8, "settings": {"thd": {"outV": {"level": "V"}}}}, {"load": 4, "settings": {"thd": {"outV": {"level": "V"}}}},
                           {"settings": {"thd": {"outV": {"level": "V", "param": "two"}}}}]) == {"level": 0.0, "two": 4.0}
    assert LV.level_loads([{"settings": {"thd": {"outV": {"level": "V"}}}}]) == {}         # into the Project page's load


def test_a_power_from_a_watts_rating_keeps_its_power_whatever_load_a_step_connects():
    """R1 of the outside review (17 Nov 2026, a safety fault): decision 22 kept a rating in watts as its voltage into any
    load a step connects, so a third of 50 W into 8 Ω asked for 33 W from the 4 Ω a step connected. A level taken from
    a rating in watts is that power into the load connected: a third of 50 W is 16.7 W, 11.5 V into 8 Ω and 8.16 V into
    4 Ω; one taken from a rating in volts is that voltage into either. The rating's words stay the Project page's, "50
    W into 8 Ω" (session.ratedLoad), and so does the S/N reference, the rating's own voltage (ratedDbv, and rated on the
    S/N's setting in dBV), whatever load is connected."""
    from app import engine as E
    s = device(rated=50.0, load=8.0)
    assert E.rated_dbv(s) == pytest.approx(20 * math.log10(20.0)) and E.rated_text(s) == "50 W into 8 Ω"
    at4 = LV.with_load(s, 4.0)
    assert at4["session"]["load"] == 4.0 and at4["session"]["ratedLoad"] == 8.0
    assert E.rated_dbv(at4) == pytest.approx(E.rated_dbv(s)) and E.rated_text(at4) == "50 W into 8 Ω"
    assert LV.with_load(at4, 2.0)["session"]["ratedLoad"] == 8.0                          # the next step's load: still the rating's 8 Ω
    third = {"level": {"label": "L", "default": "t", "choices": [{"id": "t", "label": "A third", "short": "a third", "rated": -4.7712}]}}
    tok = LV.apply(RC.check(one_step("thd", "outV", {"level": "V"}, third)))["steps"][0]["settings"]["thd"]["outV"]
    assert LV.resolve(tok, s) == pytest.approx(11.55, abs=0.01)                        # 16.7 W into 8 Ω
    assert LV.resolve(tok, at4) == pytest.approx(8.165, abs=0.01)                      # 16.7 W into 4 Ω (it played 11.5 V, 33 W, before)
    tok_w = LV.apply(RC.check(one_step("thd", "outW", {"level": "W"}, third)))["steps"][0]["settings"]["thd"]["outW"]
    assert LV.resolve(tok_w, s) == LV.resolve(tok_w, at4) == pytest.approx(16.67, abs=0.01)
    assert RC.resolve({"rated": 0, "unit": "W"}, at4, None, "W") == 50.0                 # 50 W into the 4 Ω connected (100 W before)
    assert RC.resolve({"rated": -3.0103, "unit": "W"}, at4, None, "W") == RC.resolve({"rated": -3.0103, "unit": "W"}, s, None, "W") == 25.0
    assert RC.resolve({"rated": -4.7712, "unit": "V"}, s, None, "V") == pytest.approx(11.55, abs=0.01)
    assert RC.resolve({"rated": -4.7712, "unit": "V"}, at4, None, "V") == pytest.approx(8.165, abs=0.01)
    ref = round(20 * math.log10(20.0), 3)                                                # the S/N reference: the rating's 20 V wherever
    for form in ({"ratedDbv": 0}, {"rated": 0}, {"rated": 0, "unit": "V"}):
        assert RC.resolve(form, s, None, "dBV") == RC.resolve(form, at4, None, "dBV") == ref, form
    # the sweep top's cap, four times a 10 W rating: 40 W into 8 Ω and into 4 Ω alike (80 W into 4 Ω before)
    top = {"inputMax": True, "dB": -0.5, "rated": 6.0}
    s10 = device(rated=10.0, load=8.0)
    assert RC.resolve(top, s10, None, "W") == RC.resolve(top, LV.with_load(s10, 4.0), None, "W") == 39.81
    assert RC.resolve(top, LV.with_load(s10, 4.0), None, "V") == pytest.approx(math.sqrt(39.81 * 4.0), abs=0.01)
    # a rating in milliwatts is a power too: a third of 100 mW into 32 Ω is 33.3 mW, 1.03 V there and 3.16 V into 300 Ω
    mw = device(rated=100.0, ratedUnit="mW", load=32.0)
    assert LV.resolve(tok, mw) == pytest.approx(1.033, abs=0.001) and LV.resolve(tok, LV.with_load(mw, 300.0)) == pytest.approx(3.162, abs=0.001)
    assert E.rated_text(LV.with_load(mw, 300.0)) == "100 mW into 32 Ω"
    # a rating in volts stays that voltage into either load
    v2 = device(rated=2.0, ratedUnit="V", load=8.0)
    assert LV.resolve(tok, v2) == LV.resolve(tok, LV.with_load(v2, 4.0)) == pytest.approx(1.155, abs=0.001)
    assert RC.resolve({"rated": -3.0, "unit": "V"}, LV.with_load(v2, 4.0), None, "V") == pytest.approx(1.416, abs=0.001)
    assert RC.resolve({"rated": 0, "unit": "W"}, LV.with_load(v2, 4.0), None, "W") == 1.0     # 2 V into 4 Ω
    # the up-front check works it out as the run does: what the recipe needs, through each step's load
    two = {"name": "x", "levels": third, "steps": [{"meas": "thd", "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}}}},
                                                   {"meas": "thd", "load": 4, "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}}}}]}
    assert LV.unmet(LV.apply(RC.check(two)), s) is None
    assert LV.unmet(LV.apply(RC.check(two)), device(rated=50.0, load=0.0)) == ("Step 1, Level & distortion: this level is set from the rated "
                                                                            "output, and the Project page gives it in watts and names no load to put them into")


def test_a_power_rating_with_no_load_named_is_into_no_load_whatever_load_a_step_connects():
    """Second pass of R1 (17 Nov 2026): with no load on the Project page, a rating in watts was put into the first load a
    recipe's step connected (engine.rated_load fell back to it), so the card said 1 V, the entry's else, while the run
    played 3 dB under 50 W into the 8 Ω and the 4 Ω, 14.1 V and 10 V. A rating in W or mW is a power into the load the
    Project page names; with none named, no load a step connects stands in for it: the rating can't be worked out, in
    the words, the up-front check and the run alike, and an entry from it takes its else (or is refused when it has
    none). A rating in volts needs no load and is as before."""
    from app import engine as E
    lv = {"level": {"label": "L", "default": "r", "choices": [
        {"id": "r", "label": "3 dB under the rated output", "short": "3 dB under rated", "rated": -3.0103, "else": {"volts": 1.0}},
        {"id": "t", "label": "A third of the rated power", "short": "a third", "rated": -4.7712}]}}
    two = {"name": "x", "levels": lv, "steps": [
        {"meas": "thd", "name": "Into 8 Ω", "load": 8, "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}}}},
        {"meas": "thd", "name": "Into 4 Ω", "load": 4, "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}}}}]}
    loads = LV.level_loads(two["steps"], each=True)
    no_load = "the Project page gives it in watts and names no load to put them into"
    for rated, unit in ((50.0, "W"), (100.0, "mW")):
        s = device(rated=rated, ratedUnit=unit, load=0.0)
        at8 = LV.with_load(s, 8.0)
        at4 = LV.with_load(at8, 4.0)
        assert at8["session"]["ratedLoad"] == at4["session"]["ratedLoad"] == -1.0      # none: the Project page named none
        for x in (s, at8, at4):
            assert E.rated_load(x) == 0.0 and E.rated_dbv(x) is None and E.rated_text(x) is None and LV.rating(x) is None, unit
            assert LV.rated_missing(x) == no_load
        r = LV.apply(RC.check(two), {"level": "r"})                                    # the else, 1 V, into each load
        assert [LV.resolve(st["settings"]["thd"]["outV"], x) for st, x in zip(r["steps"], (at8, at4))] == [1.0, 1.0], unit
        assert LV.unmet(r, s) is None
        t = LV.apply(RC.check(two), {"level": "t"})                                    # no else: refused at its first step
        assert LV.unmet(t, s) == f"Step 1, Into 8 Ω: this level is set from the rated output, and {no_load}"
        with pytest.raises(LV.LevelError, match="names no load"):
            LV.resolve(t["steps"][1]["settings"]["thd"]["outV"], at4)
        words = {"level": {"r": "1 V (125 mW into 8 Ω, 250 mW into 4 Ω)", "t": "needs the load"}}
        assert LV.worked(lv, s, None, loads) == LV.worked(lv, at4, None, loads) == words, unit
        # after the run, the 4 Ω left connected: still no rating, so the words say what the else plays into it
        assert LV.worked(lv, at4, None, {}) == {"level": {"r": "1 V (250 mW into 4 Ω)", "t": "needs the load"}}, unit
        for form, place in (({"ratedDbv": 0}, "dBV"), ({"rated": 0, "unit": "W"}, "W"), ({"rated": -3, "unit": "V"}, "V")):
            with pytest.raises(RC.RecipeError, match="names no load"):
                RC.resolve(form, at4, None, place)
        assert RC.resolve({"ratedDbv": 0, "else": -20.0}, at4, None, "dBV") == -20.0
        # a sweep top capped at the rated output can't be worked out either: refused, never run up to the inputs' limit
        # without the cap its words promise (the second check: 178 W into 4 Ω on a 10 W rating)
        for place in ("V", "W"):
            with pytest.raises(RC.RecipeError) as e:
                RC.resolve({"inputMax": True, "dB": -0.5, "rated": 6.0}, at4, None, place)
            assert str(e.value) == f"the step's top is capped at the rated output, and {no_load}"
        with pytest.raises(RC.RecipeError) as e:
            RC.step_patch({"settings": {"tvl": {"toW": {"inputMax": True, "rated": 6.0}}}}, at4)
        assert str(e.value) == f"“Stop DUT output level” is capped at the rated output, and {no_load}"
        assert RC.resolve({"inputMax": True}, at4, None, "W") == 199.5                      # no cap asked for: the inputs' limit
    # a load named on the Project page: the rating is into it, and a step's load leaves it there
    named = LV.with_load(LV.with_load(device(rated=50.0, load=4.0), 8.0), 2.0)
    assert named["session"]["ratedLoad"] == 4.0 and E.rated_text(named) == "50 W into 4 Ω"
    # a rating in volts needs no load: 3 dB under 2 V is 1.41 V into either load, none named
    v2 = device(rated=2.0, ratedUnit="V", load=0.0)
    v4 = LV.with_load(LV.with_load(v2, 8.0), 4.0)
    assert E.rated_text(v4) == "2 V" and E.rated_dbv(v4) == pytest.approx(E.rated_dbv(v2))
    r = LV.apply(RC.check(two), {"level": "r"})
    assert LV.resolve(r["steps"][1]["settings"]["thd"]["outV"], v4) == pytest.approx(1.414, abs=0.001)


def test_an_entry_from_the_rating_says_both_units_where_its_steps_run_into_another_load():
    """R1 of the outside review: the worked-out words show both units for a step into a load other than the rating's,
    "16.7 W (8.16 V into 4 Ω)", every load the level's steps run into, the Project page's as it stands for those that
    connect none."""
    amp = RAW["amp-solid"]["levels"]
    s = device(rated=50.0, load=8.0)
    assert LV.worked(amp, s, None, {}) == {"level": {"third": "16.7 W", "rated": "50 W"}}              # into the rating's own load
    assert LV.worked(amp, s, None, {"level": [None]}) == {"level": {"third": "16.7 W", "rated": "50 W"}}
    assert LV.worked(amp, s, None, {"level": [4.0]}) == {"level": {"third": "16.7 W (8.16 V into 4 Ω)", "rated": "50 W (14.1 V into 4 Ω)"}}
    assert LV.worked(amp, s, None, {"level": [None, 4.0]})["level"]["third"] == "16.7 W (11.5 V into 8 Ω, 8.16 V into 4 Ω)"
    assert LV.worked(amp, LV.with_load(s, 4.0), None, {})["level"]["third"] == "16.7 W (8.16 V into 4 Ω)"   # a recipe left 4 Ω connected
    assert LV.worked(amp, s, None, {"level": 4.0})["level"]["third"] == "16.7 W (8.16 V into 4 Ω)"          # level_loads() without each
    assert LV.worked(amp, s, None, {"level": 0.0})["level"]["third"] == "16.7 W"                            # more than one, not said which
    assert LV.worked(amp, s)["level"]["third"] == "16.7 W"                                                  # no steps given
    assert LV.worked(amp, device(rated=2.0, ratedUnit="V"), None, {"level": [4.0]}) == {"level": {"third": "1.15 V (333 mW into 4 Ω)", "rated": "2 V (1 W into 4 Ω)"}}
    assert LV.worked(amp, device(rated=100.0, ratedUnit="mW", load=32.0), None, {"level": [300.0]})["level"]["third"] == "33.3 mW (3.16 V into 300 Ω)"
    two = [{"settings": {"thd": {"outW": {"level": "W"}}}}, {"load": 4, "settings": {"thd": {"outW": {"level": "W"}}}}]
    assert LV.level_loads(two, each=True) == {"level": [None, 4.0]} and LV.level_loads(two) == {"level": 0.0}
    assert LV.level_loads(SBAF["steps"], each=True) == {"level": [330.0], "level33": [33.0]}
    assert LV.level_loads([{"settings": {"thd": {"outV": {"level": "V"}}}}], each=True) == {"level": [None]}


def test_the_worked_words_say_what_plays_into_each_load_when_an_entry_falls_back_to_its_else():
    """Review of R1: with no rating given, an entry from it plays its `else` as stated. Its words say the else in its own
    unit and the other kind into each load as the level plays there: on a power amplifier's project with no rating and
    a 4 Ω step, "3 dB under the rated output, else 1 V" is 1 V into the 4 Ω, 250 mW (never "0.125 W (0.707 V into
    4 Ω)", 3 dB under what plays); on a line stage's, an else of 1 W is 2 V into 4 Ω (never "2 W into 4 Ω")."""
    lv = {"level": {"label": "L", "default": "v", "choices": [
        {"id": "v", "label": "3 dB under the rated output", "short": "3 dB under rated", "rated": -3.0, "else": {"volts": 1}},
        {"id": "w", "label": "3 dB under the rated output", "short": "3 dB under rated", "rated": -3.0, "else": {"watts": 1}}]}}
    amp, line = device(rated=0.0), device(rated=0.0, ratedUnit="V")
    for s in (amp, line):
        assert LV.worked(lv, s, None, {"level": [4.0]}) == {"level": {"v": "1 V (250 mW into 4 Ω)", "w": "1 W (2 V into 4 Ω)"}}
        assert LV.worked(lv, s, None, {"level": [None, 4.0]}) == {"level": {"v": "1 V (125 mW into 8 Ω, 250 mW into 4 Ω)",
                                                                           "w": "1 W (2.83 V into 8 Ω, 2 V into 4 Ω)"}}
        assert LV.worked(lv, s, None, {}) == {"level": {"v": "1 V", "w": "1 W"}}                 # into the Project page's load
    assert LV.worked(lv, device(rated=0.0, load=0.0), None, {"level": [4.0]}) == {"level": {"v": "1 V (250 mW into 4 Ω)", "w": "1 W (2 V into 4 Ω)"}}
    # what the words say is what plays: each entry resolved for a step into 4 Ω, in volts and in watts
    for pick, v4, w4 in (("v", 1.0, 0.25), ("w", 2.0, 1.0)):
        for s in (amp, line):
            for unit, key, want in (("V", "outV", v4), ("W", "outW", w4)):
                tok = LV.apply(RC.check(one_step("thd", key, {"level": unit}, lv)), {"level": pick})["steps"][0]["settings"]["thd"][key]
                assert LV.resolve(tok, LV.with_load(s, 4.0)) == pytest.approx(want, rel=1e-3), (pick, unit)
    # with a rating given, the words are the rating's as before
    assert LV.worked(lv, device(rated=50.0), None, {"level": [4.0]})["level"]["v"] == "25.1 W (10 V into 4 Ω)"


def test_an_entry_held_the_same_as_another_says_both_units_into_each_load_its_steps_run_into():
    """Review of R1: a level held the same as another whose steps run into more than one load gives the other kind into
    each, as an entry from the rating does: the same power as a third of 50 W at 8 Ω is 16.7 W, 11.5 V into 8 Ω and
    8.16 V into 4 Ω; the same voltage is 11.5 V, 16.7 W into 8 Ω and 33.3 W into 4 Ω."""
    lv = {"level": {"label": "L", "default": "t", "choices": [{"id": "t", "label": "A third", "short": "a third", "rated": -4.7712}]},
          "two": {"label": "T", "default": "sp", "choices": [
              {"id": "sp", "label": "Same power", "short": "same power", "same": "level", "keep": "W", "at": 8.0},
              {"id": "sv", "label": "Same voltage", "short": "same voltage", "same": "level", "keep": "V", "at": 8.0}]}}
    s = device(rated=50.0, load=8.0)
    assert LV.worked(lv, s, None, {"two": [None, 4.0]})["two"] == {"sp": "16.7 W (11.5 V into 8 Ω, 8.16 V into 4 Ω)",
                                                                   "sv": "11.5 V (16.7 W into 8 Ω, 33.3 W into 4 Ω)"}
    assert LV.worked(lv, s, None, {"two": [4.0]})["two"] == {"sp": "16.7 W (8.16 V)", "sv": "11.5 V (33.3 W)"}   # one load: as before
    assert LV.worked(lv, s, None, {"two": 0.0})["two"] == {"sp": "16.7 W", "sv": "11.5 V"}                       # without each


def test_an_entry_in_watts_of_a_level_another_is_held_to_says_its_voltage_into_each_load_its_steps_run_into():
    """The second check of R1's second pass (17 Nov 2026): an entry stated in watts, on a level another is held the same
    as at 8 Ω, read "1 W (2.83 V)" on the card, its voltage into the 8 Ω only and unlabelled, while its steps into 4 Ω
    and 16 Ω played 2 V and 4 V (1 W into each, as stated). Where its steps run into a load other than the one it is
    held at, it says its voltage into each, labelled, the held-at load among them; into the held-at load alone, as
    before ("2.83 V", the SBAF card's "1 mW (0.574 V)")."""
    lv = {"level": {"label": "L", "default": "w", "choices": [
              {"id": "w", "label": "1 W", "short": "1 W", "watts": 1.0},
              {"id": "m", "label": "500 mW", "short": "500 mW", "mw": 500.0},
              {"id": "v", "label": "2 V", "short": "2 V", "volts": 2.0}]},
          "two": {"label": "T", "default": "sp", "choices": [
              {"id": "sp", "label": "Same power as 8 Ω", "same": "level", "keep": "W", "at": 8.0}]}}
    s = device(rated=10.0, load=8.0)
    assert LV.worked(lv, s, None, {"level": [None, 4.0, 16.0], "two": [None]})["level"] == {
        "w": "1 W (2.83 V into 8 Ω, 2 V into 4 Ω, 4 V into 16 Ω)", "m": "500 mW (2 V into 8 Ω, 1.41 V into 4 Ω, 2.83 V into 16 Ω)"}
    assert LV.worked(lv, s, None, {"level": [4.0, 16.0]})["level"]["w"] == "1 W (2 V into 4 Ω, 4 V into 16 Ω, 2.83 V into 8 Ω)"
    assert LV.worked(lv, s, None, {"level": [None]})["level"] == {"w": "2.83 V", "m": "2 V"}         # into the held-at load alone
    assert LV.worked(lv, s, None, {})["level"] == LV.worked(lv, s)["level"] == {"w": "2.83 V", "m": "2 V"}
    tok = LV.apply(RC.check(one_step("thd", "outV", {"level": "V"}, lv)), {"level": "w"})["steps"][0]["settings"]["thd"]["outV"]
    for load, v in ((8.0, 2.828), (4.0, 2.0), (16.0, 4.0)):                               # what the words say is what plays
        assert LV.resolve(tok, LV.with_load(s, load)) == pytest.approx(v, rel=1e-3), load


def test_a_level_output_impedance_follows_says_the_power_its_second_load_takes():
    """The second check of R1's second pass (17 Nov 2026): Output impedance's second pass plays the generator level the
    first set, into the second load, so a level in watts is that power into the first load only: a third of a 10 W
    rating, 3.33 W into 8 Ω, puts 6.67 W into a 4 Ω second load (twice the power into half the load), and the words
    said "3.33 W". A level's words say what its second load takes, for an entry that is a power (from a rating in watts,
    held at the same power, or stated in watts); a voltage is the same voltage there, as its words say."""
    lv = {"level": {"label": "L", "default": "t", "choices": [
        {"id": "t", "label": "A third of the rated power", "short": "a third", "rated": -4.7712},
        {"id": "w", "label": "1 W", "short": "1 W", "watts": 1.0},
        {"id": "v", "label": "2 V", "short": "2 V", "volts": 2.0}]}}

    def zout(**g):
        return {"meas": "zout", "name": "Output impedance", "settings": {"zout": dict({"drive": "Output watts", "outW": {"level": "W"}}, **g)}}

    def words(steps, s):
        return LV.worked(lv, s, None, LV.level_loads(steps, each=True), LV.second_loads(steps)).get("level")
    s = device(rated=10.0, load=8.0)
    assert words([zout(load2={"timesLoad": 0.5})], s) == {"t": "3.33 W (Output impedance’s second load: 6.67 W into 4 Ω)",
                                                         "w": "1 W (Output impedance’s second load: 2 W into 4 Ω)"}
    assert words([zout(load2=16.0)], s) == {"t": "3.33 W (Output impedance’s second load: at least 1.67 W into 16 Ω, up to 6.67 W with the output’s own impedance; the run stops if it passes the rating Saved loads gives it)",
                                            "w": "1 W (Output impedance’s second load: at least 500 mW into 16 Ω, up to 2 W with the output’s own impedance; the run stops if it passes the rating Saved loads gives it)"}
    page = ST.validate_patch(s, {"zout": {"load2": 2.0}})                                    # a step that sets none: the default 4 Ω,
    assert words([zout()], page)["w"] == "1 W (Output impedance’s second load: 2 W into 4 Ω)"    # whatever the page has
    two = [dict(zout(load2={"timesLoad": 0.5}), load=4.0), {"meas": "thd", "load": 8.0, "settings": {"thd": {"outW": {"level": "W"}}}}]
    assert words(two, s)["t"] == "3.33 W (3.65 V into 4 Ω, 5.16 V into 8 Ω; Output impedance’s second load: 6.67 W into 2 Ω)"
    assert words([zout(load2={"timesLoad": 0.5}, side="Input")], s) == {"t": "3.33 W"}      # no second load on the input side
    assert words([zout(load2=0.0, openOk=True)], s) == {"t": "3.33 W"}                       # an open second pass takes none
    volts = {"meas": "zout", "settings": {"zout": {"drive": "Output volts", "outV": {"level": "V"}, "load2": {"timesLoad": 0.5}}}}
    assert words([volts], device(rated=5.0, ratedUnit="V", load=8.0)) == {"t": "2.89 V",       # a voltage: the same there
                                                                          "w": "1 W (Output impedance’s second load: 2 W into 4 Ω)"}
    assert LV.second_loads([{"meas": "zout", "settings": {"zout": {"outW": 0.5, "load2": 4.0}}}]) == {}     # follows no level
    # a preset that an earlier version's file names, and nothing carried from one step to the next (0.57.0)
    tok = {"meas": "zout", "settings": {"zout": {"outW": {"level": "W"}}}}
    two = {"Two": {"settings": {"load2": 2.0}}}
    group = lambda st: RC.group_as_written(st, ST.defaults(), ST.validate_patch, {"zout": two})      # noqa: E731  (as the program asks)
    assert LV.second_loads([dict(tok, preset="Two")], group) == {"level": [(None, 2.0, "Output")]}
    assert LV.second_loads([{"meas": "zout", "preset": "Two"}, {"meas": "zout", "settings": {"zout": {"load2": 16.0}}}, tok],
                           group) == {"level": [(None, 4.0, "Output")]}


def test_watts_with_no_load_say_so_in_one_message():
    """Decision 28 (F5): the engine's refusal of watts with no load reads as the levels' does."""
    from app import engine as E
    s = ST.validate_patch(device(load=0.0), {"thd": {"drive": "Output watts", "outW": 1.0}})
    assert E.drive_problem("thd", s) == "1 W needs the load on the device's output: name it on the Project page, or choose a level in volts."
    s = ST.validate_patch(device(load=0.0), {"tvl": {"drive": "Output watts"}})
    assert E.drive_problem("tvl", s).startswith("A level sweep in watts needs the load on the device's output")
