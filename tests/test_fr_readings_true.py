"""The frequency response's readings against devices whose response is known exactly: the verdict and the limit curve
with the right input as the reference, the channel match, delays a stepped sweep can't follow, an inverting device's
phase delay, the band's ends, the RIAA target's readings, the corners' passband, and the simulator's own latency."""
import math

import numpy as np
import pytest

from app import engine as E
from app import limits as LM
from app import settings as ST
from app.readings import readings_rows
from qa403 import QA403
from qa403 import measure as M
from qa403.fake import FakeAnalyzer


class Filter:
    """A device of known complex response H(f), with an optional extra delay (s), applied to the whole buffer."""
    def __init__(self, H, delay_s=0.0):
        self.H, self.delay_s = H, delay_s

    def apply(self, v, fs, carry=None, key=""):
        v = np.asarray(v, dtype=float)
        n = len(v)
        size = 1 << int(np.ceil(np.log2(2 * n)))
        f = np.fft.rfftfreq(size, 1.0 / fs)
        return np.fft.irfft(np.fft.rfft(v, size) * self.H(f) * np.exp(-2j * np.pi * f * self.delay_s), size)[:n]


class PerChannel:
    def __init__(self, left, right):
        self.left, self.right = left, right

    def apply(self, v, fs, carry=None, key=""):
        return (self.right if key.endswith("IN R") else self.left).apply(v, fs, carry, key)


def analyzer(left=None, right=None, noise=True):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, noise=noise)
    if left is not None:
        fake.dut_out = PerChannel(left, right or left)
    qa = QA403(fake, settle_s=0.0, relock_s=0, input_wiring="balanced")
    qa.connect()
    qa.arm(0.0, output="balanced")
    return qa


def measure(qa, **fr):
    s = ST.validate_patch(ST.defaults(), {"fr": dict({"level": -10.0, "range": "Auto"}, **fr)})
    raw = E.ACQUIRE["fr"](E.Ctx(qa, s))
    return raw, s, E.ANALYSE["fr"](raw, s)


def lowpass(hz):
    return lambda f: 1 / (1 + 1j * np.asarray(f, dtype=float) / hz)


def test_with_the_right_input_as_reference_the_verdict_and_the_curve_judge_l_over_r_only():
    """A flat 6 dB device fed by a source rolled off at 10 kHz: L over R is flat, so the verdict passes, and the
    'inside the limit' band and the limit curve run to the sweep's ends. Before, R (the reference) failed the verdict
    and the band stopped at 1.8 kHz, where L against the generator left 0.1 dB."""
    lp = lowpass(10000.0)
    qa = analyzer(Filter(lambda f: 2.0 * lp(f)), Filter(lp))
    raw, s, r = measure(qa, ref="Right input")
    assert r["reference"] == "Right input" and r["summary"].startswith("Flat within ±0.00")
    v = E.verdict("fr", r, {"fr": 0.1})
    assert v["pass"] and set(v["values"]) == {"L"} and set(v["perChannel"]) == {"L"} and v["values"]["L"] < 0.01
    assert set(v["within"]) == {"L"} and v["within"]["L"]["lo"]["beyond"] and v["within"]["L"]["hi"]["beyond"]
    curve = {"name": "±0.1 dB", "points": [[20.0, -0.1, 0.1], [20000.0, -0.1, 0.1]]}
    g = LM.grade_curve("fr", r, curve)
    assert set(g["channels"]) == {"L"} and g["channels"]["L"]["pass"] and g["pass"]
    # read against the generator, the same run's left channel is the source's roll-off and fails, both channels judged
    s2 = ST.validate_patch(s, {"fr": {"ref": "Generator"}})
    v2 = E.verdict("fr", E.analyse_fr(raw, s2), {"fr": 0.1})
    assert not v2["pass"] and set(v2["values"]) == {"L", "R"}


def test_the_channel_match_names_the_largest_difference_across_the_band():
    """R 0.5 dB below L at every frequency: the largest R-L across the band is -0.5 dB. Before, the row named 'largest
    across 20 Hz - 20 kHz' read 0.000 dB (the difference's change from 1 kHz)."""
    qa = analyzer(Filter(lambda f: np.ones_like(f, dtype=complex)), Filter(lambda f: 10 ** (-0.5 / 20) * np.ones_like(f, dtype=complex)))
    raw, s, r = measure(qa)
    mt = r["match"]
    assert mt["at1kDb"] == pytest.approx(-0.5, abs=0.01) and mt["bandMaxDb"] == pytest.approx(-0.5, abs=0.02) and mt["bandDevDb"] < 0.02
    assert 20 <= mt["bandMaxAt"] <= 20000
    rows = {x[0]: x[1:] for x in readings_rows("fr", r)}
    assert rows["  largest across 20 Hz – 20 kHz"][0].startswith("-0.5") or rows["  largest across 20 Hz – 20 kHz"][0].startswith("−0.5")
    assert rows["  its largest change from 1 kHz"][0].endswith("dB")


def test_an_inverting_device_reads_half_a_cycle_late_whichever_way_a_hair_of_phase_tips_it():
    """At +/-180 degrees the branch was set by round(phase / 360): a slight lag read half a cycle early (-503 us at
    1 kHz), a slight lead half a cycle late, and noise picked either from one run to the next."""
    f = np.geomspace(20, 20000, 300)
    i1k = int(np.argmin(abs(f - 1000)))
    for H in (-1 / (1 + 1j * f / 200000), -(1j * f / (1j * f + 0.5)), -np.ones_like(f, dtype=complex)):
        for wobble in (-0.01, 0.0, 0.01):
            pd = E._phase_delay(f, np.degrees(np.angle(H)) + wobble, 1000.0)
            assert pd[i1k] == pytest.approx(0.5e6 / f[i1k], abs=2.0) and pd[-1] == pytest.approx(25.0, abs=1.0)    # +half a cycle
    # a non-inverting device keeps its own branch: a lag reads late, a lead of under a quarter cycle early
    assert E._phase_delay(f, -np.degrees(np.arctan(f / 2000.0)), 1000.0)[i1k] > 0
    assert E._phase_delay(f, np.degrees(np.arctan(500.0 / f)), 1000.0)[i1k] < 0
