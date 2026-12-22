"""A new project asks what it must know and takes nothing over unseen (0.55.0): Signal source follows the kind of device its
Test sequence is for; the window asks how the signal path is wired, with nothing chosen for the person; whatever described
the last project's device, or stood between it and the analyzer, starts at its default, for a script's project too; and
what stands before a first run (the hookup sheet, the DAC's hookup and check, a playback device chosen) is as it was.

Demo mode only: a simulated analyzer and simulated DACs; nothing is played to the computer's audio devices."""
import copy
import json
import re
from pathlib import Path

import pytest

import dac.native as N
from app import canned
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from conftest import run_native_dir
from test_window_js import app, window_js, window_js_async  # noqa: F401  (skips off macOS)

TERMS = (Path(__file__).resolve().parent.parent / "app" / "ui" / "terms.json").read_text(encoding="utf-8")
KINDS = [""] + [r["id"] for r in canned.load()]
DACS = [r["id"] for r in canned.load() if r.get("device") == "dac"]
CURVE = {"curve": {"name": "Probe", "points": [[20.0, -1.0], [20000.0, -3.0]]}}
# (as set_fr_calibration stores one)
CAL = {"runId": "r0001", "created": "2026-12-01T10:00:00Z", "rate": 48000, "f": [20.0, 1000.0, 20000.0],
       "L": {"gain": [0.0, 0.0, 0.0], "phase": [0.0, 0.0, 0.0]}}


@pytest.fixture(autouse=True)
def _native(monkeypatch):
    monkeypatch.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    yield c
    c.shutdown()


def _other(f):
    """A value of field `f` that is not its default."""
    if f.type == "enum" or f.choices:
        return next((c for c in f.choices if c != f.default and c != 384000), f.default)      # (one choice only: DSD transport, a capture at 192 kHz)
    if isinstance(f.default, bool):
        return not f.default
    if isinstance(f.default, (int, float)):
        return next(v for v in (f.default + 1, f.default - 1, f.hi, f.lo) if v is not None and v != f.default
                    and (f.lo is None or v >= f.lo) and (f.hi is None or v <= f.hi))
    return "typed for the last one"


def _last(c, source="Audio device", player="I play them"):
    """The last project: a device behind a pad and a divider, a DAC described, levels against its own references."""
    c.new_project("The last one", {"kind": "amp-solid", "dut": "device", "device": "Amplifier 7"})
    want = {g: {k: _other(ST.SCHEMA[g][k]) for k in ks} for g, ks in Controller.NEW_PROJECT_CLEAN.items()}
    want["dac"].update(source=source, player=player, device="the-last-dac", formats="44.1k/16")
    with c.lock:
        for g, kv in want.items():
            c.settings[g].update(kv)
        c.settings["frCorrection"] = copy.deepcopy(dict(CURVE, cal=CAL))
        c.settings["speaker"] = {"name": "Last loudspeaker", "points": [[20.0, 8.0, 0.0], [20000.0, 8.0, 0.0]]}
    c.patch_settings({"thd": {"freq": 997.0, "level": -12.0}, "path": {"chan": "Left"}, "noise": {"weight": "A"}})
    return want


def _source(c):
    d = c.settings["dac"]
    return d["source"], d["player"], d["device"]


# -- D1: Signal source by the kind of device --------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", KINDS, ids=lambda k: k or "manual")
def test_the_signal_source_follows_the_test_sequence(ctl, kind):
    """A DAC's sequence: test files, played by this computer, no playback device taken over. Any other, and Manual mode: the
    analyzer's outputs. Whatever the last project's source was."""
    _last(ctl, source="Analyzer outputs" if kind in DACS else "Test files")
    ctl.new_project("The next one", {"kind": kind} if kind else {}, path={"mode": "Unbalanced"})
    assert _source(ctl) == (("Test files" if kind in DACS else "Analyzer outputs"), "This computer", "")
    assert ctl.settings["tvf"]["source"] == "The analyzer"
    assert ctl.session.data["settings"]["dac"]["source"] == ctl.settings["dac"]["source"]        # saved in the project


def test_there_are_dac_sequences_and_a_sequence_of_ones_own_counts(ctl):
    assert len(DACS) == 4
    ctl.new_project("First")
    raw = copy.deepcopy(next(r for r in ctl.recipes() if r["id"] == "dac-quick"))
    own = ctl.save_recipe({"name": "My DAC", "device": "dac", "steps": [{"name": s["name"], "meas": s["meas"], "settings": s["settings"]}
                                                                         for s in raw["steps"][:1]]})
    ctl.new_project("Own", {"kind": own["id"]}, path={"mode": "Balanced"})
    assert _source(ctl) == ("Test files", "This computer", "") and ctl.settings["dac"]["output"] == "Balanced"


