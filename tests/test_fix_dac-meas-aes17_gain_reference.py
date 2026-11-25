"""The gain the compression method of [AES17 6.2.1 b] is judged against comes from the separate t20 capture when there
is one; that capture is a test signal like the ladder's steps [AES17 5.1.3], so its departures reach L1 and L2 of every
channel whose gain it gave, and the lower of the two."""
import tests.test_dac_aes17 as TA
from dac import meas
from dac.sim.dac import SimulatedDac
from dac import signals
from dac.model import spec


def _compressing(level):
    # the output falls behind the gain above -10 dBFS, 0.06 dB per dB: the 0.3 dB shortfall is reached near -5 dBFS
    return -0.06 * (level + 10.0) if level > -10.0 else 0.0


def _parts(t20_dither):
    kw = {"filter": "sharp", "noise_v": 2e-6, "gain_error_db": _compressing}
    parts = {}
    for lvl in (-10, -6, -4, -2, 0):
        name = f"ladder:{lvl:g}"
        parts[name] = TA._part(name, TA._sine(48000, level=float(lvl)), SimulatedDac(**kw), fs=192000)
    t20 = signals.make(spec("sine", 48000, bits=24, level=-20.0, freq=997.0, dither=t20_dither))
    parts["t20"] = TA._part("t20", t20, SimulatedDac(**kw), fs=192000)
    return parts


def _l1_l2(res):
    return [res.reading("l1Dbfs", ch) for ch in ("L", "R", "")] + [res.reading("l2V", ch) for ch in ("L", "R", "")]


def test_an_undithered_gain_reference_departs_by_5_1_3_on_l1_and_l2():
    res = meas.run("aes17.max_levels", TA._inp(_parts("off")))
    TA._readable(res)
    for ch in "LR":
        assert any("short of following" in n for n in res.reading("l1Dbfs", ch).notes), ch
    for r in _l1_l2(res):
        assert r is not None and not r.is_dash, r
        assert "AES17 5.1.3: the stimulus is not dithered" in r.departures, (r.key, r.channel, r.departures)
        assert not r.named.startswith("AES17"), (r.key, r.channel, r.named)


def test_a_dithered_gain_reference_adds_no_departure():
    res = meas.run("aes17.max_levels", TA._inp(_parts("tpdf")))
    TA._readable(res)
    for r in _l1_l2(res):
        assert r is not None and not r.is_dash, r
        assert not any(d.startswith("AES17 5.1.3") for d in r.departures), (r.key, r.channel, r.departures)
