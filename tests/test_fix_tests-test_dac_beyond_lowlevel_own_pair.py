"""The unequal-pair jitter test (sidebands going with their own frequency [Dunn & Dennis 1994, 3.1, Model 2]) must
plant its pair from [design Appendix B]'s figures, not from the conversion it then tests: a forward conversion and an
inverse that are wrong by the same factor must not pass it."""
import importlib
import math

import pytest

from dac.meas import lowlevel as M


def test_the_unequal_pair_test_rejects_a_conversion_wrong_both_ways(monkeypatch, tmp_path):
    monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", str(tmp_path))
    real_db, real_pair = M.sideband_db, M.peak_from_pair

    def db_doubled(f_hz, j_peak_s):                       # each sideband 6.02 dB too high ...
        return real_db(f_hz, 2.0 * j_peak_s)

    def pair_halved(*a, **kw):                            # ... and turned round 6.02 dB too low: the two cancel
        j = real_pair(*a, **kw)
        return None if j is None else j / 2.0

    monkeypatch.setattr(M, "sideband_db", db_doubled)
    monkeypatch.setattr(M, "peak_from_pair", pair_halved)
    assert abs(20 * math.log10(M.peak_from_pair(12000.0, 4900.0, *M.own_frequency_db(12000.0, 4900.0, 2.5e-9),
                                                own_frequency=True) / 2.5e-9)) < 1e-9
    t = importlib.import_module("test_dac_beyond_lowlevel")
    with pytest.raises(AssertionError):
        t.test_a_pair_unequal_as_their_own_frequencies_converts_each_side_with_its_own()
