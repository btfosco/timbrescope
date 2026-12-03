"""A record does not start while the input is still settling (dac.run.offset_motion, Runner's wait for the input's
offset; the setting dac.settleS).

What the bench showed: low-tone records begun while an offset of about a millivolt still settled at the analyzer's
AC-coupled input (a time constant near 0.25 s), after a tone started or the input range changed. Read as timing it is
2 r / (A w^2) for an offset slope r: tens to hundreds of nanoseconds in the first block of a 20 Hz tone, which the
block check took for slips and the record's own clock fit took into its ratio and drift; the same slope moves the
offset from one period to the next, which the period comparison reads. The detectors are not changed: the record
waits instead.

The simulated analyzer here has its input coupling on, at 0.64 Hz (0.25 s), its capacitor following the simulated DAC
between records; a range change leaves a 1 mV offset settling with the same time constant (qa403.fake's
range_settle_v), the bench's shape. Where 0.9.1's level wait would cover the settling by chance (its probes run a
second or two at 20 Hz on the simulated analyzer), the level wait is made to end on its first probe, as it may on a
real tone that stands steady at once. The figures and tolerances are this file's own."""
from __future__ import annotations

import dataclasses
import math
import tempfile
from pathlib import Path

import numpy as np
import pytest

import dac.native as N
from app import dacanalyse as DA
from app import dacsource as DS
from app import engine as E
from app import settings as ST
from dac import capture as CP
from dac import run as RUN
from dac.model import Line, spec
from dac.sim.dac import SimulatedDac
from dac.sim.faults import fault
from dac.sink.base import Device, OpenRequest
from dac.sink.simulated import SimulatedSink
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer

from test_dac_app_acquire import DAC_71

FS = 192000
TAU_HZ = 1.0 / (2.0 * math.pi * 0.25)        # the bench's settling, 0.25 s
RANGE_V = 1e-3                               # ... and its size after a range change


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, str(tmp_path_factory.mktemp("native")))
    N.reset()
    yield
    mp.undo()
    N.reset()


# ------------------------------------------------------------------------------------------------ the rule itself

def _tone(f, a=3.44, v0=0.0, tau=0.25, seconds=0.5, noise=3e-6, seed=1):
    t = np.arange(int(seconds * FS)) / FS
    x = a * np.cos(2.0 * math.pi * f * (1.0 - 4.6e-6) * t + 0.3) + np.random.default_rng(seed).normal(0.0, noise, len(t))
    return x + v0 * np.exp(-t / tau)


def _line(f):
    return [Line(f, 1, 0.5, 0.0, "L")]


@pytest.mark.parametrize("f", (20.0, 39.91, 1000.0, 20000.0))
def test_a_settled_input_is_settled(f):
    o = RUN.offset_motion(_tone(f), np.zeros(int(0.5 * FS)), FS, _line(f), at="start", period_s=1.0)
    assert o is not None and o["settled"], o


def test_the_bench_settling_is_read_as_the_timing_it_would_cost():
    # 1 mV at 0.25 s on a 3.44 V 20 Hz tone: the first window's mean slope about 3.3 mV/s, 2 r / (A w^2) about 120 ns
    o = RUN.offset_motion(_tone(20.0, v0=1e-3), np.zeros(int(0.5 * FS)), FS, _line(20.0), at="start")
    assert not o["settled"] and 80e-9 < o["errorS"] < 160e-9, o
    # the same at 1 kHz is under a twentieth of a nanosecond of timing; what it moves from one period to the next is
    # what is left to judge
    o = RUN.offset_motion(_tone(1000.0, v0=1e-3), np.zeros(int(0.5 * FS)), FS, _line(1000.0), at="start")
    assert o["errorS"] < 0.1e-9 and o["settled"], o
    o = RUN.offset_motion(_tone(1000.0, v0=1e-3), np.zeros(int(0.5 * FS)), FS, _line(1000.0), at="start",
                          period_s=1.0)
    assert not o["settled"] and o["stepV"] > 10 * o["noiseV"], o


