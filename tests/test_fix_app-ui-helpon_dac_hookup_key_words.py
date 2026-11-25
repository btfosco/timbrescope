"""The DAC hookup's help names everything whose change withdraws the confirmation. The key holds the route, the
device, the format family and the output wiring [design 12.3], and also the analyzer's input wiring and the DAC's
stated full-scale output, since the checks state both (the program's own rule): the help says so.

Demo mode only: a Controller over the simulated analyzer, nothing played to the computer's audio devices."""
import json
from pathlib import Path

import pytest

import dac.native as N
from app.controller import Controller
from app.store import Store

ROOT = Path(__file__).resolve().parents[1]
HELP = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))


def _hookup_help() -> str:
    return " ".join(HELP["topics"]["dac_hookup"]["paras"])


def test_the_dac_hookup_help_names_every_part_of_the_key():
    text = _hookup_help()
    for words in ("the route", "the device", "PCM or DSD", "the DAC’s output wiring",
                  "the analyzer’s input wiring", "the DAC’s stated full-scale output"):
        assert words in text, (words, text)


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("DAC")
    c.connect()
    yield c
    c.shutdown()


@pytest.mark.parametrize("patch", [{"path": {"mode": "Unbalanced"}}, {"dac": {"fullScaleV": 2.5}}])
def test_the_key_still_changes_with_the_inputs_wiring_and_the_stated_output(ctl, patch):
    ctl.patch_settings({"dac": {"source": "Audio device"}, "path": {"mode": "Balanced"}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    before = ctl.hookup_info()
    assert before["confirmed"] and before["dac"]
    ctl.patch_settings(patch)
    after = ctl.hookup_info()
    assert not after["confirmed"] and after["key"] != before["key"]
