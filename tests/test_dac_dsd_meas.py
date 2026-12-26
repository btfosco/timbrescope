"""The DSD measurements S1 to S15 [design 10.3, 9.2, 5.5; design T16], run through dac.meas.run as the app runs
them.

The parts are played to simulated DACs that accept DoP (dac.sim.dac.SimulatedDac with dsd), the streams rendered by
dac.dsd.render and captured at 192 kHz by dac.sim.dac.capture with a white analyzer floor, then brought onto the DAC's
grid by dac.run.analyse_part, as the runner does. The app's end-to-end run goes through app.dacsource.acquire and
app.dacanalyse.analyse in demo, the simulated analyzer recording a simulated DAC on its own clock. The compiled
library is built in a temporary folder; without a C compiler the file is skipped. The app's DSD path (plans, the
controller's gathering across rates, runs end to end in demo) is tests/test_dac_dsd_app.py.

Where the expected figures come from: 0 dB SA-CD a sine at half the full modulation [SA-CD Part 2 D.2]; a one gives a
rising voltage [SA-CD Part 2 E.4]; the 40 to 100 kHz figure that [SA-CD Part 2 D.4] defines with its own filters and
averaging, which S5 reads as a band sum instead and says so; levels read after the 50 kHz low-pass [SA-CD Part 2 D.1;
design 9.2]; the AES17 methods used with 0 dB SA-CD as reference (6.4.1's dynamic range, 6.3.5 and 6.3.6's bands,
6.2.3's sweep), never under AES17's name [design 9.2]; the highest usable level found as L1 is [design 9.1; AES17
6.2.1]. The planted stages' products are worked out here by trigonometric identity."""
import math

import numpy as np
import pytest

from conftest import need_native

import dac.native as N
from dac import meas as MEAS
from dac import run as RUN
from dac.dsd.render import dop_feed, render
from dac.files import dop as DOP
from dac.meas import dsd as D
from dac.model import Capture, ClockFit, MeasInput, spec
from dac.sim.dac import SimulatedDac, capture as sim_capture, filter_response, lines_of
from conftest import run_native_dir  # noqa: E402

DSD64 = 2822400
CARRIER = DSD64 // 16
FS = 192000
READ_S = 0.3
RENDER_S = 0.7                                             # the wait and the reading, with some over
FULL_SCALE_V = 3.0                                         # a generic full scale, not the 2 V most tests use
LEVEL_DB = -6.0
PROCEDURES = ("s1_reference", "s2_highest", "s3_thdn", "s4_dynamic_range", "s5_ultrasonic", "s6_filter",
              "s7_response", "s8_pairs", "s9_polarity", "s10_rates", "s11_lock", "s12_lowpass", "s13_whose",
              "s14_low_level", "s15_above_band")


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    """The compiled modulator, built in a temporary folder; the file is skipped without a C compiler."""
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    try:
        need_native("the compiled DSD modulator")
    except BaseException:
        mp.undo()
        raise
    yield
    N.reset()
    mp.undo()


def _dac(noise_v=0.0, seed=13):
    return SimulatedDac(name="Test DAC", full_scale_v=FULL_SCALE_V, ppm=3.8, noise_v=noise_v, seed=seed,
                        filter="sharp", dsd={"accepts": True, "level_db": LEVEL_DB})


class Player:
    """Plays one part after another to a simulated DAC and captures each as the runner would (one range). The DAC's
    clock is given to the analysis as the simulator knows it (a fit that names itself as given, so analyse_part uses
    it as it would the pilots'): these tests are of the procedures' arithmetic, not of the clock fit, which the
    end-to-end run below goes through."""

    def __init__(self, dac, noise_dbv=-140.0, fs=FS):
        self.dac, self.noise_dbv, self.t, self.fs = dac, noise_dbv, 0.0, int(fs)

    def _clock(self, start, t0, rate):
        d = self.dac
        a0 = float(d.dac_time(np.array([t0]))[0] - d.dac_time(np.array([start]))[0])
        a1 = float(d.dac_time(np.array([t0 + 1.0]))[0] - d.dac_time(np.array([t0]))[0])
        return ClockFit(self.fs, int(rate), (a0, a1, 0.0), 0.0, "pilots: the simulated DAC's own clock, given by the "
                                                                 "test")

    def part(self, name, sent, rng=12):
        if hasattr(sent, "lead"):                          # a DsdStream: its DoP words
            feed = dop_feed(sent)
            frames, length, lead_s = feed.frames, feed.length, sent.lead / float(sent.rate)
        else:                                              # PCM words on the DoP stream (pcm:t0), as dacsource plays it
            frames, length, lead_s = sent.frames, None, 0.0
        start = self.t + 0.05
        self.dac.play(rate=CARRIER, bits=24, frames=frames, lines=lines_of(sent), start_s=start, length=length,
                      carrier="dop")
        n = RUN.record_frames(READ_S, sent, self.fs)
        t0 = start + lead_s + 0.05
        left, right = sim_capture(self.dac, self.fs, t0, n, analyzer_noise_dbv=self.noise_dbv, seed=7)
        self.t = t0 + n / self.fs
        periods, read_s = RUN.reading_periods(READ_S, sent)
        plan = RUN.Plan(name, sent.spec, seconds=READ_S, ranges="one").to_json()
        plan.update(periods=periods, readingS=read_s)
        cap = Capture(fs=self.fs, left=left, right=right, input_range=rng, overloaded=False, spec=sent.spec,
                      digest=sent.digest, meta={"plan": plan, "leadS": 0.0, "mainsHz": 50.0})
        rate = sent.rate if hasattr(sent, "lead") else sent.spec.rate
        return RUN.analyse_part(name, sent, cap, fit=self._clock(start, t0, rate))


