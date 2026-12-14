"""Multitone and a device's hum: a hum line isn't periodic in the block, so through the rectangular window its skirt
reached the gaps and read as even orders, odd orders or noise as the FFT size placed it (the demo push-pull amp's 120 Hz
ripple read as -70 dB of distortion). The mains' multiples are fitted, taken out and given apart as the hum."""
import math
import re

import numpy as np
import pytest

from app import engine as E
from app import imd as I
from app import settings as ST
from app.readings import readings_rows
from qa403 import QA403
from qa403.fake import FakeAnalyzer

AMP_HUM = [(120.0, 1e-4), (60.0, 1.8e-5), (180.0, 1e-5)]          # the demo push-pull amp's: -79.8 dBV in all


def _run(fake_kw, session=None, mains=60.0, **g):
    fake = FakeAnalyzer(**fake_kw)
    qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"imd": dict(dict(std="Multitone", fft=65536), **g), "noise": {"mains": mains},
                                           "session": session or {}})
    raw = I.acquire(E.Ctx(qa, s))
    return I.analyse(raw, s)


def _loop(hum=None):
    return {"wiring": {"IN L": "OUT L±", "IN R": "OUT R±"}, "seed": 1, "hum": hum or []}


def _total(hum):
    return 10 * math.log10(sum(v * v for _, v in hum))


@pytest.mark.parametrize("mains,hum,fft", [(60.0, AMP_HUM, f) for f in (32768, 65536, 131072)]
                         + [(50.0, [(100.0, 1e-4), (50.0, 2e-5)], f) for f in (32768, 65536, 131072)])
def test_hum_on_a_linear_loopback_is_not_read_as_distortion(mains, hum, fft):
    """A perfectly linear loopback with hum read TD -61.8 dB, even orders -61.9 (65536), odd orders -61.5 (32768): the
    hum, by where the bins fell. Now no products, TD+N with the hum's power in it (counted, the default) and as without
    the hum when it is left out, and the hum given apart."""
    r = _run(_loop(hum), mains=mains, level=-10.0, fft=fft, mtExtra="Off")
    clean = _run(_loop(), mains=mains, level=-10.0, fft=fft, mtExtra="Off")
    L, C = r["channels"]["L"], clean["channels"]["L"]
    assert L["td"] is None and L["even"] is None and L["odd"] is None, (L["td"], L["even"], L["odd"])
    assert not [x for x in L["segments"] if x["td"] is not None]
    hum_db = _total(hum) - L["rms"]
    assert r["humInTdn"] is True
    assert L["imd"] == L["imdHum"] and abs(L["imdHum"] - hum_db) < 1.0, (L["imdHum"], hum_db)
    assert abs(L["imdNoHum"] - C["imd"]) < 1.0, (L["imdNoHum"], C["imd"])
    assert not L["humLeft"]
    assert L["hum"]["dbv"] == pytest.approx(_total(hum), abs=0.5)
    assert {round(x["hz"]) for x in L["hum"]["lines"]} == {round(f) for f, _ in hum}


def test_the_push_pull_demo_reads_its_hum_as_hum():
    """The demo push-pull amp, Multitone at -20 dBV: 'distortion alone -70.3 dB', 'even orders -70.7 dB' and the worst
    stretch 101 to 127 Hz were its 120 Hz ripple; the noise with the tones (hum partly in it) read -84.4 dBV beside
    -78.9 dBV with nothing playing. Now the hum is about -80 dBV at 120 Hz, counted in both noises (or left out of both), which read alike."""
    from qa403.dut import demo_fake_kwargs
    kw, _ = demo_fake_kwargs("Push-pull amp")
    r = _run(kw, session={"dut": "device", "device": "amp", "load": 8.0}, level=-20.0)
    for c in "LR":
        ch = r["channels"][c]
        assert ch["td"] is None or ch["td"] < -90.0, ch["td"]
        # the device's noise, -130 dBV a bin, leaves the fit's level within about a decibel (its frequency and level go
        # together from the odd bins alone): pm says how far, 19 times in 20
        assert 0.1 < ch["hum"]["pm"] < 2.0
        assert abs(ch["hum"]["dbv"] - -79.8) < ch["hum"]["pm"] + 0.2, ch["hum"]
        assert any(abs(x["hz"] - 120.0) < 0.5 and abs(x["dbv"] - -80.0) < ch["hum"]["pm"] + 0.2 for x in ch["hum"]["lines"])
        assert abs(ch["noiseDbv"] - ch["noiseOff"]) < 1.5, (ch["noiseDbv"], ch["noiseOff"])
        assert ch["humOff"] == pytest.approx(-79.8, abs=1.0)
    rows = {row[0]: row for row in readings_rows("imd", r)}
    assert re.fullmatch(r"-\d+\.\d dBV ± \d\.\d dB", rows["Hum, the mains' multiples (taken out of the gaps)"][1])
    assert "  hum with nothing playing (counted in that noise)" in rows


