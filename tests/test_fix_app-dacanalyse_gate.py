"""The clock's gate [design 8.4] on a stereo tone with one channel all but silent: the session's verdict is taken from
the channel that carries the tone, whichever of the two that is."""
import pytest

import tests.test_dac_app_analyse as TA
from app import dacanalyse as DA
from dac import model as M
from dac import run as RUN

WANDER_PPM, WANDER_HZ = 2.5, 5.0     # about 220 ns of scatter against the fit over a 1 s reading: over the 100 ns gate
WEAK_DB = -90.0                      # the weak channel's gain: its tone some 90 dB down, under the noise's reach


@pytest.mark.parametrize("weak", ["L", "R"])
def test_a_weak_channel_does_not_open_the_gate_for_a_wandering_one(tmp_path, weak):
    b = TA.Bench(tmp_path, fs=48000, wander_ppm=WANDER_PPM, wander_hz=WANDER_HZ)
    b.dac.channel_gain_db = (WEAK_DB, 0.0) if weak == "L" else (0.0, WEAK_DB)
    try:
        raw = TA.make_raw(b, "thd", [RUN.Plan("t1", TA._sine(-1.0), 1.0, "one")])
    finally:
        b.close()
    DA.clear_cache()
    res = DA.analyse(raw, TA.settings())
    strong = "R" if weak == "L" else "L"
    gate = res["dac"]["clock"]["gate"]
    assert gate is not None and not gate["ok"], gate
    assert res["dac"]["clock"]["sigmaNs"] > 150.0, res["dac"]["clock"]
    thdn = M.Result.from_json(res["dac"]["results"][0]).reading("thdn", strong)
    assert thdn.is_dash and "steered" in thdn.reason, thdn
    # the block check timed the channel that carries the tone
    part = next(p for p, _, _ in DA._CACHE.values() if p.name == "t1")
    assert DA._strong_tone(part)[1] == strong
