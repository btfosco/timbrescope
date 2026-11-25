"""K1's THD+N and its residual's level take the analyzer's own harmonics as THD+N does [design 2.2, 7.6]: the
characterisation reads orders 2 to 20, so a band holding orders above 20 (a tone under about 950 Hz in a 20 kHz band)
cannot have figures for them by design; they are taken as negligible and a note on the reading says so. An order
inside 2 to 20 with no figure still leaves the analyzer's own not known: not judged then. Simulated DAC and analyzer
only."""
import pytest

import tests.test_dac_checks as TC
from tests.test_dac_checks import _native_dir  # noqa: F401  (temp build folder)
from dac import meas
from dac.capture import Characterisation
from dac.sim.dac import SimulatedDac

TONE_HZ = 750.0                 # 64 samples a period at 48 kHz; orders 2 to 26 lie under 20 kHz


def _char(rng, fs, skip=()):
    rows = {str(h): -200.0 for h in range(2, 21) if h not in skip}
    harm = {f"{rng}|{d}": {"L": dict(rows), "R": dict(rows)} for d in (0, 200)}
    return Characterisation(noise_dbv={f"{rng}|{fs}": {"L": -150.0, "R": -150.0}}, harmonics=harm).to_json()


@pytest.fixture(scope="module")
def k1():
    sig = TC._sine(-1.0, freq=TONE_HZ)
    return TC._part("t1", sig, SimulatedDac(filter="sharp", noise_v=1e-6), fs=TC.T6_FS, periods=1, seed=3)


@pytest.mark.parametrize("key", ["k1Thdn:t1", "k1Noise:t1"])
def test_k1_with_orders_2_to_20_known_is_judged_with_the_note(k1, key):
    res = meas.run("checks.k1_analyzer", TC._inp({"t1": k1}, analyzer=_char(6, TC.T6_FS)))
    for ch in "LR":
        r = res.reading(key, ch)
        assert r.standing.word in ("verified", "limited by the analyzer"), (ch, r.standing)
        assert any("21 to 26" in n and "not characterised" in n and "2.2" in n for n in r.notes), r.notes


@pytest.mark.parametrize("key", ["k1Thdn:t1", "k1Noise:t1"])
def test_k1_with_an_order_inside_2_to_20_missing_is_not_judged(k1, key):
    res = meas.run("checks.k1_analyzer", TC._inp({"t1": k1}, analyzer=_char(6, TC.T6_FS, skip=(13,))))
    for ch in "LR":
        assert res.reading(key, ch).standing.word == "not judged", res.reading(key, ch).standing