FS, N = 48000, 65536


def _synthetic(hum=(), a2=0.0, a3=0.0, mains=60.0, seed=3):
    plan = I.periodic_plan("Multitone", FS, N)
    x, rms = I.periodic_wave("Multitone", plan, N)
    x = 0.5 * x
    t = np.arange(N) / FS
    y = x + a2 * x ** 2 + a3 * x ** 3 + 1e-6 * np.random.default_rng(seed).standard_normal(N)
    for f, v in hum:
        y = y + v * math.sqrt(2) * np.sin(2 * np.pi * f * t + 0.3)
    return I.analyse_periodic(y, FS, "Multitone", plan, 0.5 * rms, 12.0, mains)


def test_with_no_hum_every_figure_is_as_before():
    """Nothing to take out: with the mains given every Multitone figure reads as it did without (within 0.05 dB)."""
    for a2, a3 in ((0.0, 0.0), (0.003, 0.0), (0.0, 0.01)):
        new, old = _synthetic(a2=a2, a3=a3), _synthetic(a2=a2, a3=a3, mains=None)
        assert new["hum"]["lines"] == [] and new["hum"]["dbv"] is None
        for k in ("imd", "td", "even", "odd", "noise", "noiseDbv", "rms", "level", "flatMin", "flatMax"):
            assert (new[k] is None) == (old[k] is None), k
            if new[k] is not None:
                assert abs(new[k] - old[k]) < 0.05, (k, new[k], old[k])
        for a, b in zip(new["segments"], old["segments"]):
            for k in ("tdn", "td", "even", "odd", "noise"):
                assert (a[k] is None) == (b[k] is None) and (a[k] is None or abs(a[k] - b[k]) < 0.05), (k, a, b)


def test_a_line_off_the_mains_is_left_out_and_said():
    """A line further from a mains multiple than the fit searches (121.6 Hz on 60 Hz mains) can't be taken out: the
    stretches it reaches give no products, the band's products leave them out, the hum isn't given, and a check says so."""
    r = _synthetic(hum=[(121.6, 1e-4)])
    assert r["humLeft"] and r["humLeft"][0]["hz"] == pytest.approx(120.0)
    lo, hi = r["humLeft"][0]["lo"], r["humLeft"][0]["hi"]
    assert lo < 121.6 < hi
    on = [x for x in r["segments"] if x["lo"] < 121.6 < x["hi"]]
    assert on and all(x.get("hum") and x["td"] is None and x["even"] is None and x["odd"] is None for x in on)
    assert r["td"] is None and r["even"] is None and r["odd"] is None
    assert r["hum"]["dbv"] is None
    rows = {row[0]: row for row in readings_rows("imd", {"meas": "imd", "std": "Multitone", "mode": "Single", "channels": {"L": r, "R": None}})}
    assert rows["Hum, the mains' multiples (taken out of the gaps)"][1].startswith("—")


def test_the_check_names_a_line_left_in():
    r = _run(_loop([(121.6, 1e-4)]), level=-10.0, mtExtra="Off")
    texts = [c["text"] for c in r["checks"]]
    assert any(t.startswith("L and R: a hum line near 120 Hz couldn't be taken out") for t in texts), texts


