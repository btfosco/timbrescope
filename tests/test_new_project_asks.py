"""A new project asks what it must know and takes nothing over unseen (0.55.0): Signal source follows the kind of device its
Test sequence is for; the window asks how the signal path is wired, with nothing chosen for the person; whatever described
the last project's device, or stood between it and the analyzer, starts at its default, for a script's project too; and
what stands before a first run (the hookup sheet, the DAC's hookup and check, a playback device chosen) is as it was.

Demo mode only: a simulated analyzer and simulated DACs; nothing is played to the computer's audio devices."""
import ast
import copy
import inspect
import json
import random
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


# -- a project is made whatever was taken over: what is only taken over gives way ----------------------------------------------

def _tpl(c, name, settings):
    c.store.save_template(name, {"format": "qa403-setup", "settings": settings})
    return name


def _wide(c, rate, **stops):
    """The settings in force: the analyzer at `rate`, every bound that follows the rate moved up to it."""
    top = rate / 2
    c.patch_settings({"analyzer": {"rate": rate}})
    c.patch_settings({"fr": {"stop": 0.9 * top}, "tvf": {"stop": 40000.0}, "xtalk": {"stop": 40000.0}, "zout": {"stop": 0.9 * top},
                      "imp": {"stop": 0.9 * top}, "cmrr": {"stop": 0.9 * top}, "thd": {"freq": 0.9 * top, "fund": "Typed", "fundHz": 0.9 * top},
                      "gen": {"freq": 0.8 * top}, "trend": {"freq": 0.9 * top}, "tvl": {"freq": 0.9 * top}, "maxout": {"freq": 0.4 * top},
                      "imd": {"std": "Custom", "f1": 0.7 * top, "f2": 0.8 * top}, "wave": {"freq": 0.09 * top}, **stops})


def test_cross_correlation_in_force_gives_way_to_a_dacs_project(ctl):
    ctl.new_project("Amplifier", {"kind": "amp-solid"}, path={"mode": "Balanced"})
    ctl.patch_settings({"noise": {"avgType": "Cross-correlation", "avg": 16}})
    ctl.new_project("DAC", {"kind": DACS[0]}, path={"mode": "Balanced"})
    assert _source(ctl)[0] == "Test files" and ctl.settings["noise"]["avgType"] == "Power" and ctl.settings["noise"]["avg"] == 16
    # (with the analyzer's outputs as source nothing is against it: taken over)
    ctl.patch_settings({"dac": {"source": "Analyzer outputs"}})
    ctl.patch_settings({"noise": {"avgType": "Cross-correlation"}})
    ctl.new_project("Amplifier 2", {"kind": "amp-solid"}, path={"mode": "Balanced"})
    assert ctl.settings["noise"]["avgType"] == "Cross-correlation"


def test_a_sweep_over_the_dacs_rate_is_cut_to_what_it_plays(ctl):
    ctl.new_project("Amplifier", {"kind": "amp-solid"}, path={"mode": "Balanced"})
    _wide(ctl, 192000)
    was = copy.deepcopy(ctl.settings)
    ctl.new_project("DAC", {"kind": DACS[0]}, path={"mode": "Balanced"})
    s = ctl.settings
    assert (s["dac"]["rate"], s["tvf"]["stop"], s["xtalk"]["stop"]) == (48000, 23500.0, 23500.0)       # (below 0.49 of 48 kHz: 23520)
    # nothing else is against it: every other setting as it was
    for g in ("analyzer", "thd", "gen", "trend", "tvl", "maxout", "imd", "wave", "fr", "zout", "imp", "cmrr"):
        for k, v in was[g].items():
            assert s[g][k] == v or k in Controller.NEW_PROJECT_CLEAN.get(g, ()), (g, k)
    ST.check_consistency(s)


def test_a_dacs_sweep_is_cut_to_what_the_analyzers_rate_plays(ctl):
    for kind in ("amp-solid", ""):
        ctl.new_project("DAC " + kind, {"kind": DACS[0]}, path={"mode": "Balanced"})
        ctl.patch_settings({"dac": {"rate": 96000}})
        ctl.patch_settings({"tvf": {"stop": 40000.0, "start": 25000.0}, "xtalk": {"stop": 40000.0}})
        assert ctl.settings["analyzer"]["rate"] == 48000
        ctl.new_project("Analogue " + kind, {"kind": kind} if kind else {}, path={"mode": "Balanced"})
        s = ctl.settings
        assert (s["analyzer"]["rate"], s["xtalk"]["stop"], s["dac"]["source"]) == (48000, 23500.0, "Analyzer outputs")
        assert (s["tvf"]["start"], s["tvf"]["stop"]) == (23400.0, 23500.0)      # (a start above the bound: just under the stop)
        ST.check_consistency(s)


def test_a_template_that_makes_the_settings_fit_is_checked_with_them_once(ctl):
    """Each of the three, with a template that itself takes the contradiction away: made, what was taken over as it was."""
    ctl.new_project("Amplifier", {"kind": "amp-solid"}, path={"mode": "Balanced"})
    ctl.patch_settings({"noise": {"avgType": "Cross-correlation"}})
    ctl.new_project("One", {"kind": DACS[0]}, path={"mode": "Balanced"}, template=_tpl(ctl, "Outputs", {"dac": {"source": "Analyzer outputs"}}))
    assert ctl.settings["noise"]["avgType"] == "Cross-correlation" and _source(ctl)[0] == "Analyzer outputs"
    ctl.patch_settings({"noise": {"avgType": "Power"}})
    _wide(ctl, 192000)
    ctl.new_project("Two", {"kind": DACS[0]}, path={"mode": "Balanced"}, template=_tpl(ctl, "96k", {"dac": {"rate": 96000}}))
    s = ctl.settings
    assert (s["dac"]["rate"], s["tvf"]["stop"], s["xtalk"]["stop"], s["dac"]["source"]) == (96000, 40000.0, 40000.0, "Test files")
    ctl.new_project("Three", path={"mode": "Balanced"}, template=_tpl(ctl, "96k analyzer", {"analyzer": {"rate": 96000}}))
    s = ctl.settings
    assert (s["analyzer"]["rate"], s["tvf"]["stop"], s["xtalk"]["stop"], s["dac"]["source"]) == (96000, 40000.0, 40000.0, "Analyzer outputs")
    assert ctl.session.data["settings"]["tvf"]["stop"] == 40000.0
    ST.check_consistency(s)


