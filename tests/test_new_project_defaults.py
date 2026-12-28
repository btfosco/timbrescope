"""A new project starts at the default settings, and a project opened again has the settings it was left with (the owner,
23 December 2026). Nothing of the settings in force goes into a new project: only what making it states (its name and
fields, the Test sequence, the wiring, and what follows from the sequence's kind), and a template's settings over that.

Demo mode only: a simulated analyzer and simulated DACs; nothing is played to the computer's audio devices."""
import copy
import json
import random
import shutil
from pathlib import Path

import pytest

import dac.native as N
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from conftest import run_native_dir
from test_new_project_asks import CAL, CURVE, DACS, KINDS, _other
from test_window_js import app  # noqa: F401  (skips off macOS)

EXTRAS = ("userWeighting", "frCorrection", "moreLimits", "speaker")
# what a schema key takes where any text would not do
TYPED = {("tvf", "list"): "30, 300, 3k", ("tvl", "list"): "-50, -25, -5", ("tvf", "nest"): "-20, -10", ("tvl", "nest"): "100, 10k",
         ("dac", "formats"): "44.1k/16", ("fr", "marks"): "50, 500, 5k", ("impulse", "levels"): "-50, -70",
         ("session", "kind"): "amp-solid", ("dac", "device"): "the-last-dac",
         ("trend", "what"): "Mains voltage", ("dac", "inputBits"): 16}


@pytest.fixture(autouse=True)
def _native(monkeypatch):
    monkeypatch.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    N.reset()


def _ctl(tmp_path, **kw):
    return Controller(Store(tmp_path / "data", config_dir=tmp_path / "config"), demo=True, fake_realtime=False, **kw)


@pytest.fixture
def ctl(tmp_path):
    c = _ctl(tmp_path)
    yield c
    c.shutdown()


def _all_moved():
    """Settings with every one that can be moved away from its default, and still fitting each other."""
    s = ST.defaults()
    for g, fields in ST.SCHEMA.items():
        for k, f in fields.items():
            if (g, k) not in (("analyzer", "demo"), ("analyzer", "capture384"), ("session", "name")):
                s[g][k] = TYPED.get((g, k), _other(f))
    s["noise"]["weight"] = "A"                         # (beside a detector other than RMS, CCIR-RMS is refused)
    return ST.settled(s, set())


def _change_every_page(c):
    """The open project with every page changed, by hand and by what is saved beside the settings."""
    want = _all_moved()
    d = ST.defaults()
    c.patch_settings({g: {k: v for k, v in kv.items() if (g, k) not in (("analyzer", "demo"), ("session", "name"), ("noise", "grade"))}
                      for g, kv in want.items()})
    c.patch_settings({"noise": {"grade": want["noise"]["grade"]}})
    c.set_user_weighting("Mine", [[20.0, -10.0], [20000.0, 0.0]])
    c.set_fr_curve("Probe", CURVE["curve"]["points"])
    with c.lock:
        c.settings["frCorrection"]["cal"] = copy.deepcopy(CAL)
        c._save_settings()
    c.set_speaker([[20.0, 8.0, 0.0], [200.0, 9.0, 0.0], [20000.0, 8.0, 0.0]], "Last loudspeaker")
    c.set_limit_curve("fr", {"name": "Band", "points": [[20.0, -1.0, 1.0], [20000.0, -1.0, 1.0]]})
    away = {(g, k) for g, kv in c.settings.items() if g in d for k, v in kv.items() if v != d[g][k]}
    # (left at their defaults: those with one choice only, those that another one moved holds, demo mode)
    assert len(away) > 440 and all(k in c.settings for k in EXTRAS) and {g for g, _ in away} == set(d)
    assert {("noise", "detector"), ("noise", "weight"), ("noise", "grade"), ("zout", "openOk"), ("path", "pad")} <= away


