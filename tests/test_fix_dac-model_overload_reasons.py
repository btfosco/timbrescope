"""Where a reading is withheld because the analyzer's input was overloaded, the overload is the reason it gives
[design 7.2 item 1; AES17 6.3.6, 6.6.8]: when every candidate part of gain stability or low-level noise modulation was
overloaded, and when digital zero was played but overloaded (it was played: the idle channel noise is withheld for the
overload, never said to be unplayed)."""
from dac.meas import aes17more as M
from dac.sim.dac import SimulatedDac

from test_dac_aes17_more import _inp, _native_dir, _part, _sig  # noqa: F401

OVERLOADED = "the analyzer's input was overloaded on this capture"


def _overloaded(part):
    part.capture.overloaded = True
    return part


def test_gain_stability_with_every_part_overloaded_says_so():
    sig = _sig("sine", freq=997.0, level=-6.0)
    parts = {f"stab:{i}": _overloaded(_part(f"stab:{i}", sig, SimulatedDac(seed=i + 1), meta={"atS": 60.0 * i}))
             for i in range(2)}
    res = M.gain_stability(_inp(parts))
    r = res.reading("gainStability")
    assert r.is_dash and OVERLOADED in r.reason, r.reason


def test_noise_mod_low_with_every_part_overloaded_says_so():
    sig = _sig("sine", freq=41.0, level=-40.0)
    parts = {"lowmod:-40": _overloaded(_part("lowmod:-40", sig, SimulatedDac(seed=3)))}
    res = M.noise_mod_low(_inp(parts))
    r = res.reading("noiseModLow")
    assert r.is_dash and OVERLOADED in r.reason, r.reason


def test_overloaded_digital_zero_is_not_said_to_be_unplayed():
    noise_v = 10 ** (-83.2 / 20.0)
    parts = {}
    for i, db in enumerate(range(-5, -30, -5)):
        sig = _sig("sine", freq=997.0, level=float(db))
        parts[f"lin:{db}"] = _part(f"lin:{db}", sig, SimulatedDac(noise_v=noise_v, seed=i + 1))
    parts["zero"] = _overloaded(_part("zero", _sig("zero"), SimulatedDac(noise_v=noise_v, seed=99), seconds=1.0))
    res = M.gain_nonlinearity(_inp(parts, l1_dbfs=0.0))
    for ch in "LR":
        r = res.reading("gainNonlinearity", ch)
        words = list(r.notes) + list(r.departures)
        assert not any("digital zero was not played" in w for w in words), words
        assert any("digital zero was played, but " + OVERLOADED in w for w in words), words


def test_noise_mod_low_says_why_an_overloaded_zero_could_not_be_read():
    parts = {}
    for i, db in enumerate((-40, -50)):
        sig = _sig("sine", freq=41.0, level=float(db))
        parts[f"lowmod:{db}"] = _part(f"lowmod:{db}", sig, SimulatedDac(noise_v=1e-5, seed=i + 1))
    parts["zero"] = _overloaded(_part("zero", _sig("zero"), SimulatedDac(noise_v=1e-5, seed=99), seconds=1.0))
    res = M.noise_mod_low(_inp(parts))
    r = res.reading("noiseModLow", "L")
    words = list(r.notes) + list(r.departures)
    assert any("digital zero was played, but " + OVERLOADED in w for w in words), words
