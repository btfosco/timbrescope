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
    assert max(abs(r["channels"]["L"]["flatMin"]), abs(r["channels"]["L"]["flatMax"])) < 0.05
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

