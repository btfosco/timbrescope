"""Crosstalk against frequency, against a simulated capacitive leak (-80 dB at 1 kHz, rising with a central difference:
6 dB an octave at low frequencies, sin(wT)/(wT) of that higher up)."""
import math
import re

import numpy as np

import pytest

from app import engine as E
from app import settings as ST
from app import xtalk as X
from qa403 import QA403
from qa403 import measure as M
from qa403.fake import FakeAnalyzer


def run(**fake_kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    s["xtalk"].update(pts="1", fft=16384, level=-6.0)
    return X.analyse(X.acquire(E.Ctx(qa, s)), s)


def test_a_capacitive_leak_rises_as_the_simulator_s_central_difference():
    r = run(crosstalk_db_1k=-80.0)
    for d in ("LR", "RL"):
        D = r["directions"][d]
        assert D["at1k"]["db"] == pytest.approx(-80.0, abs=0.3)
        wt = 2 * math.pi * 10000 / 48000                   # the simulator differentiates with a central difference
        assert D["at10k"]["db"] == pytest.approx(-60.0 + 20 * math.log10(math.sin(wt) / wt), abs=0.3)
        assert D["worst"]["hz"] > 5000                         # (the central difference peaks at a quarter of the rate)
    assert re.fullmatch(r"Crosstalk, worst: L→R -\d+\.\d dB at [\d.]+ kHz · R→L -\d+\.\d dB at [\d.]+ kHz", r["summary"])
    v = E.verdict("xtalk", r, {"xtalk": -60.0})
    assert v["metric"] == "Worst crosstalk" and v["pass"]


def test_no_leak_reads_under_the_floor():
    r = run()
    assert all(r["directions"][d]["worst"] is None for d in ("LR", "RL"))
    assert r["directions"]["LR"]["floorBest"] < -120 and re.fullmatch(r"Crosstalk, worst: L→R below the noise \(< -\d+ dB\) · R→L below the noise \(< -\d+ dB\)", r["summary"])


def run_sweep(**fake_kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"xtalk": {"method": "Sweep", "len": 65536, "level": -6.0}})
    raw = X.acquire(E.Ctx(qa, s))
    return raw, X.analyse(raw, s)


