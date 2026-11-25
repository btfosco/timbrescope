"""A tone read by Resample is analysed on N <= n - 256 frames at its own rate, so its lobe and a bin are a little wider
than the blocks'. The AES17-2020 notch (the lobe and a bin, no 10 Hz floor [design Decision 8]) was compared with the
blocks' width, and the check that THD+N's notch was widened for a leaking tone, and the readings' "THD+N notch, either
side" row, were given where nothing leaked. The stated notch is now that of the spectrum THD+N was read on."""
import math

import numpy as np
import pytest

from app import engine as E
from app import readings
from app import settings as ST

FS, N, F0 = 48000, 32768, 1000.37
AES = "AES17-2020, second-order"


def _raw(blocks, n=N, extra=None):
    t = np.arange(n * blocks) / FS
    rng = np.random.default_rng(3)
    arr = {}
    for c in "LR":
        x = math.sqrt(2) * 0.5 * np.sin(2 * np.pi * F0 * t + 0.3) + rng.normal(0, 1e-7, t.size)
        if extra:
            x = x + math.sqrt(2) * 0.5 * 10 ** (extra[1] / 20) * np.sin(2 * np.pi * extra[0] * t + 1.1)
        arr[c] = x.reshape(blocks, n)
    meta = {"tone": False, "channels": "LR", "fft": n, "avg": blocks, "out_wiring": "balanced", "in_wiring": "balanced",
            "exact": False, "drive": None, "load_ohms": 0.0, "ext_db": [0.0, 0.0], "input_range": 6, "output_range": 8,
            "overloaded": False, "block_starts": [i * n for i in range(blocks)]}
    return E.Raw("thd", FS, arr, meta)


def _said(r):
    widened = [c["text"] for c in r["checks"] if "THD+N's notch was widened" in c["text"]]
    row = [x for x in readings.readings_rows("thd", r, None) if x[0] == "THD+N notch, either side"]
    return widened, row


@pytest.mark.parametrize("n_fft", [16384, 32768, 131072])
def test_a_resampled_tone_under_the_aes17_notch_is_not_said_widened(n_fft):
    s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": n_fft, "avg": 1, "xtalk": "Off",
                                                  "notch": AES, "win": "Hann", "fit": "Resample"}})
    r = E.analyse_thd(_raw(1, n_fft), s)
    assert r["fit"]["how"] == "Resampled"
    lobe = 3 * F0 / r["fit"]["periods"]                 # Hann's lobe and a bin, at the resampled spectrum's bin (f0 / k)
    assert [r["channels"][c]["notchHz"] for c in "LR"] == [pytest.approx(lobe, abs=1e-3)] * 2
    assert _said(r) == ([], [])
    assert r["notchNominalHz"] == pytest.approx(lobe, abs=1e-3)       # the lobe itself, not 10 Hz (stays as it was made)


def test_a_tone_that_does_leak_is_still_said_widened():
    # the same tone read by Window with sidebands 60 Hz off at -60 dBc: the notch widens to take them, and is said so
    s = ST.validate_patch(ST.defaults(), {"thd": {"fft": N, "avg": 4, "fund": "Typed", "fundHz": F0, "fit": "Window",
                                                  "xtalk": "Off", "notch": AES, "win": "Hann"}})
    r = E.analyse_thd(_raw(4, N, (F0 + 60, -60.0)), s)
    widened, row = _said(r)
    assert len(widened) == 1 and widened[0].endswith(" keeps it at ±4.39 Hz.") and len(row) == 1
    assert r["notchNominalHz"] == pytest.approx(3 * FS / N, abs=1e-3)


@pytest.mark.parametrize("win", ["Hann", "Rectangle"])
@pytest.mark.parametrize("n_fft", ST.FFT_ALL)
def test_a_resampled_tone_is_not_said_widened_at_any_fft_size(n_fft, win):
    # the stated notch was compared unrounded with the notch read, which is kept to 0.001 Hz: at 1,048,576 points through
    # Rectangle the lobe and a bin are 0.0916 Hz, kept as 0.092, which stood more than 0.1 % over it with nothing leaking
    s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": n_fft, "avg": 1, "xtalk": "Off",
                                                  "notch": AES, "win": win, "fit": "Resample"}})
    r = E.analyse_thd(_raw(1, n_fft), s)
    assert r["fit"]["how"] == "Resampled"
    assert _said(r) == ([], [])
