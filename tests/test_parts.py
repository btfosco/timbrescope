"""The bench's own parts: a load's power rating and a divider's limit cap what a run may reach, and a parts list
keeps them."""
import math
import re

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from qa403.fake import FakeAnalyzer


def settings(**groups):
    s = ST.defaults()
    for g, kv in groups.items():
        s[g].update(kv)
    return s


def test_the_rating_becomes_a_limit_at_the_output():
    s = settings(session={"dut": "device", "device": "Amp", "load": 8.0})
    assert E.parts_limit(s) == (None, "") and E.input_limit_dbv(s) == pytest.approx(E.INPUT_LIMIT_DBV)
    s["session"]["loadWatts"] = 50.0                                # 50 W into 8 ohms is 20 V RMS, +26.02 dBV
    lim, why = E.parts_limit(s)
    assert lim == pytest.approx(26.02, abs=0.01) and "50 W" in why and "8 Ω" in why and "20 V RMS" in why
    assert E.input_limit_dbv(s) == pytest.approx(26.02, abs=0.01)
    s["session"]["loadWatts"] = 5000.0                              # a rating beyond what the inputs take changes nothing
    assert E.input_limit_dbv(s) == pytest.approx(E.INPUT_LIMIT_DBV)
    s["session"]["loadWatts"] = 50.0
    s["path"].update(extL=-20.0, extR=-20.0, extMaxV=10.0)          # a divider that takes 10 V comes first
    lim, why = E.parts_limit(s)
    assert lim == pytest.approx(20.0) and "divider" in why and E.input_limit_dbv(s) == pytest.approx(20.0)
    s["path"].update(extL=0.0, extR=0.0)                            # no divider in the path: its limit is nobody's
    assert E.parts_limit(s)[0] == pytest.approx(26.02, abs=0.01)
    s["session"]["dut"] = "none"
    assert E.parts_limit(s) == (None, "")
    # one level asked for beyond the rating is refused before anything plays; a sweep is not (it stops short by itself)
    s = settings(session={"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 5.0}, thd={"drive": "Output watts", "outW": 10.0},
                 tvl={"drive": "Output watts", "fromW": 0.1, "toW": 100.0})
    assert "more than the 5 W the 8 Ω load is rated for" in E.drive_problem("thd", s) and "Nothing was played" in E.drive_problem("thd", s)
    s["thd"]["outW"] = 4.0
    assert E.drive_problem("thd", s) is None
    assert "rated" not in (E.drive_problem("tvl", s) or "")
    # after a run: the highest level read, on any channel or step, against the rating
    res = {"channels": {"L": {"level": 16.5}, "R": {"level": 10.0}}}                # 6.7 V, 5.6 W into 8 ohms
    chk = E.parts_checks(res, s)
    assert len(chk) == 1 and chk[0]["level"] == "bad" and "5.58" in chk[0]["text"] and "rated for" in chk[0]["text"]
    assert E.parts_checks({"channels": {"L": {"level": 15.9}}}, s) == []            # 4.9 W: inside
    assert E.parts_checks({"steps": [{"L": {"level": 3.0}, "R": None}, {"L": {"level": 17.0}}]}, s)


def controller(tmp_path, **fake_kw):
    make = lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw)
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False, fake_factory=make)
    c.new_project("Parts")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    return c


