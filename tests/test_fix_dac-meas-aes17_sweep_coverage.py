"""A sweep's coverage is judged on the points read, each channel's, level's and driven direction's own [AES17 6.2.3,
6.2.7, 6.3.2, 6.3.7, 6.5.2, 6.6.7; design errata E5]: a point played but not read (its tone not found on a channel, or
shown as a dash by the clock's gate) leaves the sweep short on that channel, and the readings that stand there depart
by the clause; the other channel, whose points were all read, does not."""
import dataclasses

import tests.test_dac_aes17 as TA
import tests.test_dac_aes17_more as TM
from dac import meas
from dac.grid import aes17_sweep
from dac.meas import aes17 as A
from dac.meas import aes17more as M
from dac.model import Reading, Result
from dac.sim.dac import SimulatedDac


def _sweep_parts(db):
    # one 997 Hz part stands for every frequency of the sweep (only the names are judged); the 20 Hz end point is a
    # tone on the left channel alone, so it is read on the left and not on the right
    p = TA._part(f"f:997:{db}", TA._sine(48000, level=float(db)), SimulatedDac(filter="sharp", noise_v=2e-6))
    left = TA._part(f"f:20:{db}", TA._sine(48000, level=float(db), channels="L"),
                    SimulatedDac(filter="sharp", noise_v=2e-6))
    parts = {f"f:{f:g}:{db}": p for f in aes17_sweep("octave", 20000.0, 48000)}
    parts[f"f:20:{db}"] = left
    return parts


def test_an_end_point_read_on_one_channel_only_leaves_the_other_short():
    for proc, clause, db, key in (("aes17.thdn_vs_freq", "6.3.2", -1, "thdn:997:-1"),
                                  ("aes17.response", "6.2.3", -20, "response:997")):
        res = meas.run(proc, TA._inp(_sweep_parts(db)))
        short = f"AES17 {clause}: the sweep starts at 31.5 Hz, not 20 Hz"
        r = res.reading(key, "R")
        assert not r.is_dash and short in r.departures, (proc, r.departures)
        assert r.named.startswith("by the method of"), r
        assert not any("the sweep starts" in d for d in res.reading(key, "L").departures), proc
    # the phase between channels needs both: its 20 Hz point is not read, and every other point departs
    res = meas.run("aes17.phase_between", TA._inp(_sweep_parts(-20)))
    assert res.reading("phaseBetween:20", "").is_dash
    assert "AES17 6.2.7: the sweep starts at 31.5 Hz, not 20 Hz" in res.reading("phaseBetween:997", "").departures


def test_a_full_name_is_withdrawn_when_a_sweep_point_turns_to_a_dash():
    keys = {f"thdn:{f:g}:-1": f for f in aes17_sweep("octave", 20000.0, 48000)}
    rs = [Reading(key=k, label="THD+N", value=-100.0, unit="dB", channel=ch, named="AES17 6.3.2")
          for k in keys for ch in "LR"]
    res = Result(procedure="aes17.thdn_vs_freq", readings=rs, record={A.SWEEP_COVERAGE_RECORD: [
        A.coverage_group("6.3.2", ch, keys, step="octave", edge=20000.0, rate=48000) for ch in "LR"]})
    A.sweep_coverage_departures(res)
    assert all(r.named == "AES17 6.3.2" and not r.departures for r in res.readings)
    # the clock's gate shows the 20 kHz point on the left as a dash: the left's sweep now ends at 16 kHz
    i = next(i for i, r in enumerate(res.readings) if r.key == "thdn:20000:-1" and r.channel == "L")
    res.readings[i] = dataclasses.replace(res.readings[i], value=None, reason="shown as a dash by the clock's gate")
    A.sweep_coverage_departures(res)
    left = res.reading("thdn:997:-1", "L")
    assert left.named == "by the method of AES17 6.3.2", left
    assert left.departures == ("AES17 6.3.2: the sweep ends at 16000 Hz, under 20000 Hz",), left.departures
    assert res.reading("thdn:997:-1", "R").named == "AES17 6.3.2"
    # judged again, the words stand once
    A.sweep_coverage_departures(res)
    assert len(res.reading("thdn:997:-1", "L").departures) == 1


def test_a_middle_level_not_read_on_one_channel_leaves_its_steps_too_wide():
    noise_v = 10 ** (-83.2 / 20.0)
    parts = {}
    for i, db in enumerate(range(-5, -95, -5)):
        kw = {"channels": "L"} if db == -15 else {}
        sig = TM._sig("sine", freq=997.0, level=float(db), **kw)
        parts[f"lin:{db}"] = TM._part(f"lin:{db}", sig, SimulatedDac(noise_v=noise_v, seed=i + 1))
    parts["zero"] = TM._part("zero", TM._sig("zero"), SimulatedDac(noise_v=noise_v, seed=99), seconds=1.0)
    res = M.gain_nonlinearity(TM._inp(parts, l1_dbfs=0.0))
    wide = "AES17 6.3.7: steps of up to 10 dB, not 5 dB at most"
    assert TM._get(res, "gainNonlinearity:-15", "R").is_dash
    for key in ("gainNonlinearity:-10", "gainNonlinearity:-20", "gainNonlinearity"):
        assert wide in TM._get(res, key, "R").departures, (key, TM._get(res, key, "R").departures)
        assert wide not in TM._get(res, key, "L").departures, key


def test_the_images_headline_still_says_which_tones_were_not_read():
    t20 = TM._part("t20", TM._sig("sine", level=-20.0), SimulatedDac(), fs=192000)
    p = TM._part("image:997", TM._sig("sine", level=-20.0), SimulatedDac(), fs=192000)
    left = TM._part("image:20", TM._sig("sine", level=-20.0, channels="L"), SimulatedDac(), fs=192000)
    from dac.grid import aes17_sweep as sweep
    parts = {f"image:{f:g}": p for f in sweep("third", 20000.0, 48000)}
    parts["image:20"] = left
    parts["t20"] = t20
    res = M.images(TM._inp(parts))
    head = TM._get(res, "images", "R")
    assert any(d.startswith("AES17 6.6.7: the worst case is over") for d in head.departures), head.departures
    assert "AES17 6.6.7: the sweep starts at 25 Hz, not 20 Hz" in head.departures, head.departures
    assert not any("the sweep starts" in d for d in TM._get(res, "images", "L").departures)
