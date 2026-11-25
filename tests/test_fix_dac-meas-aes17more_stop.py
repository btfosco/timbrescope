"""The level sweeps' stops judged on the steps read [AES17 6.3.7, 6.4.5]: gain non-linearity goes down until the tone
is within 5 dB of the idle channel noise, so a step that established the stop and then turns to a dash (the clock's
gate) leaves the steps that stand short of it; low-level noise modulation's 10 dB steps are judged on the levels read
down to its stop, not on a level played after it."""
import dataclasses

import tests.test_dac_aes17_more as TM
from dac.meas import aes17 as A
from dac.meas import aes17more as M
from dac.sim.dac import SimulatedDac


def _lin_parts():
    noise_v = 10 ** (-83.2 / 20.0)
    parts = {}
    for i, db in enumerate(range(-5, -95, -5)):
        sig = TM._sig("sine", freq=997.0, level=float(db))
        parts[f"lin:{db}"] = TM._part(f"lin:{db}", sig, SimulatedDac(noise_v=noise_v, seed=i + 1))
    parts["zero"] = TM._part("zero", TM._sig("zero"), SimulatedDac(noise_v=noise_v, seed=99), seconds=1.0)
    return parts


def test_gain_nonlinearity_loses_its_stop_when_the_step_that_found_it_turns_to_a_dash():
    res = M.gain_nonlinearity(TM._inp(_lin_parts(), l1_dbfs=0.0))
    stop = res.record["gainNonlinearity"]["R"]["stopDb"]
    assert stop == -85.0, res.record["gainNonlinearity"]["R"]
    short = "AES17 6.3.7: the steps read end at −80 dB re L1"
    assert not any(d.startswith(short) for r in res.readings for d in r.departures)
    # the clock's gate shows the -85 dB step on the right as a dash: the steps left end at -80 dB, where the tone is
    # still more than 5 dB over the idle channel noise
    i = next(i for i, r in enumerate(res.readings) if r.key == "gainNonlinearity:-85" and r.channel == "R")
    res.readings[i] = dataclasses.replace(res.readings[i], value=None, reason="shown as a dash by the clock's gate")
    A.sweep_coverage_departures(res)
    for key in ("gainNonlinearity:-5", "gainNonlinearity:-80", "gainNonlinearity"):
        deps = TM._get(res, key, "R").departures
        assert sum(d.startswith(short) for d in deps) == 1, (key, deps)
        assert not any(d.startswith(short) for d in TM._get(res, key, "L").departures), key
    # judged again, the words stand once
    A.sweep_coverage_departures(res)
    assert sum(d.startswith(short) for d in TM._get(res, "gainNonlinearity", "R").departures) == 1


def test_noise_mod_low_judges_its_steps_on_the_levels_read_down_to_the_stop():
    # the noisy DAC of tests.test_dac_aes17_more: -70 dB re L1 is the first level whose tone is under the idle channel
    # noise, where [AES17 6.4.5] stops; a level played after it, 20 dB lower, is not read and is no step of the clause
    noise_v = 1e-3
    parts = {f"lowmod:{db}": TM._part(f"lowmod:{db}", TM._sig("sine", freq=41.0, level=float(db)),
                                      SimulatedDac(noise_v=noise_v, seed=i + 1), fs=192000, seed=i + 1,
                                      noise_dbv=-140.0)
             for i, db in enumerate((-40, -50, -60, -70, -90))}
    parts["zero"] = TM._part("zero", TM._sig("zero"), SimulatedDac(noise_v=noise_v, seed=9), fs=192000, seconds=1.0,
                             noise_dbv=-140.0)
    cz = TM._noise_cz(parts, -140.0).to_json()
    res = M.noise_mod_low(TM._inp(parts, l1_dbfs=0.0, analyzer=cz))
    for ch in "LR":
        assert res.record["noiseModLow"][ch]["levelsReadDb"] == [-40, -50, -60, -70]
        for key in ("noiseModLow", "noiseModLow:1000"):
            r = TM._get(res, key, ch)
            assert not any("steps of up to" in d for d in r.departures), (key, r.departures)
            assert r.named == "AES17 6.4.5", (key, r.departures)