def _dsd(kind, level=None, freq=None, profile="quiet", seed=1, seconds=RENDER_S, **params):
    return render(spec(kind, DSD64, bits=1, fmt="dsd", level=level, freq=freq, profile=profile, seed=seed,
                       params=params), seconds=seconds)


@pytest.fixture(scope="module")
def streams(native):
    from dac import signals
    out = {"dsd:t0": _dsd("sine", 0.0, 1000.0), "dsd:t20": _dsd("sine", -20.0, 1000.0), "dsd:t0:hl": _dsd("sine", 0.0, 1000.0, profile="high-level"),
           "dsd:zero": _dsd("zero"), "dsd:silence": _dsd("silence"), "dsd:pol": _dsd("polarity-two-tone", -1.0, 1000.0),
           "dsd:t60": _dsd("sine", -60.0, 1000.0)}
    out["pcm:t0"] = signals.make(spec("sine", CARRIER, bits=24, level=0.0, freq=1000.0, dither="tpdf", seed=1))
    return out


@pytest.fixture(scope="module")
def clean(streams):
    """A clean DAC (no noise of its own), the analyzer's floor at -140 dBV."""
    pl = Player(_dac())
    parts = {n: pl.part(n, streams[n]) for n in ("dsd:t0", "pcm:t0", "dsd:pol", "dsd:zero", "dsd:silence",
                                                    "dsd:t60", "dsd:t20")}
    parts["hl:t0"] = pl.part("dsd:t0", streams["dsd:t0:hl"])
    return parts


def _inp(parts, **kw):
    return MeasInput(parts=dict(parts), settings={"dac": {"bandEdge": 20000.0, "notchQ": 3.0}, "mainsHz": 50.0,
                        "path": {"extL": 0.0, "extR": 0.0}},
                     **kw)


def _readable(res):
    for r in res.readings:
        assert r.words()                                   # a number, a bound or a dash with its reason
        assert r.named != "AES17" and "(AES17 " not in r.label, r     # [design 9.2]: never under AES17's name
        if r.named:
            assert r.named.endswith("with 0 dB SA-CD as reference"), r


# ---- S1: the output at 0 dB SA-CD and the DSD-to-PCM offset [design 9.2; SA-CD Part 2 D.2, E.1] -----------------------

def test_s1_reads_the_dsd_to_pcm_offset_of_a_dac_at_minus_6_db(clean):
    res = MEAS.run("dsd.s1_reference", _inp({k: clean[k] for k in ("dsd:t0", "pcm:t0")}))
    _readable(res)
    want_v = FULL_SCALE_V * 10 ** (LEVEL_DB / 20.0)
    for ch in ("L", "R"):
        assert res.reading("dsdOffsetDb", ch).value == pytest.approx(LEVEL_DB, abs=0.1)
        assert res.reading("sacdV", ch).value == pytest.approx(want_v, rel=0.01)
    assert res.record["dsdOffsetDb"] == pytest.approx(LEVEL_DB, abs=0.1)
    assert res.record["sacdV"] == pytest.approx(want_v, rel=0.01)
    assert set(res.record["sacdVByChannel"]) == {"L", "R"}
    # without PCM full scale (no pcm:t0, no L2, none given) the offset is a dash saying where it would come from
    alone = MEAS.run("dsd.s1_reference", _inp({"dsd:t0": clean["dsd:t0"]}))
    assert alone.reading("dsdOffsetDb", "L").is_dash and "pcm:t0" in alone.reading("dsdOffsetDb", "L").reason
    # ... and L2 at L1 of the device check stands for it [design 9.1]: 2.67 V at -1 dBFS is 3 V at full scale
    l2 = FULL_SCALE_V * 10 ** (-1.0 / 20.0)
    via = MEAS.run("dsd.s1_reference", _inp({"dsd:t0": clean["dsd:t0"]}, l1_dbfs=-1.0, l2_v=l2))
    assert via.reading("dsdOffsetDb", "L").value == pytest.approx(LEVEL_DB, abs=0.1)


# ---- S3 and [design T16]: THD+N beside the stream's own ---------------------------------------------------------------

