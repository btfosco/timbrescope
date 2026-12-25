"""A sequence step runs with the app's defaults for its measurement and its own settings, and with nothing from the
measurement's page (0.57.0; the owner, 22 December 2026: "Settings from other pages elsewhere should have no bearing on
creating a sequence"). A preset puts its values in a step, and no file, answer or change summary names it."""
import copy
import json
import random
import shutil
import sys
from pathlib import Path

import pytest

from app import canned
from app import levels as LV
from app import recipes as RC
from app import settings as ST
from app.controller import ApiError
from app.server import RECIPE_BODY
from conftest import quick_settle

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(FIX))
import make_sequence_steps as MS  # noqa: E402
import older_sequence  # noqa: E402
from browser import Browser, available  # noqa: E402

THD = {"freq": 2000.0, "level": -20.0, "avg": 4, "fft": 32768}


@pytest.fixture
def ctl(tmp_path):
    c = MS.demo(tmp_path)
    quick_settle(c)
    yield c
    c.shutdown()


@pytest.fixture(scope="module")
def shared(tmp_path_factory):
    """One controller for the tests that only ask the check before a run."""
    c = MS.demo(tmp_path_factory.mktemp("steps"))
    yield c
    c.shutdown()


def code(f, *a, **kw):
    with pytest.raises(ApiError) as e:
        f(*a, **kw)
    return e.value


def far(v, s, groups=None):
    """`s` with every run and analysis setting of the measurement pages (or `groups`) put away from its default, as far
    as it goes (`v`: the settings' check). What the program would refuse together stays where it was."""
    for g in groups or ST.MEASUREMENTS:
        for k, f in ST.SCHEMA[g].items():
            if f.kind not in ("run", "analysis") or k in RC.PROJECT_OWN.get(g, ()):
                continue
            tries = ([not f.default] if isinstance(f.default, bool) else list(f.choices or ()) if f.choices else
                     [f.hi, f.lo, (f.lo + f.hi) / 2, f.default / 2, f.default + 1] if isinstance(f.default, (int, float)) and f.lo is not None and f.hi is not None
                     else [f.default * 2 + 1, f.default / 2] if isinstance(f.default, (int, float)) else ["0.2, 0.3", "100, 1k", "9"])
            for x in tries:
                if x == f.default:
                    continue
                try:
                    s = v(s, {g: {k: x}})
                    break
                except (ST.SettingsError, TypeError):
                    continue
    return s


def own_of(m, x):
    """What a step of `m` runs with that is a step's to say: its measurement's run and analysis settings, but for what
    describes the device and its connection."""
    return {k: x[m][k] for k, f in ST.SCHEMA[m].items() if f.kind in ("run", "analysis") and k not in RC.PROJECT_OWN.get(m, ())}


# -- one rule for every step ---------------------------------------------------------------------------------------------------
def test_every_built_in_step_is_set_up_as_in_0_55_on_a_project_whose_pages_are_at_the_defaults(shared):
    """But for Quick check, which plays at the sequence's level (the next test)."""
    was = json.loads((FIX / "sequence_steps_0550.json").read_text(encoding="utf-8"))
    now = json.loads(json.dumps(MS.every_built_in(shared), ensure_ascii=False))
    assert set(was) == set(now) and {k.split(",")[0] for k in was} == set(canned.ids()) and sum(len(v) for v in was.values()) > 200
    for k in was:
        assert was[k] == now[k], k


def test_quick_check_starts_at_100_millivolts_and_offers_1_volt_and_a_level_of_one_s_own(shared):
    raw = RC.check(next(r for r in canned.load() if r["id"] == "quick"))
    lv = raw["levels"]["level"]
    assert lv["side"] == "input" and lv["default"] == lv["choices"][0]["id"] and lv["custom"] == "V"
    assert [c["short"] for c in lv["choices"]] == ["100 mV", "1 V"]
    said = RC.public(dict(raw, id="quick", kind="builtin"))
    assert "The generator plays 100 mV in the first two steps." in said["about"] and "can take 100 mV at its input" in said["needs"]
    assert "plays 1 V" in RC.public(dict(raw, id="quick", kind="builtin"), {"level": "1v"})["about"]
    clean = dict(raw, id="quick", kind="builtin")
    for pick, dbv in ((None, -20.0), ("1v", 0.0), (0.5, -6.021)):
        x = MS.set_up(shared, clean, MS.project(shared, clean), [LV.apply(clean, None if pick is None else {"level": pick})], None)
        assert [s[m]["level"] for _, _, m, s in x[:2]] == pytest.approx([dbv, dbv], abs=0.001) and x[2][2] == "noise"


@pytest.mark.parametrize("rid", canned.ids())
def test_a_built_in_step_is_the_same_whatever_the_pages_hold(shared, rid):
    raw = next(r for r in canned.load() if r["id"] == rid)
    clean = dict(RC.check(raw), id=rid, kind="builtin")
    plain = MS.project(shared, raw)
    moved = far(shared._vp, copy.deepcopy(plain))
    assert sum(moved[g][k] != plain[g][k] for g in ST.MEASUREMENTS for k in plain[g]) > 200
    for name, (passes, every) in MS.plans(clean).items():
        a, b = (MS.set_up(shared, clean, s, passes, every) for s in (plain, moved))
        assert [x[:3] for x in a] == [x[:3] for x in b]
        checked = False
        for (r, i, m, x), (_, _, _, y) in zip(a, b):
            assert own_of(m, x) == own_of(m, y), (name, r, i, m)
            assert x["session"]["load"] == y["session"]["load"] and x["path"] == y["path"] and x["limits"] == y["limits"]
            checked = checked or m == "dac"
            if checked:                                # a DAC check starts the DAC page's own settings from the defaults too
                assert own_of("dac", x) == own_of("dac", y), (name, r, i, m)


SAVED = {"name": "Mine", "session": {"dut": "device"}, "steps": [
    {"meas": "thd", "settings": {"thd": {"freq": 2000.0}}}, {"meas": "thd"}, {"meas": "fr", "base": "page"},
    {"meas": "noise", "base": "defaults", "settings": {"noise": {"fft": 8192}}}, {"meas": "imd"}]}


def test_a_saved_sequence_s_steps_are_the_same_whatever_the_pages_hold_and_none_takes_from_the_step_before(shared):
    clean = dict(RC.check(SAVED), id="mine", kind="user")
    plain = MS.project(shared, dict(clean, device="amp"))
    moved = far(shared._vp, copy.deepcopy(plain))
    a, b = (MS.set_up(shared, clean, s, [clean], None) for s in (plain, moved))
    assert [own_of(m, x) for _, _, m, x in a] == [own_of(m, x) for _, _, m, x in b]
    D = {m: {k: f.default for k, f in ST.SCHEMA[m].items()} for m in ST.MEASUREMENTS}
    assert own_of("thd", a[0][3]) == dict(own_of("thd", D), freq=2000.0) and own_of("thd", a[1][3]) == own_of("thd", D)
    assert own_of("fr", a[2][3]) == own_of("fr", D) and own_of("noise", a[3][3]) == dict(own_of("noise", D), fft=8192)


def test_a_run_measures_with_the_defaults_whatever_the_pages_hold(ctl):
    """The run itself, not its check: each run's saved settings."""
    ctl.patch_settings({"session": {"dut": "device", "device": "x"}})
    ctl.settings = far(ctl._vp, copy.deepcopy(ctl.settings), ("thd", "noise"))
    assert ctl.settings["thd"]["fft"] != ST.SCHEMA["thd"]["fft"].default
    info = ctl.hookup_info()
    ctl.confirm_hookup([True] * len(info["checks"]), by="test")
    rid = ctl.save_recipe({"name": "Two", "steps": [{"meas": "thd", "settings": {"thd": {"level": -20.0}}}, {"meas": "noise"}]})["id"]
    job = ctl.wait_job(ctl.run_recipe(rid, show=False)["id"], timeout=120)
    assert job["state"] == "done", job.get("error")
    for r, own in zip(job["results"], ({"level": -20.0}, {})):
        m = r["measurement"]
        got = ctl.session.run_record(r["runId"])["settings"][m]
        want = {k: own.get(k, f.default) for k, f in ST.SCHEMA[m].items() if f.kind in ("run", "analysis")}
        assert {k: got[k] for k in want} == want


def test_what_a_step_leaves_to_the_project_is_what_describes_the_device_and_its_connection():
    """The list, held: only the measurement's own group is put back, never how its page shows a result, and of it the
    Signal generator's file and what the DAC page says of the DAC and its connection stay."""
    assert RC.PROJECT_OWN == {"gen": ("file",), "dac": ("source", "device", "player", "conversion", "format", "rate", "bits", "inputBits",
                                                        "dsdRate", "transport", "dsdFile", "formats", "capture"),
                              "noise": ("mains",), "fr": ("cal", "corr", "corrOn")}
    assert {g: set(v) for g, v in RC.NOT_IN_STEPS.items()} == {"dac": {"device", "conversion", "formats"}, "noise": {"mains"}, "fr": {"cal", "corr", "corrOn"}}
    for m in ST.MEASUREMENTS:
        p = RC.defaults_patch(m)
        assert list(p) == [m] and set(p[m]) == {k for k, f in ST.SCHEMA[m].items() if f.kind in ("run", "analysis")} - set(RC.PROJECT_OWN.get(m, ()))
        assert all(v == ST.SCHEMA[m][k].default for k, v in p[m].items())
    assert RC.defaults_patch(RC.REST) == {}


def test_a_dac_check_step_keeps_the_dac_and_its_connection(shared):
    """The DAC page's settings are a DAC check's own group: put back whole, its source and device would be gone."""
    clean = dict(RC.check({"name": "Check", "steps": [{"meas": "dac"}]}), id="c", kind="user")
    s = shared._vp(copy.deepcopy(ST.defaults()), {"session": {"dut": "device"}, "dac": {
        "source": "Audio device", "device": "sim-slow-filter", "rate": 96000, "bits": 16, "level": -20.0, "settleS": 5.0, "seed": 9}})
    x = MS.set_up(shared, clean, s, [clean], None)[0][3]["dac"]
    assert (x["source"], x["device"], x["rate"], x["bits"]) == ("Audio device", "sim-slow-filter", 96000, 16)
    assert (x["level"], x["settleS"], x["seed"]) == (-1.0, 2.0, 1)


# -- base is read, and written nowhere ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("base", ["page", "defaults", None])
def test_base_is_read_and_written_nowhere(ctl, tmp_path, base):
    raw = {"name": "Old", "steps": [{"meas": "thd", "base": base, "preset": ""}, {"meas": "rest", "base": base}, {"meas": "fr", "base": base}]}
    assert all(not set(st) & {"base", "preset"} for st in RC.check(raw)["steps"])
    chk = ctl.check_recipe(raw)
    assert chk["ok"] and chk["changes"]["counts"]["fromDefaults"] == 0
    (tmp_path / "old.json").write_text(json.dumps(dict(raw, format="timbrescope-recipe", version=1)), encoding="utf-8")
    saved = ctl.import_recipe(str(tmp_path / "old.json"))
    ctl.export_recipe(saved["id"], str(tmp_path / "out.json"))
    out = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    mine = json.loads((tmp_path / "config" / "recipes" / saved["file"]).read_text(encoding="utf-8"))
    listed = next(r for r in ctl.state()["recipes"] if r["id"] == saved["id"])
    put = ctl.save_recipe(raw, rid=saved["id"])
    for x in (saved, out, mine, listed, put, ctl.recipe(saved["id"]), ctl.recipe(saved["id"], raw=True), ctl.copy_recipe(saved["id"])):
        assert all(not set(st) & {"base", "preset"} for st in x["steps"])
    with pytest.raises(RC.RecipeError, match="base can only be"):
        RC.check({"name": "x", "steps": [{"meas": "thd", "base": "other"}]})


def test_the_built_in_files_name_neither():
    for r in canned.load():
        assert all(not set(st) & {"base", "preset"} for st in r["steps"]), r["id"]


def test_the_change_summary_counts_what_is_away_from_the_defaults_and_nothing_else():
    a = {"name": "A", "steps": [{"meas": "thd", "name": "T", "base": "page", "settings": {"thd": {"freq": 2000.0, "avg": ST.SCHEMA["thd"]["avg"].default}}}]}
    ch = RC.changes(RC.check(a))
    assert [e["key"] for e in ch["fromDefaults"]] == ["freq"]
    # a default stated on one side and not on the other is the same value
    b = {"name": "A", "steps": [{"meas": "thd", "name": "T", "base": "defaults", "settings": {"thd": {"freq": 2000.0}}}]}
    assert RC.changes(b, a)["counts"]["fromOriginal"] == 0
    c = {"name": "A", "steps": [{"meas": "thd", "name": "T"}]}
    assert [f["text"] for f in RC.changes(c, a)["fromOriginal"]["steps"][0]["fields"]] == [
        ST.SCHEMA["thd"]["freq"].label + ": 1000 Hz (Was: 2000 Hz)"]