HUM_71 = [(50.0, 3e-5)]             # -90.5 dBV at 50 Hz: 71.7 dB under the tones at -10 dBV


def test_a_humming_device_reads_its_hum_in_td_n_by_default():
    """Hum at -71.7 dB against the tones read TD+N -98.0 dB, as with no hum, and a TD+N limit passed a humming device it
    used to fail. TD+N counts everything but the tones, as THD+N does, unless the setting leaves the hum out."""
    r = _run(_loop(HUM_71), mains=50.0, level=-10.0, mtExtra="Off")
    clean = _run(_loop(), mains=50.0, level=-10.0, mtExtra="Off")
    L, C = r["channels"]["L"], clean["channels"]["L"]
    assert abs(L["imd"] - -71.7) < 0.5, L["imd"]
    assert abs(L["noise"] - -71.7) < 0.5, L["noise"]            # TD + noise = TD+N: the noise holds it too
    assert L["td"] is None
    v = E.verdict("imd", r, {"imd": -80.0})
    assert v["pass"] is False and v["qualifier"] == "TD+N, hum included"
    assert E.verdict("imd", clean, {"imd": -80.0})["pass"] is True
    # left out: as with no hum, and said so
    o = _run(_loop(HUM_71), mains=50.0, level=-10.0, mtExtra="Off", mtHum="Left out")
    O = o["channels"]["L"]
    assert o["humInTdn"] is False
    assert abs(O["imd"] - C["imd"]) < 0.5 and abs(O["noise"] - C["noise"]) < 0.5, (O["imd"], C["imd"])
    assert O["imdHum"] == pytest.approx(L["imdHum"], abs=0.01)
    v = E.verdict("imd", o, {"imd": -80.0})
    assert v["pass"] is True and v["qualifier"] == "TD+N, hum left out"
    rows = {row[0]: row for row in readings_rows("imd", r)}
    assert rows["  the hum in TD+N, the noise and the SNR"][1] == "counted"
    assert rows["  TD+N with the hum"][1].startswith("-71.") and rows["  TD+N with the hum left out"][1].startswith("-9")
    rows = {row[0]: row for row in readings_rows("imd", o)}
    assert rows["  the hum in TD+N, the noise and the SNR"][1] == "left out"


def test_the_stretch_holding_a_hum_line_counts_it_with_the_hum_counted():
    """The stretches' TD+N and noise follow the setting: the hum line in the stretch it lies in, never in its products."""
    r = _run(_loop(HUM_71), mains=50.0, level=-10.0, mtExtra="Off")
    o = _run(_loop(HUM_71), mains=50.0, level=-10.0, mtExtra="Off", mtHum="Left out")
    on = [i for i, x in enumerate(r["channels"]["L"]["segments"]) if x["lo"] < 50.0 < x["hi"]]
    assert len(on) == 1
    a, b = r["channels"]["L"]["segments"][on[0]], o["channels"]["L"]["segments"][on[0]]
    assert abs(a["tdn"] - -71.7) < 0.5 and abs(a["noise"] - -71.7) < 0.5, a
    assert b["tdn"] < -90.0 and a["td"] is None and b["td"] is None, b
    # the others alike either way
    for x, y in zip(r["channels"]["L"]["segments"], o["channels"]["L"]["segments"]):
        if not (x["lo"] < 50.0 < x["hi"]):
            assert x["tdn"] == y["tdn"] and x["noise"] == y["noise"]


def test_the_snr_follows_the_setting():
    """The SNR's noise, with nothing playing, holds the hum as the gaps do: counted by default, taken off when left out."""
    r = _run(_loop(HUM_71), mains=50.0, level=-10.0)
    o = _run(_loop(HUM_71), mains=50.0, level=-10.0, mtHum="Left out")
    for c in "LR":
        a, b = r["channels"][c], o["channels"][c]
        assert a["humOff"] == pytest.approx(-90.5, abs=1.0) and b["humOff"] == a["humOff"]
        assert abs(a["noiseOff"] - -90.5) < 1.0, a["noiseOff"]
        assert b["noiseOff"] < a["noiseOff"] - 10.0 and b["snr"] > a["snr"] + 10.0, (a["snr"], b["snr"])
    rows = {row[0]: row for row in readings_rows("imd", o)}
    assert "  hum with nothing playing (taken out of that noise)" in rows


