"""The capture policy [design 7.1, 7.2, 7.4, 7.6]: the range a part is read on, the difference between ranges and the
reading again, "limited by the analyzer", where a sweep changed range, steadiness, the rate from arrivals, and the
analyzer's own figures with their lookups.

The policy is the program's own [design 7.2, 7.6]; its thresholds are [design 15.2]'s starting values, to be set at
the bench. The expected figures are computed here from vectors, levels and arrivals planted in the test (a
difference of two vectors by the cosine rule, a dBV from a peak), or are the planted figures themselves; [design 2.2]
supplies the shape of the analyzer's low-frequency figures planted on a unit."""
import cmath
import json
import math

import numpy as np
import pytest

from dac import capture as C
from dac import standing as ST
from dac import thresholds as TH
from dac.errors import Refused


# --- Ranges ([design 7.2] items 1, 5, 9) ----------------------------------------------------------------------------------

def test_constants_are_the_thresholds_own():
    assert C.RANGES_DBV is TH.RANGES_DBV
    assert C.limited_by_analyzer is ST.limited_by_analyzer     # re-exported, never a second copy
    assert C.clip_point_dbv(0) == 0 + TH.RANGE_CLIP_ABOVE_NAME_DB
    assert C.clip_point_dbv(42) == 42.5


def test_lowest_range_just_under_and_just_over_each_clip_point():
    eps = 1e-3
    for r in TH.RANGES_DBV:
        clip = r + TH.RANGE_CLIP_ABOVE_NAME_DB
        # a decibel to spare, just: this range
        assert C.lowest_range(clip - TH.RANGE_SPARE_DB - eps) == r
        assert C.lowest_range(clip - TH.RANGE_SPARE_DB) == r                 # exactly a decibel is enough
        # a hair less than a decibel to spare: the range above, or refused over the top one
        up = C.range_up(r)
        if up is None:
            with pytest.raises(Refused) as e:
                C.lowest_range(clip - TH.RANGE_SPARE_DB + eps)
            assert e.value.code == "over_range"
        else:
            assert C.lowest_range(clip - TH.RANGE_SPARE_DB + eps) == up
    assert C.lowest_range(-math.inf) == 0
    assert C.lowest_range(-140.0) == 0
    # a different spare moves the edge with it
    assert C.lowest_range(-2.0, spare_db=3.0) == 6
    with pytest.raises(ValueError):
        C.lowest_range(float("nan"))


def test_lowest_range_from_a_peak_that_includes_content_above_the_band():
    fs, n = 192000, 19200
    t = np.arange(n) / fs
    tone = math.sqrt(2) * 10 ** (-1.0 / 20) * np.sin(2 * np.pi * 997.0 * t)       # -1 dBV in the band
    hf = math.sqrt(2) * 10 ** (-10.0 / 20) * np.sin(2 * np.pi * 61000.0 * t)      # -10 dBV at 61 kHz
    # the tone alone sits 1.5 dB under the 0 dBV range's clip point: that range
    assert C.lowest_range(C.peak_dbv(np.abs(tone).max())) == 0
    # the peak the analyzer reports carries the ultrasonic content too, and it no longer fits
    x = tone + hf
    p = C.peak_dbv(np.abs(x).max())
    assert p > TH.RANGE_CLIP_ABOVE_NAME_DB - TH.RANGE_SPARE_DB
    assert C.lowest_range(p) == 6
    # peak_dbv: the dBV of a sine with that peak
    assert C.peak_dbv(math.sqrt(2)) == pytest.approx(0.0, abs=1e-12)
    assert C.peak_dbv(0.0) == -math.inf


def test_clip_point_from_the_units_characterisation():
    ch = C.Characterisation(clip_dbv={"0": -0.3})       # this unit's 0 dBV range clips lower than the starting value
    assert C.clip_point_dbv(0, ch) == -0.3
    assert C.clip_point_dbv(6, ch) == 6.5               # not measured: the starting value
    assert C.lowest_range(-1.0) == 0
    assert C.lowest_range(-1.0, ch) == 6


