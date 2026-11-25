"""SINAD's residual is noise and every harmonic in the band, so it is judged against the analyzer's own noise and every
loopback harmonic of its own in the band, beyond the tenth too, as THD+N is [AES17 5.2.11, Table 2; design 2.2, 7.6];
ENOB, taken from SINAD, carries the same standing [design 10.2 X2]."""
import pytest

import tests.test_dac_beyond_spectra as TB
from dac import meas
from dac.capture import Characterisation
from dac.sim.dac import SimulatedDac

FS = 96000
F0 = 997.0


def _char(rng, noise_dbv, top):
    """The analyzer's noise and its loopback harmonics 2 to top, all far under anything read."""
    lv = {str(h): -160.0 for h in range(2, top + 1)}
    row = {"L": dict(lv), "R": dict(lv)}
    return Characterisation(noise_dbv={f"{rng}|{FS}": {"L": noise_dbv, "R": noise_dbv}},
                            harmonics={f"{rng}|0": row, f"{rng}|200": row}).to_json()


@pytest.fixture(scope="module")
def part():
    """997 Hz at -1 dB on a 24-bit DAC with noise of its own well clear of the analyzer's."""
    return TB._part("t1", TB._sig("sine", bits=24, freq=F0, level=-1.0), SimulatedDac(noise_v=2e-5),
                    noise_dbv=-150.0)


def _band_top(part):
    return int((part.spec.rate / 2.0) // F0)


def test_the_band_holds_harmonics_past_the_tenth(part):
    assert _band_top(part) > 10


@pytest.mark.parametrize("to_edge,word", [(False, "not judged"), (True, "verified")])
def test_x2_sinad_and_enob_at_997_hz_are_verified_only_with_every_harmonic_in_band_known(part, to_edge, word):
    top = _band_top(part) if to_edge else 10
    res = meas.run("spectra.x2_figures", TB._inp({"t1": part}, analyzer=_char(part.capture.input_range, -150.0, top)))
    for ch in "LR":
        for key in ("sinad", "enob"):
            r = TB._get(res, key, ch)
            assert r.standing is not None and r.standing.word == word, (to_edge, key, ch, r.standing)
            assert r.bound is None, (key, r.words())
            if not to_edge:
                assert "11" in r.standing.text, r.standing.text
