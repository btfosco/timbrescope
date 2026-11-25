"""Shared set-up for the whole test run.

The compiled library of dac.native is built on first use into a cache folder, which on a user's machine is under the
home folder. A test run must never write there: unless the caller has already said where the library goes, every
test process gets a temporary folder of its own for it, removed when the process ends.
"""
import atexit
import os
import shutil
import tempfile

if not os.environ.get("TIMBRESCOPE_NATIVE_DIR", "").strip():
    _native_dir = tempfile.mkdtemp(prefix="timbrescope-native-")
    os.environ["TIMBRESCOPE_NATIVE_DIR"] = _native_dir
    atexit.register(shutil.rmtree, _native_dir, True)


def need_native(what="the compiled library"):
    """Returns when dac.native's compiled library is available. Skips only where it is turned off or no C compiler is
    found; with a compiler found, a build or known-answer check that fails is a failure, not a skip (the rule of
    tests/test_dac_resample.py and tests/test_dac_dsd_profiles.py). Test modules import it with
    ``from conftest import need_native``."""
    import pytest
    from dac import native as N
    if N.available():
        return
    if N.switched_off():
        pytest.skip(f"{what} is turned off: {N.unavailable_reason()}")
    compiler, why = N.find_compiler()
    if compiler is None:
        pytest.skip(f"{what} cannot be built here: {why}")
    pytest.fail(f"a C compiler ({compiler}) is here but {what} is not available: {N.unavailable_reason()}")