def test_a_measured_clip_point_counts_no_higher_than_the_starting_value_in_the_choice_of_range():
    """A tone above a range's name less half a decibel is read one range up however high the range was measured to clip:
    the characterisation's nearest harmonic point sits there. What turns a capture into volts keeps the measured point."""
    near = {"L": {"2": -120.0}}                                                  # (a point there, as the procedure reads one)
    ch = C.Characterisation(clip_dbv={"0": 0.578, "6": 6.566, "12": 12.76}, harmonics={"0|0.5": near, "6|0.5": near, "12|0.5": near})
    for r in (0, 6, 12):
        assert C.lowest_range(r - 0.5, ch) == r == C.lowest_range(r - 0.5)
        assert C.lowest_range(r - 0.499, ch) == r + 6 == C.lowest_range(r - 0.499)
        assert C.clip_point_dbv(r, ch) == ch.clip_dbv[str(r)]                    # the figure itself is as measured
    assert C.lowest_range(5.52, ch) == 12                                        # a 2 V DAC's -0.5 dBFS tone
    # measured under the starting value: as it was, earlier by as much
    low = C.Characterisation(clip_dbv={"6": 6.37}, harmonics={"6|0.5": near})
    assert C.lowest_range(5.37, low) == 6 and C.lowest_range(5.38, low) == 12


def test_a_range_with_no_harmonic_so_near_its_top_keeps_its_measured_clip_point_in_the_choice():
    """Read one range up, a tone there would only have more noise: +12 dBV in an unbalanced record, whose nearest point is 2 dB
    under, and every range from +18 dBV up, whatever clip point a record held for it. A point left empty is none."""
    ch = C.Characterisation(clip_dbv={str(r): r + 0.76 for r in C.RANGES_DBV},
                            harmonics={"0|0.5": {"L": {"2": -120.0}}, "12|2": {"L": {"2": -120.0}}, "18|0.5": {"L": {}, "R": {}}})
    assert C.lowest_range(-0.3, ch) == 6 and C.held_dbv(0, ch) == -0.5
    for r in C.RANGES_DBV[1:]:
        assert C.lowest_range(r - 0.25, ch) == r and C.held_dbv(r, ch) == pytest.approx(r - 0.24)
    for r in C.RANGES_DBV:                                                       # one bound for both
        assert C.lowest_range(C.held_dbv(r, ch) - 1e-9, ch) == r and C.held_dbv(r) == r - 0.5


def test_the_highest_range_holds_what_its_measured_clip_point_holds():
    """Nothing is above the highest range to choose instead: a peak it holds by its measured clip point is not refused."""
    ch = C.Characterisation(clip_dbv={"36": 36.76, "42": 42.76})
    assert C.lowest_range(41.76, ch) == 42 and C.lowest_range(41.6, ch) == 42
    assert C.lowest_range(35.76, ch) == 36 and C.lowest_range(35.77, ch) == 42    # (no harmonic is measured up there)
    for p, c in ((41.77, ch), (41.51, None)):
        with pytest.raises(Refused) as e:
            C.lowest_range(p, c)
        assert e.value.code == "over_range"
    with pytest.raises(Refused):                                                 # a low one refuses earlier, as before
        C.lowest_range(41.4, C.Characterisation(clip_dbv={"42": 42.3}))


def test_range_up_and_attenuator():
    assert C.range_up(42) is None
    assert C.range_up(0) == 6 and C.range_up(18) == 24
    assert [C.is_attenuator(r) for r in TH.RANGES_DBV] == [False] * 4 + [True] * 4
    for bad in (7, -6, 48, "6", True, 6.5):
        with pytest.raises(ValueError):
            C.range_up(bad)
    s = C.second_range(18)
    assert s["up"] == 24 and s["weaker"] and "attenuator" in s["words"]
    assert C.second_range(12) == {"up": 18, "weaker": False, "upCharacterised": None, "words": "",
                                  "limit": C.TWO_RANGES_LIMIT_WORDS}
    assert C.second_range(30)["weaker"] is False        # both attenuator ranges: noise no worse than the first
    assert C.second_range(42)["up"] is None


def test_harmonics_never_from_a_range_the_tone_sits_far_under():
    assert C.under_range_db(-8.0, 0) == 8.0
    assert C.harmonics_allowed(6 - 20.0, 6)
    assert not C.harmonics_allowed(6 - 20.01, 6)
    assert C.harmonics_allowed(-60.0, 0)                 # no lower range exists


def test_sweep_range_marks_every_6_db():
    levels = [20.0 - 0.5 * i for i in range(101)]        # +20 dBV down to -30 dBV
    ranges = [C.lowest_range(v) for v in levels]
    marks = C.sweep_range_marks(levels, ranges)
    assert [(m["fromRange"], m["toRange"]) for m in marks] == [(24, 18), (18, 12), (12, 6), (6, 0)]
    between = [m["betweenDb"] for m in marks]
    assert np.allclose(np.diff(between), -6.0, atol=1e-9)
    assert [m["attenuator"] for m in marks] == [True, False, False, False]
    for m in marks:
        assert levels[m["index"] - 1] > m["toRange"] + TH.RANGE_CLIP_ABOVE_NAME_DB - TH.RANGE_SPARE_DB
        assert m["levelDb"] <= m["toRange"] + TH.RANGE_CLIP_ABOVE_NAME_DB - TH.RANGE_SPARE_DB
    assert marks[0]["words"] == "Range +24 dBV to +18 dBV"
    assert C.sweep_range_marks([0.0, -1.0], [0, 0]) == []
    with pytest.raises(ValueError):
        C.sweep_range_marks([0.0], [0, 6])


