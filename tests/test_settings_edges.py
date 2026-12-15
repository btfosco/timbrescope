"""(0.31.0) Settings edges: a change that can't be saved, the Stop generator level, a name typed with two spaces."""
import pytest

from app.controller import ApiError, Controller
from app.store import Store


def _ctl(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    c.new_project("Edges")
    return c


def test_a_settings_change_that_can_t_be_saved_is_not_made(tmp_path, monkeypatch):
    """(0.23.0 left this) a settings change of several keys was checked all or none, but a failed save afterwards left
    it made, unsaved. It is written first now: one the project file can't take is refused and nothing of it is made."""
    c = _ctl(tmp_path)
    before = c.get_settings()
    sess = c.session
    real = type(sess).save

    def full(self):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(type(sess), "save", full)
    with pytest.raises(ApiError) as e:
        c.patch_settings({"thd": {"level": -12.0, "freq": 2000.0}})
    assert e.value.code == "not_saved" and "nothing was changed" in str(e.value)
    assert c.get_settings() == before and sess.data["settings"] == before
    monkeypatch.setattr(type(sess), "save", real)
    c.patch_settings({"thd": {"level": -12.0, "freq": 2000.0}})
    assert c.get_settings()["thd"]["level"] == -12.0 and c.get_settings()["thd"]["freq"] == 2000.0


@pytest.fixture
def served(tmp_path):
    from app.client import Client
    from app.server import AppServer
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    c.new_project("Edges over HTTP")
    c.connect(demo=True)
    yield c, ctl
    ctl.shutdown()
    srv.stop()


def test_over_http_a_change_that_can_t_be_saved_leaves_the_driver_as_it_was(served, monkeypatch):
    """(review F7) the save came after the driver had been given the new output range: a save that failed left that
    made. Saved before any of it now."""
    from app.client import ClientError
    c, ctl = served
    assert ctl.qa.output_pin is None
    calls = []
    real = type(ctl.session).save

    def full(self):
        calls.append(1)
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(type(ctl.session), "save", full)
    with pytest.raises(ClientError) as e:
        c.set(analyzer={"outRange": "18"})
    assert e.value.status == 500 and e.value.code == "not_saved"
    assert ctl.qa.output_pin is None and ctl.get_settings()["analyzer"]["outRange"] == "Auto"
    monkeypatch.setattr(type(ctl.session), "save", lambda self: (calls.append(2), real(self))[1])
    calls.clear()
    c.set(thd={"level": -12.0})
    assert calls == [2]                                # one write for a change of the person's
