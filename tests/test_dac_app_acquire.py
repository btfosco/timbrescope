"""Acquisition for digital runs [design 12.4, 12.3, 12.9, 4.3, 7.1]: app.dacsource, its plans of parts and the
captures it lays out for the analysis.

Everything runs in demo construction: qa403.analyzer.QA403 over a FakeAnalyzer (unpaced), an engine.Ctx, settings
from app.settings.defaults() with a dac group written out here [design 12.2]. The analyzer's outputs play nothing in
any of it: every run checks so.

Where the expected numbers come from: each plan's levels, frequencies and stop rules are the clause's own, cited at
each test (AES17-2020, or the design's section for a measurement beyond it); the times, ranges and drifts are those
planted in the simulated DAC and analyzer, and the test-file header is [design 4.3]'s."""
import json
import math
from pathlib import Path

import numpy as np
import pytest

import dac.native as N
from app import dacsource as DS
from app import engine as E
from app import settings as ST
from dac import signals
from dac.files.manifest import Manifest
from dac.model import Capture, SignalSpec
from dac.run import Plan, analyse_part, record_frames
from dac.sim.presets import DEMO_DACS, demo_sink
from qa403.analyzer import QA403
from qa403.fake import FakeAnalyzer

# The dac settings group [design 12.2] with its defaults, written out here (the tests don't lean on the module's own
# copy)
DAC_71 = {"source": "Analyzer outputs", "device": "", "format": "PCM", "rate": 48000, "bits": 24, "dsdRate": 2822400,
          "transport": "DoP", "dither": "Triangular", "zero": "Both", "profile": "Quiet", "modDither": "As profiled",
          "seed": 1, "level": -1.0, "bandEdge": 20000.0, "capture": 192000, "acquisitionS": 1.4, "checks": "All",
          "fullScaleV": 0.0, "output": "Unbalanced", "control": "No volume control", "shows": "", "shownRate": "",
          "shownFormat": "Not asked", "volume": "", "supply": "", "mainsV": 0.0, "computer": "Not stated",
          "warmupMin": 5.0, "notchQ": 3.0, "gateExcessNs": 100.0, "gateMarginDb": 10.0, "formats": "",
          "view": "Checks"}
FS = 48000                      # the capture rate of these runs: quick, and every part here lies under its cut
SHARP = "sim-sharp-filter"
SLOW = "sim-slow-filter"


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    """Anything that may build the compiled library builds it in a temporary folder."""
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _settings(**dac):
    s = ST.defaults()
    d = dict(DAC_71)
    d.update(s.get("dac") or {})
    d.update(dac)
    s["dac"] = d
    s["noise"]["mains"] = 50
    return s


def _analyzer(fs=FS):
    fake = FakeAnalyzer(realtime=False, seed=5)
    qa = QA403(fake, sample_rate=fs, settle_s=0.02, relock_s=0.0)
    qa.connect()
    return fake, qa


def _ctx(qa, s, tmp_path, **kw):
    ctx = E.Ctx(qa=qa, settings=s, **kw)
    ctx.dac_state_dir = tmp_path / "state"
    return ctx


def _silent_outputs(fake):
    """The analyzer's outputs played nothing: no buffer with a signal while a source was set, and the last one sent
    all zeros."""
    assert fake.voiced_with_source == 0
    assert fake._last_out is None or fake._last_out.count(0) == len(fake._last_out)


def _capture_of(raw, row, tag=""):
    """A part's capture rebuilt from the Raw alone, as the analysis will rebuild it."""
    key = row["name"] + (f"@{tag}" if tag else "")
    meta = json.loads(json.dumps(row[f"{tag}Meta" if tag else "meta"]))
    spec = SignalSpec.from_json(row["spec"])
    return Capture(fs=raw.fs, left=np.asarray(raw.arrays[key + ":L"], float), right=np.asarray(raw.arrays[key + ":R"], float),
                   input_range=row[f"{tag}Range" if tag else "range"], overloaded=row["overloaded"], spec=spec,
                   digest=row["digest"], meta=meta)


# ---- plans: the parts each measurement plays [design 12.4, 10] ------------------------------------------------------------

REPEATED = ("sine", "pair", "known-distortion", "offset-tone")   # kinds made once each in the next test (time)