# --- Two ranges, the reading again, limited by the analyzer ([design 7.2] items 2 to 4) -----------------------------------

def test_range_difference_of_two_vectors_1_db_and_30_degrees_apart():
    fund = 1.0
    low = 1e-6 * cmath.exp(1j * math.radians(40.0))                         # -120 dBc
    up = 1e-6 * 10 ** (1 / 20) * cmath.exp(1j * math.radians(70.0))        # 1 dB larger, 30 degrees on
    g = 10 ** (1 / 20)
    expected = 20 * math.log10(1e-6 * math.sqrt(1 + g * g - 2 * g * math.cos(math.radians(30.0))))
    assert expected == pytest.approx(-125.01, abs=0.01)    # |d| is 0.5617 of either: -5.01 dB (the cosine rule)
    d = C.range_difference(low, up, 2e-8, 3e-8, fund, fund, 3)
    assert d["dbc"] == pytest.approx(expected, abs=1e-9)
    assert d["noiseDbc"] == pytest.approx(20 * math.log10(math.hypot(2e-8, 3e-8)), abs=1e-9)
    assert d["overNoiseDb"] == pytest.approx(d["dbc"] - d["noiseDbc"], abs=1e-12)
    assert d["lowDbc"] == pytest.approx(-120.0, abs=1e-9) and d["upDbc"] == pytest.approx(-119.0, abs=1e-9)
    assert d["phaseDeg"] == pytest.approx(math.degrees(cmath.phase(up - low)), abs=1e-9)
    assert d["label"] == "difference between ranges"
    assert "share" not in json.dumps(d)
    # the same harmonic on both ranges: no difference at all
    same = C.range_difference(low, low, 1e-8, 1e-8, fund, fund, 3)
    assert same["dbc"] == -math.inf and same["phaseDeg"] is None and same["overNoiseDb"] is None
    with pytest.raises(ValueError):
        C.range_difference(low, up, 1e-8, 1e-8, 0.0, 0.0, 3)
    with pytest.raises(ValueError):
        C.range_difference(low, up, 1e-8, 1e-8, fund, fund, 1)             # the fundamental is no harmonic


def test_moved_at_the_level_edge():
    a = {"level_db": -20.0}
    assert not C.moved(a, {"level_db": -20.0 + TH.REREAD_LEVEL_TOL_DB - 1e-3})["moved"]
    assert not C.moved(a, {"level_db": -20.0 - TH.REREAD_LEVEL_TOL_DB + 1e-3})["moved"]
    m = C.moved(a, {"level_db": -20.0 + TH.REREAD_LEVEL_TOL_DB + 1e-3})
    assert m["moved"] and "moved between captures" in m["words"]
    assert C.moved(a, {"level_db": -20.0 - 0.061})["moved"]
    assert "-" not in C.moved(a, {"level_db": -20.2})["words"]           # the minus sign, never a hyphen


def test_moved_by_a_harmonic_as_vectors():
    n = 1e-8
    limit = 3 * n                                           # [design 15.2]: three times the noise in its bin
    h = 1e-6 + 0j
    first = {"level_db": 0.0, "fundamental": 1.0, "harmonics": {3: h}, "noise_v": {3: n}}
    # the same magnitude, turned: a change as a vector just under, then just over, three times the noise
    for change, want in ((0.99 * limit, False), (1.01 * limit, True)):
        ang = 2 * math.asin(change / (2 * abs(h)))
        again = {"level_db": 0.0, "fundamental": 1.0, "harmonics": {3: h * cmath.exp(1j * ang)}, "noise_v": {3: n}}
        m = C.moved(first, again)
        assert m["harmonics"]["3"]["changeV"] == pytest.approx(change, rel=1e-9)
        assert m["moved"] is want
    with pytest.raises(ValueError):
        C.moved(first, {"level_db": 0.0, "fundamental": 1.0, "harmonics": {3: h}})   # no noise for the harmonic


