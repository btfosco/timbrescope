"""Output impedance and damping factor: two passes into two loads with a swap between, against a simulated amplifier
whose output is a known R + L (qa403.dut.OutputStage), on the engine and through the controller's pause."""
import threading
import time

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from app import zout as Z
from app.controller import ApiError, Controller
from app.store import Store
from qa403 import QA403
from qa403.dut import OutputStage
from qa403.fake import FakeAnalyzer


def amp(stage, gain_db=20.0):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=gain_db, dut_out=stage)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    return qa, fake


def zsettings(load1=8.0, load2=4.0, **g):
    s = ST.defaults()
    s["session"].update(dut="device", device="Test amp", load=load1)
    s["zout"].update(dict(load2=load2, pts="1", fft=16384, level=-20.0), **g)
    return s


def run(qa, stage, s, swap_to):
    prompts = []

    def pause(text, info):
        prompts.append((text, info))
        stage.load_ohm = swap_to                   # the person swaps the load
    raw = Z.acquire(E.Ctx(qa, s, pause=pause))
    return Z.analyse(raw, s), prompts


def test_a_valve_amp_like_output_reads_its_r_and_l():
    stage = OutputStage(r_ohm=1.2, l_h=40e-6, load_ohm=8.0)
    qa, fake = amp(stage)
    r, prompts = run(qa, stage, zsettings(), 4.0)
    assert len(prompts) == 1 and "4 Ω" in prompts[0][0] and prompts[0][1]["to"] == 4.0
    f = np.array(r["graph"]["f"])
    for c in "LR":
        mag = np.array(r["graph"][c]["mag"])
        want = np.abs(stage.z_seen(f, 48000))
        assert np.max(np.abs(mag - want) / want) < 0.01, (mag, want)       # within 1 % at every frequency
        ch = r["channels"][c]
        assert ch["seriesR"] == pytest.approx(1.2, rel=0.01)
        assert ch["df1k"] == pytest.approx(8.0 / abs(stage.z_seen(1000.0, 48000)), rel=0.01)
        assert ch["change1k"] < -1.0                                       # 4 ohm pulls the level down
    assert not [c for c in r["checks"] if c["level"] != "ok"]


def test_a_line_stage_open_then_10k():
    stage = OutputStage(r_ohm=600.0, l_h=0.0, load_ohm=None, input_ohm=100e3)   # a cathode follower, no load
    qa, fake = amp(stage, gain_db=0.0)
    s = zsettings(load1=0.0, load2=10000.0, openOk=True, level=-10.0)
    r, _ = run(qa, stage, s, 10000.0)
    for c in "LR":
        assert r["channels"][c]["z1k"] == pytest.approx(600.0, rel=0.01)


def test_a_12ax7_stage_10k_then_open_has_room_on_the_range():
    # 38 kohm out: opening the 10k load lifts the level by about 12 dB in the second pass
    stage = OutputStage(r_ohm=38000.0, load_ohm=10000.0, input_ohm=100e3)
    qa, fake = amp(stage, gain_db=0.0)
    for level in (-12.0, -6.0, -2.0):
        stage.load_ohm = 10000.0
        r, _ = run(qa, stage, zsettings(load1=10000.0, load2=0.0, openOk=True, level=level), None)
        assert r["channels"]["L"]["z1k"] == pytest.approx(38000.0, rel=0.02), level


def test_the_input_impedance_setting_matters_with_large_loads():
    stage = OutputStage(r_ohm=1000.0, load_ohm=10000.0, input_ohm=200e3)          # a balanced output: 200k across it
    qa, fake = amp(stage, gain_db=0.0)
    s = zsettings(load1=10000.0, load2=0.0, openOk=True, level=-10.0)

    def pause(text, info):
        stage.load_ohm = None
    raw = Z.acquire(E.Ctx(qa, s, pause=pause))
    s["zout"]["rin"] = 200000
    assert Z.analyse(raw, s)["channels"]["L"]["z1k"] == pytest.approx(1000.0, rel=0.01)
    s["zout"]["rin"] = 100000                                                       # the wrong choice: 0.5 % out here
    assert Z.analyse(raw, s)["channels"]["L"]["z1k"] == pytest.approx(1005.0, rel=0.002)


