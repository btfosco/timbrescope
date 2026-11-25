"""[AES17 6.5.2, 5.2.11]: what the undriven channel reads holds the analyzer's own feedthrough from its driven input as
well as its noise. A perfectly isolated DAC read through an analyzer that leaks -80 dB between its inputs reads
-80 dB; judged against the analyzer's shorted-input noise alone it would be verified. The characterisation holds no
feedthrough figure, so the margin is not judged and the reading departs by 5.2.11."""
import dataclasses

import pytest

import tests.test_dac_checks as TC
from dac import meas, signals
from dac.capture import Characterisation
from dac.model import spec
from dac.run import analyse_part
from dac.sim.dac import SimulatedDac

FEED_DB = -80.0
FS = 96000


def _part(drv):
    sig = signals.make(spec("sine", 48000, level=-20.0, freq=997.0, channels=drv, zero="dither"))
    dac = TC._played(sig, SimulatedDac(filter="sharp", noise_v=1e-7))
    cap = TC._cap(sig, dac, fs=FS, periods=1, noise_dbv=-150.0)
    k = 10.0 ** (FEED_DB / 20.0)
    cap = dataclasses.replace(cap, left=cap.left + k * cap.right, right=cap.right + k * cap.left)
    return analyse_part(f"xt:997:{drv}", sig, cap)


@pytest.mark.parametrize("drv", ["L", "R"])
def test_analyzer_feedthrough_never_verifies_crosstalk(drv):
    char = Characterisation(noise_dbv={f"6|{FS}": {"L": -150.0, "R": -150.0}}).to_json()
    res = meas.run("aes17.crosstalk", TC._inp({f"xt:997:{drv}": _part(drv)}, analyzer=char))
    und = "R" if drv == "L" else "L"
    for key in ("crosstalk:997", "crosstalkBand:997"):
        r = res.reading(key, und)
        assert r.value == pytest.approx(FEED_DB, abs=0.5), r
        assert r.standing.word == "not judged", (key, r.standing)
        assert any(d.startswith("AES17 5.2.11") for d in r.departures), r.departures
        assert not r.named.startswith("AES17"), r.named