@pytest.mark.parametrize("mt_hum", ["Included", "Left out"])
def test_a_sweeps_floor_line_takes_the_hum_as_the_reading_does(mt_hum):
    """Against level, a loopback with hum and no distortion reads at its floor: the generator-off line took the gaps
    raw, and 50 Hz on a 32k block falls on a tone's bin, so the line sat 12 dB under a reading that counts the hum (and
    over one that leaves it out). Now both fit the hum and count it, or not, alike."""
    r = _run(_loop(HUM_71), mains=50.0, mode="Sweep", fft=32768, step=10.0, mtHum=mt_hum, **{"from": -30.0, "to": -10.0})
    assert r["humInTdn"] is (mt_hum == "Included")
    for st in r["steps"]:
        assert abs(st["L"]["imd"] - st["L"]["floorOff"]) < 1.0, (st["dbv"], st["L"]["imd"], st["L"]["floorOff"])


@pytest.mark.parametrize("f,fft", [(720.0, 65536), (360.0, 131072), (2220.0, 131072)])
def test_a_line_on_a_mains_multiple_is_taken_out(f, fft):
    """The fit's cost on the odd bins has a dip about every 2 bins (7 within the search of 720 Hz on 65536 points), and
    golden section over the whole search stopped on a wrong one: a line exactly on a multiple was said to be off the mains
    (720 Hz, 360 Hz) or fitted at 2203 Hz and read as -61.4 dB of odd orders (2220 Hz). Now each is taken out."""
    r = _run(_loop([(f, 1e-4)]), level=-10.0, fft=fft, mtExtra="Off", mtHum="Left out")
    clean = _run(_loop(), level=-10.0, fft=fft, mtExtra="Off")
    L, C = r["channels"]["L"], clean["channels"]["L"]
    assert not L["humLeft"] and not [c for c in r["checks"] if "hum line" in c["text"]]
    assert L["hum"]["dbv"] == pytest.approx(-80.0, abs=0.2)
    assert [round(x["hz"]) for x in L["hum"]["lines"]] == [round(f)]
    assert L["td"] is None and L["even"] is None and L["odd"] is None
    assert abs(L["noise"] - C["noise"]) < 0.5, (L["noise"], C["noise"])


def _demo(name, seed, **g):
    from qa403.dut import demo_fake_kwargs
    kw, _ = demo_fake_kwargs(name)
    kw = dict(kw, seed=seed)
    return _run(kw, session={"dut": "device", "device": "amp", "load": 8.0}, level=-20.0, mtExtra="Off", **g)


def test_a_line_almost_on_a_bin_of_its_own_isnt_given_a_level():
    """The demo single-ended amp's 60 Hz line (-88 dBV) lies 0.08 bins from bin 82 on 65536 points, where the odd bins
    the fit reads hardly see it: seed 17 fitted it on that bin at -61.8 dBV and gave the hum '-61.6 dBV ± 229.5 dB' (it
    is -74.7). Now that line's level isn't given, its power is bounded by what its bins hold, and the hum is right."""
    r = _demo("Single-ended amp", 17)
    L = r["channels"]["L"]
    h = L["hum"]
    assert h["unread"] is False and h["pm"] is not None and h["pm"] <= I.MT_HUM_PIN_DB, h
    assert abs(h["dbv"] - -74.7) < h["pm"] + 0.2, h
    assert [x["dbv"] for x in h["lines"] if round(x["hz"]) == 60] == [None]
    rows = {row[0]: row for row in readings_rows("imd", r)}
    assert re.fullmatch(r"-7\d\.\d dBV ± \d\.\d dB", rows["Hum, the mains' multiples (taken out of the gaps)"][1])