def test_no_person_to_ask_is_refused_before_anything_plays():
    stage = OutputStage(r_ohm=1.0, load_ohm=8.0)
    qa, fake = amp(stage)
    with pytest.raises(E.MeasureError):
        Z.acquire(E.Ctx(qa, zsettings()))
    assert fake.streams == 0


def test_refusals_before_anything_plays():
    s = zsettings(load1=8.0, load2=0.0)
    assert "no load" in Z.problem(s)                                     # open needs asking for
    s["zout"]["openOk"] = True
    assert Z.problem(s) is None
    s = zsettings(load1=8.0, load2=8.0)
    assert "same" in Z.problem(s)
    s = zsettings()
    s["session"]["dut"] = "none"
    assert "device" in Z.problem(s)


def test_an_unswapped_load_is_flagged():
    stage = OutputStage(r_ohm=1.0, load_ohm=8.0)
    qa, fake = amp(stage)
    r, _ = run(qa, stage, zsettings(), 8.0)                               # Continue, but the load stayed on
    assert any("swapped" in c["text"] for c in r["checks"])


@pytest.fixture
def ctl(tmp_path):
    holder = {}

    def factory():
        holder["stage"] = OutputStage(r_ohm=1.0, l_h=20e-6, load_ohm=8.0)
        return FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_out=holder["stage"],
                            realtime=False)
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False, fake_factory=factory)
    c.new_project("Zout")
    c.patch_settings({"session": {"dut": "device", "device": "Test amp", "load": 8},
                      "zout": {"load2": 4, "pts": "1", "fft": 8192}})
    c.connect()
    c.holder = holder
    yield c
    c.shutdown()


def test_the_job_waits_for_the_swap_then_the_hookup_lapses(ctl):
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    job = ctl.run("zout")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and ctl.job_info(job["id"])["state"] != "waiting":
        time.sleep(0.05)
    info = ctl.job_info(job["id"])
    assert info["state"] == "waiting" and "4 Ω" in info["prompt"]["text"]
    assert not ctl.status()["armed"]                                      # silent while the person swaps
    with pytest.raises(ApiError):
        ctl.run("thd")                                                    # busy while it waits
    ctl.holder["stage"].load_ohm = 4.0
    ctl.continue_job(job["id"], by="test")
    done = ctl.wait_job(job["id"], 60)
    assert done["state"] == "done", done
    r = ctl.results("zout")["results"]
    assert r["channels"]["L"]["z1k"] == pytest.approx(1.0, rel=0.02)
    assert not ctl.hookup_info()["confirmed"]                             # the first load must go back first
    with pytest.raises(ApiError) as e:
        ctl.run_sequence(["thd", "zout"])
    assert e.value.code == "not_in_sequence"


def test_withdrawing_the_hookup_while_waiting_stops_the_second_pass(ctl):
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    job = ctl.run("zout")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and ctl.job_info(job["id"])["state"] != "waiting":
        time.sleep(0.05)
    fake = ctl.qa.transport
    n0 = fake.streams
    # withdrawing the hookup stops the job at once (decision R7: before, it waited on and failed at the Continue)
    ctl.revoke_hookup()
    done = ctl.wait_job(job["id"], 30)
    assert done["state"] == "cancelled" and done["cancelReason"] == "the hookup was withdrawn" and done["error"] is None
    from app.controller import ApiError
    with pytest.raises(ApiError) as e:                                     # nothing left to carry on
        ctl.continue_job(job["id"], by="test")
    assert e.value.code == "not_waiting"
    assert fake.streams == n0 and not ctl.status()["armed"]                # nothing more played


