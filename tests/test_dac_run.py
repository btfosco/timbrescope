"""The runner and the pipeline [design 7.1, 7.2, 7.4, 8.2 "Margin", 8.5; design T3, T7]: dac.run.

Every capture goes through qa403.analyzer.QA403 over a FakeAnalyzer whose source is a SimulatedDac played by a
SimulatedSink (realtime False, the driver's settle 0.1 s). The analyzer's outputs stay silent throughout: every bench
checks that its outputs played nothing.

[design T3] here: a 997 Hz tone at -1 dBFS with a third harmonic at -120 dBc (the DAC's a3) and noise, drift 0.01 ppm/s
and slow random wander (0.001 ppm at 0.05 Hz), at 192 kHz capture over the offsets OFFSETS_192 (0, +1, -50, +-1000 and
-123.7 ppm, a subset of OFFSETS_PPM: the file's time allows no more), and over the whole of OFFSETS_PPM at 48 kHz
capture; tones at 20 Hz, 41 Hz and 20 kHz at 192 kHz capture over OFFSETS_TONES; drifts of 0.001 and 0.1 ppm over the
record ([design T3]'s ends) at one offset. The offsets, drifts, wander and tones are [design T3]'s own list
[design 13.3]; the levels and the tolerances are this file's choice.
The offset read is checked against the simulated DAC's own offset at the capture's first frame to 0.01 ppm.
The runner's waits, ranges and pilots are the program's own [design 7.2, 7.4, 8.5]; the simulated DAC is the
program's own [design 13.1].

The runner's faults and edges (late starts, overloads after a probe, pilots, weak tones, DSD) are in
test_dac_run_waits, which uses this file's bench."""
import dataclasses
import json
import math
import os

import numpy as np
import pytest

import dac.native as N
from dac import capture as CP
from dac import run as RUN
from dac import thresholds as T
from dac.clock import coherent as C
from dac.errors import Refused
from dac.model import spec
from dac.sim.dac import SimulatedDac
from dac.sink.base import Device, OpenRequest
from dac.sink.simulated import SimulatedSink
from qa403 import signals as QS
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer
from conftest import run_native_dir  # noqa: E402

DEV = "sim-test-dac"
RATE = 48000
DRIFT = 0.01                         # ppm/s, inside [design T3]'s 0.001 to 0.1
A3 = 4e-6 / 10 ** (-2 / 20)          # the DAC's cubic term: its third harmonic at -120 dBc for a -1 dBFS tone
OFFSETS_192 = (0.0, 1.0, -50.0, 1000.0, -1000.0, -123.7)
OFFSETS_TONES = (0.0, -1000.0)
PPM_TOL = 0.01                       # the offset read against the DAC's own at the capture's start, ppm
assert set(OFFSETS_192) <= set(T.OFFSETS_PPM) and set(OFFSETS_TONES) <= set(T.OFFSETS_PPM)


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    """The compiled library, if it is built at all, goes to a temporary folder of this module's own;
    TIMBRESCOPE_NATIVE=off, when the caller sets it, stands."""
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


@pytest.fixture(scope="module")
def state_root(tmp_path_factory):
    return tmp_path_factory.mktemp("sinks")


def _analyzer(fs):
    """A FakeAnalyzer and its QA403 at a capture rate (the driver's settle 0.1 s, unpaced). Each record notes the
    source's time at the first frame it returns (fake.record_t0), so a test can ask the DAC its offset there."""
    fake = FakeAnalyzer(seed=5)
    qa = QA403(fake, sample_rate=fs, settle_s=0.1, relock_s=0.0, capture_384=fs == 384000)
    qa.connect()
    record = qa.record

    def noted(n, *a, **k):
        fake.record_t0 = float(fake.source_time_s) + QS.lead_frames(fs) / fs
        return record(n, *a, **k)
    qa.record = noted
    return fake, qa


