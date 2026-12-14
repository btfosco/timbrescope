"""A report is made to be shared, and its settings line, on by default, gave a Generator run played from a file with
the file's whole path on this computer (its folders, the user's name among them). It names the signal, File, and the
file by its name alone, as a setup or recipe written out to share leaves the path out (the program's own rule). Demo only."""
import struct

import numpy as np
import pytest

pytest.importorskip("matplotlib")

from matplotlib.text import Text                                   # noqa: E402

from app import report as RP                                        # noqa: E402
from app.controller import Controller                               # noqa: E402
from app.store import Store                                         # noqa: E402
from qa403.fake import FakeAnalyzer                                 # noqa: E402

BY = "the report tests"
FOLDER = "sentinelfolder-q7x"


def _mono_wav(path, x, fs=48000):
    d = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
    path.write_bytes(b"RIFF" + struct.pack("<I", 36 + len(d)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, fs, fs * 2, 2, 16)
                     + b"data" + struct.pack("<I", len(d)) + d)
    return str(path)


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False,
                   fake_factory=lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}))
    c.new_project("Report tests", {"dut": "device", "device": "A line stage"})
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    yield c
    c.shutdown()


def test_a_file_run_s_settings_name_the_signal_and_the_file_but_not_where_it_lies(ctl, tmp_path, monkeypatch):
    where = tmp_path / FOLDER
    where.mkdir()
    path = _mono_wav(where / "tone.wav", 0.5 * np.sin(2 * np.pi * 440 * np.arange(48000) / 48000))
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by=BY)
    ctl.patch_settings({"gen": {"signal": "File", "file": path, "duration": 1.0, "fft": 8192, "level": -20.0}})
    rid = ctl.wait_job(ctl.run("gen")["id"], 180)["runIds"][-1]

    line = RP._settings_text(ctl.run_record(rid), "gen")
    assert "Waveform File" in line and "File tone.wav" in line
    assert FOLDER not in line and str(tmp_path) not in line

    texts = []
    save = RP._Book.save

    def keep(book, fig):
        if not book.dry:
            texts.extend(t.get_text() for t in fig.findobj(Text))          # the page's and its graphs' alike
        save(book, fig)
    monkeypatch.setattr(RP._Book, "save", keep)
    RP.make_report(ctl, "pdf", run_ids=[rid])                     # settings on, as by default
    page = "\n".join(texts)
    assert "Waveform\nA WAVE file" in page and "tone.wav" in page      # (the setup's record: a setting a row, its value beside it, as the panel names it)
    assert FOLDER not in page


def test_a_file_named_by_a_windows_path_or_by_its_name_alone_is_given_by_its_name():
    for v in ("C:\\Users\\someone\\Music\\take 1.wav", "~/Music/take 1.wav", "take 1.wav"):
        assert RP._file_name(v) == "take 1.wav"