def test_cancel_at_the_swap(ctl):
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    job = ctl.run("zout")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and ctl.job_info(job["id"])["state"] != "waiting":
        time.sleep(0.05)
    ctl.cancel_job(job["id"])
    assert ctl.wait_job(job["id"], 10)["state"] == "cancelled"
    assert not ctl.status()["armed"] and not ctl.hookup_info()["confirmed"]


def test_a_list_of_measurements_run_as_one_job_leaves_output_impedance_out(ctl):
    from app.controller import ApiError
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    with pytest.raises(ApiError):                              # a list is needed: there is nothing ticked to fall back on
        ctl.run_sequence()
    with pytest.raises(ApiError) as e:                         # it stops for a load swap: on its own, or a saved test sequence's step
        ctl.run_sequence(["thd", "zout"])
    assert e.value.code == "not_in_sequence" and "saved test sequence" in str(e.value)
    job = ctl.run_sequence(["thd", "noise"])
    assert job["measurements"] == ["thd", "noise"]
    ctl.cancel_job(job["id"])
    ctl.wait_job(job["id"], 30)


def test_a_device_s_input_impedance_from_a_series_resistor():
    """The same sweep twice, the second through a known resistor: the fall gives the input's impedance, the device's own
    gain and response cancelling."""
    from qa403.dut import InputStage
    stage = InputStage(r_ohm=47e3, c_f=1e-9)                            # 47 k with 1 nF across it: a grid, its cable and Miller's share
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0, dut_in=stage)
    qa = QA403(fake, relock_s=0, sample_rate=192000)                    # (at 192 kHz the simulated input's filter is true to 20 kHz)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = zsettings(side="Input", rs=22000.0, level=-20.0)
    assert Z.problem(s) is None
    assert Z.problem(dict(s, session=dict(s["session"], dut="none"))).startswith("Input impedance measures a device")
    prompts = []

    def pause(text, info):
        prompts.append((text, info))
        stage.series_ohm = 2 * 22000.0                                  # balanced: one in each leg
    r = Z.analyse(Z.acquire(E.Ctx(qa, s, pause=pause)), s)
    assert len(prompts) == 1 and "22000 Ω resistor in series" in prompts[0][0] and "OUT+ and one in OUT−" in prompts[0][0] and prompts[0][1]["step"] == "series"
    assert r["side"] == "input" and r["rsTotal"] == 44000.0 and r["sourceOhms"] == 200.0 and r["loads"] == [] and r["speaker"] is None
    f = np.array(r["graph"]["f"])
    for c in "LR":
        ch = r["channels"][c]
        assert ch["z1k"] == pytest.approx(abs(stage.z(1000.0)), rel=0.02) and ch["rp"] == pytest.approx(47e3, rel=0.02)
        assert ch["cpPf"] == pytest.approx(1000.0, rel=0.1) and ch["z20k"] < ch["z1k"] * 0.9 and ch["change1k"] == pytest.approx(-5.7, abs=0.3)
        low = f <= 5000
        want = np.abs(stage.z(f[low]))
        assert np.max(np.abs(np.array(r["graph"][c]["mag"])[low] - want) / want) < 0.03
        assert ch["z20k"] == pytest.approx(abs(stage.z(20000.0)), rel=0.06)       # 7.5 k at 20 kHz: the capacitance has taken over
    assert r["summary"].startswith("Input impedance 44.") and "pF across it" in r["summary"] and not [k for k in r["checks"] if k["level"] != "ok"]
    from app import plots
    for view in plots.VIEWS["zout"]:                                    # every picture of it draws, the damping factor's saying it has none
        assert plots.render_png("zout", r, s, view=view)[:4] == b"\x89PNG"
    # the resistor never put in: nothing fell, and it says so
    stage.series_ohm = 0.0
    r = Z.analyse(Z.acquire(E.Ctx(qa, s, pause=lambda text, info: None)), s)
    assert any("was it put in" in k["text"] for k in r["checks"])
    # unbalanced: one resistor a channel, and the analyzer's 100 ohms
    assert "in the signal conductor" in Z.series_text(1000.0, False)


