"""Maximum output: the search for the level where distortion reaches a target, against an amplifier that clips."""
import math

import numpy as np
import pytest

from app import engine as E
from app import maxout as MO
from app import settings as ST
from app.readings import readings_rows
from qa403 import QA403
from qa403.fake import FakeAnalyzer


def amp(**kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **dict(dict(dut_gain_db=20.0, dut_clip_v=12.0), **kw))
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    return qa


def go(qa, **g):
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "Test amp", "load": 8.0},
                                          "maxout": dict({"fft": 8192}, **g)})
    raw = MO.acquire(E.Ctx(qa, s))
    return raw, MO.analyse(raw, s), s


def test_the_search_finds_where_distortion_reaches_the_target():
    raw, r, s = go(amp())
    L = r["channels"]["L"]
    assert r["mode"] == "One frequency" and r["target"] == 1 and r["targetDb"] == pytest.approx(-40.0)
    assert L["reached"] and 1.0 < L["volts"] < 8.5                     # a soft clip towards 12 V peak: 1 % well under 8.5 V RMS
    assert L["watts"] == pytest.approx(L["volts"] ** 2 / 8.0, rel=1e-3) and L["gain"] == pytest.approx(20.0, abs=1.0)
    assert L["genDbv"] == pytest.approx(L["dbv"] - L["gain"], abs=0.003)
    # the levels either side of the answer are a tenth of a dB apart, and distortion crosses 1 % between them
    gens = sorted(st["dbv"] for st in r["steps"])
    under = max(st["dbv"] for st in r["steps"] if st["L"]["thdn"] <= -40.0)
    over = min(st["dbv"] for st in r["steps"] if st["L"]["thdn"] > -40.0 and st["dbv"] > under)
    assert over - under <= MO.RESOLUTION_DB + 1e-6 and under <= L["genDbv"] <= over
    assert max(gens) <= under + MO.COARSE_DB + 1e-6                    # never more than one coarse step past the target
    assert len(r["steps"]) < 20
    rows = readings_rows("maxout", r)
    assert rows[0][0].startswith("Maximum output at 1 % THD+N") and rows[0][1].endswith("W")
    # a higher target gives more
    raw3, r3, _ = go(amp(), target=3)
    assert r3["channels"]["L"]["volts"] > L["volts"]


def test_a_device_that_never_gets_there_says_so():
    raw, r, s = go(amp(dut_gain_db=0.0, dut_clip_v=None))
    L = r["channels"]["L"]
    assert not L["reached"] and L["why"] == "the generator's limit" and L["genDbv"] == pytest.approx(0.0, abs=0.01)
    assert any("didn't reach" in c["text"] for c in r["checks"]) and "more than" in r["summary"]
    assert readings_rows("maxout", r)[0][1].startswith("more than")


def test_across_frequency_gives_the_power_bandwidth():
    raw, r, s = go(amp(), mode="Across frequency", start=100.0, stop=10000.0, pts="1")
    assert r["mode"] == "Across frequency" and len(r["points"]) >= 7
    assert all(p["L"]["reached"] for p in r["points"])
    vs = [p["L"]["volts"] for p in r["points"]]
    assert max(vs) / min(vs) < 1.15                                    # a clip that doesn't depend on frequency
    bw = r["channels"]["L"]["bandwidth"]
    assert bw["lo"]["beyond"] and bw["hi"]["beyond"]
    assert {st["grp"] for st in r["steps"]} == set(range(len(r["points"])))
    assert MO._half_power([(100, 10.0), (1000, 10.0), (10000, 4.0)], 10.0)["hi"]["hz"] == pytest.approx(3162.0, rel=0.01)


