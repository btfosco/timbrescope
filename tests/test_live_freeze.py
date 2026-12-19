"""Live mode's view held after a stop ("freeze on stop"): the readings and the graph stay as the last update drew them
until a run, live again, Keep or another project takes their place; nothing more plays, and nothing says it does."""
import time

import pytest

from app.controller import ApiError, Controller
from app.store import Store

QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 8192, "level": -6.0, "range": 6}, "noise": {"fft": 8192, "range": 0}}
STOPPED = "Stopped"


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    c.new_project("Freeze")
    c.patch_settings(QUICK)
    c.connect()
    yield c
    c.shutdown()


def confirm(c):
    return c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")


def live_until(c, meas, blocks=2):
    """Live on `meas` until it has analysed `blocks` blocks."""
    c.live_start(meas)
    end = time.monotonic() + 20
    while time.monotonic() < end:
        got = c.live_latest(0)
        if got is not None and got["live"]["seq"] >= blocks:
            return got
        time.sleep(0.02)
    raise AssertionError("live never analysed a block")


def readings(res):
    """What a result reads, both channels: what the window's tiles show, the graph's own data left out."""
    return {c: {k: v for k, v in res["channels"][c].items() if isinstance(v, (int, float)) and not isinstance(v, bool)} for c in "LR"}


def test_after_stop_the_last_view_is_held_and_readable_but_nothing_plays_or_says_it_does(ctl):
    confirm(ctl)
    live_until(ctl, "thd")
    assert ctl.status()["outputOn"] and ctl.quit_question() is not None        # playing, while live
    ctl.live_stop()
    st = ctl.state()
    fz = st["liveFrozen"]
    assert st["live"] is None                                                  # scripts read live as "live mode is running"
    assert fz["measurement"] == "thd" and fz["why"] == STOPPED and fz["canKeep"] is True and fz["seq"] >= 2
    assert fz["at"][:10] == time.strftime("%Y-%m-%d") and fz["id"] == 1
    got = ctl.live_latest(0)
    assert got["live"]["stopped"] is True and got["live"]["why"] == STOPPED and got["live"]["at"] == fz["at"]
    assert got["live"]["seq"] == fz["seq"] and got["verdict"] is not None
    assert got["channels"]["L"]["fundamental"] == pytest.approx(-6.0, abs=0.05)
    assert ctl.live_latest(fz["seq"]) is None                                   # nothing newer comes
    a = ctl.status()
    assert a["outputOn"] is None and not a["armed"] and ctl.quit_question() is None
    with pytest.raises(ApiError) as e:                                          # the recorder and the peak hold are live's alone
        ctl.live_record(1)
    assert e.value.code == "not_live"
    with pytest.raises(ApiError):
        ctl.live_peak_reset()


def test_a_stop_the_app_made_is_held_with_its_reason(ctl):
    confirm(ctl)
    live_until(ctl, "thd")
    ctl.patch_settings({"path": {"chan": "Left"}})                              # another hookup: the app stops live
    fz = ctl.state()["liveFrozen"]
    assert ctl.live is None and not ctl.status()["armed"] and ctl.status()["outputOn"] is None
    assert fz["why"] == "the wiring, channels or device changed: confirm the hookup and start again"
    assert ctl.live_latest(0)["live"]["why"] == fz["why"] and "Continuous mode stopped: " + fz["why"] == ctl.error
    ctl.patch_settings({"path": {"chan": "Both"}})
    confirm(ctl)
    live_until(ctl, "thd")
    ctl.revoke_hookup()                                                         # the hookup withdrawn
    assert ctl.state()["liveFrozen"]["why"] == "the hookup was withdrawn"
    live_until(ctl, "noise")
    ctl.outputs_off()                                                           # the output light
    assert ctl.state()["liveFrozen"]["why"] == "the outputs were turned off"


