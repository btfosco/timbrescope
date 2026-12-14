"""A stepped sweep's point proves it held its own tone before it is kept: the simulated analyzer is made to hand back the
tone before (a stale block) or nothing (silence) for a point, and the sweep takes the point again, or leaves it out of
the curve and says so, never writing a notch to the noise floor into it."""
import math

import numpy as np
import pytest

from app import engine as E
from app import cmrr as CM  # noqa: I100  (the engine first: it registers the measurement modules)
from app import imd as I
from app import settings as ST
from app import words as W
from app import xtalk as X
from app.readings import readings_rows
from app import zout as Z
from qa403 import QA403
from qa403 import measure as M
from qa403 import protocol as P
from qa403 import sweep as SW
from qa403.fake import FakeAnalyzer


class Filtered(FakeAnalyzer):
    """A device with a steep but steady response: each stream's tone scaled by |H| at its frequency, as a linear filter
    passes a steady tone (a DSP crossover, a steep low-pass, a notch)."""

    def __init__(self, h, **kw):
        super().__init__(**kw)
        self.h = h

    def _process(self, out, delay, started, frames_before, rng):
        got = self._played(out)
        if got is not None:
            mag, bin_hz, _ = got
            g = float(self.h((int(np.argmax(mag[1:])) + 1) * bin_hz))
            l, r = P.deinterleave_out(out)
            out = P.interleave_out(l * g, r * g)
        return super()._process(out, delay, started, frames_before, rng)


def bench(balanced=False, **fake_kw):
    if balanced:
        fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw)
        qa = QA403(fake, settle_s=0.0, input_wiring="balanced", relock_s=0)
        qa.connect()
        qa.arm(ST.CEILING_DBV, output="balanced")
    else:
        fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, **fake_kw)
        qa = QA403(fake, settle_s=0.0, relock_s=0)
        qa.connect()
        qa.arm(ST.CEILING_DBV)
    return qa, fake


def cfg(**groups):
    s = ST.defaults()
    for g, kv in groups.items():
        s = ST.validate_patch(s, {g: kv})
    return s


def near(pts, hz):
    return float(min(pts, key=lambda f: abs(f - hz)))


def test_a_stale_point_is_retaken_and_a_silent_one_left_out_of_the_frequency_sweep():
    qa, fake = bench(balanced=True)
    s = cfg(tvf={"settle": None, "pts": "3", "floor": "Off", "level": -6.0})
    pts = E.step_points(s["tvf"], "tvf")
    stale, silent = near(pts, 2000), near(pts, 5000)
    # the 2 kHz block holds the 1.6 kHz tone before it, once; the 5 kHz one holds nothing, twice
    fake.spoil = [{"hz": stale, "faults": ["stale"]}, {"hz": silent, "faults": ["silent", "silent"]}]
    raw = E.ACQUIRE["tvf"](E.Ctx(qa, s))
    r = E.ANALYSE["tvf"](raw, s)
    assert r["retaken"] == [pytest.approx(stale, rel=1e-3)]
    assert len(r["missing"]) == 1 and r["missing"][0]["f"] == pytest.approx(silent, rel=1e-3) and r["missing"][0]["dbv"] == -6.0
    assert "no tone at 5.02 kHz" in r["missing"][0]["why"] and "−6.0 dBV was expected" in r["missing"][0]["why"]
    # the curve has no notch: the left-out point isn't in it, every point kept reads the loopback's 0 dB
    assert len(r["steps"]) == len(pts) - 1 and all(abs(st["f"] - silent) > 1 for st in r["steps"])
    for c in "LR":
        assert max(abs(st[c]["gain"]) for st in r["steps"]) < 0.05
        assert r["channels"][c]["gainMin"] > -0.05 and r["channels"][c]["worstThdn"] < -90
    # the summary, the checks (the run suspect for it), and the readings say it
    assert r["summary"].endswith("· 1 point left out (5.02 kHz), not judged")
    texts = [ch["text"] for ch in r["checks"]]
    assert any(t.startswith("1 point left out of the curve") and "no tone at 5.02 kHz" in t for t in texts)
    assert any(t.startswith("1 point retaken: 2 kHz.") for t in texts)
    assert any(f["code"] == "missing" for f in E.run_flags("tvf", r))
    rows = readings_rows("tvf", r)
    assert ["Retaken and left out", "1 point retaken, 1 left out", ""] in rows
    assert ["  retaken", "2 kHz", ""] in rows and ["  left out, not judged", "5.02 kHz", ""] in rows
    assert E.proof_line(r) == "1 point retaken: 2 kHz · 1 point left out: 5.02 kHz"
    # graded on the points that are there
    v = E.verdict("tvf", r, {"tvf": -60.0})
    assert v["pass"] and set(v["values"]) == {"L", "R"}
    # the faults were used up: a second sweep on the same analyzer retakes nothing
    r2 = E.ANALYSE["tvf"](E.ACQUIRE["tvf"](E.Ctx(qa, s)), s)
    assert r2["retaken"] == [] and r2["missing"] == [] and len(r2["steps"]) == len(pts)
    assert "left out" not in r2["summary"] and not any("retaken" in ch["text"] for ch in r2["checks"])
    assert not any(row[0] == "Retaken and left out" for row in readings_rows("tvf", r2))


def test_without_the_proof_the_same_faults_write_notches_into_the_curve():
    qa, fake = bench()
    freqs = [float(f) for f in SW.points(200, 8000, per_octave=3)]
    fake.spoil = [{"hz": near(freqs, 2000), "faults": ["stale"]}, {"hz": near(freqs, 5000), "faults": ["silent"]}]
    res = SW.frequency_sweep(qa, freqs, -6.0, channels="L")
    g = res.series("L", "gain_db")
    assert np.sum(g < -60) == 2                          # the two blocks read as notches down to the noise
    assert res.retaken == [] and res.missing == []


