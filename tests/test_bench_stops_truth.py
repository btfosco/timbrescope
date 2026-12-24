"""Every stop at the bench says and draws the bench as it really is before its Continue and as that Continue leaves it,
through the paths that make them (a recipe's step set up, a measurement's own stop, the characterisation's job, the
hookup the window draws): a step that changes the wiring and the load stops for both; a wiring change with a swap or a
short asks for each in its place; the second load is rated for the most it can take; the common-mode tee keeps the
attenuator after it, on each leg; a gain or divider before the inputs is on every lead it reaches, a DAC's too, and in
its checks and key; the caps of a one-channel swap come off and go on in order; a terminated balanced input has one
resistor across its pair; the one-line words are the banner's, in its order; a replayed track says what happened; the
file played stays on this computer; the characterisation's steps follow the stages run."""
import json
import re
import threading
import time

import pytest

from app import characterise as CH
from app import cmrr as CM
from app import dacsource as DS
from app import hookupdraw as HD
from app import zout as ZO
from app.controller import Controller, Job
from app.store import Store
from qa403.fake import FakeAnalyzer
from conftest import run_native_dir  # noqa: E402

M = "−"
DEVICE = "sim-sharp-filter"


def controller(tmp_path, **fake_kw):
    make = (lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw)) if fake_kw else None
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, fake_factory=make)
    c.new_project("Bench")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    return c


def confirm(c, by="test"):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by=by)


def through(c, job, limit=40):
    asked = []
    for _ in range(limit):
        j = c.wait_job(job["id"], 90)
        if j["state"] != "waiting":
            return j, asked
        asked.append(dict(j["prompt"]))
        note = j["prompt"].get("note")
        choice = (j["prompt"].get("choices") or [{}])[-1].get("id")
        if choice:
            c.continue_job(j["id"], by="the test", choice=choice)
        else:
            c.continue_job(j["id"], by="the test", answer="noted" if note else None)
    raise AssertionError("the job never ended")


def device(tmp_path, **settings):
    from qa403.dut import OutputStage
    stage = OutputStage(r_ohm=2.0, l_h=0.0, load_ohm=32.0)
    c = controller(tmp_path, dut_gain_db=6.0, dut_out=stage)
    c.patch_settings(dict({"session": {"dut": "device", "device": "Test device", "load": 32.0}}, **settings))
    c._demo_stage = stage
    confirm(c)
    return c


def _thd(name, path=None, **more):
    st = {"name": name, "meas": "thd", "base": "defaults", "limit": False,
          "settings": {"thd": {"drive": "Generator", "level": -20.0, "fft": 8192}}}
    if path is not None:
        st["settings"]["path"] = path
    st.update(more)
    return st


def _said(p):
    """A prompt's `text` is its banner flattened: the head, what to know first, each step, the notes, what is done once
    Continue is pressed, what is read next; each there once, in that order. True, or an AssertionError saying what."""
    text, at = p["text"], 0
    head = p.get("head") if p.get("head") not in Controller.HEADS_IN_PLACE else None    # (a stand-in says nothing)
    parts = [head] + list(p.get("caution") or []) + list(p.get("steps") or []) + list(p.get("notes") or []) \
        + list(p.get("after") or []) + [p.get("reads")]
    for x in [x for x in parts if x]:
        probe = x[1:].rstrip(".:")                                   # (its first letter may be raised, its stop dropped)
        k = text.find(probe, at)
        assert k >= 0, (probe, text)
        want = sum(str(y).count(probe) for y in parts if y)          # (a head a step begins with is in both)
        assert text.count(probe) == want or len(probe) < 12, ("said more than once", probe, text)
        at = k + len(probe)
    return True


# --- a wiring change and a load change in one step -----------------------------------------------------------------

@pytest.mark.parametrize("path", [{"chan": "Left"}, {"pad": 20.0}])
def test_a_step_that_changes_the_wiring_and_the_load_stops_for_both_and_the_load_follows(tmp_path, path):
    c = device(tmp_path)
    rid = c.save_recipe({"name": "Wired and loaded", "session": {"dut": "device"},
                         "steps": [_thd("As it is"), dict(_thd("Rewired, 16 ohms", path), load=16.0)]})["id"]
    j, asked = through(c, c.run_recipe(rid, show=False))
    assert j["state"] == "done", (j.get("error"), j["recipe"].get("note"))
    assert [(a["step"], a["recipeStep"]) for a in asked] == [("wiring", 1), ("load", 1)], asked
    load = asked[1]
    assert load["load"] == 16.0 and any("rated for" in x for x in load["caution"]), load
    assert _said(load)
    assert c.run_record(j["runIds"][-1])["settings"]["session"]["load"] == 16.0
    assert c.get_settings()["session"]["load"] == 32.0               # the Project page as before the run
    c.shutdown()