def test_a_change_of_test_sequence_later_leaves_the_source_alone(ctl):
    ctl.new_project("Amplifier", {"kind": "amp-solid"}, path={"mode": "Unbalanced"})
    ctl.patch_settings({"session": {"kind": DACS[0]}})
    assert ctl.settings["dac"]["source"] == "Analyzer outputs"
    ctl.new_project("DAC", {"kind": DACS[0]}, path={"mode": "Unbalanced"})
    ctl.patch_settings({"session": {"kind": "amp-solid"}})
    assert ctl.settings["dac"]["source"] == "Test files"


def test_a_template_wins(ctl):
    ctl.new_project("DAC by streamer", {"kind": DACS[0]})
    ctl.patch_settings({"dac": {"source": "Test files", "player": "I play them", "output": "Balanced", "fullScaleV": 4.0},
                        "path": {"mode": "Mixed", "out": "Unbalanced", "in": "Balanced", "extL": -20.0}})
    ctl.save_template("Streamer")
    ctl.new_project("Amplifier", {"kind": "amp-solid"}, path={"mode": "Unbalanced"})
    ctl.save_template("Amplifier")
    listed = {t["name"]: t for t in ctl.templates()}
    assert (listed["Streamer"]["path"], listed["Streamer"]["source"]) == ({"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"}, "Test files")
    assert listed["Amplifier"]["path"]["mode"] == "Unbalanced" and listed["Amplifier"]["source"] == "Analyzer outputs"
    ctl.new_project("From it", {"kind": "amp-solid"}, template="Streamer")
    assert _source(ctl) == ("Test files", "I play them", "")
    assert ST.wiring(ctl.settings["path"])["in"] == "balanced" and ctl.settings["dac"]["output"] == "Balanced"
    assert ctl.settings["path"]["extL"] == -20.0 and ctl.settings["dac"]["fullScaleV"] == 4.0
    ctl.new_project("A DAC from the amplifier's", {"kind": DACS[0]}, template="Amplifier")
    assert _source(ctl)[0] == "Analyzer outputs"
    # one that holds no whole wiring (a file by hand, an old one) says so, and the wiring sent stands
    for part in ({}, {"path": {"mode": "Mixed", "out": "Balanced"}}, {"path": {"mode": "Sideways"}}, {"path": None}, None):
        ctl.store.save_template("Part", {"format": "qa403-setup", "settings": part})
        assert next(t for t in ctl.templates() if t["name"] == "Part")["path"] is None
    ctl.store.save_template("Part", {"format": "qa403-setup", "settings": {"thd": {"level": -3.0}}})
    ctl.new_project("Part of it", template="Part", path={"mode": "Unbalanced"})
    assert ctl.settings["path"]["mode"] == "Unbalanced" and ctl.settings["thd"]["level"] == -3.0


# -- D3: nothing else taken over unseen ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("path", ({"mode": "Balanced"}, None), ids=("the window", "a script without path"))
def test_what_belonged_to_the_last_device_starts_at_its_default(ctl, path):
    was = _last(ctl)
    ctl.new_project("The next one", {"kind": "line-valve"}, path=path)
    d = ST.defaults()
    for g, kv in was.items():
        for k, v in kv.items():
            if (g, k) == ("dac", "output") and path is None:
                assert ctl.settings[g][k] == v                      # (the DAC's end of the wiring, taken over with the rest of it)
                continue
            assert (v != d[g][k] or _other(ST.SCHEMA[g][k]) == v) and ctl.settings[g][k] == d[g][k], (g, k)
    assert "frCorrection" not in ctl.settings and "speaker" not in ctl.settings
    assert not any(k in ctl.session.data["settings"] for k in ("frCorrection", "speaker"))
    s = ctl.settings
    assert (s["path"]["pad"], s["path"]["extL"], s["path"]["extR"], s["dac"]["fullScaleV"], s["dac"]["supply"]) == (0.0, 0.0, 0.0, 0.0, "")
    # how to measure is taken over, and the Generator level limit starts where it did
    assert (s["thd"]["freq"], s["thd"]["level"], s["path"]["chan"], s["noise"]["weight"]) == (997.0, -12.0, "Left", "A")
    assert s["session"]["ceiling"] == ST.CEILING_DBV and s["limits"]["on"] is False


