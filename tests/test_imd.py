"""Intermodulation: the three standards against a device whose second- and third-order terms are known, a clean
loopback under the floor, and a sweep in watts on an amplifier that clips."""
import csv
import math

import numpy as np
import pytest

from app import engine as E
from app import imd as I
from app import settings as ST
from app.readings import readings_rows, write_csv
from qa403 import QA403
from qa403.fake import FakeAnalyzer


def qa_with(**kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    return qa


def run(qa, **g):
    s = ST.defaults()
    s["imd"].update(dict(fft=65536), **g)
    return I.analyse(I.acquire(E.Ctx(qa, s)), s), s


def test_second_order_sidebands_match_theory():
    a2, level = 0.02, -6.0
    qa = qa_with(distortion=(a2, 0.0))
    peak = math.sqrt(2) * 10 ** (level / 20)
    r, _ = run(qa, std="SMPTE", level=level)
    a_low = peak * 0.8
    expect = 2 * a2 * a_low                               # two sidebands, each a2 A1 A2, added as voltages, against A2:
    assert 10 ** (r["channels"]["L"]["imd"] / 20) == pytest.approx(expect, rel=0.01)     # the modulation depth
    assert r["channels"]["L"]["d2"] == pytest.approx(r["channels"]["L"]["imd"], abs=0.01)
    assert r["summing"].startswith("an order's products added as voltages") and r["reference"] == "the upper tone"
    old, _ = run(qa, std="SMPTE", level=level, sum="Powers")              # every product as a power: 3.01 dB lower for a pair
    assert 10 ** (old["channels"]["L"]["imd"] / 20) == pytest.approx(math.sqrt(2) * a2 * a_low, rel=0.01)
    assert old["summing"] == "every product added as a power"
    r, _ = run(qa, std="CCIF", level=level)                               # the 1 kHz tone against both tones' RMS sum
    assert 10 ** (r["channels"]["L"]["d2"] / 20) == pytest.approx(a2 * peak / 2 / math.sqrt(2), rel=0.01)
    assert r["reference"] == "both tones, their RMS sum"
    one, _ = run(qa, std="CCIF", level=level, ccifRef="One tone")
    assert 10 ** (one["channels"]["L"]["d2"] / 20) == pytest.approx(a2 * peak / 2, rel=0.01)
    assert one["channels"]["L"]["d2"] == pytest.approx(r["channels"]["L"]["d2"] + 3.01, abs=0.02)


def test_third_order_and_a_clean_loopback():
    qa = qa_with(distortion=(0.0, 0.05))
    r, _ = run(qa, std="DIN", level=-6.0)
    d2 = r["channels"]["L"]["d2"]
    assert r["channels"]["L"]["d3"] > -40 and (d2 is None or d2 < -120)        # a pure cubic: no second order to speak of
    clean = qa_with()
    r, _ = run(clean, std="SMPTE", level=-6.0)
    for c in "LR":
        assert r["channels"][c]["floor"] < -110
    assert "below the noise" in r["summary"] or all(r["channels"][c]["imd"] < -130 for c in "LR" if r["channels"][c]["imd"] is not None)


def test_a_sweep_in_watts_stops_at_its_limit(tmp_path):
    qa = qa_with(dut_gain_db=20.0, dut_clip_v=12.0)
    s = ST.defaults()
    s["session"].update(dut="device", device="Test amp", load=8.0)
    s["imd"].update(std="SMPTE", mode="Sweep", drive="Output watts", fromW=0.05, toW=10.0, step=3.0, stopAt=10, fft=32768)
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    L = r["channels"]["L"]
    assert r["mode"] == "Sweep" and r["stopped"] and "stop" in r["stopped"]
    imds = [st["L"]["imd"] for st in r["steps"]]
    assert imds == sorted(imds)                           # a soft clip: IMD only rises with level
    assert L["levelAt1pct"]["watts"] == pytest.approx(r["steps"][0]["L"]["watts"] * 10 ** ((-40 - imds[0]) / 10 / 2), rel=0.5)
    v = E.verdict("imd", r, {"imd": -50.0})
    assert v["metric"] == "Worst IMD" and not v["pass"]
    rows = readings_rows("imd", r)
    assert any(row[0] == "Worst IMD" for row in rows) and rows[0][0] == "Gain at the probe"
    rec = {"id": "r0001", "created": "now", "results": r, "settings": s}
    write_csv(tmp_path / "imd.csv", "imd", rec)
    head = next(row for row in csv.reader(open(tmp_path / "imd.csv", encoding="utf-8")) if row and row[0] == "step")
    assert "L IMD dB" in head and "L watts" in head
    pytest.importorskip("matplotlib")
    from app import plots
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots()
    plots.draw(ax, "imd", r, s)
    plt.close(fig)


def _periodic(std, distortion=(0.0, 0.0), level=-10.0, fft=65536):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=distortion)
    qa = QA403(fake, settle_s=0.0, input_wiring="balanced")
    qa.connect()
    qa.arm(0.0, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"imd": {"std": std, "level": level, "fft": fft, "range": "Auto"}})
    return E.ANALYSE["imd"](E.ACQUIRE["imd"](E.Ctx(qa, s)), s)


