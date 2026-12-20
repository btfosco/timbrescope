"""The quiet first reading (0.45.0, app.idle): four pages play at a generator level with no probe at all (Signal generator,
Data logging's tone, Wow & flutter's own tone, the Impedance page's jig), so nothing told the program how much of it
either input would see. Before the level plays, the same signal plays 40 dB lower with the inputs on the top range,
both inputs are read, and the run is refused where either would pass the 40 V peak line at the full level, or can't
be read. With the check off each page plays exactly what 0.44.0 played; on, the only thing added is the quiet reading.

Simulated analyzer only."""
import dataclasses
import json
import math
from pathlib import Path

import numpy as np
import pytest

from app import engine as E
from app import idle as I
from app import settings as ST
from qa403 import QA403
from qa403 import protocol as P
from qa403.dut import Jig
from tests import quiet_trace as QT
from tests.idle_bench import Bench

QUIETEST = "Nothing louder than the quiet first reading was played."
JIG = {"session": {"dut": "jig", "device": "R", "rs": 1000}}
JIG_SHARE = 0.4975124      # IN R's share of the generator on a 1 kΩ part behind 1 kΩ, the 100 kΩ input across it


def bench(meas, group, before=None, extra=None, chan="Both", wiring=None, patch=None, cls=Bench, **fake_kw):
    """(qa, settings, played): every acquisition as made: (kind, dBV of a tone or of the sine with a waveform's peak,
    the input range, frames); kind "tone" (record), "wave" (record_waveform) or "live" (a stream). `cls`: the simulated
    analyzer (Bench, or a device of a test's own made from it)."""
    if meas == "imp":
        fake_kw.setdefault("jig", Jig(1000.0, r=1000.0))
        patch = dict(JIG, **(patch or {}))
        chan = "Left"
    fake = cls(before, extra, wiring=wiring or {"IN L": "OUT L", "IN R": "OUT R"}, **fake_kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    p = {"path": {"chan": chan, "mode": "Unbalanced"}, meas: group}
    for k, v in (patch or {}).items():
        p[k] = dict(p.get(k) or {}, **v)
    s = ST.validate_patch(ST.defaults(), p)
    E.set_bench(qa, s)
    qa.arm(E.arm_dbv(meas, s), output="unbalanced", channels={"Left": "L", "Right": "R"}.get(chan, "LR"))
    played = []
    rec, wave, live = qa.record, qa.record_waveform, qa.live

    def db(xs):
        pk = max((float(np.max(np.abs(x))) for x in xs if x is not None and len(x)), default=0.0)
        return round(20 * math.log10(pk / math.sqrt(2)), 2) if pk > 0 else None

    def record(n, *a, **kw):
        lv = kw.get("tone_dbv")
        played.append(("tone", None if lv is None else round(float(lv), 2), qa.input_range, n))
        return rec(n, *a, **kw)

    def record_waveform(n, left=None, right=None, **kw):
        played.append(("wave", db((left, right)), qa.input_range, n))
        return wave(n, left=left, right=right, **kw)

    def stream(*a, **kw):
        w = kw.get("waveform")
        lv = db(w) if w is not None else kw.get("tone_dbv")
        played.append(("live", None if lv is None else round(float(lv), 2), qa.input_range, kw.get("block")))
        return live(*a, **kw)
    qa.record, qa.record_waveform, qa.live = record, record_waveform, stream
    return qa, s, played


def run(qa, s, meas, answers=("1", "2", "3", "")):
    ans = iter(answers)
    return E.ACQUIRE[meas](E.Ctx(qa, s, pause=lambda text, info: next(ans)))


def quiet(on: bool, monkeypatch) -> None:
    monkeypatch.setattr(I, "QUIET", on)


def loudest(played) -> float:
    return max(lv for _, lv, _, _ in played if lv is not None)


SILENT = ("tone", None, 42, I.QUIET_FRAMES)  # the silent reading that comes first: each input's background, on the top range
PRE = I.quiet_pre_frames(48000) + 2048      # the frames a recording of the quiet first reading holds past its block at 48 kHz,
EXTRA = PRE + I.quiet_pre_frames(48000)     # the pre-roll and the lead-in's frames of silence after it: in all, the frames past it


def gain_for(volts: float, level: float, share: float = 1.0) -> float:
    """The gain before an input that puts `volts` peak on it, with a sine's peak of `level` dBV at the device."""
    return 20 * math.log10(volts / (math.sqrt(2) * 10 ** (level / 20) * share))


def said(e) -> tuple:
    w = str(e)
    return w.split(" V peak on IN ")[1][0], float(w.split("would put about ")[1].split(" V peak on IN ")[0])


# -- with the check off, each page plays what 0.44.0 played; on, the quiet reading alone is added ---------------------------

J = {"patch": JIG}
SCENES = {
    "gen sine auto": ("gen", {"duration": 1.0, "fft": 8192, "level": -10.0}, {}),
    "gen noise 12": ("gen", {"duration": 1.0, "fft": 16384, "level": -6.0, "signal": "Pink noise", "range": 12}, {}),
    "gen square left": ("gen", {"duration": 1.0, "fft": 8192, "level": -3.0, "signal": "Square"}, {"chan": "Left"}),
    "trend time auto": ("trend", {"duration": 2.0, "every": 0, "fft": 8192, "level": -10.0}, {}),
    "trend time 18": ("trend", {"duration": 2.0, "every": 1, "fft": 8192, "level": -20.0, "range": 18}, {}),
    "trend listen": ("trend", {"duration": 2.0, "every": 0, "fft": 8192, "signal": "Listen"}, {}),
    "trend by hand": ("trend", {"by": "By hand", "what": "Volume", "fft": 8192, "level": -10.0}, {}),
    "wf own auto": ("wf", {"source": "The analyzer", "duration": 7.0, "level": -10.0}, {}),
    "wf own swing 24": ("wf", {"source": "The analyzer", "duration": 7.0, "level": -5.0, "depth": 0.5, "range": 24}, {}),
    "wf outside": ("wf", {"source": "Outside source", "duration": 7.0}, {}),
    "imp auto": ("imp", {"len": 65536, "level": -6.0}, {}),
    "imp 6": ("imp", {"len": 65536, "level": -20.0, "range": 6}, {}),
}
def scene(name):
    meas, g, kw = SCENES[name]
    return meas, bench(meas, g, **kw)


MAIN_TRACE = json.loads((Path(__file__).resolve().parent / "fixtures" / "quiet_first_main.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", sorted(QT.SCENES))
def test_with_the_check_off_each_page_plays_what_0_44_0_played(name, monkeypatch):
    """Played buffer by played buffer (a hash of each, its length, its sample rate, input range and output range; a
    stream's first eight chunks), and how the run ended: as 0.44.0's own code played it (the fixture was made from that
    version's tree by tests/fixtures/make_quiet_first_main.py)."""
    quiet(False, monkeypatch)
    assert QT.play_scene(name) == MAIN_TRACE[name]


@pytest.mark.parametrize("name", sorted(QT.SCENES))
def test_with_the_check_on_only_quiet_readings_are_added(name, monkeypatch):
    """0.44.0's acquisitions all come, in order and unchanged; the only ones added are on the top input range."""
    quiet(True, monkeypatch)
    got, main = QT.play_scene(name), MAIN_TRACE[name]
    assert got["result"] == main["result"]
    rest, it = [], iter(got["played"])
    for ev in main["played"]:
        for g in it:
            if g == ev:
                break
            rest.append(g)
        else:
            pytest.fail(f"{ev} of 0.44.0 not played")
    rest += list(it)
    assert all(e[0] == "block" and e[4] == len(P.INPUT_RANGES_DBV) - 1 for e in rest), rest
    assert bool(rest) == (name not in ("trend listen", "wf outside"))


@pytest.mark.parametrize("name", sorted(SCENES))
def test_the_quiet_first_reading_plays_40_db_lower(name, monkeypatch):
    """Before each level a run plays with no probe: the same signal 40 dB lower on the top range, then what the run
    played with the check off; a page that plays nothing (Listen, an outside source) plays nothing more. A Data logging
    run by hand has one before each reading: the person may have turned anything up while the outputs were off."""
    quiet(False, monkeypatch)
    meas, (qa, s, main) = scene(name)
    run(qa, s, meas)
    quiet(True, monkeypatch)
    meas, (qa, s, played) = scene(name)
    run(qa, s, meas)
    level = SCENES[name][1].get("level")
    if name in ("trend listen", "wf outside"):
        assert played == main
        return
    q = [p for p in played if p not in main and p != SILENT]
    assert all(k == "wave" and rng == 42 and abs(lv - (loudest(main) - 40.0)) < 0.01 for k, lv, rng, _ in q), played
    if name == "trend by hand":
        assert played == [SILENT, q[0]] + main[:2] + [SILENT, q[0]] + main[2:4] + [SILENT, q[0]] + main[4:]
    else:
        assert played == [SILENT] + q[:1] + main and len(q) == 1
    if level is not None and SCENES[name][1].get("signal") not in ("Pink noise",):
        assert abs(q[0][1] - (level - 40.0)) < 0.01


def test_a_steady_signal_takes_a_short_record_any_other_one_whole_loop(monkeypatch):
    quiet(True, monkeypatch)
    for g, frames in (({"signal": "Sine"}, 8192), ({"signal": "Two tones"}, 8192), ({"signal": "AM"}, 8192),
                      ({"signal": "Square"}, 32768), ({"signal": "FM"}, 32768), ({"signal": "White noise"}, 32768),
                      ({"signal": "Burst"}, 49152)):          # (a burst's loop: its period, 1000 cycles of 48 frames)
        qa, s, played = bench("gen", dict({"duration": 1.0, "fft": 32768, "level": -10.0, "range": 18}, **g))
        run(qa, s, "gen")
        assert played[0] == SILENT and played[1][0] == "wave" and played[1][3] == frames + EXTRA and played[1][2] == 42, (g, played)


def test_a_level_too_low_to_play_40_db_under_plays_the_generator_s_lowest(monkeypatch):
    quiet(True, monkeypatch)
    qa, s, played = bench("gen", {"duration": 1.0, "fft": 8192, "level": -100.0, "range": 0})
    run(qa, s, "gen")
    # (at -120 dBV the tone is under the analyzer's noise: a reading may be unclear and taken again longer, at -120 dBV)
    assert played[0] == SILENT and all(p[:3] == ("wave", -120.0, 42) for p in played[1:-1]) and played[-1][1] == -100.0
    assert I.quiet_dbv(-100.0) == -120.0 and I.quiet_dbv(-80.0) == -120.0 and I.quiet_dbv(-10.0) == -50.0


# -- the line: just under plays, just over is refused, on each of the four pages ---------------------------------------------

PAGES = {
    "gen": ("gen", {"duration": 1.0, "fft": 8192, "level": 0.0}, 1.0, "The Signal generator at 0 dBV"),
    "trend": ("trend", {"duration": 2.0, "every": 0, "fft": 8192, "level": 0.0}, 1.0, "Data logging at 0 dBV"),
    "wf": ("wf", {"source": "The analyzer", "duration": 7.0, "level": 0.0}, 1.0, "Wow & flutter's test tone at 0 dBV"),
    "imp": ("imp", {"len": 65536, "level": 0.0}, JIG_SHARE, "The impedance sweep at 0 dBV"),
}


@pytest.mark.parametrize("page", sorted(PAGES))
def test_unity_gain_plays(page, monkeypatch):
    quiet(True, monkeypatch)
    meas, g, _, _ = PAGES[page]
    qa, s, played = bench(meas, g)
    run(qa, s, meas)
    assert played[0] == SILENT and played[1][1] == -40.0 and loudest(played) == 0.0


@pytest.mark.parametrize("page", sorted(PAGES))
def test_just_under_the_line_plays(page, monkeypatch):
    """39.6 V peak on IN R at the full level: played, and it stayed under the line."""
    quiet(True, monkeypatch)
    meas, g, share, _ = PAGES[page]
    qa, s, played = bench(meas, g, before={"IN R": gain_for(39.6, 0.0, share)})
    run(qa, s, meas)
    assert loudest(played) == 0.0
    assert 39.0 < qa.reach_summary()["R"]["peakV"] < 40.0


# how far the figure may stand above the true peak: beside a tone, the analyzer's noise on the top range (0.15 mV RMS)
# counted once; the impedance sweep, read by its peak, has its 0.1 % allowance for peaks between samples, and the noise
# in its recording and in the silent reading beside it, each scaled by the rise (100)
STEP = {"gen": 0.05, "trend": 0.05, "wf": 0.05, "imp": 0.2}


@pytest.mark.parametrize("c", "LR")
@pytest.mark.parametrize("page", sorted(PAGES))
def test_just_over_the_line_is_refused(page, c, monkeypatch):
    """40.4 V peak on either input at the full level: refused, naming the input and the figure; nothing louder than the
    quiet first reading played."""
    quiet(True, monkeypatch)
    figs = figures(monkeypatch)
    meas, g, share, what = PAGES[page]
    sh = share if c == "R" else 1.0
    qa, s, played = bench(meas, g, before={"IN " + c: gain_for(40.4, 0.0, sh)})
    with pytest.raises(E.MeasureError) as e:
        run(qa, s, meas)
    got, v = said(e.value)
    assert got == c and 40.4 <= figs[-1][c] < 40.4 + STEP[meas] and v == float(I.volts(figs[-1][c])), (str(e.value), figs)
    assert str(e.value) == (f"{what} would put about {I.volts(v)} V peak on IN {c}. The limit is 40 V peak. Lower the "
                            f"level, or fit a divider before IN {c} and enter its gain as Probe / preamp gain on the Signal "
                            f"path page. {QUIETEST}")
    assert played == [SILENT, played[1]] and played[1][1] == -40.0 and played[1][2] == 42


def test_the_input_that_doesn_t_play_bridged_across_the_playing_one(monkeypatch):
    """Left plays; IN R across both legs of OUT L reads twice IN L: refused for IN R at 2 x 20.2 V, played at 2 x 19.8 V."""
    quiet(True, monkeypatch)
    br = {"IN L": "OUT L", "IN R": "OUT L±"}
    g = {"duration": 1.0, "fft": 8192, "level": 0.0}
    qa, s, played = bench("gen", g, chan="Left", wiring=br, before={"IN L": gain_for(20.2, 0.0), "IN R": gain_for(20.2, 0.0)})
    with pytest.raises(E.MeasureError) as e:
        run(qa, s, "gen")
    assert said(e.value)[0] == "R" and 40.3 < said(e.value)[1] < 40.6
    assert "OUT R is off, but the signal still reaches IN R." in str(e.value) and loudest(played) == -40.0
    qa, s, played = bench("gen", g, chan="Left", wiring=br, before={"IN L": gain_for(19.8, 0.0), "IN R": gain_for(19.8, 0.0)})
    run(qa, s, "gen")
    assert loudest(played) == 0.0 and 39.0 < qa.reach_summary()["R"]["peakV"] < 40.0


# -- a reading that is not a reading -------------------------------------------------------------------------------------

SPOILS = ("cut short", "none", "empty", "not finite in the lead-in", "not finite in the tail", "infinite",
          "clipped in the tail", "overload flag")


def spoil_first(qa, spoil):
    """The first recording of the quiet first reading spoilt as `spoil` says, wherever in the whole recording."""
    wave, first = qa.record_waveform, [True]

    def spoilt(n, left=None, right=None, **kw):
        rec = wave(n, left=left, right=right, **kw)
        if first[0]:
            first[0] = False
            r = rec.right.copy()
            if spoil == "cut short":
                return dataclasses.replace(rec, left=rec.left[: n // 2], right=rec.right[: n // 2])
            if spoil == "none":
                return dataclasses.replace(rec, left=None, right=None)
            if spoil == "empty":
                return dataclasses.replace(rec, left=np.zeros(0), right=np.zeros(0))
            if spoil == "overload flag":
                return dataclasses.replace(rec, overloaded=True)
            r[{"not finite in the lead-in": 100, "not finite in the tail": -50, "infinite": n // 2,
               "clipped in the tail": -60}[spoil]] = {"infinite": np.inf, "clipped in the tail": 300.0}.get(spoil, np.nan)
            rec = dataclasses.replace(rec, right=r)
        return rec
    qa.record_waveform = spoilt


@pytest.mark.parametrize("spoil", SPOILS)
@pytest.mark.parametrize("page", sorted(PAGES))
def test_a_quiet_reading_that_isn_t_one_lets_nothing_louder_play(page, spoil, monkeypatch):
    """The whole recording of both inputs and its overload flag are judged before anything of it is read or left out:
    a sample not finite or clipped in the lead-in or the tail makes it unknown as surely as one in the block."""
    quiet(True, monkeypatch)
    meas, g, _, what = PAGES[page]
    qa, s, played = bench(meas, {**g, "level": -10.0})
    spoil_first(qa, spoil)
    with pytest.raises(E.MeasureError) as e:
        run(qa, s, meas)
    what = what.replace("0 dBV", "−10 dBV")
    if spoil == "overload flag":                         # (the input that read more is named)
        assert str(e.value).startswith(f"{what} would overload IN ") and str(e.value).endswith(QUIETEST)
    elif spoil == "clipped in the tail":
        assert str(e.value) == (f"{what} would overload IN R: even the quiet first reading, 40 dB lower at −50 dBV, "
                                "overloaded that input on the analyzer's top input range. Lower the level, or fit a divider "
                                "before IN R and enter its gain as Probe / preamp gain on the Signal path page. " + QUIETEST)
    else:
        c = "L" if spoil in ("cut short", "none", "empty") else "R"
        assert str(e.value) == (f"Timbrescope could not measure the level at IN {c}, so it cannot tell how much the test "
                                "signal would put on that input. " + QUIETEST)
    assert loudest(played) == -50.0 and len(played) == 2 and played[0] == SILENT


def test_no_recording_at_all_is_not_a_reading():
    assert I.quiet_figure(I.quiet_combine([], 1.0), 2.0) == ("L", None)
    assert I.quiet_figure({"peak": 1.0, "inputs": {"L": (0.1, 0.0, 1.0), "R": None}}, 2.0) == ("R", None)
    assert I.quiet_figure({"peak": float("nan"), "inputs": {"L": (0.1, 0.0, 1.0), "R": (0.1, 0.0, 1.0)}}, 2.0) == ("L", None)


def test_with_the_check_off_nothing_is_refused(monkeypatch):
    quiet(False, monkeypatch)
    assert I.quiet_figure({"peak": 1.0, "inputs": {"L": None, "R": (100.0, 0.0, 1.0)}}, 2.0) is None


# -- what the figure counts once: hum beside the tone ----------------------------------------------------------------------

def hum(volts_peak, hz=50.0):
    return {"IN R": lambda t: volts_peak * np.sin(2 * np.pi * hz * t)}


@pytest.mark.parametrize("page", ["gen", "trend", "wf"])
def test_hum_beside_the_tone_is_counted_once(page, monkeypatch):
    """3 V peak of 50 Hz hum on IN R beside a tone that puts 36.4 V there: 39.4 V at most, played (the hum scaled by
    the rise would have been 300 V); with 37.4 V of tone, refused."""
    quiet(True, monkeypatch)
    meas, g, share, _ = PAGES[page]
    qa, s, played = bench(meas, g, before={"IN R": gain_for(36.4, 0.0)}, extra=hum(3.0))
    run(qa, s, meas)
    assert loudest(played) == 0.0 and qa.reach_summary()["R"]["peakV"] < 40.0
    qa, s, played = bench(meas, g, before={"IN R": gain_for(37.4, 0.0)}, extra=hum(3.0))
    with pytest.raises(E.MeasureError) as e:
        run(qa, s, meas)
    assert said(e.value)[0] == "R" and 40.2 < said(e.value)[1] < 40.6 and loudest(played) == -40.0


def test_hum_beside_a_square_wave_is_counted_once(monkeypatch):
    """A square wave is recorded over one whole loop and its lines are fitted together: the hum beside it is counted
    once, so 36.4 V of square wave with 3 V of hum plays."""
    quiet(True, monkeypatch)
    g = {"duration": 1.0, "fft": 32768, "level": 0.0, "signal": "Square"}
    qa, s, played = bench("gen", g, before={"IN R": gain_for(36.4, 0.0)}, extra=hum(3.0))
    run(qa, s, "gen")
    assert loudest(played) == 0.0 and qa.reach_summary()["R"]["peakV"] < 40.0


# -- signals other than one tone on the Signal generator -------------------------------------------------------------------

@pytest.mark.parametrize("signal", ["Two tones", "AM", "Square", "Triangle", "FM", "White noise", "Pink noise", "Burst"])
def test_other_signals_play_up_to_the_line(signal, monkeypatch):
    """The figure for each signal at 39.6 V and 40.4 V peak on IN R (its peak, as set: the level is a sine's with the
    same peak): the first played, the second refused."""
    quiet(True, monkeypatch)
    g = {"duration": 1.0, "fft": 32768, "level": 0.0, "signal": signal}
    qa, s, played = bench("gen", g, before={"IN R": gain_for(39.6, 0.0)})
    run(qa, s, "gen")
    assert played[2][0] == "wave" and played[2][2] == 42           # (the automatic range's play, after the quiet one)
    qa, s, played = bench("gen", g, before={"IN R": gain_for(40.4, 0.0)})
    with pytest.raises(E.MeasureError) as e:
        run(qa, s, "gen")
    assert said(e.value)[0] == "R" and 40.3 < said(e.value)[1] < 40.8 and len(played) == 2


def test_a_wave_file_is_read_whole(tmp_path, monkeypatch):
    """A file's loudest moment can be anywhere in it: the whole file plays once, 40 dB lower, in parts."""
    import struct
    quiet(True, monkeypatch)
    fs = 48000
    x = np.zeros(3 * (1 << 18) + 5000)
    x[-3010:-2990] = np.hanning(20)                      # its peak near the end
    x[1000:1100] = 0.1 * np.sin(np.arange(100))
    d = np.column_stack([x, x * 0.5]).astype(float)
    d = (d * 32767).astype("<i2").tobytes()
    p = tmp_path / "f.wav"
    p.write_bytes(b"RIFF" + struct.pack("<I", 36 + len(d)) + b"WAVE" + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 2, fs, fs * 4, 4, 16)
                  + b"data" + struct.pack("<I", len(d)) + d)
    g = {"duration": 1.0, "fft": 8192, "level": 0.0, "signal": "File", "file": str(p), "range": 42}
    qa, s, played = bench("gen", g, before={"IN L": gain_for(40.4, 0.0)})
    with pytest.raises(E.MeasureError) as e:
        run(qa, s, "gen")
    assert said(e.value)[0] == "L" and 40.3 < said(e.value)[1] < 40.8
    assert [p[0] for p in played] == ["tone"] + ["wave"] * 4 and sum(p[3] for p in played[1:]) >= len(x)


# -- a level raised while a page plays -------------------------------------------------------------------------------------

def test_data_logging_by_hand_checks_each_reading(monkeypatch):
    """Reading 1 plays at unity; while the outputs are off the person turns IN R's gain up to 40.4 V at the level:
    reading 2's quiet first reading refuses it, and nothing louder plays."""
    quiet(True, monkeypatch)
    qa, s, played = bench("trend", {"by": "By hand", "what": "Volume", "fft": 8192, "level": 0.0})
    asked = []

    def pause(text, info):
        asked.append(info.get("reading"))
        if len(asked) == 2:
            qa.transport.before["IN R"] = gain_for(40.4, 0.0)
        return str(len(asked))
    with pytest.raises(E.MeasureError) as e:
        E.ACQUIRE["trend"](E.Ctx(qa, s, pause=pause))
    assert str(e.value).startswith("Reading 2 at 0 dBV would put about ") and said(e.value)[0] == "R"
    assert [lv for _, lv, _, _ in played] == [None, -40.0, 0.0, 0.0, None, -40.0]


def test_an_outside_source_plays_nothing(monkeypatch):
    quiet(True, monkeypatch)
    for meas, g in (("wf", {"source": "Outside source", "duration": 7.0}), ("trend", {"signal": "Listen", "duration": 2.0})):
        qa, s, played = bench(meas, g, before={"IN R": 80.0})
        run(qa, s, meas)
        assert all(lv is None for _, lv, _, _ in played), played


# -- the run as the window starts it --------------------------------------------------------------------------------------

def test_a_refused_run_saves_nothing(tmp_path):
    from app.controller import Controller
    from app.store import Store
    ctl = Controller(Store(tmp_path), demo=True, fake_realtime=False,
                     fake_factory=lambda: Bench({"IN R": gain_for(40.4, -10.0)}, wiring={"IN L": "OUT L", "IN R": "OUT R"}))
    ctl.new_project("Quiet")
    try:
        ctl.connect()
        ctl.patch_settings({"gen": {"duration": 1.0, "level": -10.0, "fft": 8192}, "path": {"chan": "Both", "mode": "Unbalanced"}})
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
        job = ctl.wait_job(ctl.run("gen")["id"], 60)
        assert job["state"] == "failed" and " V peak on IN R. The limit is 40 V peak." in job["error"], job
        assert job["error"].startswith("The Signal generator at −10 dBV would put about ")
        assert ctl.current["gen"] is None and ctl.runs() == []
    finally:
        ctl.shutdown()


# -- fix round: never worse than 0.44.0 (what it refused with nothing played is refused before the quiet reading) --------

BASE = {
    "gen": {"gen": {"duration": 1.0, "fft": 8192, "level": 0.0}},
    "trend": {"trend": {"duration": 2.0, "every": 0, "fft": 8192, "level": 0.0}},
    "wf": {"wf": {"source": "The analyzer", "duration": 7.0, "level": 0.0}},
    "imp": {"session": {"dut": "jig", "device": "R", "rs": 1000}, "imp": {"len": 65536, "level": 0.0}},
}
MAIN_REFUSES = {
    "+40 dB entered before IN R": {"path": {"extR": 40.0}},
    "0.01 W into 8 ohm": {"session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 0.01}},
    "output range pinned at -12 dBV": {"analyzer": {"outRange": -12}},
}


def controller_run(tmp_path, meas, patch, on, monkeypatch):
    """A run as the window starts it, on the simulated analyzer: (the job or the refusal, everything the analyzer was
    given to play)."""
    from app.controller import ApiError, Controller
    from app.store import Store
    quiet(on, monkeypatch)
    jig = Jig(1000.0, r=1000.0) if meas == "imp" else None
    ctl = Controller(Store(tmp_path), demo=True, fake_realtime=False,
                     fake_factory=lambda: Bench({}, wiring={"IN L": "OUT L", "IN R": "OUT R"}, jig=jig))
    ctl.new_project("Q")
    try:
        ctl.connect()
        p = {"path": {"chan": "Left" if meas == "imp" else "Both", "mode": "Unbalanced"}, "analyzer": {"settle": 0.1}}
        for part in (BASE[meas], patch):
            for k, v in part.items():
                p[k] = dict(p.get(k) or {}, **v)
        if meas == "imp" and "session" in patch:
            p["session"] = dict(BASE["imp"]["session"])
        ctl.patch_settings(p)
        ctl.qa.settle_s = 0.0
        played = QT.traced(ctl.qa.transport)
        try:
            ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
            job = ctl.wait_job(ctl.run(meas)["id"], 120)
            return (job["state"], job.get("error")), played
        except ApiError as e:
            return ("refused", e.code), played
    finally:
        ctl.shutdown()


@pytest.mark.parametrize("case", sorted(MAIN_REFUSES))
@pytest.mark.parametrize("meas", sorted(BASE))
def test_what_0_44_0_refused_with_nothing_played_plays_nothing(meas, case, tmp_path, monkeypatch):
    off, played_off = controller_run(tmp_path / "off", meas, MAIN_REFUSES[case], False, monkeypatch)
    on, played_on = controller_run(tmp_path / "on", meas, MAIN_REFUSES[case], True, monkeypatch)
    if not played_off:
        assert not played_on and on == off, (off, on, played_on)


def test_data_logging_over_the_parts_limit_plays_nothing(tmp_path, monkeypatch):
    """The cases the engineers gave: a 1 V tone into an 8 Ω load rated 0.01 W (0.283 V RMS), and +40 dB entered before
    IN R, refused by Data logging's first reading before anything plays, with the quiet first reading on as off."""
    for case in ("0.01 W into 8 ohm", "+40 dB entered before IN R", "output range pinned at -12 dBV"):
        got, played = controller_run(tmp_path / case.replace(" ", "_"), "trend", MAIN_REFUSES[case], True, monkeypatch)
        assert got[0] in ("failed", "refused") and not played, (case, got, played)


# -- fix round: the figure is never under the true peak -------------------------------------------------------------------

def figures(monkeypatch):
    """Every figure the quiet first reading works out, by input, as a list filled while runs go."""
    got = []
    real = I.quiet_figure

    def keep(seen, peak):
        got.append(I.quiet_volts(seen, peak))
        return real(seen, peak)
    monkeypatch.setattr(I, "quiet_figure", keep)
    return got


def wav(path, left, right, fs=48000):
    import struct
    d = (np.column_stack([left, right]).astype(float) * 32767).astype("<i2").tobytes()
    path.write_bytes(b"RIFF" + struct.pack("<I", 36 + len(d)) + b"WAVE" + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 2, fs, fs * 4, 4, 16)
                     + b"data" + struct.pack("<I", len(d)) + d)
    return str(path)


def test_a_stereo_file_is_read_by_both_outputs_lines(tmp_path, monkeypatch):
    """Left 1 kHz at a fifth, right 5 kHz in full: what IN R takes of the right output is charged, scaled (it sat in
    the residual, counted once, when only the left's lines were fitted); a file silent on the left is read by its
    right."""
    quiet(True, monkeypatch)
    t = np.arange(48000) / 48000
    f = wav(tmp_path / "st.wav", 0.2 * np.sin(2 * np.pi * 1000 * t), 0.999 * np.sin(2 * np.pi * 5000 * t))
    g = {"duration": 1.0, "fft": 8192, "level": 0.0, "signal": "File", "file": f, "range": 42}
    qa, s, played = bench("gen", g, before={"IN R": gain_for(40.4, 0.0)})
    with pytest.raises(E.MeasureError) as e:
        run(qa, s, "gen")
    assert said(e.value)[0] == "R" and 40.3 < said(e.value)[1] < 40.8 and len(played) == 2
    r = wav(tmp_path / "r.wav", np.zeros(48000), 0.999 * np.sin(2 * np.pi * 5000 * t))
    qa, s, played = bench("gen", dict(g, file=r))
    run(qa, s, "gen")
    assert loudest(played) > -1.0


def test_what_the_lines_leave_unexplained_is_read_by_the_peak(tmp_path, monkeypatch):
    """A sine and a one-sample impulse (the impulse under the lines' floor): the lines kept leave it unexplained, so the
    file is read by its peak, and the impulse is scaled with the rest."""
    n = 1 << 18
    sine = 0.45 * np.sin(2 * np.pi * 5461 * np.arange(n) / n)          # (999.94 Hz: a whole number of cycles in the loop)
    x = sine.copy()
    x[1000] += 0.55
    assert I.quiet_lines([x, x], 48000) is None and I.quiet_lines([sine, sine], 48000) == [5461 * 48000 / n]
    quiet(True, monkeypatch)
    figs = figures(monkeypatch)
    f = wav(tmp_path / "imp.wav", x / 1.0, x / 1.0)
    qa, s, played = bench("gen", {"duration": 1.0, "fft": 8192, "level": 0.0, "signal": "File", "file": f, "range": 42},
                          before={"IN R": gain_for(20.0, 0.0)})
    run(qa, s, "gen")
    quiet(False, monkeypatch)
    qa2, s2, _ = bench("gen", {"duration": 3.0, "fft": 8192, "level": 0.0, "signal": "File", "file": f, "range": 42},
                       before={"IN R": gain_for(20.0, 0.0)})
    run(qa2, s2, "gen")
    assert figs[0]["R"] >= qa2.reach_summary()["R"]["peakV"]


@pytest.mark.parametrize("volts,refused", [(42.0, True), (39.4, False)])
def test_a_slow_sine_is_read_over_two_of_its_periods(volts, refused, monkeypatch):
    """1 Hz asked with a 131072-point loop plays 1.1 Hz; 8192 frames covered a sixth of a cycle (42 V predicted 38.8 V).
    Two periods are read now."""
    quiet(True, monkeypatch)
    figs = figures(monkeypatch)
    g = {"duration": 1.0, "fft": 131072, "level": 0.0, "freq": 1.0, "range": 42}
    qa, s, played = bench("gen", g, before={"IN R": gain_for(volts, 0.0)})
    if refused:
        with pytest.raises(E.MeasureError):
            run(qa, s, "gen")
    else:
        run(qa, s, "gen")
    assert volts - 0.05 < figs[0]["R"] < volts * 1.01 + 0.1
    assert played[1][3] >= 2 * 48000 / 1.0986


def test_slow_am_is_read_whole_and_its_lines_counted_once(monkeypatch):
    """AM at 0.37 Hz, 100 %: read over its whole loop, its figure the envelope's own peak; at 5 Hz and 50 % (a safe
    14 V predicted 42 V when its sidebands sat in the carrier's lobe) its lines stand three bins apart."""
    quiet(True, monkeypatch)
    figs = figures(monkeypatch)
    g = {"duration": 1.0, "fft": 131072, "level": 0.0, "signal": "AM", "modHz": 0.3, "depth": 100.0, "range": 42}
    qa, s, played = bench("gen", g, before={"IN R": gain_for(41.0, 0.0)})
    with pytest.raises(E.MeasureError):
        run(qa, s, "gen")
    assert 40.9 < figs[-1]["R"] < 41.5
    g = {"duration": 1.0, "fft": 131072, "level": 0.0, "signal": "AM", "modHz": 5.0, "depth": 50.0, "range": 42}
    qa, s, played = bench("gen", g, before={"IN R": gain_for(14.0, 0.0)})
    run(qa, s, "gen")
    assert 13.9 < figs[-1]["R"] < 14.3


def test_data_logging_by_hand_reads_the_automatic_range_s_frequency_too(monkeypatch):
    """At 32768 points, 1000 Hz plays 1000.49 Hz in the reading and 1001.95 Hz in the automatic range's 8192-frame pass:
    the quiet first reading reads both."""
    quiet(True, monkeypatch)
    seen = []
    real = E.quiet_first
    monkeypatch.setattr(E, "quiet_first", lambda ctx, what, dbv, chans, pieces, **kw: (seen.append([p["lines"] for p in pieces]),
                                                                                       real(ctx, what, dbv, chans, pieces, **kw))[1])
    for rng, want in (("Auto", 2), (18, 1)):
        seen.clear()
        qa, s, _ = bench("trend", {"by": "By hand", "what": "Volume", "fft": 32768, "level": -10.0, "range": rng})
        run(qa, s, "trend")
        assert len(seen[0]) == want, seen[0]
        assert round(seen[0][0][0], 2) == 1000.49 and (want == 1 or round(seen[0][1][0], 2) == 1001.95)


def test_peaks_between_samples_are_found_anywhere_in_a_recording():
    """Thirty-three 0.39 V crests and one 12 kHz packet sampled 40 degrees off its crest (its largest sample 0.383 V,
    its peak 0.5 V): the search reads every interval; and its bound holds on sines up to 0.45 of the rate."""
    fs = 48000
    x = np.zeros(48000)
    for k in range(33):
        x[1000 + k * 1000:1100 + k * 1000] += 0.39 * np.hanning(100) * np.sin(2 * np.pi * 1000 * np.arange(100) / fs + np.pi / 2)
    t = np.arange(-200, 200)
    x[40000 + t] += 0.5 * np.exp(-(t / 60.0) ** 2) * np.cos(2 * np.pi * 12000 * t / fs + np.deg2rad(40))
    assert np.max(np.abs(x)) < 0.4 and I.true_peak_all(x) > 0.497 and I.true_peak(x) < 0.4
    rng = np.random.default_rng(1)
    worst = 0.0
    for fr in np.linspace(0.005, I.UP_BAND, 60):
        for ph in rng.uniform(0, 2 * np.pi, 4):
            y = np.sin(2 * np.pi * fr * np.arange(3000) + ph)
            worst = max(worst, abs(I.true_peak_all(y, 100, 2900) - 1.0))
    assert worst < I.UP_ERROR


def test_a_response_within_the_stated_time_is_read_and_a_later_one_is_unknown(monkeypatch):
    """The device answers 20.8 ms late (well under the stated 118 ms): the figure holds, on a steady tone and on the
    impedance sweep (read with its tail). 166.7 ms late, the tone is still arriving in the reading at its longest:
    unknown."""
    quiet(True, monkeypatch)
    for fs in (48000, 96000, 192000):
        assert abs(I.quiet_response_s(fs) - 0.118) < 0.0001
    for meas, g, share in (("gen", PAGES["gen"][1], 1.0), ("imp", PAGES["imp"][1], JIG_SHARE)):
        figs = figures(monkeypatch)
        qa, s, played = bench(meas, g, before={"IN R": gain_for(40.4, 0.0, share)}, latency=1000)
        with pytest.raises(E.MeasureError) as e:
            run(qa, s, meas)
        assert said(e.value)[0] == "R" and 40.4 <= figs[-1]["R"] < 40.4 + STEP[meas]
    qa, s, played = bench("gen", PAGES["gen"][1], latency=8000)
    with pytest.raises(E.MeasureError) as e:
        run(qa, s, "gen")
    assert "could not measure the level at IN" in str(e.value) and loudest(played) == -40.0


# -- fix round: a safe run is not refused ----------------------------------------------------------------------------------

def test_a_tone_beside_mains_hum_is_read_long_enough_to_count_the_hum_once(monkeypatch):
    """100 Hz at 35 V on IN R with 55 mV of 120 Hz hum: read longer until the hum stands clear of the tone's lobe, so it
    is counted once (35.1 V), not scaled with the tone (40.5 V)."""
    quiet(True, monkeypatch)
    figs = figures(monkeypatch)
    g = {"duration": 1.0, "fft": 8192, "level": 0.0, "freq": 100.0, "range": 42}
    qa, s, played = bench("gen", g, before={"IN R": gain_for(35.0, 0.0)}, extra=hum(0.055, 120.0))
    run(qa, s, "gen")
    assert figs[0]["R"] < 35.3 and loudest(played) == 0.0


def test_a_reading_by_hand_refused_ends_the_run_as_stop_would(monkeypatch):
    """Two readings at unity; the gain turned up before the third: the run ends there, as Stop would end it, the two
    readings saved, the refusal said; a refusal before two readings refuses the run (Stop saves nothing then)."""
    quiet(True, monkeypatch)
    from app import trend as T
    qa, s, played = bench("trend", {"by": "By hand", "what": "Volume", "fft": 8192, "level": 0.0, "range": 42})
    n = [0]

    def pause(text, info):
        n[0] += 1
        if n[0] == 3:
            qa.transport.before["IN R"] = gain_for(40.4, 0.0)
        return str(n[0])
    raw = E.ACQUIRE["trend"](E.Ctx(qa, s, pause=pause))
    hand = raw.meta["hand"]
    assert hand["labels"] == ["1", "2"] and hand["stopped"] and hand["held"].startswith("Reading 3 at 0 dBV would put about ")
    assert hand["held"].endswith("Nothing louder than the quiet first reading was played for this reading.")
    r = T.analyse(raw, s)
    assert r["stopped"] == "cancelled" and any("Ended before reading 3, which was not played: Reading 3 at 0 dBV" in k["text"]
                                               for k in r["checks"])


# -- rule 5: the quiet reading is part of the run -------------------------------------------------------------------------

def test_nothing_plays_without_a_confirmed_hookup(tmp_path, monkeypatch):
    from app.controller import ApiError, Controller
    from app.store import Store
    quiet(True, monkeypatch)
    ctl = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    ctl.new_project("Q")
    try:
        ctl.connect()
        played = QT.traced(ctl.qa.transport)
        ctl.patch_settings({"wf": {"source": "The analyzer"}})
        for meas in ("gen", "trend", "wf"):
            with pytest.raises(ApiError) as e:
                ctl.run(meas)
            assert e.value.code == "hookup_not_confirmed"
        assert not played
    finally:
        ctl.shutdown()


def test_the_ceiling_is_asked_before_the_quiet_reading_plays(monkeypatch):
    from qa403.errors import AboveCeiling
    quiet(True, monkeypatch)
    qa, s, played = bench("gen", {"duration": 1.0, "fft": 8192, "level": -10.0})
    qa.arm(-20.0, output="unbalanced", channels="LR")
    with pytest.raises(AboveCeiling):
        run(qa, s, "gen")
    assert not played


def test_a_dac_as_the_source_plays_no_quiet_reading(monkeypatch):
    from app import dacsource
    quiet(True, monkeypatch)
    calls = []
    monkeypatch.setattr(E, "quiet_first", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(dacsource, "acquire", lambda ctx, meas: "digital")
    qa, s, played = bench("trend", {"duration": 2.0, "level": -10.0},
                          patch={"dac": {"source": "Test files", "player": "This computer"}})
    assert E.ACQUIRE["trend"](E.Ctx(qa, s)) == "digital" and not calls and not played


def test_stop_and_a_driver_error_during_the_quiet_reading(monkeypatch):
    from qa403.errors import NotArmed
    quiet(True, monkeypatch)
    qa, s, played = bench("gen", {"duration": 1.0, "fft": 8192, "level": -10.0})
    stop = [False]
    wave = qa.record_waveform

    def stopping(*a, **k):
        r = wave(*a, **k)
        stop[0] = True
        return r
    qa.record_waveform = stopping
    with pytest.raises(E.Cancelled):
        E.ACQUIRE["gen"](E.Ctx(qa, s, should_stop=lambda: stop[0]))
    assert loudest(played) == -50.0
    qa, s, played = bench("gen", {"duration": 1.0, "fft": 8192, "level": -10.0})

    def failing(*a, **k):
        raise NotArmed("The outputs were disarmed while the tone played: the rest of it was not sent.")
    qa.record_waveform = failing
    with pytest.raises(NotArmed):
        run(qa, s, "gen")


def test_a_repeat_and_a_sequence_step_each_take_their_own(tmp_path, monkeypatch):
    from app.controller import Controller
    from app.store import Store
    quiet(True, monkeypatch)
    calls = []
    real = E.quiet_first
    monkeypatch.setattr(E, "quiet_first", lambda *a, **k: (calls.append(a[1]), real(*a, **k))[1])
    ctl = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    ctl.new_project("Q")
    try:
        ctl.connect()
        ctl.patch_settings({"gen": {"duration": 1.0, "fft": 8192, "level": -20.0}, "analyzer": {"settle": 0.1}})
        ctl.qa.settle_s = 0.0
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
        rid = ctl.save_recipe({"name": "Two", "steps": [{"meas": "gen", "name": "One"}, {"meas": "gen", "name": "Two"}]},
                              None, "replace")["id"]
        j = ctl.wait_job(ctl.run_recipe(rid, show=False, every=False)["id"], 120)
        assert j["state"] == "done" and len(calls) == 2, (j.get("error"), calls)
        job = ctl.repeat("gen")
        import time
        t = time.monotonic() + 60
        while len(calls) < 4 and time.monotonic() < t:
            time.sleep(0.05)
        ctl.outputs_off()
        ctl.wait_job(job["id"], 60)
        assert len(calls) >= 4
    finally:
        ctl.shutdown()


def test_the_quiet_reading_enters_nothing_saved_as_reached(monkeypatch):
    """What the inputs reached in the quiet first reading is not what the run reached: the driver's count is put back."""
    quiet(True, monkeypatch)
    qa, s, played = bench("gen", {"duration": 1.0, "fft": 8192, "level": -10.0}, before={"IN R": 20.0})
    qa.reach_reset()
    loop = np.sin(2 * np.pi * 1000 * np.arange(8192) / 48000) * math.sqrt(2) * 10 ** (-10 / 20)
    E.quiet_first(E.Ctx(qa, s), "the Signal generator at −10 dBV", -10.0, "LR", [E.loop_piece(loop, loop, 48000, short=True)])
    assert played and qa.reach_summary() == {}


# -- closing round ---------------------------------------------------------------------------------------------------------

def test_a_loop_the_driver_refuses_as_too_short_plays_nothing(monkeypatch):
    """A 12 kHz burst at 48 kHz, one cycle on in two, on a fixed range: an eight-frame loop, which the driver refuses
    to stream with nothing played. The quiet first reading plays nothing either, and the run ends in the same words."""
    g = {"duration": 1.0, "fft": 8192, "level": 0.0, "signal": "Burst", "freq": 12000.0, "on": 1, "period": 2, "range": 18}
    ends = []
    for on in (False, True):
        quiet(on, monkeypatch)
        qa, s, played = bench("gen", g)
        sent = QT.traced(qa.transport)
        with pytest.raises(Exception) as e:
            run(qa, s, "gen")
        assert sent == [] and all(k == "live" for k, *_ in played), (sent, played)
        ends.append((type(e.value), str(e.value)))
    assert ends[0] == ends[1]


@pytest.mark.parametrize("spoil", ["labelled 96 kHz", "rate not a number", "on another range"])
@pytest.mark.parametrize("page", sorted(PAGES))
def test_a_recording_s_own_description_is_checked(page, spoil, monkeypatch):
    """A recording of the quiet first reading whose sample rate is not the rate the analyzer plays at, or not finite,
    or whose input range is not the top one, is not a reading (a 48 kHz recording of 3 kHz labelled 96 kHz is fitted at
    the wrong frequency, and what the signal put there is counted once, unscaled)."""
    quiet(True, monkeypatch)
    meas, g, _, _ = PAGES[page]
    qa, s, played = bench(meas, {**g, "level": -10.0})
    wave = qa.record_waveform

    def spoilt(n, left=None, right=None, **kw):
        rec = wave(n, left=left, right=right, **kw)
        if spoil == "on another range":
            return dataclasses.replace(rec, input_range=36)
        return dataclasses.replace(rec, fs={"labelled 96 kHz": 96000, "rate not a number": float("nan")}[spoil])
    qa.record_waveform = spoilt
    with pytest.raises(E.MeasureError) as e:
        run(qa, s, meas)
    assert str(e.value).startswith("Timbrescope could not measure the level at IN ") and str(e.value).endswith(QUIETEST)
    assert loudest(played) == -50.0


def test_a_reading_by_hand_whose_first_quiet_pass_trips_the_driver_s_stop_is_held_at_once(monkeypatch):
    """Data logging by hand, range Auto (two quiet passes: the reading's frequency and the automatic range's): before
    reading 3 the gain is turned up so far that the first quiet pass itself reads 41 V and the driver disarms. The
    reading is held there, the run ends as Stop would, the two readings saved; no second pass is tried."""
    quiet(True, monkeypatch)
    qa, s, played = bench("trend", {"by": "By hand", "what": "Volume", "fft": 32768, "level": 0.0, "range": "Auto"})
    n = [0]

    def pause(text, info):
        n[0] += 1
        if n[0] == 3:
            qa.transport.before["IN R"] = gain_for(41.0, -40.0)
            played.clear()
        return str(n[0])
    raw = E.ACQUIRE["trend"](E.Ctx(qa, s, pause=pause))
    hand = raw.meta["hand"]
    assert hand["labels"] == ["1", "2"] and hand["stopped"] and hand["held"].startswith("Reading 3 at 0 dBV would put about ")
    assert said(hand["held"])[0] == "R" and said(hand["held"])[1] > 4000
    assert [lv for _, lv, _, _ in played if lv is not None] == [-40.0]


def test_a_signal_read_by_its_peak_charges_the_background_it_can_hide(tmp_path, monkeypatch):
    """A six-second 375 Hz WAVE file (read in parts, by its peak) that puts 41 V on IN R at the full level, and 40 mV
    of 1125 Hz interference at IN R, phased to oppose each crest: the quiet reading peaks at 0.370 V, which predicted
    37.04 V for 40.96 V. The silent reading's 40 mV is charged beside it, so the run is refused."""
    quiet(True, monkeypatch)
    figs = figures(monkeypatch)
    fs = 48000
    t = np.arange(6 * fs) / fs
    f = wav(tmp_path / "375.wav", 0.999 * np.sin(2 * np.pi * 375 * t), 0.999 * np.sin(2 * np.pi * 375 * t))
    g = {"duration": 1.0, "fft": 8192, "level": 0.0, "signal": "File", "file": f, "range": 42}
    qa, s, played = bench("gen", g, before={"IN R": gain_for(41.0, 0.0)}, latency=0,
                          extra={"IN R": lambda tt: 0.040 * np.sin(2 * np.pi * 1125 * tt)})
    with pytest.raises(E.MeasureError) as e:
        run(qa, s, "gen")
    assert said(e.value)[0] == "R" and figs[-1]["R"] >= 40.96
    assert loudest(played) == -40.0


def delayed(v, frames):
    """v delayed by `frames` (any fraction), the frames before it silent: band-limited, through the frequency domain."""
    m = 1 << int(math.ceil(math.log2(len(v) + frames + 256)))
    k = np.fft.rfftfreq(m)
    return np.fft.irfft(np.fft.rfft(v, m) * np.exp(-2j * np.pi * k * frames), m)[:len(v)]


class Canceller(Bench):
    """A linear path to IN R that adds an inverted copy of the signal `late` seconds later (a whole number of the
    tone's periods: in the steady state the two cancel, and only the first and last `late` seconds pass)."""
    late = 0.0

    def _at_input(self, v, name, fs, *a, **kw):
        if name == "IN R" and self.late:
            v = v - delayed(v, self.late * fs)
        return super()._at_input(v, name, fs, *a, **kw)


def test_a_path_that_cancels_in_the_steady_state_is_charged_its_start_and_end(monkeypatch):
    """3 kHz through a path that adds an inverted copy 20 ms late: the fitted window reads nothing in every quarter, but
    the first 20 ms pass 0.45 V at the quiet level. 45 V at the full level is refused."""
    quiet(True, monkeypatch)
    figs = figures(monkeypatch)
    g = {"duration": 1.0, "fft": 8192, "level": 0.0, "freq": 3000.0, "range": 42}
    f = E.signals.bin_centred(3000.0, 48000, 8192)
    Canceller.late = round(0.020 * f) / f
    try:
        qa, s, played = bench("gen", g, before={"IN R": gain_for(45.0, 0.0)}, cls=Canceller)
        with pytest.raises(E.MeasureError) as e:
            run(qa, s, "gen")
    finally:
        Canceller.late = 0.0
    assert said(e.value)[0] == "R" and figs[-1]["R"] >= 45.0
    assert loudest(played) == -40.0


@pytest.mark.parametrize("device", ["unity", "amplifier", "20 ms late", "116 ms late", "20 Hz tone"])
def test_an_ordinary_device_does_not_trip_the_guard_on_the_start_and_end(device, monkeypatch):
    """39.6 V peak on IN R at the full level, through a plain path, an amplifier (34 dB of the device's own gain), a
    delay within the stated time, or at 20 Hz: played, the figure at the true peak or a little above it."""
    quiet(True, monkeypatch)
    figs = figures(monkeypatch)
    g = {"duration": 1.0, "fft": 8192, "level": 0.0, "range": 42}
    kw = {"before": {"IN R": gain_for(39.6, 0.0)}}
    if device == "amplifier":
        g["level"] = -34.0
        kw = {"before": {"IN R": gain_for(39.6, 0.0)}, "dut_gain_db": 34.0}
    elif device.endswith("late"):
        kw["latency"] = {"20 ms late": 960, "116 ms late": 5568}[device]
    elif device == "20 Hz tone":
        g["freq"] = 20.0
    qa, s, played = bench("gen", g, **kw)
    run(qa, s, "gen")
    assert loudest(played) == g["level"]
    assert 39.6 <= figs[-1]["R"] < 39.6 + 0.1, figs


@pytest.mark.parametrize("volts,refused", [(41.0, True), (39.0, False)])
def test_a_device_62_ms_late_is_read_from_its_settled_part(volts, refused, monkeypatch):
    """The device answers 62.5 ms late, within the stated time now: the reading starts after it has settled. 0.41 V at
    the quiet level is refused at 41 V; 0.39 V plays."""
    quiet(True, monkeypatch)
    figs = figures(monkeypatch)
    qa, s, played = bench("gen", PAGES["gen"][1], before={"IN R": gain_for(volts, 0.0)}, latency=3000)
    if refused:
        with pytest.raises(E.MeasureError) as e:
            run(qa, s, "gen")
        assert said(e.value)[0] == "R"
    else:
        run(qa, s, "gen")
        assert loudest(played) == 0.0
    assert volts <= figs[-1]["R"] < volts + 0.1


def test_a_residual_larger_than_the_fitted_lines_is_read_longer(monkeypatch):
    """10 V at 46.875 Hz on IN R with 1 V peak of 60 Hz hum: in 8192 frames the hum leaks into the tone's bins and the
    figure passed 50 V (103.8 V). The reading is taken again longer, as an unsettled one is, until it would no longer
    refuse the run (13.6 V at 16384 frames), and the run plays."""
    quiet(True, monkeypatch)
    figs = figures(monkeypatch)
    g = {"duration": 1.0, "fft": 8192, "level": 0.0, "freq": 46.875, "range": 42}
    qa, s, played = bench("gen", g, before={"IN R": gain_for(10.0, 0.0)}, extra=hum(1.0, 60.0))
    run(qa, s, "gen")
    assert loudest(played) == 0.0 and 11.0 <= figs[-1]["R"] < 14.0, figs
