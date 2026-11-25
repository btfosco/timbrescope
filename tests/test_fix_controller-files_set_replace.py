"""Writing a test-file set over an earlier one [design 4.3; docs/api.md, Test files]: nothing of anyone else's is
removed or written over, and the earlier set is not lost to a write that fails.

- A new set that fails part way leaves the earlier set as it was, its manifest and files, and none of the new files.
- A file moved aside and put back never goes over a file that took its name meanwhile.
- A file of the new set removed because its manifest entry couldn't be written is removed only while it is still the
  file this write made, never one put under its name since.
- Two processes writing into one folder take turns.

Test sets only, in the test's own temporary folder."""
import os
import subprocess
import sys
import time

import pytest

from dac import model as M
from dac.files.manifest import MANIFEST_NAME, Manifest, file_digest
from dac.sink import files as FS

T20 = ("t20", M.spec("sine", 48000, bits=24, freq=997.0, level=-20.0, seed=9), 0.05, "one")
T60 = ("t60", M.spec("sine", 48000, bits=24, freq=997.0, level=-60.0, seed=9), 0.05, "one")
ZERO = ("zero", M.spec("zero", 48000, bits=24, seed=9), 0.05, "one")
T40 = ("t40", M.spec("sine", 48000, bits=24, freq=997.0, level=-40.0, seed=9), 0.05, "one")


def _snapshot(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir() if not p.name.startswith(".")}


def test_a_new_set_that_fails_part_way_leaves_the_earlier_set_whole(tmp_path, monkeypatch):
    folder = tmp_path / "set"
    FS.write_set(folder, [T20, T60], "wav")
    before = _snapshot(folder)
    real = FS._WAV.write_wav
    calls = []

    def fails_on_the_second(*a, **k):
        calls.append(1)
        if len(calls) == 2:
            raise OSError(28, "No space left on device")
        return real(*a, **k)
    monkeypatch.setattr(FS._WAV, "write_wav", fails_on_the_second)
    with pytest.raises(OSError):
        FS.write_set(folder, [ZERO, T40], "wav")
    assert _snapshot(folder) == before
    assert Manifest.read(folder).order() == [1, 2]
    assert not [p for p in folder.iterdir() if p.name.startswith(".")]      # nothing staged left behind


def test_a_file_put_back_never_goes_over_one_that_took_its_name(tmp_path, monkeypatch):
    staged = tmp_path / "aside.wav"
    staged.write_bytes(b"the set's file")
    path = tmp_path / "0001-t20.wav"
    path.write_bytes(b"someone's own")
    real = os.path.lexists
    # the name found free, then taken before the file is put back: what a check before the move can't see
    monkeypatch.setattr(FS.os.path, "lexists", lambda p: False if os.fspath(p) == os.fspath(path) else real(p))
    FS._put_back(staged, path)
    monkeypatch.setattr(FS.os.path, "lexists", real)
    assert path.read_bytes() == b"someone's own"
    assert staged.read_bytes() == b"the set's file"                       # kept where it was moved, not lost


def test_a_file_whose_entry_failed_is_removed_only_while_it_is_this_writes(tmp_path, monkeypatch):
    folder = tmp_path / "set"
    real = Manifest.write

    def swapped_then_fails(self, where):
        if not self.files:
            return real(self, where)
        p = folder / self.files[-1].path
        other = folder / "someone.tmp"
        other.write_bytes(b"someone's own")
        os.replace(other, p)                                # put under the new file's name after it was published
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(Manifest, "write", swapped_then_fails)
    with pytest.raises(OSError):
        FS.write_set(folder, [T20], "wav")
    monkeypatch.setattr(Manifest, "write", real)
    assert (folder / "0001-t20.wav").read_bytes() == b"someone's own"


HOLD = """
import sys, time
from dac.sink import files as FS
with FS.folder_lock(sys.argv[1]):
    print("held", flush=True)
    time.sleep(float(sys.argv[2]))
    open(sys.argv[3], "w").write(repr(time.time()))
"""


def test_two_processes_writing_one_folder_take_turns(tmp_path):
    folder = tmp_path / "set"
    folder.mkdir()
    done = tmp_path / "released"
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([os.getcwd()] + sys.path))
    p = subprocess.Popen([sys.executable, "-c", HOLD, str(folder), "1.0", str(done)], stdout=subprocess.PIPE,
                         text=True, env=env, cwd=os.getcwd())
    try:
        assert p.stdout.readline().strip() == "held"
        FS.write_set(folder, [T20], "wav")
        wrote = time.time()
    finally:
        p.wait(30)
    assert done.is_file(), "the other process had not finished when this one wrote"
    assert float(done.read_text()) <= wrote
    man = Manifest.read(folder)
    assert [f.path for f in man.files] == ["0001-t20.wav"]
    assert file_digest(folder / "0001-t20.wav") == man.files[0].file_digest
    assert (folder / MANIFEST_NAME).is_file()
