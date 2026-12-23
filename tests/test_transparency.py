"""Recipes as files change nothing for someone who does nothing new: the proof, key by key.

The fixtures are what the app gave at fd63fee, the last commit before the recipes became files, captured from that tree:
its built-in recipes (recipes.builtin()), the settings' defaults (settings.defaults()) and the settings' schema
(settings.schema_public()). Each test compares today's against them. The only differences allowed are the deliberate
ones listed below, each with its reason, and each listed difference must really be there in the files: an entry that no
longer describes a change fails too, so the list can't grow stale."""
import json
import math
from pathlib import Path

from app import canned
from app import levels as LV
from app import recipes as RC
from app import settings as ST

FIX = Path(__file__).parent / "fixtures"
BEFORE = json.loads((FIX / "builtin_recipes_fd63fee.json").read_text(encoding="utf-8"))
DEFAULTS = json.loads((FIX / "defaults_fd63fee.json").read_text(encoding="utf-8"))
SCHEMA = json.loads((FIX / "schema_fd63fee.json").read_text(encoding="utf-8"))

# Every canned recipe, in the order the app offers them: the twelve of before, the SBAF set after the headphone ones, and
# the four DAC recipes after the quick check.
DAC_IDS = ("dac-aes17", "dac-quick", "dac-posting", "dac-dsd")
CANNED = ["analyzer", "line-valve", "line-solid", "amp-valve", "amp-solid", "headphone-valve", "headphone-solid", "headphone-sbaf",
          "phono-valve", "phono-solid", "phono-valve-mc", "phono-solid-mc", "quick"] + list(DAC_IDS)
NEW_IDS = {"headphone-sbaf"} | set(DAC_IDS)
# What a recipe gained beside its steps when it became a file: set aside before comparing.
NEW_KEYS = {"order", "levels", "picks", "levelText", "file"}

HEADPHONE = "the headphone sensitivity reference, the owner's choice 15 Nov 2026: 1 mW into the load is the default level, 1 V stays offered"
ALLOWED = {
    # (recipe id, path, or "*" for the whole recipe): the reason
    ("headphone-sbaf", "*"): ("new: the SBAF set the owner asked for (15 Nov 2026); its sixteen steps named on one skeleton, "
                              "load first and level second, its 33 Ω entries saying what they come to and the rule, "
                              "\"1 mW (same power as 330 Ω)\" (Scheme B, the owner's decision of 17 Nov 2026)"),
}
# new: the DAC recipes of the DAC measurement design (specification 12.5, the owner's decisions of 22 Nov 2026): no recipe
# of before is changed by them, and the fixtures stay as fd63fee gave them
for _rid in DAC_IDS:
    ALLOWED[(_rid, "*")] = "new: a built-in DAC sequence (specification 12.5), none of before changed by it"
# the audit of 16 Nov 2026: the line stages' second load named and their input-overload prompt worded for a step that
# stopped at the ceiling (W-16); the analyzer's About with the minus sign the window prints (L-F36)
LINE_STAGE = "the line-stage sequence worded for a line stage (audit of 16 Nov 2026, W-16)"
for _rid in ("line-valve", "line-solid"):
    ALLOWED[(_rid, "needs")] = LINE_STAGE
    ALLOWED[(_rid, "steps[6].ask")] = LINE_STAGE
ALLOWED[("analyzer", "name")] = "renamed for what it saves, the analyzer's baseline; its id stays (the owner's suggestion, issue #6)"
ALLOWED[("analyzer", "about")] = "the minus sign the window prints (audit of 16 Nov 2026, L-F36)"
# the About and Needs made true (16 Nov 2026): the amplifiers' distortion across the band is at half the rated power, not at
# the level; "twice that" says twice what
WORDS = "the About and Needs made true: what the across-the-band step plays at, and twice or half of what (16 Nov 2026)"
for _rid, _path in (("amp-valve", "about"), ("amp-valve", "needs"), ("amp-solid", "about"), ("amp-solid", "needs"), ("headphone-valve", "needs")):
    ALLOWED[(_rid, _path)] = WORDS
