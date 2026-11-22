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
    # rather than kept, and settled, at 7.14 V (6.4 W into the 5 W load); a reading past the rating, kept or not, still
    # ends the sweep after its step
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
    assert [round(f, -3) for f in g["capped"]] == [10000.0] and g["cappedWhy"] == ["limit"]
    assert max(st["R"]["fundamental"] for st in r["steps"]) <= 16.0                 # every step kept within the limit
    assert len(r["steps"]) == 3 and "a reading of step 3 that wasn't kept put about" in r["stopped"]


@pytest.mark.parametrize("settled", [False, True])
def test_a_reading_past_the_rating_is_brought_down_though_the_held_input_heard_no_tone(settled):
    # as above, and the held L hears no tone from 8 kHz up (a muting relay): the reading that heard none used to be
    # left where it was, played again at 7.14 V (6.4 W into the 5 W load) by settling and by the step's retake; R heard
    # its tone, so the generator is brought down by R's gain (lowering it is always safe), and only the first is over
    seen = []

    class Logged(TwoChannels):
        hl = staticmethod(lambda f: 1e-7 if f > 8000 else 0.25)                   # L 8 dB, held; silent from 8 kHz
        hr = staticmethod(lambda f: 10 ** (-4 / 20) if f > 8000 else 0.25)        # R 8 dB, then 16 dB from 8 kHz up

        def _process(self, out, delay, started, frames_before, rng):
            got = self._played(out)
            if got is not None:
                f = (int(np.argmax(got[0][1:])) + 1) * got[1]
                seen.append(10 ** ((got[2] + 20 * math.log10(2) + 20 + 20 * math.log10(self.hr(f))) / 20))   # R's load, V
            return super()._process(out, delay, started, frames_before, rng)

    fake = Logged(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0)
    r, _ = held_run(fake, {"loadWatts": 5.0, "ceiling": 12.0}, path={"chan": "Both"}, points="1k, 5k, 10k, 12k",
                    settle=ST.defaults()["tvf"]["settle"] if settled else None)
    assert len([v for v in seen if v > 6.33]) == 1                                  # the 10 kHz step's first reading alone
    assert [round(f, -3) for f in r["regulated"]["lost"]] == [10000.0]
    assert [round(m["f"], -3) for m in r["missing"]] == [10000.0] and "no tone" in r["missing"][0]["why"]
    assert any("heard no tone" in c["text"] and "not raised" in c["text"] for c in r["checks"])
    assert len(r["steps"]) == 2 and "a reading of step 3" in r["stopped"]           # what reached the load still ends it


@pytest.mark.parametrize("settled", [False, True])
def test_a_reading_with_no_tone_brought_down_is_still_said_though_the_next_heard_it(settled):
    # safety-f03-b6-1: the held L hears no tone on the 10 kHz step's first reading alone, where R's gain has risen 8 dB:
    # that reading is brought down and the next one hears the tone and is kept, and the step was left out of `lost` and
    # nothing said of it, though the help says a reading whose held input heard no tone is said
    state = {"n": 0}

    class Once(TwoChannels):
        hl = staticmethod(lambda f: (1e-7 if state["n"] <= 1 else 0.25) if f > 8000 else 0.25)
        hr = staticmethod(lambda f: 10 ** (-4 / 20) if f > 8000 else 0.25)

        def _process(self, out, delay, started, frames_before, rng):
            got = self._played(out)
            if got is not None and (int(np.argmax(got[0][1:])) + 1) * got[1] > 8000:
                state["n"] += 1
            return super()._process(out, delay, started, frames_before, rng)

    fake = Once(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0)
    r, _ = held_run(fake, {"loadWatts": 5.0, "ceiling": 12.0}, path={"chan": "Both"}, points="1k, 5k, 10k, 12k",
                    settle=ST.defaults()["tvf"]["settle"] if settled else None)
    assert [round(f, -3) for f in r["regulated"]["lost"]] == [10000.0] and not r.get("missing")
    assert [round(st["f"], -3) for st in r["steps"]] == [1000.0, 5000.0, 10000.0]
    assert ("At 10 kHz the held input (IN L) heard no tone: the generator was not raised on that reading, and the step "
            "was read again, lower, and kept from a reading that held its tone.") in [c["text"] for c in r["checks"]]


def test_a_step_whose_take_ended_with_no_tone_is_not_said_to_be_missed():
    # lostLast: the take ended on a reading with no tone (missed is for a device whose gain moves, not a lost block); a
    # run kept before lostLast was says so by lost alone
    reg = lambda lost, last: dict({"tries": 2, "held": False, "capped": False, "why": None, "lost": lost,  # noqa: E731
                                   "ceilingTries": 0}, **({} if last is None else {"lostLast": last}))
    meta = {"channels": "L", "steps": [{"f": 5000.0, "regulated": reg(True, False)}, {"f": 8000.0, "regulated": reg(True, True)},
                                        {"f": 9000.0, "regulated": reg(True, None)}]}
    assert E.regulated_summary(meta)["missed"] == [5000.0] and E.regulated_summary(meta)["lost"] == [5000.0, 8000.0, 9000.0]
    texts = [c["text"] for c in E.regulated_checks(meta)]
    assert any(t.startswith("At 8 kHz, 9 kHz the held input") and t.endswith("the step was kept as read.") for t in texts), texts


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


# A held sweep's limit is the level each step will really play. A step starts where the one before was held, so a gain
# that rises across the band is no reason to stop; a first step away from where the gain was read is approached from
# below; and every block a step plays, kept or not, counts against the load's rating.

