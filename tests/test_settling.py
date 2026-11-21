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


def test_a_level_sweep_whose_steps_never_settle_says_so_and_is_flagged():
    """sweeps2-14: a level sweep on a device still drifting at every reading kept gains 0.28 dB off with no check and no
    flag (the frequency sweep on the same device warned). It now names the levels that never settled, as the frequency
    sweep names its steps, and run_flags marks the run unsettled."""
    import numpy as np
    from app import settings as ST
    from qa403 import QA403
    from qa403 import protocol as P
    from qa403.fake import FakeAnalyzer

    class Drifting(FakeAnalyzer):
        def __init__(self, **kw):
            super().__init__(**kw)
            self.since, self.last = 0, None

        def stream(self, out, in_flight=None):
            data = super().stream(out)
            self.since = self.since + 1 if out == self.last else 1
            self.last = out
            g = 1 + 0.1 * 0.8 ** self.since                 # slow: still 0.03 dB a reading after five
            l, r = P.deinterleave_in(data)
            return P.interleave_in(np.round(l * g), np.round(r * g))

    qa = QA403(Drifting(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}), settle_s=0.0, relock_s=0)
    qa.connect()
    qa.arm(0.0, output="balanced")
    try:
        s = ST.validate_patch(ST.defaults(), {"tvl": {"from": -30.0, "to": -10.0, "step": 10.0, "settle": 0.01, "floor": "Off", "fft": 8192}})
        raw = E.ACQUIRE["tvl"](E.Ctx(qa, s))
        r = E.ANALYSE["tvl"](raw, s)
    finally:
        qa.close()
    assert all(st["settled"] is False for st in r["steps"])
    said = [c for c in r["checks"] if "never settled" in c["text"]]
    assert len(said) == 1 and said[0]["level"] == "warn", r["checks"]
    assert said[0]["text"].startswith("3 steps never settled (at −30.0, −20.0 and −10.0 dBV): their readings were up to"), said
    assert "the last is kept" in said[0]["text"]
    assert any(f["code"] == "unsettled" for f in E.run_flags("tvl", r)), E.run_flags("tvl", r)


def test_a_level_sweep_names_its_levels_not_frequencies():
    st = lambda dbv: {"f": 1000.0, "dbv": dbv, "settled": False, "spread": 0.2, "L": {"thd": -100.0, "thdn": -90.0}}    # noqa: E731
    w = E._sweep_checks([st(-40.0 + 2 * i) for i in range(6)], "L", 60.0, level_sweep=True, generator=True)
    assert w[0]["text"].startswith("6 steps never settled (the generator from −40.0 to −30.0 dBV)"), w
    w = E._sweep_checks([st(-6.0)], "L", 60.0, level_sweep=True)
    assert w[0]["text"].startswith("1 step never settled (at −6.0 dBV)"), w