# the phono recipes' frequency sweep plays from the analyzer whatever the page's source is set to: a level token on
# tvf.level has no effect with an outside source, and the run is now checked up front (16 Nov 2026, decision W-06)
for _rid in ("phono-valve", "phono-solid", "phono-valve-mc", "phono-solid-mc"):
    ALLOWED[(_rid, "steps[3].settings.tvf.source")] = "the sweep's source fixed to the analyzer, so the level token always takes effect (16 Nov 2026, W-06)"
for _rid, _xtalk in (("headphone-valve", 7), ("headphone-solid", 6)):
    for _path in ("about", "steps[0].name", "steps[0].settings.noise.snrRef", "steps[1].name", "steps[1].settings.thd.outV",
                  "steps[2].settings.fr.outV", f"steps[{_xtalk}].settings.xtalk.outV"):
        ALLOWED[(_rid, _path)] = HEADPHONE
# the audit's second round (16 Nov 2026, night): the noise step named with the tile's word, SNR, never S/N (F39; the
# headphone recipes' steps[0].name is listed above already); the amplifiers' level sweep named for where it ends, up to
# its stop (3 % or 10 %) or what the analyzer's input allows into the load (W-01; their About, listed above, says so too,
# and that a rated output is at 1 % THD+N: W-25)
SNR = "the noise step named with the tile's word, SNR (audit of 16 Nov 2026, second round, F39)"
for _rid, _i in (("amp-valve", 0), ("amp-solid", 0), ("line-valve", 0), ("line-solid", 0),
                 ("phono-valve", 1), ("phono-solid", 1), ("phono-valve-mc", 1), ("phono-solid-mc", 1)):
    ALLOWED[(_rid, f"steps[{_i}].name")] = SNR
SWEEP_TOP = ("the level sweep up to its own stop or what the analyzer's input allows into the load, not a fixed 200 W (W-01, "
             "the owner's answer); no more than four times the rated output for the solid-state amplifier, sixteen times for the "
             "valve one, whose 10 % can lie far above its 1 %")
for _rid in ("amp-valve", "amp-solid"):
    ALLOWED[(_rid, "steps[4].name")] = SWEEP_TOP
    ALLOWED[(_rid, "steps[4].settings.tvl.toW")] = SWEEP_TOP
# round three (17 Nov 2026, R3 as revised): a reconnect ask undoes what the step before changed on the bench, so in a run
# at every level it is shown only right after that step (the shorted inputs, the shorting plugs); a single run
# asks it as before
PAIRED = ("the reconnect ask marked as undoing the step before (askAfterPrevious), so a run at every level asks it only "
          "right after the shorting step (round three, R3 as revised, 17 Nov 2026)")
for _rid, _i in (("amp-valve", 1), ("amp-solid", 1), ("line-valve", 1), ("line-solid", 1), ("headphone-valve", 1), ("headphone-solid", 1),
                 ("phono-valve", 2), ("phono-solid", 2), ("phono-valve-mc", 2), ("phono-solid-mc", 2)):
    ALLOWED[(_rid, f"steps[{_i}].askAfterPrevious")] = PAIRED

# the audit of 18 Nov 2026 (recipes): the analyzer's first step named in 80 characters, so the check's cut no longer takes
# its last word (recipes-9); the power bandwidth's instruction no longer promises the octaves 48 kHz can't read (recipes-5)
ALLOWED[("analyzer", "steps[0].name")] = "named in 80 characters: the check cut its last word off (audit of 18 Nov 2026, recipes-9)"
for _rid, _i in (("amp-solid", 6), ("amp-valve", 8)):
    ALLOWED[(_rid, f"steps[{_i}].ask")] = ("the power bandwidth's instruction says that at 48 kHz the top two octaves are left out "
                                           "(audit of 18 Nov 2026, recipes-5)")
# the audit of 18 Nov 2026 (recipes2-1, 2, 17): a built-in recipe reads and grades the same whichever built-in ran before
# it, so each step pins, at the app's default, every setting another built-in leaves on the page: Check the analyzer's
# noise grade and its response's target; the device recipes' range floors, outputs' noise, settling and release; the
# response's target and sweeps everywhere but the phono recipes, which set their own
PINNED = "pinned at the default, so a step reads the same whichever built-in sequence ran before (audit of 18 Nov 2026, recipes2-1, 2, 17)"
_NOISE = ("floors", "outputs", "settleTime")
for _path in ("steps[0].settings.noise.grade", "steps[0].settings.noise.input", "steps[0].settings.noise.snrRef",
              "steps[2].settings.fr.sweeps", "steps[2].settings.fr.target"):
    ALLOWED[("analyzer", _path)] = PINNED