def test_a_level_sweep_retakes_a_silent_level_and_proves_only_that_the_tone_is_heard():
    qa, fake = bench()
    s = cfg(tvl={"settle": None, "floor": "Off", "from": -40.0, "to": 0.0, "step": 5.0})
    fake.spoil = [{"hz": 1000.0, "dbv": -20.0, "faults": ["silent"]}]
    raw = E.ACQUIRE["tvl"](E.Ctx(qa, s))
    r = E.ANALYSE["tvl"](raw, s)
    assert r["retaken"] == [-20.0] and r["missing"] == []
    assert len(r["steps"]) == 9 and max(abs(st["L"]["gain"]) for st in r["steps"]) < 0.05
    assert "left out" not in r["summary"]
    assert any(ch["text"].startswith("1 point retaken: −20 dBV.") for ch in r["checks"])
    assert ["  retaken", "−20 dBV", ""] in readings_rows("tvl", r)
    # silent twice: left out, said by level
    fake.spoil = [{"hz": 1000.0, "dbv": -10.0, "faults": ["silent", "silent"]}]
    r = E.ANALYSE["tvl"](E.ACQUIRE["tvl"](E.Ctx(qa, s)), s)
    assert [m["dbv"] for m in r["missing"]] == [-10.0] and len(r["steps"]) == 8
    assert r["summary"].endswith("· 1 point left out (−10 dBV), not judged")
    assert E.proof_line(r, "dBV") == "1 point left out: −10 dBV"


def test_a_level_sweep_up_out_of_the_hum_retakes_nothing():
    # a tone far under the hum isn't the strongest line, but the mains' multiples are set aside: no false alarm
    qa, fake = bench(hum=[(60.0, 0.003), (180.0, 0.001)])
    s = cfg(tvl={"settle": None, "floor": "Off", "from": -100.0, "to": -10.0, "step": 10.0})
    r = E.ANALYSE["tvl"](E.ACQUIRE["tvl"](E.Ctx(qa, s)), s)
    assert r["retaken"] == [] and r["missing"] == [] and len(r["steps"]) == 10


def test_an_ordinary_sweep_through_a_device_retakes_nothing():
    # gain, hum and a low corner: the response moves, the tones stay the strongest lines, and nothing is retaken
    from qa403.dut import HighPass
    qa, fake = bench(dut_gain_db=20.0, hum=[(60.0, 0.002)], dut_hp=HighPass(40.0))
    s = cfg(tvf={"pts": "3", "floor": "Off", "level": -30.0})
    r = E.ANALYSE["tvf"](E.ACQUIRE["tvf"](E.Ctx(qa, s)), s)
    assert r["retaken"] == [] and r["missing"] == [] and len(r["steps"]) == len(E.step_points(s["tvf"], "tvf"))
    s = cfg(fr={"method": "Stepped", "ppo": "6", "start": 20.0, "stop": 20000.0, "level": -30.0, "range": "Auto"})
    r = E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(qa, s)), s)
    assert r["retaken"] == [] and r["missing"] == []


def test_the_stepped_response_retakes_a_point_that_held_the_tone_before():
    qa, fake = bench(balanced=True)
    s = cfg(fr={"method": "Stepped", "ppo": "ISO3", "start": 20.0, "stop": 20000.0, "level": -6.0, "range": "Auto"})
    fake.spoil = [{"hz": 1000.0, "faults": ["stale"]}]
    r = E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(qa, s)), s)
    assert r["retaken"] == [pytest.approx(1000.0, rel=2e-3)] and r["missing"] == []
    for c in "LR":
        assert max(abs(g) for g in r["graph"][c]["gain"]) < 0.05          # no notch at 1 kHz
    assert any(ch["text"].startswith("1 point retaken: 1 kHz.") for ch in r["checks"])
    assert "left out" not in r["summary"]


def test_crosstalk_proves_the_tone_on_the_driven_input_and_leaves_out_one_way_only():
    qa, fake = bench(balanced=True, crosstalk_db_1k=-80.0)
    s = ST.defaults()
    s["xtalk"].update(pts="1", fft=16384, level=-6.0)
    pts, _, _ = E.off_mains(E.distinct_bins(E.step_points({"start": 20.0, "stop": 20000.0, "pts": "1", "spacing": "Log"}, "tvf"), 48000, 16384), 48000, 16384, 60.0)
    f = pts[6]
    fake.spoil = [{"hz": f, "faults": ["silent", "silent"]}]          # the left output's tone, both times; the right's is fine
    r = X.analyse(X.acquire(E.Ctx(qa, s)), s)
    assert len(r["missing"]) == 1 and r["missing"][0]["driven"] == "L" and r["missing"][0]["f"] == pytest.approx(f, rel=2e-3)
    assert len(r["directions"]["LR"]["f"]) == len(pts) - 1 and len(r["directions"]["RL"]["f"]) == len(pts)
    assert r["directions"]["LR"]["at1k"]["db"] == pytest.approx(-80.0, abs=0.3)      # read between the tones either side
    assert "1 point left out" in r["summary"]
    fake.spoil = [{"hz": f, "faults": ["stale"]}]
    r = X.analyse(X.acquire(E.Ctx(qa, s)), s)
    assert r["retaken"] == [pytest.approx(f, rel=2e-3)] and r["missing"] == []


