"""[design 4.3]: test files for several measurements write a part they share once, long enough for the longest
reading any of them takes from it.

Noise & hum and Level & distortion share the part "t60" (the same signal): Noise reads it once on one range, Level &
distortion three times (the range, one up, the first again [design 7.2]) and for longer. The file written for both
must hold Level & distortion's whole sequence, whichever measurement is named first."""
from __future__ import annotations

from app import dacsource as DS
from dac.sink import files as FS
from dac.signals import make

from tests.test_dac_controller import _native_dir, ctl  # noqa: F401  (the module's fixtures)


def _t60(out: dict) -> dict:
    return next(f for f in out["files"] if f["name"] == "t60")


def test_a_shared_part_is_written_for_the_longest_reading_whichever_order(ctl, tmp_path):
    ctl.patch_settings({"dac": {"source": "Test files"}})
    with ctl.lock:
        s = ctl.settings
    noise = next(p for p in DS.plans("noise", s) if p.name == "t60")
    thd = next(p for p in DS.plans("thd", s) if p.name == "t60")
    assert noise.spec == thd.spec and (noise.seconds, noise.ranges) != (thd.seconds, thd.ranges)
    need = FS.play_seconds(thd.seconds, make(thd.spec), thd.ranges)
    a = _t60(ctl.dac_testfiles(str(tmp_path / "a"), ["noise", "thd"]))
    b = _t60(ctl.dac_testfiles(str(tmp_path / "b"), ["thd", "noise"]))
    assert a["signalFrames"] == b["signalFrames"] and a["seconds"] == b["seconds"], (a["seconds"], b["seconds"])
    assert a["signalFrames"] / a["rate"] >= need - 1e-9, (a["signalFrames"] / a["rate"], need)
