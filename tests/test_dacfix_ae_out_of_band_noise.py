"""Out-of-band noise [AES17 6.4.3] judged by the three-times rule [AES17 5.2.11] against the analyzer's own noise in the
same band. The characterisation's shorted-input records, which give the analyzer's noise from 20 Hz to 20 kHz, give it
above the band too, in bands 2 kHz wide, since where the reading starts follows the band-edge set [AES17 5.2.6]. A
characterisation made before that was read stays current and leaves the reading not judged. Simulated analyzer only."""
import json
import math

import numpy as np
import pytest

from app import characterise as CH
from dac.capture import Characterisation, characterisation_from
from dac.meas import aes17more as M
from dac.sim.dac import SimulatedDac

from conftest import whole_characterisation
from tests.test_dac_aes17_more import SETTINGS, _get, _inp, _native_dir, _part, _readable, _sig  # noqa: F401

FS = 192000
WHITE = 1e-9                         # V/√Hz, planted


def _level(lo, hi, density=WHITE):
    return 10.0 * math.log10(density ** 2 * (hi - lo))


def _record(n=1 << 18, density=WHITE, seed=1):
    return np.random.default_rng(seed).normal(0.0, density * math.sqrt(FS / 2.0), n)


def _char(density=WHITE, rng=0):
    bands = CH.high_noise_dbv(_record(density=density), FS)
    return characterisation_from({"noise": [{"range": rng, "rate": FS, "L": -116.0, "R": -116.0}],
                                  "highNoise": [{"range": rng, "rate": FS, "L": bands, "R": bands}]})


def test_a_shorted_record_gives_the_noise_above_the_band_for_any_band_edge():
    ch = Characterisation.from_json(json.loads(json.dumps(_char().to_json())))
    assert ch == _char()
    for lo, hi in ((26000.0, 86400.0), (13000.0, 86400.0), (31200.0, 80000.0), (27300.0, 28100.0)):
        assert ch.own_high_noise(0, FS, "L", lo, hi) == pytest.approx(_level(lo, hi), abs=0.3), (lo, hi)
    # nothing outside what was read, and nothing for another range or rate
    assert ch.own_high_noise(0, FS, "L", 26000.0, 90000.0) is None
    assert ch.own_high_noise(0, FS, "L", 5000.0, 86400.0) is None
    assert ch.own_high_noise(6, FS, "L", 26000.0, 86400.0) is None
    assert ch.own_high_noise(0, 96000, "L", 26000.0, 43200.0) is None


def test_the_shorted_step_reads_it_from_the_noise_records_it_makes():
    from tests.test_dac_characterise import FLOOR_DBV, Ctx, _analyzer
    fake, qa = _analyzer()
    out = CH.run(Ctx(qa, fake), ["shorted"])
    qa.close()
    assert set(out["highNoiseDbv"]) == set(out["noiseDbv"])
    ch = Characterisation.from_json(json.loads(json.dumps(out)))
    for rng in (0, 6):
        want = FLOOR_DBV[rng] + 10.0 * math.log10(2100.0 / 19980.0)
        assert ch.own_high_noise(rng, 48000, "L", 19500.0, 21600.0) == pytest.approx(want, abs=0.6), rng


@pytest.fixture(scope="module")
def zero():
    # white noise of 1 nV/√Hz from the simulated analyzer's own input, the DAC adding ten times that
    noise = 1e-8 * math.sqrt(FS / 2.0)
    p = _part("zero", _sig("zero", rate=48000), SimulatedDac(noise_v=noise), fs=FS, seconds=1.0, noise_dbv=-150.0)
    p.capture.input_range = 0
    return p


def _read(zero, char, **dac):
    settings = {**SETTINGS, "dac": {**SETTINGS["dac"], **dac}}
    res = M.oob_noise(_inp({"zero": zero}, settings=settings, analyzer=None if char is None else char.to_json(),
                           l2_v=2.0))
    _readable(res)
    return res


def test_noise_three_times_over_the_analyzers_own_is_verified(zero):
    for edge in (20000.0, 15000.0):
        res = _read(zero, _char(), bandEdge=edge)
        for key in ("oobNoise", "oobNoiseReL2"):
            r = _get(res, key, "L")
            assert r.standing.word == "verified" and r.bound is None, (key, r.standing)
            assert not any(d.startswith("AES17 5.2.11") for d in r.departures), r.departures
            assert r.named == "by the method of AES17 6.4.3, in part"
    v = _get(_read(zero, _char()), "oobNoise", "L")
    assert v.standing.margin_db == pytest.approx(v.value - _level(26000.0, 86400.0), abs=0.3)


def test_noise_nearer_the_analyzers_own_is_a_bound(zero):
    res = _read(zero, _char(density=8e-9))
    for key in ("oobNoise", "oobNoiseReL2"):
        r = _get(res, key, "L")
        assert r.standing.word == "limited by the analyzer" and r.bound == "<", (key, r.standing)
        assert any(d.startswith("AES17 5.2.11") for d in r.departures), r.departures


def test_without_the_figure_it_stays_not_judged_and_says_why(zero):
    r = _get(_read(zero, None), "oobNoise", "L")
    assert r.standing.word == "not judged"
    assert any("is not known" in d and "made before" not in d for d in r.departures), r.departures
    older = characterisation_from({"noise": [{"range": 0, "rate": FS, "L": -116.0, "R": -116.0}]})
    assert "highNoiseDbv" not in older.to_json()
    r = _get(_read(zero, older), "oobNoise", "L")
    assert r.standing.word == "not judged"
    assert any("made before" in d and "26 kHz to 86.4 kHz" in d for d in r.departures), r.departures


def test_a_characterisation_without_the_figure_stays_current():
    fig = whole_characterisation(FS, "unbalanced", 60)
    assert "highNoiseDbv" not in fig
    assert CH.standing(fig, "unbalanced", firmware=60)["state"] == "current"


def test_the_figure_is_merged_and_reaches_each_rates_record_as_the_noise_does(tmp_path):
    f = tmp_path / "baselines.json"
    fig = whole_characterisation(48000, "unbalanced", 60)
    bands = CH.high_noise_dbv(_record(), FS)
    fig["highNoiseDbv"] = {"0|192000": {"L": bands, "R": bands}}
    CH.keep(f, 48000, "unbalanced", fig, unit="unit")
    kept = Characterisation.from_json(CH.kept(f, FS, "unbalanced", unit="unit"))
    assert kept.own_high_noise(0, FS, "L", 26000.0, 86400.0) == pytest.approx(_level(26000.0, 86400.0), abs=0.3)