def test_the_inputs_capacitance_is_part_of_each_load_when_typed():
    """A40: the analyzer input was a pure 100 kohm; 200 pF of input and cable read a 38 kohm output 28 % low at 20 kHz."""
    import numpy as np
    from app import zout as Z
    f = np.array([100.0, 1000.0, 10000.0, 20000.0])
    y = Z._admittance(10000.0, 100e3, 200e-12, f)
    assert y[0].real == pytest.approx(1 / 10000.0 + 1 / 100e3) and y[3].imag == pytest.approx(2 * np.pi * 20000.0 * 200e-12)
    assert Z._admittance(0.0, 200e3, 0.0, f)[2] == pytest.approx(1 / 200e3)
    # a 38 kohm source read no load then 10 kohm, with 200 pF across both: analysed without the capacitance it reads low
    # at the top; with it typed, right
    zs = 38000.0
    for cin, tol in ((0.0, None), (200.0, 0.01)):
        y1, y2 = Z._admittance(0.0, 100e3, cin * 1e-12, f), Z._admittance(10000.0, 100e3, cin * 1e-12, f)
        true1, true2 = Z._admittance(0.0, 100e3, 200e-12, f), Z._admittance(10000.0, 100e3, 200e-12, f)
        v1, v2 = 1 / (1 + zs * true1), 1 / (1 + zs * true2)                    # what the two passes read
        z = (v2 - v1) / (v1 * y1 - v2 * y2)
        if tol is None:
            assert abs(z[3]) < 0.8 * zs                                        # 20 kHz read well low without the capacitance
        else:
            assert np.allclose(np.abs(z), zs, rtol=tol)


def test_the_swap_prompt_is_worded_for_the_kind_of_device_in_plain_figures():
    # a power amplifier into a loudspeaker's load: its terminals and the speaker cable
    amp_text = Z.swap_text(8.0, 4.0, 0.5)
    assert "The 4 Ω load must be rated for at least 1 W: it takes at most 500 mW at this level" in amp_text and "speaker-cable" in amp_text
    assert "Swap the 8 Ω load for the 4 Ω load on each measured output." in amp_text
    # a line stage into kilohms: its output connector and the load resistor, figures with SI prefixes, no exponents
    line = Z.swap_text(10000.0, 100000.0, 5e-6)
    # into a larger load, rated for twice the most it can take (the output's own impedance far above both: 10 times
    # the voltage, 100 times the power)
    assert ("The 100 kΩ load must be rated for at least 1 mW: it takes at least 5 µW at this level, more with the "
            "output’s own impedance, up to 500 µW, and a load is best run at half its rating." in line)
    assert "output connector" in line and "load resistor" in line
    assert not any(w in line for w in ("speaker", "amplifier", "e-0", "10000", "Ω typed as"))
    # a headphone stage (32 Ω, a second load a tenth of it) is worded as a stage too
    assert "speaker" not in Z.swap_text(32.0, 3.2, 0.01) and "10 mW" in Z.swap_text(32.0, 3.2, 0.01)
    # the project's kind of device, where "What it is" names a built-in recipe, says it before the load does: a 16 Ω
    # headphone stage is a stage, a 32 Ω first load on a power amplifier is an amplifier's
    assert Z.device_of("headphone-solid") == "headphone" and Z.device_of("amp-valve") == "amp" and Z.device_of("line-solid") == "line"
    assert Z.device_of("") is None and Z.device_of("my-own-recipe") is None
    assert "speaker" not in Z.swap_text(16.0, 1.6, 0.01, "headphone") and "load resistor" in Z.swap_text(8.0, 80.0, 0.01, "headphone")
    assert "speaker-cable" in Z.swap_text(32.0, 16.0, 0.5, "amp")
    assert "speaker-cable" in Z.swap_text(16.0, 8.0, 0.5, None)                  # none named: the load says it
    # the pause has nowhere to type a measured load (decision W-35): it says the values given are used, and what a
    # load's error puts into the figure, rather than asking for measured resistances
    for text, k in ((amp_text, "the 8 Ω load a few % off its value puts about as much into the figure, the 4 Ω load about 2 times that"),
                    (line, "the 10 kΩ load a few % off its value puts about 1.1 times that into the figure, the 100 kΩ load about 0.11 times that")):
        # Z read over Z is about (1/R1 - 1/R2) true over typed: 4 Ω 2 % off against 8 Ω reads about 4 % off
        assert "The result uses the loads as given" in text and k in text, text
        assert "use the loads' measured" not in text and "measured resistances" not in text
    assert "8 Ω and 4 Ω" in amp_text and "10 kΩ and 100 kΩ" in line


