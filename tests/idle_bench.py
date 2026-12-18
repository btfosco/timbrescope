"""The simulated analyzer for the tests of the inputs that don't play (app.idle): one channel playing, the other input fed
more than the playing one three ways, and every acquisition recorded (what played, on which input range)."""
import math

import numpy as np

from app import engine as E
from app import idle as I
from app import settings as ST
from qa403 import QA403
from qa403.fake import FakeAnalyzer

GAIN_DB = 40.0                   # the device's gain: 20 V RMS out for -14 dBV in, under the generator's ceiling


class Bench(FakeAnalyzer):
    """The simulated analyzer with a gain before an input that the settings may or may not be told of (`before`, dB by
    input: a preamp, or a path with more gain to it), and anything else added at an input (`extra`: {input: f(t) ->
    volts}, a foreign tone)."""

    def __init__(self, before=None, extra=None, **kw):
        super().__init__(**kw)
        self.before = dict(before or {})
        self.extra = dict(extra or {})

    def _at_input(self, v, name, fs, in_range, adc_db, started, frames_before, rng, connected):
        v = v * 10 ** (self.before.get(name, 0.0) / 20)
        if name in self.extra:
            v = v + self.extra[name]((frames_before + np.arange(len(v))) / fs)
        return super()._at_input(v, name, fs, in_range, adc_db, started, frames_before, rng, connected)


# one channel playing (Left), IN R fed more: (wiring, gain before each input, the gain entered before IN R, the volts at
# the device's output that put 56.6 V peak on IN R, the volts that put 33.9 V there)
HOOKUPS = {
    "bridged": ({"IN L": "OUT L", "IN R": "OUT L±"}, {}, 0.0, 20.0, 12.0),             # twice the return
    "preamp": ({"IN L": "OUT L", "IN R": "OUT L±"}, {"IN R": 20.0}, 20.0, 2.0, 1.2),  # +20 dB entered before it, and bridged
    "path": ({"IN L": "OUT L", "IN R": "OUT L"}, {"IN R": 6.0206}, 0.0, 20.0, 12.0),   # 6 dB more gain to it, not entered
}


def bench(hookup: str, meas: str, group: dict, chan: str = "Left", patch=None, **fake_kw):
    """(qa, settings, played): played is every acquisition as made, (what played: dBV of a tone, or of the sine with a
    waveform's peak; the input range), silent ones as (None, range)."""
    wiring, before, ext_r, _, _ = HOOKUPS[hookup]
    fake = Bench(before, wiring=wiring, dut_gain_db=fake_kw.pop("dut_gain_db", GAIN_DB), **fake_kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    p = {"path": {"chan": chan, "mode": "Unbalanced", "extR": ext_r}, meas: group}
    if meas == "zout":                          # Output impedance measures a named device into a named load
        p["session"] = {"dut": "device", "device": "Amp", "load": 8.0}
    for k, v in (patch or {}).items():
        p[k] = dict(p.get(k) or {}, **v)
    s = ST.validate_patch(ST.defaults(), p)
    E.set_bench(qa, s)
    qa.arm(E.arm_dbv(meas, s), output="unbalanced", channels="L" if chan == "Left" else "R" if chan == "Right" else "LR")
    played = []
    rec, wave = qa.record, qa.record_waveform

    def record(n, *a, **kw):
        lv = kw.get("tone_dbv")
        played.append((None if lv is None else round(float(lv), 6), qa.input_range))
        return rec(n, *a, **kw)

    def record_waveform(n, left=None, right=None, **kw):
        pk = max((float(np.max(np.abs(x))) for x in (left, right) if x is not None and len(x)), default=0.0)
        played.append((round(20 * math.log10(pk / math.sqrt(2)), 6) if pk > 0 else None, qa.input_range))
        return wave(n, left=left, right=right, **kw)
    qa.record, qa.record_waveform = record, record_waveform
    return qa, s, played


def loudest(played) -> float:
    return max(lv for lv, _ in played if lv is not None)


def said(e) -> tuple:
    """(the input named, the volts said) of a refusal or a stop for an input that doesn't play."""
    w = str(e)
    v = float(w.split("would put about ")[1].split(" V peak on IN ")[0])
    return w.split(" V peak on IN ")[1][0], v


def dbv(v_rms: float) -> float:
    return 20 * math.log10(v_rms)


def holds(monkeypatch, on: bool) -> None:
    monkeypatch.setattr(I, "HOLDS", on)