def test_the_burst_reads_its_own_distortion_and_the_headroom():
    fs = 48000
    f, spc = MO.burst_frequency(1000.0, fs)
    assert f == 1000.0 and spc == 48
    x, s0 = MO.burst_wave(fs, 16384, spc, -10.0)
    lead = (len(x) - 16384) // 2
    blk = x[lead:lead + 16384]
    peak = math.sqrt(2) * 10 ** (-10 / 20)
    assert np.max(np.abs(blk[s0:s0 + 20 * spc])) == pytest.approx(peak, rel=1e-3)
    assert np.max(np.abs(blk[s0 + 21 * spc:s0 + 60 * spc])) == pytest.approx(peak / 10, rel=1e-3)
    rd = MO.read_burst(blk, s0, spc, 0.0)
    assert rd["level"] == pytest.approx(-10.0, abs=0.01) and rd["thdn"] < -100
    clipped = np.clip(blk, -0.8 * peak, 0.8 * peak)
    assert -25 < MO.read_burst(clipped, s0, spc, 0.0)["thd"] < -10
    # through the app: a clip with no memory gives the burst what it gives a steady tone
    raw, r, s = go(amp(), mode="Burst")
    L = r["channels"]["L"]
    assert raw.arrays["bL"].shape[0] == len(raw.meta["bursts"]) >= 3
    assert L["reached"] and L["burst"]["reached"] and abs(L["burst"]["headroomDb"]) < 0.5
    w = r["burst"]["waveform"]
    assert len(w["L"]) == (MO.BURST_ON + 8) * spc and w["t0"] == pytest.approx(-4 * spc / fs)
    assert "headroom" in r["summary"]
    pytest.importorskip("matplotlib")
    from app import plots
    for view in ("search", "burst"):
        assert plots.render_png("maxout", r, s, view=view, width=500, height=260)[:4] == b"\x89PNG"


def test_settings_guard_the_search():
    with pytest.raises(ST.SettingsError):
        ST.validate_patch(ST.defaults(), {"maxout": {"startLevel": -10.0, "top": -20.0}})
    assert E.peak_level("maxout", ST.validate_patch(ST.defaults(), {"maxout": {"top": -6.0}})) == -6.0
    assert "maxout" in ST.SEQUENCED and E.verdict("maxout", {"channels": {}}, {}) is None


def test_harmonics_beyond_reach_are_refused_skipped_or_flagged():
    # 12.5 kHz at 48 kHz: H2 at 25 kHz lies beyond THD+N's 20 kHz band: refused outright
    with pytest.raises(E.MeasureError, match="second harmonic"):
        go(amp(), freq=10500.0)
    # 8 kHz: H2 (16 kHz) is in reach, H3 (24 kHz) isn't: the run goes, with a warning about symmetrical clipping
    raw, r, s = go(amp(dut_clip_v=None), freq=8000.0)
    assert any("third harmonic" in c["text"] for c in r["checks"]) and r["points"][0]["f"] == pytest.approx(8000.0, rel=0.01)
    # across frequency, the frequencies beyond reach are left out and listed
    raw, r, s = go(amp(dut_clip_v=None), mode="Across frequency", start=1000.0, stop=20000.0, pts="1")
    fs = [p["f"] for p in r["points"]]
    assert max(fs) < 10000.0 and any("Left out" in c["text"] and "20000 Hz" in c["text"] for c in r["checks"])
    assert MO.blind(5000.0, 20000.0) is None and MO.blind(7000.0, 20000.0) == "odd" and MO.blind(11000.0, 20000.0) == "all"


def test_compression_stops_the_search_where_the_metric_is_blind():
    # a symmetrically clipping amplifier at 8 kHz: its odd harmonics lie beyond the 20 kHz band, so THD+N never
    # reaches the target; the gain backstop stops the search instead of climbing to the ceiling
    raw, r, s = go(amp(dut_gain_db=26.0, dut_clip_v=12.0), freq=8000.0, startLevel=-40.0)
    L = r["channels"]["L"]
    assert not L["reached"] and L["why"] == "compression" and L["compressedDb"] >= MO.COMPRESS_DB
    assert L["volts"] < 12.0 and L["genDbv"] < -10.0            # stopped near the clip, not at the 0 dBV ceiling
    assert any("compressing or clipping" in c["text"] for c in r["checks"])
    assert any(st.get("compressed") for st in raw.meta["steps"])
    # at 1 kHz the same amplifier reaches 1 % THD+N before the backstop fires
    raw, r, s = go(amp(dut_gain_db=26.0, dut_clip_v=12.0), freq=1000.0, startLevel=-40.0)
    assert r["channels"]["L"]["reached"]