@pytest.mark.parametrize("order", (("source", "rate"), ("rate", "source")))
@pytest.mark.parametrize("kind", ("", DACS[0]), ids=("manual", "dac"))
def test_a_templates_settings_are_applied_together_whatever_their_order(ctl, kind, order):
    """Test files, 96 kHz and a sweep to 40 kHz in a template: none of them is left out, in a project of any sequence."""
    dac = {"source": "Test files", "rate": 96000}
    ctl.new_project("Here", path={"mode": "Balanced"})
    for i, groups in enumerate((("dac", "tvf", "xtalk"), ("tvf", "xtalk", "dac"))):
        whole = {"dac": {k: dac[k] for k in order}, "tvf": {"stop": 40000.0}, "xtalk": {"stop": 40000.0}}
        ctl.new_project(f"From it {i}", {"kind": kind} if kind else {}, path={"mode": "Balanced"},
                        template=_tpl(ctl, "Fast DAC", {g: whole[g] for g in groups}))
        s = ctl.settings
        assert (s["dac"]["source"], s["dac"]["rate"], s["tvf"]["stop"], s["xtalk"]["stop"]) == ("Test files", 96000, 40000.0, 40000.0)
        ctl.new_project(f"Between {i}", path={"mode": "Balanced"})


def _keys(c):
    """The settings the last project's log says were left out of its template."""
    said = _left(c)
    return [x.split(":")[0] for x in said.split(" left out: ")[1].split("; ")] if " left out: " in said else []


def test_a_contradiction_in_a_template_leaves_out_what_does_not_fit_and_the_project_is_made(ctl):
    """Whatever a template holds, the project is made, as it was before templates were checked whole. Signal source, the rate and
    the wiring stand; what does not fit them, or a setting before it, is left out and named."""
    for i, (settings, out, stored) in enumerate((
            ({"noise": {"avgType": "Cross-correlation"}, "dac": {"source": "Test files"}}, ["noise.avgType"],
             {"dac.source": "Test files", "noise.avgType": "Power"}),
            ({"tvf": {"stop": 40000.0}, "analyzer": {"rate": 48000}}, ["tvf.stop"], {"analyzer.rate": 48000, "tvf.stop": 20000.0}),
            ({"noise": {"weight": "CCIR-RMS", "detector": "Average"}}, ["noise.detector"], {"noise.weight": "CCIR-RMS", "noise.detector": "RMS"}),
            ({"tvl": {"from": -10.0, "to": -20.0}}, ["tvl.to"], {"tvl.from": -10.0, "tvl.to": 0.0, "tvl.drive": "Generator"}),
            # (no other signal, Level control or mode in force is chosen to make it fit: what was given would not be played)
            ({"analyzer": {"rate": 48000}, "thd": {"freq": 40000.0}}, ["thd.freq"], {"thd.freq": 1000.0, "thd.wave": "Sine"}),
            ({"analyzer": {"rate": 48000}, "gen": {"freq": 40000.0, "level": -30.0}}, ["gen.freq"], {"gen.signal": "Sine", "gen.level": -30.0}))):
        ctl.new_project(f"There {i}", template=_tpl(ctl, "Not itself", settings), path={"mode": "Unbalanced"})
        assert _keys(ctl) == out and ctl.settings["path"]["mode"] == "Unbalanced"
        for x, v in stored.items():
            g, k = x.split(".")
            assert ctl.settings[g][k] == ctl.session.data["settings"][g][k] == v, (x, ctl.settings[g][k])
        with ctl.lock:                                 # (the next one starts from the defaults again)
            ctl.settings.update({g: kv for g, kv in ST.defaults().items() if g != "analyzer"})
    # the source a DAC's sequence brings, and is said on the form, stands too
    got = ctl.new_project("DAC", {"kind": DACS[0]}, path={"mode": "Balanced"},
                          template=_tpl(ctl, "Cross only", {"noise": {"avgType": "Cross-correlation"}}))
    assert [x.split(":")[0] for x in got["ignored"]] == ["noise.avgType"] and _source(ctl)[0] == "Test files"
    assert "Cross-correlation is not offered with a DAC" in got["ignored"][0]
    # a rate only taken over gives way to a sweep given
    ctl.new_project("Wide", template=_tpl(ctl, "Wide", {"tvf": {"start": 30000.0, "stop": 40000.0}}), path={"mode": "Balanced"})
    assert (ctl.settings["tvf"]["start"], ctl.settings["tvf"]["stop"], ctl.settings["analyzer"]["rate"]) == (30000.0, 40000.0, 96000)