# -- a level token that does nothing ----------------------------------------------------------------------------------------------
IDLE = {"name": "Idle", "levels": {"level": {"label": "L", "default": "a", "choices": [{"id": "a", "label": "1 V", "short": "1 V", "volts": 1.0}]}},
        "steps": [{"name": "At the level", "meas": "thd", "settings": {"thd": {"outV": {"level": "V"}}}}]}


def test_a_level_that_only_the_page_put_in_force_is_refused_and_its_file_stays_readable(ctl, tmp_path):
    """A file written by hand could leave Level control to the page. The step now starts from the default, Generator,
    where its output level does nothing: never played at another level, and the file is still listed, to be put right."""
    e = code(ctl.save_recipe, IDLE)
    assert e.code == "bad_recipe" and "Level control is “Generator”" in e.message
    (tmp_path / "config" / "recipes").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "recipes" / "idle.json").write_text(json.dumps(dict(IDLE, format="timbrescope-recipe", version=1)), encoding="utf-8")
    assert "idle" in {r["id"] for r in ctl.state()["recipes"]} and ctl.recipe("idle", raw=True)["steps"][0]["settings"] == IDLE["steps"][0]["settings"]
    ctl.patch_settings({"session": {"dut": "device", "device": "x"}, "thd": {"drive": "Output volts"}})
    info = ctl.hookup_info()
    ctl.confirm_hookup([True] * len(info["checks"]), by="test")
    assert "Level control is “Generator”" in code(ctl.run_recipe, "idle", show=False).message
    assert not ctl.session.data.get("runs")


# -- presets --------------------------------------------------------------------------------------------------------------------------
def preset(c, name="Two k", **more):
    c.save_preset("thd", name, dict(THD, **more), limit=-70.0)


def test_a_step_saved_with_a_preset_holds_its_values_and_nothing_depends_on_it_afterwards(ctl):
    preset(ctl, view=next(v for v in ST.SCHEMA["thd"]["view"].choices if v != ST.SCHEMA["thd"]["view"].default))
    saved = ctl.save_recipe({"name": "P", "steps": [{"meas": "thd", "preset": "Two k", "settings": {"thd": {"avg": 2}}}]})
    st = saved["steps"][0]
    assert "preset" not in st and st["settings"] == {"thd": dict(THD, avg=2)} and st["limit"] is None      # the step's own go on top; no view, no limit
    was = ctl.recipe(saved["id"], raw=True)["steps"]
    preset(ctl, freq=50.0)
    ctl.delete_preset("thd", "Two k")
    assert ctl.recipe(saved["id"], raw=True)["steps"] == was


def test_a_preset_that_is_not_there_can_t_be_saved_in_a_step(ctl, tmp_path):
    raw = {"name": "P", "steps": [{"meas": "fr"}, {"meas": "thd", "preset": "Gone"}]}
    said = "step 2: there is no preset “Gone” for Level & distortion, so its settings can't be saved in the step"
    e = code(ctl.save_recipe, raw)
    assert e.code == "bad_recipe" and said in e.message and e.extra["step"] == 1
    chk = ctl.check_recipe(raw)
    assert chk["ok"] is False and chk["problem"] == {"step": 1, "field": "preset", "message": said}
    (tmp_path / "p.json").write_text(json.dumps(dict(raw, format="timbrescope-recipe", version=1)), encoding="utf-8")
    assert said in code(ctl.import_recipe, str(tmp_path / "p.json")).message
    # read for the editor, the step still names it, so that the editor can say so
    assert ctl.import_recipe(str(tmp_path / "p.json"), save=False)["recipe"]["steps"][1]["preset"] == "Gone"


def test_an_older_file_that_names_a_preset_runs_with_it_by_name_and_is_refused_without_it(ctl, tmp_path):
    preset(ctl)
    (tmp_path / "config" / "recipes").mkdir(parents=True, exist_ok=True)
    old = {"format": "timbrescope-recipe", "version": 1, "name": "Older", "steps": [
        {"name": "Reading", "meas": "thd", "settings": {"thd": {"avg": 1}}, "preset": "Two k", "base": "page", "limit": False}]}
    (tmp_path / "config" / "recipes" / "older.json").write_text(json.dumps(old), encoding="utf-8")
    ctl.patch_settings({"session": {"dut": "device", "device": "x"}, "thd": {"win": next(w for w in ST.SCHEMA["thd"]["win"].choices if w != ST.SCHEMA["thd"]["win"].default)}})

    def run():
        info = ctl.hookup_info()
        ctl.confirm_hookup([True] * len(info["checks"]), by="test")
        return ctl.wait_job(ctl.run_recipe("older", show=False)["id"], timeout=120)
    job = run()
    assert job["state"] == "done", job.get("error")
    got = ctl.session.run_record(job["results"][0]["runId"])["settings"]["thd"]
    assert (got["freq"], got["level"], got["avg"], got["fft"], got["win"]) == (2000.0, -20.0, 1, 32768, ST.SCHEMA["thd"]["win"].default)
    ctl.export_recipe("older", str(tmp_path / "out.json"))          # written out, it holds the values
    out = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))["steps"][0]
    assert "preset" not in out and out["settings"]["thd"] == dict(THD, avg=1)
    ctl.delete_preset("thd", "Two k")
    e = code(ctl.run_recipe, "older", show=False)
    assert (e.code, e.message) == ("step_unfit", "Step 1, Reading: no preset “Two k” for Level & distortion.")
    assert "there is no preset “Two k”" in code(ctl.export_recipe, "older", str(tmp_path / "out2.json")).message


def test_a_preset_s_values_leave_out_what_a_step_can_t_hold():
    dac = {k: f.default for k, f in ST.SCHEMA["dac"].items()}
    got = RC.preset_values("dac", {"settings": dict(dac, device="uid", formats="PCM 48000/24", seed=9, view="Checks", bits=99, gone=1)})
    assert not set(got) & set(RC.NOT_IN_STEPS["dac"]) and got["seed"] == 9 and got["rate"] == 48000 and "view" not in got and "bits" not in got and "gone" not in got
    assert RC.preset_values("gen", {"settings": {"signal": "Sine", "file": "/x.wav"}}) == {}
    assert RC.preset_values("gen", {"settings": {"signal": "File", "file": "/x.wav"}}) == {"signal": "File", "file": "/x.wav"}
    # (a multitone from before Multitone spacing: Tones per octave, the app's default now)
    assert RC.preset_values("imd", {"settings": {"std": "Multitone"}}) == {"std": "Multitone"} and ST.SCHEMA["imd"]["mtSpacing"].default == "Tones per octave"


# -- a step is set up the same whatever the pages hold (F1) ----------------------------------------------------------------------------
PRESETS = {"tvl": {"Two to ten volts": {"settings": {"drive": "Output volts", "fromV": 2.0, "toV": 10.0}, "limit": -61.0},
                   "Two to four volts": {"settings": {"drive": "Output volts", "fromV": 2.0, "toV": 4.0}, "limit": -61.0}},
           "imd": {"High pair": {"settings": {"std": "Custom", "f1": 11000.0, "f2": 12000.0}, "limit": None}},
           "tvf": {"Outside": {"settings": {"source": "Outside source", "fit": "Window"}, "limit": None},
                   "Outside, Hann": {"settings": {"source": "Outside source", "fit": "Window", "win": "Hann"}, "limit": None}}}
# each rule that looks at which settings a change names (settings.validate_patch), and pairs that lie outside the default bounds
CRAFTED = {
    "window": {"meas": "tvf", "settings": {"tvf": {"source": "Outside source", "fit": "Window"}}},
    "window, by its fit alone": {"meas": "tvf", "settings": {"tvf": {"fit": "Window"}}},
    "window, stated": {"meas": "tvf", "settings": {"tvf": {"source": "Outside source", "fit": "Window", "win": "Hann"}}},
    "detector": {"meas": "noise", "settings": {"noise": {"weight": "CCIR-RMS"}}},
    "multitone of an earlier version": {"meas": "imd", "settings": {"imd": {"std": "Multitone", "mtDensity": 3}}},
    "volts above the default stop": {"meas": "tvl", "settings": {"tvl": {"drive": "Output volts", "fromV": 2.0, "toV": 10.0}}},
    "watts above the default stop": {"meas": "tvl", "settings": {"tvl": {"drive": "Output watts", "fromW": 2.0, "toW": 4.0}}},
    "pair above the default upper tone": {"meas": "imd", "settings": {"imd": {"std": "Custom", "f1": 11000.0, "f2": 12000.0}}},
    "band": {"meas": "thd", "settings": {"thd": {"band": "Custom", "lo": 21000.0, "hi": 22000.0}}},
    "its own level alone": {"meas": "tvf", "settings": {"tvf": {"drive": "Output volts", "outV": 1.0}}},
    "its own limit": {"meas": "noise", "settings": {}, "limit": -90.0},
    "a preset, its span above the default stop": {"meas": "tvl", "settings": {}, "preset": "Two to ten volts"},
    "a preset, its pair above the default upper tone": {"meas": "imd", "settings": {}, "preset": "High pair"},
    "a preset, the window": {"meas": "tvf", "settings": {}, "preset": "Outside"},
    "a preset, the window stated": {"meas": "tvf", "settings": {"tvf": {"avg": 2}}, "preset": "Outside, Hann"}}
CRAFTED_DAC = {
    "a check at another rate": {"meas": "dac", "settings": {"dac": {"rate": 44100, "level": -20.0}}},
    "a check, its band edge": {"meas": "dac", "settings": {"dac": {"rate": 96000, "bandEdge": 40000.0}}},
    "a sweep at another rate": {"meas": "tvf", "settings": {"dac": {"rate": 44100}}},
    "a reading": {"meas": "thd", "settings": {}},
    "idle noise": {"meas": "noise", "settings": {"noise": {"weight": "CCIR-RMS"}, "dac": {"zero": "All-zero codes"}}}}


def scattered(c, start, seed):
    """`start` with every run and analysis setting of the measurement pages at a random value that fits (what a step
    leaves to the project stays as it is), seeded."""
    rnd, s = random.Random(seed), copy.deepcopy(start)
    for g in ST.MEASUREMENTS:
        patch = {}
        for k, f in ST.SCHEMA[g].items():
            if f.kind not in ("run", "analysis") or k in RC.PROJECT_OWN.get(g, ()):
                continue
            if isinstance(f.default, bool):
                patch[k] = rnd.random() < 0.5
            elif f.choices:
                patch[k] = rnd.choice(f.choices)
            elif isinstance(f.default, (int, float)) and f.lo is not None and f.hi is not None:
                lo, hi = float(f.lo), float(f.hi)
                v = lo * (hi / lo) ** rnd.random() if lo > 0 else rnd.uniform(lo, hi)
                patch[k] = float(round(v)) if k in ST.WHOLE or v > 10 else v
        while patch:
            try:
                s = c._vp(s, {g: patch})
                break
            except ST.SettingsError as e:
                bad = [k for gg, k in (e.ties or ()) if gg == g and k in patch] or ([e.key] if e.key in patch else list(patch))
                for k in bad:
                    del patch[k]
    return s


def own_dac(m, x):
    return own_of("dac", x) if ST.dac_reads(m, x) else {}


def as_set_up(m, x):
    """All that a step of `m` runs with that is a step's to say, or that it sets of the project."""
    return dict(own_of(m, x), dac=own_dac(m, x), path=x["path"],
                limit=x["limits"].get(m) if x["limits"]["on"] else None,      # (a run's record holds none of them while the check is off)
                carried={(g, k): x[g][k] for g, ks in RC.PROJECT_OWN.items() for k in ks})


@pytest.fixture(scope="module")
def pages(shared):
    """Fifty random states of the pages, by the kind of project."""
    kept = {}

    def of(raw):
        key = raw.get("id") if raw.get("device") == "dac" else (raw.get("device"), str(raw.get("session")))
        if key not in kept:
            plain = MS.project(shared, raw)
            kept[key] = (plain, [scattered(shared, plain, n) for n in range(50)])
        return kept[key]
    return of


@pytest.mark.parametrize("rid", canned.ids())
def test_a_built_in_step_is_set_up_the_same_from_fifty_random_states_of_the_pages(shared, pages, rid):
    raw = next(r for r in canned.load() if r["id"] == rid)
    clean = dict(RC.check(raw), id=rid, kind="builtin")
    plain, states = pages(raw)
    assert min(sum(x[g][k] != plain[g][k] for g in ST.MEASUREMENTS for k in plain[g]) for x in states) > 100
    passes, every = MS.plans(clean)["single"]
    want = [(r, i, m, as_set_up(m, x)) for r, i, m, x in MS.set_up(shared, clean, plain, passes, every)]
    for n, s in enumerate(states):
        got = [(r, i, m, as_set_up(m, x)) for r, i, m, x in MS.set_up(shared, clean, s, passes, every)]
        assert got == want, n


