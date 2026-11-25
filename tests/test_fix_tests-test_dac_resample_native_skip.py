"""The compiled-path tests of the resampler and the DSD profiles are skipped only where no C compiler is found (or,
for the profiles, the compiled library is turned off). With a compiler found, a build that fails or a library that
fails its known-answer check is a test failure, not a skip. The rule is the program's own: dac.native keeps a missing
compiler and a failed build apart only in its reason, so the tests ask find_compiler themselves."""
import pytest

import tests.test_dac_dsd_profiles as TP
import tests.test_dac_resample as TR
from dac import native as N


@pytest.fixture
def fresh(monkeypatch, tmp_path):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path / "native"))
    monkeypatch.delenv(N.ENV_SWITCH, raising=False)
    monkeypatch.delenv(N.ENV_CC, raising=False)
    N.reset()
    yield
    N.reset()


def _outcome(check):
    try:
        check()
    except pytest.skip.Exception as e:
        return "skip", str(e)
    except pytest.fail.Exception as e:
        return "fail", str(e)
    return "pass", ""


CHECKS = {"resample": TR._need_native, "dsd profiles": lambda: TP._need_native(N)}


def _compiler_found(monkeypatch):
    monkeypatch.setattr(N, "find_compiler", lambda cc=None: ("/opt/cc", ""))


@pytest.mark.parametrize("which", sorted(CHECKS))
def test_a_failed_build_with_a_compiler_found_fails(fresh, monkeypatch, which):
    _compiler_found(monkeypatch)

    def broken(dest_dir=None, cc=None):
        raise N.BuildFailed("the C compiler /opt/cc failed (exit 1): error")
    monkeypatch.setattr(N, "build", broken)
    got, why = _outcome(CHECKS[which])
    assert got == "fail", (got, why)
    assert "failed (exit 1)" in why


@pytest.mark.parametrize("which", sorted(CHECKS))
def test_a_failed_known_answer_check_with_a_compiler_found_fails(fresh, monkeypatch, which):
    _compiler_found(monkeypatch)

    def built(dest_dir=None, cc=None):
        p = N.cache_dir() / N.library_name()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\0")
        return p

    def wrong(path):
        raise N.BuildFailed("the compiled resampler does not give the definition's sums, so it is not used")
    monkeypatch.setattr(N, "build", built)
    monkeypatch.setattr(N, "_load_checked", wrong)
    got, why = _outcome(CHECKS[which])
    assert got == "fail", (got, why)
    assert "definition's sums" in why


@pytest.mark.parametrize("which", sorted(CHECKS))
def test_no_compiler_still_skips(fresh, monkeypatch, which):
    monkeypatch.setattr(N, "find_compiler", lambda cc=None: (None, "no C compiler (cc, clang or gcc) on the path"))
    got, why = _outcome(CHECKS[which])
    assert got == "skip", (got, why)
    assert "no C compiler" in why


def test_the_profiles_skip_when_the_library_is_turned_off(fresh, monkeypatch):
    monkeypatch.setenv(N.ENV_SWITCH, "off")
    got, why = _outcome(CHECKS["dsd profiles"])
    assert got == "skip", (got, why)
