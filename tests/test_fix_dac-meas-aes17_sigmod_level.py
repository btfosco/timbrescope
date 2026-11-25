"""[AES17 6.4.4]: signal modulation noise is read on a tone 5 dB below full scale. A sigmod part played at -10 dBFS
at the clause's frequency departs by its level, said in its own words; one played at -5 dBFS does not."""
import tests.test_dac_aes17_more as TM
from dac import meas
from dac.sim.dac import SimulatedDac


def _level_deps(res, ch):
    return [d for d in TM._get(res, "sigModNoise", ch).departures if d.startswith("AES17 6.4.4") and "dBFS" in d]


def test_a_sigmod_tone_off_minus_5_dbfs_departs_by_its_level():
    ok = meas.run("aes17more.signal_mod_noise",
                  TM._inp({"sigmod": TM._part("sigmod", TM._sig("sigmod"), SimulatedDac())}))
    assert not _level_deps(ok, "L")
    sig = TM._sig("sigmod", level=-10.0)
    assert abs(sig.lines[0].freq - 9998.0) < 0.01
    res = meas.run("aes17more.signal_mod_noise", TM._inp({"sigmod": TM._part("sigmod", sig, SimulatedDac())}))
    for ch in "LR":
        deps = _level_deps(res, ch)
        assert len(deps) == 1 and "−10" in deps[0] and "−5" in deps[0], TM._get(res, "sigModNoise", ch).departures
