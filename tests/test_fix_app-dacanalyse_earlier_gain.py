"""The level check against the earlier device check's gain [design 6.2, 9.1]: the gain at a linear drive that check
measured travels with the run (its meta, from the controller) into the record's "dacLevels", which path.level reads.
The record's own gainDbVfs is this run's by then (aes17.max_levels runs first and writes it), so it cannot be what the
check holds this run against. A gain that moved with L1 and L2 unchanged is a gain change before a limit only the gain
shows."""
import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from app import engine as E

MOVED_DB = 3.0


@pytest.fixture(scope="module")
def first(tmp_path_factory):
    b = TA.Bench(tmp_path_factory.mktemp("gain"), fs=96000)
    try:
        raw = TA.make_raw(b, "dac", TA._dac_plans(0.5))
    finally:
        b.close()
    DA.clear_cache()
    return raw, DA.analyse(raw, TA.settings())


def _again(raw, rec, gain_by, ranges=True):
    """ranges: the check saved the input ranges its levels are on, as every check does since they are compared by them."""
    meta = {**raw.meta, "l1Dbfs": rec["l1Dbfs"], "l2V": rec["l2V"], "l2VByChannel": dict(rec["l2VByChannel"]),
            "gainDbVfsByChannel": gain_by, "gainDbVfs": gain_by["L"],
            **({k: rec[k] for k in ("l2BasisRange", "gainSource", "gainBasisRange")} if ranges else {})}
    DA.clear_cache()
    res = DA.analyse(E.Raw(raw.meas, raw.fs, raw.arrays, meta), TA.settings())
    return res, next(p for p in res["dac"]["paths"] if p["name"] == "level")


def test_an_earlier_gain_reaches_the_level_check(first):
    raw, res0 = first
    rec = res0["dac"]["record"]
    gain = dict(rec["gainDbVfsByChannel"])
    assert set(gain) == {"L", "R"} and rec["l1Dbfs"] is not None and rec["l2V"] is not None, rec
    # the same gain, L1 and L2 as before: confirmed
    res, level = _again(raw, rec, gain)
    assert level["word"] == "confirmed", level
    # an earlier check that did not save them, and no characterised step to put the levels on one range: not confirmed
    _, level = _again(raw, rec, gain, ranges=False)
    assert level["word"] == "cannot tell" and "a range its check did not save" in level["detail"], level
    # the earlier check's gain 3 dB from this one's, L1 and L2 the same: the check sees it
    moved = {c: v + MOVED_DB for c, v in gain.items()}
    res, level = _again(raw, rec, moved)
    assert level["word"] == "failed", level
    assert not level["figures"]["channels"]["L"]["gainOk"], level["figures"]
    assert res["dac"]["record"]["dacLevels"]["gainDbVfsByChannel"] == moved
    assert res["dac"]["record"]["dacLevels"]["gainDbVfs"] == moved["L"]
