"""The compiled library is the one this program built: a cached file is tied to its build by the SHA-256 kept inside
the cache when it was built, checked before it is loaded, and a library that loads is held to a short known-answer
check against the plain-Python references. Old libraries for other versions of the source are removed by a build.

Everything builds into the test's own temporary folder (TIMBRESCOPE_NATIVE_DIR); a test that needs a compiler skips
without one."""
import hashlib
import shutil

import numpy as np
import pytest

from dac import native as N
from dac.dsd import reference as R


def _need_compiler():
    cc, why = N.find_compiler()
    if cc is None:
        pytest.skip(f"no C compiler, so the compiled library cannot be built here: {why}")
    return cc


@pytest.fixture
def fresh(tmp_path, monkeypatch):
    """An empty cache of this test's own (its records' folder inside it), nothing remembered."""
    cache = tmp_path / "native"
    monkeypatch.setenv(N.ENV_DIR, str(cache))
    monkeypatch.delenv(N.ENV_SWITCH, raising=False)
    monkeypatch.delenv(N.ENV_CC, raising=False)
    N.reset()
    yield cache
    N.reset()


@pytest.fixture
def loads(monkeypatch):
    """The SHA-256 of every file the module hands to the loader, at the moment it does."""
    seen = []
    real = N._load

    def spy(path):
        seen.append(hashlib.sha256(open(path, "rb").read()).hexdigest())
        return real(path)
    monkeypatch.setattr(N, "_load", spy)
    return seen


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_a_build_keeps_the_built_files_digest_inside_the_cache_and_the_honest_library_loads(fresh, loads, monkeypatch):
    _need_compiler()
    assert N.available(), N.unavailable_reason()
    lib = N.library_path()
    rec = N.record_path(lib)
    # the records live inside the folder the variable names, so removing that folder removes all of them
    assert rec.parent == fresh / N.DIGESTS_NAME == N.digest_dir()
    assert not fresh.with_name(fresh.name + ".digests").exists()       # nothing written beside it
    assert rec.read_text().strip() == _sha(lib) and N.recorded_sha256(lib) == _sha(lib)
    assert sorted(p.name for p in fresh.iterdir()) == sorted([lib.name, N.DIGESTS_NAME])   # the library and its records
    # a new process (reset) finds the file and its record, loads it, and builds nothing
    N.reset()
    loads.clear()

    def no_build(*a, **k):
        raise AssertionError("built again although the cached library and its record were there")
    monkeypatch.setattr(N, "build", no_build)
    assert N.available(), N.unavailable_reason()
    assert loads == [_sha(lib)] and N.library_path() == lib
    x = 0.3 * np.sin(np.arange(2000) * 0.01)
    from dac.dsd.referees import FIFTH_ORDER_FF
    assert np.array_equal(N.mod_chain(x, FIFTH_ORDER_FF).bits, R.run(x, FIFTH_ORDER_FF).bits)


def test_a_library_altered_after_it_was_built_is_not_loaded(fresh, loads):
    _need_compiler()
    built = N.build(fresh)
    good = _sha(built)
    with open(built, "ab") as fh:                                       # changed in the cache after the build
        fh.write(b"\x00" * 64)
    altered = _sha(built)
    assert altered != good and N.recorded_sha256(built) == good
    N.reset()
    assert N.available(), N.unavailable_reason()
    assert altered not in loads                                          # never handed to the loader
    assert loads and all(h == _sha(built) for h in loads) and _sha(built) != altered   # built again, and that loaded
    assert N.recorded_sha256(built) == _sha(built)


