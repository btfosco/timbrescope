"""[design 13.3]: [design T13] end to end, [design T26] for every window and capture rate, [design T27] at every
offset of [design T3].

T13 (dropouts): "A dropped and a repeated block are each detected, in playback and in capture." Here a block is
dropped or repeated by the path between the feed and the DAC (dac.sim.faults, planted in a SimulatedSink), the part
is played and captured by the program's own runner (dac.run.Runner.part over a FakeAnalyzer whose source is the
sink's DAC) and judged by the procedure path.continuity: "failed", with a place in the record near where the block
went; a clean path is not failed. A silent fault (no stream flag) must be found in the capture; a flagged one is
also reported from the stream's own counts (the playback side): a dropout as an underrun, a repeated block as an
overload (dac.sink.simulated.FLAGGED). The dropout fault zeroes its frames in place; a block whose frames really move
is also planted, silent, on each side: deleted (the rest brought forward) or repeated (the rest delayed) in what the
DAC plays, and lost or taken twice in the analyzer's record while the DAC plays a clean stream. Each fails
continuity from the capture alone, at its place, with nothing in the stream's counts.

T26 (noise from a spectrum): "White noise of known level reads the same density under every window, FFT length and
capture rate, and its band sum equals its RMS through the same band in time" [Dunn AN-5 pp. 78-80; Heinzel 2002,
sections 9, 10]: the density is the power over the window's noise bandwidth [Heinzel 2002, eqs. 21-23]. Every window
of dac.spectra.WINDOWS (hft248d and blackman among them), FFT lengths of 4096 and 16384, at 48, 96, 192 and 384 kHz;
the band in time is the record filtered to 20 Hz to 20 kHz by one transform of the whole record (numpy alone).

T27 (the two two-clock methods, both the program's own [design 8.2, 8.6]): "8.2 and 8.6 give the same harmonic levels
on the simulated DAC at every offset of T3": turnback.k5_methods on a part made by dac.run.analyse_part at every offset
of dac.thresholds.OFFSETS_PPM, with
drift and wander; tests/test_dac_turnback.py takes ten cases.

Each family can fail: T13 by the clean path (which must not fail) beside the faulty ones, T26 by the window's noise
bandwidth left out (the error a spectrum read without it makes), T27 by a planted wrong fit, which K5 reports. T13 and
T27 are each one test, so that their parts are made once, never again on another worker.

T29 (an idle tone moving with the DC offset, its lines under the spectrum's floor, found by X8 in the waveform and the
autocorrelation) is tested in tests/test_dac_cover_t29.py, with the simulator's spread idle pattern."""
import math
import os

import numpy as np
import pytest

from dac import meas
from dac import run as RUN
from dac import spectra as S
from dac import thresholds as T
from dac.model import ClockFit, MeasInput, spec
from dac.sim.dac import SimulatedDac
from dac.sim.faults import fault
from dac.sink.base import Device, OpenRequest
from dac.sink.simulated import SimulatedSink
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer
from test_dac_cover_t3 import FS, RATE, _native_dir, a3_for, dac_at, made, sine  # noqa: F401

# ---- [design T13] ----------------------------------------------------------------------------------------------------

DEV = "sim-cover-dac"
BLOCK = 480                   # frames dropped or repeated: 10 ms at 48 kHz
AT_FRAME = 36000              # where the block goes: this DAC frame after the stream's start (0.75 s). The runner's
#                               capture starts a varying time after the stream does (2048 or 20352 frames in these
#                               runs) and lasts 1.024 s, so this lands inside every record; each run checks it did
EDGE_S = 0.1                  # the place planted must be this far inside the record
PLACE_TOL_S = 0.02            # the place read against the place planted (the runner's own estimate of the frame played
#                               at the capture's start is a few ms out, and the splice shows at either end of the block)


def _continuity(part):
    res = meas.run("path.continuity", MeasInput(parts={"t1": part}, settings={}, record={}))
    (c,) = res.checks
    assert c.name == "continuity"
    return c


def _places_s(check, part):
    """Every place the check points at, seconds into the record: the predictor's capture frames and the period
    comparison's times, from the figures (whatever words carry them)."""
    info = (check.figures.get("parts") or {}).get("t1") or {}
    out = []
    for ch, pr in (info.get("predictor") or {}).items():
        out += [float(k) / part.capture.fs for k in pr.get("flagged") or ()]
    for ch, pb in (info.get("periods") or {}).items():
        out += [float(s) for s in pb.get("flagged") or ()]
    return out


