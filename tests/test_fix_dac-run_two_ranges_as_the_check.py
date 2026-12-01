"""[design 7.2 items 2 and 4]: the run's record of the two ranges says a harmonic is limited by the analyzer as the
two-ranges check says it, by one computation. The check judges a harmonic against the difference between ranges as it
prints it: the figure where it stands three times over its noise, its "<" bound (three times its noise) where it does
not, since a figure lost in the noise proves nothing. The record used the raw figure, so where the difference was
under its noise the record could call clear (or not known) a harmonic the check marked limited. Simulated DAC and
analyzer only."""
import math

import pytest

import tests.test_dac_checks as TC
from dac import capture as CP
from dac import meas
from dac import run as R
from dac import thresholds as TH
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17 import _native_dir  # noqa: F401  (temp build folder)


def _diff(dbc, noise_dbc):
    return {"dbc": dbc, "noiseDbc": noise_dbc, "overNoiseDb": dbc - noise_dbc, "phaseDeg": 0.0, "lowDbc": -100.0,
            "upDbc": -100.0, "label": "difference between ranges"}


def test_the_difference_as_the_check_prints_it():
    three = 20.0 * math.log10(3.0)
    assert CP.difference_as_printed(_diff(-110.0, -130.0)) == (-110.0, True)          # seen: its figure
    v, seen = CP.difference_as_printed(_diff(-140.0, -130.0))                         # under its noise: its bound
    assert not seen and v == pytest.approx(-130.0 + three)
    assert CP.difference_as_printed(None) == (None, False)
    assert CP.difference_as_printed(_diff(-math.inf, -math.inf)) == (None, False)


def test_one_answer_for_the_record_and_the_check():
    held = {"dbc": -130.0, "heldNearerTop": True}
    known = {"dbc": -130.0, "heldNearerTop": False}
    # the raw difference (-140 dBc) is 40 dB under the harmonic, its bound (about -120.5) under 9.54 dB
    under = _diff(-140.0, -130.0)
    assert CP.limited_on_two_ranges(-112.0, under, known) is True
    assert CP.limited_on_two_ranges(-112.0, under, None) is True
    # clear of both: not limited only where the loopback figure applies at the level
    assert CP.limited_on_two_ranges(-100.0, under, known) is False
    assert CP.limited_on_two_ranges(-100.0, under, held) is None
    assert CP.limited_on_two_ranges(-100.0, under, None) is None
    # a held figure still counts toward limited: the analyzer's own here is at least it
    assert CP.limited_on_two_ranges(-125.0, None, held) is True
    # at the rule exactly, against the loopback figure, it is clear
    assert CP.limited_on_two_ranges(TH.THREE_TIMES_DB, None, {"dbc": 0.0, "heldNearerTop": False}) is False


@pytest.fixture(scope="module")
def noisy():
    """A harmonic of -121 dBc in noise (30 uV): the difference between ranges is under its noise."""
    sig = TC._sine(-1.0)
    amp = sig.lines[0].amp
    r = 10 ** (-121 / 20)
    a3 = 4.0 * r / (amp * amp * (1.0 - 3.0 * r))
    return TC._two_range_part(SimulatedDac(filter="sharp", a3=a3, noise_v=30e-6), sig, seed=60)


def test_the_record_marks_limited_where_the_check_does_against_a_difference_under_its_noise(noisy):
    res = meas.run("checks.k2_ranges", TC._inp({"t1": noisy}))
    out = R._two_ranges(noisy, None)
    for ch in "LR":
        h = res.reading("k2Harmonic:h3:t1", ch)
        assert h.standing is not None and h.standing.word == "limited by the analyzer", (ch, h)
        rec = out["channels"][ch]["harmonics"]["3"]
        d = rec["difference"]
        assert d["overNoiseDb"] < 20.0 * math.log10(3.0)                    # the record's own difference: under noise
        assert rec["dbc"] - d["dbc"] >= TH.THREE_TIMES_DB                   # its raw figure would clear the harmonic
        assert rec["limitedByAnalyzer"] is True, rec
        assert rec["limitedByAnalyzer"] is CP.limited_on_two_ranges(rec["dbc"], d, rec["loopback"])
