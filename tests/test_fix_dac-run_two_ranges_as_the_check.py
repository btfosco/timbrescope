"""[design 7.2 items 2 to 4]: the run's record of the two ranges says what the two-ranges check says, because it
takes the check's answers and computes none of its own. The check judges a harmonic against the difference between
ranges as it prints it (the figure where it stands three times over its noise, its "<" bound where it does not), with
its own noise estimate, and does not judge a harmonic not seen over its noise. The record keeps its own figures (each
harmonic's difference, dBc and the analyzer in loopback) and takes, by part and channel, each harmonic's
limitedByAnalyzer and the channel's moved from the check: "not judged" where the check did not judge the harmonic, and
nothing where the check did not run. Checked over many noise realisations near the rule. Simulated DAC and analyzer
only."""
import math

import pytest

import tests.test_dac_checks as TC
from app import dacanalyse as DA
from dac import capture as CP
from dac import meas
from dac import run as R
from dac import thresholds as TH
from dac.capture import Characterisation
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


def test_the_check_s_answer():
    held = {"dbc": -130.0, "heldFromDb": 2.0, "heldNearerTop": True}
    known = {"dbc": -130.0, "heldFromDb": None, "heldNearerTop": False}
    under = _diff(-140.0, -130.0)          # raw −140 dBc, its bound about −120.5: the bound decides
    assert CP.limited_on_two_ranges(-112.0, under, known) is True
    assert CP.limited_on_two_ranges(-112.0, under, None) is True
    assert CP.limited_on_two_ranges(-100.0, under, known) is False
    assert CP.limited_on_two_ranges(-100.0, under, held) is None
    assert CP.limited_on_two_ranges(-100.0, under, None) is None
    assert CP.limited_on_two_ranges(-125.0, None, held) is True          # a held figure still counts toward limited
    assert CP.limited_on_two_ranges(TH.THREE_TIMES_DB, None, {"dbc": 0.0, "heldNearerTop": False}) is False


def _part(level_dbc, noise_v, seed):
    sig = TC._sine(-1.0)
    amp = sig.lines[0].amp
    r = 10 ** (level_dbc / 20)
    a3 = 4.0 * r / (amp * amp * (1.0 - 3.0 * r))
    return TC._two_range_part(SimulatedDac(filter="sharp", a3=a3, noise_v=noise_v), sig, seed=seed)


def _char(part, dbc):
    rng = part.capture.input_range
    tone = max((lf for lf in part.split.lines["L"] if lf.line.role == "tone"), key=lambda lf: lf.amp_v)
    u = float(rng) - 20.0 * math.log10(tone.amp_v / math.sqrt(2.0))
    rows = {c: {"3": dbc} for c in "LR"}
    return Characterisation(harmonics={f"{rng}|{round(u + o, 3)}": rows for o in (-20.0, 30.0)})


def _check_said(res, ch, h):
    """The check's own verdict on a harmonic, from what it prints."""
    r = res.reading(f"k2Harmonic:h{h}:t1", ch)
    if r is None:
        return "not judged"
    if r.standing is not None and r.standing.word == "limited by the analyzer":
        return True
    if any("not limited by the analyzer" in n for n in r.notes):
        return False
    if any("is not shown" in n for n in r.notes):
        return None
    return "not judged"                    # under its noise: a bound, never judged


def test_the_record_carries_no_verdict_of_its_own():
    part = _part(-121.0, 30e-6, 60)
    out = R._two_ranges(part, _char(part, -140.0))
    for ch, row in out["channels"].items():
        assert "moved" not in row
        for h in row["harmonics"].values():
            assert "limitedByAnalyzer" not in h and "dbc" in h and "loopback" in h
    # where the check did not run, the record says nothing either way
    record = {"twoRanges": {"t1": out}}
    DA._two_ranges_answers(record, [], {"t1": part})
    assert all("limitedByAnalyzer" not in h for row in record["twoRanges"]["t1"]["channels"].values()
               for h in row["harmonics"].values())


@pytest.mark.parametrize("seed", range(60, 68))
@pytest.mark.parametrize("level,noise_v,lb", [(-121.0, 30e-6, None), (-112.0, 12e-6, -130.0), (-115.0, 8e-6, -125.0)])
def test_the_record_and_the_check_agree_over_noise_realisations(seed, level, noise_v, lb):
    part = _part(level, noise_v, seed)
    char = None if lb is None else _char(part, lb)
    k2 = meas.run("checks.k2_ranges", TC._inp({"t1": part}, analyzer=None if char is None else char.to_json()))
    record = {"twoRanges": {"t1": R._two_ranges(part, char)}}
    DA._two_ranges_answers(record, [k2], {"t1": part})
    rec = record["twoRanges"]["t1"]
    figs = k2.checks[0].figures["channels"]
    for ch, row in rec["channels"].items():
        if figs.get(ch, {}).get("moved") is not None:
            assert row["moved"] == figs[ch]["moved"]
        for h, e in row["harmonics"].items():
            assert e["limitedByAnalyzer"] == _check_said(k2, ch, h), (seed, ch, h, e["limitedByAnalyzer"])
    # the record names the third harmonic as the check does, on both channels
    for ch in "LR":
        assert rec["channels"][ch]["harmonics"]["3"]["limitedByAnalyzer"] == _check_said(k2, ch, 3)
