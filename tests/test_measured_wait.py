"""Since 0.53.0 the characterisation's Sample-rate settling time also times the clock's relock at each rate, by
measure_relock's own readings, and saves it where measure_relock saves it, so "Measured" waits by it; the window says
the wait in force and where it comes from.

The simulated analyzer only, unpaced: a Controller in demo mode, and for the timing itself the same simulation with the
demo flag off, its first readings after a change made noisy by the test (a clock that takes some seconds) and the
timing's clock stepped by the test. The driver's wait is computed as on a real unit and not served in real time
(QA403.wait_for_clock returns at once here). Nothing is played to the computer's audio devices."""
import itertools
import threading
import time

import numpy as np
import pytest

import dac.native as N
from app import baseline as BL
from app import characterise as CH
from app.controller import ApiError, Controller
from app.store import Store
from qa403.analyzer import QA403

BY = "the test"
RATES = (48000, 96000, 192000)


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    c.qa.settle_s = 0.0
    c.RELOCK_POLL_S = 0.0
    yield c
    c.shutdown()


def _confirm(c, dbv=0.0):
    hk = next(x for x in c.characterisation()["sheet"]["levels"] if x["dbv"] == dbv)["hookup"]
    return {"key": hk["key"], "checks": [True] * len(hk["checks"])}


def _run(c, steps, wiring=None, until=None, timeout=240.0):
    """Start a characterisation and answer its prompts to its end (or until `until(job)`)."""
    job = c.characterise(by=BY, steps=steps, confirm=_confirm(c), wiring=wiring)
    end = time.monotonic() + timeout
    seen = None
    while time.monotonic() < end:
        j = c.job_info(job["id"])
        if until is not None and until(j):
            return j
        if j["state"] in ("done", "failed", "cancelled"):
            return j
        if j["state"] == "waiting" and j.get("prompt") and j["prompt"].get("n") != seen:
            seen = j["prompt"]["n"]
            c.continue_job(job["id"], by=BY, prompt=seen)
        time.sleep(0.01)
    raise AssertionError(f"the characterisation didn't end: {c.job_info(job['id'])}")


def _real(c, monkeypatch, noisy=4, alternate=False):
    """The simulated analyzer as a real unit would stand (demo off), its loopback fitted, its clock taking some
    readings to settle after each change: the first `noisy` 1 kHz readings of each new driver carry noise of a falling
    level (or, `alternate`, of two levels in turn for ever: it never holds steady). The timing's clock steps 3 s at
    each look, so the times are the same on any machine."""
    c.settings["analyzer"]["demo"] = False
    c.qa.transport.wiring = {"IN L": "OUT L", "IN R": "OUT R"}
    monkeypatch.setattr(QA403, "wait_for_clock", lambda self, progress=None, cancelled=None: None)
    step = itertools.count()
    c._relock_clock = lambda: 3.0 * next(step)
    rec0 = QA403.record
    rng = np.random.default_rng(7)

    def record(self, n, *a, **kw):
        rec = rec0(self, n, *a, **kw)
        if kw.get("tone_hz") == c.RELOCK_TONE_HZ and n == 32768:
            k = self.__dict__.get("_reads", 0)
            self._reads = k + 1
            level = (-30.0 if k % 2 else -50.0) if alternate else (-30.0 - 10.0 * k if k < noisy else None)
            if level is not None:
                rec.left = rec.left + rng.normal(0.0, 10 ** (level / 20.0), len(rec.left))
        return rec
    monkeypatch.setattr(QA403, "record", record)


def _kept(c):
    return c.store.baselines().get(c.qa.info.serial) or {}


# ---- B1, B2: the figure saved per rate and wiring, and the driver's wait following it ------------------------------

@pytest.mark.parametrize("wiring", ["unbalanced", "balanced"])
def test_the_option_times_the_clock_at_each_rate_and_measured_waits_by_it_at_once(ctl, monkeypatch, wiring):
    _real(ctl, monkeypatch)
    if wiring == "balanced":
        ctl.qa.transport.wiring = {"IN L": "OUT L±", "IN R": "OUT R±"}
    j = _run(ctl, ["rate-wait"], wiring=wiring)
    assert j["state"] == "done", j
    kept = _kept(ctl)
    for r in RATES:
        e = kept[BL.key(r, wiring)]
        # the first steady reading of the five, after four noisy ones: 6 + 9 * 4 s on the stepped clock
        assert e["relock"] == 42.0 and e["relockReadings"][4]["t"] == 42.0 and e["relockAt"], e
        assert e["relockOnly"] is True and e["wiring"] == wiring and e["rate"] == r
        assert BL.key(r, "balanced" if wiring == "unbalanced" else "unbalanced") not in kept
    # the driver's wait at the rate in use is the new figure's, half again over, with no restart
    assert ctl.qa.relock_s == pytest.approx(63.0)
    rw = ctl.status()["rateWait"]
    assert rw["source"] == "timed" and rw["seconds"] == 63.0 and rw["relockS"] == 42.0 and rw["rate"] == ctl.qa.sample_rate
    # the option's own figure stays as it was: waitsS from the 87 s records, in the characterisation's records
    fig = CH.kept(ctl.store, 48000, wiring, unit=ctl.qa.info.serial)
    assert set(fig["waitsS"]) == {"48000", "96000", "192000"} and "relock" not in fig
    # each rate's line says what was timed
    res = j["results"][0]
    for r in RATES:
        line = next(x["words"] for x in res["endingRates"] if x["rate"] == r)
        assert "the clock took 42 s to settle after a change of rate, and Measured now waits 63 s" in line, line


