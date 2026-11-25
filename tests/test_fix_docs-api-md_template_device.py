"""The DAC's audio device (dac.device) belongs to this computer and stays with the project [design 12.2]: a template
keeps the Generator's file (gen.file) but not dac.device, and a project made from that template does not get the
device back. The API guide says the same wherever it speaks of a template. Demo only."""
import re
from pathlib import Path

import pytest

from app.controller import Controller
from app.store import Store

API_MD = Path(__file__).resolve().parent.parent / "docs" / "api.md"
DEVICE = "zq-dac-device-5170"
WAV = "zq-take-2290.wav"


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Holds a device")
    yield c
    c.shutdown()


def test_a_template_keeps_the_generator_file_but_not_the_audio_device(ctl, tmp_path):
    path = str(tmp_path / WAV)
    ctl.patch_settings({"gen": {"signal": "File", "file": path}})
    ctl.settings["dac"]["device"] = DEVICE                 # as chosen on this computer
    ctl.save_template("Mine")
    kept = ctl.store.templates()["Mine"]["settings"]
    assert kept["gen"]["file"] == path                     # the earlier rule stands: a template keeps the file
    assert "device" not in kept.get("dac", {})
    ctl.patch_settings({"gen": {"signal": "Sine", "file": ""}})
    ctl.settings["dac"]["device"] = ""                     # a new project starts from the settings in force: clear both
    ctl.new_project("From the template", template="Mine")
    assert ctl.settings["gen"]["file"] == path             # the template brings the file back
    assert ctl.settings["dac"]["device"] == ""             # but not the device


def test_the_guide_never_says_a_template_keeps_the_audio_device():
    text = " ".join(API_MD.read_text(encoding="utf-8").split())
    text = re.sub(r"`[^`]*`", lambda m: m.group(0).replace(".", "_"), text)   # a dot inside code doesn't end a sentence
    for said in re.findall(r"[^.]*`dac_device`[^.]*\.", text):
        assert not re.search(r"template keeps both\b", said), said
