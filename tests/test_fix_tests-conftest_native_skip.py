"""Every compiled-path test that needs the compiled library skips only where it is turned off or no C compiler is
found. With a compiler found, a build that fails or a library that fails its known-answer check is a test failure, not
a skip: the rule of tests/test_dac_resample.py and tests/test_dac_dsd_profiles.py, shared by tests/conftest.py. The
rule is the program's own: dac.native keeps a missing compiler and a failed build apart only in its reason."""
import importlib

import pytest

from dac import native as N


@pytest.fixture
def fresh(monkeypatch, tmp_path):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path / "native"))
    # (the sites take the run's one folder for the library, tests/conftest.py run_native_dir: here a fresh one, so that
    # each site builds and meets the build or the check made to fail)
    import conftest
    monkeypatch.setattr(conftest, "RUN_NATIVE_DIR", str(tmp_path / "native"))
    monkeypatch.delenv(N.ENV_SWITCH, raising=False)
    monkeypatch.delenv(N.ENV_CC, raising=False)
    N.reset()
    yield
    N.reset()


def _mod(name):
    return importlib.import_module(f"tests.{name}")


def _fixture(name, fixture):
    return getattr(_mod(name), fixture)._get_wrapped_function()


def _from_fixture(name, fixture="native"):
    def run(tmp_path_factory, monkeypatch):
        gen = _fixture(name, fixture)(tmp_path_factory)
        next(gen)
        gen.close()
    return run


def _gate_names(tmp_path_factory, monkeypatch):
    _mod("test_gate_names")._demo("dac/dsd")


def _reanalyse(tmp_path_factory, monkeypatch):
    _mod("test_reanalyse_dac").test_the_numpy_resampler_agrees_with_the_compiled_one_to_rounding(None, monkeypatch)


SITES = {
    "dsd checks": _from_fixture("test_dac_dsd_checks"),
    "dsd app": _from_fixture("test_dac_dsd_app"),
    "dsd meas": _from_fixture("test_dac_dsd_meas"),
    "profile scripts": _from_fixture("test_dac_profile_scripts", "mods"),
    "test files": _from_fixture("test_dac_testfiles"),
    "gate names": _gate_names,
    "reanalyse": _reanalyse,
    "render check2": _from_fixture("test_fix_dac-dsd-render_check2"),
    "render check5": _from_fixture("test_fix_dac-dsd-render_check5"),
    "render growth": _from_fixture("test_fix_dac-dsd-render_growth"),
    "render pair noise": _from_fixture("test_fix_dac-dsd-render_pair_noise"),
    "aes17 harmonic bound": _from_fixture("test_fix_dac-meas-aes17_harmonic_bound", "dsd_t0"),
    "aes17 thdn margin": _from_fixture("test_fix_dac-meas-aes17_thdn_margin", "dsd_t0"),
    "probe margin": _from_fixture("test_fix_scripts-dac_profiles-profile_probe_margin", "mods"),
    "probe startup": _from_fixture("test_fix_scripts-dac_profiles-profile_probe_startup", "mods"),
}


def _outcome(site, tmp_path_factory, monkeypatch):
    try:
        SITES[site](tmp_path_factory, monkeypatch)
    except pytest.skip.Exception as e:
        return "skip", str(e)
    except pytest.fail.Exception as e:
        return "fail", str(e)
    return "pass", ""


def _compiler_found(monkeypatch):
    monkeypatch.setattr(N, "find_compiler", lambda cc=None: ("/opt/cc", ""))


@pytest.mark.parametrize("site", sorted(SITES))
def test_a_failed_build_with_a_compiler_found_fails(fresh, monkeypatch, tmp_path_factory, site):
    _compiler_found(monkeypatch)

    def broken(dest_dir=None, cc=None):
        raise N.BuildFailed("the C compiler /opt/cc failed (exit 1): error")
    monkeypatch.setattr(N, "build", broken)
    got, why = _outcome(site, tmp_path_factory, monkeypatch)
    assert got == "fail", (got, why)
    assert "failed (exit 1)" in why


@pytest.mark.parametrize("site", sorted(SITES))
def test_a_failed_known_answer_check_with_a_compiler_found_fails(fresh, monkeypatch, tmp_path_factory, site):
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
    got, why = _outcome(site, tmp_path_factory, monkeypatch)
    assert got == "fail", (got, why)
    assert "definition's sums" in why


@pytest.mark.parametrize("site", sorted(SITES))
def test_no_compiler_still_skips(fresh, monkeypatch, tmp_path_factory, site):
    monkeypatch.setattr(N, "find_compiler", lambda cc=None: (None, "no C compiler (cc, clang or gcc) on the path"))
    got, why = _outcome(site, tmp_path_factory, monkeypatch)
    assert got == "skip", (got, why)
    assert "no C compiler" in why


@pytest.mark.parametrize("site", sorted(SITES))
def test_the_library_turned_off_still_skips(fresh, monkeypatch, tmp_path_factory, site):
    monkeypatch.setenv(N.ENV_SWITCH, "off")
    got, why = _outcome(site, tmp_path_factory, monkeypatch)
    assert got == "skip", (got, why)
    assert "turned off" in why
