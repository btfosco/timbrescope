"""Readings over time: the logger against the simulated analyzer (which streams faster than real time)."""
import time

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from app import trend as TR
from app.controller import Controller
from app.readings import readings_rows
from app.store import Store
from qa403 import QA403
from qa403.fake import FakeAnalyzer


def bench(**kw):
    qa = QA403(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw), relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    return qa


def test_a_tone_logged_over_time():
    qa = bench()
    s = ST.validate_patch(ST.defaults(), {"trend": {"duration": 6.0, "fft": 8192, "level": -10.0}})
    raw = TR.acquire(E.Ctx(qa, s))
    r = TR.analyse(raw, s)
    step = 8192 / 48000
    assert set(raw.arrays) == {"t"} | {c + k for c in "LR" for k in list(TR.KEYS) + ["glitches"]}          # readings only, no audio
    assert r["points"] == len(r["graph"]["t"]) >= 30 and r["duration"] == pytest.approx(6.0, abs=2 * step)
    assert np.allclose(np.diff(r["graph"]["t"]), step, atol=1.1e-3)                       # every block, none missed
    L = r["channels"]["L"]
    assert L["level"]["first"] == pytest.approx(-10.0, abs=0.05) and L["level"]["span"] < 0.01 and abs(L["level"]["drift"]) < 0.01
    assert L["thdn"]["max"] < -70 and L["hz"]["mean"] == pytest.approx(r["freq"], abs=0.01) and L["hz"]["span"] < 0.01
    rows = readings_rows("trend", r)
    assert rows[0][:2] == ["Readings", str(r["points"])] and rows[1][0] == "  over" and rows[1][2] == ""      # one figure a row, the label the same every run
    assert any(row[0] == "RMS level, largest jump" for row in rows)
    # a reading every two seconds
    s = ST.validate_patch(s, {"trend": {"every": 2}})
    r = TR.analyse(TR.acquire(E.Ctx(qa, s)), s)
    assert 3 <= r["points"] <= 5 and min(np.diff(r["graph"]["t"])) >= 2.0 - 1.1e-3
    pytest.importorskip("matplotlib")
    from app import plots
    for view in ("level", "thdn", "hz", "dc"):
        assert plots.render_png("trend", r, s, view=view, width=500, height=260)[:4] == b"\x89PNG"


def test_listening_reads_level_and_frequency_but_no_distortion():
    qa = bench()
    s = ST.validate_patch(ST.defaults(), {"trend": {"signal": "Listen", "duration": 3.0, "fft": 8192}})
    assert not E.needs_tone("trend", s)
    r = TR.analyse(TR.acquire(E.Ctx(qa, s)), s)
    L = r["channels"]["L"]
    assert L["listening"] and L["thdn"] is None and L["level"]["mean"] < -90 and all(v is None for v in r["graph"]["L"]["thdn"])
    with pytest.raises(E.MeasureError):
        TR.acquire(E.Ctx(qa, ST.validate_patch(s, {"trend": {"duration": 86400.0, "every": 0}})))     # too many readings


