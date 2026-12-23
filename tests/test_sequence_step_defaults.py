"""A sequence step runs with the app's defaults for its measurement and its own settings, and with nothing from the
measurement's page (0.57.0; the owner, 22 December 2026: "Settings from other pages elsewhere should have no bearing on
creating a sequence"). A preset puts its values in a step, and no file, answer or change summary names it."""
import copy
import json
import shutil
import sys
from pathlib import Path

import pytest

from app import canned
from app import recipes as RC
from app import settings as ST
from app.controller import ApiError

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(FIX))
import make_sequence_steps as MS  # noqa: E402

THD = {"freq": 2000.0, "level": -20.0, "avg": 4, "fft": 32768}


@pytest.fixture
def ctl(tmp_path):
    c = MS.demo(tmp_path)
    c.patch_settings({"analyzer": {"settle": 0.1}})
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
    was = json.loads((FIX / "sequence_steps_0550.json").read_text(encoding="utf-8"))
    now = json.loads(json.dumps(MS.every_built_in(shared), ensure_ascii=False))
    assert set(was) == set(now) and {k.split(",")[0] for k in was} == set(canned.ids()) and sum(len(v) for v in was.values()) > 200
    for k in was:
        assert was[k] == now[k], k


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
    assert RC.PROJECT_OWN == {"gen": ("file",), "dac": ("source", "device", "player", "format", "rate", "bits", "inputBits", "dsdRate",
                                                        "transport", "dsdFile", "formats", "capture")}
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
    with pytest.raises(RC.RecipeError, match="base is"):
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
        ST.SCHEMA["thd"]["freq"].label + ": was 2000 Hz, now 1000 Hz (the app’s default)"]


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
    assert not set(got) & set(RC.DAC_NOT_IN_STEPS) and got["seed"] == 9 and got["rate"] == 48000 and "view" not in got and "bits" not in got and "gone" not in got
    assert RC.preset_values("gen", {"settings": {"signal": "Sine", "file": "/x.wav"}}) == {}
    assert RC.preset_values("gen", {"settings": {"signal": "File", "file": "/x.wav"}}) == {"signal": "File", "file": "/x.wav"}
    # (a multitone from before Multitone spacing: Tones per octave, the app's default now)
    assert RC.preset_values("imd", {"settings": {"std": "Multitone"}}) == {"std": "Multitone"} and ST.SCHEMA["imd"]["mtSpacing"].default == "Tones per octave"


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


TEXT = """var words = function () { return QA.unesc(QA.creator.view().replace(/<!--[\\s\\S]*?-->/g, ' ').replace(/<[^>]+>/g, ' ')).replace(/\\s+/g, ' '); };
"""


@needs_js
def test_the_editor_opens_a_step_at_the_defaults_and_marks_what_was_changed(ctl, tmp_path):
    ctl.patch_settings({"thd": dict(THD, view=ST.SCHEMA["thd"]["view"].default), "session": {"dut": "device"}})
    got = js(ctl, tmp_path, TEXT + """
      QA.creator.open({}); var cr = QA.S.ui.creator, out = {};
      out.step = QA.creator.body(cr).steps[0]; out.S = QA.creator.ctx(cr, 0).S.thd; out.first = words(); out.html = QA.creator.view();
      QA.creator.write(0, 'thd', 'freq', '3k'); QA.creator.write(0, 'thd', 'avg', '2');
      var t = QA.creator.ctx(cr, 0).tag('thd', 'freq'); out.tag = [t.text, t.title, t.unset]; out.none = QA.creator.ctx(cr, 0).tag('thd', 'fft');
      out.own = JSON.parse(JSON.stringify(cr.draft.steps[0].settings));
      QA.creator.unset(0, 'thd', 'freq'); out.after = JSON.parse(JSON.stringify(cr.draft.steps[0].settings));
      QA.creator.write(0, 'thd', 'avg', String(QA.S.schema.groups.thd.avg.default)); out.last = cr.draft.steps[0].settings; return out;""")
    assert not set(got["step"]) & {"base", "preset"} and got["step"]["settings"] == {}
    D = ST.SCHEMA["thd"]
    assert all(got["S"][k] == D[k].default for k in THD)
    assert got["tag"] == ["Not the default", "The app’s default is 1000", "Reset it to the app’s default"] and got["none"] is None
    assert got["own"] == {"thd": {"freq": 3000, "avg": 2}} and got["after"] == {"thd": {"avg": 2}} and got["last"] == {}
    assert "The step runs with the settings shown here. Each one is the app’s default until you change it." in got["first"]
    for gone in ("Settings this step does not set", "Take the page", "The page’s", "Start from a preset", "Set here", "as set on"):
        assert gone not in got["first"] and gone not in got["html"], gone


