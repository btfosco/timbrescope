"""Simulated devices for the simulated QA403 (qa403.fake): what sits between its outputs and its inputs.

OutputStage is an amplifier's output as a Thevenin source: a series resistance and inductance (an output transformer's
winding resistance and leakage inductance, or a valve's plate resistance seen through it) into a load, with the
analyzer's own input across the load. It is a causal first-order filter (the bilinear transform of
load' / (load' + R + sL), load' = load || input), the same whether a buffer comes whole or in stream chunks, so what the
analyzer sees is exactly z_seen(f): R + j X with X = 2 fs L tan(pi f / fs), the inductor's reactance warped toward
the Nyquist limit (1.3 % high at 3 kHz, 17 % at 10 kHz at 48 kHz). Change `load_ohm` between acquisitions to swap the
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


class FeedbackLoop:
    """A feedback loop to measure, in the simulator's jig slot: loop gain T = t0, times a high-pass corner for each of
    `lo` (coupling capacitors, the output transformer's primary) and a pole for each of `hi` (leakage inductance, valve
    capacitances), roughly a valve amplifier's. mode "injection": the generator's signal in series with the loop, IN R
    at the loop's input side, x / (1 + T), IN L at its return, -T x / (1 + T), so L over R reads -T. mode "broken":
    the loop opened, IN L the generator, IN R T x."""

    def __init__(self, t0: float = 10.0, lo=(40.0, 100.0), hi=(1000.0, 3000.0, 8000.0), mode: str = "injection"):
        self.t0, self.lo, self.hi, self.mode = float(t0), tuple(lo), tuple(hi), mode

    def t(self, f) -> np.ndarray:
        s = 2j * np.pi * np.asarray(f, dtype=float)
        t = np.full(s.shape, self.t0, dtype=complex)
        for p in self.lo:
            t = t * s / (s + 2 * np.pi * p)
        for p in self.hi:
            t = t / (1 + s / (2 * np.pi * p))
        return t

    @staticmethod
    def _filter(v: np.ndarray, fs: int, fn) -> np.ndarray:
        v = np.asarray(v, dtype=float)
        n = len(v)
        size = 1 << int(np.ceil(np.log2(2 * n)))
        f = np.fft.rfftfreq(size, 1.0 / fs)
        return np.fft.irfft(np.fft.rfft(v, size) * fn(f), size)[:n]

    def apply(self, v: np.ndarray, fs: int, carry=None, key: str = "") -> np.ndarray:
        """IN R."""
        return self._filter(v, fs, (lambda f: 1 / (1 + self.t(f))) if self.mode == "injection" else self.t)

    def apply_l(self, v: np.ndarray, fs: int) -> np.ndarray:
        """IN L."""
        if self.mode != "injection":
            return np.asarray(v, dtype=float).copy()
        return self._filter(v, fs, lambda f: -self.t(f) / (1 + self.t(f)))


class InputStage:
    """A device's input as a resistance with a capacitance across it, fed from the analyzer's output impedance and
    whatever resistor is put in series (`series_ohm`, each leg times the number of legs: the test sets it between the
    passes). What reaches the device is the generator's signal through that divider: a first-order low-pass, bilinear
    with its corner pre-warped, carried across stream chunks like the others."""

    def __init__(self, r_ohm: float, c_f: float = 0.0, source_ohm: float = 200.0):
        self.r_ohm, self.c_f, self.source_ohm, self.series_ohm = float(r_ohm), float(c_f), float(source_ohm), 0.0

    def z(self, f) -> np.ndarray:
        f = np.asarray(f, dtype=float)
        return 1 / (1 / self.r_ohm + 2j * np.pi * f * self.c_f)

    def apply(self, v: np.ndarray, fs: int, carry: Optional[Dict[str, tuple]] = None, key: str = "") -> np.ndarray:
        rt = self.source_ohm + self.series_ohm
        gain = self.r_ohm / (self.r_ohm + rt)
        v = np.asarray(v, dtype=float)
        if self.c_f <= 0:
            return gain * v
        f_c = 1 / (2 * np.pi * self.c_f * (rt * self.r_ohm / (rt + self.r_ohm)))
        # (a corner the rate can't carry is not pre-warped: the low frequencies then still fall as the analogue ones do)
        w = 2.0 * fs * np.tan(np.pi * f_c / fs) if f_c < 0.4 * fs else 2 * np.pi * f_c
        k = 2.0 * fs
        b0, a1 = gain * w / (k + w), (w - k) / (k + w)
        x_prev, y_prev = (carry.get(key) if carry is not None else None) or (0.0, 0.0)
        u = b0 * v
        u[0] += b0 * x_prev
        u[1:] += b0 * v[:-1]
        y = _recursion(u, -a1, y_prev)
        if carry is not None and len(v):
            carry[key] = (float(v[-1]), float(y[-1]))
        return y


class HighPass:
    """A first-order high-pass (a coupling capacitor, an output transformer's primary inductance) at f_hz, bilinear with
    the corner pre-warped, carried across stream chunks like OutputStage."""

    def __init__(self, f_hz: float):
        self.f_hz = float(f_hz)

    def apply(self, v: np.ndarray, fs: int, carry: Optional[Dict[str, tuple]] = None, key: str = "") -> np.ndarray:
        w = 2.0 * fs * np.tan(np.pi * self.f_hz / fs)
        k = 2.0 * fs
        b0 = k / (k + w)
        a1 = (w - k) / (k + w)
        x_prev, y_prev = (carry.get(key) if carry is not None else None) or (0.0, 0.0)
        v = np.asarray(v, dtype=float)
        u = b0 * v
        u[0] -= b0 * x_prev
        u[1:] -= b0 * v[:-1]
        y = _recursion(u, -a1, y_prev)
        if carry is not None and len(v):
            carry[key] = (float(v[-1]), float(y[-1]))
        return y


# Demo mode's devices, typical of their kind (figures from published measurements of such designs, not of any one
# unit). Distortion is y = x + a2 x^2 + a3 x^3 at the output: H2 = a2 A / 2 and H3 = a3 A^2 / 4 of a peak A.
DEMO_DEVICES = {
    "Loopback": {"about": "Cables only: the analyzer's own readings.",
                 "session": {"dut": "none"}},
    "Line stage": {"about": "A valve line stage at unity gain: a little second harmonic, a low hum, plenty of headroom.",
                   "session": {"dut": "device", "device": "Simulated line stage", "model": "unity gain", "tubes": "6SN7", "load": 0.0},
                   "fake": {"dut_gain_db": 0.0, "distortion": (4.5e-4, 6e-5), "dut_clip_v": 25.0, "dut_knee": 0.8, "dut_hp_hz": 3.0,
                            "dut_noise": 6e-6, "hum": [(60.0, 1e-6), (120.0, 1.8e-6)]},
                   "stage": (300.0, 0.0, None)},
    "Push-pull amp": {"about": "An EL84 push-pull amplifier into 8 ohms: 20 dB of gain, third harmonic first, about 8 W "
                               "before it clips, rectifier ripple at twice the mains.",
                      "session": {"dut": "device", "device": "Simulated EL84 push-pull amp", "model": "8 ohm tap",
                                  "tubes": "2 x EL84, ECC83", "load": 8.0},
                      "fake": {"dut_gain_db": 20.0, "distortion": (1e-4, 2.8e-4), "dut_clip_v": 13.5, "dut_knee": 0.75, "dut_hp_hz": 8.0,
                               "dut_noise": 5.6e-5, "hum": [(120.0, 1e-4), (60.0, 1.8e-5), (180.0, 1e-5)]},
                      "stage": (1.1, 10e-6, 8.0)},
    "Single-ended amp": {"about": "A 300B single-ended amplifier into 8 ohms: second harmonic first, softer clipping from "
                                  "about 3 W, a higher output impedance, more hum.",
                         "session": {"dut": "device", "device": "Simulated 300B single-ended amp", "model": "8 ohm tap",
                                     "tubes": "300B, 6SN7, 5U4", "load": 8.0},
                         "fake": {"dut_gain_db": 18.0, "distortion": (5e-3, 1.5e-4), "dut_clip_v": 11.0, "dut_knee": 0.65, "dut_hp_hz": 15.0,
                                  "dut_noise": 8e-5, "hum": [(120.0, 1.8e-4), (60.0, 4e-5)]},
                         "stage": (3.0, 15e-6, 8.0)},
    "Feedback loop": {"about": "An amplifier's feedback loop, measured by injection: L over R is its loop gain, for the "
                               "stability margins (Frequency response, Loop gain on).",
                      "session": {"dut": "device", "device": "Simulated feedback loop", "model": "injection", "tubes": "", "load": 0.0},
                      "path": {"mode": "Unbalanced"},
                      "fake": {"loop": True}},
    "Loudspeaker driver": {"about": "A 6.5-inch woofer in free air on the impedance jig, through 100 ohms: a resonance at "
                                    "42 Hz, Qts about 0.38, for the Impedance page's driver readout. An added mass typed "
                                    "there goes on its cone.",
                           "session": {"dut": "jig", "device": "Simulated loudspeaker driver", "model": "6.5-inch woofer",
                                       "tubes": "", "load": 0.0, "rs": 100.0},
                           "path": {"mode": "Unbalanced"},
                           "fake": {"driver": True}},
}


def demo_fake_kwargs(name: str) -> Tuple[dict, Optional["OutputStage"]]:
    """The simulated analyzer's arguments for a demo device, and its output stage (to swap loads on), if it has one."""
    d = DEMO_DEVICES.get(name) or DEMO_DEVICES["Loopback"]
    kw = dict(d.get("fake") or {})
    stage = None
    if kw.pop("loop", False):
        return {"jig": FeedbackLoop()}, None
    if kw.pop("driver", False):
        from .fake import LoudspeakerDriver
        return {"jig": LoudspeakerDriver(rs=float(d["session"]["rs"]))}, None
    if d.get("stage"):
        r, l_h, load = d["stage"]
        stage = OutputStage(r_ohm=r, l_h=l_h, load_ohm=load)
        kw["dut_out"] = stage
    if kw.get("dut_hp_hz"):
        kw["dut_hp"] = HighPass(kw.pop("dut_hp_hz"))
    kw["wiring"] = {"IN L": "OUT L±", "IN R": "OUT R±"}
    return kw, stage