def test_plans_follow_76_and_every_signal_can_be_made():
    s = _settings(rate=48000, bits=24, acquisitionS=0.5)
    s["tvf"].update(pts="Custom", list="100, 1k, 10k")
    s["xtalk"].update(pts="Custom", list="1k")   # the xtalk group's own points (step_points)
    s["xtalk"]["pts"] = "Custom"
    s.setdefault("oob", {})["what"] = "All"
    s.setdefault("lowlevel", {})["what"] = "All"
    s.setdefault("nmod", {})["what"] = "Both"
    s["trend"].update(duration=1.0, every=0)
    names = {}
    for meas in DS.DAC_ONLY + DS.DAC_CAPABLE:
        ps = DS.plans(meas, s)
        assert ps, meas
        assert len({p.name for p in ps}) == len(ps), meas
        names[meas] = [p.name for p in ps]
        made = set()
        for p in ps:
            # [design 10.2 X3]: the thd run's t60 reads two of the quasi-peak meter's settling times at least (2 s),
            # whatever acquisitionS (the quasi-peak meter is [BS.468-4]'s; the 2 s is the program's choice)
            short = 2.0 if (meas, p.name) == ("thd", "t60") else 0.5
            if p.spec.kind in REPEATED and (p.spec.kind, p.spec.channels) in made:
                assert p.seconds == short    # these differ only in level, frequency or phase: one of each made
                continue
            made.add((p.spec.kind, p.spec.channels))
            sig = signals.make(p.spec)               # every part's description is one the library makes
            assert sig.digest, (meas, p.name)
            if meas == "impulse":                    # (its file whole, between its lead and its tail)
                assert p.seconds > sig.layout.end_mark[1] / p.spec.rate - sig.layout.start_mark[0] / p.spec.rate
                continue
            if p.spec.p("record_s") is None:
                assert p.seconds == short, (meas, p.name)
            else:
                # averaged in step over the reading [design 8.3]; lengthened where 0.5 s holds no mains-clear period
                # [design 5.1]
                assert p.spec.p("record_s") == p.seconds >= 0.5, (meas, p.name)
    assert names["dac"][:4] == ["left", "right", "ratecheck", "t20"]
    assert [n for n in names["dac"] if n.startswith("ladder:")] == ["ladder:-20", "ladder:-10", "ladder:-6",
                                                                     "ladder:-3", "ladder:-1", "ladder:0"]
    assert {"zero", "zero:codes", "sublsb", "n1", "n", "lowbits:offset", "lowbits:plain"} <= set(names["dac"])
    assert [n for n in names["dac"] if n.startswith("toggle:")] == [f"toggle:{k}" for k in range(12, 25)]
    # with dac.checks "All", K4's known-distortion parts, the harmonic's phase stepped through a turn [design 10.4 K4]
    assert set(names["thd"]) == {"t1", "t0", "t20", "t60", "t90", "pol:two-tone", "pol:burst", "known:0", "known:90",
                                 "known:180", "known:270"}
    assert set(names["noise"]) == {"zero", "zero:codes", "t60"}
    # [AES17 6.2.3, 6.3.2]: from 20 Hz to the band-edge with 997 Hz among them, the person's own points kept
    # [design errata E5]; the -1 dB sweep first, then repeated at -20 dB [AES17 6.3.2]
    pts = ["20", "100", "997", "1000", "10000", "20000"]
    assert names["tvf"] == [f"f:{f}:-1" for f in pts] + [f"f:{f}:-20" for f in pts]
    # [AES17 6.5.2]: 20 Hz to the band-edge at -20 dB re L1, and X3's crosstalk at full level (xt:<hz>:<ch>:0) alike
    # [design 10.2 X3]
    xt = ["20", "1000", "20000"]
    assert names["xtalk"] == [f"xt:{f}:{c}" for f in xt for c in "LR"] + [f"xt:{f}:{c}:0" for f in xt for c in "LR"]
    # [AES17 6.3.7]: the idle channel noise first (digital zero, dither alone [AES17 3.14])
    assert names["tvl"][0] == "zero"
    assert names["tvl"][1:10] == [f"lvl:{-10 * k}" if k else "lvl:0" for k in range(9)]
    assert names["tvl"][10] == "lin:-5" and names["tvl"][-1] == "lin:-125"
    # AES17's two pairs [AES17 6.3.5, 6.3.6], then [design 10.2 X16]'s other three, then the multitone [AES17 6.8.3]
    # (0.50.0: Three-tone's three equal tones, played last)
    assert names["imd"] == ["pair:hf", "pair:mod", "pair:60-7k", "pair:19-20k", "pair:700-1700", "multitone", "threetone"]
    # [AES17 6.4.5]: digital zero first, then 41 Hz from -40 dB re L1 in 10 dB steps to the 24-bit floor
    assert names["nmod"] == ["sigmod", "zero"] + [f"lowmod:{-k}" for k in range(40, 131, 10)]
    # [design 10.2 X15]: the high tone again 20 dB lower, and digital zero (nothing that stays there is jitter)
    assert names["jtest"] == ["jtest", "jtest:control", "hi:20000", "hi:20000:-20", "mid:10000", "zero"]
    assert names["trend"][:2] == ["stab:0", "stab:1"]
    assert {"zero", "t20", "wide", "impulse", "square", "peaks:4", "peaks:ref", "noise:periodic"} <= set(names["oob"])
    # [design 10.2 X12]: each against its own tone
    assert {"peaks:6", "peaks:8", "peaks:ref:6", "peaks:ref:8"} <= set(names["oob"])
    assert any(n.startswith("image:") for n in names["oob"]) and any(n.startswith("sweep20:") for n in names["oob"])
    assert {"lowtone", "staircase", "slow", "slow:under", "trunc", "floor"} <= set(names["lowlevel"])
    assert [n for n in names["lowlevel"] if n.startswith("offset:")] == ["offset:4194304", "offset:2097152",
                                                                       "offset:1048576"]

    by = {p.name: p for p in DS.plans("dac", s)}
    # [design Appendix B]'s truncation rows ([design T24]): n1 is the N-bit tone dithered for N + 1 bits, n the same
    # at N bits
    assert by["n1"].spec.bits == 17 and by["n1"].spec.p("n_bits") == 16 and by["n1"].spec.kind == "lowlevel-dithered"
    assert by["n"].spec.bits == 16 and by["n"].spec.p("n_bits") is None
    assert by["left"].spec.channels == "L" and by["right"].spec.channels == "R"
    assert by["zero"].spec.zero == "dither" and by["zero"].spec.dither == "tpdf" and by["zero"].pilots
    assert by["zero:codes"].spec.zero == "codes"
    thd = {p.name: p for p in DS.plans("thd", s)}
    # [design 7.2] item 2: a second reading one range up at every level harmonics are reported from (t1 first,
    # [design 12.3])
    assert list(thd)[0] == "t1"
    assert {n for n, p in thd.items() if p.ranges == "two"} == {"t1", "t0", "t20", "t60", "t90"}
    tvl = DS.plans("tvl", s)
    assert all(p.ranges == "two" for p in tvl if p.name.startswith("lvl:"))
    # levels re L1 [design 9.1]: 0 dBFS when L1 is not known, else relative to it
    assert thd["t20"].spec.level == -20.0 and thd["t1"].spec.level == -1.0
    low = {p.name: p for p in DS.plans("thd", s, l1_dbfs=-3.0)}
    assert low["t20"].spec.level == pytest.approx(-23.0) and low["t0"].spec.level == pytest.approx(-3.0)
    # parts that average a period in step carry the reading's length
    imd = {p.name: p for p in DS.plans("imd", s)}
    assert imd["multitone"].spec.p("record_s") == imd["multitone"].seconds
    oob = {p.name: p for p in DS.plans("oob", s)}
    assert oob["impulse"].seconds == 1.0              # 0.5 s holds no mains-clear interval near 50 ms: doubled
    # digital zero as dac.zero asks [design Decision 17]
    assert [p.name for p in DS.plans("noise", _settings(zero="Dither alone (AES17)"))] == ["zero", "t60"]
    assert [p.name for p in DS.plans("noise", _settings(zero="All-zero codes"))] == ["zero:codes", "t60"]
    # the quick checks of the dac measurement leave the word-length parts out
    quick = [p.name for p in DS.plans("dac", _settings(checks="Rate, level and continuity"))]
    assert not any(n.startswith(("toggle:", "sublsb", "n1", "lowbits")) for n in quick)
    # at 16 bits: no sub-LSB tone (defined at 24 bits), the truncation pair one bit down [design T24]
    p16 = {p.name: p for p in DS.plans("dac", _settings(bits=16))}
    assert "sublsb" not in p16 and p16["n1"].spec.bits == 16 and p16["n1"].spec.p("n_bits") == 15
    # undithered, a tone at an exact sub-multiple of the rate is moved [design 5.1] by less than AES17's 0.05 %
    # [AES17 5.1.4]
    off = {p.name: p for p in DS.plans("tvf", dict(s, dac=dict(s["dac"], dither="Off")))}
    f = off["f:1000:-20"].spec.freq
    assert f != 1000.0 and abs(f / 1000.0 - 1) < 5e-4
    signals.make(off["f:1000:-20"].spec)
    # DSD: dsd: parts at the DSD rate with the profile chosen [design 10.3, 5.5]
    dsd = DS.plans("thd", _settings(format="DSD", profile="High level", dsdRate=5644800))
    assert [p.name for p in dsd] == ["dsd:t0", "dsd:t20", "dsd:t60", "dsd:pol"]
    assert all(p.spec.fmt == "dsd" and p.spec.rate == 5644800 and p.spec.profile == "high-level" for p in dsd)
    assert DS.format_words(DS.dac_settings(_settings(format="DSD"))) == "DSD64 (2.8224 MHz) over DoP"
    assert DS.format_words(DS.dac_settings(_settings(rate=44100, bits=16))) == "PCM 44.1 kHz 16-bit"


