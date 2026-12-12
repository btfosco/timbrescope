"""Each graph point that is a reading names that reading where the series is built, in every procedure module
[design 8.4; design 11.2].

The analysis sets such a point from its own reading as the clock's gate left it (a dash a gap, a bound with its sign);
a series that names no keys is matched by value, and two equal-valued points then both take the first reading of that
value. The keys are a declared field of dac.model.Series, so they survive dataclasses.replace."""
import dataclasses
import os

import pytest

import tests.test_dac_aes17_more as TM
import tests.test_dac_beyond_lowlevel as TL
import tests.test_dac_beyond_spectra as TS
import tests.test_dac_checks as TC
import tests.test_dac_dsd_meas as TD
from app import dacanalyse as DA
from dac import meas as MEAS
from dac import model as M
from dac.meas import aes17 as A17
from dac.meas import aes17more as AM
from dac.meas import lowlevel as LL
from dac.sim.dac import SimulatedDac
from tests.test_dac_checks import k2_parts  # noqa: F401  (a fixture)
from tests.test_dac_dsd_meas import native  # noqa: F401  (a fixture)
from conftest import run_native_dir  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    old = os.environ.get("TIMBRESCOPE_NATIVE_DIR")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = run_native_dir()
    yield
    if old is None:
        os.environ.pop("TIMBRESCOPE_NATIVE_DIR", None)
    else:
        os.environ["TIMBRESCOPE_NATIVE_DIR"] = old


def test_the_keys_are_a_field_and_survive_replace():
    s = A17.linked(M.Series("a:L", "A", "v", [1.0, 2.0], [-1.0, -1.0], "step", "dB", channel="L"), ["a:1", None])
    assert "reading_keys" in {f.name for f in dataclasses.fields(M.Series)}
    assert dataclasses.replace(s, label="B").reading_keys == ["a:1", None]
    assert "readingKeys" not in s.to_json() and "reading_keys" not in s.to_json()


def _linked(res, prefix):
    """The series whose key starts with prefix, each linked: a key (or None) for every point, every key a reading on
    the series' channel whose value the point draws."""
    got = [s for s in res.series if s.key.startswith(prefix)]
    assert got, (prefix, [s.key for s in res.series])
    for s in got:
        keys = s.reading_keys
        assert keys is not None and len(keys) == len(s.x), (s.key, keys)
        for k, y in zip(keys, s.y):
            if k is None:
                continue
            r = res.reading(k, s.channel)
            assert r is not None and r.channel == s.channel, (s.key, k)
            if y is not None and not r.is_dash and r.bound is None:
                assert y == pytest.approx(r.value), (s.key, k, y, r.value)
    return got


def _equal_points_gate_their_own(res, s):
    """Two of s's points made equal, as are their readings; the gate dashes the second's reading only: only that point
    becomes a gap."""
    idx = [i for i, (k, y) in enumerate(zip(s.reading_keys, s.y)) if k is not None and y is not None]
    assert len(idx) >= 2, s.key
    i, j = idx[0], idx[1]
    at = {(r.key, r.channel): n for n, r in enumerate(res.readings)}
    ri, rj = at[(s.reading_keys[i], s.channel)], at[(s.reading_keys[j], s.channel)]
    v = -77.0
    before = list(res.readings)
    before[ri] = dataclasses.replace(before[ri], value=v, bound=None)
    before[rj] = dataclasses.replace(before[rj], value=v, bound=None)
    after = list(before)
    after[rj] = M.dash(before[rj].key, before[rj].label, before[rj].unit, "gated", channel=before[rj].channel)
    s.y = list(s.y)
    s.y[i] = s.y[j] = v
    res.readings = after
    DA._finish_series(res, before, {})
    assert s.y[i] == pytest.approx(v) and s.y[j] is None, (s.key, s.y)


def test_aes17more_gain_nonlinearity_points_name_their_readings():
    noise_v = 10 ** (-83.2 / 20.0)
    parts = {}
    for i, db in enumerate(range(-5, -40, -5)):
        sig = TM._sig("sine", freq=997.0, level=float(db))
        parts[f"lin:{db}"] = TM._part(f"lin:{db}", sig, SimulatedDac(noise_v=noise_v, seed=i + 1))
    res = AM.gain_nonlinearity(TM._inp(parts, l1_dbfs=0.0))
    s = _linked(res, "gainNonlinearity:")[0]
    _equal_points_gate_their_own(res, s)


def test_lowlevel_staircase_points_name_their_readings():
    sc = TL._sig("staircase", bits=16, params={"record_s": 1.4, "half_period_frames": 24})
    res = LL.x7_staircase(TL._inp({"staircase": TL._part("staircase", sc, SimulatedDac())}))
    s = _linked(res, "staircase:L")[0]
    _equal_points_gate_their_own(res, s)


def test_spectra_x4_points_name_their_readings():
    parts = {}
    for db in (0, -20, -40):
        sig = TS._sig("sine", freq=1000.0, level=float(db))
        parts[f"lvl:{db}"] = TS._part(f"lvl:{db}", sig, SimulatedDac(noise_v=1e-5, a3=1e-4), fs=48000)
    res = MEAS.run("spectra.x4_parts", TS._inp(parts))
    _linked(res, "x4:")
    s = next(x for x in res.series if x.key == "x4:thdnInParts:L")
    _equal_points_gate_their_own(res, s)


def test_checks_k2_points_name_their_readings(k2_parts):  # noqa: F811
    _, differs = k2_parts
    res = MEAS.run("checks.k2_ranges", TC._inp({"t1": differs}))
    _linked(res, "k2Diff:")


def test_dsd_response_points_name_their_readings(native):  # noqa: F811
    pl = TD.Player(TD._dac())
    parts = {f"dsd:f:{f}": pl.part(f"dsd:f:{f}", TD._dsd("sine", -20.0, float(f))) for f in (1000, 20000)}
    res = MEAS.run("dsd.s7_response", TD._inp(parts))
    s = _linked(res, "response:L")[0]
    _equal_points_gate_their_own(res, s)


def test_a_point_that_is_no_reading_is_never_taken_for_one():
    """The tone level re the first, at each offset, is no reading; the spread across them is, and the last point
    equals it when the first is the lowest: it stays as drawn when the gate dashes the spread."""
    offs = (0, 4194303.5)
    parts = {f"offset:{o}": TL._part(f"offset:{o}", TL._sig("offset-tone", freq=1000.0, params={"offset_lsb": o}),
                                     SimulatedDac(a2=0.01)) for o in offs}
    res = LL.x8_offset(TL._inp(parts))
    s = next(x for x in res.series if x.key == "offsetTone:L")
    at = {(r.key, r.channel): n for n, r in enumerate(res.readings)}
    k = at[("offsetToneSpread", "L")]
    assert s.y[-1] == res.readings[k].value > 0.0, (s.y, res.readings[k].value)
    before = list(res.readings)
    res.readings[k] = M.dash("offsetToneSpread", before[k].label, before[k].unit, "gated", channel="L")
    drawn = list(s.y)
    DA._finish_series(res, before, {})
    assert s.y == drawn, (s.y, drawn)
