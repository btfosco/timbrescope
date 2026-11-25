"""Check 3 searches every bin of the band but the harmonics' own and the bin either side of each, where no repeat of up
to 32 periods puts a line [design 5.5, check 3]: a line at a fraction of the
tone's frequency close to a harmonic (31/32 of the tone, two bins under it in a record of 64 periods) is found where
it is. (Its name is the fraction with the smallest denominator within FRACTION_NAME_BINS of it, 28/29 here: a record
of 64 periods does not tell them apart.)

The planted record is the one of test_dac_dsd_checks' test of lines between bins: whole periods of a tone (32
samples a period, 64 periods) and a floor of noise; the line is set 25 dB over the floor's power per bin."""
import math

import numpy as np

from dac.dsd import checks as C


def _record(j, P_, seed=11):
    fo, u, periods = 44100.0, 32, 64
    n = u * periods
    t = np.arange(n)
    rng = np.random.default_rng(seed)
    sigma = 1e-7
    a = math.sqrt(2.0 * 10 ** 2.5 * sigma ** 2 * 2.0 / n)
    rec = 0.5 * np.sin(2 * np.pi * t / u) + a * np.sin(2 * np.pi * t * j / (P_ * u) + 0.3) \
        + sigma * rng.standard_normal(n)
    return rec, fo, periods


def test_a_line_two_bins_under_the_tone_is_found():
    rec, fo, periods = _record(31, 32)
    got = C._fraction_lines(rec, fo, periods, 1000, C.CHECK3_REPEAT)["fractionLines"]
    assert len(got) == 1, got
    assert abs(got[0]["ratio"] * periods - 62) < 0.15, got
    assert got[0]["overFloorDb"] > 15.0


def test_a_line_beside_the_second_harmonic_is_found_and_every_non_harmonic_bin_is_searched():
    # 65/32 of the tone: bin 130, two over the second harmonic's bin 128
    rec, fo, periods = _record(65, 32)
    res = C._fraction_lines(rec, fo, periods, 1000, C.CHECK3_REPEAT)
    got = res["fractionLines"]
    assert len(got) == 1 and abs(got[0]["ratio"] * periods - 130) < 0.15, got
    # the bins searched are every bin of the band less the harmonics' and the bin either side of each (as _band_count
    # counts them): a 32-period repeat in 64 periods puts its lines no nearer a harmonic than two bins
    k = np.arange(len(rec) // 2 + 1)
    f = k * fo / len(rec)
    band = (f >= C.BAND_HZ[0]) & (f <= C.BAND_HZ[1])
    off = np.abs((k + periods // 2) % periods - periods // 2)
    assert res["fractionBins"] == int(np.count_nonzero(band & (off > 1)))
