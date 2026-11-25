"""A procedure's summary says what its readings say once the clock's gate has judged them [design 8.4; design 0,
rule 2].

A figure the gate turned into a dash is not printed in the procedure's summary, nor in the report's notes that carry
it: the summary shows the dash with its cause where the figure stood. The raw is the wandering clock of
tests/test_dac_app_analyse.py (1 ppm at 1 Hz: the gate dashes THD+N at 997 Hz); the figures the procedure gave are
read from the same raw with the gate's thresholds set where nothing is dashed."""
import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from app import dacviews as DV
from dac import model as M
from dac import run as RUN


@pytest.fixture(scope="module")
def wander_raw(tmp_path_factory):
    b = TA.Bench(tmp_path_factory.mktemp("wander"), fs=48000, wander_ppm=1.0, wander_hz=1.0)
    try:
        return TA.make_raw(b, "thd", [RUN.Plan("t1", TA._sine(-1.0), 1.0, "one")])
    finally:
        b.close()


def _thdn(res):
    return next(M.Result.from_json(r) for r in res["dac"]["results"] if r["procedure"] == "aes17.thdn")


def test_a_figure_the_gate_dashed_is_not_in_the_summary_or_the_report(wander_raw, monkeypatch):
    monkeypatch.setitem(DA.PROCEDURES, "thd", ["aes17.thdn"])
    DA.clear_cache()
    # the gate set where it dashes nothing: the figures as the procedure gave them
    open_ = DA.analyse(wander_raw, TA.settings(gateExcessNs=1e12, gateMarginDb=-1e3))
    assert not open_["dac"]["gated"]
    figures = {ch: _thdn(open_).reading("thdn", ch).words() for ch in ("L", "R")}
    assert all(f"{w} ({ch})" in _thdn(open_).summary for ch, w in figures.items()), _thdn(open_).summary
    DA.clear_cache()
    res = DA.analyse(wander_raw, TA.settings())
    got = _thdn(res)
    assert all(got.reading("thdn", ch).is_dash for ch in ("L", "R"))
    for ch, w in figures.items():
        assert w not in got.summary, got.summary
        assert f"— (shown as a dash by the clock's gate, 8.4) ({ch})" in got.summary, got.summary
    notes = [n for b in DV.report_section(res) for n in b.get("notes") or []]
    assert notes and not any(w in n for n in notes for w in figures.values()), notes