for _rid in ("line-valve", "line-solid", "amp-valve", "amp-solid", "headphone-valve", "headphone-solid"):
    for _path in [f"steps[0].settings.noise.{k}" for k in _NOISE] + ["steps[1].settings.thd.release", "steps[2].settings.fr.sweeps",
                                                                     "steps[2].settings.fr.target"]:
        ALLOWED[(_rid, _path)] = PINNED
for _rid in ("phono-valve", "phono-solid", "phono-valve-mc", "phono-solid-mc"):
    for _path in [f"steps[1].settings.noise.{k}" for k in _NOISE] + ["steps[0].settings.thd.release"]:
        ALLOWED[(_rid, _path)] = PINNED


def same(old, new, path=""):
    """Every place two JSON-like values differ, as [(path, what)]: dicts by their keys, lists item by item, leaves under ==
    with ints and floats alike (1 and 1.0) but never a bool for a number."""
    if isinstance(old, dict) and isinstance(new, dict):
        out = [(f"{path}.{k}".lstrip("."), "gone" if k in old else "new") for k in sorted(set(old) ^ set(new), key=str)]
        for k in sorted(set(old) & set(new), key=str):
            out += same(old[k], new[k], f"{path}.{k}")
        return out
    if isinstance(old, list) and isinstance(new, list):
        if len(old) != len(new):
            return [(path.lstrip("."), f"{len(old)} items, now {len(new)}")]
        return [d for i, (a, b) in enumerate(zip(old, new)) for d in same(a, b, f"{path}[{i}]")]
    num = (int, float)
    if isinstance(old, bool) or isinstance(new, bool) or not (isinstance(old, num) and isinstance(new, num)):
        ok = type(old) is type(new) and old == new
    else:
        ok = old == new
    return [] if ok else [(path.lstrip("."), f"{old!r}, now {new!r}")]


def differences(rid, old, new):
    """(the differences the allowlist doesn't name, those it does) between a fixture entry and today's recipe."""
    if (rid, "*") in ALLOWED:
        return [], []
    diffs = same(without_preset(old), new)
    return [d for d in diffs if (rid, d[0]) not in ALLOWED], [d for d in diffs if (rid, d[0]) in ALLOWED]


def without_preset(old):
    """A fixture's recipe without its steps' empty `preset`, which no file holds since 0.57.0 (a step is the app's
    defaults and its own settings): each was "", and today's steps have no such key (same() would find one)."""
    assert all(st["preset"] == "" for st in old["steps"])
    return dict(old, steps=[{k: v for k, v in st.items() if k != "preset"} for st in old["steps"]])


def allowed_paths(rid):
    return {p for (r, p) in ALLOWED if r == rid and p != "*"}


def test_the_fixtures_are_what_fd63fee_gave():
    assert [r["id"] for r in BEFORE] == [i for i in CANNED if i not in NEW_IDS]
    assert all(r["kind"] == "builtin" for r in BEFORE)
    assert [len(r["steps"]) for r in BEFORE] == [5, 9, 9, 12, 11, 9, 8, 6, 6, 6, 6, 3]
    assert DEFAULTS["thd"]["outV"] == 1.0 and SCHEMA["session"]["kind"]["type"] == "enum"

# the phono recipes' About no longer says every sweep is shaped by the inverse RIAA curve: the crosstalk step plays the
# cartridge's level flat at every tone (audit of 18 Nov 2026, recipes2-6)
for _rid in ("phono-valve", "phono-solid", "phono-valve-mc", "phono-solid-mc"):
    ALLOWED[(_rid, "about")] = "the About made true: the crosstalk step plays flat (audit of 18 Nov 2026, recipes2-6)"


# the must-fix recipe flow (the owner, 26 November): what is to be known or set before a run (tone controls, loudness,
# the volume, the gain and loading, a warm-up) moved from the first step's ask to the recipe's own `before`, shown on the
# Run sheet; the first step's ask keeps only the change at the bench (the inputs shorted), and none where the hookup
# itself is the change. Words only: no step's measurement or settings moved.
BEFORE_SHEET = "said before the run starts (`before`, on the Run sheet), the first stop keeping only the bench change (the owner, 26 November)"
for _rid in ("line-valve", "line-solid", "amp-valve", "amp-solid", "headphone-valve", "headphone-solid",
             "phono-valve", "phono-solid", "phono-valve-mc", "phono-solid-mc"):
    ALLOWED[(_rid, "before")] = BEFORE_SHEET
    ALLOWED[(_rid, "steps[0].ask")] = BEFORE_SHEET

