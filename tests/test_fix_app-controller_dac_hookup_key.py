"""The DAC hookup's key carries every condition its checks state [design 12.3]: the analyzer's input wiring (the first
check names it) and the DAC's stated full-scale output (the fourth check gives it in volts). Changing either after a
confirmation withdraws it, and a confirmation sent with the key read before the change is refused.

Demo mode only: a Controller over the simulated analyzer, nothing played to the computer's audio devices."""
import pytest

import dac.native as N
from app.controller import ApiError, Controller
from app.store import Store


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


def _confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


@pytest.mark.parametrize("patch, said, words", [
    ({"path": {"mode": "Unbalanced"}}, "unbalanced inputs: left to IN L+", "the analyzer's inputs' wiring, from balanced to unbalanced"),
    ({"dac": {"fullScaleV": 2.5}}, "(2.5 V RMS at full scale)", "the DAC's stated full-scale output, from not given to 2.5 V"),
])
def test_a_change_to_a_condition_the_dac_checks_state_withdraws_the_confirmation(ctl, patch, said, words):
    ctl.patch_settings({"dac": {"source": "Audio device"}, "path": {"mode": "Balanced"}})
    _confirm(ctl)
    before = ctl.hookup_info()
    assert before["confirmed"] and before["dac"]
    ctl.patch_settings(patch)
    after = ctl.hookup_info()
    assert said in " ".join(after["checks"])                     # the checks now state the new condition ...
    assert not after["confirmed"] and after["key"] != before["key"]   # ... so the old confirmation no longer covers them
    assert words in ctl.log()[-1]["text"]
    with pytest.raises(ApiError) as e:                           # the key read before the change is refused
        ctl.confirm_hookup([True] * len(after["checks"]), by="test", key=before["key"])
    assert e.value.code == "hookup_changed" and words in e.value.message
    ctl.confirm_hookup([True] * len(after["checks"]), by="test", key=after["key"])
    assert ctl.hookup_info()["confirmed"]