class Bench:
    """A fresh FakeAnalyzer and QA403 at one capture rate, and a SimulatedSink whose one DAC is the analyzer's source.
    The analyzer's noise is drawn from its seed and the number of the stream, so a fresh one per bench keeps each case's
    samples the same whatever ran before it [design T3, T7]."""

    def __init__(self, root, *, fs=48000, ppm=0.0, drift=DRIFT, a3=A3, noise_v=2e-6, full_scale_v=2.0, seed=3,
                 range_dbv=None, wander_ppm=0.001, wander_hz=0.05):
        self.fake, self.qa = _analyzer(fs)
        self.voiced = self.fake.voiced_with_source
        self.fake.source_time_s = 0.0          # a new DAC on its own time base: its drift counts from here
        if range_dbv is not None:
            self.qa.set_input_range(range_dbv)
        self.dac = SimulatedDac(name="Test DAC", ppm=ppm, drift_ppm_per_s=drift, a3=a3, noise_v=noise_v,
                                full_scale_v=full_scale_v, seed=seed, wander_ppm=wander_ppm, wander_hz=wander_hz)
        dev = Device(id=DEV, name="Test DAC", transport="usb", channels=2, rates=(44100, 48000, 96000),
                     formats=("int16", "int24"), volume=False, mute=False)
        folder = root / f"s{len(os.listdir(root))}"
        self.sink = SimulatedSink([(dev, self.dac)], folder, guard=False, now=lambda: float(self.fake.source_time_s))
        self.sink.on_open = lambda d, x: setattr(self.fake, "source", x)
        self.stream = self.sink.open(OpenRequest(DEV, RATE, 24))

    def runner(self, **kw):
        return RUN.Runner(self.qa, self.stream, **kw)

    def close(self):
        self.stream.close()
        # the analyzer's outputs played nothing: the DAC was the only source
        assert self.fake.voiced_with_source == 0 == self.voiced
        assert self.fake._last_out is None or self.fake._last_out.count(0) == len(self.fake._last_out)


def _sine(freq=997.0, level=-1.0, bits=24, **kw):
    return spec("sine", RATE, bits=bits, freq=freq, level=level, **kw)


def _tone(part, ch="L"):
    return [lf for lf in part.split.lines[ch] if lf.line.role == "tone"][0]


def _figures(part, ch="L"):
    """The tone's level (dBV), the third harmonic (dBc, None when not listed) and the remainder's noise in 20 Hz to
    20 kHz (dBV)."""
    tone = _tone(part, ch)
    h3 = [lf for lf in part.split.lines[ch] if lf.line.role == "harmonic" and lf.line.order == 3]
    noise = C.band_parts(part.split, ch, 20.0, 20000.0, fs=part.grid.fs)[1]
    return (20 * math.log10(tone.amp_v / math.sqrt(2)),
            20 * math.log10(h3[0].amp_v / tone.amp_v) if h3 else None,
            10 * math.log10(noise))


_REF = {}


def _t3_part(root, fs, ppm, freq, drift=DRIFT, seconds=1.0):
    b = Bench(root, fs=fs, ppm=ppm, drift=drift, range_dbv=6)
    try:
        part = b.runner(first_on_top=False).part(RUN.Plan("t1", _sine(freq), seconds=seconds, ranges="one"))
    finally:
        b.close()
    assert part.capture.meta["analysis"]["fit"] == "own"
    # the offset is read where the fit puts it, at the capture's first frame (the drift moves it on from the play's
    # start): against the DAC's own offset there
    assert part.grid.fit.ppm == pytest.approx(float(b.dac.ppm_at(b.fake.record_t0)), abs=PPM_TOL), (ppm, drift)
    # the drift: [design T3]'s figure is the change over the record (0.001 to 0.1 ppm). From a tone at 997 Hz and up it
    # is read to half a thousandth of a ppm a second (the wander's own slope is up to 0.0003); a low tone's phase times
    # the clock more coarsely, to 0.002
    tol = 0.0005 if freq >= 997.0 else 0.002
    assert part.grid.fit.drift_ppm_per_s == pytest.approx(drift, abs=tol), (ppm, drift, freq)
    return _figures(part)


