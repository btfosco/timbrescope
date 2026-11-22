"""Maximum output: the search for the level where distortion reaches a target, against an amplifier that clips."""
import math
import re

import numpy as np
import pytest

from app import engine as E
from app import maxout as MO
from app import settings as ST
from app.readings import readings_rows
from qa403 import QA403
from qa403 import signals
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
    assert not L["reached"] and L["why"] == "the project's ceiling" and L["bound"] == "ge" and L["genDbv"] == pytest.approx(0.0, abs=0.01)
    assert any("didn't reach" in c["text"] for c in r["checks"]) and "more than" in r["summary"]
    assert readings_rows("maxout", r)[0][1].startswith("more than")


def test_across_frequency_gives_the_power_bandwidth():
    # to 6 kHz: the clip's third harmonic stays under 20 kHz, where THD counts it (at 10 kHz, sampled at 48 kHz, every
    # harmonic of a symmetric clip is past the Nyquist frequency: none is heard, and the search stops on compression)
    raw, r, s = go(amp(), mode="Across frequency", start=100.0, stop=6000.0, pts="1")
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
    assert max(fs) < 10000.0 and any("left out" in c["text"] and "20000 Hz" in c["text"] for c in r["checks"])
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


def test_thd_that_cannot_be_resolved_is_not_zero_distortion():
    """A28: the tone within two lobes of DC read THD -inf, mapped to -300 dB, and the search climbed 20 dB past clipping."""
    from types import SimpleNamespace
    assert MO._judge(SimpleNamespace(thd_db=None, thdn_db=-30.0), "THD") == (-30.0, "THD+N")
    assert MO._judge(SimpleNamespace(thd_db=-50.0, thdn_db=-30.0), "THD") == (-50.0, "THD")
    assert MO._judge(SimpleNamespace(thd_db=None, thdn_db=None), "THD") == (-300.0, "THD")
    raw, r, s = go(amp(), metric="THD", freq=20.0)                  # 20 Hz on an 8k FFT at 48 kHz: bin 3.4 before
    L = r["channels"]["L"]
    assert all(st["n"] == 131072 for st in raw.meta["steps"])        # the FFT grew until the tone sat on bin 32 or higher
    assert L["reached"] and 1.0 < L["volts"] < 8.5 and r["judgedByThdn"] == []
    assert not any("judged by THD+N" in c["text"] for c in r["checks"])


def test_half_power_edges_are_never_invented():
    """A29: the walk never tested its start nor clamped t: lo = hi = 800 Hz for a flat maximum under its rating, 1.5e21 Hz."""
    flat = [(100.0, 20.0), (1000.0, 20.0), (10000.0, 20.0)]
    hp = MO._half_power(flat, 26.0)                                    # rated 6 dB above what the device gives
    assert hp["lo"] is None and hp["hi"] is None and hp["underAtRef"] and hp["refDbv"] == 26.0 and hp["atRefDbv"] == 20.0
    hp = MO._half_power(flat, 20.0)                                    # flat at the reference: beyond both ends, no 800 Hz
    assert hp["lo"]["beyond"] and hp["hi"]["beyond"] and hp["lo"]["hz"] == 100.0 and hp["hi"]["hz"] == 10000.0
    hp = MO._half_power([(100.0, 20.0), (1000.0, 20.0), (10000.0, 19.9)], 20.0)   # a slight slope: no 1.5e21 Hz
    assert hp["hi"]["beyond"] and hp["hi"]["hz"] == 10000.0
    assert MO._half_power([(100, 10.0), (1000, 10.0), (10000, 4.0)], 10.0)["hi"]["hz"] == pytest.approx(3162.0, rel=0.01)
    # over the target at every level at 10 kHz: below the edge, which lies between 1 and 10 kHz
    hp = MO._half_power([(100.0, 10.0, "reached"), (1000.0, 10.0, "reached"), (10000.0, None, "over")], 10.0)
    assert hp["hi"]["hz"] == pytest.approx(3162.0, rel=0.01) and hp["hi"]["over"] and not hp["hi"]["beyond"]
    # a limit stopped the search at 100 Hz: unknown beyond 1 kHz
    hp = MO._half_power([(100.0, None, "limit"), (1000.0, 10.0, "reached"), (10000.0, 10.0, "reached")], 10.0)
    assert hp["lo"] == {"hz": 1000.0, "beyond": True, "unknown": True}
    assert MO._status({"reached": False, "why": "over the target at every level tried", "dbv": 1.0}) == "over"
    assert MO._status({"reached": False, "why": "the inputs' limit", "dbv": 1.0}) == "limit"
    assert MO._status({"reached": False, "why": "compression", "dbv": 1.0}) == "atmost"
    rows = readings_rows("maxout", {"meas": "maxout", "mode": "Across frequency", "metric": "THD+N", "target": 1, "freq": 1000.0, "summary": "x",
                                    "channelsPlayed": "LR", "loadOhms": 8.0, "steps": [], "points": [], "burst": None, "checks": [],
                                    "channels": {"L": {"reached": True, "dbv": 20.0, "volts": 10.0, "watts": 12.5, "genDbv": 0.0, "gain": 20.0, "hz": 1000.0,
                                                       "bandwidth": {"lo": None, "hi": None, "underAtRef": True, "refDbv": 26.0, "atRefDbv": 20.0}},
                                                 "R": {"reached": True, "dbv": 20.0, "volts": 10.0, "watts": 12.5, "genDbv": 0.0, "gain": 20.0, "hz": 1000.0,
                                                       "bandwidth": {"lo": {"hz": 1000.0, "beyond": True, "unknown": True}, "hi": {"hz": 3162.0, "beyond": False, "over": True}}}}})
    low = [r for r in rows if r[0] == "Half power, low"][0]
    assert low[1].startswith("already 6.0 dB under") and low[2].startswith("unknown beyond 1 kHz")