def test_a_hum_whose_level_isnt_known_is_a_dash_and_said():
    """The demo push-pull amp on 32768 points: its 120 Hz ripple, nearly all its hum, lies 0.08 bins from bin 82 and its
    level can't be pinned (it read 4 dB low against a stated ± 2.9 dB). The hum, and the noise that counts it, are a dash,
    a check says why, and TD+N with the hum is read from the gaps as they are."""
    r = _demo("Push-pull amp", 1, fft=32768)
    L = r["channels"]["L"]
    assert L["hum"]["unread"] is True and L["hum"]["dbv"] is None and L["hum"]["pm"] is None
    assert L["noise"] is None and L["noiseDbv"] is None
    # the hum's -79.8 dBV with what is left when it is taken out
    assert abs(L["imdHum"] - 10 * math.log10(10 ** ((-79.8 - L["rms"]) / 10) + 10 ** (L["imdNoHum"] / 10))) < 0.5, (L["imdHum"], L["imdNoHum"])
    # the stretch holding the line can't count it
    assert [(x["tdn"], x["noise"]) for x in L["segments"] if x["lo"] < 120.0 < x["hi"]] == [(None, None)]
    rows = {row[0]: row for row in readings_rows("imd", r)}
    assert rows["Hum, the mains' multiples (taken out of the gaps)"][1] == "— (a line's level not known)"
    assert any("the hum's level isn't known" in c["text"] for c in r["checks"]), [c["text"] for c in r["checks"]]
    o = _demo("Push-pull amp", 1, fft=32768, mtHum="Left out")
    assert o["channels"]["L"]["noise"] is not None and o["channels"]["L"]["hum"]["dbv"] is None


def test_a_stretch_that_loses_product_bins_beside_a_line_gives_no_products():
    """The demo single-ended amp, seed 1: the bins beside its 60 and 120 Hz lines that the fit can't read (80 to 84, 162
    to 167) hold products, and the stretches 51 to 63 Hz and 101 to 127 Hz, summed over the bins left, read -85.4 and
    -75.8 dB against -78.6 and -73.5 without the hum. Now their products are a dash, the stretch marked as beside the hum,
    and every other stretch reads as without the hum."""
    from qa403.dut import demo_fake_kwargs
    kw, _ = demo_fake_kwargs("Single-ended amp")
    r = _run(dict(kw, seed=1), level=-20.0, mtExtra="Off")
    c = _run(dict(kw, seed=1, hum=[]), level=-20.0, mtExtra="Off")
    for a, b in zip(r["channels"]["L"]["segments"], c["channels"]["L"]["segments"]):
        if a["lo"] < 60.0 < a["hi"] or a["lo"] < 120.0 < a["hi"]:
            assert a.get("hum") and a["td"] is None and a["even"] is None, a
        elif a["hi"] < 1000.0:
            assert not a.get("hum") and (a["td"] is None) == (b["td"] is None), (a, b)
            assert a["td"] is None or abs(a["td"] - b["td"]) < 0.5, (a, b)


@pytest.mark.parametrize("f", [61.3, 727.0])
def test_a_line_left_in_leaves_no_noise_and_td_n_from_the_gaps(f):
    """A -80 dBV line off the mains (61.3 Hz, 727 Hz on 60 Hz mains) can't be taken out: its skirt reaches far past the
    bins left out, and the noise read 10 dB high (-87.9 dB against -98.0) though the check said the hum was left out of
    it; its fit, at the wrong frequency, was taken off and not counted back, so TD+N with the hum read 12 dB low. Now the
    noise and TD+N with the hum left out are a dash, TD+N with the hum is read from the gaps as they are, and the check
    says so."""
    r = _run(_loop([(f, 1e-4)]), level=-10.0, mtExtra="Off")
    clean = _run(_loop(), level=-10.0, mtExtra="Off")
    L, C = r["channels"]["L"], clean["channels"]["L"]
    assert L["humLeft"]
    assert L["noise"] is None and L["noiseDbv"] is None and L["imdNoHum"] is None
    want = 10 * math.log10(10 ** ((-80.0 - L["rms"]) / 10) + 10 ** (C["imd"] / 10))
    assert L["imd"] == L["imdHum"] and abs(L["imdHum"] - want) < 0.5, (L["imdHum"], want)
    texts = [c["text"] for c in r["checks"] if "couldn't be taken out" in c["text"]]
    assert texts and "the noise with the tones playing and TD+N with the hum left out aren't given" in texts[0], texts
    o = _run(_loop([(f, 1e-4)]), level=-10.0, mtExtra="Off", mtHum="Left out")
    assert o["channels"]["L"]["imd"] is None and o["channels"]["L"]["noise"] is None