class Shelf:
    """A first-order shelf as the device's output stage: `boost_db` below `corner` Hz (low) or above it (high), 0 dB on
    the other side (bilinear, carried across the stream's chunks)."""
    def __init__(self, boost_db, corner, low):
        self.g, self.f0, self.low = 10 ** (boost_db / 20), corner, low

    def apply(self, v, fs, carry=None, key=""):
        w = 2 * fs * math.tan(math.pi * self.f0 / fs)
        k = 2.0 * fs
        if self.low:                                   # (s + w) / (s + w/g)
            wp = w / self.g
            b0, b1, a1 = (k + w) / (k + wp), (w - k) / (k + wp), (wp - k) / (k + wp)
        else:                                          # (g s + w) / (s + w)
            b0, b1, a1 = (self.g * k + w) / (k + w), (w - self.g * k) / (k + w), (w - k) / (k + w)
        xp, yp = (carry.get(key) if carry is not None else None) or (0.0, 0.0)
        v = np.asarray(v, dtype=float)
        y = np.empty_like(v)
        for i in range(len(v)):
            yp = b0 * v[i] + b1 * xp - a1 * yp
            xp = v[i]
            y[i] = yp
        if carry is not None and len(v):
            carry[key] = (float(xp), float(yp))
        return y


def shelf_run(shelf, regulate, tvf):
    """A frequency sweep set at 1 V at the output of a device with a shelf, into 8 ohm rated 0.5 W (2 V RMS); the RMS
    of every block recorded at the device, volts, logged."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_out=shelf)
    qa = QA403(fake, relock_s=0, settle_s=0.0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "A tone control", "load": 8.0, "loadWatts": 0.5,
                                                      "ceiling": 0.0},
                                          "tvf": dict({"drive": "Output volts", "outV": 1.0, "regulate": regulate, "settle": None,
                                                       "floor": "Off", "fft": 8192}, **tvf)})
    qa.arm(E.arm_dbv("tvf", s), output="balanced")
    log = []
    inner = qa.record

    def record(n, tone_hz=None, tone_dbv=None, **kw):
        rec = inner(n, tone_hz=tone_hz, tone_dbv=tone_dbv, **kw)
        if tone_hz is not None:
            log.append(float(np.sqrt(np.mean((rec.left - rec.left.mean()) ** 2))))
        return rec
    qa.record = record
    return E.Ctx(qa, s), s, log


def test_a_held_sweep_isnt_stopped_by_a_gain_that_rises_across_the_band():
    ctx, s, log = shelf_run(Shelf(9.0, 3000.0, low=False), "On", {"pts": "3", "start": 1000.0})
    r = E.analyse_tvf(E.acquire_tvf(ctx), s)
    assert not r["stopped"] and r["steps"][-1]["f"] > 19000
    assert max(log) < 1.2                               # every block near the 1 V target: the 2 V limit never in sight
    assert r["regulated"]["held"] == len(r["steps"])


LIMIT_V = 2.0 * 10 ** (0.1 / 20)                         # 0.5 W into 8 ohm, and the parts check's 0.1 dB


def test_a_first_step_far_from_the_probe_is_approached_from_below():
    # 15 dB of bass boost (the help's own tone-control example): the probe reads the gain at 1 kHz, and 20 Hz played at
    # the generator level it gives put 5 V into the 0.5 W load before the output was held
    ctx, s, log = shelf_run(Shelf(15.0, 450.0, low=True), "On", {"pts": "1"})
    r = E.analyse_tvf(E.acquire_tvf(ctx), s)
    assert max(log) <= LIMIT_V
    assert r["regulated"]["held"] == len(r["steps"]) and r["steps"][0]["f"] < 25
    assert r["levelTop"] is not None and 10 ** (r["levelTop"] / 20) <= LIMIT_V
    assert not any(c["level"] == "bad" for c in r["checks"])


def test_a_first_step_far_from_the_probe_that_would_pass_the_limit_isnt_played():
    ctx, s, log = shelf_run(Shelf(15.0, 450.0, low=True), "Off", {"pts": "1"})
    with pytest.raises(E.MeasureError, match="step 1 would put about"):
        E.acquire_tvf(ctx)
    assert log and max(log) <= LIMIT_V                   # the probe's blocks and one block 20 dB under the step: nothing more


class BassGate(FakeAnalyzer):
    """A device whose bass (under 500 Hz) is shut 40 dB down while its level is low (a gate, an expander)."""
    def _process(self, out, delay, started, frames_before, rng):
        got = self._played(out)
        if got is not None:
            mag, bin_hz, dbv = got
            f = (int(np.argmax(mag[1:])) + 1) * bin_hz
            if f < 500 and dbv < -26.0:                  # each leg of the balanced output: -20 dBV from the generator
                l, r = P.deinterleave_out(out)
                out = P.interleave_out(l * 0.01, r * 0.01)
        return super()._process(out, delay, started, frames_before, rng)


def test_a_first_step_read_low_under_its_level_starts_no_higher_than_the_plan():
    # the block 20 dB under the step reads the gate shut (40 dB less gain): starting from that would put the generator at
    # the ceiling and 3.16 V into the 0.5 W load once the gate opened; the step starts at the plan's level instead
    fake = BassGate(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=10.0)
    qa = QA403(fake, relock_s=0, settle_s=0.0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 0.5, "ceiling": 0.0},
                                          "tvf": {"drive": "Output volts", "outV": 1.0, "regulate": "On", "pts": "Custom",
                                                  "list": "100, 1k", "fft": 8192, "settle": None, "floor": "Off"}})
    qa.arm(E.arm_dbv("tvf", s), output="balanced")
    r = E.analyse_tvf(E.acquire_tvf(E.Ctx(qa, s)), s)
    assert 10 ** (r["levelTop"] / 20) <= LIMIT_V and not r["stopped"]
    assert r["regulated"]["held"] == len(r["steps"]) == 2


class _HalfAChange(FakeAnalyzer):
    """The first block at `hz` plays the stream before for the first `share` of it, then its own, once; the device is
    `low_db` quieter at `hz`, so what is left of the tone before stands over the tone asked for."""
    def __init__(self, hz, share, low_db, **kw):
        super().__init__(**kw)
        self.hz, self.share, self.low_db, self.done, self.prev = hz, share, low_db, False, None

    def _process(self, out, delay, started, frames_before, rng):
        import numpy as np
        from qa403 import protocol as P
        got = self._played(out)
        if got is not None:
            mag, bin_hz, _ = got
            f = (int(np.argmax(mag[1:])) + 1) * bin_hz
            at = abs(f - self.hz) < 0.01 * self.hz
            l, r = (a.copy() for a in P.deinterleave_out(out))
            if at:
                l *= 10 ** (self.low_db / 20); r *= 10 ** (self.low_db / 20)
            this = P.interleave_out(l, r)
            if at and not self.done and self.prev is not None:
                self.done = True
                pl, pr = P.deinterleave_out((self.prev * (len(this) // len(self.prev) + 1))[:len(this)])
                cut = int(self.share * len(l))
                l[:cut], r[:cut] = pl[:cut], pr[:cut]
                this = P.interleave_out(l, r)
            if not at:
                self.prev = this
            out = this
        return super()._process(out, delay, started, frames_before, rng)


def _top_played(share):
    import numpy as np
    fake = _HalfAChange(5000.0, share, -10.0, wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "Amp", "load": 8.0, "ceiling": 12.0},
                                          "tvf": {"drive": "Output watts", "outW": 1.0, "regulate": "On", "pts": "Custom",
                                                  "list": "1k, 5k, 10k", "fft": 8192, "settle": None, "floor": "Off", "range": "Auto"}})
    qa.arm(E.arm_dbv("tvf", s), output="balanced")
    levels, inner = [], fake._stream

    def _stream(out):
        got = fake._played(out)
        if got is not None:
            levels.append(got[2] + 20 * math.log10(2))
        return inner(out)
    fake._stream = _stream
    E.analyse_tvf(E.acquire_tvf(E.Ctx(qa, s)), s)
    return max(levels)


def test_a_reading_under_a_louder_line_does_not_move_the_generator_up():
    """A step's proof lets a tone heard under a louder line hold (the line is named), and the regulation loop's guard
    used the same proof: a block that still held part of the tone before read low at the tone asked for, and the
    generator went up on it, 2 to 3.7 dB past what the target needs (1 W into 8 ohm through a device 10 dB down at
    5 kHz needs -0.97 dBV in; +2.68 dBV was played). A reading moves the generator up only where its own tone is the
    strongest line."""
    for share in (0.45, 0.5):
        assert _top_played(share) <= -0.97 + 0.1, share


def test_a_step_after_a_dip_starts_within_the_rating_at_the_highest_gain_heard():
    """A step starts where the one before was held, and that step's gain was 10 dB down (a notch, a dip at 5 kHz): the
    10 kHz step, the gain back at 20 dB, used to take its first reading 10 dB past where 1 W into 8 ohm needs, +19 dBV
    against the +10.8 dBV the 1.5 W rating allows, before the sweep stopped. A step starts no higher than the highest gain
    heard on any input so far in the sweep allows under the limit."""
    seen = []
    dip = staticmethod(lambda f: 10 ** (-10 / 20) if 4000 < f < 6000 else 1.0)

    class Logged(TwoChannels):
        hl = hr = dip

        def _process(self, out, delay, started, frames_before, rng):
            got = self._played(out)
            if got is not None:
                f = (int(np.argmax(got[0][1:])) + 1) * got[1]
                seen.append(10 ** ((got[2] + 20 * math.log10(2) + 20 + 20 * math.log10(self.hr(f))) / 20))   # the load, V
            return super()._process(out, delay, started, frames_before, rng)

    fake = Logged(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0)
    r, _ = held_run(fake, {"loadWatts": 1.5, "ceiling": 12.0}, points="1k, 5k, 10k")
    assert max(seen) <= 3.464 * 10 ** (0.1 / 20)                                    # 1.5 W into 8 ohm is 3.464 V
    assert not r.get("stopped") and len(r["steps"]) == 3
    assert r["regulated"]["held"] == 3


# A held output comes up on a gain that rises with the level (an expander, a gate opening) without putting the load past
# its rating: each move up takes at most half the room left under it, less where the gain was seen to rise, and is read
# again before the next.

class _LevelGain(FakeAnalyzer):
    """Bass (under 500 Hz) at the full gain while the generator is at `thr` dBV a leg or more, `shut_db` lower under it
    (`slope` > 0: lower by `slope` dB a dB under `thr` instead, to `shut_db` at most); the treble `top_db` down. Never up
    past the generator's own level (the DAC's full scale)."""
    top_db, shut_db, thr, slope = 4.0, 2.5, -30.0, 0.0

    def _process(self, out, delay, started, frames_before, rng):
        got = self._played(out)
        if got is not None:
            mag, bin_hz, dbv = got
            f = (int(np.argmax(mag[1:])) + 1) * bin_hz
            down = (min(self.shut_db, self.slope * (self.thr - dbv)) if self.slope else self.shut_db) if dbv < self.thr else 0.0
            g = 10 ** (-(self.top_db if f >= 500 else down) / 20)
            l, r = P.deinterleave_out(out)
            out = P.interleave_out(l * g, r * g)
        return super()._process(out, delay, started, frames_before, rng)


def level_run(fake, out_v, points=None, ceiling=6.0):
    """A held frequency sweep at `out_v` into 8 ohm rated 0.5 W (2 V RMS); every toned block's RMS at the device, volts."""
    qa = QA403(fake, relock_s=0, settle_s=0.0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 0.5, "ceiling": ceiling},
                                          "tvf": {"drive": "Output volts", "outV": out_v, "regulate": "On",
                                                  **({"pts": "Custom", "list": points} if points else {"pts": "1"}),
                                                  "settle": None, "floor": "Off", "fft": 8192}})
    qa.arm(E.arm_dbv("tvf", s), output="balanced")
    log, inner = [], qa.record

    def record(n, tone_hz=None, tone_dbv=None, **kw):
        rec = inner(n, tone_hz=tone_hz, tone_dbv=tone_dbv, **kw)
        if tone_hz is not None:
            log.append(float(np.sqrt(np.mean((rec.left - rec.left.mean()) ** 2))))
        return rec
    qa.record = record
    return E.analyse_tvf(E.acquire_tvf(E.Ctx(qa, s)), s), log


