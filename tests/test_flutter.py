"""Wow and flutter (app/flutter.py): the speed's wandering read from a steady test tone (Metzler, AMH pp.46-50, 111):
weighted and unweighted, as a two-sigma peak and an RMS, the speed error, and the spectrum's lines."""
import math

import numpy as np
import pytest

from app import engine as E
from app import flutter as F
from app import settings as ST

FS = 48000


def fm(seconds, carrier=3150.0, depth_pct=0.1, rate=4.0, offset_pct=0.0):
    t = np.arange(int(seconds * FS)) / FS
    fc = carrier * (1 + offset_pct / 100)
    beta = fc * depth_pct / 100 / rate if depth_pct else 0.0
    return 0.3 * np.sin(2 * np.pi * fc * t + beta * np.sin(2 * np.pi * rate * t))


def raw(x, carrier=3150.0):
    return E.Raw("wf", FS, {"L": x.astype(np.float32), "R": x.astype(np.float32)}, {"carrier": carrier, "input_range": 0, "overloaded": False})


def test_the_weighting_peaks_at_4_hz():
    assert F.weighting_db([4.0])[0] == 0.0 and F.weighting_db([100.0])[0] < -15 and F.weighting_db([0.2])[0] < -25


def test_a_known_flutter_reads_back():
    s = ST.defaults()
    r = F.analyse(raw(fm(10, depth_pct=0.1, rate=4.0)), s)
    L = r["channels"]["L"]
    # 0.1 % peak at 4 Hz, where the weighting is 0 dB: the two-sigma peak of a sine is sin(0.95 * pi/2) of it, the RMS 1/sqrt 2
    assert L["weightedPeak"] == pytest.approx(0.1 * math.sin(0.95 * math.pi / 2), rel=0.03)
    assert L["weightedRms"] == pytest.approx(0.1 / math.sqrt(2), rel=0.03)
    assert L["unweightedPeak"] == pytest.approx(L["weightedPeak"], rel=0.03)
    assert abs(L["speedErrorPct"]) < 0.01 and L["lines"][0]["hz"] == pytest.approx(4.0, abs=0.2)
    assert L["lines"][0]["pct"] == pytest.approx(0.1, rel=0.1) and r["summary"].startswith("W&F ")
    hi = F.analyse(raw(fm(10, depth_pct=0.1, rate=20.0)), s)["channels"]["L"]      # 20 Hz: the weighting takes 5.9 dB off
    assert hi["weightedRms"] == pytest.approx(0.1 / math.sqrt(2) * 10 ** (-5.9 / 20), rel=0.05)
    assert hi["flutterRms"] > hi["wowRms"] * 10


def test_speed_error_and_a_clean_tone():
    r = F.analyse(raw(fm(8, depth_pct=0.0, offset_pct=-1.42)), ST.defaults())
    L = r["channels"]["L"]
    assert L["speedErrorPct"] == pytest.approx(-1.42, abs=0.005) and L["weightedPeak"] < 0.002
    assert any("far off" in c["text"] for c in r["checks"]) is False                      # 1.4 %: off, but not far
    none = F.analyse(raw(np.random.default_rng(1).normal(0, 1e-4, 4 * FS)), ST.defaults())
    assert none["channels"]["L"] is None and none["summary"] == "No test tone found"


def test_the_measurement_is_registered_listens_by_default_and_plays_when_asked():
    s = ST.defaults()
    assert "wf" in ST.MEASUREMENTS and E.needs_tone("wf", s) is False
    s2 = ST.validate_patch(s, {"wf": {"source": "The analyzer", "depth": 0.1}})
    assert E.needs_tone("wf", s2) and E.peak_level("wf", s2) == -10.0
    loop = F.test_tone(FS, 3150.0, -10.0, 4.0, 0.1)
    assert len(loop) == 2 * FS and abs(loop[0]) < 1e-9 and abs(loop[-1] + loop[1]) < 1e-9     # whole cycles: round again without a break


def test_a_slow_wow_leaves_no_flutter_and_its_line_is_named_where_it_is():
    # read straight, the record's ends met in a step and the band filters rang on it: a pure 1 Hz wow showed flutter of
    # 5 % of itself; filtered mirrored, with the ends not counted, it is under 1 %
    for rate, depth in ((1.0, 0.3), (0.556, 0.1)):
        L = F.analyse(raw(fm(10, depth_pct=depth, rate=rate)[int(0.37 * FS):]), ST.defaults())["channels"]["L"]
        assert L["flutterRms"] < 0.01 * depth and L["lines"][0]["hz"] == pytest.approx(rate, abs=0.01) and len(L["lines"]) == 1
        assert L["seconds"] < 10 - 0.37 - 1.5                                          # 0.8 s at each end not counted


def test_a_steady_tone_keeps_its_small_figures_and_names_no_line():
    L = F.analyse(raw(fm(8, depth_pct=0.0)), ST.defaults())["channels"]["L"]
    assert 0 < L["weightedPeak"] < 1e-3 and L["lines"] == []                            # not rounded to 0, no noise named as a line
    assert F.pct_text(0.1) == "0.100" and F.pct_text(0.00123) == "0.0012" and F.pct_text(4.5e-7) == "4.5e-07" and F.pct_text(None) == "—"