def test_a_line_stage_s_swap_prompt_through_the_engine():
    stage = OutputStage(r_ohm=100.0, l_h=0.0, load_ohm=10000.0, input_ohm=100e3)
    qa, fake = amp(stage, gain_db=0.0)
    r, prompts = run(qa, stage, zsettings(load1=10000.0, load2=100000.0, level=-10.0), 100000.0)
    text = prompts[0][0]
    assert "10 kΩ" in text and "100 kΩ" in text and "µW" in text and "e-0" not in text and "speaker" not in text
    assert "e+0" not in r["summary"] and "e-0" not in r["summary"]
    # a 16 Ω headphone stage, the project a headphone amplifier: worded as a stage though its load is a speaker's size
    stage = OutputStage(r_ohm=1.0, l_h=0.0, load_ohm=16.0)
    qa, fake = amp(stage, gain_db=0.0)
    s = zsettings(load1=16.0, load2=160.0, level=-20.0)
    s["session"]["kind"] = "headphone-solid"
    r, prompts = run(qa, stage, s, 160.0)
    assert "load resistor" in prompts[0][0] and "speaker" not in prompts[0][0]


def test_the_readings_at_the_ends_are_named_for_the_tones_played():
    """F7: ISO's 2/3 octaves play 25 Hz to 16 kHz (anchored on 1 kHz): the results say so (ends) and carry |Z| there (zLo,
    zHi), and the readings are named for those ends rather than reading dashes at 20 Hz and 20 kHz."""
    from app.readings import readings_rows
    stage = OutputStage(r_ohm=1.2, l_h=40e-6, load_ohm=8.0)
    qa, fake = amp(stage)
    r, _ = run(qa, stage, zsettings(pts="ISO"), 4.0)
    assert r["ends"] == {"lo": 25.0, "hi": 16000.0} and len(r["graph"]["f"]) == len(E.ISO_POINTS["ISO"])
    for c in "LR":
        ch = r["channels"][c]
        assert ch["z20"] is None and ch["z20k"] is None                         # nothing played within 5 % of 20 Hz or 20 kHz
        assert ch["zLo"] == pytest.approx(r["graph"][c]["mag"][0], rel=1e-4) and ch["zHi"] == pytest.approx(r["graph"][c]["mag"][-1], rel=1e-4)
    by = {row[0]: row[1:] for row in readings_rows("zout", r)}
    assert "|Z| at 20 Hz" not in by and "|Z| at 20 kHz" not in by
    assert all(v.endswith(" Ω") for v in by["|Z| at 25 Hz"] + by["|Z| at 16 kHz"])
    # one per octave from 20 Hz to 20 kHz: the ends are From and To, named as before
    r, _ = run(qa, stage, zsettings(), 4.0)
    assert r["ends"] == {"lo": 20.0, "hi": 20000.0}
    assert [row[0] for row in readings_rows("zout", r)][:3] == ["|Z| at 20 Hz", "|Z| at 1 kHz", "|Z| at 20 kHz"]
    # a run kept before the ends were: its readings at 20 Hz and 20 kHz, as read then
    old = dict(r, ends=None)
    assert [row[0] for row in readings_rows("zout", old)][:3] == ["|Z| at 20 Hz", "|Z| at 1 kHz", "|Z| at 20 kHz"]