def _t3(root, fs, ppm, freq=997.0, drift=DRIFT, seconds=1.0):
    key = (fs, freq)
    if key not in _REF:
        _REF[key] = _t3_part(root, fs, 0.0, freq)
    ref = _REF[key]
    got = ref if ppm == 0.0 and drift == DRIFT else _t3_part(root, fs, ppm, freq, drift, seconds)
    assert abs(got[0] - ref[0]) <= T.OFFSET_TOL_TONE_DB, (ppm, got, ref)
    if ref[1] is not None:
        assert abs(got[1] - ref[1]) <= T.OFFSET_TOL_HARMONIC_DB, (ppm, got, ref)
    assert abs(got[2] - ref[2]) <= T.OFFSET_TOL_NOISE_DB, (ppm, got, ref)
    return got


# ---- [design T3] -----------------------------------------------------------------------------------------------------

def test_t3_at_192k_capture_the_figures_hold_across_offsets(state_root):
    figs = [_t3(state_root, 192000, ppm) for ppm in OFFSETS_192]
    tone_dbv, h3, _ = figs[0]
    # and they are the right figures: 2 V at -1 dBFS, the harmonic at -120 dBc
    assert tone_dbv == pytest.approx(20 * math.log10(2.0) - 1.0, abs=0.01)
    assert h3 == pytest.approx(-120.0, abs=0.5)


@pytest.mark.parametrize("ppm", T.OFFSETS_PPM)
def test_t3_at_48k_capture_every_offset(state_root, ppm):
    _t3(state_root, 48000, ppm)


@pytest.mark.parametrize("freq", (20.0, 41.0, 20000.0))
def test_t3_low_and_high_tones_hold_across_offsets_at_192k(state_root, freq):
    for ppm in OFFSETS_TONES:
        _t3(state_root, 192000, ppm, freq)


@pytest.mark.parametrize("drift", (0.001, 0.1))
def test_t3_drift_at_either_end_of_t3s_range(state_root, drift):
    """[design T3]: drift inside a record of 0.001 to 0.1 ppm; over a 1 s record that is drift_ppm_per_s of the same
    figure. At -123.7 ppm, 48 kHz capture: the figures hold against the reference, the drift is read."""
    _t3(state_root, 48000, -123.7, drift=drift)


def test_t3_planted_a_fit_ignored_the_offset_fails_the_tolerance(state_root):
    """The test can fail: the same capture at +50 ppm analysed as if the clocks were one loses the tone."""
    b = Bench(state_root, ppm=50.0, range_dbv=6)
    try:
        r = b.runner(first_on_top=False)
        plan = RUN.Plan("t1", _sine(), seconds=1.0, ranges="one")
        cap = r.capture(plan)
        good = _figures(RUN.analyse_part("t1", r.sent(plan.spec), cap))
        bad = _figures(RUN.analyse_part("t1", r.sent(plan.spec), cap, single_clock=True))
    finally:
        b.close()
    assert abs(bad[0] - good[0]) > 3 * T.OFFSET_TOL_TONE_DB
    assert abs(bad[1] - good[1]) > 3 * T.OFFSET_TOL_HARMONIC_DB
    assert bad[2] - good[2] > 40.0          # the tone's leakage lands in the remainder


# ---- [design T7]: averaging in step ----------------------------------------------------------------------------------

def _period_levels(part, cyc, ks=(1, 2, 4), ch="L"):
    """The tone's level (dB) in the average of the first k periods on the grid, and the power of the rest of that
    average (dB), for each k."""
    g = part.grid
    x = g.left if ch == "L" else g.right
    out = []
    for k in ks:
        avg = C.period_average(x[:k * g.period], g.period)
        n = len(avg)
        z = 2.0 / n * np.sum(avg * np.exp(-2j * np.pi * cyc * np.arange(n) / n))
        rest = avg - np.real(z * np.exp(2j * np.pi * cyc * np.arange(n) / n))
        out.append((20 * math.log10(abs(z)), 10 * math.log10(np.mean(rest ** 2))))
    return out