def test_a_library_planted_under_the_right_name_without_its_record_is_not_loaded(fresh, loads, tmp_path):
    _need_compiler()
    elsewhere = N.build(tmp_path / "elsewhere")                        # a real, loadable library, but not built here
    fresh.mkdir(parents=True, exist_ok=True)
    planted = fresh / N.library_name()
    shutil.copyfile(elsewhere, planted)
    with open(planted, "ab") as fh:
        fh.write(b"planted")
    p_sha = _sha(planted)
    N.reset()
    assert N.recorded_sha256(planted) is None
    assert N.available(), N.unavailable_reason()
    assert p_sha not in loads and _sha(planted) != p_sha                 # built over it, never loaded
    assert N.recorded_sha256(planted) == _sha(planted)
    # a record that names other bytes counts for nothing either
    shutil.copyfile(elsewhere, planted)
    N.record_path(planted).write_text("0" * 64 + "\n")
    N.reset()
    loads.clear()
    assert N.available() and _sha(elsewhere) not in loads


def test_a_library_that_fails_the_known_answer_check_is_not_used(fresh, monkeypatch):
    _need_compiler()
    assert N.available(), N.unavailable_reason()
    run = R.run

    def one_bit_off(x, loop, dither=R.Dither(), **k):
        r = run(x, loop, dither, **k)
        r.bits[3] ^= 1
        return r
    monkeypatch.setattr(R, "run", one_bit_off)                          # the reference now disagrees by one bit
    N.reset()
    assert not N.available()
    assert "does not give the reference's bits" in N.unavailable_reason()
    with pytest.raises(N.NativeUnavailable):
        N.splitmix(1, 4)
    monkeypatch.setattr(R, "run", run)
    N.reset()
    assert N.available()


def test_a_cache_whose_parent_cant_be_written_still_keeps_its_records_and_loads_without_building(tmp_path, monkeypatch,
                                                                                             loads):
    """The records live inside the folder the variable names: one whose parent is read-only (a folder made for the
    program inside someone else's) keeps them, so a new process loads the library instead of building it again."""
    _need_compiler()
    parent = tmp_path / "theirs"
    cache = parent / "native"
    cache.mkdir(parents=True)
    parent.chmod(0o555)                                  # nothing new may be made beside the cache
    try:
        monkeypatch.setenv(N.ENV_DIR, str(cache))
        monkeypatch.delenv(N.ENV_SWITCH, raising=False)
        monkeypatch.delenv(N.ENV_CC, raising=False)
        N.reset()
        assert N.available(), N.unavailable_reason()
        lib = N.library_path()
        assert N.recorded_sha256(lib) == _sha(lib)
        N.reset()                                        # a new process: the record is what lets it load the file
        loads.clear()

        def no_build(*a, **k):
            raise AssertionError("built again: the record of the first build was not kept")
        monkeypatch.setattr(N, "build", no_build)
        assert N.available(), N.unavailable_reason()
        assert loads == [_sha(lib)]
        assert sorted(p.name for p in parent.iterdir()) == ["native"]
    finally:
        N.reset()
        parent.chmod(0o755)                              # so the test's folder can be removed


def test_a_build_removes_libraries_left_for_other_versions_of_the_source(fresh):
    _need_compiler()
    fresh.mkdir(parents=True)
    digests = N.digest_dir(fresh)
    digests.mkdir(parents=True)
    old = fresh / f"libdacnative-000000000000-{N.machine()}{N.EXT}"
    other_cpu_old = fresh / f"libdacnative-111111111111-x86_64{N.EXT}"
    same_source_other_cpu = fresh / f"libdacnative-{N.source_hash()[:12]}-otherproc{N.EXT}"
    mine = fresh / "notes.txt"
    for p in (old, other_cpu_old, same_source_other_cpu, mine):
        p.write_bytes(b"x")
        N.record_path(p).write_text(hashlib.sha256(b"x").hexdigest())     # each still the file its record names
    built = N.build(fresh)
    assert not old.exists() and not other_cpu_old.exists()
    assert not N.record_path(old).exists() and not N.record_path(other_cpu_old).exists()
    assert same_source_other_cpu.exists() and mine.exists()             # this source for another processor; not ours
    assert sorted(p.name for p in fresh.iterdir()) == sorted([built.name, same_source_other_cpu.name, "notes.txt",
                                                               N.DIGESTS_NAME])
