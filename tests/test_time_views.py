"""Time views (Metzler, AMH, on the time-domain displays): the envelope of a block in dBV, and the spectrum of a chosen
stretch of it. The scope drawn between its samples is tested with the scope (test_app_engine)."""
import math

import numpy as np
import pytest

from app import engine as E

FS = 48000


def test_the_envelope_follows_a_burst_and_a_fade():
    t = np.arange(FS) / FS
    x = 0.5 * np.sin(2 * np.pi * 1000 * t) * np.where((t > 0.2) & (t < 0.4), 1.0, 0.1)
    e = E.envelope_graph({"L": x, "R": x * np.linspace(1, 0.01, FS)}, FS, 1000.0)
    assert e["winMs"] == pytest.approx(1.0) and len(e["L"]) <= E.ENV_POINTS and e["ms"] == pytest.approx(1000.0)      # one whole period of 1 kHz makes the millisecond
    tt = e["t0"] + np.arange(len(e["L"])) * e["dt"]
    L = np.array(e["L"])
    loud, quiet = L[(tt > 0.25) & (tt < 0.35)], L[(tt > 0.5) & (tt < 0.9)]
    assert np.all(np.abs(loud - 20 * math.log10(0.5 / math.sqrt(2))) < 0.05) and np.all(np.abs(quiet - loud.mean() + 20) < 0.05)
    R = np.array(e["R"])
    assert R[-1] < R[0] - 35                                                   # the fade: 40 dB over the second
    noise = E.envelope_graph({"L": np.random.default_rng(1).normal(0, 0.01, FS)}, FS)
    assert noise["winMs"] == pytest.approx(5.0) and abs(np.median(noise["L"]) + 40) < 0.5


def test_a_stretch_is_read_on_its_own():
    t = np.arange(FS) / FS
    x = 0.5 * np.sin(2 * np.pi * 1000 * t) + np.where((t > 0.5) & (t < 0.6), 0.2 * np.sin(2 * np.pi * 7000 * t), 0.0)
    xs = {"L": x, "R": x}
    a, b = round(0.52 * FS), round(0.58 * FS)
    v = E.stretch_view(xs, FS, a, b, "Blackman-Harris", 1000.0)
    assert v["frames"] == b - a and v["from"] == pytest.approx(520.0) and v["to"] == pytest.approx(580.0) and v["binHz"] == pytest.approx(FS / (b - a), rel=1e-3)
    sp = v["spectrum"]
    f = sp["fmin"] * (sp["fmax"] / sp["fmin"]) ** ((np.arange(sp["cols"]) + 0.5) / sp["cols"])
    mx = np.array(sp["Lmx"]) / 10.0 if max(sp["Lmx"]) > 100 else np.array(sp["Lmx"])
    assert abs(f[int(np.argmax(np.where(f > 3000, mx, -999)))] - 7000) < 400                        # the tone that only the stretch holds
    before = E.stretch_view(xs, FS, int(0.1 * FS), int(0.16 * FS), "Blackman-Harris", 1000.0)
    assert v["levels"]["L"] > before["levels"]["L"] + 0.5 and len(v["waveform"]["L"]) > 100