def _whole(c):
    """Everything a project has of its settings: what is in force, what its file holds, what its noise limit was set as."""
    with c.lock:
        c._noise_limit_as()
        return copy.deepcopy({"settings": c.settings, "noiseLimitAs": c.session.data["noiseLimitAs"]})


def _file(c):
    return json.loads((Path(c.session.path) / "project.json").read_text(encoding="utf-8"))


def _differs(s):
    """What of settings `s` is not at its default, {"group.key": value}, and what is saved beside them; every setting there."""
    d = ST.defaults()
    assert {g: set(kv) for g, kv in s.items() if g in d} == {g: set(kv) for g, kv in d.items()}
    out = {f"{g}.{k}": v for g, kv in s.items() if g in d for k, v in kv.items() if v != d[g][k]}
    return dict(out, **{g: s[g] for g in s if g not in d})


# what the making of a project states over the defaults, written out: Manual mode, a valve line stage and a DAC
MADE = {
    ("", "Balanced"): {},
    ("", "Unbalanced"): {"path": {"mode": "Unbalanced"}},
    ("line-valve", "Unbalanced"): {"path": {"mode": "Unbalanced"}, "session": {"kind": "line-valve", "ratedUnit": "V"},
                                   "limits": {"on": False, "thd": -46.0, "fr": 0.5, "noise": -110.0, "tvf": -40.0, "tvl": -85.0, "wave": 10.0,
                                              "imd": -50.0, "xtalk": -50.0, "pop": 1.0, "wf": 0.1}},
    ("dac-aes17", "Balanced"): {"session": {"kind": "dac-aes17", "ratedUnit": "V"}, "dac": {"source": "Test files", "output": "Balanced"}},
    ("dac-aes17", "Unbalanced"): {"session": {"kind": "dac-aes17", "ratedUnit": "V"}, "path": {"mode": "Unbalanced"}, "dac": {"source": "Test files"}},
}


def _made(kind, mode, name, demo=True):
    """The whole settings of such a project, every key of them."""
    s = ST.defaults()
    for g, kv in dict(MADE[kind, mode], analyzer={"demo": demo}).items():
        assert set(kv) <= set(s[g]), g
        s[g].update(kv)
    s["session"]["name"] = name
    return s


@pytest.mark.parametrize("closed", (False, True), ids=("one open", "none open"))
@pytest.mark.parametrize("kind,mode", MADE, ids=lambda x: x or "manual")
def test_every_setting_of_a_new_project_is_as_written_out(ctl, kind, mode, closed):
    """Whole dictionaries: a key more, one less or one at another value is found, whatever works the limits out."""
    ctl.new_project("The last one", {"kind": "amp-solid", "dut": "device"}, path={"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"})
    _change_every_page(ctl)
    if closed:
        ctl.close_project()
    ctl.new_project("The next one", {"kind": kind} if kind else {}, path={"mode": mode})
    want = _made(kind, mode, "The next one")
    assert ctl.settings == want
    got = _file(ctl)
    assert got["settings"] == json.loads(json.dumps(want))
    # beside its settings: nothing but what its noise limit was set as, and a project's own empty lists
    assert {k: v for k, v in got.items() if k not in ("settings", "created", "createdUtc", "version", "log", "logCount")} == {
        "runs": [], "runCount": 0, "noiseLimitAs": {"limit": -110.0, "level": True}}
    assert [e["text"] for e in got["log"]] == ["Project created"]


# the limits a sequence of each kind gives (Noise & hum judged by the level), from the sequence itself
def _limits_of(c, kind):
    d = ST.defaults()
    v = c.limit_defaults(dict(d, session=dict(d["session"], kind=kind)))["values"]
    return {f"limits.{k}": x for k, x in v.items() if x != d["limits"][k]}