@pytest.mark.parametrize("out_v,top_db,shut_db", [(1.9, 4.0, 2.5), (1.6, 6.0, 3.0)])
def test_a_gain_that_rises_with_the_level_is_approached_within_the_rating(out_v, top_db, shut_db):
    # gate-b18-n3: the bass read 2.5 (3) dB low 20 dB under the first step (the expander shut there), and the step played
    # at the gain read there: 2.53 V (2.26 V) into the 2 V the load is rated for once it opened
    fake = _LevelGain(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0 + top_db)
    fake.top_db, fake.shut_db = top_db, shut_db
    r, log = level_run(fake, out_v)
    assert max(log) <= LIMIT_V
    assert not r["stopped"] and r["regulated"]["held"] == len(r["steps"]) == 11


@pytest.mark.parametrize("kw", [{}, {"dut_clip_v": 2.8, "dut_knee": 0.6}])
def test_a_linear_device_and_a_compressor_are_held_as_before(kw):
    for out_v in (1.0, 1.9):
        r, log = level_run(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0, **kw), out_v)
        assert max(log) <= LIMIT_V
        assert not r["stopped"] and r["regulated"]["held"] == len(r["steps"]) == 11
        assert all(abs(st["L"]["fundamental"] - 20 * math.log10(out_v)) <= 0.1 for st in r["steps"])


