"""The hookup drawn from the hookup's own parts: GET /hookup (and GET /state's hookup) carries a description of the
wiring made from the very parts its key and its checks are made from, so the drawing can never show a connection the
confirmation does not name, and two set-ups with the same key always draw the same. Every analogue case (single-ended,
balanced, mixed, one channel, a load, a pad, a gain before the inputs, a loopback, the impedance jig) and the DAC's
(unbalanced or balanced outputs, into unbalanced or balanced inputs, this computer or a player)."""
import copy
import re

import pytest

from app import hookupdraw as HD
from app import settings as ST
from app.controller import Controller
from app.store import Store

DEVICE = "sim-sharp-filter"                          # the demo's first simulated DAC

ANALOGUE = [
    {"path": {"mode": "Balanced"}},
    {"path": {"mode": "Unbalanced"}},
    {"path": {"mode": "Mixed", "out": "Balanced", "in": "Unbalanced"}},
    {"path": {"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"}},
    {"path": {"mode": "Unbalanced", "chan": "Left"}},
    {"path": {"mode": "Balanced", "chan": "Right"}},
    {"path": {"mode": "Unbalanced", "pad": 20}},
    {"path": {"mode": "Unbalanced", "extL": 20, "extR": -6}},
    {"path": {"mode": "Unbalanced"}, "session": {"load": 8, "loadWatts": 10}},
    {"path": {"mode": "Unbalanced"}, "session": {"dut": "none"}},
    {"path": {"mode": "Balanced", "chan": "Left"}, "session": {"dut": "none"}},
    {"session": {"dut": "jig", "device": "A 10 µF capacitor", "rs": 100}},
]
DAC = [
    {"path": {"mode": "Unbalanced"}, "dac": {"source": "Audio device", "device": DEVICE, "output": "Unbalanced"}},
    {"path": {"mode": "Balanced"}, "dac": {"source": "Audio device", "device": DEVICE, "output": "Unbalanced"}},
    {"path": {"mode": "Balanced"}, "dac": {"source": "Audio device", "device": DEVICE, "output": "Balanced"}},
    {"path": {"mode": "Unbalanced"}, "dac": {"source": "Test files", "player": "I play them"}},
    {"path": {"mode": "Unbalanced"}, "dac": {"source": "Test files", "player": "This computer"}},
]


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Hookup drawing", {"dut": "device", "device": "Line stage"})
    yield c
    c.shutdown()


def _set(ctl, patch):
    ctl.patch_settings(patch)
    return ctl.hookup_info()


def _norm(text: str) -> str:
    return text.replace("−", "-").replace("ohm", "Ω")


def _pins(d):
    return {p["id"]: p for b in d["blocks"] for p in b["pins"]}


def test_the_hookup_carries_its_drawing_and_the_state_too(ctl):
    hk = ctl.hookup_info()
    d = hk["drawing"]
    assert [b["id"] for b in d["blocks"]] == ["out", "dev", "in"] and d["leads"] and d["label"].endswith(".")
    assert ctl.state()["hookup"]["drawing"] == d


@pytest.mark.parametrize("patch", ANALOGUE + DAC)
def test_the_drawing_is_made_from_the_parts_the_key_and_checks_are_made_from(ctl, patch):
    hk = _set(ctl, patch)
    s = ctl.settings
    if ST.dac_digital(s):
        p = Controller._dac_hookup_parts(s)
        assert hk["drawing"] == HD.dac(p, Controller._dac_shown_name(p))
    else:
        assert hk["drawing"] == HD.analogue(Controller._hookup_parts(s))
    # what the key doesn't hold never changes the drawing: settings that leave the key as it is draw the same
    key = hk["key"]
    ctl.patch_settings({"thd": {"fft": 8192}, "session": {"operator": "Sam", "tubes": "2 x 6SN7"}})
    again = ctl.hookup_info()
    assert again["key"] == key and again["drawing"] == hk["drawing"]


