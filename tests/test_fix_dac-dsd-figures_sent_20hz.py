"""The stream's own THD+N beside a reading, at the default sweep's 20 Hz point (20.000907 Hz, read exact): the tone's
bin is in the low-pass sum whole, so the ratio is the planted residual over the whole tone [AES17 5.2.5; design
5.5]."""
import math

import numpy as np
import pytest

from dac import filters as Fi
from dac.meas import dsd as D
from dac.model import DsdStream, spec

DSD64 = 2822400
F0 = 10 * 44100 / 22049          # 20.000907 Hz: 10 cycles in 22049 frames at 44.1 kHz
AMP = 0.05
SIGMA = 1e-5


def _stream(seed=5):
    n = int(1.4 * DSD64)
    t = np.arange(n) / DSD64
    x = AMP * np.sin(2 * np.pi * F0 * t) + SIGMA * np.random.default_rng(seed).standard_normal(n)
    sp = spec("sine", DSD64, bits=1, fmt="dsd", freq=20.0, level=-20.0, seed=seed)
    return DsdStream(spec=sp, profile="quiet", rate=DSD64, bits=np.c_[x, x], lead=0, tail=0, period=22049 * 64,
                     lines=(), counts={}, figures={}, digest=f"test-sent-20hz-{seed}")


def test_the_sent_thdn_at_20_hz_holds_the_whole_tone():
    st = _stream()
    sp = D._stream_inband(st, "L", 20000.0)
    assert sp.window_name == "rect"
    notch = Fi.Notch(F0, 3.0)
    f = np.linspace(20.0 - sp.bin_hz / 2, 20000.0 + sp.bin_hz / 2, 400001)
    trap = np.trapezoid if hasattr(np, "trapezoid") else np.trapz
    dens = SIGMA ** 2 / (DSD64 / 2)
    res = dens * float(trap(Fi.notch_response(notch, f), f))
    tot = AMP ** 2 / 2 + dens * (f[-1] - f[0])
    got = D._stream_thdn_db(st, "L", F0, 20000.0, notch)
    assert got == pytest.approx(10 * math.log10(res / tot), abs=0.3)