def test_multitone_separates_the_orders_and_reads_the_response():
    from app import imd as I
    plan = I.periodic_plan("Multitone", 48000, 65536)
    assert len(plan["bins"]) == 31 and all(k % 4 == 2 for k in plan["bins"]) and plan["bins"] == sorted(set(plan["bins"]))
    x, rms = I.periodic_wave("Multitone", plan, 65536)
    assert np.max(np.abs(x)) == pytest.approx(1.0) and np.allclose(rms, rms[0])           # equal tones, peak 1 V
    clean = _periodic("Multitone")
    L = clean["channels"]["L"]
    assert L["imd"] < -95 and abs(L["even"] - L["odd"]) < 1.0                                 # just the floor, both kinds
    assert abs(L["flatMin"]) < 0.01 and abs(L["flatMax"]) < 0.01 and abs(L["gain1k"]) < 0.01
    assert L["level"] == pytest.approx(-10.0, abs=0.05) and clean["crestDb"] == pytest.approx(11.9, abs=0.5)
    assert len(L["tones"]) == 31 and clean["tonesN"] == 31
    even = _periodic("Multitone", (0.01, 0.0))["channels"]["L"]                              # second order only
    assert even["even"] > L["even"] + 30 and abs(even["odd"] - L["odd"]) < 1.0
    odd = _periodic("Multitone", (0.0, 0.01))["channels"]["L"]                                # third order only
    assert odd["odd"] > L["odd"] + 20 and abs(odd["even"] - L["even"]) < 1.0
    # the odd bins: the noise alone, the same whatever the distortion (Metzler, AMH p.75)
    assert abs(L["noise"] - L["even"]) < 1.5 and abs(even["noise"] - L["noise"]) < 1.0 and abs(odd["noise"] - L["noise"]) < 1.0
    assert (L["td"] is None or L["td"] < L["imd"]) and even["td"] > L["noise"] + 25
    assert "TD+N" in clean["summary"]


def test_npr_notches_fill_with_distortion():
    clean = _periodic("NPR")
    L = clean["channels"]["L"]
    assert len(L["notches"]) == 3 and L["npr"] > 90 and L["imd"] == pytest.approx(-L["npr"], abs=0.01)
    dirty = _periodic("NPR", (0.0, 0.01))["channels"]["L"]
    assert dirty["npr"] < L["npr"] - 20
    assert clean["summary"].startswith("NPR")
    rows = readings_rows("imd", clean)
    assert any(r[0].startswith("NPR") for r in rows) and sum(r[0].startswith("  notch at") for r in rows) == 3
    from app import imd as I
    with pytest.raises(E.MeasureError):                                    # a notch narrower than two bins
        I.periodic_plan("NPR", 48000, 2048)


def test_a_sweep_reads_the_floor_with_the_generator_off():
    for std in ("SMPTE", "Multitone", "NPR"):
        qa = qa_with(distortion=(0.0, 0.05))
        s = ST.validate_patch(ST.defaults(), {"imd": {"std": std, "mode": "Sweep", "from": -50, "to": -10, "step": 10, "fft": 32768}})
        raw = I.acquire(E.Ctx(qa, s))
        r = I.analyse(raw, s)
        assert raw.arrays["fL"].shape[0] == len(raw.meta["floor_ranges"]) >= 1
        lo, hi = r["steps"][0]["L"], r["steps"][-1]["L"]
        assert lo["floorOff"] is not None and lo["floorOff"] - hi["floorOff"] > 25, std     # 40 dB more signal
        assert hi["imd"] > hi["floorOff"] + 10, (std, hi["imd"], hi["floorOff"])             # loud steps read distortion
        if std != "SMPTE":
            assert abs(lo["imd"] - lo["floorOff"]) < 4, (std, lo["imd"], lo["floorOff"])     # quiet ones the noise
    s = ST.validate_patch(s, {"imd": {"floor": "Off"}})
    raw = I.acquire(E.Ctx(qa, s))
    assert "fL" not in raw.arrays and "floorOff" not in I.analyse(raw, s)["steps"][0]["L"]