@pytest.mark.parametrize("level,tol_db", ((-90.0, 0.15), (-100.0, 0.4)))
def test_t7_a_low_tone_keeps_its_level_as_periods_are_averaged_while_dither_averages_down(state_root, level, tol_db):
    sig_spec = _sine(1000.0, level, bits=16)
    for ppm in (0.0, -123.7, 1000.0):
        b = Bench(state_root, ppm=ppm, range_dbv=0)
        try:
            r = b.runner(first_on_top=False)
            sig = r.sent(sig_spec)
            assert not sig.looped                       # fresh dither every pass
            plan = RUN.Plan("lowtone", sig_spec, seconds=4 * sig.period / RATE, ranges="one", pilots=True)
            part = r.part(plan)
            assert part.capture.meta["ranges"] == [0]
            # too weak to time [design 8.5]: the pilots time it
            assert part.grid.fit.source.startswith("pilots")
            assert part.grid.fit.ppm == pytest.approx(ppm, abs=0.1)
            assert part.grid.periods == 4
            cyc = sig.lines[0].cycles
            lv = _period_levels(part, cyc)
            want = 20 * math.log10(2.0) + level        # 2 V at full scale
            for tone_db, _ in lv:
                assert abs(tone_db - 3.0103 - want) <= tol_db, (ppm, lv)     # peak to RMS
                assert abs(tone_db - lv[0][0]) <= tol_db, (ppm, lv)
            # what isn't looped (the dither, the noise) falls 10 log10(4) = 6.02 dB from one period to four: powers of
            # independent noise average down as 1/k [design T7]
            assert 4.5 <= lv[0][1] - lv[2][1] <= 7.5, (ppm, lv)
            # the fitted line of the default split gives the same tone level
            assert part.split.method == "lines"
            fitted = 20 * math.log10(_tone(part).amp_v)
            assert abs(fitted - lv[2][0]) <= tol_db
            if ppm == 1000.0:
                # the test can fail: on one clock the averages smear and the tone falls as periods are added
                bad = RUN.analyse_part("lowtone", sig, part.capture, single_clock=True)
                lb = _period_levels(bad, cyc)
                assert lb[0][0] - lb[2][0] > 3.0
        finally:
            b.close()


# ---- ranges [design 7.2] ---------------------------------------------------------------------------------------------

def test_first_capture_on_the_top_range_then_down_and_a_part_on_two_ranges(state_root):
    b = Bench(state_root, ppm=12.3)
    try:
        r = b.runner()
        part = r.part(RUN.Plan("t1", _sine(1000.0), seconds=0.4, ranges="two"))
    finally:
        b.close()
    m = part.capture.meta
    # [design 7.2] item 1: the first capture of a runner starts on 42 dBV and steps down to the lowest range that holds
    # the peak
    assert m["ranges"][0] == 42 and m["ranges"][-1] == 6 == part.capture.input_range
    assert m["steady"] is True and m["sinceChangeS"] is not None and m["overload"] is False
    assert m["plan"]["name"] == "t1" and m["plan"]["ranges"] == "two"
    # one range up, then the first range again (items 2, 3)
    assert part.up is not None and part.again is not None
    assert part.up.capture.input_range == 12 and part.again.capture.input_range == 6
    assert part.up.grid is not None and part.again.split is not None
    two = m["twoRanges"]
    assert two["second"]["up"] == 12 and two["second"]["weaker"] is False
    h3 = two["channels"]["L"]["harmonics"]["3"]
    assert h3["dbc"] == pytest.approx(-120.0, abs=0.5)
    assert h3["difference"]["label"] == "difference between ranges"
    assert h3["difference"]["dbc"] < -130.0            # the DAC's harmonic is the same on both ranges
    assert h3["loopback"] is None                      # no characterisation given
    # whether the DAC moved is the two-ranges check's answer, written into the record by the analysis: none here
    assert "moved" not in two["channels"]["L"] and "limitedByAnalyzer" not in h3
    json.dumps(part.capture.to_json())                 # the meta is plain JSON (for the record)


def test_a_part_one_step_under_the_attenuator_notes_the_weaker_check(state_root):
    b = Bench(state_root, full_scale_v=6.0, range_dbv=18)
    try:
        part = b.runner(first_on_top=False).part(RUN.Plan("t1", _sine(1000.0), seconds=0.4, ranges="two"))
    finally:
        b.close()
    assert part.capture.input_range == 18 and part.up.capture.input_range == 24
    sr = part.capture.meta["secondRange"]
    assert sr["weaker"] is True and sr["words"] == CP.UP_ATTENUATOR_WORDS


