"""What changed since the run on show, as the settings column says it (0.17.0): each item of `changes` carries the run's
value (`was`, the default for a setting the run was made before), and `POST /settings/revert` puts back one setting by
group and key, or every change at once (kind "all"), beside what it took before (kind "run" or "applied").

The back end only: the window's drawing of it is in tests/test_changed_column_window.py and
tests/test_changed_column_browser.py."""
import pytest

from app import settings as ST
from app.controller import ApiError, Controller
from app.store import Store

QUICK = {"analyzer": {"settle": 0.1}, "thd": {"fft": 16384, "level": -6.0, "range": 6}}


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    c.new_project("Test")
    c.patch_settings(QUICK)
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
    j = c.wait_job(c.run("thd")["id"], 60)
    assert j["state"] == "done", j
    yield c
    c.shutdown()


def items(ctl, m="thd"):
    ch = ctl.all_changes()[m]
    return {(c["group"], c["key"]): c for c in ch["run"] + ch["applied"]}


def refused(fn, *a, **k):
    with pytest.raises(ApiError) as e:
        fn(*a, **k)
    return e.value


def test_each_change_carries_the_value_the_run_on_show_had(ctl):
    ctl.patch_settings({"thd": {"freq": 2000.0, "win": "Flat top"}, "analyzer": {"settle": 0.3}})
    got = items(ctl)
    assert got[("thd", "freq")]["was"] == 1000.0 and got[("thd", "win")]["was"] == "Hann"
    assert got[("analyzer", "settle")]["was"] == 0.1                  # a shared setting: the run's own
    assert set(got) == {("thd", "freq"), ("thd", "win"), ("analyzer", "settle")}


def test_a_run_from_before_a_setting_existed_had_its_default(ctl):
    rid = ctl.current["thd"]
    rec = ctl.session.run_record(rid)
    del rec["settings"]["thd"]["units"]                               # as a run kept before the setting was added
    assert ST.SCHEMA["thd"]["units"].default == "dBV"
    ctl.patch_settings({"thd": {"units": "dBu"}})
    got = ST.changes("thd", ctl.settings, rec["settings"])
    assert {"group": "thd", "key": "units", "label": ST.SCHEMA["thd"]["units"].label, "was": "dBV"} in got["applied"]
    ctl.patch_settings({"thd": {"units": "dBV"}})                    # its default again: nothing changed from that run
    assert ("thd", "units") not in {(c["group"], c["key"]) for c in ST.changes("thd", ctl.settings, rec["settings"])["applied"]}


def test_one_setting_is_put_back_alone(ctl):
    ctl.patch_settings({"thd": {"freq": 2000.0, "win": "Flat top", "fft": 8192}, "analyzer": {"settle": 0.3}})
    out = ctl.revert("thd", group="thd", key="win")                    # an analysis setting
    assert ctl.settings["thd"]["win"] == "Hann" and ctl.results("thd")["results"]["window"] == "Hann"
    assert set(items(ctl)) == {("thd", "freq"), ("thd", "fft"), ("analyzer", "settle")} and "changes" in out
    ctl.revert("thd", group="analyzer", key="settle")                  # one set on another page
    assert ctl.settings["analyzer"]["settle"] == 0.1 and set(items(ctl)) == {("thd", "freq"), ("thd", "fft")}
    ctl.revert("thd", group="thd", key="freq")
    assert ctl.settings["thd"]["freq"] == 1000.0 and ctl.settings["thd"]["fft"] == 8192
    # one not among the changes: taken, nothing changes
    before = ctl.get_settings()
    ctl.revert("thd", group="thd", key="avg")
    assert ctl.get_settings() == before


def test_everything_at_once_is_put_back_by_kind_all(ctl):
    ctl.patch_settings({"thd": {"freq": 2000.0, "win": "Flat top"}, "analyzer": {"settle": 0.3}})
    ctl.revert("thd", "all")
    assert items(ctl) == {}
    assert ctl.settings["thd"]["freq"] == 1000.0 and ctl.settings["thd"]["win"] == "Hann" and ctl.settings["analyzer"]["settle"] == 0.1
    ctl.undo()                                                         # one step for the top bar's Undo
    assert set(items(ctl)) == {("thd", "freq"), ("thd", "win"), ("analyzer", "settle")}