@pytest.mark.parametrize("name", list(CRAFTED) + list(CRAFTED_DAC))
def test_a_crafted_step_is_set_up_the_same_from_fifty_random_states_of_the_pages(shared, pages, name, monkeypatch):
    monkeypatch.setattr(shared.store, "presets", lambda: copy.deepcopy(PRESETS))
    dac = name in CRAFTED_DAC
    clean = dict(RC.check({"name": name, "steps": [(CRAFTED_DAC if dac else CRAFTED)[name]]}), id="c", kind="user")
    plain, states = pages({"id": "dac-quick", "device": "dac", "kind": "builtin"} if dac else {"id": "amp-solid", "device": "amp", "kind": "builtin"})
    want = [as_set_up(m, x) for _, _, m, x in MS.set_up(shared, clean, plain, [clean], None)]
    for n, s in enumerate(states):
        assert [as_set_up(m, x) for _, _, m, x in MS.set_up(shared, clean, s, [clean], None)] == want, n
    st = clean["steps"][0]
    if name.startswith("window"):
        assert want[0]["win"] == ("Hann" if name != "window" else "Kaiser 14")
    if st["meas"] == "tvl":
        assert [want[0][k] for k in (("fromW", "toW") if "watts" in name else ("fromV", "toV"))] == ([2.0, 4.0] if "watts" in name else [2.0, 10.0])
    if name.startswith("a preset, the window"):
        assert want[0]["win"] == ("Hann" if "stated" in name else "Kaiser 14")


def confirmed(c):
    info = c.hookup_info()
    c.confirm_hookup([True] * len(info["checks"]), by="test")


def checked(c, rid, only=None):
    """{step: settings} as the check before a run sets the steps up, from the project as it stands."""
    raw = c.recipe(rid, raw=True)
    clean = dict(RC.check(raw), id=rid, kind=raw.get("kind", "user"))
    return {i: x for _, i, _, x in MS.set_up(c, clean, copy.deepcopy(c.settings), [LV.apply(clean, None)], None) if only is None or i in only}


@pytest.mark.parametrize("rid,only,session", [("quick", None, {}), ("line-solid", [1, 2], {"load": 10000.0}), ("phono-solid", [0], {"kind": "phono-solid"})])
def test_a_saved_run_holds_the_settings_that_the_check_worked_out(ctl, rid, only, session):
    """The run itself, from pages far from the defaults."""
    ctl.patch_settings({"session": dict({"dut": "device", "device": "x"}, **session)})
    ctl.settings = far(ctl._vp, copy.deepcopy(ctl.settings))
    want = checked(ctl, rid, only)
    confirmed(ctl)
    job = ctl.wait_job(ctl.run_recipe(rid, show=False, only=only, every=False)["id"], timeout=240)
    assert job["state"] == "done", job.get("error")
    assert [r["step"] for r in job["results"]] == sorted(want)
    for r in job["results"]:
        got, m = ctl.session.run_record(r["runId"])["settings"], r["measurement"]
        assert as_set_up(m, got) == as_set_up(m, want[r["step"]]), (rid, r["step"])


def test_a_saved_run_with_the_simulated_dac_holds_the_settings_that_the_check_worked_out(ctl, monkeypatch, tmp_path):
    import dac.native as N
    import app.engine as E
    from app import dacsource as DS
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path / "native"))
    N.reset()
    plans = DS.plans
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: plans(meas, s, l1_dbfs=l1_dbfs)[:1])        # one part a run
    for m in ("thd", "noise"):
        monkeypatch.setitem(E.ANALYSE, m, lambda raw, s: {"summary": "DAC run", "checks": [], "channels": {"L": {}, "R": {}}})
    ctl.patch_settings({"session": {"dut": "device", "device": "x"}, "dac": {"source": "Audio device", "device": "sim-slow-filter"}})
    found = {"l1Dbfs": -0.5, "l2V": 2.0}               # (a DAC check of the project, which a run asks for)
    ctl.session.add_run("dac", ctl.settings, E.Raw("dac", 192000, {}), {"summary": "", "checks": [], "channels": {"L": {}, "R": {}}, "dac": dict(
        found, record=dict(found, l2VByChannel={"L": 2.0, "R": 2.0}), paths=[], sentence="")}, None)
    ctl.settings = far(ctl._vp, copy.deepcopy(ctl.settings), ("thd", "noise", "dac"))
    assert ctl.settings["dac"]["level"] != -1.0
    rid = ctl.save_recipe({"name": "D", "steps": [{"meas": "thd"}, {"meas": "noise", "settings": {"dac": {"zero": "All-zero codes"}}}, {"meas": "thd"}]})["id"]
    want = checked(ctl, rid)
    confirmed(ctl)
    job = ctl.wait_job(ctl.run_recipe(rid, show=False)["id"], timeout=240)
    assert job["state"] == "done", job.get("error")
    for r in job["results"]:
        got, m = ctl.session.run_record(r["runId"])["settings"], r["measurement"]
        assert as_set_up(m, got) == as_set_up(m, want[r["step"]]), r["step"]
        assert (got["dac"]["level"], got["dac"]["zero"]) == (-1.0, "All-zero codes" if m == "noise" else "Both")


def test_the_run_the_check_and_the_preview_set_a_step_up_with_one_function(ctl, monkeypatch):
    """The window case, each way: pages at the defaults, on the outside source already, and on another window."""
    rid = ctl.save_recipe({"name": "W", "steps": [CRAFTED["window"]]})["id"]
    ctl.patch_settings({"session": {"dut": "device", "device": "x"}})
    for page in ({}, {"source": "Outside source", "fit": "Window", "win": "Hann"}, {"win": "Blackman-Harris 4-term"}):
        ctl.settings = copy.deepcopy(ctl.settings)
        ctl.settings["tvf"] = dict({k: f.default for k, f in ST.SCHEMA["tvf"].items()}, **page)
        st = ctl.recipe(rid, raw=True)["steps"][0]
        job = type("J", (), {"checked": None, "load_ratings": {}, "results": [], "recipe": {"steps": [st]}, "pass_index": 0, "id": "j"})()
        monkeypatch.setattr(ctl, "_step_prior", lambda j, upto=None: {})
        assert checked(ctl, rid)[0]["tvf"]["win"] == ctl._step_page(job, st)[0]["tvf"]["win"] == "Kaiser 14", page


def test_the_run_itself_chooses_the_window_as_the_check_does(ctl, monkeypatch):
    """What the run puts on the page for the step, read as the step is set up: nothing plays an outside source here."""
    rid = ctl.save_recipe({"name": "W", "steps": [CRAFTED["window"], CRAFTED["window, stated"]]})["id"]
    ctl.patch_settings({"session": {"dut": "device", "device": "x"}})
    for page in ({}, {"source": "Outside source", "fit": "Window", "win": "Hann"}, {"win": "Blackman-Harris 4-term"}):
        ctl.settings = copy.deepcopy(ctl.settings)
        ctl.settings["tvf"] = dict({k: f.default for k, f in ST.SCHEMA["tvf"].items()}, **page)
        seen = []

        def look(m):
            seen.append(ctl.settings["tvf"]["win"])
            raise ApiError(409, "stop", "seen")
        with monkeypatch.context() as mp:
            mp.setattr(ctl, "_need_tone_ok", look)
            confirmed(ctl)
            ctl.wait_job(ctl.run_recipe(rid, show=False)["id"], timeout=60)
        assert seen == ["Kaiser 14", "Hann"], page


# -- the check and the run agree for an older step that names a preset (F2) -----------------------------------------------------------------
def older(steps, **more):
    return dict({"format": "timbrescope-recipe", "version": 1, "name": "Older", "steps": steps}, **more)


def test_an_older_step_whose_preset_can_t_be_set_up_is_refused_before_anything_plays(ctl, monkeypatch):
    monkeypatch.setattr(ctl.store, "presets", lambda: copy.deepcopy(PRESETS))
    ctl.patch_settings({"session": {"dut": "device", "device": "x", "load": 1000.0}, "tvl": {"drive": "Output volts", "fromV": 2.0, "toV": 4.0}})
    rid = older_sequence.put(ctl, older([{"meas": "thd", "settings": {"thd": {"level": -20.0}}},
                                         {"meas": "tvl", "name": "Sweep", "preset": "Two to four volts", "settings": {"tvl": {"toV": 1.5}}}]))
    confirmed(ctl)
    e = code(ctl.run_recipe, rid, show=False)
    assert (e.code, e.extra["step"]) == ("step_unfit", 1) and "'Stop DUT output level' must be above 'Start DUT output level'" in e.message
    assert not ctl.session.data.get("runs")


def test_an_older_step_whose_preset_lies_above_the_default_bounds_runs_with_it(ctl, monkeypatch):
    """The check dropped the preset's start (2 V is not below the default stop, 1 V), and the run then failed its step."""
    monkeypatch.setattr(ctl.store, "presets", lambda: {"tvl": {"Two": {"settings": {"drive": "Output volts", "fromV": 2.0, "toV": 3.0, "fft": 16384}, "limit": -61.0}}})
    ctl.patch_settings({"session": {"dut": "device", "device": "x", "load": 1000.0, "ceiling": 12.0}})
    rid = older_sequence.put(ctl, older([{"meas": "thd", "settings": {"thd": {"level": -20.0}}}, {"meas": "tvl", "name": "Sweep", "preset": "Two"}]))
    want = checked(ctl, rid)
    assert (want[1]["tvl"]["fromV"], want[1]["tvl"]["toV"], want[1]["limits"]["tvl"]) == (2.0, 3.0, -61.0)
    confirmed(ctl)
    job = ctl.wait_job(ctl.run_recipe(rid, show=False)["id"], timeout=240)
    assert job["state"] == "done" and [s["status"] for s in job["recipe"]["steps"]] == ["measured", "measured"], [s.get("error") or s for s in job["recipe"]["steps"]]
    got = ctl.session.run_record(job["results"][1]["runId"])["settings"]
    assert as_set_up("tvl", got) == as_set_up("tvl", want[1])


# -- what the project owns, and what the DAC page holds for a step (F3) --------------------------------------------------------------------
def test_each_step_that_runs_with_a_dac_starts_the_dac_page_s_own_settings_from_the_defaults(shared):
    s = shared._vp(copy.deepcopy(ST.defaults()), {"session": {"dut": "device"}, "dac": {
        "source": "Audio device", "device": "sim-slow-filter", "level": -30.0, "dither": "Off", "acquisitionS": 5.0, "seed": 9, "notchQ": 1.2}})
    clean = dict(RC.check({"name": "D", "steps": [{"meas": "thd"}, {"meas": "oob", "settings": {"dac": {"level": -20.0}}}, {"meas": "oob"}]}), id="d", kind="user")
    x = [y["dac"] for _, _, _, y in MS.set_up(shared, clean, s, [clean], None)]
    D = ST.SCHEMA["dac"]
    for d, level in zip(x, (-1.0, -20.0, -1.0)):
        assert d["level"] == level and all(d[k] == D[k].default for k in ("dither", "acquisitionS", "seed", "notchQ")) and d["device"] == "sim-slow-filter"
    # a step that the analyzer's outputs play leaves the DAC page alone
    a = shared._vp(s, {"dac": {"source": "Analyzer outputs"}})
    clean = dict(RC.check({"name": "A", "steps": [{"meas": "thd"}]}), id="a", kind="user")
    assert MS.set_up(shared, clean, a, [clean], None)[0][3]["dac"]["level"] == -30.0


def test_a_project_setting_that_an_earlier_step_states_carries_to_the_later_ones(shared):
    s = shared._vp(copy.deepcopy(ST.defaults()), {"session": {"dut": "device"}, "dac": {"source": "Audio device", "device": "sim-slow-filter"}})
    clean = dict(RC.check({"name": "D", "steps": [{"meas": "dac", "settings": {"dac": {"rate": 96000}}}, {"meas": "thd"}, {"meas": "dac"}]}), id="d", kind="user")
    assert [y["dac"]["rate"] for _, _, _, y in MS.set_up(shared, clean, s, [clean], None)] == [96000] * 3


def test_the_mains_frequency_is_the_project_s_in_every_step(ctl):
    ctl.patch_settings({"session": {"dut": "device", "device": "x"}, "noise": {"mains": 50}, "fr": {"cal": "On", "corr": "On", "corrOn": "IN L"}})
    rid = ctl.save_recipe({"name": "Three", "steps": [{"meas": "thd", "settings": {"thd": {"level": -20.0}}}, {"meas": "noise"}, {"meas": "imd", "settings": {"imd": {"level": -20.0}}}]})["id"]
    confirmed(ctl)
    job = ctl.wait_job(ctl.run_recipe(rid, show=False)["id"], timeout=240)
    assert job["state"] == "done", job.get("error")
    assert [ctl.session.run_record(r["runId"])["settings"]["noise"]["mains"] for r in job["results"]] == [50, 50, 50]
    assert ctl.settings["noise"]["mains"] == 50 and ctl.session.run_record(job["results"][1]["runId"])["results"]["mains"] == 50
    clean = dict(RC.check({"name": "R", "steps": [{"meas": "fr"}]}), id="r", kind="user")
    assert [MS.set_up(ctl, clean, ctl.settings, [clean], None)[0][3]["fr"][k] for k in ("cal", "corr", "corrOn")] == ["On", "On", "IN L"]


@pytest.mark.parametrize("g,k,v", [("noise", "mains", 50), ("fr", "cal", "On"), ("fr", "corr", "On"), ("fr", "corrOn", "IN L"), ("dac", "device", "x"),
                                   ("dac", "conversion", "Resampled or converted"), ("dac", "formats", "PCM 48000/24")])
