"""What changed since the run on show, as the settings column says it (0.17.0): each item of `changes` carries the run's
value (`was`, the default for a setting the run was made before), and `POST /settings/revert` puts back one setting by
group and key, or every change at once (kind "all"), beside what it took before (kind "run" or "applied").

The back end only: the window's drawing of it is in tests/test_changed_column_window.py and
tests/test_changed_column_browser.py."""
import json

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
    assert {"group": "thd", "key": "units", "label": ST.SCHEMA["thd"]["units"].label, "was": "dBV", "recorded": False, "used": True} in got["applied"]
    ctl.patch_settings({"thd": {"units": "dBV"}})                    # its default again: nothing changed from that run
    assert ("thd", "units") not in {(c["group"], c["key"]) for c in ST.changes("thd", ctl.settings, rec["settings"])["applied"]}


def test_a_setting_that_plays_nothing_is_put_back_alone_and_one_that_does_with_the_others(ctl):
    ctl.patch_settings({"thd": {"freq": 2000.0, "win": "Flat top", "fft": 8192}, "analyzer": {"settle": 0.3}})
    out = ctl.revert("thd", group="thd", key="win")                    # an analysis setting
    assert ctl.settings["thd"]["win"] == "Hann" and ctl.results("thd")["results"]["window"] == "Hann"
    assert set(items(ctl)) == {("thd", "freq"), ("thd", "fft"), ("analyzer", "settle")} and "changes" in out
    ctl.revert("thd", group="analyzer", key="settle")                  # one set on another page
    assert ctl.settings["analyzer"]["settle"] == 0.1 and set(items(ctl)) == {("thd", "freq"), ("thd", "fft")}
    ctl.revert("thd", group="thd", key="freq")
    assert ctl.settings["thd"]["freq"] == 1000.0 and items(ctl) == {}      # (the FFT size with it: it decides the exact tone)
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


def test_a_recipe_steps_setting_says_so_on_its_item(ctl):
    """While a sequence runs alone (nothing is put back then, 409 busy); after it no page has a step's setting
    (tests/test_pages_after_sequence.py), so none is refused or left out of what is put back."""
    ctl.patch_settings({"thd": {"freq": 2000.0, "win": "Flat top"}})
    ctl.recipe_set[("thd", "freq")] = {"name": "Line stage", "step": 2}
    assert items(ctl)[("thd", "freq")]["recipe"] == "Set by the sequence “Line stage”, step 2"
    assert "recipe" not in items(ctl)[("thd", "win")]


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
        with pytest.raises(ClientError) as e:                # a kind beside a group and key: sent, refused, raised
            c.revert("thd", "all", group="thd", key="win")
        assert e.value.code == "bad_request"
        with pytest.raises(ClientError) as e:                # not text: 400, never a 500
            c.request("POST", "/api/v1/settings/revert", {"measurement": "thd", "group": ["thd"], "key": "freq"})
        assert (e.value.status, e.value.code) == (400, "bad_request")
    finally:
        c0.shutdown()
        srv.stop()


# -- the one fix round: what a revert may do, and what each change says of the run on show ----------------------------------

def test_a_revert_under_a_live_view_changes_nothing(ctl):
    """While live readings of a measurement run, `changes` lists nothing for it (every change applies at once): a revert,
    of one setting or of all, of the older kinds too, then changes nothing either."""
    ctl.live_start("thd")
    try:
        ctl.patch_settings({"thd": {"freq": 2000.0, "win": "Flat top"}})
        assert ctl.all_changes()["thd"]["run"] == [] and ctl.all_changes()["thd"]["applied"] == []
        for ask in ({"group": "thd", "key": "freq"}, {"kind": "all"}, {"kind": "run"}, {"kind": "applied"}):
            out = ctl.revert("thd", **ask)
            assert out["reverted"] == [] and ctl.settings["thd"]["freq"] == 2000.0 and ctl.settings["thd"]["win"] == "Flat top", ask
    finally:
        ctl.live_stop()