def test_your_own_pair_the_orders_and_the_dfd_reference():
    # two close tones through a square law and a cube law: d2 at f2 - f1, d3 beside the pair, as CCIF has them
    qa = qa_with(distortion=(0.02, 0.05))
    r, s = run(qa, std="Custom", f1=9000.0, f2=10000.0, ratio=1.0, kind="Difference", level=-6.0, ccifRef="One tone", sum="Powers")
    L = r["channels"]["L"]
    assert r["kind"] == "Difference" and r["reference"] == "one tone" and r["maxOrder"] == 3
    assert [p["name"] for p in L["products"]] == ["d2", "d3 low", "d3 high"]
    assert L["products"][0]["hz"] == pytest.approx(1000.0, abs=2) and L["products"][1]["hz"] == pytest.approx(8000.0, abs=3)
    a = math.sqrt(2) * 10 ** (-6 / 20) / 2                 # each tone's peak volts
    assert L["d2"] == pytest.approx(20 * math.log10(0.02 * a), abs=0.3)                       # a2 A^2 over A
    assert L["d3"] == pytest.approx(20 * math.log10(0.75 * 0.05 * a * a * math.sqrt(2)), abs=0.3)   # two of 3/4 a3 A^3, as power
    assert set(L["orders"]) == {"2", "3"} and L["orders"]["2"] == L["d2"]
    # against both tones' voltages summed, the two d3 products added as voltages (Audio Precision's CCIF, REW)
    r2 = I.analyse(I.acquire(E.Ctx(qa, s)), ST.validate_patch(s, {"imd": {"ccifRef": "Both tones", "sum": "Voltages", "maxOrder": 5}}))
    L2 = r2["channels"]["L"]
    assert r2["reference"] == "both tones, their voltages summed" and L2["d2"] == pytest.approx(L["d2"] - 6.02, abs=0.1)
    assert L2["d3"] == pytest.approx(L["d3"] - 6.02 + 3.01, abs=0.15)
    # the defaults, as QuantAsylum's ITU test: against the tones' RMS sum, an order's pair added as voltages
    r4 = I.analyse(I.acquire(E.Ctx(qa, s)), ST.validate_patch(s, {"imd": {"ccifRef": "Both, RMS", "sum": "Voltages"}}))
    L4 = r4["channels"]["L"]
    assert ST.defaults()["imd"]["ccifRef"] == "Both, RMS" and ST.defaults()["imd"]["sum"] == "Voltages"
    assert L4["d2"] == pytest.approx(L["d2"] - 3.01, abs=0.1) and L4["d3"] == pytest.approx(L["d3"] - 3.01 + 3.01, abs=0.15)
    assert L4["imd"] == pytest.approx(10 * math.log10(10 ** (L4["d2"] / 10) + 10 ** (L4["d3"] / 10)), abs=0.05)    # orders add as powers
    assert set(L2["orders"]) == {"2", "3", "4", "5"} and [p["name"] for p in L2["products"]][-2:] == ["d5 low", "d5 high"]
    # the same pair read as sidebands is another measurement: 10 kHz +/- n x 9 kHz
    r3, _ = run(qa, std="Custom", f1=100.0, f2=5000.0, ratio=4.0, kind="Sidebands", level=-6.0)
    assert r3["kind"] == "Sidebands" and r3["reference"] == "the upper tone" and r3["channels"]["L"]["products"][0]["hz"] == pytest.approx(4900.0, abs=2)
    assert I.products("SMPTE", 60.0, 7000.0, 48000) == I.products("Custom", 60.0, 7000.0, 48000, "Sidebands", 5)
    assert len(I.products("SMPTE", 60.0, 7000.0, 48000, None, 9)) == 16
    assert [p[0] for p in I.products("CCIF", 19000.0, 20000.0, 96000)] == ["d2", "d3 low", "d3 high"]
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(ST.defaults(), {"imd": {"std": "Custom", "f1": 5000.0, "f2": 1000.0}})


