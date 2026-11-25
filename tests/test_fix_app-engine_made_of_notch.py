"""THD+N's make-up under the AES17-2020 notch: the residual is read through a second-order notch of Q 3 [AES17 5.2.8,
6.3.1; design Decision 8], so a hum line beside the tone is in it only as far as the notch passes it, and its share
of the residual is that notched power, not the whole line capped at the residual."""
import math

import numpy as np
import pytest

from app import engine as E
from qa403 import measure as M

FS = 48000
N = 65536
K0 = 1366                                   # the tone on a bin, 1000.49 Hz
HUM_HZ = 960.0
HUM_P = 1e-6                                # V^2: the hum line's power before the notch
NOISE_P = 0.25 * HUM_P                      # V^2: the noise's power after the notch, 20 Hz to 20 kHz


def _spectrum(seed=3):
    j = np.arange(N)
    tone = math.sqrt(2) * np.cos(2 * np.pi * K0 * j / N)
    hum = math.sqrt(2 * HUM_P) * np.cos(2 * np.pi * HUM_HZ * j / FS + 0.4)
    # white noise whose power through the notch, over the band, is NOISE_P: the Q 3 notch takes out pi/2 x f0/Q of
    # the band's width
    f0 = K0 * FS / N
    kept = (20000.0 - 20.0 - math.pi / 2 * f0 / M.AES17_NOTCH_Q) / (FS / 2)
    noise = np.random.default_rng(seed).normal(0.0, math.sqrt(NOISE_P / kept), N)
    return M.spectrum(tone + hum + noise, FS, "hann")


def test_hum_beside_the_tone_is_counted_as_the_notch_passes_it():
    sp = _spectrum()
    f0 = K0 * FS / N
    r = M.analyse_tone_spectrum(sp, f0, 20.0, 20000.0, "none", notch_width="aes17")
    made = E.thdn_made_of(sp, r, f0, 60.0, 20.0, 20000.0, "none")
    g = float(M.aes17_notch_gain(HUM_HZ, f0))
    want = g * HUM_P / (g * HUM_P + NOISE_P)
    assert want == pytest.approx(0.185, abs=0.005)            # 18.47 % at 1000.00 Hz, 18.81 % at 1000.49
    assert made["share"]["hum"] == pytest.approx(want, abs=0.02)
    assert made["share"]["noise"] == pytest.approx(1 - want, abs=0.02)
    assert made["humLines"] and abs(made["humLines"][0]["hz"] - HUM_HZ) < 0.5


def test_the_other_notches_count_the_whole_line():
    # the removed-bins notch passes a line 40 Hz off the tone whole: its share is the line over line and noise
    sp = _spectrum()
    f0 = K0 * FS / N
    r = M.analyse_tone_spectrum(sp, f0, 20.0, 20000.0, "none", notch_width="lobe")
    made = E.thdn_made_of(sp, r, f0, 60.0, 20.0, 20000.0, "none")
    rest = 10 ** (-r.snr_db / 10)
    assert made["share"]["hum"] == pytest.approx(min(HUM_P / rest, 1.0) * rest / 10 ** (r.thdn_db / 10), abs=0.02)
    assert 0.7 < made["share"]["hum"] < 0.85
