"""The 384 kHz check's closing round (the owner's decisions of 16 December 2026), each through the controller or HTTP:
the settings frozen while the check runs or waits, and the net standing aside for it; what is kept aside bound to its
project, key group by key group; a finished job owns nothing; a sequence's step refused in its own form; the way back
in its remaining endings; part B readable only with every tone found at 192 kHz; never a default level; the stream's
counting; never an error from the kept file; the characterisation that cannot leave 384 kHz stops. Demo mode only."""
import json
import time

import pytest

from app import check384 as CK
from app.controller import ApiError, Controller
from app.store import Store
from qa403 import protocol as P
from tests.test_check384_flow import Faulty, _dac_ready, _native_dir, _run, _short, _wait  # noqa: F401
from tests.test_check384_round import _at_384, _ctl, _pass_both, _store, _wrote_384
from tests.test_dac_controller import checked, confirm


def _rate_writes(fake):
    return [v for r, v in fake.writes if r == P.REG_SAMPLE_RATE]


def _into_384_stretch(c, part="quiet"):
    job = c.check_384(part, by="test")
    j = _wait(c, job["id"], ("waiting",))
    c.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
    end = time.monotonic() + 60
    while time.monotonic() < end and c.qa.sample_rate != 384000:
        time.sleep(0.005)
    assert c.qa.sample_rate == 384000
    return job


def test_during_the_check_the_net_stands_aside_and_every_route_and_change_is_busy(tmp_path):
    from conftest import char_confirm
    which = {"fault": "slow"}
    c = _ctl(tmp_path, which)
    try:
        c.new_project("P")
        c.connect()
        confirm(c)
        hk = char_confirm(c)
        job = _into_384_stretch(c)
        before = list(_rate_writes(c.qa.transport))
        routes = [lambda: c.run("noise"), lambda: c.run_sequence(["noise"]), lambda: c.characterise(by="t", steps=["shorted"], confirm=hk),
                  lambda: c.check_384("quiet"), lambda: c.live_start("noise"),
                  lambda: c.patch_settings({"noise": {"fft": 16384}}), lambda: c.apply_setup({"format": "qa403-setup", "settings": {}}),
                  lambda: c.undo(), lambda: c.revert("noise", "all"), lambda: c.connect(), lambda: c.close_project(),
                  lambda: c.new_project("Q")]
        for go in routes:
            with pytest.raises(ApiError) as e:
                go()
            assert e.value.code == "busy", (e.value.code, str(e.value))
        assert _rate_writes(c.qa.transport) == before                 # the rate register not written by any of them
        j = _wait(c, job["id"], ("done", "failed", "cancelled"))
        assert j["state"] == "done" and j["results"][0]["passed"] is True, j
    finally:
        c.shutdown()


def test_what_is_kept_aside_is_its_project_s_key_by_key(tmp_path):
    which = {}
    c = _ctl(tmp_path, which)
    try:
        c.new_project("Wide")
        c.connect()
        _pass_both(c)
        _at_384(c)
        c.patch_settings({"dac": {"capture": 384000}})
        path = c.session.path
    finally:
        c.shutdown()

    def kept(p):
        return json.loads((p / "project.json").read_text(encoding="utf-8"))["settings"]
    d = Controller(_store(tmp_path), demo=True, fake_realtime=False, project=str(path), fake_factory=lambda: Faulty())
    try:
        assert kept(path)["analyzer"]["rate"] == 384000 and kept(path)["dac"]["capture"] == 384000
        d.patch_settings({"analyzer": {"rate": 96000}})                   # (b) the analyzer's pair goes, the DAC's stays
        assert kept(path)["analyzer"]["rate"] == 96000 and kept(path)["analyzer"]["capture384"] == "Off"
        assert kept(path)["dac"]["capture"] == 384000
        d.close_project()                                                 # (a) gone with its project
        d.new_project("Other")
        other = d.session.path
        d.patch_settings({"noise": {"fft": 16384}})
        assert kept(other)["dac"]["capture"] == 192000 and kept(other)["analyzer"]["rate"] != 384000
        assert kept(path)["dac"]["capture"] == 384000                     # the first project's file untouched
    finally:
        d.shutdown()
    e = Controller(_store(tmp_path), demo=True, fake_realtime=False, project=str(path), fake_factory=lambda: Faulty())
    try:
        e.connect(rate=96000)                                             # (b) Connect with a rate is such a change
        assert e.qa.sample_rate == 96000 and e.get_settings()["dac"]["capture"] == 384000
    finally:
        e.shutdown()


