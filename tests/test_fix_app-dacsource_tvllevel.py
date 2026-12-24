"""A level sweep holds the earlier device check's L2 against its own output at the same drive [design 6.2, 9.1].

THD+N against level plays its 0 dB step (lvl:0) at the earlier check's L1, 997 Hz on both channels: the reference
the level check needs. A 2 V DAC turned down 6 dB after its device check fails, by about -6 dB; the same DAC left as
it was is confirmed.

Raws come from tests/test_dac_app_analyse.py's bench (a SimulatedDac of 2 V at full scale behind the fake analyzer).
The tolerances are this file's own."""
import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from dac import model as M
from dac import pathcheck as PC
from dac import run as RUN

FULL_V = 2.0
DOWN_DB = -6.0


def _level_check(res):
    for rj in res["dac"]["results"]:
        r = M.Result.from_json(rj)
        if r.procedure == "path.level":
            return r.checks[0]
    return None


def _tvl_after_check(tmp_path, gain_db):
    b = TA.Bench(tmp_path, fs=96000)
    b.dac.channel_gain_db = (gain_db, gain_db)
    try:
        raw = TA.make_raw(b, "tvl", [RUN.Plan("lvl:0", TA._sine(0.0), 0.5, "one"),
                                     RUN.Plan("lvl:-20", TA._sine(-20.0), 0.5, "one")], l1=0.0, l2=FULL_V)
    finally:
        b.close()
    raw.meta["l2BasisRange"] = {"L": 12, "R": 12, "": 12}          # the range this run reads its 0 dBFS step on
    DA.clear_cache()
    return DA.analyse(raw, TA.settings())


def test_the_level_sweep_runs_the_level_check():
    assert "path.level" in DA.PROCEDURES["tvl"]


def test_a_level_dropped_after_the_device_check_fails_on_a_later_level_sweep(tmp_path):
    pc = _level_check(_tvl_after_check(tmp_path / "down", DOWN_DB))
    assert pc is not None, "the level sweep ran no level check"
    assert pc.word == "failed", pc.detail
    for ch in ("L", "R"):
        d = pc.figures["channels"][ch]["earlierDb"]
        assert abs(d - DOWN_DB) < 0.2, pc.figures
    same = _level_check(_tvl_after_check(tmp_path / "same", 0.0))
    assert same.word == "confirmed", same.detail
    for ch in ("L", "R"):
        assert abs(same.figures["channels"][ch]["earlierDb"]) < PC.LEVEL_CONFIRM_EARLIER_DB, same.figures
