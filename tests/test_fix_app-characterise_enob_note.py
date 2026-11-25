"""ENOB takes SINAD's standing [design 10.2 X2, 11.2], so it is judged with the analyzer's own harmonics above the
characterised orders (2 to 20 [design 7.6]) taken as negligible, as SINAD is [design 2.2]; it carries the same note
saying so. Simulated DAC and analyzer only."""
import pytest

from dac import meas
from dac.capture import Characterisation
from dac.meas import aes17 as A
from dac.sim.dac import SimulatedDac


@pytest.fixture(scope="module")
def x2_part():
    import tests.test_dac_beyond_spectra as TB
    return TB, TB._part("t1", TB._sig("sine", bits=24, freq=997.0, level=-1.0), SimulatedDac(noise_v=2e-5),
                        noise_dbv=-150.0)


def _char(part, top):
    rng, fs = part.capture.input_range, part.capture.fs
    lv = {str(h): -160.0 for h in range(2, top + 1)}
    rows = {"L": dict(lv), "R": dict(lv)}
    return Characterisation(noise_dbv={f"{rng}|{fs}": {"L": -150.0, "R": -150.0}},
                            harmonics={f"{rng}|0": rows, f"{rng}|200": rows}).to_json()


def test_enob_carries_the_note_on_harmonics_beyond_those_characterised(x2_part):
    TB, part = x2_part
    assert part.spec.rate / 2.0 > (A.CHAR_HARMONICS_MAX + 1) * 997.0
    res = meas.run("spectra.x2_figures", TB._inp({"t1": part}, analyzer=_char(part, A.CHAR_HARMONICS_MAX)))
    for ch in "LR":
        sinad, enob = TB._get(res, "sinad", ch), TB._get(res, "enob", ch)
        beyond = [n for n in sinad.notes if "not characterised" in n and "(2.2)" in n]
        assert len(beyond) == 1, sinad.notes
        assert enob.standing.word == sinad.standing.word == "verified", (enob.standing, sinad.standing)
        assert beyond[0] in enob.notes, enob.notes
        assert len(enob.notes) == len(set(enob.notes)), enob.notes