def test_both_channels_reach_their_own_maximum():
    """A30: the search followed the worse channel; the better one was left 'more than X: the inputs' limit'."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R"}, dut_gain_db=20.0, dut_clip_v=12.0)    # IN R unbalanced: 6 dB less, clips later
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    raw, r, s = go(qa)
    L, R = r["channels"]["L"], r["channels"]["R"]
    assert L["reached"] and R["reached"]
    assert R["genDbv"] == pytest.approx(L["genDbv"] + 6.0, abs=0.6)   # the same clip, 6 dB further up the generator
    assert R["volts"] == pytest.approx(L["volts"], rel=0.1)
    assert not any("didn't reach" in c["text"] for c in r["checks"])
    # the burst too
    rawb, rb, _ = go(qa, mode="Burst")
    assert rb["channels"]["L"]["burst"]["reached"] and rb["channels"]["R"]["burst"]["reached"]


def test_the_help_says_how_far_the_channel_that_crosses_first_is_driven_past_it():
    """loads-r1-1: the help said a device started under the target is never driven more than one 3 dB step past it;
    with channels 6 dB apart the search for the second drove the first 6.5 dB past its own 1 % point."""
    import json
    import os
    import app as A
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R"}, dut_gain_db=20.0, dut_clip_v=12.0)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    raw, r, s = go(qa, startLevel=-40.0, top=6.0)
    L, R = r["channels"]["L"], r["channels"]["R"]
    past = max(st["dbv"] for st in r["steps"]) - L["genDbv"]
    assert past > MO.COARSE_DB                                          # more than one step past L's own target
    assert past <= (R["genDbv"] - L["genDbv"]) + MO.COARSE_DB + 0.01      # at most the gap and one step more
    help_ = json.load(open(os.path.join(A.__path__[0], "ui", "help.json"), encoding="utf-8"))
    para = help_["topics"]["maxout"]["paras"][0]
    assert "the device is never driven more than one 3 dB step past it" not in para
    assert "the gap between the two channels’ maxima" in para and "one 3 dB step more" in para


def test_the_iso_list_holds_1_khz_and_a_search_over_at_the_start_climbs_through_noise():
    """A87: the 'ISO' list skipped 1 kHz (800 Hz stood in); A88: over at the first level the search went down to -80 dBV."""
    assert 1000.0 in E.step_points({"start": 20.0, "stop": 20000.0, "pts": "ISO", "spacing": "Log"}, "tvf")
    pts = MO.frequencies({"mode": "Across frequency", "start": 20.0, "stop": 20000.0, "pts": "1", "fft": 16384}, 48000)
    assert any(abs(math.log(f / 1000.0)) < math.log(1.02) for f in pts)
    # a device whose hum dominates at low levels (-70 - level dB) and whose distortion crosses 1 % at +10 dBV
    def metric(lv):
        return max(-70.0 - lv, -40.0 + 2.0 * (lv - 10.0))
    def measure(lv, judge=None):
        return {"lv": lv}, metric(lv), None
    steps, why = MO._search(measure, -35.0, 20.0, -40.0, lambda lv, w: None)
    assert why is None
    gens = [st["lv"] for st in steps]
    under = max(lv for lv in gens if metric(lv) <= -40.0)
    over = min(lv for lv in gens if metric(lv) > -40.0 and lv > under)
    assert under <= 10.0 <= over and over - under <= MO.RESOLUTION_DB + 1e-6 and min(gens) >= -35.0      # found at +10, never searched down
    # distortion over the target at the start and rising: the search still comes down to the maximum
    def rising(lv, judge=None):
        return {"lv": lv}, -40.0 + 2.0 * (lv - (-20.0)), None
    steps, why = MO._search(rising, -10.0, 20.0, -40.0, lambda lv, w: None)
    gens = [st["lv"] for st in steps]
    assert why is None and min(gens) < -20.0 and max(gens) <= -10.0 + MO.COARSE_DB + 1e-6


def test_the_half_power_reference_is_the_frequency_played_and_named():
    raw, r, s = go(amp(), mode="Across frequency", start=100.0, stop=10000.0, pts="1")
    L = r["channels"]["L"]
    assert L["refHz"] == pytest.approx(1000.0, rel=0.02) and L["bandwidth"] is not None
    assert all(p["played"] is not None for p in r["points"])


def test_a_compression_stop_reads_at_most_and_a_small_power_in_milliwatts():
    """W-15: the search the gain's fall stopped reads 'at most' the figure, with how far the gain fell, in the summary
    (which the headline and the recipe row show) and the readings; 'more than' stays for a limit (the ceiling). A power
    under a watt in its own words: 7.17 mW, never 0.007167 W or 5e-06 W."""
    raw, r, s = go(amp(dut_gain_db=26.0, dut_clip_v=12.0), freq=8000.0, startLevel=-40.0)
    L = r["channels"]["L"]
    assert L["why"] == "compression"
    assert ": at most " in r["summary"] and "more than" not in r["summary"]
    assert f"(the gain fell {L['compressedDb']:g}" in r["summary"] or "(the gain fell " in r["summary"]
    assert readings_rows("maxout", r)[0][1].startswith("at most ")
    # into a line stage's load: milliwatts
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=0.0, dut_clip_v=3.0)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "Line stage", "load": 10000.0},
                                          "maxout": {"fft": 8192, "startLevel": -20.0}})
    r = MO.analyse(MO.acquire(E.Ctx(qa, s)), s)
    assert re.search(r": (more than )?\d+(\.\d+)? (mW|µW) / ", r["summary"]), r["summary"]
    assert not re.search(r"\d\.\d{4,} W|e-0", r["summary"])


def go_session(qa, session, **g):
    s = ST.validate_patch(ST.defaults(), {"session": dict({"dut": "device", "device": "Test amp", "load": 8.0}, **session),
                                          "maxout": dict({"fft": 8192}, **g)})
    raw = MO.acquire(E.Ctx(qa, s))
    return raw, MO.analyse(raw, s), s


def test_a_search_the_loads_rating_stopped_names_the_rating_not_the_inputs():
    raw, r, s = go_session(amp(), {"loadWatts": 0.5})
    L = r["channels"]["L"]
    assert not L["reached"] and L["why"] == "the load's rating" and L["dbv"] <= E.parts_limit(s)[0] + 0.01
    texts = [c["text"] for c in r["checks"]]
    assert any("stopped short of the 0.5 W the 8 Ω load is rated for" in t and "at the highest level" in t for t in texts), texts
    assert not any("inputs' limit" in t for t in texts)
    assert MO._status(L) == "limit"
    assert MO.limit_reason(ST.validate_patch(ST.defaults(), {"path": {"extL": -20.0, "extR": -20.0, "extMaxV": 2.0}}))[0] == "the divider's limit"
    assert MO.limit_reason(ST.defaults()) == ("the inputs' limit", "")


def test_a_device_over_the_target_at_every_level_gets_no_figure():
    # second harmonic rising with the level, noise falling: never as low as 0.1 % THD+N
    raw, r, s = go_session(amp(dut_clip_v=None, dut_noise=3e-4, distortion=(0.006, 0.0)), {}, target=0.1)
    L = r["channels"]["L"]
    assert not L["reached"] and L["why"].startswith("over the target")
    assert r["summary"] == "Maximum output at 0.1 % THD+N: over the target at every level / over the target at every level"
    row = readings_rows("maxout", r)[0]
    assert row[1] == row[2] == "over the target at every level"
    assert any("at the highest level" in c["text"] for c in r["checks"])


def test_the_rated_margin_is_given_only_for_a_maximum_found():
    raw, r, s = go_session(amp(dut_clip_v=None), {"rated": 50, "ratedUnit": "W"})
    L = r["channels"]["L"]
    assert not L["reached"] and L["bound"] == "ge" and "againstRatedDb" not in L
    assert not any(row[0].strip() == "against the rated output" for row in readings_rows("maxout", r))
    raw, r, s = go_session(amp(), {"rated": 1, "ratedUnit": "W"})        # one that clips: reached, so a margin
    assert r["channels"]["L"]["reached"] and r["channels"]["L"]["againstRatedDb"] is not None


def test_the_short_term_time_follows_the_fft_size():
    raw, r, s = go(amp(), fft=8192)
    texts = [c["text"] for c in r["checks"] if c["text"].startswith("Short-term")]
    assert texts and "about 0.26 s" in texts[0], texts                   # (8192 + 2 × 2048 lead-in and tail) / 48 kHz


def test_a_gain_that_rises_with_the_level_is_not_compression():
    # noise at the bottom, a cubic term at the top that expands the gain: over 1 % everywhere, and nothing compresses
    raw, r, s = go_session(amp(dut_clip_v=None, dut_noise=0.003, distortion=(0.0, 0.5)), {})
    L = r["channels"]["L"]
    assert L["why"] == "over the target at every level tried", L
    assert not any(st.get("compressed") for st in raw.meta["steps"])
    assert not any("compressing" in c["text"] for c in r["checks"])
    seen = []
    assert MO._drop(seen, -10.0, 21.0) == 0.0 and MO._drop(seen, -20.0, 20.0) == 0.0     # a lower level after a higher: no fall
    assert MO._drop(seen, -5.0, 18.5) == pytest.approx(2.5)                               # a higher level, gain under the lower ones'


def test_the_burst_says_what_played():
    raw, r, s = go(amp(), mode="Burst")
    b = r["burst"]
    assert b["cyclesOn"] == 20 and b["cyclesBefore"] == 212                # (2048 lead-in + 8160) / 48 frames a cycle
    rows = [row[0] for row in readings_rows("maxout", r)]
    assert "Burst output (20 cycles at 1 kHz after 212 at −20 dB)" in rows, rows
    assert not any("cycles in 500" in x for x in rows)


@pytest.mark.parametrize("extra_ms", [0.0, 1.0, 2.5, 5.0, 20.0])
def test_the_burst_is_found_where_a_device_with_its_own_delay_puts_it(extra_ms):
    # read from the analyzer's own delay with two cycles of margin, a device's delay of 2.5 ms or more (DSP, class D)
    # put the read on the burst's edge or its -20 dB part: the burst search ran to the floor or the ceiling
    qa = amp(latency=46.3036 + extra_ms * 48)
    raw, r, s = go(qa, mode="Burst")
    L = r["channels"]["L"]
    assert L["reached"] and L["burst"]["reached"], L["burst"]
    assert abs(20 * math.log10(L["burst"]["volts"] / L["volts"])) < 0.1 and abs(L["burst"]["volts"] - 2.896) < 0.03
    assert abs(L["burst"]["headroomDb"]) <= 0.1
    steady = max(st["dbv"] for st in raw.meta["steps"])
    assert all(b["dbv"] >= steady - 2 * MO.COARSE_DB - 1e-6 and b["dbv"] < raw.meta["top"] - 1e-6 for b in raw.meta["bursts"])
    assert r["burst"]["deviceDelayMs"] == pytest.approx(extra_ms, abs=0.1)
    assert all(f["placed"] for b in raw.meta["bursts"] for f in b["found"].values())


def test_a_recording_with_no_burst_in_it_reads_nothing():
    fs = 48000
    _, spc = MO.burst_frequency(1000.0, fs)
    x, s0 = MO.burst_wave(fs, 16384, spc, -10.0)
    lead = (len(x) - 16384) // 2
    steady = np.sin(2 * np.pi * np.arange(16384) / spc)               # a tone with no step in it: nowhere to read a burst
    rd = MO.burst_at(steady, s0, spc, 0.0, fs)
    assert not rd["placed"] and rd["level"] is None and rd["thdn"] is None
    late = np.concatenate([np.zeros(700), x[lead:lead + 16384]])[:16384]   # 700 frames late: found there
    rd = MO.burst_at(late, s0, spc, 0.0, fs)
    assert rd["placed"] and rd["start"] == s0 + 700 and rd["level"] == pytest.approx(-10.0, abs=0.01) and rd["stepDb"] > 19


def test_the_burst_and_the_steady_search_play_one_frequency_and_say_which():
    # 9 kHz at 96 kHz: the burst needs a whole number of frames a cycle (11: 8727 Hz), and the steady search played 8988 Hz,
    # so the headroom compared two frequencies and nothing said so
    qa = QA403(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=12.0), relock_s=0, sample_rate=96000)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    s["analyzer"]["rate"] = 96000
    s = ST.validate_patch(s, {"session": {"dut": "device", "device": "Test amp", "load": 8.0},
                              "maxout": {"fft": 8192, "mode": "Burst", "freq": 9000.0, "band": "20-80k"}})
    r = MO.analyse(MO.acquire(E.Ctx(qa, s)), s)
    fb = 96000 / 11
    assert r["freq"] == pytest.approx(fb, rel=1e-3) and r["points"][0]["played"] == pytest.approx(fb, rel=1e-3)
    assert r["burst"]["hz"] == pytest.approx(fb, rel=1e-3) and r["askedHz"] == 9000.0
    assert "at 8.73 kHz" in r["summary"], r["summary"]
    rows = [row[0] for row in readings_rows("maxout", r)]
    assert any(x.startswith("Maximum output") and "8.73 kHz" in x for x in rows) and any(x.startswith("Burst output (20 cycles at 8.73 kHz") for x in rows), rows
    # 9 kHz at 48 kHz: 8 frames a cycle at least, 6 kHz the nearest: refused before anything plays
    s48 = ST.validate_patch(ST.defaults(), {"maxout": {"mode": "Burst", "freq": 9000.0}})
    with pytest.raises(E.MeasureError, match=r"nearest to 9 kHz is 6 kHz"):
        MO.frequencies(s48["maxout"], 48000)
    with pytest.raises(E.MeasureError, match=r"are 5.33 kHz and 6 kHz"):
        MO.frequencies(dict(s48["maxout"], freq=5650.0), 48000)
    assert MO.frequencies(dict(s48["maxout"], freq=1000.0), 48000) == [1000.0]


def test_the_burst_at_the_ceiling_plays_and_stays_under_it():
    # the burst's edges ring past the sine's peak (0.017 % at 1 kHz, 0.6 % at 10 kHz, 8 frames a cycle): scaled on its
    # samples, the burst at 0 dBV was refused by the ceiling check, and the search, which climbs to 0 dBV, stopped there
    qa = QA403(FakeAnalyzer(), relock_s=0, settle_s=0)
    qa.connect()
    qa.arm(0.0)
    for f in (1000.0, 10000.0):
        _, spc = MO.burst_frequency(f, 48000)
        x, s0 = MO.burst_wave(48000, 16384, spc, 0.0)
        qa._check_ceiling(x)
        fine = np.abs(signals._oversampled(np.concatenate([x, np.zeros(4096)]), 16)).max()
        assert math.sqrt(2) * 0.99 < fine <= math.sqrt(2) * (1 + 1e-6), f
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, realtime=50)
    qa = QA403(fake, relock_s=0, settle_s=0.05)
    qa.connect()
    qa.arm(ST.CEILING_DBV)
    s = ST.validate_patch(ST.defaults(), {"path": {"mode": "Unbalanced"}, "session": {"dut": "none"},
                                          "maxout": {"mode": "Burst", "freq": 1000.0, "startLevel": -6.0}})
    r = MO.analyse(MO.acquire(E.Ctx(qa, s)), s)
    assert r["burst"] and "more than 1 V" in r["summary"], r["summary"]



def test_a_pinned_output_range_stops_the_search_at_the_generators_limit(tmp_path):
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    try:
        c.new_project("Pin")
        c.patch_settings({"analyzer": {"settle": 0.1, "outRange": -2}, "path": {"mode": "Unbalanced"},
                          "maxout": {"startLevel": -12.0, "top": 0.0, "fft": 8192}})
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
        j = c.wait_job(c.run("maxout")["id"], 120)
        assert j["state"] == "done", j
        r = c.results("maxout")["results"]
        L = r["channels"]["L"]
        assert not L["reached"] and L["why"] == "what the outputs can give" and "the output range pinned at -2 dBV" in L["whyMore"]
        assert L["genDbv"] <= -2.0 - 0.5 + 1e-6
    finally:
        c.shutdown()


def test_across_frequency_the_summary_says_its_frequency_its_power_bandwidth_and_what_was_left_out():
    """Across frequency, the summary's figure is the one at 1 kHz, and says so; then the power bandwidth it found (a
    band edge at the end of what was measured reads 'or lower' / 'or higher'), and the frequencies left out (beyond the
    reach of the metric at this sample rate): never only the 1 kHz figure, as if it were a bandwidth."""
    raw, r, s = go(amp(), mode="Across frequency", start=20.0, stop=20000.0, pts="1")
    bw = r["channels"]["L"]["bandwidth"]
    assert bw["lo"]["beyond"] and bw["hi"]["beyond"]
    lead = r["summary"].split(" · ")[0]
    assert lead.startswith("Maximum output at 1 % THD+N at 1 kHz: ")
    from app import words as W
    assert f"power bandwidth {W.hz(bw['lo']['hz'])} or lower to {W.hz(bw['hi']['hz'])} or higher (−3 dB against its maximum at 1 kHz)" in r["summary"]
    assert "left out: 10 kHz, 20 kHz (beyond the reach of THD+N)" in r["summary"]
    one = go(amp(), freq=1000.0)[1]                                       # one frequency: as it was
    assert one["summary"].startswith("Maximum output at 1 % THD+N: ") and "bandwidth" not in one["summary"]


def test_the_summary_gives_the_input_that_reaches_the_target():
    """A phono stage's overload is quoted as its input at the target: the summary gives the input for it beside the
    output (where every channel reached the target; one that didn't has no input for it)."""
    from app import words as W
    raw, r, s = go(amp())
    L, R = r["channels"]["L"], r["channels"]["R"]
    want = " / ".join(W.volts(10 ** (ch["genDbv"] / 20)) for ch in (L, R))
    assert f" · input for it {want}" in r["summary"] and r["summary"].split(" · ")[0].startswith("Maximum output at 1 % THD+N: ")
    never = go(amp(dut_gain_db=0.0, dut_clip_v=None))[1]
    assert "input for it" not in never["summary"]


def test_a_search_that_can_t_read_its_metric_refuses_rather_than_climb(monkeypatch):
    """A tone too few FFT bins up reads no THD+N: judged as -300 dB the search climbed until the gain fell 3 dB into
    clipping and quoted 'at most' a figure at 1 % THD+N it never read (20 Hz on an 8k FFT did). The FFT now grows for
    THD+N as for THD; where it couldn't, the search refuses."""
    raw, r, s = go(amp(dut_clip_v=4.0, dut_knee=0.9), freq=20.0, startLevel=-30.0)
    assert r["channels"]["L"]["reached"] and raw.meta["blocks"][0] > 8192
    from qa403 import sweep as SW
    monkeypatch.setattr(SW, "adaptive_n", lambda f, fs, n: n)            # an FFT that can't grow
    with pytest.raises(E.MeasureError, match=r"at 20 Hz THD\+N reads nothing on an FFT of 8192 points.*larger FFT"):
        go(amp(dut_clip_v=4.0, dut_knee=0.9), freq=20.0, startLevel=-30.0)


def _thd_truth(target, gain=10.0, clip=12.0, knee=0.75, n=1 << 14, kk=341):
    """The output (V RMS) where THD (H2 to H11, the harmonics alone) of the fake's knee clipper reaches `target` (a
    ratio), computed apart from the app: a bin-centred sine through the same curve."""
    t = np.arange(n)

    def thd(a):
        v = gain * a * math.sqrt(2) * np.sin(2 * np.pi * kk * t / n)
        x = np.abs(v) / clip
        y = np.sign(v) * clip * np.where(x > knee, knee + (1 - knee) * np.tanh((x - knee) / (1 - knee)), x)
        Y = np.abs(np.fft.rfft(y)) / n * 2
        return math.sqrt(sum(Y[kk * m] ** 2 for m in range(2, 12))) / Y[kk], Y[kk] / math.sqrt(2)
    lo, hi = 0.01, 3.0
    for _ in range(60):
        m = math.sqrt(lo * hi)
        lo, hi = (m, hi) if thd(m)[0] < target else (lo, m)
    return thd(lo)[1]


def test_thd_with_no_harmonic_over_its_floor_is_under_it_not_unresolved():
    """loads2-25: THD read -inf where no harmonic stood above the noise, and the search took that for 'unresolved, the
    tone too close to DC' and judged by THD+N: a 20 dB amplifier with 20 mV of its own noise (THD+N never under 0.2 %)
    read 'at most 52 µW', '2.26 W / 102 mW' or 'at most 49 µW' at 0.1 % THD by the seed, driven to 0 dBV (7 % THD) on
    the way; true 7.01 V, 6.14 W. -inf is a reading under THD's floor; NaN (harmonics unread) still lets THD+N stand in."""
    from types import SimpleNamespace
    v, by = MO._judge(SimpleNamespace(thd_db=-math.inf, thdn_db=-30.0), "THD")
    assert by == "THD" and v < -60.0
    assert MO._judge(SimpleNamespace(thd_db=float("nan"), thdn_db=-30.0), "THD") == (-30.0, "THD+N")
    assert MO._readable(SimpleNamespace(thd_db=-math.inf, thdn_db=float("nan")), "THD")
    truth = _thd_truth(0.001)
    assert truth == pytest.approx(7.01, abs=0.01)
    for seed in (1, 2, 3):
        raw, r, s = go(amp(dut_knee=0.75, dut_noise=20e-3, seed=seed), metric="THD", target=0.1, fft=16384)
        L = r["channels"]["L"]
        assert L["reached"] and 20 * math.log10(L["volts"] / truth) == pytest.approx(0.0, abs=0.2), (seed, L)
        assert r["judgedByThdn"] == [] and not any("too close to DC" in c["text"] for c in r["checks"])
        assert "THD+N judged" not in str(r)
        # never more than one coarse step past the crossing: the ceiling (0 dBV, 7 % THD) isn't visited
        assert max(st["dbv"] for st in r["steps"]) <= L["genDbv"] + MO.COARSE_DB + 0.01, (seed, [st["dbv"] for st in r["steps"]])


def test_thd_on_a_clean_device_names_no_false_cause():
    """loads2-25 (loads2-9): with 3 mV of noise or none the figure was right, but a check said THD 'couldn't be resolved
    (the tone sits too close to DC)' with the tone on bin 171, and the Search tile said THD+N judged."""
    for noise, target in ((0.0, 1), (3e-3, 0.1)):
        raw, r, s = go(amp(dut_knee=0.75, dut_noise=noise), metric="THD", target=target)
        L = r["channels"]["L"]
        assert L["reached"] and 20 * math.log10(L["volts"] / _thd_truth(target / 100)) == pytest.approx(0.0, abs=0.2)
        assert r["judgedByThdn"] == [] and not any("too close to DC" in c["text"] for c in r["checks"])


def test_thd_whose_floor_lies_over_the_target_gives_at_most():
    """Where THD's floor at the highest level read under the target lies over the target, where THD passed it can't be
    told: the maximum is at most the output of the next level, its THD standing clear of its floor, said so with the
    floor, never a crossing it didn't measure."""
    raw, r, s = go(amp(dut_knee=0.75, dut_noise=100e-3), metric="THD", target=0.1)
    L = r["channels"]["L"]
    assert not L["reached"] and L["why"] == "THD floor" and L["floorDb"] > -60.0 and L["at"] > -60.0
    assert L["volts"] >= _thd_truth(0.001)                                   # an upper bound, and true
    assert r["summary"].startswith("Maximum output at 0.1 % THD: at most ")
    assert readings_rows("maxout", r)[0][1].startswith("at most ")
    assert any(c["text"].startswith("IN L: at 1000 Hz THD's floor (") and "at most the figure given" in c["text"] for c in r["checks"])
    assert not any("didn't reach" in c["text"] for c in r["checks"])
    # a step under its floor by the analysis' own reading is a bound, an unresolved one is THD+N standing in
    assert MO._step_value({"thd": None, "thdn": -30.0, "harmonicsUnread": True}, "thd", -60.0) == (-30.0, False)
    assert MO._step_value({"thd": None, "thdn": -30.0, "thdFloor": -55.0}, "thd", -60.0) == (-55.0, True)
    assert MO._step_value({"thd": -57.5, "thdn": -30.0, "thdFloor": -51.3}, "thd", -60.0) == (-51.3, True)   # a noise bin, under the floor
    assert MO._step_value({"thd": -45.0, "thdn": -30.0, "thdFloor": -51.3}, "thd", -60.0) == (-45.0, False)


def _floor_rows(*spec):
    """Rows as analyse builds them for THD: (gen, out, thd or None, floor); a THD under a floor over -60 dB is a bound."""
    rows = []
    for gen, out, thd, floor in spec:
        v, b = MO._step_value({"thd": thd, "thdn": -30.0, "thdFloor": floor}, "thd", -60.0)
        rows.append({"thd": v, "bound": b, "gen": gen, "out": out, "compressed": None, "overloaded": False, "floor": floor})
    return rows


def test_a_floor_over_the_target_at_the_top_names_no_limit_and_gives_no_more_than():
    """gate-b4-n1: the highest level read under the target was under a floor over it (0.1 % THD, 30 mV of noise, a 16k
    FFT) and the levels read over the target lay below it: _crossing gave None, and the point said 'more than 196 mW:
    the inputs' limit', the output 20 dB under that limit, where the readings say neither."""
    noisy = _floor_rows((-21.0, -1.0, None, -50.61), (-19.125, 0.85, -58.3, -53.26), (-19.032, 0.94, -54.45, -53.47),
                        (-18.938, 1.03, -53.36, -54.16), (-18.75, 1.22, -52.49, -53.89), (-18.0, 1.96, -54.73, -54.38))
    p = MO._point(noisy, "thd", -60.0, 8.0, 0.0, "the inputs' limit", stop="level", recorded=True)
    assert p["why"] == MO.FLOOR_HID and p["bound"] == "none" and p["dbv"] is None, p
    assert p["floorGenDbv"] == -18.0 and p["floorDb"] == pytest.approx(-54.38)
    # a level read clear under the target lower down: more than that, never the top's output
    p = MO._point(_floor_rows((-30.0, -10.0, -65.0, -70.0)) + noisy, "thd", -60.0, 8.0, 0.0, "the inputs' limit", stop="level", recorded=True)
    assert p["why"] == MO.FLOOR_HID and p["bound"] == "ge" and p["dbv"] == -10.0 and p["at"] == -65.0, p
    # a level over the target above the floor, its THD near its own floor (noise adds to THD): no upper bound
    p = MO._point(_floor_rows((-24.0, -4.0, None, -48.0), (-21.0, -1.0, None, -51.0), (-18.0, 2.0, -53.0, -54.0)), "thd", -60.0, 8.0, 0.0)
    assert p["why"] == MO.FLOOR_HID and p["dbv"] is None, p
    # ... one standing clear of its floor is: at most its output
    p = MO._point(_floor_rows((-24.0, -4.0, None, -48.0), (-21.0, -1.0, None, -51.0), (-18.0, 2.0, -40.0, -54.0)), "thd", -60.0, 8.0, 0.0)
    assert p["why"] == "THD floor" and p["bound"] == "le" and p["dbv"] == 2.0, p


def test_a_noisy_device_under_a_low_thd_target_gets_no_untrue_bound():
    """gate-b4-n1: THD rising steadily with level (0.1 % at 2 V peak out, so at -17 dBV in: 250 mW into 8 ohms) under
    30 mV of noise: L said 'more than 196 mW: the inputs' limit' and R 'at most 196 mW', its readings over the target
    noise near THD's floor. Every figure given is now a true bound, and no limit is named."""
    truth = (2.0 / math.sqrt(2)) ** 2 / 8.0
    raw, r, s = go(amp(dut_noise=0.03, seed=1, distortion=(0.001, 0.0)), metric="THD", target=0.1, fft=16384)
    for c in "LR":
        ch = r["channels"][c]
        assert not ch["reached"] and ch["why"] in ("THD floor", MO.FLOOR_HID), (c, ch)
        if ch["bound"] == "le":
            assert ch["watts"] >= truth, (c, ch)
        elif ch["bound"] == "ge":
            assert ch["watts"] <= truth, (c, ch)
    assert not any("inputs' limit" in c["text"] for c in r["checks"])
    assert any(c["text"].startswith("IN L: at 1000 Hz THD's floor (") and "a larger FFT lowers the floor" in c["text"] for c in r["checks"])


def test_the_help_says_how_far_a_floor_over_the_target_lets_the_search_go():
    """gate-b4-n2: the help promised a channel started under the target is never driven more than one 3 dB step past it;
    where THD's floor lies over the target a level under that floor counts as under, and a noisy device was driven 5 dB
    past where its THD passed 0.1 %. It says what the search keeps to, and where the floor lets it go further."""
    import json
    import os
    import app as A
    help_ = json.load(open(os.path.join(A.__path__[0], "ui", "help.json"), encoding="utf-8"))
    para = help_["topics"]["maxout"]["paras"][0]
    assert "one 3 dB step past the highest level it read under the target" in para
    assert "until THD stands over its floor" in para
    assert "at most the next level’s output" not in help_["topics"]["maxout"]["paras"][1]


class _Uneven(FakeAnalyzer):
    """OUT R reaches the device 6 dB down (a balance control off centre): the right channel needs 6 dB more to clip."""
    def _process(self, out, delay, started, frames_before, rng):
        from qa403 import protocol as P
        l, r_ = (a.copy() for a in P.deinterleave_out(out))
        return super()._process(P.interleave_out(l, r_ * 0.5), delay, started, frames_before, rng)


def test_the_compression_flag_is_each_channels_own():
    """loads2-26: the gain's fall was kept per step, the larger of the two, and read for both channels: at 8 kHz (H3 out
    of the band, so only the backstop stops the search) with R 6 dB lower in gain, R read 'at most 1.09 W' and L's
    1.01 dB fall, its own gain having fallen 0.13 dB; its maximum is the same 3.69 W, reached 6 dB later."""
    fake = _Uneven(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=26.0, dut_clip_v=12.0)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    raw, r, s = go(qa, freq=8000.0, startLevel=-40.0)
    L, R = r["channels"]["L"], r["channels"]["R"]
    assert L["why"] == "compression" and L["watts"] == pytest.approx(3.69, rel=0.02)
    # R's own maximum, found by its own fall 6 dB further up, never L's figure or L's fall
    assert R["watts"] == pytest.approx(3.69, rel=0.05) and R["watts"] > 2.0 and R["genDbv"] > L["genDbv"] + 5.0
    assert "1.09 W" not in r["summary"]
    for st in raw.meta["steps"]:
        comp = st.get("compressed")
        assert comp is None or isinstance(comp, dict)
        if comp and st["dbv"] <= L["genDbv"] + 0.01:
            assert set(comp) == {"L"}                                     # where L fell first, R hadn't
    rstep = min((st for st in raw.meta["steps"] if (st.get("compressed") or {}).get("R")), key=lambda st: st["dbv"])
    assert R["why"] == "compression" and R["compressedDb"] == pytest.approx(rstep["compressed"]["R"], abs=0.01)
    assert R["genDbv"] == pytest.approx(rstep["dbv"], abs=0.01)
    # a run kept before: one figure a step, the larger drop; each channel's own fall is worked out again from its own
    # gains (safety2-14-again: applied to both, it gave R L's fall and L's level)
    import copy
    old = copy.deepcopy(raw)
    for st in old.meta["steps"]:
        if st.get("compressed"):
            st["compressed"] = max(st["compressed"].values())
    r_old = MO.analyse(old, s)
    assert r_old["channels"]["R"]["why"] == "compression" and r_old["channels"]["R"]["genDbv"] == pytest.approx(R["genDbv"], abs=0.01)
    assert r_old["channels"]["L"]["genDbv"] == pytest.approx(L["genDbv"], abs=0.01)
    assert MO._compressed({"compressed": 1.2}, "R") == 1.2 and MO._compressed({"compressed": {"L": 1.2}}, "R") is None


def test_a_channel_with_no_signal_is_left_out_and_named():
    """loads2-1: both channels played, IN R getting nothing (a dead channel, a mono amplifier): its noise read THD+N
    +30 dB, over the target at every level, so the search judged by the worse channel came down to -78 dBV, where the
    noise in the gain readings tripped the compression flag for both: 'at most 0 W / at most 0 W', nothing saying IN R
    had no signal. L's maximum at 1 % is 1.05 W."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": None}, dut_gain_db=20.0, dut_clip_v=12.0)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    raw, r, s = go(qa)
    L, R = r["channels"]["L"], r["channels"]["R"]
    assert L["reached"] and 10 * math.log10(L["watts"] / 1.05) == pytest.approx(0.0, abs=0.1)
    assert R["why"] == "no signal" and R["dbv"] is None and R["watts"] is None and R["genDbv"] is None
    assert r["noSignal"] == {"R": [1000.0]} and raw.meta["silent"] == [["R"]]
    assert any(c["text"].startswith("IN R: no signal at any level tried") and "connected and working" in c["text"] for c in r["checks"])
    assert not any("compressing" in c["text"] for c in r["checks"]) and "at most" not in r["summary"]
    assert min(st["dbv"] for st in r["steps"]) >= -40.0
    assert r["summary"].startswith("Maximum output at 1 % THD+N: 1.05 W / no signal")
    rows = readings_rows("maxout", r)
    assert rows[0][2] == "—"
    # the burst likewise: the dead input doesn't steer it
    raw, r, s = go(qa, mode="Burst")
    assert r["channels"]["L"]["burst"]["reached"] and r["channels"]["R"]["burst"]["why"] == "no signal"
    assert raw.meta["burst_silent"] == ["R"]


def test_the_analyzers_own_clipping_is_no_maximum_output():
    """loads2-8: input range pinned at 0 dBV under a 20 dB amplifier clipping at 12 V: the step that overloaded the
    input is the analyzer's clipping, not the device's; the maximum is more than the last clean output, said why."""
    raw, r, s = go(amp(), range=0)
    assert any(st["overloaded"] for st in r["steps"])
    L = r["channels"]["L"]
    assert not L["reached"] and L["bound"] == "ge" and L["why"] == "the input range"
    assert L["volts"] == pytest.approx(0.89, abs=0.02) and L["watts"] < 0.1     # the last clean step, not 1.04 V / 135 mW
    assert r["summary"].startswith("Maximum output at 1 % THD+N: more than 98.7 mW")
    texts = [c["text"] for c in r["checks"]]
    assert any(t.startswith("IN L: the analyzer's input clipped above -1.0 dBV out: the maximum is more than 98.7 mW") for t in texts), texts
    assert any(c["level"] == "bad" and "input clipped" in c["text"] for c in r["checks"])
    assert readings_rows("maxout", r)[0][1] == "more than 0.0987 W"


class _Muting(FakeAnalyzer):
    """An amplifier whose protection mutes its output above trip_v RMS: resetting when the level drops, or latching."""
    def __init__(self, *a, trip_v=10.0, latch=False, **kw):
        super().__init__(*a, **kw)
        self.trip_v, self.latch, self.tripped, self.gain0 = trip_v, latch, False, self.dut_gain

    def _process(self, out, delay, started, frames_before, rng):
        from qa403 import protocol as P
        out_range = P.OUTPUT_RANGES_DBV[self.registers.get(P.REG_OUTPUT_RANGE, 0)]
        lo, ro = P.deinterleave_out(out)
        dl, dr = self.cal.dac_db[out_range]
        peak = max(float(np.abs(P.dac_to_volts(lo, out_range, dr)).max()), float(np.abs(P.dac_to_volts(ro, out_range, dl)).max())) * 2 * self.gain0
        over = peak / math.sqrt(2) > self.trip_v
        self.tripped = self.tripped or (over and self.latch)
        self.dut_gain = 0.0 if (over or self.tripped) else self.gain0
        return super()._process(out, delay, started, frames_before, rng)


@pytest.mark.parametrize("latch,least", [(False, 12.0), (True, 6.0)])
def test_an_output_that_collapses_is_no_crossing(latch, least):
    """loads2-3: muted above 10 V, the muted step's THD+N is no distortion: the maximum is more than the last clean output
    (it read 14 µW, reached, interpolated into the mute)."""
    fake = _Muting(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=26.0, latch=latch)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    raw, r, s = go(qa)
    L = r["channels"]["L"]
    assert not L["reached"] and L["bound"] == "ge" and L["why"] == "the output collapsed" and L["watts"] >= least, L
    assert L["gain"] == pytest.approx(26.0, abs=0.1)
    assert "more than" in r["summary"] and "µW" not in r["summary"]
    assert any(c["text"].startswith("IN L: above ") and "(muting, protection or fold-back): the maximum is more than" in c["text"]
               for c in r["checks"]), r["checks"]


def test_a_search_stopped_by_at_most_says_so():
    """loads2-16: At most -20 dBV stopped it, 38 dB under what the generator can give: named, not 'the generator's limit'."""
    raw, r, s = go(amp(), top=-20.0)
    L = r["channels"]["L"]
    assert not L["reached"] and L["bound"] == "ge" and L["why"] == "the At most you set" and L["whyMore"] == "the At most you set, -20.0 dBV"
    assert raw.meta["stops"] == [{"L": "ceiling", "R": "ceiling"}]
    assert any("didn't reach 1 % THD+N: the At most you set, -20.0 dBV" in c["text"] for c in r["checks"])


def test_a_run_read_again_with_another_band_does_not_blame_the_inputs():
    """loads2-16: searched with 20-80k at 96 kHz (it crossed), read again 20-20k or A-weighted the levels tried don't
    cross: said so, with the band the search ran with, never 'the inputs' limit'."""
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=12.0)
    qa = QA403(fake, relock_s=0, sample_rate=96000)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    s["analyzer"]["rate"] = 96000
    s = ST.validate_patch(s, {"session": {"dut": "device", "device": "Test amp", "load": 8.0},
                              "maxout": {"fft": 8192, "freq": 8000.0, "band": "20-80k"}})
    raw = MO.acquire(E.Ctx(qa, s))
    assert MO.analyse(raw, s)["channels"]["L"]["reached"]
    for patch in ({"band": "20-20k"}, {"weight": "A"}):
        r = MO.analyse(raw, ST.validate_patch(s, {"maxout": patch}))
        L = r["channels"]["L"]
        assert not L["reached"] and L["bound"] == "ge"
        assert L["why"] == "not reached as read now" and L["whyMore"] == (
            "not at the levels tried, read with the band, weighting and window set now; "
            "the search ran with the 20 Hz to 43.2 kHz band, no weighting, the Hann window"), L
        assert any(t.startswith("IN L didn't reach 1 % THD+N: not at the levels tried, read with the band") for t in [c["text"] for c in r["checks"]])
        assert not any("limit" in c["text"] for c in r["checks"]), r["checks"]