def test_keep_after_stop_stores_the_held_view_as_it_stopped_and_lets_it_go(ctl):
    live_until(ctl, "noise", blocks=3)
    ctl.live_stop()
    held = ctl.live_latest(0)
    runs0 = len(ctl.runs())
    ctl.patch_settings({"noise": {"win": "Flat top"}})                          # a mere settings change: it stays as it stopped
    assert ctl.live_latest(0) == held and held["window"] != "Flat top"
    ch = ctl.all_changes()["noise"]
    assert [c["key"] for c in ch["run"]] == ["win"] and ch["applied"] == []    # not applied to it: it isn't analysed again
    kept = ctl.live_keep()
    rec = ctl.run_record(kept["id"])
    assert len(ctl.runs()) == runs0 + 1 and rec["meas"] == "noise" and rec.get("live") is True
    assert rec["settings"]["noise"]["win"] == held["window"]                    # kept with the settings it stopped with
    assert readings(rec["results"]) == readings(held)                           # the readings the frozen view showed
    assert rec["results"]["averages"] == held["averages"] and rec["results"]["window"] == held["window"]
    assert ctl.current["noise"] == kept["id"] and ctl.frozen is None            # on show; the held blocks let go of
    assert ctl.state()["liveFrozen"] is None and ctl.live_latest(0) is None
    with pytest.raises(ApiError) as e:
        ctl.live_keep()
    assert e.value.status == 409 and e.value.code == "nothing_live"


def test_the_held_view_goes_when_a_run_live_a_run_chosen_or_another_project_takes_its_place(ctl):
    live_until(ctl, "noise")
    ctl.live_stop()
    assert ctl.state()["liveFrozen"]
    j = ctl.run("noise")                                                        # a run
    assert ctl.state()["liveFrozen"] is None
    ctl.wait_job(j["id"], 60)
    live_until(ctl, "noise")
    ctl.live_stop()
    first = ctl.state()["liveFrozen"]
    live_until(ctl, "noise")                                                    # live again: its own view, not the held one
    assert ctl.state()["liveFrozen"] is None and ctl.state()["live"]["id"] == first["id"] + 1
    ctl.live_stop()
    assert ctl.state()["liveFrozen"]["id"] == first["id"] + 1
    ctl.open_run(ctl.runs()[-1]["id"])                                          # a run chosen in the film strip
    assert ctl.state()["liveFrozen"] is None and ctl.live_latest(0) is None
    live_until(ctl, "noise")
    ctl.live_stop()
    assert ctl.state()["liveFrozen"]
    ctl.new_project("Another")                                                  # another project
    assert ctl.state()["liveFrozen"] is None and ctl.frozen is None


def test_nothing_is_held_when_live_stopped_before_its_first_block(ctl):
    with ctl.lock:                                                              # no block can be analysed meanwhile
        ctl.live_start("noise")
        ctl.live_stop()
    assert ctl.state()["liveFrozen"] is None and ctl.live_latest(0) is None
    with pytest.raises(ApiError) as e:
        ctl.live_keep()
    assert e.value.code == "nothing_live"


def test_a_restart_the_hookup_refuses_holds_the_view_as_it_was_and_keep_keeps_it(ctl):
    # listening only (no tone, so no hookup needed), then the signal turned on with no hookup confirmed: the restart is
    # refused before anything plays and live stops with its view held. The held view's blocks keep the meta that says
    # how they were read (no tone), so Keep, which it offers, keeps them
    off = [w for w in __import__("app.settings", fromlist=["x"]).SCHEMA["thd"]["wave"].choices if str(w).startswith("Off")][0]
    ctl.patch_settings({"thd": {"wave": off}})
    ctl.revoke_hookup()
    live_until(ctl, "thd")
    r = ctl.patch_settings({"thd": {"wave": "Sine"}})
    assert "hookup isn't confirmed" in (r.get("liveStopped") or "")
    assert ctl.live is None and ctl.frozen_info()["canKeep"]
    assert ctl.frozen["meta"].get("live") and ctl.frozen["meta"]["tone"] is False, ctl.frozen["meta"]
    info = ctl.live_keep()
    assert info["id"] == "r0001" and ctl.frozen is None
    assert ctl.results("thd")["runId"] == "r0001"