# every stop at the bench as numbered steps (issue #5): the asks that short a device's inputs and connect them again,
# each written on lines, a heading and one action to a line. Words and line breaks only: no step's measurement or
# settings moved.
STEPPED = "an ask written on lines, a heading and one action to a line (prompts as numbered steps)"
for _rid in ("line-valve", "line-solid", "amp-valve", "amp-solid", "headphone-valve", "headphone-solid"):
    ALLOWED[(_rid, "steps[0].ask")] = BEFORE_SHEET + "; " + STEPPED
    ALLOWED[(_rid, "steps[1].ask")] = STEPPED
for _rid in ("phono-valve", "phono-solid", "phono-valve-mc", "phono-solid-mc"):
    ALLOWED[(_rid, "steps[1].ask")] = STEPPED
    ALLOWED[(_rid, "steps[2].ask")] = STEPPED


# the program's terminology, part 1 (docs/terminology.md, the owner's decision of 12 December 2026): words only, no
# measurement or setting moved: the IMD page's step named by its page's new name, the phono stages' Needs naming
# External attenuation (was Attenuator after the outputs) and the sequence beside them (recipes are sequences)
TERMS = "words only: the program's terminology, part 1 (docs/terminology.md, 12 December 2026)"
ALLOWED[("amp-valve", "steps[9].name")] = TERMS
ALLOWED[("amp-solid", "steps[7].name")] = TERMS
for _rid in ("phono-valve", "phono-solid", "phono-valve-mc", "phono-solid-mc"):
    ALLOWED[(_rid, "needs")] = TERMS
for _rid in ("phono-valve", "phono-solid"):
    ALLOWED[(_rid, "about")] = TERMS


# the Test sequences page (0.52.0): a timed rest of 2 minutes before the power bandwidth in the power amplifier sequences,
# where its stop asked the person to let a hot amplifier rest (issue #6, Q5); the stop stays, without that sentence, and
# the Run sheet's words say the run rests there (where each sequence has it: the index of the rest)
REST_ADDED = {"amp-solid": [6], "amp-valve": [8]}
REST = "a timed rest before the power bandwidth in place of asking the person to let the amplifier rest (0.52.0, issue #6 Q5)"
for _rid, _i in REST_ADDED.items():
    ALLOWED[(_rid, f"steps[{_i[0]}].ask")] += "; " + REST
    ALLOWED[(_rid, "before")] += "; " + REST
# (0.52.0, the fix round) the input overload step declares that it takes the maximum output the step before reached
# (usesPrevious), so it is turned off, skipped and run again with that step; nothing it measures or asks changes
USES = "the input overload step declares its use of the step before's maximum output (usesPrevious, 0.52.0)"
for _rid, _i in (("line-valve", 6), ("line-solid", 6), ("headphone-valve", 6), ("headphone-solid", 5)):
    ALLOWED[(_rid, f"steps[{_i}].usesPrevious")] = USES


# (0.57.0, the owner's decision of 22 December 2026) a step is the app's defaults and its own settings: Quick check's words
# said that its steps were as the pages stood
for _path in ("about", "needs"):
    ALLOWED[("quick", _path)] = "Quick check's words made true: its steps run with the app's defaults (0.57.0)"
# (0.57.0, the owner's decision of 22 December 2026) Quick check starts quietly: its first two steps play at the sequence's
# level, 100 mV unless another entry is chosen on its card, where they played 1 V
for _path in ("steps[0].settings.thd", "steps[1].settings.fr"):
    ALLOWED[("quick", _path)] = "Quick check plays at the sequence's level, 100 mV to start with (0.57.0)"


