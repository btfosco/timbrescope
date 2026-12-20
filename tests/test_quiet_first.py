"""The quiet first reading (0.45.0, app.idle): four pages play at a generator level with no probe at all (Signal generator,
Data logging's tone, Wow & flutter's own tone, the Impedance page's jig), so nothing told the program how much of it
either input would see. Before the level plays, the same signal plays 40 dB lower with the inputs on the top range,
both inputs are read, and the run is refused where either would pass the 40 V peak line at the full level, or can't
be read. With the check off each page plays exactly what 0.44.0 played; on, the only thing added is the quiet reading.

Simulated analyzer only."""
import dataclasses
import math

import numpy as np
import pytest

from app import engine as E
from app import idle as I
from app import settings as ST
from qa403 import QA403
from qa403.dut import Jig
from tests.idle_bench import Bench

QUIETEST = "Nothing louder than the quiet first reading was played."
JIG = {"session": {"dut": "jig", "device": "R", "rs": 1000}}
JIG_SHARE = 0.4975124      # IN R's share of the generator on a 1 kΩ part behind 1 kΩ, the 100 kΩ input across it


def bench(meas, group, before=None, extra=None, chan="Both", wiring=None, patch=None, **fake_kw):
    """(qa, settings, played): every acquisition as made: (kind, dBV of a tone or of the sine with a waveform's peak,
    the input range, frames); kind "tone" (record), "wave" (record_waveform) or "live" (a stream)."""
    if meas == "imp":
        fake_kw.setdefault("jig", Jig(1000.0, r=1000.0))
        patch = dict(JIG, **(patch or {}))
        chan = "Left"
    fake = Bench(before, extra, wiring=wiring or {"IN L": "OUT L", "IN R": "OUT R"}, **fake_kw)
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
# what 0.44.0's code played for each, acquisition by acquisition (read from its source with the same bench)
MAIN = {
    "gen sine auto": [("wave", -10.0, 42, 8192), ("live", -10.0, 0, 8192)],
    "gen noise 12": [("live", -6.34, 12, 16384)],
    "gen square left": [("wave", -3.0, 42, 8192), ("live", -3.0, 6, 8192)],
    "trend time auto": [("tone", -10.0, 0, 8192), ("tone", -10.0, 0, 8192), ("live", -10.0, 0, 8192)],
    "trend time 18": [("tone", -20.0, 18, 8192), ("live", -20.0, 18, 8192)],
    "trend listen": [("tone", None, 0, 8192), ("tone", None, 0, 8192), ("live", None, 0, 8192)],
    "trend by hand": [("tone", -10.0, 42, 8192), ("tone", -10.0, 0, 8192)] * 3,
    "wf own auto": [("wave", -10.0, 42, 8192), ("live", -10.0, 0, 8192)],
    "wf own swing 24": [("live", -5.0, 24, 8192)],
    "wf outside": [("tone", None, 42, 8192), ("live", None, 0, 8192)],
    "imp auto": [("wave", -6.0, 0, 65536)],
    "imp 6": [("wave", -20.0, 6, 65536)],
}


def scene(name):
    meas, g, kw = SCENES[name]
    return meas, bench(meas, g, **kw)


@pytest.mark.parametrize("name", sorted(SCENES))
def test_with_the_check_off_each_page_plays_as_0_44_0(name, monkeypatch):
    quiet(False, monkeypatch)
    meas, (qa, s, played) = scene(name)
    run(qa, s, meas)
    assert played == MAIN[name]


@pytest.mark.parametrize("name", sorted(SCENES))
def test_the_quiet_first_reading_alone_is_added(name, monkeypatch):
    """Before each level a run plays with no probe: the same signal 40 dB lower on the top range, the rest as 0.44.0; a
    page that plays nothing (Listen, an outside source) plays nothing more. A Data logging run by hand has one before
    each reading: the person may have turned anything up while the outputs were off."""
    quiet(True, monkeypatch)
    meas, (qa, s, played) = scene(name)
    run(qa, s, meas)
    main = MAIN[name]
    level = SCENES[name][1].get("level")
    if name in ("trend listen", "wf outside"):
        assert played == main
        return
    q = [p for p in played if p not in main]
    assert all(k == "wave" and rng == 42 and abs(lv - (loudest(main) - 40.0)) < 0.01 for k, lv, rng, _ in q), played
    if name == "trend by hand":
        assert played == [q[0]] + main[:2] + [q[0]] + main[2:4] + [q[0]] + main[4:]
    else:
        assert played == q[:1] + main and len(q) == 1
    if level is not None and SCENES[name][1].get("signal") not in ("Pink noise",):
        assert abs(q[0][1] - (level - 40.0)) < 0.01


