"""The level check holds the earlier device check's L2 against this run's output at the same drive [design 6.2, 9.1].

A later run that plays the 997 Hz reference at the earlier check's L1 (Level & distortion's t0) is held against it:
a 2 V DAC turned down 6 dB after its device check fails, by about -6 dB. A device check on a clock that is rejected
[design 8.4] fails the same way: the level check holds this run's L2 as read before that rejection, since the path
checks are exempt from it and only a break in the stream withholds a level, while the L2 shown and kept stays a dash.

Raws come from tests/test_dac_app_analyse.py's bench (a SimulatedDac of 2 V at full scale behind the fake analyzer);
the wander that opens the gate is tests/test_fix_app-dacanalyse_gate.py's. The tolerances are this file's own."""
import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from dac import model as M
from dac import pathcheck as PC
from dac import run as RUN

FULL_V = 2.0
DOWN_DB = -6.0
WANDER_PPM, WANDER_HZ = 2.5, 5.0     # tens of ns of scatter against the fit on this bench's readings ...
GATE_NS = 20.0                       # ... over a gate set this low: a steered clock [design 8.4]


def _level_check(res):
    for rj in res["dac"]["results"]:
        r = M.Result.from_json(rj)
        if r.procedure == "path.level":
            return r.checks[0]
    return None


def _thd_after_check(tmp_path, gain_db, basis=12):
    """basis: the input range the check's L2 is on (this run's own tone at 0 dBFS is read on +12 dBV); None: not saved."""
    b = TA.Bench(tmp_path, fs=96000)
    b.dac.channel_gain_db = (gain_db, gain_db)
    try:
        raw = TA.make_raw(b, "thd", [RUN.Plan("t0", TA._sine(0.0), 0.5, "one"),
                                     RUN.Plan("t20", TA._sine(-20.0), 0.5, "one")], l1=0.0, l2=FULL_V)
    finally:
        b.close()
    if basis is not None:
        raw.meta["l2BasisRange"] = {"L": basis, "R": basis, "": basis}
    DA.clear_cache()
    return DA.analyse(raw, TA.settings())


def test_a_level_dropped_after_the_device_check_fails_on_a_later_thd_run(tmp_path):
    pc = _level_check(_thd_after_check(tmp_path / "down", DOWN_DB))
    assert pc is not None, "the THD run ran no level check"
    assert pc.word == "failed", pc.detail
    for ch in ("L", "R"):
        d = pc.figures["channels"][ch]["earlierDb"]
        assert abs(d - DOWN_DB) < 0.2, pc.figures
    same = _level_check(_thd_after_check(tmp_path / "same", 0.0))
    assert same.word == "confirmed", same.detail
    for ch in ("L", "R"):
        assert abs(same.figures["channels"][ch]["earlierDb"]) < PC.LEVEL_CONFIRM_EARLIER_DB, same.figures
    # an L2 whose range was not saved, the analyzer not characterised: the same level is not shown to be the same
    older = _level_check(_thd_after_check(tmp_path / "older", 0.0, basis=None))
    assert older.word == "cannot tell" and "did not save the range it read on" in older.detail, older.detail


def test_a_level_the_clock_gate_rejected_is_still_held_against_the_earlier_run(tmp_path):
    b = TA.Bench(tmp_path, fs=96000, wander_ppm=WANDER_PPM, wander_hz=WANDER_HZ)
    b.dac.channel_gain_db = (DOWN_DB, DOWN_DB)
    try:
        raw = TA.make_raw(b, "dac", TA._dac_plans(1.0), l1=0.0, l2=FULL_V)
    finally:
        b.close()
    DA.clear_cache()
    res = DA.analyse(raw, TA.settings(gateExcessNs=GATE_NS))
    gate = res["dac"]["clock"]["gate"]
    assert gate is not None and not gate["ok"], gate
    ml = next(M.Result.from_json(rj) for rj in res["dac"]["results"] if rj["procedure"] == "aes17.max_levels")
    assert all(ml.reading("l2V", ch).is_dash for ch in ("L", "R")), [ml.reading("l2V", c) for c in "LR"]
    pc = _level_check(res)
    assert pc.word == "failed", pc.detail
    for ch in ("L", "R"):
        assert abs(pc.figures["channels"][ch]["earlierDb"] - DOWN_DB) < 0.2, pc.figures