def test_where_the_rule_does_not_apply_there_is_no_answer():
    x = _tone(20.0)
    assert RUN.offset_motion(x, x, FS, []) is None                                  # no line played
    assert RUN.offset_motion(x[:1000], x[:1000], FS, _line(20.0)) is None            # not one cycle
    quiet = np.random.default_rng(2).normal(0.0, 3e-6, len(x))
    assert RUN.offset_motion(quiet, quiet, FS, _line(20.0)) is None                 # the line not over the noise


# ------------------------------------------------------------------------------------------------ the runner

class Bench:
    """A FakeAnalyzer with its coupling and a SimulatedSink whose DAC is the analyzer's source (as test_dac_run's)."""

    def __init__(self, root, *, coupling=TAU_HZ, range_v=RANGE_V, faults=()):
        self.fake = FakeAnalyzer(seed=5, input_coupling_hz=coupling, range_settle_v=range_v)
        self.qa = QA403(self.fake, sample_rate=FS, settle_s=0.3, relock_s=0.0)
        self.qa.connect()
        self.fake.source_time_s = 0.0
        self.dac = SimulatedDac(name="Test DAC", ppm=-4.6, drift_ppm_per_s=0.0, noise_v=2e-6, full_scale_v=2.0,
                                seed=3)
        dev = Device(id="d", name="Test DAC", transport="usb", channels=2, rates=(48000,), formats=("int24",),
                     volume=False, mute=False)
        self.sink = SimulatedSink([(dev, self.dac)], Path(tempfile.mkdtemp(dir=root)), guard=False, faults=faults,
                                  now=lambda: float(self.fake.source_time_s))
        self.sink.on_open = lambda d, x: setattr(self.fake, "source", x)
        self.stream = self.sink.open(OpenRequest("d", 48000, 24))

    def runner(self, wait):
        return RUN.Runner(self.qa, self.stream, offset_wait_s=wait, mains_hz=50.0)


def _plan(f, level=-1.0, ranges="two", seconds=1.4):
    return RUN.Plan(f"t{f:g}", spec("sine", 48000, bits=24, freq=f, level=level), seconds=seconds, ranges=ranges)


def _three(bench, wait, f, level=-1.0):
    """The first capture, one range up and the first range again; the simulated seconds each took."""
    r = bench.runner(wait)
    plan = _plan(f, level)
    out, t = [], bench.fake.source_time_s
    first = r.capture(plan)
    sr = CP.second_range(int(first.input_range), None)
    for rng in (None, sr["up"], int(first.input_range)):
        c = first if rng is None else r.capture(plan, int(rng))
        out.append((c, bench.fake.source_time_s - t))
        t = bench.fake.source_time_s
    bench.stream.close()
    return out


@pytest.mark.parametrize("f", (1000.0, 20000.0))
def test_a_settled_input_adds_no_time_to_a_first_reading(tmp_path, f):
    off = _three(Bench(tmp_path, coupling=None, range_v=0.0), 0.0, f)
    on = _three(Bench(tmp_path, coupling=None, range_v=0.0), 2.0, f)
    assert on[0][1] == pytest.approx(off[0][1], abs=1e-9)
    o = on[0][0].meta["offset"]
    assert o["settled"] and o["waitedS"] == 0.0 and not o["retaken"], o
    # a range change is followed by one short probe of the offset, no more
    for k in (1, 2):
        assert on[k][1] - off[k][1] <= 0.25, (k, on[k][1], off[k][1])
        assert on[k][0].meta["offset"]["settled"]


def test_a_20_hz_tone_on_an_input_with_no_offset_adds_only_the_probe(tmp_path):
    off = _three(Bench(tmp_path, coupling=None, range_v=0.0), 0.0, 20.0)
    on = _three(Bench(tmp_path, coupling=None, range_v=0.0), 2.0, 20.0)
    assert on[0][1] == pytest.approx(off[0][1], abs=1e-9)          # the level wait's own probes judged it
    for k in (1, 2):
        assert 0.0 < on[k][1] - off[k][1] <= 0.3, (k, on[k][1], off[k][1])


