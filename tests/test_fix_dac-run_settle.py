"""The wait's timing threshold reads the noise round the tone, as the record's block check does [design 7.3, 7.4].

A probe whose tone sits in quiet noise while the rest of the band is loud (noise shaped up above a few kilohertz): the
middle of the last three blocks runs 20 ns off the others. The record's check would flag that (the noise round the tone
predicts a threshold at the 5 ns floor), so the wait must not call the tone steady. The planted figures are this file's
own."""
import types

import numpy as np

from dac import run as RUN
from dac import spectra as S
from dac import thresholds as T
from dac.clock import blocks as BL
from dac.model import ClockFit, spec

FS = 48000
F = 997.0


def _probe(steps_s, seed=1):
    """A probe of the wait's length: a -20 dBFS (2 V full scale) 997 Hz tone whose timing is steps_s[i] in block i
    of the wait's blocks, white noise of 20 nV per root hertz, and noise of 2 uV per root hertz from 4 kHz to 20 kHz."""
    r = RUN.Runner(types.SimpleNamespace(sample_rate=FS), None, first_on_top=False)
    sent = r.sent(spec("sine", FS, bits=24, freq=F, level=-20.0))
    n = r._probe_frames(sent)
    blk = int(round(round(r._block_s(F) * F) * FS / F))       # the whole cycles block_phases reads
    k = np.arange(n)
    d = np.zeros(n)
    for i, s in enumerate(steps_s):
        d[i * blk:(i + 1) * blk] = s
    amp = 2.0 * 10 ** (-20.0 / 20.0)
    rng = np.random.default_rng(seed)
    x = amp * np.sin(2 * np.pi * F * (k / FS - d))
    x += 20e-9 * np.sqrt(FS / 2.0) * rng.standard_normal(n)
    spec_n = np.fft.rfft(rng.standard_normal(n))
    fr = np.fft.rfftfreq(n, 1.0 / FS)
    spec_n[(fr < 4000.0) | (fr > 20000.0)] = 0.0
    hf = np.fft.irfft(spec_n, n)
    hf *= 2e-6 * np.sqrt(16000.0) / np.std(hf)
    x += hf
    rec = types.SimpleNamespace(left=x, right=x.copy())
    return r, sent, rec, blk


def test_the_neighbourhood_is_quiet_and_the_band_is_not():
    """The planted case: the noise round the tone puts the threshold at the 5 ns floor; the band's median would put it
    over 20 ns."""
    r, sent, rec, blk = _probe([0.0] * 8)
    one = ClockFit(FS, FS, (0.0, 1.0, 0.0), 0.0, "test")
    s = 0.2 / np.sqrt(2.0)
    local = BL.noise_density(rec.left, FS, F, one, blk / FS)
    assert T.BLOCK_SCATTER_TIMES * BL.predicted_scatter_s(s, local, blk / FS, F) < T.BLOCK_FLOOR_S
    sp = S.power_average(rec.left, FS, 4096, window="hann")
    band = (sp.f > 20.0) & (sp.f < 20000.0)
    wide = float(np.median(S.density(sp)[band]))
    assert T.BLOCK_SCATTER_TIMES * BL.predicted_scatter_s(s, wide, blk / FS, F) > 20e-9
    assert RUN._block_threshold(rec.left, FS, s, blk / FS, F, one) == T.BLOCK_FLOOR_S


def test_a_20_ns_step_in_quiet_noise_round_the_tone_is_not_steady():
    """[design 7.3, 7.4]: 0, 20 and 0 ns in the last three blocks, the noise round the tone quiet and the rest of the
    band loud: the wait goes on."""
    r, sent, rec, blk = _probe([0.0, 0.0, 0.0, 20e-9, 0.0, 0.0, 0.0, 0.0])
    ok, words, seen = r._steady_verdict(rec, sent)
    assert seen is True
    assert ok is False, words


def test_the_same_probe_with_no_step_is_steady():
    r, sent, rec, blk = _probe([0.0] * 8)
    ok, words, seen = r._steady_verdict(rec, sent)
    assert ok is True and seen is True, words
