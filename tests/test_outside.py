"""Sweeps from an outside source (app/outside.py): a record, CD, tape or DAC plays the tones, the analyzer listens,
notices each new tone, records it once steady and reads it as a stepped frequency sweep's step; and the test file
that plays a sweep's tones."""
import io
import wave

import numpy as np
import pytest

from app import engine as E
from app import outside as O
from app import settings as ST

FS = 48000


def tone(f, secs, a=0.3, fs=FS):
    t = np.arange(int(secs * fs)) / fs
    return a * np.sin(2 * np.pi * f * t + 0.3)


def program(freqs, secs=2.0, gap=0.25, a=0.3, fs=FS, tail=7.0):
    parts = [np.zeros(fs // 2)]
    for f in freqs:
        parts += [tone(f, secs, a, fs), np.zeros(int(gap * fs))]
    parts.append(np.zeros(int(tail * fs)))
    return np.concatenate(parts) + np.random.default_rng(0).normal(0, 1e-5, sum(len(p) for p in parts))


def listen(x, need=32768, fs=FS, **kw):
    L = O.Listener(fs, need, **kw)
    B = O.block_size(fs)
    for i in range(0, len(x) - B, B):
        L.feed(x[i:i + B], 0.5 * x[i:i + B])
        if L.ended:
            break
    return L


def test_each_tone_is_heard_once_where_it_is():
    fr = [1000, 20, 25, 31.5, 10000, 20000]
    L = listen(program(fr))
    assert [st["f"] for st in L.steps] == pytest.approx(fr, abs=0.002)                  # to a thousandth of a hertz
    assert all(abs(st["level"] + 13.47) < 0.05 for st in L.steps) and L.ended == "quiet"


def test_tones_back_to_back_and_a_level_change_are_new_tones():
    # no silence between them: a third of an octave apart, then the same frequency 20 dB down
    x = np.concatenate([np.zeros(FS // 2), tone(400, 2.0), tone(500, 2.0), tone(630, 2.0), tone(630, 2.0, 0.03), np.zeros(7 * FS)])
    L = listen(x)
    assert [round(st["f"]) for st in L.steps] == [400, 500, 630, 630] and L.steps[3]["level"] < L.steps[2]["level"] - 19


def test_a_held_tone_is_recorded_once_and_a_glide_or_hum_never():
    held = listen(np.concatenate([tone(1000, 8.0), np.zeros(7 * FS)]))
    assert len(held.steps) == 1
    t = np.arange(6 * FS) / FS
    glide = 0.3 * np.sin(2 * np.pi * (100 * t + 400 * t ** 2 / 2))              # 100 Hz rising 400 Hz a second
    hum = 0.0005 * np.sin(2 * np.pi * 60 * np.arange(8 * FS) / FS)              # -69 dBV: under the silence threshold
    assert listen(glide).steps == [] and listen(hum).steps == []


def test_a_tone_too_short_is_passed_over():
    assert O.least_tone_s(32768, 1, FS) == pytest.approx(1.64, abs=0.01)
    assert listen(program([1000], secs=1.0)).steps == [] and len(listen(program([1000], secs=1.8)).steps) == 1


class _Blk:
    def __init__(self, l, r, rng, over=False):
        self.left, self.right, self.input_range, self.overloaded = l, r, rng, over


class _Live:
    def __init__(self, qa, B):
        self.qa, self.B, self.i = qa, B, 0
        self.stats = type("S", (), {"dropped": 0})()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def set_input_range(self, r):
        self.qa.input_range = r

    def next_block(self, timeout=None):
        x = self.qa.x
        if self.i + self.B > len(x):
            return None
        b = x[self.i:self.i + self.B]
        self.i += self.B
        clip = 10 ** (self.qa.input_range / 20) * 1.414
        return _Blk(np.clip(b, -clip, clip), np.clip(0.5 * b, -clip, clip), self.qa.input_range, bool(np.max(np.abs(b)) > clip))


class _QA:
    sample_rate = FS

    def __init__(self, x):
        self.x, self.input_range = x, 0

    def set_input_range(self, r):
        self.input_range = r

    def live(self, block, queue_blocks=0, **kw):
        assert not kw                                  # nothing plays
        return _Live(self, block)


def test_choosing_an_outside_source_chooses_a_window_that_reads_tones_between_bins():
    s = ST.defaults()
    assert s["tvf"]["win"] == "Hann" and s["tvf"]["fit"] == "Resample"
    # resampled onto bins (the default), Hann reads them as it reads the analyzer's own: kept
    assert ST.validate_patch(s, {"tvf": {"source": "Outside source"}})["tvf"]["win"] == "Hann"
    # read as they are (Its window): a window that leaks is swapped for Kaiser 14
    out = ST.validate_patch(s, {"tvf": {"source": "Outside source", "fit": "Window"}})
    assert out["tvf"]["win"] == "Kaiser 14"
    assert ST.validate_patch(ST.validate_patch(s, {"tvf": {"source": "Outside source"}}), {"tvf": {"fit": "Window"}})["tvf"]["win"] == "Kaiser 14"
    assert ST.validate_patch(s, {"tvf": {"source": "Outside source", "fit": "Window", "win": "Hann"}})["tvf"]["win"] == "Hann"   # named: kept
    bh = ST.validate_patch(s, {"tvf": {"win": "Blackman-Harris", "fit": "Window"}})
    assert ST.validate_patch(bh, {"tvf": {"source": "Outside source"}})["tvf"]["win"] == "Blackman-Harris"          # already fine
    back = ST.validate_patch(out, {"tvf": {"win": "Hann"}})
    assert ST.validate_patch(back, {"tvf": {"listen": 60}})["tvf"]["win"] == "Hann"                                # chosen again: kept


def test_the_sweep_runs_reads_and_is_levelled_against_1_khz():
    s = ST.validate_patch(ST.defaults(), {"tvf": {"source": "Outside source", "range": 6, "floor": "On", "nest": "-20"}})
    assert not E.needs_tone("tvf", s) and E.nest_plan("tvf", s) == [("", {})]
    x = program([1000, 100, 10000], a=0.3)
    raw = E.acquire_tvf(E.Ctx(_QA(x), s))
    assert raw.meta["outside"]["ended"] == "quiet" and raw.meta["dbv"] is None
    r = E.analyse_tvf(raw, s)
    steps = r["steps"]
    assert [round(st["f"]) for st in steps] == [1000, 100, 10000]
    assert all(abs(st["L"]["gain"]) < 0.01 and st["L"]["phase"] is None for st in steps)           # flat, against the 1 kHz tone
    assert abs(steps[0]["R"]["fundamental"] - steps[0]["L"]["fundamental"] + 6.02) < 0.01
    assert r["outside"]["ref"]["hz"] == pytest.approx(1000, abs=0.1) and r["summary"].startswith("3 tones heard")
    assert any("recorded 3 tones" in c["text"] for c in r["checks"])
    assert all(st["L"]["thd"] is None or st["L"]["thd"] < -90 for st in steps)
    assert s["tvf"]["win"] == "Hann" and not any("Kaiser 14" in c["text"] for c in r["checks"])           # resampled: Hann reads it
    assert all(st["L"]["thdn"] < -86 for st in steps)
    assert r["outside"]["fit"] == "Resample" and all(st["fit"]["how"] == "Resampled" for st in steps)        # read by resampling
    r1 = E.analyse_tvf(raw, ST.validate_patch(s, {"tvf": {"win": "Hann"}}))                                  # the window then unused
    assert all(st["L"]["thdn"] < -86 for st in r1["steps"]) and not any("Kaiser 14" in c["text"] for c in r1["checks"])
    r2 = E.analyse_tvf(raw, ST.validate_patch(s, {"tvf": {"win": "Hann", "fit": "Window"}}))                 # through Hann
    assert any("Kaiser 14" in c["text"] for c in r2["checks"])
    # through Hann off the bin the 100 Hz tone's leakage stands over what it leaves: that step reads nothing (it read
    # 10 dB high), the others as resampled; the worst THD+N is of the steps that read
    assert r2["steps"][1]["L"]["thdn"] is None and all(st["L"]["thdn"] < -86 for st in r2["steps"] if st["L"]["thdn"] is not None)
    assert r2["channels"]["L"]["worstThdn"] < -86


def test_auto_range_climbs_when_a_tone_clips(monkeypatch):
    s = ST.validate_patch(ST.defaults(), {"tvf": {"source": "Outside source", "range": "Auto"}})
    qa = _QA(program([1000, 2000], a=3.0, secs=3.0))                         # 2.1 V RMS: clips 0 dBV and +6 dBV
    monkeypatch.setattr(E, "_auto_measure_range", lambda ctx, *a: 0)          # the record wasn't playing at Run
    raw = E.acquire_tvf(E.Ctx(qa, s))
    st = raw.meta["steps"]
    assert [round(x["f"]) for x in st] == [1000, 2000] and all(not x["overloaded"] for x in st) and raw.meta["outside"]["raised"] == [6, 12]


def test_nothing_heard_says_what_to_do():
    s = ST.validate_patch(ST.defaults(), {"tvf": {"source": "Outside source", "range": 0, "listen": 10}})
    with pytest.raises(E.MeasureError, match="No steady tone was heard"):
        E.acquire_tvf(E.Ctx(_QA(np.zeros(12 * FS)), s))


def test_the_test_file_plays_what_the_listener_reads():
    fr = [20, 100, 1000, 10000, 20000]
    x = O.test_tones(fr, 44100, 2.0, 0.5, -6.0)
    assert x.shape[1] == 2 and abs(np.max(np.abs(x)) - 10 ** (-6 / 20)) < 1e-3
    b = O.wav_bytes(x, 44100, 24)
    with wave.open(io.BytesIO(b)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (2, 3, 44100, len(x))
        raw = np.frombuffer(w.readframes(w.getnframes()), dtype=np.uint8).reshape(-1, 3)
    v = (raw[:, 0].astype(np.int32) | (raw[:, 1].astype(np.int32) << 8) | (raw[:, 2].astype(np.int32) << 16))
    v = np.where(v >= 1 << 23, v - (1 << 24), v).reshape(-1, 2)[:, 0] / (2 ** 23 - 1)
    assert np.max(np.abs(v - x[:, 0])) < 3e-7                                  # 24 bits, dithered by a step
    with wave.open(io.BytesIO(O.wav_bytes(x, 44100, 16))) as w:
        assert w.getsampwidth() == 2
    # played at 44.1 kHz into an analyzer at 48 kHz, every tone is heard: resampled here as the DAC and ADC would
    t48 = np.arange(int(len(x) * 48000 / 44100)) / 48000
    y = np.interp(t48, np.arange(len(x)) / 44100, x[:, 0])
    y = np.concatenate([y, np.zeros(6 * FS)])
    assert [round(st["f"]) for st in listen(y).steps] == fr


def test_back_to_back_tones_are_cut_where_the_next_begins():
    """A42: each look covered the last half second, so a step took up to 230 ms of the next tone (THD+N -8.6 dB)."""
    assert listen(program([1000, 1250], secs=1.15, gap=0.0), need=32768).steps == []      # too short for a step (1.64 s): passed over, not misread
    x = program([1000, 1250, 1600], secs=1.7, gap=0.0)                     # tones of 1.7 s with no gap between
    L = listen(x, need=32768)
    assert [round(st["f"]) for st in L.steps] == [1000, 1250, 1600]
    # each step is finished once a whole look after it is still the tone, or cut where the look changed: either way clean
    for st in L.steps:
        seg = st["l"]
        f, share = O.look(seg, FS)
        assert share > 0.99 and abs(f - st["f"]) < 1.0                     # one tone in the step: nothing of the next
        from qa403 import measure as M
        assert M.analyse_tone(seg, FS, st["f"]).thdn_db < -60
    # a tone that goes on: finished once a whole look after the step is still the tone (so 0.5 s later than before)
    held = listen(program([1000], secs=3.0), need=32768)
    assert len(held.steps) == 1 and not held.steps[0]["cut"]
    assert held.steps[0]["start"] + 32768 + int(O.DETECT_S * FS) <= int(3.5 * FS)


def test_an_outside_source_s_csv_and_gain_graph_say_what_each_tone_is_against(tmp_path):
    """Audit reports2-5: nothing is known of the level at the device's input (the analyzer played nothing), so the CSV
    leaves that cell empty, and the level against the tone at 1 kHz is headed so, not "gain"; the report's graph too."""
    import csv
    from app.readings import write_csv
    s = ST.validate_patch(ST.defaults(), {"tvf": {"source": "Outside source", "range": 6, "fft": 32768}})
    raw = E.acquire_tvf(E.Ctx(_QA(program([1000, 100, 10000], a=0.3)), s))
    r = E.analyse_tvf(raw, s)
    write_csv(tmp_path / "o.csv", "tvf", {"id": "r0001", "created": "now", "results": r, "settings": s})
    rows = list(csv.reader(open(tmp_path / "o.csv", encoding="utf-8")))
    k = next(i for i, row in enumerate(rows) if row and row[0] == "step")
    head, steps = rows[k], rows[k + 1:k + 4]
    assert "L level against the tone at 1 kHz dB" in head and "L gain dB" not in head
    i = head.index("generator level dBV")
    assert [row[i] for row in steps] == ["", "", ""]
    pytest.importorskip("matplotlib")
    import matplotlib.pyplot as plt
    from app import plots
    fig, ax = plt.subplots()
    plots.draw(ax, "tvf", r, s, view="gain")
    assert ax.get_ylabel() == "dB against 1 kHz" and ax.get_title(loc="left") == "Stepped frequency sweep · response vs frequency, re the tone at 1 kHz"
    plt.close(fig)
    fig, ax = plt.subplots()
    plots.draw(ax, "tvf", r, s, view="phase")
    assert any("An outside source has no phase" in t.get_text() for t in ax.texts)
    plt.close(fig)
