"""[AES17 5.2.11, 5.2.4; design 7.5]: gain matching (6.2.4) and inter-channel phase (6.2.7) read without the cable swap
hold the analyzer's own difference between its inputs. A characterised difference is only printed beside, never taken
out, so its presence does not make the reading accurate: the reading departs and is not under the clause's name.
Matched DAC channels read through biased analyzer inputs."""
import pytest

import tests.test_dac_aes17 as TA
from dac import meas
from dac.sim.dac import SimulatedDac

PLANT = {"gain_left_db": 0.1, "delay_right": 1}


@pytest.fixture(scope="module")
def t20():
    return TA._part("t20", TA._sine(48000, level=-20.0), SimulatedDac(filter="sharp", noise_v=2e-6), **PLANT)


def test_unswapped_gain_matching_departs_even_when_characterised(t20):
    char = TA._char(channel_diff={"levelDb": 0.1})
    r = meas.run("aes17.gain_matching", TA._inp({"t20": t20}, analyzer=char)).reading("gainMatching")
    assert r.value == pytest.approx(0.1, abs=0.01)                 # the analyzer's bias, read as the DAC's
    assert any(d.startswith("AES17 5.2.11") for d in r.departures), r.departures
    assert not r.named.startswith("AES17"), r.named


def test_unswapped_phase_departs_even_when_characterised(t20):
    own = 360.0 * 997.0 / 48000.0
    char = TA._char(channel_diff={"phaseDeg": {"997": own}})
    r = meas.run("aes17.phase_between", TA._inp({"t20": t20}, analyzer=char)).reading("phaseBetween:997")
    assert r.value == pytest.approx(own, abs=0.05)
    assert any(d.startswith("AES17 5.2.4") for d in r.departures), r.departures
    assert not r.named.startswith("AES17"), r.named