def test_s3_on_a_clean_dac_is_limited_by_the_quiet_stream(clean):
    """A clean DAC passes the quiet stream's own noise: THD+N reads "limited by the test signal", the stream's own
    beside it. Read at -20 dB SA-CD: the simulator plays a DoP stream wholly through its interpolator (the tone is not
    in closed form there), which adds about -111 to -122 dB of its own against a 0 dB SA-CD tone, as large as the quiet
    stream's -122 dB; 20 dB down the stream's noise is 20 dB nearer the tone and the simulator's stays put."""
    res = MEAS.run("dsd.s3_thdn", _inp({k: clean[k] for k in ("dsd:t0", "dsd:t20", "dsd:t60")}))
    _readable(res)
    for ch in ("L", "R"):
        r, own = res.reading("thdnLevel:-20", ch), res.reading("thdnLevel:-20Sent", ch)
        assert not r.is_dash and not own.is_dash
        assert r.standing.word == "limited by the test signal"
        assert r.standing.own_db == pytest.approx(own.value)
        assert r.named == "by the method of AES17 6.3.1, with 0 dB SA-CD as reference"
        # the quiet profile's noise 20 dB nearer the tone; the reading is the stream's within a decibel
        assert -106.0 < own.value < -98.0
        assert own.value - 0.5 < r.value < own.value + 3.0
        # at 0 dB SA-CD: the stream's own beside it, the reading never cleaner than the stream
        r0, own0 = res.reading("thdn", ch), res.reading("thdnSent", ch)
        assert -126.0 < own0.value < -118.0 and r0.value > own0.value - 0.5
        assert res.reading("h3Sent", ch) is not None and res.reading("h3", ch).unit == "dBc"
        # [design 10.3] S3: harmonics at -20 and -60 dB SA-CD too, each beside the stream's own
        for db in ("-20", "-60"):
            h, hs = res.reading(f"h3:{db}", ch), res.reading(f"h3:{db}Sent", ch)
            assert h is not None and hs is not None and h.unit == hs.unit == "dBc", db
            assert "SA-CD" in h.label
    assert res.reading("thdnLevel:-60", "L") is not None


def test_t16_the_decoded_tone_matches_the_stream_as_sent(clean, streams):
    """[design T16]: through a clean DAC, the decoded tone's level and its noise are the stream's own as sent."""
    p = clean["hl:t0"]
    res = D.s3_thdn(_inp({"dsd:t0": p}))
    st = streams["dsd:t0:hl"]
    for ch in ("L", "R"):
        r, own = res.reading("thdn", ch), res.reading("thdnSent", ch)
        assert own.value > -110.0                           # the high-level profile's noise, far over the floor
        assert r.value == pytest.approx(own.value, abs=0.5)
        lvl = st.figures["channels"][ch]["toneDbSacd"]
        s1 = D.s1_reference(_inp({"dsd:t0": p}))
        got = 20 * math.log10(s1.reading("sacdV", ch).value / (FULL_SCALE_V * 10 ** (LEVEL_DB / 20.0)))
        assert got == pytest.approx(0.0, abs=0.02) and lvl == pytest.approx(0.0, abs=0.02)


# ---- S4: the modulator fed zero and the silence pattern, apart --------------------------------------------------------

@pytest.fixture(scope="module")
def noisy(streams):
    """A DAC with noise of its own (-100 dBV), once as it is and once muting while the silence pattern plays (a stage
    of its own appended to final_stages: SimulatedDac has no such mute)."""
    out = {}
    for mutes in (False, True):
        dac = _dac(noise_v=1e-5, seed=21)
        state = {"silence": False}

        def mute(d, v, span, state=state):
            return v * 0.0 if state["silence"] else v
        if mutes:
            dac.final_stages.append(mute)
        pl = Player(dac, noise_dbv=-125.0)
        parts = {"dsd:zero": pl.part("dsd:zero", streams["dsd:zero"])}
        state["silence"] = True
        parts["dsd:silence"] = pl.part("dsd:silence", streams["dsd:silence"])
        out[mutes] = parts
    return out


def test_s4_reports_the_two_idle_conditions_apart_and_catches_a_mute_on_the_pattern(noisy, clean):
    plain = MEAS.run("dsd.s4_dynamic_range", _inp(noisy[False]))
    _readable(plain)
    for ch in ("L", "R"):
        z, s = plain.reading("idleNoise", ch), plain.reading("idleNoiseSilence", ch)
        assert not z.is_dash and not s.is_dash and z.unit == s.unit == "dBV CCIR-RMS"
        assert z.label != s.label
        assert z.named.startswith("by the method of AES17 6.4.2")
        assert abs(plain.reading("silenceUnderZero", ch).value) < 1.0
    assert plain.record["silenceMuteSuspected"] is False
    muted = MEAS.run("dsd.s4_dynamic_range", _inp(noisy[True]))
    assert muted.record["silenceMuteSuspected"] is True
    assert all(muted.record["silenceMuteBy"][c] for c in ("L", "R"))
    assert muted.reading("silenceUnderZero", "L").value > D.MUTE_SUSPECT_DB
    assert "silence pattern" in muted.record["silenceMuteWords"]
    # the dynamic range by [AES17 6.4.1]'s method on dsd:t60, against the output at 0 dB SA-CD [design 9.2], beside
    # the stream's own
    dr = MEAS.run("dsd.s4_dynamic_range", _inp({k: clean[k] for k in ("dsd:t0", "dsd:t60")}))
    r, own = dr.reading("dynamicRange", "L"), dr.reading("dynamicRangeSent", "L")
    assert not r.is_dash and own.value > 115.0 and r.unit == "dB CCIR-RMS"