# Every rule of ST.check_consistency that ties one setting to another, and noise.detector's (ST.ccir_rms_detector): the
# settings in force, what a new project is given against them, and what then gives way, to what.
DIGITAL = {"dac.source": "Test files"}
FAST = {"analyzer.rate": 192000}
RULES = [
    ({"analyzer.rate": 384000}, {"analyzer.capture384": "Off"}, {"analyzer.rate": 192000}),
    (dict(FAST, **{"dac.bandEdge": 90000.0, "dac.capture": 384000}), {"dac.capture": 192000}, {"dac.bandEdge": 86400.0}),
    (dict(DIGITAL, **{"dac.bandEdge": 40000.0, "dac.rate": 96000}), {"dac.rate": 48000}, {"dac.bandEdge": 24000.0}),
    ({"thd.band": "Custom", "thd.lo": 100.0, "thd.hi": 200.0}, {"thd.lo": 300.0}, {"thd.hi": 301.0}),
    ({"noise.band": "Custom", "noise.lo": 100.0, "noise.hi": 200.0, "noise.fft": 32768}, {"noise.lo": 302.0}, {"noise.hi": 304.0}),
    ({"tvf.band": "Custom", "tvf.lo": 100.0, "tvf.hi": 200.0}, {"tvf.hi": 50.0}, {"tvf.lo": 49.9}),
    ({"noise.avgType": "Cross-correlation"}, DIGITAL, {"noise.avgType": "Power"}),
    (DIGITAL, {"noise.avgType": "Cross-correlation"}, {"dac.source": "Analyzer outputs"}),
    ({"thd.avgType": "Synchronous"}, {"thd.round": "Off"}, {"thd.avgType": "Power"}),
    ({"thd.round": "Off"}, {"thd.avgType": "Synchronous"}, {"thd.round": "On"}),
    (dict(FAST, **{"thd.freq": 40000.0}), {"analyzer.rate": 48000}, {"thd.freq": 22700.0}),
    ({}, {"thd.freq": 40000.0}, {"analyzer.rate": 96000}),
    (dict(FAST, **{"thd.fund": "Typed", "thd.fundHz": 40000.0}), {"analyzer.rate": 48000}, {"thd.fundHz": 22700.0}),
    ({"noise.band": "Custom", "noise.lo": 1000.0, "noise.hi": 1001.0, "noise.fft": 65536}, {"analyzer.rate": 192000}, {"noise.fft": 131072}),
    ({"noise.fft": 1024}, {"noise.band": "Custom", "noise.lo": 1000.0, "noise.hi": 1001.0}, {"noise.fft": 32768}),
    (dict(FAST, **{"gen.freq": 40000.0}), {"analyzer.rate": 48000}, {"gen.freq": 21500.0}),
    ({"gen.period": 20.0}, {"gen.signal": "Burst", "gen.on": 50.0}, {"gen.period": 51.0}),
    ({"gen.on": 50.0}, {"gen.signal": "Burst", "gen.period": 20.5}, {"gen.on": 19.0}),
    (dict(FAST, **{"trend.freq": 40000.0}), {"analyzer.rate": 48000}, {"trend.freq": 22700.0}),
    ({"maxout.startLevel": -10.0}, {"maxout.top": -20.0}, {"maxout.startLevel": -20.0}),
    ({"maxout.startLevel": -30.0, "maxout.top": -25.0}, {"maxout.startLevel": -10.0}, {"maxout.top": -10.0}),
    (dict(FAST, **{"maxout.freq": 20000.0}), {"analyzer.rate": 48000}, {"maxout.freq": 10700.0}),
    ({}, {"fr.start": 30000.0, "analyzer.rate": 192000}, {"fr.stop": 30100.0}),
    ({"cmrr.start": 500.0}, {"cmrr.stop": 200.0}, {"cmrr.start": 199.0}),
    ({"cmrr.start": 500.0}, {"cmrr.stop": 15.0}, {"cmrr.start": 14.9}),
    (dict(FAST, **{"maxout.mode": "Across frequency", "maxout.stop": 40000.0}), {"analyzer.rate": 48000}, {"maxout.stop": 23500.0}),
    (dict(DIGITAL, **{"dac.rate": 96000, "tvf.stop": 40000.0}), {"dac.rate": 48000}, {"tvf.stop": 23500.0}),
    (dict(FAST, **{"xtalk.stop": 40000.0}), {"analyzer.rate": 48000}, {"xtalk.stop": 23500.0}),
    ({"tvl.from": -50.0}, {"tvl.to": -60.0}, {"tvl.from": -60.1}),
    ({"tvl.from": -40.0, "tvl.to": -30.0}, {"tvl.from": -20.0}, {"tvl.to": -19.9}),
    ({"tvl.to": -30.0}, {"tvl.from": -0.05}, {"tvl.to": 0.0}),
    ({"tvl.drive": "Output volts", "tvl.fromV": 2.0, "tvl.toV": 5.0}, {"tvl.toV": 1.0}, {"tvl.fromV": 0.999}),
    ({"tvl.drive": "Output volts", "tvl.toV": 0.1}, {"tvl.fromV": 0.5}, {"tvl.toV": 0.501}),
    ({"tvl.drive": "Output watts", "tvl.toW": 5.0}, {"tvl.fromW": 7.0}, {"tvl.toW": 7.01}),
    ({"imd.mode": "Frequency"}, {"imd.std": "Multitone"}, {"imd.mode": "Single"}),
    ({"imd.mode": "Frequency"}, {"imd.std": "DIM30"}, {"imd.mode": "Single"}),
    ({"imd.std": "Three-tone"}, {"imd.mode": "Frequency"}, {"imd.std": "SMPTE"}),
    ({"imd.fStart": 5000.0}, {"imd.mode": "Frequency", "imd.fStop": 2000.0}, {"imd.fStart": 1990.0}),
    ({"imd.std": "Custom", "imd.f1": 900.0}, {"imd.f2": 500.0}, {"imd.f1": 499.0}),
    (dict(FAST, **{"imd.std": "Custom", "imd.f2": 40000.0}), {"analyzer.rate": 48000}, {"imd.f2": 21500.0}),
    ({"imd.mtCount": 20.5}, {"imd.std": "Multitone", "imd.mtSpacing": "Number of tones"}, {"imd.mtCount": 20.0}),
    ({"imd.std": "Three-tone"}, {"imd.tf2": 5000.0}, {"imd.tf1": 4990.0}),
    ({"imd.std": "Three-tone"}, {"imd.tf1": 11000.0, "imd.tf3": 15000.0}, {"imd.tf2": 11100.0}),
    ({"imd.std": "Three-tone", "imd.tf2": 16000.0}, {"imd.tf1": 11000.0, "imd.tf3": 11005.0}, {"imd.tf2": 11004.0}),
    ({"imd.std": "Three-tone"}, {"imd.tf1": 11000.0, "imd.tf3": 11000.05}, {"imd.tf2": (11000.0 + 11000.05) / 2}),
    ({"imd.std": "Three-tone", "imd.tf2": 11000.0}, {"imd.tf3": 10500.0}, {"imd.tf2": 10400.0}),
    (dict(FAST, **{"imd.std": "Three-tone", "imd.tf3": 40000.0}), {"analyzer.rate": 48000}, {"imd.tf3": 21500.0}),
    ({"imd.fromV": 2.0, "imd.toV": 5.0}, {"imd.mode": "Sweep", "imd.toV": 1.0}, {"imd.fromV": 0.999}),
    ({"imd.mode": "Sweep", "imd.from": -50.0, "imd.to": -45.0}, {"imd.from": -35.0}, {"imd.to": -34.9}),
    (dict(FAST, **{"wave.freq": 9000.0}), {"analyzer.rate": 48000}, {"wave.freq": 2400.0}),
    (dict(FAST, **{"tvl.freq": 40000.0}), {"analyzer.rate": 48000}, {"tvl.freq": 22700.0}),
    ({"noise.detector": "Average"}, {"noise.weight": "CCIR-RMS"}, {"noise.detector": "RMS"}),
    ({"noise.weight": "CCIR-RMS"}, {"noise.detector": "Average"}, {"noise.weight": "None"}),
]


def _dotted(s, kv):
    out = copy.deepcopy(s)
    for x, v in kv.items():
        g, k = x.split(".")
        assert ST.check_value(g, k, v) == v, x
        out[g][k] = v
    return out


def _never_louder(was, got, given):
    """No level, power or voltage that gave way is louder than it was, unless it is no louder than its default."""
    for g, k in ST.PLAYED_LEVELS - given:
        assert ST.played(g, k, got[g][k]) <= max(ST.played(g, k, was[g][k]), ST.played(g, k, ST.SCHEMA[g][k].default)), (g, k)


@pytest.mark.parametrize("force,given,yields", RULES, ids=lambda x: "+".join(x) or "defaults")
def test_what_is_taken_over_gives_way_to_what_is_given_by_every_rule(force, given, yields):
    was = _dotted(ST.defaults(), force)
    got = ST.settled(_dotted(was, given), {tuple(x.split(".")) for x in given})
    ST.check_consistency(got)
    want = _dotted(_dotted(was, given), yields)
    assert {f"{g}.{k}": (v, got[g][k]) for g in want for k, v in want[g].items() if got[g][k] != v} == {}
    _never_louder(was, got, {tuple(x.split(".")) for x in given})
    # with every one of them given: refused, as a change of settings is
    with pytest.raises(ST.SettingsError):
        ST.settled(_dotted(was, given), {(g, k) for g, kv in was.items() for k in kv})


