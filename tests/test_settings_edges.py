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


def test_a_dac_run_whose_rate_change_cannot_reconnect_stops_with_its_words_and_plays_nothing(tmp_path):
    """(closing G5a) the fix round took a failed reconnect into the error line for every caller: a DAC run's own change
    of the analyzer's rate then said "switched" and went on with no analyzer. Only a person's change is answered so; the
    program's own change gets the failure raised."""
    from qa403 import QA403Error
    from qa403.fake import FakeAnalyzer
    made = []

    def factory():
        made.append(1)
        if len(made) > 1:
            raise QA403Error("the analyzer stopped answering on the way")
        return FakeAnalyzer(realtime=False)
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False, fake_factory=factory)
    try:
        ctl.new_project("Rate")
        ctl.connect()
        ctl.patch_settings({"analyzer": {"settle": 0.1}, "dac": {"source": "Test files", "format": "PCM"}})
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
        with pytest.raises(ApiError) as e:
            ctl.run("dac")                             # (the DAC check: its capture rate, 192 kHz, a change of rate)
        assert "stopped answering" in str(e.value)
        assert ctl.job is None or ctl.job.state not in ("running", "waiting")
        assert not any("switched" in x.get("text", "") for x in ctl.log())
    finally:
        ctl.shutdown()


def test_undo_whose_save_fails_changes_nothing_and_keeps_the_step(served, monkeypatch):
    """(closing G5b) Undo and Redo skipped the save made before a change: a write that failed left the settings changed
    and the file and the history as they were. They save first too; the step stays, to be tried again."""
    from app.client import ClientError
    c, ctl = served
    c.set(thd={"level": -12.0})
    before = ctl.get_settings()

    def full(self):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(type(ctl.session), "save", full)
    with pytest.raises(ClientError) as e:
        c.request("POST", "/api/v1/settings/undo")
    assert e.value.code == "cannot_undo" and "The step stays" in e.value.message
    assert ctl.get_settings() == before
    monkeypatch.undo()
    c.request("POST", "/api/v1/settings/undo")
    assert ctl.get_settings()["thd"]["level"] != -12.0


def test_a_connect_whose_save_fails_says_so_in_the_error_line(served, monkeypatch):
    """(closing G5c) connect wrote the settings again, and an OSError there left the handler: the window said "Not
    changed." after the change was saved. It goes to the error line, in words; the analyzer stays connected."""
    c, ctl = served

    def full(self):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(type(ctl.session), "save", full)
    st = c.connect(demo=True)
    assert st["connected"] is True and "couldn't be written" in (st.get("error") or ""), st