class _DeletedFeed:
    """A feed with BLOCK frames from feed frame `at` taken out and the rest brought forward: the DAC plays frame
    at + count where it would have played frame `at`, and everything after it early by `count` frames (a block lost
    on the playback side, the stream running on). Everything else is the feed's own (its signal's lines too: the
    simulated DAC takes what the codes depart from them through its interpolator, as with a repeated block)."""

    def __init__(self, feed, at, count):
        self._feed, self._at, self._count = feed, int(at), int(count)
        self.length = None if feed.length is None else max(int(feed.length) - self._count, 0)

    def __getattr__(self, name):
        return getattr(self._feed, name)

    def frames(self, start, n):
        m = np.arange(int(start), int(start) + int(n))
        src = np.where(m < self._at, m, m + self._count)
        if self._feed.length is not None:
            src = np.minimum(src, int(self._feed.length) - 1)
        s0 = int(src.min()) if n else 0
        blk = np.asarray(self._feed.frames(s0, int(src.max()) - s0 + 1 if n else 0))
        return blk[src - s0]


class _DeletingStream:
    """The runner's stream with every feed it plays given to the device as a _DeletedFeed: a silent block deletion on
    the playback side (the stream's counts see nothing)."""

    def __init__(self, stream, at, count):
        self._stream, self._at, self._count = stream, at, count

    def __getattr__(self, name):
        return getattr(self._stream, name)

    def play(self, feed, loop=False):
        return self._stream.play(_DeletedFeed(feed, self._at, self._count), loop=loop)


class _CaptureSplice:
    """The analyzer's side of the path: what its inputs read from the DAC with a block of its own record lost
    ("delete": from the instant DAC frame `at` plays, every sample reads the DAC `count` frames later) or taken
    twice ("repeat": from `count` frames after that instant, every sample reads the DAC `count` frames earlier, so
    the block before is in the record twice). The DAC itself plays a clean stream."""

    def __init__(self, dac, kind, at, count):
        assert kind in ("delete", "repeat")
        self.dac, self.kind, self.at, self.count = dac, kind, int(at), int(count)

    def _at_s(self):
        """The analyzer time at which the DAC plays frame `at` (the DAC's offset taken out; it has no drift or wander
        here)."""
        start = float(self.dac.truth["play"]["start_s"])
        return start + self.at / RATE / (1.0 + self.dac.ppm * 1e-6)

    def volts(self, channel, fs, t0, n):
        ts = self._at_s() + (0.0 if self.kind == "delete" else self.count / RATE)
        shift = (1.0 if self.kind == "delete" else -1.0) * self.count / RATE
        k = int(min(max(math.ceil((ts - t0) * fs), 0), n))         # the first sample read across the splice
        head = self.dac.volts(channel, fs, t0, k) if k else np.zeros(0)
        tail = self.dac.volts(channel, fs, t0 + k / fs + shift, n - k) if n - k else np.zeros(0)
        return np.concatenate([head, tail])


def _run(root, faults=(), playback_delete=None, capture=None):
    """The t1 part (997 Hz at -1 dBFS) played through a SimulatedSink with `faults` between the feed and its DAC
    (+12.3 ppm), captured at 48 kHz by a FakeAnalyzer whose source is that DAC, by the program's runner.
    `playback_delete` (at, count): a silent block deletion on the playback side (_DeletingStream). `capture` (kind,
    at, count): a block lost or taken twice on the analyzer's side (_CaptureSplice), the playback clean."""
    fake = FakeAnalyzer(seed=5)
    qa = QA403(fake, sample_rate=FS, settle_s=0.1, relock_s=0.0)
    qa.connect()
    qa.set_input_range(6)
    dac = SimulatedDac(name="Test DAC", ppm=12.3, noise_v=2e-6, seed=3)
    dev = Device(id=DEV, name="Test DAC", transport="usb", channels=2, rates=(RATE,), formats=("int24",),
                 volume=False, mute=False)
    sink = SimulatedSink([(dev, dac)], root / f"s{len(os.listdir(root))}", guard=False,
                         now=lambda: float(fake.source_time_s), faults=faults)
    sink.on_open = lambda d, x: setattr(fake, "source", x if capture is None else _CaptureSplice(x, *capture))
    stream = sink.open(OpenRequest(DEV, RATE, 24))
    try:
        plan = RUN.Plan("t1", spec("sine", RATE, level=-1.0, freq=997.0), seconds=1.0, ranges="one")
        played = stream if playback_delete is None else _DeletingStream(stream, *playback_delete)
        part = RUN.Runner(qa, played, first_on_top=False).part(plan)
    finally:
        stream.close()
    assert fake.voiced_with_source == 0          # the analyzer's outputs played nothing: the DAC was the only source
    return part