def test_every_point_carries_its_bound():
    raw, r, s = go(amp())
    assert r["channels"]["L"]["bound"] == "eq"
    assert MO._status({"reached": False, "why": "the output collapsed", "dbv": 1.0, "bound": "ge"}) == "limit"
    assert MO._status({"reached": False, "why": "compression", "dbv": 1.0, "bound": "le"}) == "atmost"
    assert MO._status({"reached": False, "why": "over the target at every level tried", "dbv": 1.0, "bound": "none"}) == "over"
    # an interpolated crossing never lies under an output already read under the target
    x = MO._crossing([{"gen": -10.0, "out": 10.0, "thdn": -60.0}, {"gen": -9.0, "out": 9.0, "thdn": -20.0}], "thdn", -40.0)
    assert x["out"] == pytest.approx(10.0)


def test_a_point_only_at_most_a_figure_never_puts_the_half_power_edge_beyond_the_sweep():
    """loads2-28: a compression point ('at most') counted as a maximum reached: the walk stepped over it and said 'beyond
    10 kHz' where the true 1 % maximum fell 3 dB at 7.6 kHz. Such a point settles the edge only when it lies 3 dB or more
    under the reference (the edge then no further out); short of that the edge is unknown beyond the last maximum."""
    assert MO._status({"reached": False, "why": "compression", "dbv": 1.0, "bound": "le"}) == "atmost"
    assert MO._status({"reached": True, "dbv": 1.0, "bound": "eq"}) == "reached"
    assert MO._status({"reached": False, "why": "THD floor", "dbv": 1.0, "bound": "le"}) == "atmost"
    # at most 4 dB under at 10 kHz: the edge lies between 1 and 10 kHz, at most where the line crosses -3 dB
    hp = MO._half_power([(100.0, 10.0, "reached"), (1000.0, 10.0, "reached"), (10000.0, 6.0, "atmost")], 10.0)
    assert hp["hi"]["atMost"] and not hp["hi"]["beyond"] and hp["hi"]["hz"] == pytest.approx(10 ** 3.75, rel=0.01)
    # at most 2.6 dB under: the true maximum may lie past -3 dB or not: unknown beyond 1 kHz
    hp = MO._half_power([(100.0, 10.0, "reached"), (1000.0, 10.0, "reached"), (10000.0, 7.4, "atmost")], 10.0)
    assert hp["hi"] == {"hz": 1000.0, "beyond": True, "unknown": True}
    # an at-most point is never the reference: 100 Hz is, and the walk up ends unknown at the at-most 1 kHz
    hp = MO._half_power([(100.0, 10.0, "reached"), (1000.0, 10.0, "atmost"), (10000.0, 10.0, "reached")], 10.0, 1000.0)
    assert hp["lo"] == {"hz": 100.0, "beyond": True} and hp["hi"] == {"hz": 100.0, "beyond": True, "unknown": True}

    class Emph:
        """1 + j f / fc before the clipper (sign +1) or its inverse after it (-1): flat small-signal, a maximum that falls."""
        def __init__(self, fc, sign):
            self.fc, self.sign, self.load_ohm = fc, sign, 8.0

        def h(self, f):
            g = 1 + 1j * np.asarray(f, dtype=float) / self.fc
            return g if self.sign > 0 else 1 / g

        def apply(self, v, fs, carry=None, key=""):
            v = np.asarray(v, dtype=float)
            size = 1 << int(np.ceil(np.log2(2 * len(v))))
            f = np.fft.rfftfreq(size, 1.0 / fs)
            return np.fft.irfft(np.fft.rfft(v, size) * self.h(f), size)[:len(v)]

    # 192 kHz, band 20 Hz - 20 kHz: at 10 kHz the third harmonic is out of reach, so the backstop stops the search there
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=12.0,
                        dut_in=Emph(4000.0, +1), dut_out=Emph(4000.0, -1))
    qa = QA403(fake, relock_s=0, sample_rate=192000)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    s["analyzer"]["rate"] = 192000
    s = ST.validate_patch(s, {"session": {"dut": "device", "device": "Test amp", "load": 8.0},
                              "maxout": {"fft": 16384, "mode": "Across frequency", "start": 1000.0, "stop": 10000.0, "pts": "ISO"}})
    r = MO.analyse(MO.acquire(E.Ctx(qa, s)), s)
    top = r["points"][-1]["L"]
    assert top["bound"] == "le" and top["why"] == "compression"
    hi = r["channels"]["L"]["bandwidth"]["hi"]
    assert hi.get("unknown") or (hi.get("atMost") and hi["hz"] <= 10000.0), hi
    assert not (hi.get("beyond") and not hi.get("unknown"))
    row = [x for x in readings_rows("maxout", r) if x[0] == "Half power, high"][0]
    assert row[1].startswith("unknown beyond") or row[1].startswith("at most"), row
    assert "or higher" not in r["summary"].split("power bandwidth")[-1].split(" to ")[-1]