def test_a_reading_past_the_rating_on_a_compressor_is_brought_under_it_by_the_fall_seen():
    # a gate that jumps 8 dB open between two blocks can't be foreseen; brought down by the gain read past the rating, a
    # compressor near its clip level (its gain higher lower down) stayed past it for six more blocks; by the output's fall
    # per dB the step has read, one more at most
    fake = _LevelGain(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=2.4, dut_knee=0.6)
    fake.top_db, fake.shut_db, fake.thr = 8.0, 8.0, -16.0
    r, log = level_run(fake, 1.9)
    assert 1 <= len([v for v in log if v > LIMIT_V]) <= 2
    assert "that wasn't kept put about" in r["stopped"]


def test_the_step_after_one_held_short_starts_up_by_half_the_room_at_most(monkeypatch):
    # an expander (the bass 0.5 dB lower a dB under -17 dBV a leg): with no move up past a take's first reading, 18 Hz is
    # held 5.6 dB short, under where the expander opens, and 41 Hz used to start that whole shortfall up in one move, at
    # the gain read lower down: 2.28 V into the 2 V the load is rated for
    from qa403 import sweep as SW
    monkeypatch.setattr(SW, "REGULATE_APPROACH_MAX", 0, raising=False)
    fake = _LevelGain(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=16.0)
    fake.top_db, fake.shut_db, fake.slope, fake.thr = 4.0, 30.0, 0.5, -17.0
    r, log = level_run(fake, 1.9, points="18, 41, 1k")
    assert max(log) <= LIMIT_V
    assert not r["stopped"] and len(r["steps"]) == 3


def test_a_step_not_held_says_how_many_readings_it_took():
    # the moves up by half the room come on top of the four tries: "after 4 readings" was said of a step that took nine
    reg = lambda tries: {"tries": tries, "held": False, "capped": False, "why": None, "lost": False, "lostLast": False,  # noqa: E731
                         "ceilingTries": 0}
    meta = {"channels": "L", "steps": [{"f": 18.0, "regulated": reg(9)}, {"f": 41.0, "regulated": reg(4)}]}
    texts = [c["text"] for c in E.regulated_checks(meta)]
    assert any(t.startswith("At 18 Hz, 41 Hz the output wasn't within 0.1 dB after 4 to 9 readings") for t in texts), texts
    meta["steps"] = meta["steps"][1:]
    assert any("after 4 readings:" in c["text"] for c in E.regulated_checks(meta))


@pytest.mark.parametrize("ratio,thr,depth,open_db", [(4.0, -12.0, 10.0, 0.0), (3.0, -8.0, 10.0, 4.0), (2.5, -8.0, 30.0, 4.0)])
def test_a_move_from_below_reads_at_the_step_s_own_start_and_by_the_rise_last_read(ratio, thr, depth, open_db):
    # a smooth bass expander, 1:ratio under `thr` dBV a leg, `depth` dB at most. (1) Open at the plan's level: starting
    # there had held 2.0 V, and coming up on it from the sighting by half the room at the gain read lower down went
    # 2.75 dB past it, 2.61 V into the 2 V the load is rated for; no move from below now passes that level unread.
    # (2) and (3): the rise read at 18 Hz was forgotten at 41 Hz, whose first move took 1.26 V to 2.48 V (2.09 V)
    fake = _LevelGain(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0 + open_db)
    fake.top_db, fake.shut_db, fake.slope, fake.thr = open_db, depth, ratio - 1.0, thr
    r, log = level_run(fake, 1.9)
    assert max(log) <= LIMIT_V
    assert not r["stopped"] and len(r["steps"]) == 11


def test_a_steep_rise_over_a_move_under_0_2_db_sizes_the_next_move():
    # sweeps-f13 (gate-b18-n3-again): a bass expander 1:3 whose knee lies 0.1 dB over the step's first reading. The move
    # of 0.1 dB up to the level the step would have started at read the output 0.3 dB up, but readings nearer than
    # REGULATE_RATE_MIN_DB were not used for the rise, so the next move went up by half the room at 1 dB a dB: 5.36 V into
    # the 2 V the load is rated for. The steeper rise over the small move now counts, less the readings' scatter.
    fake = _LevelGain(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0)
    fake.top_db, fake.shut_db, fake.slope = 0.0, 19.45, 2.0
    fake.thr = -12.55 + fake.shut_db / fake.slope      # shut all the way under -12.55 dBV a leg, open at -2.8
    r, log = level_run(fake, 1.9, points="18, 1k")
    assert max(log) <= LIMIT_V
    assert not r["stopped"] and len(r["steps"]) == 2


def off_run(fake, out_v):
    """A frequency sweep set at `out_v` at the output, Hold Off, into 8 ohm rated 0.5 W (2 V RMS): the result (or the
    MeasureError it ended in) and every toned block's RMS at the device, volts."""
    qa = QA403(fake, relock_s=0, settle_s=0.0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 0.5, "ceiling": 6.0},
                                          "tvf": {"drive": "Output volts", "outV": out_v, "regulate": "Off", "pts": "1",
                                                  "settle": None, "floor": "Off", "fft": 8192}})
    qa.arm(E.arm_dbv("tvf", s), output="balanced")
    log, inner = [], qa.record

    def record(n, tone_hz=None, tone_dbv=None, **kw):
        rec = inner(n, tone_hz=tone_hz, tone_dbv=tone_dbv, **kw)
        if tone_hz is not None:
            log.append(float(np.sqrt(np.mean((rec.left - rec.left.mean()) ** 2))))
        return rec
    qa.record = record
    try:
        return E.analyse_tvf(E.acquire_tvf(E.Ctx(qa, s)), s), log
    except E.MeasureError as e:
        return e, log