@needs_js
def test_every_measurement_s_presets_are_listed_in_its_own_steps_alone(ctl, tmp_path):
    preset(ctl)
    ctl.save_preset("fr", "Only the response's")
    got = js(ctl, tmp_path, TEXT + """
      QA.creator.open({}); var cr = QA.S.ui.creator, out = {};
      QA.MEAS.filter(function (m) { return m !== 'imp'; }).forEach(function (m) { cr.draft.steps[0].meas = m; cr.draft.steps[0].settings = {}; var h = QA.creator.view();
        var s = (h.match(/<label[^>]*><span>[^<]*<\\/span><select data-cs="preset"[\\s\\S]*?<\\/label>/) || [''])[0];
        out[m] = { label: QA.unesc((s.match(/<span>([^<]*)</) || [])[1] || ''), options: (s.match(/<option[^>]*>[^<]*/g) || []).map(function (x) { return QA.unesc(x.replace(/<[^>]*>/, '')); }),
          off: /<select[^>]* disabled/.test(s), text: QA.unesc(s.replace(/<select[\\s\\S]*?<\\/select>/, ' ').replace(/<[^>]+>/g, ' ')).replace(/\\s+/g, ' ').trim(), title: QA.titles[m] }; });
      return out;""")
    assert got["thd"]["label"] == "Load Level & distortion presets" and got["fr"]["label"] == "Load Frequency response presets" and got["noise"]["label"] == "Load Noise & hum presets"
    assert got["thd"]["options"] == ["Choose a preset", "Two k"] and got["fr"]["options"] == ["Choose a preset", "Only the response's"]
    for m, x in got.items():
        assert x["label"] == f"Load {x['title']} presets"
        if m not in ("thd", "fr"):
            assert x["off"] and x["options"] == ["No presets saved"] and x["text"].endswith(f"You can save presets in the Presets panel of the {x['title']} page."), m


@needs_js
def test_choosing_a_preset_puts_its_values_in_the_step_as_the_program_does(ctl, tmp_path):
    preset(ctl)
    ctl.save_preset("dac", "44.1", {"rate": 44100, "seed": 9})
    ctl.save_preset("imd", "Multi", {"std": "Multitone"} if "Multitone" in ST.SCHEMA["imd"]["std"].choices else {})
    got = js(ctl, tmp_path, TEXT + """
      QA.creator.open({}); var cr = QA.S.ui.creator, st = cr.draft.steps[0], out = {};
      st.settings = { thd: { freq: 50, win: 'x', outV: { level: 'V' } }, path: { chan: 'L' } }; st.limit = -30;
      QA.creator.stepField(0, 'preset', 'Two k'); out.step = QA.creator.body(cr).steps[0]; out.words = words(); out.S = QA.creator.ctx(cr, 0).S.thd.freq;
      out.chosen = (QA.creator.view().match(/<select data-cs="preset"[\\s\\S]*?<\\/select>/)[0].match(/<option[^>]* selected[^>]*>([^<]*)/) || [])[1];
      QA.creator.write(0, 'thd', 'freq', '100'); out.edited = cr.draft.steps[0].settings.thd.freq;
      ['dac', 'imd'].forEach(function (m, i) { cr.draft.steps.push({ meas: m, name: '', settings: {} }); QA.creator.stepField(i + 1, 'preset', m === 'dac' ? '44.1' : 'Multi'); out[m] = cr.draft.steps[i + 1].settings[m] || {}; });
      return out;""")
    assert not set(got["step"]) & {"base", "preset"} and got["step"]["settings"] == {"thd": THD, "path": {"chan": "L"}} and got["step"]["limit"] == -30
    assert got["S"] == 2000 and got["edited"] == 100 and got["chosen"] == "Choose a preset"
    assert "Loaded “Two k”. The step’s limit did not change." in got["words"]
    kept = ctl.store.presets()
    assert got["dac"] == RC.preset_values("dac", kept["dac"]["44.1"]) and got["imd"] == RC.preset_values("imd", kept["imd"]["Multi"])


@needs_js
def test_an_older_file_opened_in_the_editor_has_the_preset_s_values_and_says_so(ctl, tmp_path):
    preset(ctl)
    old = {"name": "Older", "steps": [{"name": "A", "meas": "thd", "preset": "Two k", "base": "page", "settings": {"thd": {"avg": 1}}},
                                      {"name": "B", "meas": "fr", "preset": "Gone", "settings": {"fr": {"range": "Auto"}}}]}
    got = js(ctl, tmp_path, TEXT + "var cr = QA.creator.openImport(" + json.dumps(old) + """, null, 'a.json'), out = {};
      out.steps = QA.creator.body(cr).steps; out.a = words(); cr.open = 1; out.b = words(); out.dirty = QA.creator.dirty(cr); return out;""")
    assert all(not set(st) & {"base", "preset"} for st in got["steps"])
    assert got["steps"][0]["settings"] == {"thd": dict(THD, avg=1)} and got["steps"][1]["settings"] == {"fr": {"range": "Auto"}} and got["dirty"] is False
    assert "This step used the preset “Two k”. Its settings are now in the step." in got["a"]
    assert "This step used the preset “Gone”, which no longer exists. The step has only its own settings." in got["b"]


@needs_js
def test_the_editor_and_the_program_leave_the_same_settings_to_the_project(ctl, tmp_path):
    ctl.patch_settings({"dac": {"rate": 96000, "seed": 9}})
    got = js(ctl, tmp_path, """QA.creator.open({}); var cr = QA.S.ui.creator; cr.draft.steps[0].meas = 'dac';
      var x = QA.creator.ctx(cr, 0), t = x.tag('dac', 'rate'); QA.creator.write(0, 'dac', 'rate', '48000');
      return { own: QA.creator.PROJECT_OWN, rate: x.S.dac.rate, seed: x.S.dac.seed, tag: t.text, set: cr.draft.steps[0].settings, after: QA.creator.ctx(cr, 0).tag('dac', 'rate').text };""")
    assert {k: set(v) for k, v in got["own"].items()} == {k: set(v) for k, v in RC.PROJECT_OWN.items()}
    assert (got["rate"], got["seed"], got["tag"]) == (96000, 1, "The project’s")
    assert got["set"] == {"dac": {"rate": 48000}} and got["after"] == "Set in this step"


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
