"""Listen to what's left (Cabot, Fundamentals of Modern Audio Measurement): the residual of a Level & distortion run, the
demodulated products of an SMPTE run, made audible and loud enough to hear."""
import io
import math
import wave

import numpy as np
import pytest

from app import engine as E
from app import settings as ST

FS = 48000


def _thd_raw(x, f0):
    return E.Raw("thd", FS, {"L": np.array([x]), "R": np.array([x])}, {})


def test_the_residual_is_the_record_less_its_fundamental_and_is_raised_to_be_heard():
    n = 32768
    t = np.arange(n) / FS
    f0 = 1000.0
    x = 0.5 * np.sin(2 * np.pi * f0 * t + 0.4) + 0.5e-4 * np.sin(2 * np.pi * 3 * f0 * t)        # H3 at -80 dB
    sig, info = E.listen_signal("thd", _thd_raw(x, f0), {"fundamentalHz": f0, "band": [20.0, 20000.0]})
    L = sig["L"]
    assert info["seconds"] >= 4.0 and abs(np.max(np.abs(L)) - 0.5) < 1e-6
    assert info["rmsV"]["L"] == pytest.approx(0.5e-4 / math.sqrt(2), rel=0.02)           # the H3 alone was left
    assert info["gainDb"] == pytest.approx(20 * math.log10(0.5 / 0.5e-4), abs=0.5)         # raised by about 80 dB
    seg = L[FS:FS + 8192]
    sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
    k = np.argmax(sp)
    assert abs(k * FS / len(seg) - 3000) < 10                                             # what is heard is 3 kHz


def test_a_drifting_record_and_a_rounded_frequency_leave_only_the_residual():
    # on the analyzer the inputs drift by millivolts over a block after a range change, and the results keep the
    # fundamental's frequency to 0.1 mHz: neither may show in what is heard
    n = 32768
    t = np.arange(n) / FS
    f0 = 1000.48828125
    x = 0.447 * np.sin(2 * np.pi * f0 * t + 0.4) + 2e-6 * np.random.default_rng(4).normal(0, 1, n) + 2.6e-3 * (1 - np.exp(-t / 0.3))
    sig, info = E.listen_signal("thd", _thd_raw(x, f0), {"fundamentalHz": round(f0, 4), "band": [20.0, 20000.0]})
    assert info["rmsV"]["L"] < 2.5e-6                                                     # the noise, about 2 uV in the band


def test_an_smpte_runs_demodulated_products_buzz_at_the_low_tones_rate():
    n = 65536
    t = np.arange(n) / FS
    m = 0.01 * np.sin(2 * np.pi * 60 * t)                                                # 1 % AM of the high tone by the low
    x = 0.4 * np.sin(2 * np.pi * 60 * t) + 0.1 * (1 + m) * np.sin(2 * np.pi * 7000 * t)
    raw = E.Raw("imd", FS, {"L": np.array([x]), "R": np.array([x])}, {"kind": "Sidebands"})
    sig, info = E.listen_signal("imd", raw, {"mode": "Single", "std": "SMPTE", "f1": 60.0, "f2": 7000.0})
    seg = sig["L"][FS:FS + 32768]
    sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
    assert abs(np.argmax(sp) * FS / len(seg) - 60) < 3 and "demodulated" in info["what"]
    assert info["rmsV"]["L"] == pytest.approx(0.1 * 0.01 / math.sqrt(2), rel=0.1)


def test_other_runs_have_nothing_to_hear():
    with pytest.raises(E.MeasureError):
        E.listen_signal("noise", E.Raw("noise", FS, {"L": np.zeros((1, 100)), "R": np.zeros((1, 100))}, {}), {})
    with pytest.raises(E.MeasureError):
        E.listen_signal("thd", _thd_raw(np.zeros(100), None), {"fundamentalHz": None})