def test_stopping_early_keeps_the_readings(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    try:
        c.new_project("Test")
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
        c.patch_settings({"trend": {"duration": 1800.0, "fft": 8192, "level": -10.0}})
        job = c.run("trend")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and c.job_info(job["id"])["progress"].get("k", 0) < 5:
            time.sleep(0.005)
        c.cancel_job(job["id"])
        j = c.wait_job(job["id"], 60)
        assert j["state"] == "cancelled" and len(j["runIds"]) == 1 and not c.status()["armed"]
        r = c.results("trend")["results"]
        assert r["stopped"] == "cancelled" and 2 <= r["points"] < 20000 and any("Stopped early" in x["text"] for x in r["checks"])
        j = c.wait_job(c.run("thd")["id"], 60)                      # the analyzer is free again afterwards
        assert j["state"] == "done"
    finally:
        c.shutdown()


def test_the_trends_level_is_through_the_weighting():
    """A55: the weighting reached only THD+N and SNR; Listen + A read 60 Hz hum as if unweighted."""
    from app import trend as T
    fs, n = 48000, 16384
    t = np.arange(n) / fs
    hum = 3e-4 * np.sin(2 * np.pi * 60.0 * t) + 1e-6 * np.random.default_rng(1).standard_normal(n)
    flat = T._read(hum, fs, None, 20.0, 20000.0, "hann", "none")["level"]
    a = T._read(hum, fs, None, 20.0, 20000.0, "hann", "A")["level"]
    assert flat == pytest.approx(20 * np.log10(3e-4 / np.sqrt(2)), abs=0.3) and a < flat - 24       # A-weighting takes 26 dB off 60 Hz


def test_every_block_is_read_and_aggregated_per_interval_and_places_parse_units():
    """A119: one block per interval was read, the rest dropped; A120: '1,000 ohm' read as 1.0, '2k2' as 2."""
    from app import trend as T
    assert T.hand_places(["470 ohm", "1,000 ohm", "2,200 ohm", "10,000 ohm"]) == [470.0, 1000.0, 2200.0, 10000.0]
    assert T.hand_places(["470R", "1k", "2k2", "10k"]) == [470.0, 1000.0, 2200.0, 10000.0]
    assert T.hand_places(["1,5 V", "2,2 V"]) == [1.5, 2.2]
    assert T.hand_places(["4R7", "1M5"]) == [4.7, 1.5e6]


def test_the_channel_not_played_has_no_thd_and_no_drift_in_the_summary():
    """Tone on the left only: the right read THD+N +24 to +30 dB against its largest noise bin, and its noise's drift
    entered the summary's level as '0.00 / +0.19 dB'."""
    qa = bench()
    s = ST.validate_patch(ST.defaults(), {"trend": {"duration": 3.0, "fft": 8192, "level": -10.0}, "path": {"chan": "Left"}})
    r = TR.analyse(TR.acquire(E.Ctx(qa, s)), s)
    assert r["channelsPlayed"] == "L" and r["channels"]["L"]["thdn"]["max"] < -70
    assert r["channels"]["R"]["thdn"] is None and r["channels"]["R"]["thd"] is None and r["channels"]["R"]["level"] is not None
    assert all(v is None for v in r["graph"]["R"]["thdn"])
    rows = {row[0]: row for row in readings_rows("trend", r)}
    assert rows["THD+N, highest"][2] == "—" and rows["RMS level, first"][2] != "—"
    assert " · IN L level " in r["summary"] and " / " not in r["summary"].split(" dB from first")[0]


def test_the_channel_not_played_reads_no_tone_of_its_own():
    """Tone on the left only: the right's 'largest tone' was the left's crosstalk at -144 dBV, read from noise, and its
    Frequency rows said it wandered 987 to 1016 Hz; it has no tone of its own, so no frequency and no fundamental."""
    qa = bench()
    s = ST.validate_patch(ST.defaults(), {"trend": {"duration": 3.0, "fft": 8192, "level": -10.0}, "path": {"chan": "Left"}})
    r = TR.analyse(TR.acquire(E.Ctx(qa, s)), s)
    L, R = r["channels"]["L"], r["channels"]["R"]
    assert L["hz"]["mean"] == pytest.approx(r["freq"], abs=0.01) and L["fund"]["mean"] == pytest.approx(-10.0, abs=0.05)
    assert R["hz"] is None and R["fund"] is None and R["level"] is not None and R["listening"]
    assert all(v is None for v in r["graph"]["R"]["hz"]) and all(v is None for v in r["graph"]["R"]["fund"])
    rows = {row[0]: row for row in readings_rows("trend", r)}
    assert rows["Frequency, span"][1] != "—" and rows["Frequency, span"][2] == "—"
    # listening only, a tone from outside is still the largest tone there is: its frequency is read on both
    s = ST.validate_patch(s, {"trend": {"signal": "Listen"}})
    r = TR.analyse(TR.acquire(E.Ctx(qa, s)), s)
    assert r["channels"]["R"]["hz"] is not None and r["channels"]["L"]["hz"] is not None


def test_a_stream_that_passes_the_inputs_limit_ends_the_run_saying_why():
    # safety2-6: the device's gain rises 20 dB a few readings in (a volume control turned up), and +30 dBV, 44.7 V peak,
    # reaches the inputs on their +42 dBV range: the stream silences its outputs and the run ends there, saying why
    qa = bench(dut_gain_db=20.0)
    fake = qa.transport
    s = ST.validate_patch(ST.defaults(), {"trend": {"duration": 6.0, "fft": 8192, "level": -10.0, "range": 42}})
    seen = []

    def point(p):
        seen.append(p)
        if len(seen) == 3:
            fake.dut_gain = 10 ** (40 / 20)
    with pytest.raises(E.MeasureError) as e:
        TR.acquire(E.Ctx(qa, s, point=point))
    import re
    words = str(e.value)
    peaks = [float(v) for v in re.findall(r"IN [LR] (?:read )?([\d.]+) V peak", words)]
    assert words.startswith("IN ") and words.endswith("more than the 40 V peak this app lets the analyzer's inputs take: "
                                                     "the outputs were silenced.")
    assert len(peaks) == 2 and min(peaks) > 44.0, words           # 44.7 V steady; the step itself rings higher
    assert not qa.armed and qa.input_over is not None and qa._live is None and len(seen) < 10


def _clean_run(every, seed, duration=60.0, **fake):
    qa = bench(seed=seed, **fake)
    s = ST.validate_patch(ST.defaults(), {"trend": {"signal": "Tone", "freq": 1000.0, "level": -10.0, "duration": duration,
                                                    "every": every, "fft": 8192, "range": 6}})
    return TR.analyse(TR.acquire(E.Ctx(qa, s)), s)


def test_an_intervals_thd_is_gated_for_all_its_blocks():
    """time2-25: an interval's THD is the worst of its blocks, each read with the gate for one: on a straight cable a
    reading every 10 s gave a THD figure 7 times in 7. The gate is now shared over the interval's blocks."""
    for seed in (7, 8, 9):
        r = _clean_run(10, seed)
        L = r["channels"]["L"]["thd"]
        assert all(v is None for v in r["graph"]["L"]["thd"]), seed          # no harmonic: no THD figure
        assert L["belowFloor"] == r["points"] and L["max"] is None
    # a reading every block keeps its gate at 0.1 % a reading
    figures = readings = 0
    for seed in (7, 8, 9):
        r = _clean_run(0, seed, duration=20.0)
        figures += sum(v is not None for v in r["graph"]["L"]["thd"])
        readings += r["points"]
        assert r["channels"]["L"]["thd"]["belowFloor"] + sum(v is not None for v in r["graph"]["L"]["thd"]) == r["points"]
    assert figures <= 2 and readings > 300
    # a real harmonic is still read, in every reading
    r = _clean_run(10, 7, distortion=(0.0, 2.2e-3))
    thd = r["graph"]["L"]["thd"]
    each = _clean_run(0, 7, duration=3.0, distortion=(0.0, 2.2e-3))["graph"]["L"]["thd"]      # the same H3, block by block
    assert all(v is not None for v in each) and -81 < np.mean(each) < -78
    assert all(v is not None for v in thd) and np.allclose(thd, np.mean(each), atol=0.2), thd
    assert r["channels"]["L"]["thd"]["belowFloor"] == 0


def test_thd_with_nothing_above_the_floor_is_counted():
    """time2-26: a reading with nothing above the floor was stored as NaN and never counted (belowFloor always 0)."""
    fs, n = 48000, 8192
    rng = np.random.default_rng(4)
    f0 = 1001.953125
    t = np.arange(n) / fs
    cols = {c + k: [] for c in "LR" for k in TR.KEYS}
    for i in range(12):
        x = 0.3 * np.sin(2 * np.pi * f0 * t) + rng.normal(0, 3e-6, n)
        if i % 12 in (0, 2, 5, 8, 11):                  # five readings with a real second harmonic at -80 dB
            x = x + 3e-5 * np.sin(2 * np.pi * 2 * f0 * t)
        r = TR._read(x, fs, f0, 20.0, 20000.0, "hann", "none")
        for c in "LR":
            for k in TR.KEYS:
                cols[c + k].append(r[k])
    assert sum(np.isneginf(cols["Lthd"])) == 7 and not np.isnan(cols["Lthd"]).any()
    arrays = {"t": np.arange(12) * n / fs}
    arrays.update({k: np.asarray(v, dtype=float) for k, v in cols.items()})
    raw = E.Raw("trend", fs, arrays, {"signal": "Tone", "f": f0, "dbv": -10.0, "channels": "LR", "fft": n, "every": 0.0, "duration": 2.0,
                                      "input_range": 6, "overloaded": 0, "cancelled": False, "band": [20.0, 20000.0], "weighting": "None",
                                      "window": "Hann", "out_wiring": "x", "in_wiring": "x", "load_ohms": 0.0})
    res = TR.analyse(raw, ST.defaults())
    st = res["channels"]["L"]["thd"]
    assert st["belowFloor"] == 7 and st["first"] == pytest.approx(-80.0, abs=0.2)
    assert sum(v is not None for v in res["graph"]["L"]["thd"]) == 5          # the rest are None in the series (and the CSV)
    rows = readings_rows("trend", res)
    assert ["THD, readings below the floor", "7", "7"] in rows
