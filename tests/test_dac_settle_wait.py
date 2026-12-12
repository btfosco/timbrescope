"""A record does not start while the input is still settling: a reading's record starts no sooner than the setting
dac.settleS after the last disturbance of the analyzer's input, the played signal starting or the input range changing
(dac.run.Runner._reading_record). Nothing is measured to decide it and nothing is taken again.

What the bench showed: low-tone records begun while an offset of about a millivolt still settled at the analyzer's
AC-coupled input (a time constant near 0.25 s), after a tone started or the input range changed, read by the block check
as slips and by the period comparison as departures, and taken by the record's own clock fit into its ratio and drift.
The detectors are not changed: the record waits instead.

The simulated analyzer here has its input coupling at 0.64 Hz (0.25 s), following the simulated DAC between records,
and a 1 mV offset after each range change (qa403.fake's coupling_follows_source and range_settle_v), the bench's shape.
Where 0.9.2's level wait would cover the settling by chance (its probes run a second or two at 20 Hz on the simulated
analyzer), the level wait is made to end on its first probe, as it may on a real tone that stands steady at once.
Times are the simulated analyzer's own (its source's time base). The figures and tolerances are this file's own."""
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
from dac import pathcheck as PC
from dac import run as RUN
from dac.model import spec
from dac.sim.dac import SimulatedDac
from dac.sim.faults import fault
from dac.sink.base import Device, OpenRequest, StreamStatus
from dac.sink.simulated import SimulatedSink
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer

from test_dac_app_acquire import DAC_71
from conftest import run_native_dir  # noqa: E402

FS = 192000
TAU_HZ = 1.0 / (2.0 * math.pi * 0.25)        # the bench's settling, 0.25 s
RANGE_V = 1e-3                               # ... and its size after a range change
PAUSE_S = 0.3                                # the driver's own pause after a range change


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


class Bench:
    """A FakeAnalyzer with its coupling and a SimulatedSink whose DAC is the analyzer's source (as test_dac_run's), and
    a log of the simulated times of every play, range change and record."""

    def __init__(self, root, *, coupling=TAU_HZ, range_v=RANGE_V, faults=()):
        self.fake = FakeAnalyzer(seed=5, input_coupling_hz=coupling, coupling_follows_source=coupling is not None,
                                 range_settle_v=range_v)
        self.qa = QA403(self.fake, sample_rate=FS, settle_s=PAUSE_S, relock_s=0.0)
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
        self.log = []
        rec, rng, play = self.qa.record, self.qa.set_input_range, self.stream.play

        def record(n, *a, **k):
            self.log.append(("record", float(self.fake.source_time_s), n))
            return rec(n, *a, **k)

        def set_range(dbv):
            if int(dbv) != int(self.qa.input_range):
                self.log.append(("range", float(self.fake.source_time_s), int(dbv)))
            return rng(dbv)

        def played(feed, **k):
            self.log.append(("play", float(self.fake.source_time_s), None))
            return play(feed, **k)
        self.qa.record, self.qa.set_input_range, self.stream.play = record, set_range, played

    def runner(self, settle_s, **kw):
        return RUN.Runner(self.qa, self.stream, settle_s=settle_s, clock=lambda: float(self.fake.source_time_s),
                          mains_hz=50.0, **kw)

    def last(self, kind, before=None, n=None):
        """The simulated time of the latest event of a kind (before a time; of n frames)."""
        got = [t for k, t, x in self.log if k == kind and (before is None or t < before) and (n is None or x == n)]
        return got[-1]


def _plan(f, level=-1.0, ranges="two", seconds=1.4):
    return RUN.Plan(f"t{f:g}", spec("sine", 48000, bits=24, freq=f, level=level), seconds=seconds, ranges=ranges)


def _start(bench, n):
    """The simulated time the latest reading's record (n frames) began."""
    return bench.last("record", n=n)


# ------------------------------------------------------------------------------------------------ the rule

@pytest.mark.parametrize("settle", (2.0, 0.7))
def test_after_a_range_change_a_record_starts_the_setting_after_it(tmp_path, settle):
    bench = Bench(tmp_path)
    r = bench.runner(settle)
    plan = _plan(20.0)
    n = RUN.record_frames(plan.seconds, r.sent(plan.spec), FS)
    first = r.capture(plan)
    up = CP.second_range(int(first.input_range), None)["up"]
    for rng in (up, int(first.input_range)):                     # one range up, then read again
        c = r.capture(plan, int(rng))
        t = _start(bench, n)
        changed = bench.last("range", before=t)
        assert settle <= t - changed <= settle + PAUSE_S, (rng, t - changed)
        st = c.meta["settle"]
        assert st["limitS"] == settle and settle <= st["sinceS"] <= settle + PAUSE_S, st
        assert c.meta["probes"] == 0 and c.meta["waitedS"] == 0.0         # the level wait's, as before
    bench.stream.close()


