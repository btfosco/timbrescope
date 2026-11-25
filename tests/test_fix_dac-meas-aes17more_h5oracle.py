"""[AES17 6.4.5; design errata E3]: the expected rise in the 200 Hz band from 41 Hz's fifth harmonic is computed from
what was planted, k A^5 / 16 for a stage adding k v^5 to a tone of peak A (a trigonometric identity), not from the
line the reading itself fits. Here the fit of the 205 Hz line is made 3.5 dB too large while the planted stage stays
as it was: an oracle from the fit moves with the reading and misses it, the planted one (about 2.26 uV peak) finds it,
as test_dac_aes17_more's test of the harmonics now does."""
import dataclasses
import math

import pytest

import test_dac_aes17_more as T
from dac.meas import aes17more as M
from dac.sim.dac import SimulatedDac

K = 2e3


def _parts():
    parts = {}
    for i, db in enumerate((-40, -50)):
        d = SimulatedDac(noise_v=1e-6, seed=i + 1)
        d.extra_stages.append(T._fifth_power(K))
        parts[f"lowmod:{db}"] = T._part(f"lowmod:{db}", T._sig("sine", freq=41.0, level=float(db)), d, seed=i + 1)
    return parts


def _rise(h5, noise_db):
    return 10 * math.log10((h5 * h5 / 2 + 10 ** (noise_db / 10)) / 10 ** (noise_db / 10))


def test_the_planted_fifth_harmonic_finds_an_error_in_the_fit_that_the_fit_itself_hides():
    parts = _parts()
    p40 = parts["lowmod:-40"]
    a = 2.0 * math.sqrt(2) * p40.sent.lines[0].amp            # the tone's peak volts on the 2 V (RMS) DAC
    planted = K * a ** 5 / 16
    assert planted == pytest.approx(2.26e-6, rel=0.01)
    noise_100hz = 10 * math.log10((1e-6 ** 2 + 10 ** (-116 / 10)) * 100.0 / 19980.0)
    f5 = 5 * p40.sent.lines[0].freq
    assert M._fit_amp(p40, "L", f5) == pytest.approx(planted, rel=0.02)     # the fit is right as it stands
    # the fit of the 205 Hz line 3.5 dB too large on both channels; the planted stage unchanged
    for ch in "LR":
        p40.split.lines[ch] = [dataclasses.replace(lf, amp_v=lf.amp_v * 1.5)
                               if abs(float(lf.line.freq) - f5) < 1e-6 else lf for lf in p40.split.lines[ch]]
    res = M.noise_mod_low(T._inp(parts, l1_dbfs=0.0))
    for ch in "LR":
        got = res.reading("noiseModLow:200", ch).value
        fitted = M._fit_amp(p40, ch, f5)
        assert abs(got - _rise(fitted, noise_100hz)) < 1.5, (got, _rise(fitted, noise_100hz))    # the old oracle
        assert abs(got - _rise(planted, noise_100hz)) > 1.5, (got, _rise(planted, noise_100hz))  # the new one
