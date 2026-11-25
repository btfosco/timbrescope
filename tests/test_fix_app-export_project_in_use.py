"""A project another running process holds is refused as in use, not as unreadable (docs/api.md, opening a project;
[design F10 step 1]): POST /projects/open answers 409 project_in_use, naming why, and the project open before stays
open. The store's own refusal (app.store.ProjectInUse) stands for the other process here: a second process can't be
started from a test without playing a part of its own.

Demo mode only: a Controller over the simulated analyzer, with a Store in the test's own temporary folder."""
import pytest

import app.store as SR
from app.controller import ApiError, Controller
from app.store import Store


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Here")
    yield c
    c.shutdown()


def test_opening_a_project_another_process_holds_answers_project_in_use(ctl, tmp_path, monkeypatch):
    path = str(tmp_path / "projects" / "There.qa403")

    def held(p):
        raise SR.ProjectInUse(f"The project at {p} is in use by another running process.")
    monkeypatch.setattr(ctl.store, "open_project", held)
    with pytest.raises(ApiError) as e:
        ctl.open_project(path)
    assert (e.value.status, e.value.code) == (409, "project_in_use") and "in use" in e.value.message
    assert ctl.project_info()["name"] == "Here"
    # a project that can't be read is still said so
    monkeypatch.setattr(ctl.store, "open_project", lambda p: (_ for _ in ()).throw(SR.SessionUnreadable("damaged")))
    with pytest.raises(ApiError) as e:
        ctl.open_project(path)
    assert (e.value.status, e.value.code) == (409, "session_unreadable")