def test_a_step_can_t_state_what_is_only_the_project_s(ctl, g, k, v):
    e = code(ctl.save_recipe, {"name": "P", "steps": [{"meas": g, "settings": {g: {k: v}}}]})
    assert e.code == "bad_recipe" and e.extra["step"] == 0 and f"{g}.{k} can't be set in a step, because " in e.message
    assert k not in RC.preset_values(g, {"settings": {x: f.default for x, f in ST.SCHEMA[g].items()} | {k: v}})


def test_a_file_of_an_earlier_version_that_states_the_mains_is_listed_and_runs_only_where_the_project_agrees(ctl):
    ctl.patch_settings({"session": {"dut": "device", "device": "x"}})
    rid = older_sequence.put(ctl, older([{"meas": "noise", "name": "Idle", "settings": {"noise": {"mains": 50}}}]))
    assert rid in {r["id"] for r in ctl.state()["recipes"]}
    e = code(ctl.run_recipe, rid, show=False)
    assert e.code == "step_unfit" and "Mains frequency" in e.message and "50 Hz" in e.message and "60 Hz" in e.message
    ctl.patch_settings({"noise": {"mains": 50}})
    job = ctl.wait_job(ctl.run_recipe(rid, show=False)["id"], timeout=120)
    assert job["state"] == "done", job.get("error")


# -- saving an older sequence says what it changes (F4) ------------------------------------------------------------------------------------
def test_the_check_says_what_saving_an_older_sequence_changes(ctl):
    """The two readers' cases: a preset's limit that decides a verdict, and a missing preset on a step that isn't open."""
    ctl.new_project("Older", {"dut": "device"})
    ctl.patch_settings({"limits": {"on": True, "thd": -70.0}})
    ctl.save_preset("thd", "Strict", {"freq": 2000.0}, limit=-90.0)
    raw = older([{"meas": "fr", "name": "Response"}, {"meas": "thd", "name": "Reading", "preset": "Strict"}, {"meas": "thd", "name": "Again", "preset": "Gone", "settings": {"thd": {"avg": 2}}}])
    got = ctl.check_recipe(raw)
    o = got["older"]
    assert got["problem"]["step"] == 2 and [(x["step"], x["name"], x["preset"]) for x in o["missing"]] == [(2, "Again", "Gone")]
    assert o["steps"][1]["settings"] == {"thd": {"freq": 2000.0}} and "preset" not in o["steps"][1]
    assert o["steps"][2]["preset"] == "Gone" and o["steps"][2]["settings"] == {"thd": {"avg": 2}}
    first = o["changes"][0]
    assert (first["step"], first["preset"]) == (1, "Strict")
    assert [(i["group"], i["key"], i["was"], i["now"]) for i in first["items"]] == [("limits", "thd", -90.0, -70.0)]
    assert first["items"][0]["text"] == "THD+N limit: the project’s, −70 dB (Was: −90 dB)" and first["items"][0]["aside"] == "Was: −90 dB"
    # nothing to say: no preset named, or one whose limit the step replaces
    assert ctl.check_recipe(older([{"meas": "fr"}]))["older"] is None
    own = ctl.check_recipe(older([{"meas": "thd", "preset": "Strict", "limit": -80.0}]))["older"]
    assert own["changes"] == [] and own["missing"] == []


def test_the_limit_of_an_older_step_s_preset_decides_its_verdict_until_it_is_saved(ctl):
    """Why the list is there: the same step passes or fails by it."""
    ctl.new_project("Older", {"dut": "device"})
    ctl.patch_settings({"limits": {"on": True, "thd": -20.0}, "analyzer": {"settle": 0.1}})
    ctl.save_preset("thd", "Strict", {"level": -20.0}, limit=-199.0)
    rid = older_sequence.put(ctl, older([{"meas": "thd", "preset": "Strict"}]))
    ctl.connect()
    confirmed(ctl)
    was = ctl.wait_job(ctl.run_recipe(rid, show=False)["id"], timeout=120)["results"][0]["verdict"]
    assert was["pass"] is False and was["limit"] == -199.0
    ctl.patch_settings({"limits": {"thd": -20.0}})
    ctl.save_recipe(ctl.recipe(rid, raw=True), rid=rid)
    confirmed(ctl)
    now = ctl.wait_job(ctl.run_recipe(rid, show=False)["id"], timeout=120)["results"][0]["verdict"]
    assert now["pass"] is True and now["limit"] == -20.0


def test_a_preset_s_test_file_is_saved_in_a_step_that_plays_it_and_said_for_a_later_one(ctl):
    ctl.new_project("Older", {"dut": "device"})
    ctl.patch_settings({"gen": {"file": "/x/B.wav"}})
    ctl.save_preset("gen", "On sine", {"signal": "Sine", "file": "/x/A.wav"})
    raw = older([{"meas": "gen", "name": "Plays it", "preset": "On sine", "settings": {"gen": {"signal": "File"}}}, {"meas": "gen", "name": "After it", "settings": {"gen": {"signal": "File"}}}])
    o = ctl.check_recipe(raw)["older"]
    assert o["steps"][0]["settings"]["gen"] == {"signal": "File", "file": "/x/A.wav"}
    clean = dict(RC.check(raw), id="c", kind="user")
    new = dict(RC.check(dict(raw, steps=o["steps"])), id="c", kind="user")
    a, b = ([x["gen"]["file"] for _, _, _, x in MS.set_up(ctl, y, ctl.settings, [y], None)] for y in (clean, new))
    assert a == b == ["/x/A.wav", "/x/A.wav"] and o["changes"] == []
    # the preset's file stays on the page for the step after it, also where the preset's own step doesn't play it
    raw["steps"][0].pop("settings")
    o = ctl.check_recipe(raw)["older"]
    assert [(x["step"], i["key"], i["was"], i["now"]) for x in o["changes"] for i in x["items"]] == [(1, "file", "/x/A.wav", "/x/B.wav")]
    assert o["changes"][0]["items"][0]["text"] == "File: the project’s, B.wav (Was: A.wav)"


def test_saving_states_what_a_preset_s_own_setting_would_lose(ctl, monkeypatch):
    """A window named by the preset at its default: left out, the program would choose another."""
    monkeypatch.setattr(ctl.store, "presets", lambda: copy.deepcopy(PRESETS))
    st = ctl.save_recipe({"name": "W", "steps": [CRAFTED["a preset, the window stated"]]})["steps"][0]
    assert st["settings"]["tvf"] == {"source": "Outside source", "fit": "Window", "win": "Hann", "avg": 2}


# -- a preset loaded in the editor: its values, and the step's limit (F5) ------------------------------------------------------------------------
def test_loading_a_preset_gives_its_values_and_keeps_the_limit_only_while_it_means_the_same(ctl):
    ctl.save_preset("noise", "SNR", {"grade": "S/N against the reference", "fft": 8192})
    ctl.save_preset("noise", "Level", {"fft": 8192})
    step = {"meas": "noise", "name": "Idle", "limit": -100.0, "settings": {"noise": {"avg": 2}, "path": {"chan": "Left"}}}
    got = ctl.load_step_preset(step, "SNR")
    assert got["step"]["settings"] == {"noise": {"grade": "S/N against the reference", "fft": 8192}, "path": {"chan": "Left"}} and got["step"]["limit"] is None
    assert got["limitRemoved"] is True
    assert got["text"] == "Loaded “SNR”. The step’s limit was removed because it was a noise level in dBV. The step is now graded on SNR, in dB."
    got = ctl.load_step_preset(step, "Level")
    assert got["step"]["limit"] == -100.0 and got["limitRemoved"] is False and got["text"] == "Loaded “Level”. The step’s limit did not change."
    back = ctl.load_step_preset(dict(step, limit=80.0, settings={"noise": {"grade": "S/N against the reference"}}), "Level")
    assert back["step"]["limit"] is None and back["text"] == "Loaded “Level”. The step’s limit was removed because it was an SNR in dB. The step is now graded on noise level, in dBV."
    assert ctl.load_step_preset(dict(step, limit=False), "SNR")["step"]["limit"] is False
    e = code(ctl.load_step_preset, step, "Gone")
    assert (e.status, e.code) == (404, "no_preset")


# -- the sequence check's answer: what each step runs with (F6, F7) ----------------------------------------------------------------------------------
def test_the_check_answers_with_what_each_step_runs_with_and_which_step_set_it(ctl):
    ctl.patch_settings({"dac": {"source": "Audio device", "device": "sim-slow-filter", "level": -40.0, "seed": 7}, "noise": {"mains": 50}, "thd": {"freq": 50.0}})
    raw = {"name": "D", "steps": [{"meas": "dac", "name": "Check", "settings": {"dac": {"rate": 96000}}}, {"meas": "dac", "name": "Again"}, {"meas": "thd"}, {"meas": "noise"}]}
    s = [x["setup"] for x in ctl.check_recipe(raw)["steps"]]
    assert [x["settings"]["dac"]["rate"] for x in s] == [96000] * 4 and [x["settings"]["dac"]["level"] for x in s] == [-1.0] * 4
    assert s[2]["settings"]["thd"]["freq"] == 1000.0 and s[3]["settings"]["noise"]["mains"] == 50
    assert "dac.rate" not in s[0]["setBy"] and s[1]["setBy"]["dac.rate"] == {"step": 0, "name": "Check"}
    # a draft that isn't sound is answered all the same, its steps one by one
    bad = ctl.check_recipe({"name": "", "steps": [{"meas": "thd", "settings": {"thd": {"freq": 2000.0}}}, {"meas": "nope"}]})
    assert bad["problem"] and bad["steps"][0]["setup"]["settings"]["thd"]["freq"] == 2000.0 and bad["steps"][1]["setup"] is None


# -- an older file with an idle level token works everywhere it is listed (F8) ----------------------------------------------------------------
def test_an_older_file_with_an_idle_level_works_everywhere_it_is_listed(ctl):
    raw = copy.deepcopy(IDLE)
    raw["levels"]["level"]["choices"].append({"id": "b", "label": "2 V", "short": "2 V", "volts": 2.0})
    raw["steps"].append({"name": "Noise", "meas": "noise"})
    rid = older_sequence.put(ctl, dict(raw, format="timbrescope-recipe", version=1))
    assert ctl.recipe_steps(rid)["off"] == []
    assert ctl.set_recipe_steps(rid, [1])["off"] == [1] and ctl.recipe_steps(rid)["off"] == [1]
    st = ctl.state()
    assert st["recipeOff"][rid] == [1] and st["recipeSeries"][rid]["entries"] == 2
    assert ctl.set_recipe_levels(rid, {"level": "b"})["series"]["entries"] == 2
    for f in (lambda: ctl.run_recipe(rid, show=False), lambda: ctl.save_recipe(ctl.recipe(rid, raw=True), rid=rid), lambda: ctl.export_recipe(rid, "/x/y.json")):
        assert "Level control is “Generator”" in code(f).message


# -- the editor -------------------------------------------------------------------------------------------------------------------------
needs_js = pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("osascript"), reason="the window's scripts are run through osascript (macOS)")


def js(ctl, tmp_path, body):
    import test_window_js as WJ
    from app.server import AppServer
    from app.client import Client
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        return WJ.window_js(tmp_path, body, ctl.state(), Client(api_file=tmp_path / "api.json").schema(), None)
    finally:
        srv.stop()


TEXT = "QA.setTerms(" + (Path(__file__).resolve().parents[1] / "app" / "ui" / "terms.json").read_text(encoding="utf-8") + "); " + """var words = function () { return QA.unesc(QA.creator.view().replace(/<!--[\\s\\S]*?-->/g, ' ').replace(/<[^>]+>/g, ' ')).replace(/\\s+/g, ' '); };
"""


@needs_js
def test_the_editor_opens_a_step_at_the_defaults_and_marks_what_was_changed(ctl, tmp_path):
    ctl.patch_settings({"thd": dict(THD, view=ST.SCHEMA["thd"]["view"].default), "session": {"dut": "device"}})
    got = js(ctl, tmp_path, TEXT + """
      QA.creator.open({}); var cr = QA.S.ui.creator, out = {};
      out.step = QA.creator.body(cr).steps[0]; out.S = QA.creator.ctx(cr, 0).S.thd; out.first = words(); out.html = QA.creator.view();
      QA.creator.write(0, 'thd', 'freq', '3k'); QA.creator.write(0, 'thd', 'avg', '2');
      var t = QA.creator.ctx(cr, 0).mark('thd', 'freq'); out.mark = [t.kind, t.def]; out.none = QA.creator.ctx(cr, 0).mark('thd', 'fft'); out.marked = words();
      out.own = JSON.parse(JSON.stringify(cr.draft.steps[0].settings));
      QA.creator.unset(0, 'thd', 'freq'); out.after = JSON.parse(JSON.stringify(cr.draft.steps[0].settings));
      QA.creator.write(0, 'thd', 'avg', String(QA.S.schema.groups.thd.avg.default)); out.last = cr.draft.steps[0].settings; return out;""")
    assert not set(got["step"]) & {"base", "preset"} and got["step"]["settings"] == {}
    D = ST.SCHEMA["thd"]
    assert all(got["S"][k] == D[k].default for k in THD)
    assert got["mark"] == ["default", 1000] and got["none"] is None and "Default 1000 Hz · Reset" in got["marked"]
    assert got["own"] == {"thd": {"freq": 3000, "avg": 2}} and got["after"] == {"thd": {"avg": 2}} and got["last"] == {}
    assert "From project" in got["first"] and "Set in the project, not in the step." in got["first"] and " · Reset" not in got["first"]
    for gone in ("Settings this step does not set", "Take the page", "The page’s", "Start from a preset", "Set here", "as set on"):
        assert gone not in got["first"] and gone not in got["html"], gone