def confirm(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the test")


def test_a_level_sweep_stops_short_of_the_load_s_rating(tmp_path):
    c = controller(tmp_path, dut_gain_db=20.0)                       # a device with 20 dB of gain
    c.patch_settings({"session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 2.0},
                      "tvl": {"drive": "Generator", "from": -30.0, "to": -6.0, "step": 2.0, "fft": 8192, "stopAt": "Off"}})
    assert "rated for 2 W (4 V RMS across it: a level set at the output beyond that is refused, a sweep or a search stops before a step that would pass it or once one has" in " ".join(c.hookup_info()["checks"])
    confirm(c)
    j = c.wait_job(c.run("tvl")["id"], 120)
    assert j["state"] == "done", j
    r = c.results("tvl")["results"]
    top = max(st["L"]["level"] for st in r["steps"] if st.get("L"))
    assert top <= 10 * math.log10(2.0 * 8.0) + 0.05 and r["stopped"] and len(r["steps"]) < 13      # 2 W into 8 ohms: 4 V, +12.04 dBV
    assert "set by the 2 W the 8 Ω load is rated for" in r["stopped"], r["stopped"]                 # the stop names its limit
    assert not any("rated for" in k["text"] and r["stopped"] not in k["text"] for k in r["checks"])  # it never went past it
    # with no rating the same sweep runs to its end, 14 dB of output higher
    c.patch_settings({"session": {"loadWatts": 0.0}})
    confirm(c)
    j = c.wait_job(c.run("tvl")["id"], 120)
    r2 = c.results("tvl")["results"]
    assert len(r2["steps"]) == 13 and max(st["L"]["level"] for st in r2["steps"]) > top + 1.5
    # a single level over the rating says so afterwards (a generator level can't be refused beforehand: the gain isn't known)
    c.patch_settings({"session": {"loadWatts": 0.5}, "thd": {"drive": "Generator", "level": -10.0, "fft": 8192, "xtalk": "Off"}})
    confirm(c)
    j = c.wait_job(c.run("thd")["id"], 60)
    chk = [k for k in c.results("thd")["results"]["checks"] if "rated for" in k["text"]]
    assert j["state"] == "done" and len(chk) == 1 and chk[0]["level"] == "bad" and "W into the 8 Ω load at its loudest: more than the 0.5 W" in chk[0]["text"]
    assert "fifth of a second" not in chk[0]["text"]      # safety-f04-b7-1: an 8192 block is 0.17 s, read whole
    # and one set at the output is refused before anything plays
    c.patch_settings({"thd": {"drive": "Output watts", "outW": 1.0}})
    confirm(c)
    with pytest.raises(ApiError) as e:
        c.run("thd")
    assert e.value.code == "drive_unmet" and "rated for" in str(e.value)


def test_the_rating_check_reads_a_level_over_time_and_a_clipped_run():
    s = settings(session={"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 1.0})      # 2.83 V, +9.03 dBV
    # a reading over time gives its level as a dict: its highest is what the load saw
    chk = E.parts_checks({"channels": {"L": {"level": {"first": 5.0, "max": 13.0, "min": 5.0}}}}, s)
    assert len(chk) == 1 and chk[0]["level"] == "bad" and "4.467 V RMS" in chk[0]["text"]
    assert E.parts_checks({"channels": {"L": {"level": {"max": 8.0}}}}, s) == []
    # the recordings' level where the results give none, and a clipped recording can't clear the load
    assert E.parts_checks({"channels": {"L": {"vpp": 18.0}}}, s, raw_top=18.6)[0]["level"] == "bad"
    w = E.parts_checks({"overloaded": True, "channels": {}}, s, raw_top=8.7)
    assert len(w) == 1 and w[0]["level"] == "warn" and "isn't known" in w[0]["text"] and "at least 2.723 V RMS" in w[0]["text"]
    # a square or triangle set at the output: refused by its RMS
    s["wave"].update(drive="Output volts", shape="Square", outVpp=7.0)                          # 3.5 V RMS
    assert "a square of 3.5 V RMS, more than the 1 W" in E.drive_problem("wave", s)
    s["wave"].update(shape="Triangle")                                                          # 2.02 V RMS
    assert E.drive_problem("wave", s) is None
    s["wave"].update(drive="Generator")
    assert E.drive_problem("wave", s) is None


def test_runs_at_a_generator_level_past_the_rating_say_so_or_stop(tmp_path):
    """The hookup check's promise: a level set at the output past the load's rating is refused, and one set at the
    generator that passes it is shown in red after the run (Frequency response, Square & triangle), or stops the run
    (Level over time), where these used to end done with nothing said, or play past the rating as asked."""
    c = controller(tmp_path, dut_gain_db=20.0)
    c.patch_settings({"session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 1.0},     # 2.83 V RMS
                      "fr": {"level": -6.0, "range": 18}, "wave": {"vpp": 1.0, "fft": 16384, "avg": 1},
                      "trend": {"signal": "Tone", "by": "Time", "level": -6.0, "duration": 2.0, "fft": 8192}})
    confirm(c)
    for m in ("fr", "wave"):                                           # -6 dBV and 1 V peak to peak: about 4 and 5 V RMS out
        j = c.wait_job(c.run(m)["id"], 120)
        bad = [k["text"] for k in c.results(m)["results"]["checks"] if k["level"] == "bad" and "rated for" in k["text"]]
        assert j["state"] == "done" and len(bad) == 1 and "more than the 1 W the 8 Ω load is rated for" in bad[0], (m, bad)
    j = c.wait_job(c.run("trend")["id"], 120)
    assert j["state"] == "failed" and "The first reading put at least 4.681 V RMS (+13.4 dBV) (the reading overloaded the input, so it reads low)" in j["error"] and "rated for" in j["error"], j
    c.patch_settings({"wave": {"drive": "Output volts", "outVpp": 16.0}})
    confirm(c)
    with pytest.raises(ApiError) as e:
        c.run("wave")
    assert e.value.code == "drive_unmet" and "a square of 8 V RMS" in str(e.value)


def test_the_rating_check_reads_crosstalk_s_and_imd_s_recordings_as_rms():
    """Crosstalk's recordings (by the output driven, then the input) carry the level its results don't give, and IMD's
    level, the sine's with the same peak, isn't what the load takes: its recordings' RMS is read instead (a multitone
    was flagged at 1.06 W that put 0.14 W into the load, and DIM's square passed the rating by 0.5 dB unflagged)."""
    s = settings(session={"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 0.395})   # 1.778 V, +5.0 dBV
    fs = 48000
    t = np.arange(fs) / fs
    sine = lambda v: v * math.sqrt(2) * np.sin(2 * np.pi * 1000 * t)                         # v V RMS
    quiet = np.zeros(fs)
    xt = E.Raw("xtalk", fs, {"stim": sine(10.0), "LL": sine(4.455), "LR": quiet, "RL": quiet, "RR": sine(4.455)})
    assert E.raw_top_dbv(xt) == pytest.approx(20 * math.log10(4.455), abs=0.01)             # the stimulus is not read
    chk = E.parts_checks({"meas": "xtalk", "channels": {"L": {"worst": None}}}, s, E.raw_top_dbv(xt))
    assert len(chk) == 1 and chk[0]["level"] == "bad" and "4.455 V RMS" in chk[0]["text"]
    # a multitone of 1.06 V RMS whose peak is a 2.9 V sine's: inside the rating
    imd = E.Raw("imd", fs, {"L": np.stack([sine(1.056)]), "R": np.stack([sine(1.056)]), "fL": np.stack([sine(9.0)])})
    res = {"meas": "imd", "channels": {"L": {"level": 9.26}, "R": {"level": 9.26}}, "steps": [{"L": {"level": 9.26}}]}
    assert E.raw_top_dbv(imd) == pytest.approx(20 * math.log10(1.056), abs=0.01)
    assert E.parts_checks(res, s, E.raw_top_dbv(imd)) == []
    # DIM: a level 0.1 dB inside the rating, an RMS 0.6 dB over it
    dim = E.Raw("imd", fs, {"L": np.stack([sine(1.897)]), "R": np.stack([sine(1.897)])})
    chk = E.parts_checks({"meas": "imd", "channels": {"L": {"level": 5.06}}}, s, E.raw_top_dbv(dim))
    assert len(chk) == 1 and chk[0]["level"] == "bad" and "1.897 V RMS" in chk[0]["text"]


def rated_amp(tmp_path, **pages):
    """A device with 20 dB of gain into 8 Ω rated for 1 W (2.83 V RMS, +9.03 dBV), the hookup confirmed."""
    c = controller(tmp_path, dut_gain_db=20.0)
    c.patch_settings(dict({"session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 1.0}}, **pages))
    confirm(c)
    return c


def sweeps_played(monkeypatch):
    """The input range and whether it clipped, of every recording a run plays through record_waveform (a sweep)."""
    import qa403.analyzer as A
    played, orig = [], A.QA403.record_waveform

    def rw(self, n, *a, **k):
        rec = orig(self, n, *a, **k)
        played.append((rec.input_range, bool(rec.overloaded)))
        return rec
    monkeypatch.setattr(A.QA403, "record_waveform", rw)
    return played


def test_crosstalk_by_sweep_past_the_rating_stops_before_any_sweep(tmp_path, monkeypatch):
    """Crosstalk by sweep at a generator level that drives the load past its rating, on Auto: a short tone on each output
    finds the level before any sweep, and the run stops there with the level the device put out. It found its range by
    sweeping, three full sweeps at 2.5 W into a load rated for 1 W while the input clipped, and stopped saying the
    clipped recording's level as the output's."""
    played = sweeps_played(monkeypatch)
    c = rated_amp(tmp_path, xtalk={"method": "Sweep", "level": -6.0})
    j = c.wait_job(c.run("xtalk")["id"], 300)
    assert j["state"] == "failed" and "The tone at 1 kHz on the left output put" in j["error"], j
    assert float(re.search(r"V RMS \(\+([0-9.]+) dBV\)", j["error"]).group(1)) == pytest.approx(14.0, abs=0.15), j["error"]   # +14 dBV out
    assert "more than the 1 W the 8 Ω load is rated for" in j["error"] and "rather than sweep either output" in j["error"]
    assert played == [], played                                     # no sweep played
    # with the rating raised the same sweep runs through on the range the tone found, one sweep each way, nothing clipped
    c.patch_settings({"session": {"loadWatts": 5.0}})
    confirm(c)
    j = c.wait_job(c.run("xtalk")["id"], 300)
    r = c.results("xtalk")["results"]
    assert j["state"] == "done" and not any("rated for" in k["text"] for k in r["checks"]), j
    assert played == [(18, False), (18, False)] and r["overloaded"] is False, played


def test_crosstalk_by_sweep_that_clipped_stops_where_the_rating_holds_the_level(tmp_path, monkeypatch):
    """A sweep that clipped read less than the output put out: on a pinned range, where the load's rating holds the
    level, the run stops after the left sweep saying the level isn't known (it played both, 2.5 W into a load rated for
    1 W, and ended done with nothing said of the rating); past the limit it says "at least" what it read (it said the
    clipped reading as what the device put out); on Auto a sweep that clips after the tone is not played again."""
    played = sweeps_played(monkeypatch)
    c = rated_amp(tmp_path, xtalk={"method": "Sweep", "level": -6.0, "range": 0})
    j = c.wait_job(c.run("xtalk")["id"], 300)
    assert j["state"] == "failed" and "The sweep on the left output clipped the input on its +0 dBV range" in j["error"], j
    assert "isn't known (at least" in j["error"] and "whether it stayed within the 1 W the 8 Ω load is rated for" in j["error"]
    assert "can't be told" in j["error"] and "rather than sweep the right output too" in j["error"], j["error"]
    assert played == [(0, True)], played
    # past the limit as clipped: a reading of at least that much
    played.clear()
    c.patch_settings({"session": {"loadWatts": 0.2}, "xtalk": {"range": 6}})       # 1.26 V RMS; the +6 dBV range reads ~2.7 V
    confirm(c)
    j = c.wait_job(c.run("xtalk")["id"], 300)
    assert j["state"] == "failed" and "The sweep on the left output put at least" in j["error"], j
    assert "more than the 0.2 W the 8 Ω load is rated for" in j["error"] and played == [(6, True)], (j, played)
    # Auto, where the sweep clips on the range the tone found (a device with more gain away from 1 kHz): not swept again
    from app import xtalk as X
    monkeypatch.setattr(X, "_probe_range", lambda ctx, lv: 0)
    played.clear()
    c.patch_settings({"session": {"loadWatts": 5.0}, "xtalk": {"range": "Auto"}})
    confirm(c)
    j = c.wait_job(c.run("xtalk")["id"], 300)
    assert j["state"] == "failed" and "clipped the input on its +0 dBV range" in j["error"], j
    assert "rather than sweep it again on a higher input range" in j["error"] and played == [(0, True)], (j, played)


def test_crosstalk_and_imd_that_clipped_say_the_level_isn_t_known(tmp_path):
    """Crosstalk and IMD gave no `overloaded`, so a run whose input clipped said nothing of the load's rating: IMD on a
    pinned 0 dBV range put about 1.2 W into a load rated for 1 W and said only that the input clipped."""
    c = rated_amp(tmp_path, imd={"mode": "Single", "std": "CCIF", "level": -6.0, "range": 0})
    j = c.wait_job(c.run("imd")["id"], 300)
    r = c.results("imd")["results"]
    assert j["state"] == "done" and r["overloaded"] is True, j
    assert any(k["level"] == "warn" and "isn't known" in k["text"] and "1 W the 8 Ω load is rated for" in k["text"]
               and "can't be told" in k["text"] for k in r["checks"]), r["checks"]
    # crosstalk with no rating, where only the right output's sweep (the last) clips on the pinned range: both are read,
    # and the result says the input clipped (where the left one clips the run stops there: the test below)
    c = controller(tmp_path / "hot", dut_gain_db=20.0, dut_in=HotterRight())
    c.patch_settings({"session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 0.0},
                      "xtalk": {"method": "Sweep", "level": -20.0, "range": 6}})
    confirm(c)
    j = c.wait_job(c.run("xtalk")["id"], 300)
    r = c.results("xtalk")["results"]
    assert j["state"] == "done" and r["overloaded"] is True and any("clipped" in k["text"] for k in r["checks"]), j


class HotterRight:
    """A device whose right channel has 12 dB more gain than its left (FakeAnalyzer's dut_in)."""
    def apply(self, v, fs, delay, key):
        return v * 4.0 if key == "in IN R" else v


def recordings_played(monkeypatch):
    """(frames, input range, clipped) of every recording a run plays through record_waveform."""
    import qa403.analyzer as A
    played, orig = [], A.QA403.record_waveform

    def rw(self, n, *a, **k):
        rec = orig(self, n, *a, **k)
        played.append((int(n), rec.input_range, bool(rec.overloaded)))
        return rec
    monkeypatch.setattr(A.QA403, "record_waveform", rw)
    return played


def test_a_sweep_that_clipped_where_the_inputs_limit_holds_plays_nothing_more_at_that_level(tmp_path, monkeypatch):
    """gate-b6-n1: Crosstalk by sweep on a pinned 0 dBV range with no rating, or one above the +29 dBV the analyzer's
    inputs take, played both sweeps at a level not known once the left one clipped (it could pass the 40 V peak the app
    drives the inputs to) and only warned after; it stops at the clipped sweep now, as where a rating holds the level.
    On Auto a sweep that clips on the range the tone found climbed a range at a time, each a full sweep at a level not
    known (0, +6 and +12 dBV): it is played once more on +42 dBV, which reads it, then both on the range it needs."""
    played = sweeps_played(monkeypatch)
    for watts in (0.0, 200.0):
        c = controller(tmp_path / f"w{watts:g}", dut_gain_db=20.0)
        c.patch_settings({"session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": watts},
                          "xtalk": {"method": "Sweep", "level": -6.0, "range": 0}})
        confirm(c)
        played.clear()
        j = c.wait_job(c.run("xtalk")["id"], 300)
        assert j["state"] == "failed" and played == [(0, True)], (watts, j, played)
        assert "The sweep on the left output clipped the input on its +0 dBV range" in j["error"], j["error"]
        assert ("whether it stayed within the +29.0 dBV there that the analyzer's inputs allow can't be told" in j["error"]
                and "rather than sweep the right output too" in j["error"]), j["error"]
    from app import xtalk as X
    monkeypatch.setattr(X, "_probe_range", lambda ctx, lv: 0)        # a sweep hotter away from 1 kHz than the tone
    c.patch_settings({"xtalk": {"range": "Auto"}})
    confirm(c)
    played.clear()
    j = c.wait_job(c.run("xtalk")["id"], 300)
    r = c.results("xtalk")["results"]
    assert j["state"] == "done" and r["overloaded"] is False, j
    assert played == [(0, True), (42, False), (18, False), (18, False)], played


def test_a_response_on_auto_finds_its_range_from_a_short_piece_and_never_climbs_at_a_level_not_known(tmp_path, monkeypatch):
    """gate-b6-n1: Frequency response by Chirp or Noise on Auto at the generator's level took its range from the level
    with no gain, and played the whole sweep again a range at a time up while it clipped (0, +6, +12 dBV), each at a
    level not known; a pinned range played every sweep to average after one that clipped. Now a short piece on +42 dBV
    finds the range, a clip after all is read again once on +42 dBV, and a pinned clip stops before the next sweep."""
    played = recordings_played(monkeypatch)
    c = controller(tmp_path, dut_gain_db=20.0)
    c.patch_settings({"session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 0.0},
                      "fr": {"method": "Chirp", "level": -6.0, "range": "Auto", "len": 131072}})
    confirm(c)
    j = c.wait_job(c.run("fr")["id"], 300)
    assert j["state"] == "done" and c.results("fr")["results"]["overloaded"] is False, j
    assert [p[1:] for p in played] == [(42, False), (18, False)] and played[0][0] < played[1][0] == 131072, played
    for method in ("Chirp", "Noise"):
        played.clear()
        c.patch_settings({"fr": {"method": method}})
        confirm(c)
        with monkeypatch.context() as m:
            m.setattr(E, "_fr_probe_range", lambda *a: 0)            # a stimulus hotter than its short piece read
            j = c.wait_job(c.run("fr")["id"], 300)
        assert j["state"] == "done" and c.results("fr")["results"]["overloaded"] is False, (method, j)
        assert [p[1:] for p in played] == [(0, True), (42, False), (18, False)], (method, played)
    played.clear()
    c.patch_settings({"fr": {"method": "Chirp", "range": 0, "sweeps": 4}})
    confirm(c)
    j = c.wait_job(c.run("fr")["id"], 300)
    assert j["state"] == "failed" and [p[1:] for p in played] == [(0, True)], (j, played)
    assert "Sweep 1 of 4 clipped the input on its +0 dBV range" in j["error"] and "rather than sweep again" in j["error"], j["error"]


class _Shaped:
    """A device on OUT L with a response of its own (FakeAnalyzer's jig: IN L and IN R both read its output)."""

    def __init__(self, response):
        self.response = response

    def apply_l(self, v, fs):
        n = len(v)
        size = 1 << int(np.ceil(np.log2(2 * n)))
        f = np.fft.rfftfreq(size, 1 / fs)
        return np.fft.irfft(np.fft.rfft(v, size) * self.response(f), size)[:n]

    apply = apply_l


def _peaked(f, f0=60.0, q=8.0, db=12.0):
    s = 1j * np.asarray(f) / f0
    return (s * s + s * 10 ** (db / 20) / q + 1) / (s * s + s / q + 1)


def shaped_run(tmp_path, monkeypatch, response, fr, watts):
    """A Frequency response on Auto at the generator's level, left channel, through a 20 dB device shaped by
    `response` (None: flat) into 8 ohm rated `watts`; Periodic noise drawn the same each time. (job, [(frames, range,
    top dBV at IN L)] of every recording, the parts checks)."""
    import functools
    import qa403.analyzer as A
    from qa403 import signals
    monkeypatch.setattr(signals, "periodic_noise", functools.partial(signals.periodic_noise, seed=0))
    played, orig = [], A.QA403.record_waveform

    def rw(self, n, *a, **k):
        rec = orig(self, n, *a, **k)
        played.append((int(n), rec.input_range, round(E.recorded_top_dbv([rec.left], self.sample_rate), 2)))
        return rec
    monkeypatch.setattr(A.QA403, "record_waveform", rw)
    c = controller(tmp_path, dut_gain_db=20.0, **({"jig": _Shaped(response)} if response else {}))
    try:
        c.patch_settings({"path": {"chan": "Left"}, "session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": watts},
                          "fr": dict({"range": "Auto"}, **fr)})
        confirm(c)
        j = c.wait_job(c.run("fr")["id"], 300)
        checks = c.results("fr")["results"]["checks"] if j["state"] == "done" else []
        return j, played, [k for k in checks if "rated for" in k["text"]]
    finally:
        c.shutdown()


def test_a_noise_response_on_auto_stops_before_the_whole_where_the_whole_would_pass_the_rating(tmp_path, monkeypatch):
    """gate-b7-block: the short piece played to find the range was plain noise even for Periodic noise, which reads
    about 3 dB more RMS at the same peaks: +10.3 dBV passed a +11.3 dBV limit (1.7 W into 8 ohm) and the whole then
    played 11 s at +13.4 dBV, 2.7 W, said only in red after. The piece is a stretch of the very noise now, and stops it.
    Through a device with a sharp peak in its response (12 dB at 60 Hz) the piece reads 0.8 dB under the whole: what
    the whole puts out is worked out from it, and stops it there too."""
    j, played, _ = shaped_run(tmp_path / "flat", monkeypatch, None, {"method": "Noise", "periodic": "Periodic", "level": 0.0}, 1.7)
    assert j["state"] == "failed" and [p[:2] for p in played] == [(32768, 42)], (j, played)
    assert j["error"].startswith("A short piece of the noise put 4.") and "more than the 1.7 W" in j["error"], j["error"]
    j, played, red = shaped_run(tmp_path / "flat3", monkeypatch, None, {"method": "Noise", "periodic": "Periodic", "level": 0.0}, 3.0)
    assert j["state"] == "done" and len(played) == 2 and red == [] and played[0][2] >= played[1][2] - 0.1, (played, red)
    j, played, _ = shaped_run(tmp_path / "plain", monkeypatch, None, {"method": "Noise", "periodic": "Random", "level": 0.0}, 1.0)
    assert j["state"] == "failed" and len(played) == 1 and "A short piece of the noise" in j["error"], (j, played)
    # the device's peak: the piece reads under the limit, the whole over it
    j, played, red = shaped_run(tmp_path / "peak", monkeypatch, _peaked, {"method": "Noise", "periodic": "Periodic", "level": 0.0}, 100.0)
    (_, _, piece), (_, _, whole) = played
    assert j["state"] == "done" and whole - piece > 0.5, played
    lim = 10 * math.log10(0.9 * 8.0)                     # 0.9 W: +8.57 dBV, between the two
    assert piece < lim + 0.1 < whole
    j, played, _ = shaped_run(tmp_path / "peak09", monkeypatch, _peaked, {"method": "Noise", "periodic": "Periodic", "level": 0.0}, 0.9)
    assert j["state"] == "failed" and len(played) == 1, (j, played)
    assert re.search(r"the whole noise, worked out from what the device made of it, would put 2\.8\d* V RMS \(\+9\.0 dBV\) there, more "
                     r"than the 0\.9 W the 8 Ω load is rated for", j["error"]), j["error"]


def test_a_chirp_on_auto_stops_before_the_whole_where_the_whole_would_pass_the_rating(tmp_path, monkeypatch):
    """gate-b7-block: a Chirp shaped as the inverse of RIAA, its short sweep read +13.9 dBV, under a 5.6 W rating
    (+16.5 dBV into 8 ohm), and the whole then played 11 s at about +19 dBV: the short sweep crosses each frequency too
    quickly to read what the whole will. What the whole puts out is worked out from it now. A phono stage undoes the
    shape: its flat output is worked out as flat, and a rating it stays inside lets it play. A sharp peak in the
    device's response rings up less in the short sweep (3 dB less, Q 8 at 60 Hz); it is worked out too."""
    from qa403 import measure as Mq
    chirp = {"method": "Chirp", "level": -21.0, "emph": "RIAA inv", "len": 524288}
    j, played, _ = shaped_run(tmp_path / "flat", monkeypatch, None, chirp, 5.6)
    assert j["state"] == "failed" and len(played) == 1 and played[0][2] < 16.5, (j, played)
    assert re.search(r"A short sweep at the run's level put \d\.\d+ V RMS at the device's output; the whole sweep, worked out from what "
                     r"the device made of it, would put 9\.\d+ V RMS \(\+19\.\d dBV\) there, more than the 5\.6 W", j["error"]), j["error"]
    j, played, red = shaped_run(tmp_path / "flat11", monkeypatch, None, chirp, 11.0)          # +19.4 dBV: it plays, and stays inside
    assert j["state"] == "done" and len(played) == 2 and red == [] and 19.0 < played[1][2] < 19.5, (j, played, red)
    # a phono stage: RIAA playback after 20 dB, its output flat at about -7 dBV (the jig takes one leg of OUT L)
    riaa = lambda f: Mq.riaa_complex(f)                                                    # noqa: E731
    j, played, red = shaped_run(tmp_path / "phono", monkeypatch, riaa, chirp, 0.028)        # -6.5 dBV
    assert j["state"] == "done" and len(played) == 2 and red == [] and played[1][2] < -6.5 + 0.1, (j, played, red)
    j, played, _ = shaped_run(tmp_path / "phono2", monkeypatch, riaa, chirp, 0.0222)        # -7.5 dBV: the whole is past it
    assert j["state"] == "failed" and len(played) == 1, (j, played)
    # a sharp peak in the response, a flat sweep: the piece reads 3 dB under the whole's +5.3 dBV
    flat = {"method": "Chirp", "level": -20.0, "emph": "None", "len": 524288}
    j, played, red = shaped_run(tmp_path / "peak", monkeypatch, _peaked, flat, 100.0)
    assert j["state"] == "done" and played[1][2] - played[0][2] > 2.5, played
    j, played, _ = shaped_run(tmp_path / "peak2", monkeypatch, _peaked, flat, 0.35)         # +4.5 dBV
    assert j["state"] == "failed" and len(played) == 1 and "the whole sweep, worked out" in j["error"], (j, played)


def test_a_stop_during_a_run_reads_the_level_as_the_check_after_it_does():
    """gate-b7-n5: the stops during a run read plain tenths of a second laid end to end, the check after it Hann
    windows of a fifth of a second a quarter apart. A loud tenth of a second across two of the plain ones read 3 dB
    under itself and played on, though the check after the run said it went past the rating; both read one figure now."""
    from types import SimpleNamespace
    from qa403.analyzer import top_rms
    fs = 48000
    t = np.arange(fs) / fs
    x = np.where((t >= 0.05) & (t < 0.15), math.sqrt(2) * np.sin(2 * np.pi * 1000 * t), 0.0)    # 1 V RMS for 0.1 s
    read = 20 * math.log10(top_rms(x, fs))
    assert E.recorded_top_dbv([x], fs) == pytest.approx(read, abs=1e-9) and -1.0 < read < -0.5
    s = settings(session={"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 0.08})     # 0.8 V, -1.94 dBV
    lim = E.input_limit_dbv(s)
    assert read > lim + 0.1
    bad = E.parts_checks({"meas": "fr"}, s, None, {"L": {"rmsDbv": read, "peakV": 1.5}})
    assert len(bad) == 1 and bad[0]["level"] == "bad", bad
    rec = SimpleNamespace(left=x, right=np.zeros_like(x), overloaded=False, input_range=6)
    with pytest.raises(E.MeasureError, match=r"The sweep put 9\d\d\.\d mV RMS \(−0\.\d dBV\) at the device's output, more than the 0\.08 W"):
        E.stop_past_or_clipped(s, rec, fs, "The sweep", "sweep again")


def test_a_square_that_clips_on_auto_is_read_again_on_the_top_range(tmp_path, monkeypatch):
    """gate-b6-n1: Square & triangle on Auto played the whole recording again a range at a time up after one clipped,
    each at a level not known; it is read again once on +42 dBV, then played on the range its peak needs."""
    import sys
    from app import wave as WV
    played = recordings_played(monkeypatch)
    real, first = WV.SW.auto_range, []

    # (0.41.0: Square & triangle picks its range from the peak at the analyzer's inputs, by qa403.sweep.auto_range, no
    # longer by engine.auto_range, which adds the gain before the inputs again: the hook follows it; what is asserted
    # is as it was)
    def auto(dbv, *a, **kw):                 # the range from the probe too low: the square's peak passed what it read
        if sys._getframe(1).f_code.co_name == "acquire" and not first:
            first.append(dbv)
            return 0
        return real(dbv, *a, **kw)
    monkeypatch.setattr(WV.SW, "auto_range", auto)
    c = controller(tmp_path, dut_gain_db=20.0)
    c.patch_settings({"session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 0.0},
                      "wave": {"shape": "Square", "freq": 1000.0, "vpp": 0.5, "range": "Auto"}})
    confirm(c)
    j = c.wait_job(c.run("wave")["id"], 300)
    assert j["state"] == "done" and c.results("wave")["results"].get("overloaded") is not True, j
    assert first and [p[1:] for p in played][1:] == [(0, True), (42, False), (12, False)], played
    # where the load's rating holds the level, the clip stops the run there, as it can't be told it stayed within it
    played.clear()
    first.clear()
    c.patch_settings({"session": {"loadWatts": 5.0}})
    confirm(c)
    j = c.wait_job(c.run("wave")["id"], 300)
    assert j["state"] == "failed" and [p[1:] for p in played][1:] == [(0, True)], (j, played)
    assert "The square wave clipped the input on its +0 dBV range" in j["error"] and "5 W the 8 Ω load is rated for" in j["error"], j["error"]


def test_an_imd_sweep_stopped_by_the_rating_names_the_rating_s_level(tmp_path):
    """IMD against frequency stopped by the load's rating (+9.0 dBV) said "above the +29.0 dBV this sweep may reach"."""
    c = rated_amp(tmp_path, imd={"mode": "Frequency", "std": "CCIF", "level": -6.0, "range": 18})
    j = c.wait_job(c.run("imd")["id"], 300)
    r = c.results("imd")["results"]
    # the pair's RMS against the rating: a CCIF pair is 3.01 dB under its level, peak as a sine
    assert j["state"] == "done" and r["stopped"] and re.search(r"an RMS of about \+(\d+\.\d) dBV on the inputs \(\+(\d+\.\d) dBV peak as a "
                                                               r"sine\), above the \+9\.0 dBV this sweep may reach there", r["stopped"]), r["stopped"]
    rms, peak = (float(x) for x in re.search(r"about \+(\d+\.\d) dBV.*?\(\+(\d+\.\d) dBV", r["stopped"]).groups())
    assert rms > 9.0 and peak - rms == pytest.approx(3.0, abs=0.3) and "+29.0" not in r["stopped"], r["stopped"]
    # a multitone whose peak is a +10 dBV sine's puts about +1 dBV RMS into the load: inside a 0.395 W rating (+5.0 dBV),
    # where its level read as volts RMS was flagged at about 1.2 W
    c.patch_settings({"session": {"loadWatts": 0.395}, "imd": {"mode": "Single", "std": "Multitone", "level": -10.0}})
    confirm(c)
    j = c.wait_job(c.run("imd")["id"], 300)
    r = c.results("imd")["results"]
    assert j["state"] == "done" and r["channels"]["L"]["level"] > 9.0, (j, r["channels"]["L"]["level"])
    assert not any("rated for" in k["text"] for k in r["checks"]), r["checks"]


def test_a_stepped_frequency_response_stopped_by_the_rating_says_so(tmp_path):
    """A stepped Frequency response the load's rating stopped after its first tone ended done with nothing said."""
    c = rated_amp(tmp_path, fr={"method": "Stepped", "level": -6.0, "range": 18})
    j = c.wait_job(c.run("fr")["id"], 300)
    r = c.results("fr")["results"]
    assert j["state"] == "done" and r.get("stopped") and "this sweep may reach there" in r["stopped"], r.get("stopped")
    assert any(k["level"] == "warn" and k["text"].startswith("The sweep stopped early: " + r["stopped"] + ".")
               and k["text"].endswith(": no flatness is given.") for k in r["checks"])


def test_the_parts_list_is_kept_with_the_app_and_gives_a_listed_load_its_rating(tmp_path):
    c = controller(tmp_path)
    assert c.parts() == {"loads": [], "dividers": []}
    p = c.set_parts({"loads": [{"ohms": 8, "watts": 100}, {"name": "Dale 4R", "ohms": 4, "watts": 50}, {"ohms": 4, "watts": 25}],
                     "dividers": [{"db": -20, "maxV": 100}]})
    assert p["loads"][0] == {"name": "8 Ω, 100 W", "ohms": 8.0, "watts": 100.0} and p["loads"][1]["name"] == "Dale 4R"
    assert p["dividers"] == [{"name": "-20 dB, 100 V", "db": -20.0, "maxV": 100.0}] and c.state()["parts"] == p
    assert c._rating_for(4.0) == 25.0 and c._rating_for(8.0) == 100.0 and c._rating_for(16.0) == 0.0      # the least of those that match
    for bad in ({"loads": [{"ohms": 0}]}, {"loads": [{"ohms": "big"}]}, {"dividers": [{"db": -200}]}, {"loads": ["x"]}, "x"):
        with pytest.raises(ApiError) as e:
            c.set_parts(bad)
        assert e.value.code == "bad_parts"
    c2 = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    assert c2.parts() == p                                           # with the app, not the project


class Jump(FakeAnalyzer):
    """A device whose gain is 10 dB higher from 3 kHz up (a steady linear device per tone, dut_gain_db=10: 0 dB below)."""
    def _process(self, out, delay, started, frames_before, rng):
        from qa403 import protocol as P
        got = self._played(out)
        if got is not None:
            mag, bin_hz, _ = got
            f = (int(np.argmax(mag[1:])) + 1) * bin_hz
            l, r = P.deinterleave_out(out)
            g = 1.0 if f > 3000 else 10 ** (-10 / 20)
            out = P.interleave_out(l * g, r * g)
        return super()._process(out, delay, started, frames_before, rng)


def test_every_block_a_held_sweep_plays_counts_against_the_rating():
    # held at 1 V into 8 ohm rated 0.5 W (2 V): the step after the jump starts at the gain before it, so its first block
    # puts 3.16 V into the load before the output is held. The kept block reads 1 V; the parts check and the sweep's stop
    # read every block.
    from qa403 import QA403
    fake = Jump(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=10.0)
    qa = QA403(fake, relock_s=0, settle_s=0.0)
    qa.connect()
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 0.5, "ceiling": 0.0},
                                          "tvf": {"drive": "Output volts", "outV": 1.0, "regulate": "On", "pts": "Custom",
                                                  "list": "1k, 2k, 4k, 8k", "fft": 8192, "settle": None, "floor": "Off"}})
    qa.arm(E.arm_dbv("tvf", s), output="balanced")
    r = E.ANALYSE["tvf"](E.acquire_tvf(E.Ctx(qa, s)), s)
    assert [round(st["f"], -3) for st in r["steps"]] == [1000.0, 2000.0, 4000.0]          # kept as it read; 8 kHz not played
    # step 3's first block, at the gain before the jump, overloaded the +6 dBV range reading past the 2 V limit already:
    # it isn't played again on a higher range (that would put 3.16 V into the load once more), and the sweep stops there
    assert all(abs(st["L"]["fundamental"]) < 0.2 for st in r["steps"] if not st["overloaded"])   # every block held at 1 V
    assert r["steps"][-1]["overloaded"]
    assert 20 * math.log10(2.0) < r["levelTop"] <= 20 * math.log10(10 ** 0.5) + 0.3     # past 2 V, at most the 3.16 V
    assert "step 3 put at least about" in r["stopped"] and "wasn't played again on a higher one" in r["stopped"]
    bad = [c["text"] for c in r["checks"] if c["level"] == "bad"]
    assert len(bad) == 1 and "The output reached at least 2.5" in bad[0] and "0.5 W" in bad[0] and "reads low" in bad[0]


def test_the_checks_read_what_every_block_of_the_run_reached():
    """A run's meta 'reach' (every block the analyzer read, probes and retakes included) is what the after-run checks
    read: Intermodulation's 'peak as a sine' level (+20 dBV) is not taken for the RMS the load had (+11.2 dBV, 1.67 W),
    a frequency response against the right input doesn't take IN R (the device's input) for the load, and an input
    past the 40 V peak says so whether or not a rating is given. A run kept before reach was: the fields, as before."""
    s = settings(session={"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 5.0})       # 6.32 V, +16.0 dBV
    imd = {"meas": "imd", "channels": {"L": {"level": 20.0}, "R": {"level": 20.0}}}
    reach = {"L": {"rmsDbv": 11.25, "peakV": 14.1}, "R": {"rmsDbv": 11.25, "peakV": 14.1}}
    assert E.parts_checks(imd, s, None, reach) == []
    reach["R"]["rmsDbv"] = 18.32                                                                   # 8.24 V, 8.49 W (SMPTE at 0 dBV)
    chk = E.parts_checks(imd, s, None, reach)
    assert len(chk) == 1 and chk[0]["level"] == "bad" and "The output reached 8.241 V RMS, 8.49 W" in chk[0]["text"], chk
    # a single tone's own level field is not read either where reach is given: the run's every block is
    assert E.parts_checks({"meas": "thd", "channels": {"L": {"level": 17.0}}}, s, None, {"L": {"rmsDbv": 15.0, "peakV": 7.9}}) == []
    fr = {"meas": "fr", "reference": "Right input", "channels": {}}
    assert E.parts_checks(fr, s, None, {"L": {"rmsDbv": 10.0, "peakV": 4.5}, "R": {"rmsDbv": 18.0, "peakV": 11.3}}) == []
    # Output impedance's second load is not the rated one: its results are read, as they were
    assert E.parts_checks({"meas": "zout", "channels": {"L": {"level": 15.0}}}, s, None, {"L": {"rmsDbv": 17.0, "peakV": 10.0}}) == []
    # an input past 40 V peak (no rating needed); within 0.1 dB of it is at it
    none = settings(session={"dut": "device", "device": "Amp", "load": 8.0})
    hot = {"L": {"rmsDbv": 34.0, "peakV": 70.9}, "R": {"rmsDbv": 0.0, "peakV": 40.4}}
    chk = E.parts_checks({"meas": "thd", "channels": {}}, none, None, hot)
    assert len(chk) == 1 and chk[0]["level"] == "bad" and chk[0]["text"].startswith("IN L read 70.9 V peak, more than the 40 V peak"), chk
    assert "(they are rated 40 V RMS and 56 V of peak and DC together): lower the level, or put a divider before them (Signal path)." in chk[0]["text"]
    hot["R"]["peakV"] = 50.0
    assert E.parts_checks({"channels": {}}, none, None, hot)[0]["text"].startswith("IN L and IN R read up to 70.9 V peak")
    # an old run (no reach): the levels in its results, as before
    old = E.parts_checks({"meas": "thd", "channels": {"L": {"level": 17.0}}}, s)
    assert len(old) == 1 and "The output reached 7.079 V RMS" in old[0]["text"]
    assert E.parts_checks({"meas": "thd", "channels": {"L": {"level": 17.0}}}, s, None, {}) == old


def test_a_multitone_held_under_the_load_s_rating_is_not_called_over_it(tmp_path):
    """A multitone at a typed 0 dBV through 24.17 dB into 8 ohm rated 5 W: 5.91 V RMS, 4.37 W, under the rating. The
    check read 6.61 V, 5.46 W 'more than the 5 W', from Hann windows a tenth of a second long; a multitone a little
    over the rating is still called over it, saying the window its figure is from."""
    for gain, over in ((24.17, False), (25.2, True)):
        c = controller(tmp_path / f"g{gain}", dut_gain_db=gain)
        c.patch_settings({"session": {"dut": "device", "device": "Amp", "load": 8.0, "loadWatts": 5.0},
                          "imd": {"std": "Multitone", "level": 0.0, "fft": 32768, "mtExtra": "Off"}})
        confirm(c)
        j = c.wait_job(c.run("imd")["id"], 180)
        bad = [k["text"] for k in c.results("imd")["results"]["checks"] if k["level"] == "bad"]
        assert j["state"] == "done" and bool(bad) == over, (gain, bad)
        if over:
            assert re.match(r"The output reached 6\.[6-9]\d* V RMS, 5\.[5-9]\d* W into the 8 Ω load at its loudest: more than "
                            r"the 5 W", bad[0]), bad
        c.shutdown()


def test_an_input_past_the_40_v_peak_it_may_take_says_so_in_red(tmp_path):
    """A 34 dB amplifier at a typed 0 dBV puts 50 V RMS, 70.9 V peak on the inputs: Level & distortion and Frequency
    response read it as an ordinary result with nothing said, and no load rating given. On a fixed range the run is one
    block, kept as read though the outputs stop after it (on Auto the first look stops the run)."""
    c = controller(tmp_path, dut_gain_db=34.0)
    c.patch_settings({"session": {"dut": "device", "device": "Power amp"},
                      "thd": {"level": 0.0, "fft": 8192, "range": 42, "xtalk": "Off"}, "fr": {"level": 0.0, "len": 65536, "range": 42}})
    for m in ("thd", "fr"):
        confirm(c)
        j = c.wait_job(c.run(m)["id"], 120)
        res = c.results(m)["results"]
        bad = [k["text"] for k in res["checks"] if k["level"] == "bad" and "V peak, more than the 40 V peak" in k["text"]]
        assert j["state"] == "done" and len(bad) == 1, (m, res["checks"])
        assert re.match(r"IN L and IN R read up to 7[01]\.\d V peak", bad[0]), bad
        reach = c.session.raw(c.current[m]).meta["reach"]                    # kept with the run: re-analysis says it too
        assert set(reach) == {"L", "R"} and reach["L"]["peakV"] == pytest.approx(70.9, abs=0.5) and reach["L"]["rmsDbv"] == pytest.approx(34.0, abs=0.1)
    c.patch_settings({"fr": {"smooth": "6"}})                                   # the run on show, worked out again
    assert any("V peak, more than the 40 V peak" in k["text"] for k in c.results("fr")["results"]["checks"])
    c.shutdown()


def test_live_mode_and_the_run_kept_from_it_say_the_load_went_past_its_rating(tmp_path):
    """Live Level & distortion at a typed -6 dBV puts 5 V, 3.1 W into the 8 Ω load rated 1 W: live said nothing, and
    the run Keep saved said nothing until it was analysed again."""
    import time
    c = rated_amp(tmp_path, thd={"level": -6.0, "fft": 8192, "range": "Auto", "xtalk": "Off"})
    c.live_start("thd")
    lv, t0 = None, time.monotonic()
    while time.monotonic() - t0 < 20:
        lv = c.live_latest(0)
        if lv and (lv.get("channels") or {}).get("L", {}).get("level") is not None and lv.get("inputRange", 42) < 42:
            break
        time.sleep(0.1)
    bad = [k["text"] for k in lv["checks"] if k["level"] == "bad" and "rated for" in k["text"]]
    assert len(bad) == 1 and "The output reached 5.0" in bad[0] and "3.1" in bad[0] and "more than the 1 W" in bad[0], lv["checks"]
    kept = c.live_keep()
    c.live_stop()
    saved = [k["text"] for k in c.run_record(kept["id"])["results"]["checks"] if k["level"] == "bad"]
    assert any("rated for" in t for t in saved), saved
    c.shutdown()
