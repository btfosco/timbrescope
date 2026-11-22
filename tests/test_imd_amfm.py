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
    assert s["fm"] is None and s["fmBound"] is not None         # no FM: under the noise, given as its bound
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


def _single_sideband(m=0.01):
    """AM of depth m and PM of m rad a quarter turn apart: the upper first sideband m, the lower cancelled."""
    f1, f2 = _tones()
    t = np.arange(N) / FS
    w1 = 2 * np.pi * f1 * t
    hi = 0.2 * (1 + m * np.cos(w1)) * np.cos(2 * np.pi * f2 * t + m * np.sin(w1))
    return 0.8 * np.sin(w1) + hi + 1e-6 * np.random.default_rng(1).standard_normal(N), f1, f2


def test_a_single_sideband_splits_as_equal_am_and_fm_and_am_only_reads_it():
    x, f1, f2 = _single_sideband()
    r = imd.analyse_block(x, FS, "SMPTE", f1, f2, "Sidebands", 5, "one", None, "volts")
    assert r["amfm"]["orders"]["2"]["am"] == pytest.approx(-40.0, abs=0.05)       # the order with one sideband heard is split
    assert r["amfm"]["orders"]["2"]["fm"] == pytest.approx(-40.0, abs=0.05)
    a = imd.analyse_block(x, FS, "SMPTE", f1, f2, "Sidebands", 5, "one", None, "am")
    assert a["d2"] == pytest.approx(-40.0, abs=0.05) and a["imd"] == pytest.approx(-40.0, abs=0.05)   # not 'below the noise'


def test_am_only_s_bound_is_the_voltage_sum_and_an_am_part_under_it_counts_for_nothing():
    f1, f2 = _tones()
    t = np.arange(N) / FS
    clean = 0.4 * np.sin(2 * np.pi * f1 * t) + 0.1 * np.sin(2 * np.pi * f2 * t) + 1e-6 * np.random.default_rng(1).standard_normal(N)
    v = imd.analyse_block(clean, FS, "SMPTE", f1, f2, "Sidebands", 5, "one", None, "volts")
    a = imd.analyse_block(clean, FS, "SMPTE", f1, f2, "Sidebands", 5, "one", None, "am")
    assert a["imd"] is None and a["bound"] == v["bound"] and a["orderBounds"] == v["orderBounds"]
    x, f1, f2 = _signal(pm=0.003)                                   # both sidebands heard, their AM part far under the floor
    a = imd.analyse_block(x, FS, "SMPTE", f1, f2, "Sidebands", 5, "one", None, "am")
    assert a["d2"] is None and a["orderBounds"]["2"] is not None


def test_am_only_on_difference_tones_says_it_added_as_powers():
    t = np.arange(N) / FS
    a, b = signals.bin_centred(19000.0, FS, N), signals.bin_centred(20000.0, FS, N)
    y = 0.1 * np.sin(2 * np.pi * a * t) + 0.1 * np.sin(2 * np.pi * b * t) + 1e-6 * np.random.default_rng(2).standard_normal(N)
    r = imd.analyse_block(y, FS, "CCIF", a, b, None, 3, "rms", None, "am")
    assert r["summing"] == "power"


def _run_smpte(seed):
    from app import engine as E
    from app import settings as ST
    from qa403 import QA403
    from qa403.fake import FakeAnalyzer
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, seed=seed, distortion=(4.5e-4, 6e-5))
    qa = QA403(fake, sample_rate=48000, relock_s=0, settle_s=0.0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"imd": {"fft": 65536, "std": "SMPTE", "level": 0.0}})
    return imd.analyse(imd.acquire(E.Ctx(qa, s)), s)


def test_a_memoryless_law_has_no_fm_part_only_its_bound():
    # a law with no memory can only make AM: its 'FM part' was the noise in the pair's two bins, printed in every run
    fm, am, bound = [], [], []
    for seed in range(1, 101):
        r = _run_smpte(seed)
        for c in "LR":
            x = r["channels"][c]["amfm"]
            fm.append(x["fm"]); am.append(x["am"]); bound.append(x["fmBound"])
            assert x["orders"]["2"]["am"] is not None
    assert sum(v is None for v in fm) >= 199 and all(b is not None for v, b in zip(fm, bound) if v is None)
    assert max(am) - min(am) < 0.05 and np.median(am) == pytest.approx(-59.79, abs=0.05)


def test_pure_phase_modulation_has_no_am_part():
    f1, f2 = _tones()
    t = np.arange(N) / FS
    a1, a2 = imd.amplitudes(0.0, 4.0)
    none = 0
    for seed in range(100):
        x = (a1 * np.sin(2 * np.pi * f1 * t) + a2 * np.cos(2 * np.pi * f2 * t + 1e-3 * np.cos(2 * np.pi * f1 * t))
             + 2e-6 * np.random.default_rng(seed).standard_normal(N))
        s = imd.analyse_block(x, FS, "SMPTE", f1, f2, "Sidebands", 13, "one", None, "volts")["amfm"]
        assert s["fm"] == pytest.approx(-60.0, abs=0.1)
        if s["am"] is None:
            none += 1
            assert s["amBound"] is not None and s["orders"]["2"]["am"] is None and s["orders"]["2"]["amBound"] is not None
    assert none >= 99
