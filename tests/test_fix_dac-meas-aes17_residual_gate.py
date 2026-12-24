"""The clock's gate [design 8.4] holds a residual read under a tone against that tone, whatever unit it is printed in.

A wander of about 8 ns (leakage near -86 dBc at 997 Hz, the leakage branch, far under the 100 ns of a steered clock)
dashes a THD+N ratio of -80 dB. The residual's own level in dBV beside it (thdnLevelDbv, K1's k1Noise) holds the same
leakage and is held against the same ratio; the DAC's own noise read with the -60 dBFS tone, in dBFS, is held against
that tone. The noise at digital zero carries no tone and stands; a ratio well clear of the leakage, and its residual,
stand together (a ratio 26 dB over the leakage)."""
import math
import types

from app import dacanalyse as DA
from dac import model as M

SIGMA_S = 8.3e-9
LEVELS = {"t60": {"level": -60.0, "unit": "dBFS", "levelRe": -60.0, "reference": "L1"},
          "zero": {"level": None, "unit": "dBFS", "levelRe": None, "reference": None},
          "floor": {"level": -80.0, "unit": "dBFS", "levelRe": -80.0, "reference": "L1"},
          "trunc": {"level": -60.0, "unit": "dBFS", "levelRe": -60.0, "reference": "L1"}}


def _rep():
    return types.SimpleNamespace(sigma_s=SIGMA_S, predicted_s=4.6e-12, blocks=6)


def _gate(proc, readings, tones=None):
    out, _, _ = DA._gate_result(proc, readings, _rep(), 997.0, 100e-9, 10.0, LEVELS, tones=tones)
    return {(r.key, r.channel): r for r in out}


def test_the_leakage_is_the_leakage_branch():
    leak = 20 * math.log10(2 * math.pi * 997.0 * SIGMA_S)
    assert -90.0 < leak < -80.0 and SIGMA_S < 100e-9


def test_a_residual_in_dbv_is_gated_with_its_ratio():
    rs = [M.Reading("thdnLevel:-20", "THD+N at -20 dB re L1", -80.0, "dB", channel="L"),
          M.Reading("thdnLevelDbv:-20", "THD+N residual's own level", -90.0, "dBV", channel="L"),
          M.Reading("thdnLevel:0", "THD+N at 0 dB re L1", -60.0, "dB", channel="L"),
          M.Reading("thdnLevelDbv:0", "THD+N residual's own level", -54.0, "dBV", channel="L")]
    got = _gate("aes17.thdn_vs_level", rs)
    assert got[("thdnLevel:-20", "L")].is_dash
    assert got[("thdnLevelDbv:-20", "L")].is_dash, got[("thdnLevelDbv:-20", "L")]
    assert not got[("thdnLevel:0", "L")].is_dash and not got[("thdnLevelDbv:0", "L")].is_dash
    k1 = [M.Reading("k1Thdn:t1", "THD+N of t1", -80.0, "dB", channel="R"),
          M.Reading("k1Noise:t1", "Residual's level of t1", -95.0, "dBV", channel="R")]
    got = _gate("checks.k1", k1)
    assert got[("k1Thdn:t1", "R")].is_dash and got[("k1Noise:t1", "R")].is_dash


def test_a_noise_in_dbfs_read_with_a_tone_is_held_against_it_and_digital_zero_is_not():
    rs = [M.Reading("ownNoise:t60", "The DAC's own noise, with the -60 dB tone", -145.0, "dBFS", channel="L"),
          M.Reading("outputNoise:t60", "Output noise, t60", -145.0, "dBFS", channel="L"),
          M.Reading("ownNoise:zero", "The DAC's own noise, at digital zero", -145.0, "dBFS", channel="L"),
          M.Reading("ditherNoise:t60", "The signal's own noise as sent, t60", -145.0, "dBFS", channel="L")]
    got = _gate("lowlevel.x26_own_noise", rs)
    assert got[("ownNoise:t60", "L")].is_dash and got[("outputNoise:t60", "L")].is_dash
    assert not got[("ownNoise:zero", "L")].is_dash
    assert not got[("ditherNoise:t60", "L")].is_dash          # as sent: no clock passes into it


# The same class in the sibling readings: each residual read under a tone in an absolute unit is held against that tone
# (by the ratio beside it, the tone's own level beside it, or the part's level), and a figure computed from a dashed one
# goes with it. Each pair: a residual 80 dB under its tone (dashed) and one 50 dB under (kept).