def test_the_same_readings_as_the_script_route(ctl, monkeypatch):
    # one code path: measure_relock and the characterisation both time with _time_relock
    calls = []
    real = Controller._time_relock

    def spy(self, qa, chans, stop, holds):
        calls.append(chans)
        return real(self, qa, chans, stop, holds)
    monkeypatch.setattr(Controller, "_time_relock", spy)
    _real(ctl, monkeypatch)
    assert _run(ctl, ["rate-wait"])["state"] == "done"
    assert calls == ["L", "L", "L"]
    monkeypatch.setattr(ctl, "connect", lambda **kw: None)            # the simulated analyzer stays: never a real one
    hk = ctl.hookup_info()
    ctl.confirm_hookup([True] * len(hk["checks"]), by=BY, key=hk["key"])
    ctl.qa._reads = 0                                                  # (the same driver: its clock settling again)
    out = ctl.measure_relock(by=BY)
    assert len(calls) == 4 and out["relockS"] == 42.0 and out["waitS"] == 63.0


def test_a_timing_that_gives_up_saves_what_the_script_route_saves_and_says_so(ctl, monkeypatch):
    _real(ctl, monkeypatch, alternate=True)
    j = _run(ctl, ["rate-wait"])
    assert j["state"] == "done", j
    for r in RATES:
        e = _kept(ctl)[BL.key(r, "unbalanced")]
        assert e["relock"] is None and e["relockAt"] and e["relockReadings"]
        line = next(x["words"] for x in j["results"][0]["endingRates"] if x["rate"] == r)
        assert "the clock did not settle within 120 s of a change of rate, so Measured waits its least, 45 s" in line
    assert ctl.qa.relock_s == 45.0
    assert ctl.status()["rateWait"]["source"] == "gaveUp"


def test_never_under_45_s(ctl, monkeypatch):
    _real(ctl, monkeypatch, noisy=0)                       # steady at once: 6 s on the stepped clock
    assert _run(ctl, ["rate-wait"])["state"] == "done"
    assert _kept(ctl)[BL.key(48000, "unbalanced")]["relock"] == 6.0
    assert ctl.qa.relock_s == 45.0 and ctl.status()["rateWait"]["seconds"] == 45.0
    assert BL.relock_wait("Measured", {"relock": 6.0}) == 45.0 and BL.relock_wait("Measured", {}) == 45.0


def test_the_option_not_ticked_times_nothing(ctl, monkeypatch):
    _real(ctl, monkeypatch)
    plays = []
    real = Controller._time_relock
    monkeypatch.setattr(Controller, "_time_relock", lambda self, *a: plays.append(1) or real(self, *a))
    j = _run(ctl, ["shorted"])                             # (a run of its own, on the bench the simulation has)
    assert j["state"] == "done", j
    assert plays == [] and not any("relockAt" in e for e in _kept(ctl).values())
    assert not any("clock" in x["words"] for x in j["results"][0]["endingRates"])
    assert ctl.status()["rateWait"]["source"] == "untimed"
    # the sheet's plan without the option makes no unwaited change of rate
    assert all(w for _r, w in CH.plan_changes(["unbalanced", "baseline:unbalanced"], 48000))


def test_the_sheet_counts_the_new_part(ctl):
    with_clock = CH.plan_changes(["rate-wait"], 48000)
    # each rate: the change into it for the 87 s record, then away and back for the clock (unwaited), then back
    assert [r for r, _ in with_clock] == [96000, 48000, 96000, 48000, 96000, 48000, 96000, 192000, 96000, 192000, 48000]
    assert [w for _, w in with_clock].count(False) == 10
    assert CH.RUN_MINUTES["rate-wait"] == 8.0 and CH.PART_MINUTES["rate-wait"] == 8.0
    opt = next(o for o in ctl.characterisation()["sheet"]["options"] if o["key"] == "rate-wait")
    assert "how long the analyzer's clock takes to settle" in opt["beside"] and "at least 45 s" in opt["beside"]


# ---- B5: demo mode -----------------------------------------------------------------------------------------------

