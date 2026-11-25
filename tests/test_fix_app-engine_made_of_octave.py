"""THD+N's make-up under the one-octave notch: the residual leaves out everything from f/sqrt(2) to f x sqrt(2) round
the fundamental (AES17-2015, as the notch setting describes it), so a mains multiple in that octave, above the tone, is
not in the reading and not in its make-up. The breakdown once left out only lines within the reported half-width
(f x (1 - 1/sqrt(2)), 293 Hz at 1 kHz), and so counted a 1380 Hz line the residual never held."""
import math

import numpy as np
import pytest

from app import engine as E
from qa403 import measure as M

FS = 48000
N = 65536
K0 = 1366                                   # the tone on a bin, 1000.49 Hz
HUM_P = 1e-6                                # V^2: the hum line's power
NOISE_P = 0.25 * HUM_P                      # V^2: white noise over the whole capture


def _spectrum(hum_hz, seed=5):
    j = np.arange(N)
    tone = math.sqrt(2) * np.cos(2 * np.pi * K0 * j / N)
    hum = math.sqrt(2 * HUM_P) * np.cos(2 * np.pi * hum_hz * j / FS + 0.4)
    noise = np.random.default_rng(seed).normal(0.0, math.sqrt(NOISE_P), N)
    return M.spectrum(tone + hum + noise, FS, "hann")


def test_a_line_in_the_octave_above_the_tone_is_not_in_the_make_up():
    sp = _spectrum(1380.0)                  # 23 x 60 Hz: inside the octave (707 to 1415 Hz), past the 293 Hz half-width
    f0 = K0 * FS / N
    r = M.analyse_tone_spectrum(sp, f0, 20.0, 20000.0, "none", notch_width="octave")
    assert r.notch_hz == pytest.approx(f0 * (1 - 1 / math.sqrt(2)), rel=1e-3)
    made = E.thdn_made_of(sp, r, f0, 60.0, 20.0, 20000.0, "none")
    assert made is not None
    assert not any(abs(float(l["hz"]) - 1380.0) < 1.0 for l in made["humLines"])
    assert (made["share"]["hum"] or 0.0) < 0.05


def test_a_line_past_the_octave_is_still_counted():
    sp = _spectrum(1500.0)                  # 25 x 60 Hz: outside the octave, in the residual
    f0 = K0 * FS / N
    r = M.analyse_tone_spectrum(sp, f0, 20.0, 20000.0, "none", notch_width="octave")
    made = E.thdn_made_of(sp, r, f0, 60.0, 20.0, 20000.0, "none")
    assert any(abs(float(l["hz"]) - 1500.0) < 1.0 for l in made["humLines"])
    assert made["share"]["hum"] > 0.5