def test_common_mode_rejection_proves_its_first_pass_and_plays_the_rest_on_the_tones_it_kept():
    qa, fake = bench(balanced=True)
    fake.cmrr_db_1k = 80.0
    s = ST.validate_patch(ST.defaults(), {"cmrr": {"pts": "1", "fft": 16384, "level": -6.0}})
    pts, _, _ = E.off_mains(CM.frequencies(s["cmrr"], 48000, 16384), 48000, 16384, 60.0)
    f = pts[5]

    def pause(text, info):
        fake.cm_wired = True
        qa.arm(ST.CEILING_DBV, output="balanced")
    fake.spoil = [{"hz": f, "faults": ["silent", "silent"]}]
    raw = CM.acquire(E.Ctx(qa, s, pause=pause))
    r = CM.analyse(raw, s)
    assert [m["f"] for m in r["missing"]] == [pytest.approx(f, rel=2e-3)] and r["retaken"] == []
    assert len(r["graph"]["f"]) == len(pts) - 1 and raw.arrays["L1"].shape[0] == raw.arrays["L2"].shape[0] == len(pts) - 1
    assert r["channels"]["L"]["at60"]["db"] == pytest.approx(80.0, abs=0.5)
    assert "1 point left out" in r["summary"] and any(ch["text"].startswith("1 point left out of the curve") for ch in r["checks"])


def test_an_imd_level_sweep_proves_both_tones_and_retakes_a_step_that_held_nothing():
    qa, fake = bench()
    s = cfg(imd={"std": "DIN", "mode": "Sweep", "from": -50.0, "to": -10.0, "step": 10.0, "fft": 32768, "floor": "Off"})
    f1, f2, ratio = I.tones("DIN", 48000, 32768, dict(s["imd"], _mains=60.0))
    a1, a2 = I.amplitudes(-30.0, ratio)
    fake.spoil = [{"hz": f2, "dbv": 20 * math.log10(math.sqrt((a1 ** 2 + a2 ** 2) / 2)), "faults": ["silent"]}]   # the -30 dBV step
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    assert r["retaken"] == [-30.0] and r["missing"] == [] and len(r["steps"]) == 5
    assert any(ch["text"].startswith("1 point retaken: −30 dBV.") for ch in r["checks"])
    assert ["Retaken and left out", "1 point retaken", ""] in readings_rows("imd", r)
    assert E.proof_line(r, E.proof_unit("imd", r)) == "1 point retaken: −30 dBV"


