"""The 384 kHz check's fix round (the owner's decisions of 16 December 2026), each through the controller or HTTP: no
analyzer opened at 384 kHz before it is identified and found passed; settings that ask for 384 kHz kept until it is;
the three keys gated as taken; no job at 384 kHz where it is not offered; the way back after every ending; what could
not be read keeps nothing; part B valid before it is compared, its channels told apart, its settings one snapshot;
the other routes in the same words. Demo mode only: the simulated analyzer and a simulated DAC; nothing plays."""
import json
import math
import time

import numpy as np
import pytest

from app import check384 as CK
from app.client import Client, ClientError
from app.controller import ApiError, Controller
from app.server import AppServer
from app.store import Store
from qa403 import protocol as P
from conftest import quick_settle
from tests.test_check384_flow import Faulty, _dac_ready, _native_dir, _run, _short, _wait  # noqa: F401
from tests.test_dac_controller import checked, confirm


def _store(tmp_path):
    return Store(tmp_path / "projects", config_dir=tmp_path / "config")


def _ctl(tmp_path, which, **kw):
    """A controller whose simulated analyzer is made from `which` (a dict, changed by the test: fault, serial,
    firmware), the fakes it made kept in which["made"]."""
    which.setdefault("made", [])

    def make():
        f = Faulty(which.get("fault"), serial=which.get("serial", "FAKE_0001"), firmware=which.get("firmware", 60))
        which["made"].append(f)
        return f
    c = Controller(_store(tmp_path), demo=True, fake_realtime=False, fake_factory=make, reconnect_demo=True, **kw)
    quick_settle(c)
    return c


def _wrote_384(fake) -> bool:
    return (P.REG_SAMPLE_RATE, 3) in fake.writes


def _pass_both(c):
    assert _run(c, "quiet")["results"][0]["passed"] is True
    _dac_ready(c)
    assert _run(c, "dac")["results"][0]["passed"] is True
    assert c.capture_384_state()["available"]


def _at_384(c):
    c.patch_settings({"dac": {"source": "Analyzer outputs"}})
    c.patch_settings({"analyzer": {"capture384": "On"}})
    c.patch_settings({"analyzer": {"rate": 384000}})
    assert c.qa.sample_rate == 384000


# -- F1, F2: nothing opened at 384 kHz before it is known; what was asked kept until then ----------------------------------

def test_an_analyzer_is_opened_at_384_only_after_it_is_identified_and_found_passed(tmp_path):
    which = {}
    c = _ctl(tmp_path, which)
    try:
        c.connect()
        _pass_both(c)
        _at_384(c)
        n = len(which["made"])
        which["serial"] = "FAKE_0002"                                     # another unit answers the next connection
        c.connect()
        assert not _wrote_384(which["made"][n]) and c.qa.sample_rate == 192000
        assert c.get_settings()["analyzer"]["rate"] == 192000             # identified, not passed: put to 192 kHz, said
        which["serial"] = "FAKE_0001"                                     # the checked one again, asked again
        c.connect()
        _at_384(c)
        c.connect()                                                       # reconnected: 192 kHz first, then 384 kHz
        assert c.qa.sample_rate == 384000 and c.get_settings()["analyzer"]["rate"] == 384000
        assert c.qa.transport.writes.index((P.REG_SAMPLE_RATE, 2)) < c.qa.transport.writes.index((P.REG_SAMPLE_RATE, 3))
        which["firmware"] = 61                                            # the same unit with other firmware
        n = len(which["made"])
        c.connect()
        assert not _wrote_384(which["made"][n]) and c.qa.sample_rate == 192000
        assert c.capture_384_state()["case"] == "otherFirmware"
        # automatic reconnection: lost, then found again by the reconnection loop
        which["firmware"] = 60
        c.connect()
        c.patch_settings({"analyzer": {"capture384": "On"}})
        c.patch_settings({"analyzer": {"rate": 384000}})
        which["serial"] = "FAKE_0003"
        n = len(which["made"])
        with c.lock:
            c._lost(c.qa)
        end = time.monotonic() + 20
        while time.monotonic() < end and not (c.qa is not None and c.qa.connected and len(which["made"]) > n):
            time.sleep(0.05)
        assert c.qa.connected and c.qa.info.serial == "FAKE_0003"
        assert not any(_wrote_384(f) for f in which["made"][n:]) and c.qa.sample_rate <= 192000
    finally:
        c.shutdown()