@pytest.mark.parametrize("bench", ["swap", "swapBack"])
@pytest.mark.parametrize("other", [{"settings": {"path": {"pad": 20.0}}}, {"load": 16.0}])
def test_a_cable_swap_is_a_step_of_its_own(bench, other):
    from app import recipes as RC
    st = dict(_thd("Crossed"), ask="Swap the leads at the analyzer's inputs.", bench=bench)
    st = dict(st, **{k: (dict(st["settings"], **v) if k == "settings" else v) for k, v in other.items()})
    with pytest.raises(RC.RecipeError) as e:
        RC.check({"name": "Swap and more", "steps": [_thd("As it is"), st]})
    assert "a cable swap is a step of its own: put the wiring or load change in the step before it" in str(e.value)
    assert e.value.field == "bench"


# what main (0.4.0) asks for these, stop by stop: one stop for the wiring change, the step's ask in it
AS_ON_MAIN = [
    ("rewired, an ask", [_thd("As it is"), _thd("Rewired", {"pad": 20.0}, ask="Mute the amplifier first.\nFit the attenuator.")],
     [("wiring", 1)]),
    ("rewired, shorted", [_thd("As it is"),
                          {"name": "Shorted", "meas": "noise", "limit": False,
                           "ask": "Short the device's inputs:\nMute the amplifier first.\nShort each input.",
                           "settings": {"noise": {"input": "Shorted", "fft": 8192, "avg": 1}, "path": {"chan": "Left"}}}],
     [("wiring", 1)]),
    ("rewired, terminated", [_thd("As it is"),
                             {"name": "Terminated", "meas": "noise", "limit": False, "ask": "Fit a 600 ohm resistor across each input.",
                              "settings": {"noise": {"input": "Terminated", "inputOhms": 600, "fft": 8192, "avg": 1},
                                           "path": {"pad": 20.0}}}],
     [("wiring", 1)]),
]


@pytest.mark.parametrize("name,steps,stops", AS_ON_MAIN, ids=[x[0] for x in AS_ON_MAIN])
def test_a_wiring_change_with_an_ask_is_one_stop_the_recipe_s_words_first(tmp_path, name, steps, stops):
    c = device(tmp_path)
    rid = c.save_recipe({"name": name, "session": {"dut": "device"}, "steps": steps})["id"]
    j, asked = through(c, c.run_recipe(rid, show=False))
    assert j["state"] == "done", (j.get("error"), j["recipe"].get("note"))
    assert [(a["step"], a["recipeStep"]) for a in asked] == stops and [a["n"] for a in asked] == list(range(1, len(stops) + 1))
    w = asked[0]
    own = [x for x in steps[1]["ask"].split("\n") if not x.endswith(":")]
    assert w["steps"][:len(own)] == own, w["steps"]                        # the recipe's own words first ...
    assert w["steps"][len(own)].startswith("Change the wiring for this step: ")    # ... then the wiring
    assert w["text"].index(own[0]) < w["text"].index("Change the wiring for this step: ")
    quiet = steps[1]["meas"] == "noise"
    drawn = w["drawing"]
    if quiet:                                    # the final state: the device's inputs closed, the outputs off them
        assert not any(x["from"].startswith("OUT ") for x in drawn["leads"]), drawn
        assert any(q["state"] == "term" for b in drawn["blocks"] for q in b["pins"])
    else:
        assert any(x["from"].startswith("OUT ") for x in drawn["leads"])
    c.shutdown()


def test_a_swap_s_own_words_come_above_the_steps_made_from_the_pins_in_the_banner_and_the_text(tmp_path):
    c = device(tmp_path, path={"mode": "Unbalanced"})
    words = "Mute the amplifier before you unplug anything."
    rid = c.save_recipe({"name": "Swap", "session": {"dut": "device"},
                         "steps": [_thd("As it is"), _thd("Crossed", ask=words, bench="swap")]})["id"]
    j, asked = through(c, c.run_recipe(rid, show=False))
    p = next(a for a in asked if a.get("continueLabel") == "Done: cables swapped")
    assert p["caution"] == [words] and p["steps"][0].startswith("Unplug") and "notes" not in p
    assert _said(p) and p["text"].index(words) < p["text"].index(p["steps"][0])
    c.shutdown()


# --- the second load's rating ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("r1,r2,p", [(4, 8, 5.0), (8, 4, 5.0), (8, 16, 1.0), (0, 8, 2.0), (32, 300, 0.01), (10e3, 100e3, 5e-6),
                                     (8, 8.5, 20.0)])
def test_the_second_load_is_rated_for_twice_the_most_it_can_take(r1, r2, p):
    sw = ZO.swap_prompt(r1, r2, p, "amp" if r1 and r1 <= 16 else "line")
    most = p if (r1 <= 0 or r2 < r1) else p * (r2 / r1) ** 2
    said = next(x for x in sw["caution"] if "must be rated for at least" in x)
    m = re.search(r"rated for at least ([\d.]+) (µW|mW|W|kW)", said)
    watts = float(m.group(1)) * {"µW": 1e-6, "mW": 1e-3, "W": 1.0, "kW": 1e3}[m.group(2)]
    assert watts >= 2 * most * 0.995, (said, most)
    text = ZO.swap_text(r1, r2, p, "amp" if r1 and r1 <= 16 else "line")
    assert all(x in text for x in sw["caution"] + sw["steps"])
    if (r1, r2, p) == (4, 8, 5.0):
        assert "rated for at least 40 W" in said and "up to 20 W" in said