def _expected(c, name, kind, path=None):
    """Every setting of a new project that is not at its default, and why it isn't."""
    out = {"session.name": name}                                                # named by the person
    if c.settings["analyzer"]["demo"]:
        out["analyzer.demo"] = True                                             # which analyzer the app is on: the app's, not the project's
    if kind:
        out["session.kind"] = kind                                              # the Test sequence chosen
        unit = Controller._unit_for_kind({"kind": kind, "ratedUnit": "W", "rated": 0.0}, None, {"kind": kind})
        if unit and unit != "W":
            out["session.ratedUnit"] = unit                                     # its rating's unit
        out.update(_limits_of(c, kind))                                         # its limits
    if kind in DACS:
        out["dac.source"] = "Test files"                                        # its signal source
    if path:                                                                    # the wiring asked for
        out.update({f"path.{k}": v for k, v in path.items() if v != "Balanced"})
        end = path.get("out", path["mode"])
        if kind in DACS and end != "Unbalanced":
            out["dac.output"] = end                                             # and the DAC's own output, its first end
    return out


# -- 1. a new project starts at the defaults ---------------------------------------------------------------------------------

@pytest.mark.parametrize("path", ({"mode": "Unbalanced"}, {"mode": "Mixed", "out": "Balanced", "in": "Unbalanced"}, None),
                         ids=("unbalanced", "mixed", "no path"))
@pytest.mark.parametrize("kind", KINDS, ids=lambda k: k or "manual")
def test_a_second_project_has_the_defaults_but_for_what_its_making_states(ctl, kind, path):
    ctl.new_project("The last one", {"kind": "amp-solid", "dut": "device"}, path={"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"})
    _change_every_page(ctl)
    ctl.new_project("The next one", {"kind": kind} if kind else {}, path=path)
    assert _differs(ctl.settings) == _expected(ctl, "The next one", kind, path)
    assert _differs(_file(ctl)["settings"]) == _expected(ctl, "The next one", kind, path)       # and so its file
    assert ctl.session.data["noiseLimitAs"] == {"limit": ctl.settings["limits"]["noise"], "level": True}


def test_it_is_the_very_first_projects_whatever_was_open_before(tmp_path):
    """The same project made as the first of a new folder, after another with every page changed, and with that one closed."""
    path, got = {"mode": "Unbalanced"}, []
    for i, before in enumerate((None, "open", "closed")):
        c = _ctl(tmp_path / str(i))
        try:
            if before:
                c.new_project("Before", {"kind": DACS[0]}, path={"mode": "Balanced"})
                _change_every_page(c)
                if before == "closed":
                    c.close_project()
            c.new_project("Same", {"kind": "line-valve", "device": "Line stage", "load": 600.0}, path=path)
            got.append(_whole(c))
        finally:
            c.shutdown()
    assert got[0] == got[1] == got[2]
    assert got[0]["settings"]["session"]["device"] == "Line stage" and got[0]["settings"]["session"]["load"] == 600.0


@pytest.mark.parametrize("body,kind", (({}, ""), ({"path": {"mode": "Unbalanced"}}, ""),
                                       ({"fields": {"kind": DACS[0]}}, DACS[0]), ({"fields": {"kind": DACS[0]}, "path": {"mode": "Balanced"}}, DACS[0])),
                         ids=("no path", "path", "DAC, no path", "DAC, path"))
def test_the_same_over_the_api(app, body, kind):  # noqa: F811
    c, ctl_, _ = app
    c.new_project("The last one", path={"mode": "Unbalanced"}, kind="amp-solid")
    _change_every_page(ctl_)
    c.request("POST", "/api/v1/projects", dict(body, name="By a script"))
    st = c.state()
    if (kind, (body.get("path") or {"mode": None})["mode"]) in MADE:
        assert {g: st["settings"][g] for g in ST.defaults()} == json.loads(json.dumps(_made(kind, body["path"]["mode"], "By a script")))
    assert _differs(st["settings"]) == _expected(ctl_, "By a script", kind, body.get("path"))
    assert c.request("GET", "/api/v1/speaker") == {"speaker": None} and c.request("GET", "/api/v1/fr/correction") == {"cal": None, "curve": None}
    assert st["hookup"]["confirmed"] is False                                    # confirmed afresh, as before