def test_the_rated_power_bandwidth_says_where_an_edge_is_unknown_and_its_reference():
    """loads2-28 (rows): the rated bandwidth's rows dropped `unknown` ('beyond 39.6 Hz' beside the half-power row's
    'unknown beyond 39.6 Hz'), and 'already X dB under at 1 kHz' named 1 kHz whatever the reference was."""
    ch = {"reached": True, "dbv": 20.0, "volts": 10.0, "watts": 12.5, "genDbv": 0.0, "gain": 20.0, "hz": 632.8, "refHz": 632.8125,
          "bandwidth": {"lo": None, "hi": None, "underAtRef": True, "refDbv": 21.2, "atRefDbv": 20.0},
          "ratedBandwidth": {"lo": {"hz": 39.5508, "beyond": True, "unknown": True}, "hi": {"hz": 4998.0, "beyond": False, "atMost": True}}}
    rows = readings_rows("maxout", {"meas": "maxout", "mode": "Across frequency", "metric": "THD+N", "target": 1, "freq": 632.8, "summary": "x",
                                    "channelsPlayed": "LR", "loadOhms": 8.0, "steps": [], "points": [], "burst": None, "checks": [],
                                    "channels": {"L": dict(ch), "R": dict(ch)}})
    get = lambda name: [r for r in rows if r[0] == name][0]
    assert get("Power bandwidth (half the rated power), low")[1] == "unknown beyond 39.6 Hz"
    assert get("Power bandwidth, high")[1] == "at most 5 kHz"
    assert get("Half power, low")[1] == "already 1.2 dB under at 633 Hz"


