"""Compressors, limiters and expanders (app/dynamics.py, app/recovery.py): the static curve's ratio and threshold from a
level sweep, and the attack (with its overshoot) and release from the Signal generator's burst."""
import math

import numpy as np
import pytest

from app import dynamics as D
from app import engine as E
from app import recovery as RV
from app import settings as ST
from qa403 import sweep as SW

FS = 48000


def rows(f, lo=-60, hi=0, step=4, thdn=-60.0):
    return [{"dbv": float(x), "L": {"fundamental": f(x), "thdn": thdn}} for x in range(lo, hi + 1, step)]


def test_the_static_curve_is_read_as_its_kind():
    lin = D.fit(rows(lambda x: x + 6), "L")
    assert lin["kind"] == "linear" and lin["ratio"] == pytest.approx(1.0) and lin["thresholdIn"] is None
    comp = D.fit(rows(lambda x: x + 10 if x < -20 else -10 + (x + 20) / 4), "L")
    assert comp["kind"] == "compression" and comp["ratio"] == pytest.approx(4.0, rel=1e-3)
    assert comp["thresholdIn"] == pytest.approx(-20.0, abs=0.05) and comp["thresholdOut"] == pytest.approx(-10.0, abs=0.05)
    lim = D.fit(rows(lambda x: x + 10 if x < -12 else -2 + (x + 12) / 500), "L")
    assert lim["kind"] == "limiting" and lim["ratioAtLeast"] and "≥ 100.00 : 1" in D.text(lim)
    exp = D.fit(rows(lambda x: x + 10 if x > -40 else -30 + (x + 40) * 3), "L")
    assert exp["kind"] == "expansion" and exp["ratio"] == pytest.approx(3.0, rel=1e-3) and exp["thresholdIn"] == pytest.approx(-40, abs=0.05)
    up = D.fit(rows(lambda x: x + 10 if x > -30 else -20 + (x + 30) / 2), "L")
    assert up["kind"] == "upward compression" and up["ratio"] == pytest.approx(2.0, rel=0.03)    # its knee between two steps


def test_a_slight_curve_or_noise_is_not_a_knee_and_noisy_steps_are_left_out():
    rng = np.random.default_rng(3)
    noisy = D.fit([dict(r, L=dict(r["L"], fundamental=r["L"]["fundamental"] + rng.normal(0, 0.02))) for r in rows(lambda x: x)], "L")
    assert noisy["kind"] == "linear"
    rs = rows(lambda x: x + 10 if x < -20 else -10 + (x + 20) / 4)
    for r in rs[:4]:
        r["L"]["thdn"] = -5.0                       # mostly noise at the bottom: not counted
    assert D.fit(rs, "L")["points"] == len(rs) - 4
    assert D.fit(rows(lambda x: x)[:2], "L") is None


def test_a_compressor_through_the_level_sweeps_analysis():
    n = 16384
    f = round(1000 / (FS / n)) * FS / n
    t = np.arange(n) / FS
    steps = []
    for x in range(-50, 1, 5):
        out = x + 6 if x < -20 else -14 + (x + 20) / 4             # 6 dB of gain, then 4 : 1 above -20 dBV in
        tone = math.sqrt(2) * 10 ** (out / 20) * np.sin(2 * np.pi * f * t) + np.random.default_rng(x + 99).normal(0, 1e-6, n)
        steps.append(SW.Step(set_value=float(x), freq_hz=f, level_dbv=float(x), input_range=0, output_range=None, readings={}, raw=(tone, tone, 0), n=n))
    raw = E._stepped_raw("tvl", FS, SW.SweepResult("level", steps), {"f": f, "channels": "LR", "drive": None})
    s = ST.validate_patch(ST.defaults(), {"tvl": {"from": -50, "to": 0, "step": 5}})
    d = E.analyse_tvl(raw, s)["channels"]["L"]["dynamics"]
    assert d["kind"] == "compression" and d["ratio"] == pytest.approx(4.0, rel=0.01) and d["thresholdIn"] == pytest.approx(-20, abs=0.2)


