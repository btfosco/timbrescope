"""Safety of the characterisation's own sheet (fix round 1 of the must-fix flow): a DAC source never leads to the
analyzer's outputs playing; what was confirmed (the connection, the level chosen on the sheet) is what runs, checked at
every arming; the baseline read inside the job keeps to its hookup and plays nothing in its silent step; the outputs are
silenced and the page's hookup withdrawn before the person is asked to disconnect anything; the level a run plays to is
the one chosen on the sheet, never a ceiling left over from the last project; and an input-limit trip still latched is
not cleared by a new run.

Demo mode only: a Controller over the simulated analyzer (unpaced); nothing is played to the computer's audio devices."""
import time

import pytest

import dac.native as N
from app import engine as E
from app.controller import ApiError, Controller
from app.store import Store
from qa403.analyzer import QA403


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _wait(c, jid, states, timeout=120.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never reached {states}: {c.job_info(jid)}")


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    c.qa.settle_s = 0.0
    yield c
    c.shutdown()


def _hook(c, level=0.0):
    return next(x for x in c.characterisation()["sheet"]["levels"] if x["dbv"] == level)["hookup"]


def _confirm(c, level=0.0):
    hk = _hook(c, level)
    return {"key": hk["key"], "checks": [True] * len(hk["checks"])}


def _through(c, job):
    while True:
        j = _wait(c, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            return j
        p = j["prompt"]
        kw = {"choice": "skip"} if p.get("needs") == "choice" else {}
        c.continue_job(job["id"], by="test", prompt=p["n"], **kw)
        _wait(c, job["id"], ("running", "done", "failed", "cancelled"))


def _spy_arm(monkeypatch):
    armed = []
    arm = QA403.arm

    def spy(self, ceiling_dbv=0.0, *a, **k):
        armed.append(float(ceiling_dbv))
        return arm(self, ceiling_dbv, *a, **k)
    monkeypatch.setattr(QA403, "arm", spy)
    return armed


# ---- S1: a DAC source never leads to the analyzer's outputs playing -------------------------------------------------

def test_with_a_dac_source_a_part_that_plays_is_refused_before_its_confirmation_is_taken(ctl):
    ctl.new_project("A DAC")
    ctl.patch_settings({"dac": {"source": "Test files"}})
    for kw in ({"steps": ["loopback"]}, {"steps": ["swap"]}, {"steps": ["rate-wait"]}, {"steps": [], "baseline": "unbalanced"}):
        with pytest.raises(ApiError) as e:
            ctl.characterise(by="test", confirm=_confirm(ctl), **kw)
        assert e.value.status == 409 and e.value.code == "dac_source_set", kw
        assert ctl.job is None and not ctl.qa.armed
    sheet = ctl.characterisation()["sheet"]
    assert sheet["playsBlocked"] and "Test files" in sheet["playsBlocked"]
    # the parts that play nothing still may: the shorted inputs' noise
    j = _through(ctl, ctl.characterise(by="test", steps=["shorted"], confirm=_confirm(ctl)))
    assert j["state"] == "done", j


# ---- S2: what was confirmed is what runs --------------------------------------------------------------------------

def test_the_confirmation_is_bound_to_the_connection_and_the_exact_level(ctl, monkeypatch):
    hk0, hk10 = _hook(ctl, 0.0), _hook(ctl, 10.0)
    assert hk0["key"] != hk10["key"] and "+0.0 dBV" in " ".join(hk0["checks"]) and "+10.0 dBV" in " ".join(hk10["checks"])
    serial = ctl.qa.info.serial
    assert serial not in hk0["key"]
    with pytest.raises(ApiError) as e:                       # the ticks for 0 dBV don't stand for +10 dBV
        ctl.characterise(by="test", steps=["shorted"], level=10.0, confirm=_confirm(ctl, 0.0))
    assert e.value.code == "hookup_changed"
    # another unit connected (the real one, say) after the ticks were read: refused
    conf = _confirm(ctl, 0.0)
    import dataclasses
    monkeypatch.setattr(ctl.qa, "info", dataclasses.replace(ctl.qa.info, serial=serial + "X"))
    with pytest.raises(ApiError) as e:
        ctl.characterise(by="test", steps=["shorted"], level=0.0, confirm=conf)
    assert e.value.code == "hookup_changed"


def test_a_project_ceiling_raised_after_start_never_raises_what_it_plays(ctl, monkeypatch):
    armed = _spy_arm(monkeypatch)
    ctl.new_project("Loop")
    job = ctl.characterise(by="test", steps=["loopback"], level=0.0, confirm=_confirm(ctl, 0.0))
    ctl.patch_settings({"session": {"ceiling": 17.5}})       # between the start and the job's first arming
    j = _through(ctl, job)
    assert j["state"] == "done", j
    assert armed and max(armed) <= 0.0, armed
    assert ctl.get_settings()["session"]["ceiling"] == 17.5  # and the project's own setting is left as it is


def test_the_page_hookup_path_stops_when_the_ceiling_or_hookup_changes_while_it_waits(ctl, monkeypatch):
    armed = _spy_arm(monkeypatch)
    ctl.new_project("Loop")
    ctl.patch_settings({"session": {"dut": "none"}, "path": {"mode": "Unbalanced"}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    job = ctl.characterise(by="test", steps=["shorted", "loopback"])
    _wait(ctl, job["id"], ("waiting",))
    ctl.patch_settings({"session": {"ceiling": 10.0}})        # the hookup the run started on lapses: it stops at once
    j = _wait(ctl, job["id"], ("done", "failed", "cancelled"))
    assert j["state"] == "cancelled" and "lapsed" in (j.get("cancelReason") or ""), j
    assert not armed, armed


def test_a_change_of_rate_arms_again_only_on_a_confirmation_that_still_holds(ctl, monkeypatch):
    armed = _spy_arm(monkeypatch)
    from app import characterise as CH
    monkeypatch.setattr(CH, "RATE_WAIT_S", 1.2)
    monkeypatch.setattr(CH, "CHAR_RATES", (48000, 96000))
    job = ctl.characterise(by="test", steps=["rate-wait"], level=0.0, confirm=_confirm(ctl, 0.0))
    real = Controller._char_hookup

    def moved(self, level):                                  # the connection is another one by the time it changes rate
        hk = real(self, level)
        return dict(hk, key=hk["key"] + "|moved") if self.job is not None and self.job.state == "running" else hk
    p = _wait(ctl, job["id"], ("waiting",))["prompt"]
    monkeypatch.setattr(Controller, "_char_hookup", moved)
    ctl.continue_job(job["id"], by="test", prompt=p["n"])
    j = _wait(ctl, job["id"], ("done", "failed", "cancelled"))
    assert j["state"] in ("failed", "cancelled"), j
    assert len(armed) <= 1, armed                             # armed once after the prompt at most, never again


# ---- S6: the level the run plays to is chosen on the sheet ----------------------------------------------------------

def test_with_no_project_the_last_projects_ceiling_is_not_inherited(ctl, monkeypatch):
    armed = _spy_arm(monkeypatch)
    ctl.new_project("Loud")
    ctl.patch_settings({"session": {"ceiling": 16.5}})
    ctl.close_project()
    sheet = ctl.characterisation()["sheet"]
    assert [x["dbv"] for x in sheet["levels"]] == [0.0, 10.0, 16.5] and sheet["level"] == 0.0
    assert all(x["adds"] for x in sheet["levels"])
    j = _through(ctl, ctl.characterise(by="test", steps=["loopback"], confirm=_confirm(ctl, 0.0)))
    assert j["state"] == "done" and max(armed) <= 0.0, armed


def test_in_a_project_the_level_chosen_is_capped_only_by_the_analyzers_own_limit(ctl, monkeypatch):
    armed = _spy_arm(monkeypatch)
    ctl.new_project("Quiet")
    assert ctl.get_settings()["session"]["ceiling"] == 0.0
    j = _through(ctl, ctl.characterise(by="test", steps=["swap"], level=16.5, confirm=_confirm(ctl, 16.5)))
    assert j["state"] == "done", j
    assert max(armed) == pytest.approx(16.5) and ctl.get_settings()["session"]["ceiling"] == 0.0
    with pytest.raises(ApiError) as e:
        ctl.characterise(by="test", steps=["swap"], level=12.0, confirm=_confirm(ctl, 0.0))
    assert e.value.code == "bad_request"                      # only the levels the sheet offers


# ---- S3: the baseline inside the job -------------------------------------------------------------------------------

def test_the_baseline_plays_nothing_in_its_silent_step_and_stops_when_its_hookup_lapses(ctl, monkeypatch):
    seen = []
    record = QA403.record

    def spy(self, *a, **k):
        seen.append((step["m"], bool(self.armed)))
        return record(self, *a, **k)
    monkeypatch.setattr(QA403, "record", spy)
    step = {"m": None}
    for m in ("noise", "thd"):
        real = E.ACQUIRE[m]

        def acq(ctx, m=m, real=real):
            step["m"] = m
            if m == "thd":                                    # a settings change that lapses the page's hookup
                ctl.patch_settings({"session": {"dut": "device"}})
            return real(ctx)
        monkeypatch.setitem(E.ACQUIRE, m, acq)
    armed = _spy_arm(monkeypatch)
    ctl.new_project("Loop")
    ctl.patch_settings({"session": {"dut": "none"}, "path": {"mode": "Unbalanced"}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    j = _through(ctl, ctl.characterise(by="test", steps=["loopback"], baseline="unbalanced"))
    assert not [a for m, a in seen if m == "noise" and a], seen        # the noise step read with the outputs disarmed
    assert j["state"] in ("failed", "cancelled"), j                     # its hookup lapsed: it stopped
    n_after = len([s for s in seen if s[0] == "thd"])
    assert n_after <= 1 and not [a for a in armed[-1:] if a > 0.0], (seen, armed)


# ---- S4: silence first ---------------------------------------------------------------------------------------------

def test_opening_the_sheet_silences_the_outputs_and_withdraws_the_pages_hookup(ctl):
    ctl.new_project("Loop")
    ctl.patch_settings({"session": {"dut": "none"}, "analyzer": {"idle": "Keep playing"}, "thd": {"fft": 8192}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    ctl.wait_job(ctl.run("thd")["id"], 60)
    assert ctl.status()["outputOn"]                           # the tone kept between runs plays
    got = ctl.characterise_prepare()
    assert not ctl.status()["outputOn"] and not ctl.qa.armed and not ctl.hookup_info()["confirmed"]
    assert got["sheet"] and any("before the sheet" in e["text"] for e in ctl.log())


# ---- S8: an input-limit trip still latched stays said --------------------------------------------------------------

def test_a_new_silent_run_does_not_clear_an_input_limit_trip_still_latched(ctl):
    ctl.new_project("Loop")
    with ctl.lock:
        ctl.qa.input_over = {"read": "41 V peak", "words": "too much"}
        ctl._alert("inputLimit", "Level & distortion, r0001")
        ctl._alert("clipped", "Level & distortion, r0001")
    ctl.patch_settings({"noise": {"fft": 8192}})
    job = ctl.run("noise")
    with ctl.lock:                                            # as it starts, before anything it reads could say it again
        assert "inputLimit" in ctl.alerts and "clipped" not in ctl.alerts
    ctl.wait_job(job["id"], 60)
