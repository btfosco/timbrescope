"""Phono stages: the generator shaped by the inverse RIAA curve (a log sweep, stepped tones), the response read against
the RIAA curve, and the ceiling held to the shaped sweep's loud end. On the
simulated analyzer's loopback, where the answers are known: a flat path read against the RIAA curve is the curve upside
down. (A real stage is the bench's to show: scripts/bench_pass.py and docs/bench-log.md.)"""
import math

import numpy as np
import pytest

from app import engine as E
from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store
from qa403 import measure as M
from qa403 import signals
from qa403.fake import FakeAnalyzer


def controller(tmp_path, **fake_kw):
    make = (lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw)) if fake_kw else None
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False, fake_factory=make)
    c.new_project("Phono")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    return c


def confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


def done(c, job):
    j = c.wait_job(job["id"], 120)
    assert j["state"] == "done", j
    return j


def test_the_riaa_curve_and_its_inverse():
    g, p = M.riaa_response([20.0, 1000.0, 20000.0])
    assert abs(g[0] - 19.27) < 0.01 and abs(g[1]) < 1e-9 and abs(g[2] + 19.62) < 0.01          # the published figures
    assert abs(p[1] + 48.95) < 0.05                                                              # the curve's own phase at 1 kHz
    e = E.emphasis_db({"emph": "RIAA inv"}, [20.0, 1000.0, 20000.0])
    assert np.allclose(e, -g, atol=1e-9) and not E.emphasis_db({"emph": "None"}, [20.0, 20000.0]).any()


def test_a_shaped_log_sweep_follows_the_curve_as_it_passes_each_frequency():
    fs, n = 48000, 131072
    flat = signals.log_sweep(20.0, 20000.0, -20.0, fs, n, fade_s=0.0)[1]
    shaped = signals.log_sweep(20.0, 20000.0, -20.0, fs, n, fade_s=0.0, shape=lambda f: E.emphasis_db({"emph": "RIAA inv"}, f))[1]
    length = n - 2 * 2048
    t_of = lambda f: int(2048 + length * math.log(f / 20.0) / math.log(1000.0))               # noqa: E731  (where the sweep is at f)
    for f, db in ((30.0, -18.6), (1000.0, 0.0), (15000.0, 17.2)):
        a, b = t_of(f) - 400, t_of(f) + 400
        ratio = 20 * math.log10(np.abs(shaped[a:b]).max() / np.abs(flat[a:b]).max())
        assert abs(ratio - db) < 0.3, (f, ratio)


def test_a_loopback_swept_with_the_shaped_generator_still_reads_flat_and_against_the_riaa_curve_reads_the_curve_upside_down(tmp_path):
    c = controller(tmp_path)
    c.patch_settings({"fr": {"method": "Chirp", "level": -30.0, "emph": "RIAA inv", "len": 131072, "range": "Auto"}})
    confirm(c)
    done(c, c.run("fr"))
    r = c.results("fr")["results"]
    assert r["emphasis"] == "RIAA inv" and r["target"] == "Flat" and r["summary"].startswith("Flat within")
    for ch in "LR":                                              # read against what was played at each frequency: the path is flat
        assert max(abs(r["channels"][ch]["flatMin"]), abs(r["channels"][ch]["flatMax"])) < 0.05
    c.patch_settings({"fr": {"target": "RIAA"}})                 # an analysis setting: the run on show, read again
    r = c.results("fr")["results"]
    assert r["target"] == "RIAA" and "of the RIAA curve" in r["summary"]
    ch = r["channels"]["L"]
    assert abs(ch["flatMin"] + 19.27) < 0.06 and abs(ch["flatMax"] - 19.62) < 0.3 and abs(ch["gain1k"]) < 0.05      # (the top band sits a little under 20 kHz)
    v = c.results("fr")["verdict"]
    assert v["pass"] is False                                    # the limit holds the deviation from the curve
    # stepped: each tone at its own level, its gain against that level
    c.patch_settings({"fr": {"method": "Stepped", "target": "Flat", "ppo": "1"}})
    j = done(c, c.run("fr"))
    rec = c.run_record(j["runIds"][-1])
    r = c.results("fr")["results"]
    # every tone in the band reads flat (the shaping undone); not flatMin, which reads 20 kHz between the 11.4 and 23 kHz
    # tones, and 23 kHz (0.48 x the rate) lies where the simulated analyzer's delay filter, as a real one's, rolls off
    g = r["graph"]["L"]
    assert max(abs(v) for f, v in zip(g["f"], g["gain"]) if f <= 20000.0) < 0.05
    pts = c.job_points(j["id"])["points"]
    lv = {round(p["x"]): p["L"]["level"] for p in pts}
    lo, hi = min(lv), max(lv)
    assert lv[hi] - lv[lo] > 30 and rec["settings"]["fr"]["emph"] == "RIAA inv"           # the tones climbed with the curve


