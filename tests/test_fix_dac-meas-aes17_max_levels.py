"""The maximum levels [AES17 6.2.1, 6.2.6; design 9.1] carry the departures of every ladder step they rest on.

THD+N up the ladder and the output at L1 are read through the low-pass as a sum of bins [AES17 5.2.5], which the
design reads at a capture of 192 kHz or more [design 7.1, 10.1 row 5.2.5], to a band-edge the capture must reach
[AES17 4.3]. A ladder captured at 96 kHz, or one whose later step reaches short of the band-edge, departs on L1 and L2
of the channel and on the lower of the two. An L1 already passed at the lowest step is a bound, not the level the clause
finds, and departs by [AES17 6.2.1] [design 0, rule 3]."""
import tests.test_dac_aes17 as TA
from dac import meas
from dac.sim.dac import SimulatedDac

LADDER = (-10, -3, -1, 0)


def _ladder(fs_of, dac_kw=None, levels=LADDER):
    kw = {"filter": "sharp", "noise_v": 2e-6, **(dac_kw or {})}
    parts = {}
    for lvl in levels:
        name = f"ladder:{lvl:g}"
        parts[name] = TA._part(name, TA._sine(48000, level=float(lvl)), SimulatedDac(**kw), fs=fs_of(lvl))
    parts["t20"] = TA._part("t20", TA._sine(48000, level=-20.0), SimulatedDac(**kw), fs=192000)
    return parts


def _l1_l2(res):
    return [res.reading("l1Dbfs", ch) for ch in ("L", "R", "")] + [res.reading("l2V", ch) for ch in ("L", "R", "")]


def test_a_ladder_at_192_khz_earns_the_names():
    res = meas.run("aes17.max_levels", TA._inp(_ladder(lambda lvl: 192000)))
    TA._readable(res)
    for r in _l1_l2(res):
        assert r is not None and not r.is_dash, r
        assert r.named in ("AES17 6.2.1", "AES17 6.2.6"), (r.key, r.channel, r.departures)


def test_a_96_khz_ladder_departs_by_5_2_5_on_l1_and_l2():
    res = meas.run("aes17.max_levels", TA._inp(_ladder(lambda lvl: 96000)))
    TA._readable(res)
    for r in _l1_l2(res):
        assert any(d.startswith("AES17 5.2.5: captured at 96 kHz") for d in r.departures), (r.key, r.channel,
                                                                                            r.departures)
        assert not r.named.startswith("AES17"), (r.key, r.channel, r.named)


def test_a_later_step_short_of_the_band_edge_departs_by_4_3():
    # the full-scale step captured at 44.1 kHz reaches 19.8 kHz, under the 20 kHz band-edge; the others at 192 kHz.
    # L1 is full scale here, so it rests on every step
    res = meas.run("aes17.max_levels", TA._inp(_ladder(lambda lvl: 44100 if lvl == 0 else 192000)))
    TA._readable(res)
    for r in _l1_l2(res):
        assert any(d.startswith("AES17 4.3: the capture reaches only") for d in r.departures), (r.key, r.channel,
                                                                                                r.departures)
        assert not r.named.startswith("AES17"), (r.key, r.channel, r.named)


def test_an_l1_passed_at_the_lowest_step_is_a_qualified_bound_and_l2_a_dash():
    # noise of 22.5 mV in 20 kHz against the -20 dBFS step's 0.2 V: THD+N about -39 dB there, over -40 dB
    parts = _ladder(lambda lvl: 192000, {"noise_v": 0.0225}, levels=(-20, -10, 0))
    res = meas.run("aes17.max_levels", TA._inp(parts))
    TA._readable(res)
    for ch in ("L", "R", ""):
        r = res.reading("l1Dbfs", ch)
        assert r.bound == "<" and r.value == -20.0, r
        assert any(d.startswith("AES17 6.2.1: THD+N of −40 dB or a shortfall of 0.3 dB was already passed")
                   for d in r.departures), (ch, r.departures)
        assert r.named == "by the method of AES17 6.2.1", (ch, r.named)
        assert res.reading("l2V", ch) is None or res.reading("l2V", ch).is_dash