@pytest.mark.parametrize("device_kind", ["amp", "line"])
def test_the_load_swap_says_what_the_result_rests_on_the_rating_and_the_sensing_before_the_swap(device_kind):
    sw = ZO.swap_prompt(8, 4, 2.0, device_kind)
    nominal, rating, sensing = sw["caution"]
    assert nominal.startswith("The result uses the loads as given") and "must be rated" in rating
    assert "sensing path reads as output impedance" in sensing and sw["steps"][0].startswith("Swap")
    text = ZO.swap_text(8, 4, 2.0, device_kind)
    assert text.index(nominal) < text.index(rating) < text.index(sensing) < text.index(sw["steps"][0])
    assert sw["bench"] == {"load": 4, "sense": True}


def test_the_load_swap_as_the_app_asks_for_it_draws_the_sensing_left_to_the_words(tmp_path):
    c = device(tmp_path, zout={"load2": 16.0, "pts": "1", "fft": 8192})
    job = c.run("zout")
    j = c.wait_job(job["id"], 60)
    assert j["state"] == "waiting", j
    p = j["prompt"]
    dev = next(b for b in p["drawing"]["blocks"] if b["id"] == "dev")
    assert "sensed at the output terminals, as the words say" in dev["sub"] and dev["sub"].startswith("16 Ω load")
    assert _said(p)
    assert p["text"].index("The result uses the loads") < p["text"].index("must be rated") < p["text"].index(p["steps"][0])
    c.cancel_job(job["id"])
    c.shutdown()


# --- common mode through an attenuator ------------------------------------------------------------------------------

@pytest.mark.parametrize("chan", ["Both", "Left"])
@pytest.mark.parametrize("method", ["Balanced source", "IEC 60268-3, 10 Ω imbalance"])
def test_common_mode_through_an_attenuator_keeps_one_on_each_leg_after_the_tee(tmp_path, chan, method):
    c = device(tmp_path, path={"mode": "Balanced", "chan": chan, "pad": 20.0},
               cmrr={"pts": "1", "fft": 8192, "level": -20.0, "method": method})
    j, asked = through(c, c.run("cmrr"))
    assert j["state"] == "done", j.get("error")
    tee = asked[0]
    assert "a 20 dB attenuator in each cable from the tee to the device" in tee["caution"][0]
    assert "about 0.5 V RMS here" in tee["caution"][0]                    # −20 dBV at the device, +20 dB, half on a leg
    assert "one resistor across them" in tee["caution"][1] and "does not lower this signal" in tee["caution"][1]
    assert all("through its own 20 dB attenuator" in x for x in tee["steps"] if x.startswith("Cable each side"))
    assert tee["drawing"]["notDrawn"] and "a −20 dB pad in each cable from the tee" in tee["drawing"]["notDrawn"]
    assert _said(tee)
    assert "XLR pins" not in tee["text"] and "+ leg (pin 2 on an XLR)" in tee["text"] and "− leg (pin 3 on an XLR)" in tee["text"]
    for imb in asked[1:]:
        assert "attenuator" in " ".join(imb["steps"]), imb["steps"]
        assert imb["caution"] == tee["caution"] and _said(imb)              # the same voltage, the same pad in each cable
    shares = [a["next"]["share"] for a in asked]
    assert shares == [1 / (4 if method.startswith("IEC") else 2)] * len(asked)
    c.shutdown()


# --- a gain or divider before the inputs ----------------------------------------------------------------------------

BRANCHES = [("device", None), ("none", None), ("none", {"tee": True}), ("none", {"imbalance": "+"}),
            ("device", {"noise": {"input": "Generator, silent"}}), ("device", {"noise": {"input": "Shorted"}}), ("jig", None)]


@pytest.mark.parametrize("mode", ["Unbalanced", "Balanced"])
@pytest.mark.parametrize("dut,bench", BRANCHES)
def test_a_gain_before_an_input_is_on_every_lead_that_reaches_it(tmp_path, mode, dut, bench):
    c = controller(tmp_path)
    c.patch_settings({"session": {"dut": dut, "device": "Stage"}, "path": {"mode": mode, "extL": -20.0, "extR": 6.0}})
    d = c.hookup_drawing_of(c.settings, bench)
    reach = [x for x in d["leads"] if x["to"].startswith("IN ") and x["kind"] != "return"]
    assert reach, d
    for x in reach:
        want = f"{M}20 dB before IN L" if x["to"].startswith("IN L") else "+6 dB before IN R"
        assert want in (x["mark"] or ""), x
    if dut == "jig":
        assert any("Between the jig and IN L there is a divider, probe or attenuator of -20 dB" in x
                   for x in c.hookup_info()["checks"])
    c.shutdown()