def test_a_first_reading_starts_the_setting_after_the_signal_and_adds_nothing_when_the_level_wait_was_longer(tmp_path):
    bench = Bench(tmp_path)
    r = bench.runner(4.0)
    plan = _plan(20.0, ranges="one")
    n = RUN.record_frames(plan.seconds, r.sent(plan.spec), FS)
    c = r.capture(plan)
    t = _start(bench, n)
    assert t - bench.last("play") >= 4.0 and t - bench.last("range", before=t) >= 4.0
    assert c.meta["settle"]["waitedS"] > 0.0
    bench.stream.close()
    # the level wait at 20 Hz takes over a second on this analyzer: a setting under it adds nothing
    bench = Bench(tmp_path)
    r = bench.runner(0.5)
    c = r.capture(_plan(20.0, ranges="one"))
    assert c.meta["waitedS"] > 0.5 and c.meta["settle"]["waitedS"] == 0.0, (c.meta["waitedS"], c.meta["settle"])
    bench.stream.close()


def test_two_range_changes_in_a_row_count_from_the_last(tmp_path):
    bench = Bench(tmp_path)
    r = bench.runner(3.0)
    plan = _plan(20.0, ranges="one")
    n = RUN.record_frames(plan.seconds, r.sent(plan.spec), FS)
    r.capture(plan)
    seq = []
    r._set_range(42, seq)
    r._set_range(12, seq)
    c = r.capture(plan, 12)
    t = _start(bench, n)
    ranges = [x for k, x, _ in bench.log if k == "range"]
    assert t - ranges[-1] >= 3.0 and t - ranges[-1] <= 3.0 + PAUSE_S, (t, ranges[-2:])
    assert 3.0 <= c.meta["settle"]["sinceS"] <= 3.0 + PAUSE_S
    bench.stream.close()


def test_an_overload_inside_a_take_counts_as_a_disturbance(tmp_path):
    bench = Bench(tmp_path)
    r = bench.runner(2.0)
    plan = _plan(20.0, ranges="one")
    n = RUN.record_frames(plan.seconds, r.sent(plan.spec), FS)
    real, done = bench.qa.record, []

    def overloads_once(m, *a, **k):
        got = real(m, *a, **k)
        if m == n and not done:
            done.append(1)
            return dataclasses.replace(got, overloaded=True)
        return got
    bench.qa.record = overloads_once
    c = r.capture(plan)
    assert done and len(c.meta["ranges"]) >= 2, c.meta["ranges"]
    t = _start(bench, n)
    assert t - bench.last("range", before=t) >= 2.0
    assert c.meta["settle"]["sinceS"] >= 2.0 and c.meta["settle"]["waitedS"] > 1.0
    bench.stream.close()


def test_with_the_setting_at_0_nothing_waits(tmp_path):
    bench = Bench(tmp_path)
    r = bench.runner(0.0)
    plan = _plan(20.0)
    first = r.capture(plan)
    up = r.capture(plan, CP.second_range(int(first.input_range), None)["up"])
    for c in (first, up):
        assert c.meta["settle"]["waitedS"] == 0.0 and c.meta["settle"]["limitS"] == 0.0, c.meta["settle"]
    # every record was a probe of the level wait or a reading: nothing else was recorded
    probes = first.meta["probes"] + up.meta["probes"]
    assert len([1 for k, _, _ in bench.log if k == "record"]) == probes + 2
    bench.stream.close()


def test_a_stop_during_the_last_discard_takes_no_reading(tmp_path):
    bench = Bench(tmp_path)
    stop = []
    r = bench.runner(0.3, should_stop=lambda: bool(stop))
    plan = _plan(20.0)
    n = RUN.record_frames(plan.seconds, r.sent(plan.spec), FS)
    first = r.capture(plan)
    real = bench.qa.record

    def record(m, *a, **k):
        got = real(m, *a, **k)
        stop.append(m)                         # the stop comes while this piece of the wait is being recorded
        return got
    bench.qa.record = record
    with pytest.raises(RUN.Stopped):
        r.capture(plan, CP.second_range(int(first.input_range), None)["up"])
    assert stop and n not in stop, stop        # one piece of the wait, crossing its end, and no reading after it
    bench.stream.close()