def test_the_swap_asks_for_twice_what_the_second_load_takes_and_says_what_it_takes():
    stage = OutputStage(r_ohm=1.2, l_h=40e-6, load_ohm=8.0, input_ohm=100e3)
    qa, fake = amp(stage)
    r, prompts = run(qa, stage, zsettings(), 4.0)
    v8 = 10 ** (r["channels"]["L"]["level"] / 20)                     # the first pass's output on the 8 Ω load
    assert v8 == pytest.approx(0.869, rel=0.01)                        # 0 dBV from a 1.2 Ω + 40 µH output into 8 Ω
    takes = v8 * v8 / 4.0                                              # V² ÷ R2, as the recipe card and Saved loads' check
    text = prompts[0][0]
    assert f"it takes at most {E.W.power(takes)} at this level" in text and f"rated for at least {E.W.power(2 * takes)}" in text, text
    assert r["channels"]["L"]["watts2"] <= takes * 1.001               # into the smaller load the voltage only falls
    # loads-r1-2: "about" was a quarter high here (148 mW taken, 189 mW said); into a larger second load the voltage
    # rises, so what the first pass's level puts into it is the least it takes
    assert r["channels"]["L"]["watts2"] < 0.85 * takes and "it takes about" not in text
    stage = OutputStage(r_ohm=1.2, l_h=40e-6, load_ohm=8.0, input_ohm=100e3)
    qa, fake = amp(stage)
    r, prompts = run(qa, stage, zsettings(load2=16.0), 16.0)
    v8 = 10 ** (r["channels"]["L"]["level"] / 20)
    takes = v8 * v8 / 16.0
    assert r["channels"]["L"]["watts2"] >= takes
    import re
    m = re.search(r"it takes at least ([0-9.]+) mW at this level, more with the output’s own impedance, up to ([0-9.]+) mW", prompts[0][0])
    assert m and float(m.group(1)) == pytest.approx(1000 * takes, rel=0.01), prompts[0][0]
    # loads2-4: the most is what an output impedance far above both loads gives, R2 ÷ R1 times the voltage
    assert float(m.group(2)) == pytest.approx(4000 * takes, rel=0.01) and r["channels"]["L"]["watts2"] <= 4 * takes


def test_the_swap_prompt_names_each_loads_error_as_it_carries_into_the_figure():
    """loads-r1-3: the factor given was the worse load's, said of 'a load': with 8 and 4 Ω typed, the 8 Ω load 2 % off
    moved the figure 2.5 %, not the 2 times (4 %) said. Each load's factor is now its own, checked on the simulated
    bench, each load 2 % off in turn against a 1 Ω output."""
    import re

    def read(t1, t2, b1, b2):
        stage = OutputStage(r_ohm=1.0, l_h=0.0, load_ohm=b1, input_ohm=100e3)
        qa, fake = amp(stage)
        r, prompts = run(qa, stage, zsettings(load1=t1, load2=t2), b2)
        return 100 * abs(r["channels"]["L"]["z1k"] - 1.0), prompts[0][0]
    for t1, t2 in ((8.0, 4.0), (8.0, 16.0), (8.0, 6.0)):
        for which in (0, 1):
            err, text = read(t1, t2, t1 * (1.02 if which == 0 else 1), t2 * (1.02 if which == 1 else 1))
            r = (t1, t2)[which]
            m = re.search(rf"the {r:g} Ω load(?: a few % off its value puts)? about (as much|([0-9.]+) times that)", text)
            assert m, text
            k = 1.0 if m.group(1) == "as much" else float(m.group(2))
            # the words give the factor with no output impedance; a 1 Ω output adds a little, never takes any away
            assert k * 2.0 * 0.95 <= err <= k * 2.0 * 1.35, (t1, t2, which, err, k, text)


