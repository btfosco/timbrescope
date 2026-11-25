"""A capture that reached the analyzer's full scale is read by none of AES17's remaining measurements
[design 7.2 item 1]: each gives a dash saying the analyzer's input was overloaded, as dac.meas.aes17, .spectra and
.checks do, and the overload test makes no rollover diagnosis [AES17 6.6.8] from the analyzer's own clipping."""
from dac.meas import aes17more as M
from dac.sim.dac import SimulatedDac

from test_dac_aes17_more import _get, _inp, _native_dir, _part, _readable, _sig  # noqa: F401

OVERLOADED = "the analyzer's input was overloaded on this capture"


def _overloaded(part):
    part.capture.overloaded = True
    return part


def test_overloaded_captures_give_reasoned_dashes_and_no_rollover_diagnosis():
    over = _overloaded(_part("over", _sig("sine", freq=997.0, level=-3.0), SimulatedDac(a3=8.0)))
    res = M.overload(_inp({"over": over}, l1_dbfs=-6.0, l2_v=1.0))
    _readable(res)
    assert all(r.is_dash and OVERLOADED in r.reason for r in res.readings), [(r.key, r.reason) for r in res.readings]
    assert "Rollover" not in res.summary and not any((res.record.get("overload") or {}).get("rollover", {}).values())

    mod = _overloaded(_part("pair:mod", _sig("pair", params={"name": "mod"}), SimulatedDac(a2=1e-3)))
    res = M.mod_dist(_inp({"pair:mod": mod}))
    _readable(res)
    assert all(r.is_dash and OVERLOADED in r.reason for r in res.readings)

    zero = _overloaded(_part("zero", _sig("zero", rate=48000), SimulatedDac(noise_v=1e-6), fs=192000, seconds=0.5))
    res = M.oob_noise(_inp({"zero": zero}))
    _readable(res)
    assert all(r.is_dash and OVERLOADED in r.reason for r in res.readings)
