"""The table across DSD rates in the run's record [design 10.3 S10; design 8.4, 9.2]: each figure there reads as its
reading does (a bound an earlier run kept stays a bound), a figure the clock's gate showed as a dash is no figure in
the table either, and a channel no earlier run read says nothing about how a number was kept. No hardware for the
first two; the last runs the simulated DSD DAC whose clock is being steered (tests/test_fix_app-dacanalyse_dsd_levels).
"""
import importlib
import json

import pytest

from dac import model as M
from dac.meas import dsd as D
from dac.model import MeasInput, Reading

DSD64 = 2822400
LV = importlib.import_module("tests.test_fix_app-dacanalyse_dsd_levels")
native = LV.native


def _bounded(ch):
    return Reading(key="dynamicRange", label="Dynamic range (by the method of AES17 6.4.1)", value=118.0,
                   unit="dB CCIR-RMS", channel=ch, bound=">",
                   standing=M.Standing("limited by the analyzer", 0.4, 118.0, "the analyzer's own noise limits it"),
                   interval=(118.0, 121.5))


def _table(merged):
    return D.s10_rates(MeasInput(parts={}, settings={"dac": {}}, record={"dsdRates": merged}))


def test_the_records_table_keeps_an_earlier_figures_bound():
    s4 = M.Result(procedure="dsd.s4_dynamic_range", readings=[_bounded("L"), _bounded("R")])
    merged = json.loads(json.dumps(D.merge_rates([D.rate_figures([s4], DSD64)])))
    table = json.loads(json.dumps(_table(merged).record["dsdRatesTable"]))
    row = table[str(DSD64)]
    assert row["dynamicRange"] == {"L": 118.0, "R": 118.0}
    for ch in ("L", "R"):
        got = Reading.from_json(row[D.RATE_READINGS]["dynamicRange"][ch])
        assert got.bound == ">" and got.words().startswith(">")
        assert got.standing == _bounded(ch).standing


def test_a_channel_no_run_read_says_nothing_of_a_number_kept():
    res = _table({str(DSD64): {"dynamicRange": {"L": 118.0}}})
    left, right = (res.reading(f"rates:{DSD64}:dynamicRange", c) for c in ("L", "R"))
    assert left.value == 118.0 and D.NUMBER_ALONE in left.notes
    assert right.is_dash and D.NUMBER_ALONE not in right.notes
    assert not any(D.NUMBER_ALONE in r.notes for r in res.readings if r.is_dash)


@pytest.fixture(scope="module")
def runs(native, tmp_path_factory):
    """(steady, steered): S1, S2 and the table across rates."""
    from app import dacanalyse as DA
    import tests.test_dac_app_analyse as TA
    mp = pytest.MonkeyPatch()
    mp.setitem(DA.PROCEDURES, "tvl/dsd", ["dsd.s1_reference", "dsd.s2_highest", "dsd.s10_rates"])
    try:
        out = []
        for w in (0.0, LV.WANDER_PPM):
            raw = LV._raw(tmp_path_factory.mktemp("dsd"), w)
            DA.clear_cache()
            out.append(DA.analyse(raw, TA.settings(format="DSD", fullScaleV=2.0)))
        DA.clear_cache()
    finally:
        mp.undo()
    return tuple(out)


def _rates(res):
    return next(M.Result.from_json(r) for r in res["dac"]["results"] if r["procedure"] == "dsd.s10_rates")


def test_the_table_holds_no_figure_the_gate_dashed(runs):
    res = runs[1]
    s10 = _rates(res)
    row = res["dac"]["record"]["dsdRatesTable"][str(DSD64)]
    dashed = [r for r in s10.readings if r.key == f"rates:{DSD64}:sacdV"]
    assert len(dashed) == 2 and all(r.is_dash for r in dashed), dashed
    assert row["sacdV"] == {"L": None, "R": None}
    assert "sacdV" not in (row.get(D.RATE_READINGS) or {})
    # every figure in the table is the one its reading shows
    for r in s10.readings:
        key = r.key.split(":", 2)[2]
        if key in row:
            assert row[key].get(r.channel) == (None if r.is_dash else r.value), (r.key, r.channel)


def test_the_steady_run_keeps_its_figures_and_their_readings(runs):
    row = runs[0]["dac"]["record"]["dsdRatesTable"][str(DSD64)]
    assert all(v is not None and v > 0 for v in row["sacdV"].values()) and set(row["sacdV"]) == {"L", "R"}
    for ch, v in row["sacdV"].items():
        assert Reading.from_json(row[D.RATE_READINGS]["sacdV"][ch]).value == v