def test_the_last_projects_own_settings_are_left_as_they_were(ctl):
    was = _last(ctl)
    path = str(ctl.session.path)
    ctl._save_settings()
    ctl.new_project("The next one", path={"mode": "Unbalanced"})
    ctl.open_project(path)
    assert ctl.settings["path"]["pad"] == was["path"]["pad"] and ctl.settings["frCorrection"]["curve"]["name"] == "Probe"
    assert ctl.settings["dac"]["fullScaleV"] == was["dac"]["fullScaleV"]


# -- D2: the wiring, by the API ------------------------------------------------------------------------------------------------

def test_a_scripts_project_with_a_wiring_and_without(app):  # noqa: F811
    c, ctl_, _ = app
    c.new_project("One", path={"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"})
    p = ctl_.settings["path"]
    assert (p["mode"], p["out"], p["in"]) == ("Mixed", "Unbalanced", "Balanced")
    c.new_project("Two")                                                     # left out: as the settings in force
    p = ctl_.settings["path"]
    assert (p["mode"], p["out"], p["in"]) == ("Mixed", "Unbalanced", "Balanced")
    c.new_project("Three", path={"mode": "unbalanced"})                       # (its spelling as PATCH /settings takes it)
    p = ctl_.settings["path"]
    assert (p["mode"], p["out"], p["in"]) == ("Unbalanced", "Balanced", "Balanced")       # Unbalanced only where it was said
    assert ST.defaults()["path"]["mode"] == "Balanced"


@pytest.mark.parametrize("path", ({}, [], "Balanced", {"mode": "Mixed"}, {"mode": "Mixed", "out": "Balanced"}, {"mode": "Mixed", "in": "Balanced"},
                                  {"mode": "XLR"}, {"mode": 1}, {"mode": "Mixed", "out": "Balanced", "in": "XLR"}, {"mode": "Balanced", "pad": 20.0}),
                         ids=lambda p: json.dumps(p))
def test_a_wiring_that_is_none_is_refused_and_nothing_is_made(ctl, path):
    ctl.new_project("Here", path={"mode": "Balanced"})
    was = copy.deepcopy(ctl.settings)
    with pytest.raises(ApiError) as e:
        ctl.new_project("There", {"kind": DACS[0]}, path=path)
    assert e.value.status == 400 and "path" in e.value.message
    assert ctl.session.name == "Here" and ctl.settings == was and len(ctl.projects()["projects"]) == 1


# -- what stands before a first run ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("path,out,inn", (({"mode": "Unbalanced"}, "unbalanced", "unbalanced"), ({"mode": "Balanced"}, "balanced", "balanced"),
                                          ({"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"}, "unbalanced", "balanced"),
                                          ({"mode": "Mixed", "out": "Balanced", "in": "Unbalanced"}, "balanced", "unbalanced")))
def test_the_hookup_is_still_confirmed_before_the_first_run(ctl, path, out, inn):
    """The sheet draws and states the wiring chosen on the form, a DAC's as an amplifier's, and nothing runs before it."""
    ctl.connect()
    ctl.new_project("Amplifier", {"kind": "amp-solid", "dut": "device"}, path=path)
    hk = ctl.hookup_info()
    assert not hk["confirmed"] and hk["key"].startswith(f"{out}|{inn}|") and hk["drawing"]
    with pytest.raises(ApiError) as e:
        ctl.run("thd")
    assert e.value.code == "hookup_not_confirmed"
    ctl.new_project("DAC", {"kind": DACS[0], "dut": "device"}, path=path)
    hk = ctl.hookup_info()
    assert hk["dac"] and not hk["confirmed"] and hk["drawing"]
    assert f"'s {out} outputs go to the analyzer's {inn} inputs: " in hk["checks"][0]
    with pytest.raises(ApiError) as e:
        ctl.run("thd")
    assert e.value.code == "dac_hookup_not_confirmed"
    ctl.confirm_hookup([True] * len(hk["checks"]), by="the test", key=hk["key"])
    with pytest.raises(ApiError) as e:
        ctl.run("thd")
    assert e.value.code == "dac_not_checked"


def test_with_no_playback_device_chosen_a_dac_run_is_refused_as_before(tmp_path):
    """On a real analyzer the next DAC may be another one: nothing plays until its playback device is chosen."""
    from test_dac_device_player import _sink
    hal, _ = _sink(tmp_path)
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "config"), demo=False, audio_layer=f"fake:{hal.state_file}")
    try:
        with c.lock:
            c.settings["dac"].update(source="Test files", player="This computer", device="the-last-dac")
            c.settings["analyzer"]["demo"] = False
        c.new_project("The next DAC", {"kind": DACS[0]}, path={"mode": "Unbalanced"})
        with c.lock:
            assert c._dac_device_missing(c.settings) == "Choose the playback device: under Signal source, choose the output the DAC is on."
        with pytest.raises(ApiError) as e:
            c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="Sam, at the bench")
        assert e.value.code == "dac_device_gone" and c.hookup is None
    finally:
        c.shutdown()