def test_the_stepped_frequency_sweep_takes_the_same_shaping(tmp_path):
    c = controller(tmp_path)
    c.patch_settings({"tvf": {"emph": "RIAA inv", "level": -30.0, "pts": "1", "fft": 8192, "settle": None, "start": 20.0, "stop": 20000.0}})
    confirm(c)
    done(c, c.run("tvf"))
    steps = c.results("tvf")["results"]["steps"]
    want = E.emphasis_db({"emph": "RIAA inv"}, [st["set"] for st in steps])      # by the frequency asked for (each plays at its nearest bin)
    assert all(abs(st["dbv"] - (-30.0 + w)) < 1e-6 for st, w in zip(steps, want))
    assert all(abs(st["L"]["gain"]) < 0.05 for st in steps)


def test_the_ceiling_holds_the_shaped_sweeps_loud_end(tmp_path):
    c = controller(tmp_path)
    s = ST.validate_patch(ST.defaults(), {"fr": {"emph": "RIAA inv", "level": -30.0, "stop": 20000.0}})
    assert abs(E.peak_level("fr", s) - (-30.0 + 19.62)) < 0.01
    c.patch_settings({"fr": {"method": "Chirp", "emph": "RIAA inv", "level": -10.0}})        # its top would play +10.8 dBV
    confirm(c)
    with pytest.raises(ApiError) as e:
        c.run("fr")
    assert e.value.code == "above_ceiling" and c.status()["outputOn"] is None
    c.patch_settings({"fr": {"level": -21.0}})                                                # -0.2 dBV at the top: allowed
    done(c, c.run("fr"))


def test_the_gain_is_said_at_the_frequency_asked_for():
    s = ST.validate_patch(ST.defaults(), {"session": {"dut": "device"}})
    said = lambda hz: E.loopback_check(s, 49.24, at_hz=hz)[0]["text"]          # noqa: E731
    assert said(999.8) == "The device's gain at 1 kHz: +49.24 dB."                # a tone moved onto its bin, 999.8 Hz
    assert said(1000.0) == "The device's gain at 1 kHz: +49.24 dB." and said(99.6) == "The device's gain at 99.6 Hz: +49.24 dB."
    assert said(None) == "The device's gain: +49.24 dB."


def swept(patch, **fake_kw):
    from qa403 import QA403
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **fake_kw)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"fr": dict({"method": "Chirp", "len": 262144}, **patch)})
    return E.acquire_fr(E.Ctx(qa, s)), s


def test_the_shaped_sweep_reads_each_harmonic_against_the_level_it_was_made_at():
    # a second harmonic that grows with the level (y = x + a2 x^2): from a sweep shaped by the inverse RIAA curve it is
    # made at f's level and deconvolved by 2f's, 2.6 to 6 dB more, which read that much too low before this was put back
    a2, level = 0.2, -22.0
    raw, s = swept({"emph": "RIAA inv", "level": level}, distortion=(a2, 0.0))
    hm = E.analyse_fr(raw, s)["graph"]["harm"]["L"]
    got = [(f, v) for f, v in zip(hm["f"], hm["h2"]) if 200 <= f <= 2000]     # (below, the squared term's other product shows:
                                                                             # the sweep's rising level, rectified)
    assert all(v is not None for _, v in got)
    want = [20 * math.log10(a2 * math.sqrt(2) * 10 ** ((level + e) / 20) / 2) for e in E.emphasis_db({"emph": "RIAA inv"}, [f for f, _ in got])]
    assert max(abs(v - w) for (_, v), w in zip(got, want)) < 0.3
    # read against the RIAA curve, the response loses the curve; the harmonics are still against what the device put out
    hm2 = E.analyse_fr(raw, ST.validate_patch(s, {"fr": {"target": "RIAA"}}))["graph"]["harm"]["L"]
    assert max(abs(a - b) for a, b in zip(hm["h2"], hm2["h2"]) if a is not None and b is not None) < 0.01
    assert [v is None for v in hm["h2"]] == [v is None for v in hm2["h2"]]


