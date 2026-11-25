"""[AES17 6.4.4]: the signal modulation tone is 0.4999 of the upper band-edge, set within the generator's 0.05 %
[AES17 5.1.4]. A recording made for 20 kHz (9998 Hz) read again at 19.9 kHz asks for 9948.01 Hz, half a percent away:
the reading says a new run is needed, as it does at 10 kHz. Read at its own band-edge, nothing is said. Simulated DAC
only."""
import copy

from dac import meas
from dac.sim.dac import SimulatedDac

from test_dac_aes17_more import SETTINGS, _inp, _native_dir, _part, _sig  # noqa: F401


def _at(edge):
    s = copy.deepcopy(SETTINGS)
    s["dac"]["bandEdge"] = float(edge)
    return s


def _carrier_words(r):
    return [d for d in r.departures if d.startswith("AES17 6.4.4:") and "new run" in d]


def test_a_band_edge_half_a_percent_away_asks_for_a_new_run():
    p = _part("sigmod", _sig("sigmod"), SimulatedDac())
    own = meas.run("aes17more.signal_mod_noise", _inp({"sigmod": p}, settings=_at(20000)))
    near = meas.run("aes17more.signal_mod_noise", _inp({"sigmod": p}, settings=_at(19900)))
    for ch in "LR":
        assert not _carrier_words(own.reading("sigModNoise", ch)), own.reading("sigModNoise", ch).departures
        head = near.reading("sigModNoise", ch)
        assert _carrier_words(head), head.departures
        assert not head.named.startswith("AES17"), head.named
