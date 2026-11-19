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
    hum, by where the bins fell. Now no products, TD+N as without the hum, and the hum given apart."""
    r = _run(_loop(hum), mains=mains, level=-10.0, fft=fft, mtExtra="Off")
    clean = _run(_loop(), mains=mains, level=-10.0, fft=fft, mtExtra="Off")
    L, C = r["channels"]["L"], clean["channels"]["L"]
    assert L["td"] is None and L["even"] is None and L["odd"] is None, (L["td"], L["even"], L["odd"])
    assert not [x for x in L["segments"] if x["td"] is not None]
    assert abs(L["imd"] - C["imd"]) < 1.0, (L["imd"], C["imd"])
    assert not L["humLeft"]
    assert L["hum"]["dbv"] == pytest.approx(_total(hum), abs=0.5)
    assert {round(x["hz"]) for x in L["hum"]["lines"]} == {round(f) for f, _ in hum}


def test_the_push_pull_demo_reads_its_hum_as_hum():
    """The demo push-pull amp, Multitone at -20 dBV: 'distortion alone -70.3 dB', 'even orders -70.7 dB' and the worst
    stretch 101 to 127 Hz were its 120 Hz ripple; the noise with the tones (hum partly in it) read -84.4 dBV beside
    -78.9 dBV with nothing playing. Now the hum is about -80 dBV at 120 Hz, out of both noises, which read alike."""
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
    assert "  hum with nothing playing (taken out of that noise)" in rows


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
