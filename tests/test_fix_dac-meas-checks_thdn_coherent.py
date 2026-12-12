"""[design 11.2]: near the analyzer's own, harmonics add as vectors and may cancel. A THD+N bound set where the
analyzer's own limits the reading is the reading and the analyzer's loopback harmonics in band (through the notch)
summed as amplitudes, never the reading alone. K1 (checks.k1_analyzer), DSD S3 (dsd.s3_thdn) and DSD S2
(dsd.s2_highest) alike: an analyzer H3 9 dB over the residual (as -105 dBc against -114 dB) gives a bound about
11.6 dB over the reading (about -102.36 dB against -114 dB)."""
import math

import pytest

from conftest import need_native

import tests.test_dac_checks as TC
from dac import filters as F
from dac import meas
from dac.capture import Characterisation
from dac.meas import checks as K
from dac.meas import dsd as D
from dac.sim.dac import SimulatedDac
from conftest import run_native_dir  # noqa: E402

ALL = tuple(range(2, 41))                 # every harmonic in the band is characterised
QUIET_DBC = -200.0


def _char(rng, fs, h3_dbc=None):
    """Noise far under the DAC's; every loopback harmonic known on the range, all far under the DAC's but H3."""
    rows = {str(h): (h3_dbc if h == 3 and h3_dbc is not None else QUIET_DBC) for h in ALL}
    harm = {f"{rng}|{d}": {"L": dict(rows), "R": dict(rows)} for d in (0, 200)}
    return Characterisation(noise_dbv={f"{rng}|{fs}": {"L": -150.0, "R": -150.0}}, harmonics=harm).to_json()


def _sum_db(reading_db, h3_dbc, f0, q):
    """The reading and the analyzer's H3 through the notch, summed as amplitudes, worked out here on its own."""
    coh = h3_dbc + 10.0 * math.log10(float(F.notch_response(F.Notch(f0, q), [3.0 * f0])[0]))
    return 20.0 * math.log10(10.0 ** (reading_db / 20.0) + 10.0 ** (coh / 20.0))


def _check(raw, planted, h3_dbc, f0, q):
    assert planted.bound == "<", planted.standing
    want = _sum_db(raw.value, h3_dbc, f0, q)
    assert planted.value == pytest.approx(want, abs=0.02), (raw.value, planted.value, want)
    assert planted.value > raw.value + 10.0


@pytest.fixture(scope="module")
def k1():
    sig = TC._sine(-1.0)
    return TC._part("t1", sig, SimulatedDac(filter="sharp", noise_v=1e-6), fs=TC.T6_FS, periods=1, seed=3)


def test_k1_thdn_bound_carries_the_analyzers_harmonics(k1):
    raw = meas.run("checks.k1_analyzer", TC._inp({"t1": k1}, analyzer=_char(6, TC.T6_FS))).reading("k1Thdn:t1", "L")
    assert raw.bound is None and raw.standing.word == "verified", raw.standing
    h3 = raw.value + 9.0
    inp = TC._inp({"t1": k1}, analyzer=_char(6, TC.T6_FS, h3))
    planted = meas.run("checks.k1_analyzer", inp).reading("k1Thdn:t1", "L")
    assert planted.standing.word == "limited by the analyzer", planted.standing
    _check(raw, planted, h3, float(K._tone(k1, "L").line.freq), K._q(inp))


@pytest.fixture(scope="module")
def dsd_t0(tmp_path_factory):
    import dac.native as N
    import tests.test_dac_dsd_meas as TD
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    try:
        need_native("the compiled DSD modulator")
    except BaseException:
        mp.undo()
        raise
    part = TD.Player(TD._dac()).part("dsd:t0", TD._dsd("sine", 0.0, 1000.0))
    yield part, TD
    N.reset()
    mp.undo()


def _analyzer_word(st):
    # the stream's own may limit this figure as well [design 5.5]; the analyzer's standing is said beside it
    return st.word if st.word != "limited by the test signal" else st.text.split("Against the analyzer (")[1].split(")")[0]


@pytest.mark.parametrize("proc,key", [("dsd.s3_thdn", "thdn"), ("dsd.s2_highest", "thdnLevel:0")])
def test_dsd_thdn_bound_carries_the_analyzers_harmonics(dsd_t0, proc, key):
    part, TD = dsd_t0
    raw = meas.run(proc, TD._inp({"dsd:t0": part}, analyzer=_char(12, TD.FS))).reading(key, "L")
    assert raw.bound is None and _analyzer_word(raw.standing) == "verified", raw.standing
    h3 = raw.value + 9.0
    inp = TD._inp({"dsd:t0": part}, analyzer=_char(12, TD.FS, h3))
    planted = meas.run(proc, inp).reading(key, "L")
    assert _analyzer_word(planted.standing) == "limited by the analyzer", planted.standing
    _check(raw, planted, h3, float(D._tone(part, "L").line.freq), D._q(inp))
