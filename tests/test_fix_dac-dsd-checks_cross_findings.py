"""The stored findings of the cross-checks are what the full cross-checks say now, word for word (scripts/dac_profiles/
README.md: remake the findings after a check changes). The full cross-checks take about a second a DSD64 profile.

Everything that runs the modulator points TIMBRESCOPE_NATIVE_DIR at a temporary folder first and is skipped, saying
why, when no C compiler can build the compiled loop."""
import pytest

from conftest import need_native

from dac import text as X
from dac.dsd import checks as C
from pathlib import Path  # noqa: E402
from conftest import run_native_dir  # noqa: E402


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    folder = Path(run_native_dir())
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TIMBRESCOPE_NATIVE_DIR", str(folder))
        from dac import native as N
        N.reset()
        need_native("the compiled modulator loop")
        yield folder
        N.reset()


@pytest.mark.parametrize("key", [k for (k, c) in C.PROFILE_FINDINGS if c == "cross"])
def test_stored_cross_finding_is_the_full_cross_checks_detail(native, key):
    o = C.cross_checks(key, False)
    assert o.word == C.PROFILE_CHECKS[key]["cross"]
    assert X.minus(o.detail) == C.PROFILE_FINDINGS[(key, "cross")]