@pytest.mark.parametrize("mode", ["Unbalanced", "Balanced"])
@pytest.mark.parametrize("output", ["Unbalanced", "Balanced"])
def test_a_dac_behind_a_divider_is_drawn_checked_and_keyed_with_it(tmp_path, mode, output):
    c = controller(tmp_path)
    c.patch_settings({"path": {"mode": mode}, "dac": {"source": "Audio device", "device": DEVICE, "output": output}})
    plain = c.hookup_info()["key"]
    assert "|ext" not in plain                                      # no gain: the key as 0.4.0 wrote it
    confirm(c)
    c.patch_settings({"path": {"extL": -20.0, "extR": -20.0}})
    hk = c.hookup_info()
    assert not hk["confirmed"] and "|ext -20 -20" in hk["key"]       # the confirmation lapses, as an analogue one does
    assert any("and IN L there is a divider, probe or attenuator of -20 dB" in x for x in hk["checks"]), hk["checks"]
    reach = [x for x in hk["drawing"]["leads"] if x["to"].startswith("IN ") and x["kind"] != "return"]
    assert reach and all(f"{M}20 dB before IN " in (x["mark"] or "") for x in reach), reach
    assert "the gain before the inputs, from none to" in c._hookup_key_change_words(plain, hk["key"])
    c.shutdown()


# --- hot and return; the mixed loopback -----------------------------------------------------------------------------

@pytest.mark.parametrize("out_bal", [True, False])
@pytest.mark.parametrize("chan", ["Both", "Left", "Right"])
def test_a_mixed_loopback_is_said_pin_by_pin_for_the_channels_that_play(tmp_path, out_bal, chan):
    c = controller(tmp_path)
    c.patch_settings({"session": {"dut": "none"}, "path": {"mode": "Mixed", "out": "Balanced" if out_bal else "Unbalanced",
                                                           "in": "Unbalanced" if out_bal else "Balanced", "chan": chan}})
    d = c.hookup_info()["drawing"]
    words = d["notDrawn"]
    plays = {"Both": "LR", "Left": "L", "Right": "R"}[chan]
    assert not d["blocks"] and "checks below" not in words
    for ch in "LR":
        if ch in plays:
            src = f"OUT {ch}+ (half the voltage across the pair) to IN {ch}+" if out_bal else f"OUT {ch}+ to IN {ch}+"
            assert src + ", the cable's shell its return" in words and f"nothing on OUT {ch}{M}" in words
            assert f"a 50 Ω cap on IN {ch}{M}" in words
        else:
            assert f"Nothing on OUT {ch}+ and OUT {ch}{M}, 50 Ω caps on IN {ch}+ and IN {ch}{M}" in words
    assert ("half the voltage across the pair" in words) == out_bal
    c.shutdown()


def test_a_straight_unbalanced_loopback_says_the_shell_is_the_return_and_a_device_s_pair_is_named(tmp_path):
    c = controller(tmp_path)
    c.patch_settings({"session": {"dut": "none"}, "path": {"mode": "Unbalanced"}})
    d = c.hookup_drawing_of(c.settings)
    assert all("shell its return" in b["sub"] for b in d["blocks"]), [b["sub"] for b in d["blocks"]]
    c.patch_settings({"session": {"dut": "device"}, "path": {"mode": "Mixed", "out": "Unbalanced", "in": "Balanced"}})
    dev = next(b for b in c.hookup_drawing_of(c.settings)["blocks"] if b["id"] == "dev")
    assert f"each output's hot (+) side to IN+, its common ({M}) side to IN{M}" in dev["sub"]
    c.shutdown()


# --- the one-channel swap's caps -------------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["Unbalanced", "Balanced"])
@pytest.mark.parametrize("chan", ["Left", "Right"])
@pytest.mark.parametrize("bench", ["swap", "swapBack"])
def test_a_one_channel_swap_takes_a_cap_off_connects_then_fits_it_in_that_order(tmp_path, mode, chan, bench):
    c = controller(tmp_path)
    c.patch_settings({"session": {"dut": "none"}, "path": {"mode": mode, "chan": chan}})
    p = c._ask_parts("Swap the lead.", None, "thd", {"bench": bench})
    steps = p["steps"]
    kinds = [s.split()[0] for s in steps]
    assert kinds[:2] == ["Unplug", "Take"] and kinds[-1] == "Fit" or kinds[-1] == "Leave", steps
    assert kinds.index("Take") < kinds.index("Connect") < kinds.index("Fit"), steps
    legs = ("+", M) if mode == "Balanced" else ("+",)
    played = chan[0]
    other = "R" if played == "L" else "L"
    was, will = (played, other) if bench == "swap" else (other, played)
    assert steps[0] == f"Unplug the lead{'s' if len(legs) > 1 else ''} from " + " and ".join(f"IN {was}{x}" for x in legs) + "."
    assert all(f"IN {will}{x}" in steps[1] for x in legs) and steps[1].startswith("Take the 50 Ω cap")
    fit = next(s for s in steps if s.startswith("Fit"))
    assert all(f"IN {was}{x}" in fit for x in legs)
    leave = [s for s in steps if s.startswith("Leave")]
    assert all(f"IN {was}+" not in s and f"IN {will}+" not in s for s in leave), leave       # only caps that stay
    c.shutdown()


