"""[design F10 step 1, 5] and docs/api.md (a run's recording): an export writes over only an earlier export of its own.
A text file beside the WAV is written over only when it is word for word the notes the WAV beside it carries; a link
in either place is never written through or replaced; the default destination's WAV is written over only when it is
an export's; and a file that appears under either name while the pair is written is left as it is.

A demo Controller over the simulated analyzer, with a Store and config folder in the test's own temporary folder."""
import os
import time
from pathlib import Path

import pytest

from app import export as XP
from app.controller import ApiError, Controller
from app.store import Store


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Export")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    yield c
    c.shutdown()


@pytest.fixture
def rid(ctl):
    ctl.patch_settings({"thd": {"fft": 8192, "avg": 2, "level": -6.0}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    job = ctl.run("thd")
    end = time.monotonic() + 30
    while time.monotonic() < end:
        j = ctl.job_info(job["id"])
        if j["state"] in ("done", "failed", "cancelled"):
            assert j["state"] == "done", j
            return j["runIds"][0]
        time.sleep(0.01)
    raise AssertionError(ctl.job_info(job["id"]))


def _refused(ctl, rid, code, **kw):
    with pytest.raises(ApiError) as e:
        ctl.export_run_audio(rid, **kw)
    assert e.value.status == 409 and e.value.code == code, (e.value.status, e.value.code, e.value.message)
    return e.value


def test_a_notebook_that_starts_like_the_notes_is_not_written_over(ctl, rid, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    mine = out / "mix.txt"
    mine.write_text(f"{XP.K_VOLTS}: what I set the scope to\nand the rest of my own notebook\n")
    _refused(ctl, rid, "notes_in_the_way", path=str(out / "mix.wav"))
    assert mine.read_text().endswith("my own notebook\n") and not (out / "mix.wav").exists()


@pytest.mark.parametrize("edit", ["appended", "changed"])
def test_an_earlier_exports_notes_edited_by_hand_are_not_written_over(ctl, rid, tmp_path, edit):
    out = tmp_path / "out"
    out.mkdir()
    wav = out / "take.wav"
    ctl.export_run_audio(rid, path=str(wav))
    side = wav.with_suffix(".txt")
    text = side.read_text(encoding="utf-8")
    text = text + "my remark: the left channel was the long lead\n" if edit == "appended" else \
        text.replace(f"{XP.K_RATE}: 48000 Hz", f"{XP.K_RATE}: 48000 Hz (checked)")
    side.write_text(text, encoding="utf-8")
    before = wav.read_bytes()
    _refused(ctl, rid, "notes_in_the_way", path=str(wav), scale="range")
    assert side.read_text(encoding="utf-8") == text and wav.read_bytes() == before


def test_notes_left_without_their_wav_are_not_written_over(ctl, rid, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    wav = out / "take.wav"
    ctl.export_run_audio(rid, path=str(wav))
    wav.unlink()
    text = wav.with_suffix(".txt").read_text(encoding="utf-8")
    _refused(ctl, rid, "notes_in_the_way", path=str(wav))
    assert wav.with_suffix(".txt").read_text(encoding="utf-8") == text and not wav.exists()


def test_a_link_where_the_notes_go_is_left_as_it_is(ctl, rid, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    dangling = out / "take.txt"
    os.symlink(tmp_path / "nowhere" / "mine.txt", dangling)
    _refused(ctl, rid, "notes_in_the_way", path=str(out / "take.wav"))
    assert dangling.is_symlink() and os.readlink(dangling) == str(tmp_path / "nowhere" / "mine.txt")
    assert not (out / "take.wav").exists() and not (tmp_path / "nowhere").exists()
    # a link to an export's own notes elsewhere: still a link, not a file of this export's
    ctl.export_run_audio(rid, path=str(tmp_path / "elsewhere.wav"))
    target = tmp_path / "elsewhere.txt"
    was = target.read_bytes()
    os.symlink(target, out / "two.txt")
    os.symlink(tmp_path / "elsewhere.wav", out / "two.wav")
    _refused(ctl, rid, "notes_in_the_way", path=str(out / "two.wav"), scale="range")
    assert (out / "two.txt").is_symlink() and (out / "two.wav").is_symlink() and target.read_bytes() == was


def test_the_default_destination_writes_over_only_an_earlier_export(ctl, rid):
    first = ctl.export_run_audio(rid)
    again = ctl.export_run_audio(rid)                       # an earlier export of its own: written over
    assert again["path"] == first["path"]
    wav, side = Path(first["path"]), Path(first["notesPath"])
    side.unlink()
    wav.write_bytes(b"RIFF\x04\x00\x00\x00WAVE")             # a WAV of someone's own under that name
    _refused(ctl, rid, "wav_in_the_way")
    assert wav.read_bytes() == b"RIFF\x04\x00\x00\x00WAVE" and not side.exists()
    wav.unlink()
    target = wav.with_name("kept.wav")
    target.write_bytes(b"mine")
    os.symlink(target, wav)                                  # a link there: neither replaced nor written through
    _refused(ctl, rid, "wav_in_the_way")
    assert wav.is_symlink() and target.read_bytes() == b"mine" and not side.exists()


def test_a_file_that_appears_while_the_pair_is_written_is_left_as_it_is(ctl, rid, tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    wav = out / "take.wav"
    real = Path.write_text

    def meanwhile(self, *a, **k):
        if self.suffix == ".txt" and not wav.exists():
            wav.write_bytes(b"someone else's")                # another program, after the names were checked
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "write_text", meanwhile)
    with pytest.raises(ApiError):
        ctl.export_run_audio(rid, path=str(wav))
    assert wav.read_bytes() == b"someone else's" and not wav.with_suffix(".txt").exists()
    assert sorted(p.name for p in out.iterdir()) == ["take.wav"]
