"""[AES17 5.2.5]: the standard low-pass is flat within ±0.1 dB from 20 Hz to the band-edge, the band-edge included.
Every reading read through it from 20 Hz to the band-edge reads a line at the band-edge whole, not at about half its
power as a plain band sum shares its end bins: the checks (K1, K5's band sums), the DSD module's THD+N, dynamic range
and PCM-after-DSD figures, the spectra module's full-level THD+N, dynamic range variants and THD+N in parts, the low
level module's floor and short THD+N, and the idle channel noise gain non-linearity stops at. Simulated DAC only."""
import math

import numpy as np
import pytest

from dac import filters as F
from dac import signals
from dac.clock import coherent as C
from dac.meas import aes17more as AM
from dac.meas import checks as K
from dac.meas import dsd as D
from dac.meas import lowlevel as LL
from dac.meas import spectra as SX
from dac.model import spec
from dac.sim.dac import SimulatedDac

from tests.test_dac_aes17 import _inp, _native_dir, _part  # noqa: F401  (the fixture builds in a temp folder)

FS = 192000
FULL_V = 2.0                      # the simulated DAC's full-scale sine, volts RMS
EDGE = F.LOWPASS_EDGE_HZ          # 20 kHz, the default band-edge
TOL = F.LOWPASS_FLAT_DB           # the clause's 0.1 dB


def _db(x):
    return 10.0 * math.log10(x)


def _dac(idle_dbfs):
    return SimulatedDac(filter="sharp", noise_v=1e-7, full_scale_v=FULL_V,
                        idle_tone={"base_hz": EDGE, "dbfs": idle_dbfs})


def _p(dbfs):
    """The power in V^2 of a sine at dbfs re full scale."""
    return (FULL_V * 10.0 ** (dbfs / 20.0)) ** 2


def _zero(name="zero", idle_dbfs=-80.0):
    return _part(name, signals.make(spec("zero", 48000, bits=24, zero="dither")), _dac(idle_dbfs), fs=FS,
                 noise_dbv=-150.0)


def _tone(name, level, idle_dbfs):
    return _part(name, signals.make(spec("sine", 48000, bits=24, level=level, freq=997.0)), _dac(idle_dbfs), fs=FS,
                 noise_dbv=-150.0)


def _ccir(f):
    return float(F.weighting("CCIR-RMS", np.array([f]))[0])


# ---- checks ---------------------------------------------------------------------------------------------------------

def test_k1_idle_noise_reads_a_line_at_the_band_edge_whole():
    part = _zero()
    inp = _inp({"zero": part})
    want = _db(_p(-80.0) * _ccir(EDGE))
    for ch in ("L", "R"):
        r = K._k1_idle(inp, None, part, ch)
        assert r.value == pytest.approx(want, abs=TOL), ch


def test_k1_thdn_bands_read_a_line_at_the_band_edge_whole():
    part = _tone("t1", -1.0, -60.0)
    inp = _inp({"t1": part})
    for ch in ("L", "R"):
        t = K._thdn_bands(inp, part, ch)
        # the residual is the line at the band-edge (the notch passes 20 kHz within 0.01 dB at Q 3)
        assert _db(t["res"]) == pytest.approx(_db(_p(-60.0)), abs=TOL), ch


def test_k5_band_sums_read_as_the_readings_do():
    part = _zero()
    inp = _inp({"zero": part})
    f = K._k5_figures(inp, "zero", part, "L")
    assert f[0]["bands"] == pytest.approx(_db(_p(-80.0) * _ccir(EDGE)), abs=TOL)


# ---- dsd ------------------------------------------------------------------------------------------------------------

def test_pcm_after_dsd_reads_a_line_at_the_band_edge_whole():
    part = _tone("pcm:t0", 0.0, -60.0)
    res = D.s11_lock(_inp({"pcm:t0": part}))
    want = _db(_p(-60.0) / (_p(0.0) + _p(-60.0)))
    for ch in ("L", "R"):
        assert res.reading("pcmAfterDsd", ch).value == pytest.approx(want, abs=TOL), ch