class _Sagging(FakeAnalyzer):
    """A supply that sags when the tone is held: an acquisition longer than hold_s plays into a clip level sag_db lower."""
    def __init__(self, *a, sag_db=1.0, hold_s=2.0, **kw):
        super().__init__(*a, **kw)
        self.sag_db, self.hold_s, self.full = sag_db, hold_s, self.dut_clip_v

    def _stream(self, out):
        from qa403 import protocol as P
        fs = P.RATE_CODES[self.registers.get(P.REG_SAMPLE_RATE, 0)]
        long = len(out) / P.FRAME_BYTES / fs > self.hold_s
        self.dut_clip_v = self.full * (10 ** (-self.sag_db / 20) if long else 1.0)
        return super()._stream(out)


@pytest.mark.parametrize("sag", [0.0, 1.0])
def test_the_confirmation_is_judged_by_the_distortion_held(sag):
    """loads2-7: a supply sagging 1 dB once the tone is held moves a clipped tone's fundamental only about 0.2 dB, so
    'Confirmed ... within 0.23 dB' was given while THD+N held read 3 % against the 1 % found."""
    fake = _Sagging(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.75, sag_db=sag)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    raw, r, s = go(qa, confirm="On")
    texts = [(c["level"], c["text"]) for c in r["checks"]]
    held = max(r["confirms"][0]["metricAgain"].values())
    if sag == 0:
        assert held <= -40.0 + MO.CONFIRM_METRIC_DB
        assert any(lv == "ok" and t.startswith("Confirmed") and "THD+N" in t for lv, t in texts), texts
    else:
        assert held > -40.0 + MO.CONFIRM_METRIC_DB                       # about 3.1 %
        assert not any(t.startswith("Confirmed") for _, t in texts), texts
        warn = [t for lv, t in texts if lv == "warn" and "THD+N read" in t]
        assert warn and "against the 1 % found" in warn[0] and "held maximum is lower" in warn[0], texts
        assert re.search(r"THD\+N read (2\.[5-9]|3\.[0-6])\d* %", warn[0]), warn[0]


@pytest.mark.parametrize("sag", [0.0, 1.0])
def test_a_run_read_again_names_the_band_its_held_reading_was_taken_with(sag):
    """loads-06-b8-1: read again A-weighted, the result no longer finds 1 %, yet the confirm words gave the held THD+N
    (read as the run was taken, unweighted) against 'the 1 % found' and 'the short-term figure', naming neither."""
    fake = _Sagging(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=12.0, dut_knee=0.75, sag_db=sag)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    raw, r, s = go(qa, confirm="On")
    r2 = MO.analyse(raw, ST.validate_patch(s, {"maxout": {"weight": "A"}}))
    held = [c["text"] for c in r2["checks"] if c["text"].startswith(("Confirmed", "Held"))]
    assert held, r2["checks"]
    for t in held:
        assert "no weighting" in t and "as the search ran" in t and "short-term figure" not in t, t
    first = [c["text"] for c in r["checks"] if c["text"].startswith(("Confirmed", "Held"))]
    assert first and not any("as the search ran" in t for t in first)             # as run, nothing to name


@pytest.mark.parametrize("connected", [4.0, 8.0])
def test_a_rating_into_another_load_is_compared_by_its_voltage_and_named(connected):
    """loads2-12: rated 50 W into 8 Ω, 4 Ω connected: '81 W ... −0.9 dB against rated' (by power it is +2.1 dB) and
    'half the rated power' for a bandwidth read against the rating's 20 V; nothing named the 20 V or the 8 Ω."""
    sess = {"load": connected, "rated": 50.0, "ratedUnit": "W", "ratedLoad": 8.0}
    for mode in ("One frequency", "Across frequency"):
        extra = {} if mode == "One frequency" else {"start": 200.0, "stop": 5000.0, "pts": "1"}
        raw, r, s = go_session(amp(dut_gain_db=30.0, dut_clip_v=74.6), sess, mode=mode, **extra)
        rows = readings_rows("maxout", r)
        names = [row[0] for row in rows]
        assert r["channels"]["L"]["reached"] and r["channels"]["L"]["againstRatedDb"] is not None
        assert r["ratedVolts"] == pytest.approx(20.0) and r["ratedLoad"] == 8.0
        if connected == 4.0:
            assert r["ratedByVolts"] and "dB against the rated 20 V (50 W into 8 Ω)" in r["summary"], r["summary"]
            assert "  against the rated output's voltage (20 V)" in names, names
            assert not any("half the rated power" in n for n in names) and "half the rated power" not in r["summary"]
            if mode == "Across frequency":
                assert "Power bandwidth (3 dB under the rated output's voltage, 20 V), low" in names, names
                assert "power bandwidth" not in r["summary"] or "(−3 dB against the rated 20 V)" in r["summary"], r["summary"]
        else:
            assert not r["ratedByVolts"] and re.search(r"dB against rated( ·|$)", r["summary"]), r["summary"]
            assert "  against the rated output" in names and "20 V" not in r["summary"]
            if mode == "Across frequency":
                assert "Power bandwidth (half the rated power), low" in names, names


