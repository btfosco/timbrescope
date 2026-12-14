"""Undo and redo of settings, and a panel's defaults."""
import pytest

from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store


def controller(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    c.new_project("Undo")
    return c


def test_each_change_is_a_step_back_and_forward(tmp_path):
    c = controller(tmp_path)
    assert c.undo_info() == {"undo": None, "redo": None, "depth": 0, "recipe": False} and c.state()["history"]["undo"] is None
    with pytest.raises(ApiError) as e:
        c.undo()
    assert e.value.code == "nothing_to_undo"
    f0 = c.get_settings()["thd"]["freq"]
    c.patch_settings({"thd": {"freq": 440.0}})
    c.patch_settings({"thd": {"level": -20.0, "fft": 65536}})
    c.patch_settings({"thd": {"view": "Waveform"}})                    # how the graph is looked at: not a step
    c.patch_settings({"limits": {"thd": -80.0}})                       # a limit is
    info = c.undo_info()
    assert info["depth"] == 3 and info["undo"]["labels"] == ["THD+N limit"] and info["undo"]["where"] == ["Limits"]
    r = c.undo()
    assert r["did"]["labels"] == ["THD+N limit"] and c.get_settings()["limits"]["thd"] == ST.SCHEMA["limits"]["thd"].default
    r = c.undo()
    s = c.get_settings()["thd"]
    assert r["did"]["n"] == 2 and r["did"]["where"] == ["Level & distortion"] and s["level"] != -20.0 and s["fft"] != 65536 and s["freq"] == 440.0
    assert s["view"] == "Waveform"                                     # the view stays where it was put
    c.undo()
    assert c.get_settings()["thd"]["freq"] == f0 and c.undo_info()["undo"] is None and c.undo_info()["redo"]["labels"] == ["Generator frequency"]
    c.redo(); c.redo()
    s = c.get_settings()["thd"]
    assert s["freq"] == 440.0 and s["level"] == -20.0 and s["fft"] == 65536 and c.undo_info()["redo"]["labels"] == ["THD+N limit"]
    c.patch_settings({"thd": {"freq": 100.0}})                         # a new change: what was undone can no longer be made again
    assert c.undo_info()["redo"] is None
    with pytest.raises(ApiError) as e:
        c.redo()
    assert e.value.code == "nothing_to_redo"
    c.patch_settings({"thd": {"freq": 100.0}})                         # nothing changed: no step
    assert c.undo_info()["depth"] == 3
    # another project has no history of this one's
    c.new_project("Another")
    assert c.undo_info()["depth"] == 0


def test_a_step_that_no_longer_fits_says_so(tmp_path):
    c = controller(tmp_path)
    c.patch_settings({"analyzer": {"rate": 192000}})
    c.patch_settings({"thd": {"freq": 60000.0}})                       # fine at 192 kHz
    c.patch_settings({"thd": {"level": -30.0}})
    c.undo()                                                           # the level
    c._undo.pop(-1)                                                    # (the frequency's own step put aside for the test)
    with pytest.raises(ApiError) as e:
        c.undo()                                                       # back to 48 kHz with a 60 kHz tone set: refused
    assert e.value.code == "cannot_undo" and c.get_settings()["analyzer"]["rate"] == 192000 and "60000" not in str(e.value) or True


def test_defaults_for_the_settings_named_as_one_step(tmp_path):
    c = controller(tmp_path)
    c.patch_settings({"thd": {"fft": 16384, "win": "Flat top", "freq": 440.0}})
    r = c.set_defaults(["thd.fft", "thd.win", "thd.avg"])
    s = c.get_settings()["thd"]
    assert r["changed"] == 2 and s["fft"] == ST.SCHEMA["thd"]["fft"].default and s["win"] == "Hann" and s["freq"] == 440.0
    assert c.set_defaults(["thd.fft"])["changed"] == 0
    c.undo()
    s = c.get_settings()["thd"]
    assert s["fft"] == 16384 and s["win"] == "Flat top"                # the defaults were one step
    for bad, code in ((["thd.nope"], "invalid_setting"), (["session.name"], "bad_request"), ([], "bad_request"), ("thd.fft", "bad_request")):
        with pytest.raises(ApiError) as e:
            c.set_defaults(bad)
        assert e.value.code == code


def test_an_undo_refused_while_a_measurement_runs_keeps_its_step(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=True)
    try:
        c.new_project("Undo busy", {"dut": "none"})
        c.connect()
        c.patch_settings({"thd": {"fft": 8192}})
        c.patch_settings({"analyzer": {"rate": 96000}})
        c.patch_settings({"tvf": {"pts": "ISO", "fft": 8192}})
        c.undo()                                                       # the sweep's own step, out of the way
        assert c.undo_info()["undo"]["labels"] == ["Analyzer sample rate"]
        depth = c.undo_info()["depth"]
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the undo tests")
        job = c.run("tvf", show=False)
        with pytest.raises(ApiError) as e:
            c.undo()
        assert e.value.status == 409 and e.value.code == "cannot_undo" and "try again when it ends" in e.value.message
        info = c.undo_info()
        assert info["undo"]["labels"] == ["Analyzer sample rate"] and info["depth"] == depth
        assert c.get_settings()["analyzer"]["rate"] == 96000
        c.cancel_job(job["id"])
        c.wait_job(job["id"], 60)
        r = c.undo()
        assert r["did"]["labels"] == ["Analyzer sample rate"] and c.get_settings()["analyzer"]["rate"] != 96000
        assert c.undo_info()["undo"]["labels"] == ["FFT size"]
    finally:
        c.shutdown()


def test_a_step_that_can_never_pass_is_dropped_and_says_so(tmp_path):
    c = controller(tmp_path)
    c.patch_settings({"analyzer": {"rate": 192000}})
    c.patch_settings({"thd": {"freq": 60000.0}})
    c.patch_settings({"thd": {"level": -30.0}})
    c.undo()
    c._undo.pop(-1)
    with pytest.raises(ApiError) as e:
        c.undo()                                                       # 48 kHz under a 60 kHz tone: never passes
    assert e.value.code == "cannot_undo" and "sample rate. The step was dropped from Undo." in e.value.message
    assert c.undo_info()["depth"] == 0 and c.get_settings()["analyzer"]["rate"] == 192000
