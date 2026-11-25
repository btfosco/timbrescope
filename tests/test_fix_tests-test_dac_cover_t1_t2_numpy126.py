"""The [design T2] integrations in tests/test_dac_cover_t1_t2.py run on every NumPy the project supports
(pyproject: numpy>=1.26). numpy.trapezoid arrived in NumPy 2.0 and numpy.trapz is gone from later 2.x, so both are
hidden here, as neither can be relied on across the supported range; the weighting, dither and DSD checks must still
compare their values."""
import numpy as np
import pytest

import test_dac_cover_t1_t2 as C


@pytest.fixture
def no_numpy_trapezoid(monkeypatch):
    monkeypatch.delattr(np, "trapezoid", raising=False)
    monkeypatch.delattr(np, "trapz", raising=False)


@pytest.mark.parametrize("check", [C.test_t2_white_noise_weighted_against_unweighted,
                                   C.test_t2_dithered_16_bit_silence_by_sample_rate,
                                   C.test_t2_dynamic_range_of_a_perfect_16_bit_dac,
                                   C.test_t2_linear_ceiling_of_a_fifth_order_differencing_shaper_at_dsd64],
                         ids=lambda f: f.__name__)
def test_t2_integrations_without_numpy_trapezoid(no_numpy_trapezoid, check):
    check()