@pytest.mark.parametrize("patch", ANALOGUE + DAC)
def test_every_connection_drawn_is_one_the_checks_name(ctl, patch):
    hk = _set(ctl, patch)
    d, said = hk["drawing"], _norm(" ".join(hk["checks"]))
    pins = _pins(d)
    if d.get("notDrawn"):                     # a wiring not drawn: the checks carry it, and the drawing says so
        assert not d["leads"] and "checks below" in d["notDrawn"]
        return
    for x in d["leads"]:
        # source, destination and the lead's channel agree: a lead never crosses from one channel to the other in
        # the hookup as confirmed (a left/right reversal fails here)
        assert pins[x["from"]]["ch"] == pins[x["to"]]["ch"] == x["ch"], x
        tgt = pins[x["to"]]
        if tgt["id"].startswith("IN "):
            pin = _norm(tgt["id"])
            leg = pin[-1]
            # the pin itself, or its pair named whole ("IN L+ and IN L-", "across IN L+ and IN L-")
            assert pin in said or (leg == "+" and pin[:-1] in said), (pin, said)
        if x["mark"] and "pad" in x["mark"]:
            assert "attenuator of" in said
        if x["mark"] and " before IN " in x["mark"]:
            assert "Between the device and IN L" in said
    for p in pins.values():
        if p["state"] == "cap" and p["id"].startswith("IN "):
            named = _norm(p["id"]) in said and "terminator" in said
            assert named or "Any unused input pair is terminated on both legs" in said, (p["id"], said)
        if p["id"].startswith("IN ") and p["state"] in ("used", "listens"):
            assert any(x["to"] == p["id"] for x in d["leads"]), p          # used only where a lead reaches it
    loads = [b["sub"] for b in d["blocks"] if b["id"] == "dev" and "load on each output" in b["sub"]]
    assert bool(loads) == ("ohm load across it" in " ".join(hk["checks"]))


def test_a_dac_is_drawn_as_a_whole_chain_with_the_analyzer_s_outputs_apart(ctl):
    hk = _set(ctl, DAC[0])
    d = hk["drawing"]
    assert [b["id"] for b in d["blocks"]] == ["src", "dac", "in"]
    # (what plays the codes reaches the DAC by a digital link whose connector the program doesn't know)
    assert d["blocks"][0]["title"] == "This computer" and d["links"] == [{"from": "src", "to": "dac", "label": "digital"}]
    assert d["blocks"][1]["title"] == "Sharp-filter DAC" and d["blocks"][1]["sub"] == "unbalanced outputs"
    assert [(x["from"], x["to"]) for x in d["leads"]] == [("dac:L", "IN L+"), ("dac:R", "IN R+")]
    pins = _pins(d)
    assert pins["IN L−"]["state"] == "cap" and pins["IN R−"]["state"] == "cap"
    assert d["apart"] == [{"title": "QA403 outputs", "sub": "OUT L±, R±: leave unconnected"}]
    # a person's own player: the chain starts there, by a digital lead
    d = _set(ctl, DAC[3])["drawing"]
    assert d["blocks"][0]["title"] == "Your player" and d["links"][0]["label"] == "digital"
    assert "file" not in repr(d).lower()


def test_the_dac_s_first_check_names_the_pins_and_the_caps_it_is_drawn_with(ctl):
    first = _norm(_set(ctl, DAC[0])["checks"][0])
    assert "left to IN L+, right to IN R+" in first and "50 Ω terminator on IN L- and another on IN R-" in first
    assert "nothing is connected to the analyzer's outputs" in first
    first = _norm(_set(ctl, DAC[1])["checks"][0])
    assert "its return (the shield) on IN L-" in first and "terminator" not in first
    first = _norm(_set(ctl, DAC[2])["checks"][0])
    assert "left across IN L+ and IN L-, right across IN R+ and IN R-" in first