def _planted_s(part, splice):
    """Where DAC frame `splice` falls in the part's record, seconds; it must be well inside the record, or the fault
    was planted where no capture can see it (a test fault, said so)."""
    want = (splice - float(part.capture.meta["playedFrom"])) / RATE
    length = len(part.capture.left) / part.capture.fs
    assert EDGE_S <= want <= length - EDGE_S, ("the block was planted outside the record", splice, want, length)
    return want


def test_t13_dropped_and_repeated_blocks_end_to_end(tmp_path):
    """One test (its runs are made once): a clean path is not failed; a silent dropped or repeated block (nothing in
    the stream's counts) fails continuity from the capture alone, at its place (a dropped block splices where it
    starts, a repeated one where the repeat ends and the stream runs on); a flagged dropout or repeated block (the
    playback side) is counted by the stream, a dropout as an underrun and a repeat as an overload, each of which fails
    continuity on its own, and the capture shows it too, at its place."""
    clean = _run(tmp_path)
    c = _continuity(clean)
    assert c.word == "confirmed", c.detail          # never failed; a -1 dBFS tone can show a slip of a frame
    assert not _places_s(c, clean)
    _planted_s(clean, AT_FRAME)
    for kind in ("dropout", "repeat"):
        part = _run(tmp_path, [(fault(kind, at=AT_FRAME, count=BLOCK), {"silent": True})])
        c = _continuity(part)
        assert c.word == "failed", (kind, c.detail)
        assert c.figures["underruns"] == 0 and c.figures["overloads"] == 0
        want = _planted_s(part, AT_FRAME + (BLOCK if kind == "repeat" else 0))
        places = _places_s(c, part)
        assert places and min(abs(p - want) for p in places) <= PLACE_TOL_S, (kind, want, places[:6], c.detail)
    for kind, count in (("dropout", "underruns"), ("repeat", "overloads")):
        part = _run(tmp_path, [fault(kind, at=AT_FRAME, count=BLOCK)])
        status = part.capture.meta["status"]
        assert status[count] == 1, (kind, status)
        c = _continuity(part)
        assert c.word == "failed" and c.figures[count] == 1, (kind, c.figures, c.detail)
        assert c.figures["underruns"] + c.figures["overloads"] == 1, (kind, c.figures)
        want = _planted_s(part, AT_FRAME + (BLOCK if kind == "repeat" else 0))
        places = _places_s(c, part)
        assert places and min(abs(p - want) for p in places) <= PLACE_TOL_S, (kind, want, places[:6], c.detail)
    # The four ways a block's frames really move in time, none of them flagged by the stream: deleted (the rest
    # brought forward, not zeroed in place as the dropout fault above does) or repeated (the rest delayed), on the
    # playback side (the DAC plays the moved frames) and on the capture side (the DAC plays a clean stream, the
    # analyzer's record loses a block or holds one twice). Each fails continuity from the capture alone, at its place:
    # a deletion splices where it starts, a repetition where the repeat ends.
    moved = {
        ("playback", "delete"): {"playback_delete": (AT_FRAME, BLOCK)},
        ("playback", "repeat"): {"faults": [(fault("repeat", at=AT_FRAME, count=BLOCK), {"silent": True})]},
        ("capture", "delete"): {"capture": ("delete", AT_FRAME, BLOCK)},
        ("capture", "repeat"): {"capture": ("repeat", AT_FRAME, BLOCK)},
    }
    assert set(moved) == {(side, kind) for side in ("playback", "capture") for kind in ("delete", "repeat")}
    for (side, kind), how in moved.items():
        part = _run(tmp_path, **how)
        status = part.capture.meta["status"]
        assert status["underruns"] == 0 and status["overloads"] == 0, (side, kind, status)
        c = _continuity(part)
        assert c.word == "failed", (side, kind, c.detail)
        assert c.figures["underruns"] == 0 and c.figures["overloads"] == 0, (side, kind, c.figures)
        want = _planted_s(part, AT_FRAME + (BLOCK if kind == "repeat" else 0))
        places = _places_s(c, part)
        assert places and min(abs(p - want) for p in places) <= PLACE_TOL_S, (side, kind, want, places[:6], c.detail)


