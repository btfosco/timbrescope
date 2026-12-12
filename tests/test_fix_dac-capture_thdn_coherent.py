"""A THD+N residual holds the analyzer's harmonics as well as its noise [AES17 5.2.11, Table 2; AES17 6.3.1; design
11.2]. Its own figure is its noise and every harmonic of its own in the band, beyond the tenth too ([design 2.2]: the
low-level term has harmonics to the tenth and beyond). Those harmonics add to the DAC's as vectors and may cancel them:

- one in band with no loopback figure leaves the analyzer's own unknown: never verified, and within the three-times
  margin "limited by the analyzer" with no "<" bound on the DAC's (it may be cancelling the DAC's harmonic);
- the residual's own level in dBV is the same residual, judged against the same in dBV, so its bound agrees with the
  ratio's.

A band with no harmonic in it (a 12 kHz tone, 20 kHz band) is the control: its noise bound stays at the reading.
PCM (6.3.1, its level sweep's dBV companion), K1 (ratio and level) and DSD S3. Simulated DAC and analyzer only."""
import math

import numpy as np
import pytest

from conftest import need_native

import tests.test_dac_aes17 as TA
import tests.test_dac_checks as TC
from dac import filters as F
from dac import meas
from dac.capture import Characterisation
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17 import _native_dir  # noqa: F401  (temp build folder)
from conftest import run_native_dir  # noqa: E402

TO_TENTH = tuple(range(2, 11))
WHOLE_BAND = tuple(range(2, 41))


def _tone_dbv(part, ch="L"):
    tone = max((lf for lf in part.split.lines[ch] if lf.line.role == "tone"), key=lambda lf: lf.amp_v)
    return 20.0 * math.log10(tone.amp_v / math.sqrt(2.0)), float(tone.line.freq)


def _char(part, noise_dbv, hs, dbc=-200.0, h3=None):
    """Noise at noise_dbv on the part's range and rate; the loopback harmonics hs at dbc (the third at h3 when
    given) at every distance under the range."""
    rng, fs = part.capture.input_range, part.capture.fs
    row = {str(h): (h3 if h == 3 and h3 is not None else dbc) for h in hs}
    harm = {f"{rng}|{u}": {"L": row, "R": row} for u in (0, 200)} if hs else {}
    return Characterisation(noise_dbv={f"{rng}|{fs}": {"L": noise_dbv, "R": noise_dbv}}, harmonics=harm).to_json()


def _no_bound_limited(r):
    assert r.standing.word == "limited by the analyzer", r.standing
    assert r.bound is None, (r.value, r.bound, r.standing.text)
    assert "not every harmonic" in r.standing.text, r.standing.text


# ---- PCM -------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def pcm():
    return TA._part("t1", TA._sine(48000, level=-1.0), SimulatedDac(filter="sharp", noise_v=2e-6), fs=192000)


def _pcm_plain(part, key="thdn", proc="aes17.thdn", name="t1"):
    r = meas.run(proc, TA._inp({name: part})).reading(key, "L")
    return r.value


def _near(part, plain_ratio):
    """The analyzer's noise 3 dB under the residual, as a level: within the three-times margin."""
    tone, _ = _tone_dbv(part)
    return tone + plain_ratio - 3.0


@pytest.mark.parametrize("hs", [(), tuple(h for h in WHOLE_BAND if h != 3)])
def test_pcm_thdn_gives_no_bound_with_a_harmonic_not_characterised(pcm, hs):
    plain = _pcm_plain(pcm)
    res = meas.run("aes17.thdn", TA._inp({"t1": pcm}, analyzer=_char(pcm, _near(pcm, plain), hs)))
    TA._readable(res)
    for key in ("thdn", "thdnRemovedBins"):
        _no_bound_limited(res.reading(key, "L"))
    # and far under the reading, with the third not characterised: not verified, not bounded
    far = meas.run("aes17.thdn", TA._inp({"t1": pcm}, analyzer=_char(pcm, -170.0, hs))).reading("thdn", "L")
    assert far.standing.word == "not judged" and far.bound is None, far.standing


def test_pcm_noise_only_band_keeps_its_bound():
    part = TA._part("t1", TA._sine(48000, level=-1.0, freq=12000.0), SimulatedDac(filter="sharp", noise_v=2e-6),
                    fs=192000)
    plain = _pcm_plain(part)
    r = meas.run("aes17.thdn", TA._inp({"t1": part}, analyzer=_char(part, _near(part, plain), ()))).reading("thdn",
                                                                                                              "L")
    assert r.standing.word == "limited by the analyzer" and r.bound == "<", r.standing
    assert r.value == pytest.approx(plain, abs=1e-9)


@pytest.mark.parametrize("hs,verified", [(TO_TENTH, False), (WHOLE_BAND, True)])
def test_pcm_thdn_counts_harmonics_beyond_the_tenth(pcm, hs, verified):
    r = meas.run("aes17.thdn", TA._inp({"t1": pcm}, analyzer=_char(pcm, -170.0, hs))).reading("thdn", "L")
    assert (r.standing.word == "verified") is verified, (hs, r.standing)