def test_a_clock_that_stalls_ends_the_wait_on_the_seconds_recorded(tmp_path):
    bench = Bench(tmp_path)
    stalled = []                                 # the clock runs for the first capture, then stands still
    r = RUN.Runner(bench.qa, bench.stream, settle_s=2.0, mains_hz=50.0,
                   clock=lambda: stalled[0] if stalled else float(bench.fake.source_time_s))
    plan = _plan(20.0)
    n = RUN.record_frames(plan.seconds, r.sent(plan.spec), FS)
    first = r.capture(plan)
    stalled.append(float(bench.fake.source_time_s))
    real, pieces = bench.qa.record, []

    def record(m, *a, **k):
        if m != n:
            pieces.append(m)
            assert len(pieces) < 50, "the wait never ends"
        return real(m, *a, **k)
    bench.qa.record = record
    r.capture(plan, CP.second_range(int(first.input_range), None)["up"])
    assert 2.0 <= sum(pieces) / FS <= 2.0 + 2048 / FS, sum(pieces) / FS
    bench.stream.close()


def test_a_converter_that_unmutes_late_is_waited_for_from_when_the_level_was_last_seen_moving(tmp_path):
    # the converter's output stays silent for a second after the play command returns: the level wait's probes see
    # no line, then the tone arriving, and the record starts at least the setting after that
    bench = Bench(tmp_path)
    late = {}

    def unmute(dac, v, span):
        t = span.t0_s + (np.arange(v.shape[0]) - span.pad) / float(span.fs)
        return v * (t >= late.get("at", math.inf))[:, None]
    bench.dac.extra_stages.append(unmute)
    play = bench.stream.play

    def played(feed, **k):
        late["at"] = float(bench.fake.source_time_s) + 1.0
        return play(feed, **k)
    bench.stream.play = played
    r = bench.runner(2.0)
    plan = _plan(1000.0, ranges="one")
    n = RUN.record_frames(plan.seconds, r.sent(plan.spec), FS)
    r.capture(plan, 12)
    assert _start(bench, n) - late["at"] >= 2.0, (_start(bench, n), late["at"])
    bench.stream.close()


def _played_from(tmp_path):
    bench = Bench(tmp_path)
    r = bench.runner(2.0)
    r._steady_verdict = lambda rec, sent: (True, "", True)           # the level wait ends on its first probe
    c = r.capture(_plan(20.0, ranges="one"))
    bench.stream.close()
    return c.meta["playedFrom"]


@pytest.mark.parametrize("into_s", (0.01, 0.8))
def test_nothing_is_discarded_a_fault_anywhere_in_the_record_fails(tmp_path, into_s):
    # a silent 48-frame dropout 10 ms into the record, or 0.8 s into it: the record taken is the one read
    at = int(_played_from(tmp_path)) + int(into_s * 48000)
    bench = Bench(tmp_path, faults=[(fault("dropout", at=at, count=48), {"silent": True})])
    r = bench.runner(2.0)
    r._steady_verdict = lambda rec, sent: (True, "", True)
    plan = _plan(20.0, ranges="one")
    cap = r.capture(plan)
    bench.stream.close()
    assert int(cap.meta["playedFrom"]) < at < int(cap.meta["playedFrom"]) + 1.4 * 48000
    part = RUN.analyse_part(plan.name, r.sent(plan.spec), cap)
    DA._block_check(part, False)
    assert PC.continuity([part], StreamStatus()).word == "failed"


def test_a_capture_is_stamped_when_it_is_acquired(tmp_path):
    # a later wait (one range up, read again) does not move the first capture's time
    bench = Bench(tmp_path)
    r = bench.runner(2.0)
    plan = _plan(20.0)
    n = RUN.record_frames(plan.seconds, r.sent(plan.spec), FS)
    first = r.capture(plan)
    t_first = _start(bench, n)
    r.capture(plan, CP.second_range(int(first.input_range), None)["up"])
    r.capture(plan, int(first.input_range))
    # (stamped as before: the clock at the record's end less its length, which on this analyzer counts its lead-in,
    # tail and the gap after it, about 0.14 s)
    assert 0.0 <= first.meta["acquiredS"] - t_first <= 0.2, (first.meta["acquiredS"], t_first)
    bench.stream.close()