def test_limited_by_analyzer_at_the_three_times_edge():
    # the margin that verifies a harmonic [AES17 5.2.11], judged on the margin itself: at it exactly, not limited
    edge = TH.THREE_TIMES_DB
    assert not C.limited_by_analyzer(edge, 0.0, -5.0)
    assert C.limited_by_analyzer(edge - 1e-9, 0.0, -5.0)
    assert C.limited_by_analyzer(edge - 0.01, -5.0, 0.0)                     # the larger of the two counts
    assert not C.limited_by_analyzer(edge - 0.01, None, -10.0)
    assert C.limited_by_analyzer(edge - 0.01, None, 0.0)
    assert C.limited_by_analyzer(-200.0, None, None) is False


# --- Waiting [design 7.4] -------------------------------------------------------------------------------------------------

def test_steady_three_blocks_and_a_step():
    th = 5e-9
    assert C.steady([-20.0, -20.004, -19.995], [0.0, 1e-9, -2e-9], th)
    assert not C.steady([-20.0, -20.004], [0.0, 1e-9], th)                  # too few blocks
    assert not C.steady([-20.0, -20.0, -20.02], [0.0, 0.0, 0.0], th)         # a level step
    assert not C.steady([-20.0, -20.0, -20.0], [0.0, 0.0, 6e-9], th)         # a timing step
    levels = [-25.0, -21.0, -20.03, -20.0, -20.002, -20.004, -20.001]
    assert not C.steady(levels[:4], [0.0] * 4, th)
    assert C.steady(levels, [0.0] * 7, th)
    assert C.steady_from(levels, [0.0] * 7, th) == 3
    assert C.steady_from([-20.0, -21.0, -20.0, -21.0], [0.0] * 4, th) is None    # never settles: flagged
    assert C.warm_up_s() == 300.0 and C.warm_up_s(600) == 600.0


# --- The rate from arrivals [design 7.1] ----------------------------------------------------------------------------------