def test_the_imd_stop_compares_no_reading_across_a_step_left_out(monkeypatch):
    """A step left out read nothing that counts: the step kept after it isn't falling from the one kept before it (over
    the limit at the first step, then a dB under that two levels up, 20 dB louder), so the stop ends the sweep there."""
    qa, fake = bench()
    s = cfg(imd={"std": "DIN", "mode": "Sweep", "from": -50.0, "to": -10.0, "step": 10.0, "fft": 32768, "floor": "Off", "stopAt": 1})
    f1, f2, ratio = I.tones("DIN", 48000, 32768, dict(s["imd"], _mains=60.0))
    a1, a2 = I.amplitudes(-40.0, ratio)
    fake.spoil = [{"hz": f2, "dbv": 20 * math.log10(math.sqrt((a1 ** 2 + a2 ** 2) / 2)), "faults": ["silent"] * 2}]   # -40 dBV, left out
    real, script, seen = I.read_block, [-30.0, -31.0, -20.0], []

    def scripted(*a, **k):                      # the steps kept, each read on both inputs
        r = dict(real(*a, **k))
        r["imd"] = script[min(len(seen) // 2, len(script) - 1)]
        seen.append(1)
        return r
    monkeypatch.setattr(I, "read_block", scripted)
    raw = I.acquire(E.Ctx(qa, s))
    assert [m["dbv"] for m in raw.meta["missing"]] == [-40.0]
    assert [st["dbv"] for st in raw.meta["steps"]] == [-50.0, -30.0], raw.meta["stopped"]
    assert raw.meta["stopped"].endswith("above the -40.0 dB stop, at step 2"), raw.meta["stopped"]


def test_the_first_step_kept_after_a_first_step_left_out_is_not_the_imd_stop_s_first(monkeypatch):
    """The sweep's own first level is left out (set at the output, so it has a level to be expected at, and silent
    twice): the first step kept reads over the limit, and it is not the first step the stop lets pass, so the sweep
    ends there and the next level, 10 dB louder, never plays."""
    qa, fake = bench()
    s = cfg(imd={"std": "DIN", "mode": "Sweep", "drive": "Output volts", "fromV": 0.01, "toV": 1.0, "step": 10.0,
                 "fft": 32768, "floor": "Off", "stopAt": 1})
    f1, f2, ratio = I.tones("DIN", 48000, 32768, dict(s["imd"], _mains=60.0))
    a1, a2 = I.amplitudes(-40.0, ratio)
    fake.spoil = [{"hz": f2, "dbv": 20 * math.log10(math.sqrt((a1 ** 2 + a2 ** 2) / 2)), "faults": ["silent"] * 2}]   # -40 dBV, left out
    real, script, seen = I.read_block, [-30.0, -29.0, -28.0], []

    def scripted(*a, **k):                      # the steps kept, each read on both inputs: over 1 % and rising
        r = dict(real(*a, **k))
        r["imd"] = script[min(len(seen) // 2, len(script) - 1)]
        seen.append(1)
        return r
    monkeypatch.setattr(I, "read_block", scripted)
    raw = I.acquire(E.Ctx(qa, s))
    assert [m["dbv"] for m in raw.meta["missing"]] == [-40.0]
    assert [round(st["dbv"], 2) for st in raw.meta["steps"]] == [-30.0], raw.meta["stopped"]
    assert raw.meta["stopped"].endswith("above the -40.0 dB stop, at step 1"), raw.meta["stopped"]


def test_imd_against_frequency_retakes_a_step_whose_upper_tone_was_the_one_before():
    qa, fake = bench()
    s = cfg(imd={"std": "SMPTE", "mode": "Frequency", "fStart": 1000.0, "fStop": 16000.0, "fPts": "1", "level": -6.0, "fft": 32768, "floor": "Off"})
    fake.spoil = [{"hz": 4000.0, "faults": ["stale"]}]          # 60 Hz with 2 kHz again, where 60 Hz with 4 kHz should be
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    assert r["retaken"] == [pytest.approx(4000.0, rel=0.01)] and r["missing"] == [] and len(r["steps"]) == 5
    fake.spoil = [{"hz": 4000.0, "faults": ["stale", "stale"]}]
    r = I.analyse(I.acquire(E.Ctx(qa, s)), s)
    assert [round(m["f"] / 1000) for m in r["missing"]] == [4] and "no tone at 4 kHz" in r["missing"][0]["why"]
    assert [round(st["f"] / 1000) for st in r["steps"]] == [1, 2, 8, 16] and r["summary"].endswith("· 1 point left out (4 kHz), not judged")


def test_every_point_left_out_fails_the_run_with_the_reason():
    # set at the output: the probe's gain (at 1 kHz) is what the first point is expected by
    qa, fake = bench()
    s = cfg(tvf={"settle": None, "pts": "Custom", "list": "2k, 4k", "floor": "Off", "drive": "Output volts", "outV": 0.5})
    # the steps' own blocks, at the 0.5 V asked for (the block 20 dB under it that first reads the gain away from 1 kHz plays)
    fake.spoil = [{"hz": 2000.0, "dbv": -6.0, "faults": ["silent"] * 2}, {"hz": 4000.0, "dbv": -6.0, "faults": ["silent"] * 2}]
    with pytest.raises(E.MeasureError, match="Every point was left out.*no tone at 2 kHz"):
        E.ACQUIRE["tvf"](E.Ctx(qa, s))


def test_with_nothing_to_expect_a_silent_first_point_is_kept_as_it_is():
    # the level typed at the generator, the gain unknown: a first point not heard can't be told from a quiet device
    qa, fake = bench()
    s = cfg(tvf={"settle": None, "pts": "Custom", "list": "2k, 4k", "floor": "Off", "level": -6.0})
    fake.spoil = [{"hz": 2000.0, "faults": ["silent"]}]
    r = E.ANALYSE["tvf"](E.ACQUIRE["tvf"](E.Ctx(qa, s)), s)
    assert r["retaken"] == [] and r["missing"] == [] and len(r["steps"]) == 2


def test_the_proof_names_what_the_block_held_instead():
    fs, n = 48000, 32768
    t = np.arange(n) / fs
    f_asked, f_before = fs / n * round(2000 / (fs / n)), 1600.0                # the tone on its bin, as a sweep plays it
    hum = 0.01 * np.sin(2 * np.pi * 60 * t)                               # -43 dBV of hum, far over the quiet tone below
    quiet = np.sqrt(2) * 10 ** (-70 / 20) * np.sin(2 * np.pi * f_asked * t)
    p = SW.prove_tone(M.spectrum(quiet + hum, fs), f_asked, -70.0, mains_hz=60.0)
    assert p.why is None and p.heard and p.kind is None                    # the hum is set aside
    # a line the mains setting doesn't set aside (hum at the other mains frequency, a supply's whine), stronger than a
    # tone that is heard clear of the noise: the block holds its tone, and the line is carried for the run to name
    p = SW.prove_tone(M.spectrum(quiet + hum, fs), f_asked, -70.0, mains_hz=None)
    assert p.why is None and p.heard and p.kind is None and p.dbv == pytest.approx(-70.0, abs=0.1)
    assert p.line_hz == pytest.approx(60.0, abs=fs / n) and p.line_dbv == pytest.approx(-43.0, abs=0.5)
    assert SW.prove_tone(M.spectrum(quiet + hum, fs), f_asked, -70.0, mains_hz=60.0).line_hz is None
    before = np.sqrt(2) * 0.5 * np.sin(2 * np.pi * f_before * t)
    p = SW.prove_tone(M.spectrum(before, fs), f_asked, -6.0)
    assert p.kind == "line" and p.why == "the strongest line was at 1.6 kHz, not the 2 kHz asked for"     # it stands clear
    # the tone heard under the tone played before (half a change, a stale block): the block fails on the line
    p = SW.prove_tone(M.spectrum(before + 0.3 * quiet * 10 ** (64 / 20), fs), f_asked, -6.0, before=f_before)
    assert p.kind == "line" and p.why == "the strongest line was at 1.6 kHz, not the 2 kHz asked for"
    # under any other line it holds its tone, and is held to its level as ever (10 dB under what was expected)
    p = SW.prove_tone(M.spectrum(before + 0.3 * quiet * 10 ** (64 / 20), fs), f_asked, -6.0)
    assert p.kind == "level" and p.line_hz == pytest.approx(f_before, abs=fs / n)
    # nothing to expect: the tone before, standing clear, is a stale block; any other line may be the device's own
    assert SW.prove_tone(M.spectrum(before, fs), f_asked, None, before=f_before).kind == "line"
    assert SW.prove_tone(M.spectrum(before, fs), f_asked, None, before=1000.0).why is None
    assert SW.prove_tone(M.spectrum(before, fs), f_asked, None).why is None
    # silence where a tone is expected
    noise = 1e-7 * np.random.default_rng(1).normal(size=n)
    p = SW.prove_tone(M.spectrum(noise, fs), f_asked, -6.0)
    assert p.kind == "none" and p.why.startswith("no tone at 2 kHz") and p.why.endswith("where -6.0 dBV was expected")
    # a level 10 dB off what the gain leads to expect (a frequency sweep); within the widened tolerance far from it
    tone = np.sqrt(2) * 10 ** (-16 / 20) * np.sin(2 * np.pi * f_asked * t)
    p = SW.prove_tone(M.spectrum(tone, fs), f_asked, -6.0)
    assert p.kind == "level" and p.why.startswith("the tone read -16.0 dBV, 10.0 dB under") and p.dbv == pytest.approx(-16.0, abs=0.01)
    assert SW.prove_tone(M.spectrum(tone, fs), f_asked, -6.0, tol_db=SW.PROVE_TOL_DB + SW.PROVE_SLOPE_DB_OCT * 1.0).why is None
    assert SW.prove_tone(M.spectrum(tone, fs), f_asked, -6.0, level_test=False).why is None
    # a level that is a hair under 0 dBV reads "0.0 dBV", never "-0.0"
    p = SW.prove_tone(M.spectrum(noise, fs), f_asked, -0.04)
    assert "where 0.0 dBV was expected" in p.why
    # expected under the noise: nothing to prove either way
    assert SW.prove_tone(M.spectrum(np.zeros(n) + 1e-9 * np.random.default_rng(1).normal(size=n), fs), f_asked, -200.0)[:2] == (None, False)


def test_a_block_with_a_gap_a_splice_or_a_change_of_tone_part_way_is_caught_by_the_quiet_not_its_own_spread():
    # a gap, a splice or the tone before for part of the block spreads the tone around it, raising the noise beside it;
    # whether a tone is expected is judged against the quiet (the block's noise across the band, the last step's noise
    # beside its tone), which that spread hardly touches, so the bad block can't excuse itself
    fs, n = 48000, 32768
    b = fs / n
    f_new, f_old = b * round(2000 / b), b * round(1600 / b)
    t = np.arange(n) / fs
    a = np.sqrt(2) * 10 ** (-6 / 20)
    new, old = a * np.sin(2 * np.pi * f_new * t), a * np.sin(2 * np.pi * f_old * t)
    hiss = 1e-7 * np.random.default_rng(3).normal(size=n)

    def proof(x, **kw):
        return SW.prove_tone(M.spectrum(x + hiss, fs), f_new, -6.0, mains_hz=60.0, **kw)
    gap = new.copy()
    gap[int(0.3 * n):int(0.7 * n)] = 0.0
    assert proof(gap).kind == "unclear" and "stood only" in proof(gap).why
    assert proof(np.where(np.arange(n) < n // 2, new, -new)).kind == "unclear"                    # a 180 degree splice
    assert proof(np.where(np.arange(n) < int(0.6 * n), old, new)).kind == "line"                 # 60 % the tone before
    assert proof(np.where(np.arange(n) < int(0.7 * n), 0.0, new)).kind == "unclear"              # the tone arriving late
    assert proof(new).why is None
    # the noise beside the step before's tone is the quiet too: a block of nothing but noise, louder everywhere than the
    # last step's (a burst of interference), can't excuse a quiet tone missing from it
    burst = 3e-3 * np.random.default_rng(4).normal(size=n)
    sp = M.spectrum(burst, fs)
    expected = M.db_power(SW.prove_tone(sp, f_new).noise) + SW.PROVE_CLEAR_DB + SW.PROVE_TOL_DB - 3.0
    assert SW.prove_tone(sp, f_new, expected).why is None                                  # under its own noise: can't tell
    floor = SW.prove_tone(M.spectrum(new + hiss, fs), f_new, -6.0).noise                  # the last step's, far lower
    assert SW.prove_tone(sp, f_new, expected, floor=floor).kind == "unclear"


def test_two_takes_that_agree_are_the_device_s_own_response():
    P = SW.Proof
    level = lambda dbv: P("off", True, "level", dbv, 1e-12)               # noqa: E731
    assert SW.takes_agree({"L": level(-40.0)}, {"L": level(-40.4)})
    assert not SW.takes_agree({"L": level(-40.0)}, {"L": level(-42.0)})                    # a block gone wrong once
    assert not SW.takes_agree({"L": P("x", False, "none", -150.0, 1e-15)}, {"L": P("x", False, "none", -150.0, 1e-15)})   # silent twice
    assert not SW.takes_agree({"L": P("x", True, "line", -6.0, 1e-12)}, {"L": level(-6.0)})   # the tone before, then a level
    assert SW.takes_agree({"L": P(None, True, None, -6.0, 1e-12), "R": level(-30.0)}, {"L": P(None, True, None, -6.0, 1e-12), "R": level(-30.2)})


def test_a_gap_in_a_block_and_a_change_of_tone_part_way_are_retaken_not_kept_as_dips():
    # the simulated analyzer drops the middle of the 2 kHz block, and plays the tone before for most of the 5 kHz one
    qa, fake = bench()
    s = cfg(tvf={"settle": None, "pts": "3", "floor": "Off", "level": -6.0})
    pts = E.step_points(s["tvf"], "tvf")
    gap, change = near(pts, 2000), near(pts, 5000)
    fake.spoil = [{"hz": gap, "faults": ["dropout"]}, {"hz": change, "faults": ["partial"]}]
    r = E.ANALYSE["tvf"](E.ACQUIRE["tvf"](E.Ctx(qa, s)), s)
    assert r["retaken"] == [pytest.approx(gap, rel=1e-3), pytest.approx(change, rel=1e-3)] and r["missing"] == []
    assert len(r["steps"]) == len(pts) and max(abs(st["L"]["gain"]) for st in r["steps"]) < 0.05
    assert r["channels"]["L"]["worstThdn"] < -90                         # neither block's spread is in the curve
    assert not any(sp["faults"] for sp in fake.spoil)
    # the same faults with the proof off: a dip and a block of junk written into the curve (what the proof is for)
    fake.spoil = [{"hz": gap, "faults": ["dropout"]}, {"hz": change, "faults": ["partial"]}]
    res = SW.frequency_sweep(qa, [float(f) for f in pts], -6.0, channels="L")
    # (the block whose tone changes part way spreads past any notch: its THD+N reads nothing; the gap's reads junk)
    assert np.sum(res.series("L", "gain_db") < -3) >= 1 and np.nanmax(res.series("L", "thdn_db")) > -40
    assert np.isnan(res.series("L", "thdn_db")).sum() <= 1


def test_a_sweep_step_whose_tone_spread_says_why_its_readings_are_blank_b18_sweep_step_spread():
    """The 2 kHz block with a gap in it, with the proof off, read THD, THD+N and SNR nothing with nothing saying why: the
    step carries the spread, and the sweep's checks name the step."""
    qa, fake = bench()
    s = cfg(tvf={"settle": None, "pts": "3", "floor": "Off", "level": -6.0})
    pts = E.step_points(s["tvf"], "tvf")
    change = near(pts, 2000)
    fake.spoil = [{"hz": change, "faults": ["dropout"]}]
    res = SW.frequency_sweep(qa, [float(f) for f in pts], -6.0, channels="L")
    blank = [st for st in res.steps if not math.isfinite(st.readings["L"].thdn_db)]
    assert blank, "the spoiled step no longer reads blank: pick another case"
    for st in blank:
        rd = st.readings["L"]
        assert rd.spread_hz and (rd.spread_over or rd.spread_crowded), (st.freq_hz, rd)
    assert all(st.readings["L"].spread_hz is None for st in res.steps if abs(st.freq_hz - change) > 1.0)
    # the sweep's own checks, from steps as analyse_tvf gives them
    rows = [{"f": st.freq_hz, "settled": None, "L": {"thd": None if not math.isfinite(st.readings["L"].thd_db) else st.readings["L"].thd_db,
                                                     "thdn": None if not math.isfinite(st.readings["L"].thdn_db) else st.readings["L"].thdn_db,
                                                     "snr": None if not math.isfinite(st.readings["L"].snr_db) else st.readings["L"].snr_db,
                                                     "spreadHz": st.readings["L"].spread_hz, "spreadOver": st.readings["L"].spread_over,
                                                     "spreadCrowded": st.readings["L"].spread_crowded}} for st in res.steps]
    said = [c["text"] for c in E._sweep_checks(rows, "L") if "spread within the block" in c["text"]]
    assert len(said) == 1 and "THD+N" in said[0] and "1 step at 2" in said[0], said


def test_a_silent_first_point_five_octaves_from_the_probe_is_still_caught():
    # set at the output: the probe's gain (1 kHz) is what the 20 Hz point is expected by; the level test's tolerance is
    # wide that far away, but whether the tone must be heard at all isn't widened past an octave
    qa, fake = bench()
    s = cfg(tvf={"settle": None, "floor": "Off", "drive": "Output volts", "outV": 0.5})
    pts = E.step_points(s["tvf"], "tvf")
    # the step's own blocks, at the 0.5 V asked for (the block 20 dB under it that first reads the gain there plays)
    fake.spoil = [{"hz": pts[0], "dbv": -6.0, "faults": ["silent", "silent"]}]
    r = E.ANALYSE["tvf"](E.ACQUIRE["tvf"](E.Ctx(qa, s)), s)
    assert [m["f"] for m in r["missing"]] == [pytest.approx(pts[0], rel=0.05)] and "no tone at 20" in r["missing"][0]["why"]
    assert len(r["steps"]) == len(pts) - 1 and min(st["L"]["gain"] for st in r["steps"]) > -0.05     # no notch at 20 Hz
    fake.spoil = [{"hz": pts[0], "dbv": -6.0, "faults": ["silent"]}]
    r = E.ANALYSE["tvf"](E.ACQUIRE["tvf"](E.Ctx(qa, s)), s)
    assert r["retaken"] == [pytest.approx(pts[0], rel=0.05)] and r["missing"] == []


@pytest.mark.parametrize("name, h, meas, kv", [
    ("8th-order low-pass at 5 kHz", lambda f: 1 / math.sqrt(1 + (f / 5000.0) ** 16), "tvf", {"settle": None}),
    ("Linkwitz-Riley 8th-order low-pass at 500 Hz", lambda f: 1 / (1 + (f / 500.0) ** 8), "tvf", {"settle": None}),
    ("the same, stepped response", lambda f: 1 / (1 + (f / 500.0) ** 8), "fr", {"method": "Stepped", "start": 20.0, "stop": 20000.0, "range": "Auto"}),
    ("a 40 dB notch at 1 kHz", lambda f: max(abs(1 - (f / 1000) ** 2) / math.sqrt((1 - (f / 1000) ** 2) ** 2 + (f / 1000 / 5) ** 2), 0.01), "tvf",
     {"settle": None, "pts": "PPO", "perOct": 24.0, "start": 500.0, "stop": 2000.0}),
    ("8th-order high-pass at 30 Hz", lambda f: 1 / math.sqrt(1 + (30.0 / f) ** 16), "tvf", {"settle": None}),
])
def test_a_steep_but_steady_response_keeps_every_point(name, h, meas, kv, monkeypatch):
    # the tone is the strongest line and both takes read it alike: the device's own response, kept, never left out
    def run():
        fake = Filtered(h, wiring={"IN L": "OUT L", "IN R": "OUT R"})
        qa = QA403(fake, settle_s=0.0, relock_s=0)
        qa.connect()
        qa.arm(ST.CEILING_DBV)
        s = cfg(**{meas: dict({"floor": "Off", "level": -6.0}, **kv) if meas == "tvf" else dict({"level": -6.0}, **kv)})
        r = E.ANALYSE[meas](E.ACQUIRE[meas](E.Ctx(qa, s)), s)
        curve = ([st["f"] for st in r["steps"]], [st["L"]["gain"] for st in r["steps"]]) if meas == "tvf" else (r["graph"]["L"]["f"], r["graph"]["L"]["gain"])
        return r, curve
    r, (f, gain) = run()
    assert r["missing"] == [], (name, r["missing"])
    assert not any(fl["code"] == "missing" for fl in E.run_flags(meas, r))
    assert max(gain) - min(gain) > 20, name                                            # the roll-off or the notch is in it
    if r["retaken"]:                                                                     # said as kept from the second take
        assert any(ch["text"].startswith(W.retake(len(r["retaken"]), 0)) and "the device's own response" in ch["text"] for ch in r["checks"])
    # the same curve as with no proof at all, point for point over the noise (Filtered reads a stream's tone a little
    # differently from a retake's longer stream: a few hundredths of a dB on a steep slope)
    monkeypatch.setattr(E, "prove_of", lambda s, g: None)
    r0, (f0, gain0) = run()
    top = max(gain0)
    assert r0["retaken"] == [] and len(f0) == len(f)
    assert max(abs(a - b) for a, b in zip(gain, gain0) if b > top - 70) < 0.25, name


def test_a_level_left_out_under_an_output_drive_shifts_no_other_step_s_target_and_is_named_by_the_output():
    qa, fake = bench()
    s = cfg(tvl={"settle": None, "floor": "Off", "drive": "Output volts", "fromV": 0.01, "toV": 1.0, "step": 6.0})
    fake.spoil = [{"hz": 1000.0, "dbv": -28.0, "faults": ["silent", "silent"]}]
    raw = E.ACQUIRE["tvl"](E.Ctx(qa, s))
    r = E.ANALYSE["tvl"](raw, s)
    assert [m["dbv"] for m in r["missing"]] == [-28.0] and r["missing"][0]["target"] == pytest.approx(-28.0, abs=0.01)
    # each step's output target is its own (the loopback's gain is 0 dB: the target is the level played)
    assert len(r["steps"]) == 7 and all(st["target"] == pytest.approx(st["dbv"], abs=0.01) for st in r["steps"])
    assert all(st["target"] == pytest.approx(st["dbv"], abs=0.01) for st in raw.meta["steps"])
    # set at the output, a level is named as the page's axis reads it, in volts
    assert r["summary"].endswith("· 1 point left out (39.8 mV), not judged")
    assert E.proof_line(r, "dBV") == "1 point left out: 39.8 mV"
    assert ["  left out, not judged", "39.8 mV", ""] in readings_rows("tvl", r)
    warn = next(ch["text"] for ch in r["checks"] if ch["text"].startswith("1 point left out of the curve"))
    assert "(39.8 mV: IN L: no tone at 1 kHz" in warn and "give it more Dwell, or Settling" in warn and "a gate or an auto-mute" in warn


def test_the_advice_names_only_the_controls_a_measurement_has():
    meta = {"missing": [{"f": 2000.0, "dbv": -6.0, "why": "no tone at 2 kHz"}], "retaken": []}
    say = lambda meas, unit="Hz": E.proof_checks(meta, unit, meas)[0]["text"]          # noqa: E731
    assert "give it more Dwell, or Settling)" in say("tvf")
    for meas in ("fr", "xtalk", "cmrr", "zout"):
        assert "give it more Dwell)" in say(meas) and "Settling" not in say(meas)
    assert "Dwell" not in say("imd", "dBV") and "half a second longer" in say("imd", "dBV") and "check the hookup" in say("imd", "dBV")
    assert "gate" not in say("tvf")
    # a level within a hair under 0 dBV reads 0.0, never −0.0 (sweep's _db1)
    assert SW._db1(-0.04) == "0.0" and SW._db1(-0.06) == "-0.1"


def test_crosstalk_says_which_way_a_point_was_retaken_or_left_out():
    qa, fake = bench(balanced=True, crosstalk_db_1k=-80.0)
    s = ST.defaults()
    s["xtalk"].update(pts="1", fft=16384, level=-6.0)
    pts, _, _ = E.off_mains(E.distinct_bins(E.step_points({"start": 20.0, "stop": 20000.0, "pts": "1", "spacing": "Log"}, "tvf"), 48000, 16384), 48000, 16384, 60.0)
    f = pts[6]
    # the left output's block has a gap, then is silent when taken again: left out L→R; the right output's is silent
    # once, then holds its tone: retaken R→L. One frequency, each way said.
    fake.spoil = [{"hz": f, "faults": ["dropout"]}, {"hz": f, "faults": ["silent", "silent"]}]
    r = X.analyse(X.acquire(E.Ctx(qa, s)), s)
    where = W.hz(r["missing"][0]["f"])
    assert r["retakenDriven"] == ["R"] and r["missing"][0]["driven"] == "L"
    assert r["summary"].endswith(f"· 1 point left out ({where} L→R), not judged")
    assert E.proof_line(r) == f"1 point retaken: {where} R→L · 1 point left out: {where} L→R"
    assert ["  retaken", f"{where} R→L", ""] in readings_rows("xtalk", r)
    assert any(ch["text"].startswith("1 point left out of the curve") and f"(L→R: no tone at {where}" in ch["text"] for ch in r["checks"])


def test_output_impedance_proves_both_passes_and_keeps_only_the_tones_both_held():
    from qa403.dut import OutputStage
    stage = OutputStage(r_ohm=1.2, l_h=40e-6, load_ohm=8.0)
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_out=stage)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    s["session"].update(dut="device", device="Test amp", load=8.0)
    s["zout"].update(load2=4.0, pts="1", fft=16384, level=-20.0)
    pts = Z.frequencies(s["zout"], 48000, 16384)
    first, second = pts[3], pts[6]

    def pause(text, info):
        stage.load_ohm = 4.0                                  # the load swapped; then the second pass's tone is silent twice
        fake.spoil = [{"hz": second, "faults": ["silent", "silent"]}]
    fake.spoil = [{"hz": first, "faults": ["stale"]}]          # the first pass's block holds the tone before, once
    raw = Z.acquire(E.Ctx(qa, s, pause=pause))
    r = Z.analyse(raw, s)
    assert r["retaken"] == [pytest.approx(first, rel=0.02)] and [m["f"] for m in r["missing"]] == [pytest.approx(second, rel=0.02)]
    assert len(r["graph"]["f"]) == len(pts) - 1 and raw.arrays["L1"].shape[0] == raw.arrays["L2"].shape[0] == len(pts) - 1
    assert all(abs(x - r["missing"][0]["f"]) > 1 for x in r["graph"]["f"])
    for c in "LR":
        assert r["channels"][c]["seriesR"] == pytest.approx(1.2, rel=0.01)          # read on the tones both passes held
    assert "1 point left out" in r["summary"] and any(ch["text"].startswith("1 point left out of the curve") for ch in r["checks"])
    assert ["Retaken and left out", "1 point retaken, 1 left out", ""] in readings_rows("zout", r)


def _hum_bench(fs=48000, **fake_kw):
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw)
    qa = QA403(fake, settle_s=0.0, relock_s=0, sample_rate=fs)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    return qa


def _run(meas, qa, s):
    try:
        return E.ANALYSE[meas](E.ACQUIRE[meas](E.Ctx(qa, s)), s)
    finally:
        qa.close()


def test_a_level_sweep_keeps_steps_heard_under_hum_at_the_other_mains_and_says_the_mains_looks_wrongly_set():
    # 1 mV of 50 Hz hum, louder than the quietest steps' tone, with Mains at 60: each block holds its tone 35 dB over the
    # noise beside it, so every step is kept, the line is named, and the mains the hum contradicts is said
    sweep = {"from": -80.0, "to": -40.0, "step": 5.0, "floor": "Off"}
    r = _run("tvl", _hum_bench(hum=[(50.0, 1e-3), (100.0, 3e-4)]), cfg(tvl=sweep))
    assert [st["dbv"] for st in r["steps"]] == [-80.0 + 5 * i for i in range(9)] and not r["missing"]
    texts = [c["text"] for c in r["checks"]]
    assert not any("left out" in t for t in texts) and "left out" not in r["summary"]
    assert any(t.startswith("At 4 steps (−80 dBV, −75 dBV, −70 dBV, …) another line was stronger than the tone, at its "
                            "strongest 49.8 Hz") for t in texts)
    assert any("sits on 50 Hz, the other mains frequency, not on a multiple of the 60 Hz the Mains setting gives: if it is "
               "hum and the mains here is 50 Hz, set Mains to 50 Hz" in t for t in texts)
    # with Mains set right the hum is set aside: every step kept, nothing said of it
    r = _run("tvl", _hum_bench(hum=[(50.0, 1e-3), (100.0, 3e-4)]), cfg(tvl=sweep, noise={"mains": 50}))
    assert len(r["steps"]) == 9 and not r["missing"]
    assert not any("stronger than the tone" in c["text"] or "Mains setting" in c["text"] for c in r["checks"])


def test_a_frequency_sweep_keeps_its_steps_under_a_supplys_whine_and_names_it():
    # a 2 mV whine at 31 kHz, stronger than a -60 dBV sweep's tone at 96 kHz: the run was failed with "Every point was left
    # out ... Is the device on and connected?"; each tone is there, at its level
    r = _run("tvf", _hum_bench(fs=96000, hum=[(31000.0, 2e-3)], dut_gain_db=0.0),
             cfg(tvf={"level": -60.0, "pts": "1", "floor": "Off", "settle": None}))
    assert len(r["steps"]) == 11 and not r["missing"]
    said = [c for c in r["checks"] if "stronger than the tone" in c["text"]]
    assert len(said) == 1 and said[0]["level"] == "ok" and "31 kHz" in said[0]["text"]
    assert not any("Mains setting" in c["text"] for c in r["checks"])


def test_a_lone_line_on_the_other_mains_multiple_is_not_called_mains():
    # a device's own 450 Hz line (the 9th multiple of 50 Hz, none at 50 Hz itself) on a 60 Hz bench was said to be "on
    # 50 Hz mains", and the advice was to set Mains to 50: where the line sits is said, and the advice holds only if it is hum
    sweep = {"from": -80.0, "to": -50.0, "step": 10.0, "floor": "Off"}
    r = _run("tvl", _hum_bench(hum=[(450.0, 1e-3)]), cfg(tvl=sweep))
    texts = [c["text"] for c in r["checks"]]
    assert any("another line was stronger than the tone" in t and "450 Hz" in t for t in texts)
    assert not any("is on 50 Hz mains" in t for t in texts)
    assert any("sits on the 9th multiple of 50 Hz, the other mains frequency, not on a multiple of the 60 Hz the Mains "
               "setting gives: if it is hum and the mains here is 50 Hz" in t for t in texts)


def test_a_level_sweep_set_at_the_output_names_its_louder_steps_as_its_axis_does():
    # 100 uV to 10 mV at the output of a 20 dB device, 1 mV of 50 Hz hum: the steps under the hum were named by the
    # generator's level ("-100 dBV, -90 dBV") beside the line's level at the input (-60 dBV), 40 dB apart where the line
    # stood 20 dB over the tone; they are named by the output aimed at, as the axis and the retake notes name them, and the
    # tone's level at the input is given beside the line's
    sweep = {"drive": "Output volts", "fromV": 1e-4, "toV": 0.01, "step": 10.0, "floor": "Off"}
    r = _run("tvl", _hum_bench(hum=[(50.0, 1e-3)], dut_gain_db=20.0), cfg(tvl=sweep))
    said = [c["text"] for c in r["checks"] if "another line was stronger than the tone" in c["text"]]
    assert len(said) == 1
    assert said[0].startswith("At 2 steps (100 µV, 316 µV) another line was stronger than the tone"), said[0]
    assert "dBV on IN" in said[0] and "where the tone read −80.0 dBV" in said[0], said[0]
    assert "−100 dBV" not in said[0]
