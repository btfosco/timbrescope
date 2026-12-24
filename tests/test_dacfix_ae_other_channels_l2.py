"""L2 [AES17 6.2.6] is each channel's output at L1, the lower of the two channels' L1. The channel that sets L1 sets
the other's drive too, so what its L1 departs by, the other channel's L2 departs by.

Planted here: the left channel falls 1 dB short at full scale against the gain of an undithered -20 dBFS tone
[AES17 5.1.3], played on the left alone; the right follows to full scale and has no gain of its own."""
import math

import numpy as np

import tests.test_dac_aes17 as TA
from dac import meas
from dac import signals
from dac.clock import coherent as C
from dac.model import Capture, ClockFit, GridRecord, Part, spec

FS, RATE = 192000, 48000
UNDITHERED = "AES17 5.1.3: the stimulus is not dithered"


def _planted(name, sig, left_v, right_v):
    period = sig.period * FS // RATE
    t = np.arange(period) / FS
    f = sig.lines[0].freq
    rng = np.random.default_rng(1)
    x, y = (v * math.sqrt(2.0) * np.cos(2 * math.pi * f * t) + 1e-7 * rng.standard_normal(period)
            for v in (left_v, right_v))
    g = GridRecord(fs=FS, left=x, right=y, period=period, periods=1, fit=ClockFit.of(FS, RATE, source="unity"),
                   start_t=0.0)
    cap = Capture(fs=FS, left=x, right=y, input_range=6, overloaded=False, spec=sig.spec, digest=sig.digest)
    return Part(name, sig.spec, sig, cap, grid=g, split=C.split(g, sig))


def _parts():
    out = {}
    for lvl, short in ((-10.0, 0.0), (-3.0, 0.0), (0.0, 1.0)):
        v = 10.0 ** (lvl / 20.0)
        out[f"ladder:{lvl:g}"] = _planted(f"ladder:{lvl:g}", TA._sine(level=lvl), v * 10.0 ** (-short / 20.0), v)
    t20 = signals.make(spec("sine", RATE, bits=24, level=-20.0, freq=997.0, dither="off", channels="L"))
    out["t20"] = _planted("t20", t20, 0.1, 0.0)
    return out


def test_l2_carries_what_the_l1_it_is_read_at_departs_by():
    res = meas.run("aes17.max_levels", TA._inp(_parts()))
    TA._readable(res)
    l1 = {ch: res.reading("l1Dbfs", ch) for ch in "LR"}
    assert l1["L"].value < -1.0 and l1["R"].value == 0.0                # the left sets L1
    assert UNDITHERED in l1["L"].departures and UNDITHERED not in l1["R"].departures
    for key in ("l2V", "l2Dbv", "l2Dbu"):
        r = res.reading(key, "R")
        assert UNDITHERED in r.departures, (key, r.departures)
        assert r.named == "by the method of AES17 6.2.6", (key, r.named)
