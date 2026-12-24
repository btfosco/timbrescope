"""The setups topic says what an exported setup leaves out: the unit's identity, and what belongs to this computer
(the DAC's playback device, and the Generator's file where it is a path here)
[design 12.2; Controller.setup, SETUP_SKIP]."""
import copy
import json
import threading
from pathlib import Path
from types import SimpleNamespace

from app import settings as ST
from app.controller import Controller

ROOT = Path(__file__).resolve().parents[1]
HELP = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))


def _setup_text() -> str:
    return " ".join(HELP["topics"]["project_setup"]["paras"])


def _exported(local: bool) -> dict:
    s = copy.deepcopy(ST.defaults())
    s["dac"]["device"] = "Some USB DAC"
    s["gen"]["file"] = "/Volumes/Work/tone.wav"
    fake = SimpleNamespace(lock=threading.Lock(), settings=s, SETUP_SKIP=Controller.SETUP_SKIP,
                           _local_file=Controller._local_file, _as_before_run=lambda x: x, _noise_limit_level=lambda: True)
    return Controller.setup(fake, local=local)["settings"]


def test_an_exported_setup_leaves_out_the_dac_device_and_a_local_generator_file():
    out = _exported(local=False)
    assert "device" not in out["dac"]
    assert "file" not in out["gen"]
    tpl = _exported(local=True)                  # a template, kept on this computer, keeps the file
    assert "device" not in tpl["dac"] and tpl["gen"]["file"] == "/Volumes/Work/tone.wav"


def test_the_help_says_what_belongs_to_this_computer_is_left_out():
    text = _setup_text()
    assert "Playback device" in text, text
    assert "Generator’s file" in text, text


def test_the_help_says_the_device_s_details_are_not_in_the_file():
    """(0.56.0) the whole Project page is left out, the unit's identity with it."""
    text = _setup_text()
    assert "does not contain the settings of the Project page, such as the DUT name" in text
    for k in ("name", "serial", "operator", "notes"):
        assert ("session", k) in Controller.SETUP_SKIP