def test_a_generator_level_past_the_loads_rating_stops_before_the_sweeps():
    stage = OutputStage(r_ohm=1.0, l_h=20e-6, load_ohm=8.0, input_ohm=100e3)
    qa, fake = amp(stage)
    s = zsettings(level=-10.0)                                         # +10 dBV at the output: about 1 W into 8 Ω
    s["session"]["loadWatts"] = 0.5
    with pytest.raises(E.MeasureError) as e:
        run(qa, stage, s, 4.0)
    assert "more than the 0.5 W the 8 Ω load is rated for" in str(e.value) and "0.987 W into the 8 Ω load" in str(e.value)
    s["zout"]["level"] = -20.0                                         # 0.1 W: within it, and the result carries the level read
    r, prompts = run(qa, stage, s, 4.0)
    assert r["channels"]["L"]["level"] == pytest.approx(20 * np.log10(8 / 9), abs=0.05)
    assert not [c for c in r["checks"] if c["level"] == "bad"]
    over = E.parts_checks({"channels": {"L": dict(r["channels"]["L"], level=7.0)}}, s)      # past 2 V (+6.02 dBV) on the 8 Ω load
    assert over and over[0]["level"] == "bad"


class _Lifted(OutputStage):
    """An output whose source has a first-order treble lift, 1 + 0.5 x HP(5 kHz): +0.2 dB at 1 kHz, +3.5 dB at 20 kHz."""
    FC, K = 5000.0, 0.5

    def apply(self, v, fs, carry=None, key=""):
        from qa403.dut import _recursion
        v = np.asarray(v, float)
        wc, T = 2 * np.pi * self.FC, 1.0 / fs
        a, c = (2 / T) / (2 / T + wc), (2 / T - wc) / (2 / T + wc)      # bilinear high-pass: y = a (x - x1) + c y1
        x1, y1 = (carry.get("lift" + key) if carry is not None else None) or (0.0, 0.0)
        u = np.empty_like(v)
        u[0] = a * (v[0] - x1)
        u[1:] = a * (v[1:] - v[:-1])
        hp = _recursion(u, c, y1)
        if carry is not None and len(v):
            carry["lift" + key] = (float(v[-1]), float(hp[-1]))
        return super().apply(v + self.K * hp, fs, carry, key)


def test_the_swap_s_at_most_holds_where_the_response_rises_away_from_1_khz():
    """loads-r2-1: "at most P" with P read at 1 kHz was untrue for a treble lift (207 mW said, 353 mW taken by the 4 Ω
    load at the top of the band): P is the highest level the first pass read, at any tone, into the second load."""
    import re
    stage = _Lifted(r_ohm=1.0, load_ohm=8.0, input_ohm=100e3)
    qa, fake = amp(stage)
    r, prompts = run(qa, stage, zsettings(level=-20.0), 4.0)
    text = prompts[0][0]
    m = re.search(r"rated for at least ([0-9.]+) mW: it takes at most ([0-9.]+) mW at this level", text)
    assert m, text
    said = float(m.group(2)) / 1000
    taken = max(r["channels"][c]["watts2"] for c in "LR")
    assert taken > 1.5 * 0.207                                           # well above what the level at 1 kHz puts in
    assert taken <= said * 1.005, (taken, said, text)                   # the most the 4 Ω load took is within what it said
    top = max(10 ** (r["channels"][c]["level"] / 20) for c in "LR")      # the first pass's highest output
    assert said == pytest.approx(top * top / 4.0, rel=0.01)
    assert float(m.group(1)) / 1000 == pytest.approx(2 * said, rel=0.01)


