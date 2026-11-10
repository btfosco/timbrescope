"""Test signals for the outputs. A tone is placed on an FFT bin centre (so its level reads exactly with any window)
and faded in and out inside the lead-in and tail, so the outputs start and end at zero: no click, and no voltage left
on the output when streaming stops."""
from __future__ import annotations

from typing import Tuple

import numpy as np

FADE_S = 0.010


def bin_centred(freq_hz: float, fs: int, n: int) -> float:
    step = fs / n
    return max(1, int(round(freq_hz / step))) * step


def lead_frames(fs: int) -> int:
    """Lead-in and tail around the analysed block: 2048 frames at 48 kHz (43 ms), scaled with the sample rate, so the
    1 ms output-to-input latency and the 10 ms fade both finish before the block starts."""
    return 2048 * max(1, fs // 48000)


def tone(freq_hz: float, dbv: float, fs: int, n: int, fade_s: float = FADE_S) -> Tuple[np.ndarray, float]:
    """A sine of `dbv` (RMS) across lead-in + n + tail frames; returns (volts, the bin-centred frequency used)."""
    lead = lead_frames(fs)
    f = bin_centred(freq_hz, fs, n)
    total = lead + n + lead
    x = np.sqrt(2) * 10 ** (dbv / 20) * np.sin(2 * np.pi * f * np.arange(total) / fs)
    m = min(int(fade_s * fs), lead // 2)
    ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(m) / m)
    x[:m] *= ramp
    x[-m:] *= ramp[::-1]
    return x, f


def silence(fs: int, n: int) -> np.ndarray:
    return np.zeros(lead_frames(fs) + n + lead_frames(fs))
