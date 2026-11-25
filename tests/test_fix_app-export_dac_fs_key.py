"""The DAC hookup's key changes with every change of the DAC's stated full-scale output (docs/api.md, the DAC's hookup:
changing dac.fullScaleV makes the confirmation lapse; [design 12.3]): two stated outputs whose checks read differently
(2 V and 2.01 V) never share a key, so a confirmation of one never covers the other, and a confirmation sent with the
key read before the change is refused.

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


def test_two_stated_outputs_the_checks_show_differently_never_share_a_key(ctl):
    ctl.patch_settings({"dac": {"source": "Audio device", "fullScaleV": 2.004999}})
    assert ctl.settings["dac"]["fullScaleV"] == 2.004999
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    before = ctl.hookup_info()
    assert before["confirmed"] and "(2 V RMS at full scale)" in " ".join(before["checks"])
    ctl.patch_settings({"dac": {"fullScaleV": 2.005001}})
    after = ctl.hookup_info()
    assert "(2.01 V RMS at full scale)" in " ".join(after["checks"])
    assert not after["confirmed"] and after["key"] != before["key"]
    with pytest.raises(ApiError) as e:
        ctl.confirm_hookup([True] * len(after["checks"]), by="test", key=before["key"])
    assert e.value.code == "hookup_changed" and "from 2 V to 2.01 V" in e.value.message
