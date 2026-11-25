"""[design 10.3 S10]: the table across DSD rates carries each earlier rate's figures as the run that read them gave
them. A bounded figure (a dynamic range the analyzer limits, "> 118 dB") keeps its bound, standing, interval and
departures through the run's record, the project being reopened and a later run at another rate; a figure an earlier
version kept as a number alone is rebuilt from its run's own results, or says what is not known. No hardware."""
import json
import types

from dac.meas import dsd as D
from dac.model import MeasInput, Reading, Result, Standing

DSD64, DSD128 = 2822400, 5644800


def _bounded(ch):
    return Reading(key="dynamicRange", label="Dynamic range (by the method of AES17 6.4.1)", value=118.0,
                   unit="dB CCIR-RMS", channel=ch, bound=">",
                   standing=Standing("limited by the analyzer", 0.4, 118.0, "the analyzer's own noise limits it"),
                   interval=(118.0, 121.5), named="6.4.1 with 0 dB SA-CD as reference",
                   departures=("the modulator's dither was off",))


def _s4():
    return Result(procedure="dsd.s4_dynamic_range", readings=[_bounded("L"), _bounded("R")])


def _reopened(x):
    return json.loads(json.dumps(x, allow_nan=False))      # the run's record, written and read back as JSON


def _table(merged):
    return D.s10_rates(MeasInput(parts={}, settings={"dac": {}}, record={"dsdRates": merged}))


def _same(got, want):
    assert got.bound == want.bound
    assert got.value == want.value
    assert got.standing == want.standing
    assert got.interval == want.interval
    assert got.departures == want.departures
    assert got.words() == want.words()


def test_a_bounded_dsd64_figure_reads_the_same_in_a_dsd128_runs_table():
    figs = _reopened(D.rate_figures([_s4()], DSD64))
    merged = _reopened(D.merge_rates([figs]))
    res = _table(merged)
    for ch in ("L", "R"):
        got = res.reading(f"rates:{DSD64}:dynamicRange", ch)
        _same(got, _bounded(ch))
        assert got.words().startswith(">")


def test_a_later_number_alone_replaces_the_earlier_whole_reading():
    older = _reopened(D.rate_figures([_s4()], DSD64))
    newer = {str(DSD64): {"dynamicRange": {"L": 119.0}}}
    merged = D.merge_rates([older, newer])
    res = _table(merged)
    got = res.reading(f"rates:{DSD64}:dynamicRange", "L")
    assert got.value == 119.0 and got.bound is None and got.standing is None
    assert D.NUMBER_ALONE in got.notes                     # what is not known about it, said
    _same(res.reading(f"rates:{DSD64}:dynamicRange", "R"), _bounded("R"))


def test_a_number_kept_alone_says_what_is_not_known():
    res = _table(D.merge_rates([{str(DSD64): {"dynamicRange": {"L": 118.0, "R": 118.0}}}]))
    for ch in ("L", "R"):
        got = res.reading(f"rates:{DSD64}:dynamicRange", ch)
        assert got.value == 118.0 and D.NUMBER_ALONE in got.notes


def test_the_controller_rebuilds_an_older_runs_readings_from_its_results():
    from app.controller import Controller
    from tests.test_dac_dsd_app import _settings
    legacy = {str(DSD64): {"dynamicRange": {"L": 118.0, "R": 118.0}}}     # numbers alone, as runs once kept them
    results = _reopened([_s4().to_json()])

    def run_read(sess, rid):
        return ("when", {"dac": {"record": {"dsdRateFigures": legacy}, "results": results}},
                ("sim-dsd", "DSD64", "bench|Unbalanced"))
    stub = types.SimpleNamespace(session=types.SimpleNamespace(runs=[{"id": "a", "meas": "dac"}]),
                                 _dac_run_read=run_read,
                                 _dac_key=lambda s: ("sim-dsd", "DSD64", "bench|Unbalanced"))
    merged = _reopened(Controller._dac_dsd_rates(stub, _settings()))
    res = _table(merged)
    for ch in ("L", "R"):
        _same(res.reading(f"rates:{DSD64}:dynamicRange", ch), _bounded(ch))