def test_a_templates_settings_go_over_the_defaults(app):  # noqa: F811
    """Over the defaults, not over the last project's: what the template does not hold is at its default."""
    c, ctl_, _ = app
    c.new_project("The last one", path={"mode": "Unbalanced"}, kind="amp-solid")
    _change_every_page(ctl_)
    ctl_.store.save_template("Mine", {"format": "qa403-setup", "settings": {
        "thd": {"level": -12.0, "freq": 997.0}, "path": {"mode": "Unbalanced"}, "limits": {"on": True, "noise": 80.0},
        "noise": {"grade": "S/N against the reference"}}, "userWeighting": {"name": "Its own", "points": [[20.0, -3.0], [20000.0, 0.0]]}})
    got = c.request("POST", "/api/v1/projects", {"name": "From it", "template": "Mine"})
    assert got["ignored"] == []
    assert _differs(ctl_.settings) == {
        "session.name": "From it", "analyzer.demo": True, "path.mode": "Unbalanced", "thd.level": -12.0, "thd.freq": 997.0,
        "limits.on": True, "limits.noise": 80.0, "noise.grade": "S/N against the reference",
        "userWeighting": {"name": "Its own", "points": [[20.0, -3.0], [20000.0, 0.0]]}}
    assert ctl_.session.data["noiseLimitAs"] == {"limit": 80.0, "level": False}


def test_the_limits_and_the_generator_level_limit_of_a_new_project(ctl):
    """Of the same Test sequence as the last project too: its sequence's own, off; and what the noise limit was set as."""
    ctl.new_project("Valve", {"dut": "device", "kind": "line-valve", "ceiling": 12.0}, path={"mode": "Balanced"})
    ctl.patch_settings({"noise": {"grade": "S/N against the reference"}})
    ctl.patch_settings({"limits": {"on": True, "thd": -60.0, "noise": 75.0}})
    assert ctl.session.data["noiseLimitAs"] == {"limit": 75.0, "level": False}
    ctl.new_project("Valve 2", {"dut": "device", "kind": "line-valve"}, path={"mode": "Balanced"})
    s = ctl.settings
    assert s["limits"] == dict(ST.defaults()["limits"], thd=-46.0, fr=0.5, tvf=-40.0, xtalk=-50.0) and s["limits"]["on"] is False
    assert s["noise"]["grade"] == "Level" and ctl.session.data["noiseLimitAs"] == {"limit": -110.0, "level": True}
    assert not any(ctl.limit_defaults()["differs"].values()) and s["session"]["ceiling"] == ST.CEILING_DBV


def test_the_analyzer_connected_follows_the_new_project_to_the_default_rate(ctl):
    ctl.new_project("Fast", path={"mode": "Balanced"})
    ctl.connect()
    ctl.patch_settings({"analyzer": {"rate": 192000, "outRange": 18}})
    assert ctl.qa.sample_rate == 192000 and ctl.qa.output_pin == 18
    ctl.new_project("Next", path={"mode": "Balanced"})
    assert ctl.settings["analyzer"] == dict(ST.defaults()["analyzer"], demo=True)
    assert ctl.qa.connected and ctl.qa.sample_rate == 48000 and ctl.qa.output_pin is None


def test_384_khz_is_not_taken_over_and_stays_offered(ctl, monkeypatch):
    """The check that has passed is the analyzer's, saved for the unit: a new project loses nothing of it."""
    monkeypatch.setattr(Controller, "capture_384_state", lambda self: {"available": True, "words": "", "case": ""})
    ctl.new_project("Here", path={"mode": "Balanced"})
    ctl.patch_settings({"analyzer": {"capture384": "On", "rate": 384000}})
    ctl.new_project("There", path={"mode": "Balanced"})
    assert (ctl.settings["analyzer"]["rate"], ctl.settings["analyzer"]["capture384"]) == (48000, "Off")
    ctl.patch_settings({"analyzer": {"capture384": "On", "rate": 384000}})        # (still offered)
    assert ctl.settings["analyzer"]["rate"] == 384000


