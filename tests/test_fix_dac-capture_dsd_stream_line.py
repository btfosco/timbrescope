"""[design 5.5, 11.2]: a harmonic of the DSD test stream is a line, and it adds to the DAC's as a vector, as the
analyzer's does. A DAC harmonic may cancel the stream's, so an interval or bound on the DAC's takes the reading, the
analyzer in loopback and the stream's own line summed and differenced as amplitudes:

- above the floor, measured -115 dBc beside the analyzer's -112 and the stream's -110: the upper end is
  20 log10(10^(-115/20) + 10^(-112/20) + 10^(-110/20)) = -102.55 dBc;
- under the floor, a -105 dBc line of the stream's that the DAC cancels: the bound must reach -105 dBc.
Simulated DAC and analyzer only."""
import math

import pytest

from conftest import need_native

from dac import standing as S
from dac.capture import Characterisation
from dac.meas import aes17 as A17
from dac.model import Reading

from tests.test_dac_aes17 import _native_dir  # noqa: F401  (temp build folder)
from conftest import run_native_dir  # noqa: E402


def _sum(*dbs):
    return 20.0 * math.log10(sum(10.0 ** (d / 20.0) for d in dbs))


def test_above_the_floor_the_interval_takes_the_streams_line():
    r = Reading(key="h3", label="Harmonic 3", value=-115.0, unit="dBc", channel="L")
    j = S.judged(r, -112.0, -110.0, kind="harmonic")
    assert _sum(-115.0, -112.0, -110.0) == pytest.approx(-102.55, abs=0.005)
    hi = _sum(-115.0, -112.0, -110.0)
    assert j.interval is not None and j.interval[1] == pytest.approx(hi, abs=1e-9), j
    if j.bound == "<":
        assert j.value == pytest.approx(hi, abs=1e-9)
    assert j.standing.word == "limited by the test signal"


def test_a_stream_line_under_its_floor_still_widens_the_interval():
    r = Reading(key="h3", label="Harmonic 3", value=-115.0, unit="dBc", channel="L")
    j = S.judged(r, -120.0, None, kind="harmonic", signal_bound_db=-118.0)
    assert j.interval[1] == pytest.approx(_sum(-115.0, -120.0, -118.0), abs=1e-9)
    assert "under " in j.standing.text


def test_under_the_floor_the_bound_takes_the_streams_line():
    floor = 10.0 ** (-121.0 / 20.0)
    r = A17.under_noise_bound("h3", "Harmonic 3", "L", floor, -130.0, (), signal_dbc=-105.0)
    assert r.bound == "<" and r.value >= -105.0, r
    assert r.value == pytest.approx(_sum(-121.0, -130.0, -105.0), abs=1e-9)
    assert r.standing.word == "limited by the test signal", r.standing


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


def test_dsd_harmonic_under_the_floor_with_a_cancelled_stream_line(dsd_t0, monkeypatch):
    from dac import meas
    from dac.meas import dsd as D
    part, TD = dsd_t0
    real = D._stream_line_dbc

    def planted(stream, ch, f, f0, hi):
        if abs(f - 3.0 * f0) < 1.0:
            return -105.0, True                        # the stream's third as sent; the DAC's cancels it
        return real(stream, ch, f, f0, hi)

    monkeypatch.setattr(D, "_stream_line_dbc", planted)
    rng = part.capture.input_range
    rows = {c: {str(h): -130.0 for h in range(2, 41)} for c in "LR"}
    char = Characterisation(harmonics={f"{rng}|0": rows, f"{rng}|200": rows}).to_json()
    res = meas.run("dsd.s3_thdn", TD._inp({"dsd:t0": part}, analyzer=char))
    for c in "LR":
        r = res.reading("h3", c)
        assert r.bound == "<", r
        assert r.value >= -105.0, (c, r.value, r.standing.text)
