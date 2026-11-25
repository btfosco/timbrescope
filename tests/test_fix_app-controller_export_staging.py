"""An audio export writes its WAV and notes beside their names before putting them in place. The files it writes
first, and what it moves aside, never take a name another file already has: a file of someone's own whose name
happens to be the one a staging or set-aside file would have had is left as it was. A folder at the WAV's name is
refused before anything is written or moved (the program's own way).

A demo Controller over the simulated analyzer, with a Store and config folder in the test's own temporary folder."""
import os
import threading
import time
from pathlib import Path

import pytest

from app.controller import ApiError, Controller, _publish_pair
from app.store import Store


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Export")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    yield c
    c.shutdown()


def _run(c):
    c.patch_settings({"thd": {"fft": 8192, "avg": 2, "level": -6.0}})
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
    job = c.run("thd")
    end = time.monotonic() + 30
    while time.monotonic() < end:
        j = c.job_info(job["id"])
        if j["state"] in ("done", "failed", "cancelled"):
            assert j["state"] == "done", j
            return j["runIds"][0]
        time.sleep(0.01)
    raise AssertionError(c.job_info(job["id"]))


def test_staging_and_set_aside_names_never_overwrite_other_files(ctl, tmp_path):
    rid = _run(ctl)
    out = tmp_path / "out"
    out.mkdir()
    wav = out / "take.wav"
    ctl.export_run_audio(rid, path=str(wav))                  # an earlier pair, to be set aside and replaced
    tag = f"{os.getpid()}-{threading.get_ident()}"
    # the names the export used to write to first, and to set the earlier pair aside under
    sentinels = {}
    for stem, suffix in (("take", ".wav"), ("take", ".txt")):
        tmp = out / f".{stem}.{tag}.partial{suffix}"
        sentinels[tmp] = b"someone's own " + tmp.name.encode()
        sentinels[out / (tmp.name + ".was")] = b"someone's own " + tmp.name.encode() + b".was"
    for f, data in sentinels.items():
        f.write_bytes(data)
    ctl.export_run_audio(rid, path=str(wav))
    for f, data in sentinels.items():
        assert f.exists(), f"{f.name} was removed"
        assert f.read_bytes() == data, f"{f.name} was written over"
    assert sorted(p.name for p in out.iterdir()) == sorted(["take.wav", "take.txt"] + [f.name for f in sentinels])


def test_a_folder_at_the_wav_name_is_refused_and_left_where_it_is(ctl, tmp_path):
    rid = _run(ctl)
    out = tmp_path / "out"
    folder = out / "clip.wav"
    folder.mkdir(parents=True)
    (folder / "inside.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(ApiError) as e:
        ctl.export_run_audio(rid, path=str(folder))
    assert (e.value.status, e.value.code) == (400, "bad_path")
    assert folder.is_dir()
    assert (folder / "inside.txt").read_text(encoding="utf-8") == "mine"
    assert sorted(p.name for p in out.iterdir()) == ["clip.wav"]     # no notes, nothing set aside


def test_a_folder_at_the_notes_name_is_400_bad_path_and_left_where_it_is(ctl, tmp_path):
    rid = _run(ctl)
    out = tmp_path / "out"
    folder = out / "clip.txt"
    folder.mkdir(parents=True)
    (folder / "inside.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(ApiError) as e:
        ctl.export_run_audio(rid, path=str(out / "clip.wav"))
    assert (e.value.status, e.value.code) == (400, "bad_path")
    assert (folder / "inside.txt").read_text(encoding="utf-8") == "mine"
    assert sorted(p.name for p in out.iterdir()) == ["clip.txt"]


def test_a_folder_at_the_default_wav_name_is_400_bad_path(ctl):
    rid = _run(ctl)
    first = ctl.export_run_audio(rid)                         # the name the recordings folder gives it
    wav = Path(first["path"])
    wav.unlink()
    Path(first["notesPath"]).unlink()
    wav.mkdir()
    (wav / "inside.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(ApiError) as e:
        ctl.export_run_audio(rid)
    assert (e.value.status, e.value.code) == (400, "bad_path")
    assert (wav / "inside.txt").read_text(encoding="utf-8") == "mine"


def test_a_file_that_became_a_folder_before_publication_is_never_moved_aside(tmp_path):
    # the names were checked while a file stood at the WAV's name (present); a folder is there by the time the pair
    # is put in place
    out = tmp_path / "out"
    stage = out / ".take.x.partial"
    stage.mkdir(parents=True)
    final = out / "take.wav"
    final.mkdir()
    (final / "inside.txt").write_text("mine", encoding="utf-8")
    tmp = stage / "take.wav"
    tmp.write_bytes(b"new")
    with pytest.raises(ApiError) as e:
        _publish_pair([(tmp, final)], {final})
    assert (e.value.status, e.value.code) == (400, "bad_path")
    assert final.is_dir() and (final / "inside.txt").read_text(encoding="utf-8") == "mine"
    assert list(stage.iterdir()) == []                        # nothing of it left in the export's own folder