def test_each_canned_file_at_its_default_level_is_the_recipe_it_was():
    """The files half: each canned file, bound at its default levels, against the fixture minus its kind. Only the
    allowlist differs, and all of it does (so the headphone recipes differ in exactly those seven places)."""
    assert canned.ids() == CANNED
    now = {r["id"]: r for r in canned.load()}
    bad = []
    for old in BEFORE:
        rid = old["id"]
        new = {k: v for k, v in LV.apply(now[rid]).items() if k not in NEW_KEYS}
        # (0.52.0) the power amplifiers' timed rest before the power bandwidth, a step that measures nothing and sets
        # nothing (REST_ADDED): taken out to compare the steps that measure with the fixture's
        rests = [i for i, st in enumerate(new.get("steps") or []) if st.get("meas") == "rest"]
        assert rests == REST_ADDED.get(rid, []), (rid, rests)
        new["steps"] = [st for st in new.get("steps") or [] if st.get("meas") != "rest"]
        unlisted, listed = differences(rid, {k: v for k, v in old.items() if k != "kind"}, new)
        bad += [f"{rid}: {p}: {w}" for p, w in unlisted]
        missing = allowed_paths(rid) - {p for p, _ in listed}
        bad += [f"{rid}: {p}: listed as a deliberate change, but it is as it was" for p in sorted(missing)]
    assert not bad, "\n".join(bad)
    assert set(now) - {r["id"] for r in BEFORE} == NEW_IDS


def test_the_app_s_built_in_recipes_are_the_ones_it_had():
    """The app half: recipes.builtin(), the bound recipes the app runs, against the fixture, id and kind compared too.
    Before the loader reads the files (this package alone) it is fd63fee's own; after, the files bound at their defaults.
    Either way the twelve are there in their order, nothing differs outside the allowlist, and the only other recipe is
    the SBAF set."""
    built = RC.builtin()
    ids = [r["id"] for r in built]
    old_ids = [r["id"] for r in BEFORE]
    assert [i for i in ids if i in old_ids] == old_ids and set(ids) - set(old_ids) <= NEW_IDS
    by = {r["id"]: r for r in built}
    bad = []
    for old in BEFORE:
        new = {k: v for k, v in by[old["id"]].items() if k not in NEW_KEYS}
        new["steps"] = [st for st in new.get("steps") or [] if st.get("meas") != "rest"]     # (0.52.0: REST_ADDED)
        unlisted, _ = differences(old["id"], old, new)
        bad += [f"{old['id']}: {p}: {w}" for p, w in unlisted]
    assert not bad, "\n".join(bad)


def test_a_headphone_recipe_at_1_v_is_today_s_recipe_exactly():
    """1 V, the level before the owner made 1 mW the default, stays a choice: chosen, the recipe is the fixture's."""
    now = {r["id"]: r for r in canned.load()}
    for rid in ("headphone-valve", "headphone-solid"):
        old = next(r for r in BEFORE if r["id"] == rid)
        lv = now[rid]["levels"]["level"]
        assert lv["default"] == "1mw" and [c["id"] for c in lv["choices"]] == ["1mw", "1v", "10mw"]
        new = {k: v for k, v in LV.apply(now[rid], {"level": "1v"}).items() if k not in NEW_KEYS}
        diffs = same(without_preset({k: v for k, v in old.items() if k != "kind"}), new)
        # only the about's limits sentence reads differently (and the valve one's Needs, which now says twice what, the
        # noise step's name, which says SNR as the tile does, and the reconnect ask marked as undoing the step before) ...
        # ... and the settings pinned at their defaults, so the step reads the same whichever built-in recipe ran before,
        # and the reconnect ask written on lines (prompts as numbered steps)
        pinned = ["steps[0].settings.noise.floors", "steps[0].settings.noise.outputs", "steps[0].settings.noise.settleTime",
                  "steps[1].askAfterPrevious", "steps[1].settings.thd.release", "steps[2].settings.fr.sweeps", "steps[2].settings.fr.target"]
        # ... and what is to be set before it starts, on the Run sheet now (`before`), its first stop the bench change alone
        uses = ["steps[6].usesPrevious"] if rid == "headphone-valve" else ["steps[5].usesPrevious"]     # (0.52.0: USES)
        assert [d[0] for d in diffs] == ["before"] + (["about", "needs", "steps[0].ask", "steps[0].name"] if rid == "headphone-valve"
                                                      else ["about", "steps[0].ask", "steps[0].name"]) + pinned[:4] + ["steps[1].ask"] + pinned[4:] + uses
        assert new["steps"][0]["name"] == "Noise and hum, as SNR re 1 V"
        assert "were set at 1 V and apply at the level chosen" in new["about"]      # ... saying where the limits came from


