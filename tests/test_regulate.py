"""A regulated frequency sweep: the generator moved at each step until the device's output is back at the target
(Metzler, AMH p.139), never past the ceiling."""
import math

from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403.dut import HighPass
from qa403.fake import FakeAnalyzer


def sweep(regulate, ceiling=0.0, out_v=0.1):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=6.0, dut_hp=HighPass(300.0))
    qa = QA403(fake, relock_s=0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "x", "ceiling": ceiling},
                                          "tvf": {"drive": "Output volts", "outV": out_v, "start": 50.0, "stop": 5000.0, "pts": "1",
                                                  "fft": 16384, "settle": None, "regulate": regulate}})
    qa.arm(E.arm_dbv("tvf", s), output="balanced")
    return E.analyse_tvf(E.acquire_tvf(E.Ctx(qa, s)), s)


def test_held_the_output_stays_at_the_target_across_the_band():
    free = sweep("Off")
    held = sweep("On")
    out = lambda st: st["L"]["fundamental"]                       # noqa: E731
    assert out(free["steps"][0]) < -20.0 - 10                        # a 300 Hz high-pass: far under the target at 50 Hz, unheld
    assert all(abs(out(st) - (-20.0)) <= 0.1 for st in held["steps"])
    assert held["regulated"]["held"] == held["regulated"]["steps"] == len(held["steps"])
    assert held["steps"][0]["dbv"] > held["steps"][-1]["dbv"] + 10  # the generator came up at the bottom of the band
    assert any("held within 0.1 dB" in c["text"] for c in held["checks"]) and free["regulated"] is None


def test_not_past_the_ceiling():
    r = sweep("On", ceiling=0.0, out_v=1.0)                        # 1 V out at 50 Hz would need +9.7 dBV from the generator
    assert max(st["dbv"] for st in r["steps"]) <= 0.0 + 1e-6
    assert r["regulated"]["capped"] and r["regulated"]["capped"][0] < 100
    assert any("reached the ceiling" in c["text"] for c in r["checks"])


# A held output must be held on readings that hear the device: a block with no tone (dropped, a muting relay, a sense
# lead off) never moves the generator, and no move takes any input past what the load or the inputs are rated for.

import numpy as np
import pytest

from qa403 import protocol as P


class TwoChannels(FakeAnalyzer):
    """Each channel's tone scaled by its own |H| at the tone's frequency (a steady linear device per channel)."""
    hl = staticmethod(lambda f: 1.0)
    hr = staticmethod(lambda f: 1.0)

    def _process(self, out, delay, started, frames_before, rng):
        got = self._played(out)
        if got is not None:
            mag, bin_hz, _ = got
            f = (int(np.argmax(mag[1:])) + 1) * bin_hz
            l, r = P.deinterleave_out(out)
            out = P.interleave_out(l * float(self.hl(f)), r * float(self.hr(f)))
        return super()._process(out, delay, started, frames_before, rng)


def held_run(fake, session, path=None, spoil=None, points="100, 1k, 5k, 10k", settle=None):
    """A regulated sweep of a 20 dB amplifier asked for 1 W into 8 ohm; every stream's level at the device, dBV, logged."""
    qa = QA403(fake, relock_s=0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"session": dict({"dut": "device", "device": "Amp", "load": 8.0}, **session),
                                          **({"path": path} if path else {}),
                                          "tvf": {"drive": "Output watts", "outW": 1.0, "regulate": "On", "pts": "Custom",
                                                  "list": points, "fft": 8192, "settle": settle, "floor": "Off", "range": "Auto"}})
    qa.arm(E.arm_dbv("tvf", s), output="balanced")
    if spoil:
        fake.spoil = spoil
    log = []
    inner = fake._stream

    def _stream(out):
        got = fake._played(out)
        log.append(-200.0 if got is None else got[2] + 20 * math.log10(2))     # balanced: the device sees both legs
        return inner(out)
    fake._stream = _stream
    return E.analyse_tvf(E.acquire_tvf(E.Ctx(qa, s)), s), log


@pytest.mark.parametrize("ceiling", [0.0, 12.0])
def test_a_block_with_no_tone_never_sends_the_generator_up(ceiling):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0)
    r, log = held_run(fake, {"ceiling": ceiling}, spoil=[{"hz": 5000.0, "faults": ["silent"]}])
    assert max(log) <= -11.0 + 1.0                          # the target needs -11 dBV: never the ceiling
    kept = [st["f"] for st in r["steps"]]
    assert any(abs(f - 5000) < 50 for f in kept) or any(abs(m["f"] - 5000) < 50 for m in r["missing"])
    assert [round(f, -2) for f in r["regulated"]["lost"]] == [5000.0]
    assert any("heard no tone" in c["text"] and "5 kHz" in c["text"] for c in r["checks"])


@pytest.mark.parametrize("chan,ceiling", [("Left", 0.0), ("Both", 12.0)])
def test_the_held_input_lost_holds_the_generator(chan, ceiling):
    fake = TwoChannels(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0)
    fake.hl = staticmethod(lambda f: 1e-7 if f > 1500 else 1.0)
    r, log = held_run(fake, {"ceiling": ceiling}, path={"chan": chan}, points="500, 1k, 2k, 5k, 10k")
    assert max(log) <= -11.0 + 1.0
    gone = sorted(round(m["f"], -3) for m in r["missing"])
    assert gone == [2000.0, 5000.0, 10000.0] and all("no tone" in m["why"] for m in r["missing"])
    g = r["regulated"]
    assert g["steps"] == 5 and g["held"] == 2 and len(g["lost"]) == 3
    assert not any("held within" in c["text"] and f"at {len(r['steps'])} of {len(r['steps'])} steps" in c["text"] for c in r["checks"])


