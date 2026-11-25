"""[AES17 6.6.8] asks for one figure, the unweighted THD+N of a 997 Hz tone at +3 dB re L1. The output level and its
shortfall from L2 plus 3 dB, read beside it, are the program's own companions: under [design 0, rule 3] they carry
no clause name, while the THD+N alone is named by the clause."""
from dac.meas import aes17more as M
from dac.sim.dac import SimulatedDac

from test_dac_aes17_more import _get, _inp, _native_dir, _part, _readable, _sig  # noqa: F401


def test_only_the_thdn_carries_the_overload_clause():
    over = _part("over", _sig("sine", freq=997.0, level=-3.0), SimulatedDac(a3=1e-3))
    l2 = 2.0 * 10 ** (-6.0 / 20)
    res = M.overload(_inp({"over": over}, l1_dbfs=-6.0, l2_v=l2))
    _readable(res)
    for ch in "LR":
        thdn = _get(res, "overloadThdn", ch)
        assert not thdn.is_dash and "6.6.8" in thdn.named and "6.6.8" in thdn.label
        for key in ("overloadLevel", "overloadShortfall"):
            r = _get(res, key, ch)
            assert not r.is_dash
            assert r.named == "" and "6.6.8" not in r.label and "AES17" not in r.label, (key, r.label, r.named)
            # their qualifications stay
            assert r.notes, key
        assert any("997 Hz at 3 dB re L1" in n for n in _get(res, "overloadLevel", ch).notes)
        assert any("L2" in n for n in _get(res, "overloadShortfall", ch).notes)