def test_a_part_on_the_top_range_has_no_reading_one_range_up_and_a_range_given_is_kept(state_root):
    b = Bench(state_root, full_scale_v=100.0, range_dbv=42)
    try:
        r = b.runner(first_on_top=False)
        plan = RUN.Plan("t1", _sine(1000.0), seconds=0.4, ranges="two")
        part = r.part(plan)
        # a range given is the range read, overload or not (said in the meta)
        cap = r.capture(plan, 36)
    finally:
        b.close()
    assert part.capture.input_range == 42 and part.up is None and part.again is None
    assert part.capture.meta["secondRange"]["up"] is None
    assert part.grid is not None
    assert cap.input_range == 36 and cap.meta["ranges"] == [36]
    assert cap.overloaded and cap.meta["overload"] and "full scale" in cap.meta["overloadWords"]


def test_the_projects_mains_reaches_the_split(state_root):
    # 1020 Hz is a multiple of 60 Hz, not of 50 Hz: marked "may include mains" only while the mains is not known
    b = Bench(state_root)
    try:
        plan = RUN.Plan("t1", _sine(1020.0), seconds=0.4, ranges="one")
        known = b.runner(mains_hz=50.0).part(plan)
        unknown = b.runner().part(plan)
    finally:
        b.close()
    assert known.capture.meta["mainsHz"] == 50.0 and "mainsHz" not in unknown.capture.meta
    assert not _tone(known).may_include_mains
    assert _tone(unknown).may_include_mains


def test_a_tone_that_never_settles_is_flagged_and_read_anyway(state_root):
    """[design 7.4]: a clock wandering by microseconds within a probe is never steady from block to block; the wait
    gives up after STEADY_GIVE_UP_S of probing, records anyway and says so. A steady DAC is steady at its first
    probe."""
    b = Bench(state_root, wander_ppm=50.0, wander_hz=2.0, range_dbv=6)
    try:
        part = b.runner(first_on_top=False).part(RUN.Plan("t1", _sine(1000.0), seconds=0.4, ranges="one"))
    finally:
        b.close()
    m = part.capture.meta
    assert m["steady"] is False and "not steady" in m["steadyWords"]
    assert m["waitedS"] >= RUN.STEADY_GIVE_UP_S and m["probes"] > 1
    c = Bench(state_root, range_dbv=6)
    try:
        ok = c.runner(first_on_top=False).capture(RUN.Plan("t1", _sine(1000.0), seconds=0.4, ranges="one"))
    finally:
        c.close()
    assert ok.meta["steady"] is True and ok.meta["probes"] == 1


# ---- pilots and weak tones [design 8.5] ------------------------------------------------------------------------------

def test_dither_alone_with_pilots_takes_its_fit_from_the_pilots(state_root):
    b = Bench(state_root, ppm=-47.1, range_dbv=0)
    try:
        r = b.runner(first_on_top=False)
        part = r.part(RUN.Plan("zero", spec("zero", RATE), seconds=1.0, ranges="one", pilots=True))
        # without the pilots there is nothing to time it by: a Part with no grid and the reason, never an exception
        bare = r.part(RUN.Plan("zero", spec("zero", RATE), seconds=1.0, ranges="one"))
    finally:
        b.close()
    m = part.capture.meta
    assert m["analysis"]["fit"] == "pilots" and part.grid.fit.source.startswith("pilots")
    assert part.grid.fit.ppm == pytest.approx(-47.1, abs=0.1)
    assert m["pilots"]["note"].startswith("The ratio moved")
    (a, b_), (c, d) = m["pilots"]["spans"]
    k0, k1 = m["signalSpan"]
    assert b_ <= k0 and k1 <= c                   # the signal is read between the pilots, clear of both
    # the remainder is the whole record (zero splits as lines with no list): the analyzer's and the DAC's noise
    assert part.split.method == "lines" and part.split.lines["L"] == []
    noise = 10 * math.log10(C.band_parts(part.split, "L", 20.0, 20000.0, fs=part.grid.fs)[1])
    assert -116.0 < noise < -108.0
    assert json.loads(json.dumps(part.capture.to_json()))["meta"]["pilotFit"]["source"].startswith("pilots")
    # the capture's meta read back from JSON (as a Raw keeps it) still takes its fit from the pilots
    meta = json.loads(json.dumps(part.capture.to_json()))["meta"]
    meta.pop("analysis")
    again = RUN.analyse_part("zero", part.sent, dataclasses.replace(part.capture, meta=meta))
    assert meta["analysis"]["fit"] == "pilots" and again.grid is not None
    assert again.grid.fit.ppm == pytest.approx(part.grid.fit.ppm, abs=1e-9)
    assert bare.grid is None and bare.split is None
    assert "no line" in " ".join(bare.capture.meta["analysis"]["why"])