def test_a_project_at_384_opened_on_a_passed_unit_already_at_384_stays_there(tmp_path):
    which = {}
    c = _ctl(tmp_path, which)
    try:
        c.new_project("A")
        c.connect()
        _pass_both(c)
        _at_384(c)
        a = c.session.path
        c.new_project("B")                                                # (c) its settings from the open one, at 384
        b = c.session.path
        c.open_project(str(a))
        writes = list(_rate_writes(c.qa.transport))
        c.open_project(str(b))
        c.open_project(str(a))
        assert c.qa.sample_rate == 384000 and c.get_settings()["analyzer"]["rate"] == 384000
        assert json.loads((a / "project.json").read_text(encoding="utf-8"))["settings"]["analyzer"]["rate"] == 384000
        assert _rate_writes(c.qa.transport) == writes                     # nothing reopened
    finally:
        c.shutdown()


def test_a_unit_lost_while_it_is_reopened_at_384_does_not_use_the_request_up(tmp_path):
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
    fakes = []

    def make():
        f = Faulty()
        if not fakes:
            f.fail_opens = 0
        fakes.append(f)
        return f
    d = Controller(_store(tmp_path), demo=True, fake_realtime=False, project=str(path), fake_factory=make)
    try:
        d.connect()
        assert d.qa.sample_rate == 384000                                 # the plain case first: honoured
        d.qa.transport.fail_opens = 1                                     # (d) lost as it is opened again at 384 kHz
        d.connect()
        assert json.loads((path / "project.json").read_text(encoding="utf-8"))["settings"]["analyzer"]["rate"] == 384000
        d.connect()                                                       # the next identified analyzer: honoured
        assert d.qa.sample_rate == 384000
    finally:
        d.shutdown()


def test_a_finished_check_owns_nothing(tmp_path):
    which = {"serial": "FAKE_0002"}
    c = _ctl(tmp_path, which)
    try:
        c.connect()
        _pass_both(c)                                                     # unit B passed
        which["serial"] = "FAKE_0001"
        c.connect()
        assert _run(c, "quiet")["state"] == "done"                        # a check on unit A, finished
        which["serial"] = "FAKE_0002"
        c.connect()
        _at_384(c)                                                        # B, asked to 384 kHz: its own check decides
        assert c.qa.sample_rate == 384000 and c.qa.info.serial == "FAKE_0002"
    finally:
        c.shutdown()


def test_a_sequence_step_whose_preset_asks_for_384_is_refused_with_its_case(tmp_path):
    c = _ctl(tmp_path, {})
    try:
        c.connect()
        c.new_project("P")
        _dac_ready(c)
        c.store.save_presets({"dac": {"Wide": {"settings": dict(c.get_settings()["dac"], capture=384000)}}})   # (kept earlier)
        r = c.save_recipe({"name": "Wide DAC", "steps": [{"meas": "dac", "name": "The DAC", "preset": "Wide"}]})
        with pytest.raises(ApiError) as e:
            c.run_recipe(r["id"], show=False)
        assert e.value.code == "step_unfit" and "not checked on this analyzer" in str(e.value)
        # the step's own setup, as the job works it out (it returns its words, never an error)
        page, why = c._step_page(type("J", (), {"checked": None, "load_ratings": {}, "id": "x", "results": [], "kind": "recipe",
                                                "steps_done": [], "recipe": None})(),
                                 {"meas": "dac", "preset": "Wide", "load": None, "name": "The DAC", "settings": {}})
        assert why and "not checked on this analyzer" in why
    finally:
        c.shutdown()


def test_the_forced_way_back_runs_and_leaves_valid_settings_at_the_start_rate(tmp_path):
    which = {"fault": "slow"}
    c = _ctl(tmp_path, which)
    try:
        c.new_project("P")
        c.connect()
        job = _into_384_stretch(c)
        c.qa.transport.fail_opens = 1                                     # the reopen at the end fails once
        j = _wait(c, job["id"], ("done", "failed", "cancelled"))
        assert any("couldn't be opened again at 48 kHz after the 384 kHz check" in x["text"] for x in c.log()), j
        a = c.get_settings()["analyzer"]
        assert a["rate"] == 48000 and a["capture384"] == "Off"
        c.patch_settings({"noise": {"fft": 16384}})                       # the settings are ones a change is taken on
    finally:
        c.shutdown()


@pytest.mark.parametrize("fault,words", [("silentHigh", "No 19.1 kHz tone on IN L"), ("muted384", None)])
def test_part_b_needs_every_tone_at_192_and_a_tone_lost_at_384_is_a_kept_failure(tmp_path, fault, words):
    c = _ctl(tmp_path, {"fault": fault})
    try:
        c.connect()
        _dac_ready(c)
        j = _run(c, "dac")
        if words:
            assert j["state"] == "failed" and words in j["error"] and CK.kept(c.store, "demo:FAKE_0001") is None, j
        else:
            res = j["results"][0]
            assert j["state"] == "done" and res["passed"] is False
            assert any(CK.NOT_FOUND_384 in r["where"] and r["verdict"] == "fail" for r in res["rows"])
            assert CK.kept(c.store, "demo:FAKE_0001")["dac"]["passed"] is False
    finally:
        c.shutdown()


