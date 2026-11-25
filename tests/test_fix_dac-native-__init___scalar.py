"""The compiled modulators take their input as the plain-Python references do [design 5.5; design Decision 10]: one
channel, a one-dimensional array; a scalar (zero-dimensional) is refused by both, a one-element vector run by both.

Everything is written into the test's own temporary folder (TIMBRESCOPE_NATIVE_DIR)."""
import numpy as np
import pytest

from dac import native as N
from dac.dsd import reference as R
from dac.dsd.referees import FIFTH_ORDER_FF, SEVENTH_ORDER


@pytest.fixture
def lib(tmp_path, monkeypatch):
    cc, why = N.find_compiler()
    if cc is None:
        pytest.skip(f"no C compiler, so the compiled library cannot be built here: {why}")
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path / "native"))
    monkeypatch.delenv(N.ENV_SWITCH, raising=False)
    monkeypatch.delenv(N.ENV_CC, raising=False)
    N.reset()
    assert N.available(), N.unavailable_reason()
    yield N
    N.reset()


@pytest.mark.parametrize("loop, fn", [(SEVENTH_ORDER, "mod_error_feedback"), (FIFTH_ORDER_FF, "mod_chain")])
def test_a_scalar_is_refused_by_both_and_a_one_element_vector_run_by_both(lib, loop, fn):
    with pytest.raises(ValueError):
        R.run(np.float64(0.25), loop)
    with pytest.raises(ValueError):
        getattr(lib, fn)(np.float64(0.25), loop)
    with pytest.raises(ValueError):
        getattr(lib, fn)(0.25, loop)
    a, b = R.run(np.array([0.25]), loop), getattr(lib, fn)(np.array([0.25]), loop)
    assert np.array_equal(a.bits, b.bits) and a.bits.size == 1