@needs_js
def test_every_measurement_s_presets_are_listed_in_its_own_steps_alone(ctl, tmp_path):
    preset(ctl)
    ctl.save_preset("fr", "Only the response's")
    got = js(ctl, tmp_path, TEXT + """
      QA.creator.open({}); var cr = QA.S.ui.creator, out = {};
      QA.MEAS.filter(function (m) { return m !== 'imp'; }).forEach(function (m) { cr.draft.steps[0].meas = m; cr.draft.steps[0].settings = {}; var h = QA.creator.view();
        var s = (h.match(/<div class="cr-presets">[\\s\\S]*?<\\/div>/) || [''])[0];
        out[m] = { label: QA.unesc((s.match(/<label[^>]*>([^<]*)</) || [])[1] || ''), options: (s.match(/<option[^>]*>[^<]*/g) || []).map(function (x) { return QA.unesc(x.replace(/<[^>]*>/, '')); }),
          off: /<select[^>]* disabled/.test(s), text: QA.unesc(s.replace(/<select[\\s\\S]*?<\\/select>/, ' ').replace(/<[^>]+>/g, ' ')).replace(/\\s+/g, ' ').trim(), title: QA.titles[m] }; });
      return out;""")
    assert got["thd"]["label"] == "Load Level & distortion presets" and got["fr"]["label"] == "Load Frequency response presets" and got["noise"]["label"] == "Load Noise & hum presets"
    assert got["thd"]["options"] == ["Choose a preset", "Two k"] and got["fr"]["options"] == ["Choose a preset", "Only the response's"]
    for m, x in got.items():
        assert x["label"] == f"Load {x['title']} presets"
        if m not in ("thd", "fr"):
            assert x["off"] and x["options"] == ["No presets saved"] and x["text"].endswith("Save presets on the measurement’s page, under Presets."), m


@needs_js
def test_the_editor_has_the_program_s_own_list_of_what_a_step_leaves_to_the_project(ctl, tmp_path):
    ctl.patch_settings({"dac": {"rate": 96000, "seed": 9}})
    got = js(ctl, tmp_path, """QA.creator.open({}); var cr = QA.S.ui.creator; cr.draft.steps[0].meas = 'dac';
      var x = QA.creator.ctx(cr, 0), t = x.project('dac', 'rate'); QA.creator.write(0, 'dac', 'rate', '48000');
      return { own: QA.S.schema.steps, rate: x.S.dac.rate, seed: x.S.dac.seed, tag: [t.v, t.stated], set: cr.draft.steps[0].settings, after: [QA.creator.ctx(cr, 0).mark('dac', 'rate').kind, QA.creator.ctx(cr, 0).project('dac', 'rate').v] };""")
    assert got["own"] == {"projectOwn": {k: list(v) for k, v in RC.PROJECT_OWN.items()}, "notInSteps": {k: list(v) for k, v in RC.NOT_IN_STEPS.items()}}
    assert (got["rate"], got["seed"], got["tag"]) == (96000, 1, [96000, False])
    assert got["set"] == {"dac": {"rate": 48000}} and got["after"] == ["project", 96000]


# -- the editor in a browser, answered by the program ---------------------------------------------------------------------------------------
need_browser = pytest.mark.skipif(not available(), reason="needs Google Chrome and node")
DRIVE = """const until = async (f) => { for (let i = 0; i < 400; i++) { const x = f(); if (x) return x; await new Promise((r) => setTimeout(r, 25)); } throw new Error('never: ' + f); };
const $ = (s) => document.querySelector(s), still = async () => { await until(() => QA.creator.checked()); QA.renderNow(); }, C = QA.creator;
const click = async (s) => { QA.renderNow(); const e = await until(() => $(s)); e.click(); QA.renderNow(); };
const words = (s) => { QA.renderNow(); const e = $(s || '#creator'); return e ? e.innerText.replace(/\\s+/g, ' ') : ''; };
const plain = (x) => JSON.parse(JSON.stringify(x));
"""


@pytest.fixture
def served(ctl, tmp_path):
    from app.server import AppServer
    srv = AppServer(ctl, port=0, api_file=None).start()
    with Browser(tmp_path / "b") as b:
        def drive(js, w=1440, h=900):
            return b.run(f"http://127.0.0.1:{srv.port}/", w, h, "!!(window.QA && QA.S && QA.S.server && QA.S.schema && QA.creator)",
                         [{"eval": "(async () => { " + DRIVE + js + " })()"}])[0]
        yield ctl, drive
    srv.stop()


SHOWN = """const shown = (c) => c.draft.steps.map((st, i) => { if (st.meas === 'rest') return null; const S = C.ctx(c, i).S; return { own: S[st.meas], dac: S.dac, path: S.path, load: +S.session.load || 0 }; });
"""


def shown_as_set_up(got, want, clean, start):
    """What the editor shows of each step, against what the program sets up (`want`: {step: settings})."""
    for i, x in want.items():
        m, st = clean["steps"][i]["meas"], clean["steps"][i]
        late = late_keys(st, m)
        y = got[i]
        for k, f in ST.SCHEMA[m].items():
            if f.kind in ("run", "analysis") and k not in late:
                assert y["own"][k] == (pytest.approx(x[m][k], rel=1e-6) if isinstance(x[m][k], float) else x[m][k]), (clean["name"], i, m, k)
        if ST.dac_reads(m, x):
            assert own_of("dac", {"dac": y["dac"]}) == own_of("dac", x), (clean["name"], i)
            assert all(y["dac"][k] == x["dac"][k] for k in RC.PROJECT_OWN["dac"]), (clean["name"], i)
        assert y["path"] == x["path"] and y["load"] == float(x["session"]["load"] or 0), (clean["name"], i)


def late_keys(st, m):
    from app.controller import Controller
    return Controller._gain_keys(st, m)


@need_browser
@pytest.mark.parametrize("dac", [False, True])
def test_the_editor_shows_for_every_step_what_the_program_sets_up(served, dac, monkeypatch):
    """Every built-in sequence and the crafted steps, on a project whose pages are far from the defaults."""
    ctl, drive = served
    monkeypatch.setattr(ctl.store, "presets", lambda: copy.deepcopy(PRESETS))
    rids = [r["id"] for r in canned.load() if (r.get("device") == "dac") == dac]
    s = MS.project(ctl, next(r for r in canned.load() if r["id"] == ("dac-quick" if dac else "amp-solid")))
    ctl.settings = far(ctl._vp, dict(copy.deepcopy(s), analyzer=ctl.settings["analyzer"]))
    crafted = {k: dict(v, name=k) for k, v in (CRAFTED_DAC if dac else CRAFTED).items() if k != "watts above the default stop"}
    raw = {"name": "Crafted", "steps": list(crafted.values())}
    got = drive(SHOWN + "const out = {}; for (const id of %s) { const c = await C.open({ from: id }); await still(); out[id] = plain(shown(c)); }"
                " const c = C.openImport(%s, null, 'a.json'); if (c.settling) await c.settling; await still(); out.crafted = plain(shown(c)); out.steps = plain(C.body(c)).steps; return out;"
                % (json.dumps(rids), json.dumps(raw)))
    for rid in rids:
        clean = dict(RC.check(next(r for r in canned.load() if r["id"] == rid)), id=rid, kind="builtin")
        here = dict(ctl.settings, session=dict(ctl.settings["session"]))
        want = {i: x for _, i, _, x in walked(ctl, clean, here)}
        shown_as_set_up(got[rid], want, clean, here)
    clean = dict(RC.check(raw), id="c", kind="user")
    want = {i: x for _, i, _, x in walked(ctl, clean, ctl.settings)}
    assert len(want) == len(crafted)
    shown_as_set_up(got["crafted"], want, clean, ctl.settings)
    # and the converted steps, as the editor holds them, are set up the same
    new = dict(RC.check(dict(raw, steps=got["steps"])), id="c", kind="user")
    assert [as_set_up(m, x)["win"] if m == "tvf" else own_of(m, x) for _, _, m, x in walked(ctl, new, ctl.settings)] == \
        [as_set_up(m, x)["win"] if m == "tvf" else own_of(m, x) for _, _, m, x in walked(ctl, clean, ctl.settings)]


def walked(c, clean, s):
    """Each step set up by the program's own function, one after the other, whether or not it could be played here."""
    out, presets = [], c.store.presets()
    for i, st in enumerate(LV.apply(clean, None)["steps"]):
        if RC.is_rest(st):
            continue
        if st.get("load") is not None:
            s = LV.with_load(s, float(st["load"]))
        s, _ = RC.set_up(st, s, c._vp, {"l1Dbfs": c._l1_of}, presets)
        out.append((0, i, st["meas"], s))
    return out


@need_browser
def test_a_setting_put_back_to_its_default_stays_where_the_program_would_choose_otherwise(served):
    ctl, drive = served
    got = drive("""const c = await C.open({}); C.stepField(0, 'meas', 'tvf'); C.write(0, 'tvf', 'source', 'Outside source'); C.write(0, 'tvf', 'fit', 'Window'); await still();
      const out = [C.ctx(c, 0).S.tvf.win, plain(c.draft.steps[0].settings.tvf)]; C.write(0, 'tvf', 'win', 'Hann');
      await until(() => (c.draft.steps[0].settings.tvf || {}).win === 'Hann'); await still(); out.push(C.ctx(c, 0).S.tvf.win);
      C.write(0, 'tvf', 'avg', '4'); await still(); C.write(0, 'tvf', 'avg', '%s'); await still(); out.push(plain(c.draft.steps[0].settings.tvf)); return out;""" % ST.SCHEMA["tvf"]["avg"].default)
    assert got[0] == "Kaiser 14" and "win" not in got[1] and got[2] == "Hann"
    assert got[3] == {"source": "Outside source", "fit": "Window", "win": "Hann"}      # (a setting that comes out at its default by itself isn't stated)


@need_browser
def test_no_control_of_the_editor_writes_what_a_step_can_t_state(served):
    ctl, drive = served
    ctl.patch_settings({"noise": {"mains": 50}, "fr": {"corr": "On", "corrOn": "IN L"}, "dac": {"source": "Audio device", "device": "sim-slow-filter", "formats": "44.1k/16, 48k/24"}})
    got = drive("""const c = await C.open({}), out = {};
      for (const m of QA.MEAS.filter((x) => x !== 'imp')) { C.stepField(0, 'meas', m); await still();
        const all = (s) => Array.prototype.map.call(document.querySelectorAll('#creator [data-creator-step] ' + s), (e) => e.dataset.set);
        out[m] = { controls: Array.from(new Set(all('[data-set]'))), text: {} };
        document.querySelectorAll('#creator .cr-from .cr-fact').forEach((e) => { out[m].text[e.dataset.fact] = [e.querySelector('dd').innerText, e.querySelectorAll('input, select, textarea, button').length]; }); }
      return out;""")
    assert set(got) == set(ST.MEASUREMENTS) - {"imp"}
    for m, x in got.items():
        assert x["controls"], m
        for key in x["controls"]:
            g, k = key.split(".")
            assert g in (m, "dac"), (m, key)
            RC.check({"name": "x", "steps": [{"meas": m, "settings": {g: {k: ctl.settings[g][k]}}}]})
    assert got["noise"]["text"]["noise.mains"] == ["50 Hz", 0]
    assert {k: v[0] for k, v in got["fr"]["text"].items() if k.startswith("fr.")} == {"fr.cal": "Off", "fr.corr": "On", "fr.corrOn": "IN L"}
    assert got["dac"]["text"]["dac.device"][0] and got["dac"]["text"]["dac.device"][1:] == [0] and got["dac"]["text"]["dac.formats"][0] == "44.1k/16, 48k/24"
    assert "gen.file" in drive("""const c = await C.open({}); C.stepField(0, 'meas', 'gen'); C.write(0, 'gen', 'signal', 'File'); await still();
      return Array.prototype.map.call(document.querySelectorAll('#creator [data-creator-step] [data-set]'), (e) => e.dataset.set);""")
    # a step that runs with a DAC shows the DAC page's settings that it reads, at the defaults; one that doesn't shows none
    assert {"dac.level", "dac.dither", "dac.acquisitionS", "dac.rate", "dac.checks", "dac.notchQ"} <= set(got["thd"]["controls"])
    assert not [k for k in got["fr"]["controls"] if k.startswith("dac.")]


