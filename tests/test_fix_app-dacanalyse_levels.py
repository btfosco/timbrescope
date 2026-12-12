"""L1 and L2 a device check measured on a clock the gate rejects [design 8.4, 9.1; AES17 6.2.1, 6.2.6]: shown as dashes
everywhere they are printed or served, and never carried as a level a later run plays from."""
import copy

import pytest

import tests.test_dac_app_analyse as TA
import tests.test_dac_controller as TC
from app import dacanalyse as DA
from app import dacviews as V
from app import engine as E
from dac import model as M
from dac import run as RUN
from conftest import run_native_dir  # noqa: E402

WANDER_PPM, WANDER_HZ = 8.0, 5.0     # some 340 ns of scatter against the fit over a 0.5 s reading: a clock being steered


@pytest.fixture(scope="module")
def steered(tmp_path_factory):
    b = TA.Bench(tmp_path_factory.mktemp("steered"), fs=96000, wander_ppm=WANDER_PPM, wander_hz=WANDER_HZ)
    try:
        raw = TA.make_raw(b, "dac", TA._dac_plans(0.5))
    finally:
        b.close()
    DA.clear_cache()
    return DA.analyse(raw, TA.settings())


def _max_levels(res):
    return next(M.Result.from_json(r) for r in res["dac"]["results"] if r["procedure"] == "aes17.max_levels")


def test_rejected_levels_are_dashes_in_the_result_and_its_record(steered):
    res = steered
    ml = _max_levels(res)
    l1 = [r for r in ml.readings if r.key == "l1Dbfs"]
    l2 = [r for r in ml.readings if r.key == "l2V"]
    assert l1 and l2 and all(r.is_dash and "steered" in r.reason for r in l1 + l2), (l1, l2)
    d, rec = res["dac"], res["dac"]["record"]
    assert d["l1Dbfs"] is None and d["l2V"] is None
    assert rec["l1Dbfs"] is None and rec["l2V"] is None
    assert not rec.get("l2VByChannel") and "l1UnderDbfs" not in rec
    assert "steered" in rec["l1Why"] and "steered" in rec["l2Why"]
    assert rec.get("gainDbVfs") is None and not rec.get("gainDbVfsByChannel")
    # the procedure's own record, which the views fall back on, holds no level either
    assert ml.record.get("l1Dbfs") is None and ml.record.get("l2V") is None and not ml.record.get("l2VByChannel")
    assert not ml.summary.startswith("L1 0") and "gate" in ml.summary


def test_the_views_print_the_rejected_levels_as_dashes_with_the_reason(steered):
    lv = V._Levels(steered)
    assert lv.l1 is None and lv.l2 is None and not lv.l2_by and lv.full_scale_v("") is None
    rows = {r[0]: r[1] for r in V.readings_rows(steered)}
    for name in ("Maximum input level (L1)", "Maximum output level (L2)"):
        assert rows[name].startswith("— (") and "steered" in rows[name], (name, rows[name])


def test_the_next_run_does_not_play_from_rejected_levels(steered, tmp_path, monkeypatch):
    monkeypatch.setenv(TC.N.ENV_DIR, run_native_dir())
    c = TC.Controller(TC._store(tmp_path), demo=True, fake_realtime=False)
    try:
        c.new_project("DAC")
        c.patch_settings(TC.QUICK)
        c.connect()
        TC.digital(c, device=TC.SHARP)
        res = copy.deepcopy(steered)
        res["dac"]["device"], res["dac"]["format"] = None, None      # taken as the settings' device and format
        c.session.add_run("dac", c.settings, E.Raw("dac", 192000, {}), res, None)
        with c.lock:
            levels = c._dac_levels()
        assert levels is not None
        assert levels["l1Dbfs"] is None and levels["l2V"] is None and not levels["l2VByChannel"], levels
        assert levels["gainDbVfs"] is None, levels
        info = c.dac_info()
        assert info["l1Dbfs"] is None and info["l2V"] is None and info["gainDbVfs"] is None, info
    finally:
        c.shutdown()