def test_after_a_range_change_a_20_hz_record_waits_and_says_how_long(tmp_path):
    off = _three(Bench(tmp_path), 0.0, 20.0)
    on = _three(Bench(tmp_path), 2.0, 20.0)
    assert "offset" not in off[1][0].meta
    for k in (1, 2):
        o = on[k][0].meta["offset"]
        assert o["settled"] and 0.5 < o["waitedS"] <= 2.0 + 0.2, o
        assert not o["start"]["settled"] and o["atRecord"]["settled"], o
        assert o["start"]["errorS"] > 5e-9 > 1e-9 >= o["atRecord"]["errorS"], o
        assert on[k][0].meta["waitedS"] == pytest.approx(o["waitedS"])


def test_an_offset_that_never_settles_is_recorded_anyway_and_said(tmp_path):
    # a slow coupling (3 s) and a 20 mV step: half a second of waiting can't see it settle
    bench = Bench(tmp_path, coupling=1.0 / (2.0 * math.pi * 3.0), range_v=0.02)
    caps = _three(bench, 0.5, 20.0)
    o = caps[1][0].meta["offset"]
    assert o["settled"] is False and o["waitedS"] >= 0.5 and o["limitS"] == 0.5, o
    words = caps[1][0].meta["offsetWords"]
    assert "still settling" in words and "taken anyway" in words and "longer wait" in words, words


def test_with_the_wait_off_nothing_waits_and_nothing_is_said(tmp_path):
    for c, _ in _three(Bench(tmp_path), 0.0, 20.0):
        assert "offset" not in c.meta and "offsetWords" not in c.meta


def _played_from(tmp_path, wait):
    bench = Bench(tmp_path)
    r = bench.runner(wait)
    r._steady_verdict = lambda rec, sent: (True, "", True)           # the level wait ends on its first probe
    c = r.capture(_plan(20.0, ranges="one", seconds=1.4))
    bench.stream.close()
    return c.meta["playedFrom"]


@pytest.mark.parametrize("kind,count", (("repeat", 1), ("repeat", 300), ("dropout", 48)))
def test_a_real_fault_in_a_record_taken_after_the_wait_still_fails(tmp_path, kind, count):
    from dac import pathcheck as PC
    from dac.sink.base import StreamStatus
    at = int(_played_from(tmp_path, 2.0)) + int(0.8 * 48000)        # 0.8 s into the record, the same run again
    bench = Bench(tmp_path, faults=[(fault(kind, at=at, count=count), {"silent": True})])
    r = bench.runner(2.0)
    r._steady_verdict = lambda rec, sent: (True, "", True)
    plan = _plan(20.0, ranges="one", seconds=1.4)
    cap = r.capture(plan)
    bench.stream.close()
    part = RUN.analyse_part(plan.name, r.sent(plan.spec), cap)
    assert part.capture.meta["offset"]["settled"], part.capture.meta["offset"]
    assert int(part.capture.meta["playedFrom"]) < at < int(part.capture.meta["playedFrom"]) + 1.4 * 48000
    DA._block_check(part, False)
    assert PC.continuity([part], StreamStatus()).word == "failed"


# ------------------------------------------------------------------------------------------------ the setting

def test_the_setting_switches_the_wait_off_at_0_and_refuses_what_is_out_of_range():
    s = ST.defaults()
    assert s["dac"]["settleS"] == ST.DAC_SETTLE_S == RUN.OFFSET_WAIT_S
    assert ST.validate_patch(s, {"dac": {"settleS": 0}})["dac"]["settleS"] == 0
    for bad in (-1, ST.DAC_SETTLE_MOST_S + 1, "soon"):
        with pytest.raises(ValueError):
            ST.validate_patch(s, {"dac": {"settleS": bad}})


# ------------------------------------------------------------------------------------------------ end to end

def _settings(**dac):
    s = ST.defaults()
    d = dict(DAC_71)
    d.update(s.get("dac") or {})
    d.update(dac)
    s["dac"] = d
    s["noise"]["mains"] = 50
    return s