@need_browser
def test_a_later_step_shows_the_format_that_an_earlier_dac_check_set(served):
    ctl, drive = served
    ctl.patch_settings({"dac": {"source": "Audio device", "device": "sim-slow-filter", "level": -40.0}})
    raw = {"name": "D", "steps": [{"meas": "dac", "name": "Check", "settings": {"dac": {"rate": 96000}}}, {"meas": "dac", "name": "Again"}, {"meas": "thd", "name": "Reading", "settings": {"dac": {"level": -20.0}}}]}
    got = drive("""const c = C.openImport(%s, null, 'a.json'); await still(); const out = [];
      for (let i = 0; i < 3; i++) { C.stepOpen(i); QA.renderNow(); const x = C.ctx(c, i), r = $('#creator [data-set="dac.rate"]'), l = x.mark('dac', 'level'); out.push([x.S.dac.rate, words('#creator .own-line'), r.closest('.row').innerText.replace(/\\s+/g, ' '), x.S.dac.level, l && l.kind, [r.value, r.options[0].textContent]]); }
      return out;""" % json.dumps(raw))
    assert [x[0] for x in got] == [96000] * 3 and [x[5] for x in got] == [["96000", "Project · 48 kHz"], ["*project", "Step 1 · 96 kHz"], ["*project", "Step 1 · 96 kHz"]]
    assert got[0][1] == "Set in this step · Use project" and all("Set by step 1, Check" in x[2] for x in got[1:])
    assert [x[3] for x in got] == [-1, -1, -20] and got[2][4] == "default" and got[1][4] is None


@need_browser
def test_choosing_a_preset_puts_its_values_in_the_step_as_the_program_does(served):
    ctl, drive = served
    preset(ctl)
    ctl.save_preset("dac", "44.1", {"rate": 44100, "seed": 9})
    ctl.save_preset("imd", "Multi", {"std": "Multitone"})
    ctl.save_preset("noise", "SNR", {"grade": "S/N against the reference"})
    got = drive("""const c = await C.open({}), st = c.draft.steps[0], out = {};
      st.settings = { thd: { freq: 50, outV: { level: 'V' } }, path: { chan: 'Left' } }; st.limit = -30; C.changed(); QA.renderNow();
      const el = $('#creator select[data-cs="preset"]'); el.value = 'Two k'; el.dispatchEvent(new Event('change', { bubbles: true }));
      await until(() => c.said.has(st)); await still(); out.step = plain(C.body(c)).steps[0]; out.words = words(); out.S = C.ctx(c, 0).S.thd.freq;
      out.chosen = $('#creator select[data-cs="preset"]').selectedOptions[0].textContent;
      C.write(0, 'thd', 'freq', '100'); out.edited = st.settings.thd.freq;
      for (const [m, n] of [['dac', '44.1'], ['imd', 'Multi'], ['noise', 'SNR']]) { const x = C.blankStep(m); if (m === 'noise') x.limit = -100; c.draft.steps.push(x); C.changed(); await C.loadPreset(c.draft.steps.length - 1, n); out[m] = plain(x.settings[m] || {}); }
      c.open = 3; await still(); out.noise = [out.noise, c.draft.steps[3].limit, words()]; return out;""")
    assert not set(got["step"]) & {"base", "preset"} and got["step"]["settings"] == {"thd": THD, "path": {"chan": "Left"}} and got["step"]["limit"] == -30
    assert got["S"] == 2000 and got["edited"] == 100 and got["chosen"] == "Choose a preset"
    assert "Loaded “Two k”. The step’s limit did not change." in got["words"]
    kept = ctl.store.presets()
    assert got["dac"] == RC.preset_values("dac", kept["dac"]["44.1"]) and got["imd"] == RC.preset_values("imd", kept["imd"]["Multi"])
    assert got["noise"][0] == {"grade": "S/N against the reference"} and got["noise"][1] is None
    assert "The step’s limit was removed because it was a noise level in dBV. The step is now graded on SNR, in dB." in got["noise"][2]


@need_browser
def test_an_older_sequence_says_what_saving_it_changes_and_a_missing_preset_stops_save(served):
    ctl, drive = served
    ctl.patch_settings({"limits": {"on": True, "thd": -70.0}, "gen": {"file": "/x/B.wav"}})
    ctl.save_preset("thd", "Two k", THD, limit=-90.0)
    ctl.save_preset("gen", "Wave", {"file": "/x/A.wav"})
    rid = older_sequence.put(ctl, older([
        {"meas": "fr", "name": "Response"}, {"meas": "thd", "name": "Reading", "preset": "Two k"}, {"meas": "fr", "name": "Wide", "preset": "Gone", "settings": {"fr": {"range": "Auto"}}},
        {"meas": "gen", "name": "Tone", "preset": "Wave"}, {"meas": "gen", "name": "Music", "settings": {"gen": {"signal": "File"}}}, {"meas": "thd", "name": "Low", "preset": "Lost"}]))
    got = drive("""const c = await C.open({ edit: '%s' }), out = {}, save = '#creator [data-act="creator-save"]:not([data-as])'; await until(() => c.check); QA.renderNow();
      out.steps = plain(C.body(c)).steps; out.dirty = C.dirty(c); out.open = c.open; out.first = Array.prototype.map.call(document.querySelectorAll('#creator .cr-msg'), (e) => e.innerText.replace(/\\s+/g, ' '));
      out.stopped = [$(save).disabled, $(save).title]; await C.save(); out.stillOpen = !!QA.S.ui.creator;
      C.stepField(0, 'name', 'Response, changed'); await still(); out.after = $(save).disabled;
      C.stepOpen(2); QA.renderNow(); out.third = words('#creator .cr-main'); await click('#creator [data-act="creator-preset-drop"]'); await still(); out.dropped = words('#creator .cr-main'); out.one = [$(save).disabled, $(save).title];
      C.stepOpen(5); QA.renderNow(); await click('#creator [data-act="creator-preset-drop"]'); await until(() => C.checked() && !$(save).disabled);
      await click(save); out.ask = words('#creator .cr-ask'); out.notYet = !!QA.S.ui.creator; await click('#creator [data-act="creator-older-back"]'); await until(() => { QA.renderNow(); return !$('#creator .cr-ask'); }); out.back = !!QA.S.ui.creator;
      await click(save); await click('#creator [data-act="creator-older-save"]'); await until(() => !QA.S.ui.creator); return out;""" % rid)
    assert [st.get("preset") for st in got["steps"]] == [None, None, "Gone", None, None, "Lost"] and got["dirty"] is False and got["open"] == 0
    limit = "Step 2 · Level & distortion · Reading THD+N limit: the project’s, −70 dB (Was: −90 dB)"
    file = "Step 5 · Signal generator · Music File: the project’s, B.wav (Was: A.wav)"
    assert got["first"][0] == ("Missing presets (2) Open each step and load another preset, or choose Continue without the preset. "
                               "Step 3 · Frequency response · Wide Preset: Gone (Missing) Step 6 · Level & distortion · Low Preset: Lost (Missing)")
    assert got["first"][1] == f"Changes on saving (2) This sequence is from an earlier version. {limit} {file}"
    assert got["stopped"] == [True, "Missing presets: steps 3 and 6"] and got["stillOpen"] and got["after"] is True
    assert "The preset “Gone” no longer exists. Load another preset, or choose Continue without the preset." in got["third"] and got["third"].count("Continue without the preset") == 2
    assert "The step has only its own settings, without the preset “Gone”." in got["dropped"] and got["one"] == [True, "Missing preset: step 6"]
    assert got["ask"] == f"Changes on saving (2) {limit} {file} Go back Save the sequence" and got["notYet"] and got["back"]
    kept = ctl.recipe(rid, raw=True)["steps"]
    assert all("preset" not in st for st in kept) and kept[1]["settings"]["thd"] == THD and kept[2]["settings"] == {"fr": {"range": "Auto"}} and kept[5]["settings"] == {}


@need_browser
def test_a_file_of_an_earlier_version_that_saving_would_change_is_opened_and_not_saved_unseen(served, tmp_path):
    ctl, drive = served
    ctl.save_preset("thd", "Two k", THD, limit=-90.0)
    ctl.save_preset("noise", "Same", {"fft": 8192})
    for n, steps in (("a", [{"meas": "thd", "preset": "Two k"}]), ("b", [{"meas": "thd", "preset": "Gone"}]), ("c", [{"meas": "noise", "settings": {"noise": {"mains": 50}}}]), ("d", [{"meas": "noise", "preset": "Same"}])):
        (tmp_path / f"{n}.json").write_text(json.dumps(older(steps, name=n)), encoding="utf-8")
    got = drive("""const out = {}; for (const n of ['a', 'b', 'c', 'd']) { const r = await C.importFile('%s/' + n + '.json'); const c = QA.S.ui.creator; if (c && c.settling) await c.settling; if (c) await until(() => c.check);
      out[n] = [Object.keys(r)[0], c ? plain(C.body(c)).steps[0] : null, c ? words('#creator .cr-msg') : '']; C.close(true); } return out;""" % tmp_path)
    assert [got[n][0] for n in "abcd"] == ["asked", "asked", "asked", "saved"] and [r["id"] for r in ctl.state()["recipes"] if r["kind"] == "user"] == ["d"]
    assert "−90 dB" in got["a"][2] and "Missing presets (1)" in got["b"][2]
    assert "Mains frequency: the project’s, 60 Hz (Was: 50 Hz)" in got["c"][2] and got["c"][1]["settings"] == {}


@need_browser
def test_the_changes_panel_groups_the_modified_settings_under_their_step_with_the_default_muted(served):
    """The owner's form (22 December 2026), word for word."""
    ctl, drive = served
    got = drive("""const c = await C.open({}); await still(); QA.renderNow(); const out = [], sec = () => Array.prototype.find.call(document.querySelectorAll('#creator .cr-side .cr-sec'), (s) => s.querySelector('.cr-sumbtns')); out.push(words('#creator .cr-sumbtn'), sec().querySelector('.cr-note').innerText);
      C.write(0, 'thd', 'freq', '2k'); C.write(0, 'thd', 'level', '-20'); C.write(0, 'thd', 'avg', '4'); C.write(0, 'thd', 'win', 'Flat top'); await still(); QA.renderNow();
      const g = sec().querySelectorAll('.cr-chg'), rows = Array.from(g[0].querySelectorAll('li')); out.push(words('#creator .cr-sumbtn'), g.length, g[0].querySelector('.cr-chg-h').innerText, rows.map((e) => e.innerText));
      const m = rows[0].querySelector('.muted'), css = (e) => getComputedStyle(e).color; out.push(m.innerText, css(m) !== css(rows[0].querySelector('button')), getComputedStyle(rows[0]).listStyleType);
      C.stepField(0, 'name', 'Reading'); await still(); QA.renderNow(); out.push(sec().querySelector('.cr-chg-h').innerText); return out;""")
    assert got[:2] == ["Modified settings (0)", "No modified settings."]
    assert got[2:6] == ["Modified settings (4)", 1, "Step 1 · Level & distortion", [
        "Generator frequency: 2000 Hz (Default: 1000 Hz)", "Generator level: −20 dBV (Default: 0 dBV)", "Averages: 4 (Default: 1)", "Window: Flat top (Default: Hann)"]]
    assert got[6:9] == ["(Default: 1000 Hz)", True, "disc"] and got[9] == "Step 1 · Level & distortion · Reading"


@need_browser
def test_the_figures_of_the_lists_are_tabular(served):
    ctl, drive = served
    ctl.save_preset("thd", "Two k", {"freq": 2000.0}, limit=-90.0)
    rid = older_sequence.put(ctl, older([{"meas": "thd", "name": "Reading", "preset": "Two k"}]))
    got = drive("""const c = await C.open({ edit: '%s' }); await still(); QA.renderNow();
      return ['#creator .cr-side .cr-chg li', '#creator .cr-older .cr-chg li'].map((s) => Array.from($(s).querySelectorAll('span')).map((e) => [e.innerText, e.classList.contains('muted'), getComputedStyle(e).fontVariantNumeric]));""" % rid)
    assert got == [[["2000 Hz", False, "tabular-nums"], ["(Default: 1000 Hz)", True, "tabular-nums"]],
                   [["the project’s, −100 dB", False, "tabular-nums"], ["(Was: −90 dB)", True, "tabular-nums"]]]