# ---- capture rates ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fs", (96000, 384000))
def test_other_capture_rates_work(state_root, fs):
    """96 kHz, and 384 kHz on a fake built at that rate (the app allows it only for an analyzer whose own 384 kHz
    check has passed [design 12.8])."""
    b = Bench(state_root, fs=fs, ppm=37.3, range_dbv=6)
    try:
        part = b.runner(first_on_top=False).part(RUN.Plan("t1", _sine(1000.0), seconds=0.4, ranges="one"))
    finally:
        b.close()
    assert part.capture.fs == fs and part.grid.fs == (96000 if fs == 96000 else 384000)
    tone, h3, _ = _figures(part)
    assert part.grid.fit.ppm == pytest.approx(37.3, abs=0.1)
    assert tone == pytest.approx(20 * math.log10(2.0) - 1.0, abs=0.01)
    assert h3 == pytest.approx(-120.0, abs=0.5)


# ---- the record's length, stopping -----------------------------------------------------------------------------------

def test_record_frames_is_the_reading_and_its_margins_in_whole_chunks():
    from dac import signals
    from dac.clock import resample as R
    sig = signals.make(_sine())                     # a period of one second
    assert RUN.reading_periods(1.0, sig) == (1, 1.0)
    assert RUN.reading_periods(1.4, sig) == (2, 2.0)
    for fs in (48000, 192000, 384000):
        n = RUN.record_frames(1.4, sig, fs)
        assert n % 2048 == 0
        reach = R.kernel_table(fs, R.grid_rate(RATE, fs, kind="pcm")).reach
        need = 2 * fs + R.margin_frames(fs, reach, 0.0, 1500.0, 2 * fs)
        assert need <= n < need + 2048
    # [design 8.2 "Speed"] names a 60 s record at 384 kHz, the longest acquisitionS: never cut short
    tone = signals.make(_sine(1000.0))
    for secs, fs in ((30.0, 384000), (44.0, 192000), (RUN.ACQUISITION_S_MOST, 192000), (RUN.ACQUISITION_S_MOST, 384000)):
        n = RUN.record_frames(secs, tone, fs)
        reach = R.kernel_table(fs, R.grid_rate(RATE, fs, kind="pcm")).reach
        assert n >= secs * fs + R.margin_frames(fs, reach, 0.0, 1500.0, int(secs * fs)), (secs, fs)
        assert n <= RUN.MAX_FRAMES
    # past what one acquisition takes: refused, with the longest reading at that rate, never shortened
    with pytest.raises(Refused) as e:
        RUN.record_frames(100.0, tone, 384000)
    assert e.value.code == "too_long" and "longest reading" in e.value.words
    assert 60.0 <= e.value.details["mostS"] < 100.0
    zero = signals.make(spec("zero", RATE))
    assert RUN.reading_periods(0.5, zero)[0] == 1


def test_should_stop_stops_the_stream_and_raises(state_root):
    b = Bench(state_root, range_dbv=6)
    try:
        r = b.runner(should_stop=lambda: True)
        with pytest.raises(RUN.Stopped):
            r.capture(RUN.Plan("t1", _sine(), ranges="one"))
        assert b.stream.status().playing is False
    finally:
        b.close()


def test_plan_refuses_nonsense():
    with pytest.raises(ValueError):
        RUN.Plan("x", _sine(), ranges="three")
    with pytest.raises(ValueError):
        RUN.Plan("x", _sine(), seconds=0.0)
    p = RUN.Plan("x", _sine())
    assert p.seconds == T.ACQUISITION_S_DEFAULT and p.to_json()["ranges"] == "two"
    assert isinstance(QA403(FakeAnalyzer()), RUN.Analyzer)
