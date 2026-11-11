"""Test signals for the outputs. A tone is placed on an FFT bin centre (so its level reads exactly with any window)
and faded in and out inside the lead-in and tail, so the outputs start and end at zero: no click, and no voltage left
on the output when streaming stops."""
from __future__ import annotations

from typing import Optional, Tuple

import numpy as np

FADE_S = 0.010


def bin_centred(freq_hz: float, fs: int, n: int) -> float:
    step = fs / n
    return max(1, int(round(freq_hz / step))) * step


def lead_frames(fs: int) -> int:
    """Lead-in and tail around the analysed block: 2048 frames at 48 kHz (43 ms), scaled with the sample rate, so the
    1 ms output-to-input latency and the 10 ms fade both finish before the block starts."""
    return 2048 * max(1, fs // 48000)


def tone(freq_hz: float, dbv: float, fs: int, n: int, fade_s: float = FADE_S,
         extra_lead: int = 0, centre_n: Optional[int] = None) -> Tuple[np.ndarray, float]:
    """A sine of `dbv` (RMS) across lead-in + extra_lead + n + tail frames; returns (volts, the frequency used, which is
    bin-centred for the n-frame block, or for blocks of centre_n frames when n holds several to average). extra_lead
    is a dwell: the tone plays that much longer before the block."""
    lead = lead_frames(fs)
    f = bin_centred(freq_hz, fs, centre_n or n)
    total = lead + extra_lead + n + lead
    x = np.sqrt(2) * 10 ** (dbv / 20) * np.sin(2 * np.pi * f * np.arange(total) / fs)
    m = min(int(fade_s * fs), lead // 2)
    ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(m) / m)
    x[:m] *= ramp
    x[-m:] *= ramp[::-1]
    return x, f


def fade_ends(x: np.ndarray, fs: int, fade_s: float = FADE_S) -> np.ndarray:
    """A copy of x faded in and out over the first and last fade_s (inside the lead-in and tail), so any waveform
    starts and ends at zero."""
    y = np.array(x, dtype=float)
    m = min(int(fade_s * fs), lead_frames(fs) // 2, len(y) // 2)
    if m > 0:
        ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(m) / m)
        y[:m] *= ramp
        y[-m:] *= ramp[::-1]
    return y


def silence(fs: int, n: int) -> np.ndarray:
    return np.zeros(lead_frames(fs) + n + lead_frames(fs))


NOISE_CREST = 4.5                     # noise peaks are held to 4.5 x its RMS (13 dB); a sine's are 1.41 x (3 dB)


def noise(kind: str, dbv: float, fs: int, n: int, f_lo: float, f_hi: float, seed: Optional[int] = None) -> Tuple[np.ndarray, np.ndarray]:
    """Gaussian noise for a frequency response: "Pink" (equal energy per octave, falling 3 dB an octave) or "White"
    (equal per hertz), only between f_lo and f_hi, scaled so its peaks reach a sine's at `dbv` and no further: its RMS
    is then 10 dB under `dbv` (a sine's crest factor is 3 dB, this noise's 13). Returns (the whole buffer, lead-in and
    tail included; the n-frame block the analysis uses), like log_sweep."""
    lead = lead_frames(fs)
    total = n + 2 * lead
    if not 0 < f_lo < f_hi:
        raise ValueError("noise band: f_lo must be below f_hi")
    rng = np.random.default_rng(seed)
    f = np.fft.rfftfreq(total, 1 / fs)
    shape = ((f >= f_lo) & (f <= f_hi)).astype(float)
    if kind == "Pink":
        shape = shape / np.sqrt(np.maximum(f, f_lo))
    x = np.fft.irfft((rng.standard_normal(len(f)) + 1j * rng.standard_normal(len(f))) * shape, total)
    x = np.clip(x / np.sqrt(np.mean(x ** 2)), -NOISE_CREST, NOISE_CREST)
    x = x * np.sqrt(2) * 10 ** (dbv / 20) / NOISE_CREST
    return x, x[lead:lead + n].copy()


def log_sweep(f1: float, f2: float, dbv: float, fs: int, n: int, margin: int = 2048,
              fade_s: float = 0.005) -> Tuple[np.ndarray, np.ndarray]:
    """An exponential sine sweep from f1 to f2 at `dbv` (RMS), placed inside the analysed block with `margin` silent
    frames at each end, so the response (1 ms late) stays inside the block. Returns (the whole buffer, lead-in and
    tail included; the block's own stimulus, n frames, for deconvolution)."""
    lead = lead_frames(fs)
    length = n - 2 * margin
    if length <= 0 or not 0 < f1 < f2 < fs / 2:
        raise ValueError("sweep does not fit: check n, margin, f1 and f2")
    t = np.arange(length) / fs
    T = length / fs
    k = np.log(f2 / f1)
    sweep = np.sqrt(2) * 10 ** (dbv / 20) * np.sin(2 * np.pi * f1 * T / k * (np.exp(t * k / T) - 1))
    m = min(int(fade_s * fs), length // 2)
    if m > 0:                                     # no fade at all is allowed: the sweep then starts abruptly
        ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(m) / m)
        sweep[:m] *= ramp
        sweep[-m:] *= ramp[::-1]
    block = np.zeros(n)
    block[margin:margin + length] = sweep
    full = np.concatenate([np.zeros(lead), block, np.zeros(lead)])
    return full, block