@pytest.mark.parametrize("out_v,top_db,shut_db", [(1.5, 4.0, 2.5), (1.3, 6.0, 3.0)])
def test_hold_off_comes_up_on_its_first_step_from_the_sighting_reading_on_the_way(out_v, top_db, shut_db):
    # b19-holdoff-first-step: bass that opens 2.5 (3) dB more between the block 20 dB under the first step and the step
    # itself. Hold Off played the step at the plan's level straight after that block, at the gain read there: 2.38 V
    # (2.59 V) into the 2 V the load is rated for. It now comes up by half the room at most, reading each block, and
    # doesn't play the step where those readings show it would pass the rating.
    fake = _LevelGain(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0 + top_db)
    fake.top_db, fake.shut_db = top_db, shut_db
    r, log = off_run(fake, out_v)
    assert max(log) <= LIMIT_V
    assert isinstance(r, E.MeasureError) and "step 1 would put about" in str(r)


def test_a_refused_first_step_says_its_figure_is_the_gain_read_under_it_and_what_was_played():
    # sweeps-f01-words: a device that compresses softly near its top (clip 2.8 V, knee 0.6), Hold Off at 1.9 V into the
    # 2 V the load is rated for. The step is refused, rightly (reading nearer drove a device whose gain jumps up past the
    # rating), but 'step 1 would put about +6.1 dBV on the inputs' was stated as what the step would do, when the device
    # would put out 1.9 V: the figure is the gain read 20 dB under the step carried up to it. The refusal stays and the
    # blocks played are the same (one block 20 dB under, 0.2 V); the words say where the figure comes from and what the
    # block read to get it put out.
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0, dut_clip_v=2.8, dut_knee=0.6)
    r, log = off_run(fake, 1.9)
    assert isinstance(r, E.MeasureError), r
    text = str(r)
    assert text.startswith("step 1 would put about +6.1 dBV on the inputs, going by the gain read 20 dB under its level, above "), text
    assert "the block played to read that gain put about -13.9 dBV on the inputs" in text, text
    assert "A device that compresses near its top would come in lower" in text and "Hold On" in text, text
    assert max(log) <= LIMIT_V and max(log[-1:]) == pytest.approx(0.201, abs=0.003), log   # nothing louder than before
    assert max(log) == pytest.approx(1.899, abs=0.003), log                                  # the probe's own blocks at 1 kHz


def test_hold_off_near_the_rating_still_plays_a_linear_device_s_first_step_at_its_level():
    r, log = off_run(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0), 1.9)
    assert max(log) <= LIMIT_V
    assert not r["stopped"] and len(r["steps"]) == 11
    assert all(abs(st["L"]["fundamental"] - 20 * math.log10(1.9)) <= 0.1 for st in r["steps"])


@pytest.mark.parametrize("out_v,ratio,open_db", [(1.9, 2.0, 0.0), (1.6, 3.0, 1.0)])
def test_hold_off_reads_nearer_before_it_refuses_a_first_step_on_a_rise_read_far_under_it(out_v, ratio, open_db):
    # a smooth bass expander, 1:ratio under -16 dBV a leg, 10 dB deep, fully open before the step's level, where it puts
    # 1.9 V (1.8 V) into the 2 V the load is rated for. The rise read between the block 20 dB under the step and the
    # next, 15 dB under it, was extended to the step's level and the sweep refused: 'step 1 would put about +7.5 dBV
    # ..., going by the output's rise read under it (1.6 dB a dB of the generator)'. It now refuses at once only where
    # the step passes the rating even at 1 dB a dB from the last block, and otherwise reads nearer first.
    fake = _LevelGain(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0 + open_db)
    fake.top_db, fake.shut_db, fake.slope, fake.thr = open_db, 10.0, ratio - 1.0, -16.0
    r, log = off_run(fake, out_v)
    assert max(log) <= LIMIT_V
    assert not isinstance(r, E.MeasureError), str(r)
    assert not r["stopped"] and len(r["steps"]) == 11


# The careful approach (tvf.approach "Careful", off by default; b20-careful-approach): readings under a knee say nothing
# of the gain above it, so no move sized from them keeps the rating there. Careful bounds the move itself: no move up
# toward the level limit is larger than about 1 dB, each block read before the next.

def careful_run(fake, out_v, regulate, approach, points=None):
    """A frequency sweep set at `out_v` at the output into 8 ohm rated 0.5 W (2 V RMS): the result (or the MeasureError it
    ended in) and every toned block as (Hz, generator dBV, volts at the device)."""
    qa = QA403(fake, relock_s=0, settle_s=0.0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 0.5, "ceiling": 6.0},
                                          "tvf": {"drive": "Output volts", "outV": out_v, "regulate": regulate, "approach": approach,
                                                  **({"pts": "Custom", "list": points} if points else {"pts": "1"}),
                                                  "settle": None, "floor": "Off", "fft": 8192}})
    qa.arm(E.arm_dbv("tvf", s), output="balanced")
    log, inner = [], qa.record

    def record(n, tone_hz=None, tone_dbv=None, **kw):
        rec = inner(n, tone_hz=tone_hz, tone_dbv=tone_dbv, **kw)
        if tone_hz is not None:
            log.append((float(rec.tone_hz), float(tone_dbv), float(np.sqrt(np.mean((rec.left - rec.left.mean()) ** 2)))))
        return rec
    qa.record = record
    try:
        return E.analyse_tvf(E.acquire_tvf(E.Ctx(qa, s)), s), log
    except E.MeasureError as e:
        return e, log


def _largest_move_up(log, hz):
    """The largest move up of the generator between two blocks in a row at the tone nearest `hz`, dB."""
    at = [d for f, d, _ in log if abs(f - hz) < 1.0]
    return max([b - a for a, b in zip(at, at[1:])] + [0.0])