def test_the_headphone_default_is_1_mw_into_the_load_named_on_the_project_page():
    """What the deliberate change is, worked out: each changed value is 1 mW into the project's load (0.548 V into
    300 ohms, 0.179 V into 32), the names read 1 mW, and a project with no load is refused before anything plays."""
    now = {r["id"]: r for r in canned.load()}
    for rid, xt in (("headphone-valve", 7), ("headphone-solid", 6)):
        bound = LV.apply(now[rid])
        st = bound["steps"]
        assert (st[0]["name"], st[1]["name"]) == ("Noise and hum, as SNR re 1 mW", "Gain and distortion at 1 mW")
        assert "a reading at 1 mW, response" in bound["about"]
        assert "were set at 1 V and apply at the level chosen" in bound["about"]        # where the limits come from, said plainly
        for load, volts in ((300.0, 0.5477), (32.0, 0.1789)):
            s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "x", "load": load}})
            for g, k, i in (("thd", "outV", 1), ("fr", "outV", 2), ("xtalk", "outV", xt)):
                assert LV.resolve(st[i]["settings"][g][k], s) == volts
            assert LV.resolve(st[0]["settings"]["noise"]["snrRef"], s) == round(10 * math.log10(1e-3 * load), 3)
            assert LV.unmet(bound, s) is None
        none = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "x"}})
        assert "load" in LV.unmet(bound, none)
        assert [s["limit"] for s in st] == [s["limit"] for s in next(r for r in BEFORE if r["id"] == rid)["steps"]]    # the limits stand


# Settings of before that are gone on purpose, each with the decision: the program keeps them as retired (a project,
# preset, setup or sequence that holds one reads without it: settings.RETIRED_KEYS), and the test holds that it does.
GONE = {("fr", k): "taken out in 0.32.0 with the Waterfall (CSD) and Burst decay views of Frequency response, the owner's "
                   "decision of 15 December 2026 (not a tool for acoustics)" for k in ("csdSpan", "csdWin", "csdSlices", "burstPeriods")}
GONE.update({("fr", k): "taken out in 0.33.0 with the Impulse gate of Frequency response, the owner's decision of 15 December "
                        "2026 (\"We're focused on electronics measurements. Not acoustics.\")" for k in ("gate", "gateMs")})
GONE.update({("imp", k): "taken out in 0.33.0 with a loudspeaker driver's parameters (Thiele-Small) on the Impedance page, the "
                         "owner's decision of 15 December 2026 (\"We're focused on electronics measurements. Not acoustics.\")"
             for k in ("re", "sd", "mass")})


def test_what_is_gone_on_purpose_is_retired_by_the_program():
    assert all(gk in ST.RETIRED_KEYS for gk in GONE), sorted(set(GONE) - set(ST.RETIRED_KEYS))
    old = SCHEMA["fr"]["view"]["choices"]
    lost = [c for c in old if c not in ST.SCHEMA["fr"]["view"].choices]
    assert lost == ["Waterfall", "Burst decay"] and all(ST.retired_choice("fr", "view", c) for c in lost)


def test_the_defaults_are_what_they_were():
    """Every setting's default of before, unchanged (settings may have been added; none changed or gone but those
    GONE names)."""
    now = json.loads(json.dumps(ST.defaults()))
    bad = []
    for g, kv in DEFAULTS.items():
        if g not in now:
            bad.append(f"{g}: gone")
            continue
        for k, v in kv.items():
            if (g, k) in GONE and k not in now[g]:
                continue
            if k not in now[g]:
                bad.append(f"{g}.{k}: gone")
            else:
                bad += [f"{g}.{k}{('.' + p) if p else ''}: {w}" for p, w in same(v, now[g][k])]
    assert not bad, "\n".join(bad)