def test_a_compressed_top_under_a_floor_over_the_target_still_gives_at_most():
    """loads-f03-b9-1: a clipping device at 8 kHz (its third harmonic beyond THD's reach) under 100 mV of noise, its THD
    floor over the 0.1 % target at every level: the gain's fall bounds it ('at most 248 mW'), but the floor's case came
    first and gave a dash, naming a compressed level as 'read under' the target. Compression is over the target as the
    search judged it, and its bound stands whatever THD did under its floor; the words don't say THD was seen under it."""
    rows = _floor_rows((-21.0, -1.3, None, -46.4), (-18.0, 1.3, None, -50.4), (-16.032, 2.91, None, -53.9),
                       (-15.938, 2.97, None, -54.0), (-15.0, 3.66, None, -54.4))
    rows[3]["compressed"], rows[4]["compressed"] = 1.01, 1.25
    p = MO._point(rows, "thd", -60.0, 8.0, 0.0, "the inputs' limit", stop=None, recorded=True)
    assert p["why"] == "compression" and p["bound"] == "le" and p["dbv"] == 2.97 and p["compressedDb"] == 1.01, p
    assert p["floorGenDbv"] == -16.032 and p["floorDb"] == pytest.approx(-53.9)
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=3.0, dut_noise=0.1, seed=1)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    raw, r, s = go(qa, metric="THD", target=0.1, freq=8000)
    for c in "LR":
        ch = r["channels"][c]
        assert ch["why"] == "compression" and ch["bound"] == "le" and ch["watts"] >= 0.2, (c, ch)
    assert r["summary"].startswith("Maximum output at 0.1 % THD: at most ") and "before 0.1 %" not in r["summary"]
    assert any(c["text"].startswith("IN L: at 8000 Hz the gain had fallen") and "isn't known" in c["text"]
               and "before THD reached" not in c["text"] for c in r["checks"])
    assert not any("maximum output isn't known" in c["text"] for c in r["checks"])


def test_thd_over_the_target_by_no_more_than_noise_near_its_floor_is_no_crossing():
    """loads-f03-b9-2: 10 mV of noise, a 32k FFT, 0.1 % THD: THD's floor 1 to 4 dB under the target, noise in the
    harmonics' bins read THD 1.5 dB over it where the truth was 4 dB under, and 'reached 90 mW' was given for a device
    that reaches 0.1 % at 250 mW. A level over the target near its floor is no crossing: more than the last level under."""
    truth = (2.0 / math.sqrt(2)) ** 2 / 8.0                      # THD 0.1 % at 2 V peak out (-17 dBV in): 250 mW
    for seed in (3, 4):
        raw, r, s = go(amp(dut_noise=0.01, seed=seed, distortion=(0.001, 0.0)), metric="THD", target=0.1, fft=32768)
        for c in "LR":
            ch = r["channels"][c]
            if ch["bound"] == "eq":
                assert 10 * math.log10(ch["watts"] / truth) == pytest.approx(0.0, abs=1.0), (seed, c, ch)
            else:
                assert ch["bound"] == "ge" and ch["watts"] <= truth, (seed, c, ch)
            if ch["why"] == MO.NEAR_FLOOR:
                assert any(k["text"].startswith(f"IN {c}: at 1000 Hz THD read ") and "more than the figure given" in k["text"]
                           for k in r["checks"])
    # a floor 20 dB under the target: the level read just over it counts as read
    rows = [{"thd": -61.0, "bound": False, "gen": -21.0, "out": -1.0, "compressed": None, "overloaded": False, "floor": -80.0},
            {"thd": -59.8, "bound": False, "gen": -20.9, "out": -0.9, "compressed": None, "overloaded": False, "floor": -80.0}]
    assert MO._point(rows, "thd", -60.0, 8.0, 0.0)["bound"] == "eq"
    rows[1]["floor"] = -63.0                                     # 3 dB under: noise can put it there
    p = MO._point(rows, "thd", -60.0, 8.0, 0.0)
    assert p["why"] == MO.NEAR_FLOOR and p["bound"] == "ge" and p["dbv"] == -1.0 and p["nearGenDbv"] == -20.9, p
    rows[1]["thd"] = -50.0                                       # standing clear of it: a crossing
    assert MO._point(rows, "thd", -60.0, 8.0, 0.0)["bound"] == "eq"


def test_the_search_goes_no_further_on_a_floor_over_the_target_and_says_how_far_it_played():
    """gate-b9-n3: where THD's floor lies over the target the search can't see the crossing, and climbed on judged by
    that floor in silence. It climbs only as far as the floor would take to come under the target and one step more,
    not at all once the floor rose back over the target above a level read clear under it, and the run says so."""
    assert not MO._floor_stop(-27.0, (-30.0, -50.0), [], -60.0)          # 10 dB over at -30: may climb to -17
    assert not MO._floor_stop(-17.0, (-30.0, -50.0), [], -60.0)
    assert MO._floor_stop(-16.9, (-30.0, -50.0), [], -60.0)
    assert MO._floor_stop(-27.0, (-27.0, -50.0), [-30.0], -60.0)        # read clear under at -30, the floor back over
    rows = _floor_rows((-30.0, -10.0, None, -50.0), (-27.0, -7.0, None, -52.0))
    p = MO._point(rows, "thd", -60.0, 8.0, 0.0, stop="thd floor", recorded=True)
    assert p["why"] == MO.FLOOR_HID and p.get("floorStop") is True, p
    assert MO._point(rows, "thd", -60.0, 8.0, 0.0, stop="level", recorded=True).get("floorStop") is None
    # a run whose floor hid the target with levels read over it above: the check says how far it played past
    raw, r, s = go(amp(dut_noise=0.3, seed=1, distortion=(0.001, 0.0)), metric="THD", target=0.1)
    L = r["channels"]["L"]
    assert L["why"] == MO.FLOOR_HID, L
    assert any(k["text"].startswith("IN L: at 1000 Hz THD's floor (") and "The search played on to " in k["text"]
               and "driven past where THD passed the target" in k["text"] for k in r["checks"])
    # the floor's own case (at most a level standing clear of it) says the search climbed on judged by it
    raw, r, s = go(amp(dut_knee=0.75, dut_noise=100e-3), metric="THD", target=0.1)
    assert any("the search climbed on judged by that floor" in k["text"] for k in r["checks"])


class _NoiseWithTheSignalOnL:
    """Noise on IN L in proportion to the signal (k of its RMS, in the 20 kHz band): its THD floor stays over a low target."""
    def __init__(self, k, seed=1):
        self.k, self.rng = k, np.random.default_rng(seed)

    def apply(self, v, fs, carry=None, key=""):
        if key.endswith("IN L"):
            rms = float(np.sqrt(np.mean(np.asarray(v, float) ** 2)))
            return v + self.rng.normal(0.0, self.k * rms * np.sqrt((fs / 2) / 19980.0), len(v))
        return v


class _NoiseWithTheSignalOnR:
    """Noise on IN R in proportion to the signal (k of its RMS): its THD floor stays over a low target at every level."""
    def __init__(self, k, seed=7):
        self.k, self.rng = k, np.random.default_rng(seed)

    def apply(self, v, fs, carry=None, key=""):
        if key.endswith("IN R"):
            return v + self.k * np.sqrt(np.mean(v ** 2)) * self.rng.normal(0.0, 1.0, len(v))
        return v


def test_a_channel_stopped_on_its_floor_is_not_driven_on_by_the_other_channels_search():
    """gate-b10-n1, loads-f08-b10-1: two channels played, one's THD floor over the target and the other clean. The search
    stopped on the blind channel's floor, then the clean channel's own search climbed on with both outputs playing: the
    blind one went 6 dB past its stop, its THD unseen, and its check said the search 'stopped climbing there'. The other
    channel's search now goes no higher than that stop, and says so; the blind channel's words are then true."""
    for qa, blind, clean in ((amp(distortion=(2e-5, 0.0), dut_hp=_NoiseWithTheSignalOnL(1e-2)), "L", "R"),
                             (amp(dut_clip_v=40.0, seed=1, dut_out=_NoiseWithTheSignalOnR(0.03)), "R", "L")):
        raw, r, s = go(qa, metric="THD", target=0.1)
        assert raw.meta["stops"] == [{blind: "thd floor", clean: "held"}], raw.meta["stops"]
        stop = raw.meta["floor_stops"][0][blind]
        assert max(st["dbv"] for st in raw.meta["steps"]) <= stop + 1e-9          # nothing played past the floor's stop
        B, C = r["channels"][blind], r["channels"][clean]
        assert B["why"] == MO.FLOOR_HID and B.get("floorStop") is True, B
        assert C["why"] == f"held where IN {blind}'s search stopped" and C["bound"] == "ge" and C["genDbv"] == pytest.approx(stop, abs=0.01), C
        text = next(k["text"] for k in r["checks"] if k["text"].startswith(f"IN {blind}: at 1000 Hz THD's floor ("))
        assert "stopped climbing there rather than drive the device on" in text and "The search played on to " not in text, text
        held = next(k["text"] for k in r["checks"] if k["text"].startswith(f"IN {clean} didn't reach 0.1 % THD"))
        assert f"went no higher than {stop:.1f} dBV in, where IN {blind}'s search stopped on its THD floor" in held, held
        assert r["summary"].split(": ", 1)[1].split(" / ")[0 if clean == "L" else 1].startswith("more than "), r["summary"]


def test_a_floor_stop_is_said_to_have_held_only_where_nothing_played_above_it():
    """A run kept before the other channel's search was held (no floor_stops), two channels played, R's search played
    6 dB past L's floor stop: floorStop said L's search stopped there. Said where L was played alone, or where the run
    recorded its stop and nothing played above it."""
    rows = _floor_rows((-30.0, -10.0, None, -50.0), (-27.0, -7.0, None, -52.0), (-21.0, -1.0, None, -53.0))
    kw = dict(stop="thd floor", recorded=True)
    assert MO._point(rows, "thd", -60.0, 8.0, 0.0, **kw).get("floorStop") is True                       # alone
    assert MO._point(rows, "thd", -60.0, 8.0, 0.0, alone=False, **kw).get("floorStop") is None           # kept before
    assert MO._point(rows, "thd", -60.0, 8.0, 0.0, alone=False, floor_at=-27.0, **kw).get("floorStop") is None
    assert MO._point(rows, "thd", -60.0, 8.0, 0.0, alone=False, floor_at=-21.0, **kw).get("floorStop") is True
    clean = _floor_rows((-30.0, -10.0, -80.0, -120.0), (-21.0, -1.0, -75.0, -120.0))
    p = MO._point(clean, "thd", -60.0, 8.0, 0.0, stop="held", recorded=True, held=("R", -21.0), alone=False)
    assert p["why"] == "held where IN R's search stopped" and p["bound"] == "ge" and "went no higher than -21.0 dBV in" in p["whyMore"], p