def test_intermodulation_against_frequency():
    qa = qa_with(distortion=(0.02, 0.05))
    r, s = run(qa, std="CCIF", mode="Frequency", fStart=2000.0, fStop=20000.0, fPts="1", level=-6.0, fft=32768)
    assert r["mode"] == "Frequency" and r["kind"] == "Difference" and 3 <= len(r["steps"]) <= 5
    for st in r["steps"]:
        assert st["f2"] - st["f1"] == pytest.approx(1000.0, abs=3) and (st["f1"] + st["f2"]) / 2 == pytest.approx(st["f"], rel=0.01)
        assert st["L"]["products"][0]["hz"] == pytest.approx(1000.0, abs=3)             # d2 stays put while the pair climbs
        assert st["L"]["floorOff"] is not None and st["L"]["floorOff"] < st["L"]["imd"] - 20
    d2 = [st["L"]["d2"] for st in r["steps"]]
    assert max(d2) - min(d2) < 0.5                                                       # a law with no memory: the same at each
    assert r["channels"]["L"]["worstAt"] in [st["f"] for st in r["steps"]] and r["channels"]["L"]["levelAt1pct"] is None
    assert E.verdict("imd", r, {"imd": -20.0})["metric"] == "Worst IMD"
    rows = readings_rows("imd", r)
    assert rows[0][0] == "Worst IMD" and rows[1][0] == "  at"
    # a sideband pair keeps its low tone and steps the upper one
    r, s = run(qa, std="SMPTE", mode="Frequency", fStart=1000.0, fStop=16000.0, fPts="1", level=-6.0, fft=32768)
    assert all(st["f1"] == pytest.approx(60.0, abs=2) for st in r["steps"]) and [round(st["f2"] / 1000) for st in r["steps"]] == [1, 2, 4, 8, 16]
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(ST.defaults(), {"imd": {"std": "Multitone", "mode": "Frequency"}})
    pytest.importorskip("matplotlib")
    from app import plots
    assert plots.render_png("imd", r, s, width=500, height=260)[:4] == b"\x89PNG"


