"""[AES17 6.4.5] with [AES17 5.2.11]: a ">" bound on low-level noise modulation stands only on a common analyzer
baseline. The analyzer's noise added to every level alike can only shrink highest over lowest; noise that differs
between levels, by however little, can make highest over lowest by itself with the DAC's noise unchanging."""
import dataclasses
import math
import os

import pytest

from dac.capture import characterisation_from
from dac.meas import aes17more as M
from dac.model import Reading
from tests.test_dac_aes17_more import _get, _inp, _part, _sig
from dac.sim.dac import SimulatedDac
from conftest import run_native_dir  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    # the resampler may build the compiled library: never under the home folder
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


def test_floors_apart_by_0_04_db_give_no_bound_on_an_unchanging_dac():
    # the DAC's noise in the band the same at every level; the analyzer's 0.04 dB apart between two ranges and well
    # over the DAC's. Highest over lowest is then the analyzer's own change (near 0.04 dB), none of it the DAC's
    dac_dbv = -120.0
    owns = [-96.0, -95.96, -95.96, -95.96]
    powers = [10 ** (dac_dbv / 10) + 10 ** (o / 10) for o in owns]
    ratio = 10 * math.log10(max(powers) / min(powers))
    assert ratio > 0.02
    r = Reading(key="noiseModLow:1000", label="x", value=ratio, unit="dB", channel="L")
    band = M._nmod_judged(r, powers, owns)
    assert band.standing.word == "limited by the analyzer"
    assert band.bound is None, band.words()
    head = M._nmod_headline(dataclasses.replace(r, key="noiseModLow"), [band])
    assert head.bound is None, head.words()


def test_one_range_still_gives_the_bound():
    owns = [-96.0] * 4
    dac = [-120.0, -125.0, -125.0, -125.0]
    powers = [10 ** (d / 10) + 10 ** (o / 10) for d, o in zip(dac, owns)]
    ratio = 10 * math.log10(max(powers) / min(powers))
    r = Reading(key="noiseModLow:1000", label="x", value=ratio, unit="dB", channel="L")
    assert M._nmod_judged(r, powers, owns).bound == ">"


def test_noise_mod_low_on_two_ranges_0_04_db_apart_asserts_no_dac_change():
    # the whole procedure: the -40 dB level read on another range whose shorted-input floor is 0.04 dB over the
    # others'; the DAC's noise unchanging and under the analyzer's. Neither a band nor the largest is a ">" bound
    parts = {}
    for i, db in enumerate((-40, -50, -60, -70)):
        p = _part(f"lowmod:{db}", _sig("sine", freq=41.0, level=float(db)), SimulatedDac(noise_v=1e-6, seed=i + 1),
                  seed=i + 1, noise_dbv=-96.0)
        parts[p.name] = p
    low = parts["lowmod:-50"].capture.input_range
    other = low + 6 if parts["lowmod:-40"].capture.input_range == low else parts["lowmod:-40"].capture.input_range
    for name, p in parts.items():
        rng = other if name == "lowmod:-40" else low
        parts[name] = dataclasses.replace(p, capture=dataclasses.replace(p.capture, input_range=rng))
    fs = parts["lowmod:-40"].capture.fs
    cz = characterisation_from({"noise": [{"range": low, "rate": fs, "L": -96.0, "R": -96.0},
                                          {"range": other, "rate": fs, "L": -95.96, "R": -95.96}]})
    res = M.noise_mod_low(_inp(parts, analyzer=cz.to_json()))
    for ch in "LR":
        head = _get(res, "noiseModLow", ch)
        assert head.standing.word == "limited by the analyzer"
        assert head.bound != ">", head.words()
        bands = [r for r in res.readings if r.key.startswith("noiseModLow:") and r.channel == ch]
        assert bands and not any(r.bound == ">" for r in bands), [r.words() for r in bands if r.bound == ">"]
    assert "beyond what unchanging noise would read" not in res.summary
    assert "changes with level more than constant noise would" not in res.summary


def test_a_change_made_by_the_analyzers_own_floors_is_not_put_on_the_dac():
    # the DAC's noise unchanging and well under the analyzer's; the -40 dB level read on a range whose analyzer noise
    # is 6 dB higher. Highest over lowest then stands well over what unchanging noise would read, but the change is
    # the analyzer's: the summary must not say the noise changes with level without saying whose it may be
    parts = {}
    for i, db in enumerate((-40, -50, -60, -70)):
        p = _part(f"lowmod:{db}", _sig("sine", freq=41.0, level=float(db)), SimulatedDac(noise_v=1e-6, seed=i + 1),
                  seed=i + 1, noise_dbv=-90.0 if db == -40 else -96.0)
        parts[p.name] = p
    low = parts["lowmod:-50"].capture.input_range
    other = low + 6
    for name, p in parts.items():
        rng = other if name == "lowmod:-40" else low
        parts[name] = dataclasses.replace(p, capture=dataclasses.replace(p.capture, input_range=rng))
    fs = parts["lowmod:-40"].capture.fs
    cz = characterisation_from({"noise": [{"range": low, "rate": fs, "L": -96.0, "R": -96.0},
                                          {"range": other, "rate": fs, "L": -90.0, "R": -90.0}]})
    res = M.noise_mod_low(_inp(parts, analyzer=cz.to_json()))
    for ch in "LR":
        head = _get(res, "noiseModLow", ch)
        assert head.value > _get(res, "noiseModLowExpected", ch).value + 2.0, head.value
        assert head.standing.word == "limited by the analyzer" and head.bound is None
    assert "Noise changes with level beyond what unchanging noise would read." not in res.summary, res.summary
    assert "the analyzer's own noise changes with level too" in res.summary, res.summary
