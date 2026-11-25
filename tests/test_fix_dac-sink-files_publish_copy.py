"""The copy that gives a staged test file its set's name where the file system has no hard links (dac.sink.files
_publish): a copy that fails part way leaves no file under that name, so the same name can be written again, and a file
that was already there under that name is never removed. The checks are the program's own [design 4.3]."""
import errno
import os

import pytest

from dac.errors import Refused
from dac.sink import files as FS


def _no_links(*_a, **_k):
    raise OSError(errno.EPERM, "no hard links on this file system")


def _staged(folder, data=b"0123456789" * 1000):
    p = folder / (FS._STAGE_PREFIX + "x.part")
    p.write_bytes(data)
    return p, data


def test_a_copy_that_fails_part_way_leaves_nothing_under_the_name_and_the_name_can_be_written_again(tmp_path,
                                                                                                   monkeypatch):
    monkeypatch.setattr(FS.os, "link", _no_links)
    path = tmp_path / "0001-sine.wav"
    real = FS.shutil.copyfileobj

    def half_then_fail(src, dst, *a, **k):
        dst.write(src.read(100))
        raise OSError(errno.ENOSPC, "no space left on device")

    staged, _ = _staged(tmp_path)
    monkeypatch.setattr(FS.shutil, "copyfileobj", half_then_fail)
    with pytest.raises(OSError):
        FS._publish(staged, path)
    assert not os.path.lexists(path)            # no truncated file under the set's name
    assert not os.path.lexists(staged)

    monkeypatch.setattr(FS.shutil, "copyfileobj", real)
    staged, data = _staged(tmp_path)
    FS._publish(staged, path)                   # the same name again
    assert path.read_bytes() == data


def test_a_file_already_under_the_name_is_refused_and_kept_when_the_copy_is_the_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(FS.os, "link", _no_links)
    path = tmp_path / "0001-sine.wav"
    path.write_bytes(b"someone's own file")
    staged, _ = _staged(tmp_path)
    with pytest.raises(Refused):
        FS._publish(staged, path)
    assert path.read_bytes() == b"someone's own file"
    assert not os.path.lexists(staged)
