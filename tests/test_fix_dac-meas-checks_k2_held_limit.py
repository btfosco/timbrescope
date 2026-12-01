"""[design 7.2 item 4; design 2.2, 11.2]: K2 marks a harmonic limited by the analyzer when it stands less than the
three-times margin (9.54 dB) over the larger of the difference between ranges and the analyzer in loopback. A loopback
figure held from a quieter tone is a lower estimate of the analyzer's own here (its own is usually larger nearer the
range's top), so a harmonic less than that over it is limited all the more: K2 counts it, as K1 and AES17's harmonics
do. A harmonic clear of a held figure is still not cleared ("cannot tell", never "not limited by the analyzer"). Simulated DAC and analyzer only."""
import math

import pytest

import tests.test_dac_checks as TK
from dac import meas
from dac.capture import Characterisation
from dac.sim.dac import SimulatedDac


@pytest.fixture(scope="module")
def k2_same():
    # the DAC's own third about -100 dBc, the same on both ranges (the difference between ranges under its noise)
    sig = TK._sine(-1.0)
    amp = sig.lines[0].amp
    r_own = 10 ** (-100 / 20)
    a3 = 4.0 * r_own / (amp * amp * (1.0 - 3.0 * r_own))
    return TK._two_range_part(SimulatedDac(filter="sharp", a3=a3, noise_v=1e-6), sig)


def _held_char(part, dbc, over=(20.0, 30.0)):
    """The analyzer's own third known only from `over` dB further under the range than the tone."""
    rows = {c: {"3": dbc} for c in "LR"}
    rng = part.capture.input_range
    tone = max((lf for lf in part.split.lines["L"] if lf.line.role == "tone"), key=lambda lf: lf.amp_v)
    u = float(rng) - 20.0 * math.log10(tone.amp_v / math.sqrt(2.0))
    return Characterisation(harmonics={f"{rng}|{round(u + o, 3)}": rows for o in over}).to_json()


def test_k2_counts_a_held_loopback_figure_toward_limited_by_the_analyzer(k2_same):
    # held -105 dBc; the DAC's third about -100 dBc: 5 dB over a figure the analyzer's own here is at least
    res = meas.run("checks.k2_ranges", TK._inp({"t1": k2_same}, analyzer=_held_char(k2_same, -105.0)))
    TK._readable(res)
    for ch in "LR":
        r = res.reading("k2Harmonic:h3:t1", ch)
        assert r.standing is not None and r.standing.word == "limited by the analyzer", r
        assert "quieter tone" in r.standing.text, r.standing
        assert "not limited by the analyzer" not in " ".join(r.notes)
    assert res.checks[0].word == "cannot tell", res.checks[0]
    assert "limited by the analyzer" in res.checks[0].detail, res.checks[0]


def test_k2_clear_of_a_held_figure_still_cannot_tell(k2_same):
    # held -150 dBc: 50 dB over it, but the analyzer's own here may be larger, so nothing is cleared
    res = meas.run("checks.k2_ranges", TK._inp({"t1": k2_same}, analyzer=_held_char(k2_same, -150.0)))
    TK._readable(res)
    for ch in "LR":
        r = res.reading("k2Harmonic:h3:t1", ch)
        assert r.standing is None or r.standing.word != "limited by the analyzer", r
        assert "not limited by the analyzer" not in " ".join(r.notes)
    assert res.checks[0].word == "cannot tell", res.checks[0]
