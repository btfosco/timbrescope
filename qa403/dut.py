"""Simulated devices for the simulated QA403 (qa403.fake): what sits between its outputs and its inputs.

OutputStage is an amplifier's output as a Thevenin source: a series resistance and inductance (an output transformer's
winding resistance and leakage inductance, or a valve's plate resistance seen through it) into a load, with the
analyzer's own input across the load. It is a causal first-order filter (the bilinear transform of
load' / (load' + R + sL), load' = load || input), the same whether a buffer comes whole or in stream chunks, so what the
analyzer sees is exactly z_seen(f): R + j X with X = 2 fs L tan(pi f / fs), the inductor's reactance warped toward
the Nyquist limit (2 % high at 3 kHz, 15 % at 10 kHz at 48 kHz). Change `load_ohm` between acquisitions to swap the
load, as a person at the bench would."""
from __future__ import annotations

from typing import Dict, Optional, Tuple

import numpy as np

BLOCK = 128                      # the recursion runs a block at a time: a matrix product, then one carry per block


def _recursion(u: np.ndarray, c: float, y0: float) -> np.ndarray:
    """y[n] = u[n] + c y[n-1], y[-1] = y0, for |c| < 1, vectorised by blocks."""
    n = len(u)
    nb = -(-n // BLOCK)
    U = np.zeros(nb * BLOCK)
    U[:n] = u
    U = U.reshape(nb, BLOCK)
    i = np.arange(BLOCK)
    T = np.where(i[:, None] >= i[None, :], c ** np.clip(i[:, None] - i[None, :], 0, None), 0.0)
    with np.errstate(all="ignore"):       # older numpy on macOS's Accelerate warns spuriously in matmul
        Y = U @ T.T
    if not np.all(np.isfinite(Y)):
        raise FloatingPointError("the simulated output stage's filter went non-finite")
    p = c ** (i + 1)
    carry = y0
    for b in range(nb):
        Y[b] += p * carry
        carry = Y[b, -1]
    return Y.reshape(-1)[:n]


class OutputStage:
    def __init__(self, r_ohm: float, l_h: float = 0.0, load_ohm: Optional[float] = 8.0, input_ohm: float = 200e3):
        self.r_ohm, self.l_h = float(r_ohm), float(l_h)
        self.load_ohm = load_ohm             # None or 0: no load, the analyzer's input only
        self.input_ohm = float(input_ohm)

    def load_effective(self) -> float:
        if not self.load_ohm:
            return self.input_ohm
        return self.load_ohm * self.input_ohm / (self.load_ohm + self.input_ohm)

    def z_seen(self, f, fs: int) -> np.ndarray:
        """The output impedance the analyzer sees at f Hz, sampling at fs (complex ohms)."""
        return self.r_ohm + 2j * fs * self.l_h * np.tan(np.pi * np.asarray(f, dtype=float) / fs)

    def response(self, f, fs: int) -> np.ndarray:
        """Source to the inputs, as the analyzer sees it: load' / (load' + Z)."""
        rl = self.load_effective()
        return rl / (rl + self.z_seen(f, fs))

    def _coefficients(self, fs: int) -> Tuple[float, float, float]:
        rl, r, k = self.load_effective(), self.r_ohm, 2.0 * fs * self.l_h
        a0 = rl + r + k
        return rl / a0, rl / a0, (rl + r - k) / a0           # b0, b1, a1

    def apply(self, v: np.ndarray, fs: int, carry: Optional[Dict[str, tuple]] = None, key: str = "") -> np.ndarray:
        """v (the source, volts) through the stage. `carry` holds each input's last sample in and out between the
        chunks of one stream (None or {}: v starts from silence)."""
        b0, b1, a1 = self._coefficients(fs)
        x_prev, y_prev = (carry.get(key) if carry is not None else None) or (0.0, 0.0)
        v = np.asarray(v, dtype=float)
        u = b0 * v
        u[0] += b1 * x_prev
        u[1:] += b1 * v[:-1]
        y = _recursion(u, -a1, y_prev)
        if carry is not None and len(v):
            carry[key] = (float(v[-1]), float(y[-1]))
        return y


class Jig:
    """An impedance jig: OUT L drives a series resistor rs; the part under test, R + L + C in series (c None: no
    capacitor), goes from the resistor's far end (the node) to ground, with the analyzer's input (input_ohm) across it.
    IN L reads the generator side, IN R the node: node = source x Z' / (rs + Z'), Z' = Z || input. Applied exactly in
    frequency to a whole buffer (single acquisitions; a stream's chunks would each start from silence)."""

    def __init__(self, rs: float, r: float = 0.0, l_h: float = 0.0, c_f: Optional[float] = None, input_ohm: float = 100e3):
        self.rs, self.r, self.l_h, self.c_f, self.input_ohm = float(rs), float(r), float(l_h), c_f, float(input_ohm)

    def z(self, f) -> np.ndarray:
        """The part's own impedance at f Hz."""
        w = 2 * np.pi * np.asarray(f, dtype=float)
        z = self.r + 1j * w * self.l_h
        if self.c_f:
            with np.errstate(divide="ignore"):
                z = z + np.where(w > 0, 1 / (1j * np.where(w > 0, w, 1) * self.c_f), 1e12)
        return z

    def response(self, f) -> np.ndarray:
        z = self.z(f)
        zp = z * self.input_ohm / (z + self.input_ohm)
        return zp / (self.rs + zp)

    def apply(self, v: np.ndarray, fs: int, carry=None, key: str = "") -> np.ndarray:
        v = np.asarray(v, dtype=float)
        n = len(v)
        size = 1 << int(np.ceil(np.log2(2 * n)))
        f = np.fft.rfftfreq(size, 1.0 / fs)
        return np.fft.irfft(np.fft.rfft(v, size) * self.response(f), size)[:n]