@pytest.mark.parametrize("f", [61.6, 50.0])
def test_a_line_left_on_a_tone_s_bin_gives_no_td_n_with_the_hum(f):
    """imd-f09-b9-1-again: on 32k a -80 dBV line at 61.6 Hz (or 50 Hz) on 60 Hz mains can't be taken out and lies within
    half a bin of a tone: its power falls in the tone's bin, not the gaps, and TD+N 'with the hum, read from the gaps as
    they are' read -81.7 dB (-73.8) where the line alone is about -61, passing a -70 dB limit. That TD+N isn't given, the
    run isn't graded on it, and the check says why; a line left in the gaps (64 Hz) is still read from them."""
    r = _run(_loop([(f, 1e-4)]), level=-10.0, mtExtra="Off", fft=32768)
    for c in "LR":
        ch = r["channels"][c]
        assert ch["humLeft"] and ch["humOnTone"]
        assert ch["imd"] is None and ch["imdHum"] is None and ch["imdNoHum"] is None
    assert E.verdict("imd", r, {"imd": -70.0}) is None
    assert any("TD+N with the hum isn't given either: the line lies on or beside a tone's bin, so the gaps don't hold it." in c["text"]
               and "read from the gaps as they are" not in c["text"] for c in r["checks"])
    ok = _run(_loop([(64.0, 1e-4)]), level=-10.0, mtExtra="Off", fft=32768)
    L = ok["channels"]["L"]
    assert L["humLeft"] and not L["humOnTone"] and L["imd"] is not None
    assert abs(L["imd"] - (-80.0 - L["rms"])) < 1.5, (L["imd"], L["rms"])


def test_td_n_not_given_says_so_everywhere_in_a_single_run():
    """gate-b13-n1: with TD+N not given (a hum line on a tone's bin) the summary and the TD+N reading said 'below the
    noise', where the hum stands about 20 dB over the gaps' TD+N, and the limit's words said nothing. Each says it isn't
    given and why; the verdict leaves the run ungraded and a check says why."""
    s_lim = {"limits": {"on": True, "imd": -70.0}}
    fake = FakeAnalyzer(**_loop([(61.6, 1e-4)]))
    qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"imd": dict(std="Multitone", fft=32768, level=-10.0, mtExtra="Off"),
                                          "noise": {"mains": 60.0}, **s_lim})
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    for c in "LR":
        assert r["channels"][c]["imdNotGiven"] == "humOnTone"
        v, why = E.imd_judged(r, c, -70.0)
        assert v is None and why == f"{c}: TD+N isn't given (a hum line on or beside a tone’s bin), so {c} is not judged."
    assert "below the noise" not in r["summary"] and r["summary"].count("not given (a hum line on or beside a tone’s bin)") == 2
    assert any("TD+N isn't given (a hum line on or beside a tone’s bin), so L is not judged." in ch["text"] for ch in r["checks"])
    rows = {row[0]: row[1:] for row in readings_rows("imd", r)}
    assert rows["TD+N"] == ["— (not given: a hum line on or beside a tone’s bin)"] * 2


