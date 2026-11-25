"""What the fit leaves (ClockFit.sigma_s, the figure X18 prints [design 8.4, 10.2 X18]) is read in blocks of a whole
number of the reference tone's cycles [design errata E19], so the tone's own harmonics stay out of each block's phase:
a clean clock reads the same with a second harmonic as without."""
import numpy as np

from dac import model as M
from dac.clock import fit as F
from dac.signals import make
from dac.sim.dac import SimulatedDac, capture, lines_of

FS = 48000
PPM, DRIFT, T0 = 12.3, 0.01, 1.0


def _played(a2):
    sig = make(M.spec("sine", 48000, freq=997.0, level=-1.0))
    d = SimulatedDac(ppm=PPM, drift_ppm_per_s=DRIFT, a2=a2)
    d.play(rate=48000, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    left, right = capture(d, FS, T0, 2 * FS)
    return sig, left, right


def _rms(bp):
    return float(np.sqrt(np.mean(bp["time_s"] ** 2)))


def test_a_second_harmonic_is_not_read_as_timing_scatter():
    # a2 = 0.02 puts the second harmonic 41 dB under the tone (near 1 %). 0.17 s is 169.49 cycles of 997 Hz, and in a
    # block that is not a whole number of them the harmonic moved each block's phase: 2 ns of scatter on a clean clock
    true = M.ClockFit.of(FS, 48000, ppm=PPM + DRIFT * T0, drift_ppm_per_s=DRIFT)
    got = []
    for a2 in (0.0, 0.02):
        _, left, _ = _played(a2)
        got.append(_rms(F.block_phases(left, FS, 997.0, true, 0.17)))
    assert got[0] < 1e-11
    assert abs(got[1] - got[0]) < 2e-11, got


def test_the_fits_sigma_falls_with_whole_cycle_blocks():
    # X18's sigma, end to end: 2.07 ns with the harmonic in blocks of 0.17 s; in whole cycles 0.25 ns, which is a
    # trend across the record, not scatter (the whole-record fit's ratio is pulled 5e-4 ppm by the harmonic)
    sigmas = []
    for a2 in (0.0, 0.02):
        sig, left, right = _played(a2)
        sigmas.append(F.fit(left, right, FS, 48000, sig.lines).sigma_s)
    assert sigmas[0] < 1e-11
    assert sigmas[1] < 0.4e-9, sigmas


def test_block_phases_blocks_are_whole_cycles():
    fit = M.ClockFit.of(FS, 48000, ppm=12.3)
    k = np.arange(2 * FS)
    tau = fit.dac_time(k)
    x = np.cos(2 * np.pi * 997.0 * tau) + 0.02 * np.cos(2 * np.pi * 1994.0 * tau + 0.4)
    bp = F.block_phases(x, FS, 997.0, fit, 0.17)
    blk = (bp["t"][1] - bp["t"][0]) * FS
    cycles = blk / (FS / (997.0 * fit.a[1]))
    assert abs(cycles - round(cycles)) < 0.02, cycles
    assert _rms(bp) < 1e-10