def test_a_steady_signal_takes_a_short_record_any_other_one_whole_loop(monkeypatch):
    quiet(True, monkeypatch)
    for g, frames in (({"signal": "Sine"}, 8192), ({"signal": "Two tones"}, 8192), ({"signal": "AM"}, 8192),
                      ({"signal": "Square"}, 32768), ({"signal": "FM"}, 32768), ({"signal": "White noise"}, 32768),
                      ({"signal": "Burst"}, 49152)):          # (a burst's loop: its period, 1000 cycles of 48 frames)
        qa, s, played = bench("gen", dict({"duration": 1.0, "fft": 32768, "level": -10.0, "range": 18}, **g))
        run(qa, s, "gen")
        assert played[0][0] == "wave" and played[0][3] == frames and played[0][2] == 42, (g, played)


def test_a_level_too_low_to_play_40_db_under_plays_the_generator_s_lowest(monkeypatch):
    quiet(True, monkeypatch)
    qa, s, played = bench("gen", {"duration": 1.0, "fft": 8192, "level": -100.0, "range": 0})
    run(qa, s, "gen")
    assert played[0][:3] == ("wave", -120.0, 42) and played[1][1] == -100.0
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
    assert played[0][1] == -40.0 and loudest(played) == 0.0


@pytest.mark.parametrize("page", sorted(PAGES))
def test_just_under_the_line_plays(page, monkeypatch):
    """39.6 V peak on IN R at the full level: played, and it stayed under the line."""
    quiet(True, monkeypatch)
    meas, g, share, _ = PAGES[page]
    qa, s, played = bench(meas, g, before={"IN R": gain_for(39.6, 0.0, share)})
    run(qa, s, meas)
    assert loudest(played) == 0.0
    assert 39.0 < qa.reach_summary()["R"]["peakV"] < 40.0


@pytest.mark.parametrize("c", "LR")
@pytest.mark.parametrize("page", sorted(PAGES))
def test_just_over_the_line_is_refused(page, c, monkeypatch):
    """40.4 V peak on either input at the full level: refused, naming the input and the figure; nothing louder than the
    quiet first reading played."""
    quiet(True, monkeypatch)
    meas, g, share, what = PAGES[page]
    sh = share if c == "R" else 1.0
    qa, s, played = bench(meas, g, before={"IN " + c: gain_for(40.4, 0.0, sh)})
    with pytest.raises(E.MeasureError) as e:
        run(qa, s, meas)
    got, v = said(e.value)
    assert got == c and 40.3 < v < 40.6, str(e.value)
    off = " OUT R is off, but the signal still reaches IN R." if (meas, c) == ("imp", "R") else ""
    assert str(e.value) == (f"{what} would put about {I.volts(v)} V peak on IN {c}. The limit is 40 V peak.{off} Lower the "
                            f"level, or fit a divider before IN {c} and enter its gain as Probe / preamp gain on the Signal "
                            f"path page. {QUIETEST}")
    assert played == [played[0]] and played[0][1] == -40.0 and played[0][2] == 42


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

@pytest.mark.parametrize("spoil", ["cut short", "not finite", "clipped"])
@pytest.mark.parametrize("page", sorted(PAGES))
def test_a_quiet_reading_that_can_t_be_read_lets_nothing_louder_play(page, spoil, monkeypatch):
    quiet(True, monkeypatch)
    meas, g, _, _ = PAGES[page]
    qa, s, played = bench(meas, {**g, "level": -10.0})
    wave = qa.record_waveform
    first = [True]

    def spoilt(n, left=None, right=None, **kw):
        rec = wave(n, left=left, right=right, **kw)
        if first[0]:
            first[0] = False
            if spoil == "cut short":
                rec = dataclasses.replace(rec, left=rec.left[: n // 2], right=rec.right[: n // 2])
            elif spoil == "not finite":
                r = rec.right.copy()
                r[100] = np.nan
                rec = dataclasses.replace(rec, right=r)
            else:                                        # full scale on the top range
                rec = dataclasses.replace(rec, right=rec.right / np.max(np.abs(rec.right)) * 300.0, overloaded=True)
        return rec
    qa.record_waveform = spoilt
    with pytest.raises(E.MeasureError) as e:
        run(qa, s, meas)
    c = "L" if spoil == "cut short" else "R"
    assert str(e.value) == (f"Timbrescope could not measure the level at IN {c}, so it cannot tell how much the test signal "
                            "would put on that input. " + QUIETEST)
    assert loudest(played) == -50.0 and len(played) == 1


def test_no_recording_at_all_is_not_a_reading():
    assert I.quiet_figure(I.quiet_look(None, [], 1.0), 2.0) == ("L", None)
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
    assert played[1][0] == "wave" and played[1][2] == 42           # (the automatic range's play, after the quiet one)
    qa, s, played = bench("gen", g, before={"IN R": gain_for(40.4, 0.0)})
    with pytest.raises(E.MeasureError) as e:
        run(qa, s, "gen")
    assert said(e.value)[0] == "R" and 40.3 < said(e.value)[1] < 40.8 and len(played) == 1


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
    assert [p[0] for p in played] == ["wave"] * 4 and sum(p[3] for p in played) >= len(x)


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
    assert [lv for _, lv, _, _ in played] == [-40.0, 0.0, 0.0, -40.0]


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
