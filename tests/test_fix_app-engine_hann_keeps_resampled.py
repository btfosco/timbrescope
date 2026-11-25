"""A tone from outside read by Resample through a window that does not leak (Kaiser 14) is on a bin of the resampled
spectrum, at its own rate and on a few hundred frames fewer than the blocks. Where its skirt widened THD+N's notch, the
check's "Hann keeps it at" gave Hann's lobe and a bin at the blocks' rate and length (±4.39 Hz at 32768 points), while a
Hann reading of the same capture states the lobe and a bin of the resampled spectrum it is read on (±4.43 Hz). The
suggestion now takes Hann's width on that spectrum, as the stated notch does."""
import math

import numpy as np

from app import engine as E
from app import settings as ST

FS, N, F0 = 48000, 32768, 1000.37
AES = "AES17-2020, second-order"


def _raw():
    t = np.arange(N) / FS
    rng = np.random.default_rng(3)
    arr = {c: (math.sqrt(2) * 0.5 * np.sin(2 * np.pi * F0 * t + 0.3) + rng.normal(0, 1e-7, t.size)).reshape(1, N)
           for c in "LR"}
    meta = {"tone": False, "channels": "LR", "fft": N, "avg": 1, "out_wiring": "balanced", "in_wiring": "balanced",
            "exact": False, "drive": None, "load_ohms": 0.0, "ext_db": [0.0, 0.0], "input_range": 6, "output_range": 8,
            "overloaded": False, "block_starts": [0]}
    return E.Raw("thd", FS, arr, meta)


def _run(win):
    s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": N, "avg": 1, "xtalk": "Off",
                                                  "notch": AES, "win": win, "fit": "Resample"}})
    r = E.analyse_thd(_raw(), s)
    assert r["fit"]["how"] == "Resampled"
    return r, [c["text"] for c in r["checks"] if "THD+N's notch was widened" in c["text"]]


def test_hann_keeps_it_at_the_width_a_hann_reading_states():
    _, widened = _run("Kaiser 14")
    assert len(widened) == 1
    hann, said = _run("Hann")
    assert said == []                                  # the resampled Hann reading is not said widened (stays fixed)
    assert hann["notchNominalHz"] == 4.433             # the lobe and a bin of the resampled spectrum
    assert widened[0].endswith(f" Hann keeps it at ±{hann['notchNominalHz']:.3g} Hz.")
    assert widened[0].endswith(" Hann keeps it at ±4.43 Hz.")
