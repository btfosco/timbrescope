"""The level check reads this run's L2 as a break in the stream left it, before the clock's gate [design 6.2, 8.4,
7.3]: the path checks' figures are exempt from the gate (the hand-over's decision 8), and only a break withholds a
level (the F1 ruling). A device check whose L2 the gate dashes, on a DAC turned down 6 dB since its last check, fails
the level check; it does not say "cannot tell". Uses tests/test_dac_app_analyse.py's bench and the steered clock of
tests/test_fix_dac-pathcheck_samedrive.py; the tolerance is this file's own."""
import importlib

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from dac import model as M

SD = importlib.import_module("tests.test_fix_dac-pathcheck_samedrive")


def test_a_gated_l2_six_db_down_fails_the_level_check(tmp_path):
    b = TA.Bench(tmp_path, fs=96000, wander_ppm=SD.WANDER_PPM, wander_hz=SD.WANDER_HZ)
    b.dac.channel_gain_db = (SD.DOWN_DB, SD.DOWN_DB)
    try:
        raw = TA.make_raw(b, "dac", TA._dac_plans(1.0), l1=0.0, l2=SD.FULL_V)
    finally:
        b.close()
    DA.clear_cache()
    try:
        res = DA.analyse(raw, TA.settings(gateExcessNs=SD.GATE_NS))
    finally:
        DA.clear_cache()
    gate = res["dac"]["clock"]["gate"]
    assert gate is not None and not gate["ok"], gate
    ml = next(M.Result.from_json(rj) for rj in res["dac"]["results"] if rj["procedure"] == "aes17.max_levels")
    assert all(ml.reading("l2V", ch).is_dash for ch in ("L", "R"))        # the gate dashed this run's L2 ...
    assert res["dac"]["record"].get("l2V") is None                         # ... and no later run is set from it
    pc = SD._level_check(res)
    assert pc.word == "failed", pc.detail                                  # but the level check reads it
    for ch in ("L", "R"):
        assert abs(pc.figures["channels"][ch]["earlierDb"] - SD.DOWN_DB) < 0.3, pc.figures
