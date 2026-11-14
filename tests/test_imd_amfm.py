"""SMPTE's sidebands split into AM and FM by their phases (Cabot): a pure AM signal reads its depth as AM and nothing as
FM, a pure phase modulation the reverse, and a mix each part apart, whatever the tones' and the modulation's phases."""
import math

import numpy as np
import pytest

from app import engine  # noqa: F401  (imports imd in order)
from app import imd
from qa403 import signals

FS, N = 48000, 65536


def _tones():
    return signals.bin_centred(60.0, FS, N), signals.bin_centred(7000.0, FS, N)


def _signal(am=0.0, pm=0.0, am3=0.0, phase=0.3, mphase=1.1, low=0.4):
    f1, f2 = _tones()
    t = np.arange(N) / FS
    w1 = 2 * np.pi * f1 * t + mphase
    env = 1 + am * np.cos(w1) + am3 * np.cos(2 * w1 + 0.5)
    x = 0.1 * env * np.cos(2 * np.pi * f2 * t + phase + pm * np.cos(w1 + 0.7))
    return x + low * np.sin(2 * np.pi * f1 * t), f1, f2


def _db(v):
    return 20 * math.log10(v)


def test_pure_am_reads_as_am():
    x, f1, f2 = _signal(am=0.01)
    r = imd.analyse_block(x, FS, "SMPTE", f1, f2)
    s = r["amfm"]
    assert s["am"] == pytest.approx(_db(0.01), abs=0.01)
    assert s["fm"] < -150
    assert r["imd"] == pytest.approx(s["am"], abs=0.02)        # on the scale of the voltage-summed figure


def test_pure_pm_reads_as_fm():
    x, f1, f2 = _signal(pm=0.003)
    r = imd.analyse_block(x, FS, "SMPTE", f1, f2)
    s = r["amfm"]
    assert s["fm"] == pytest.approx(_db(0.003), abs=0.02)
    assert s["am"] < s["fm"] - 60                              # PM's own second sidebands (2 J2 = beta^2 / 4) pair as AM do, but tiny
    assert r["imd"] == pytest.approx(s["fm"], abs=0.05)


@pytest.mark.parametrize("phase,mphase", [(0.0, 0.0), (1.0, 2.0), (-2.5, 0.4)])
def test_mix_splits_whatever_the_phases(phase, mphase):
    x, f1, f2 = _signal(am=0.005, pm=0.002, phase=phase, mphase=mphase)
    s = imd.analyse_block(x, FS, "SMPTE", f1, f2)["amfm"]
    assert s["am"] == pytest.approx(_db(0.005), abs=0.02)
    assert s["fm"] == pytest.approx(_db(0.002), abs=0.05)


def test_orders_and_power_sum():
    x, f1, f2 = _signal(am=0.004, am3=0.001)
    s = imd.analyse_block(x, FS, "SMPTE", f1, f2)["amfm"]
    assert s["orders"]["2"]["am"] == pytest.approx(_db(0.004), abs=0.02)
    assert s["orders"]["3"]["am"] == pytest.approx(_db(0.001), abs=0.02)
    assert s["am"] == pytest.approx(10 * math.log10(0.004 ** 2 + 0.001 ** 2), abs=0.02)


def test_none_clear_and_other_kinds():
    f1, f2 = _tones()
    t = np.arange(N) / FS
    rng = np.random.default_rng(1)
    x = 0.4 * np.sin(2 * np.pi * f1 * t) + 0.1 * np.sin(2 * np.pi * f2 * t) + 1e-6 * rng.standard_normal(N)
    s = imd.analyse_block(x, FS, "SMPTE", f1, f2)["amfm"]
    assert s["am"] is None and s["fm"] is None and s["orders"] == {}
    a, b = signals.bin_centred(19000.0, FS, N), signals.bin_centred(20000.0, FS, N)
    y = 0.1 * np.sin(2 * np.pi * a * t) + 0.1 * np.sin(2 * np.pi * b * t)
    assert imd.analyse_block(y, FS, "CCIF", a, b)["amfm"] is None