class _FixedNoiseOnL:
    """Noise of a fixed level on IN L (`volts` in the 20 kHz band): its THD floor falls as the level rises."""
    def __init__(self, volts, seed=1):
        self.volts, self.rng = volts, np.random.default_rng(seed)

    def apply(self, v, fs, carry=None, key=""):
        if key.endswith("IN L"):
            return v + self.rng.normal(0.0, self.volts * np.sqrt((fs / 2) / 19980.0), len(v))
        return v


@pytest.mark.parametrize("volts", [0.3, 0.1])
def test_a_channel_on_its_floor_alone_goes_no_further_than_a_step_past_the_others_crossing(volts):
    """gate-b11-n3: two channels played, L's THD floor over the target at every level, R clean. R crossed at -21.5 dBV
    in, then L's own search, judged by its floor, played both outputs on to -9 dBV in, 12.5 dB past R's crossing, with
    nothing of L's THD seen. It now goes no further than one 3 dB step past R's crossing, and says so."""
    raw, r, s = go(amp(distortion=(0.001, 0.0), dut_hp=_FixedNoiseOnL(volts)), metric="THD", target=0.1)
    assert raw.meta["stops"] == [{"L": "held", "R": None}], raw.meta["stops"]
    by, x = raw.meta["held_past"][0]["L"]
    R = r["channels"]["R"]
    assert by == "R" and R["reached"] and x == pytest.approx(R["genDbv"], abs=0.2)
    assert max(st["dbv"] for st in raw.meta["steps"]) <= x + MO.COARSE_DB + 1e-6      # one step past R's crossing at most
    L = r["channels"]["L"]
    assert L["why"] == MO.FLOOR_HID and L["heldPast"] == {"channel": "R", "genDbv": pytest.approx(x, abs=1e-3)}, L
    text = next(k["text"] for k in r["checks"] if k["text"].startswith("IN L: at 1000 Hz THD's floor ("))
    assert f"went no further than one 3 dB step past where IN R reached the target ({x:.1f} dBV in)" in text, text
    # a channel with harmonics clear of its floor still climbs to its own crossing: R needing 8 dB more drive than L
    fake = _Down(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=28.0, dut_clip_v=13.5, dut_knee=0.9)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    raw, r, s = go(qa, startLevel=-30.0, top=0.0, metric="THD", target=0.1)
    L, R = r["channels"]["L"], r["channels"]["R"]
    assert raw.meta["stops"] == [{"L": None, "R": None}] and raw.meta["held_past"] == [{}]
    assert L["reached"] and R["reached"] and R["genDbv"] == pytest.approx(L["genDbv"] + 8.0, abs=0.2), (L, R)
    # held past another's crossing, read now where its THD isn't under its floor: the words still say why it stopped
    clean = _floor_rows((-30.0, -10.0, -80.0, -120.0), (-21.0, -1.0, -75.0, -120.0))
    p = MO._point(clean, "thd", -60.0, 8.0, 0.0, stop="held", recorded=True, past=("R", -24.0), alone=False)
    assert p["why"] == "held past where IN R crossed" and p["bound"] == "ge" and "one 3 dB step past -24.0 dBV in" in p["whyMore"], p


class _Down(FakeAnalyzer):
    """OUT R reaches the device `down` dB lower than OUT L (a balance control, one channel's input pad)."""
    down = 8.0

    def _process(self, out, delay, started, frames_before, rng):
        from qa403 import protocol as P
        l, r_ = (a.copy() for a in P.deinterleave_out(out))
        return super()._process(P.interleave_out(l, r_ * 10 ** (-self.down / 20)), delay, started, frames_before, rng)


@pytest.mark.parametrize("down", [3.0, 5.0, 8.0])
def test_one_channels_compression_is_never_the_others(down):
    """safety2-14: two identical stages (28 dB, clipping at 13.5 V), R needing `down` dB more drive. L's gain fell first;
    the step's flag was the larger fall of either channel and read for both, so R read 'at most 3.14 W (the gain fell
    1.3 dB before 1 %)' with 8 dB more needed, its own gain flat and its THD+N at -103 dB: its maximum is L's 11.3 W."""
    fake = _Down(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=28.0, dut_clip_v=13.5, dut_knee=0.9)
    fake.down = down
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    raw, r, s = go(qa, startLevel=-30.0, top=0.0)
    L, R = r["channels"]["L"], r["channels"]["R"]
    assert L["reached"] and R["reached"], (L, R)
    assert abs(10 * math.log10(R["watts"] / L["watts"])) < 0.1
    assert R["genDbv"] == pytest.approx(L["genDbv"] + down, abs=0.2)
    assert "at most" not in r["summary"] and "gain fell" not in r["summary"]
    assert not any("IN R" in k["text"] and "gain had fallen" in k["text"] for k in r["checks"])


def test_a_limit_the_other_channel_reached_first_is_named():
    """A limit stopped both channels (the inputs' limit at L's output, the device clipping far above it), R 6 dB lower: R
    read 'more than 15.6 W: the inputs' limit', its own outputs 6 dB under that limit. Its figure stays a lower bound,
    and the words say whose limit it was."""
    fake = _Uneven(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=40.0, dut_clip_v=200.0)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    raw, r, s = go(qa, startLevel=-40.0)
    L, R = r["channels"]["L"], r["channels"]["R"]
    assert raw.meta["stops"] == [{"L": "level", "R": "level"}]
    assert L["why"] == "the inputs' limit" and L["bound"] == "ge" and "otherFirst" not in L
    assert R["bound"] == "ge" and not R["reached"] and R["dbv"] == pytest.approx(L["dbv"] - 6.0, abs=0.2)
    assert R["why"] == "IN L reached its limit first" and R["otherFirst"] == "L"
    assert "IN L reached the inputs' limit first, 6.0 dB higher than IN R" in R["whyMore"]
    assert r["summary"].split(": ", 1)[1].count("more than ") == 2 and "at most" not in r["summary"]
    assert any(k["text"].startswith("IN R didn't reach 1 % THD+N: IN L reached the inputs' limit first") for k in r["checks"])
    # a limit that stopped both where they stood level is both channels' own
    pts = MO._point([{"gen": -10.0, "out": 20.0, "thdn": -80.0, "compressed": None, "overloaded": False, "floor": None, "bound": False}],
                    "thdn", -40.0, 8.0, 0.0, stop="level", recorded=True)
    lv = [(-10.0, {"L": 20.0, "R": 19.5})]
    MO._other_first(pts, "R", lv, "the inputs' limit", (0.0, 0.0))
    assert pts["why"] == "the inputs' limit"
    # the input range: judged at the analyzer's inputs, a divider on IN L taking its level under R's
    pts = dict(pts, why="the input range")
    MO._other_first(pts, "R", [(-10.0, {"L": 26.0, "R": 20.0})], "the inputs' limit", (-10.0, 0.0))
    assert pts["why"] == "the input range"
    MO._other_first(pts, "R", [(-10.0, {"L": 26.0, "R": 20.0})], "the inputs' limit", (0.0, 0.0))
    assert pts["why"] == "IN L reached its limit first" and "clipped on IN L first" in pts["whyMore"]


def _down_qa(down):
    fake = _Down(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=28.0, dut_clip_v=13.5, dut_knee=0.9)
    fake.down = down
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    return qa


@pytest.mark.parametrize("mode", ["One frequency", "Burst"])
@pytest.mark.parametrize("down", [1.5, 2.0])
def test_a_channel_that_crosses_inside_the_others_step_is_closed_in_on(down, mode):
    """safety2-14-again: R, needing 1.5 dB more drive than L, crossed 1 % inside the coarse step from -7.5 to -6 dBV that
    the search took judged by L; it then halved its way down on L alone, and R was read across that 1.5 dB step: 11.9 W
    where its true maximum is L's 11.3 W (+0.21 dB, against a tenth of a dB). Each channel is closed in on to RESOLUTION_DB."""
    raw, r, s = go(_down_qa(down), startLevel=-30.0, top=0.0, mode=mode)
    L, R = r["channels"]["L"], r["channels"]["R"]
    assert L["reached"] and R["reached"], (L, R)
    assert abs(10 * math.log10(R["watts"] / L["watts"])) < 0.1, (L["watts"], R["watts"])
    for c in "LR":
        under = [st["dbv"] for st in r["steps"] if st[c]["thdn"] <= -40.0 and not MO._compressed(st, c)]
        over = [st["dbv"] for st in r["steps"] if (st[c]["thdn"] > -40.0 or MO._compressed(st, c)) and st["dbv"] > max(under)]
        assert min(over) - max(under) <= MO.RESOLUTION_DB + 1e-6, (c, sorted(under), sorted(over))
    if mode == "Burst":
        bL, bR = L["burst"], R["burst"]
        assert bL["reached"] and bR["reached"] and abs(10 * math.log10(bR["watts"] / bL["watts"])) < 0.1, (bL, bR)


def test_a_run_kept_with_one_compression_figure_charges_each_channel_its_own_fall():
    """safety2-14-again: a run kept before the flag was each channel's own has one figure a step, the larger drop, and
    read again it gave R 'at most 3.14 W (the gain fell 1.3 dB before 1 %)' and the IN R gain-fall check, though its
    saved gain read +20.00 dB at every level. Each channel's fall is worked out again from its own saved gains."""
    import copy
    raw, r, s = go(_down_qa(8.0), startLevel=-30.0, top=0.0)
    old = copy.deepcopy(raw)
    keep = []
    for i, m in enumerate(old.meta["steps"]):
        keep.append(i)
        if m.get("compressed"):
            m["compressed"] = max(m["compressed"].values())
            break
    assert isinstance(old.meta["steps"][keep[-1]]["compressed"], float)
    old.meta["steps"] = [old.meta["steps"][i] for i in keep]
    for k, v in list(old.arrays.items()):
        if hasattr(v, "shape") and v.shape and v.shape[0] == len(raw.meta["steps"]):
            old.arrays[k] = v[keep]
    old.meta.pop("stops", None)
    r2 = MO.analyse(old, s)
    R = r2["channels"]["R"]
    assert R.get("why") != "compression" and "compressedDb" not in R and R["bound"] != "le", R
    assert not any("IN R" in k["text"] and "gain had fallen" in k["text"] for k in r2["checks"])
    assert r2["steps"][-1]["compressed"] == {"L": pytest.approx(1.3, abs=0.1)}
    # where neither channel's own gains show the fall, the figure is kept for both: nothing says whose it was
    seq = [{"dbv": -10.0, "L": 10.0, "R": 8.0}, {"dbv": -7.0, "L": 13.0, "R": 11.0, "compressed": 1.3}]
    MO._own_falls(seq, lambda st, c: st[c] - st["dbv"])
    assert seq[1]["compressed"] == 1.3