# (Level control, start, stop) of every span of levels a page steps through, and values at which it may be given and be in force
SPANS = [(g, lo, hi, drive) for g in ("tvl", "imd") for lo, hi, drive in (("from", "to", "Generator"), ("fromV", "toV", "Output volts"),
                                                                         ("fromW", "toW", "Output watts"))]


@pytest.mark.parametrize("g,lo,hi,drive", SPANS + [("maxout", "startLevel", "top", None)])
def test_a_level_taken_over_never_starts_louder_than_it_was_and_than_its_default(g, lo, hi, drive):
    """One end of a span of levels given against the other in force, over the whole of each: the other end lands beside it, or
    the change is refused, naming both. Level control and the mode stay as they are."""
    a, b = ST.SCHEMA[g][lo], ST.SCHEMA[g][hi]
    values = (-119.0, -60.0, -30.0, -20.0, -0.5, 0.0) if a.unit == "dBV" else (0.0002, 0.05, 0.5, 5.0, 9.99, 20.0, 99.0)
    values = [v for v in values if v >= a.lo]
    base = _dotted(ST.defaults(), {k: v for k, v in ((f"{g}.drive", drive), ("imd.mode", "Sweep" if g == "imd" else "Single")) if v})
    done = refused = 0
    for x in values:
        for y in [v for v in values if v > x]:
            for z in values:
                for key, other in ((lo, hi), (hi, lo)):
                    was = _dotted(base, {f"{g}.{lo}": x, f"{g}.{hi}": y})
                    new = _dotted(was, {f"{g}.{key}": z})
                    try:
                        got = ST.settled(new, {(g, key)})
                    except ST.SettingsError as e:
                        refused += 1                   # only a stop that would have to go over what it was and over its default
                        assert key == lo and z >= max(y, b.default) and e.ties[:2] == ((g, lo), (g, hi)) and a.label in str(e) and b.label in str(e)
                        continue
                    done += 1
                    ST.check_consistency(got)
                    _never_louder(was, got, {(g, key)})
                    assert got[g][key] == z and {k: v for k, v in got[g].items() if k not in (lo, hi)} == {
                        k: v for k, v in was[g].items() if k not in (lo, hi)}
                    v, near = got[g][other], 0.11 if a.unit == "dBV" else 0.011 * z
                    assert v == was[g][other] or abs(v - z) <= near, (was[g][other], z, v)
    assert done > 50 and (refused > 0) == (g != "maxout")


def test_every_level_played_is_known_as_one():
    """ST.PLAYED_LEVELS against the schema: every number in dB, dBV, dBFS, V, Vpp or W is one of them or plays nothing."""
    plays_nothing = {("session", "loadWatts"), ("path", "extL"), ("path", "extR"), ("path", "extMaxV"), ("path", "genRef"),
                     ("noise", "snrRef"), ("tvf", "silence"), ("dac", "fullScaleV"), ("dac", "mainsV"), ("dac", "gateMarginDb")}
    plays_nothing |= {(g, k) for g in ST.SCHEMA for k in ("extGain", "dbrVal", "trigV", "sgTopLevel", "settleFloor", "step") if k in ST.SCHEMA[g]}
    levels = {(g, k) for g, fields in ST.SCHEMA.items() for k, f in fields.items()
              if g != "limits" and f.type == "number" and f.unit in ("dB", "dBV", "dBu", "dBFS", "V", "Vpp", "W")}
    # and those with no such unit: ratios, a depth, an attenuation chosen from a list, a share of full scale, lists of levels
    others = {("imd", "ratio"), ("gen", "ratio"), ("gen", "depth"), ("gen", "down"), ("lowlevel", "offset"), ("tvf", "nest"), ("tvl", "list")}
    assert (levels - plays_nothing) | others == ST.PLAYED_LEVELS and not plays_nothing & ST.PLAYED_LEVELS
    assert ST.played("lowlevel", "offset", -0.7) > ST.played("lowlevel", "offset", 0.5)
    assert ST.played("gen", "down", 10) > ST.played("gen", "down", 40) > ST.played("gen", "down", "Silent")
    assert ST.played("tvl", "list", "-40, -3, -10") == -3.0 > ST.played("tvf", "nest", "-20 -10") > ST.played("tvf", "nest", "")


def test_a_projects_sweep_never_reaches_louder_than_the_last_ones(ctl):
    """Steps from −40 to −30 dBV in force, a template that only starts them at −20: they end a tenth of a decibel over it, not
    at 0 dBV. In watts, a start over the default stop has no such end: it is left out, and the sweep stays as it was."""
    ctl.new_project("Here", path={"mode": "Balanced"})
    ctl.patch_settings({"tvl": {"from": -40.0, "to": -30.0}})
    ctl.new_project("There", path={"mode": "Balanced"}, template=_tpl(ctl, "Start", {"tvl": {"from": -20.0}}))
    assert (ctl.settings["tvl"]["from"], ctl.settings["tvl"]["to"], ctl.settings["tvl"]["drive"]) == (-20.0, -19.9, "Generator")
    ctl.patch_settings({"tvl": {"drive": "Output watts", "fromW": 0.1, "toW": 5.0}})
    got = ctl.new_project("Loud", path={"mode": "Balanced"}, template=_tpl(ctl, "Start", {"tvl": {"fromW": 20.0}}))
    assert (ctl.settings["tvl"]["fromW"], ctl.settings["tvl"]["toW"], ctl.settings["tvl"]["drive"]) == (0.1, 5.0, "Output watts")
    assert len(got["ignored"]) == 1 and "Start DUT output level" in got["ignored"][0] and "Stop DUT output level" in got["ignored"][0]


def test_the_middle_of_three_tones_lands_between_the_two_given(ctl):
    ctl.new_project("Here", path={"mode": "Balanced"})
    ctl.new_project("There", path={"mode": "Balanced"},
                    template=_tpl(ctl, "Three", {"imd": {"std": "Three-tone", "tf1": 11000.0, "tf3": 15000.0}}))
    assert [ctl.settings["imd"][k] for k in ("tf1", "tf2", "tf3")] == [11000.0, 11100.0, 15000.0]