@pytest.fixture
def noise(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    c.new_project("Noise")
    c.patch_settings({"analyzer": {"settle": 0.1}, "noise": {"fft": 8192, "range": 0, "weight": "CCIR-RMS", "detector": "RMS"}})
    c.connect()
    assert c.wait_job(c.run("noise")["id"], 60)["state"] == "done"
    yield c
    c.shutdown()


def test_an_undo_that_moves_a_second_setting_names_it(noise):
    c = noise
    c.patch_settings({"noise": {"weight": "468", "detector": "Quasi-peak"}})
    out = c.revert("noise", group="noise", key="weight")
    assert c.settings["noise"]["weight"] == "CCIR-RMS" and c.settings["noise"]["detector"] == "RMS"
    assert out["reverted"] == [{"group": "noise", "key": "weight"}]
    assert out["with"] == [{"group": "noise", "key": "detector", "label": ST.SCHEMA["noise"]["detector"].label, "value": "RMS"}]


def test_putting_back_one_side_of_a_pair_that_is_only_valid_together_is_refused_with_why(ctl):
    ctl.patch_settings({"thd": {"band": "Custom", "lo": 60.0, "hi": 7000.0}})
    assert ctl.wait_job(ctl.run("thd")["id"], 120)["state"] == "done"
    ctl.patch_settings({"thd": {"lo": 8000.0, "hi": 9000.0}})
    before = ctl.get_settings()
    e = refused(ctl.revert, "thd", group="thd", key="hi")
    assert (e.status, e.code) == (400, "invalid_setting") and "above" in str(e) and ctl.get_settings() == before
    ctl.revert("thd", "all")                                # both together are valid
    assert (ctl.settings["thd"]["lo"], ctl.settings["thd"]["hi"]) == (60.0, 7000.0)


def test_two_tones_go_back_together(ctl):
    ctl.patch_settings({"imd": {"std": "Custom", "f1": 60.0, "f2": 7000.0, "fft": 32768, "level": -20.0}})
    assert ctl.wait_job(ctl.run("imd")["id"], 120)["state"] == "done"
    ctl.patch_settings({"imd": {"f1": 8000.0, "f2": 9000.0}})
    ctl.revert("imd", group="imd", key="f2")
    assert (ctl.settings["imd"]["f1"], ctl.settings["imd"]["f2"]) == (60.0, 7000.0)


def test_the_ends_of_a_sweep_go_back_together_with_its_level(ctl):
    ctl.patch_settings({"tvf": {"pts": "1", "fft": 8192, "level": -10.0, "settle": None, "start": 100.0, "stop": 200.0}})
    assert ctl.wait_job(ctl.run("tvf")["id"], 120)["state"] == "done"
    ctl.patch_settings({"tvf": {"start": 300.0, "stop": 400.0, "level": -20.0}})
    out = ctl.revert("tvf", group="tvf", key="stop")
    assert (ctl.settings["tvf"]["start"], ctl.settings["tvf"]["stop"], ctl.settings["tvf"]["level"]) == (100.0, 200.0, -10.0)
    assert out["reverted"] == [{"group": "tvf", "key": "stop"}] and {x["key"] for x in out["with"]} == {"start", "level"}


def test_each_change_says_whether_the_run_on_show_recorded_and_used_it():
    s = ST.defaults()
    snap = json.loads(json.dumps(s))
    # a run from before a setting existed: the default stands in for it, said not recorded
    del snap["imd"]["maxOrder"]
    now = json.loads(json.dumps(s))
    now["imd"]["maxOrder"] = 3
    it = {(c["group"], c["key"]): c for c in ST.changes("imd", now, snap)["applied"]}[("imd", "maxOrder")]
    assert (it["was"], it["recorded"], it["used"]) == ("Standard", False, True) and "inferred" not in it
    # ... but one whose value the run was made with is known (the IMD summation method before runs kept it, Powers):
    # that value, said inferred, and a change for the next run, since the run is worked out again with its own (0.27.0)
    snap = json.loads(json.dumps(s))
    del snap["imd"]["sum"]
    now = json.loads(json.dumps(s))
    ch = ST.changes("imd", now, snap)
    it = {(c["group"], c["key"]): c for c in ch["run"]}[("imd", "sum")]
    assert (it["was"], it["recorded"], it["used"], it["inferred"]) == ("Powers", False, True, True)
    assert not [c for c in ch["applied"] if c["key"] == "sum"]
    now["imd"]["sum"] = "Powers"
    assert not [c for c in ST.changes("imd", now, snap)["run"] if c["key"] == "sum"]
    # a setting not relevant under the run's own settings: listed as before, said not used by it
    now = json.loads(json.dumps(s))
    now["thd"].update(drive="Output volts", outV=2.0)
    got = {(c["group"], c["key"]): c for c in ST.changes("thd", now, s)["run"]}
    assert got[("thd", "drive")]["used"] is True and got[("thd", "outV")]["used"] is False and got[("thd", "outV")]["recorded"] is True
    # the other route: a DAC's rate on a run from the analyzer's outputs, the analyzer's rate on a DAC run
    now = json.loads(json.dumps(s))
    now["dac"].update(source="Test files", rate=96000)
    got = {(c["group"], c["key"]): c for c in ST.changes("thd", now, s)["run"]}
    assert got[("dac", "source")]["used"] is True and got[("dac", "rate")]["used"] is False
    dig = json.loads(json.dumps(s))
    dig["dac"]["source"] = "Test files"
    now = json.loads(json.dumps(s))
    now["analyzer"]["rate"] = 96000
    got = {(c["group"], c["key"]): c for c in ST.changes("thd", now, dig)["run"]}
    assert got[("analyzer", "rate")]["used"] is False and got[("dac", "source")]["used"] is True


def test_an_applied_change_says_whether_the_readings_on_show_use_it(noise):
    c = noise
    c.set_analysis("noise", "analysed again")
    c.patch_settings({"noise": {"units": "dBu", "win": "Flat top"}})
    got = {x["key"]: x["inReadings"] for x in c.all_changes()["noise"]["applied"]}
    assert got == {"units": True, "win": True}
    c.set_analysis("noise", "as measured")
    got = {x["key"]: x["inReadings"] for x in c.all_changes()["noise"]["applied"]}
    assert got == {"units": True, "win": False}         # the units are drawn with today's even as measured; the window not


def test_a_request_not_well_formed_is_refused_not_a_crash(ctl, tmp_path):
    ctl.patch_settings({"thd": {"freq": 2000.0}})
    for ask in ({"group": ["thd"], "key": "freq"}, {"group": "thd", "key": {"k": 1}}, {"kind": 3}):
        e = refused(ctl.revert, "thd", **ask)
        assert (e.status, e.code) == (400, "bad_request"), ask
    e = refused(ctl.revert, ["thd"], "all")
    assert e.code == "bad_request" and ctl.settings["thd"]["freq"] == 2000.0


# -- the closing patch ---------------------------------------------------------------------------------------------------

@pytest.fixture
def amp(tmp_path):
    c = Controller(Store(tmp_path), demo=True, fake_realtime=False)
    c.new_project("Amp", {"dut": "device", "device": "Amp", "load": 8.0})
    c.patch_settings(QUICK)
    c.connect()
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
    assert c.wait_job(c.run("thd")["id"], 60)["state"] == "done"
    yield c
    c.shutdown()


def test_an_undo_of_the_load_never_moves_the_rating_s_load_unsaid(amp):
    c = amp
    run_rated = c.settings["session"]["ratedLoad"]
    c.patch_settings({"session": {"load": 16.0, "ratedLoad": 4.0}})
    out = c.revert("thd", group="session", key="load")
    assert c.settings["session"]["load"] == 8.0 and c.settings["session"]["ratedLoad"] == run_rated       # as the run had both
    assert [x["key"] for x in out["with"]] == (["ratedLoad"] if run_rated != 4.0 else [])
    c.patch_settings({"session": {"load": 16.0, "ratedLoad": 4.0}})
    out = c.revert("thd", "all")                              # everything back as the run had it, the rating's load too
    assert c.settings["session"]["load"] == 8.0 and c.settings["session"]["ratedLoad"] == run_rated
    assert [x["key"] for x in out["with"]] == (["ratedLoad"] if run_rated != 4.0 else [])
    assert out["history"]["undo"] is not None                 # the top bar's Undo is the revert, said at once


def test_undo_all_leaves_nothing_behind(ctl):
    """Frequency changed, then the signal turned off (listen only): Frequency is not listed then (not relevant to
    listening). Undo all puts the signal back, and Frequency with it: nothing is listed afterwards."""
    ctl.patch_settings({"thd": {"freq": 2000.0}})
    ctl.patch_settings({"thd": {"wave": "Off: listen only", "range": 12}})
    assert ("thd", "freq") not in items(ctl)
    ctl.revert("thd", "all")
    assert items(ctl) == {} and ctl.settings["thd"]["freq"] == 1000.0 and ctl.settings["thd"]["wave"] == "Sine"


def test_used_reads_the_view_settings_as_today_s():
    """Frequency response's normalisation shows its control with the graph on Gain, but the run read it in every view:
    a run kept on Bode, normalisation changed on Gain, is a change of a setting the run used."""
    s = ST.defaults()
    snap = json.loads(json.dumps(s))
    snap["fr"]["view"] = "Bode"
    now = json.loads(json.dumps(s))
    now["fr"]["view"] = "Gain"
    f = ST.SCHEMA["fr"]["norm"]
    now["fr"]["norm"] = next(x for x in f.choices if x != s["fr"]["norm"]) if f.choices else not s["fr"]["norm"]
    got = {(c["group"], c["key"]): c for c in ST.changes("fr", now, snap)["applied"] + ST.changes("fr", now, snap)["run"]}
    assert got[("fr", "norm")]["used"] is True


def test_what_a_page_draws_in_today_s_units_is_applied_even_as_measured(ctl):
    ctl.patch_settings({"thd": {"units": "dBu", "win": "Flat top"}})
    ctl.set_analysis("thd", "as measured")
    got = {x["key"]: x["inReadings"] for x in ctl.all_changes()["thd"]["applied"]}
    assert got == {"units": True, "win": False}
    assert set(Controller.DRAWN_IN) >= {"units", "thdUnit", "dbrRef", "dbrVal"}


def test_the_route_refuses_a_field_that_is_not_text_whatever_else_is_sent(tmp_path):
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
        c.set(thd={"freq": 2000.0})
        for body in ({"measurement": "thd", "kind": "all", "group": []}, {"measurement": "thd", "kind": "all", "key": 0}):
            with pytest.raises(ClientError) as e:
                c.request("POST", "/api/v1/settings/revert", body)
            assert (e.value.status, e.value.code) == (400, "bad_request"), body
        assert c0.settings["thd"]["freq"] == 2000.0             # no Undo all hidden behind the empty list
    finally:
        c0.shutdown()
        srv.stop()