# ---- the direct route in demo ---------------------------------------------------------------------------------------------

def test_trend_readings_carry_their_time_from_the_streams_frames(tmp_path):
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device=SHARP, acquisitionS=0.3)
    s["trend"].update(duration=1.2, every=0.6)
    raw = DS.acquire(_ctx(qa, s, tmp_path), "trend")
    rows = [r for r in raw.meta["parts"] if r["name"].startswith("stab:")]
    assert len(rows) == 3                               # at 0, 0.6 and 1.2 s: the readings span the 1.2 s asked
    at = [r["meta"]["atS"] for r in rows]
    # [AES17 6.2.5]: the first at 0, each next 0.6 s or more later on the stream's own count, never the machine's
    # clock
    assert at[0] == 0.0 and at[1] >= 0.6 - 1e-6 and at[2] >= 1.2 - 1e-6
    played = [r["meta"]["playedFrom"] for r in rows]           # each capture's first frame on the stream's count
    assert at[1] == pytest.approx((played[1] - played[0]) / 48000.0)
    assert raw.meta["trend"] == {"readings": 3, "stepS": 0.6, "durationAskedS": 1.2,
                                 "durationCoveredS": pytest.approx(1.2)}
    _silent_outputs(fake)


def test_every_part_carries_its_time_and_x18_reads_a_planted_drift(tmp_path, monkeypatch):
    """[design 10.2 X18] (the clock's drift over the run [design 8.4]) needs every part's time, not only the stab
    parts': without them it is a dash, "the parts carry no times", in every DAC check. Each part's time from the
    run's first, on the sink's own clock (in demo the simulated analyzer's time base, as the DACs'), not the stream's
    count of frames, which starts again with each signal and stops at the end of one played once (it would count
    19 s of a check that played for 59 s). A DAC drifting by a planted 0.05 ppm a second with no wander: X18 reads it
    within 2 %."""
    from app import dacanalyse as DA
    from dac.model import Result
    made = DS.sink_from_settings

    def drifting(*a, **kw):
        sink = made(*a, **kw)
        for _, dac in sink._devices:
            dac.drift_ppm_per_s, dac.wander_ppm = 0.05, 0.0
        return sink
    monkeypatch.setattr(DS, "sink_from_settings", drifting)
    plans = DS.plans
    keep = ("left", "ratecheck", "t20", "ladder:-6", "ladder:0", "zero")      # own fits and pilots' fits alike

    def few(meas, s, **kw):
        return [p for p in plans(meas, s, **kw) if p.name in keep]
    monkeypatch.setattr(DS, "plans", few)
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device=SHARP, acquisitionS=0.3, checks="Rate, level and continuity",
                  zero="Dither alone (AES17)")
    raw = DS.acquire(_ctx(qa, s, tmp_path), "dac")
    at = [r["meta"].get("atS") for r in raw.meta["parts"]]
    assert [r["name"] for r in raw.meta["parts"]] == list(keep)
    assert at[0] == 0.0 and all(b > a for a, b in zip(at, at[1:])), at
    res = DA.analyse(raw, s)
    x18 = Result.from_json(next(x for x in res["dac"]["results"] if x["procedure"] == "lowlevel.x18_clock"))
    drift = x18.reading("clockDriftOverTime")
    assert drift.value == pytest.approx(0.05, rel=0.02), (drift.value, drift.reason)
    _silent_outputs(fake)


