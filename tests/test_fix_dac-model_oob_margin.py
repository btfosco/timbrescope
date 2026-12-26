"""Out-of-band noise [AES17 6.4.3] says the analyzer may account for all of it [AES17 5.2.11]: the analyzer's own noise
from 26 kHz to the capture's reach has no baseline, so neither the level nor the level re L2 can be judged against it.
Here a silent DAC leaves only the analyzer's noise in the band, and both readings must carry that departure."""
from dac.meas import aes17more as M
from dac.sim.dac import SimulatedDac

from test_dac_aes17_more import _inp, _native_dir, _part, _sig  # noqa: F401


def test_analyzer_only_ultrasonic_noise_carries_the_accuracy_departure_on_both_readings():
    zero = _part("zero", _sig("zero"), SimulatedDac(noise_v=0.0), fs=192000, seconds=0.5, noise_dbv=-100.0)
    res = M.oob_noise(_inp({"zero": zero}, l2_v=2.0))
    for ch in "LR":
        for key in ("oobNoise", "oobNoiseReL2"):
            r = res.reading(key, ch)
            assert not r.is_dash, (key, r.reason)
            assert r.standing is not None and r.standing.word == "not judged", (key, r.standing)
            assert any(d.startswith("AES17 5.2.11:") and "may account for all" in d for d in r.departures), \
                (key, r.departures)