@need_browser
def test_reset_all_puts_every_listed_setting_back_on_a_second_click_and_touches_nothing_else(served):
    ctl, drive = served
    ctl.patch_settings({"dac": {"source": "Audio device", "device": "sim-slow-filter", "rate": 96000}, "noise": {"mains": 50}})
    was = copy.deepcopy(ctl.settings)
    raw = {"name": "R", "steps": [{"meas": "thd", "name": "Reading", "note": "Bias", "limit": -100.0, "settings": {"thd": {"avg": 4, "win": "Flat top"}, "dac": {"rate": 48000}}},
                                  {"meas": "noise", "name": "Idle", "settings": {"noise": {"fft": 8192}}}]}
    assert ST.SCHEMA["limits"]["thd"].default == -100.0 and ST.SCHEMA["dac"]["rate"].default == 48000       # (the program's own defaults, and still the step's: listed)
    b = "'#creator [data-act=\"creator-reset-all\"]'"
    got = drive("""const c = C.openImport(%s, null, 'a.json'), b = %s; await still(); QA.renderNow(); const at = () => { QA.renderNow(); const e = $(b); return e ? [e.innerText, e.getAttribute('aria-label'), e.tagName, e.tabIndex] : null; };
      const out = [words('#creator .cr-sumrow'), at()], r = $('#creator .cr-sumrow').getBoundingClientRect(), x = $(b).getBoundingClientRect(); out.push(r.right - x.right < 4 && x.left > r.left + r.width / 2);
      const arm = async () => { $(b).click(); await until(() => /^Click/.test(at()[0])); };
      await arm(); out.push(at(), plain(C.body(c)).steps); C.stepField(1, 'name', 'Quiet'); await still(); out.push(at()); await arm(); $(b).click(); await until(() => !c.draft.steps[1].settings.noise); await still(); QA.renderNow();
      out.push(at(), words('#creator .cr-sumrow'), document.querySelectorAll('#creator .cr-side .cr-chg').length, plain(C.body(c)).steps, plain(c.check.changes.counts), c.check.ok, [0, 1].map((i) => C.ctx(c, i).S[c.draft.steps[i].meas])); return out;""" % (json.dumps(raw), b))
    assert got[0] == "Modified settings (5) Reset all" and got[1] == ["Reset all", "Reset all modified settings", "BUTTON", 0] and got[2] is True
    assert got[3][:2] == ["Click again to reset all", "Click again to reset all modified settings"] and got[4][0]["settings"]["thd"] == {"avg": 4, "win": "Flat top"}
    assert got[5][0] == "Reset all"                                                    # (a change in between disarms it)
    assert got[6] is None and got[7] == "Modified settings (0)" and got[8] == 0 and got[10]["fromDefaults"] == 0 and got[11] is True
    a, z = got[9]
    assert a["settings"] == {} and a["limit"] is None and a["note"] == "Bias" and z["settings"] == {} and z["name"] == "Quiet"
    for m, x in zip(("thd", "noise"), got[12]):
        assert own_of(m, {m: x}) == {k: f.default for k, f in ST.SCHEMA[m].items() if f.kind in ("run", "analysis") and k not in RC.PROJECT_OWN.get(m, ())}
    assert ctl.settings == was


@need_browser
def test_reset_all_takes_a_limit_that_the_list_counts_and_one_that_would_mean_another_reading(served):
    ctl, drive = served
    raw = {"name": "R", "steps": [{"meas": "thd", "limit": -80.0}, {"meas": "fr", "limit": False}, {"meas": "noise", "limit": -110.0, "settings": {"noise": {"grade": "S/N against the reference"}}}, {"meas": "thd", "marginal": False}]}
    got = drive("""const c = C.openImport(%s, null, 'a.json'); await still(); const n = c.check.changes.counts.fromDefaults; await C.resetAll(); await C.resetAll(); await still(); C.stepOpen(2);
      return [n, plain(C.body(c)).steps.map((s) => [s.limit, s.marginal === undefined, s.settings]), c.check.changes.counts.fromDefaults, words('#creator .cr-main')];""" % json.dumps(raw))
    assert got[0] == 5 and got[1] == [[None, True, {}]] * 4 and got[2] == 0
    assert "The step’s limit was removed because it was an SNR in dB." in got[3]


@need_browser
def test_what_changed_from_the_sequence_copied_has_the_same_form(served):
    ctl, drive = served
    rid = ctl.save_recipe({"name": "Mine", "steps": [{"meas": "thd", "name": "Reading", "settings": {"thd": {"avg": 2}}}, {"meas": "fr", "name": "Wide"}]})["id"]
    got = drive("""const c = await C.open({ edit: '%s' }); await still(); C.summary('original'); QA.renderNow(); const at = () => Array.from(document.querySelectorAll('#creator .cr-side .cr-chg')).map((g) => [g.querySelector('.cr-chg-h').innerText].concat(Array.from(g.querySelectorAll('li')).map((e) => e.innerText)));
      const out = [at(), Array.from(document.querySelectorAll('#creator .cr-side .cr-note')).map((e) => e.innerText).filter((t) => t === 'No changes.')];
      C.write(0, 'thd', 'avg', '4'); C.stepDel(1); C.field('name', 'Ours'); await still(); QA.renderNow(); out.push(at()); return out;""" % rid)
    assert got[0] == [] and got[1] == ["No changes."]
    assert got[2] == [["The sequence", "Name: “Ours” (Was: “Mine”)"], ["Step 1 · Level & distortion · Reading", "Averages: 4 (Was: 2)"], ["Step 2 · Frequency response · Wide", "Removed (Was in “Mine”)"]]


# -- the closing read's cures ------------------------------------------------------------------------------------------------------------------
NOISE = {"meas": "noise", "settings": {}}
SNR = "S/N against the reference"


def test_a_page_that_gives_way_to_a_step_never_gets_a_louder_level(ctl):
    """A project saved with a generator sweep from -40 down to -120 dBV: the stop went to -39.9 dBV, "up to the default"."""
    ctl.patch_settings({"session": {"dut": "device", "device": "x"}})
    for stop, want in ((-100.0, (-100.1, -100.0)), (-120.0, (-120.0, -120.0))):
        s = copy.deepcopy(ctl.settings)
        s["tvl"].update({"from": -40.0, "to": stop})
        x, _ = RC.set_up(RC.check({"name": "N", "steps": [NOISE]})["steps"][0], s, ctl._vp)
        assert (x["tvl"]["from"], x["tvl"]["to"]) == pytest.approx(want)
    rid = ctl.save_recipe({"name": "N", "steps": [NOISE, NOISE]})["id"]
    ctl.settings["tvl"].update({"from": -40.0, "to": -120.0})
    job = ctl.wait_job(ctl.run_recipe(rid, show=False)["id"], timeout=120)
    assert job["state"] == "done" and [r["measurement"] for r in job["results"]] == ["noise", "noise"], job.get("error")
    assert ctl.settings["tvl"]["to"] <= -120.0 and ctl.settings["tvl"]["from"] <= -40.0


def test_no_level_of_any_other_page_rises_when_a_step_is_set_up(shared):
    """Every level that a page can hold, at random and mostly not fitting each other, before and after a step of another."""
    start = MS.project(shared, {"id": "amp-solid", "device": "amp", "kind": "builtin"})
    levels = [(g, k) for g, k in sorted(ST.PLAYED_LEVELS) if g in ST.MEASUREMENTS and ST.SCHEMA[g][k].type == "number"]
    assert len(levels) > 35
    steps = [RC.check({"name": "N", "steps": [st]})["steps"][0] for st in (NOISE, {"meas": "thd", "settings": {"thd": {"level": -60.0}}}, {"meas": "pop", "settings": {"dac": {"rate": 44100}}})]
    moved = set()
    for seed in range(120):
        rnd, s = random.Random(seed), copy.deepcopy(start)
        for g, k in levels:
            f = ST.SCHEMA[g][k]
            s[g][k] = rnd.choice([f.lo, f.hi, f.default, rnd.uniform(f.lo, f.hi), f.lo + (f.hi - f.lo) * 1e-4 * rnd.random()])
        s["imd"].update(std="SMPTE", mode=rnd.choice(["Sweep", "Single"]))
        s["tvl"].update(drive=rnd.choice(ST.DRIVES), plan="Steps" if "Steps" in ST.SCHEMA["tvl"]["plan"].choices else ST.SCHEMA["tvl"]["plan"].default)
        s["noise"]["avgType"], s["analyzer"]["rate"] = rnd.choice(["Power", "Cross-correlation"]), rnd.choice([48000, 96000, 192000])
        for st in steps:
            x, _ = RC.set_up(st, s, shared._vp)
            for g, k in levels:
                if g not in (st["meas"], "dac"):
                    assert ST.played(g, k, x[g][k]) <= ST.played(g, k, s[g][k]) + 1e-12, (seed, st["meas"], g, k, s[g][k], x[g][k])
                    if x[g][k] != s[g][k]:
                        moved.add((g, k))
    assert {("tvl", "from"), ("tvl", "fromV"), ("tvl", "fromW"), ("imd", "from"), ("maxout", "startLevel")} <= moved


def test_a_choice_in_another_spelling_is_the_program_s_own_after_the_check(ctl):
    """The two cases of the closing read: a digital step that played the DAC page's level, and a limit under another unit."""
    ctl.patch_settings({"dac": {"device": "sim-slow-filter", "level": -30.0}})
    a, b = (RC.set_up(RC.check({"name": "I", "steps": [{"meas": "imd", "settings": {"dac": {"source": x}}}]})["steps"][0], ctl.settings, ctl._vp)[0] for x in ("Audio device", "audio device"))
    assert a == b and b["dac"]["level"] == ST.SCHEMA["dac"]["level"].default
    ctl.save_preset("noise", "SNR", {"grade": SNR})
    got = ctl.load_step_preset({"meas": "noise", "limit": -100.0, "settings": {"noise": {"grade": "level"}}}, "SNR")
    assert got["limitRemoved"] is True and got["step"]["limit"] is None
    saved = ctl.save_recipe({"name": "L", "steps": [{"meas": "noise", "limit": -100.0, "settings": {"noise": {"grade": "level", "fft": "8192"}}}]})
    assert saved["steps"][0]["settings"]["noise"] == {"grade": "Level", "fft": 8192} and RC.limit_unit("noise", saved["steps"][0]["settings"]) == "dBV"
    draft = ctl.check_recipe({"name": "L", "steps": [{"meas": "noise", "limit": -100.0, "settings": {"noise": {"grade": "level"}}}, {"meas": "nothing"}]})
    assert draft["problem"]["step"] == 1 and [e["key"] for e in draft["changes"]["fromDefaults"]] == ["limit"] and draft["changes"]["fromDefaults"][0]["unit"] == "dBV"


def test_every_setting_with_a_list_of_choices_is_read_in_any_spelling_and_kept_in_the_program_s():
    seen = 0
    for m in ST.MEASUREMENTS:
        if m == "imp":
            continue
        for g in dict.fromkeys((m, "path", "dac")):
            for k, f in ST.SCHEMA[g].items():
                if not (f.choices or f.type == "bool") or g == "dac" and k in RC.NOT_IN_STEPS["dac"] or g != m and m != "thd":
                    continue
                for c in f.choices or (True, False):
                    for v in ("true", "on", 1) if c is True else ("false", "off", 0) if c is False else dict.fromkeys((str(c), str(c).upper(), str(c).lower(), str(c).title())):
                        if f.choices and v.lower() != str(c).lower():
                            continue                       # (the micro sign has no capital)
                        got = RC.check({"name": "C", "steps": [{"meas": m, "settings": {g: {k: v}}}]}, idle=True)["steps"][0]["settings"][g][k]
                        assert got == c and type(got) is type(c), (g, k, v, got)
                        seen += 1
                got = RC.check({"name": "C", "steps": [{"meas": m, "settings": {g: {k: "neither"}}}]}, idle=True)
                assert got["steps"][0]["settings"][g][k] == "neither" and RC.problems(got), (g, k)       # (refused as before, in its words)
    assert seen > 1500


def test_a_stored_mains_frequency_in_words_is_the_project_s_number(ctl):
    ctl.patch_settings({"session": {"dut": "device", "device": "x"}, "noise": {"mains": 50}})
    rid = older_sequence.put(ctl, older([{"meas": "noise", "name": "Idle", "settings": {"noise": {"mains": "50"}}}]))
    job = ctl.wait_job(ctl.run_recipe(rid, show=False)["id"], timeout=120)
    assert job["state"] == "done", job.get("error")
    ctl.patch_settings({"noise": {"mains": 60}})
    assert "to 50 Hz for this step, but the project has 60 Hz" in code(ctl.run_recipe, rid, show=False).message


SWEEP = {"settings": {"mode": "Sweep", "drive": "Output volts", "stopAt": "1 %"}, "limit": -90.0}