# -- the form ----------------------------------------------------------------------------------------------------------------------

FORM = """
  QA.setTerms(%s); var posts = []; QA.renderNow = function () {};
  QA.post = function (p, b) { posts.push([p, JSON.parse(JSON.stringify(b || {}))]); return Promise.resolve({ project: { name: b.name } }); };
  var act = function (a, d) { return QA.actions[a]({ dataset: d || {} }); };
  var look = function () {
    var h = QA.pages.welcome();
    return { html: h, text: QA.unesc(h.replace(/<option[\\s\\S]*?<\\/option>/g, ' ').replace(/<[^>]+>/g, ' ')).replace(/[\\s\\u00a0]+/g, ' '),
             on: (h.match(/data-act="new-wiring" data-key="[a-z]+" data-v="[A-Za-z]+" class="on"/g) || []).map(function (x) { return x.match(/key="([a-z]+)" data-v="([A-Za-z]+)"/).slice(1).join(':'); }),
             offered: (h.match(/data-act="new-wiring" data-key="[a-z]+" data-v="[A-Za-z]+"/g) || []).length,
             err: (h.match(/id="wWiredErr" role="alert">([^<]*)</) || [])[1] || null, name: /id="wNameErr"/.test(h),
             invalid: (h.match(/role="radiogroup"[^>]*aria-invalid="true" aria-describedby="wWiredErr"/g) || []).length };
  };
  QA.S.ui.wName = 'Next';
  var out = {};
  %s
  out.posts = posts; done(out);"""


def _form(app_, script, setup=None):
    c, ctl_, tmp = app_
    if setup:
        setup(ctl_)
    if ctl_.session is not None:
        ctl_.close_project()
    got = window_js_async(tmp, FORM % (TERMS, script), ctl_.state(), c.schema())
    assert "thrown" not in got, got
    return got


def test_the_form_opens_with_no_wiring_chosen_and_makes_nothing_without_one(app):  # noqa: F811
    got = _form(app, """
      out.open = look(); await act('project-new'); out.missing = look();
      QA.S.ui.wName = ''; await act('project-new'); out.both = look(); QA.S.ui.wName = 'Next';
      act('new-wiring', { key: 'mode', v: 'Unbalanced' }); out.chosen = look(); await act('project-new'); out.made = look();""",
                setup=lambda k: (k.new_project("Was unbalanced", path={"mode": "Unbalanced"})))
    o = got["open"]
    assert o["on"] == [] and o["offered"] == 3 and o["err"] is None and not o["invalid"]
    assert "Signal path configuration" in o["text"] and "How the analyzer’s outputs and inputs are wired." in o["text"]
    assert "Unbalanced (RCA) Balanced (XLR) Mixed" in o["text"] and "Signal source: Generator." in o["text"]
    assert "External attenuation, Probe / preamp gain and the DAC settings start at their defaults." in o["text"]
    assert got["missing"]["err"] == "Choose a signal path configuration first." and got["missing"]["invalid"] == 1
    assert got["both"]["name"] and got["both"]["err"]                                    # each said beside its own field
    assert got["chosen"]["on"] == ["mode:Unbalanced"] and got["chosen"]["err"] is None
    assert got["posts"] == [["/api/v1/projects", {"name": "Next", "path": {"mode": "Unbalanced"}}]]
    assert got["made"]["on"] == [] and got["made"]["err"] is None                       # the next one is asked again


def test_mixed_asks_for_each_end(app):  # noqa: F811
    got = _form(app, """
      await act('project-new'); act('new-wiring', { key: 'mode', v: 'Mixed' }); out.mixed = look();
      await act('project-new'); out.none = look();
      act('new-wiring', { key: 'in', v: 'Balanced' }); await act('project-new'); out.half = look();
      act('new-wiring', { key: 'out', v: 'Unbalanced' }); out.whole = look();
      act('new-wiring', { key: 'mode', v: 'Balanced' }); out.other = look();
      act('new-wiring', { key: 'mode', v: 'Mixed' }); out.again = look();
      act('new-wiring', { key: 'in', v: 'Balanced' }); act('new-wiring', { key: 'out', v: 'Unbalanced' }); await act('project-new');""")
    assert got["mixed"]["on"] == ["mode:Mixed"] and got["mixed"]["offered"] == 7 and got["mixed"]["err"] is None
    assert "Generator output configuration" in got["mixed"]["text"] and "Analyzer input configuration" in got["mixed"]["text"]
    assert got["none"]["err"] == got["half"]["err"] == "Choose Unbalanced or Balanced for each end first."
    assert (got["none"]["invalid"], got["half"]["invalid"]) == (2, 1)
    assert got["whole"]["on"] == ["mode:Mixed", "out:Unbalanced", "in:Balanced"] and got["whole"]["err"] is None
    assert got["other"]["on"] == ["mode:Balanced"] and got["again"]["on"] == ["mode:Mixed"]     # the ends are asked again
    assert got["posts"] == [["/api/v1/projects", {"name": "Next", "path": {"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"}}]]