# ---- S6: the DSD filter from the modulator's own shaped noise ---------------------------------------------------------

def test_s6_recovers_the_dacs_dsd_filter_to_40_khz(clean):
    res = MEAS.run("dsd.s6_filter", _inp({k: clean[k] for k in ("dsd:t0", "dsd:zero", "dsd:silence")}))
    _readable(res)
    for ch in ("L", "R"):
        sr = next(s for s in res.series if s.key == f"dsdFilter:{ch}")
        f = np.asarray(sr.x)
        y = np.asarray(sr.y, dtype=float)
        # the simulated DSD path: its fifth-order low-pass at 50 kHz, and the sharp filter at the carrier rate
        truth = (-10 * np.log10(1 + (f / 50000.0) ** 10)
                 + 20 * np.log10(np.abs(filter_response("sharp", f, CARRIER))))
        pick = (f >= 20000.0) & (f <= 40000.0)
        assert pick.sum() >= 9, f
        assert np.max(np.abs(y[pick] - truth[pick])) < 0.5, list(zip(f[pick], y[pick] - truth[pick]))
        assert res.reading("dsdFilter:40000", ch).value == pytest.approx(-0.44, abs=0.5)


# ---- S9: a one gives a rising voltage [SA-CD Part 2 E.4] --------------------------------------------------------------

def test_s9_reads_a_rising_output_for_a_one_and_catches_an_inverting_dac(clean, streams):
    res = MEAS.run("dsd.s9_polarity", _inp({"dsd:pol": clean["dsd:pol"]}))
    _readable(res)
    assert [res.reading("dsdPolarity", c).value for c in ("L", "R")] == [0.0, 0.0]
    assert "rising" in res.record["polarity"]["L"]
    dac = _dac()
    dac.final_stages.append(lambda d, v, span: -v)
    inv = MEAS.run("dsd.s9_polarity", _inp({"dsd:pol": Player(dac).part("dsd:pol", streams["dsd:pol"])}))
    assert [inv.reading("dsdPolarity", c).value for c in ("L", "R")] == [180.0, 180.0]
    assert "falling" in inv.record["polarity"]["R"]


# ---- every DSD procedure of [design 10.3] through dac.meas.run --------------------------------------------------------

def test_every_dsd_procedure_runs_through_dac_meas_run(clean, noisy):
    parts = dict(clean)
    parts["dsd:profile2:t0"] = parts.pop("hl:t0")
    parts["dsd:lvl:-20"] = parts["dsd:t0"]
    full = _inp(parts)
    empty = _inp({})
    for name in PROCEDURES:
        res = MEAS.run(f"dsd.{name}", full)
        assert res.procedure == f"dsd.{name}" and res.readings and res.summary, name
        assert "refused" not in res.record, (name, res.record)
        _readable(res)
        nothing = MEAS.run(f"dsd.{name}", empty)
        assert nothing.readings and all(r.is_dash for r in nothing.readings), name
    # S15: the stream's own above the band, beside every DSD result
    s15 = D.s15_above_band(full)
    assert s15.reading("stream20-50k:dsd:zero", "L").unit == "dB SA-CD"
    # S12: without a low-pass comparison, K3's departure is printed (K3 is not optional for DSD) [design 10.3, 10.4]
    s12 = D.s12_lowpass(full)
    assert s12.checks[0].word == "not shown"
    assert any(D.K3_DEPARTURE in r.departures for r in s12.readings)
    # S13: what stays between two profiles is the DAC's own
    s13 = D.s13_whose(full)
    assert s13.record["whoseParts"] == ["dsd:t0", "dsd:profile2:t0"] and s13.record["whose"]
    # S5: 40 to 100 kHz is a band sum, said as a departure from [SA-CD Part 2 D.4] (its filters and averaging are not
    # reproduced)
    s5 = D.s5_ultrasonic(full)
    r = s5.reading("ultra40to100k", "L")
    assert any(d.startswith("SB D.4") for d in r.departures) and s5.reading("ultra40to100kSent", "L") is not None




# ---- S2: the highest usable level, found as L1 is, on the level sweep's own parts -------------------------------------