def test_a_recipe_steps_setting_is_refused_alone_and_left_by_all(ctl):
    ctl.patch_settings({"thd": {"freq": 2000.0, "win": "Flat top"}})
    ctl.recipe_set[("thd", "freq")] = {"name": "Line stage", "step": 2}
    assert items(ctl)[("thd", "freq")]["recipe"] == "Set by the recipe “Line stage”, step 2"
    e = refused(ctl.revert, "thd", group="thd", key="freq")
    assert (e.status, e.code) == (409, "set_by_recipe") and ctl.settings["thd"]["freq"] == 2000.0
    ctl.revert("thd", "all")
    assert ctl.settings["thd"]["freq"] == 2000.0 and ctl.settings["thd"]["win"] == "Hann"
    assert set(items(ctl)) == {("thd", "freq")}


def test_unknown_and_mixed_asks_are_refused(ctl):
    ctl.patch_settings({"thd": {"freq": 2000.0}})
    for a, k in ((("thd",), {"group": "thd", "key": "nonesuch"}), (("thd",), {"group": "nonesuch", "key": "freq"}),
                 (("thd", "everything"), {}), (("thd", "run"), {"group": "thd", "key": "freq"}), (("nonesuch", "all"), {})):
        e = refused(ctl.revert, *a, **k)
        assert (e.status, e.code) == (400, "bad_request"), (a, k)
    assert ctl.settings["thd"]["freq"] == 2000.0
    assert refused(ctl.revert, "noise", "all").code == "nothing_on_show"


def test_a_held_live_view_puts_back_as_it_stopped(ctl):
    ctl.live_start("thd")
    for _ in range(200):
        if (ctl.live_latest() or {}).get("seq"):
            break
        import time
        time.sleep(0.05)
    ctl.live_stop()
    assert ctl.frozen is not None
    held = ctl.frozen["settings"]
    ctl.patch_settings({"thd": {"freq": 2000.0, "win": "Flat top"}})
    ch = ctl.all_changes()["thd"]
    assert {c["key"] for c in ch["run"]} == {"freq", "win"} and ch["applied"] == []     # all for the next run
    assert {c["key"]: c["was"] for c in ch["run"]} == {"freq": held["thd"]["freq"], "win": held["thd"]["win"]}
    ctl.revert("thd", group="thd", key="win")
    assert ctl.settings["thd"]["win"] == held["thd"]["win"] and ctl.settings["thd"]["freq"] == 2000.0
    ctl.revert("thd", "all")
    assert ctl.settings["thd"]["freq"] == held["thd"]["freq"] and ctl.all_changes()["thd"]["run"] == []


def test_the_route_takes_one_setting_and_all(tmp_path):
    from app.client import Client, ClientError
    from app.server import AppServer
    c0 = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    srv = AppServer(c0, port=0, api_file=tmp_path / "api.json").start()
    try:
        c = Client(api_file=tmp_path / "api.json")
        c.new_project("Route")
        c0.patch_settings(QUICK)
        c.connect(demo=True)
        c0.confirm_hookup([True] * len(c0.hookup_info()["checks"]), by="test")
        c.run("thd", wait=True)
        c.set(thd={"freq": 2000.0, "win": "Flat top"})
        out = c.revert("thd", group="thd", key="freq")
        assert out["settings"]["thd"]["freq"] == 1000.0 and [x["key"] for x in out["changes"]["thd"]["applied"]] == ["win"]
        assert out["changes"]["thd"]["applied"][0]["was"] == "Hann"
        out = c.revert("thd", "all")
        assert out["changes"]["thd"]["run"] == [] and out["changes"]["thd"]["applied"] == []
        with pytest.raises(ClientError) as e:
            c.revert("thd", group="thd", key="nonesuch")
        assert e.value.code == "bad_request"
    finally:
        c0.shutdown()
        srv.stop()