def test_a_dacs_form_asks_about_its_own_outputs_and_says_the_source(app):  # noqa: F811
    got = _form(app, """
      act('new-wiring', { key: 'mode', v: 'Unbalanced' });                     // answered for an analogue device
      QA.S.ui.wKind = '%s'; out.dac = look(); await act('project-new');
      act('new-wiring', { key: 'mode', v: 'Mixed' }); out.mixed = look();
      act('new-wiring', { key: 'out', v: 'Unbalanced' }); act('new-wiring', { key: 'in', v: 'Balanced' }); await act('project-new');""" % DACS[0])
    d = got["dac"]
    assert d["on"] == [] and "How the DAC’s outputs are connected to the analyzer’s inputs." in d["text"]      # another question: asked again
    assert "Signal source: File playback. Playback mode: Automatic. Playback device: not chosen." in d["text"]
    assert "DUT output configuration" in got["mixed"]["text"] and "Generator output configuration" not in got["mixed"]["text"]
    assert len(got["posts"]) == 1 and got["posts"][0][1]["path"] == {"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"}
    assert got["posts"][0][1]["fields"]["kind"] == DACS[0]


def test_with_a_template_its_wiring_is_shown_and_not_asked(app):  # noqa: F811
    def setup(k):
        k.new_project("DAC", {"kind": DACS[0]}, path={"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"})
        k.save_template("Mine")
        k.store.save_template("Part", {"format": "qa403-setup", "settings": {"thd": {"level": -3.0}}})
        k.new_project("Amplifier", path={"mode": "Mixed", "out": "Balanced", "in": "Unbalanced"})
        k.save_template("Amplifier")
        k.patch_settings({"path": {"mode": "Balanced"}})
        k.save_template("Balanced amplifier")
    got = _form(app, """
      QA.S.ui.wTemplate = 'Mine'; out.tpl = look(); await act('project-new');
      QA.S.ui.wName = 'Next'; QA.S.ui.wTemplate = 'Part'; out.part = look(); await act('project-new'); out.asked = look();
      QA.S.ui.wTemplate = 'Amplifier'; out.amp = look().text; QA.S.ui.wTemplate = 'Balanced amplifier'; out.bal = look().text;""", setup)
    assert "Mixed, from the template Generator output configuration: Balanced Analyzer input configuration: Unbalanced" in got["amp"]
    assert "Balanced, from the template" in got["bal"] and "Analyzer input configuration" not in got["bal"]
    t = got["tpl"]
    assert t["offered"] == 0 and "Mixed, from the template" in t["text"]
    assert "DUT output configuration: Unbalanced Analyzer input configuration: Balanced" in t["text"]
    assert "Signal source: File playback, from the template." in t["text"] and "The project starts with the template’s settings." in t["text"]
    assert got["posts"] == [["/api/v1/projects", {"name": "Next", "template": "Mine"}]]
    assert got["part"]["offered"] == 3 and got["asked"]["err"]                         # a template that holds no wiring: asked


def test_the_documents_say_it(app):  # noqa: F811
    root = Path(__file__).resolve().parent.parent
    api = " ".join((root / "docs" / "api.md").read_text(encoding="utf-8").split())
    at = api.index("- `POST /api/v1/projects` `{name, fields?, path?,")
    said = api[at:api.index("- `POST /api/v1/projects/open`", at)]
    for w in ("Since 0.55.0", "`path`", "`dac.source`", "`path.pad`", "`path.extL`", "`zout.openOk`", "`frCorrection`", "starts with the wiring in force"):
        assert w in said, w
    for g, ks in Controller.NEW_PROJECT_CLEAN.items():
        if g != "dac":
            assert all(re.search(rf"`{g}\.{k}`", said) for k in ks), g
    hlp = json.loads((root / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
    text = json.dumps(hlp["project"], ensure_ascii=False)
    assert "Signal path configuration" in text and "External attenuation" in text and "Signal source" in text