def _gain_stage(state):
    """A planted stage whose gain the test sets per part (a compressor with no distortion of its own)."""
    def stage(d, v, span, state=state):
        return v * 10.0 ** (state["db"] / 20.0)
    return stage


def _cubic_stage(c2=0.0, c3=0.0):
    """A planted memoryless non-linearity on the DAC's output volts: v + c2 v^2 - c3 v^3."""
    def stage(d, v, span):
        return v + c2 * v ** 2 - c3 * v ** 3
    return stage


@pytest.fixture(scope="module")
def sweep(native):
    """The level sweep's parts as app.dacsource names them (dsd:lvl:<db>, no dsd:t0), the levels above the quiet
    profile's highest (+2.0 dB SA-CD at DSD64) from the high-level profile, as the app plays them."""
    return {db: _dsd("sine", db, 1000.0, profile="quiet" if db <= 2.0 else "high-level") for db in (0.0, 1.0, 2.0, 3.0)}


def test_s2_finds_where_the_output_falls_0_3_db_short_on_the_sweeps_own_parts(sweep):
    """[design 9.1, 9.2; AES17 6.2.1 b]: compression is read against the sweep's own 0 dB SA-CD point when no dsd:t0 is
    played (the app's tvl plays only dsd:lvl:*), so the 0.3 dB criterion fires: a planted compressor 0, 0, -0.2 and -0.4
    dB at 0 to +3 dB SA-CD falls 0.3 dB short at +2.5 dB SA-CD (a straight line between the two levels, as [design 9.1]
    interpolates)."""
    state = {"db": 0.0}
    dac = _dac()
    dac.final_stages.append(_gain_stage(state))
    pl = Player(dac)
    plant = {0.0: 0.0, 1.0: 0.0, 2.0: -0.2, 3.0: -0.4}
    parts = {}
    for db, st in sweep.items():
        state["db"] = plant[db]
        parts[f"dsd:lvl:{int(db)}"] = pl.part(f"dsd:lvl:{int(db)}", st)
    res = MEAS.run("dsd.s2_highest", _inp(parts))
    _readable(res)
    for ch in ("L", "R"):
        for db, want in plant.items():
            assert res.reading(f"compression:{int(db)}", ch).value == pytest.approx(want, abs=0.05), (db, ch)
        hi = res.reading("dsdHighest", ch)
        assert hi.bound is None and hi.value == pytest.approx(2.5, abs=0.1)
        assert "lower than the input level predicts" in hi.notes[0]
        assert any("high-level" in n and "quiet" in n for n in hi.notes)     # the profile change is said
        assert "high-level" in " ".join(res.reading("thdnLevel:3", ch).notes)
    # the record carries the figure for GET /state's dac.l1DbSacd ([design 12.7]'s DAC page)
    assert res.record["l1DbSacd"] == pytest.approx(2.5, abs=0.1)
    assert set(res.record["l1DbSacdByChannel"]) == {"L", "R"}


def test_s2_finds_where_thd_n_reaches_minus_40_db(sweep):
    """[design 9.1; AES17 6.2.1 a]: a planted cubic stage whose third harmonic reaches -40 dB between +1 and +2 dB
    SA-CD, before the output falls 0.3 dB short; the level is where a straight line through the two readings crosses -40
    dB, computed here from the stage itself."""
    c3 = 0.0061                                                       # for this file's full scale (FULL_SCALE_V)
    dac = _dac()
    dac.final_stages.append(_cubic_stage(c3=c3))
    pl = Player(dac)
    parts = {f"dsd:lvl:{int(db)}": pl.part(f"dsd:lvl:{int(db)}", sweep[db]) for db in (0.0, 1.0, 2.0)}
    res = MEAS.run("dsd.s2_highest", _inp(parts))
    a0 = FULL_SCALE_V * 10 ** (LEVEL_DB / 20.0) * math.sqrt(2.0)     # the peak at 0 dB SA-CD

    def thd(db):                                                      # h3 over the fundamental, both through the stage
        a = a0 * 10 ** (db / 20.0)
        return 20 * math.log10((c3 * a ** 3 / 4) / (a - 0.75 * c3 * a ** 3))
    t1, t2 = thd(1.0), thd(2.0)
    assert t1 < -40.0 < t2
    want = 1.0 + (-40.0 - t1) / (t2 - t1)
    for ch in ("L", "R"):
        hi = res.reading("dsdHighest", ch)
        assert hi.value == pytest.approx(want, abs=0.1) and "THD+N reaches" in hi.notes[0], (ch, hi.value, want)
        assert res.reading("thdnLevel:2", ch).value == pytest.approx(t2, abs=0.3)


# ---- S5 and S12 at a capture rate that does not reach 40 kHz ----------------------------------------------------------

