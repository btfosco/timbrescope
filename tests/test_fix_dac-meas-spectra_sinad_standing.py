"""[design 11.2, 12.7]: every headline figure carries its standing. SINAD's residual is noise and harmonics together,
judged against the analyzer's own noise and loopback harmonics as THD+N is [AES17 5.2.11]; ENOB, taken from SINAD,
carries SINAD's standing with its bound taken through the formula [design 10.2 X2]."""
import math

import pytest

import tests.test_dac_beyond_spectra as TB
from dac import meas
from dac.capture import Characterisation
from dac.meas import spectra as X
from dac.sim.dac import SimulatedDac

FS = 96000
# a 1 kHz tone from a 48 kHz DAC: its harmonics in the band are the 2nd to the 23rd, every one of them counted
ALL = tuple(range(2, 24))
TO_TENTH = tuple(range(2, 11))


def _char(rng, noise_dbv, hs=(), dbc=-160.0, rest=None):
    """rest: the level of every other harmonic in the band (characterised too), or None to leave them unknown."""
    harm = {}
    if hs:
        lv = {str(h): (dbc if h in hs else rest) for h in ALL if h in hs or rest is not None}
        row = {"L": dict(lv), "R": dict(lv)}
        harm = {f"{rng}|0": row, f"{rng}|200": row}
    return Characterisation(noise_dbv={f"{rng}|{FS}": {"L": noise_dbv, "R": noise_dbv}}, harmonics=harm).to_json()


def _t1(dac, noise_dbv):
    return TB._part("t1", TB._sig("sine", bits=24, freq=1000.0, level=-1.0), dac, noise_dbv=noise_dbv)


@pytest.fixture(scope="module")
def noisy():
    """A perfect 24-bit DAC read through an analyzer whose own noise alone sets SINAD near 100 dB."""
    return _t1(SimulatedDac(), -96.0)


def test_x2_sinad_and_enob_set_by_the_analyzers_noise_are_bounds_limited_by_the_analyzer(noisy):
    # the analyzer's harmonics characterised too: with any of them unknown no bound is given (they may cancel the DAC's)
    res = meas.run("spectra.x2_figures", TB._inp({"t1": noisy}, analyzer=_char(noisy.capture.input_range, -96.0,
                                                                                 ALL)))
    TB._readable(res)
    for ch in "LR":
        enob = TB._get(res, "enob", ch)
        assert 16.0 < enob.value < 17.0, enob.words()                # the headline: about 16.5 bits
        for key in ("sinad", "enob", "sinad:-1", "enob:-1"):
            r = TB._get(res, key, ch)
            assert r.standing is not None and r.standing.word == "limited by the analyzer", (key, r.standing)
            assert r.bound == ">", (key, r.words())
        sinad = TB._get(res, "sinad", ch)
        backoff = -20 * math.log10(10 ** (-1.0 / 20))
        assert abs(enob.value - X.enob_bits(sinad.value, backoff)) < 1e-9
        assert enob.standing.text.startswith("Taken from SINAD")


def test_x2_sinad_and_enob_without_the_analyzers_figures_are_not_judged(noisy):
    res = meas.run("spectra.x2_figures", TB._inp({"t1": noisy}))
    for key in ("sinad", "enob"):
        r = TB._get(res, key)
        assert r.standing is not None and r.standing.word == "not judged", (key, r.standing)
        assert r.bound is None


@pytest.mark.parametrize("hs,word", [((), "not judged"), (ALL[1:], "not judged"),
                                     (TO_TENTH, "not judged"), (ALL, "verified")])
def test_x2_sinad_clear_of_the_analyzers_noise_verifies_only_with_its_harmonics_known(hs, word):
    part = _t1(SimulatedDac(noise_v=2e-5), -150.0)
    res = meas.run("spectra.x2_figures", TB._inp({"t1": part},
                                                  analyzer=_char(part.capture.input_range, -150.0, hs)))
    for key in ("sinad", "enob"):
        r = TB._get(res, key)
        assert r.standing.word == word, (hs, key, r.standing)
        assert r.bound is None


def test_x2_sinad_near_the_analyzers_harmonics_is_bounded_by_the_two_summed_as_amplitudes():
    # the DAC's third harmonic read with the analyzer's own as large: they may cancel, so the DAC's SINAD is only
    # above the tone over the residual and the analyzer's harmonics summed as amplitudes
    part = _t1(SimulatedDac(a3=3e-5), -150.0)
    res = meas.run("spectra.x2_figures", TB._inp({"t1": part}))
    raw = TB._get(res, "sinad").value
    dbc = -raw
    # the other harmonics characterised far under it: with any of them unknown no bound is given
    res = meas.run("spectra.x2_figures", TB._inp({"t1": part}, analyzer=_char(part.capture.input_range, -150.0,
                                                                                (3,), dbc=dbc, rest=-160.0)))
    r = TB._get(res, "sinad")
    assert r.standing.word == "limited by the analyzer" and r.bound == ">", (r.words(), r.standing)
    assert abs(r.value - (raw - 20 * math.log10(2.0))) < 0.01, (r.value, raw)       # equal amplitudes: 6.02 dB
    assert "as vectors" in r.standing.text
    e = TB._get(res, "enob")
    assert e.bound == ">" and abs(e.value - X.enob_bits(r.value, 1.0)) < 1e-6