def test_a_project_left_at_384_on_a_passed_unit_is_at_384_again_after_a_relaunch(tmp_path):
    which = {}
    c = _ctl(tmp_path, which)
    try:
        c.new_project("Wide")
        c.connect()
        _pass_both(c)
        _at_384(c)
        path = c.session.path
    finally:
        c.shutdown()
    d = Controller(_store(tmp_path), demo=True, fake_realtime=False, project=str(path),
                   fake_factory=lambda: Faulty())
    try:
        a = d.get_settings()["analyzer"]
        assert a["rate"] == 192000 and a["capture384"] == "Off"          # no analyzer yet: shown at 192 kHz ...
        kept = json.loads((path / "project.json").read_text(encoding="utf-8"))["settings"]["analyzer"]
        assert kept["rate"] == 384000 and kept["capture384"] == "On"     # ... and nothing lost
        d.patch_settings({"noise": {"fft": 16384}})                       # a change saved meanwhile loses nothing either
        kept = json.loads((path / "project.json").read_text(encoding="utf-8"))["settings"]["analyzer"]
        assert kept["rate"] == 384000
        d.connect()
        assert d.qa.sample_rate == 384000 and d.get_settings()["analyzer"]["rate"] == 384000
    finally:
        d.shutdown()
    e = Controller(_store(tmp_path), demo=True, fake_realtime=False, project=str(path),
                   fake_factory=lambda: Faulty(serial="FAKE_0009"))
    try:
        e.connect()                                                        # another unit: 192 kHz, and the log says why
        assert e.qa.sample_rate == 192000 and not _wrote_384(e.qa.transport)
        assert any("greyed out for this analyzer (Not checked on this analyzer)" in x["text"] for x in e.log())
    finally:
        e.shutdown()


def test_a_part_whose_firmware_changes_before_its_end_keeps_nothing(tmp_path):
    which = {"fault": "slow"}
    c = _ctl(tmp_path, which)
    try:
        c.connect()
        job = c.check_384("quiet", by="test")
        j = _wait(c, job["id"], ("waiting",))
        c.qa.transport.status[P.REG_FIRMWARE] = 61                        # read again when it is opened at 384 kHz
        c.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        j = _wait(c, job["id"], ("done", "failed", "cancelled"))
        assert j["state"] in ("failed", "cancelled") and CK.kept(c.store, "demo:FAKE_0001") is None
    finally:
        c.shutdown()


# -- F3: gated as taken ----------------------------------------------------------------------------------------------------

def test_the_three_keys_are_gated_as_taken_by_a_program_and_a_setup(tmp_path):
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        cl = Client(api_file=tmp_path / "api.json")
        cl.connect(demo=True)
        cl.new_project("P")
        for body in ({"analyzer": {"capture384": "on"}}, {"analyzer": {"rate": 384000.0}}, {"analyzer": {"rate": "384000"}}):
            with pytest.raises(ClientError) as e:
                cl.request("PATCH", "/api/v1/settings", body)
            assert e.value.code == "not_available" and e.value.status == 409 and "not checked on this analyzer" in str(e.value)
        with pytest.raises(ClientError) as e:
            cl.request("PATCH", "/api/v1/settings", {"dac": {"capture": "384000"}})
        assert e.value.status == 400 and "not checked on this analyzer" in str(e.value)
        with pytest.raises(ClientError) as e:                              # a connection asked at 384 kHz: which case
            cl.connect(demo=True, rate=384000)
        assert e.value.code == "not_available"
        out = ctl.apply_setup({"format": "qa403-setup", "settings": {"analyzer": {"capture384": "on"}, "noise": {"fft": 16384}}})
        assert any(x.startswith("analyzer.capture384") for x in out["ignored"]) and ctl.get_settings()["noise"]["fft"] == 16384
        assert ctl.get_settings()["analyzer"]["capture384"] == "Off" and ctl.qa.transport.registers.get(P.REG_SAMPLE_RATE) != 3
    finally:
        ctl.shutdown()
        srv.stop()


