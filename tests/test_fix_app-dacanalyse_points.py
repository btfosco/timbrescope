"""Each point of a graph follows its own reading [AES17 6.3.2; design 8.4].

A point that is a reading is linked to it by the reading's key where the series is built (dac.meas.aes17.linked), not
found by its value: two sweep levels can give the same figure at the same frequency, one a "<" bound the gate keeps and
one a figure it dashes, and each point takes its own. A trace that is no reading (a reference, a limit, what was sent)
is never changed for a reading that happens to share a value. The bounds the points carry go into the procedure's own
JSON too, so the graph's CSV read from the procedures has them. The raw is the wandering clock of
tests/test_fix_dac-meas-aes17_graphs.py: its leakage at 20 kHz (about -60 dBc) spoils a -100 dB figure there."""
import sys
import types

import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from app import dacviews as DV
from dac import meas as MEAS
from dac import model as M
from dac import run as RUN
from dac.meas import aes17 as A17


@pytest.fixture(scope="module")
def wander_raw(tmp_path_factory):
    b = TA.Bench(tmp_path_factory.mktemp("wander"), fs=48000, wander_ppm=1.0, wander_hz=1.0)
    try:
        return TA.make_raw(b, "thd", [RUN.Plan("t1", TA._sine(-1.0), 1.0, "one")])
    finally:
        b.close()


def _two_levels(inp):
    """20 kHz at two levels, the same figure: at -1 dB a "<" bound (kept by the gate), at -20 dB a figure (dashed);
    and a reference trace (a limit) at that very value."""
    link = A17.linked
    rs = [M.Reading("thdn:20000:-1", "THD+N at 20 kHz, -1 dB", -100.0, "dB", channel="L", bound="<"),
          M.Reading("thdn:20000:-20", "THD+N at 20 kHz, -20 dB", -100.0, "dB", channel="L")]
    series = [link(M.Series("thdnVsFreq:-1:L", "THD+N against frequency, -1 dB", "thdn-frequency", [20000.0],
                                  [-100.0], "Hz", "dB", channel="L", log_x=True), ["thdn:20000:-1"]),
              link(M.Series("thdnVsFreq:-20:L", "THD+N against frequency, -20 dB", "thdn-frequency",
                                  [20000.0], [-100.0], "Hz", "dB", channel="L", log_x=True), ["thdn:20000:-20"]),
              M.Series("limit:L", "A limit", "thdn-frequency", [20000.0], [-100.0], "Hz", "dB", channel="L",
                       log_x=True, role="reference")]
    return M.Result("sweep.two_levels", readings=rs, series=series)


@pytest.fixture
def res(wander_raw, monkeypatch):
    mod = types.ModuleType("dac.meas._two_levels_stand_in")
    mod.two_levels = _two_levels
    monkeypatch.setitem(sys.modules, "dac.meas._two_levels_stand_in", mod)
    monkeypatch.setitem(MEAS.MODULES, "sweep", "dac.meas._two_levels_stand_in")
    monkeypatch.setitem(DA.PROCEDURES, "thd", ["sweep.two_levels"])
    DA.clear_cache()
    return DA.analyse(wander_raw, TA.settings())


def _series(res):
    return {s["key"]: s for v in res["graph"]["views"].values() for s in v["series"]}


def test_equal_points_take_their_own_readings(res):
    got = M.Result.from_json(res["dac"]["results"][0])
    assert got.reading("thdn:20000:-1", "L").bound == "<" and got.reading("thdn:20000:-20", "L").is_dash
    s = _series(res)
    assert s["thdnVsFreq:-1:L"]["y"] == [pytest.approx(-100.0)] and s["thdnVsFreq:-1:L"].get("bounds") == ["<"]
    assert s["thdnVsFreq:-20:L"]["y"] == [None], s["thdnVsFreq:-20:L"]
    assert not s["thdnVsFreq:-20:L"].get("bounds")


def test_a_reference_trace_is_never_matched_to_a_reading(res):
    s = _series(res)["limit:L"]
    assert s["y"] == [pytest.approx(-100.0)] and not s.get("bounds"), s


def test_the_bounds_are_in_the_procedures_json_and_its_csv(res):
    by = {s["key"]: s for s in res["dac"]["results"][0]["series"]}
    assert by["thdnVsFreq:-1:L"].get("bounds") == ["<"], by["thdnVsFreq:-1:L"]
    no_views = dict(res, graph={})
    rows = DV.csv_rows(no_views)
    # (the series as the CSV shows it, today's words: its key, "thdnVsFreq:-1:L", is what a program addresses)
    i = next(k for k, r in enumerate(rows) if r[:2] == ["series", "THD+N vs frequency, -1 dB"])
    assert rows[i + 1] == ["Hz", "dB", "bound"] and rows[i + 2][2] == "<", rows[i:i + 3]


def test_the_aes17_sweeps_name_each_points_reading():
    """The sweeps of dac.meas.aes17 link each point to its own reading: a key on the series' channel for every point."""
    from dac.sim.dac import SimulatedDac
    import tests.test_dac_aes17 as T17
    p = T17._part("f:997:-20", T17._sine(48000, level=-20.0), SimulatedDac(filter="sharp", noise_v=2e-6))
    sweep = {"f:997:-1": p, "f:997:-20": p, "f:2000:-1": p, "f:2000:-20": p}
    levels = {"lvl:0": p, "lvl:-20": p}
    for proc, parts in (("aes17.thdn_vs_freq", sweep), ("aes17.thdn_vs_level", levels),
                        ("aes17.response", sweep)):
        res = MEAS.run(proc, T17._inp(parts, l2=2.0))
        assert res.series, proc
        for s in res.series:
            keys = getattr(s, "reading_keys", None)
            assert keys is not None and len(keys) == len(s.x), (proc, s.key)
            for k, y in zip(keys, s.y):
                r = res.reading(k, s.channel)
                assert r is not None, (proc, s.key, k)
                assert (y is None) == r.is_dash and (y is None or y == pytest.approx(r.value)), (proc, s.key, k)
