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
NOT_YET = "until package A is merged: the recipe model that binds and resolves level tokens"

# Each kind's levels: (default, the choices in order, the unit of a value of one's own).
EXPECTED = {
    "analyzer": None, "quick": None,                                # 0 dBV, and each page as it stands: no choice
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
}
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
                yield rid, {pid: CUSTOM[p["custom"]]}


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
            assert list(st) == ["name", "meas", "settings", "preset", "load", "ask", "note", "limit", "onFail"], (p.name, st["name"])
        orders.append(d["order"])
    assert len(set(orders)) == len(orders) == 13


def test_each_kind_offers_its_levels_with_the_canonical_default():
    """Line 1 V, amplifier 1 W, headphone 1 mW (1 V and 10 mW offered), phono its IEC 60098 level; every level of these
    also takes a value of one's own; Check the analyzer and Quick check offer none."""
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
        assert {t.get("param", "level") for _, _, _, t in LV.tokens(RAW[rid])} == set(want)       # every level is used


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
    assert ST.SCHEMA["session"]["rated"].label == "Rated output"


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
    assert b["steps"][0]["name"] == "Noise and hum, as S/N against 0.5 V" and b["steps"][0]["settings"]["noise"]["snrRef"] == -6.021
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
    assert [st["name"] for st in b["steps"] if "2.83 V" in st["name"]] == [
        "Gain and distortion at 2.83 V", "Response at 2.83 V", "Intermodulation at 2.83 V",
        "High-frequency intermodulation at 2.83 V", "Crosstalk at 2.83 V"]
    assert LV.resolve(b["steps"][1]["settings"]["thd"]["outW"], eight) == 1.001                 # 2.83 V into 8 ohms
    third = LV.apply(r, {"level": "third"})
    assert LV.resolve(third["steps"][7]["settings"]["imd"]["outW"], eight) == 20.0                  # a third of 60 W
    rated = LV.apply(RAW["amp-valve"], {"level": "rated"})
    assert LV.resolve(rated["steps"][10]["settings"]["xtalk"]["outW"], eight) == 60.0
    assert rated["steps"][2]["name"] == "Response at rated power"
    own = LV.apply(r, {"level": 5})
    assert [own["steps"][i]["settings"][g]["outW"] for i, g in ((1, "thd"), (2, "fr"), (7, "imd"), (8, "imd"), (9, "xtalk"))] == [5.0] * 5
    assert "a reading at 1 W, response and distortion at 1 W" in LV.apply(r)["about"]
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
        assert st[1]["name"] == "Noise and hum, inputs shorted, as S/N against the output for 10 mV"


# -- the SBAF set -----------------------------------------------------------------------------------------------------------------
SBAF = RAW["headphone-sbaf"]


def test_the_sbaf_set_is_the_one_asked_for():
    r = SBAF
    assert (r["name"], r["device"], r["session"]) == ("Headphone amplifier, SBAF set", "headphone", {"dut": "device"})
    ids = canned.ids()
    assert ids.index("headphone-sbaf") == ids.index("headphone-solid") + 1 == ids.index("phono-valve") - 1
    st = r["steps"]
    assert len(st) == 16 and [s["load"] for s in st] == [330.0] + [None] * 7 + [33.0] + [None] * 7
    assert [s["meas"] for s in st[:8]] == ["thd", "thd", "thd", "imd", "imd", "wave", "fr", "maxout"] == [s["meas"] for s in st[8:]]
    assert [s["limit"] for s in st] == ([False] * 7 + [None]) * 2                      # not graded; the clip level has no limit
    for s in st:
        g = s["settings"][s["meas"]]
        assert g["range"] == "Auto" and (s["meas"] == "maxout" or g["drive"] == "Output volts")
        assert (s["preset"], s["note"], s["onFail"]) == ("", "", "continue")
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
    assert [s["name"] for s in b["steps"]][:2] == ["1 kHz at 1 mW into 330 Ω", "20 Hz at 1 mW"]
    assert b["steps"][8]["name"] == "1 kHz into 33 Ω at the same power" and b["steps"][15]["name"] == "Vrms to clip into 33 Ω"
    assert "into a 330 Ω resistor at 1 mW and then a 33 Ω one at the same power, the same eight steps" in b["about"]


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
    assert sv["steps"][8]["name"] == "1 kHz into 33 Ω at the same voltage"
    own = LV.apply(SBAF, {"level": 2})
    assert LV.resolve(own["steps"][0]["settings"]["thd"]["outV"], s330) == 0.8124 and own["steps"][0]["name"] == "1 kHz at 2 mW into 330 Ω"
    assert LV.resolve(own["steps"][8]["settings"]["thd"]["outV"], s33) == 0.2569                     # 2 mW into 33 ohms
    assert SBAF["levels"]["level"]["choices"][0]["label"] == "1 mW (0.574 V into 330 Ω)"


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
    assert "no choice" in str(e.value)
    with pytest.raises(LV.LevelError) as e:
        LV.apply(SBAF, {"level33": 1.0})
    assert "takes no value of one's own" in str(e.value)
    with pytest.raises(LV.LevelError) as e:
        LV.apply(line, {"level": 500})
    assert "outside" in str(e.value)
    assert LV.describe({"level": "V", "dB": -6}, line["levels"]) == "measurement level, in volts, 6 dB down"
    assert LV.describe({"level": "V", "times": 2, "param": "level33"}, SBAF["levels"]) == "into 33 Ω, in volts, times 2"


def test_the_same_power_as_a_rated_watts_level_is_that_power_into_the_other_load():
    """A level "the same power as {level} gives into 8 Ω" where {level} is a third of the rated output, rated in watts
    into the Project page's load: the rated watts are another voltage into 8 Ω than into the 4 Ω now connected, so the
    power held is a third of the rated watts, whatever load is connected. Rated in volts, the voltage is the same into any."""
    from app import levels as LV
    from app import settings as ST
    lv = {"level": {"label": "L", "default": "third", "choices": [{"id": "third", "label": "A third", "short": "a third", "rated": -4.7712}]},
          "level4": {"label": "Into 4", "default": "same", "choices": [{"id": "same", "label": "Same power", "short": "same", "same": "level", "keep": "W", "at": 8}]}}
    r = LV.apply({"name": "x", "levels": lv, "steps": [{"name": "s", "meas": "thd", "settings": {"thd": {"outW": {"level": "W", "param": "level4"}}}}]})
    tok = r["steps"][0]["settings"]["thd"]["outW"]
    s = ST.defaults()
    s["session"].update({"dut": "device", "rated": 6.0, "ratedUnit": "W", "load": 4.0})
    assert LV.resolve(tok, s) == 2.0                                        # a third of 6 W, into 4 Ω as into 8 Ω
    s["session"]["load"] = 8.0
    assert LV.resolve(tok, s) == 2.0
    s["session"].update({"rated": 4.0, "ratedUnit": "V", "load": 4.0})      # rated 4 V: a third of its power into 8 Ω is 2/3 W, held into 4 Ω
    assert abs(LV.resolve(tok, s) - 4.0 * 4.0 / 8.0 / 3.0) < 0.002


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