def test_on_the_test_file_route_x18_reads_a_planted_drift_on_the_analyzers_time_base(tmp_path, monkeypatch):
    """On the test-file route in demo the parts must not be timed by the computer's clock, which counts compute
    time, while the simulated DAC drifts on the simulated analyzer's time base (timed so, a planted 0.05 ppm/s read
    0.935). With the simulated analyzer, the parts are timed on its source time (the demo's DAC plays the files on
    it), each at its first record's first frame as on the direct route, and the meta says which clock:
    [design 10.2 X18] reads the drift within 2 %, as the direct route does."""
    from app import dacanalyse as DA
    from dac.model import Result
    plans = DS.plans
    keep = ("left", "ratecheck", "t20", "ladder:-6", "ladder:0", "zero")
    monkeypatch.setattr(DS, "plans", lambda meas, s, **kw: [p for p in plans(meas, s, **kw) if p.name in keep])
    fake, qa = _analyzer()
    s = _settings(source="Test files", device=SHARP, acquisitionS=0.3, checks="Rate, level and continuity",
                  zero="Dither alone (AES17)")
    dac = next(make for dev, make in DEMO_DACS if dev.id == SHARP)()
    dac.drift_ppm_per_s, dac.wander_ppm = 0.05, 0.0
    folder = tmp_path / "files"
    player = DS.demo_player(folder, dac, qa=qa)
    ctx = _ctx(qa, s, tmp_path, pause=lambda words, details: player(details["number"]))
    ctx.dac_files_dir = folder
    raw = DS.acquire(ctx, "dac")
    rows = raw.meta["parts"]
    assert [r["name"] for r in rows] == list(keep)
    at = [r["meta"]["atS"] for r in rows]
    assert at[0] == 0.0 and all(b > a for a, b in zip(at, at[1:])), at
    assert all(r["meta"]["atSWords"] == DS.STAB_FILE_DEMO_TIME_WORDS for r in rows)
    res = DA.analyse(raw, s)
    x18 = Result.from_json(next(x for x in res["dac"]["results"] if x["procedure"] == "lowlevel.x18_clock"))
    drift = x18.reading("clockDriftOverTime")
    assert drift.value == pytest.approx(0.05, rel=0.02), (drift.value, drift.reason)
    assert fake.voiced_with_source == 0


def test_stab_parts_beside_other_parts_are_timed_from_the_runs_origin(tmp_path, monkeypatch):
    """On the direct route every part is timed from one origin: timing the stab parts from the first stab part's
    frames and the rest from the run's first part would give two origins [design 10.2 X18] would fit across without
    a sign. A plan with a part before the stab parts: the first stab part's time is after that part's, on the run's
    clock, and the stab readings keep their spacing by the stream's frames [AES17 6.2.5]."""
    plans = DS.plans

    def mixed(meas, s, **kw):
        ps = plans(meas, s, **kw)
        return ([p for p in plans("dac", s, **kw) if p.name == "left"] + ps) if meas == "trend" else ps
    monkeypatch.setattr(DS, "plans", mixed)
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device=SHARP, acquisitionS=0.3)
    s["trend"].update(duration=0.6, every=0.6)
    raw = DS.acquire(_ctx(qa, s, tmp_path), "trend")
    rows = raw.meta["parts"]
    assert rows[0]["name"] == "left" and [r["name"][:5] for r in rows[1:]] == ["stab:", "stab:"]
    at = [r["meta"]["atS"] for r in rows]
    assert at[0] == 0.0 and at[1] > 0.3, at                       # after the whole of left's reading
    played = [r["meta"]["playedFrom"] for r in rows[1:]]       # each capture's first frame on the stream's count
    assert at[2] - at[1] == pytest.approx((played[1] - played[0]) / 48000.0)
    _silent_outputs(fake)


# ---- refusals -------------------------------------------------------------------------------------------------------------

def test_a_dac_only_measurement_with_the_analyzer_outputs_is_refused(tmp_path):
    fake, qa = _analyzer()
    with pytest.raises(E.MeasureError) as e:
        DS.acquire(_ctx(qa, _settings(source="Analyzer outputs"), tmp_path), "nmod")
    assert isinstance(e.value, DS.Refusal) and e.value.code == "dac_source_needed"
    assert str(e.value) == DS.SOURCE_NEEDED_WORDS.format(title=ST.TITLES.get("nmod", "nmod"))
    assert "Audio device or File playback" in str(e.value)


def test_dsd_to_a_dac_without_dop_is_refused(tmp_path):
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device=SHARP, format="DSD")
    with pytest.raises(DS.Refusal) as e:
        DS.acquire(_ctx(qa, s, tmp_path), "thd")
    assert e.value.code == "dac_format_not_offered" and "Sharp-filter DAC" in e.value.words
    assert "DoP" in e.value.words
    assert fake.source is None                          # nothing was opened, nothing attached
    _silent_outputs(fake)


def test_audio_device_on_a_real_analyzer_is_not_built(tmp_path):
    class Stub:                                       # an analyzer whose transport is not the simulated one
        transport = object()
        sample_rate = FS
        input_range = 42
    s = _settings(source="Audio device")
    with pytest.raises(DS.Refusal) as e:
        DS.acquire(_ctx(Stub(), s, tmp_path), "thd")
    assert e.value.code == "dac_not_built" and str(e.value) == DS.NOT_BUILT_WORDS
    assert "bench trial" in str(e.value) and "File playback works now" in str(e.value)
    with pytest.raises(Exception) as e2:
        DS.sink_from_settings(s, Stub(), tmp_path)
    assert getattr(e2.value, "code", None) == "not_built"


def test_a_cancel_stops_playback_and_a_lent_stream_stays_open(tmp_path):
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device=SHARP, acquisitionS=0.3, zero="Dither alone (AES17)")
    sink = demo_sink(tmp_path / "lent", qa, guard=False)
    from dac.sink.base import OpenRequest
    stream = sink.open(OpenRequest(SHARP, 48000, 24))
    asked = []

    def stop():
        asked.append(1)
        return len(asked) > 3                       # after the first part has begun
    ctx = _ctx(qa, s, tmp_path, should_stop=stop)
    ctx.sink = stream
    try:
        with pytest.raises(E.Cancelled):
            DS.acquire(ctx, "noise")
        st = stream.status()
        assert st.playing is False and st.frames_played > 0    # it played, and the stop stopped it
        assert not stream.closed and fake.source is not None  # the controller's stream: left open for it
    finally:
        stream.close()
    assert fake.source is None
    _silent_outputs(fake)


def test_sink_for_opens_the_named_demo_device(tmp_path):
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device="sim-dsd", format="PCM", rate=96000)
    sink, stream = DS.sink_for(_ctx(qa, s, tmp_path))
    try:
        assert stream.device.id == "sim-dsd" and fake.source is sink.dac("sim-dsd")
        assert stream.readback().rate == 96000
    finally:
        stream.close()
    assert fake.source is None
    assert [d.id for d, _ in DEMO_DACS] == ["sim-sharp-filter", "sim-slow-filter", "sim-dsd", "sim-dsd512"]


# ---- the test-file route [design 4.3] -------------------------------------------------------------------------------------