def test_mains_hum_in_a_sweep_is_not_read_as_distortion():
    # On the bench (12 Nov 2026) a phono stage at 0.5 mV, a 60 Hz line 43 dB under its output: the sweep read "THD
    # -18 dB at 30 Hz" (the line where 30 Hz's second harmonic is looked for) and -23 dB at 20 Hz (its third).
    raw, s = swept({"level": -40.0}, hum=[(60.0, 1e-3)])
    r = E.analyse_fr(raw, s)
    L, hm = r["channels"]["L"], r["graph"]["harm"]["L"]
    low = [(f, hm["thd"][i]) for i, f in enumerate(hm["f"]) if f < 200 and hm["thd"][i] is not None]
    assert not low, low
    assert L["sweepThdMax"] is None and L["sweepThd1k"] is None
    at30 = min(range(len(hm["f"])), key=lambda i: abs(hm["f"][i] - 30.0))
    assert hm["floor"][at30] > -40.0                                  # and the floor shows the line: nothing reads there


def test_noise_alone_in_a_sweep_is_not_read_as_distortion():
    # a noisy device and a quiet tone: narrow bands at the bottom hold one reading each, and one draw of noise is 3 dB
    # over its average one time in seven
    raw, s = swept({"level": -50.0}, dut_noise=3e-4)
    r = E.analyse_fr(raw, s)
    for c in "LR":
        hm = r["graph"]["harm"][c]
        assert sum(v is not None for v in hm["thd"]) <= 3, [(f, v) for f, v in zip(hm["f"], hm["thd"]) if v is not None]
        assert r["channels"][c]["sweepThdMax"] is None and r["channels"][c]["sweepThd1k"] is None


def test_a_sweep_that_finds_no_distortion_says_what_it_was_under():
    from app import readings as RD
    raw, s = swept({"level": -50.0}, dut_noise=3e-4)
    r = E.analyse_fr(raw, s)
    L = r["channels"]["L"]
    assert L["sweepThd1k"] is None and -60.0 < L["sweepFloor1k"] < -20.0       # the floor at 1 kHz: what a harmonic there had to pass
    rows = {row[0]: row[1:] for row in RD.readings_rows("fr", r)}
    assert rows["THD at 1 kHz, from the sweep"][0] == f"< {L['sweepFloor1k']:.1f} dB, H2 to H5 all below the sweep's noise (a bound)"
    assert "  H2" not in rows and "Worst THD from the sweep" not in rows      # nothing to say, so nothing said
    raw, s = swept({"level": -6.0}, distortion=(0.02, 0.0))                    # and a harmonic it can read is read as before
    r = E.analyse_fr(raw, s)
    rows = {row[0]: row[1:] for row in RD.readings_rows("fr", r)}
    assert rows["THD at 1 kHz, from the sweep"][0].endswith(" dB") and not rows["THD at 1 kHz, from the sweep"][0].startswith("<")
    assert "  H2" in rows and "Worst THD from the sweep" in rows


def test_the_step_response_of_a_phono_stage_is_read_against_the_curve_too():
    # an ideal phono stage, made by putting the simulated loopback's recordings through the RIAA curve
    raw, s = swept({"level": -20.0})
    n = len(raw.arrays["L"])
    R = M.riaa_complex(np.fft.rfftfreq(n, 1 / raw.fs))
    for c in "LR":
        raw.arrays[c] = np.fft.irfft(np.fft.rfft(raw.arrays[c].astype(float)) * R, n)
    flat = E.analyse_fr(raw, s)                                    # read as if it were meant to be flat: its step never settles
    assert flat["channels"]["L"]["stepRiseUs"] is None and flat["channels"]["L"]["stepOvershootPct"] is None
    r = E.analyse_fr(raw, ST.validate_patch(s, {"fr": {"target": "RIAA"}}))
    L = r["channels"]["L"]
    assert abs(L["stepRiseUs"] - r["stepRiseFloorUs"]) < 0.05 * r["stepRiseFloorUs"]      # against the curve: a flat device's rise
    assert L["stepOvershootPct"] < 1.0 and max(abs(v) for v in r["graph"]["ir"]["L"]["step"][-200:]) < 1.2
    from app import readings as RD
    rows = {row[0]: row[1:] for row in RD.readings_rows("fr", flat)}
    assert "Step response, overshoot" not in rows                 # nothing is said about a step that has no settled value
    assert rows["Step response"][0] == "no settled step: the response is far from flat"
    # and the other way up (a loopback read against the curve: treble 20 dB up, the step a spike): no "overshoot 1850 %"
    raw, s = swept({"level": -30.0, "target": "RIAA"})
    up = E.analyse_fr(raw, s)["channels"]["L"]
    assert up["stepRiseUs"] is None and up["stepOvershootPct"] is None and up["ringKhz"] is None