def test_demo_mode_runs_the_part_saves_nothing_and_says_so(ctl, monkeypatch):
    timed = []
    real = Controller._time_relock

    def spy(self, *a):
        out = real(self, *a)
        timed.append(out)
        return out
    monkeypatch.setattr(Controller, "_time_relock", spy)
    j = _run(ctl, ["rate-wait"])
    assert j["state"] == "done", j
    assert len(timed) == 3 and all(s is not None for _, s in timed)      # the simulated clock steady at once
    assert not any("relockAt" in e for e in _kept(ctl).values())
    lines = j["results"][0]["endingRates"]
    assert {"rate": None, "words": "The simulated analyzer has no clock to settle: nothing was timed."} in lines
    assert not any("the clock took" in x["words"] for x in lines)
    assert ctl.status()["rateWait"]["source"] == "demo"
    with pytest.raises(ApiError) as e:                                     # the script route still refuses demo mode
        ctl.measure_relock(by=BY)
    assert e.value.code == "demo"


# ---- Stop, Outputs off and a withdrawn hookup during the new part ------------------------------------------------

@pytest.mark.parametrize("how", ["stop", "outputs_off", "withdraw"])
def test_a_stop_during_the_timing_ends_it_with_nothing_saved_for_it(ctl, monkeypatch, how):
    _real(ctl, monkeypatch, alternate=True)
    reached, gate = threading.Event(), threading.Event()
    rec1 = QA403.record

    def record(self, n, *a, **kw):
        if kw.get("tone_hz") == ctl.RELOCK_TONE_HZ and n == 32768 and self.__dict__.get("_reads", 0) == 2:
            reached.set()
            assert gate.wait(20)
        return rec1(self, n, *a, **kw)
    monkeypatch.setattr(QA403, "record", record)
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("j", _run(ctl, ["rate-wait"])))
    t.start()
    assert reached.wait(120)
    jid = ctl.job.id
    if how == "stop":
        ctl.cancel_job(jid)
    elif how == "outputs_off":
        ctl.outputs_off()
    else:
        ctl.revoke_hookup()
    gate.set()
    t.join(60)
    j = out["j"]
    assert j["state"] == "cancelled", j
    assert not any("relockAt" in e for e in _kept(ctl).values())        # nothing saved for the new part
    # the option's own figure for the rate read before it stands
    assert "48000" in (CH.kept(ctl.store, 48000, "unbalanced", unit=ctl.qa.info.serial) or {}).get("waitsS", {})
    assert ctl.qa.armed is False


# ---- B3: the words of the wait in force --------------------------------------------------------------------------

def test_the_wait_in_force_and_its_source_in_each_state():
    kept = {"96000|unbalanced": {"rate": 96000, "wiring": "unbalanced", "at": "2026-12-21T10:00:00Z", "relock": 42.0,
                                 "relockAt": "2026-12-21T10:00:00Z"},
            "48000|unbalanced": {"rate": 48000, "wiring": "unbalanced", "at": "2026-12-21T10:00:00Z", "relock": None,
                                 "relockAt": "2026-12-21T10:00:00Z"}}
    f = BL.rate_wait_info
    assert f("Measured", kept, 96000, "unbalanced", False) == {"seconds": 63.0, "setting": "Measured", "rate": 96000,
                                                               "source": "timed", "relockS": 42.0,
                                                               "relockAt": "2026-12-21T10:00:00Z"}
    assert f("Measured", kept, 48000, "unbalanced", False)["source"] == "gaveUp"
    assert f("Measured", kept, 48000, "unbalanced", False)["seconds"] == 45.0
    assert f("Measured", kept, 192000, "unbalanced", False)["source"] == "untimed"
    assert f("Measured", kept, 192000, "unbalanced", False)["seconds"] == 45.0
    assert f(60, kept, 96000, "unbalanced", False)["source"] == "fixed" and f(60, kept, 96000, "unbalanced", False)["seconds"] == 60.0
    assert f(0, kept, 96000, "unbalanced", False)["source"] == "none"
    assert f("Measured", kept, 96000, "unbalanced", True)["source"] == "demo"
    # the timed figure is the one unit_of gives the driver, whatever wiring timed it
    assert f("Measured", kept, 96000, "balanced", False)["seconds"] == BL.relock_wait("Measured", BL.unit_of(kept, 96000, "balanced"))


def test_the_window_says_the_wait_in_force_in_one_wording():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "panels.js").read_text(encoding="utf-8")
    assert "QA.rateWaitWords = " in js and js.count("QA.rateWaitWords(") == 1
    for words in ("': not timed on this analyzer yet. '", "Characterise… with Sample-rate settling time ticked times it.",
                  "': this analyzer’s clock took '", "' to settle at '", "', timed on '"):
        assert words in js, words
    assert "Once a script has timed" not in js