def test_test_files_are_played_heard_and_cut(tmp_path):
    fake, qa = _analyzer()
    s = _settings(source="Test files", acquisitionS=0.3, zero="Dither alone (AES17)")
    dac = next(make for dev, make in DEMO_DACS if dev.id == SHARP)()
    folder = tmp_path / "files"
    player = DS.demo_player(folder, dac, qa=qa)
    asked = []

    def pause(words, details):
        asked.append((words, details))
        # the person first plays the wrong file, then the right one when asked again
        number = details["number"]
        player(number + 1 if len(asked) == 1 else number)
    ctx = _ctx(qa, s, tmp_path, pause=pause)
    ctx.dac_files_dir = folder
    raw = DS.acquire(ctx, "noise")
    man = Manifest.read(folder)
    assert [e.name for e in man.files] == ["zero", "t60"] and man.order() == [1, 2]
    # the track and the test, never the file (kept in the prompt's file, for the playback and the log)
    assert asked[0][0] == "Play track 1, Silence (idle noise), on the player now"
    # what went wrong, in plain words with the track heard beside the one asked for, said before the play again
    assert asked[1][0].startswith("Track 2 was heard where track 1, Silence (idle noise), was asked for")
    assert asked[1][1]["caution"] == ["Track 2 was heard where track 1, Silence (idle noise), was asked for."]
    assert asked[1][1]["steps"] == ["Stop the player.", "Play track 1, Silence (idle noise), from its start."]
    assert all("file" not in a[0].lower() and "zero" not in a[0] for a in asked)
    assert [a[1]["number"] for a in asked] == [1, 1, 2]
    assert all(Path(a[1]["file"]).is_file() for a in asked)   # the person is told which file, where
    m = raw.meta
    assert m["route"] == "Test files" and m["readback"] is None and "rate and word length only" in m["readbackWords"]
    assert m["device"]["id"] == "test-files" and set(m["header"]["reads"]) == {"zero", "t60"}
    lead = DS.READ_LEAD_S * 48000   # (the person plays: no wait to settle, as before)
    for row in m["parts"]:
        hr = row["meta"]["header"]
        e = man.by_name(row["name"])
        # the header was heard and named the file, and the part was cut from the span after it
        assert hr["number"] == e.number and row["meta"]["namedBy"] == "header"
        sent = signals.make(SignalSpec.from_json(row["spec"]))
        assert len(raw.arrays[row["name"] + ":L"]) == record_frames(0.3, sent, FS)
        # where the cut starts in the file: READ_LEAD_S into the signal, to within a frame (the fit from the pilot)
        assert row["meta"]["playedFrom"] == pytest.approx(lead, abs=1.0)
        # the span's range was chosen from the pilot and the signal's peak as sent, under the highest
        assert row["range"] < 42 and row["meta"]["ranges"][-1] == row["range"]
    # zero has no tone: its clock is the header's pilot; t60 is timed by its own tone
    zero = next(r for r in m["parts"] if r["name"] == "zero")
    assert zero["meta"]["pilotFit"]["source"].startswith("pilots")
    zp = analyse_part("zero", signals.make(SignalSpec.from_json(zero["spec"])), _capture_of(raw, zero))
    assert zp.capture.meta["analysis"]["fit"] == "pilots" and zp.grid is not None
    assert zp.grid.fit.ppm == pytest.approx(12.3, abs=0.5)
    t60 = next(r for r in m["parts"] if r["name"] == "t60")
    assert "pilotFit" not in t60["meta"]
    tp = analyse_part("t60", signals.make(SignalSpec.from_json(t60["spec"])), _capture_of(raw, t60))
    assert tp.capture.meta["analysis"]["fit"] == "own" and tp.grid.fit.ppm == pytest.approx(12.3, abs=0.05)
    tone = [lf for lf in tp.split.lines["L"] if lf.line.role == "tone"][0]
    # -60 dBFS on a DAC of 2 V at full scale: 20 log10(2) - 60 dBV
    assert 20 * math.log10(tone.amp_v / math.sqrt(2)) == pytest.approx(20 * math.log10(2.0) - 60.0, abs=0.1)
    _silent_outputs(fake)


def test_the_file_route_needs_someone_to_play_the_files(tmp_path):
    fake, qa = _analyzer()
    ctx = _ctx(qa, _settings(source="Test files", acquisitionS=0.3), tmp_path)
    ctx.dac_files_dir = tmp_path / "files"
    with pytest.raises(DS.Refusal) as e:
        DS.acquire(ctx, "noise")
    assert e.value.code == "dac_no_person"


def test_a_file_never_heard_is_refused_with_words(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    monkeypatch.setattr(DS, "LISTEN_MOST_S", 0.3)
    ctx = _ctx(qa, _settings(source="Test files", acquisitionS=0.3, zero="Dither alone (AES17)"), tmp_path,
               pause=lambda w, d: None)              # nobody plays anything
    ctx.dac_files_dir = tmp_path / "files"
    with pytest.raises(DS.Refusal) as e:
        DS.acquire(ctx, "noise")
    assert e.value.code == "dac_file_not_heard" and e.value.words.startswith("File 1, zero, was not heard")
    _silent_outputs(fake)


def test_a_file_part_on_two_ranges_takes_one_range_up_and_again_from_the_same_play(tmp_path, monkeypatch):
    fake, qa = _analyzer()
    s = _settings(source="Test files", acquisitionS=0.3)
    only = [p for p in DS.plans("thd", s) if p.name == "t1"]
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: only)
    dac = next(make for dev, make in DEMO_DACS if dev.id == SHARP)()
    folder = tmp_path / "files"
    player = DS.demo_player(folder, dac, qa=qa)
    ctx = _ctx(qa, s, tmp_path, pause=lambda w, d: player(d["number"]))
    ctx.dac_files_dir = folder
    raw = DS.acquire(ctx, "thd")
    row = raw.meta["parts"][0]
    assert row["name"] == "t1" and row["up"] and row["again"]
    assert row["upRange"] > row["range"] == row["againRange"]
    # the further records are placed by estimate, said so; each is timed by its own tone
    assert row["upMeta"]["playedFromWords"] == DS.ESTIMATED_WORDS
    sent = signals.make(SignalSpec.from_json(row["spec"]))
    for tag in ("up", "again"):
        p = analyse_part("t1", sent, _capture_of(raw, row, tag))
        assert p.capture.meta["analysis"]["fit"] == "own" and p.grid.fit.ppm == pytest.approx(12.3, abs=0.05)
    _silent_outputs(fake)


