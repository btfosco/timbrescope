"""The graphs of a digital run say what the readings say [design 8.4; AES17 6.3.2, 6.3.4; design errata E1].

A point that is a reading takes that reading as the clock's gate left it: a point the gate made a dash is a gap, a
point that is a "<" bound keeps its sign, in the view's data, the window's cursor and the graph's CSV. And one view holds
one quantity against one other: a ratio beside a residual in dBV, x re L1 beside x re L2, a jitter density beside its
running total are views of their own, each axis and cursor in its own series' unit."""
import sys
import types

import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from app import dacviews as DV
from dac import meas as MEAS
from dac import model as M
from dac import run as RUN

# the sweep a stand-in procedure reports: 997 Hz read, 2 kHz a "<" bound, 20 kHz a figure the wandering clock's
# leakage (about -60 dBc at 20 kHz from about -86 dBc at 997 Hz) spoils [design 8.4]
POINTS = ((997.0, -60.0, None), (2000.0, -50.0, "<"), (20000.0, -100.0, None))


def _sweep(inp):
    rs, xs, ys = [], [], []
    for f, v, b in POINTS:
        rs.append(M.Reading(f"thdn:{f:g}:-1", f"THD+N at {f:g} Hz", v, "dB", channel="L", bound=b))
        xs.append(f)
        ys.append(v)
    return M.Result("sweep.thdn_vs_freq", readings=rs, series=[
        M.Series("thdnVsFreq:-1:L", "THD+N against frequency", "thdn-frequency", xs, ys, "Hz", "dB", channel="L",
                 log_x=True)])


@pytest.fixture(scope="module")
def wander_raw(tmp_path_factory):
    b = TA.Bench(tmp_path_factory.mktemp("wander"), fs=48000, wander_ppm=1.0, wander_hz=1.0)
    try:
        return TA.make_raw(b, "thd", [RUN.Plan("t1", TA._sine(-1.0), 1.0, "one")])
    finally:
        b.close()


def test_a_bound_and_a_clock_rejected_point_are_a_bound_and_a_gap_in_the_graph_and_its_csv(wander_raw, monkeypatch):
    mod = types.ModuleType("dac.meas._sweep_stand_in")
    mod.thdn_vs_freq = _sweep
    monkeypatch.setitem(sys.modules, "dac.meas._sweep_stand_in", mod)
    monkeypatch.setitem(MEAS.MODULES, "sweep", "dac.meas._sweep_stand_in")
    monkeypatch.setitem(DA.PROCEDURES, "thd", ["sweep.thdn_vs_freq"])
    DA.clear_cache()
    res = DA.analyse(wander_raw, TA.settings())
    got = M.Result.from_json(res["dac"]["results"][0])
    assert got.reading("thdn:20000:-1", "L").is_dash, got.reading("thdn:20000:-1", "L")
    assert got.reading("thdn:2000:-1", "L").bound == "<"
    assert not got.reading("thdn:997:-1", "L").is_dash
    s = res["graph"]["views"]["thdn-frequency"]["series"][0]
    assert s["y"][0] == pytest.approx(-60.0) and s["y"][2] is None, s["y"]
    assert s["y"][1] == pytest.approx(-50.0) and s.get("bounds") == [None, "<", None], s
    # the CSV: the bound's sign beside its point, the gap empty
    rows = DV.csv_rows(res)
    i = next(k for k, r in enumerate(rows) if r[:2] == ["series", "THD+N against frequency"])
    assert rows[i + 1] == ["Hz", "dB", "bound"]
    assert rows[i + 2][2] == "" and rows[i + 3][2] == "<" and rows[i + 4][1] == "", rows[i + 1:i + 5]


def test_a_view_holds_one_quantity_against_one_other():
    """THD+N against level: -10 dB re L1 and -8 dB re L2 with the residual's own level in dBV; the skirt: a density with
    its 2 ns running total."""
    res = M.Result("x", series=[
        M.Series("thdnVsLevel:L", "THD+N against level", "thdn-level", [-10.0], [-90.0], "dB re L1", "dB", "L"),
        M.Series("thdnVsOutput:L", "THD+N against output level re L2", "thdn-level", [-8.0], [-90.0], "dB re L2",
                 "dB", "L"),
        M.Series("thdnLevelDbv:L", "THD+N residual's own level", "thdn-level", [-10.0], [-110.0], "dB re L1", "dBV",
                 "L"),
        M.Series("jitterDensity:t:L", "Skirt as jitter density", "skirt", [10.0, 100.0], [0.1, 0.05], "Hz",
                 "ns/√Hz", "L", log_x=True),
        M.Series("jitterTotal:t:L", "Running total", "skirt", [10.0, 100.0], [2.0, 1.0], "Hz", "ns", "L",
                 log_x=True)])
    views = DA._views([res], [])
    for v, meta in views.items():
        for s in meta["series"]:
            assert (s["xUnit"], s["yUnit"]) == (meta["x"]["unit"], meta["y"]["unit"]), (v, s["key"], meta)
    by = {s["key"]: v for v, meta in views.items() for s in meta["series"]}
    assert by["thdnVsLevel:L"] == "thdn-level" and by["jitterDensity:t:L"] == "skirt"   # the page's own views stay
    assert len({by[k] for k in ("thdnVsLevel:L", "thdnVsOutput:L", "thdnLevelDbv:L")}) == 3
    assert by["jitterTotal:t:L"] != "skirt"
    assert views[by["thdnVsOutput:L"]]["x"]["label"] == "Output re L2"
    assert views["skirt"]["y"]["label"] == "Jitter density"
    assert views[by["jitterTotal:t:L"]]["y"]["label"] == "Jitter RMS, running total"
    assert "dBV" in views[by["thdnLevelDbv:L"]]["title"]
