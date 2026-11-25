"""A fresh device check whose ladder gives no L2 keeps no earlier check's L2 by channel [AES17 6.2.6, 6.4.1; design
9.1]. The run is handed the last check's levels (its meta's "l2V" and "l2VByChannel", as app.dacsource lays them out);
when its own ladder finds no L1, and so no L2, the record it leaves must hold neither, or the next run reads each
channel's dynamic range over the old check's L2 as though this one had measured it.

Planted: a clean simulated DAC of 2 V at full scale, a ladder cut short at -10 dBFS (so L1, and with it L2, is not
found: [AES17 6.2.1] reads L1 by full scale at the latest), an earlier check's 2 V / 1 V by channel."""
import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from dac import model as M
from dac import run as RUN

_native_dir = TA._native_dir


@pytest.fixture(scope="module")
def short_ladder(tmp_path_factory):
    plans = [p for p in TA._dac_plans(0.5) if not p.name.startswith("ladder:")]
    plans += [RUN.Plan(f"ladder:{d}", TA._sine(float(d)), 0.5, "one") for d in (-20, -10)]
    b = TA.Bench(tmp_path_factory.mktemp("short"), fs=96000)
    try:
        raw = TA.make_raw(b, "dac", plans, l1=0.0, l2=1.0)
    finally:
        b.close()
    raw.meta["l2VByChannel"] = {"L": 2.0, "R": 1.0}          # the earlier check's, handed on with its levels
    DA.clear_cache()
    return DA.analyse(raw, TA.settings())


def test_a_check_whose_ladder_gives_no_l2_keeps_no_earlier_l2_by_channel(short_ladder):
    ml = next(M.Result.from_json(r) for r in short_ladder["dac"]["results"] if r["procedure"] == "aes17.max_levels")
    l2 = [r for r in ml.readings if r.key == "l2V"]
    assert sorted(r.channel for r in l2) == ["L", "R"], l2
    assert all(r.is_dash for r in l2), l2                                # this check found no L2
    rec = short_ladder["dac"]["record"]
    assert rec["l2V"] is None
    assert not rec.get("l2VByChannel"), rec.get("l2VByChannel")
    # what this run was handed stays said as the earlier check's levels, for path.level [design 6.2]
    assert rec["dacLevels"]["l2VByChannel"] == {"L": 2.0, "R": 1.0}
