"""Check 5's limit on the error's autocorrelation, as the check says it: white noise alone goes over it in about 7 of
1000 records, not once in 1000, and nearly always at a lag of about 1000 to 2000."""
import math

import numpy as np

from dac.dsd import checks as C
from dac.dsd import figures as F


def test_noise_goes_over_check_5s_limit_as_often_as_the_check_says():
    n, count = C.CHECK5_SAMPLES, 3000
    fo = F.out_rate_for(45158400, C.BAND_HZ[1])
    z = C._norm_isf(C.FALSE_ALARM / (2.0 * C.CHECK5_LAGS))
    over = []
    for seed in range(count):
        e = np.random.default_rng(seed).standard_normal(n)
        ac, ac0, share = C.whitened_acf(e, fo, C.CHECK5_LAGS)
        dev = np.abs(ac - ac0)[C.ACF_FROM_LAG:]
        j = int(np.argmax(dev))
        if dev[j] > z / math.sqrt(n * share):
            over.append(j + C.ACF_FROM_LAG)
    expected = C.CHECK5_NOISE_OVER * count                    # (within four times the scatter of such a count)
    assert abs(len(over) - expected) < 4.0 * math.sqrt(expected), (len(over), over)
    worked_out = C.FALSE_ALARM * count                        # (and more often than one in 1000 gives, by as much)
    assert len(over) > worked_out + 4.0 * math.sqrt(worked_out), (len(over), over)
    assert np.mean([900 < lag < 2100 for lag in over]) > 0.7, over
