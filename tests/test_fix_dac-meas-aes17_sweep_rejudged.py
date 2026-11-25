"""A level sweep judged again after the clock's gate [design 8.4] says only what the steps still standing fall short of
[AES17 6.3.3, 6.3.4; design 0, rule 3]: the procedure's own words on the sweep go, as sweep_coverage_departures
replaces its own. Gain non-linearity's stop [AES17 6.3.7] is judged again on the steps still standing too."""
import dataclasses

import pytest

import tests.test_dac_aes17 as TA
from dac import meas
from dac.meas import aes17 as A
from dac.model import Reading, Result
from dac.sim.dac import SimulatedDac

LEVELS = tuple(-10 * k for k in range(8))      # 0 to -70 dB re L1: the -80 dB step is not among them


@pytest.fixture(scope="module")
def short_sweep():
    dac = SimulatedDac(filter="sharp", noise_v=2e-6)
    parts = {f"lvl:{d}": TA._part(f"lvl:{d}", TA._sine(48000, level=float(d)), dac) for d in LEVELS}
    return meas.run("aes17.thdn_vs_level", TA._inp(parts, l2=2.0, record={"l2BasisRange": {"": 18}}))


def _sweep_words(r):
    return [d for d in r.departures if d.startswith(("AES17 6.3.3: the sweep", "AES17 6.3.4: the sweep"))]


def _named(res, ch):
    return [r for r in res.readings if r.channel == ch and r.key.partition(":")[0] in ("thdnLevel", "thdnOutput")
            and not r.is_dash]


def test_a_gated_end_replaces_the_procedure_s_words_on_the_sweep(short_sweep):
    res = dataclasses.replace(short_sweep, readings=list(short_sweep.readings))
    for r in _named(res, "L"):
        clause = "6.3.3" if r.key.startswith("thdnLevel") else "6.3.4"
        assert _sweep_words(r) == [f"AES17 {clause}: the sweep ends at −70 dB re L1, not −80 dB"], r.departures
    # the gate dashes the left channel's -70 dB step
    res.readings = [dataclasses.replace(r, value=None, bound=None, interval=None, standing=None, reason="gated")
                    if r.key == "thdnLevel:-70" and r.channel == "L" else r for r in res.readings]
    A.level_sweep_departures(res)
    for r in _named(res, "L"):
        clause = "6.3.3" if r.key.startswith("thdnLevel") else "6.3.4"
        assert _sweep_words(r) == [f"AES17 {clause}: the sweep ends at −60 dB re L1, not −80 dB"], r.departures
        assert r.named == f"by the method of AES17 {clause}", r.named
    # the control: the right channel, not gated, keeps its own words once
    for r in _named(res, "R"):
        clause = "6.3.3" if r.key.startswith("thdnLevel") else "6.3.4"
        assert _sweep_words(r) == [f"AES17 {clause}: the sweep ends at −70 dB re L1, not −80 dB"], r.departures


def test_the_stop_of_6_3_7_dashed_by_the_gate_leaves_a_departure_saying_the_steps_end_before_it():
    keys = {f"gainNonlinearity:{-5 * k}": -5.0 * k for k in range(1, 5)}
    res = Result(procedure="aes17more.gain_nonlinearity")
    for k in keys:
        res.readings.append(A._finish(Reading(key=k, label="Gain non-linearity", value=0.01, unit="dB", channel="L"),
                                      "6.3.7", ["AES17 5.2.11: the analyzer's own is not known"]))
    res.record = {A.SWEEP_COVERAGE_RECORD: [A.coverage_group("6.3.7", "L", keys, step="levels", most_db=5.0,
                                                             stop_db=-20.0, stop_words="where the tone came within "
                                                                                       "5 dB of the idle channel noise")]}
    A.sweep_coverage_departures(res)
    assert not any(d.startswith("AES17 6.3.7:") for r in res.readings for d in r.departures)
    # the gate dashes the stop step: the steps still standing end before it, said on each
    res.readings = [dataclasses.replace(r, value=None, reason="gated") if r.key == "gainNonlinearity:-20" else r
                    for r in res.readings]
    A.sweep_coverage_departures(res)
    for r in res.readings:
        if not r.is_dash:
            assert any(d.startswith("AES17 6.3.7: the steps read end at −15 dB re L1, above the stop at −20 dB")
                       for d in r.departures), r.departures