def _expander(ratio, thr, depth, open_db):
    """A smooth bass expander, 1:ratio under `thr` dBV a leg, `depth` dB at most, its bass `open_db` over the treble."""
    fake = _LevelGain(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0 + open_db)
    fake.top_db, fake.shut_db, fake.slope, fake.thr = open_db, depth, ratio - 1.0, thr
    return fake


def test_the_approach_is_normal_unless_set():
    assert ST.defaults()["tvf"]["approach"] == "Normal"
    assert ST.SCHEMA["tvf"]["approach"].choices == ("Normal", "Careful")


@pytest.mark.parametrize("ratio,thr,depth,open_db", [(4.0, -8.0, 10.0, 0.0), (2.5, -12.0, 10.0, 4.0), (4.0, -12.0, 30.0, 4.0),
                                                     (3.0, -8.0, 10.0, 0.0)])
def test_careful_holds_an_expander_within_the_rating(ratio, thr, depth, open_db):
    # a_grid (batch 20): Hold On came up on 18 Hz from the block 20 dB under it in moves of half the room at the gain read
    # under the expander's knee, 5 to 20 dB at a time: 3.45 V, 2.74 V, 2.86 V and 2.20 V into the 2 V the load is rated
    # for. Careful comes up 1 dB at most a block and holds every step at its target within the rating.
    r, log = careful_run(_expander(ratio, thr, depth, open_db), 1.9, "On", "Careful")
    assert max(v for *_, v in log) <= LIMIT_V
    assert _largest_move_up(log, 18.0) <= 1.0 + 1e-6
    assert not r["stopped"] and r["regulated"]["held"] == len(r["steps"]) == 11


@pytest.mark.parametrize("ratio", [2.5, 4.0])
def test_careful_hold_off_never_plays_the_step_straight_after_the_sighting(ratio):
    # off_grid (batch 20): a bass expander shut 30 dB at the block 20 dB under the first step read the gain that low, half
    # the room it left (23 dB) was more than the 20 dB to the step, and the step played at its level straight after it:
    # 2.94 V (2.86 V) into 2 V. Careful comes up 1 dB at a time and refuses the step, whose level would pass the rating.
    r, log = careful_run(_expander(ratio, -12.0, 30.0, 4.0), 1.9, "Off", "Careful")
    assert max(v for *_, v in log) <= LIMIT_V
    assert _largest_move_up(log, 18.0) <= 1.0 + 1e-6
    assert isinstance(r, E.MeasureError) and "step 1 would put about" in str(r)


def test_careful_hold_off_plays_a_step_within_the_rating():
    # an expander fully open before the step's level, within the rating there: played, come up on 1 dB at a time
    r, log = careful_run(_expander(2.0, -16.0, 10.0, 0.0), 1.9, "Off", "Careful")
    assert max(v for *_, v in log) <= LIMIT_V
    assert _largest_move_up(log, 18.0) <= 1.0 + 1e-6
    assert not isinstance(r, E.MeasureError), str(r)
    assert not r["stopped"] and len(r["steps"]) == 11


def test_careful_hold_off_whose_moves_run_out_short_of_the_step_doesnt_play_it(monkeypatch):
    from qa403 import sweep as SW
    monkeypatch.setattr(SW, "REGULATE_CAREFUL_APPROACH_MAX", 3)
    r, log = careful_run(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0), 1.9, "Off", "Careful")
    assert isinstance(r, E.MeasureError) and "step 1 wasn't played: coming up on it 1 dB at a time at most" in str(r)
    assert _largest_move_up(log, 18.0) <= 1.0 + 1e-6 and max(d for f, d, _ in log if f < 25) < -20.0


@pytest.mark.parametrize("regulate", ["On", "Off"])
def test_careful_on_a_linear_device_reads_as_normal_does(regulate):
    rn, _ = careful_run(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0), 1.9, regulate, "Normal")
    rc, log = careful_run(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0), 1.9, regulate, "Careful")
    assert max(v for *_, v in log) <= LIMIT_V and not rc["stopped"] and len(rc["steps"]) == 11
    assert all(abs(a["L"]["fundamental"] - b["L"]["fundamental"]) <= 0.1 for a, b in zip(rn["steps"], rc["steps"]))


@pytest.mark.parametrize("depth", [10.0, 30.0])
def test_an_overloaded_block_already_past_the_rating_isnt_played_again(depth):
    # gate note (batch 20): a block that overloaded the input on an Auto range read 2.44 V (2.47 V) into the 2 V the load
    # is rated for, low as an overloaded block reads, and the same level was played again on the range above: 2.80 V
    # (2.94 V). Nothing is played after it now, and the stop says why.
    r, log = careful_run(_expander(2.5, -12.0, depth, 4.0), 1.9, "Off", "Normal")
    first = next(i for i, (*_, v) in enumerate(log) if v > LIMIT_V)
    assert first == len(log) - 1, log[first:]
    said = str(r) if isinstance(r, E.MeasureError) else r["stopped"]
    assert "put at least about" in said and "wasn't played again on a higher one" in said, said


