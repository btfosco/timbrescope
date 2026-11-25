"""[AES17 6.4.4]: the signal modulation tone is 0.4999 times the upper band-edge. A recording made for a 20 kHz
band-edge holds 9998 Hz; read again with the band-edge set to 10 kHz (on the page or through a kept run's re-analysis,
which both pass the dac group's band edge to the analysis), the tone the clause asks for is 4999 Hz, which the recording
can't hold: every reading says so, and that a new run is needed. Read at its own band-edge, nothing is said; a
recording whose signal doesn't follow the band-edge (gain non-linearity's 997 Hz) is read at another band-edge without
it. Simulated DAC only."""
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


def test_a_band_edge_the_recorded_tone_was_not_played_for_asks_for_a_new_run():
    p = _part("sigmod", _sig("sigmod"), SimulatedDac())
    own = meas.run("aes17more.signal_mod_noise", _inp({"sigmod": p}, settings=_at(20000)))
    other = meas.run("aes17more.signal_mod_noise", _inp({"sigmod": p}, settings=_at(10000)))
    for ch in "LR":
        assert not _carrier_words(own.reading("sigModNoise", ch)), own.reading("sigModNoise", ch).departures
        head = other.reading("sigModNoise", ch)
        words = _carrier_words(head)
        assert words and "9998 Hz" in words[0].replace(",", "") and "4999 Hz" in words[0].replace(",", ""), \
            head.departures
        assert not head.named.startswith("AES17"), head.named
        band = next(r for r in other.readings if r.key.startswith("sigModNoise:") and r.channel == ch)
        assert _carrier_words(band), band.departures


def test_a_signal_that_does_not_follow_the_band_edge_is_read_at_another_without_it():
    parts = {}
    for i, db in enumerate(range(-5, -40, -5)):
        parts[f"lin:{db}"] = _part(f"lin:{db}", _sig("sine", freq=997.0, level=float(db)), SimulatedDac(seed=i + 1))
    res = meas.run("aes17more.gain_nonlinearity", _inp(parts, settings=_at(10000), l1_dbfs=0.0))
    assert not any("new run" in d for r in res.readings for d in r.departures)