def _run(tmp_path, monkeypatch, meas, wait, **dac):
    """A crosstalk run or a converter check from the simulated DAC (+12.3 ppm, its sharp filter) on the simulated
    analyzer with its coupling, the level wait ending on its first probe: (the analysis, the parts block-checked)."""
    monkeypatch.setattr(RUN.Runner, "_steady_verdict", lambda self, rec, sent: (True, "", True))
    fake = FakeAnalyzer(realtime=False, seed=5, input_coupling_hz=TAU_HZ, range_settle_v=RANGE_V)
    qa = QA403(fake, sample_rate=FS, settle_s=0.3, relock_s=0.0)
    qa.connect()
    s = _settings(source="Audio device", device="sim-sharp-filter", capture=FS, settleS=wait, **dac)
    if meas == "xtalk":
        s["xtalk"].update(pts="Custom", list="20, 39.91, 1k")
    ctx = E.Ctx(qa=qa, settings=s)
    ctx.dac_state_dir = tmp_path / "state"
    raw = DS.acquire(ctx, meas)
    parts = {}
    real = DA._block_check

    def kept(part, single_clock, **kw):
        got = real(part, single_clock, **kw)
        if kw.get("store", True):
            parts[f"{part.name}@{part.capture.input_range}"] = part
        return got
    DA._block_check = kept
    try:
        res = DA.analyse(raw, s)
    finally:
        DA._block_check = real
    return res, parts


def _continuity(res):
    return next(pc for pc in res["dac"]["paths"] if pc.get("name") == "continuity")


def _fit(part):
    f = part.grid.fit
    return f.ppm, f.drift_ppm_per_s


@pytest.fixture(scope="module")
def crosstalk(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    try:
        out = {w: _run(tmp_path_factory.mktemp(f"x{w}"), mp, "xtalk", w) for w in (0.0, 2.0)}
    finally:
        mp.undo()
    return out


def test_a_crosstalk_run_fails_with_the_wait_off(crosstalk):
    res, _ = crosstalk[0.0]
    assert _continuity(res)["word"] == "failed", _continuity(res).get("detail")


def test_a_crosstalk_run_does_not_fail_with_the_wait_on(crosstalk):
    res, parts = crosstalk[2.0]
    pc = _continuity(res)
    assert pc["word"] != "failed", pc.get("detail")
    assert not res["dac"]["record"].get("broken"), res["dac"]["record"].get("broken")
    # the 20 Hz and 39.91 Hz records' own clock fits agree with the 1 kHz record's on the same channel and range (read
    # some seconds later, the simulated DAC drifting 0.002 ppm/s meanwhile): their drift within 0.01 ppm/s (the 20 Hz
    # fit's own scatter, about a nanosecond over 1.8 s, allows a few thousandths), their ratio within 0.05 ppm
    def apart(parts):
        out = {}
        for n, p in parts.items():
            if n.startswith(("xt:20:", "xt:39.91:")) and p.grid is not None:
                ref = parts["xt:1000:" + n.split(":", 2)[2]]
                out[n] = (_fit(p)[0] - _fit(ref)[0], _fit(p)[1] - _fit(ref)[1])
        return out
    on = apart(parts)
    assert len(on) == 8 and all(abs(a) < 0.05 and abs(b) < 0.01 for a, b in on.values()), on
    # with the wait off the 20 Hz fits were bent further than that
    off = apart(crosstalk[0.0][1])
    assert max(abs(b) for a, b in off.values()) > 0.02, off


@pytest.fixture(scope="module")
def converter_check(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    try:
        out = {w: _run(tmp_path_factory.mktemp(f"d{w}"), mp, "dac", w, checks="Rate, level and continuity")
               for w in (0.0, 2.0)}
    finally:
        mp.undo()
    return out


def test_a_converter_check_fails_with_the_wait_off_and_not_with_it_on(converter_check):
    # off: periods of the 997 Hz parts depart one second in, where the record's offset, still settling after the
    # range changed, has moved from one period of the signal to the next (the bench's converter check showed the same)
    res, _ = converter_check[0.0]
    pc = _continuity(res)
    assert pc["word"] == "failed" and "a period departs" in pc.get("detail", ""), pc.get("detail")
    res, _ = converter_check[2.0]
    pc = _continuity(res)
    assert pc["word"] != "failed", pc.get("detail")
    assert not res["dac"]["record"].get("broken"), res["dac"]["record"].get("broken")
