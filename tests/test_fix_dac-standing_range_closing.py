"""Where the range beside a verified harmonic must not be said, and what goes with it [design 7.2, 10.4, 11.2]:

- the known-distortion check's own harmonic holds the harmonic the test signal injects: no range, no sentence of where
  "the DAC's own" lies, and its standing word as before;
- where the two-ranges check marks a harmonic limited by the analyzer for a part and channel, the analyzer's own there
  is shown to differ from the loopback figure a range would be worked from: that harmonic's readings (THD+N's and the
  analyzer's-own check's) carry no range, and their sentence loses its range with it; the word stays;
- the run's record of the two ranges prints, beside the check's verdict, the check's own difference figure;
- a harmonic under its noise standing as "a bound" says no lower end in its sentence either;
- runs side by side still difference two verified harmonics whose ranges differ.
Simulated DAC and analyzer only."""
import importlib
import math

import pytest

import tests.test_dac_aes17 as TA
import tests.test_dac_checks as TC
from app import compare as CM
from app import dacanalyse as DA
from app import dacviews as DV
from dac import meas
from dac import run as R
from dac import standing as S
from dac.capture import Characterisation
from dac.meas import aes17 as A17
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17 import _native_dir  # noqa: F401  (temp build folder)

OM = importlib.import_module("tests.test_fix_dac-standing_one_margin")


def test_the_known_distortion_harmonic_is_given_no_range(request):
    parts, _, _ = request.getfixturevalue("t6_parts")

    def char(dbc):
        rows = {c: {"3": dbc[c]} for c in "LR"}
        return Characterisation(noise_dbv={"6|96000": {"L": -116.0, "R": -116.0}},
                                harmonics={"6|0": rows, "6|3": rows}).to_json()
    first = meas.run("checks.k4_known", TC._inp(parts, analyzer=char({"L": -200.0, "R": -200.0})))
    own = {c: first.reading("k4DacHarmonic", c).value - 12.0 for c in "LR"}      # 12 dB under: verified
    res = meas.run("checks.k4_known", TC._inp(parts, analyzer=char(own)))
    for ch in "LR":
        r = res.reading("k4DacHarmonic", ch)
        assert r.vector_range is None, (ch, r)
        assert "the DAC's own" not in r.standing.text, r.standing.text
        assert r.standing.word == S.standing(r.value, own[ch]).word == "verified"      # as at 0.7.0


t6_parts = TC.t6_parts


@pytest.fixture(scope="module")
def differs():
    """The DAC's third at −100 dBc; the analyzer's own on the first range only, 7 dB under it (it changes with range):
    the two-ranges check marks it limited, while a loopback figure 15 dB under verifies it."""
    sig = TC._sine(-1.0)
    amp = sig.lines[0].amp
    r_own = 10 ** (-100 / 20)
    a3 = 4.0 * r_own / (amp * amp * (1.0 - 3.0 * r_own))
    peak = TC.FULL_V * math.sqrt(2.0) * amp
    return TC._two_range_part(SimulatedDac(filter="sharp", a3=a3, noise_v=1e-6), sig,
                              first=TC._cubic(-107.0, peak, delay=7), seed=30)