# -- F4, F5: no job at 384 where not offered; the way back -------------------------------------------------------------------

def test_no_job_takes_the_analyzer_at_384_where_it_is_not_offered(tmp_path):
    which = {}
    c = _ctl(tmp_path, which)
    try:
        c.new_project("P")
        c.connect()
        _pass_both(c)
        _at_384(c)
        c.store.save_baselines({})                                        # the check gone (forgotten, another file)
        c._baselines = None
        confirm(c)
        with pytest.raises(ApiError) as e:
            c.run("noise")
        assert e.value.code == "not_available" and c.qa.sample_rate == 192000
        assert c.get_settings()["analyzer"]["rate"] == 192000 and c.get_settings()["analyzer"]["capture384"] == "Off"
    finally:
        c.shutdown()


def test_a_setting_changed_during_the_384_stretch_cannot_block_the_way_back(tmp_path):
    which = {"fault": "slow"}
    c = _ctl(tmp_path, which)
    try:
        c.new_project("P")
        c.connect()
        job = c.check_384("quiet", by="test")
        j = _wait(c, job["id"], ("waiting",))
        c.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        end = time.monotonic() + 60
        while time.monotonic() < end and c.qa.sample_rate != 384000:
            time.sleep(0.005)
        try:
            c.patch_settings({"thd": {"freq": 95000.0}})                   # valid at 384 kHz, not at 192
            changed = True
        except ApiError:
            changed = False
        j = _wait(c, job["id"], ("done", "failed", "cancelled"))
        assert c.qa.sample_rate == 48000 and c.get_settings()["analyzer"]["rate"] == 48000
        assert c.get_settings()["analyzer"]["capture384"] == "Off"
        if changed:
            assert any("refusing the way back" in x["text"] for x in c.log()) or c.get_settings()["thd"]["freq"] != 95000.0
    finally:
        c.shutdown()


def test_after_every_ending_the_settings_ask_for_384_only_where_offered_and_the_range_is_put_back(tmp_path):
    which = {}
    c = _ctl(tmp_path, which)
    try:
        c.new_project("P")
        c.connect()
        _pass_both(c)
        c.patch_settings({"dac": {"capture": 384000}, "analyzer": {"capture384": "On"}})
        c.qa.set_input_range(18)
        c.qa.transport.fault = "noise"                                    # the analyzer now fails its check
        j = _run(c, "quiet")
        assert j["results"][0]["passed"] is False
        s = c.get_settings()
        assert s["analyzer"]["capture384"] == "Off" and s["dac"]["capture"] == 192000 and c.qa.input_range == 18
    finally:
        c.shutdown()


# -- F6: what could not be read keeps nothing --------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["cancel", "unplug", "silentDac"])
def test_a_passed_record_stands_after_a_part_that_could_not_be_read(tmp_path, how):
    which = {"fault": "slow" if how == "cancel" else None}
    c = _ctl(tmp_path, which)
    try:
        c.new_project("P")
        c.connect()
        _pass_both(c)
        before = CK.kept(c.store, "demo:FAKE_0001")
        part = "dac" if how == "silentDac" else "quiet"
        if part == "dac":
            c.qa.transport.fault = "silentDac"
            confirm(c)
        job = c.check_384(part, by="test")
        j = _wait(c, job["id"], ("waiting",))
        c.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        if how == "cancel":
            end = time.monotonic() + 60
            while time.monotonic() < end and c.qa.sample_rate != 384000:
                time.sleep(0.005)
            c.cancel_job(job["id"])
        elif how == "unplug":
            c.qa.transport.unplug_after_streams = c.qa.transport.streams + 3
        j = _wait(c, job["id"], ("done", "failed", "cancelled"))
        assert j["state"] in ("failed", "cancelled"), j
        if how == "silentDac":                                          # (the test files' own words: no pilot heard)
            assert "Nothing was heard" in (j.get("error") or "")
        assert CK.kept(c.store, "demo:FAKE_0001") == before               # the passed record stands, untouched
    finally:
        c.shutdown()


