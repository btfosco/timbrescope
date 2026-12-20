"""A multitone of a number of tones typed (imd.mtSpacing "Number of tones", imd.mtCount): the tones placed by today's
plan's rules over today's band, the most that fit, one more refused before anything plays with the words, every reading
for a number typed, and Tones per octave as it was, bit for bit."""
import hashlib
import json
import math

import numpy as np
import pytest

from app import engine as E
from app import imd as I
from app import present_pages as PP
from app import settings as ST
from app.readings import readings_rows
from qa403 import QA403
from qa403.fake import FakeAnalyzer

# periodic_plan and periodic_wave of Tones per octave as main made them before this build (207d063a): sha256 of the plan
# (JSON, keys sorted) and the block's samples, first 16 hex digits
MAIN = {"48000/32768/3": "9b54c7fa387488af", "48000/32768/6": "6c61551747dca4c9", "48000/32768/12": "74f6132ec2e6e53a",
        "48000/65536/3": "f198753b2583c8d3", "48000/65536/6": "dfbe9475e22dbbe4", "48000/65536/12": "5eb7f42a209fc104",
        "96000/65536/3": "b6c803a7cf4402b6", "96000/65536/6": "873771942eac83cf", "96000/65536/12": "091fac5465d3a19b",
        "192000/32768/3": "42b61418fcc1966c", "192000/32768/6": "9cbcf716e380fbca", "192000/32768/12": "858e526820d15663",
        "44100/131072/3": "5102c258118a699a", "44100/131072/6": "a5e7de3c77851531", "44100/131072/12": "7d5c7065643ce8d2"}


def qa_with(**kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    return qa


def run(count, fft=32768, **g):
    qa = qa_with(distortion=(1e-3, 1e-3))
    s = ST.defaults()
    s["imd"].update(dict(std="Multitone", fft=fft, level=-6.0, mtSpacing="Number of tones", mtCount=float(count)), **g)
    return I.analyse(I.acquire(E.Ctx(qa, s)), s), s


def plan_rules(plan, fs, n):
    ks = plan["bins"]
    assert all(k % 4 == 2 and k >= 6 for k in ks)                   # twice an odd number: no product on an odd bin
    assert all(b - a >= 4 for a, b in zip(ks, ks[1:]))               # 4 bins apart at the least
    assert ks[-1] <= I._mt_top_bin(fs, n)                            # within the band


def test_tones_per_octave_plans_and_waves_as_before_bit_for_bit():
    for key, h in MAIN.items():
        fs, n, d = (int(x) for x in key.split("/"))
        p = I.periodic_plan("Multitone", fs, n, d)
        w = I.periodic_wave("Multitone", p, n)[0]
        assert hashlib.sha256(json.dumps(p, sort_keys=True).encode() + w.tobytes()).hexdigest()[:16] == h, key
        assert I.mt_count({"mtDensity": d}) is None and I.mt_count({"mtSpacing": "Tones per octave", "mtCount": 7}) is None


@pytest.mark.parametrize("count", [2, 7, 31])
def test_a_number_typed_spreads_that_many_tones_by_today_s_rules_and_every_reading_works(count):
    r, s = run(count)
    fs, n = 48000, 32768
    plan = I.periodic_plan("Multitone", fs, n, count=count)
    assert len(plan["bins"]) == count and plan["count"] == count and "density" not in plan
    plan_rules(plan, fs, n)
    # spread on a log scale over today's band, 20 Hz to its top
    want = np.geomspace(20.0, I._top(fs), count)
    assert [k * fs / n for k in plan["bins"]] == pytest.approx(list(want), abs=4 * fs / n)
    assert r["tonesN"] == count and r["mtCount"] == count and r["mtDensity"] is None
    L = r["channels"]["L"]
    assert L["imd"] is not None and L["td"] is not None and len(L["tones"]) == count
    assert r["crosstalk"] is not None and L["snr"] is not None
    rows = {row[0]: row for row in readings_rows("imd", r)}
    assert rows["  tones played"][1].startswith(f"{count}, typed, spread evenly over the octaves")
    figs = {f["id"]: f for f in PP.analogue("imd", r, {})["figures"]}
    assert dict(figs["imd"]["detail"])["Tones"].startswith(f"{count} tones, the number typed")


def test_the_most_that_fits_plays_and_one_more_is_refused_before_it_plays_with_the_words():
    fs, n = 48000, 32768
    most = I.mt_most(fs, n)
    assert most == 3411
    plan_rules(I.periodic_plan("Multitone", fs, n, count=most), fs, n)
    assert I.periodic_plan("Multitone", fs, n, count=most + 1)["bins"][-1] > I._mt_top_bin(fs, n)
    r, _ = run(most)
    assert r["tonesN"] == most and r["channels"]["L"]["imd"] is not None
    played = []
    qa = qa_with()
    orig = qa.record_waveform
    qa.record_waveform = lambda *a, **k: played.append(1) or orig(*a, **k)
    s = ST.defaults()
    s["imd"].update(std="Multitone", fft=n, mtSpacing="Number of tones", mtCount=float(most + 1))
    with pytest.raises(E.MeasureError) as e:
        I.acquire(E.Ctx(qa, s))
    assert str(e.value) == (f"{most + 1} tones don't fit between 20 Hz and 20 kHz at this FFT size and rate: at most {most} "
                            "do, each on a bin of its own 4 bins from the next so that the products fall clear of the "
                            f"tones. Choose a larger FFT size for more, or type {most} or fewer.")
    assert not played
    assert I.mt_most(fs, 2 * n) > most                                 # a longer FFT fits more
    with pytest.raises(E.MeasureError):
        I.rms_ratio(s["imd"], fs)


def test_number_of_tones_is_a_whole_number_and_only_read_with_its_spacing():
    with pytest.raises(ST.SettingsError, match="whole number"):
        ST.validate_patch(ST.defaults(), {"imd": {"std": "Multitone", "mtSpacing": "Number of tones", "mtCount": 7.5}})
    g = ST.defaults()["imd"]
    assert g["mtSpacing"] == "Tones per octave" and g["mtCount"] == 31
    assert I.rms_ratio(dict(g, std="Multitone"), 48000) == I.rms_ratio(dict(g, std="Multitone", mtCount=7.0), 48000)
    assert math.isfinite(I.rms_ratio(dict(g, std="Multitone", mtSpacing="Number of tones", mtCount=7.0), 48000))
