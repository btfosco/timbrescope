"""The response into a loudspeaker, worked out from the output impedance measured."""
import numpy as np
import pytest

from app import engine as E
from app import speaker as SPK
from app import zout as Z
from app.controller import ApiError
from app.readings import readings_rows
from qa403.dut import OutputStage

from test_zout import amp, ctl, run, zsettings          # noqa: F401 (ctl is a fixture)


def test_the_simulated_loudspeaker_and_the_divider():
    f = np.array([20.0, 50.0, 200.0, 1000.0, 1800.0, 20000.0])
    z = SPK.simulated(f, 8.0)
    mag = np.abs(z)
    assert mag[1] == pytest.approx(6.4 + 32.0, rel=0.03) and 6.4 < mag[2] < 11.0 and mag[4] > 15.0 and mag[5] > mag[3] * 0.9      # bass peak, a dip, the crossover bump
    assert np.allclose(np.abs(SPK.simulated(f, 4.0)), mag / 2)
    # a resistor makes no response of its own, whatever the output impedance; the loudspeaker does, more the higher it is
    flat = SPK.response(f, np.full(6, 2.0 + 0j), lambda x: np.full(len(x), 8.0 + 0j))
    assert np.allclose(flat, 0.0, atol=1e-9)
    sim = lambda x: SPK.simulated(x, 8.0)
    two, tenth = SPK.response(f, np.full(6, 2.0 + 0j), sim), SPK.response(f, np.full(6, 0.1 + 0j), sim)
    assert two[3] == pytest.approx(0.0, abs=1e-9) and two[1] > 0.5 and two[1] > two[2] and np.ptp(tenth) < 0.12 and np.ptp(two) > 0.9
    # by hand at the bass peak: 38.4/(38.4+2) against the 1 kHz value
    want = 20 * np.log10(abs(z[1] / (z[1] + 2.0))) - 20 * np.log10(abs(z[3] / (z[3] + 2.0)))
    assert two[1] == pytest.approx(want, abs=1e-9)
    pts = SPK.check_points([[1000, 8, 0], [20, 30, 45], [20000, 12, 30], [20000, 13, 30]])
    assert [p[0] for p in pts] == [20.0, 1000.0, 20000.0]
    zc = SPK.curve_z(pts, np.array([10.0, 20.0, 1000.0, 30000.0]))
    assert abs(zc[0]) == pytest.approx(30.0) and abs(zc[2]) == pytest.approx(8.0) and abs(zc[3]) == pytest.approx(12.0) and np.angle(zc[1], deg=True) == pytest.approx(45.0)
    assert SPK.parse_text("* a ZMA file\nFreq Ohm Phase\n20 30.5 44\n1000\t8.1\t-2\n20000, 12\n") == [[20.0, 30.5, 44.0], [1000.0, 8.1, -2.0], [20000.0, 12.0]]
    for bad in ([[20, 8]], [[20, -1, 0], [30, 8, 0], [40, 8, 0]], "x", [[20, "a"], [30, 8], [40, 8]]):
        with pytest.raises(ValueError):
            SPK.check_points(bad)


def test_output_impedance_predicts_the_response_into_a_loudspeaker():
    stage = OutputStage(r_ohm=2.0, l_h=20e-6, load_ohm=8.0)              # a valve amplifier's two ohms
    qa, fake = amp(stage)
    s = zsettings()
    r, _ = run(qa, stage, s, 4.0)
    assert r["speaker"] is None and "spk" not in r["channels"]["L"] and "spkZ" not in r["graph"]
    s["zout"]["spk"] = "Simulated 8 Ω"
    stage.load_ohm = 8.0                                                 # the first load back on, then the swap again
    raw = Z.acquire(E.Ctx(qa, s, pause=lambda text, info: setattr(stage, "load_ohm", 4.0)))
    r = E.ANALYSE["zout"](raw, s)
    f = np.array(r["graph"]["f"])
    want = SPK.response(f, stage.z_seen(f, 48000), lambda x: SPK.simulated(x, 8.0))
    got = np.array(r["graph"]["L"]["spk"])
    assert np.max(np.abs(got - want)) < 0.03                              # the response this output gives, within 0.03 dB
    sp = r["channels"]["L"]["spk"]
    assert sp["max"] > 0.5 and sp["maxAt"] == pytest.approx(50.0, rel=0.3) and sp["span"] > 0.9 and sp["min"] < 0
    assert r["speaker"]["name"] == "a simulated 8 Ω two-way" and "into a simulated 8 Ω two-way" in r["summary"] and len(r["graph"]["spkZ"]) == len(f)
    rows = {row[0]: row[1:] for row in readings_rows("zout", r)}
    assert rows["Into a simulated 8 Ω two-way, highest against 1 kHz"][0].startswith("+0.") and "  from highest to lowest" in rows
    # the imported one, when none is: the result says so and predicts nothing
    s["zout"]["spk"] = "Imported"
    r = E.ANALYSE["zout"](raw, s)
    assert r["speaker"] is None and any("No loudspeaker impedance has been imported" in c["text"] for c in r["checks"])
    s["speaker"] = {"name": "My two-way", "points": [[20, 8, 0], [1000, 8, 0], [5000, 32, 0], [20000, 32, 0]]}
    r = E.ANALYSE["zout"](raw, s)
    i5k = int(np.argmin(np.abs(f - 5000)))
    z5 = stage.z_seen(f[i5k], 48000)
    z1 = stage.z_seen(1000.0, 48000)
    assert r["speaker"]["name"] == "My two-way"
    zs5 = abs(SPK.curve_z(s["speaker"]["points"], np.array([f[i5k]]))[0])          # the curve at the sweep's own frequency there
    assert r["graph"]["L"]["spkDivider"][i5k] == pytest.approx(20 * np.log10(abs(zs5 / (zs5 + z5))) - 20 * np.log10(abs(8 / (8 + z1))), abs=0.05)


def test_the_project_s_loudspeaker_through_the_controller(ctl, tmp_path):
    c = ctl
    assert c.speaker() == {"speaker": None}
    f = tmp_path / "woofer.zma"
    f.write_text("* f ohm deg\n20 9 10\n50 40 0\n200 7 -5\n2000 14 20\n20000 20 40\n")
    sp = c.set_speaker(path=str(f))["speaker"]
    assert sp["name"] == "woofer" and len(sp["points"]) == 5 and c.get_settings()["speaker"]["name"] == "woofer"
    with pytest.raises(ApiError) as e:
        c.set_speaker(points=[[20, 8]])
    assert e.value.code == "bad_curve"
    with pytest.raises(ApiError) as e:
        c.set_speaker(run="r9999")
    assert e.value.code == "no_such_run"
    assert c.set_speaker(points=[[20, 8, 0], [1000, 8, 0], [20000, 8, 0]], name="A resistor, really")["speaker"]["name"] == "A resistor, really"
    assert c.set_speaker() == {"speaker": None} and "speaker" not in c.get_settings()


def test_whole_numbers_separated_by_commas_are_not_decimal_commas():
    assert SPK.parse_text("20,8,1\n30,9,2\n") == [[20.0, 8.0, 1.0], [30.0, 9.0, 2.0]]           # 20 Hz, 8 Ω, 1°: not 20.8 Hz, 0.1 Ω
    assert SPK.parse_text("20;8,1;-12\n30;9,5;3\n") == [[20.0, 8.1, -12.0], [30.0, 9.5, 3.0]]  # decimal commas, as before
    assert SPK.parse_text("20 8,1 -12\n30\t9,5\t3\n") == [[20.0, 8.1, -12.0], [30.0, 9.5, 3.0]]