# -- F7, F8: part B valid, channels apart, one snapshot -------------------------------------------------------------------

def test_a_dac_that_plays_nothing_on_the_audio_device_route_is_not_read_and_keeps_nothing(tmp_path):
    c = _ctl(tmp_path, {"fault": "silentDac"})
    try:
        c.connect()
        c.new_project("DAC")
        c.patch_settings({"dac": {"source": "Audio device", "acquisitionS": 0.5}})
        checked(c)
        confirm(c)
        j = _run(c, "dac")
        assert j["state"] == "failed" and "No 997 Hz tone on IN L" in j["error"] and "Nothing was saved" in j["error"], j
        assert CK.kept(c.store, "demo:FAKE_0001") is None
    finally:
        c.shutdown()


def test_channels_swapped_at_384_alone_fail_part_b(tmp_path):
    which = {"fault": "swap"}
    c = _ctl(tmp_path, which)
    try:
        c.connect()
        _dac_ready(c)
        j = _run(c, "dac")
        rows = {r["id"]: r for r in j["results"][0]["rows"]}
        assert j["results"][0]["passed"] is False and rows["apart"]["verdict"] == "fail"
    finally:
        c.shutdown()


def test_part_b_plays_what_was_checked_whatever_changes_during_its_prompt(tmp_path):
    c = _ctl(tmp_path, {})
    try:
        c.connect()
        c.new_project("DAC")
        c.patch_settings({"dac": {"source": "Test files", "acquisitionS": 0.5}})
        confirm(c)
        with pytest.raises(ApiError) as e:                                 # not checked: its own words
            c.check_384("dac", by="test")
        assert e.value.code == "dac_not_checked" and "Noise modulation" not in str(e.value)
        _dac_ready(c)
        job = c.check_384("dac", by="test")
        j = _wait(c, job["id"], ("waiting",))
        with pytest.raises(ApiError) as e:                                 # the format can't change during the prompt
            c.patch_settings({"dac": {"rate": 96000}})
        assert e.value.code == "busy" and "384 kHz check" in str(e.value)
        c.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        j = _wait(c, job["id"], ("done", "failed", "cancelled"))
        assert j["state"] == "done" and j["results"][0]["passed"] is True, j
    finally:
        c.shutdown()


def test_a_person_plays_the_files_end_to_end(tmp_path):
    c = _ctl(tmp_path, {})
    try:
        c.connect()
        c.new_project("DAC")
        c.patch_settings({"dac": {"source": "Test files", "player": "I play them", "acquisitionS": 0.5}})
        checked(c)
        confirm(c)
        j = _run(c, "dac")
        assert j["state"] == "done" and j["results"][0]["passed"] is True, j
    finally:
        c.shutdown()


# -- F11: the other routes ---------------------------------------------------------------------------------------------------

def test_the_other_routes_take_384_where_it_is_offered(tmp_path):
    c = _ctl(tmp_path, {})
    try:
        c.new_project("P")
        c.connect()
        _pass_both(c)
        c.patch_settings({"dac": {"rate": 192000, "capture": 384000, "bandEdge": 90000.0}})
        c.save_preset("dac", "Wide")                                       # saved at 384 kHz: offered, so taken
        rid = checked(c)                                                   # a run kept with the band edge at 90 kHz
        c.patch_settings({"dac": {"capture": 192000, "bandEdge": 20000.0}})
        c.open_run(rid, settings="run")                                    # opens, the edge put where 192 kHz reads
        assert c.get_settings()["dac"]["bandEdge"] == pytest.approx(86400.0)
        assert any("upper band-edge" in x["text"] for x in c.log())
    finally:
        c.shutdown()