def test_rate_from_arrivals_rests_on_the_earliest():
    rng = np.random.default_rng(20261123)
    true_rate = 192000 * (1 + 12.3e-6)
    block, n = 4096, 1200
    frames = block * np.arange(1, n + 1)
    late = 0.0007 + rng.exponential(0.002, n)                                 # every block somewhat late
    late[n // 2:] += rng.uniform(0.0, 0.02, n - n // 2) * (rng.random(n - n // 2) < 0.3)   # a busy second half
    arrivals = 3.25 + frames / true_rate + late
    got = C.rate_from_arrivals(arrivals, frames, nominal_hz=192000)
    assert abs(got["rateHz"] / true_rate - 1) < 1e-6
    assert got["ppm"] == pytest.approx(12.3, abs=1.0)
    assert got["lateMaxS"] >= got["lateMeanS"] >= 0.0
    # a plain fit through all arrivals is pulled by the late blocks
    slope = np.polyfit(frames, arrivals, 1)[0]
    assert abs((1 / slope) / true_rate - 1) > 10e-6                       # off by far more than 1 ppm
    # no lateness at all: exact
    exact = C.rate_from_arrivals(frames / true_rate, frames)
    assert exact["rateHz"] == pytest.approx(true_rate, rel=1e-12)
    assert exact["offsetS"] == pytest.approx(0.0, abs=1e-9)
    with pytest.raises(ValueError):
        C.rate_from_arrivals([0.0], [4096])
    with pytest.raises(ValueError):
        C.rate_from_arrivals([0.0, 0.1, 0.2], [4096, 4096, 8192])


# --- The analyzer's own figures [design 7.6] ------------------------------------------------------------------------------

def _readings():
    return {
        "made": "2026-11-23T10:00:00Z",
        "noise": [{"range": 0, "rate": 192000, "L": -116.0, "R": -116.3},
                  {"range": 0, "rate": 192000, "L": -116.4, "R": -116.1},       # read again: the larger kept
                  {"range": 24, "rate": 192000, "L": -82.2, "R": -81.7}],
        "harmonics": [{"range": 0, "toneDbv": -2.0, "channel": "L", "dbc": {"3": -118.0, "2": -125.0}},
                      {"range": 0, "toneDbv": -8.0, "channel": "L", "dbc": {"3": -122.0}},
                      {"range": 0, "underDb": 14, "channel": "L", "dbc": {"3": -130.0}},
                      {"range": 0, "toneDbv": -2.0, "channel": "R", "dbc": {"3": -114.0}},
                      {"range": 6, "toneDbv": 4.0, "channel": "L", "dbc": {"3": -120.0}}],
        "lowFreq": [{"range": 0, "freqHz": 50, "toneDbv": -2.0, "L": -114.0, "R": -113.0}],
        "imdBaseline": [{"range": 0, "toneDbv": -2.0, "L": {"41": -125.0, "82": -115.0}, "R": {"41": -123.0}}],
        "waits": [{"rate": 48000, "rightFromS": 46.5}, {"rate": 192000, "rightFromS": 19.0},
                  {"rate": 192000, "rightFromS": 15.5}],
        "rangeSteps": [{"from": 0, "to": 6, "fromDbv": -3.000, "toDbv": -3.040},
                       {"from": 6, "to": 0, "fromDbv": -3.060, "toDbv": -3.000},
                       {"from": 6, "to": 12, "fromDbv": -3.050, "toDbv": -3.020}],
        "closeIn": [[[10.0, 1e-12], [100.0, 1e-13]], [[10.0, 2e-12], [100.0, 5e-14], [1000.0, 1e-14]]],
        "clip": [{"range": 0, "L": 0.42, "R": 0.47}],
        "polarityKnown": True,
        "channelDiff": {"levelDb": 0.003, "phaseDeg": {"1000": 0.02}},
    }


def test_characterisation_from_readings_and_lookups():
    ch = C.characterisation_from(_readings())
    assert ch.made == "2026-11-23T10:00:00Z" and ch.polarity_known
    assert ch.own_noise(0, 192000, "L") == -116.0 and ch.own_noise(0, 192000, "R") == -116.1
    assert ch.own_noise(24, 192000, "R") == -81.7
    assert ch.own_noise(0, 48000, "L") is None                                # not measured at that rate
    with pytest.raises(ValueError):
        ch.own_noise(0, 192000, "X")
    # harmonics by distance under the range, interpolated between the distances measured
    assert ch.loopback_harmonic(0, 2, 3, "L") == -118.0
    assert ch.loopback_harmonic(0, 5, 3, "L") == pytest.approx(-120.0, abs=1e-12)    # midway between 2 and 8 dB
    assert ch.loopback_harmonic(0, 11, 3, "L") == pytest.approx(-126.0, abs=1e-12)   # midway between 8 and 14 dB
    assert ch.loopback_harmonic(0, 20, 3, "L") is None                        # beyond what was measured
    assert ch.loopback_harmonic(0, 1, 3, "L") == -118.0                      # nearer the top: 2 dB's figure held
    assert ch.loopback_harmonic(0, 2, 2, "L") == -125.0
    assert ch.loopback_harmonic(0, 5, 2, "L") is None                         # the 2nd only at one distance
    assert ch.loopback_harmonic(0, 2, 3, "R") == -114.0
    assert ch.loopback_harmonic(6, 2, 3, "L") == -120.0
    assert ch.loopback_harmonic(24, 2, 3, "L") is None                        # attenuator range: not characterised
    # range steps: adjacent read either way round, the mean kept; chained and reversed
    assert ch.range_step(0, 6) == pytest.approx(-0.05, abs=1e-12)
    assert ch.range_step(6, 0) == pytest.approx(0.05, abs=1e-12)
    assert ch.range_step(0, 12) == pytest.approx(-0.05 + 0.03, abs=1e-12)
    assert ch.range_step(12, 0) == pytest.approx(0.02, abs=1e-12)
    assert ch.range_step(6, 6) == 0.0
    assert ch.range_step(12, 18) is None
    # waits: the longest kept; the clip point: the lower input
    assert ch.wait(192000) == 19.0 and C.rate_change_wait_s(48000, ch) == 46.5
    assert C.rate_change_wait_s(96000, ch) is None and C.rate_change_wait_s(48000) is None
    assert C.clip_point_dbv(0, ch) == 0.42
    assert ch.low_freq["0|2|50"] == {"L": -114.0, "R": -113.0}
    assert ch.imd_baseline["0|2"]["L"] == {"41": -125.0, "82": -115.0}
    # the close-in bound: the lower of the two skirts at each offset
    assert ch.close_in_s_rthz == [(10.0, 1e-12), (100.0, 5e-14), (1000.0, 1e-14)]
    assert ch.close_in(100.0) == pytest.approx(5e-14, rel=1e-12)
    assert ch.close_in(math.sqrt(10.0 * 100.0)) == pytest.approx(math.sqrt(1e-12 * 5e-14), rel=1e-9)
    assert ch.close_in(5.0) is None


def test_characterisation_round_trip():
    ch = C.characterisation_from(_readings())
    d = json.loads(json.dumps(ch.to_json()))
    assert set(d) == {"noiseDbv", "harmonics", "lowFreq", "imdBaseline", "waitsS", "rangeStepsDb", "closeInSRtHz",
                      "polarityKnown", "channelDiff", "made", "clipDbv", "harmonicsGenerator", "loopbackTolDb"}
    back = C.Characterisation.from_json(d)
    assert back == ch
    assert back.loopback_harmonic(0, 5, 3, "L") == ch.loopback_harmonic(0, 5, 3, "L")
    assert back.to_json() == ch.to_json()
    empty = C.Characterisation.from_json({})
    assert empty == C.Characterisation()
    assert empty.own_noise(0, 192000, "L") is None and empty.range_step(0, 6) is None
    assert empty.loopback_harmonic(0, 8, 3, "L") is None and empty.close_in(100.0) is None


def test_characterisation_refuses_malformed_readings():
    for bad in ({"noise": [{"range": 5, "rate": 48000, "L": -100.0}]},
                {"harmonics": [{"range": 0, "toneDbv": -2.0, "channel": "M", "dbc": {"3": -120.0}}]},
                {"harmonics": [{"range": 0, "toneDbv": -2.0, "channel": "L", "dbc": {"1": -120.0}}]},
                {"rangeSteps": [{"from": 0, "to": 12, "fromDbv": -3.0, "toDbv": -3.0}]},
                {"noise": [{"range": 0, "rate": 48000, "L": float("nan")}]},
                {"closeIn": [[[0.0, 1e-12]]]},
                {"channelDiff": {"x": object()}}):
        with pytest.raises(ValueError):
            C.characterisation_from(bad)


# --- Low-frequency figures, the loopback tolerance, held figures, vectors and steadiness ----------------------------------

def _low_freq_unit():
    """[design 2.2]'s low-frequency figures planted on one unit: the second harmonic -128 dBc at 1 kHz and 200 Hz, -108
    at 20 Hz, the tone 2 dB under the 0 dBV range."""
    return C.characterisation_from({
        "harmonics": [{"range": 0, "underDb": 2, "channel": "L", "dbc": {"2": -128.0, "3": -118.0}}],
        "lowFreq": [{"range": 0, "freqHz": 20, "underDb": 2, "L": -108.0},
                    {"range": 0, "freqHz": 200, "underDb": 2, "L": -128.0}]})


def test_loopback_below_200_hz_uses_the_low_frequency_figure():
    ch = _low_freq_unit()
    assert ch.loopback_harmonic(0, 2, 2, "L") == -128.0                      # no frequency: the 1 kHz grid
    assert ch.loopback_harmonic(0, 2, 2, "L", freq_hz=1000.0) == -128.0
    assert ch.loopback_harmonic(0, 2, 2, "L", freq_hz=20.0) == pytest.approx(-108.0, abs=1e-9)
    # log frequency: midway between 20 and 200 Hz in log terms is 63.2 Hz, midway in dBc
    assert ch.loopback_harmonic(0, 2, 2, "L", freq_hz=math.sqrt(20.0 * 200.0)) == pytest.approx(-118.0, abs=1e-9)
    assert ch.loopback_harmonic(0, 2, 3, "L", freq_hz=20.0) == -118.0       # only the second has a low-frequency figure
    # the planted fault: a -100 dBc second harmonic at 20 Hz is only 8 dB over the analyzer's own
    lb = ch.loopback_harmonic(0, 2, 2, "L", freq_hz=20.0)
    assert C.limited_by_analyzer(-100.0, None, lb)
    assert not C.limited_by_analyzer(-100.0, None, ch.loopback_harmonic(0, 2, 2, "L", freq_hz=1000.0))
    full = ch.loopback(0, 2, 2, "L", freq_hz=20.0)
    assert full["source"] == "lowFreq" and full["heldFromDb"] is None


def test_low_frequency_and_modulation_baseline_keep_each_level():
    ch = C.characterisation_from({
        "lowFreq": [{"range": 0, "freqHz": 50, "underDb": 12.0, "L": -123.0},
                    {"range": 0, "freqHz": 50, "underDb": 2.0, "L": -114.0}],
        "imdBaseline": [{"range": 0, "underDb": 12.0, "L": {"82": -130.0}},
                        {"range": 0, "underDb": 2.0, "L": {"82": -115.0}}]})
    assert ch.low_freq == {"0|12|50": {"L": -123.0}, "0|2|50": {"L": -114.0}}
    assert ch.imd_baseline == {"0|12": {"L": {"82": -130.0}}, "0|2": {"L": {"82": -115.0}}}
    assert ch.low_freq_h2(0, 7.0, 50.0, "L")["dbc"] == pytest.approx(-118.5, abs=1e-9)
    assert ch.imd_baseline_dbc(0, 12.0, 82, "L")["dbc"] == -130.0
    assert ch.imd_baseline_dbc(0, 7.0, 82, "L")["dbc"] == pytest.approx(-122.5, abs=1e-9)
    assert ch.imd_baseline_dbc(0, 7.0, 41, "L") is None
    back = C.Characterisation.from_json(json.loads(json.dumps(ch.to_json())))
    assert back == ch


def test_loopback_tolerance_starting_value_and_the_units_own():
    ch = _low_freq_unit()
    assert ch.loopback_tolerance_db(0) == TH.LOOPBACK_TOL_DB
    lb = ch.loopback(0, 2, 3, "L")
    assert lb["tolDb"] == TH.LOOPBACK_TOL_DB and lb["tolFrom"] == "starting value"
    own = C.characterisation_from({
        "harmonics": [{"range": 12, "underDb": 4, "channel": "L", "dbc": {"3": -120.0}}],
        # bench session B1 [design 15.2]: the three pairs' differences, spread 1.9 dB; another reading on +18 dBV
        # given as a tolerance
        "loopbackTol": [{"range": 12, "pairsDbc": [-121.0, -120.2, -122.1]}, {"range": 18, "tolDb": 0.4}]})
    assert own.loopback_tolerance_db(12) == pytest.approx(1.9, abs=1e-9)
    assert own.loopback_tolerance_db(18) == 0.4
    assert own.loopback_tolerance_db(0) == TH.LOOPBACK_TOL_DB
    lb = own.loopback(12, 4, 3, "L")
    assert lb["tolDb"] == pytest.approx(1.9, abs=1e-9) and lb["tolFrom"] == "unit"
    assert C.Characterisation.from_json(json.loads(json.dumps(own.to_json()))) == own
    with pytest.raises(ValueError):
        C.characterisation_from({"loopbackTol": [{"range": 12, "pairsDbc": [-120.0]}]})


def test_loopback_held_from_the_top_of_the_grid():
    ch = C.characterisation_from(_readings())
    # 1 dB under: lowest_range allows a tone this near the name; the grid starts at 2 dB, so its figure is held
    lb = ch.loopback(0, 1.0, 3, "L")
    assert lb["dbc"] == -118.0 and lb["heldFromDb"] == 2.0 and "Held" in lb["words"]
    assert ch.loopback_harmonic(0, 1.0, 3, "L") == -118.0
    assert ch.loopback_harmonic(0, 0.5, 3, "L") == -118.0
    assert ch.loopback(0, 5, 3, "L")["heldFromDb"] is None
    assert ch.loopback_harmonic(0, 20, 3, "L") is None              # further under: never held ([design 2.2]: it rises)


def test_range_difference_refers_each_capture_to_its_own_fundamental():
    h = 3
    f_low = 0.5 * cmath.exp(1j * math.radians(10.0))
    gain = 10 ** (0.05 / 20)                                                # the range step: 0.05 dB
    turn = math.radians(50.0)                                               # the second capture starts later
    f_up = f_low * gain * cmath.exp(1j * turn)
    dac = 0.5e-6 * cmath.exp(1j * math.radians(70.0))                       # -120 dBc, referred to the fundamental
    low = dac * (f_low / abs(f_low)) ** h
    up = dac * gain * (f_up / abs(f_up)) ** h
    d = C.range_difference(low, up, 1e-8, 1e-8, f_low, f_up, h)
    assert d["dbc"] < -250.0                                                # the same harmonic: no difference
    assert d["lowDbc"] == pytest.approx(-120.0, abs=1e-9) and d["upDbc"] == pytest.approx(-120.0, abs=1e-9)
    assert d["noiseDbc"] == pytest.approx(20 * math.log10(math.hypot(1e-8 / 0.5, 1e-8 / (0.5 * gain))), abs=1e-9)
    # raw phases (no referring) would have read about -114 dBc
    raw = abs(up / abs(f_up) - low / abs(f_low))
    assert 20 * math.log10(raw) > -116.0
    with pytest.raises(ValueError):
        C.range_difference(low, up, 1e-8, 1e-8, 0.0, f_up, h)


def test_moved_refers_each_reading_to_its_own_fundamental():
    n = 1e-8
    f1, f2 = 1.0 + 0j, cmath.exp(1j * math.radians(50.0))                    # the reading again starts later
    dac = 1e-6 * cmath.exp(1j * 0.3)
    first = {"level_db": 0.0, "fundamental": f1, "harmonics": {3: dac * f1 ** 3}, "noise_v": {3: n}}
    again = {"level_db": 0.0, "fundamental": f2, "harmonics": {3: dac * f2 ** 3}, "noise_v": {3: n}}
    m = C.moved(first, again)
    assert not m["moved"] and m["harmonics"]["3"]["changeV"] < 1e-20
    with pytest.raises(ValueError):
        C.moved({"level_db": 0.0, "harmonics": {3: dac}, "noise_v": {3: n}}, again)     # no fundamental


def test_moved_three_times_the_noise_in_its_bin_literally():
    # [design 15.2]: "for a harmonic, three times the noise in its bin, as vectors": with 1e-8 V in the bin the limit
    # is 3e-8 V
    n = 1e-8
    first = {"level_db": 0.0, "fundamental": 1.0, "harmonics": {3: 1e-6 + 0j}, "noise_v": {3: n}}
    for change, want in ((2.9e-8, False), (3.0e-8, False), (3.1e-8, True)):
        again = {"level_db": 0.0, "fundamental": 1.0, "harmonics": {3: 1e-6 + change}, "noise_v": {3: n}}
        m = C.moved(first, again)
        assert m["harmonics"]["3"]["limitV"] == pytest.approx(3e-8, rel=1e-12)
        assert m["moved"] is want
    # the exact level edge: 0.06 dB is within, from any starting level
    for base in (-20.0, 0.0, -3.3):
        assert not C.moved({"level_db": base}, {"level_db": base + TH.REREAD_LEVEL_TOL_DB})["moved"]
        assert C.moved({"level_db": base}, {"level_db": base + TH.REREAD_LEVEL_TOL_DB + 1e-6})["moved"]


def test_steady_timing_per_block_and_exact_edges():
    th = 5e-9
    assert C.steady([-20.0, -20.0, -20.0], [3e-9, -3e-9, 3e-9], th)          # each block within 5 ns of the fit
    assert C.steady([-20.0, -20.0, -20.0], [th, -th, 0.0], th)                # exactly at the threshold
    assert not C.steady([-20.0, -20.0, -20.0], [0.0, 0.0, 5.01e-9], th)
    assert C.steady([-20.0, -20.0, -20.01], [0.0] * 3, th)                    # exactly 0.01 dB, any level
    assert C.steady([0.0, 0.0, 0.01], [0.0] * 3, th)
    assert not C.steady([-20.0, -20.0, -20.0101], [0.0] * 3, th)


def test_rate_from_arrivals_says_how_well_it_knows():
    rng = np.random.default_rng(5)
    rate = 192000.0
    frames = 4096 * np.arange(1, 21)                                         # 20 blocks: under half a second
    t = frames / rate + rng.exponential(0.003, 20)
    got = C.rate_from_arrivals(t, frames, nominal_hz=rate)
    assert got["uncertaintyPpm"] > 1.0                                       # cannot confirm to 1 ppm
    exact = C.rate_from_arrivals(frames / rate, frames)
    assert exact["uncertaintyPpm"] == pytest.approx(0.0, abs=1e-6)
    assert C.rate_from_arrivals([0.0, 0.1], [4096, 8192])["uncertaintyPpm"] == math.inf
    # the stated uncertainty covers the error in most runs, short and long
    for n in (60, 200):
        frames = 4096 * np.arange(1, n + 1)
        covered = 0
        for _ in range(100):
            t = frames / rate + rng.exponential(0.003, n)
            g = C.rate_from_arrivals(t, frames, nominal_hz=rate)
            covered += abs(g["ppm"]) <= g["uncertaintyPpm"]
        assert covered >= 90


def test_second_range_prints_its_limit_and_the_range_up_on_the_attenuator():
    s = C.second_range(12)
    assert s["limit"].startswith("Not seen by the two readings") and "source's resistance" in s["limit"]
    assert s["up"] == 18 and not s["weaker"] and s["words"] == ""
    up30 = C.second_range(24)
    assert up30["up"] == 30 and not up30["weaker"] and "not characterised" in up30["words"]
    ch = C.characterisation_from({"harmonics": [{"range": 30, "underDb": 8, "channel": "L", "dbc": {"3": -110.0}}]})
    assert C.second_range(24, ch)["words"] == "" and C.second_range(24, ch)["upCharacterised"] is True
    assert C.second_range(42)["limit"] == ""


def test_harmonics_keep_the_generators_output_range():
    ch = C.characterisation_from({"harmonics": [
        {"range": 0, "underDb": 8, "channel": "L", "dbc": {"3": -122.0}, "outputRangeDbv": 8, "genUnderDb": 12.0}]})
    assert ch.harmonics_generator == {"0|8": {"L": [{"outputRangeDbv": 8.0, "genUnderDb": 12.0}]}}
    assert C.Characterisation.from_json(json.loads(json.dumps(ch.to_json()))) == ch
