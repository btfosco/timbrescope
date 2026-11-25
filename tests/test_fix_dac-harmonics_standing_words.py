"""The standing sentences of SINAD [design 10.2 X2, 11.2] and of a harmonic under the noise beside the test signal's
own line [design 5.5, 11.2], and SINAD's standing when a harmonic of the analyzer's own in band is not characterised.

- A figure on the far side of what it is judged against reads "0.3 dB above" it, never "Only -0.3 dB clear of" it
  (dac.standing._near, the program's own wording).
- SINAD with an analyzer harmonic not characterised follows dac.standing's rule for THD+N of the same residual: within
  the three-times margin of what is known it is "limited by the analyzer" with no bound; clear of it, "not judged".
- A harmonic under the noise with no loopback figure is still "limited by the test signal" when the stream's own line
  lies within the three-times margin of the floor [design 5.5].
Simulated DAC and analyzer only."""
import re

import pytest

from dac import meas
from dac.capture import Characterisation
from dac.meas import aes17 as A
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17 import _native_dir  # noqa: F401  (temp build folder)


# ---------------------------------------------------------------------------------------------------------------------
# A harmonic under the noise beside the test signal's own line (aes17.under_noise_bound)
# ---------------------------------------------------------------------------------------------------------------------

def test_a_stream_line_over_the_floor_is_said_to_lie_above_it():
    floor = 10.0 ** (-106.0 / 20.0)
    r = A.under_noise_bound("h3", "Harmonic 3", "L", floor, -130.0, (), signal_dbc=-105.7)
    st = r.standing
    assert st.word == "limited by the test signal"
    assert "clear of" not in st.text, st.text
    assert "0.3 dB above the noise this figure is bounded by" in st.text, st.text
    assert "with none of the three-times margin" in st.text, st.text


def test_a_stream_line_under_the_floor_keeps_its_clearance_words():
    floor = 10.0 ** (-106.0 / 20.0)
    r = A.under_noise_bound("h3", "Harmonic 3", "L", floor, -130.0, (), signal_dbc=-110.0)
    assert r.standing.word == "limited by the test signal"
    assert "is only 4 dB clear of the noise" in r.standing.text, r.standing.text
    assert "less than the three-times margin" in r.standing.text


@pytest.mark.parametrize("held", (None, {"dbc": -120.0, "heldFromDb": 20.0}))
def test_with_no_loopback_figure_a_stream_line_near_the_floor_still_limits(held):
    """[design 5.5]: the test signal's standing applies whatever the analyzer's."""
    floor = 10.0 ** (-106.0 / 20.0)
    r = A.under_noise_bound("h3", "Harmonic 3", "L", floor, None, (), held=held, signal_dbc=-105.0)
    assert r.standing.word == "limited by the test signal", r.standing
    assert "is known here only from a quieter tone" in r.standing.text if held else \
        "loopback is not known here" in r.standing.text


# ---------------------------------------------------------------------------------------------------------------------
# SINAD [design 10.2 X2]
# ---------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def x2():
    import tests.test_dac_beyond_spectra as TB
    part = TB._part("t1", TB._sig("sine", bits=24, freq=997.0, level=-1.0), SimulatedDac(noise_v=2e-5),
                    noise_dbv=-150.0)
    return TB, part


def _char(part, noise_dbv, skip=()):
    rng, fs = part.capture.input_range, part.capture.fs
    lv = {str(h): -200.0 for h in range(2, 21) if h not in skip}
    rows = {"L": dict(lv), "R": dict(lv)}
    return Characterisation(noise_dbv={f"{rng}|{fs}": {"L": noise_dbv, "R": noise_dbv}},
                            harmonics={f"{rng}|0": rows, f"{rng}|200": rows}).to_json()


def _sinad(TB, part, char):
    res = meas.run("spectra.x2_figures", TB._inp({"t1": part}, analyzer=char))
    return TB._get(res, "sinad", "L")


def _noise_for(TB, part, own_over_reading_db):
    """The analyzer's noise figure (dBV) that puts its own SINAD own_over_reading_db above the reading: its harmonics
    are far under (-200 dBc), so its own SINAD falls dB for dB as its noise rises."""
    base = _sinad(TB, part, _char(part, -150.0))
    assert base.standing.word == "verified", base.standing
    return -150.0 + base.standing.own_db - (base.value + own_over_reading_db), base.value


def test_sinad_level_with_its_analyzer_reads_above_it_not_negative_clearance(x2):
    TB, part = x2
    noise, sinad = _noise_for(TB, part, -0.3)
    r = _sinad(TB, part, _char(part, noise))
    st = r.standing
    assert st.word == "limited by the analyzer", st
    assert st.margin_db == pytest.approx(-0.3, abs=0.01)
    assert "clear of" not in st.text, st.text
    assert re.search(r"0\.(29|3)\d* dB above the analyzer's own", st.text), st.text
    assert r.bound == ">"


def test_sinad_within_the_margin_with_an_uncharacterised_harmonic_is_limited_by_the_analyzer(x2):
    TB, part = x2
    noise, sinad = _noise_for(TB, part, 3.0)
    r = _sinad(TB, part, _char(part, noise, skip=(5,)))
    st = r.standing
    assert st.word == "limited by the analyzer", st
    assert r.bound is None, r.words()
    assert st.margin_db == pytest.approx(3.0, abs=0.01)
    assert "5" in st.text and "no bound" in st.text, st.text
    enob = TB._get(meas.run("spectra.x2_figures", TB._inp({"t1": part}, analyzer=_char(part, noise, skip=(5,)))),
                   "enob", "L")
    assert enob.standing.word == "limited by the analyzer" and enob.bound is None


def test_sinad_clear_of_the_margin_with_an_uncharacterised_harmonic_is_still_not_judged(x2):
    TB, part = x2
    r = _sinad(TB, part, _char(part, -150.0, skip=(5,)))
    assert r.standing.word == "not judged" and r.bound is None, r.standing