def test_the_simulated_analyzer_is_as_it_was_with_its_additions_off():
    # a record of a simulated DAC through a coupled input, the two additions off: the samples 0.9.2 gave
    fake = FakeAnalyzer(seed=5, input_coupling_hz=0.4)
    qa = QA403(fake, sample_rate=48000, settle_s=0.0, relock_s=0.0)
    qa.connect()
    dac = SimulatedDac(name="T", ppm=-4.6, noise_v=2e-6, full_scale_v=2.0, seed=3)
    dac.play(rate=48000, bits=24, frames=lambda s0, k: np.repeat(np.round(
        0.5 * 2 ** 23 * np.cos(2 * np.pi * 997.0 * np.arange(s0, s0 + k) / 48000))[:, None], 2, axis=1).astype(np.int64),
             lines=[(997.0, 0.5, 0.0, "L")], start_s=0.0)
    fake.source = dac
    a = qa.record(4096)
    b = qa.record(4096)
    got = [float(np.sum(np.abs(a.left))), float(np.sum(a.left[:64])), float(np.sum(np.abs(b.left))),
           float(np.sum(b.right[:64]))]
    assert got == pytest.approx(GOLDEN_092, rel=1e-9, abs=1e-12), got


# the same record by 0.9.2's simulated analyzer and DAC (sum of |left|, sum of the first 64 left, of the second record)
GOLDEN_092 = [3689.112984962881, -6.558171583760647, 3689.0116300026084, -6.1818669396805594]


# ------------------------------------------------------------------------------------------------ the setting

def test_the_setting_switches_the_wait_off_at_0_and_refuses_what_is_out_of_range():
    s = ST.defaults()
    assert s["dac"]["settleS"] == ST.DAC_SETTLE_S == RUN.SETTLE_S
    assert ST.validate_patch(s, {"dac": {"settleS": 0}})["dac"]["settleS"] == 0
    for bad in (-1, ST.DAC_SETTLE_MOST_S + 1, "soon"):
        with pytest.raises(ValueError):
            ST.validate_patch(s, {"dac": {"settleS": bad}})
    f = ST.SCHEMA["dac"]["settleS"]
    # the test-file route waits too, for PCM this computer plays (tests/test_dac_settle_files.py); files the person
    # plays and DSD test files are as they were
    assert f.relevant({"source": "Audio device"}) and f.relevant({"source": "Test files", "format": "PCM"})
    assert not f.relevant({"source": "Test files", "format": "PCM", "player": "I play them"})
    assert not f.relevant({"source": "Test files", "format": "DSD"}) and not f.relevant({"source": "Analyzer outputs"})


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
    fake = FakeAnalyzer(realtime=False, seed=5, input_coupling_hz=TAU_HZ, coupling_follows_source=True,
                        range_settle_v=RANGE_V)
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


@pytest.fixture(scope="module")
def two_ranges(tmp_path_factory):
    """A 20 Hz part and a 1 kHz part on two ranges (first, one range up, read again), wait off and on, each record
    block-checked on its own."""
    out = {}
    for w in (0.0, 2.0):
        bench = Bench(tmp_path_factory.mktemp(f"t{w}"))
        r = bench.runner(w)
        got = {}
        for f in (20.0, 1000.0):
            part = r.part(_plan(f))
            for which, sub in (("first", part), ("up", part.up), ("again", part.again)):
                DA._block_check(sub, False)
                got[(f, which)] = sub
        bench.stream.close()
        out[w] = got
    return out


@pytest.mark.parametrize("which", ("first", "up", "again"))
def test_each_record_of_a_20_hz_part_on_two_ranges_is_clean_with_the_wait_on(two_ranges, which):
    sub, ref = two_ranges[2.0][(20.0, which)], two_ranges[2.0][(1000.0, which)]
    assert sub.blocks["word"] != "failed", sub.blocks["text"]
    assert sub.capture.meta["settle"]["sinceS"] >= 2.0, sub.capture.meta["settle"]
    (p, d), (p0, d0) = _fit(sub), _fit(ref)
    assert abs(p - p0) < 0.05 and abs(d - d0) < 0.01, (which, p, p0, d, d0)


def test_with_the_wait_off_a_record_after_a_range_change_is_bent(two_ranges):
    bent = []
    for which in ("up", "again"):
        sub, ref = two_ranges[0.0][(20.0, which)], two_ranges[0.0][(1000.0, which)]
        bent.append((sub.blocks["word"], abs(_fit(sub)[1] - _fit(ref)[1])))
    assert any(w == "failed" or d > 0.02 for w, d in bent), bent