def test_the_rules_above_are_all_there_are_and_each_names_what_it_ties(monkeypatch):
    """Every refusal of check_consistency names the settings its rule looks at, so a rule added later is followed by a new
    project too; and every one of them is among RULES, reached there."""
    src, first = inspect.getsourcelines(ST.check_consistency)
    raises = [n for n in ast.walk(ast.parse("".join(src))) if isinstance(n, ast.Raise)]
    assert len(raises) >= 33 and all(len(n.exc.args) >= 4 for n in raises)
    met, check = set(), ST.check_consistency

    def seen(s, *a, **k):
        try:
            check(s, *a, **k)
        except ST.SettingsError as e:
            assert e.ties and (e.group, e.key) in e.ties and all(k in ST.SCHEMA[g] for g, k in e.ties), e
            tb = e.__traceback__
            while tb.tb_next is not None:
                tb = tb.tb_next
            met.add(tb.tb_lineno - first + 1)
            raise
    monkeypatch.setattr(ST, "check_consistency", seen)
    for force, given, _ in RULES:
        ST.settled(_dotted(_dotted(ST.defaults(), force), given), {tuple(x.split(".")) for x in given})
    lines = {range(n.lineno, n.end_lineno + 1) for n in raises}
    assert [r for r in lines if not met & set(r)] == []


# -- what was given and checked is what is stored ---------------------------------------------------------------------------------

def test_a_window_a_template_gives_is_stored_though_it_is_the_one_in_force(ctl):
    """A sweep from an outside source read through its window takes Kaiser 14 unless the change names a window. The template
    names Hann, the window in force."""
    ctl.new_project("Here", path={"mode": "Balanced"})
    assert ctl.settings["tvf"]["win"] == "Hann"
    given = {"source": "Outside source", "fit": "Window", "win": "Hann"}
    ctl.new_project("There", path={"mode": "Balanced"}, template=_tpl(ctl, "Record", {"tvf": given}))
    assert {k: ctl.settings["tvf"][k] for k in given} == given and ctl.session.data["settings"]["tvf"]["win"] == "Hann"
    # (named by nobody, the window follows, as by a change of settings)
    ctl.new_project("Again", path={"mode": "Balanced"})
    ctl.new_project("Without", path={"mode": "Balanced"}, template=_tpl(ctl, "Record", {"tvf": {k: given[k] for k in ("source", "fit")}}))
    assert ctl.settings["tvf"]["win"] == "Kaiser 14"


def test_a_rated_unit_a_template_gives_is_stored_though_its_sequence_has_another(ctl):
    """The rating's unit follows the Test sequence unless it is named with it: V is named here, for a power amplifier."""
    for unit, want in (({"ratedUnit": "V"}, "V"), ({}, "W")):
        ctl.new_project("There " + want, {"kind": "line-solid"}, path={"mode": "Balanced"},
                        template=_tpl(ctl, "Amplifier in volts", {"session": dict({"kind": "amp-solid"}, **unit)}))
        assert (ctl.settings["session"]["kind"], ctl.settings["session"]["ratedUnit"]) == ("amp-solid", want)
        ctl.new_project("Between " + want, {"kind": "line-solid"}, path={"mode": "Balanced"})


def test_384_khz_capture_a_template_gives_stays_on_with_a_lower_rate(ctl, monkeypatch):
    """A rate named without 384 kHz capture turns it off with it: both are named here, capture as it is in force."""
    monkeypatch.setattr(Controller, "capture_384_state", lambda self: {"available": True, "words": "", "case": ""})
    ctl.new_project("Here", path={"mode": "Balanced"})
    ctl.patch_settings({"analyzer": {"capture384": "On", "rate": 384000}})
    ctl.new_project("There", path={"mode": "Balanced"},
                    template=_tpl(ctl, "On, at 192", {"analyzer": {"capture384": "On", "rate": 192000}}))
    assert (ctl.settings["analyzer"]["capture384"], ctl.settings["analyzer"]["rate"]) == ("On", 192000)


# -- a demo device in a template never changes the wiring ---------------------------------------------------------------------------

@pytest.mark.parametrize("demo", (True, False), ids=("demo mode", "no demo mode"))
@pytest.mark.parametrize("device", ("Feedback loop", "Loudspeaker driver"))
def test_a_demo_device_in_a_template_leaves_the_wiring_shown_or_answered(tmp_path, demo, device):
    """Choosing such a device on the Analyzer page wires it Unbalanced. In a new project the wiring is the template's, as
    the form shows it, or the one answered."""
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "config"), demo=demo, fake_realtime=False)
    try:
        c.new_project("Here", path={"mode": "Balanced"})
        assert c.settings["analyzer"]["demo"] is demo
        for name, more, path in (("whole", {"path": {"mode": "Balanced"}}, None),
                                 ("partial", {}, {"mode": "Balanced"}),
                                 ("half", {"path": {"mode": "Mixed", "out": "Unbalanced"}}, {"mode": "Mixed", "out": "Balanced", "in": "Unbalanced"})):
            _tpl(c, "Demo", dict(more, analyzer={"demoDevice": device}))
            shown = next(t for t in c.templates() if t["name"] == "Demo")["path"] or path
            c.new_project(name, template="Demo", path=path)
            s = c.settings
            assert s["analyzer"]["demoDevice"] == device and s["path"]["mode"] == shown["mode"]
            assert shown["mode"] != "Mixed" or (s["path"]["out"], s["path"]["in"]) == (shown["out"], shown["in"])
            assert c.session.data["settings"]["path"]["mode"] == shown["mode"]
            c.new_project("After " + name, path={"mode": "Balanced"})
            c.patch_settings({"analyzer": {"demoDevice": "Loopback"}})
        # chosen by hand it is as before: the device's own wiring
        c.patch_settings({"analyzer": {"demoDevice": device}})
        assert c.settings["path"]["mode"] == "Unbalanced"
    finally:
        c.shutdown()


# -- a template saved where more was available ------------------------------------------------------------------------------------------

def _left(c):
    return [e["text"] for e in c.log() if e["text"].startswith("Template applied from ")][-1]