def _mt_sweep(limit=None):
    """A Multitone level sweep, -40 to 0 dBV, with a -80 dBV line at 61.6 Hz on 60 Hz mains (32k: on a tone's bin) and
    distortion that reads -60.5 dB at 0 dBV: the quiet steps' TD+N isn't given, the loudest's is."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=1, hum=[(61.6, 1e-4)], distortion=(0.0, 3e-3))
    qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    p = {"imd": dict(std="Multitone", fft=32768, mtExtra="Off", mode="Sweep", **{"from": -40.0, "to": 0.0, "step": 10.0}),
         "noise": {"mains": 60.0}}
    if limit is not None:
        p["limits"] = {"on": True, "imd": limit}
    s = ST.validate_patch(ST.defaults(), p)
    return I.analyse(I.acquire(E.Ctx(qa, s)), s)


def test_a_multitone_sweep_with_steps_not_given_is_not_graded_on_the_others_alone(tmp_path):
    """gate-b13-n1: a level sweep dropped the steps whose TD+N isn't given (no bound, no floor) and took its worst from
    the others alone, graded as a figure: the steps left out are the quiet ones, where the hum is largest, and the sweep
    passed a limit they may fail. Now the worst and best aren't given; a limit the steps given already exceed fails, any
    other isn't graded; the 1 % level isn't read where such a step lies under it; and the summary, readings, CSV and
    checks say not given, never 'below the noise' or 'over 1 % from the first step'."""
    import csv
    import io
    from app.readings import write_csv
    r = _mt_sweep(-60.0)
    steps = [st["L"] for st in r["steps"]]
    assert [x["imdNotGiven"] for x in steps[:-1]] == ["humOnTone"] * 4 and steps[-1]["imd"] is not None
    for c in "LR":
        ch = r["channels"][c]
        assert ch["worst"] is None and ch["best"] is None and ch["bestUnder"] is None and ch["notGivenSteps"] == 4
        assert ch["worstSeen"] == r["steps"][-1][c]["imd"]
        assert ch["levelAt1pct"] is None and ch["levelAt1pctWhy"] == "notGiven"
        v, why = E.imd_judged(r, c, -60.0)
        assert v is None and why.startswith(f"{c}: TD+N isn't given at 4 steps of the sweep (a hum line on or beside a tone’s bin)")
    assert E.verdict("imd", r, {"imd": -60.0}) is None                          # -60.5 given: the worst may be over or under
    fail = E.verdict("imd", r, {"imd": -70.0})                                  # already over at the step given: Fail
    assert fail and fail["pass"] is False and fail["values"]["L"] == steps[-1]["imd"]
    assert "below the noise" not in r["summary"] and "not given" in r["summary"]
    assert any("TD+N isn't given at 4 steps, from −40.0 to −10.0 dBV" in ch["text"] for ch in r["checks"])
    rows = {row[0]: row[1:] for row in readings_rows("imd", r)}
    assert all(x.startswith("— (not given at 4 steps") for x in rows["Worst IMD"] + rows["Best IMD"])
    assert all("over 1 %" not in x and "not read" in x for x in rows["Where IMD reaches 1 %"])
    assert not any("below the noise" in x for row in rows.values() for x in row)
    path = tmp_path / "imd.csv"
    write_csv(path, "imd", {"id": "r0001", "created": "now", "results": r, "settings": ST.defaults()})
    cells = [row for row in csv.reader(io.StringIO(path.read_text(encoding="utf-8")))]
    assert sum("not given (a hum line on or beside a tone’s bin)" in x for row in cells for x in row) == 4 * 2 * 2


def test_a_sweep_failed_on_the_worst_given_says_at_least_in_the_report_and_readings_command():
    """gate-b13-n1-again: a Multitone sweep with TD+N not given at its quiet steps fails a limit its loudest step given is
    already over, graded by worstSeen. The readings give no worst, only 'at least -60.4 dB', but the report printed
    'Worst IMD L −60.4 / R −60.4 dB … FAIL by 9.6 dB' and the series table '−60.4 dB': a figure nothing read, and a margin
    that is only a lower bound. Now the verdict marks the channels (lowerBound) and every place prints 'at least'."""
    from app import client as CL
    from app import report as RP
    r = _mt_sweep()
    v = E.verdict("imd", r, {"imd": -70.0})
    assert v["pass"] is False and v["lowerBound"] == {"L": True, "R": True} and "shown" not in v
    g = dict(RP.grade("imd", v), measurement="imd", runId="r0001")
    line = RP._grade_line(g)
    assert "Worst IMD L at least −60.5 / R at least −60.5 dB, limit −70 dB" in line and "FAIL by at least 9.5 dB" in line
    assert RP._figure({"meas": "imd", "results": r, "verdict": v})[1] == "at least −60.5 dB"
    said = CL._verdict_lines(dict(v, limitsOn=True), readings_rows("imd", r))
    assert said[1] == "Worst IMD, limit -70.0 dB: fail (L at least -60.5, R at least -60.5 dB)"
    # a figure given at every step stays a figure, with no lowerBound
    plain = E.verdict("imd", _mt_sweep_plain(), {"imd": -70.0})
    assert plain and "lowerBound" not in plain and " at least" not in RP._grade_line(dict(RP.grade("imd", plain), measurement="imd", runId="r0002"))


def _mt_sweep_plain():
    """The same sweep with no hum: TD+N given at every step."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=1, distortion=(0.0, 3e-3))
    qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"imd": dict(std="Multitone", fft=32768, mtExtra="Off", mode="Sweep", **{"from": -40.0, "to": 0.0, "step": 10.0}),
                                          "noise": {"mains": 60.0}})
    return I.analyse(I.acquire(E.Ctx(qa, s)), s)


