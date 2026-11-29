"""The drawing is the truth of the wiring or it is not drawn: each lead by its source, its destination and its kind,
each input's state from the leads that really reach it; an attenuator on every leg it is in, kept through the
common-mode tee; a gain or divider before an input on the lead that reaches that input, in every branch; hot and
return apart; a one-channel swap's caps and listening input where the leads end; Noise & hum's own input condition; a
loopback between balanced and unbalanced not drawn, said so; no connector named that the program doesn't know."""
import pytest

from app import hookupdraw as HD
from app.controller import Controller
from app.store import Store

M = "−"
DEVICE = "sim-sharp-filter"


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Truth", {"dut": "device", "device": "Line stage"})
    yield c
    c.shutdown()


def _d(ctl, patch, bench=None):
    ctl.patch_settings(patch)
    return Controller.hookup_drawing_of(ctl.settings, bench)


def _leads(d):
    return {(x["from"], x["to"], x["kind"]): x for x in d["leads"]}


def _state(d):
    return {p["id"]: p["state"] for b in d["blocks"] for p in b["pins"]}


def test_an_attenuator_is_on_every_leg_it_is_in_and_stays_through_the_tee_and_the_imbalance(ctl):
    d = _d(ctl, {"path": {"mode": "Balanced", "pad": 20}})
    marks = {(x["from"], x["to"]): x["mark"] for x in d["leads"] if x["from"].startswith("OUT")}
    assert marks == {(f"OUT {c}{leg}", f"dev:i{c}{leg}"): f"{M}20 dB pad" for c in "LR" for leg in ("+", M)}
    # the common-mode tee with an attenuator: the pad after the tee in each cable, and the device's ground to the
    # shell, are said, not drawn; without one, the tee on a loopback is drawn
    for bench in ({"tee": True}, {"imbalance": M}):
        tee = Controller.hookup_drawing_of(ctl.settings, bench)
        assert tee["notDrawn"].startswith(f"with the {M}20 dB pad, the tee goes on the analyzer's output and a {M}20 dB pad "
                                          "in each cable from the tee to the device")
    ctl.patch_settings({"session": {"dut": "none"}, "path": {"pad": 0}})
    imb = Controller.hookup_drawing_of(ctl.settings, {"imbalance": M})
    got = {x["to"]: x["mark"] for x in imb["leads"] if x["from"] == "OUT L+"}
    assert got == {"IN L+": None, f"IN L{M}": "10 Ω"}


@pytest.mark.parametrize("patch", [
    {"session": {"dut": "device"}},
    {"session": {"dut": "none"}},
    {"session": {"dut": "jig", "device": "A part", "rs": 100}},
])
def test_a_gain_or_divider_before_an_input_is_on_the_lead_that_reaches_it_in_every_branch(ctl, patch):
    d = _d(ctl, dict(patch, path={"mode": "Unbalanced", "extL": -20, "extR": 6}))
    into = {x["to"]: x["mark"] for x in d["leads"] if x["to"].startswith("IN ")}
    assert into["IN L+"].endswith(f"{M}20 dB before IN L") and into["IN R+"].endswith("+6 dB before IN R")
    if patch["session"]["dut"] == "device":
        ctl.patch_settings({"noise": {"input": "Shorted"}})
        noise = ctl.hookup_info()["drawings"]["noise"]
        assert {x["to"]: x["mark"] for x in noise["leads"]}["IN L+"] == f"{M}20 dB before IN L"


def test_a_one_channel_swap_caps_and_listens_where_the_leads_end(ctl):
    d = _d(ctl, {"session": {"dut": "none"}, "path": {"mode": "Unbalanced", "chan": "Left", "extL": 10}}, {"swap": True})
    assert set(_leads(d)) == {("OUT L+", "IN R+", "signal")}
    st = _state(d)
    assert st["IN R+"] == "used" and st["IN L+"] == "cap" and st[f"IN L{M}"] == "cap" and st[f"IN R{M}"] == "cap"
    assert d["leads"][0]["mark"] is None                                   # IN R has no gain before it: IN L's isn't drawn there
    d = _d(ctl, {"session": {"dut": "device"}, "path": {"mode": "Unbalanced", "chan": "Left", "extL": 10, "extR": 0}}, {"swap": True})
    leads = _leads(d)
    assert ("dev:oL", "IN R+", "signal") in leads and ("dev:oR", "IN L+", "idle") in leads
    st = _state(d)
    assert st["IN R+"] == "used" and st["IN L+"] == "listens" and st["dev:iR"] == "idle"
    assert leads[("dev:oR", "IN L+", "idle")]["mark"] == "+10 dB before IN L" and leads[("dev:oL", "IN R+", "signal")]["mark"] is None