def test_a_templates_384_khz_capture_is_left_out_with_what_needs_it(app):  # noqa: F811
    """A DAC template with 384 kHz capture, on an analyzer that has not passed its check for it: the project is made, less the
    capture and the band edge that only it can read, and both are named in the answer and the log."""
    c, ctl_, _ = app
    assert not ctl_.capture_384_state()["available"]
    tpl = {"dac": {"source": "Test files", "format": "PCM", "rate": 192000, "capture": 384000, "bandEdge": 90000.0, "fullScaleV": 2.5},
           "thd": {"level": -7.0}, "path": {"mode": "Balanced"}}
    got = c.request("POST", "/api/v1/projects", {"name": "DAC", "fields": {"kind": DACS[0]}, "template": _tpl(ctl_, "Fast", tpl)})
    d = ctl_.settings["dac"]
    assert (d["rate"], d["capture"], d["fullScaleV"], ctl_.settings["thd"]["level"]) == (192000, 192000, 2.5, -7.0)
    assert d["bandEdge"] == ST.defaults()["dac"]["bandEdge"]
    assert [x.split(":")[0] for x in got["ignored"]] == ["dac.capture", "dac.bandEdge"] and got["project"]["name"] == "DAC"
    assert "86.4 kHz" in got["ignored"][1]
    assert _left(ctl_).endswith("6 settings, 2 left out: " + "; ".join(got["ignored"]))
    # a sweep that only that capture reads goes too, and one that fits stays
    tpl = dict(tpl, dac=dict(tpl["dac"], rate=384000, bandEdge=40000.0), tvf={"stop": 90000.0, "start": 50.0}, xtalk={"stop": 80000.0})
    got = c.request("POST", "/api/v1/projects", {"name": "DAC 2", "fields": {"kind": DACS[0]}, "template": _tpl(ctl_, "Fast", tpl)})
    assert [x.split(":")[0] for x in got["ignored"]] == ["dac.capture", "tvf.stop"]
    s = ctl_.settings
    assert (s["tvf"]["start"], s["tvf"]["stop"], s["xtalk"]["stop"], s["dac"]["bandEdge"]) == (50.0, 20000.0, 80000.0, 40000.0)
    # nothing left out: an empty list; no template: none
    assert c.request("POST", "/api/v1/projects", {"name": "3", "template": _tpl(ctl_, "Fits", {"thd": {"level": -7.0}})})["ignored"] == []
    assert "ignored" not in c.request("POST", "/api/v1/projects", {"name": "4"})


def test_an_analyzers_384_khz_rate_is_left_out_with_what_the_rate_in_force_does_not_play(ctl):
    """Where the rest fits together the rate starts as a setting taken over does, raised for what the template gives. Where one
    setting fits no other rate, the rest is taken as the settings in force take it, one after another."""
    ctl.new_project("Here", path={"mode": "Balanced"})
    fast = {"analyzer": {"rate": 384000, "capture384": "On", "settle": 0.3}, "thd": {"level": -7.0}, "tvf": {"stop": 60000.0}}
    ctl.new_project("There", path={"mode": "Balanced"}, template=_tpl(ctl, "Fast", fast))
    s = ctl.settings
    assert (s["analyzer"]["rate"], s["analyzer"]["capture384"], s["analyzer"]["settle"]) == (192000, "Off", 0.3)
    assert (s["thd"]["level"], s["tvf"]["stop"], _keys(ctl)) == (-7.0, 60000.0, ["analyzer.rate", "analyzer.capture384"])
    ctl.patch_settings({"tvf": {"stop": 20000.0}, "thd": {"level": -9.0}, "analyzer": {"settle": 0.1}})
    ctl.patch_settings({"analyzer": {"rate": 96000}})
    ctl.new_project("Then", path={"mode": "Balanced"}, template=_tpl(ctl, "Fast", dict(
        fast, thd={"level": -7.0, "freq": 95000.0}, fr={"start": 30000.0, "stop": 40000.0})))
    s = ctl.settings
    assert (s["analyzer"]["rate"], s["analyzer"]["settle"], s["thd"]["freq"], s["thd"]["level"], s["tvf"]["stop"]) == (96000, 0.3, 1000.0, -7.0, 20000.0)
    assert (s["fr"]["start"], s["fr"]["stop"]) == (30000.0, 40000.0)      # (its start fits once its stop is in)
    assert _keys(ctl) == ["analyzer.rate", "analyzer.capture384", "thd.freq", "tvf.stop"]


@pytest.mark.parametrize("key,value", (("capture384", "on"), ("capture384", "On"), ("rate", 384000.0), ("rate", "384000"), ("rate", 384000)))
def test_384_khz_is_left_out_however_a_template_writes_it(ctl, key, value):
    ctl.new_project("Here", path={"mode": "Balanced"})
    got = ctl.new_project("There", path={"mode": "Balanced"}, template=_tpl(ctl, "Fast", {"analyzer": {key: value}, "thd": {"level": -7.0}}))
    assert [x.split(":")[0] for x in got["ignored"]] == [f"analyzer.{key}"] == _keys(ctl)
    assert (ctl.settings["analyzer"]["rate"], ctl.settings["analyzer"]["capture384"], ctl.settings["thd"]["level"]) == (48000, "Off", -7.0)
    got = ctl.new_project("DAC", {"kind": DACS[0]}, path={"mode": "Balanced"}, template=_tpl(ctl, "Fast", {"dac": {"capture": float(384000)}}))
    assert [x.split(":")[0] for x in got["ignored"]] == ["dac.capture"] and ctl.settings["dac"]["capture"] == 192000


@pytest.mark.parametrize("kind", ("", "dac-quick"), ids=("manual", "dac"))
def test_a_sweep_that_does_not_fit_never_costs_the_source_the_rate_or_the_wiring(ctl, kind):
    """A DAC template whose sweep only 384 kHz capture reads, both its ends: they are left out, and the DAC stays the source, with
    its rate and the wiring that the form showed."""
    ctl.new_project("Here", path={"mode": "Unbalanced"})
    ctl.patch_settings({"analyzer": {"rate": 192000}})
    tpl = {"path": {"mode": "Balanced"}, "dac": {"source": "Test files", "output": "Unbalanced", "rate": 192000, "capture": 384000},
           "tvf": {"start": 88000.0, "stop": 90000.0}}
    for i, t in enumerate((tpl, dict(reversed(list(tpl.items()))))):
        _tpl(ctl, "T", t)
        shown = next(x for x in ctl.templates() if x["name"] == "T")
        got = ctl.new_project(f"X {i}", {"kind": kind} if kind else {}, template="T")
        s = ctl.settings
        assert (s["path"]["mode"], s["dac"]["output"], s["dac"]["source"]) == (shown["path"]["mode"], shown["dacOutput"], shown["source"])
        assert (s["path"]["mode"], s["dac"]["output"], s["dac"]["source"]) == ("Balanced", "Unbalanced", "Test files")
        assert (s["dac"]["rate"], s["dac"]["capture"], s["tvf"]["start"], s["tvf"]["stop"]) == (192000, 192000, 20.0, 20000.0)
        assert sorted(x.split(":")[0] for x in got["ignored"]) == ["dac.capture", "tvf.start", "tvf.stop"]
        assert ctl.session.data["settings"]["dac"]["output"] == "Unbalanced"
        ctl.new_project(f"Between {i}", path={"mode": "Unbalanced"})


def test_a_middle_tone_between_two_very_close_ones_is_found(ctl):
    ctl.new_project("Here", path={"mode": "Balanced"})
    got = ctl.new_project("There", path={"mode": "Balanced"},
                          template=_tpl(ctl, "Three", {"imd": {"std": "Three-tone", "tf1": 11000.0, "tf3": 11000.05}}))
    m = ctl.settings["imd"]
    assert got["ignored"] == [] and (m["tf1"], m["tf3"]) == (11000.0, 11000.05) and m["tf2"] == pytest.approx(11000.025)


