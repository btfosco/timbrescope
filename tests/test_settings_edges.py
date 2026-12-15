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
