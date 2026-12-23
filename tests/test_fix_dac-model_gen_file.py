"""A setup or recipe written out to share never carries the Generator's file as a path on this computer [design 12.2,
what belongs to this computer stays in the project]: a WAVE file chosen once and left behind when the Generator went
back to Sine is not in an exported setup, nor in the setup the API gives, nor in an exported recipe (one saved before
with the path in a step included). A File step exported so plays the file chosen on the Generator page where it is
run. A template, kept on this computer, keeps it. The creator's Take the page's settings takes the file only when
the page plays one. Demo only."""
import json

import pytest

from app.controller import Controller
from app.store import Store

WAV = "zq-private-take-8841.wav"
FOLDER = "zq-folder-3307"


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Shared setup")
    yield c
    c.shutdown()


def test_an_exported_setup_leaves_out_the_generator_file(ctl, tmp_path):
    path = str(tmp_path / FOLDER / WAV)
    ctl.patch_settings({"gen": {"signal": "File", "file": path}})
    ctl.patch_settings({"gen": {"signal": "Sine"}})
    assert ctl.settings["gen"]["file"] == path                     # kept in the project, as chosen
    out = ctl.export_setup(str(tmp_path / "shared"))
    text = open(out["path"], encoding="utf-8").read()
    assert WAV not in text and FOLDER not in text, text
    assert WAV not in json.dumps(ctl.setup())
    assert json.loads(text)["settings"]["gen"]["signal"] == "Sine"
    ctl.save_template("Mine")                                       # kept here: the file stays
    assert ctl.store.templates()["Mine"]["settings"]["gen"]["file"] == path


def test_an_exported_recipe_leaves_out_the_generator_file_of_an_old_recipe(ctl, tmp_path):
    path = str(tmp_path / FOLDER / WAV)
    old = {"name": "Plays a take", "about": "", "steps": [
        {"meas": "gen", "name": "The take", "settings": {"gen": {"signal": "File", "file": path, "level": -20.0}}}]}
    saved = ctl.save_recipe(old)
    assert ctl.recipe(saved["id"], raw=True)["steps"][0]["settings"]["gen"]["file"] == path    # kept here as saved
    out = ctl.export_recipe(saved["id"], str(tmp_path / "shared.json"))
    data = json.loads(open(out["path"], encoding="utf-8").read())
    assert WAV not in json.dumps(data) and FOLDER not in json.dumps(data), data
    gen = data["steps"][0]["settings"]["gen"]
    assert gen["signal"] == "File" and gen["level"] == -20.0 and "file" not in gen


def test_the_creator_takes_the_generator_file_only_while_the_page_plays_one(tmp_path):
    pytest.importorskip("matplotlib")
    import shutil
    import sys
    if sys.platform != "darwin" or not shutil.which("osascript"):
        pytest.skip("the window's scripts are run in JavaScriptCore through osascript (macOS)")
    from app.client import Client
    from app.server import AppServer
    from tests.test_window_js import run
    c0 = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(c0, port=0, api_file=tmp_path / "api.json").start()
    try:
        c = Client(api_file=tmp_path / "api.json")
        c.new_project("Creator", dut="device")
        path = str(tmp_path / FOLDER / WAV)
        took = {}
        for signal in ("File", "Sine"):
            c0.patch_settings({"gen": {"signal": "File", "file": path}})
            c0.patch_settings({"gen": {"signal": signal}})
            c0.save_preset("gen", "It")
            took[signal] = run(tmp_path, c, c0, "QA.creator.open({}); var cr = QA.S.ui.creator; var st = cr.draft.steps[0];"
                                                " st.meas = 'gen'; st.settings = {}; QA.creator.loadPreset(0, 'It');"
                                                " return st.settings.gen || {};")
        assert took["File"].get("file") == path and took["File"].get("signal") == "File", took["File"]
        assert "file" not in took["Sine"], took["Sine"]
    finally:
        c0.shutdown()
        srv.stop()
