"""[AES17 6.3.1; design 11.2]: a THD+N residual holds harmonics as well as noise. The analyzer's own harmonic adds to
the DAC's as a vector and may cancel it, so a bound read off the residual alone does not hold the DAC's figure. Planted
here: a DAC whose output shows no harmonic over its noise, read by an analyzer whose own third harmonic in loopback is
-80 dBc (its others in band characterised, far under). The two cancel, so the DAC's third harmonic is -80 dBc; any bound
reported must hold that. With the analyzer's harmonics not characterised no bound rests on its noise alone.
Simulated DAC only."""
import math

import numpy as np
import pytest

from dac import filters as F
from dac import meas
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17 import _char, _inp, _native_dir, _part, _sine  # noqa: F401  (temp build folder)

H3_DBC = -80.0


def _setup():
    part = _part("t1", _sine(48000, level=-1.0), SimulatedDac(filter="sharp", noise_v=2e-6), fs=192000)
    plain = meas.run("aes17.thdn", _inp({"t1": part})).reading("thdn", "L")
    amp = part.split.lines["L"][0].amp_v
    tone_dbv = 20 * math.log10(amp / math.sqrt(2))
    rng = part.capture.input_range
    row = {str(h): (H3_DBC if h == 3 else -200.0) for h in range(2, 41)}
    harm = {f"{rng}|{u}": {"L": row, "R": row} for u in (0.0, 10.0, 20.0, 30.0, 40.0)}
    # the analyzer's own noise 12 dB under the reading's residual: the noise alone would verify it, the harmonic not
    noise = tone_dbv + plain.value - 12.0
    char = _char(noise_dbv={f"{rng}|{part.capture.fs}": {"L": noise, "R": noise}}, harmonics=harm)
    return part, plain, char, amp


def test_a_bound_holds_the_dacs_residual_when_the_harmonics_cancel():
    part, plain, char, amp = _setup()
    assert plain.value < -100.0                       # the residual is the noise alone
    r = meas.run("aes17.thdn", _inp({"t1": part}, analyzer=char)).reading("thdn", "L")
    f0 = part.split.lines["L"][0].line.freq
    g3 = float(F.notch_response(F.Notch(f0, 3.0), np.array([3 * f0]))[0])
    total = 10 ** (plain.value / 10)                  # the residual over the total, as a power ratio
    truth = 10 * math.log10(total + 10 ** (H3_DBC / 10) * g3)
    assert r.standing.word != "verified", r.standing
    if r.bound == "<":
        assert r.value >= truth - 0.01, (r.value, truth, r.standing.text)
    else:
        assert r.interval is not None and r.interval[1] >= truth - 0.01, r


def test_with_no_harmonics_in_loopback_no_bound_rests_on_the_noise_alone():
    part, plain, _, _ = _setup()
    rng = part.capture.input_range
    tone_dbv = 20 * math.log10(part.split.lines["L"][0].amp_v / math.sqrt(2))
    noise = tone_dbv + plain.value - 3.0
    char = _char(noise_dbv={f"{rng}|{part.capture.fs}": {"L": noise, "R": noise}})
    r = meas.run("aes17.thdn", _inp({"t1": part}, analyzer=char)).reading("thdn", "L")
    # the analyzer's harmonics not characterised: they may cancel the DAC's, so the reading is limited and unbounded
    assert r.standing.word == "limited by the analyzer" and r.bound is None, r.standing
    assert "not every harmonic" in r.standing.text
    assert r.value == pytest.approx(plain.value, abs=1e-9)