def test_s5_at_48_khz_capture_gives_dashes_beyond_its_reach(streams):
    """[design 0, rule 2]: a band wholly beyond the capture's reach (40 to 100 kHz at 48 kHz) is a dash saying so, never
    a failure; 20 to 50 kHz is read to the reach."""
    pl = Player(_dac(), fs=48000)
    parts = {n: pl.part(n, streams[n]) for n in ("dsd:t0", "dsd:zero")}
    res = MEAS.run("dsd.s5_ultrasonic", _inp(parts))
    _readable(res)
    for ch in ("L", "R"):
        r = res.reading("ultra40to100k", ch)
        assert r.is_dash and "beyond the capture's reach" in r.reason
        assert res.reading("ultra40to100kSent", ch).is_dash
        low = res.reading("ultra20to50k", ch)
        assert not low.is_dash and any("capture's reach" in n for n in low.notes)
    assert res.reading("ultra40to100k:tone", "L").is_dash               # with a tone, likewise
    s12 = MEAS.run("dsd.s12_lowpass", _inp(parts))
    _readable(s12)


# ---- S7: the response to the band-edge, with its departure ------------------------------------------------------------

def test_s7_reads_20_khz_against_1_khz_and_says_where_the_tones_stop(native):
    pl = Player(_dac())
    parts = {f"dsd:f:{f}": pl.part(f"dsd:f:{f}", _dsd("sine", -20.0, float(f))) for f in (1000, 20000)}
    res = MEAS.run("dsd.s7_response", _inp(parts))
    _readable(res)
    f = np.array([20000.0])
    # the simulated DSD path: its fifth-order low-pass at 50 kHz and the sharp filter at the carrier rate
    truth = float((-10 * np.log10(1 + (f / 50000.0) ** 10) + 20 * np.log10(np.abs(filter_response("sharp", f, CARRIER)))
                   - 20 * np.log10(np.abs(filter_response("sharp", np.array([1000.0]), CARRIER))))[0])
    for ch in ("L", "R"):
        r = res.reading("response:20000", ch)
        assert r.value == pytest.approx(truth, abs=0.1)
        assert res.reading("response:1000", ch).value == pytest.approx(0.0, abs=1e-6)
        assert any("short of the capture's reach" in d and "S6" in d for d in r.departures), r.departures
        # [AES17 6.2.3]'s sweep starts at 20 Hz: two points are short of it, and that is said
        assert any("20 Hz" in d for d in r.departures)
    assert "S6" in res.summary


# ---- S8: the tone pairs against a planted second- and third-order non-linearity ---------------------------------------

def test_s8_reads_a_planted_nonlinearity_as_the_stage_predicts(native):
    """[AES17 6.3.5]'s bands (2, 16 and 22 kHz against 18 kHz) and [AES17 6.3.6]'s (7952 and 8034 Hz against 7993 Hz),
    read on the output of a planted v + c2 v^2 - c3 v^3: the products' amplitudes follow from the tones' own (c2 A B at
    f2 - f1 and f2 + f1; 3/4 c3 A^2 B at 2 f1 - f2; 3/4 c3 A B^2 at 2 f2 - f1)."""
    c2, c3 = 2e-3, 2e-3
    dac = _dac()
    dac.final_stages.append(_cubic_stage(c2=c2, c3=c3))
    pl = Player(dac)
    # the 41 + 7993 Hz pair repeats once a second on the 44.1 kHz grid: its stream holds a whole period and the wait
    parts = {f"dsd:pair:{n}": pl.part(f"dsd:pair:{n}", _dsd("pair", -1.0, None, name=n, seconds=s))
             for n, s in (("hf", RENDER_S), ("mod", 1.15))}
    res = MEAS.run("dsd.s8_pairs", _inp(parts))
    _readable(res)
    for ch in ("L", "R"):
        hf = sorted(parts["dsd:pair:hf"].split.lines[ch], key=lambda x: x.line.freq)
        hf = [x for x in hf if x.line.role == "tone" and x.line.channel == ch]
        a, b = hf[0].amp_v, hf[-1].amp_v                         # 18 and 20 kHz at the output
        p = (c2 * a * b) ** 2 + (0.75 * c3 * a * a * b) ** 2 + (0.75 * c3 * a * b * b) ** 2
        want = 10 * math.log10(p / a ** 2)
        r = res.reading("diffFreq", ch)
        assert r.value == pytest.approx(want, abs=0.2), (ch, r.value, want)
        assert r.named == "by the method of AES17 6.3.5, with 0 dB SA-CD as reference"
        md = [x for x in parts["dsd:pair:mod"].split.lines[ch] if x.line.role == "tone" and x.line.channel == ch]
        md.sort(key=lambda x: x.line.freq)
        lo, hi = md[0].amp_v, md[-1].amp_v                       # 41 and 7993 Hz
        want_m = 10 * math.log10(2 * (c2 * lo * hi) ** 2 / hi ** 2)
        assert res.reading("modDist", ch).value == pytest.approx(want_m, abs=0.2), (ch, want_m)
        assert res.reading("diffFreqSent", ch).value < want - 40.0      # the stream itself is far cleaner


# ---- S13: what stays between the profiles is the DAC's own ------------------------------------------------------------

