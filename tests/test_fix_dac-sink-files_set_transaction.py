"""Writing a test-file set over an earlier one [design 4.3; docs/api.md, Test files]: nothing of anyone else's is
removed or written over, even when it changes after the folder was checked, and two sets written into one folder at
once leave one set whose manifest lists every file of it.

- A file of the earlier set changed after the check: the change is kept and the write refused, the earlier set whole.
- A file of someone else's that appears under a new file's name after the check: kept, and the write refused.
- Two sets written into one folder at the same time (two exports): one after the other, never interleaved."""
import threading
import time

import pytest

from dac import model as M
from dac.files.manifest import MANIFEST_NAME, Manifest, file_digest
from dac.sink import files as FS

T20 = ("t20", M.spec("sine", 48000, bits=24, freq=997.0, level=-20.0, seed=9), 0.05, "one")
T60 = ("t60", M.spec("sine", 48000, bits=24, freq=997.0, level=-60.0, seed=9), 0.05, "one")
ZERO = ("zero", M.spec("zero", 48000, bits=24, seed=9), 0.05, "one")
T40 = ("t40", M.spec("sine", 48000, bits=24, freq=997.0, level=-40.0, seed=9), 0.05, "one")


def _consistent(folder):
    """The folder holds exactly the set its manifest lists: every listed file there with its recorded bytes, no file
    of the set's own form unlisted, every number once."""
    man = Manifest.read(folder)
    listed = {f.path for f in man.files}
    own = {p.name for p in folder.iterdir() if FS._OWN_NAME.fullmatch(p.name)}
    assert own == listed
    assert len({f.number for f in man.files}) == len(man.files)
    for f in man.files:
        assert file_digest(folder / f.path) == f.file_digest
    return man


def test_a_file_of_the_earlier_set_changed_after_the_check_is_kept(tmp_path, monkeypatch):
    folder = tmp_path / "set"
    FS.write_set(folder, [T20, T60], "wav")
    real = FS.earlier_set
    changed = folder / "0002-t60.wav"

    def checked_then_changed(f):
        man = real(f)
        changed.write_bytes(b"the person's own edit")      # after the check, before anything is removed
        return man
    monkeypatch.setattr(FS, "earlier_set", checked_then_changed)
    with pytest.raises(FS.Refused) as e:
        FS.write_set(folder, [ZERO], "wav")
    assert e.value.code == FS.IN_THE_WAY
    assert changed.read_bytes() == b"the person's own edit"
    assert (folder / "0001-t20.wav").is_file() and (folder / MANIFEST_NAME).is_file()
    assert Manifest.read(folder).order() == [1, 2]
    assert not [p for p in folder.iterdir() if p.name.startswith(".")]     # nothing staged left behind


def test_a_file_that_appears_under_a_new_name_after_the_check_is_not_written_over(tmp_path, monkeypatch):
    folder = tmp_path / "set"
    real = FS.FileSink._path_for

    def checked_then_taken(self, number, name, ext):
        p = real(self, number, name, ext)
        p.write_bytes(b"someone's own")                    # after the name was found free, before the file is written
        return p
    monkeypatch.setattr(FS.FileSink, "_path_for", checked_then_taken)
    with pytest.raises(FS.Refused) as e:
        FS.write_set(folder, [T20], "wav")
    assert e.value.code == FS.IN_THE_WAY
    assert (folder / "0001-t20.wav").read_bytes() == b"someone's own"
    assert not [p for p in folder.iterdir() if p.name.startswith(".")]


def test_two_sets_written_into_one_folder_at_once_leave_one_whole_set(tmp_path, monkeypatch):
    folder = tmp_path / "set"
    real = FS._WAV.write_wav

    def slow(*a, **k):                                     # each file takes a while, so the two writers overlap
        time.sleep(0.05)
        return real(*a, **k)
    monkeypatch.setattr(FS._WAV, "write_wav", slow)
    errors = []

    def export(plans):
        try:
            FS.write_set(folder, plans, "wav")
        except Exception as e:                             # noqa: BLE001  any failure is the test's
            errors.append(e)
    a = threading.Thread(target=export, args=([T20, T60, ZERO],))
    b = threading.Thread(target=export, args=([T40, T60, T20],))
    a.start()
    time.sleep(0.01)
    b.start()
    a.join()
    b.join()
    assert errors == []
    man = _consistent(folder)
    assert len(man.files) == 3