def test_whatever_a_template_holds_a_project_starts_from_it(ctl):
    """Settings of every rule, at random and mostly against each other, over random settings in force: never refused; each setting of the
    template is stored as given or named as left out; source, wiring and the DAC's output are those the form shows; the whole
    fits together; and no level that nobody gave is louder than it was and than its default."""
    ctl.new_project("Here", path={"mode": "Balanced"})
    rnd, whole, part = random.Random(70), 0, 0
    pool = {}
    for force, given, yields in RULES:
        for x, v in {**force, **given, **yields}.items():
            pool.setdefault(x, []).append(v)
    pool.update({"analyzer.rate": [48000, 96000, 192000, 384000], "dac.rate": [48000, 96000, 192000, 384000], "dac.capture": [192000, 384000],
                 "analyzer.capture384": ["Off", "On", "on"], "dac.output": ["Balanced", "Unbalanced"], "path.mode": ["Balanced", "Unbalanced", "Mixed"],
                 "path.out": ["Balanced", "Unbalanced"], "path.in": ["Balanced", "Unbalanced"], "dac.source": ["Test files", "Analyzer outputs"],
                 "tvf.win": ["Hann"], "tvf.source": ["Outside source"], "tvf.fit": ["Window"], "tvf.start": [20.0, 88000.0], "dac.format": ["PCM", "DSD"]})

    def pick(n):
        out = {}
        for x in rnd.sample(sorted(pool), n):
            g, k = x.split(".")
            out.setdefault(g, {})[k] = rnd.choice(pool[x])
        return out
    for i in range(400):
        force = pick(rnd.randint(0, 12))
        if "analyzer" in force:
            force["analyzer"] = {k: v for k, v in force["analyzer"].items() if v not in (384000, "On", "on")}
        if "dac" in force:
            force["dac"].pop("capture", None)
        s = ST.defaults()
        for g, kv in force.items():
            s[g].update(kv)
        s = ST.settled(s, set())
        tpl, dac = {"settings": pick(rnd.randint(1, 25))}, rnd.random() < 0.5
        shown = ctl._template_starts(tpl)
        wired = None if shown["path"] else ctl._new_project_path({"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"})
        with ctl.lock:
            ctl.settings = s
            start = {"session": dict(ST.defaults()["session"], name="X"), "limits": {"on": False}}
            start.update(ctl._new_project_start(dac, wired))
            new, n, left = ctl._with_template(start, tpl, dac, wired, {})
        ST.check_consistency(new)
        out = [x.split(":")[0] for x in left]
        flat = {(g, k): v for g, kv in tpl["settings"].items() for k, v in ST.older_multitone(g, kv).items()}
        assert len(set(out)) == len(out) and n + len(out) == len(flat), (tpl, left)
        for (g, k), v in flat.items():
            assert f"{g}.{k}" in out or new[g][k] == v, (g, k, v, new[g][k], left)
        ends = shown["path"] or wired
        assert all(new["path"][k] == v for k, v in ends.items() if v is not None and (k == "mode" or ends["mode"] == "Mixed"))
        assert shown["source"] in (None, new["dac"]["source"])
        if new["dac"]["source"] == "Test files":
            assert new["dac"]["output"] == ((shown["dacOutput"] if shown["path"] else None) or ctl._dac_end(ends))
        _never_louder(s, new, set(flat) | {("session", "ceiling"), ("path", "pad"), ("dac", "level")})
        gone = {"dac.capture", "analyzer.rate", "analyzer.capture384", "path.mode", "path.out", "path.in", "dac.output"}
        whole, part = whole + (not set(out) - gone), part + bool(set(out) - gone)
    assert whole > 40 and part > 40, (whole, part)


def test_a_templates_retired_settings_are_left_out_and_the_project_made(ctl):
    """Keys and choices taken out since the template was saved, and a DAC's sample rate this version does not have with the
    band edge that needs it."""
    ctl.new_project("Here", path={"mode": "Balanced"})
    ctl.new_project("There", {"kind": DACS[0]}, path={"mode": "Balanced"}, template=_tpl(ctl, "Old", {
        "fr": {"gate": "On", "gateMs": 5.0, "view": "Waterfall", "smooth": "12"}, "imp": {"re": 5.6, "smooth": "12"},
        "dac": {"rate": 64000, "bandEdge": 30000.0, "acquisitionS": 2.0}}))
    s = ctl.settings
    assert (s["fr"]["smooth"], s["imp"]["smooth"], s["fr"]["view"], s["dac"]["rate"], s["dac"]["bandEdge"]) == ("12", "12", "Gain", 48000, 20000.0)
    said = _left(ctl)
    assert all(x in said for x in ("fr.gate", "fr.gateMs", "fr.view: ", "imp.re", "dac.rate: ", "dac.bandEdge: ")) and "6 left out" in said


# -- the wiring answered is never overridden by half a template -------------------------------------------------------------

@pytest.mark.parametrize("kind", ("amp-solid", DACS[0]), ids=("analogue", "dac"))
def test_a_wiring_answered_stands_whole_over_half_a_template(ctl, kind):
    """Mode Mixed with one end only, a mode that is none, an end or a DAC's output alone: the form asks, and the answer is what
    is stored. (Balanced answered, Unbalanced stored would put 6 dB more at the device than confirmed.)"""
    parts = ({"path": {"mode": "Mixed", "out": "Unbalanced"}}, {"path": {"mode": "Mixed", "in": "Unbalanced"}, "dac": {"output": "Unbalanced"}},
             {"path": {"mode": "Sideways", "out": "Unbalanced", "in": "Unbalanced"}}, {"dac": {"output": "Unbalanced", "fullScaleV": 3.0}})
    answers = ({"mode": "Balanced"}, {"mode": "Unbalanced"}, {"mode": "Mixed", "out": "Balanced", "in": "Unbalanced"})
    for i, part in enumerate(parts):
        _tpl(ctl, "Half", part)
        assert next(t for t in ctl.templates() if t["name"] == "Half")["path"] is None
        for j, a in enumerate(answers):
            ctl.new_project(f"P {i} {j}", {"kind": kind}, template="Half", path=a)
            s = ctl.settings
            ends = {"out": "Balanced", "in": "Balanced"} if a["mode"] != "Mixed" else {}
            assert {k: s["path"][k] for k in ("mode", "out", "in")} == {**ends, **a}
            assert s["dac"]["output"] == (a.get("out", a["mode"]) if kind != "amp-solid" else ST.SCHEMA["dac"]["output"].default)
            assert s["dac"]["fullScaleV"] == (3.0 if i == 3 else 0.0)                    # (the rest of the template applies)
            assert ctl.session.data["settings"]["path"]["mode"] == a["mode"]
    # a DAC by the template's own source, in Manual mode
    ctl.new_project("Q", template=_tpl(ctl, "Half", {"dac": {"source": "Test files", "output": "Unbalanced"}}), path={"mode": "Balanced"})
    assert ctl.settings["dac"]["output"] == "Balanced"
    # a script that sends no wiring: as before, the template's half over the wiring in force
    ctl.new_project("R", path={"mode": "Balanced"})
    ctl.new_project("S", template=_tpl(ctl, "Half", {"path": {"mode": "Unbalanced"}}))
    assert ctl.settings["path"]["mode"] == "Unbalanced"