# --- Noise & hum's termination ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("how,ohms", [("Terminated", 600.0), ("Terminated", 1e6), ("Shorted", None)])
def test_a_balanced_input_terminated_or_shorted_has_one_part_across_its_pair(tmp_path, how, ohms):
    c = controller(tmp_path)
    c.patch_settings({"session": {"dut": "device", "device": "Stage"}, "path": {"mode": "Balanced"},
                      "noise": dict({"input": how}, **({"inputOhms": ohms} if ohms else {}))})
    d = c.hookup_info()["drawings"]["noise"]
    pins = {q["id"]: q["label"] for b in d["blocks"] for q in b["pins"] if q["id"].startswith("dev:i")}
    for ch in "LR":
        plus, minus = pins[f"dev:i{ch}+"], pins[f"dev:i{ch}{M}"]
        if how == "Shorted":
            assert plus == f"in {ch}+ · short to {ch}{M}" and minus == f"in {ch}{M} · same short"
        else:
            r = "600 Ω" if ohms == 600 else "1 MΩ"
            assert plus == f"in {ch}+ · {r} to {ch}{M}" and minus == f"in {ch}{M} · same resistor"
            assert (plus + minus).count(r) == 1                                  # one resistor, not one a leg
    dev = next(b for b in d["blocks"] if b["id"] == "dev")
    assert ("one short" if how == "Shorted" else "one resistor") + " across each input's + and − legs" in dev["sub"]
    c.shutdown()


def test_noise_and_hum_not_stated_is_said_as_such_not_drawn_as_a_silent_generator(tmp_path):
    c = controller(tmp_path)
    c.patch_settings({"session": {"dut": "device", "device": "Stage"}, "noise": {"input": "Not stated"}})
    d = c.hookup_info()["drawings"]["noise"]
    assert d["notDrawn"] == HD.NOISE_UNSTATED_WORDS and "connected, silent" not in json.dumps(d)
    c.shutdown()


# --- the words of a replayed track; its file --------------------------------------------------------------------------

@pytest.mark.parametrize("kind,detail,want", [
    ("ended", {"reason": "it overloaded the +6 dBV range, and the part would end before its reading one range up could be taken whole"},
     "Track 3, Tone, was heard, but it overloaded the +6 dBV range"),
    ("nothing", {"reason": "no pilot in 20 s of listening"}, "Track 3, Tone, was not heard: no pilot in 20 s of listening"),
    ("header", {"reason": "its symbols were cut short"}, "Track 3, Tone, was heard, but its header was not read: its symbols"),
    ("player", {"reason": "the player stopped"}, "Track 3, Tone, was not heard whole: the player stopped")])
def test_a_replayed_track_says_what_happened_to_it(kind, detail, want):
    e = DS._Again("File 3 was not heard", kind, {}, **detail)
    assert DS._again_words(e, None, 3, "Tone").startswith(want)


@pytest.mark.parametrize("name", ["dsd:unknown", "pcm:zz", "profile2:qq", "pcm:dsd:zz", "zz"])
def test_an_unknown_part_behind_a_prefix_is_the_test_signal(name):
    assert DS._plain_title(name) == "the test signal"


