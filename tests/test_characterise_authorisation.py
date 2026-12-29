"""The characterisation: one way to authorise it (the sheet's own confirmation); an open
project's ceiling still holds; sound stops when authorisation is lost; the live source and ceiling checked at every
arming; the unit that owns the job checked before any reconnected driver is adopted; prepare reports success only once
nothing plays; no project open means no settings of the last project; the shorted inputs alone with a DAC source; the
confirmation says the level in volts above 0 dBV; the command line never ticks what was not shown.

Demo mode only: a Controller over the simulated analyzer (unpaced), and the simulated analyzer alone for the stream's
stop; nothing is played to the computer's audio devices."""
import dataclasses
import time

import numpy as np
import pytest

import dac.native as N
from app import characterise as CH
from app.controller import ApiError, Controller
from app.store import Store
from qa403 import protocol as P
from qa403.analyzer import QA403
from qa403.errors import NotArmed
from qa403.fake import FakeAnalyzer
from conftest import quick_settle


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _wait(c, jid, states, timeout=40.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never reached {states}: {c.job_info(jid)}")


def _past(c, jid, n, timeout=40.0):
    """The job once it has gone past its prompt number n: running, at its next prompt, or ended. (Waiting for "running"
    alone can miss it: a job may run on to its next prompt between two looks, the more so on a loaded machine.)"""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] != "waiting" or (j.get("prompt") or {}).get("n") != n:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never went past its prompt {n}: {c.job_info(jid)}")


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    quick_settle(c)
    c.connect()
    c.qa.settle_s = 0.0
    yield c
    c.shutdown()


def _level(c, dbv):
    return next(x for x in c.characterisation()["sheet"]["levels"] if x["dbv"] == dbv)


def _confirm(c, dbv=0.0):
    hk = _level(c, dbv)["hookup"]
    return {"key": hk["key"], "checks": [True] * len(hk["checks"])}


def _spy_arm(monkeypatch):
    armed = []
    arm = QA403.arm

    def spy(self, ceiling_dbv=0.0, *a, **k):
        armed.append((float(ceiling_dbv), self.info.serial if self.info else None))
        return arm(self, ceiling_dbv, *a, **k)
    monkeypatch.setattr(QA403, "arm", spy)
    return armed


# ---- one way to authorise a characterisation ------------------------------------------------------------------------