def test_a_channel_not_held_is_kept_within_the_loads_rating():
    fake = TwoChannels(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0)
    fake.hl = staticmethod(lambda f: 10 ** (-12 / 20) if f > 8000 else 1.0)       # L 12 dB down at 10 kHz, R flat
    r, log = held_run(fake, {"loadWatts": 5.0})
    assert max(10 ** ((d + 20.0) / 20) for d in log) <= 6.33                       # R's load: 5 W into 8 ohm is 6.325 V
    g = r["regulated"]
    assert [round(f, -3) for f in g["capped"]] == [10000.0] and g["cappedWhy"] == ["limit"]
    assert any("held short of its target" in c["text"] and "5 W the 8 Ω load is rated for" in c["text"] for c in r["checks"])


def _load_volts(log):
    """The streams' RMS volts at a flat 20 dB channel's load (silent streams left out)."""
    return [10 ** ((d + 20.0) / 20) for d in log if d > -150]


@pytest.mark.parametrize("chan", ["Both", "Both, settled"])
def test_the_step_after_one_held_short_starts_within_the_loads_rating(chan):
    # the step after a limited one starts from the held input's gain alone, so the flat channel's first reading used to
    # play 10 V (12.5 W into the 5 W load), at the default settling three times, before the sweep stopped after the step
    fake = TwoChannels(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0)
    fake.hl = staticmethod(lambda f: 10 ** (-12 / 20) if f > 8000 else 1.0)       # L 12 dB down from 8 kHz, R flat
    settle = ST.defaults()["tvf"]["settle"] if chan.endswith("settled") else None
    r, log = held_run(fake, {"loadWatts": 5.0}, points="100, 1k, 5k, 10k, 12k, 15k", settle=settle)
    assert max(_load_volts(log)) <= 6.33                                            # 5 W into 8 ohm is 6.325 V
    g = r["regulated"]
    assert [round(f, -3) for f in g["capped"]] == [10000.0, 12000.0, 15000.0] and g["cappedWhy"] == ["limit"] * 3
    assert not r.get("stopped") and len(r["steps"]) == 6
    assert not any(c["level"] == "bad" for c in r["checks"])


def test_a_reading_already_past_the_rating_is_brought_down():
    # R's gain rises 8 dB from 8 kHz while the held L's stays as it was: the 10 kHz step's first reading (set from the
    # gains at 5 kHz) can't know it, but it is brought down at once, though the held input is within its tolerance there,
    # rather than kept, and settled, at 7.14 V (6.4 W into the 5 W load), and the sweep stopped after it
    seen = []

    class Logged(TwoChannels):
        hl = staticmethod(lambda f: 0.25)                                         # L 8 dB throughout, held
        hr = staticmethod(lambda f: 10 ** (-4 / 20) if f > 8000 else 0.25)        # R 8 dB, then 16 dB from 8 kHz up

        def _process(self, out, delay, started, frames_before, rng):
            got = self._played(out)
            if got is not None:
                f = (int(np.argmax(got[0][1:])) + 1) * got[1]
                seen.append(10 ** ((got[2] + 20 * math.log10(2) + 20 + 20 * math.log10(self.hr(f))) / 20))   # R's load, V
            return super()._process(out, delay, started, frames_before, rng)

    fake = Logged(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0)
    r, _ = held_run(fake, {"loadWatts": 5.0, "ceiling": 12.0}, points="1k, 5k, 10k, 12k", settle=ST.defaults()["tvf"]["settle"])
    assert len([v for v in seen if v > 6.33]) == 1                                  # the 10 kHz step's first reading alone
    g = r["regulated"]
    assert [round(f, -3) for f in g["capped"]] == [10000.0, 12000.0] and g["cappedWhy"] == ["limit", "limit"]
    assert max(st["R"]["fundamental"] for st in r["steps"]) <= 16.0                 # every step kept within the limit
    assert len(r["steps"]) == 4 and not r.get("stopped")


@pytest.mark.parametrize("ceiling", [0.0, 12.0])
def test_a_reading_at_the_ceiling_past_the_limit_is_brought_down(ceiling):
    # the held input 40 dB low from 2 kHz up (a relay that leaks), R flat and measured: the generator used to go to the
    # ceiling and stay there, 198 W at +12 dBV (+32 dBV on IN R, past the inputs' 40 V peak)
    fake = TwoChannels(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0)
    fake.hl = staticmethod(lambda f: 1e-2 if f > 1500 else 1.0)
    r, log = held_run(fake, {"ceiling": ceiling, "loadWatts": 5.0}, points="500, 1k, 2k, 5k, 10k")
    assert max(_load_volts(log)) <= 6.33
    assert r["regulated"]["cappedWhy"] == ["limit"] * 3 and not r.get("stopped")


def test_a_step_that_ended_at_the_ceiling_is_not_said_to_have_come_back():
    # a step started at the ceiling and held there within the tolerance played at the ceiling, but did end there
    reg = lambda held: {"tries": 1, "held": held, "capped": False, "why": None, "lost": False, "ceilingTries": 1}  # noqa: E731
    meta = {"drive": {"ceilingDbv": 0.0}, "channels": "L",
            "steps": [{"f": 5000.0, "dbv": 0.0, "regulated": reg(True)}, {"f": 8000.0, "dbv": -1.5, "regulated": reg(True)}]}
    texts = [c["text"] for c in E.regulated_checks(meta)]
    assert "At 5 kHz the generator played at the ceiling for 1 reading, and the step ended there." in texts
    assert "At 8 kHz the generator played at the ceiling for 1 reading, though the step did not end there." in texts
