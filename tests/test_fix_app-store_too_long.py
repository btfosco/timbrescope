"""A recording too long for one WAV file (its 32-bit sizes hold at most 4 GiB) is answered 409 too_long with the
plain words app.export gives, both for the download and for the export to a file, never the server's generic 500.

A demo Controller over the simulated analyzer, with a Store and config folder in the test's own temporary folder; the
limit is stubbed so that an ordinary short run counts as too long."""
import time

import pytest

from app import export as XP
from app.controller import ApiError, Controller
from app.store import Store


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Long")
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


def _too_long(frames, list_len):
    raise ValueError(f"The recording is too long for one WAV file: {int(frames)} frames.")


def test_a_recording_too_long_for_a_wav_is_409_too_long(ctl, tmp_path, monkeypatch):
    rid = _run(ctl)
    monkeypatch.setattr(XP, "wav_riff_size", _too_long)
    with pytest.raises(ApiError) as e:
        ctl.run_audio(rid)
    assert (e.value.status, e.value.code) == (409, "too_long")
    assert "too long for one WAV file" in e.value.message
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(ApiError) as e:
        ctl.export_run_audio(rid, path=str(out / "take.wav"))
    assert (e.value.status, e.value.code) == (409, "too_long")
    assert list(out.iterdir()) == []                                    # nothing written