def test_part_b_never_plays_at_a_default_level(tmp_path):
    c = _ctl(tmp_path, {})
    try:
        c.connect()
        _dac_ready(c)
        job = c.check_384("dac", by="test")
        j = _wait(c, job["id"], ("waiting",))
        for rid in [r["id"] for r in c.session.runs if r["meas"] == "dac"]:     # the DAC check gone during the prompt
            c.delete_run(rid)
        c.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        j = _wait(c, job["id"], ("done", "failed", "cancelled"))
        assert j["state"] == "failed" and "maximum level, is no longer there" in j["error"], j
        assert c.qa.transport.voiced_at_384 == 0 and CK.kept(c.store, "demo:FAKE_0001") is None
    finally:
        c.shutdown()


def test_never_an_error_from_the_kept_file_and_a_missing_row_is_never_available(tmp_path):
    c = _ctl(tmp_path, {})
    try:
        c.new_project("P")
        c.connect()
        _pass_both(c)
        good = CK.kept(c.store, "demo:FAKE_0001")
        _at_384(c)
        for odd in ({"demo:FAKE_0001": [1, 2]},
                    {"demo:FAKE_0001": {"check384": dict(good, quiet=dict(good["quiet"], rows=[{"id": ["x"]}]))}},
                    {"demo:FAKE_0001": {"check384": dict(good, quiet=dict(good["quiet"], notes=[1, 2]))}},
                    {"demo:FAKE_0001": {"check384": dict(good, quiet=dict(good["quiet"], rows=good["quiet"]["rows"][1:]))}}):
            c.store.save_baselines({"dacCharacterisations": odd})
            c._baselines = None
            assert c.state()["capture384"]["available"] is False
            c.check_384_info()
            c.check_384_csv()
            c.connect()
            assert c.qa.sample_rate == 192000                              # (and a project at 384 kHz is not reopened there)
            c.store.save_baselines({"dacCharacterisations": {"demo:FAKE_0001": {"check384": good}}})
            c._baselines = None
            c.patch_settings({"analyzer": {"capture384": "On"}})
            c.patch_settings({"analyzer": {"rate": 384000}})
    finally:
        c.shutdown()


def test_the_simulation_s_check_never_stands_for_a_unit_that_is_not_the_simulation(tmp_path):
    c = _ctl(tmp_path, {})
    try:
        c.connect()
        _pass_both(c)
        with c.lock:
            c.settings["analyzer"]["demo"] = False                       # the same serial text, read from a real unit
            assert c.capture_384_state()["available"] is False
            c.settings["analyzer"]["demo"] = True
    finally:
        c.shutdown()


def test_the_characterisation_that_cannot_leave_384_stops(tmp_path):
    from conftest import char_confirm
    c = _ctl(tmp_path, {})
    try:
        c.connect()
        _pass_both(c)
        _at_384(c)
        hk = char_confirm(c)
        c.qa.transport.fail_opens = 3                                     # it can't be opened at 192 kHz
        job = c.characterise(by="test", steps=["shorted"], confirm=hk)
        j = _wait(c, job["id"], ("waiting", "done", "failed", "cancelled"))
        assert j["state"] == "failed" and "nothing was read" in (j.get("error") or ""), j
        from app import characterise as CH
        assert CH.kept(c.store, 384000, "unbalanced", unit="FAKE_0001") is None
    finally:
        c.shutdown()


def test_an_analyzer_lost_each_time_it_is_opened_at_384_is_connected_at_192_and_the_connection_ends(tmp_path):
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

    class Once(Faulty):
        """Opens once (at 192 kHz or below), and is lost every time it is opened again."""
        opened = 0

        def open(self):
            self.opened += 1
            if self.opened > 1:
                from qa403 import AnalyzerNotFound
                raise AnalyzerNotFound("No QA403 on USB (simulated, for a test).")
            return super().open()

    made = []

    def make():
        made.append(Once())
        return made[-1]
    d = Controller(_store(tmp_path), demo=True, fake_realtime=False, project=str(path), fake_factory=make)
    try:
        d.connect()                                                       # tried twice, then given up: it ends
        assert d.qa is not None and d.qa.connected and d.qa.sample_rate == 192000
        assert d.settings["analyzer"]["rate"] == 192000 and d.settings["analyzer"]["capture384"] == "Off"
        assert len(made) == 3 and not any(_wrote_384(f) for f in made)
        assert any("given up" in (e.get("text") or "") for e in d.log(everything=True))
    finally:
        d.shutdown()
