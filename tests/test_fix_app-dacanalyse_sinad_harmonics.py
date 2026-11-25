"""SINAD and ENOB near the analyzer's own with its harmonics not characterised [design X2, 11.2, 12.7].

SINAD's residual holds the harmonics as well as the noise. The analyzer's own harmonics add to the DAC's as vectors and
may cancel them, so a residual read near the analyzer's noise can sit well under the DAC's own (a DAC's -80 dBc second
harmonic against the analyzer's, opposed, leaves far less). With the analyzer's harmonics in the band not
characterised, the reading rests on its noise alone: no bound is given for SINAD or for ENOB taken from it, and the
standing says the harmonics are not characterised. With them characterised, the bound stands.
"""
import pytest

import tests.test_dac_beyond_spectra as TB
from dac import meas
from dac.capture import Characterisation
from dac.sim.dac import SimulatedDac

FS = 96000
# a 1 kHz tone from a 48 kHz DAC: its harmonics in the band are the 2nd to the 23rd, every one of them counted
ALL = tuple(range(2, 24))
TO_TENTH = tuple(range(2, 11))


def _char(rng, noise_dbv, hs=(), dbc=-160.0):
    harm = {}
    if hs:
        row = {"L": {str(h): dbc for h in hs}, "R": {str(h): dbc for h in hs}}
        harm = {f"{rng}|0": row, f"{rng}|200": row}
    return Characterisation(noise_dbv={f"{rng}|{FS}": {"L": noise_dbv, "R": noise_dbv}}, harmonics=harm).to_json()


@pytest.fixture(scope="module")
def noisy():
    """A perfect 24-bit DAC read through an analyzer whose own noise alone sets SINAD near 100 dB."""
    return TB._part("t1", TB._sig("sine", bits=24, freq=1000.0, level=-1.0), SimulatedDac(), noise_dbv=-96.0)


@pytest.mark.parametrize("hs", [(), ALL[1:], TO_TENTH])
def test_no_bound_rests_on_the_noise_alone(noisy, hs):
    res = meas.run("spectra.x2_figures", TB._inp({"t1": noisy}, analyzer=_char(noisy.capture.input_range, -96.0, hs)))
    TB._readable(res)
    for ch in "LR":
        for key in ("sinad", "enob", "sinad:-1", "enob:-1"):
            r = TB._get(res, key, ch)
            assert r.bound is None, (hs, key, r.words())
            # the analyzer's noise alone puts SINAD within the margin of the reading: limited by the analyzer, as
            # THD+N has it, but with no bound while a harmonic in band is not characterised
            assert r.standing is not None and r.standing.word == "limited by the analyzer", (hs, key, r.standing)
            assert "not characterised" in r.standing.text, r.standing.text


def test_with_the_harmonics_characterised_the_bound_stands(noisy):
    res = meas.run("spectra.x2_figures", TB._inp({"t1": noisy},
                                                  analyzer=_char(noisy.capture.input_range, -96.0, ALL)))
    for key in ("sinad", "enob"):
        r = TB._get(res, key)
        assert r.standing.word == "limited by the analyzer" and r.bound == ">", (key, r.words(), r.standing)
