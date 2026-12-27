"""A player, its upsampling filter, a DAC and an analyzer's input, made for the tests of the impulse and step response
(tests/test_dac_response*.py). It shares no code with the analysis: a file's codes go through a filter given in the
time domain by a formula, whose own envelope is known from that formula, and come out as an analyzer on another clock
would capture them, with noise, a high-pass, distortion, and frames lost where a test asks."""
from __future__ import annotations

import math

import numpy as np

UP = 8                          # the filter and the waveform are made at this many times the file's rate


class Filter:
    """taps(t, rate) at UP x the file's rate, 1 at its peak's flat part; before(db) and after(db): the truth, in
    seconds: the last instant either side at which the filter's own envelope is above that level."""
    name = ""
    reach = (0.0, 0.0)

    def taps(self, rate):
        fs = UP * rate
        a, b = (int(math.ceil(v * fs)) for v in self.reach)
        t = np.arange(-a, b + 1) / fs
        return self.of(t, rate), a


def _kaiser(x, beta):
    x = np.clip(np.abs(x), 0.0, 1.0)
    return np.i0(beta * np.sqrt(1.0 - x * x)) / np.i0(beta) * (np.abs(x) < 1.0)


class Linear(Filter):
    """A linear-phase low-pass: a sinc at `edge` of the rate under a Kaiser window `half` seconds either side. Its
    envelope is that window over pi B t (the analytic signal of a sinc's far part), B twice the edge."""

    def __init__(self, half, edge=0.4535, beta=9.0):
        self.half, self.edge, self.beta, self.reach = half, edge, beta, (half, half)
        self.name = f"linear {half} s"

    def of(self, t, rate):
        b = 2.0 * self.edge * rate
        return np.sinc(b * t) * _kaiser(t / self.half, self.beta)

    def truth(self, db, rate, side):
        t = np.geomspace(1e-4, self.half, 400000)
        e = _kaiser(t / self.half, self.beta) / (np.pi * 2.0 * self.edge * rate * t)
        on = np.flatnonzero(e > 10.0 ** (db / 20.0))
        return float(t[on[-1]]) if on.size else 0.0


class Ringing(Filter):
    """A short pulse with a ring after it (and, `before`, ahead of it): amp exp(-t / tau) cos(2 pi hz t). The ring's own
    envelope is amp exp(-t / tau)."""

    def __init__(self, amp, tau, hz, before=False, width=2.2e-5):
        self.amp, self.tau, self.hz, self.width = amp, tau, hz, width
        self.reach = (14.0 * tau if before else 6 * width, 14.0 * tau)
        self.pre = before
        self.name = f"ring {hz:g} Hz, {tau * 1e3:g} ms"

    def of(self, t, rate):
        pulse = np.exp(-0.5 * (t / self.width) ** 2)
        # (the ring starts smoothly, within a few of the pulse's widths)
        up = 1.0 - np.exp(-0.5 * (t / (4 * self.width)) ** 2)
        side = 1.0 if self.pre else (t > 0)
        return pulse + self.amp * up * side * np.exp(-np.abs(t) / self.tau) * np.cos(2 * np.pi * self.hz * t)

    def truth(self, db, rate, side):
        if side < 0 and not self.pre:
            return 0.0
        return self.tau * math.log(self.amp / 10.0 ** (db / 20.0)) if self.amp > 10.0 ** (db / 20.0) else 0.0


