"""A step of a sweep withdrawn after its procedure has run (the clock's gate) says nothing more of where the sweep
starts, ends or how it steps [AES17 6.3.3, 6.3.4, 6.2.3]: those words were judged with it among the steps, and the
departures of a run are gathered from every reading, withdrawn ones too. What it departs by apart from that stays."""
import dataclasses

from dac.meas import aes17 as A
from dac.model import Reading, Result

OWN = "AES17 5.1.3: the stimulus is not dithered"


def _withdraw(res, *keys):
    res.readings = [dataclasses.replace(r, value=None, reason="the clock moved") if r.key in keys else r
                    for r in res.readings]


def _all(res):
    return {d for r in res.readings for d in r.departures}


def test_a_withdrawn_level_says_no_more_of_the_level_sweep():
    levels = [-10.0 * k for k in range(8)]                        # to -70 dB re L1: the clause's -80 dB is missing
    res = Result(procedure="aes17.thdn_vs_level", record={A.LEVEL_SWEEP_RECORD: {"L": levels}})
    for d in levels:
        for key, clause in (("thdnLevel", "6.3.3"), ("thdnOutput", "6.3.4")):
            res.readings.append(A._finish(Reading(key=f"{key}:{d:g}", label="THD+N", value=-90.0, unit="dB",
                                                  channel="L"), clause, [OWN]))
    A.level_sweep_departures(res)
    assert any("ends at −70 dB" in d for d in _all(res))
    _withdraw(res, "thdnLevel:-70", "thdnOutput:-70")
    A.level_sweep_departures(res)
    assert not any("ends at −70 dB" in d for d in _all(res)), _all(res)
    assert any("ends at −60 dB" in d for d in _all(res))
    gone = next(r for r in res.readings if r.key == "thdnLevel:-70")
    assert gone.is_dash and gone.named == "" and gone.departures == (OWN,), gone


def test_a_withdrawn_frequency_says_no_more_of_the_frequency_sweep():
    keys = {f"thdn:{f}": float(f) for f in (20, 31, 63, 125, 250, 500, 1000, 2000, 4000, 8000)}
    res = Result(procedure="aes17.response", record={A.SWEEP_COVERAGE_RECORD: [
        A.coverage_group("6.2.3", "L", keys, step="octave", edge=20000.0, rate=48000)]})
    for k in keys:
        res.readings.append(A._finish(Reading(key=k, label="Response", value=0.0, unit="dB", channel="L"), "6.2.3",
                                      [OWN]))
    A.sweep_coverage_departures(res)
    assert any("ends at 8000 Hz" in d for d in _all(res)), _all(res)
    _withdraw(res, "thdn:8000")
    A.sweep_coverage_departures(res)
    assert not any("ends at 8000 Hz" in d for d in _all(res)), _all(res)
    assert any("ends at 4000 Hz" in d for d in _all(res))
    assert next(r for r in res.readings if r.key == "thdn:8000").departures == (OWN,)
