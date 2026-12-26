"""AES17's remaining measurements where some of what they rest on is missing: a level that gave a band nothing
[AES17 6.4.5], a noise modulation read on analyzer noise that is not known [AES17 5.2.11], and readings of the gain
stability the analyzer's input was overloaded on [AES17 6.2.5]."""
import dataclasses

import pytest

from dac.capture import Characterisation
from dac.meas import aes17more as M
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17_more import _get, _inp, _native_dir, _part, _readable, _sig  # noqa: F401

LEVELS = (-40, -50, -60, -70)
OVERLOADED = "the analyzer's input was overloaded on this capture"


@pytest.fixture(scope="module")
def lowmod():
    return {f"lowmod:{d}": _part(f"lowmod:{d}", _sig("sine", freq=41.0, level=float(d)), SimulatedDac(noise_v=1e-5),
                                 fs=192000) for d in LEVELS}


def test_a_band_with_nothing_read_at_one_level_departs(lowmod, monkeypatch):
    real = M._lowmod_band
    bad = lowmod["lowmod:-60"]
    monkeypatch.setattr(M, "_lowmod_band", lambda p, ch, sp, lo, hi, tone: 0.0 if p is bad and lo < 1000.0 < hi
                        else real(p, ch, sp, lo, hi, tone))
    res = M.noise_mod_low(_inp(lowmod, l1_dbfs=0.0))
    _readable(res)

    def missing(key):
        return [d for d in _get(res, key, "L").departures if d.startswith("AES17 6.4.5") and "−60 dB" in d
                and "band" in d]
    assert missing("noiseModLow:1000"), _get(res, "noiseModLow:1000", "L").departures
    assert missing("noiseModLow")                                # the largest over the bands rests on that band too
    assert missing("noiseModLow:2000") == []


def _on(part, rng):
    return dataclasses.replace(part, capture=dataclasses.replace(part.capture, input_range=rng))


def _louder(lowmod):
    """The -40 dB level with ten times the noise: a change with level well over what unchanging noise would read."""
    top = _part("lowmod:-40", _sig("sine", freq=41.0, level=-40.0), SimulatedDac(noise_v=1e-4), fs=192000)
    return {**lowmod, "lowmod:-40": top}


def test_a_change_read_on_noise_not_known_is_not_called_the_dacs(lowmod):
    parts = _louder(lowmod)
    changes = "Noise changes with level beyond what unchanging noise would read."
    # one range throughout: the analyzer's noise, known or not, is the same at every level, so the change is the DAC's
    same = {n: _on(p, 0) for n, p in parts.items()}
    assert changes in M.noise_mod_low(_inp(same, l1_dbfs=0.0)).summary
    # the loud level read on a range whose noise was not characterised
    split = {n: _on(p, 6 if n == "lowmod:-40" else 0) for n, p in parts.items()}
    char = Characterisation(noise_dbv={"0|192000": {"L": -116.0, "R": -116.0}}).to_json()
    res = M.noise_mod_low(_inp(split, l1_dbfs=0.0, analyzer=char))
    assert _get(res, "noiseModLow", "L").standing.word == "not judged"
    assert changes not in res.summary, res.summary
    assert "is not known" in res.summary and "so the change may not come from the DAC" in res.summary, res.summary


@pytest.fixture(scope="module")
def stab():
    return [_part(f"stab:{i}", _sig("sine", freq=997.0, level=-6.0), SimulatedDac(), meta={"atS": 60.0 * i})
            for i in range(3)]


def _over(part):
    return dataclasses.replace(part, capture=dataclasses.replace(part.capture, overloaded=True))


def test_gain_stability_says_which_readings_it_left_out(stab):
    res = M.gain_stability(_inp({"stab:0": stab[0], "stab:1": _over(stab[1])}, l1_dbfs=0.0))
    _readable(res)
    r = _get(res, "gainStability", "L")
    assert r.is_dash and "fewer than two readings" in r.reason and OVERLOADED in r.reason, r.reason
    res = M.gain_stability(_inp({"stab:0": stab[0], "stab:1": _over(stab[1]), "stab:2": stab[2]}, l1_dbfs=0.0))
    _readable(res)
    r = _get(res, "gainStability", "L")
    assert not r.is_dash
    assert any(d.startswith("AES17 6.2.5: 1 of 3 readings") and OVERLOADED in d for d in r.departures), r.departures


def test_an_overload_is_given_before_a_grid_error(stab):
    cap = dataclasses.replace(stab[0].capture, meta={"analysis": {"why": ["The pilots were not found."]}})
    off = dataclasses.replace(stab[0], capture=cap, grid=None, split=None)
    res = M.gain_stability(_inp({"stab:0": off, "stab:1": _over(stab[1])}, l1_dbfs=0.0))
    assert all(r.is_dash and OVERLOADED in r.reason for r in res.readings), [r.reason for r in res.readings]
