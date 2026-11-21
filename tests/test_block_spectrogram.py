"""A spectrogram of one block (Cabot, Fundamentals of Modern Audio Measurement: a short FFT every few milliseconds through
the acquired record): distortion arriving within a block, where Noise & hum's rows are whole blocks."""
import base64

import numpy as np
import pytest

from app import engine as E
from app import settings as ST

FS = 48000


def grid(sg, c="L"):
    return np.frombuffer(base64.b64decode(sg[c]), dtype=np.uint8).reshape(sg["rows"], sg["cols"]).astype(float) - sg["offset"]


def test_a_tone_that_starts_clipping_half_way_through_the_block_shows_where():
    n = 32768
    t = np.arange(n) / FS
    x = 0.5 * np.sin(2 * np.pi * 1000 * t)
    x[n // 2:] = np.clip(x[n // 2:], -0.35, 0.35)                     # clipped from half way: odd harmonics appear there
    sg = E.block_spectrogram({"L": x, "R": x}, FS, "hann", 2048)
    assert sg["rows"] <= E.SG_ROWS and sg["frame"] == 2048 and sg["frameMs"] == pytest.approx(42.667, abs=0.01)
    assert sg["hopMs"] == pytest.approx(sg["dt"] * 1000, abs=1e-3) and sg["dt"] >= 512 / FS
    g = grid(sg)
    f = sg["fmin"] * (sg["fmax"] / sg["fmin"]) ** ((np.arange(sg["cols"]) + 0.5) / sg["cols"])
    k3 = int(np.argmin(np.abs(f - 3000)))
    first, last = g[: sg["rows"] // 4, k3].max(), g[-sg["rows"] // 4:, k3].max()
    assert last > first + 40                                         # H3 there only once it clips


def test_short_blocks_and_live_blocks_have_none():
    assert E.block_spectrogram({"L": np.zeros(3000), "R": np.zeros(3000)}, FS, "hann", 2048) is None
    t = np.arange(16384) / FS
    x = 0.3 * np.sin(2 * np.pi * 1000 * t)
    meta = {"tone": True, "f": 1000.0, "dbv": -10.0, "channels": "LR", "input_range": 0, "output_range": 0, "overloaded": False,
            "block_starts": [0], "phase0": 0.0}
    s = ST.defaults()
    run = E.analyse_thd(E.Raw("thd", FS, {"L": np.array([x]), "R": np.array([x])}, meta), s)
    # live mode's streaming updates skip it (every block would work one out); a run kept from live is analysed as a
    # run and has its own (time2-23: it had none, and its Spectrogram view was empty)
    live = E.analyse_thd(E.Raw("thd", FS, {"L": np.array([x]), "R": np.array([x])}, dict(meta, live=True, streaming=True)), s)
    kept = E.analyse_thd(E.Raw("thd", FS, {"L": np.array([x]), "R": np.array([x])}, dict(meta, live=True)), s)
    assert run["graph"]["spectrogram"]["rows"] > 10 and live["graph"]["spectrogram"] is None
    assert kept["graph"]["spectrogram"]["rows"] > 10
    assert "sgFrame" in ST.SCHEMA["gen"] and ST.validate_patch(s, {"thd": {"sgFrame": 512, "view": "Spectrogram"}})["thd"]["sgFrame"] == 512
