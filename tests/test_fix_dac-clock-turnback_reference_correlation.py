"""The turned-back levels of a tone timed only just well enough (the fundamental 20.5 dB over the noise in each block,
over FUND_MIN_OVER_NOISE_DB) against the levels set [design 8.6]: absolute and relative to the fundamental, each on
average over many noises.

The fundamental's lobe is turned back by the angle measured on that same fundamental, so the noise in its lobe is
correlated with the angle's error and the lobe's power is raised, not lowered, by the scatter; a harmonic with noise of
its own loses exp(-h^2 var) of its power. Both are put back on the absolute levels, and dBc follows from them. The
truth here is the levels set, the noise in each lobe taken off by the reading's own figure over it (overNoiseDb)."""
import math

import numpy as np

from dac.clock import turnback as TB

FS = 192000
F0 = 997.0
H2_DBC = -3.0          # under REF_MIN_OVER_NOISE_DB over the noise in each block, so it never sets the reference
TRIALS = 800


def test_levels_at_the_timing_floor_are_true_absolute_and_relative():
    n = 16384
    # per-block SNR of 20.5 dB (HFT248D's NENBW 5.6512 bins [Heinzel 2002, D.3.9, eq. 195])
    sigma = math.sqrt(n / (4 * 5.6512 * 10 ** 2.05))
    frames = 2 * FS
    t = np.arange(frames) / FS
    a1, a2 = 1.0, 10 ** (H2_DBC / 20)
    clean = a1 * np.cos(2 * np.pi * F0 * t + 0.3) + a2 * np.cos(2 * np.pi * 2 * F0 * t + 1.1)
    e1, e2, er = [], [], []
    for seed in range(TRIALS):
        rng = np.random.default_rng(7000 + seed)
        r = TB.turnback(clean + sigma * rng.standard_normal(frames), FS, F0, harmonics=2)
        assert r["blockFrames"] == n and r["referenceHarmonics"] == [1]
        f, h2 = r["lines"]

        def coherent(ln):
            return ln["rmsV"] ** 2 * (1.0 - 10.0 ** (-ln["overNoiseDb"] / 10.0))

        p1, p2 = coherent(f), coherent(h2)
        e1.append(10 * math.log10(p1 / (a1 * a1 / 2)))
        e2.append(10 * math.log10(p2 / (a2 * a2 / 2)))
        # dBc from the reading, the lobe noise taken off both lines as above
        er.append(h2["dbc"] + 10 * math.log10((1.0 - 10.0 ** (-h2["overNoiseDb"] / 10.0)) /
                                              (1.0 - 10.0 ** (-f["overNoiseDb"] / 10.0))) - H2_DBC)
    m1, m2, mr = float(np.mean(e1)), float(np.mean(e2)), float(np.mean(er))
    # the scatter's effect here is some 0.02 dB on each line and 0.04 dB on their ratio; the means' own scatter over
    # 800 noises is under 0.003 dB
    assert abs(m1) < 0.008 and abs(m2) < 0.008 and abs(mr) < 0.010, (m1, m2, mr)