def test_the_file_played_is_in_this_computer_s_log_and_left_out_of_a_bundle(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Files")

    class QA:
        ceiling_dbv = None
        armed_channels = "LR"

        def disarm(self):
            pass

        def arm(self, *a, **k):
            pass
    job = Job("j1", "run", ["thd"])
    with c.lock:
        c.jobs["j1"] = job
    # in the home folder: a bundle puts the home folder as ~, and would keep the rest of the path but for its own rule
    import os
    where = os.path.join(os.path.expanduser("~"), "Music", "private", "0001-ratecheck.wav")

    def wait():
        try:
            c._pause(job, QA(), "unbalanced", "Play track 1, Rate check, on the player now",
                     {"file": where, "number": 1, "name": "ratecheck", "head": "play track 1 on your player",
                      "steps": ["Play track 1, Rate check, on your player."]}, rearm=False)
        except Exception:                              # noqa: BLE001  (the Stop below ends the wait)
            pass
    t = threading.Thread(target=wait)
    t.start()
    end = time.monotonic() + 5
    while job.state != "waiting" and time.monotonic() < end:
        time.sleep(0.01)
    job.cancel.set()
    t.join(5)
    for h in c._file_log.handlers if hasattr(c._file_log, "handlers") else []:
        h.flush()
    local = (tmp_path / "cfg" / "events.log").read_text(encoding="utf-8")
    assert where in local                                        # this computer's own log keeps it
    assert all(where not in json.dumps(e) for e in c.log(everything=True))
    import zipfile
    out = c.diagnostics_bundle()
    with zipfile.ZipFile(out["path"]) as z:
        text = "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())
    assert "0001-ratecheck" not in text
    c.shutdown()


# --- the characterisation's steps follow the stages run -----------------------------------------------------------------

def _char(tmp_path, monkeypatch):
    import dac.native as N
    monkeypatch.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    monkeypatch.setattr(CH, "CHAR_RATES", (48000,))
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    c.qa.settle_s = 0.0
    hk = next(x for x in c.characterisation()["sheet"]["levels"] if x["dbv"] == 0.0)["hookup"]
    return c, {"key": hk["key"], "checks": [True] * len(hk["checks"])}


def _first_prompt(c, job):
    end = time.monotonic() + 60
    while time.monotonic() < end:
        j = c.job_info(job["id"])
        if j["state"] == "waiting":
            return j["prompt"]
        time.sleep(0.01)
    raise AssertionError(c.job_info(job["id"]))


@pytest.mark.parametrize("steps,key,want,never", [
    (["shorted"], "shorted", "Take whatever is on the inputs off them: cables or caps.", "loopback cables connected"),
    (["loopback"], "loopback", "Fit shorting caps on IN L− and IN R−.", "Leave the shorting caps"),
    (["swap"], "loopback", "Fit shorting caps on IN L− and IN R−.", "harmonics"),
    (["rate-wait"], "loopback", "Take whatever is on the inputs off them: cables or caps.", "harmonics")])
def test_the_characterisation_s_first_bench_step_claims_nothing_no_step_did(tmp_path, monkeypatch, steps, key, want, never):
    c, ok = _char(tmp_path, monkeypatch)
    job = c.characterise(by="test", steps=steps, confirm=ok)
    p = _first_prompt(c, job)
    assert p["step"] == key and want in p["steps"], p
    assert never not in p["text"] and never not in " ".join(p["steps"] + list(p.get("caution") or []))
    assert _said(p)
    if steps in (["swap"], ["rate-wait"]):
        assert p["text"].endswith(CH.LOOPBACK_READS[steps[0]])
    c.cancel_job(job["id"])
    c.shutdown()


def test_after_the_shorted_inputs_the_polarity_step_takes_the_four_caps_off(tmp_path, monkeypatch):
    c, ok = _char(tmp_path, monkeypatch)
    job = c.characterise(by="test", steps=["shorted", "polarity"], confirm=ok)
    seen = []
    end = time.monotonic() + 120
    while time.monotonic() < end:
        j = c.job_info(job["id"])
        if j["state"] == "waiting":
            p = j["prompt"]
            seen.append(p)
            if p["step"] == "polarity":
                break
            c.continue_job(job["id"], by="test", prompt=p["n"])
            while c.job_info(job["id"])["state"] == "waiting" and c.job_info(job["id"])["prompt"]["n"] == p["n"]:
                time.sleep(0.01)
        elif j["state"] in ("done", "failed", "cancelled"):
            break
        time.sleep(0.01)
    pol = seen[-1]
    assert pol["step"] == "polarity" and pol["steps"][0] == "Take the four shorting caps off the inputs.", pol
    c.continue_job(job["id"], by="test", prompt=pol["n"], choice="skip")
    c.wait_job(job["id"], 30)
    c.shutdown()


def test_the_cell_steps_say_in_words_what_is_on_the_input_after_continue():
    for c in "LR":
        d = HD.characterisation(f"polarity:{c}")
        assert d["notDrawn"].startswith(f"once Continue is pressed, the cell is held on IN {c}+")


# --- the DAC's name -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("dev", ["usb-0d8c-SN12345", "/Users/someone/dac", "coreaudio:AppleUSBAudioEngine:T+A:SN998877"])
def test_a_dac_is_drawn_by_the_name_the_window_shows_never_its_identifier(tmp_path, dev):
    c = controller(tmp_path)
    c.patch_settings({"path": {"mode": "Balanced"}, "dac": {"source": "Audio device", "device": DEVICE}})
    s = json.loads(json.dumps(c.settings))
    s["analyzer"]["demo"] = False
    s["dac"]["device"] = dev
    d = c.hookup_drawing_of(s)
    box = next(b for b in d["blocks"] if b["id"] == "dac")
    assert box["title"] == "The DAC" and dev not in json.dumps(d)
    shown = c.hookup_drawing_of(c.settings)
    assert next(b for b in shown["blocks"] if b["id"] == "dac")["title"] == "Sharp-filter DAC"
    c.shutdown()


def test_a_prompt_s_connectors_are_found_in_its_cautions_and_notes_too():
    p = Controller._prompt_of("x", {"caution": ["Leave IN L- as it is."], "steps": ["Unplug IN R+."],
                                    "notes": ["OUT L+ stays."]}, 1)
    assert set(p["emphasis"]) >= {"IN L-", "IN R+", "OUT L+"}


# --- what a recipe's ask before a step carries of that step ------------------------------------------------------------

def test_an_ask_before_a_step_carries_that_step_s_settings_for_how_long_it_takes(tmp_path):
    c = device(tmp_path)
    fr = {"name": "Response", "meas": "fr", "limit": False, "ask": "Check the level control is at its stop.",
          "settings": {"fr": {"method": "Chirp", "len": 262144, "sweeps": 4}}}
    rid = c.save_recipe({"name": "Long sweep", "session": {"dut": "device"}, "steps": [_thd("As it is"), fr]})["id"]
    j, asked = through(c, c.run_recipe(rid, show=False))
    p = next(a for a in asked if a["recipeStep"] == 1)
    assert p["next"]["meas"] == "fr" and p["next"]["settings"]["fr"]["len"] == 262144
    assert p["next"]["settings"]["fr"]["sweeps"] == 4 and c.run_record(j["runIds"][-1])["settings"]["fr"]["sweeps"] == 4
    c.shutdown()


def test_an_undo_after_a_noise_step_whose_input_was_shorted_draws_the_reconnect(tmp_path):
    """(Until 0.57.0 the short could come from the Noise & hum page; a step now says it itself, and one that doesn't is
    Not stated, whatever the page has: nothing is drawn for it.)"""
    c = device(tmp_path, noise={"input": "Shorted"})
    steps = [{"name": "Shorted", "meas": "noise", "limit": False, "settings": {"noise": {"fft": 8192, "avg": 1, "input": "Shorted"}},
              "ask": "Short the inputs:\nTake the analyzer's outputs off the device.\nShort each input."},
             dict(_thd("Again"), ask="Connect it again:\nTake the shorts out.\nConnect the analyzer's outputs again.",
                  askAfterPrevious=True)]
    rid = c.save_recipe({"name": "Short and back", "session": {"dut": "device"}, "steps": steps})["id"]
    j, asked = through(c, c.run_recipe(rid, show=False))
    assert j["state"] == "done", (j.get("error"), j["recipe"].get("note"))
    labels = [a.get("continueLabel") for a in asked]
    assert labels == ["Done: inputs shorted", "Done: connected again"], asked
    assert any(x["changed"] and x["from"].startswith("OUT ") for x in asked[1]["drawing"]["leads"])
    del steps[0]["settings"]["noise"]["input"]
    c.patch_settings({"noise": {"input": "Shorted"}})
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
    rid = c.save_recipe({"name": "Short and back, not stated", "session": {"dut": "device"}, "steps": steps})["id"]
    j, asked = through(c, c.run_recipe(rid, show=False))
    assert j["state"] == "done" and [a.get("continueLabel") for a in asked] == [None, None]
    c.shutdown()


def test_a_padded_tee_on_a_loopback_names_the_analyzer_s_inputs_not_a_device():
    w = {"out": "balanced", "in": "balanced"}
    for p in (CM.rewire_prompt(w, "none", "L", 20.0, -20.0), CM.imbalance_prompt("+", "none", "L", 20.0, w, -20.0)):
        said = " ".join(p["caution"])
        assert "in each cable from the tee to the analyzer's inputs" in said and "device" not in said, said
    d = HD.analogue({"out": "balanced", "in": "balanced", "channels": "L", "dut": "none", "device": "", "load": 0,
                     "watts": None, "rs": None, "ext": None, "ceiling": None, "pad": 20.0, "demo": True}, {"tee": True})
    assert "to the analyzer's inputs" in d["notDrawn"] and "device" not in d["notDrawn"]


# --- the one-line words of every kind of stop --------------------------------------------------------------------------

def test_a_note_asked_with_an_instruction_is_said_once(tmp_path):
    c = device(tmp_path)
    rid = c.save_recipe({"name": "Noted", "session": {"dut": "device"},
                         "steps": [dict(_thd("Read"), ask="Mute the amplifier first:\nSet the bias.", note="Bias current")]})["id"]
    j, asked = through(c, c.run_recipe(rid, show=False))
    p = asked[0]
    assert _said(p) and p["text"].count("Type bias current to save with the run") == 1
    assert p["text"].startswith("Mute the amplifier first")                        # the recipe's heading, as the banner
    c.shutdown()


def test_the_polarity_stops_say_what_is_done_before_continue_then_after(tmp_path, monkeypatch):
    c, ok = _char(tmp_path, monkeypatch)
    job = c.characterise(by="test", steps=["polarity"], confirm=ok)
    p = _first_prompt(c, job)
    assert p["step"] == "polarity" and _said(p)
    c.continue_job(job["id"], by="test", prompt=p["n"], choice="check")
    end = time.monotonic() + 30
    while time.monotonic() < end:
        j = c.job_info(job["id"])
        if j["state"] == "waiting" and j["prompt"]["step"] == "polarity:L":
            break
        time.sleep(0.01)
    cell = j["prompt"]
    assert _said(cell) and cell["text"].index("nothing on the inputs") < cell["text"].index("Within two seconds")
    c.cancel_job(job["id"])
    c.shutdown()


def test_a_track_to_play_is_said_as_its_banner(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Track")

    class QA:
        ceiling_dbv = None
        armed_channels = "LR"

        def disarm(self):
            pass

        def arm(self, *a, **k):
            pass
    job = Job("j1", "run", ["thd"])
    with c.lock:
        c.jobs["j1"] = job
    info = {"file": "/x/0003.wav", "number": 3, "name": "t20", "title": "Tone", "head": "play track 3 again",
            "caution": ["Track 3, Tone, was not heard: no pilot in 20 s of listening.", "It plays a DC offset."],
            "steps": ["Stop the player.", "Play track 3, Tone, from its start."], "continueLabel": "Done: it is playing",
            "reads": "Tone, as it plays"}
    def wait():
        try:
            c._pause(job, QA(), "unbalanced", "words", info, rearm=False)
        except Exception:                              # noqa: BLE001  (the Stop below ends the wait)
            pass
    t = threading.Thread(target=wait)
    t.start()
    end = time.monotonic() + 5
    while job.state != "waiting" and time.monotonic() < end:
        time.sleep(0.01)
    assert _said(job.prompt)
    job.cancel.set()
    t.join(5)
    c.shutdown()


# --- a mixed loopback: its words and its checks are one description ------------------------------------------------------

@pytest.mark.parametrize("out_bal", [True, False])
@pytest.mark.parametrize("extra", [{}, {"pad": 20.0}, {"extL": -20.0}])
def test_a_mixed_loopback_s_words_and_its_checks_say_the_same(tmp_path, out_bal, extra):
    c = controller(tmp_path)
    c.patch_settings({"session": {"dut": "none"}, "path": dict({"mode": "Mixed", "out": "Balanced" if out_bal else "Unbalanced",
                                                               "in": "Unbalanced" if out_bal else "Balanced", "chan": "Left"}, **extra)})
    hk = c.hookup_info()
    words = hk["drawing"]["notDrawn"]
    lines = HD.mixed_loop_lines(out_bal, "L", float(extra.get("pad") or 0), (float(extra.get("extL") or 0), 0.0))
    for x in lines:
        assert x.rstrip(".") in words, (x, words)
        assert any(x in chk for chk in hk["checks"]), (x, hk["checks"])
    joined = " ".join(hk["checks"])
    assert "no terminators" not in joined and "go to the device's" not in joined and "The device's outputs" not in joined
    if extra.get("pad"):
        assert "through a 20 dB attenuator" in words
    if extra.get("extL"):
        assert "with the −20 dB before IN L" in words
    swapped = c.hookup_drawing_of(c.settings, {"swap": True})["notDrawn"]
    assert "to IN R+" in swapped and "to IN L+" not in swapped                 # the swap's own truth
    c.shutdown()


# --- small ones ----------------------------------------------------------------------------------------------------------

def test_a_load_connected_where_there_was_none_says_how_the_inputs_sense_first():
    sw = ZO.swap_prompt(0, 10e3, 1e-4, "line")
    assert "sensing path reads as output impedance" in sw["caution"][-1] and sw["steps"][0].startswith("Connect")
    assert sw["bench"] == {"load": 10e3, "sense": True}
    text = ZO.swap_text(0, 10e3, 1e-4, "line")
    assert text.index("sensing path") < text.index("Connect")


def test_the_characterisation_sheet_fits_the_caps_where_no_stage_before_did(tmp_path, monkeypatch):
    c, _ = _char(tmp_path, monkeypatch)
    stages = {x["stage"]: x["words"] for x in c.characterisation()["sheet"]["stages"]}
    assert "shorting caps on IN L− and IN R−" in stages["loopback"] and "left on" not in stages["loopback"]
    c.shutdown()


def test_a_series_s_setup_shown_early_reads_and_times_the_step_run_next(tmp_path):
    c = device(tmp_path)
    levels = {"level": {"label": "Measurement level", "side": "output", "default": "e0", "choices": [
        {"id": "e0", "label": "0.1 V", "short": "0.1 V", "volts": 0.1}, {"id": "e1", "label": "0.3 V", "short": "0.3 V", "volts": 0.3}]}}
    rid = c.save_recipe({"name": "Early setup", "levels": levels, "session": {"dut": "device"}, "steps": [
        {"name": "Response", "meas": "fr", "limit": False, "series": "last", "ask": "Let it warm up for a quarter of an hour.",
         "settings": {"fr": {"method": "Chirp", "len": 262144, "sweeps": 4}}},
        {"name": "At {level}", "meas": "thd", "limit": False,
         "settings": {"thd": {"drive": "Output volts", "outV": {"level": "V"}, "fft": 8192}}}]})["id"]
    j, asked = through(c, c.run_recipe(rid, show=False, every=True))
    setup = next(a for a in asked if a.get("setup"))
    assert "Let it warm up" in setup["text"] and setup["reads"] == "Level & distortion"
    assert setup["next"]["meas"] == "thd"
    c.shutdown()


# --- the load swap's head is a name; a padded loopback's checks ---------------------------------------------------------

def test_the_load_swap_s_rating_comes_before_the_first_instruction_to_swap(tmp_path):
    c = device(tmp_path, zout={"load2": 16.0, "pts": "1", "fft": 8192})
    job = c.run("zout")
    j = c.wait_job(job["id"], 60)
    p = j["prompt"]
    assert p["head"] == "second load, 16 Ω"
    assert p["text"].index("must be rated") < p["text"].index("Swap")
    c.cancel_job(job["id"])
    c.shutdown()


@pytest.mark.parametrize("mode", [{"mode": "Unbalanced"}, {"mode": "Balanced"},
                                  {"mode": "Mixed", "out": "Balanced", "in": "Unbalanced"}])
def test_a_loopback_with_an_attenuator_never_says_nothing_but_cables(tmp_path, mode):
    c = controller(tmp_path)
    c.patch_settings({"session": {"dut": "none"}, "path": dict(mode, pad=20.0)})
    checks = c.hookup_info()["checks"]
    assert not any("Nothing but cables" in x for x in checks), checks
    assert any("attenuator" in x for x in checks)
    if mode.get("out") == "Balanced":
        line = next(x for x in checks if x.startswith("OUT L+"))
        # half the voltage is OUT+'s, before the attenuator, as the attenuator's own line counts it
        assert line.index("half the voltage") < line.index("through a 20 dB attenuator"), line
    c.shutdown()
