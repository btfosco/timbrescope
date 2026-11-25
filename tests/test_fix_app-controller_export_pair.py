"""[design F10 step 1, 5]: a WAV and the notes beside it are one export, the serial in both or in neither.

- take.wav and take.wave share the notes' name take.txt: exports to the two, one after the other, with the serial
  asked for one and not the other, never leave a WAV beside notes that aren't its own.
- An export whose files can't be put in place says that what was there before is as it was only when it is: where an
  earlier file couldn't be put back, it says so and where that file is kept.
- A folder at the WAV's name is refused, never moved aside.

A demo Controller over the simulated analyzer, with a Store and config folder in the test's own temporary folder."""
import importlib
import os
from pathlib import Path

import pytest

from app import controller as C
from app import export as XP
from app.controller import ApiError

_PAIR = importlib.import_module("tests.test_fix_qa403-analyzer_export_pair")
_run, ctl = _PAIR._run, _PAIR.ctl                                # (ctl: that module's fixture)


def _pairs_hold(folder: Path) -> None:
    notes = folder / "take.txt"
    for w in (folder / "take.wav", folder / "take.wave"):
        if w.exists():
            assert notes.exists() and XP.wav_notes(w) == notes.read_text(encoding="utf-8"), w.name


@pytest.mark.parametrize("first,second", ((("take.wav", True), ("take.wave", False)),
                                          (("take.wave", False), ("take.wav", True)),
                                          (("take.wav", False), ("take.wave", True))))
def test_exports_to_wav_and_wave_of_one_name_never_leave_a_mismatched_pair(ctl, tmp_path, first, second):
    rid = _run(ctl)
    out = tmp_path / "out"
    out.mkdir()
    ctl.export_run_audio(rid, path=str(out / first[0]), serial=first[1])
    _pairs_hold(out)
    try:
        ctl.export_run_audio(rid, path=str(out / second[0]), serial=second[1])
    except ApiError:
        pass                                                     # refused: the first pair stands
    _pairs_hold(out)


def test_an_earlier_file_that_couldnt_be_put_back_is_said_and_kept(tmp_path, monkeypatch):
    folder = tmp_path / "out"
    folder.mkdir()
    wav, notes = folder / "take.wav", folder / "take.txt"
    wav.write_bytes(b"old wav")
    notes.write_text("old notes", encoding="utf-8")
    stage = folder / ".take.partial"
    stage.mkdir()
    (stage / "take.wav").write_bytes(b"new wav")
    (stage / "take.txt").write_text("new notes", encoding="utf-8")
    real_link, real_replace = os.link, os.replace

    def link(src, dst, *a, **k):
        if Path(dst).name == "take.txt":
            raise PermissionError(13, "refused", str(dst))
        return real_link(src, dst, *a, **k)

    def replace(src, dst, *a, **k):
        s, d = Path(src), Path(dst)
        if s.name == "take.txt" and s.parent == stage:           # the notes can't be put in place
            raise PermissionError(13, "refused", str(dst))
        if s.name == "take.wav.was":                              # and the earlier WAV can't be put back
            raise PermissionError(13, "refused", str(dst))
        return real_replace(src, dst, *a, **k)
    monkeypatch.setattr(C.os, "link", link)
    monkeypatch.setattr(C.os, "replace", replace)
    with pytest.raises(ApiError) as e:
        C._publish_pair([(stage / "take.wav", wav), (stage / "take.txt", notes)], {wav, notes})
    msg = e.value.message
    assert "as it was" not in msg, msg
    kept = stage / "take.wav.was"
    assert kept.exists() and kept.read_bytes() == b"old wav"
    assert str(kept) in msg or kept.name in msg, msg
    assert notes.read_text(encoding="utf-8") == "old notes"


def test_a_folder_at_the_wav_s_name_is_refused_and_left_as_it_is(ctl, tmp_path):
    rid = _run(ctl)
    out = tmp_path / "out"
    (out / "take.wav").mkdir(parents=True)
    (out / "take.wav" / "inside").write_text("mine", encoding="utf-8")
    with pytest.raises(ApiError):
        ctl.export_run_audio(rid, path=str(out / "take.wav"))
    assert (out / "take.wav").is_dir() and (out / "take.wav" / "inside").read_text(encoding="utf-8") == "mine"
    assert sorted(p.name for p in out.iterdir()) == ["take.wav"]