def test_a_request_without_the_sheets_confirmation_is_refused_saying_what_to_send(ctl):
    ctl.new_project("Loop")
    ctl.patch_settings({"session": {"dut": "none"}, "path": {"mode": "Unbalanced"}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")      # the page's hookup: no longer enough
    with pytest.raises(ApiError) as e:
        ctl.characterise(by="test", steps=["swap"])
    assert e.value.status == 400 and e.value.code == "confirm_needed"
    assert "GET /api/v1/analyzer/characterisation" in e.value.message and "confirm" in e.value.message
    assert ctl.job is None and not ctl.qa.armed


# ---- inside an open project its ceiling holds ---------------------------------------------------------------------

def test_inside_a_project_a_level_above_its_ceiling_is_greyed_and_refused(ctl):
    ctl.new_project("Quiet")
    lv = {x["dbv"]: x for x in ctl.characterisation()["sheet"]["levels"]}
    assert lv[0.0]["enabled"] and not lv[10.0]["enabled"] and not lv[16.5]["enabled"]
    assert "Project page" in lv[16.5]["why"] and "close the project" in lv[16.5]["why"].lower()
    with pytest.raises(ApiError) as e:
        ctl.characterise(by="test", steps=["swap"], level=16.5, confirm=_confirm(ctl, 16.5))
    assert e.value.status == 409 and e.value.code == "level_above_ceiling"
    ctl.patch_settings({"session": {"dut": "device", "ceiling": 16.5}})
    assert _level(ctl, 16.5)["enabled"]
    ctl.close_project()
    assert all(x["enabled"] for x in ctl.characterisation()["sheet"]["levels"])        # no project: free


# ---- the live source and ceiling at every arming --------------------------------------------------------------------

def _to_prompt(c, job, step):
    while True:
        j = _wait(c, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting" or j["prompt"]["step"] == step:
            return j
        c.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        _past(c, job["id"], j["prompt"]["n"])


def test_a_dac_source_chosen_mid_run_stops_the_job_and_nothing_more_plays(ctl, monkeypatch):
    armed = _spy_arm(monkeypatch)
    ctl.new_project("Loop")
    job = ctl.characterise(by="test", steps=["shorted", "loopback"], confirm=_confirm(ctl))
    _to_prompt(ctl, job, "loopback")
    # (since 0.37.0 no setting changes while a characterisation runs or waits: refused, busy; the guard still holds
    # for settings another route might leave)
    with pytest.raises(ApiError) as e:
        ctl.patch_settings({"dac": {"source": "Test files"}})
    assert e.value.code == "busy"
    with ctl.lock:
        ctl.settings["dac"]["source"] = "Test files"
    ctl.continue_job(job["id"], by="test", prompt=ctl.job_info(job["id"])["prompt"]["n"])
    j = _wait(ctl, job["id"], ("done", "failed", "cancelled"))
    assert j["state"] in ("cancelled", "failed") and "Signal source is now File playback" in ((j.get("cancelReason") or "") + (j.get("error") or "")), j
    assert not armed and not ctl.qa.armed


def test_a_project_ceiling_lowered_below_the_level_mid_run_stops_the_job(ctl, monkeypatch):
    armed = _spy_arm(monkeypatch)
    ctl.new_project("Loud")
    ctl.patch_settings({"session": {"dut": "device", "ceiling": 10.0}})
    job = ctl.characterise(by="test", steps=["shorted", "loopback"], level=10.0, confirm=_confirm(ctl, 10.0))
    _to_prompt(ctl, job, "loopback")
    with pytest.raises(ApiError) as e:                        # (since 0.37.0: refused, busy)
        ctl.patch_settings({"session": {"ceiling": 0.0}})
    assert e.value.code == "busy"
    with ctl.lock:
        ctl.settings["session"]["ceiling"] = 0.0
    ctl.continue_job(job["id"], by="test", prompt=ctl.job_info(job["id"])["prompt"]["n"])
    j = _wait(ctl, job["id"], ("done", "failed", "cancelled"))
    assert j["state"] in ("cancelled", "failed") and "Generator level limit is now 0 dBV" in ((j.get("cancelReason") or "") + (j.get("error") or "")), j
    assert not armed


# ---- the unit that owns the job -------------------------------------------------------------------------------------

def test_a_reconnect_to_another_unit_is_never_adopted_for_the_job_never_arms_and_keeps_nothing_under_it(ctl, monkeypatch):
    armed = _spy_arm(monkeypatch)
    monkeypatch.setattr(CH, "RATE_WAIT_S", 1.2)
    monkeypatch.setattr(CH, "CHAR_RATES", (48000, 96000))
    opened = {"n": 0}
    real_open = FakeAnalyzer.open

    def open_(self):                                          # the first open is the unit confirmed; later ones another
        info = real_open(self)
        opened["n"] += 1
        return info if opened["n"] == 1 else dataclasses.replace(info, serial="FAKE_0002")
    writes = []                                               # registers connect() and later calls wrote to the replacement: none
    real_write = FakeAnalyzer.write_register

    def write(self, reg, value):
        if opened["n"] >= 2:
            writes.append(reg)
        return real_write(self, reg, value)
    ctl.disconnect()
    monkeypatch.setattr(FakeAnalyzer, "open", open_)
    monkeypatch.setattr(FakeAnalyzer, "write_register", write)
    ctl.connect()
    ctl.qa.settle_s = 0.0
    assert ctl.qa.info.serial == "FAKE_0001"
    job = ctl.characterise(by="test", steps=["rate-wait"], confirm=_confirm(ctl))
    j = _to_prompt(ctl, job, "rate-wait")
    ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
    j = _wait(ctl, job["id"], ("done", "failed", "cancelled"))
    assert j["state"] == "cancelled" and "another analyzer" in (j.get("cancelReason") or ""), j
    assert armed and armed[0][1] == "FAKE_0001"                                   # the first arming happened ...
    assert not [a for a in armed if a[1] == "FAKE_0002"], armed                    # ... the replacement never armed
    assert writes == [], writes                     # its serial read before connect() set it up (a rate click)
    assert CH.kept(ctl.store, 48000, "unbalanced", unit="FAKE_0002") is None
    assert CH.kept(ctl.store, 96000, "unbalanced", unit="FAKE_0002") is None
    # consistent afterwards: the driver in use and the settings' rate agree
    assert int(ctl.qa.sample_rate) == int(ctl.settings["analyzer"]["rate"])


def test_an_analyzer_whose_identity_cant_be_read_is_not_characterised(ctl, monkeypatch):
    monkeypatch.setattr(ctl.qa, "info", dataclasses.replace(ctl.qa.info, serial=""))
    sheet = ctl.characterisation()["sheet"]
    with pytest.raises(ApiError) as e:
        ctl.characterise(by="test", steps=["shorted"], confirm={"key": sheet["levels"][0]["hookup"]["key"],
                                                                "checks": [True, True]})
    assert e.value.status == 409 and e.value.code == "unit_unknown"


# ---- the stream stops at once ----------------------------------------------------------------------------------------

def test_disarming_mid_record_stops_the_tone_being_handed_to_the_analyzer_at_once():
    fake = FakeAnalyzer(realtime=False, wiring={"IN L": "OUT L", "IN R": "OUT R"})
    qa = QA403(fake, sample_rate=48000, settle_s=0.0, relock_s=0.0)
    qa.connect()
    qa.arm(0.0, channels="LR")
    sent = []
    fake.on_chunk = lambda i: (sent.append(i), qa.disarm() if i == 4 else None)
    with pytest.raises(NotArmed):
        qa.record(P.CHUNK_FRAMES * 64, tone_hz=1000.0, tone_dbv=-10.0, channels="LR")
    assert len(sent) == 5, sent                                     # nothing more handed over after the withdrawal
    fake.on_chunk = None
    qa.arm(0.0, channels="LR")
    rec = qa.record(P.CHUNK_FRAMES * 4, tone_hz=1000.0, tone_dbv=-10.0, channels="LR")      # and as before otherwise
    assert np.max(np.abs(rec.left)) > 0.1
    qa.close()


# ---- prepare waits for silence --------------------------------------------------------------------------------------

def test_prepare_returns_only_once_nothing_plays_and_says_so_when_it_cant(ctl, monkeypatch):
    ctl.new_project("Loop")
    got = ctl.characterise_prepare()
    assert got["sheet"] and not ctl.qa.playing
    monkeypatch.setattr(Controller, "CHAR_PREPARE_WAIT_S", 0.2)
    monkeypatch.setattr(Controller, "_still_sounding", lambda self, readers: True)
    with pytest.raises(ApiError) as e:
        ctl.characterise_prepare()
    assert e.value.status == 409 and e.value.code == "still_playing"


# ---- no project open, nothing of the last one -------------------------------------------------------------------------

def test_with_no_project_open_the_last_projects_source_ceiling_and_wiring_count_for_nothing(ctl, monkeypatch):
    armed = _spy_arm(monkeypatch)
    ctl.new_project("A DAC")
    ctl.patch_settings({"dac": {"source": "Test files"}, "session": {"dut": "device", "ceiling": 16.5},
                        "path": {"mode": "Balanced"}})
    ctl.close_project()
    sheet = ctl.characterisation()["sheet"]
    assert not sheet["playsBlocked"]
    j = ctl.characterise(by="test", steps=["swap"], confirm=_confirm(ctl))
    j = _to_prompt(ctl, j, "never")
    assert j["state"] == "done", j
    assert armed and max(a for a, _ in armed) <= 0.0


# ---- the shorted inputs alone with a DAC source ----------------------------------------------------------------------

def test_with_a_dac_source_the_shorted_inputs_are_their_own_part_on_the_sheet(ctl):
    ctl.new_project("A DAC")
    ctl.patch_settings({"dac": {"source": "Test files"}})
    parts = {p["key"]: p for p in ctl.characterisation()["sheet"]["parts"]}
    assert parts["shorted"]["enabled"] and not parts["unbalanced"]["enabled"]
    with pytest.raises(ApiError) as e:                         # the source gate first, whatever else is sent
        ctl.characterise(by="test", steps=["loopback"])
    assert e.value.code == "dac_source_set"


# ---- the confirmation in volts above 0 dBV, the page's hookup withdrawn at start ---------------------------------------

def test_above_0_dbv_the_check_says_volts_and_no_cap_on_an_output_and_a_start_withdraws_the_pages_hookup(ctl):
    hk10 = " ".join(_level(ctl, 10.0)["hookup"]["checks"])
    assert "V RMS" in hk10 and "V peak" in hk10 and "OUT" in hk10 and "shorting cap" in hk10 and "terminator" in hk10
    assert _level(ctl, 0.0)["label"] == "0 dBV" and "0 dBV" in " ".join(_level(ctl, 0.0)["hookup"]["checks"])
    ctl.new_project("Loop")
    ctl.patch_settings({"session": {"dut": "none"}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    job = ctl.characterise(by="test", steps=["shorted"], confirm=_confirm(ctl))
    assert not ctl.hookup_info()["confirmed"]
    ctl.cancel_job(job["id"])
    _wait(ctl, job["id"], ("cancelled",))


# ---- the command line never ticks unseen checks ---------------------------------------------------------------------

def test_the_command_lines_confirm_needs_a_key_or_a_typed_yes(monkeypatch, capsys):
    from app import client as CL
    sent = []

    class Fake:
        def __init__(self, *a, **k):
            pass

        def characterisation(self):
            return {"sheet": {"levels": [{"dbv": 0.0, "hookup": {"key": "char|now", "checks": ["one", "two"]}}]}}

        def characterise(self, **kw):
            sent.append(kw)
            return {"id": "j0001"}
    monkeypatch.setattr(CL, "Client", Fake)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert CL.main(["characterise", "--confirm", "--step", "shorted"]) != 0 and not sent        # unattended: refused
    CL.main(["characterise", "--confirm", "--key", "char|seen", "--step", "shorted"])
    assert sent[-1]["confirm"] == {"key": "char|seen", "checks": [True, True]}                 # the key the person saw
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": "yes")
    CL.main(["characterise", "--confirm", "--step", "shorted"])
    assert sent[-1]["confirm"] == {"key": "char|now", "checks": [True, True]}
    assert "one" in capsys.readouterr().err


# ---- a change of rate refused part way leaves one driver, one rate, and the rate put back -----------------------------

def test_a_rate_change_refused_at_its_arming_leaves_the_driver_job_and_settings_agreeing_and_the_rate_put_back(
        ctl, monkeypatch):
    armed = []
    arm = QA403.arm

    def spy_arm(self, *a, **k):
        armed.append(int(self.sample_rate))
        return arm(self, *a, **k)
    monkeypatch.setattr(QA403, "arm", spy_arm)
    monkeypatch.setattr(CH, "RATE_WAIT_S", 1.2)
    monkeypatch.setattr(CH, "CHAR_RATES", (48000, 96000))
    drivers = []
    rate_in_job = Controller._rate_in_job

    def spy(self, ctx, rate):
        try:
            return rate_in_job(self, ctx, rate)
        finally:
            drivers.append((self.qa, ctx.qa, int(self.qa.sample_rate), int(self.settings["analyzer"]["rate"])))
    monkeypatch.setattr(Controller, "_rate_in_job", spy)
    real = Controller._char_hookup

    def moved(self, level):                  # the confirmation no longer holds once the analyzer is at 96 kHz
        hk = real(self, level)
        return dict(hk, key=hk["key"] + "|moved") if self.qa is not None and int(self.qa.sample_rate) == 96000 else hk
    monkeypatch.setattr(Controller, "_char_hookup", moved)
    job = ctl.characterise(by="test", steps=["rate-wait"], confirm=_confirm(ctl))
    while True:
        j = _wait(ctl, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            break
        ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        _past(ctl, job["id"], j["prompt"]["n"])
    assert j["state"] == "cancelled", j
    assert drivers and all(a is b and r == s for a, b, r, s in drivers), drivers
    assert [r for _, _, r, _ in drivers][-1] == 48000                     # put back
    assert ctl.qa.sample_rate == 48000 == ctl.settings["analyzer"]["rate"]
    assert armed and set(armed) == {48000}, armed                         # armed at its prompts; never at 96 kHz


# ---- with no project open, the baseline's output range is Auto, not the last project's pin ----------------------------

def test_with_no_project_open_the_baseline_never_takes_the_last_projects_output_range(ctl, monkeypatch):
    ctl.new_project("Pinned")
    ctl.patch_settings({"analyzer": {"outRange": 8}})
    ctl.close_project()
    assert ctl.session is None and ctl.settings["analyzer"]["outRange"] == 8
    pins = []
    record = QA403.record

    def spy(self, *a, **k):
        if k.get("tone_hz") is not None:
            pins.append(self.output_pin)
        return record(self, *a, **k)
    monkeypatch.setattr(QA403, "record", spy)
    job = ctl.characterise(by="test", steps=[], baseline="unbalanced", confirm=_confirm(ctl))
    while True:
        j = _wait(ctl, job["id"], ("waiting", "done", "failed", "cancelled"), timeout=120)
        if j["state"] != "waiting":
            break
        ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        _past(ctl, job["id"], j["prompt"]["n"], timeout=120)
    assert j["state"] == "done", j
    assert pins and 8 not in pins, pins