def test_crosstalk_from_one_log_sweep_each_way():
    raw, r = run_sweep(crosstalk_db_1k=-80.0)
    assert r["method"] == "Sweep" and set(raw.arrays) == {"stim", "LL", "LR", "RL", "RR"}
    for d in ("LR", "RL"):
        D = r["directions"][d]
        assert len(D["f"]) > 40 and D["f"] == sorted(D["f"])                # a sixth of an octave apart
        assert D["at1k"]["db"] == pytest.approx(-80.0, abs=1.0)
        wt = 2 * math.pi * 10000 / 48000
        assert D["at10k"]["db"] == pytest.approx(-60.0 + 20 * math.log10(math.sin(wt) / wt), abs=1.0)
        assert D["worst"]["hz"] > 5000 and D["floorBest"] < -95
        assert abs(D["driven"][len(D["driven"]) // 2] - (-6.0)) < 0.1       # the driven input reads the level played
    raw, r = run_sweep()
    assert all(r["directions"][d]["worst"] is None for d in ("LR", "RL")) and "below the noise" in r["summary"]


def test_an_input_still_settling_is_not_read_as_crosstalk(monkeypatch):
    # On the bench (11 Nov 2026) the swept method read R to L -83 dB at 31 Hz where tone by tone reads -123 dB: the left
    # input had just been driven, and what the first sweep's onset left in its 0.4 Hz coupling was still dying away.
    # A rest before each sweep helped and didn't cure it (a stream's start leaves its own step), so the settling is
    # fitted and taken out of the recording.
    def low_readings(fit):
        if not fit:
            monkeypatch.setattr(X, "settled", lambda y, fs: np.asarray(y, dtype=float) - np.mean(y))
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, input_coupling_hz=0.4, crosstalk_db_1k=-120.0)
        qa = QA403(fake, relock_s=0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
        monkeypatch.setattr(X, "SWEEP_REST_S", 0.0)
        s = ST.validate_patch(ST.defaults(), {"xtalk": {"method": "Sweep", "level": 0.0}})
        r = X.analyse(X.acquire(E.Ctx(qa, s)), s)
        low = [v for f, v in zip(r["directions"]["RL"]["f"], r["directions"]["RL"]["db"]) if f < 100 and v is not None]
        return low, r["directions"]["RL"]["worst"]["hz"]
    low, rl_hz = low_readings(fit=False)
    assert low and max(low) > -100.0 and rl_hz < 100                     # as it was: a false reading at the bottom
    monkeypatch.undo()
    low, rl_hz = low_readings(fit=True)
    assert not low and rl_hz > 5000                                      # as it is: only the coupling at the top
    # the fit takes out a decaying step and leaves a tone alone
    fs = 48000
    t = np.arange(2 * fs) / fs
    tone = 1e-3 * np.sin(2 * np.pi * 31.5 * t)
    y = X.settled(0.02 * np.exp(-t / 0.47) + 0.004 + tone, fs)
    assert np.sqrt(np.mean((y - tone) ** 2)) < 0.06 * 1e-3 / np.sqrt(2)      # the step gone, the tone within 0.5 dB


def test_a_lone_band_of_the_sweep_is_not_crosstalk(monkeypatch):
    # On the bench one band near the mains frequency now and then stood 11 dB over its floor with nothing either side,
    # and became the "worst" figure, 26 dB over what tone by tone reads there. Bands as the sweep's analysis hands them
    # on: one alone at 56 Hz, and a run of three at the top of the band.
    f = [50.0, 56.0, 63.0, 71.0, 8000.0, 10000.0, 12500.0, 16000.0]
    floor = 1e-12
    victim = [floor, 14 * floor, floor, floor, 2 * floor, 40 * floor, 60 * floor, 90 * floor]      # powers, the floor already off
    need = [11.0, 11.0, 11.0, 11.0, 3.0, 3.0, 3.0, 3.0]
    bands = (f, [1.0] * len(f), victim, [floor] * len(f), need, [1e-12] * len(f), need)     # (the driven input's floor, need alone)
    monkeypatch.setattr(X, "_sweep_directions", lambda raw: {"LR": bands, "RL": bands})
    raw = E.Raw("xtalk", 48000, {"stim": np.zeros(8, dtype=np.float32)},
                {"method": "Sweep", "dbv": 0.0, "drive": None, "f1": 20.0, "f2": 20000.0, "input_range": 6, "overloaded": False,
                 "load_ohms": 0.0, "out_wiring": "balanced", "in_wiring": "balanced", "channels": "LR"})
    d = X.analyse(raw, ST.defaults())["directions"]["LR"]
    assert d["db"][1] is None                                           # 11.5 dB over its floor, alone: not crosstalk
    assert [v is not None for v in d["db"]] == [False, False, False, False, False, True, True, True]
    assert d["worst"]["hz"] == 16000.0 and d["worst"]["db"] == pytest.approx(10 * math.log10(90 * floor), abs=0.01)


def test_the_settling_fit_runs_at_the_full_rate_and_leaves_the_sweep_alone():
    """A37: fitted on every 16th sample with no anti-alias filter, the sweep's content aliased into the slow basis."""
    from qa403 import signals
    fs, n = 48000, 131072
    t = np.arange(n) / fs
    _, sweep = signals.log_sweep(20.0, 20000.0, -40.0, fs, n)
    step = 3e-3 * np.exp(-t / 0.5) + 1e-3                              # an input settling: a 3 mV step dying over half a second
    assert np.max(np.abs(X.settled(step, fs))) < 1e-6                   # the step alone: gone
    out = X.settled(sweep + step, fs)
    assert np.sqrt(np.mean((out - sweep) ** 2)) < 5e-4                 # the sweep kept to within -26 dB of itself (its own low end leans on the slow basis a little)
    tone = 1e-3 * np.sin(2 * np.pi * 31.5 * t)
    kept = X.settled(tone + step, fs)
    assert 20 * np.log10(np.sqrt(np.mean(kept[n // 4:3 * n // 4] ** 2)) / np.sqrt(np.mean(tone[n // 4:3 * n // 4] ** 2))) > -0.5


def test_stepped_tones_are_moved_off_the_mains_and_bounds_carry_the_threshold():
    """A38, A39: a tone on a mains multiple read the device's hum as leak; '<' was the best floor without the threshold."""
    fs, n = 48000, 32768
    pts, moved, _ = E.off_mains([49.8, 100.0, 125.0, 1000.0], fs, n, 50.0)
    assert len(moved) == 2 and moved[0][0] == 49.8 and moved[1][0] == 100.0 and 125.0 in pts and 1000.0 in pts
    assert all(E.mains_hit(f, 50.0, 3 * fs / n) is None for f in pts)
    assert E.off_mains([49.8, 100.0], fs, n, 0.0) == ([49.8, 100.0], [], [])
    r = run()
    for d in ("LR", "RL"):
        D = r["directions"][d]
        assert D["counted"] == 0 and D["worst"] is None and D["boundMax"] is not None
        tests = len(r["directions"]["LR"]["f"]) + len(r["directions"]["RL"]["f"])
        for hz, fl, b in zip(D["f"], D["floor"], D["bound"]):
            # the threshold on the floor, widened for the floor's own scatter
            need, widen = X.need(hz, 48000, 16384, tests), X.allowance(hz, 48000, 16384)
            assert b == pytest.approx(fl + 10 * math.log10((1 + need) * widen), abs=0.11)
        assert D["boundMax"] >= max(x for x in D["floor"] if x is not None) + 5.9
    assert r["channels"]["L"]["under"] == r["directions"]["LR"]["boundMax"]
    # one direction leaking at a few tones: the worst is the worse of the counted leak and the highest uncounted bound
    f = [50.0, 100.0, 1000.0, 10000.0]
    pd = [1.0] * 4
    floor = [1e-7, 1e-7, 1e-13, 1e-13]
    victim = [0.0, 0.0, 1e-8, 1e-8]                                      # -80 dB at 1 and 10 kHz counted; the low tones' bounds -61 dB
    bands = (f, pd, victim, floor, [X.SEEN] * 4, [1e-12] * 4, [X.SEEN] * 4)
    import types
    raw = E.Raw("xtalk", fs, {"stim": np.zeros(8, dtype=np.float32)},
                {"method": "Sweep", "dbv": 0.0, "drive": None, "f1": 20.0, "f2": 20000.0, "input_range": 6, "overloaded": False,
                 "load_ohms": 0.0, "out_wiring": "balanced", "in_wiring": "balanced", "channels": "LR"})
    saved = X._sweep_directions
    X._sweep_directions = lambda raw: {"LR": bands, "RL": (f, pd, [0.0] * 4, floor, [X.SEEN] * 4, [1e-12] * 4, [X.SEEN] * 4)}
    try:
        r2 = X.analyse(raw, ST.defaults())
    finally:
        X._sweep_directions = saved
    # two bands counted at -80 dB, but an uncounted low tone could hold -64 dB: that bound is the worst, and says so
    LR = r2["directions"]["LR"]
    assert LR["counted"] == 2 and LR["worst"]["bound"] and LR["worst"]["db"] == pytest.approx(10 * math.log10(1e-7 * (1 + X.SEEN)), abs=0.1)
    assert "a bound" in r2["summary"] and r2["channels"]["L"]["worstIsBound"]


def test_the_sweeps_low_bands_use_the_long_gate_and_need_follows_the_gamma_tail():
    """A97: the 50 ms gate limited the bottom octave; need's stated rate was off by orders of magnitude."""
    assert X.SEEN == 7.0 and X.SWEEP_GATE_LOW[1] > X.SWEEP_GATE[1]
    raw, r = run_sweep()
    D = r["directions"]["LR"]
    from qa403 import measure as M
    need_lo, need_hi = max(X.SEEN, M.harmonic_gate(2, 0, 1, X.SWEEP_FALSE)), max(X.SEEN, M.harmonic_gate(200, 0, 1, X.SWEEP_FALSE))
    assert need_lo > need_hi >= X.SEEN                                          # fewer independent readings: a higher gate


def test_the_series_top_is_named_for_the_tone_played_and_nothing_counted_reads_less_than_its_bound():
    """F7: ISO's 2/3 octaves play 25 Hz to 16 kHz (anchored on 1 kHz), so the top reading is named for 16 kHz, never an
    'At 20 kHz' dash; F8: with nothing counted the worst is '<' the highest bound, as the summary says."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, crosstalk_db_1k=-80.0)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    s["xtalk"].update(pts="ISO", fft=16384, level=-6.0)
    r = X.analyse(X.acquire(E.Ctx(qa, s)), s)
    assert r["ends"] == {"lo": 25.0, "hi": 16000.0}
    assert len(r["directions"]["LR"]["f"]) == len(E.ISO_POINTS["ISO"]) == 15
    for d in ("LR", "RL"):
        D = r["directions"][d]
        assert D["at20k"] is None and D["atHi"]["db"] == D["db"][-1] is not None and D["atLo"]["hz"] == D["f"][0]
    from app.readings import readings_rows
    by = {row[0]: row[1:] for row in readings_rows("xtalk", r)}
    assert "At 20 kHz, L→R / R→L" not in by and all(re.fullmatch(r"-\d+\.\d dB", v) for v in by["At 16 kHz, L→R / R→L"])
    clean = run()                                                     # nothing counted either way
    assert clean["ends"] == {"lo": 20.0, "hi": 20000.0}               # one per octave: From and To themselves
    by = {row[0]: row[1:] for row in readings_rows("xtalk", clean)}
    assert all(v.startswith("< −".replace("−", "-")) and "below noise floor" in v for v in by["Worst, L→R / R→L"])
    assert "At 20 kHz, L→R / R→L" in by


def test_the_schema_hands_out_the_iso_series_the_server_plays(tmp_path):
    """F7: the window builds its point counts from the server's own series (GET /api/v1/schema isoPoints), not its own."""
    from app.client import Client
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        iso = Client(api_file=tmp_path / "api.json").schema()["isoPoints"]
        assert iso["ISO3"][0] == 20 and iso["ISO3"][-1] == 20000 and len(iso["ISO3"]) == 31
        assert iso["ISO"][0] == 25 and iso["ISO"][-1] == 16000 and len(iso["ISO"]) == 15 and 1000 in iso["ISO"]
        g = dict(ST.defaults()["zout"], pts="ISO", start=20.0, stop=20000.0)
        assert E.step_points(g, "tvf") == [f for f in iso["ISO"] if 20.0 * 0.999 <= f <= 20000.0 * 1.001]
    finally:
        srv.stop()
        ctl.shutdown()


SYN_N = 32768                                                                    # the synthetic records' length (the gate's floor bins)


def _syn_bound(hz, floor, tests=8):
    """An uncounted synthetic tone's bound against a driven 1: its floor with the threshold and the scatter allowance on."""
    return floor * (1 + X.need(hz, 48000, SYN_N, tests)) * X.allowance(hz, 48000, SYN_N)


def _synthetic(monkeypatch, table, f=(316.4, 632.8, 1259.8, 2519.5), lr=None):
    """A stepped result from a table of (power less floor, floor) per (array, tone), so the readings are exact: the
    driven arrays (LL, RR) hold 1, the listening ones (LR, RL) 2."""
    monkeypatch.setattr(X, "_tone", lambda x, hz, fs: table[(int(round(float(x[0]))), hz)])
    arr = lambda k, n: np.full((n, SYN_N), float(k), dtype=np.float32)
    fl = {"L": list(lr if lr is not None else f), "R": list(f)}
    raw = E.Raw("xtalk", 48000, {"LL": arr(1, len(fl["L"])), "LR": arr(2, len(fl["L"])), "RR": arr(1, len(fl["R"])), "RL": arr(2, len(fl["R"]))},
                {"dbv": 0.0, "drive": None, "steps": {c: [{"f": hz, "input_range": 0, "overloaded": False} for hz in fl[c]] for c in "LR"},
                 "load_ohms": 0.0, "out_wiring": "balanced", "in_wiring": "balanced", "channels": "LR", "moved": [],
                 "retaken": [], "retakenDriven": [], "missing": []})
    s = ST.defaults()
    return X.analyse(raw, s)


def test_a_mark_between_a_counted_tone_and_an_uncounted_one_holds_the_counted_reading(monkeypatch):
    """channels-1: 'At 1 kHz' between 632.8 Hz (uncounted, bound -131 dB) and 1259.8 Hz (counted, -126.6 dB) read
    '< -131 dB', the counted tone's own bound, where the leak there was -128 dB: the bound is now the larger of the
    uncounted tone's bound and the counted tone's reading."""
    fl = 1e-14                                                                   # the floor: -140 dB against the driven tone
    table = {(1, hz): (1.0, 1e-20) for hz in (316.4, 632.8, 1259.8, 2519.5)}
    table.update({(2, 316.4): (1e-14, fl), (2, 632.8): (5e-14, fl),           # under 7 x the floor: uncounted
                  (2, 1259.8): (10 ** (-126.55 / 10), fl), (2, 2519.5): (10 ** (-120.3 / 10), fl)})
    r = _synthetic(monkeypatch, table)
    D = r["directions"]["LR"]
    assert D["db"][1] is None and D["db"][2] == pytest.approx(-126.55, abs=0.01)
    assert D["bound"][1] == pytest.approx(10 * math.log10(_syn_bound(632.8, fl)), abs=0.1)
    at = D["at1k"]
    assert at["db"] is None and at["bound"] and at["floor"] == pytest.approx(-126.55, abs=0.01)
    from app.readings import readings_rows
    by = {row[0]: row[1:] for row in readings_rows("xtalk", r)}
    # channels-r1-2, r1-3: the bound is the counted reading, over the noise, so the words don't say the leak is under it;
    # and it is rounded up (outward), never to the tighter -127
    assert at["mixed"]
    assert by["At 1 kHz, L→R / R→L"][0] == "< -126 dB (a bound: the leak at one tone beside it is below the noise)"


def test_a_mark_between_two_uncounted_tones_says_below_the_noise_rounded_outward(monkeypatch):
    """channels-r1-3: a mark's noise bound was rounded to the nearest whole dB, which could claim 0.5 dB more than the
    bound: -130.6 printed '< -131'. Rounded up it is '< -130'; between two uncounted tones the words still say below the
    noise, and the mark is not flagged mixed."""
    fl = 10 ** (-140.0 / 10)
    table = {(1, hz): (1.0, 1e-20) for hz in (316.4, 632.8, 1259.8, 2519.5)}
    b = 10 ** (-130.6 / 10) / _syn_bound(632.8, 1.0)                              # the floor whose bound (threshold on) is -130.6 dB
    table.update({(2, 316.4): (1e-16, b), (2, 632.8): (1e-16, b), (2, 1259.8): (1e-16, b), (2, 2519.5): (10 ** (-110 / 10), fl)})
    r = _synthetic(monkeypatch, table)
    D = r["directions"]["LR"]
    at = D["at1k"]
    assert at["db"] is None and at["bound"] and not at["mixed"] and at["floor"] == pytest.approx(-130.6, abs=0.01)
    from app.readings import readings_rows
    by = {row[0]: row[1:] for row in readings_rows("xtalk", r)}
    assert by["At 1 kHz, L→R / R→L"][0] == "< -130 dB, below noise floor (a bound)"


def test_the_csv_puts_each_direction_at_its_own_tones(monkeypatch, tmp_path):
    """channels-3: with 632.8 Hz left out of L→R only, the CSV walked L→R's tones and took R→L's readings by index, so
    every R→L reading from there on sat one row early and the last was dropped."""
    F = (316.4, 632.8, 1259.8, 2519.5)
    table = {(1, hz): (1.0, 1e-20) for hz in F}
    table.update({(2, hz): (10 ** (v / 10), 1e-14) for hz, v in zip(F, (-100.0, -94.0, -88.0, -82.0))})
    r = _synthetic(monkeypatch, table, F, lr=(316.4, 1259.8, 2519.5))
    assert r["directions"]["LR"]["f"] == [316.4, 1259.8, 2519.5] and r["directions"]["RL"]["f"] == list(F)
    from app import readings as RD
    path = tmp_path / "x.csv"
    RD.write_csv(path, "xtalk", {"id": "r0001", "created": "2026-11-18T10:00:00", "results": r, "settings": ST.defaults()})
    text = path.read_text(encoding="utf-8")
    rows = [line.split(",") for line in text[text.index("frequency Hz"):].strip().splitlines()[1:]]
    by = {float(row[0]): row for row in rows}
    assert sorted(by) == list(F)
    assert by[632.8][1:3] == ["", ""] and float(by[632.8][3]) == -94.0
    for hz, v in zip(F, (-100.0, -94.0, -88.0, -82.0)):
        assert float(by[hz][3]) == v                                  # R→L at its own tone
        if hz != 632.8:
            assert float(by[hz][1]) == v                              # L→R the same leak


def test_a_sweep_that_clips_on_a_pinned_range_says_so_rather_than_failing():
    """channels-4: the left-driven sweep clipped on a pinned range, the right-driven one was never recorded, and the
    analysis failed with the error "'RR'". The left sweep's level isn't known once it clipped, so the right one isn't
    played at it (gate-b6-n1): the run stops there saying why; a clip on the right sweep, the last, is a check."""
    class HotterRight:
        def apply(self, v, fs, delay, key):
            return v * 4.0 if key == "in IN R" else v
    for gain, hot, level in ((12.0, None, 0.0), (0.0, HotterRight(), 0.0)):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, crosstalk_db_1k=-80.0, dut_gain_db=gain, dut_in=hot)
        qa = QA403(fake, relock_s=0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
        s = ST.validate_patch(ST.defaults(), {"xtalk": {"method": "Sweep", "len": 65536, "level": level, "range": 6}})
        if hot is None:
            with pytest.raises(E.MeasureError, match="The sweep on the left output clipped the input on its [+]6 dBV range"
                                                     ".*rather than sweep the right output too"):
                X.acquire(E.Ctx(qa, s))
            continue
        raw = X.acquire(E.Ctx(qa, s))
        assert raw.meta["overloaded"] and set(raw.arrays) == {"stim", "LL", "LR", "RL", "RR"}
        r = X.analyse(raw, s)
        # (its words and level as before; the check also says which it is, beside them)
        assert any(c["level"] == "bad" and c["text"] == "The input clipped: choose a higher input range."
                   and c["id"] == "xtalk.clipped" for c in r["checks"])


def test_a_worst_that_is_a_bound_keeps_its_less_than_in_the_reports_figure(monkeypatch):
    """channels-5: an uncounted tone's bound standing over every counted reading was printed in the report's figure as
    a plain '−81.0 dB', where the summary and the readings say '< −81.0 dB (a bound)'."""
    F = (316.4, 632.8, 1259.8, 2519.5)
    table = {(1, hz): (1.0, 1e-20) for hz in F}
    table.update({(2, 316.4): (10 ** -10.3, 1e-14), (2, 632.8): (1e-9, 1e-9),           # the second under a high floor
                  (2, 1259.8): (10 ** -10.3, 1e-14), (2, 2519.5): (10 ** -10.3, 1e-14)})
    r = _synthetic(monkeypatch, table, F)
    top = 10 * math.log10(_syn_bound(632.8, 1e-9))
    assert r["directions"]["LR"]["worst"] == {"hz": 632.8, "db": round(top, 1), "bound": True} and r["channels"]["L"]["worstIsBound"]
    from app import report as RP
    # a bound in whole dB, rounded up (outward)
    assert RP._figure({"meas": "xtalk", "results": r, "settings": ST.defaults(), "id": "r0001"}) == ("Worst crosstalk", f"< −{-math.ceil(round(top, 1)):d} dB")


def test_the_help_says_the_live_points_have_no_threshold():
    """channels-14: the help said the live points 'keep the looser 6 dB'; feed() draws the reading or the floor,
    whichever is larger, with no threshold at all."""
    import json
    from pathlib import Path
    help_ = json.loads((Path(__file__).resolve().parents[1] / "app" / "ui" / "help.json").read_text(encoding="utf-8"))
    text = " ".join(help_["topics"]["xtalk"]["paras"])
    assert "looser 6 dB" not in text and "have no threshold" in text


# -- Generator channels, and each direction at the level set ---------------------------------------------------------------
from qa403 import protocol as P                                             # noqa: E402


class _Outputs(FakeAnalyzer):
    """The stock simulation, noting each output's peak (volts at the connector) as it plays, with the right channel's
    device optionally `right_db` quieter (its stimulus scaled before the device: less gain on that channel alone)."""

    def __init__(self, right_db=0.0, **kw):
        super().__init__(**kw)
        self.right_k, self.peaks = 10 ** (right_db / 20), {"L": 0.0, "R": 0.0}

    def _process(self, out, delay, started, frames_before, rng):
        rng_out = P.OUTPUT_RANGES_DBV[self.registers.get(P.REG_OUTPUT_RANGE, 0)]
        l, r = P.deinterleave_out(out)
        d0, d1 = self.cal.dac_db[rng_out]
        self.peaks["L"] = max(self.peaks["L"], float(np.max(np.abs(P.dac_to_volts(l, rng_out, d1)), initial=0.0)))
        self.peaks["R"] = max(self.peaks["R"], float(np.max(np.abs(P.dac_to_volts(r, rng_out, d0)), initial=0.0)))
        if self.right_k != 1.0:
            out = P.interleave_out(l, r * self.right_k)
        return super()._process(out, delay, started, frames_before, rng)


def _controller(tmp_path, fake, **settings):
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False, fake_factory=lambda: fake)
    c.new_project("Crosstalk")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.patch_settings(settings)
    c.connect()
    return c


def _confirm(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


@pytest.mark.parametrize("method", ["Stepped", "Sweep"])
def test_with_one_channel_playing_crosstalk_is_refused_and_nothing_plays(tmp_path, method):
    # Generator channels = Left: the hookup confirmed names OUT L alone, and crosstalk plays OUT R as well (it read an
    # R→L figure for an output nobody wired, playing it at the full level)
    from app.controller import ApiError
    fake = _Outputs(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    c = _controller(tmp_path, fake, path={"chan": "Left"}, xtalk={"method": method, "pts": "1", "fft": 8192, "len": 65536})
    try:
        _confirm(c)
        said = " ".join(c.hookup_info()["checks"])
        # (0.43.0: a one-channel loopback's tick names OUT R as left unconnected; it wires OUT R to nothing)
        assert "OUT R+ to" not in said and "nothing on OUT R+ and OUT R-" in said
        with pytest.raises(ApiError) as e:
            c.run("xtalk")
        assert (e.value.status, e.value.code) == (400, "drive_unmet") and "set Generator channels to Both" in e.value.message
        assert fake.peaks == {"L": 0.0, "R": 0.0}
        # a recipe's crosstalk step on a one-channel project: refused before the recipe starts
        rc = c.save_recipe({"name": "One way", "steps": [{"meas": "noise"}, {"meas": "xtalk"}]})
        _confirm(c)
        with pytest.raises(ApiError) as e:
            c.run_recipe(rc["id"])
        assert (e.value.status, e.value.code) == (409, "step_unfit") and "Generator channels to Both" in e.value.message
        assert fake.peaks == {"L": 0.0, "R": 0.0}
    finally:
        c.shutdown()


@pytest.mark.parametrize("method", ["Stepped", "Sweep"])
def test_crosstalk_reached_another_way_with_one_channel_raises_before_playing(method):
    fake = _Outputs(wiring={"IN L": "OUT L±", "IN R": "OUT R±"})
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"path": {"chan": "Right"}, "xtalk": {"method": method, "pts": "1", "fft": 8192, "len": 65536}})
    with pytest.raises(E.MeasureError, match="set Generator channels to Both"):
        X.acquire(E.Ctx(qa, s))
    assert fake.peaks == {"L": 0.0, "R": 0.0}
    assert E.drive_problem("xtalk", s) == E.XTALK_ONE_CHANNEL
    assert E.drive_problem("xtalk", ST.defaults()) is None


@pytest.mark.parametrize("method", ["Stepped", "Sweep"])
def test_set_at_the_output_each_direction_is_driven_to_the_level_set(tmp_path, method):
    # gain L +10 dB, R +4 dB, 1 V set at the device's output: one generator level for both directions drove the right
    # output to 0.5 V while the words said 1 V reached
    from app.readings import drive_line
    fake = _Outputs(right_db=-6.0, wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=10.0, crosstalk_db_1k=-70.0)
    c = _controller(tmp_path, fake, session={"dut": "device", "device": "A device"},
                    xtalk={"method": method, "pts": "1", "fft": 8192, "len": 65536, "drive": "Output volts", "outV": 1.0})
    try:
        _confirm(c)
        j = c.wait_job(c.run("xtalk")["id"], 300)
        assert j["state"] == "done", j
        r = c.results("xtalk")["results"]
        for d in ("LR", "RL"):
            D = r["directions"][d]
            i = int(np.argmin([abs(f - 633.0) for f in D["f"]]))
            assert D["driven"][i] == pytest.approx(0.0, abs=0.1), (d, D["f"][i], D["driven"][i])
        assert r["levels"]["LR"] == pytest.approx(-10.0, abs=0.05) and r["levels"]["RL"] == pytest.approx(-4.0, abs=0.05)
        assert r["drives"]["RL"]["gainDb"] == {"R": pytest.approx(4.0, abs=0.05)}
        assert r["drive"]["gainDb"] == {"L": pytest.approx(10.0, abs=0.05), "R": pytest.approx(4.0, abs=0.05)}
        line = drive_line(r)
        assert "L→R: gain +10.00 dB" in line and "generator -10.00 dBV" in line, line
        assert "R→L: gain +4.00 dB" in line and "generator -4.00 dBV" in line, line
    finally:
        c.shutdown()


def test_a_run_kept_before_each_direction_had_its_own_level_reads_as_it_did():
    from app.readings import drive_line
    d = {"text": "1 V RMS", "gainDb": {"L": 10.0, "R": 4.0}, "probeDbv": -40.0, "probeHz": 1000.0, "generatorDbv": -10.0, "achievedDbv": 0.0}
    assert drive_line({"meas": "xtalk", "drive": d}) == ("Set at the device's output: 1 V RMS; gain L +10.00 dB / R +4.00 dB at the "
                                                        "-40.0 dBV probe, 1000 Hz; generator -10.00 dBV; reached +0.00 dBV")


# -- No figure or bound without a measured basis (channels2-1, 2-5, 2-12) ----------------------------------------------------
def test_a_sweep_of_one_band_counts_its_leak_rather_than_calling_it_below_the_noise(tmp_path):
    """channels2-1: From 9 kHz To 11 kHz makes one band, which the neighbour rule could never count: the stock leak of
    about -62 dB there read 'below the noise (< -132 dB)', 'separated better than the analyzer can read' and a PASS."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, crosstalk_db_1k=-80.0)
    c = _controller(tmp_path, fake, session={"dut": "device", "device": "A device"},
                    xtalk={"method": "Sweep", "len": 131072, "level": 0.0, "start": 9000.0, "stop": 11000.0})
    try:
        _confirm(c)
        j = c.wait_job(c.run("xtalk")["id"], 300)
        assert j["state"] == "done", j
        r = c.results("xtalk")["results"]
    finally:
        c.shutdown()
    for d in ("LR", "RL"):
        D = r["directions"][d]
        assert len(D["f"]) == 1
        own = D["db"][0]
        if own is not None:
            assert own == pytest.approx(-62.6, abs=1.5)                    # the same device over 20 Hz - 20 kHz: -62.6 dB at 10 kHz
        else:
            assert D["bound"][0] >= -62.6 - 1.5                           # a bound, never under the band's own reading
    assert not any("separated better" in chk["text"] for chk in r["checks"])
    assert "below the noise" not in r["summary"]
    v = E.verdict("xtalk", r, {"xtalk": -70.0})
    assert v is not None and not v["pass"]


def _resonant_raw(noise_v=3e-6, peak=-110.0, f0=5000.0, q=30.0, seed=1, fs=48000, n=131072):
    """A log sweep's recordings, built: the driven inputs hold the sweep, IN R the sweep through a resonant leak (peak dB
    at f0, Q), IN L nothing, each with white noise of noise_v RMS."""
    from qa403 import signals
    _, stim = signals.log_sweep(20.0, 20000.0, 0.0, fs, n)
    f = np.fft.rfftfreq(n, 1 / fs)
    x = np.where(f > 0, f / f0 - f0 / np.maximum(f, 1e-9), 0.0)
    h = np.where(f > 0, 10 ** (peak / 20) / (1 + 1j * q * x), 0.0)
    leak = np.fft.irfft(np.fft.rfft(stim) * h, n)
    rng = np.random.default_rng(seed)
    noise = lambda: rng.normal(0.0, noise_v, n)
    arrays = {"stim": stim, "LL": stim + noise(), "LR": leak + noise(), "RR": stim + noise(), "RL": noise()}
    return E.Raw("xtalk", fs, {k: v.astype(np.float32) for k, v in arrays.items()},
                 {"method": "Sweep", "dbv": 0.0, "drive": None, "f1": 20.0, "f2": 20000.0, "input_range": 6, "overloaded": False,
                  "load_ohms": 0.0, "out_wiring": "balanced", "in_wiring": "balanced", "channels": "LR"})


def test_a_band_that_stands_clear_alone_is_bounded_at_its_own_reading_and_said():
    """channels2-1: a resonant leak, -110 dB at 5 kHz (Q 30), stood 14 dB over its floor in the 5.07 kHz band alone; the
    neighbour rule dropped it and its bound was the floor's, -119 dB, under its own reading, and the summary said
    'below the noise (< -114 dB)'. The truth at the band's centre is -112.5 dB."""
    r = X.analyse(_resonant_raw(), ST.defaults())
    D = r["directions"]["LR"]
    i = min(range(len(D["f"])), key=lambda k: abs(D["f"][k] - 5074.0))
    truth = -110.0 - 10 * math.log10(1 + (30 * (D["f"][i] / 5000.0 - 5000.0 / D["f"][i])) ** 2)
    assert truth == pytest.approx(-112.5, abs=0.1)
    assert D["db"][i] is None and D["f"][i] in D["lone"]
    assert D["bound"][i] >= truth
    assert "< -114" not in r["summary"] and "L→R below the noise" not in r["summary"]
    assert D["worst"]["bound"] and D["worst"]["db"] >= truth and r["channels"]["L"]["worstIsBound"]
    assert any(chk["level"] == "warn" and "no neighbour that did" in chk["text"] and "Stepped method" in chk["text"] for chk in r["checks"])
    assert not any("separated better" in chk["text"] for chk in r["checks"])


@pytest.mark.parametrize("method", ["Stepped", "Sweep"])
def test_a_channel_that_gives_nothing_is_not_read_and_says_so(tmp_path, method):
    """channels2-5: with nothing reaching IN R, R→L read 'below the noise (< 20 dB)', noise over noise, and 'the channels
    are separated better than the analyzer can read', with no word that the right channel's tone never arrived."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": None})
    c = _controller(tmp_path, fake, session={"dut": "device", "device": "A device"},
                    xtalk={"method": method, "fft": 8192, "pts": "1", "len": 131072, "level": 0.0})
    try:
        _confirm(c)
        j = c.wait_job(c.run("xtalk")["id"], 300)
        assert j["state"] == "done", j
        r = c.results("xtalk")["results"]
    finally:
        c.shutdown()
    RL = r["directions"]["RL"]
    assert RL["worst"] is None and RL["boundMax"] is None and RL["floorBest"] is None
    assert all(b is None for b in RL["bound"]) and all(x is None for x in RL["floor"]) and RL["unheard"] == RL["f"]
    assert RL["at1k"] is None and RL["at10k"] is None
    assert r["channels"]["R"] == {"worst": None, "worstIsBound": False, "under": None, "worstAtLeast": None}
    assert r["directions"]["LR"]["unheard"] == [] and r["channels"]["L"]["under"] is not None
    assert any(chk["level"] == "bad" and "IN R heard no tone" in chk["text"] and "R→L" in chk["text"] for chk in r["checks"])
    assert not any("separated better" in chk["text"] for chk in r["checks"])
    assert "R→L not read (IN R heard no tone)" in r["summary"] and "< 2" not in r["summary"] and "< 1" not in r["summary"]
    v = E.verdict("xtalk", r, {"xtalk": -60.0})
    assert set(v["values"]) == {"L"}
    assert "no-signal" in [fl["code"] for fl in E.run_flags("xtalk", r)]
    from app.readings import readings_rows
    rows = readings_rows("xtalk", r)
    assert all(row[2] == "—" for row in rows), rows


def test_a_sweep_whose_response_comes_past_the_gate_is_not_read_and_the_stepped_method_reads_it():
    """channels2-12: a device 45 ms slow put its whole response past the sweep's gate (10 ms before to 40 ms after): the
    driven input read -88 dBV, the worst '< +10.6 dB (a bound)', and the verdict failed, with nothing said."""
    def run_on(method):
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, crosstalk_db_1k=-70.0, latency=46.3036 + 0.045 * 48000)
        qa = QA403(fake, relock_s=0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
        s = ST.validate_patch(ST.defaults(), {"xtalk": {"method": method, "len": 131072, "fft": 16384, "pts": "1", "level": 0.0}})
        return X.analyse(X.acquire(E.Ctx(qa, s)), s)
    r = run_on("Sweep")
    for d, c in (("LR", "L"), ("RL", "R")):
        D = r["directions"][d]
        assert all(fq in D["unheard"] for fq in D["f"] if fq >= X.SWEEP_LOW_HZ)
        assert all(b is None for fq, b in zip(D["f"], D["bound"]) if fq >= X.SWEEP_LOW_HZ)
        assert r["channels"][c]["worst"] is None and r["channels"][c]["under"] is None
        assert D["worst"] is None and D["boundMax"] is None                 # not a worst over the bottom octave alone
        assert any(chk["level"] == "bad" and f"OUT {c} reached IN {c} 46" in chk["text"] and "40 ms" in chk["text"]
                   and "Stepped method" in chk["text"] for chk in r["checks"])
    assert not any(b is not None and b > -40 for d in ("LR", "RL") for b in r["directions"][d]["bound"])
    assert "not read above 100 Hz" in r["summary"] and "< 1" not in r["summary"]
    assert E.verdict("xtalk", r, {"xtalk": -60.0}) is None
    from app.readings import readings_rows
    assert all(row[1] == row[2] == "—" for row in readings_rows("xtalk", r))
    st = run_on("Stepped")                                              # tone by tone, the same device reads its leak
    assert st["directions"]["LR"]["at1k"]["db"] == pytest.approx(-70.0, abs=0.5)
    assert not st["directions"]["LR"]["unheard"] and st["channels"]["L"]["worst"] is not None


@pytest.mark.parametrize("delay", [0.036, 0.038])
def test_a_sweep_whose_response_comes_in_the_gates_fade_says_the_gate_it_reads_through(delay):
    """channels-01-b4-1: a device 36 to 38 ms slow was 'not read' with a check calling it past a gate stated to run to
    40 ms. The gate reads in full to 35 ms and fades out by 40 ms; in the fade a leak shaped unlike the driven response
    is misread (a capacitive leak read 8.7 dB high at 112 Hz 38 ms late), so nothing is read there, and the words now
    give the gate as it reads: to 35 ms, then the fade to 40 ms."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, crosstalk_db_1k=-70.0, latency=46.3036 + delay * 48000)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"xtalk": {"method": "Sweep", "len": 131072, "level": 0.0}})
    r = X.analyse(X.acquire(E.Ctx(qa, s)), s)
    for d, c in (("LR", "L"), ("RL", "R")):
        D = r["directions"][d]
        assert all(fq in D["unheard"] for fq in D["f"] if fq >= X.SWEEP_LOW_HZ)          # no misread figure in the fade
        assert D["late"] == pytest.approx(delay, abs=0.0015)
        text = [chk["text"] for chk in r["checks"] if f"OUT {c} reached IN {c}" in chk["text"]]
        assert len(text) == 1 and "past the sweep's gate (10 ms before to 35 ms after the sweep; the fade to 40 ms" in text[0], text
        assert "to 40 ms after the sweep)" not in text[0]
    assert E.verdict("xtalk", r, {"xtalk": -60.0}) is None


def test_a_driven_input_heard_at_some_tones_only_says_where():
    """A direction whose driven input held the tone at some tones and not others: the others get no figure and no bound,
    a warning names them, and the rest is read as before."""
    f = [100.0, 1000.0, 10000.0]
    pd, nd = [1.0, 1.0, 1e-12], [1e-12] * 3                        # 10 kHz: the driven input holds only its own floor
    bands = (f, pd, [1e-8] * 3, [1e-14] * 3, [X.SEEN] * 3, nd, [X.SEEN] * 3)
    raw = E.Raw("xtalk", 48000, {"stim": np.zeros(8, dtype=np.float32)},
                {"method": "Sweep", "dbv": 0.0, "drive": None, "f1": 20.0, "f2": 20000.0, "input_range": 6, "overloaded": False,
                 "load_ohms": 0.0, "out_wiring": "balanced", "in_wiring": "balanced", "channels": "LR"})
    saved = X._sweep_directions
    X._sweep_directions = lambda raw: {"LR": bands, "RL": (f, [1.0] * 3, [1e-8] * 3, [1e-14] * 3, [X.SEEN] * 3, nd, [X.SEEN] * 3)}
    try:
        r = X.analyse(raw, ST.defaults())
    finally:
        X._sweep_directions = saved
    LR = r["directions"]["LR"]
    assert LR["db"][:2] == [-80.0, -80.0] and LR["db"][2] is None and LR["bound"][2] is None and LR["unheard"] == [10000.0]
    assert LR["at10k"] is None and r["channels"]["L"]["worst"] == -80.0
    assert any(chk["level"] == "warn" and chk["text"].startswith("IN L heard no tone when OUT L played at 10 kHz (1 of 3 bands)")
               for chk in r["checks"])


@pytest.mark.parametrize("fs", [48000, 96000, 192000])
def test_tones_off_the_mains_stay_rising_inside_from_to_and_clear_of_every_multiple(fs):
    """channels2-3, channels2-13: a moved tone 3.73 bins from the 100 Hz line still read its hum, and moving left the list
    out of order, a bin played twice and tones below From."""
    from qa403 import signals
    for n in (8192, 16384, 32768, 65536):
        hz = fs / n
        for pts in ("ISO", "ISO3", "1", "3", "6"):
            for mains in (50.0, 60.0):
                asked = E.distinct_bins(E.step_points({"start": 20.0, "stop": 20000.0, "pts": pts, "spacing": "Log"}, "tvf"), fs, n)
                out, moved, dropped = E.off_mains(asked, fs, n, mains, 20.0, 20000.0)
                ks = [int(round(signals.bin_centred(f, fs, n) / hz)) for f in out]
                assert ks == sorted(set(ks)), (fs, n, pts, mains)
                assert all(abs(k - h) >= E.MAINS_CLEAR_BINS for k in ks for h in E.mains_bins(mains, fs, n)), (fs, n, pts, mains)
                assert len(out) + len(dropped) == len(asked)
                asked_k = sorted(int(round(signals.bin_centred(f, fs, n) / hz)) for f in asked)
                for a, b in moved:
                    assert 20.0 <= b <= 20000.0 and signals.bin_centred(b, fs, n) == pytest.approx(b)
                    ka, kb = int(round(signals.bin_centred(a, fs, n) / hz)), int(round(b / hz))
                    i = asked_k.index(ka)
                    # no moved tone passes a neighbour asked for
                    assert (i == 0 or kb > asked_k[i - 1]) and (i + 1 == len(asked_k) or kb < asked_k[i + 1])
    assert E.MAINS_CLEAR_BINS == 2 * 2 + 2
    # the hum line falls between bins: 100 Hz is bin 68.27 at 48 kHz on 32768, and the tone goes 6 bins or more from it
    out, moved, _ = E.off_mains([100.0], 48000, 32768, 50.0)
    assert moved and abs(out[0] / (48000 / 32768) - 100.0 / (48000 / 32768)) >= 6


def test_a_device_s_hum_beside_a_tone_isn_t_read_as_leak():
    """channels2-3 (n01): humming 100 uV at 100 Hz with Mains 50 Hz and no leak, the tone moved off 100 Hz read
    -104.9 dB of 'crosstalk' at 105 Hz, the hum in its lobe."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, hum=[(100.0, 1e-4), (50.0, 3e-5)])
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"noise": {"mains": 50}, "xtalk": {"level": 0.0}})
    r = X.analyse(X.acquire(E.Ctx(qa, s)), s)
    for d in ("LR", "RL"):
        D = r["directions"][d]
        assert not [f for f, v in zip(D["f"], D["db"]) if v is not None and 80.0 < f < 120.0], D
    assert any("to the nearest bin 6 or more from it" in c["text"] for c in r["checks"])
    assert not any("Mains is set to" in c["text"] for c in r["checks"])     # the setting is right: nothing said of it


def _few(hum, xdb=None, start=80.0, stop=125.0):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, hum=hum, crosstalk_db_1k=xdb)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"noise": {"mains": 50}, "xtalk": {"level": 0.0, "pts": "ISO3", "start": start, "stop": stop}})
    return X.analyse(X.acquire(E.Ctx(qa, s)), s)


def test_a_few_steps_still_tell_the_device_s_hum_from_leak():
    """channels2-3-again (q03): From 80 To 125 Hz, ISO 1/3 octave (3 tones, under the steady test's 4), Mains 50 set
    right, hum at 100 Hz and no leak: the tone moved to 90.8 Hz (6.27 bins from the hum's bin 68.27) counted -129.9 dB
    (100 uV) and -110.1 dB (1 mV) of 'leak', and the check said its bin was one the hum can't reach."""
    for hv in (1e-4, 1e-3):
        r = _few([(100.0, hv), (50.0, hv / 3)])
        for d in ("LR", "RL"):
            D = r["directions"][d]
            assert len(D["f"]) == 3 and not [f for f, v in zip(D["f"], D["db"]) if v is not None], D
            assert any(abs(f - 90.82) < 0.01 for f in D["hum"]), D["hum"]
        assert any(c["level"] == "warn" and "read no more than the hum beside it puts there" in c["text"] for c in r["checks"]), r["checks"]
        assert not any("can't reach" in c["text"] or "isn't read as leak" in c["text"] for c in r["checks"]), r["checks"]
    # a real leak over the hum still counts at the tone beside it: -70 dB at 1 kHz, rising 6 dB an octave
    r = _few([(100.0, 1e-4), (50.0, 3e-5)], xdb=-70.0)
    D = r["directions"]["LR"]
    i = min(range(3), key=lambda j: abs(D["f"][j] - 90.82))
    assert D["db"][i] is not None and abs(D["db"][i] - (-70.0 + 20 * math.log10(D["f"][i] / 1000.0))) < 0.5, D


def test_a_mains_setting_the_hum_contradicts_is_said_and_its_tones_are_bounds():
    """channels2-14 (p23): a 50 Hz device (hum at 50, 100, 150 Hz, no leak) with Mains as it comes (60 Hz) read
    -100 dB of 'crosstalk' at 99.6 Hz, and the check said the hum wasn't read as leak."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, hum=[(50.0, 3e-6), (100.0, 1e-5), (150.0, 2e-6)])
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"noise": {"mains": 60}, "xtalk": {"level": 0.0}})
    r = X.analyse(X.acquire(E.Ctx(qa, s)), s)
    warn = [c for c in r["checks"] if c["level"] == "warn" and "multiples of 50 Hz, but Mains is set to 60 Hz" in c["text"]]
    assert warn and "Set Mains to 50 Hz and run again." in warn[0]["text"] and "100" in warn[0]["text"]
    for d in ("LR", "RL"):
        D = r["directions"][d]
        i = min(range(len(D["f"])), key=lambda j: abs(D["f"][j] - 99.6))
        assert abs(D["f"][i] - 99.6) < 0.1 and D["db"][i] is None and D["bound"][i] is not None
        assert D["worst"] is None or D["worst"]["bound"]
    assert r["mainsOther"] and r["mainsOther"]["LR"]["hz"] == 50.0


def test_the_demo_push_pull_amp_s_hum_is_no_leak(tmp_path):
    """channels2-3 (p24): the demo Push-pull amp hums at 120 Hz and has no crosstalk; ISO 1/3 octave, FFT 32768, Mains 60
    read -97.8 dB at 125 Hz (124.5 Hz, 3.08 bins from the hum)."""
    from app.controller import Controller
    from app.store import Store
    from qa403.dut import DEMO_DEVICES
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    try:
        c.new_project("Hum")
        c.patch_settings({"analyzer": {"settle": 0.1, "demoDevice": "Push-pull amp"}})
        d = DEMO_DEVICES["Push-pull amp"]
        c.patch_settings({"session": dict(d.get("session") or {}), **({"path": d["path"]} if d.get("path") else {})})
        c.patch_settings({"noise": {"mains": 60}, "xtalk": {"pts": "ISO3", "fft": 32768, "level": -10.0}})
        c.connect()
        _confirm(c)
        j = c.wait_job(c.run("xtalk")["id"], 300)
        assert j["state"] == "done", j
        r = c.results("xtalk")["results"]
        for d in ("LR", "RL"):
            D = r["directions"][d]
            assert not [f for f, v in zip(D["f"], D["db"]) if v is not None and abs(f - 120.0) < 10.0], D
            assert D["worst"] is None or D["worst"]["bound"]
    finally:
        c.shutdown()


# -- The stepped gate, the bound and the places (channels2-11, channels2-15) -------------------------------------------------

def _tones_on_noise(rng, k, blocks, n=512, over_db=None):
    """X._tone's (power less floor, floor) for `blocks` records of white noise at bin k, vectorised (the odds depend on
    k, not the record's length), with a tone `over_db` over the lobe's noise at a random phase where given; and the
    tone's own lobe power (the truth), in the same units."""
    w = M.window("hann", n)
    t = np.arange(n)
    x = rng.normal(0.0, 1.0, (blocks, n))
    truth = 0.0
    if over_db is not None:
        unit = np.abs(np.fft.rfft(np.cos(2 * np.pi * 100 * t / n) * w)) ** 2
        truth = 5 * n * float(np.mean(w ** 2)) * 10 ** (over_db / 10)        # the lobe's noise, times over
        a = math.sqrt(truth / unit[98:103].sum())
        x = x + a * np.cos(2 * np.pi * k * t / n + rng.uniform(0, 2 * np.pi, (blocks, 1)))
    x = x - x.mean(axis=1, keepdims=True)
    pwr = np.abs(np.fft.rfft(x * w, axis=1)) ** 2
    raw = pwr[:, max(k - 2, 1):k + 3].sum(axis=1)
    beside = np.concatenate([pwr[:, max(1, k - 19):max(1, k - 3)], pwr[:, k + 4:k + 20]], axis=1)
    noise = 5 * np.median(beside, axis=1) / math.log(2.0)
    return np.maximum(raw - noise, 0.0), noise, truth


def test_the_vectorised_tone_is_xtalks_own_and_the_gate_meets_its_rate():
    """channels2-11: noise alone passed the fixed 9 dB gate once in 1,300 tones at bins 3-5 and once in 10,000 above
    bin 22, whatever the tones a run read. The gate is set for its rate from the floor's bins at the tone: built for
    1e-3 a tone, 100,000 blocks of noise pass it no more often than that (99.9 % binomial), at bins 3, 10 and 100."""
    rng = np.random.default_rng(20261119)
    n, fs = 512, 48000
    w = M.window("hann", n)
    for k in (3, 10, 100):
        for _ in range(300):
            x = rng.normal(0.0, 1e-6, n)
            pv, nv = X._tone(x, k * fs / n, fs)
            scale = (n / 2) ** 2 * 2 * np.mean(w ** 2)                        # M.spectrum's scaling of |rfft|^2
            xx = x - x.mean()
            pwr = np.abs(np.fft.rfft(xx * w)) ** 2 / scale
            raw = pwr[max(k - 2, 1):k + 3].sum()
            beside = np.concatenate([pwr[max(1, k - 19):max(1, k - 3)], pwr[k + 4:k + 20]])
            noise = 5 * np.median(beside) / math.log(2.0)
            assert nv == pytest.approx(noise, rel=1e-9) and pv == pytest.approx(max(raw - noise, 0.0), rel=1e-9, abs=1e-30)
        need = X._need(X.floor_bins(k * fs / n, fs, n), 1)                    # one tone tested: TONE_FALSE, 1e-3
        hits = 0
        for _ in range(5):
            pv, nv, _ = _tones_on_noise(rng, k, 20000, n)
            hits += int((pv > need * nv).sum())
        expect = 1e-3 * 100000
        assert hits <= expect + 3.29 * math.sqrt(expect), (k, hits)
        if k == 100:                                                          # 32 bins: the model is exact there
            assert hits >= expect - 3.29 * math.sqrt(expect), (k, hits)


def test_noise_alone_counts_a_tone_in_at_most_one_stepped_run_in_a_thousand():
    """channels2-11: FFT 8192, noise alone at the listening input: 0.8 % of runs printed a crosstalk figure with the
    third-octave list (20 tones each way, from bin 3), 2.4 % with 6 an octave before the mains rule thinned it (ruling
    4 asks 0.1 %). 1,000 seeded runs expect 1 now and 8 before; at most 3 are allowed."""
    fs, n = 48000, 8192
    s = ST.validate_patch(ST.defaults(), {"xtalk": {"fft": n, "pts": "ISO3", "level": 0.0}})
    g = s["xtalk"]
    pts = E.distinct_bins(E.step_points({"start": g["start"], "stop": g["stop"], "pts": g["pts"], "spacing": "Log"}, "tvf"), fs, n)
    pts, moved, _ = E.off_mains(pts, fs, n, float(s["noise"]["mains"]))
    from qa403 import signals
    tones = [signals.bin_centred(f, fs, n) for f in pts]
    t = np.arange(n) / fs
    driven = np.stack([np.sqrt(2) * np.sin(2 * np.pi * f * t) for f in tones]).astype(np.float32)
    sigma = 10 ** (-113.0 / 20) * math.sqrt((fs / 2) / 19980.0)
    meta = {"dbv": 0.0, "drive": None, "steps": {d: [{"f": f, "input_range": 6, "overloaded": False} for f in tones] for d in "LR"},
            "load_ohms": 0.0, "out_wiring": "balanced", "in_wiring": "balanced", "channels": "LR", "moved": moved,
            "retaken": [], "retakenDriven": [], "missing": []}
    rng = np.random.default_rng(7)
    hit = 0
    for _ in range(1000):
        arrays = {"LL": driven, "RR": driven, "LR": rng.normal(0, sigma, driven.shape).astype(np.float32),
                  "RL": rng.normal(0, sigma, driven.shape).astype(np.float32)}
        r = X.analyse(E.Raw("xtalk", fs, arrays, meta), s)
        hit += any(r["directions"][d]["counted"] for d in ("LR", "RL"))
    assert hit <= 3, hit


def test_a_leak_near_the_gate_stays_under_its_printed_bound():
    """channels2-15: a leak 9-11 dB over the lobe's noise stood over the printed '<' in 7.7 to 9.1 % of blocks (the bound
    was the floor x 8, the floor's own scatter left out). Widened for it, the truth stands over it in at most 0.1 %."""
    rng = np.random.default_rng(5)
    n, fs, k, blocks = 512, 48000, 100, 20000
    f = k * fs / n
    need, widen = X.need(f, fs, n, 30), X.allowance(f, fs, n)                # the defaults: 15 tones each way
    slack = 3.29 * math.sqrt(1e-3 * blocks)
    for over in (9.0, 10.0, 11.0):
        pv, nv, truth = _tones_on_noise(rng, k, blocks, n, over)
        broken = int(((pv <= need * nv) & (truth > nv * (1 + need) * widen)).sum())
        assert broken <= 1e-3 * blocks + slack, (over, broken)


def test_a_reading_near_its_floor_prints_to_whole_db(monkeypatch):
    """channels2-15: a reading 10 dB over its floor scatters +/-2 dB (95 %) and was printed to 0.1 dB; one 20 dB over
    keeps its decimal."""
    F = (316.4, 632.8, 1259.8, 2519.5)
    fl = 1e-13                                                                  # -130 dB against the driven tone
    table = {(1, hz): (1.0, 1e-20) for hz in F}
    table.update({(2, 316.4): (1e-16, 1e-15), (2, 632.8): (1e-16, 1e-15), (2, 1259.8): (10 ** (-111.37 / 10), fl), (2, 2519.5): (10 ** (-119.64 / 10), fl)})
    r = _synthetic(monkeypatch, table, F)
    D = r["directions"]["LR"]
    assert D["db"][3] == pytest.approx(-119.64, abs=0.01) and D["dp"][3] == 0     # 10.4 dB over its floor: whole dB
    assert D["db"][2] == pytest.approx(-111.37, abs=0.01) and D["dp"][2] == 1     # 18.6 dB over: 0.1 dB
    table[(2, 1259.8)] = (1e-16, 1e-15)                                         # now the near one is the worst
    r = _synthetic(monkeypatch, table, F)
    D = r["directions"]["LR"]
    # channels2-16: near its floor the worst is a bound at the reading's upper 99.9 % edge, at no one tone
    q = X._need(X.floor_bins(2519.5, 48000, SYN_N), 1)
    edge = math.ceil(10 * math.log10((math.sqrt(10 ** (-119.64 / 10)) + math.sqrt(q * fl)) ** 2))
    assert D["worst"]["bound"] and D["worst"]["nearFloor"] and D["worst"]["db"] == edge
    assert f"L→R < {edge} dB (near the floor: one reading, within about ±2 dB)" in r["summary"], r["summary"]
    from app.readings import readings_rows
    by = {row[0]: row[1:] for row in readings_rows("xtalk", r)}
    assert by["Worst, L→R / R→L"][0] == f"< {edge} dB (near the floor: one reading, within about ±2 dB)"
    assert by["  worst at"][0] == "near the floor, no one tone"
    from app import report as RP
    assert RP._figure({"meas": "xtalk", "results": r, "settings": ST.defaults(), "id": "r0001"})[1] == f"< −{-edge} dB"


def _flat_leak_runs(over_db, runs, seed, patch=None):
    """channels2-16: whole stepped runs (ISO, 15 tones each way, FFT 32768) through X.analyse with a flat leak `over_db`
    over the lobe's noise in every tone, both ways. Yields (direction's worst, the truth in dB, its worst reading's
    dB over its floor) per direction and run."""
    from qa403 import signals
    n, fs = 32768, 48000
    s = ST.validate_patch(ST.defaults(), dict({"xtalk": {"fft": n, "pts": "ISO", "level": 0.0}}, **(patch or {})))
    g = s["xtalk"]
    pts = E.distinct_bins(E.step_points({"start": g["start"], "stop": g["stop"], "pts": g["pts"], "spacing": "Log"}, "tvf"), fs, n)
    pts, moved, _ = E.off_mains(pts, fs, n, float(s["noise"]["mains"]))
    tones = np.array([signals.bin_centred(f, fs, n) for f in pts])
    t = np.arange(n) / fs
    driven = np.stack([np.sqrt(2) * np.sin(2 * np.pi * f * t) for f in tones]).astype(np.float32)
    sigma = 10 ** (-113.0 / 20) * math.sqrt((fs / 2) / 19980.0)
    truth = 10 * math.log10(5 * 2 * sigma ** 2 / n) + over_db
    a = 10 ** (truth / 20)
    meta = {"dbv": 0.0, "drive": None, "steps": {d: [{"f": f, "input_range": 6, "overloaded": False} for f in tones] for d in "LR"},
            "load_ohms": 0.0, "out_wiring": "balanced", "in_wiring": "balanced", "channels": "LR", "moved": moved,
            "retaken": [], "retakenDriven": [], "missing": []}
    rng = np.random.default_rng(seed)
    for _ in range(runs):
        arr = {"LL": driven, "RR": driven}
        for d in ("LR", "RL"):
            ph = rng.uniform(0, 2 * np.pi, (len(tones), 1))
            arr[d] = (a * np.sqrt(2) * np.sin(2 * np.pi * tones[:, None] * t[None, :] + ph)
                      + rng.normal(0, sigma, driven.shape)).astype(np.float32)
        r = X.analyse(E.Raw("xtalk", fs, arr, meta), s)
        for d in ("LR", "RL"):
            D = r["directions"][d]
            i = max((j for j, v in enumerate(D["db"]) if v is not None), key=lambda j: D["db"][j], default=None)
            over = None if i is None else D["db"][i] - D["floor"][i]
            yield D, truth, over, r


def test_the_worst_near_the_floor_is_a_bound_not_the_largest_noise_excursion():
    """channels2-16: a flat leak 12 dB over the lobe's noise: the worst counted reading, the largest of 15 that each
    scatter about +/-2 dB, read 1.5 dB over the truth (median; up to +3.1) and was printed to 0.1 dB at the frequency
    where the noise happened to add. Where the worst reading stands under PRECISE_DB over its floor it is a bound at its
    upper 99.9 % edge, at no one tone, and the truth stands at or under it in at least 99.9 % of runs."""
    n_near = broken = 0
    for D, truth, over, r in _flat_leak_runs(12.0, 400, 16):
        w = D["worst"]
        if over is not None and over < X.PRECISE_DB - 0.1:     # (the floor is kept to 0.1 dB)
            n_near += 1
            assert w["bound"]                          # its own edge, or an uncounted tone's bound over that
            assert not w.get("nearFloor") or w["db"] == math.ceil(w["db"])
        if w is None:
            broken += truth > D["boundMax"] + 0.05
        elif w["bound"]:
            broken += truth > w["db"] + 0.05
    assert n_near >= 700
    assert broken <= 0.001 * 800, broken
    # the words: a bound, near the floor, no one tone; the readings' "worst at" names none
    D, truth, over, r = next(x for x in _flat_leak_runs(12.0, 20, 16) if x[0] is x[3]["directions"]["LR"]
                             and (x[0]["worst"] or {}).get("nearFloor"))
    w = D["worst"]
    assert w["nearFloor"] and w["counted"] >= 10
    assert re.search(r"L→R < -\d+ dB \(near the floor: the largest of \d+ readings, each within about ±2 dB\)", r["summary"]), r["summary"]
    assert r["channels"]["L"]["worstIsBound"] and r["channels"]["L"]["worst"] == w["db"]
    from app.readings import readings_rows
    by = {row[0]: row[1:] for row in readings_rows("xtalk", r)}
    assert re.fullmatch(r"< -\d+ dB \(near the floor: the largest of \d+ readings, each within about ±2 dB\)", by["Worst, L→R / R→L"][0])
    assert by["  worst at"][0] == "near the floor, no one tone"


def test_the_worst_of_readings_none_of_which_stands_clear_is_a_bound_well_over_the_floor_too():
    """channels2-16-again: above 17 dB over the floor the largest of 15 readings of a flat leak was still printed as the
    worst, to 0.1 dB at a tone where the noise added: +1.16 dB at 15 dB over (median), +0.62 at 20. Where no one reading
    stands clear of the rest and its scatter is over what it is printed to, the worst is a bound over the truth, said
    as no one tone standing clear; a figure that is given is within 0.1 dB of the truth."""
    for over, seed in ((15.0, 21), (20.0, 22), (30.0, 23)):
        figs = bounds = 0
        for D, truth, _, r in _flat_leak_runs(over, 40, seed):
            w = D["worst"]
            if w["bound"]:
                bounds += 1
                assert truth <= w["db"] + 0.05, (over, truth, w)
                assert D["worstAtLeast"] is not None and D["worstAtLeast"] <= truth + 0.05, (over, truth, D["worstAtLeast"])
            else:
                figs += 1
                assert abs(w["db"] - truth) <= 0.1, (over, truth, w)
        assert bounds >= 76, (over, bounds, figs)
    D, truth, _, r = next(x for x in _flat_leak_runs(30.0, 5, 24) if x[0] is x[3]["directions"]["LR"])
    w = D["worst"]
    assert w["noneClear"] and not w["nearFloor"] and 0.2 <= w["spread"] <= 0.6, w
    assert re.search(r"L→R < -\d+ dB \(no one tone stands clear: the largest of 15 readings, each within about ±0\.\d dB\)", r["summary"]), r["summary"]
    from app.readings import readings_rows
    by = {row[0]: row[1:] for row in readings_rows("xtalk", r)}
    assert re.fullmatch(r"< -\d+ dB \(no one tone stands clear: the largest of 15 readings, each within about ±0\.\d dB\)", by["Worst, L→R / R→L"][0])
    assert by["  worst at"][0] == "no one tone stands clear"


def test_the_worst_well_over_the_floor_keeps_its_figure():
    """channels2-16: 50 dB over the lobe's noise a flat leak's worst is a figure, within 0.1 dB of the truth (its
    scatter is under what it is printed to); and a leak rising with frequency keeps its figure and its tone however
    near the others read (test_a_capacitive_leak_rises_as_the_simulator_s_central_difference)."""
    errs = []
    for D, truth, over, r in _flat_leak_runs(50.0, 20, 17):
        w = D["worst"]
        assert w is not None
        if not w["bound"]:
            errs.append(w["db"] - truth)
    assert len(errs) >= 30
    assert np.max(np.abs(errs)) <= 0.1, errs


def test_a_bound_that_straddles_the_limit_is_not_graded():
    """channels-09-b16-1, gate-b16-n2: a flat leak 12 dB over the floor (truth 4.9 dB under a limit) gave the near-floor
    bound, its upper 99.9 % edge rounded up, and the verdict graded that bound as a figure: FAIL in 40 runs of 40. A bound
    passes where it is within the limit, fails only where the readings already put the worst over it (its value then
    only what the worst is at least), and is otherwise not graded, with words and a check."""
    lim_on = {"limits": {"on": True, "xtalk": -130.5}}
    seen_unsure = 0
    for D, truth, _, r in _flat_leak_runs(12.0, 20, 31, lim_on):
        lim = truth + 4.9
        v = E.verdict("xtalk", r, {"xtalk": lim})
        assert v is None or v["pass"], (truth, v)
        if D is r["directions"]["LR"] and r["channels"]["L"]["worst"] is not None and r["channels"]["L"]["worst"] > -130.5:
            seen_unsure += 1
            assert any(re.fullmatch(r"L: the worst crosstalk L→R is only known to be under -\d+ dB and at least -\d+\.\d dB: "
                                    r"whether it is under the -130\.5 dB limit can't be told, so L is not judged\.", c["text"])
                       for c in r["checks"] if c["level"] == "warn"), r["checks"]
    assert seen_unsure >= 5
    # the readings put the worst over a limit well under the truth: FAIL, its value only what the worst is at least
    for D, truth, _, r in _flat_leak_runs(22.0, 5, 32):
        v = E.verdict("xtalk", r, {"xtalk": truth - 6.0})
        assert v["pass"] is False and v["lowerBound"] == {"L": True, "R": True}, v
        assert all(truth - 6.0 < x <= truth + 0.05 for x in v["values"].values()), (truth, v)
    # by hand: a figure as it reads; a bound within the limit passes; under the noise everywhere with the bound over the
    # limit, nothing proves a fail
    ch = lambda **k: {"meas": "xtalk", "channels": {"L": dict({"worst": None, "worstIsBound": False, "under": None, "worstAtLeast": None}, **k)}}
    assert E.verdict("xtalk", ch(worst=-129.0), {"xtalk": -130.0})["pass"] is False
    assert E.verdict("xtalk", ch(worst=-131.0, worstIsBound=True, worstAtLeast=-136.0), {"xtalk": -130.0})["pass"] is True
    v = E.verdict("xtalk", ch(worst=-128.0, worstIsBound=True, worstAtLeast=-133.2), {"xtalk": -130.0})
    assert v is None
    assert E.xtalk_judged(ch(under=-125.0), "L", -130.0)[0] is None
    assert "L is not judged" in E.xtalk_judged(ch(under=-125.0), "L", -130.0)[1]
    v = E.verdict("xtalk", ch(worst=-120.0, worstIsBound=True, worstAtLeast=-126.04), {"xtalk": -130.0})
    assert v["pass"] is False and v["values"] == {"L": -126.04} and v["lowerBound"] == {"L": True}


def test_a_stop_at_the_loads_rating_names_the_rating_not_the_inputs():
    """Crosstalk at -6 dBV into a 20 dB amplifier with an 8 Ω load rated 1 W: the first step puts +14 dBV on the load,
    past the +9.0 dBV the rating allows. The job's error blamed the inputs' limit by leaving out what set it; it names
    the rating."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    s["session"].update(dut="device", device="An amplifier", load=8.0, loadWatts=1.0)
    s["xtalk"].update(pts="1", fft=16384, level=-6.0)
    with pytest.raises(E.MeasureError) as e:
        X.acquire(E.Ctx(qa, s))
    assert "+9.0 dBV this sweep may reach there, set by the 1 W the 8 Ω load is rated for" in str(e.value), str(e.value)


def _xt_rec(chans, lim):
    r = {"channels": chans}
    return {"meas": "xtalk", "results": r, "verdict": E.verdict("xtalk", r, {"xtalk": lim})}


def test_a_fail_on_the_worsts_lower_edge_reads_at_least_in_the_reports_figure():
    """channels-f09-b17-1: a flat leak 22 dB over the floor (truth -125.4 dB) against a -128.4 dB limit fails on
    worstAtLeast, the least the worst can be; the series table's figure printed that lower edge as '< −126 dB', saying
    the leak is under a level it is over."""
    from app import report as RP
    rec = _xt_rec({"L": {"worst": -123.0, "worstIsBound": True, "worstAtLeast": -126.92},
                   "R": {"worst": -123.0, "worstIsBound": True, "worstAtLeast": -126.91}}, -128.36)
    assert rec["verdict"]["pass"] is False and rec["verdict"]["lowerBound"] == {"L": True, "R": True}
    assert RP._figure(rec) == ("Worst crosstalk", "at least −126.9 dB")
    # a plain figure on one channel beside the other's lower edge: the worst is at least the larger, said so
    rec = _xt_rec({"L": {"worst": -120.0, "worstIsBound": True, "worstAtLeast": -126.0}, "R": {"worst": -125.0}}, -130.0)
    assert RP._figure(rec) == ("Worst crosstalk", "at least −125.0 dB")


def test_a_channel_left_ungraded_is_still_in_the_reports_figure():
    """channels-f09-b17-2: L→R only known to be under -124 dB (its bound straddles the limit, so L is not graded), R→L
    under the noise at -131.4: the verdict's values hold R alone and the figure said '< −131 dB', where the run's worst
    is only known to be under -124 dB."""
    from app import report as RP
    rec = _xt_rec({"L": {"worst": -123.4, "worstIsBound": True, "worstAtLeast": -129.0}, "R": {"worst": None, "under": -131.4}}, -126.96)
    assert rec["verdict"]["values"] == {"R": -131.4} and "L" in rec["verdict"]["unsure"]
    assert RP._figure(rec) == ("Worst crosstalk", "< −123 dB")


def test_a_pass_with_a_channel_not_graded_says_so_in_the_report_and_the_step():
    """gate-b17-n1: L→R only known to be under -124 dB (not graded), R→L under the noise and within the limit: the
    verdict passes on R alone, and the report's grade line, its series cell and a recipe's tally read a plain PASS, as
    if it covered the run; R's bound was printed bare ('R −131.4 dB'), as was the margin it passed by."""
    from app import report as RP
    from app import store as SO
    from app.controller import Controller
    rec = _xt_rec({"L": {"worst": -123.4, "worstIsBound": True, "worstAtLeast": -129.0}, "R": {"worst": None, "under": -131.4}}, -126.96)
    v = rec["verdict"]
    assert E.partly_graded(v) == ("R", "L") and v["upperBound"] == {"R": True}
    g = dict(RP.grade("xtalk", v), runId="r0007", measurement="xtalk")
    line = RP._grade_line(g)
    assert "Worst crosstalk R < −131 dB, limit −127 dB · PASS on R by at least 4.4 dB" in line, line
    assert line.endswith("(L: the worst crosstalk L→R is only known to be under −123 dB and at least −129.0 dB: whether it is under "
                         "the −126.96 dB limit can't be told, so L is not judged.)"), line
    assert RP._cell_grade(g, 3.0) == "PASS on R, L not judged"
    out = Controller._step_outcome([{"verdict": dict(v, limitsOn=True), "summary": "s", "runId": "r0007"}])
    assert out["pass"] is True and out["ungraded"] == {"L": v["unsure"]["L"]}
    assert RP._outcome({"state": "done", "passed": 1, "failed": 0, "steps": [{"pass": True, "ungraded": out["ungraded"], "state": "done"}]}) \
        == "ran through, 1 passed (1 on one channel only), 0 failed"
    assert SO._listed_part(dict(v, limitsOn=True), {"limits": {"on": True}}) == {"passOn": "R"}
    # a plain pass, or a fail with a channel not graded (a fail is the run's): none of that
    both = _xt_rec({"L": {"worst": -140.0}, "R": {"worst": -141.0}}, -130.0)["verdict"]
    assert E.partly_graded(both) is None and RP._cell_grade(dict(RP.grade("xtalk", both), runId="r1", measurement="xtalk"), 3.0) == "PASS"
    failed = _xt_rec({"L": {"worst": -123.4, "worstIsBound": True, "worstAtLeast": -129.0}, "R": {"worst": -120.0}}, -126.96)["verdict"]
    assert failed["pass"] is False and E.partly_graded(failed) is None
    assert Controller._step_outcome([{"verdict": dict(failed, limitsOn=True)}])["ungraded"] is None


def test_a_pass_on_one_channel_reads_so_in_the_readings_command_and_the_reports_run_lines():
    """channels-f10-b18-1: a crosstalk pass on R alone (L's bound straddles the limit, not graded): the readings command
    printed a plain 'PASS' and 'pass (R -131.4)', R's bound bare and L not mentioned; the report's run line and its runs
    together page read a plain PASS. Each says the channel the pass covers; the readings command gives R as '<' and why L
    isn't graded."""
    from app import client as CL
    from app import report as RP
    v = dict(_xt_rec({"L": {"worst": -123.4, "worstIsBound": True, "worstAtLeast": -129.0}, "R": {"worst": None, "under": -131.4}}, -126.96)["verdict"], limitsOn=True)
    lines = CL._verdict_lines(v, [])
    assert lines[0] == "PASS on R", lines
    assert lines[1] == "Worst crosstalk, limit -127: pass on R (R < -131)", lines
    assert lines[2] == v["unsure"]["L"] and lines[2].endswith("so L is not judged."), lines
    assert RP._part_words(v) == " on R, L not judged"
    # a plain pass on both channels: as before
    both = dict(_xt_rec({"L": {"worst": -140.0}, "R": {"worst": -141.0}}, -130.0)["verdict"], limitsOn=True)
    assert CL._verdict_lines(both, [])[0] == "PASS" and RP._part_words(both) == ""


def test_a_limit_no_channel_can_be_graded_against_is_said_not_graded():
    """b18-xtalk-both-ungraded: with both channels' bounds straddling the limit the verdict is None, and the window showed
    no grade at all; engine.ungraded gives each channel's words, and the results carry them as `ungraded`."""
    res = {"channels": {"L": {"worst": None, "under": -131.0}, "R": {"worst": None, "under": -130.0}}, "channelsPlayed": "LR"}
    assert E.verdict("xtalk", res, {"xtalk": -135.0}) is None
    ug = E.ungraded("xtalk", res, {"xtalk": -135.0})
    assert set(ug) == {"L", "R"} and ug["R"].endswith("so R is not judged."), ug
    # graded (a verdict), no limit, or another measurement: nothing
    assert E.ungraded("xtalk", res, {"xtalk": -120.0}) is None and E.ungraded("xtalk", res, {}) is None
    assert E.ungraded("thd", res, {"thd": -135.0}) is None


def test_the_results_say_which_channels_were_not_graded(tmp_path):
    """b18-xtalk-both-ungraded, through the controller: a demo crosstalk run with a limit tighter than either channel's
    floor carries no verdict and `ungraded` with each channel's words; with limits off, none."""
    from app.controller import Controller
    from app.store import Store
    ctl = Controller(Store(tmp_path / "p", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        ctl.new_project("U")
        ctl.patch_settings({"analyzer": {"settle": 0.1}, "xtalk": {"fft": 8192, "pts": "1"}, "limits": {"on": True, "xtalk": -200.0}})
        ctl.connect()
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
        ctl.wait_job(ctl.run("xtalk")["id"], 300)
        got = ctl.results("xtalk")
        chans = got["results"]["channels"]
        lim = min(ch["under"] for ch in chans.values() if ch.get("under") is not None) - 0.5
        ctl.patch_settings({"limits": {"xtalk": lim}})
        got = ctl.results("xtalk")
        assert got["verdict"] is None and set(got["ungraded"]) == {"L", "R"}, got.get("ungraded")
        ctl.patch_settings({"limits": {"on": False}})
        # (changed on purpose, 0.44.0: the run shown as measured says what was saved with it; regraded with Limits off, none)
        assert set(ctl.results("xtalk")["ungraded"]) == {"L", "R"}
        assert "ungraded" not in ctl.set_analysis("xtalk", "as measured", regrade=True, run=ctl.current["xtalk"])
    finally:
        ctl.shutdown()


def test_a_stored_run_s_top_tone_the_hum_was_in_says_so_in_the_report_as_in_the_window():
    """channels-f04-b9-1: a run stored before the marks carried 'hum': the window's top tile read the direction's hum list
    and said the hum at a tone beside it, the report's row said the tone beside it was under the noise."""
    from app.readings import readings_rows
    d = {"f": [950.0, 1000.0, 10000, 20000], "db": [-120.0, None, -110.0, None], "floor": [-140] * 4, "bound": [-131.0, -100.4, -131.0, -101.0],
         "driven": [0] * 4, "at10k": None, "hum": [20000], "mainsOther": [],
         "at20k": {"hz": 20000, "db": None, "floor": -101.0, "bound": True, "mixed": False},
         "worst": {"hz": 10000, "db": -110.0, "bound": False}, "counted": 2, "boundMax": -100.4, "floorBest": -140}
    by = {row[0]: row[1:] for row in readings_rows("xtalk", {"directions": {"LR": d, "RL": dict(d, hum=[])}, "level": -10})}
    top = by["At 20 kHz, L→R / R→L"]
    assert "(a bound: the hum at a tone beside it)" in top[0] and "below noise floor" not in top[0], top
    assert "below noise floor" in top[1], top                       # no hum there: as before
