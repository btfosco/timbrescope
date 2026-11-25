"""[AES17 6.4.1]: the dynamic range's test signal is a 997 Hz sine at -60 dB re the maximum input level. A t60 part
played at another frequency or level is read, but its figure departs from the clause and is not named under it: a
900 Hz tone at -55 dB re L1 carries both conditions as departures."""
import tests.test_dac_aes17 as TA
from dac import meas
from dac.sim.dac import SimulatedDac


def test_an_off_frequency_off_level_t60_does_not_earn_the_clause():
    good = TA._part("t60", TA._sine(48000, level=-60.0), SimulatedDac(filter="sharp", noise_v=2e-6), fs=192000)
    char = TA._clean_char(good)
    ok = meas.run("aes17.dynamic_range", TA._inp({"t60": good}, analyzer=char, l2=2.0,
                                                         record={"l2BasisRange": {"": 18}}))
    assert ok.reading("dynamicRange", "L").named == "AES17 6.4.1"
    off = TA._part("t60", TA._sine(48000, level=-55.0, freq=900.0), SimulatedDac(filter="sharp", noise_v=2e-6),
                   fs=192000)
    res = meas.run("aes17.dynamic_range", TA._inp({"t60": off}, analyzer=TA._clean_char(off), l2=2.0,
                                                          record={"l2BasisRange": {"": 18}}))
    TA._readable(res)
    for ch in "LR":
        r = res.reading("dynamicRange", ch)
        assert not r.is_dash, r
        assert r.named == "by the method of AES17 6.4.1", r
        deps = [d for d in r.departures if d.startswith("AES17 6.4.1")]
        assert any("900" in d and "997" in d for d in deps), r.departures
        assert any("−55" in d and "−60" in d for d in deps), r.departures