@pytest.mark.parametrize("demo", (True, False), ids=("demo mode", "no demo mode"))
def test_which_analyzer_the_app_is_on_is_no_projects_setting(tmp_path, demo):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "config"), demo=demo, fake_realtime=False)
    try:
        c.new_project("One", path={"mode": "Balanced"})
        c.new_project("Two", path={"mode": "Balanced"})
        assert c.settings["analyzer"]["demo"] is demo
    finally:
        c.shutdown()


# -- 2. a project opened again has the settings it was left with ----------------------------------------------------------------

def _limits_by_snr(c):
    """The noise limit set as an S/N floor, and the page then judged by the level: only noiseLimitAs knows."""
    c.patch_settings({"noise": {"grade": "S/N against the reference"}})
    c.patch_settings({"limits": {"on": True, "noise": 71.0}})
    c.patch_settings({"noise": {"grade": "Level"}})
    assert c.session.data["noiseLimitAs"] == {"limit": 71.0, "level": False}


@pytest.mark.parametrize("close", (True, False), ids=("closed", "changed over"))
def test_a_project_opened_after_another_has_its_own_settings_again(ctl, close):
    a = ctl.new_project("A", {"kind": "amp-solid"}, path={"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"})["path"]
    _change_every_page(ctl)
    _limits_by_snr(ctl)
    was = _whole(ctl)
    if close:
        ctl.close_project()
    b = ctl.new_project("B", {"kind": "line-valve"}, path={"mode": "Balanced"})["path"]
    ctl.patch_settings({"thd": {"level": -33.0, "freq": 440.0}, "limits": {"noise": -90.0, "thd": -20.0}, "analyzer": {"settle": 0.3}})
    was_b = _whole(ctl)
    if close:
        ctl.close_project()
    ctl.open_project(a)
    assert _whole(ctl) == was
    ctl.open_project(b)
    assert _whole(ctl) == was_b and not any(k in ctl.settings for k in EXTRAS)


@pytest.mark.parametrize("how", ("quit", "killed", "last project"))
def test_a_project_opened_after_a_restart_has_its_settings_again(tmp_path, how):
    """Quit with the project open, ended without a word (nothing of shutdown runs), and opened by itself at the next start."""
    c = _ctl(tmp_path)
    a = c.new_project("A", {"kind": DACS[0]}, path={"mode": "Balanced"})["path"]
    _change_every_page(c)
    _limits_by_snr(c)
    was = _whole(c)
    if how == "last project":
        c.store.set_prefs({"openLastAtStart": True})
    home = tmp_path
    if how == "killed":                                  # (what is on disk at this moment, and nothing written after it)
        home = tmp_path / "as it was"
        shutil.copytree(tmp_path / "data", home / "data")
        shutil.copytree(tmp_path / "config", home / "config")
        a = str(home / "data" / Path(a).relative_to(tmp_path / "data"))
    c.shutdown()
    c = _ctl(home)
    try:
        assert (c.session is not None) == (how == "last project")
        if c.session is None:
            c.new_project("Between", path={"mode": "Unbalanced"})
            c.open_project(a)
        assert _whole(c) == was
    finally:
        c.shutdown()


def test_what_an_older_projects_file_does_not_hold_comes_from_the_defaults(ctl):
    a = ctl.new_project("A", path={"mode": "Balanced"})["path"]
    ctl.patch_settings({"thd": {"freq": 500.0}})
    ctl.close_project()
    f = Path(a) / "project.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    data["settings"] = {"session": {"name": "A"}, "thd": {"freq": 500.0}, "imd": {"ccifRef": "One tone"}, "of a later version": {"x": 1}}
    data.pop("noiseLimitAs", None)
    f.write_text(json.dumps(data), encoding="utf-8")
    ctl.new_project("B", {"kind": "amp-solid"}, path={"mode": "Unbalanced"})
    _change_every_page(ctl)
    _limits_by_snr(ctl)
    ctl.open_project(a)
    assert _differs(ctl.settings) == {"session.name": "A", "analyzer.demo": True, "thd.freq": 500.0}
    assert _whole(ctl)["noiseLimitAs"] == {"limit": -110.0, "level": True}