def _lowest(peak_v):
    from dac import capture as CP
    return CP.lowest_range(CP.peak_dbv(peak_v))


def test_late_plays_over_the_file_befores_tone_give_whole_readings_on_the_right_range(tmp_path, monkeypatch):
    """[design 4.3, 7.4]: each play starts a while after the ask, the file before still playing its 997 Hz tone
    meanwhile (the person is slow; the player replaces the old play only when the new one starts). File 1 starts
    0.65 s after the ask, part way through a probe; file 2 1.5 s after, over file 1's 0 dBFS tone; file 3 1.0 s
    after, over file 2's -60 dBFS one. Every reading is whole, cut from its own header's span, on the lowest range
    holding it, each file heard at the first ask."""
    fake, qa = _analyzer()
    s = _settings(source="Test files", acquisitionS=0.3)
    by = {p.name: p for p in DS.plans("thd", s)}
    only = [Plan(n, by[n].spec, seconds=0.3, ranges="one") for n in ("t0", "t60", "t20")]
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: only)
    dac = next(make for dev, make in DEMO_DACS if dev.id == SHARP)()
    folder = tmp_path / "files"
    player = DS.demo_player(folder, dac, qa=qa)
    delays = {1: 0.65, 2: 1.5, 3: 1.0}
    asked = []

    def pause(words, details):
        asked.append(details["number"])
        monkeypatch.setattr(DS, "DEMO_PLAY_DELAY_S", delays[details["number"]])
        player(details["number"])
    ctx = _ctx(qa, s, tmp_path, pause=pause)
    ctx.dac_files_dir = folder
    raw = DS.acquire(ctx, "thd")
    assert asked == [1, 2, 3]
    lead = DS.READ_LEAD_S * 48000   # (the person plays: no wait to settle, as before)
    for row, number in zip(raw.meta["parts"], (1, 2, 3)):
        sent = signals.make(SignalSpec.from_json(row["spec"]))
        cap = raw.arrays[row["name"] + ":L"]
        assert len(cap) == record_frames(0.3, sent, FS), row["name"]          # never cut short
        m = row["meta"]
        # named by its own header, the reading cut from that header's span (not placed by estimate)
        assert m["header"]["number"] == number and m["namedBy"] == "header", row["name"]
        assert "notes" not in m and "playedFromWords" not in m, row["name"]
        assert m["playedFrom"] == pytest.approx(lead, abs=1.0), row["name"]
        # [design 7.2] item 1: no overload, no retake, on the lowest range that holds what was recorded
        assert not row["overloaded"] and row["range"] == _lowest(np.max(np.abs(cap))), row["name"]
        tp = analyse_part(row["name"], sent, _capture_of(raw, row))
        assert tp.capture.meta["analysis"]["fit"] == "own" and tp.grid.fit.ppm == pytest.approx(12.3, abs=0.05)
    _silent_outputs(fake)


def test_a_high_output_dac_is_read_on_the_lowest_range_and_every_record_carries_the_header(tmp_path, monkeypatch):
    """[design 7.2] item 1 on the file route: a DAC of 10 V at full scale puts the pilot (-20 dBFS, 1 V) over the
    lowest range, where t60 and digital zero belong. The header is recorded on the pilot's range and the reading on
    the lowest, as a further record; every record of the play, the second ranges too, carries the file, the header,
    who named it and (for zero, which has no tone) the pilots' fit [design 4.3, 8.5]."""
    from dac.sim.dac import SimulatedDac
    fake, qa = _analyzer()
    s = _settings(source="Test files", acquisitionS=0.3, zero="Dither alone (AES17)")
    by = {p.name: p for p in DS.plans("noise", s)}
    only = [Plan("zero", by["zero"].spec, seconds=0.3, ranges="two", pilots=True), by["t60"]]
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: only)
    dac = SimulatedDac(name="High-output DAC", full_scale_v=10.0, ppm=12.3, seed=11, filter="sharp", noise_v=2.0e-6)
    folder = tmp_path / "files"
    player = DS.demo_player(folder, dac, qa=qa)
    ctx = _ctx(qa, s, tmp_path, pause=lambda w, d: player(d["number"]))
    ctx.dac_files_dir = folder
    raw = DS.acquire(ctx, "noise")
    rows = {r["name"]: r for r in raw.meta["parts"]}
    pilot_range = _lowest(10.0 * 10 ** (-20 / 20) * math.sqrt(2))
    assert pilot_range == 6
    for name in ("zero", "t60"):
        r = rows[name]
        sent = signals.make(SignalSpec.from_json(r["spec"]))
        assert r["range"] == 0 and r["meta"]["ranges"][-2:] == [pilot_range, 0], name
        assert len(raw.arrays[name + ":L"]) == record_frames(0.3, sent, FS)
        assert r["meta"]["playedFromWords"] == DS.ESTIMATED_WORDS and "0 dBV" in r["meta"]["notes"][0]
    t60 = rows["t60"]
    tp = analyse_part("t60", signals.make(SignalSpec.from_json(t60["spec"])), _capture_of(raw, t60))
    tone = [lf for lf in tp.split.lines["L"] if lf.line.role == "tone"][0]
    assert 20 * math.log10(tone.amp_v / math.sqrt(2)) == pytest.approx(20 * math.log10(10.0) - 60.0, abs=0.1)
    zero = rows["zero"]
    assert zero["up"] and zero["again"] and zero["upRange"] == 6 and zero["againRange"] == 0
    sent = signals.make(SignalSpec.from_json(zero["spec"]))
    for tag, meta in (("", zero["meta"]), ("up", zero["upMeta"]), ("again", zero["againMeta"])):
        assert meta["file"]["number"] == 1 and meta["header"]["number"] == 1 and meta["namedBy"] == "header", tag
        assert meta["pilotFit"]["source"].startswith("pilots"), tag
        zp = analyse_part("zero", sent, _capture_of(raw, zero, tag))
        assert zp.capture.meta["analysis"]["fit"] == "pilots" and zp.grid.fit.ppm == pytest.approx(12.3, abs=0.5), tag
    _silent_outputs(fake)