@pytest.mark.parametrize("volts", [0.3, 0.1])
def test_the_burst_holds_a_channel_on_its_floor_alone_a_step_past_the_others_crossing(volts):
    """gate-b12-n4: the burst search, as the steady one (gate-b11-n3). L's THD in the burst its noise alone, that noise
    over the target and falling as the level rose: judged by it as read, the burst climbed both outputs to -9.5 dBV in,
    12 dB past where R crossed. It is now under its floor there, and goes no further than one 3 dB step past R's crossing."""
    raw, r, s = go(amp(distortion=(0.001, 0.0), dut_hp=_FixedNoiseOnL(volts)), metric="THD", target=0.1, mode="Burst")
    assert raw.meta["burst_stops"] == {"L": "held", "R": None}, raw.meta["burst_stops"]
    by, x = raw.meta["burst_held_past"]["L"]
    R = r["channels"]["R"]["burst"]
    assert by == "R" and R["reached"] and x == pytest.approx(R["genDbv"], abs=0.2), R
    assert max(b["dbv"] for b in raw.meta["bursts"]) <= x + MO.COARSE_DB + 1e-6      # one step past R's crossing at most
    L = r["channels"]["L"]["burst"]
    assert L["why"] == MO.FLOOR_HID and L["heldPast"] == {"channel": "R", "genDbv": pytest.approx(x, abs=1e-3)}, L
    assert not L["reached"] and L["bound"] in ("ge", "none")


def test_the_burst_holds_the_other_channel_where_one_stopped_on_its_floor():
    """gate-b12-n4, the steady search's gate-b10-n1 in the burst: L's floor over the target at every level (noise with
    the signal), R clean. The burst search stops on L's floor, and R's own search goes no higher than that stop."""
    raw, r, s = go(amp(distortion=(2e-5, 0.0), dut_clip_v=40.0, dut_hp=_NoiseWithTheSignalOnL(0.015)), metric="THD", target=0.1, mode="Burst")
    assert raw.meta["burst_stops"] == {"L": "thd floor", "R": "held"}, raw.meta["burst_stops"]
    stop = raw.meta["burst_floor_stops"]["L"]
    assert max(b["dbv"] for b in raw.meta["bursts"]) <= stop + 1e-9                  # nothing played past the floor's stop
    L, R = r["channels"]["L"]["burst"], r["channels"]["R"]["burst"]
    assert L["why"] == MO.FLOOR_HID and L.get("floorStop") is True, L
    assert R["why"] == "held where IN L's search stopped" and R["bound"] == "ge" and R["genDbv"] == pytest.approx(stop, abs=0.01), R


def test_the_bursts_thd_is_under_its_floor_where_its_harmonics_cant_be_told_from_the_noise():
    """The burst's THD is its harmonics' bins, noise and all: its floor is that noise, and a reading no further over it
    than the floor itself, the floor over the target, is under it; one standing clear of it is a reading."""
    fs = 48000
    _, spc = MO.burst_frequency(1000.0, fs)
    x, s0 = MO.burst_wave(fs, 16384, spc, -10.0)
    lead = (len(x) - 16384) // 2
    rec = x[lead:lead + 16384] + np.random.default_rng(3).normal(0.0, 3e-3, 16384)
    rd = MO.burst_at(rec, s0, spc, 0.0, fs)
    assert rd["placed"] and rd["thdFloor"] is not None and abs(rd["thd"] - rd["thdFloor"]) < 3.0, rd
    assert MO._burst_under_floor(rd["thd"], rd["thdFloor"], -60.0)
    assert not MO._burst_under_floor(rd["thd"], rd["thdFloor"], rd["thdFloor"] + 1.0)     # the floor under the target: as read
    assert not MO._burst_under_floor(-30.0, -40.0, -60.0) and MO._burst_under_floor(None, -40.0, -60.0)
    assert MO.burst_at(x[lead:lead + 16384], s0, spc, 0.0, fs)["thdFloor"] is None or \
        MO.burst_at(x[lead:lead + 16384], s0, spc, 0.0, fs)["thdFloor"] < -150


def test_a_run_kept_with_one_compression_figure_names_no_limit_for_the_channel_whose_gain_held():
    """safety2-14-again-again: in the same old run, with its fall moved off IN R, R's reason was guessed from the levels
    as 'the inputs' limit' and then worded 'IN L reached its limit first' (IN L 6.7 dB higher), though L stood some 8 dB
    under the inputs' limit: the run had stopped where L's gain fell. R's figure stays a lower bound, its reason that."""
    import copy
    raw, r, s = go(_down_qa(8.0), startLevel=-30.0, top=0.0)
    old = copy.deepcopy(raw)
    keep = []
    for i, m in enumerate(old.meta["steps"]):
        keep.append(i)
        if m.get("compressed"):
            m["compressed"] = max(m["compressed"].values())
            break
    fell_at = old.meta["steps"][keep[-1]]["dbv"]
    old.meta["steps"] = [old.meta["steps"][i] for i in keep]
    for k, v in list(old.arrays.items()):
        if hasattr(v, "shape") and v.shape and v.shape[0] == len(raw.meta["steps"]):
            old.arrays[k] = v[keep]
    old.meta.pop("stops", None)
    r2 = MO.analyse(old, s)
    R = r2["channels"]["R"]
    assert R["bound"] == "ge" and not R["reached"] and R.get("otherFirst") is None, R
    assert R["why"] == "stopped where IN L's gain fell", R
    assert "limit" not in R["why"] and "limit" not in R.get("whyMore", ""), R
    assert f"{fell_at:.1f} dBV in, where IN L's gain fell" in R["whyMore"] and "IN R's had not" in R["whyMore"]
    assert not any("IN R" in k["text"] and "limit" in k["text"] for k in r2["checks"]), r2["checks"]
    # with nothing moved off a channel the guess from the levels stands
    rows = [{"gen": -20.0, "out": 0.0, "thd": -80.0}, {"gen": -17.0, "out": 3.0, "thd": -78.0}]
    assert MO._point(rows, "thd", -40.0, 8.0, 0.0)["why"] == "the inputs' limit"
    assert MO._point(rows, "thd", -40.0, 8.0, 0.0, other_fell=("L", -17.0, 1.3))["why"] == "stopped where IN L's gain fell"
    # at its top, with nothing recorded of what set it: only that the search reached its top (window2-6)
    assert MO._point(rows, "thd", -40.0, 8.0, -17.0, other_fell=("L", -17.0, 1.3))["why"] == "the top of the search"


class _SagOnL(FakeAnalyzer):
    """IN L's gain falls 1.3 dB, with no distortion, once OUT L's peak passes `peak` V; IN R stays flat."""
    peak = 0.14

    def _process(self, out, delay, started, frames_before, rng):
        from qa403 import protocol as P
        l, r_ = P.deinterleave_out(out)
        if np.max(np.abs(l)) > self.peak:
            out = P.interleave_out(l * 10 ** (-1.3 / 20), r_)
        return super()._process(out, delay, started, frames_before, rng)


@pytest.mark.parametrize("mode,peak", [("One frequency", 0.14), ("Burst", 0.6)])
def test_a_run_kept_with_each_channels_own_fall_and_no_stops_names_this_channels_own_reason(mode, peak):
    """safety-f11-b13-1: a run kept with each channel's compression its own (IN R's search going on alone after IN L's
    gain fell) but no stops recorded. IN R went on to the load's 2 W rating, yet read again it gave 'stopped where IN L's
    gain fell ... that stopped both', some 12 dB under where it stopped: a step kept per channel isn't one figure split
    by _own_falls, and this channel played above it. Its reason is the load's rating, as the run said. In the burst L's
    gain falls at the level where R reached the rating: kept per channel, it didn't stop R either."""
    import copy
    fake = _SagOnL(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=13.5, dut_knee=0.9)
    fake.peak = peak
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    raw, r, s = go_session(qa, {"loadWatts": 2.0}, startLevel=-30.0, top=0.0, mode=mode)
    old = copy.deepcopy(raw)
    for k in ("stops", "floor_stops", "held_past", "burst_stops", "burst_floor_stops", "burst_held_past"):
        old.meta.pop(k, None)
    seq = old.meta["bursts"] if mode == "Burst" else old.meta["steps"]
    assert any(isinstance(m.get("compressed"), dict) and set(m["compressed"]) == {"L"} for m in seq), seq
    r2 = MO.analyse(old, s)
    R = r2["channels"]["R"]["burst"] if mode == "Burst" else r2["channels"]["R"]
    assert R["why"] == "the load's rating" and R["bound"] == "ge" and not R["reached"], R
    assert "gain fell" not in (R.get("whyMore") or "")
    assert not any("IN R" in k["text"] and "gain fell" in k["text"] for k in r2["checks"]), r2["checks"]


def test_at_the_defaults_the_at_most_and_the_ceiling_are_both_named():
    """window2-6: a clean 6 dB device at the defaults (At most 0 dBV, ceiling 0 dBV) into 8 ohm stops at the top with
    18 dB of generator in hand: the words name the ceiling and the At most, never the generator."""
    qa = amp(dut_gain_db=6.0, dut_clip_v=None, distortion=(1e-3, 0.0))
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device", "device": "Test amp", "load": 8.0, "loadWatts": 50.0},
                                          "maxout": {"fft": 8192}})
    raw = MO.acquire(E.Ctx(qa, s))
    r = MO.analyse(raw, s)
    L = r["channels"]["L"]
    assert not L["reached"] and L["bound"] == "ge" and L["why"] == "the project's ceiling", L
    assert "At most" in L["whyMore"] and "raise both" in L["whyMore"] and "generator" not in L["whyMore"], L
    assert any("didn't reach 1 % THD+N: the project's ceiling, 0.0 dBV, with the At most you set at 0.0 dBV too" in c["text"]
               for c in r["checks"]), r["checks"]
    assert not any("generator's limit" in c["text"] for c in r["checks"])
    # a run kept before its top's reason was recorded: the settings' reason where they give the same top, else no guess
    raw.meta.pop("top_why")
    assert MO.analyse(raw, s)["channels"]["L"]["why"] == "the project's ceiling"
    s2 = ST.validate_patch(s, {"maxout": {"top": -6.0}})
    assert MO.analyse(raw, s2)["channels"]["L"]["why"] == "the top of the search"


def test_across_frequency_rows_name_the_frequency_played():
    """window2-22: each per-frequency row is labelled with the frequency the search played (bin-centred), as the
    half-power rows and the tiles are, not the one asked."""
    raw, r, s = go(amp(), mode="Across frequency", start=25.0, stop=1000.0, pts="1", fft=8192)
    labels = [row[0].strip() for row in readings_rows("maxout", r) if row[0].startswith("  at ")]
    assert labels and len(labels) == len(r["points"])
    from app.readings import _hz
    assert labels == [f"at {_hz(p['played'])}" for p in r["points"]]
    assert any(_hz(p["played"]) != _hz(p["f"]) for p in r["points"]), r["points"]   # some read differently: the test bites
