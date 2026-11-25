"""[design F10 step 1, 5]: the serial number goes into an export only when asked, each time, and a WAV and the notes
beside it are one export: both carry the serial or neither does. A notes file that can't be written leaves the pair
that was there as it was, and two exports to one name at once never leave one's WAV beside the other's notes.

A demo Controller over the simulated analyzer, with a Store and config folder in the test's own temporary folder."""
import threading
import time
from pathlib import Path

import pytest

from app.controller import ApiError, Controller
from app.store import Store

SERIAL = "FAKE_0001"                          # the simulated analyzer's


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


def _serials(wav: Path):
    """(the WAV names the serial, its notes do)."""
    return SERIAL.encode() in wav.read_bytes(), SERIAL in wav.with_suffix(".txt").read_text(encoding="utf-8")


def test_notes_that_cant_be_written_leave_the_earlier_pair_as_it_was(ctl, tmp_path, monkeypatch):
    rid = _run(ctl)
    wav = tmp_path / "out" / "take.wav"
    wav.parent.mkdir()
    ctl.export_run_audio(rid, path=str(wav), serial=True)
    before = (wav.read_bytes(), wav.with_suffix(".txt").read_bytes())
    assert _serials(wav) == (True, True)
    real = Path.write_text

    def refuse(self, *a, **k):
        if self.suffix == ".txt":
            raise PermissionError("read-only")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "write_text", refuse)
    with pytest.raises(ApiError) as e:
        ctl.export_run_audio(rid, path=str(wav))                 # without the serial this time
    assert "take.txt" in e.value.message
    assert (wav.read_bytes(), wav.with_suffix(".txt").read_bytes()) == before
    assert sorted(p.name for p in wav.parent.iterdir()) == ["take.txt", "take.wav"]   # nothing left half made


def test_two_exports_to_one_name_at_once_leave_one_whole_pair(ctl, tmp_path, monkeypatch):
    rid = _run(ctl)
    wav = tmp_path / "out" / "take.wav"
    wav.parent.mkdir()
    main = threading.get_ident()
    other: dict = {}

    def anonymous():
        try:
            other["out"] = ctl.export_run_audio(rid, path=str(wav))
        except Exception as ex:                                  # noqa: BLE001
            other["error"] = ex
    second = threading.Thread(target=anonymous)
    real = Path.write_text

    def between(self, *a, **k):
        # the first export (with the serial), about to write its notes: the second (without) goes now, and is given
        # two seconds to finish
        if self.suffix == ".txt" and threading.get_ident() == main and not second.is_alive() and "out" not in other:
            second.start()
            second.join(2.0)
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "write_text", between)
    ctl.export_run_audio(rid, path=str(wav), serial=True)
    second.join(10.0)
    assert not second.is_alive() and "error" not in other, other
    named = _serials(wav)
    assert named[0] == named[1], named                           # one export's WAV and its own notes
    assert sorted(p.name for p in wav.parent.iterdir()) == ["take.txt", "take.wav"]