def test_an_older_step_with_a_value_worked_out_when_it_runs_is_compared_as_the_check_works_it_out(ctl, monkeypatch):
    """The closing read's case: without its stop, 2 V to the preset's 1 V, the step was passed over in silence."""
    stop = next(c for c in ST.SCHEMA["imd"]["stopAt"].choices if str(c).startswith("1"))
    monkeypatch.setattr(ctl.store, "presets", lambda: {"imd": {"Sweep": {"settings": dict(SWEEP["settings"], stopAt=stop), "limit": -90.0}}})
    ctl.new_project("Older", {"dut": "device"})
    ctl.patch_settings({"limits": {"on": True, "imd": -70.0}})
    st = {"meas": "imd", "name": "IMD", "preset": "Sweep", "load": 8.0, "settings": {"imd": {"fromV": 2.0, "toV": {"rated": 0, "else": 4}}}}
    o = ctl.check_recipe(older([st]))["older"]
    assert [i["text"] for x in o["changes"] for i in x["items"]] == ["IMD limit: the project’s, −70 dB (Was: −90 dB)"]
    # the warning before a load that the step drives to its limit still sees the preset's sweep
    assert ctl._to_the_limits(RC.check(older([st]))["steps"], ctl.settings) == [True]
    # the level of the sequence, at the entry it starts on
    lv = {"level": {"label": "L", "side": "output", "default": "a", "choices": [{"id": "a", "label": "4 V", "short": "4 V", "volts": 4.0}]}}
    raw = older([dict(st, settings={"imd": {"fromV": 2.0, "toV": {"level": "V"}}})], levels=lv)
    assert [i["text"] for x in ctl.check_recipe(raw)["older"]["changes"] for i in x["items"]] == ["IMD limit: the project’s, −70 dB (Was: −90 dB)"]
    # no rating and nothing in its place: the rest is compared, and the step says that it was not compared whole
    o = ctl.check_recipe(older([dict(st, settings={"imd": {"toV": {"rated": 0}}})]))["older"]
    items = o["changes"][0]["items"]
    assert [i["key"] for i in items] == [None, "imd"] and items[0]["main"] == "Could not be compared"
    assert "needs the rated output" in items[0]["aside"] and items[1]["aside"] == "Was: −90 dB"
    o = ctl.check_recipe(older([dict(st, settings={"imd": {"fromV": 2.0, "toV": {"rated": 0}}})]))["older"]
    assert [i["key"] for i in o["changes"][0]["items"]] == [None, "imd"]
    # a step that is the same after saving is not listed, whatever it needs
    o = ctl.check_recipe(older([{"meas": "tvl", "settings": {"tvl": {"drive": "Output volts", "toV": {"rated": 0}}}}, {"meas": "imd", "preset": "Sweep", "limit": -80.0}]))["older"]
    assert o["changes"] == []


def test_saving_copying_and_importing_an_older_sequence_answers_with_what_it_changed(ctl, tmp_path):
    ctl.new_project("Older", {"dut": "device"})
    ctl.patch_settings({"limits": {"on": True, "thd": -70.0}})
    ctl.save_preset("thd", "Strict", {"freq": 2000.0}, limit=-90.0)
    raw = older([{"meas": "thd", "name": "Reading", "preset": "Strict"}])
    want = ctl.check_recipe(raw)["older"]["changes"]
    assert want[0]["items"][0]["text"] == "THD+N limit: the project’s, −70 dB (Was: −90 dB)"
    rid = older_sequence.put(ctl, raw)
    path = tmp_path / "a.json"
    path.write_text(json.dumps(dict(raw, name="Read in")), encoding="utf-8")
    for got in (ctl.save_recipe(dict(raw, name="New")), ctl.copy_recipe(rid), ctl.import_recipe(str(path)), ctl.save_recipe(raw, rid=rid)):
        assert got["older"] == {"changes": want, "missing": []}, got["name"]
        assert set(got) <= set(RECIPE_BODY)                # (the answer can be sent back as it is, as one of GET can)
        assert got["steps"][0]["settings"]["thd"] == {"freq": 2000.0} and "older" not in ctl.recipe(got["id"], raw=True)
    assert "older" not in ctl.save_recipe({"name": "Now", "steps": [NOISE]})


HELD = """const real = QA.post; let go = null; QA.post = (p, b) => (p.endsWith(HOLD) && !go ? new Promise((ok, no) => { go = () => { QA.post = real; return real(p, b).then(ok, no); }; }) : real(p, b));
"""


@need_browser
def test_a_preset_that_comes_after_the_step_was_changed_is_not_put_in(served):
    ctl, drive = served
    preset(ctl)
    ctl.save_preset("thd", "Other", {"avg": 8})
    got = drive("const HOLD = '/load-preset'; const c = await C.open({}), st = c.draft.steps[0], out = {}; await still(); " + HELD + """
      const p = C.loadPreset(0, 'Two k'); await until(() => go); C.write(0, 'thd', 'level', '-60'); await go(); await p; await still(); QA.renderNow();
      out.step = plain(st.settings); out.words = words('#creator .cr-main');
      go = null; QA.post = (a, b) => (a.endsWith(HOLD) && !go ? new Promise((ok, no) => { go = () => real(a, b).then(ok, no); }) : real(a, b));
      const first = C.loadPreset(0, 'Two k'); await until(() => go); await C.loadPreset(0, 'Other'); await go(); await first; await still(); QA.renderNow();
      out.second = plain(st.settings); out.said = words('#creator .cr-main');
      QA.post = real; C.write(0, 'thd', 'avg', '4'); C.stepAdd(); const q = C.loadPreset(0, 'Two k'); C.stepField(1, 'name', 'Another'); await q; out.third = plain(st.settings); return out;""")
    assert got["step"] == {"thd": {"level": -60}}
    assert "“Two k” was not loaded, because you changed the step in the meantime." in got["words"] and "Loaded “Two k”" not in got["words"]
    assert got["second"] == {"thd": {"avg": 8}} and "Loaded “Other”." in got["said"] and "not loaded" not in got["said"]       # (the one chosen last)
    assert got["third"] == {"thd": THD}                                                # (a change elsewhere in the sequence is none of this step)


@need_browser
def test_what_the_editor_writes_after_an_answer_is_never_over_a_newer_change(served, tmp_path):
    ctl, drive = served
    ctl.patch_settings({"limits": {"on": True, "thd": -70.0}})
    ctl.save_preset("thd", "Two k", THD, limit=-90.0)
    rid = ctl.save_recipe({"name": "Mine", "steps": [{"meas": "fr", "settings": {"fr": {"range": "Auto"}}}]})["id"]
    lv = {"level": {"label": "L", "side": "output", "default": "a", "choices": [{"id": "a", "label": "50 mV", "short": "50 mV", "volts": 0.05}]}}
    raw = older([{"meas": "thd", "name": "Reading", "preset": "Two k"}])
    got = drive("const out = {}, real = QA.post, get = QA.get; let go = null, HOLD = '/check';" + """
      const hold = () => { go = null; QA.post = (p, b) => (p.endsWith(HOLD) && !go ? new Promise((ok, no) => { go = () => { QA.post = real; return real(p, b).then(ok, no); }; }) : real(p, b)); };
      hold(); let c = C.openImport(%s, null, 'a.json'); await until(() => go); C.stepField(0, 'name', 'Changed'); await go(); await c.settling; await still(); QA.renderNow();
      out.settled = plain(C.body(c)).steps[0]; out.words = words('#creator'); out.orig = c.original.steps[0].name; out.dirty = C.dirty(c); C.close(true);
      c = await C.open({}); await still(); let back = null; QA.get = (p, q) => (p.endsWith('/%s') ? new Promise((ok, no) => { back = () => { QA.get = get; return get(p, q).then(ok, no); }; }) : get(p, q));
      const r = C.copyFrom('%s'); await until(() => back); C.field('name', 'Ours'); C.write(0, 'thd', 'level', '-60'); await back(); await r; out.copy = plain(C.body(c)); out.toast = document.body.innerText.includes('“Mine” was not copied, because you changed the sequence in the meantime.');
      C.close(true); c = C.openImport({ name: 'P', levels: %s, steps: [{ meas: 'thd', settings: { thd: { drive: 'Output volts', outV: { level: 'V' } } } }] }, null, 'b.json'); await still();
      C.write(0, 'thd', 'avg', '2'); hold(); const m = C.plain(0, 'thd', 'outV'); await until(() => go); C.write(0, 'thd', 'freq', '2k'); await go(); await m; out.plain = plain(c.draft.steps[0].settings.thd); return out;""" % (json.dumps(raw), rid, rid, json.dumps(lv)))
    assert got["settled"]["name"] == "Changed" and got["settled"]["settings"]["thd"] == THD and "preset" not in got["settled"]
    assert "no longer exists" not in got["words"] and "THD+N limit: the project’s, −70 dB" in got["words"] and got["orig"] == "Reading" and got["dirty"] is True
    assert got["copy"]["name"] == "Ours" and [st["meas"] for st in got["copy"]["steps"]] == ["thd"] and got["copy"]["steps"][0]["settings"] == {"thd": {"level": -60}} and got["toast"] is True
    assert got["plain"] == {"drive": "Output volts", "outV": 0.05, "avg": 2, "freq": 2000}


@need_browser
def test_a_limit_goes_whenever_what_it_is_checked_on_changes(served):
    """An 80 dB SNR limit was +80 dBV after Back to defaults, and after the metric was changed by hand."""
    ctl, drive = served
    got = drive("""const c = await C.open({}); C.stepField(0, 'meas', 'noise'); const st = () => c.draft.steps[0], out = {};
      const from = (grade, limit) => { st().settings = grade === 'Level' ? {} : { noise: { grade } }; st().limit = limit; c.said.delete(st()); C.changed(); };
      const at = async (n) => { await still(); QA.renderNow(); out[n] = [st().limit, words('#creator .cr-main').match(/The step’s limit was removed[^.]*\\. The step is now graded on [^.]*\\./g)]; };
      from('%s', 80); C.stepDefaults(0); await at('defaults'); from('%s', 80); C.write(0, 'noise', 'grade', 'Level'); await at('hand'); from('Level', -100); C.write(0, 'noise', 'grade', '%s'); await at('back');
      from('%s', 80); C.unset(0, 'noise', 'grade'); await at('x'); from('%s', 80); await still(); await C.resetAll(); await C.resetAll(); await at('all');
      from('%s', 80); C.write(0, 'noise', 'fft', '8192'); await at('other'); from('Level', -100); C.write(0, 'noise', 'fft', '8192'); C.stepDefaults(0); await at('same'); return out;""" % ((SNR,) * 6))
    level = ["The step’s limit was removed because it was an SNR in dB. The step is now graded on noise level, in dBV."]
    snr = ["The step’s limit was removed because it was a noise level in dBV. The step is now graded on SNR, in dB."]
    assert got == {"defaults": [None, level], "hand": [None, level], "back": [None, snr], "x": [None, level], "all": [None, level], "other": [80, None], "same": [-100, None]}


@need_browser
def test_reset_all_changes_only_what_the_list_shows(served):
    """A limit of the step's own is listed whatever its figure (one of -110, the noise level's default, was not); and an entry that isn't a value,
    beside a setting not on the list, was cleared."""
    ctl, drive = served
    raw = {"name": "R", "steps": [{"meas": "noise", "limit": -110.0, "settings": {"noise": {"grade": SNR}}}, {"meas": "noise", "limit": -110.0}]}
    assert ST.SCHEMA["limits"]["noise"].default == -110.0
    got = drive("""const c = C.openImport(%s, null, 'a.json'); await still(); const list = plain(c.check.changes.fromDefaults).map((e) => [e.step, e.text]);
      C.write(0, 'noise', 'snrRef', 'x'); C.write(1, 'noise', 'snrRef', 'y'); c.fieldErr['0:noise.grade'] = { text: 'z', typed: 'z' }; await still(); await C.resetAll(); await C.resetAll(); await still();
      return [list, plain(C.body(c)).steps.map((s) => s.limit), Object.keys(c.fieldErr).sort(), plain(c.check.changes.counts.fromDefaults)];""" % json.dumps(raw))
    assert got[0] == [[0, "Noise limit metric: SNR (Default: Noise level)"], [0, "Limit: −110 dB (Default: project limit)"], [1, "Limit: −110 dBV (Default: project limit)"]]
    assert got[1:] == [[None, None], ["0:noise.snrRef", "1:noise.snrRef"], 0]


@need_browser
def test_an_older_file_that_could_not_be_compared_is_opened_and_not_saved_unseen(served, tmp_path):
    ctl, drive = served
    ctl.save_preset("tvl", "Volts", {"drive": "Output volts"})
    (tmp_path / "a.json").write_text(json.dumps(older([{"meas": "tvl", "name": "Sweep", "preset": "Volts", "settings": {"tvl": {"toV": {"rated": 0}}}}])), encoding="utf-8")
    got = drive("""const r = await C.importFile('%s/a.json'), c = QA.S.ui.creator; if (c) { await c.settling; await still(); } return [r, c ? words('#creator .cr-older') : ''];""" % tmp_path)
    assert got[0] == {"asked": "older"} and not [r for r in ctl.state()["recipes"] if r["kind"] == "user"]
    assert "Step 1 · Stepped level sweep · Sweep Could not be compared (" in got[1] and "needs the rated output" in got[1]

# -- the words ----------------------------------------------------------------------------------------------------------------------------
def test_no_text_says_that_a_sequence_takes_settings_from_a_page():
    help_ = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    said = json.dumps({k: v for k, v in help_["topics"].items() if k.startswith("recipe")}, ensure_ascii=False) + json.dumps(help_["guides"]["recipes"], ensure_ascii=False)
    texts = {"help": said, "creator.js": (ROOT / "app" / "ui" / "js" / "creator.js").read_text(encoding="utf-8"),
             "README": (ROOT / "README.md").read_text(encoding="utf-8"),
             "built in": json.dumps([[r["about"], r["needs"]] for r in canned.load()], ensure_ascii=False)}
    for where, t in texts.items():
        for gone in ("Settings this step does not set", "Take the page’s settings", "tagged The page’s", "Start from a preset", "Leave as set on",
                     "leaves its level to the page", "as its page stands", "put a preset", "puts a preset"):
            assert gone not in t, (where, gone)