def test_dim_a_square_and_a_sine():
    fs, n = 96000, 65536
    f1, f2, ratio = I.tones("DIM30", fs, n)
    unit, peak_db = I.dim_unit(fs, n, f1, f2, 30000.0)
    assert np.max(np.abs(unit)) == pytest.approx(1.0) and 12 < peak_db < 16          # the square's top and a quarter of it more
    names = I.products("DIM30", 3150.0, 15000.0, fs)
    assert [round(p[1]) for p in names] == [11850, 8700, 5550, 2400, 750, 3900, 7050, 10200, 13350]
    # the clean signal has nothing at the nine product frequencies; a cubic law puts something there
    clean = I.analyse_block(np.tile(unit, 1) * 0.5, fs, "DIM30", f1, f2, "DIM", 10, "one", peak_db)
    assert (clean["imd"] is None or clean["imd"] < -150) and clean["level"] == pytest.approx(20 * math.log10(0.5 / math.sqrt(2)), abs=0.05)
    bent = 0.5 * unit + 0.3 * (0.5 * unit) ** 3
    dirty = I.analyse_block(bent, fs, "DIM30", f1, f2, "DIM", 10, "one", peak_db)
    assert dirty["imd"] is not None and -60 < dirty["imd"] < -10 and len(dirty["orders"]) == 9
    # through the app: refused at 48 kHz, measured at 96 kHz
    qa = qa_with(distortion=(0.0, 0.05))
    with pytest.raises(E.MeasureError, match="96 kHz"):
        run(qa, std="DIM30", level=-6.0)
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(0.0, 0.05))
    qa = QA403(fake, sample_rate=96000, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    r, s = run(qa, std="DIM30", level=-6.0)
    L = r["channels"]["L"]
    assert r["kind"] == "DIM" and r["reference"] == "the 15 kHz sine" and len(L["products"]) == 9
    assert L["imd"] is not None and L["level"] == pytest.approx(-6.0, abs=0.5)     # the cubic law lifts the sine a little
    assert L["tone1"] > L["tone2"] + 10                                              # the square's fundamental over the sine
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(ST.defaults(), {"imd": {"std": "DIM30", "mode": "Frequency"}})


def test_multitone_crosstalk_and_snr():
    qa = qa_with(crosstalk_db_1k=-70.0)             # (relock_s 0: the DIM test before this one changed the rate)
    s = ST.validate_patch(ST.defaults(), {"imd": {"std": "Multitone", "level": -10.0, "fft": 65536, "range": "Auto"}})
    raw = E.ACQUIRE["imd"](E.Ctx(qa, s))
    assert {"xLL", "xLR", "xRL", "xRR", "qL", "qR"} <= set(raw.arrays)
    r = E.ANALYSE["imd"](raw, s)
    for d in ("LR", "RL"):
        x = r["crosstalk"][d]
        f, db = np.array(x["f"]), x["db"]
        assert len(f) == r["tonesN"] and x["worst"]["hz"] > 5000                 # a capacitive leak: worst at the top
        i1k = int(np.argmin(np.abs(f - 1000.0)))
        def leak(hz):                                                            # the simulator differentiates with a central difference
            wt = 2 * math.pi * hz / 48000
            return -70.0 + 20 * math.log10(hz / 1000.0 * math.sin(wt) / wt)
        for hz in (1000.0, 2000.0, 8000.0):                                      # 6 dB an octave
            i = int(np.argmin(np.abs(f - hz)))
            assert db[i] == pytest.approx(leak(f[i]), abs=0.5)
    L = r["channels"]["L"]
    assert L["snr"] > 80 and L["noiseOff"] < -95 and L["snr"] == pytest.approx(L["rms"] - L["noiseOff"], abs=0.05)
    rows = readings_rows("imd", r)
    assert any(row[0].startswith("SNR") for row in rows) and any(row[0].startswith("Crosstalk at the tones") for row in rows)
    # off: the one block only; and no leak reads under the floor
    raw = E.ACQUIRE["imd"](E.Ctx(qa, ST.validate_patch(s, {"imd": {"mtExtra": "Off"}})))
    assert "qL" not in raw.arrays and E.ANALYSE["imd"](raw, s)["crosstalk"] is None
    r = E.ANALYSE["imd"](E.ACQUIRE["imd"](E.Ctx(qa_with(), s)), s)
    assert all(r["crosstalk"][d]["worst"] is None for d in ("LR", "RL"))


def test_a_project_saved_before_the_conventions_were_settings_takes_the_new_defaults():
    from app.controller import Controller
    old = Controller._merge_defaults({"imd": {"std": "CCIF", "ccifRef": "One tone"}})         # no `sum`: saved before
    assert old["imd"]["ccifRef"] == "Both, RMS" and old["imd"]["sum"] == "Voltages" and old["imd"]["std"] == "CCIF"
    chosen = Controller._merge_defaults({"imd": {"std": "CCIF", "ccifRef": "One tone", "sum": "Voltages"}})
    assert chosen["imd"]["ccifRef"] == "One tone"                                         # chosen since: it stays
    assert Controller._merge_defaults({"imd": {"ccifRef": "Both tones"}})["imd"]["ccifRef"] == "Both tones"


def test_a_multitone_is_read_once_the_coupling_s_start_up_step_has_gone(monkeypatch):
    # On the bench (11 Nov 2026) the multitone read TD+N -72 dB through cables alone, the same on both channels: the
    # tones' onset through the analyzer's AC-coupled inputs (0.4 Hz) leaves a decaying step, and a block read with no
    # window takes anything that doesn't repeat for distortion. Whole blocks are played first now.
    from qa403.dut import HighPass

    def tdn(settle_s):
        monkeypatch.setattr(I, "PERIODIC_SETTLE_S", settle_s)
        qa = qa_with(dut_hp=HighPass(0.4))
        r, _ = run(qa, std="Multitone", level=-6.0, mtExtra="Off")
        return r["channels"]["L"]["imd"]
    assert tdn(0.0) > -85.0                                  # as it was: the step, not the device
    assert tdn(2.5) < -98.0                                  # as it is: the simulated analyzer's own noise
    assert I.PERIODIC_SETTLE_S == 2.5


def test_npr_is_the_density_beside_each_notch_not_the_band_s_mean():
    # the played noise with white noise of a known density laid over it: in each notch the ratio is the played density
    # just beside the notch over that white density. The noise is pink, so the band's mean density (which this used)
    # sat 10.8 dB under what is played at 250 Hz, and the NPR there read that much low.
    fs, n = 48000, 65536
    plan = I.periodic_plan("NPR", fs, n)
    unit, rms = I.periodic_wave("NPR", plan, n)
    rng = np.random.default_rng(4)
    white = 1e-5 * unit.std() / 1.0 * rng.standard_normal(n)
    r = I.analyse_periodic(unit + white, fs, "NPR", plan, rms, 0.0)
    p_unit = np.abs(np.fft.rfft(unit) / (n / 2)) ** 2 / 2
    p_white = float(np.mean(np.abs(np.fft.rfft(white) / (n / 2)) ** 2 / 2))
    for row, (fc, a, b) in zip(r["notches"], plan["notches"]):
        w = b - a + 1
        beside = np.concatenate([p_unit[a - w:a], p_unit[b + 1:b + 1 + w]])
        want = 10 * math.log10(float(beside[beside > 0].mean()) / p_white)
        assert row["npr"] == pytest.approx(want, abs=1.5), (fc, row["npr"], want)
    by_hz = {round(row["hz"]): row["npr"] for row in r["notches"]}
    assert by_hz[250] - by_hz[4000] == pytest.approx(10 * math.log10(4000 / 250), abs=2.0)     # pink: 12 dB more at 250 Hz than at 4 kHz
