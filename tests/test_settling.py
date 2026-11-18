"""A step that never settles says how far apart its readings were, and names a beat with mains hum when the tone is
near a mains multiple (Metzler, AMH pp.56-57)."""
from app import engine as E


def step(f, settled, spread):
    return {"f": f, "settled": settled, "spread": spread, "L": {"thd": -100.0, "thdn": -90.0}}


def test_an_unsettled_step_says_its_spread_and_a_hum_beat():
    w = E._sweep_checks([step(1000.0, True, 0.001), step(62.0, False, 0.42)], "L", 60.0)
    assert len(w) == 1 and "1 step never settled" in w[0]["text"] and "0.42 dB apart" in w[0]["text"]
    assert "2 Hz from the mains' own frequency" in w[0]["text"] and "beat with hum" in w[0]["text"]
    w2 = E._sweep_checks([step(1000.0, False, 0.2)], "L", 60.0)
    assert "beat" not in w2[0]["text"] and "0.2 dB apart" in w2[0]["text"]
    assert E._sweep_checks([step(1000.0, True, 0.001)], "L", 60.0) == []


def test_an_unsettled_step_names_the_try_kept():
    """With settleOn 'Keep the median try' the try nearest the median is kept, not the last: the check said the last."""
    w = E._sweep_checks([step(1000.0, False, 0.12)], "L", 60.0, settle_on="Keep the median try")
    assert "the try nearest their median is kept" in w[0]["text"] and "the last is kept" not in w[0]["text"]
    assert "the last is kept" in E._sweep_checks([step(1000.0, False, 0.12)], "L", 60.0)[0]["text"]