def test_a_bench_change_is_drawn_as_the_state_to_reach_with_the_change_marked(ctl):
    _set(ctl, {"path": {"mode": "Unbalanced"}, "session": {"load": 8}})
    s = copy.deepcopy(ctl.settings)
    base = Controller.hookup_drawing_of(s)
    assert not any(x["changed"] for x in base["leads"])
    swapped = Controller.hookup_drawing_of(s, {"swap": True})
    assert {(x["from"], x["to"]) for x in swapped["leads"] if x["to"].startswith("IN")} == {("dev:oL", "IN R+"), ("dev:oR", "IN L+")}
    assert all(x["changed"] for x in swapped["leads"] if x["to"].startswith("IN"))
    four = Controller.hookup_drawing_of(s, {"load": 4})
    dev = next(b for b in four["blocks"] if b["id"] == "dev")
    assert dev["changed"] and dev["sub"].startswith("4 Ω load")
    series = Controller.hookup_drawing_of(s, {"series": 100})
    assert all(x["mark"] == "100 Ω in series" and x["changed"] for x in series["leads"] if x["from"].startswith("OUT"))
    # the common-mode tee into a device: its ground to the analyzer's shell isn't drawn, so the tee is said
    tee = Controller.hookup_drawing_of(s, {"imbalance": "+"})
    assert tee["notDrawn"] == HD.TEE_DEVICE_WORDS
    loop = Controller.hookup_drawing_of(dict(s, session=dict(s["session"], dut="none")), {"imbalance": "+"})
    assert [x["to"] for x in loop["leads"] if x["from"] == "OUT L+"] == ["IN L+", "IN L−"]
    assert next(x for x in loop["leads"] if x["to"] == "IN L+")["mark"] == "10 Ω"
    shorted = Controller.hookup_drawing_of(s, {"shorted": True})
    assert not shorted["leads"] and all(p["state"] == "short" for p in _pins(shorted).values())
    # the swap of a DAC's leads, as the AES17 recipe asks for
    _set(ctl, DAC[0])
    d = Controller.hookup_drawing_of(ctl.settings, {"swap": True})
    assert [(x["from"], x["to"], x["changed"]) for x in d["leads"]] == [("dac:L", "IN R+", True), ("dac:R", "IN L+", True)]


def test_no_text_in_a_drawing_names_a_file_a_part_code_or_a_clause(ctl):
    for patch in ANALOGUE + DAC:
        d = _set(ctl, patch)["drawing"]
        words = repr(d)
        assert not re.search(r"\.wav|file|\(\d+\.\d+|\bt\d+\b|AES17", words, re.I), words


def test_noise_and_hum_draws_its_own_wiring_the_device_s_inputs_terminated(ctl):
    hk = _set(ctl, {"path": {"mode": "Unbalanced"}, "session": {"load": 8}, "noise": {"input": "Terminated"}})
    d = hk["drawings"]["noise"]
    pins = _pins(d)
    assert [b["id"] for b in d["blocks"]] == ["dev", "in"] and pins["dev:iL"]["state"] == "term"
    assert not any(x["from"].startswith("OUT") for x in d["leads"])          # nothing from the analyzer's outputs
    assert {(x["from"], x["to"]) for x in d["leads"]} == {("dev:oL", "IN L+"), ("dev:oR", "IN R+")}
    assert d["apart"][0]["title"] == "QA403 outputs"
    assert _set(ctl, {"session": {"dut": "none"}})["drawings"] == {}          # a loopback: the hookup's own drawing


def test_the_characterisation_draws_its_own_wiring_whatever_the_project_s(ctl):
    _set(ctl, {"path": {"mode": "Balanced"}})                                 # a balanced project
    steps = {st["key"]: st["drawing"] for st in ctl.characterisation()["steps"]}
    assert set(steps) == {"shorted", "loopback", "rate-wait", "swap", "polarity"}
    shorted = _pins(steps["shorted"])
    assert not steps["shorted"]["leads"] and all(shorted[f"IN {c}{leg}"]["state"] == "short" for c in "LR" for leg in "+−")
    # the swap: unbalanced leads crossed, whatever the project's wiring; shorting caps on IN L− and IN R−
    sw = steps["swap"]
    assert [(x["from"], x["to"], x["changed"]) for x in sw["leads"]] == [("OUT L+", "IN R+", True), ("OUT R+", "IN L+", True)]
    assert _pins(sw)["IN L−"]["state"] == "short" and _pins(sw)["OUT L−"]["state"] == "open"
    assert not steps["polarity"]["leads"] and "leave unconnected" in steps["polarity"]["apart"][0]["sub"]
    bal = HD.characterisation("baseline-balanced")
    assert len(bal["leads"]) == 4 and all(x["changed"] for x in bal["leads"])