@pytest.mark.parametrize("approach,cap", [("Careful", "REGULATE_CAREFUL_APPROACH_MAX"), ("Normal", "REGULATE_APPROACH_MAX")])
def test_a_held_step_whose_moves_run_out_is_kept_with_its_run(approach, cap, monkeypatch, tmp_path):
    # gate (batch 21): a held step whose moves up ran out recorded whether it was held short as a numpy bool, which the
    # project's files don't take: the job failed 'not JSON: <class 'numpy.bool'>' as the run was saved, and the run and
    # its checks were lost. Careful, with its 1 dB moves, reaches that on an ordinary device; Normal only where its ten
    # moves run out. Through the controller, since the save is where it failed.
    import json
    from app.controller import Controller
    from app.store import Store, _json_default
    from qa403 import sweep as SW
    monkeypatch.setattr(SW, cap, 3)
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0, realtime=False)
    c = Controller(Store(tmp_path / "p", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, fake_factory=lambda: fake)
    try:
        c.new_project("P")
        c.patch_settings({"analyzer": {"settle": 0.1},
                          "session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 0.5, "ceiling": 6.0},
                          "tvf": {"drive": "Output volts", "outV": 1.9, "regulate": "On", "approach": approach, "pts": "1",
                                  "settle": None, "floor": "Off", "fft": 8192}})
        c.connect()
        info = c.hookup_info()
        if not info["confirmed"]:
            c.confirm_hookup([True] * len(info["checks"]), by="test")
        j = c.wait_job(c.run("tvf")["id"], 300)
        assert j["state"] == "done", j.get("error")
        r = c.results("tvf")["results"]
        assert r["steps"] and r["regulated"]["steps"] == len(r["steps"]) and r["regulated"]["held"] < len(r["steps"])
    finally:
        c.shutdown()
    assert json.dumps({"capped": np.bool_(True), "held": np.bool_(False)}, default=_json_default) == '{"capped": true, "held": false}'


def test_a_refused_first_step_advises_hold_on_only_where_the_sweep_has_it():
    # gate (batch 21): 'a lower level, or Hold On, which reads its way up to the step, is the way round' was said by
    # every stepped sweep that doesn't hold its output. Frequency response's Stepped method has no such setting, and a
    # Stepped frequency sweep shaped as the inverse of RIAA doesn't offer it: there the words advise a lower level only.
    def fake():
        return FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0, dut_clip_v=2.8, dut_knee=0.6)
    session = {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 0.5, "ceiling": 6.0}
    qa = QA403(fake(), relock_s=0, settle_s=0.0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"session": session, "fr": {"method": "Stepped", "drive": "Output volts", "outV": 1.9,
                                                                    "ppo": "ISO", "range": "Auto"}})
    assert "regulate" not in ST.SCHEMA["fr"]
    qa.arm(E.arm_dbv("fr", s), output="balanced")
    with pytest.raises(E.MeasureError) as e:
        E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(qa, s)), s)
    text = str(e.value)
    assert text.startswith("step 1 would put about") and text.endswith("would come in lower: a lower level is the way round"), text
    assert "Hold" not in text, text
    r, _ = off_run(fake(), 1.9)                       # a Stepped frequency sweep has the setting, and is told of it
    assert str(r).endswith("a lower level, or Hold On, which reads its way up to the step, is the way round"), str(r)


# What Careful didn't reach before (b21-careful-reach): the level found at 1 kHz before the sweep, a later step's first
# block at a frequency far from every gain read, and an inverse-RIAA sweep's generator going up by the curve.

class _Broadband(FakeAnalyzer):
    """An expander at every frequency: `slope` dB a dB down under `thr` dBV a leg, `shut_db` at most."""
    shut_db, thr, slope = 6.0, -12.0, 1.0

    def _process(self, out, delay, started, frames_before, rng):
        got = self._played(out)
        if got is not None:
            _, _, dbv = got
            g = 10 ** (-(min(self.shut_db, self.slope * (self.thr - dbv)) if dbv < self.thr else 0.0) / 20)
            l, r = P.deinterleave_out(out)
            out = P.interleave_out(l * g, r * g)
        return super()._process(out, delay, started, frames_before, rng)


def _moves_up(log, after=0):
    """The generator's moves up between toned blocks in a row, from block `after` on, dB."""
    return [b[1] - a[1] for a, b in zip(log[after:], log[after + 1:])]


@pytest.mark.parametrize("regulate", ["On", "Off"])
def test_careful_comes_up_on_the_level_set_at_1_khz_from_the_probe(regulate):
    # gate (batch 21): an expander shut 6 dB at the probe read its gain that low, and the trim's first reading, at the level
    # that gain led to, came up 34 dB in one move: 3.79 V into the 2 V the load is rated for, Careful set. Careful comes up
    # from the probe's level 1 dB at a time, each block read before the next.
    r, log = careful_run(_Broadband(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0), 1.9, regulate, "Careful")
    assert not isinstance(r, E.MeasureError), str(r)
    assert max(v for *_, v in log) <= LIMIT_V
    probe_end = max(i for i, (_, d, _) in enumerate(log) if abs(d - r["drive"]["probeDbv"]) < 1e-6)   # its last reading
    assert max(_moves_up(log, probe_end)) <= 1.0 + 1e-6
    assert r["drive"]["trimMoves"] > 20 and abs(r["drive"]["shortDb"]) <= 0.25