def test_s13_a_planted_dac_harmonic_stays_and_a_profile_dependent_one_changes(streams):
    """A third harmonic made by the DAC's own stage reads alike from both profiles' streams ("it stays: the DAC's
    own"); a second harmonic standing in for the DAC's handling of a stream's own content (larger with one profile's
    stream than the other's, planted per part) "changes with the profile"."""
    state = {"c2": 0.0}
    dac = _dac()
    dac.final_stages.append(_cubic_stage(c3=1e-4))
    dac.final_stages.append(lambda d, v, span, state=state: v + state["c2"] * v ** 2)
    pl = Player(dac)
    state["c2"] = 1e-4
    parts = {"dsd:t0": pl.part("dsd:t0", streams["dsd:t0"])}
    state["c2"] = 1e-3
    parts["dsd:profile2:t0"] = pl.part("dsd:profile2:t0", streams["dsd:t0:hl"])
    res = MEAS.run("dsd.s13_whose", _inp(parts))
    _readable(res)
    for ch in ("L", "R"):
        h3 = res.reading("whose:h3", ch)
        assert h3.value < D.S13_SAME_DB and res.record["whose"][ch]["h3"].startswith("it stays: the DAC's own")
        h2 = res.reading("whose:h2", ch)
        assert h2.value == pytest.approx(20.0, abs=1.0)
        assert res.record["whose"][ch]["h2"].startswith("it changes with the profile")


# ---- S10: the table across rates, with the project's earlier runs -----------------------------------------------------

def test_s10_holds_two_rates_and_the_dynamic_range_of_each(clean):
    """[design 10.3] S10: this run's rate read from its own parts (dsd:t60 gives the dynamic range), another rate from
    the project's earlier runs (record dsdRates, merge_rates of what each left, the latest first)."""
    parts = {k: clean[k] for k in ("dsd:t0", "dsd:t20", "dsd:t60", "dsd:zero", "dsd:silence", "pcm:t0")}
    older = {"5644800": {"dynamicRange": {"L": 118.0, "R": 117.5}, "thdn": {"L": -101.0, "R": -100.0}}}
    newer = {"5644800": {"dynamicRange": {"L": 119.0, "R": 118.5}}}
    merged = D.merge_rates([older, newer])
    assert merged["5644800"]["dynamicRange"] == {"L": 119.0, "R": 118.5}
    assert merged["5644800"]["thdn"] == {"L": -101.0, "R": -100.0}
    res = MEAS.run("dsd.s10_rates", _inp(parts, record={"dsdRates": merged}))
    _readable(res)
    assert set(res.record["dsdRatesTable"]) == {str(DSD64), "5644800"}
    for ch in ("L", "R"):
        here = res.reading(f"rates:{DSD64}:dynamicRange", ch)
        assert not here.is_dash and here.value > 100.0 and here.unit == "dB CCIR-RMS"
        there = res.reading("rates:5644800:dynamicRange", ch)
        assert there.value == merged["5644800"]["dynamicRange"][ch] and there.unit == "dB CCIR-RMS"
        assert "Dynamic range" in there.label and "DSD128" in there.label
        assert res.reading("rates:5644800:sacdV", ch).is_dash          # not read at that rate: a dash saying so
    # what this run leaves for a later run's table: its own rate's figures
    figs = D.rate_figures([MEAS.run(f"dsd.{p}", _inp(parts)) for p in ("s1_reference", "s4_dynamic_range")], DSD64)
    assert set(figs[str(DSD64)]) >= {"sacdV", "dynamicRange", "idleNoise"}


# ---- S15, levels after [design 9.2]'s low-pass [SA-CD Part 2 D.1], and the module's bound constants -------------------

def test_s15_gives_a_dash_where_the_silence_pattern_carries_nothing(clean):
    res = MEAS.run("dsd.s15_above_band", _inp({"dsd:silence": clean["dsd:silence"], "dsd:zero": clean["dsd:zero"]}))
    _readable(res)
    for k in ("stream20-50k", "stream50-100k", "halfRateLine", "quarterRateLine"):
        r = res.reading(f"{k}:dsd:silence", "L")
        assert r.is_dash and "eighth" in r.reason, (k, r)
    assert not res.reading("stream20-50k:dsd:zero", "L").is_dash        # the modulator's own noise is a figure


def test_level_readings_apply_the_50_khz_low_pass_rather_than_divide_it_out(clean, monkeypatch):
    """[design 9.2]: a level is read after the low-pass [SA-CD Part 2 D.1]: a loss of 3.01 dB (the filter at its
    corner) lowers it by 3.01 dB."""
    inp = _inp({"dsd:t0": clean["dsd:t0"]})
    flat = D.s1_reference(inp).reading("sacdV", "L").value
    monkeypatch.setattr(D, "_lp_db", lambda f: -3.0103)
    low = D.s1_reference(inp).reading("sacdV", "L").value
    assert 20 * math.log10(low / flat) == pytest.approx(-3.0103, abs=1e-6)