def test_hot_and_return_apart_and_a_mixed_loopback_not_drawn(ctl):
    d = _d(ctl, {"path": {"mode": "Balanced"}, "dac": {"source": "Audio device", "device": DEVICE, "output": "Unbalanced"}})
    assert set(_leads(d)) == {("dac:L", "IN L+", "signal"), ("dac:Ls", f"IN L{M}", "return"),
                              ("dac:R", "IN R+", "signal"), ("dac:Rs", f"IN R{M}", "return")}
    labels = {p["id"]: p["label"] for b in d["blocks"] for p in b["pins"]}
    assert labels["dac:L"] == "OUT L centre" and labels["dac:Ls"] == "OUT L shield"
    ctl.patch_settings({"dac": {"source": "Analyzer outputs"}})
    for mode in ({"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"}, {"mode": "Mixed", "out": "Balanced", "in": "Unbalanced"}):
        d = _d(ctl, {"session": {"dut": "none"}, "path": mode})
        assert d["notDrawn"] and not d["blocks"] and "is cabled: OUT L+" in d["notDrawn"] and "to IN L+, the cable's shell its return" in d["notDrawn"]


def test_noise_and_hum_draws_the_device_s_input_as_its_reading_has_it(ctl):
    ctl.patch_settings({"path": {"mode": "Unbalanced"}})
    for inp, word in (("Shorted", "shorted to its shell"), ("Terminated", "600 Ω to its shell")):
        ctl.patch_settings({"noise": {"input": inp, "inputOhms": 600}})
        d = ctl.hookup_info()["drawings"]["noise"]
        lab = {p["id"]: p["label"] for b in d["blocks"] for p in b["pins"]}
        assert lab["dev:iL"] == f"in L · {word}" and d["apart"][0]["sub"] == "nothing on them for this reading"
        assert not any(x["from"].startswith("OUT") for x in d["leads"])
    ctl.patch_settings({"noise": {"input": "Generator, silent"}})
    d = ctl.hookup_info()["drawings"]["noise"]
    assert ("OUT L+", "dev:iL", "signal") in _leads(d) and d["blocks"][0]["sub"].endswith("connected, silent for this reading")
    ctl.patch_settings({"noise": {"input": "Not stated"}})
    assert ctl.hookup_info()["drawings"]["noise"]["notDrawn"] == HD.NOISE_UNSTATED_WORDS


def test_no_connector_is_named_that_the_program_does_not_know(ctl):
    d = _d(ctl, {"path": {"mode": "Unbalanced"}, "dac": {"source": "Audio device", "device": DEVICE}})
    words = repr(d)
    assert "USB" not in words and "RCA" not in words and "XLR" not in words
    assert d["links"][0]["label"] == "digital" and d["blocks"][1]["sub"] == "unbalanced outputs"


def test_the_steps_of_a_swap_are_made_from_its_pins_returns_and_caps_included(ctl):
    before = _d(ctl, {"path": {"mode": "Balanced"}, "dac": {"source": "Audio device", "device": DEVICE, "output": "Unbalanced"}})
    after = Controller.hookup_drawing_of(ctl.settings, {"swap": True})
    steps = HD.moves(before, after, "the DAC's")
    assert steps[0] == f"Unplug the DAC's leads from IN L+, IN L{M}, IN R+ and IN R{M}."
    assert "Connect Sharp-filter DAC's OUT L centre to IN R+." in steps
    assert f"Connect Sharp-filter DAC's OUT L shield (its return) to IN R{M}." in steps
    before = _d(ctl, {"path": {"mode": "Unbalanced"}})
    after = Controller.hookup_drawing_of(ctl.settings, {"swap": True})
    assert HD.moves(before, after, "the DAC's")[-1] == f"Leave the 50 Ω caps on IN L{M} and IN R{M}."


def test_the_characterisation_s_baseline_draws_its_loopback_as_what_changes():
    assert all(x["changed"] for x in HD.characterisation("baseline")["leads"])
