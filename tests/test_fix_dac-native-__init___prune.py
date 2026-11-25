"""A build removes an old library left for another version of the source only when it is this program's build: a
regular file (not a link) whose bytes give the SHA-256 kept in its record. A file under such a name that was changed
after its build, or that has no record, or a link, is not the program's to remove, and stays with its record.

Everything is written into the test's own temporary folder (TIMBRESCOPE_NATIVE_DIR)."""
import hashlib

import pytest

from dac import native as N


@pytest.fixture
def fresh(tmp_path, monkeypatch):
    cache = tmp_path / "native"
    monkeypatch.setenv(N.ENV_DIR, str(cache))
    monkeypatch.delenv(N.ENV_SWITCH, raising=False)
    monkeypatch.delenv(N.ENV_CC, raising=False)
    N.reset()
    yield cache
    N.reset()


def _old(cache, tag):
    return cache / f"libdacnative-{tag * 12}-{N.machine()}{N.EXT}"


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def test_a_build_removes_only_old_libraries_whose_bytes_match_their_records(fresh, tmp_path):
    cc, why = N.find_compiler()
    if cc is None:
        pytest.skip(f"no C compiler, so the compiled library cannot be built here: {why}")
    fresh.mkdir(parents=True)
    N.digest_dir(fresh).mkdir(parents=True)
    verified = _old(fresh, "a")                 # an old build, as built: removed with its record
    verified.write_bytes(b"old build")
    N.record_path(verified).write_text(_sha(b"old build") + "\n")
    changed = _old(fresh, "b")                  # built, then replaced by someone's own file: kept
    changed.write_bytes(b"their own library")
    N.record_path(changed).write_text(_sha(b"the build it replaced") + "\n")
    unrecorded = _old(fresh, "c")               # no record: not known to be this program's: kept
    unrecorded.write_bytes(b"no record")
    target = tmp_path / "elsewhere.bin"         # a link under the name, its target's bytes matching the record: kept
    target.write_bytes(b"linked")
    link = _old(fresh, "d")
    link.symlink_to(target)
    N.record_path(link).write_text(_sha(b"linked") + "\n")

    built = N.build(fresh)

    assert not verified.exists() and not N.record_path(verified).exists()
    assert changed.read_bytes() == b"their own library" and N.record_path(changed).exists()
    assert unrecorded.read_bytes() == b"no record"
    assert link.is_symlink() and N.record_path(link).exists() and target.read_bytes() == b"linked"
    assert built.is_file() and N.recorded_sha256(built) == hashlib.sha256(built.read_bytes()).hexdigest()


def _need_compiler():
    cc, why = N.find_compiler()
    if cc is None:
        pytest.skip(f"no C compiler, so the compiled library cannot be built here: {why}")


def _verified_old(cache, tag="a", body=b"old build"):
    cache.mkdir(parents=True, exist_ok=True)
    N.digest_dir(cache).mkdir(parents=True, exist_ok=True)
    old = _old(cache, tag)
    old.write_bytes(body)
    N.record_path(old).write_text(_sha(body) + "\n")
    return old


def test_without_the_cache_lock_a_build_removes_nothing(fresh, monkeypatch):
    """Removing an old library is safe only under the lock other processes take to put a library and its record in
    place; when the lock cannot be taken the build still goes ahead, but leaves the old libraries alone."""
    _need_compiler()
    import fcntl
    old = _verified_old(fresh)

    def no_lock(fd, op):
        raise OSError(37, "No locks available")
    monkeypatch.setattr(fcntl, "flock", no_lock)

    built = N.build(fresh)

    assert built.is_file()
    assert old.read_bytes() == b"old build" and N.record_path(old).exists()


def test_a_library_replaced_after_its_check_is_not_removed(fresh, monkeypatch):
    """The file whose bytes were checked against the record is the only one removed: one put in its place after the
    check (another writer's file under the same name) stays."""
    _need_compiler()
    import os
    old = _verified_old(fresh)
    real = N.file_sha256

    def check_then_replace(path):
        d = real(path)
        if str(path) == str(old):
            swap = old.with_name(".swap")
            swap.write_bytes(b"put there after the check")
            os.replace(swap, old)
        return d
    monkeypatch.setattr(N, "file_sha256", check_then_replace)

    N.build(fresh)

    assert old.read_bytes() == b"put there after the check"
    assert N.record_path(old).exists()


def test_a_record_that_is_not_a_regular_file_is_not_read(fresh):
    """A FIFO (or anything else not a regular file) at a record's path reads as no record, at once: opening it for
    reading must not wait for a writer, so a build pruning the old libraries never hangs on one."""
    _need_compiler()
    import os
    import threading
    old = _verified_old(fresh)
    rec = N.record_path(old)
    rec.unlink()
    os.mkfifo(rec)
    done = []
    t = threading.Thread(target=lambda: done.append(N.build(fresh)), daemon=True)
    t.start()
    t.join(timeout=30)
    hung = t.is_alive()
    if hung:                                    # let the waiting reader go, so the test leaves nothing behind
        fd = os.open(rec, os.O_WRONLY | os.O_NONBLOCK)
        os.close(fd)
        t.join(timeout=30)
    assert not hung, "the build waited on a FIFO at a record's path"
    assert done and done[0].is_file()
    assert old.read_bytes() == b"old build"     # no record that can be read: kept
    assert N.recorded_sha256(old) is None
