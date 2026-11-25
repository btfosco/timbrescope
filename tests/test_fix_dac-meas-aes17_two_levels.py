"""THD+N against frequency [AES17 6.3.2] is named only where both of its level sweeps were read.

The clause sweeps at -1 dB re L1 and then repeats the sweep at -20 dB re L1. A complete -1 dB sweep with no -20 dB one,
or with every -20 dB reading of a channel a dash, departs by the clause on that channel's readings
[design 0, rule 3]."""
import dataclasses

import tests.test_dac_aes17 as TA
from dac import meas
from dac.grid import aes17_sweep
from dac.meas import aes17 as A
from dac.sim.dac import SimulatedDac

MISSING_20 = "AES17 6.3.2: no reading of the sweep at −20 dB re L1 on this channel"


def _parts(levels):
    # every frequency of the octave sweep; the one 997 Hz part stands for each (only the names are judged here)
    p = TA._part("f:997:-1", TA._sine(48000, level=-1.0), SimulatedDac(filter="sharp", noise_v=2e-6), fs=192000)
    return {f"f:{f:g}:{d:g}": p for d in levels for f in aes17_sweep("octave", 20000.0, 48000)}, p


def _run(parts, p):
    return meas.run("aes17.thdn_vs_freq", TA._inp(parts, analyzer=TA._clean_char(p)))


def test_both_sweeps_earn_the_name():
    res = _run(*_parts((-1, -20)))
    TA._readable(res)
    for r in res.readings:
        assert r.named == "AES17 6.3.2", (r.key, r.channel, r.departures)


def test_a_minus_1_db_sweep_alone_departs_for_the_missing_second_level():
    res = _run(*_parts((-1,)))
    TA._readable(res)
    assert res.readings
    for r in res.readings:
        assert any(d.startswith(MISSING_20) for d in r.departures), (r.key, r.channel, r.departures)
        assert r.named == "by the method of AES17 6.3.2", (r.key, r.channel)


def test_a_minus_20_db_sweep_all_dashes_on_one_channel_departs_there():
    res = _run(*_parts((-1, -20)))
    res.readings = [dataclasses.replace(r, value=None, bound=None, interval=None, standing=None, reason="gated")
                    if r.key.endswith(":-20") and r.channel == "R" else r for r in res.readings]
    A.freq_sweep_departures(res)
    for r in res.readings:
        if r.is_dash:
            continue
        hit = any(d.startswith(MISSING_20) for d in r.departures)
        assert hit == (r.channel == "R"), (r.key, r.channel, r.departures)
