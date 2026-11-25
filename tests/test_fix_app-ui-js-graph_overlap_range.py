"""The line under the graph's title prints the blocks' overlap as the tile and the readings print it [design F4/F5 5]:
live blocks whose starts are not evenly spaced (0, h, h + N, h + 2N, h an eighth of the block) overlap by 0 % to
87.5 %, and the line gave "0 %: ... each block its own capture" where the tile gave the range. The noise method's
line takes a channel's range the same way, where a channel carries one."""
import copy

import numpy as np
import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

from test_window_leakage import FS, make_qa  # noqa: E402
from test_window_shows import app, hint_of  # noqa: E402,F401  (skips off macOS)

from app import engine as E  # noqa: E402
from app import readings  # noqa: E402
from app import settings as ST  # noqa: E402

N = 8192
H = N // 8
STARTS = [0, H, H + N, H + 2 * N]


def _uneven_live_noise():
    s = ST.validate_patch(ST.defaults(), {"noise": {"fft": N, "avg": 4, "mains": 60, "win": "Hann"}})
    rng = np.random.default_rng(7)
    x = {c: 1e-5 * rng.standard_normal(max(STARTS) + N) for c in "LR"}
    arrs = {c: np.stack([x[c][st:st + N] for st in STARTS]).astype(np.float32) for c in "LR"}
    meta = {"input_range": 0, "fft": N, "avg": 4, "overloaded": False, "block_starts": list(STARTS),
            "block_segments": [0] * 4, "in_wiring": "balanced", "load_ohms": 0.0, "live": True}
    return E.analyse_noise(E.Raw("noise", FS, arrs, meta), s)


def test_the_graph_line_prints_the_range_uneven_live_blocks_overlap_by(app):
    r = _uneven_live_noise()
    assert r.get("overlapRangePct") == [0.0, 87.5]
    words = readings.averaging_text(r["overlapPct"], r["effectiveAverages"], r["blocksAveraged"], r["overlapRangePct"])
    assert words.startswith("0–87.5 %: ") and "each block its own capture" not in words
    hint = hint_of(app, "noise", r)["hint"]
    assert ("blocks’ overlap " + words) in hint, hint
    assert "each block its own capture" not in hint, hint


def test_the_noise_method_s_line_prints_a_channel_s_range(app):
    s = ST.validate_patch(ST.defaults(), {"fr": {"method": "Noise", "level": -10.0, "periodic": "Random"}})
    r = E.ANALYSE["fr"](E.ACQUIRE["fr"](E.Ctx(make_qa(seed=6), s)), s)
    r = copy.deepcopy(r)
    for c in "LR":                                   # a channel whose blocks overlap unevenly, as the tile reads it
        r["channels"][c]["overlapRangePct"] = [0.0, 50.0]
    x = r["channels"]["L"]
    words = readings.averaging_text(x["overlapPct"], x["effectiveAverages"], x["averages"], x["overlapRangePct"])
    assert words.startswith("0–50 %: "), words
    chip = hint_of(app, "fr", r)["chip"]
    assert (", overlap " + words) in chip, chip
