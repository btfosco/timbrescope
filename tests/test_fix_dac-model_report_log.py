"""The report's optional project log (docs/api.md, the report's sections): what the program wrote into the log itself
is printed without what belongs to this computer. A Continue that named no one, recorded under the name this
computer's user signs in under, says so without that name; a file written somewhere names the file, not its folder.
What the person typed (a Continue's answer) is printed as typed. Older log lines are printed so too. Demo only."""
import getpass
import re

import pytest

pytest.importorskip("matplotlib")

from app import report as RP                                        # noqa: E402
from app.controller import Controller                               # noqa: E402
from app.store import Store                                         # noqa: E402
from tests.test_report import amp, confirm, pages, through          # noqa: E402

LOGIN = "zqlogin7731"
FOLDER = "zq-private-folder-5521"


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False, fake_factory=amp)
    c.new_project("Report log", {"dut": "device", "device": "An amplifier", "load": 8.0, "rated": 6.0})
    c.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "xtalk": "Off", "range": 24}})
    c.connect()
    yield c
    c.shutdown()


def test_the_log_page_leaves_out_the_login_and_the_folders(ctl, monkeypatch, tmp_path):
    confirm(ctl)
    rid = through(ctl, ctl.run("thd"))["runIds"][-1]
    monkeypatch.setattr(getpass, "getuser", lambda: LOGIN)
    who, how = ctl._continued_by(None)
    assert who == LOGIN and how.startswith("this computer's user")
    # the line a Continue that named no one writes (continue_job's words), with an answer the person typed
    ctl._log("job", f"Continued by {who} ({how}): Connect the load. Noted: 230 V", by=who)
    dest = tmp_path / FOLDER / "my take"
    out = ctl.export_run_audio(rid, str(dest))
    assert FOLDER in " ".join(e["text"] for e in ctl.session.data["log"])
    _, got = pages(monkeypatch, ctl, "pdf", [rid], sections={"log": True})
    text = " ".join(" ".join(t[2] for texts, _ in got for t in texts).split())
    assert "Project log" in text
    assert LOGIN not in text and FOLDER not in text and str(tmp_path) not in text, text[-2000:]
    assert "Continued by this computer's user" in text and "Connect the load." in text and "Noted: 230 V" in text
    assert re.search(r"recording \(main, [\d.]+ s\) written to …/my take\.wav", text), text[-2000:]
    assert out["path"].endswith("my take.wav")


def test_a_log_line_the_person_typed_is_printed_as_typed():
    e = {"at": "2026-11-24T10:00:00", "kind": "job", "text": "Continued by Sam (at the bench): Swap the leads. "
                                                             "Noted: files in /Volumes/bench/a b"}
    assert RP._log_line(e).endswith(e["text"])