def test_thresholds_are_bound_to_their_one_home():
    from dac import pathcheck as PC
    from dac.dsd import profiles as PR
    from dac.meas import aes17 as A
    assert D.TOP_DB_SACD is PR.FORMAT_HIGHEST_DB
    assert D.PCM_OFFSETS_DB is PC.DSD_PCM_OFFSETS_DB
    assert D.MUTE_SUSPECT_DB is A.MUTE_SUSPECT_DB


def test_path_dop_reads_pcm_full_scale_from_this_runs_pcm_t0_as_s11_does(clean):
    """[design 4.4, 6.2]: the decoded tone's level is held against PCM full scale; a run that played pcm:t0 has it,
    with no earlier L2. path.dop and S11 read the same reference, so they reach the same word."""
    from dac import pathcheck as PC
    inp = _inp({k: clean[k] for k in ("dsd:t20", "pcm:t0")})
    s11 = D.s11_lock(inp).checks[0]
    pc = PC.dop(inp).checks[0]
    assert s11.figures["fullScaleV"] == pytest.approx(FULL_SCALE_V, rel=0.01), s11.figures
    assert pc.figures["fullScaleV"] == pytest.approx(s11.figures["fullScaleV"], rel=0.002), (pc.figures, pc.detail)
    assert pc.word == s11.word == "confirmed", (pc.word, pc.detail, s11.word, s11.detail)


def test_the_dop_check_claims_decoding_level_noise_and_distortion_not_every_payload_bit(streams, monkeypatch):
    """[DoP 1.1 §2; design 6.2]: a DoP word is a marker byte over 16 DSD bits. Inverting every payload bit with the
    markers kept leaves lock, the tone's level, its noise and its THD+N as they were (the output only changes polarity),
    so neither the matching nor the mismatching wording may imply that matching spectra show every payload bit
    arrived."""
    import types

    from dac import pathcheck as PC

    feed_of = dop_feed

    def inverted(sent):
        f = feed_of(sent)
        return types.SimpleNamespace(frames=lambda s, n: np.asarray(f.frames(s, n)) ^ 0xFFFF, length=f.length)

    plain = Player(_dac()).part("dsd:t20", streams["dsd:t20"])
    monkeypatch.setitem(globals(), "dop_feed", inverted)
    flipped = Player(_dac()).part("dsd:t20", streams["dsd:t20"])
    monkeypatch.undo()
    noisy = Player(_dac(noise_v=1e-4)).part("dsd:t20", streams["dsd:t20"])
    n = min(len(plain.grid.left), len(flipped.grid.left))
    assert np.corrcoef(plain.grid.left[:n], flipped.grid.left[:n])[0, 1] < -0.9      # the payload did arrive inverted
    a, b = PC.dop(plain, None, FULL_SCALE_V), PC.dop(flipped, None, FULL_SCALE_V)
    assert a.word == b.word == "confirmed", (a.detail, b.detail)
    for ch in ("L", "R"):
        assert b.figures["channels"][ch]["thdnDb"] == pytest.approx(a.figures["channels"][ch]["thdnDb"], abs=0.2)
    miss = PC.dop(noisy, None, FULL_SCALE_V)
    assert miss.word == "not shown", miss.detail
    for pc in (a, b, miss):
        low = pc.detail.lower()
        assert "every dsd bit" not in low and "bit arrived" not in low and "bit for bit" not in low, pc.detail


def test_a_dop_mismatch_blames_noise_only_where_the_decoded_figures_are_over_the_streams_own(streams):
    """[design 6.2, 4.2]: when the decoded THD+N and noise do not match the stream's own, the words say why from what
    was read. Noise the DAC or the analyzer adds raises the decoded figures, so it is named only where they are over
    the stream's own: not where the stream's own figures are not known, nor where the decoded ones are under them."""
    import dataclasses

    from dac import pathcheck as PC

    part = Player(_dac()).part("dsd:t20", streams["dsd:t20"])
    sent = streams["dsd:t20"]

    def with_own(**own):
        figs = dict(sent.figures or {})
        figs.pop("channels", None)
        figs.update(own)
        return dataclasses.replace(sent, figures=figs)

    unknown = PC.dop(part, with_own(thdnDb=None), FULL_SCALE_V)
    assert unknown.word == "not shown", unknown.detail
    assert "noise is over" not in unknown.detail and "not known" in unknown.detail, unknown.detail
    under = PC.dop(part, with_own(thdnDb=0.0, noiseDbSacd=0.0, toneDbSacd=-20.0), FULL_SCALE_V)
    assert under.word == "not shown", under.detail
    assert "noise is over" not in under.detail and "below the stream's own" in under.detail, under.detail
    noisy = PC.dop(Player(_dac(noise_v=1e-4)).part("dsd:t20", sent), None, FULL_SCALE_V)
    assert noisy.word == "not shown" and "above the stream's own" in noisy.detail, noisy.detail