# ---- [design T26] ----------------------------------------------------------------------------------------------------

T26_RATES = (48000, 96000, 192000, 384000)
T26_LENGTHS = (4096, 16384)
T26_SECONDS = 1.5
T26_NOISE_V = 1e-3            # V RMS from 0 to half the rate
LO, HI = 20.0, 20000.0
WINDOW_SPREAD_DB = 0.06       # the windows' densities on one record, largest less smallest: these records give at most
#                               0.035 dB (their different weightings of the same noise); a noise bandwidth 3.5 % out
#                               is 0.15 dB


def _band_in_time(x, fs):
    """The record through 20 Hz to 20 kHz by one transform of the whole record, as power (V^2) in time."""
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1.0 / fs)
    X[(f < LO) | (f > HI)] = 0.0
    y = np.fft.irfft(X, len(x))
    return float(np.mean(y * y))


@pytest.fixture(scope="module")
def t26():
    out = []
    for fs in T26_RATES:
        x = np.random.default_rng(fs).normal(0.0, T26_NOISE_V, int(T26_SECONDS * fs))
        in_time = _band_in_time(x, fs)
        for n in T26_LENGTHS:
            for w in S.WINDOWS:
                sp = S.power_average(x, fs, n, window=w, overlap=S.recommended_overlap(w, n))
                out.append((fs, n, w, sp, in_time))
    return out


def _tol_db(sp):
    """Four standard deviations of a band sum of white noise: the band's bins over the window's noise bandwidth (the
    independent ones) times the effective averages [Heinzel 2002, section 10]."""
    bins = (HI - LO) / sp.bin_hz
    k = max(1.0, bins / sp.nbw_bins) * max(1.0, sp.effective_averages)
    return 4.0 * 10.0 * math.log10(1.0 + 1.0 / math.sqrt(k))


def _density_err_db(sp, fs):
    """The density read in 20 Hz to 20 kHz against the level set, dB."""
    want = T26_NOISE_V ** 2 / (fs / 2.0)                         # V^2 per hertz, white to half the rate
    d = S.density(sp)
    band = (sp.f >= LO) & (sp.f <= HI)
    return 10 * math.log10(float(np.mean(d[band] ** 2)) / want)


def _spreads_db(errs):
    """{(fs, n): largest less smallest of the windows' density errors}: the windows read one record, so its own
    departure from the level set is common to them and leaves the spread."""
    by = {}
    for (fs, n, w), e in errs.items():
        by.setdefault((fs, n), []).append(e)
    return {k: max(v) - min(v) for k, v in by.items()}


def test_t26_white_noise_reads_one_density_under_every_window_length_and_rate(t26):
    """Each window, FFT length and rate reads the density set within four standard deviations of its band sum (the
    record's own departure from the level set is that scatter, so nothing is added to it); and, for each rate and
    length, the windows agree with each other within WINDOW_SPREAD_DB, which catches a window whose noise bandwidth
    is a few per cent out (0.15 dB for 3.5 %)."""
    assert {w for _, _, w, _, _ in t26} == set(S.WINDOWS) >= {"hft248d", "blackman", "hann", "blackmanharris"}
    assert {fs for fs, *_ in t26} == set(T26_RATES)
    errs = {}
    for fs, n, w, sp, in_time in t26:
        err = errs[(fs, n, w)] = _density_err_db(sp, fs)
        assert abs(err) <= _tol_db(sp), (fs, n, w, err, _tol_db(sp))
    spreads = _spreads_db(errs)
    assert len(spreads) == len(T26_RATES) * len(T26_LENGTHS)
    assert max(spreads.values()) <= WINDOW_SPREAD_DB, spreads