# What decides a stored value's meaning and whether it is taken: compared for every field of before.
ATTRS = ("kind", "type", "choices", "default", "min", "max", "unit")
SCHEMA_ALLOWED = {
    ("session", "kind"): ({"type": "text"}, {"choices"},
                          "type enum, now text, no choices: any sequence's id is accepted now that the user's sequences are files (DESIGN 6.4)"),
    ("session", "ratedUnit"): ({"choices": ["W", "V", "mW"]}, set(),
                               "mW added after W and V: a headphone amplifier's rating, the unit following the kind of device (decision W-36)"),
    ("analyzer", "demoDevice"): ({"choices": ["Loopback", "Line stage", "Push-pull amp", "Single-ended amp", "Feedback loop", "Loudspeaker driver"]}, set(),
                                 "Loudspeaker driver added last: a woofer on the impedance jig, the Impedance page's part on the demo (17 Nov 2026)"),
    ("imd", "maxOrder"): ({"choices": ["Standard", "RP 120 (to 400 Hz)", "4 pairs (orders 2–5)", 2, 3, 5, 7, 9]}, set(),
                          "RP 120 (to 400 Hz) added: SMPTE's pairs to 400 Hz as RP 120-2005 gives its meter, beside Standard's 750 Hz, Audio Precision's"),
    ("thd", "notch"): ({"choices": ["±10 Hz (QA40x)", "One octave (AES17-2015)", "AES17-2020, second-order"]}, set(),
                       "AES17-2020, second-order added: the standard's notch as a second-order response of Q 3 applied to the "
                       "spectrum, its Q and shape printed (Decision 8)"),
}
# Cross-correlation appended to Noise & hum's averaging types (0.36.0): every earlier choice as it was, in its place,
# Power the default still
SCHEMA_ALLOWED[("noise", "avgType")] = ({"choices": ["Power", "Exponential", "Cross-correlation"]}, set(),
                                        "Cross-correlation added last: the cross-spectrum of the two inputs averaged (0.36.0)")
# Three-tone appended to the IMD types (0.49.0): every earlier type as it was, in its place, SMPTE the default still
SCHEMA_ALLOWED[("imd", "std")] = ({"choices": ["SMPTE", "DIN", "CCIF", "DIM30", "DIM100", "Custom", "Multitone", "NPR", "Three-tone"]}, set(),
                                  "Three-tone added last: three typed tones, their second- and third-order products (0.49.0)")
# Frequency response's views: Waterfall and Burst decay taken out (GONE above, the owner's decision of 15 December 2026),
# Spectrogram added last (the log sweep's spectrogram, 0.32.0); every other view as it was, in its place
SCHEMA_ALLOWED[("fr", "view")] = ({"choices": [c for c in SCHEMA["fr"]["view"]["choices"] if c not in ("Waterfall", "Burst decay")] + ["Spectrogram"]},
                                  set(), "Waterfall and Burst decay taken out, Spectrogram added (0.32.0, the owner's decision of 15 December 2026)")
# CCIR-RMS appended to every weighting list (the fields whose choices were the old WEIGHTS)
_OLD_WEIGHTS = ["None", "A", "C", "468", "ARM", "RIAA", "RIAA inv", "User"]
for _g, _fields in SCHEMA.items():
    for _k, _f in _fields.items():
        if _f.get("choices") == _OLD_WEIGHTS:
            SCHEMA_ALLOWED[(_g, _k)] = ({"choices": _OLD_WEIGHTS + ["CCIR-RMS"]}, set(),
                                        "CCIR-RMS added: AES17-2020's name for the 468 curve normalised at 2 kHz, the program's ARM (Decision 13)")


def test_the_schema_s_fields_are_what_they_were():
    """Every field of before is still there with the same kind, type, choices, default, bounds and unit. The one
    deliberate change: What it is (session.kind) takes any recipe's id, a text instead of a list of nine."""
    now = json.loads(json.dumps(ST.schema_public()))
    gone = object()
    bad = []
    for g, fields in SCHEMA.items():
        for k, old in fields.items():
            new = (now.get(g) or {}).get(k)
            if new is None and (g, k) in GONE:
                continue
            if new is None:
                bad.append(f"{g}.{k}: gone")
                continue
            diffs = {a for a in ATTRS if same(old.get(a, gone), new.get(a, gone))}
            if (g, k) in SCHEMA_ALLOWED and diffs:
                becomes, dropped, _ = SCHEMA_ALLOWED[(g, k)]
                if diffs <= set(becomes) | dropped and all(new.get(a) == v for a, v in becomes.items()) and not any(new.get(a) for a in dropped):
                    continue
            bad += [f"{g}.{k}.{a}: {old.get(a)!r}, now {new.get(a)!r}" for a in sorted(diffs)]
    assert not bad, "\n".join(bad)
