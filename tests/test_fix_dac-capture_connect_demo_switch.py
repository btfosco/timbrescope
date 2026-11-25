"""Connect that turns demo mode on or off does what the same switch on the Analyzer page does [design 4.1; docs/api.md,
the held DAC]: the DAC held in demo (the simulated analyzer's source) is let go of before the new connection is tried,
so a real analyzer that is not found leaves no demo stream reported as held; and the restore records waiting for a
device are tried for the devices now attached.

Demo mode only: the real analyzer is never opened (the driver stands in for it and is not found)."""
import pytest

import app.controller as C
import dac.native as N
from qa403 import AnalyzerNotFound
from tests.test_dac_controller import ctl, digital  # noqa: F401  (ctl: the fixture)


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def no_real_analyzer(monkeypatch):
    """The real analyzer is not found: a driver made without a transport refuses at once, nothing opened."""
    real = C.QA403

    def made(*a, **kw):
        if not a and "transport" not in kw:
            raise AnalyzerNotFound("No QA403 found (the test's stand-in).")
        return real(*a, **kw)
    monkeypatch.setattr(C, "QA403", made)


def _hold(ctl):
    digital(ctl)
    with ctl.lock:
        stream = ctl._dac_hold(ctl.settings)
    assert stream is not None and ctl.dac_info()["open"]
    return stream


def test_connect_out_of_demo_lets_go_of_the_held_simulated_dac_though_the_analyzer_is_not_found(ctl, no_real_analyzer):
    stream = _hold(ctl)
    with pytest.raises(C.ApiError) as e:
        ctl.connect(demo=False)
    assert e.value.code == "analyzer_not_found"
    assert ctl._dac_held is None, "the demo's DAC is still held after demo mode was switched off"
    assert getattr(stream, "closed", False)
    info = ctl.dac_info()
    assert not info["open"] and info["heldDevice"] is None
    assert any("given back (demo mode was switched)" in x["text"] for x in ctl.log())


def test_connect_into_demo_tries_the_restore_records_for_the_simulated_devices(ctl, no_real_analyzer, monkeypatch):
    with pytest.raises(C.ApiError):
        ctl.connect(demo=False)
    tried = []
    monkeypatch.setattr(type(ctl), "_dac_restore_at_start", lambda self, demo: tried.append(demo))
    ctl.connect(demo=True)
    assert tried == [True]
    tried.clear()
    ctl.connect()                                  # the same mode again: nothing attached changed, nothing tried
    assert tried == []