def test_t26_planted_a_window_noise_bandwidth_off_by_3_5_percent_fails_the_spread(t26):
    """The spread can fail: one window's density read with its noise bandwidth 3.5 % out (0.15 dB) departs from the
    others by more than WINDOW_SPREAD_DB at every rate and length."""
    for w_bad in ("hann", "flattop", "hft248d"):
        errs = {}
        for fs, n, w, sp, in_time in t26:
            errs[(fs, n, w)] = _density_err_db(sp, fs) + (10 * math.log10(1.035) if w == w_bad else 0.0)
        spreads = _spreads_db(errs)
        assert min(spreads.values()) > WINDOW_SPREAD_DB, (w_bad, spreads)


def test_t26_band_sum_equals_the_rms_through_the_same_band_in_time(t26):
    for fs, n, w, sp, in_time in t26:
        got = S.band_power(sp, LO, HI)
        err = 10 * math.log10(got / in_time)
        assert abs(err) <= _tol_db(sp), (fs, n, w, err, _tol_db(sp))


def test_t26_planted_the_noise_bandwidth_left_out_fails(t26):
    """The test can fail: a density read as the bin's level over the bin width, without the window's noise bandwidth,
    departs by more than the tolerance under every window but the rectangular."""
    for fs, n, w, sp, in_time in t26:
        if w == "rect":
            continue
        wrong = sp.amp ** 2 / sp.bin_hz                          # nbw_bins forgotten
        band = (sp.f >= LO) & (sp.f <= HI)
        err = 10 * math.log10(float(np.mean(wrong[band])) / (T26_NOISE_V ** 2 / (fs / 2.0)))
        assert abs(err) > _tol_db(sp), (fs, n, w, err)


# ---- [design T27] ----------------------------------------------------------------------------------------------------

H2_DBC, H3_DBC = -110.0, -100.0


def _a2_for(dbc, amp):
    """y = x + a2 x^2 makes a2 amp^2 / 2 at 2f (by cos^2 t = (1 + cos 2t) / 2, computed here)."""
    return 2.0 * 10.0 ** (dbc / 20.0) / amp


def _k5(part):
    return meas.run("turnback.k5_methods", MeasInput(parts={"t1": part}, settings={"dac": {}, "mainsHz": 50.0,
                        "path": {"extL": 0.0, "extR": 0.0}}))


def test_t27_the_two_methods_agree_at_every_offset_of_t3():
    """Both methods read the second and third harmonics as set (-110 and -100 dBc) within [design T3]'s harmonic
    tolerance ([design 15.2]) and agree within [design 10.4 K5]'s at every offset of OFFSETS_PPM, with drift and
    wander. The test can fail: the resampling method
    handed a fit 20 ppm from the DAC's (as wrong pilots would give) reads its harmonics high, the turned-back blocks
    do not, and K5 reports the disagreement. One test, so its parts are made once."""
    s = sine(-1.0)
    amp = s.lines[0].amp
    kw = {"a2": _a2_for(H2_DBC, amp), "a3": a3_for(H3_DBC, amp)}
    for ppm in T.OFFSETS_PPM:
        part = made("t1", s, dac_at(ppm, **kw))
        assert part.capture.meta["analysis"]["fit"] == "own", ppm
        res = _k5(part)
        assert [c.word for c in res.checks] == ["confirmed"], (ppm, [(c.word, c.detail) for c in res.checks])
        for ch in "LR":
            (tone,) = res.record["methods"]["parts"]["t1"]["channels"][ch]
            rows = {r["h"]: r for r in tone["lines"]}
            for h, want in ((2, H2_DBC), (3, H3_DBC)):
                row = rows[h]
                assert row["compared"], (ppm, ch, row)
                assert abs(row["diffDb"]) <= T.METHODS_TOL_DB, (ppm, ch, row)
                assert row["turnbackDbc"] == pytest.approx(want, abs=T.OFFSET_TOL_HARMONIC_DB), (ppm, ch, row)
                assert row["resamplingDbc"] == pytest.approx(want, abs=T.OFFSET_TOL_HARMONIC_DB), (ppm, ch, row)
    ppm = -123.7
    wrong = ClockFit.of(FS, RATE, ppm=ppm + 20.0, source="pilots: a wrong fit, planted")
    part = made("t1", s, dac_at(ppm, **kw), fit=wrong)
    assert part.capture.meta["analysis"]["fit"] == "given"
    (c,) = _k5(part).checks
    assert c.word == "failed", c.detail