def test_a_play_over_a_tone_at_the_pilots_level_is_asked_for_again(tmp_path, monkeypatch):
    """A play that replaces, at once, a file still playing 997 Hz at the pilot's own level (-20 dBFS) has no onset to
    hear: it is never taken for the header (the reading would be cut from the wrong place); the person is asked
    again, told to stop the player first, and the stopped-then-played file is heard."""
    fake, qa = _analyzer()
    s = _settings(source="Test files", acquisitionS=0.3)
    by = {p.name: p for p in DS.plans("dac", s)}
    only = [Plan(n, by[n].spec, seconds=0.3, ranges="one") for n in ("t20", "ladder:-20")]
    assert by["t20"].spec.level == by["ladder:-20"].spec.level == -20.0
    monkeypatch.setattr(DS, "plans", lambda meas, s, l1_dbfs=None: only)
    dac = next(make for dev, make in DEMO_DACS if dev.id == SHARP)()
    folder = tmp_path / "files"
    at_once = DS.demo_player(folder, dac, qa=qa)
    stopped = DS.demo_player(folder, dac, qa=qa, stop_first=True, delay_s=0.5)
    asked = []

    def pause(words, details):
        asked.append(words)
        (stopped if len(asked) > 2 else at_once)(details["number"])
    ctx = _ctx(qa, s, tmp_path, pause=pause)
    ctx.dac_files_dir = folder
    raw = DS.acquire(ctx, "dac")
    assert len(asked) == 3 and asked[2].startswith("Track 2, ") and " was not heard: " in asked[2]
    assert "Stop the player, then play track 2, Level step −20 dBFS, from its start" in asked[2]
    row = raw.meta["parts"][1]
    sent = signals.make(SignalSpec.from_json(row["spec"]))
    assert row["meta"]["header"]["number"] == 2 and "notes" not in row["meta"]
    assert len(raw.arrays["ladder:-20:L"]) == record_frames(0.3, sent, FS)
    assert row["meta"]["playedFrom"] == pytest.approx(DS.READ_LEAD_S * 48000, abs=1.0)
    _silent_outputs(fake)



# ---- plans the library makes, whatever the settings ----------------------------------------------------------------------

def test_the_response_always_has_its_997_hz_reference():
    """[AES17 6.2.3]: one of the frequencies is 997 Hz. aes17.response reads an f:<hz>:-20 part within REF_TOL_HZ of
    997 Hz as its reference; without one every response point is a dash. The ISO third-octave points have 1000 Hz."""
    from dac.meas import aes17 as A
    for pts, lst in (("ISO3", None), ("ISO", None), ("Custom", "20, 997, 20k"), ("Custom", "50, 5k")):
        s = _settings(rate=48000, acquisitionS=0.5)
        s["tvf"]["pts"] = pts
        if lst:
            s["tvf"]["list"] = lst
        ps = DS.plans("tvf", s)
        refs = [p for p in ps if p.name.endswith(":-20") and abs(p.spec.freq - A.REF_HZ) <= A.REF_TOL_HZ]
        assert len(refs) == 1 and refs[0].name == "f:997:-20", (pts, lst, [p.name for p in ps])
        assert abs(refs[0].spec.level - A.RESPONSE_LEVEL_DB) < 1e-9          # at -20 dB re L1 (L1 0 dBFS here)


def test_the_staircase_is_planned_from_the_shortest_reading_allowed(monkeypatch):
    """[design 5.1]: the staircase needs over 4.8 s for a period clear of the mains; a short dac.acquisitionS is doubled
    until one fits
    (0.25 s, the least the setting allows, reaches 8 s). Where none fits, the refusal is a MeasureError the person can
    act on, not a bare ValueError out of the plans."""
    for read_s in (0.25, 0.3):
        s = _settings(rate=48000, bits=24, acquisitionS=read_s)
        s["noise"]["mains"] = 50
        s.setdefault("lowlevel", {})["what"] = "Staircase"
        st = [p for p in DS.plans("lowlevel", s) if p.name == "staircase"]
        assert len(st) == 1 and st[0].seconds > 4.8 and st[0].spec.p("record_s") == st[0].seconds, (read_s, st)
    monkeypatch.setattr(DS, "AVERAGED_LONGER_TRIES", 1)
    with pytest.raises(E.MeasureError) as e:
        DS.plans("lowlevel", s)
    assert "staircase" in str(e.value) and not isinstance(e.value, ValueError)


def test_undithered_tones_at_96_and_192_khz_are_all_made():
    """[design 5.1, 5.2]: an undithered tone at an exact sub-multiple of the rate is refused by the library, and so
    is one that dac.grid moves onto a bin of one cycle (20 Hz asked at 96 kHz is made at 96000/4799 Hz). Every tone
    the stepped sweeps and crosstalk plan with dither off is made, within [AES17 5.1.4]'s 0.05 % of the point."""
    for rate in (96000, 192000):
        s = _settings(rate=rate, bits=24, dither="Off", acquisitionS=0.5)
        s["tvf"].update(pts="Custom", list="20, 25, 40, 50, 1k, 16k")
        s["xtalk"].update(pts="Custom", list="20, 40, 1k")
        for meas in ("tvf", "xtalk"):
            for p in DS.plans(meas, s):
                sig = signals.make(p.spec)                       # raises SignalRefused for a sub-multiple
                asked = float(p.name.split(":")[1])
                tone = [ln.freq for ln in sig.lines if ln.role == "tone"][0]
                assert abs(tone / asked - 1) < 5e-4, (rate, p.name, tone)
        signals.clear_cache()
    # the asked tone that is itself a sub-multiple moves too, and dithered tones stay where asked
    s = _settings(dither="Off", rate=48000, acquisitionS=0.5)
    s["tvf"].update(pts="Custom", list="1k")
    off = {p.name: p for p in DS.plans("tvf", s)}
    assert off["f:1000:-20"].spec.freq != 1000.0
    s["dac"]["dither"] = "Triangular"
    on = {p.name: p for p in DS.plans("tvf", s)}
    assert on["f:1000:-20"].spec.freq == 1000.0