def test_the_swap_s_load_error_words_are_plain_figures():
    """loads-r2-2: a load's share of the error printed as "1e+02 times" or "8e-05 times": plain figures, and next to
    nothing for a share under a hundredth."""
    import re
    for r1, r2, want in ((10000.0, 9900.0, "the 9.9 kΩ load about 100 times that"),
                         (8.0, 7.99, "the 8 Ω load a few % off its value puts about 800 times that into the figure, "
                                     "the 7.99 Ω load about 800 times that"),
                         (8.0, 100000.0, "the 8 Ω load a few % off its value puts about as much into the figure, "
                                         "the 100 kΩ load next to nothing"),
                         (32.0, 1e6, "the 1 MΩ load next to nothing"),
                         (600.0, 10000.0, "the 10 kΩ load about 0.064 times that"),
                         (8.0, 4.0, "the 4 Ω load about 2 times that")):
        text = Z.swap_text(r1, r2, 0.01, "amp" if r1 <= 16 else "line")
        assert want in text, text
        assert not re.search(r"\de[+-]?\d", text), text


def _second_into_larger(z_out, rated):
    """2 W set into 8 Ω at the output, then the same generator level into 16 Ω, Saved loads rating the 16 Ω load for
    `rated` W (0: none listed, as the controller hands it on in `_load2Watts`): (result or the error, the second pass's
    points as they were measured, the prompt)."""
    stage = OutputStage(r_ohm=z_out, l_h=0.0, load_ohm=8.0, input_ohm=200e3)
    qa, fake = amp(stage)
    s = ST.defaults()
    s["session"].update(dut="device", device="Test amp", load=8.0, ceiling=10.0)
    s = ST.validate_patch(s, {"zout": {"load2": 16.0, "pts": "1", "fft": 16384, "drive": "Output watts", "outW": 2.0, "rin": 200000}})
    s["_load2Watts"] = rated
    points, prompts = [], []

    def pause(text, info):
        prompts.append(text)
        stage.load_ohm = 16.0
    try:
        raw = Z.acquire(E.Ctx(qa, s, pause=pause, point=points.append))
        out = Z.analyse(raw, s)
    except E.MeasureError as e:
        out = e
    return out, [p for p in points if p["trace"] == "Load 2"], prompts


def test_the_second_pass_stops_at_a_larger_second_loads_rating():
    """loads2-4: into a larger second load the output's own impedance raises the voltage the first pass set: a 3 Ω
    output at 2 W into 8 Ω put 1.34 W into the 16 Ω second load, rated 1.2 W in Saved loads, where V² ÷ R2 said 1 W and
    nothing stopped it. The second pass now stops at the rating, at most one tone past it, and fails saying so."""
    out, pts, prompts = _second_into_larger(3.0, 1.2)
    assert isinstance(out, E.MeasureError), out
    text = str(out)
    assert "Into the 16 Ω second load the output reached" in text and "more than the 1.2 W Saved loads rates it for: stopped" in text
    assert "Into a larger load the output's own impedance raises the voltage" in text
    over = [p for p in pts if max(10 ** (p[c]["level"] / 10) for c in "LR") / 16.0 > 1.2]
    assert len(over) == 1 and over[0] is pts[-1], pts                   # one tone past it, the last played
    # the pause says the least it takes, the most the output's impedance can raise it to, and the stop
    assert "it takes at least 1 W at this level, more with the output’s own impedance, up to 4 W" in prompts[0], prompts[0]
    assert "the run stops if it passes the 1.2 W Saved loads rates it for" in prompts[0]


def test_the_second_pass_into_a_larger_load_within_its_rating_runs_through():
    out, pts, prompts = _second_into_larger(0.1, 1.2)                  # 0.1 Ω: 1.01 W into the 16 Ω load
    assert isinstance(out, dict), out
    assert out["channels"]["L"]["watts2"] == pytest.approx(1.01, rel=0.01)
    out, pts, prompts = _second_into_larger(3.0, 0.0)                  # no rating listed: nothing to stop at, as before
    assert isinstance(out, dict), out
    assert out["channels"]["L"]["watts2"] == pytest.approx(1.34, rel=0.02)
    assert "the run stops" not in prompts[0]