WHOLE = [({"path": {"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"}, "dac": {"source": "Test files"}}, "Unbalanced", "Balanced"),
         ({"path": {"mode": "Unbalanced"}, "dac": {"source": "Test files"}}, "Unbalanced", "Unbalanced"),
         ({"path": {"mode": "Unbalanced"}}, "Unbalanced", "Unbalanced"),
         ({"path": {"mode": "Unbalanced"}, "dac": {"output": "Balanced"}}, "Balanced", "Unbalanced")]


@pytest.mark.parametrize("tpl,out,inn", WHOLE, ids=("mixed", "one word", "no source", "no source, its output"))
def test_a_dacs_wiring_from_a_template_is_stored_as_the_form_shows_it(app, tpl, out, inn):  # noqa: F811
    """A template with a whole wiring and no dac.output: the DAC's outputs are the wiring's first end, whatever the last
    project's were."""
    c, ctl_, tmp = app
    ctl_.new_project("Last", {"kind": DACS[0]}, path={"mode": "Unbalanced" if out == "Balanced" else "Balanced"})
    _tpl(ctl_, "Whole", tpl)
    got = _form(app, "QA.S.ui.wKind = '%s'; QA.S.ui.wTemplate = 'Whole'; out.f = look(); await act('project-new');" % DACS[0])
    said = got["f"]["text"]
    assert got["f"]["offered"] == 0 and got["posts"][0][1].get("path") is None
    if out == inn:
        assert f"{out}, from the template" in said
    else:
        assert "Mixed, from the template" in said and f"DUT output configuration: {out} Analyzer input configuration: {inn}" in said
    body = got["posts"][0][1]
    ctl_.new_project(body["name"], body["fields"], template=body["template"])
    s = ctl_.settings
    assert s["dac"]["source"] == "Test files" and (s["dac"]["output"], ST.wiring(s["path"])["in"].capitalize()) == (out, inn)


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
    assert {("imp", "cin"), ("zout", "cin")} <= {(g, k) for g, kv in was.items() for k in kv}     # (the last cable's capacitance)
    assert "frCorrection" not in ctl.settings and "speaker" not in ctl.settings
    assert not any(k in ctl.session.data["settings"] for k in ("frCorrection", "speaker"))
    s = ctl.settings
    assert (s["path"]["pad"], s["path"]["extL"], s["path"]["extR"], s["dac"]["fullScaleV"], s["dac"]["supply"]) == (0.0, 0.0, 0.0, 0.0, "")
    # how to measure is taken over, and the Generator level limit starts where it did
    assert (s["thd"]["freq"], s["thd"]["level"], s["path"]["chan"], s["noise"]["weight"]) == (997.0, -12.0, "Left", "A")
    assert s["session"]["ceiling"] == ST.CEILING_DBV and s["limits"]["on"] is False


def test_an_imported_loudspeaker_is_not_asked_for_with_nothing_imported(ctl):
    """Loudspeaker load model “Imported” refers to the loudspeaker's data, which is not taken over; the simulated ones are a
    page's own setting. Nor from a template, which doesn't hold the data."""
    _last(ctl)
    ctl.patch_settings({"zout": {"spk": "Imported", "nominal": 4.0}})
    ctl.save_template("With a loudspeaker")
    ctl.new_project("Next", path={"mode": "Balanced"})
    assert "speaker" not in ctl.settings and (ctl.settings["zout"]["spk"], ctl.settings["zout"]["nominal"]) == ("Off", 4.0)
    ctl.new_project("From it", template="With a loudspeaker")
    assert "speaker" not in ctl.settings and ctl.settings["zout"]["spk"] == "Off"
    ctl.patch_settings({"zout": {"spk": "Simulated 4 Ω"}})
    ctl.new_project("After it", path={"mode": "Balanced"})
    assert ctl.settings["zout"]["spk"] == "Simulated 4 Ω"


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
                                  {"mode": "Balanced", "out": "Unbalanced"}, {"mode": "Unbalanced", "in": "Balanced"},
                                  {"mode": "Unbalanced", "out": "Unbalanced", "in": "Unbalanced"},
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


def test_one_press_makes_one_project_and_the_form_is_then_empty(app):  # noqa: F811
    """A second press while the first is on its way does nothing; refused, the form is as it was and can be pressed again."""
    def setup(k):
        k.new_project("Whole", path={"mode": "Balanced"})
        k.save_template("Whole")
        k.store.save_template("Part", {"format": "qa403-setup", "settings": {"thd": {"level": -3.0}}})
    got = _form(app, """
      var gates = [], made = function (p, b) { posts.push([p, JSON.parse(JSON.stringify(b))]); return new Promise(function (ok, no) { gates.push([ok, no]); }); };
      QA.post = made; QA.fail = function () {};
      QA.S.ui.wTemplate = 'Part'; act('new-wiring', { key: 'mode', v: 'Balanced' });
      var a = act('project-new'), b = act('project-new'); await b; out.pressed = posts.length;
      gates[0][1](Object.assign(new Error('no'), { code: 'project_exists' })); await a; out.refused = [look().on, QA.S.ui.wTemplate, QA.S.ui.wName];
      var c = act('project-new'); act('project-new'); out.again = posts.length;
      gates[1][0]({ project: { name: 'Next' } }); await c;
      out.after = look(); out.left = [QA.S.ui.wName, QA.S.ui.wTemplate, QA.S.ui.wWired, QA.S.ui.wKind];""", setup)
    assert got["pressed"] == 1 and got["refused"] == [["mode:Balanced"], "Part", "Next"] and got["again"] == 2
    assert got["posts"][1][1] == {"name": "Next", "path": {"mode": "Balanced"}, "template": "Part"}
    assert got["left"] == ["", "", None, ""] and got["after"]["on"] == [] and got["after"]["offered"] == 3
    assert 'selected>The template' not in got["after"]["html"] and not got["after"]["name"] and got["after"]["err"] is None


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