def test_crosstalks_undriven_channel_carries_dither_with_dither_off():
    """[design 10.1; AES17 6.5.2]: the undriven channel carries dither (digital zero, [AES17 3.14]), never all-zero
    codes, whatever dac.dither says; the result says dither was kept on."""
    s = _settings(dither="Off", rate=48000, acquisitionS=0.5)
    s["xtalk"].update(pts="Custom", list="1k")
    ps = [p for p in DS.plans("xtalk", s) if p.name.startswith("xt:1000:")]
    # the full-level parts ([design 10.2 X3], xt:<hz>:<ch>:0) keep the undriven channel dithered too
    assert [p.name for p in ps] == ["xt:1000:L", "xt:1000:R", "xt:1000:L:0", "xt:1000:R:0"]
    assert all(p.spec.dither == "tpdf" and p.spec.zero == "dither" for p in DS.plans("xtalk", s))
    for p, quiet in zip(ps, (1, 0, 1, 0)):
        assert p.spec.dither == "tpdf" and p.spec.zero == "dither"
        codes = np.asarray(signals.make(p.spec).codes)
        assert np.count_nonzero(codes[:, quiet]) > codes.shape[0] // 10, p.name     # dither, not digital silence
    notes = DS.plan_notes("xtalk", s, DS.plans("xtalk", s))
    assert notes[0] == DS.XTALK_DITHER_WORDS
    # [AES17 6.5.2]'s end points added to the person's own, and said so [design errata E5]
    assert len(notes) == 2 and notes[1].startswith("20 Hz, 20000 Hz played beside the points chosen: AES17 6.5.2")
    assert DS.plan_notes("xtalk", _settings(), DS.plans("xtalk", _settings())) == []


def test_trend_readings_span_the_duration_asked():
    """[AES17 6.2.5]: an hour, read at most a minute apart. At 'every 0' the readings are spread to span the hour (at
    most STAB_MOST of them), and the result says so; a duration no spacing within a minute spans is refused, naming
    the longest."""
    s = _settings(acquisitionS=1.4)
    s["trend"].update(duration=3600.0, every=0)
    ps = DS.plans("trend", s)
    st = DS._stab(s, 1.4)
    assert len(ps) == st.count == DS.STAB_MOST
    assert st.covered_s == pytest.approx(3600.0) and st.step_s <= 60.0
    assert st.to_json()["durationAskedS"] == 3600.0
    notes = DS.plan_notes("trend", s, ps)
    assert len(notes) == 1 and "30.3 s apart" in notes[0] and "3600 s" in notes[0]
    s["trend"].update(duration=600.0, every=10)                  # 61 readings 10 s apart span it as asked
    assert DS._stab(s, 1.4).count == 61 and DS._stab(s, 1.4).covered_s == pytest.approx(600.0)
    assert DS.plan_notes("trend", s, DS.plans("trend", s)) == []
    s["trend"].update(duration=8000.0, every=0)
    with pytest.raises(E.MeasureError) as e:
        DS.plans("trend", s)
    assert "7140 s" in str(e.value) and "Shorten Measurement duration" in str(e.value)


def test_a_dsd_run_of_a_key_with_no_dsd_form_is_not_built():
    """dac_format_not_offered is a device without the format; a measurement not built for DSD is dac_not_built (the
    refusals docs/api.md lists [design 12.6])."""
    # lowlevel has its DSD form ([design 10.3] S13, S14: the profiles compared and the low-level tones)
    for meas in ("nmod", "jtest", "xtalk", "trend"):
        with pytest.raises(DS.Refusal) as e:
            DS.plans(meas, _settings(format="DSD"))
        assert e.value.code == "dac_not_built", meas


def test_the_images_sweep_runs_from_20_hz_to_the_band_edge_by_third_octaves():
    """[AES17 6.6.7]: the reference (997 Hz at -20 dB re L1), then the tone from 20 Hz to the upper band-edge in steps
    of a third of an octave at most: [AES17 5.4] Table 3's 31 third-octave frequencies, 20 Hz to 20 kHz."""
    s = _settings(rate=48000, acquisitionS=0.5)
    s.setdefault("oob", {})["what"] = "Images"
    names = [p.name for p in DS.plans("oob", s)]
    assert names[:4] == ["t20", "image:20", "image:25", "image:31.5"]
    assert "image:997" in names and names[-1] == "image:20000" and len(names) == 1 + 31


def test_notes_on_parts_that_play_otherwise_than_named():
    s = _settings(rate=44100, bits=16, acquisitionS=0.5)
    hi = {p.name: p for p in DS.plans("jtest", s)}["hi:20000"]
    assert hi.spec.freq == pytest.approx(19845.0)
    notes = DS.plan_notes("jtest", s, DS.plans("jtest", s))
    assert notes == [DS.MOVED_WORDS.format(part="hi:20000", got="19845 Hz", want="20000 Hz", rate="44100 Hz")]
    notes = DS.plan_notes("dac", s, DS.plans("dac", s))
    assert any("the two dithered word-length parts ask whether the path keeps 15 bits" in n for n in notes)
    assert DS.plan_notes("dac", _settings(), DS.plans("dac", _settings())) == []


def test_a_stream_opened_here_is_closed_whatever_its_read_back_raises(tmp_path, monkeypatch):
    """[design 4.1]: a stream opened for the run is stopped and closed (the DAC detached) even when reading its
    settings back fails with something other than a refusal."""
    fake, qa = _analyzer()
    s = _settings(source="Audio device", device=SHARP, acquisitionS=0.3, zero="Dither alone (AES17)")
    opened = []
    real_open = DS._open

    def _open(ctx, d):
        sink, stream, owned, tmp = real_open(ctx, d)
        opened.append(stream)

        def boom():
            raise RuntimeError("read-back failed")
        monkeypatch.setattr(stream, "readback", boom)
        return sink, stream, owned, tmp
    monkeypatch.setattr(DS, "_open", _open)
    with pytest.raises(RuntimeError):
        DS.acquire(_ctx(qa, s, tmp_path), "noise")
    assert opened and opened[0].closed and fake.source is None
    _silent_outputs(fake)