def test_what_an_older_projects_noise_limit_was_set_as_is_saved_at_the_first_change(ctl):
    """A project of a version that did not save what the noise limit was set as: read as its page graded when first looked
    at, and saved so. (It was held in memory only: the project opened again read a level in dBV as an S/N floor.)"""
    a = ctl.new_project("A", path={"mode": "Balanced"})["path"]
    ctl.close_project()
    f = Path(a) / "project.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    data.pop("noiseLimitAs", None)
    f.write_text(json.dumps(data), encoding="utf-8")
    ctl.open_project(a)
    ctl.patch_settings({"noise": {"grade": "S/N against the reference"}})
    was = _whole(ctl)
    assert was["noiseLimitAs"] == {"limit": -110.0, "level": True} == _file(ctl)["noiseLimitAs"]
    ctl.new_project("B", path={"mode": "Balanced"})
    ctl.open_project(a)
    assert _whole(ctl) == was


def test_a_sample_rate_chosen_as_the_analyzer_is_connected_is_saved_though_it_does_not_connect(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "config"), demo=True, fake_realtime=False,
                   fake_factory=lambda: (_ for _ in ()).throw(OSError("no analyzer")))
    try:
        a = c.new_project("A", path={"mode": "Balanced"})["path"]
        with pytest.raises(ApiError):
            c.connect(rate=96000)
        assert c.settings["analyzer"]["rate"] == 96000
        c.new_project("B", path={"mode": "Balanced"})
        c.open_project(a)
        assert c.settings["analyzer"]["rate"] == 96000
    finally:
        c.shutdown()


def test_any_settings_are_the_same_when_the_project_is_opened_again(ctl, monkeypatch):
    """Settings at random, 384 kHz among them, each opened again after another project with others."""
    monkeypatch.setattr(Controller, "capture_384_state", lambda self: {"available": True, "words": "", "case": ""})
    rnd = random.Random(86)
    a = ctl.new_project("A", path={"mode": "Balanced"})["path"]
    b = ctl.new_project("B", path={"mode": "Balanced"})["path"]
    ctl.connect()

    def some():
        s = ST.defaults()
        for g, k in rnd.sample([(g, k) for g in s for k in s[g]], 120):
            f = ST.SCHEMA[g][k]
            if (g, k) in (("analyzer", "demo"), ("session", "name"), ("analyzer", "rate"), ("analyzer", "capture384"), ("analyzer", "demoDevice")):
                continue
            s[g][k] = TYPED.get((g, k)) or (rnd.choice(f.choices) if f.choices else _other(f))
        s = ST.settled(s, set())
        if rnd.random() < 0.5:
            s["analyzer"].update(rnd.choice(({"rate": 384000, "capture384": "On"}, {"rate": 192000, "capture384": "On"}, {"rate": 96000})))
        return ST.settled(s, {("analyzer", "rate"), ("analyzer", "capture384")})
    for i in range(25):
        kept = {}
        for p in (a, b):
            ctl.open_project(p)
            s = some()
            s["session"]["name"] = ctl.settings["session"]["name"]
            s["analyzer"]["demo"] = True
            ctl.patch_settings({"thd": {"freq": 1000.0}}, whole=s)
            ctl._save_settings()
            kept[p] = _whole(ctl)
        for p in (a, b):
            ctl.open_project(p)
            now = _whole(ctl)
            assert {k: (v, _differs(kept[p]["settings"]).get(k)) for k, v in _differs(now["settings"]).items()
                    if _differs(kept[p]["settings"]).get(k) != v} == {} and now == kept[p], i
