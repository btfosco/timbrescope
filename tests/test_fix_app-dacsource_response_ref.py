"""[AES17 6.2.3]: the response is relative to the 997 Hz tone. A sweep that holds both 996 Hz and 997 Hz is normalised
to the 997 Hz point itself, not to the first point within the tolerance. Simulated DAC only."""
import math

import pytest

from dac import meas
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17 import _inp, _native_dir, _part, _sine  # noqa: F401  (the fixture builds in a temp folder)


def test_the_997_hz_point_is_the_reference_over_a_996_hz_neighbour():
    parts = {}
    for f, level in ((100.0, -20.0), (996.0, -26.0), (997.0, -20.0), (10000.0, -20.0)):
        name = f"f:{f:g}:-20"
        parts[name] = _part(name, _sine(48000, level=level, freq=f), SimulatedDac(filter="sharp", noise_v=2e-6))
    res = meas.run("aes17.response", _inp(parts))
    for ch in ("L", "R"):
        assert res.reading("response:997", ch).value == pytest.approx(0.0, abs=0.01)
        assert res.reading("response:996", ch).value == pytest.approx(-6.0, abs=0.05)
        assert res.reading("response:100", ch).value == pytest.approx(0.0, abs=0.05)


def test_without_997_hz_the_closest_point_in_tolerance_is_taken():
    parts = {}
    for f, level in ((996.2, -26.0), (997.5, -20.0), (10000.0, -20.0)):
        name = f"f:{f:g}:-20"
        parts[name] = _part(name, _sine(48000, level=level, freq=f), SimulatedDac(filter="sharp", noise_v=2e-6))
    res = meas.run("aes17.response", _inp(parts))
    assert res.reading("response:997.5", "L").value == pytest.approx(0.0, abs=0.01)
    assert res.reading("response:996.2", "L").value == pytest.approx(-20 * math.log10(2.0), abs=0.05)