def test_a_rule_on_the_worst_imd_reads_the_worst_given_as_a_lower_bound():
    """gate-b14-n3: with TD+N not given at some steps the measurement's own limit fails where worstSeen is over it, but a
    rule on 'Worst IMD' read the cell '— (…; at least -60.5 dB)' as nothing and was 'not read'. Now it is graded as the
    measurement's limit is: an 'at most' already broken fails, an 'at least' already met passes, else not read."""
    from app import limits as LM
    r = _mt_sweep()
    seen = r["channels"]["L"]["worstSeen"]
    rule = lambda lo, hi: {"meas": "imd", "reading": "Worst IMD", "channel": "LR", "min": lo, "max": hi, "margin": 1.0}
    at_most = LM.grade_rules("imd", r, [rule(None, -70.0)])[0]
    assert at_most["state"] == "fail" and at_most["values"]["L"] == seen and at_most["least"] == {"L": True, "R": True}
    assert at_most["by"]["L"] == round(-70.0 - seen, 6)
    assert LM.grade_rules("imd", r, [rule(None, -40.0)])[0]["state"] == "not read"    # the steps not given may be over it
    assert LM.grade_rules("imd", r, [rule(-80.0, None)])[0]["state"] == "pass"         # at least -60.5: over -80 already
    assert LM.grade_rules("imd", r, [rule(-50.0, None)])[0]["state"] == "not read"
    # the dash's bound is for rules alone: runs side by side don't difference it
    from app import readings as RD
    readings_rows("imd", r)
    assert not any(k[0] == "Worst IMD" for k in RD.last_raw()) and RD.last_raw_least()[("Worst IMD", "L")] == seen


def test_a_fail_with_one_channel_a_lower_bound_and_the_other_worse_says_by_at_least():
    """gate-b15-n1: L known at -50 dB, R only at least -55 dB, against -60 dB: R's worst may be over L's, so the margin
    of 10 dB (L's) is only a lower bound too, and the grade line says 'by at least'; with no channel a bound, it doesn't."""
    from app import report as RP
    v = {"pass": False, "limit": -60.0, "values": {"L": -50.0, "R": -55.0}, "lowerBound": {"R": True}, "metric": "Worst IMD"}
    g = dict(RP.grade("imd", v), measurement="imd", runId="r0001")
    assert g["byAtLeast"] is True
    line = RP._grade_line(g)
    assert "FAIL by at least 10.0 dB" in line and "R at least −55.0" in line, line
    plain = {k: x for k, x in v.items() if k != "lowerBound"}
    assert "by at least" not in RP._grade_line(dict(RP.grade("imd", plain), measurement="imd", runId="r0002"))