def test_pcm_residual_level_is_judged_with_the_analyzers_harmonics_and_agrees_with_the_ratio():
    """The residual -R dBV, the analyzer's noise 10 dB under it (noise alone would verify it) and its third harmonic in
    loopback 1 dB over it through the notch. Cancelled in opposite phase, the DAC's residual is its noise and a third
    as large as the analyzer's: the dBV bound must hold that, and agree with the ratio's bound."""
    part = TA._part("lvl:-1", TA._sine(48000, level=-1.0), SimulatedDac(filter="sharp", noise_v=2e-6), fs=192000)
    plain = meas.run("aes17.thdn_vs_level", TA._inp({"lvl:-1": part}))
    lvl0 = plain.reading("thdnLevelDbv:-1", "L").value
    tone, f0 = _tone_dbv(part)
    g3 = float(F.notch_response(F.Notch(f0, 3.0), np.array([3 * f0]))[0])
    h3_dbv = lvl0 + 1.0
    h3_dbc = h3_dbv - tone - 10.0 * math.log10(g3)
    char = _char(part, lvl0 - 10.0, WHOLE_BAND, h3=h3_dbc)
    res = meas.run("aes17.thdn_vs_level", TA._inp({"lvl:-1": part}, analyzer=char))
    lvl = res.reading("thdnLevelDbv:-1", "L")
    ratio = res.reading("thdnLevel:-1", "L")
    truth = 10.0 * math.log10(10 ** (lvl0 / 10) + 10 ** (h3_dbv / 10))
    assert lvl.standing.word != "verified", lvl.standing
    assert lvl.bound == "<" and lvl.value >= truth - 0.01, (lvl.value, truth, lvl.standing.text)
    assert ratio.bound == "<"
    total_dbv = lvl0 - plain.reading("thdnLevel:-1", "L").value
    assert lvl.value - ratio.value == pytest.approx(total_dbv, abs=0.01)


# ---- K1 --------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def k1():
    return TC._part("t1", TC._sine(-1.0), SimulatedDac(filter="sharp", noise_v=1e-6), fs=TC.T6_FS, periods=1, seed=3)


def test_k1_ratio_and_level_give_no_bound_with_a_harmonic_not_characterised(k1):
    plain = meas.run("checks.k1_analyzer", TC._inp({"t1": k1}))
    ratio0 = plain.reading("k1Thdn:t1", "L").value
    res = meas.run("checks.k1_analyzer", TC._inp({"t1": k1}, analyzer=_char(k1, _near(k1, ratio0), ())))
    _no_bound_limited(res.reading("k1Thdn:t1", "L"))
    _no_bound_limited(res.reading("k1Noise:t1", "L"))


@pytest.mark.parametrize("hs,verified", [(TO_TENTH, False), (WHOLE_BAND, True)])
def test_k1_thdn_counts_harmonics_beyond_the_tenth(k1, hs, verified):
    r = meas.run("checks.k1_analyzer", TC._inp({"t1": k1}, analyzer=_char(k1, -170.0, hs))).reading("k1Thdn:t1", "L")
    assert (r.standing.word == "verified") is verified, (hs, r.standing)


def test_k1_residual_level_holds_the_analyzers_third_harmonic(k1):
    """[the -99 dBV case]: a residual R dBV, the analyzer's noise R - 10 (noise alone verifies), its third 1 dB over R
    through the notch: not verified, and the bound holds R and the cancelled third summed as powers."""
    plain = meas.run("checks.k1_analyzer", TC._inp({"t1": k1}))
    lvl0 = plain.reading("k1Noise:t1", "L").value
    tone, f0 = _tone_dbv(k1)
    g3 = float(F.notch_response(F.Notch(f0, 3.0), np.array([3 * f0]))[0])
    h3_dbv = lvl0 + 1.0
    char = _char(k1, lvl0 - 10.0, WHOLE_BAND, h3=h3_dbv - tone - 10.0 * math.log10(g3))
    r = meas.run("checks.k1_analyzer", TC._inp({"t1": k1}, analyzer=char)).reading("k1Noise:t1", "L")
    truth = 10.0 * math.log10(10 ** (lvl0 / 10) + 10 ** (h3_dbv / 10))
    assert r.standing.word == "limited by the analyzer", r.standing
    assert r.bound == "<" and r.value >= truth - 0.01, (r.value, truth)


# ---- DSD S3 ----------------------------------------------------------------------------------------------------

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
    part = TD.Player(TD._dac(), noise_dbv=-80.0).part("dsd:t0", TD._dsd("sine", 0.0, 1000.0))
    yield part, TD
    N.reset()
    mp.undo()


def test_dsd_s3_gives_no_bound_with_a_harmonic_not_characterised(dsd_t0):
    part, TD = dsd_t0
    ratio0 = meas.run("dsd.s3_thdn", TD._inp({"dsd:t0": part})).reading("thdn", "L").value
    r = meas.run("dsd.s3_thdn", TD._inp({"dsd:t0": part}, analyzer=_char(part, _near(part, ratio0), ()))).reading(
        "thdn", "L")
    st = r.standing
    words = st.text if st.word == "limited by the test signal" else st.word
    assert "limited by the analyzer" in words and "not every harmonic" in st.text, st
    assert r.bound is None, (r.value, r.bound, st.text)


@pytest.mark.parametrize("hs,verified", [(TO_TENTH, False), (WHOLE_BAND, True)])
def test_dsd_s3_counts_harmonics_beyond_the_tenth(dsd_t0, hs, verified):
    part, TD = dsd_t0
    st = meas.run("dsd.s3_thdn", TD._inp({"dsd:t0": part}, analyzer=_char(part, -170.0, hs))).reading("thdn",
                                                                                                        "L").standing
    word = st.word if st.word != "limited by the test signal" else st.text.split("Against the analyzer (")[1].split(
        ")")[0]
    assert (word == "verified") is verified, (hs, st)