def _spy(monkeypatch):
    calls = []
    real = C.band_sum

    def spy(split, channel, lo, hi, **kw):
        calls.append((lo, hi, kw.get("lowpass", False), kw.get("notch") is not None, kw.get("weight", "none")))
        return real(split, channel, lo, hi, **kw)
    monkeypatch.setattr(C, "band_sum", spy)
    return calls


def test_dsd_thdn_sums_are_the_low_pass(monkeypatch):
    # the DSD THD+N's two sums, 20 Hz to the band-edge, are the standard low-pass; the stream's own figure needs a
    # DSD part, so a PCM part stops there, after both sums
    part = _tone("dsd:t0", 0.0, -60.0)
    calls = _spy(monkeypatch)
    with pytest.raises(D._Dash):
        D._thdn(_inp({"dsd:t0": part}), part, "L")
    band = [c for c in calls if c[0] == D.LOW_HZ and c[1] == EDGE]
    assert len(band) == 2 and all(c[2] for c in band), calls


def test_dsd_dynamic_range_sum_is_the_low_pass(monkeypatch):
    part = _tone("dsd:t60", -60.0, -100.0)
    calls = _spy(monkeypatch)
    try:
        D.s4_dynamic_range(_inp({"dsd:t60": part}))
    except Exception:       # a PCM part where a DSD one belongs: only the band sum's terms are looked at here
        pass
    band = [c for c in calls if c[0] == D.LOW_HZ and c[1] == EDGE and c[4] == D.WEIGHTING]
    assert band and all(c[2] for c in band), calls


# ---- spectra --------------------------------------------------------------------------------------------------------

def test_thdn_at_full_level_reads_a_line_at_the_band_edge_whole():
    part = _tone("t0", 0.0, -60.0)
    res = SX.x3_variants(_inp({"t0": part}))
    want = _db(_p(-60.0) / (_p(0.0) + _p(-60.0)))
    for ch in ("L", "R"):
        assert res.reading("thdnFull", ch).value == pytest.approx(want, abs=TOL), ch


def test_dynamic_range_unweighted_reads_a_line_at_the_band_edge_whole():
    part = _tone("t60", -60.0, -100.0)
    res = SX.x3_variants(_inp({"t60": part}, l2=FULL_V))
    want = 20.0 * math.log10(FULL_V) - _db(_p(-100.0))        # L2 over the line at the band-edge, the tone taken out
    for ch in ("L", "R"):
        assert res.reading("drUnweighted", ch).value == pytest.approx(want, abs=TOL), ch


def test_thdn_in_parts_reads_a_line_at_the_band_edge_whole():
    part = _tone("lvl:-10", -10.0, -60.0)
    res = SX.x4_parts(_inp({"lvl:-10": part}))
    want = _db(_p(-60.0) / (_p(-10.0) + _p(-60.0)))
    for ch in ("L", "R"):
        r = next(x for x in res.readings if x.key.startswith("thdnInParts") and x.channel == ch)
        assert r.value == pytest.approx(want, abs=TOL), ch


# ---- lowlevel -------------------------------------------------------------------------------------------------------

def test_the_floor_reads_a_line_at_the_band_edge_whole():
    part = _tone(LL.FLOOR_PART, -80.0, -90.0)
    res = LL.x8_idle_tones(_inp({LL.FLOOR_PART: part}))
    for ch in ("L", "R"):
        assert res.reading("idleFloor", ch).value == pytest.approx(_db(_p(-90.0)), abs=TOL), ch


def test_the_short_thdn_reads_a_line_at_the_band_edge_whole():
    part = _tone("rep:1", -1.0, -60.0)
    _, t = LL._level_thdn(_inp({"rep:1": part}), part, "L")
    assert t == pytest.approx(_db(_p(-60.0) / _p(-1.0)), abs=TOL)


# ---- aes17more ------------------------------------------------------------------------------------------------------

def test_the_idle_noise_gain_non_linearity_stops_at_reads_a_line_at_the_band_edge_whole():
    part = _zero()
    want = _db(_p(-80.0) * _ccir(EDGE))
    for ch in ("L", "R"):
        v, _ = AM._idle_dbv(_inp({"zero": part}), ch, EDGE, None)
        assert v == pytest.approx(want, abs=TOL), ch
