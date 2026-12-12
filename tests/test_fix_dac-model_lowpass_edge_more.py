"""[AES17 5.2.5]: the standard low-pass is flat within ±0.1 dB from 20 Hz to the band-edge, both ends included. The
readings left that summed its band with the plain sum, which reads a line at an end at about half its power, now read
it whole: the reference level of the image products [AES17 6.6.7] and the THD+N of overload [AES17 6.6.8]. K5's
time-domain chain reads such a line as the band sums do (its FIR band limit flat through both ends, not half way down
in amplitude at them), and the DSD stream's own figures beside the readings sum their band as the readings do.
Simulated DAC only."""
import math

import pytest

from conftest import need_native

import dac.native as N
from dac import filters as F
from dac import signals
from dac.dsd.render import render
from dac.meas import aes17more as AM
from dac.meas import checks as K
from dac.meas import dsd as D
from dac.model import spec
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17 import _inp, _native_dir, _part  # noqa: F401  (the fixture builds in a temp folder)
from conftest import run_native_dir  # noqa: E402

FS = 192000
FULL_V = 2.0
EDGE = F.LOWPASS_EDGE_HZ
TOL = F.LOWPASS_FLAT_DB


def _db(x):
    return 10.0 * math.log10(x)


def _p(dbfs):
    return (FULL_V * 10.0 ** (dbfs / 20.0)) ** 2


def _dac(idle_hz=EDGE, idle_dbfs=-60.0, seed=1):
    return SimulatedDac(filter="sharp", noise_v=1e-7, full_scale_v=FULL_V, seed=seed,
                        idle_tone={"base_hz": idle_hz, "dbfs": idle_dbfs})


def _tone(name, level, dac, freq=997.0):
    return _part(name, signals.make(spec("sine", 48000, bits=24, level=level, freq=freq)), dac, fs=FS,
                 noise_dbv=-150.0)


def test_overload_thdn_reads_a_line_at_the_band_edge_whole():
    part = _tone("over", -7.0, _dac(idle_dbfs=-20.0))
    res = AM.overload(_inp({"over": part}, l1=-10.0))
    want = _db(_p(-20.0) / (_p(-7.0) + _p(-20.0)))
    for ch in ("L", "R"):
        assert res.reading("overloadThdn", ch).value == pytest.approx(want, abs=TOL), ch


def test_the_image_reference_reads_a_line_at_the_band_edge_whole():
    """The same sweep against two references alike but for where their strong line lies: at the band-edge and just
    inside it. Both lines lie in the standard low-pass's passband, so the reference reads them alike."""
    sweep = {f"image:{f}": _tone(f"image:{f}", -20.0, SimulatedDac(filter="sharp", noise_v=1e-7, full_scale_v=FULL_V),
                                 freq=float(f)) for f in (8000, 16000)}
    got = {}
    for at in (EDGE, 19000.0):
        parts = dict(sweep, t20=_tone("t20", -20.0, _dac(idle_hz=at, idle_dbfs=-20.0)))
        got[at] = AM.images(_inp(parts))
    for ch in ("L", "R"):
        for f in (8000, 16000):
            a, b = got[EDGE].reading(f"images:{f}", ch), got[19000.0].reading(f"images:{f}", ch)
            assert a.value == pytest.approx(b.value, abs=TOL), (ch, f, a.value, b.value)


def test_k5_chain_reads_a_line_at_the_band_edge_as_the_band_sums_do():
    part = _part("zero", signals.make(spec("zero", 48000, bits=24, zero="dither")), _dac(idle_dbfs=-80.0), fs=FS,
                 noise_dbv=-150.0)
    f = K._k5_figures(_inp({"zero": part}), "zero", part, "L")[0]
    assert f["chain"] == pytest.approx(f["bands"], abs=K.CHAIN_AGREE_DB), (f["chain"], f["bands"])


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    try:
        need_native("the compiled DSD modulator")
    except BaseException:
        mp.undo()
        raise
    yield
    N.reset()
    mp.undo()


def _dsd(freq, kind="sine"):
    return render(spec(kind, 2822400, bits=1, fmt="dsd", level=-20.0, freq=freq, profile="quiet", seed=1),
                  seconds=0.5)


def test_the_dsd_streams_own_noise_reads_a_line_at_the_band_edge_whole(native):
    at_edge = D._stream_noise_db_sacd(_dsd(EDGE), "L", D.LOW_HZ, EDGE)
    inside = D._stream_noise_db_sacd(_dsd(19000.0), "L", D.LOW_HZ, EDGE)
    assert at_edge == pytest.approx(inside, abs=TOL), (at_edge, inside)


def test_the_dsd_streams_own_thdn_reads_a_line_at_the_band_edge_whole(native):
    """A tone and its second harmonic at equal amplitudes, the notch at the tone: with the harmonic on the band-edge
    (10 kHz and 20 kHz) the stream's THD+N reads as with it just inside (9.5 and 19 kHz); the notch's response at twice
    its frequency is the same for both."""
    q = 3.0
    at_edge = D._stream_thdn_db(_dsd(10000.0, "polarity-two-tone"), "L", 10000.0, EDGE, F.Notch(10000.0, q))
    inside = D._stream_thdn_db(_dsd(9500.0, "polarity-two-tone"), "L", 9500.0, EDGE, F.Notch(9500.0, q))
    assert at_edge is not None and inside is not None
    assert at_edge == pytest.approx(inside, abs=TOL), (at_edge, inside)
