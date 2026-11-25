"""Once the controller has shut down, with nothing still running, the project it had open is let go: a caller in the
same process that keeps a reference to the controller no longer holds the project, so another process (or another
session) can open it (app.store, the in-use hold; the program's own way).

A demo Controller over the simulated analyzer, with a Store in the test's own temporary folder."""
from app.controller import Controller
from app.store import Store, project_in_use


def test_a_shut_down_controller_kept_in_hand_holds_its_project_no_longer(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Held")
    c.connect()
    path = c.session.path
    assert project_in_use(path)
    c.shutdown()
    assert not project_in_use(path), "the project is still held after shutdown"
    other = Store(tmp_path / "data", config_dir=tmp_path / "cfg2").open_project(path)
    assert other.name == "Held"
    other.release()
    assert c is not None                                 # (kept in hand to the end)
