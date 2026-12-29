"""A sentence that says how far a reading stands over the analyzer's own never gives a clearance of nought or less
[design 11.2]: the reading is then level with it or below it, in the words the standings and SINAD use
(dac.standing). Here the two-ranges check's harmonics [design 7.2 item 4] and low-level noise modulation
[AES17 6.4.5]. The figures, the bounds and the verdicts are not touched. Simulated DAC and analyzer only."""
import math
import re

import pytest

import tests.test_dac_checks as TK
from dac import meas
from dac import text as T
from dac.capture import Characterisation
from dac.meas import aes17more as AM
from dac.model import Reading
from dac.sim.dac import SimulatedDac

TAIL = "with none of the three-times margin of 9.54 dB"


def _no_clearance_of_nought_or_less(text):
    assert not re.search(r"(−[0-9.]+|\b0(\.0+)?) dB (clear|over)\b", text), text


# --- the two-ranges check -------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def k2_same():
    # the DAC's own third about -100 dBc, the same on both ranges (the difference between ranges under its noise)
    sig = TK._sine(-1.0)
    amp = sig.lines[0].amp
    r_own = 10 ** (-100 / 20)
    a3 = 4.0 * r_own / (amp * amp * (1.0 - 3.0 * r_own))
    return TK._two_range_part(SimulatedDac(filter="sharp", a3=a3, noise_v=1e-6), sig)


def _char(part, dbc):
    """The analyzer's own third harmonic, dbc by channel, either side of the tone's distance under the range."""
    rng = part.capture.input_range
    tone = max((lf for lf in part.split.lines["L"] if lf.line.role == "tone"), key=lambda lf: lf.amp_v)
    u = float(rng) - 20.0 * math.log10(tone.amp_v / math.sqrt(2.0))
    rows = {c: {"3": float(dbc[c])} for c in "LR"}
    return Characterisation(harmonics={f"{rng}|{round(max(u - 6.0, 0.0), 3)}": rows,
                                       f"{rng}|{round(u + 16.0, 3)}": rows}).to_json()


def _k2(part, margin):
    """The third harmonic's reading by channel, the analyzer in loopback put `margin` dB under it."""
    inp = TK._inp({"t1": part}, analyzer=_char(part, {"L": -200.0, "R": -200.0}))
    val = {c: meas.run("checks.k2_ranges", inp).reading("k2Harmonic:h3:t1", c).value for c in "LR"}
    res = meas.run("checks.k2_ranges", TK._inp({"t1": part}, analyzer=_char(part, {c: val[c] - margin for c in "LR"})))
    TK._readable(res)
    out = {c: res.reading("k2Harmonic:h3:t1", c) for c in "LR"}
    for c, r in out.items():
        assert r.value == val[c] and r.standing.word == "limited by the analyzer"
        assert r.standing.margin_db == pytest.approx(margin, abs=1e-6)
    assert res.checks[0].word == "cannot tell"
    return out


WHICH = " (the analyzer in loopback, the larger of the difference and the analyzer in loopback)"


def test_a_harmonic_under_the_analyzer_in_loopback_is_below_it(k2_same):
    for r in _k2(k2_same, -3.0).values():
        own = T.db(r.standing.own_db, "dBc")
        assert r.standing.text == f"3 dB below {own}{WHICH}, {TAIL}.", r.standing.text
        _no_clearance_of_nought_or_less(r.standing.text)


def test_a_harmonic_at_the_analyzer_in_loopback_is_level_with_it(k2_same):
    for r in _k2(k2_same, 0.0).values():
        own = T.db(r.standing.own_db, "dBc")
        assert r.standing.text == f"Level with {own}{WHICH}, {TAIL}.", r.standing.text


def test_a_harmonic_over_the_analyzer_in_loopback_reads_as_before(k2_same):
    for r in _k2(k2_same, 5.0).values():
        own = T.db(r.standing.own_db, "dBc")
        assert r.standing.text == f"Only 5 dB over {own}{WHICH}: less than the three-times margin of 9.54 dB."


# --- low-level noise modulation -------------------------------------------------------------------------------------

OWN = -110.0


def _nmod(margin):
    r = Reading(key="noiseModLow:200", label="Noise modulation at 200 Hz", value=3.01, unit="dB", channel="L")
    p = 10 ** ((OWN + margin) / 10.0)
    band = AM._nmod_judged(r, [p, 2.0 * p], [OWN, OWN])
    head = AM._nmod_headline(r, [band, band])
    for x in (band, head):
        assert x.standing.word == "limited by the analyzer" and x.bound == ">" and x.value == r.value
        assert x.standing.margin_db == pytest.approx(margin, abs=1e-9) and x.standing.own_db == OWN
    return band.standing.text, head.standing.text


def test_a_lowest_reading_under_the_analyzers_noise_is_below_it():
    band, head = _nmod(-0.3)
    assert band.startswith(f"The lowest reading is 0.3 dB below the analyzer's own noise in the band, −110 dBV, {TAIL}: "
                           "unchanging noise"), band
    assert "(the least is 0.3 dB below it): the largest is at least this." in head, head
    for text in (band, head):
        _no_clearance_of_nought_or_less(text)


def test_a_lowest_reading_at_the_analyzers_noise_is_level_with_it():
    band, head = _nmod(0.0)
    assert band.startswith(f"The lowest reading is level with the analyzer's own noise in the band, −110 dBV, {TAIL}: "), band
    assert "(the least is level with it): " in head, head


def test_a_lowest_reading_over_the_analyzers_noise_reads_as_before():
    band, head = _nmod(4.0)
    assert band.startswith("The lowest reading is only 4 dB clear of the analyzer's own noise in the band, −110 dBV, less "
                           "than the three-times margin of 9.54 dB: "), band
    assert "(the least 4 dB clear): " in head, head