def test_a_harmonic_the_two_ranges_check_marks_limited_carries_no_range(differs):
    quiet = OM._char(differs, {"L": -200.0, "R": -200.0})
    base = meas.run("checks.k1_analyzer", TC._inp({"t1": differs}, analyzer=quiet))
    val = {c: base.reading("k1H3:t1", c).value for c in "LR"}
    char = OM._char(differs, {c: val[c] - 15.0 for c in "LR"})
    k1 = meas.run("checks.k1_analyzer", TC._inp({"t1": differs}, analyzer=char))
    thdn = meas.run("aes17.thdn", TC._inp({"t1": differs}, analyzer=char))
    k2 = meas.run("checks.k2_ranges", TC._inp({"t1": differs}, analyzer=char))
    for c in "LR":
        assert k2.reading("k2Harmonic:h3:t1", c).standing.word == "limited by the analyzer"
        assert k1.reading("k1H3:t1", c).vector_range is not None          # before the record is put together
    record = {"twoRanges": {"t1": R._two_ranges(differs, Characterisation.from_json(char))}}
    DA._two_ranges_answers(record, [thdn, k1, k2], {"t1": differs})
    for res, key in ((k1, "k1H3:t1"), (thdn, "h3")):
        for c in "LR":
            r = res.reading(key, c)
            assert r.standing.word == "verified", (key, c, r.standing)       # the word does not change here
            assert r.vector_range is None and "vectorRange" not in r.to_json(), (key, c)
            assert "between" not in r.standing.text and "lies" not in r.standing.text, r.standing.text
            assert "verified by the three-times rule" in r.standing.text
            assert DV.cell(r.to_json()).endswith("(verified)")
    # the analyzer's own check's evidence says what its reading now says
    said = k1.checks[0].figures["standingWords"]
    assert said["k1H3:t1|L"] == "verified" and said["k1H3:t1|R"] == "verified"
    rows = (k1.checks[0].evidence or {}).get("rows") or []
    assert not any("between" in str(x) for row in rows for x in row), rows


def test_the_record_prints_the_check_s_own_difference_beside_its_verdict():
    sig = TC._sine(-1.0)
    r = 10 ** (-121 / 20)                  # a −121 dBc third in 30 uV of noise: the difference under its noise
    a3 = 4.0 * r / (sig.lines[0].amp ** 2 * (1.0 - 3.0 * r))
    part = TC._two_range_part(SimulatedDac(filter="sharp", a3=a3, noise_v=30e-6), sig, seed=60)
    k2 = meas.run("checks.k2_ranges", TC._inp({"t1": part}))
    record = {"twoRanges": {"t1": R._two_ranges(part, None)}}
    own = {c: dict(record["twoRanges"]["t1"]["channels"][c]["harmonics"]["3"]["difference"]) for c in "LR"}
    DA._two_ranges_answers(record, [k2], {"t1": part})
    figs = k2.checks[0].figures["channels"]
    for c in "LR":
        h = record["twoRanges"]["t1"]["channels"][c]["harmonics"]["3"]
        assert h["difference"] == pytest.approx(figs[c]["harmonics"]["3"]["difference"])
        assert h["difference"]["noiseDbc"] != pytest.approx(own[c]["noiseDbc"])   # not the record's own estimate
        assert h["limitedByAnalyzer"] is True


def test_a_bound_under_its_noise_says_no_lower_end():
    # a DSD harmonic under a −130 dBc floor, the analyzer's own −120 dBc, the stream's own line under −150 dBc
    r = A17.under_noise_bound("h3", "Harmonic 3", "L", 10 ** (-130 / 20), -120.0, (), signal_dbc=-150.0,
                              signal_seen=False)
    assert r.standing.word == "bound" and r.interval[0] == -math.inf
    assert "lies between" not in r.standing.text and "is below" in r.standing.text, r.standing.text
    # where the stream's line limits it, both ends are said, as before
    lim = A17.under_noise_bound("h3", "Harmonic 3", "L", 10 ** (-130 / 20), -120.0, (), signal_dbc=-128.0,
                                signal_seen=True)
    assert lim.standing.word == "limited by the test signal" and "lies between" in lim.standing.text


def test_runs_side_by_side_difference_two_verified_harmonics_with_their_own_ranges():
    a = "−100 dBc (verified; between −104 and −97.5 dBc)"
    b = "−101 dBc (verified; between −102 and −98.5 dBc)"
    assert CM._delta([a, b]) == CM._delta(["−100 dBc (verified)", "−101 dBc (verified)"]) == "-1 dB"
    assert CM._delta([a, "−101 dBc (verified)"]) == "-1 dB"                      # a run saved before the range
    # an interval is no verified figure: still not differenced against one
    assert CM._delta([a, "−101 dBc (between −104 and −98 dBc)"]) is None