def test_careful_s_level_set_at_1_khz_is_within_the_rating_through_the_app(tmp_path):
    # the same through the controller, whose check of every block's level flagged the 3.79 V in red afterwards
    from app.controller import Controller
    from app.store import Store
    fake = _Broadband(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=12.0, realtime=False)
    c = Controller(Store(tmp_path / "p", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, fake_factory=lambda: fake)
    try:
        c.new_project("P")
        c.patch_settings({"analyzer": {"settle": 0.1},
                          "session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 0.5, "ceiling": 6.0},
                          "tvf": {"drive": "Output volts", "outV": 1.9, "regulate": "On", "approach": "Careful", "pts": "1",
                                  "settle": None, "floor": "Off", "fft": 8192}})
        c.connect()
        info = c.hookup_info()
        if not info["confirmed"]:
            c.confirm_hookup([True] * len(info["checks"]), by="test")
        j = c.wait_job(c.run("tvf")["id"], 300)
        assert j["state"] == "done", j.get("error")
        r = c.results("tvf")["results"]
        bad = [k["text"] for k in r.get("checks", []) if k["level"] == "bad"]
        assert not bad, bad
    finally:
        c.shutdown()


@pytest.mark.parametrize("regulate", ["On", "Off"])
def test_careful_sights_a_later_step_far_from_every_gain_read(regulate):
    # re-check (batch 21): the step after 1 kHz, at 200 Hz, where the bass is 3 dB over the 1 kHz gain, was played straight
    # at the generator level the step before ended at: 2.68 V into 2 V, held or not, Careful as Normal. Careful plays a
    # step far from every gain read (more than a third of an octave) 20 dB under the limit first, and comes up from there.
    fake = _LevelGain(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=15.0)
    fake.top_db, fake.shut_db, fake.thr = 3.0, 0.0, -100.0
    r, log = careful_run(fake, 1.9, regulate, "Careful", points="1k, 200, 18, 5k, 40")
    assert max(v for *_, v in log) <= LIMIT_V, [x for x in log if x[2] > LIMIT_V]
    at_200 = [d for f, d, _ in log if abs(f - 200) < 2]
    assert at_200 and at_200[0] <= max(d for f, d, _ in log if abs(f - 1000) < 5) - 15.0
    if regulate == "On":
        assert not r["stopped"] and len(r["steps"]) == 5
    else:                                              # not held: at 200 Hz the level set passes the rating, refused
        said = str(r) if isinstance(r, E.MeasureError) else r["stopped"]
        assert "step 2 would put about" in said, said


def test_careful_comes_up_on_an_inverse_riaa_sweep_s_curve_1_db_at_a_time():
    # gate (batch 21): an inverse-RIAA sweep, its output not held, moved the generator up by the curve from step to step,
    # 1.5 to 5.9 dB with no reading between (5 kHz to 10 kHz: 5.5 dB). Careful comes up on each step 1 dB at a time.
    qa = QA403(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=40.0), relock_s=0, settle_s=0.0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 0.5, "ceiling": 6.0},
                                          "tvf": {"drive": "Output volts", "outV": 0.1, "regulate": "Off", "approach": "Careful",
                                                  "emph": "RIAA inv", "pts": "1", "settle": None, "floor": "Off", "fft": 8192}})
    qa.arm(E.arm_dbv("tvf", s), output="balanced")
    log, inner = [], qa.record

    def record(n, tone_hz=None, tone_dbv=None, **kw):
        rec = inner(n, tone_hz=tone_hz, tone_dbv=tone_dbv, **kw)
        if tone_hz is not None:
            log.append((float(rec.tone_hz), float(tone_dbv)))
        return rec
    qa.record = record
    r = E.analyse_tvf(E.acquire_tvf(E.Ctx(qa, s)), s)
    assert not r["stopped"] and len(r["steps"]) == 11
    first = next(i for i, (f, _) in enumerate(log) if abs(f - 1000) > 5)      # the sweep's own blocks, the probe's past
    assert max(_moves_up(log, first)) <= 1.0 + 1e-6
    assert max(_moves_up(log, 2)) <= 1.0 + 1e-6                                # and the level found at 1 kHz first


class _Limiter(FakeAnalyzer):
    """A clean limiter: above `thr` dBV a leg at the generator its gain falls dB for dB, so its output holds."""
    thr = -20.0

    def _process(self, out, delay, started, frames_before, rng):
        got = self._played(out)
        if got is not None and got[2] > self.thr:
            g = 10 ** (-(got[2] - self.thr) / 20)
            l, r = P.deinterleave_out(out)
            out = P.interleave_out(l * g, r * g)
        return super()._process(out, delay, started, frames_before, rng)


def _beyond_run(fake, approach, ceiling):
    """A frequency sweep asked for 10 V at the output of a 26 dB device that doesn't give it, no load rating: the result
    (or the MeasureError it ended in) and the generator level of every block at 1 kHz."""
    qa = QA403(fake, relock_s=0, settle_s=0.0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "Amp", "load": 8.0, "ceiling": ceiling},
                                          "tvf": {"drive": "Output volts", "outV": 10.0, "regulate": "Off", "approach": approach,
                                                  "pts": "1", "settle": None, "floor": "Off", "fft": 8192}})
    qa.arm(E.arm_dbv("tvf", s), output="balanced")
    played, inner = [], qa.record

    def record(n, tone_hz=None, tone_dbv=None, **kw):
        if tone_hz is not None and abs(tone_hz - 1000) < 5:
            played.append(float(tone_dbv))
        return inner(n, tone_hz=tone_hz, tone_dbv=tone_dbv, **kw)
    qa.record = record
    try:
        return E.analyse_tvf(E.acquire_tvf(E.Ctx(qa, s)), s), played
    except E.MeasureError as e:
        return e, played


@pytest.mark.parametrize("ceiling", [0.0, 12.0])
def test_careful_drives_a_clipping_amplifier_no_further_than_normal_does(ceiling):
    # gate (batch 22): asked for 10 V of an amplifier clipping at 8 V peak, Careful's way up to the level set had no stop
    # for clipping: 1 dB at a time to the project's ceiling (+12 dBV in, 15 dB past where Normal stops), ending "reaching
    # it takes +13.00 dBV at the device, above the +12.0 dBV ceiling", as if a higher ceiling would do it.
    amp = lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=26.0, dut_clip_v=8.0, dut_knee=0.9, seed=2)  # noqa: E731
    n, normal = _beyond_run(amp(), "Normal", ceiling)
    c, careful = _beyond_run(amp(), "Careful", ceiling)
    assert isinstance(n, E.MeasureError) and "it is clipping" in str(n)
    assert isinstance(c, E.MeasureError) and "it is clipping" in str(c) and "ceiling" not in str(c), str(c)
    assert max(careful) <= max(normal) + 1e-6, (max(careful), max(normal))


@pytest.mark.parametrize("ceiling", [0.0, 12.0])
def test_careful_drives_a_limiter_no_further_than_normal_does(ceiling):
    # the same on a limiter holding 4 V, clean: Careful went on to the ceiling and refused there, where Normal stops 3 dB
    # over the level the probe's gain gives and runs with the shortfall flagged
    lim = lambda: _Limiter(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=26.0, seed=2)                     # noqa: E731
    n, normal = _beyond_run(lim(), "Normal", ceiling)
    c, careful = _beyond_run(lim(), "Careful", ceiling)
    assert not isinstance(n, E.MeasureError) and not isinstance(c, E.MeasureError), (str(n), str(c))
    assert max(careful) <= max(normal) + 1e-6, (max(careful), max(normal))
    assert c["drive"]["shortDb"] > 0.25 and not c["drive"].get("trimHeld")
    assert abs(c["drive"]["shortDb"] - n["drive"]["shortDb"]) < 0.05
    assert any(k["code"] == "short" and "a limiter" in k["text"] for k in E.run_flags("tvf", c))
