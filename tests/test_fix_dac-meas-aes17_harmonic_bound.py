"""[design 11.2]: near the analyzer's own, harmonics add as vectors, so a harmonic read under the noise may be the
DAC's and the analyzer's cancelling. The "<" bound is then the floor and the analyzer in loopback summed as amplitudes,
never the floor alone (K1's rule; the nominal loopback figure alone, as the owner's open decision 7 has it built). The
same endpoint on all four paths: AES17's harmonics (PCM), the DSD harmonics (with the stream's own as sent kept beside),
K1 and K2.

Each case: a clean DAC, so the harmonic lies under the noise; its floor F (dBc) read first without a characterisation,
then the analyzer in loopback planted 20 dB over it. With F = -120 dBc and -100 dBc in loopback the endpoint is
20 log10(10^-6 + 10^-5) = -99.17 dBc; the same sum is required here at whatever F the capture gives."""
import math

import pytest

from conftest import need_native

import tests.test_dac_aes17 as TA
import tests.test_dac_checks as TK
from dac import meas
from dac.capture import Characterisation
from dac.sim.dac import SimulatedDac
from conftest import run_native_dir  # noqa: E402

OVER_FLOOR_DB = 20.0


def _sum_db(a_db, b_db):
    return 20.0 * math.log10(10.0 ** (a_db / 20.0) + 10.0 ** (b_db / 20.0))


def test_the_sum_is_the_one_the_design_names():
    assert _sum_db(-120.0, -100.0) == pytest.approx(-99.17, abs=0.005)


def _char(rng, floors, h):
    rows = {c: {str(h): floors[c] + OVER_FLOOR_DB} for c in "LR"}
    return Characterisation(harmonics={f"{rng}|0": rows, f"{rng}|60": rows}).to_json()


def _check(r0, r1, floor, ch):
    assert r0.bound == "<", (ch, r0)
    want = _sum_db(floor, floor + OVER_FLOOR_DB)
    assert r1.bound == "<", (ch, r1)
    assert r1.value == pytest.approx(want, abs=0.01), (ch, r1.value, want, floor)
    assert r1.standing is not None and r1.standing.word == "bound", (ch, r1.standing)
    assert r1.standing.own_db == pytest.approx(floor + OVER_FLOOR_DB), (ch, r1.standing)


def test_pcm_harmonic_under_the_noise_is_bounded_at_the_sum():
    t1 = TA._part("t1", TA._sine(48000, level=-1.0), SimulatedDac(filter="sharp", noise_v=2e-6))
    res0 = meas.run("aes17.thdn", TA._inp({"t1": t1}))
    floors = {c: res0.reading("h2", c).value for c in "LR"}
    res1 = meas.run("aes17.thdn", TA._inp({"t1": t1}, analyzer=_char(18, floors, 2)))
    TA._readable(res1)
    for c in "LR":
        _check(res0.reading("h2", c), res1.reading("h2", c), floors[c], c)


def test_k1_harmonic_under_the_noise_is_bounded_at_the_sum():
    t1 = TK._part("t1", TK._sine(-1.0), SimulatedDac(filter="sharp", noise_v=2e-6))
    res0 = meas.run("checks.k1_analyzer", TK._inp({"t1": t1}))
    floors = {c: res0.reading("k1H2:t1", c).value for c in "LR"}
    res1 = meas.run("checks.k1_analyzer", TK._inp({"t1": t1}, analyzer=_char(6, floors, 2)))
    for c in "LR":
        _check(res0.reading("k1H2:t1", c), res1.reading("k1H2:t1", c), floors[c], c)


def test_k2_harmonic_under_the_noise_is_bounded_at_the_sum():
    part = TK._two_range_part(SimulatedDac(filter="sharp", noise_v=2e-6), TK._sine(-1.0), seed=70)
    res0 = meas.run("checks.k2_ranges", TK._inp({"t1": part}))
    floors = {c: res0.reading("k2Harmonic:h2:t1", c).value for c in "LR"}
    res1 = meas.run("checks.k2_ranges", TK._inp({"t1": part}, analyzer=_char(6, floors, 2)))
    TK._readable(res1)
    for c in "LR":
        _check(res0.reading("k2Harmonic:h2:t1", c), res1.reading("k2Harmonic:h2:t1", c), floors[c], c)


def test_dsd_harmonic_under_the_noise_is_bounded_at_the_sum(dsd_t0):
    from tests.test_dac_dsd_meas import _inp as dinp
    res0 = meas.run("dsd.s3_thdn", dinp({"dsd:t0": dsd_t0}))
    floors = {c: res0.reading("h2", c).value for c in "LR"}
    res1 = meas.run("dsd.s3_thdn", dinp({"dsd:t0": dsd_t0}, analyzer=_char(12, floors, 2)))
    for c in "LR":
        _check(res0.reading("h2", c), res1.reading("h2", c), floors[c], c)
        # the stream's own as sent stays beside it, unchanged
        s0, s1 = res0.reading("h2Sent", c), res1.reading("h2Sent", c)
        assert s1 is not None and s1.value == s0.value and s1.bound == s0.bound, (c, s0, s1)


@pytest.fixture(scope="module")
def dsd_t0(tmp_path_factory):
    import dac.native as N
    from tests import test_dac_dsd_meas as TD
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    try:
        need_native("the compiled DSD modulator")
    except BaseException:
        mp.undo()
        raise
    part = TD.Player(TD._dac(), noise_dbv=-80.0).part("dsd:t0", TD._dsd("sine", 0.0, 1000.0))
    yield part
    N.reset()
    mp.undo()