def test_the_characterisation_started_at_384_reads_the_three_rates_that_play(tmp_path):
    from conftest import char_confirm
    c = _ctl(tmp_path, {})
    try:
        c.connect()
        _pass_both(c)
        _at_384(c)
        job = c.characterise(by="test", steps=["shorted"], confirm=char_confirm(c))
        j = _wait(c, job["id"], ("waiting", "done", "failed", "cancelled"))
        c.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        j = _wait(c, job["id"], ("done", "failed", "cancelled"))
        assert j["state"] == "done", j
        from app import characterise as CH
        fig = CH.kept(c.store, 192000, "unbalanced", unit="FAKE_0001") or {}
        rates = {int(k.split("|")[1]) for k in (fig.get("noiseDbv") or {})}
        assert CH.kept(c.store, 384000, "unbalanced", unit="FAKE_0001") is None
        # since 0.37.0 the analyzer is put back at the rate it started at, 384 kHz, where it is still offered
        assert rates == {48000, 96000, 192000} and c.qa.sample_rate == 384000
    finally:
        c.shutdown()


# -- F13 ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fault,part,row,other", [("noise80", "quiet", "noise|80000|0|L", "noise|20000|0|L"),
                                                  ("level20k", "dac", "level20k|L", "level1k|L")])
def test_the_80_khz_noise_and_the_19_khz_level_each_fail_alone(tmp_path, fault, part, row, other):
    c = _ctl(tmp_path, {"fault": fault})
    try:
        c.connect()
        if part == "dac":
            _dac_ready(c)
        rows = {r["id"]: r for r in _run(c, part)["results"][0]["rows"]}
        assert rows[row]["verdict"] == "fail" and rows[other]["verdict"] == "pass", (rows[row], rows[other])
    finally:
        c.shutdown()


def test_a_kept_file_of_the_wrong_shape_is_never_available_and_never_an_error(tmp_path):
    c = _ctl(tmp_path, {})
    try:
        c.connect()
        for odd in ({"FAKE_0001": {"check384": {"quiet": "x", "dac": [1]}}},
                    {"demo:FAKE_0001": {"check384": "x"}}, {"demo:FAKE_0001": {"check384": {"quiet": {"rows": "x"}}}},
                    {"demo:FAKE_0001": {"check384": {"quiet": {"rows": [{"id": "blocks", "verdict": "pass", "value": 0}],
                                                               "made": "2026-12-16T00:00:00Z", "firmware": 60, "passed": True},
                                                     "dac": {"rows": [], "made": "x", "firmware": 60, "passed": True}}}},
                    {"demo:FAKE_0001": []}, "nonsense"):
            c.store.save_baselines({"dacCharacterisations": odd})
            c._baselines = None
            assert c.state()["capture384"]["available"] is False
            c.check_384_info()
            c.check_384_csv()
            c.connect()
            assert c.qa.sample_rate <= 192000
        # a check passed on the simulation is kept as the simulation's: a real unit whose serial reads the same is not it
        assert c._c384_key((True, "FAKE_0001")) == "demo:FAKE_0001" and c._c384_key((False, "FAKE_0001")) == "FAKE_0001"
        good = {"quiet": {"rows": [{"id": k, "verdict": "pass", "value": 0.0} for k in CK.expected_ids("quiet")],
                          "made": "2026-12-16T00:00:00Z", "firmware": 60, "passed": True},
                "dac": {"rows": [{"id": k, "verdict": "pass", "value": 0.0} for k in CK.expected_ids("dac")],
                        "made": "2026-12-16T00:00:00Z", "firmware": 60, "passed": True}}
        c.store.save_baselines({"dacCharacterisations": {"FAKE_0001": {"check384": good}}})     # kept for a real unit
        c._baselines = None
        assert c.capture_384_state()["available"] is False
        c.store.save_baselines({"dacCharacterisations": {"demo:FAKE_0001": {"check384": good}}})
        c._baselines = None
        assert c.capture_384_state()["available"] is True
    finally:
        c.shutdown()
