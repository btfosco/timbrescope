"""[design 5.5, 11.2]: the DAC's harmonic is the reading less the analyzer's and the test signal's lines, as vectors at
unknown phases. For terms whose amplitudes lie in [l_i, u_i] (an exact one: l = u; one known only as under a limit, a
floor or a line not seen over its floor: l = 0) the sum lies between max(0, max_i(l_i - sum of the other u_j)) and
the sum of every u. A term known only as under a limit widens the top and lowers the bottom, and never raises the
bottom: the term may be nought.

- above the floor, -115 dBc read beside the analyzer's -120 and a stream line under -105: 1.778 + 1 < 5.623 (x 1e-6),
  so nothing keeps the DAC's from nought; the old arithmetic gave a floor of -110.92 dBc;
- under the floor -121 beside the analyzer's -130 and a stream line under -105: likewise from nought;
- under the floor -110 beside the analyzer's -130: from nought (the reading may be nought); beside -100: from
  20 log10(1e-5 - 10^(-110/20)) = -103.30 dBc, the analyzer's less the floor;
- a reading 15 dB clear of the analyzer's own (-115 against -130) beside a stream line known only as under -105 is not
  shown three times clear of the test signal: never "verified", and its interval runs to the sum of all three;
- a stream line that could not be read at all bounds nothing.
Simulated DAC and analyzer only."""
import math

import pytest

from conftest import need_native

from dac import standing as S
from dac.meas import aes17 as A17
from dac.model import Reading

from tests.test_dac_aes17 import _native_dir  # noqa: F401  (temp build folder)
from conftest import run_native_dir  # noqa: E402


def _sum(*dbs):
    return 20.0 * math.log10(sum(10.0 ** (d / 20.0) for d in dbs))


def _r(v=-115.0):
    return Reading(key="h3", label="Harmonic 3", value=v, unit="dBc", channel="L")


def test_the_arithmetic():
    assert 20 * math.log10(2 * 10 ** (-105 / 20) - sum(10 ** (d / 20) for d in (-115, -120, -105))) == \
        pytest.approx(-110.92, abs=0.005)
    assert 20 * math.log10(1e-5 - 10 ** (-110 / 20)) == pytest.approx(-103.30, abs=0.005)


def test_an_unseen_stream_bound_never_raises_the_bottom_above_the_floor():
    j = S.judged(_r(), -120.0, None, kind="harmonic", signal_bound_db=-105.0)
    assert j.interval is not None
    assert j.interval[0] == -math.inf, j.interval
    assert j.interval[1] == pytest.approx(_sum(-115.0, -120.0, -105.0), abs=1e-9)


def test_an_unseen_stream_bound_never_raises_the_bottom_under_the_floor():
    r = A17.under_noise_bound("h3", "Harmonic 3", "L", 10.0 ** (-121.0 / 20.0), -130.0, (), signal_dbc=-105.0,
                              signal_seen=False)
    assert r.bound == "<" and r.value == pytest.approx(_sum(-121.0, -130.0, -105.0), abs=1e-9)
    assert r.interval[0] == -math.inf, r.interval


@pytest.mark.parametrize("own,lo", [(-130.0, -math.inf), (-100.0, -103.30)])
def test_the_floor_is_a_limit_on_the_reading_not_its_size(own, lo):
    r = A17.under_noise_bound("h3", "Harmonic 3", "L", 10.0 ** (-110.0 / 20.0), own, ())
    assert r.interval[1] == pytest.approx(_sum(-110.0, own), abs=1e-9)
    # the arithmetic's low end, as before (the floor a limit, never a size)
    got = S.interval(-110.0, own, under=(True, False))[0]
    assert got == -math.inf if lo == -math.inf else got == pytest.approx(lo, abs=0.005)
    # but a reading that stands as "a bound" keeps no lower end, stored or exported: only its upper end is said
    assert r.standing.word == "bound" and r.interval[0] == -math.inf, r.interval


def test_a_seen_stream_line_is_still_exact():
    # the signal's line seen at -105: an exact term, the largest, so the DAC's is at least -105 less the rest
    j = S.judged(_r(), -120.0, -105.0, kind="harmonic")
    want = 20 * math.log10(2 * 10 ** (-105 / 20) - sum(10 ** (d / 20) for d in (-115, -120, -105)))
    assert j.interval[0] == pytest.approx(want, abs=1e-9)


def test_an_unseen_stream_bound_over_the_reading_keeps_it_from_verified():
    j = S.judged(_r(), -130.0, None, kind="harmonic", signal_bound_db=-105.0)
    assert j.standing.word == "limited by the test signal", j.standing
    assert "under" in j.standing.text
    assert j.interval is not None and j.interval[0] == -math.inf
    assert j.interval[1] == pytest.approx(_sum(-115.0, -130.0, -105.0), abs=1e-9)
    # an unseen bound well under the reading still lets it be verified
    ok = S.judged(_r(), -130.0, None, kind="harmonic", signal_bound_db=-140.0)
    assert ok.standing.word == "verified", ok.standing


def test_under_the_floor_without_the_analyzer_a_stream_line_still_limits():
    r = A17.under_noise_bound("h3", "Harmonic 3", "L", 10.0 ** (-121.0 / 20.0), None, (), signal_dbc=-105.0)
    assert r.standing.word == "limited by the test signal", r.standing
    assert "not known" in r.standing.text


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


def test_a_stream_line_that_could_not_be_read_bounds_nothing(dsd_t0, monkeypatch):
    from dac import meas
    from dac.capture import Characterisation
    from dac.meas import dsd as D
    part, TD = dsd_t0
    real = D._stream_line_dbc

    def planted(stream, ch, f, f0, hi):
        if abs(f - 3.0 * f0) < 1.0:
            return None, False                         # the stream's third could not be read
        return real(stream, ch, f, f0, hi)

    monkeypatch.setattr(D, "_stream_line_dbc", planted)
    rng = part.capture.input_range
    rows = {c: {str(h): -170.0 for h in range(2, 41)} for c in "LR"}
    char = Characterisation(harmonics={f"{rng}|0": rows, f"{rng}|200": rows}).to_json()
    res = meas.run("dsd.s3_thdn", TD._inp({"dsd:t0": part}, analyzer=char))
    for c in "LR":
        r = res.reading("h3", c)
        assert r.standing.word == "not judged", (c, r.standing)
        assert r.interval is None, r