def _compressed_bursts(attack_ms, release_ms, seconds=3.0, f=1000.0, on=200, period=1000, down=20.0, thr=-25.0, ratio=4.0):
    """A burst signal through a feed-forward compressor whose gain moves with the given time constants."""
    n = int(seconds * FS)
    k = np.arange(n)
    spc = int(FS / f)
    cyc = (k // spc) % period
    lvl = np.where(cyc < on, -10.0, -10.0 - down)                       # dBV in: the burst, the quiet tone
    target = -np.maximum(lvl - thr, 0) * (1 - 1 / ratio)                 # gain reduction wanted, dB
    a_c, r_c = 1 - math.exp(-1 / (attack_ms / 1000 * FS)), 1 - math.exp(-1 / (release_ms / 1000 * FS))
    g = np.empty(n)
    v = 0.0
    for i in range(n):
        v += (target[i] - v) * (a_c if target[i] < v else r_c)
        g[i] = v
    return math.sqrt(2) * 10 ** ((lvl + g) / 20) * np.sin(2 * np.pi * f * k / FS)


def test_attack_overshoot_and_release_from_the_burst():
    x = _compressed_bursts(5.0, 50.0)
    r = RV.analyse({"L": np.array([x]), "R": np.array([x])}, FS, 1000.0, 200, 1000, 20.0)
    L = r["channels"]["L"]
    gr = 15 * (1 - 1 / 4)                                               # 11.25 dB of gain reduction in the burst
    assert L["compression"] == pytest.approx(gr, abs=0.3)
    assert L["attackMs"] == pytest.approx(5 * math.log(gr), abs=2.0)    # within 1 dB after tau ln(GR / 1 dB)
    assert L["recoveryMs"] == pytest.approx(50 * math.log(gr), abs=3.0)  # the release, the same way
    assert L["overshootDb"] == pytest.approx(gr * math.exp(-1.5 / 5), abs=1.0) and "attack" in r["text"]   # read from the first whole cycle, 1 to 2 ms in
    flat = np.sin(2 * np.pi * 1000 * np.arange(3 * FS) / FS) * np.where(((np.arange(3 * FS) // 48) % 1000) < 200, 1.0, 0.1)
    q = RV.analyse({"L": np.array([flat]), "R": np.array([flat])}, FS, 1000.0, 200, 1000, 20.0)["channels"]["L"]
    assert q["attackMs"] == 0.0 and abs(q["overshootDb"]) < 0.2 and abs(q["compression"]) < 0.1


def test_attack_and_release_by_each_rule():
    x = _compressed_bursts(5.0, 50.0)
    gr = 15 * (1 - 1 / 4)
    read = lambda rule: RV.analyse({"L": np.array([x]), "R": np.array([x])}, FS, 1000.0, 200, 1000, 20.0, rule=rule)  # noqa: E731
    one, ansi, tau = read("Within 1 dB"), read("ANSI S3.22"), read("Time constant")
    assert one["rule"] == "Within 1 dB" and one["channels"]["L"]["releaseMs"] == one["channels"]["L"]["recoveryMs"]
    A = ansi["channels"]["L"]
    assert A["attackMs"] == pytest.approx(5 * math.log(gr / 3), abs=2.0) and A["releaseMs"] == pytest.approx(50 * math.log(gr / 4), abs=3.0)
    T = tau["channels"]["L"]
    assert T["attackMs"] == pytest.approx(5.0, abs=1.5) and T["releaseMs"] == pytest.approx(50.0, abs=2.5)     # the time constants set
    assert "Time constant" in tau["text"] and T["recoveryMs"] == one["channels"]["L"]["recoveryMs"]              # 1 dB recovery kept as it was
    flat = np.sin(2 * np.pi * 1000 * np.arange(3 * FS) / FS) * np.where(((np.arange(3 * FS) // 48) % 1000) < 200, 1.0, 0.1)
    q = RV.analyse({"L": np.array([flat]), "R": np.array([flat])}, FS, 1000.0, 200, 1000, 20.0, rule="Time constant")["channels"]["L"]
    assert q["attackMs"] is None and q["releaseMs"] is None                                                      # no change to time


def test_a_stage_swept_into_clipping_is_not_read_as_a_compressor():
    """A plain 20 dB stage with no compressor, swept past clipping, read 'compresses 1.42 : 1 above -10.4 dBV in': the
    'ratio' only said how far past clipping the sweep ran. Its steps above the knee distort (4 to 11 % THD+N) where a
    compressor's hardly do: it is called clipping and no ratio is given; a compressor keeps its ratio."""
    clip = rows(lambda x: x + 20 if x < -12 else 8 + (x + 12) / 3)
    for r in clip:
        r["L"]["thdn"] = -100.0 if r["dbv"] < -12 else -32.0 + 1.5 * (r["dbv"] + 12)        # 2.5 % rising to 20 %
    d = D.fit(clip, "L")
    assert d["kind"] == "compression" and d["clipping"] and d["thdnAbove"] == pytest.approx(-14.0)
    words = D.text(d)
    assert "clipping" in words and "no ratio" in words and " : 1" not in words, words
    comp = D.fit(rows(lambda x: x + 10 if x < -20 else -10 + (x + 20) / 4, thdn=-70.0), "L")
    assert not comp["clipping"] and D.text(comp).startswith("compresses 4.00 : 1")
