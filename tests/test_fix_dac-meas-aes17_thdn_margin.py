"""[AES17 5.2.11, Table 2]: the analyzer's accuracy in THD+N is its noise and its distortion together. Its noise alone
never earns a three-times margin: a harmonic in band whose loopback figure is not known leaves the analyzer's own
THD+N unknown, so the reading is not judged and departs by 5.2.11. Every harmonic in the band counts, beyond the tenth
too. PCM (6.3.1 and its sweep), DSD (S3) and K1 alike."""
import pytest

from conftest import need_native

import tests.test_dac_aes17 as TA
import tests.test_dac_checks as TC
from dac import meas
from dac.capture import Characterisation
from dac.sim.dac import SimulatedDac
from conftest import run_native_dir  # noqa: E402

ALL = tuple(range(2, 41))                   # every harmonic in the band: 2 to 20 of 997 Hz in 20 kHz


def _rows(hs, dbc=-160.0):
    return {"L": {str(h): dbc for h in hs}, "R": {str(h): dbc for h in hs}}


def _char(rng, fs, hs):
    """Noise far under the DAC's; loopback harmonics hs known on the range at every distance under it."""
    harm = {f"{rng}|0": _rows(hs), f"{rng}|200": _rows(hs)} if hs else {}
    return Characterisation(noise_dbv={f"{rng}|{fs}": {"L": -150.0, "R": -150.0}}, harmonics=harm).to_json()


@pytest.fixture(scope="module")
def t1():
    return TA._part("t1", TA._sine(48000, level=-1.0), SimulatedDac(filter="sharp", noise_v=2e-6), fs=192000)


@pytest.mark.parametrize("hs,verified", [((), False), (ALL[1:], False), (ALL, True)])
def test_pcm_thdn_verifies_only_with_the_analyzers_harmonics_known(t1, hs, verified):
    res = meas.run("aes17.thdn", TA._inp({"t1": t1}, analyzer=_char(18, 192000, hs)))
    for key in ("thdn", "thdnRemovedBins"):
        r = res.reading(key, "L")
        assert (r.standing.word == "verified") is verified, (hs, key, r.standing)
        if not verified:
            assert r.standing.word == "not judged", r.standing
    r = res.reading("thdn", "L")
    if verified:
        assert r.named == "AES17 6.3.1"
    else:
        assert not r.named.startswith("AES17") and any(d.startswith("AES17 5.2.11") for d in r.departures)


def test_pcm_sweep_point_is_not_verified_on_noise_alone(t1):
    import dataclasses
    p = dataclasses.replace(t1, name="f:997:-1")
    res = meas.run("aes17.thdn_vs_freq", TA._inp({"f:997:-1": p}, analyzer=_char(18, 192000, ())))
    r = res.reading("thdn:997:-1", "L")
    assert r.standing.word == "not judged", r.standing
    ok = meas.run("aes17.thdn_vs_freq", TA._inp({"f:997:-1": p}, analyzer=_char(18, 192000, ALL)))
    assert ok.reading("thdn:997:-1", "L").standing.word == "verified"


@pytest.fixture(scope="module")
def k1():
    sig = TC._sine(-1.0)
    return TC._part("t1", sig, SimulatedDac(filter="sharp", noise_v=1e-6), fs=TC.T6_FS, periods=1, seed=3)


@pytest.mark.parametrize("hs,verified", [((), False), (ALL[1:], False), (ALL, True)])
def test_k1_thdn_verifies_only_with_the_analyzers_harmonics_known(k1, hs, verified):
    res = meas.run("checks.k1_analyzer", TC._inp({"t1": k1}, analyzer=_char(6, TC.T6_FS, hs)))
    r = res.reading("k1Thdn:t1", "L")
    assert (r.standing.word == "verified") is verified, (hs, r.standing)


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


@pytest.mark.parametrize("hs,verified", [((), False), (ALL[1:], False), (ALL, True)])
def test_dsd_s3_thdn_verifies_only_with_the_analyzers_harmonics_known(dsd_t0, hs, verified):
    part, TD = dsd_t0
    res = meas.run("dsd.s3_thdn", TD._inp({"dsd:t0": part}, analyzer=_char(12, TD.FS, hs)))
    r = res.reading("thdn", "L")
    # the stream's own may limit this figure as well [design 5.5]; the analyzer's standing is said beside it
    st = r.standing
    word = st.word if st.word != "limited by the test signal" else st.text.split("Against the analyzer (")[1].split(")")[0]
    assert (word == "verified") is verified, (hs, st)
