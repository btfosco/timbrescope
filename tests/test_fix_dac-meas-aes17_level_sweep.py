"""THD+N against level [AES17 6.3.3] and against output level [AES17 6.3.4] are named only for a sweep that meets them.

Both clauses play a 997 Hz sine from L1 down to -80 dB re L1 in steps no larger than 10 dB. On each channel the steps
whose reading is a figure, of a 997 Hz tone, are judged: a missing middle step (a 20 dB gap), a step of another tone,
or an end the clock's gate dashed on one channel, departs by the clause on every reading of that channel the clause
names [design 0, rule 3; design 8.4]."""
import dataclasses

import pytest

import tests.test_dac_aes17 as TA
from dac import meas
from dac.meas import aes17 as A
from dac.sim.dac import SimulatedDac

LEVELS = tuple(-10 * k for k in range(9))      # 0 to -80 dB re L1 in 10 dB steps


@pytest.fixture(scope="module")
def sweep():
    dac = SimulatedDac(filter="sharp", noise_v=2e-6)
    parts = {f"lvl:{d}": TA._part(f"lvl:{d}", TA._sine(48000, level=float(d)), dac, fs=192000) for d in LEVELS}
    odd = TA._part("lvl:-40", TA._sine(48000, level=-40.0, freq=1000.0), dac, fs=192000)
    return parts, odd


def _run(parts):
    # the analyzer characterised well under the DAC, so nothing but the sweep departs [AES17 5.2.11]
    return meas.run("aes17.thdn_vs_level", TA._inp(parts, l2=2.0, analyzer=TA._clean_char(parts["lvl:0"]),
                                                      record={"l2BasisRange": {"": 18}}))


def _named(res, ch):
    return [r for r in res.readings if r.channel == ch and r.key.partition(":")[0] in ("thdnLevel", "thdnOutput")
            and not r.is_dash]


def _sweep_deps(r):
    return [d for d in r.departures if d.startswith(("AES17 6.3.3:", "AES17 6.3.4:"))]


def test_the_whole_sweep_earns_both_names(sweep):
    res = _run(sweep[0])
    TA._readable(res)
    for ch in "LR":
        rs = _named(res, ch)
        assert len(rs) == 2 * len(LEVELS)
        for r in rs:
            assert r.named in ("AES17 6.3.3", "AES17 6.3.4"), (r.key, ch, r.departures)


def test_a_missing_middle_step_departs_on_both_clauses(sweep):
    res = _run({k: v for k, v in sweep[0].items() if k != "lvl:-20"})
    TA._readable(res)
    for ch in "LR":
        for r in _named(res, ch):
            clause = "6.3.3" if r.key.startswith("thdnLevel") else "6.3.4"
            assert f"AES17 {clause}: the sweep steps by up to 20 dB, not 10 dB at most" in r.departures, (r.key, ch)
            assert r.named == f"by the method of AES17 {clause}", (r.key, ch, r.named)


def test_a_step_of_another_tone_is_no_step_of_the_sweep(sweep):
    parts = dict(sweep[0], **{"lvl:-40": sweep[1]})
    res = _run(parts)
    TA._readable(res)
    for ch in "LR":
        for key, clause in (("thdnLevel:-40", "6.3.3"), ("thdnOutput:-40", "6.3.4")):
            r = res.reading(key, ch)
            assert any(d.startswith(f"AES17 {clause}: the tone is at 1000") for d in r.departures), r.departures
        for r in _named(res, ch):
            clause = "6.3.3" if r.key.startswith("thdnLevel") else "6.3.4"
            assert f"AES17 {clause}: the sweep steps by up to 20 dB, not 10 dB at most" in r.departures, (r.key, ch)
            assert not r.named.startswith("AES17"), (r.key, ch)


def test_an_end_dashed_on_one_channel_departs_there_alone(sweep):
    res = _run(sweep[0])
    # the clock's gate shows the -80 dB step of the left channel as a dash [design 8.4]
    res.readings = [dataclasses.replace(r, value=None, bound=None, interval=None, standing=None, reason="gated")
                    if r.key == "thdnLevel:-80" and r.channel == "L" else r for r in res.readings]
    A.level_sweep_departures(res)
    for r in _named(res, "L"):
        clause = "6.3.3" if r.key.startswith("thdnLevel") else "6.3.4"
        assert f"AES17 {clause}: the sweep ends at −70 dB re L1, not −80 dB" in r.departures, (r.key, r.departures)
        assert not r.named.startswith("AES17")
    for r in _named(res, "R"):
        assert not _sweep_deps(r) and r.named.startswith("AES17"), (r.key, r.departures)


def test_the_shortfalls_in_words():
    assert A.level_sweep_shortfalls(LEVELS) == []
    assert A.level_sweep_shortfalls((0, -10, -20)) == ["the sweep ends at −20 dB re L1, not −80 dB"]
    assert A.level_sweep_shortfalls((-10, -20, -30, -40, -50, -60, -70, -80)) == [
        "the sweep starts at −10 dB re L1, not at L1"]
    assert A.level_sweep_shortfalls(()) == ["no step of the sweep was read"]