class MinimumPhase(Filter):
    """The minimum-phase twin of a short linear-phase low-pass (by its cepstrum): all its ringing after the peak. Its
    envelope is read from its own taps as the largest swing within one cycle of its ring (that of its band's edge)."""

    def __init__(self, half=0.0012, edge=0.4535, beta=9.0):
        self.base, self.name = Linear(half, edge, beta), "minimum phase"
        self._made = {}

    def taps(self, rate):
        if rate not in self._made:
            h, _ = self.base.taps(rate)
            n = 1 << 18
            mag = np.maximum(np.abs(np.fft.fft(h, n)), 1e-7 * np.max(np.abs(np.fft.fft(h, n))))
            c = np.fft.ifft(np.log(mag)).real
            w = np.zeros(n)
            w[0] = w[n // 2] = 1.0
            w[1:n // 2] = 2.0
            m = np.fft.ifft(np.exp(np.fft.fft(c * w))).real
            self._made[rate] = m[:int(0.02 * UP * rate)]
        return self._made[rate], 0

    def truth(self, db, rate, side):
        h = np.abs(self.taps(rate)[0])
        k = int(np.argmax(h))
        if side < 0:
            return 0.0
        half = max(1, int(round(0.5 / (self.base.edge * rate) * UP * rate)))
        on = np.flatnonzero(h[k:] > h[k] * 10.0 ** (db / 20.0))
        return float(on[-1] + 0.5 * half) / (UP * rate) if on.size else 0.0


def only_order(k, size, amp=0.1):
    """A device that adds the k-th harmonic alone to a sine of amplitude `amp`, `size` times as large as the sine: by the
    polynomial whose value for cos(u) is cos(k u)."""
    c = np.polynomial.chebyshev.cheb2poly([0.0] * k + [1.0])
    return lambda x: x + size * amp * np.polynomial.polynomial.polyval(np.clip(x / amp, -1.5, 1.5), c)


def play(codes, bits, rate, filt, *, latency_s=0.0, a2=0.0, a3=0.0, device=None):
    """The DAC's output, in fractions of full scale, at UP x the rate, for codes [n]: (samples, the index of the first
    frame's instant). a2, a3, device: what the DAC's analogue output does to it."""
    x = np.asarray(codes, dtype=np.float64) / float(1 << (bits - 1))
    h, peak = filt.taps(rate)
    fs = UP * rate
    lead = len(h)
    n = len(x) * UP + 2 * lead
    size = 1 << int(math.ceil(math.log2(n)))
    up = np.zeros(size)
    up[lead:lead + len(x) * UP:UP] = x
    out = np.fft.irfft(np.fft.rfft(up) * np.fft.rfft(h, size), size)[:n]
    # unity gain in the band (a code a frame, zeros between: UP times less until the filter makes it up)
    k = np.arange(len(h))
    out *= UP / abs(np.sum(h * np.exp(-2j * np.pi * 1000.0 * k / fs)))
    if a2 or a3:
        out = out + a2 * out ** 2 + a3 * out ** 3
    if device is not None:
        out = device(out)
    return out, lead + peak + int(round(latency_s * fs))


def capture(wave, first, rate, fs, *, ppm=0.0, drift=0.0, volts=2.83, noise_v=0.0, highpass_hz=0.0, start_s=0.0,
            seconds=None, seed=1, lose=(), mute=(), wander=None, lines=()):
    """The analyzer's record of `wave` (play): its own clock at `fs`, the DAC's clock off by ppm and drifting by drift
    ppm a second. The record starts start_s after the first frame. lose: (at seconds of the signal, frames of the
    file's rate lost there, negative for played twice); mute: (at seconds, seconds) of silence; wander(s): how far the
    DAC's clock has run ahead of all that by second s of the record, in seconds; lines: (Hz, volts, phase) of
    interference on the analyzer's own clock."""
    up = UP * rate
    n = int(round(seconds * fs))
    k = np.arange(n, dtype=np.float64) / fs
    t = start_s + k * (1.0 + ppm * 1e-6) + 0.5 * drift * 1e-6 * k * k          # the DAC's time
    if wander is not None:
        t = t + wander(k)
    for at, frames in lose:
        t = np.where(t >= at, t + frames / float(rate), t)
    y = np.zeros(len(wave))
    y[:] = wave
    if highpass_hz > 0:
        r = np.fft.rfft(y, 1 << int(math.ceil(math.log2(len(y) + up))))
        f = np.arange(len(r)) * up / float(2 * (len(r) - 1))
        y = np.fft.irfft(r * (1j * f / highpass_hz) / (1.0 + 1j * f / highpass_hz))[:len(y)]
    p = first + t * up
    i = np.floor(p).astype(np.int64)
    u = p - i
    out = np.zeros(n)
    m = 6                                                     # twelve-point Lagrange: what plays fills under a sixth
    nodes = np.arange(-m + 1, m + 1)
    for j in nodes:
        w = np.ones(n)
        for q in nodes:
            if q != j:
                w *= (u - q) / (j - q)
        g = i + j
        ok = (g >= 0) & (g < len(y))
        out += np.where(ok, y[np.clip(g, 0, len(y) - 1)], 0.0) * w
    out *= volts
    for at, s in mute:
        out[(t >= at) & (t < at + s)] = 0.0
    for hz, v, phase in lines:
        out = out + v * np.cos(2.0 * np.pi * hz * k + phase)
    if noise_v:
        out = out + np.random.default_rng(seed).normal(0.0, noise_v * math.sqrt(fs / 40000.0), n)
    return out