def test_the_in_parts_residual_and_the_chains_noise_are_gated_with_their_ratios():
    rs = [M.Reading("thdnInParts:-60", "THD+N at -60 dB re L1", -80.0, "dB", channel="L"),
          M.Reading("residualDbv:-60", "THD+N's residual level at -60 dB re L1", -150.0, "dBV", channel="L"),
          M.Reading("thdnInParts:0", "THD+N at 0 dB re L1", -50.0, "dB", channel="L"),
          M.Reading("residualDbv:0", "THD+N's residual level at 0 dB re L1", -54.0, "dBV", channel="L")]
    got = _gate("spectra.x4_parts", rs)
    assert got[("residualDbv:-60", "L")].is_dash, got[("residualDbv:-60", "L")]
    assert not got[("residualDbv:0", "L")].is_dash
    k5 = [M.Reading("k5Chain:thdn:t60", "THD+N of t60 by the time-domain chain", -80.0, "dB", channel="R"),
          M.Reading("k5Chain:noise:t60", "Noise under the tone of t60 by the time-domain chain", -150.0, "dBV",
                    channel="R"),
          M.Reading("k5Chain:thdn:t1", "THD+N of t1 by the time-domain chain", -50.0, "dB", channel="R"),
          M.Reading("k5Chain:noise:t1", "Noise under the tone of t1 by the time-domain chain", -56.0, "dBV",
                    channel="R")]
    got = _gate("checks.k5_chain", k5)
    assert got[("k5Chain:noise:t60", "R")].is_dash, got[("k5Chain:noise:t60", "R")]
    assert not got[("k5Chain:noise:t1", "R")].is_dash


def test_the_offset_tones_noise_is_held_against_that_tone():
    rs = [M.Reading("offsetTone:a", "Tone on an offset, level", -66.0, "dBV", channel="L"),
          M.Reading("offsetNoise:a", "Tone on an offset, noise", -146.0, "dBV", channel="L"),
          M.Reading("offsetTone:b", "Tone on another offset, level", -66.0, "dBV", channel="L"),
          M.Reading("offsetNoise:b", "Tone on another offset, noise", -116.0, "dBV", channel="L")]
    got = _gate("lowlevel.x8_offset", rs, {"offset:a": 997.0, "offset:b": 997.0})
    assert got[("offsetNoise:a", "L")].is_dash, got[("offsetNoise:a", "L")]
    assert not got[("offsetNoise:b", "L")].is_dash


def test_the_floor_under_a_tone_and_the_truncation_noise_are_held_against_their_tones():
    rs = [M.Reading("idleFloor", "Floor under a 1 kHz tone at -80 dBFS", -154.0, "dBV", channel="L"),
          M.Reading("idleFloorDbfs", "Floor under a 1 kHz tone at -80 dBFS", -160.0, "dBFS", channel="L"),
          M.Reading("idleFloor", "Floor under a 1 kHz tone at -80 dBFS", -124.0, "dBV", channel="R"),
          M.Reading("idleFloorDbfs", "Floor under a 1 kHz tone at -80 dBFS", -130.0, "dBFS", channel="R")]
    got = _gate("lowlevel.x8_idle_tones", rs)
    assert got[("idleFloorDbfs", "L")].is_dash and got[("idleFloor", "L")].is_dash, got
    assert not got[("idleFloorDbfs", "R")].is_dash and not got[("idleFloor", "R")].is_dash
    tr = [M.Reading("truncNoise", "Integrated noise", -140.0, "dBFS", channel="L"),
          M.Reading("truncNoise", "Integrated noise", -110.0, "dBFS", channel="R")]
    got = _gate("lowlevel.x27_truncation", tr)
    assert got[("truncNoise", "L")].is_dash and not got[("truncNoise", "R")].is_dash


def test_the_own_noise_modulation_goes_with_the_own_noise_it_is_taken_from():
    rs = [M.Reading("ownNoise:t60", "The DAC's own noise, with the -60 dB tone", -145.0, "dBFS", channel="L"),
          M.Reading("ownNoise:zero", "The DAC's own noise, at digital zero", -146.0, "dBFS", channel="L"),
          M.Reading("ownNoiseModulation", "The DAC's own noise, with signal against idle", 1.0, "dB", channel="L")]
    out, _, _ = DA._gate_result("lowlevel.x26_own_noise", rs, _rep(), 997.0, 100e-9, 10.0, LEVELS)
    got = {(r.key, r.channel): r for r in out}
    assert got[("ownNoise:t60", "L")].is_dash
    assert got[("ownNoiseModulation", "L")].is_dash, got[("ownNoiseModulation", "L")]
    assert "own noise, with the -60 dB tone" in got[("ownNoiseModulation", "L")].reason
