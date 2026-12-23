"""Since 0.53.0 the characterisation's Sample-rate settling time also times the clock's relock at each rate, by
measure_relock's own readings, and saves it where measure_relock saves it, so "Measured" waits by it; the window says
the wait in force and where it comes from.

The simulated analyzer only, on virtual time: a Controller in demo mode, and for the timing itself the same simulation
with the demo flag off. Every clock the timing and the driver's waits read (the driver's change of rate, its wait after
it, the timing's readings and its own waits, the characterisation's record times) runs on one virtual clock that only
the test moves: a record moves it by the record's length, a wait by the wait. The simulated clock settles a given time
after each change: until then each 1 kHz reading carries noise of one of two levels in turn (never steady). So every
figure is the same on any machine, and no wait is served in real time. Nothing is played to the computer's audio
devices."""
import json
import math
import threading
import time
import types

import numpy as np
import pytest

import dac.native as N
from app import baseline as BL
from app import characterise as CH
from app.controller import ApiError, Controller
from app.store import Store
from qa403 import analyzer as QAMOD
from qa403 import measure as M
from qa403.analyzer import QA403
from qa403.errors import NotArmed

BY = "the test"
RATES = (48000, 96000, 192000)


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _make(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    c.qa.settle_s = 0.0
    return c


@pytest.fixture
def ctl(tmp_path):
    c = _make(tmp_path)
    yield c
    c.shutdown()


def _confirm(c, dbv=0.0):
    hk = next(x for x in c.characterisation()["sheet"]["levels"] if x["dbv"] == dbv)["hookup"]
    return {"key": hk["key"], "checks": [True] * len(hk["checks"])}


def _run(c, steps, wiring=None, until=None, timeout=300.0, wire=False):
    """Start a characterisation and answer its prompts to its end (or until `until(job)`). wire: the simulated bench
    rewired as each prompt asks (demo mode does it itself; with the demo flag off the test does)."""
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
            step = j["prompt"].get("step")
            if wire and step in Controller._CHAR_DEMO_WIRING:
                c.qa.transport.wiring = dict(Controller._CHAR_DEMO_WIRING[step])
            c.continue_job(job["id"], by=BY, prompt=seen)
        time.sleep(0.01)
    raise AssertionError(f"the characterisation didn't end: {c.job_info(job['id'])}")


class VT:
    """The one virtual clock: now() and sleep(); a log of the analyzer's changes of rate and records on it."""

    def __init__(self):
        self.t = 1000.0
        self.log = []

    def now(self):
        return self.t

    def sleep(self, s):
        if s and s > 0:
            self.t += float(s)


def _vclock(c, monkeypatch):
    """Everything the timing and the driver's waits read, on one virtual clock (VT)."""
    vt = VT()
    c._relock_clock = vt.now
    c._relock_sleep = lambda stop, s: (vt.sleep(s), stop.is_set())[1]
    monkeypatch.setattr(CH, "_clock", vt.now)
    monkeypatch.setattr(QAMOD, "_RATE_CHANGED_AT", {})
    conn0 = QA403.connect

    def connect(self, *a, **kw):
        info = conn0(self, *a, **kw)
        if self.rate_written:
            QAMOD._RATE_CHANGED_AT[info.serial] = vt.t
            vt.log.append({"kind": "rate", "t": vt.t, "rate": self.sample_rate})
        self.rate_changed_at = QAMOD._RATE_CHANGED_AT.get(info.serial)
        return info
    monkeypatch.setattr(QA403, "connect", connect)
    monkeypatch.setattr(QA403, "clock_settling", lambda self: 0.0 if self.rate_changed_at is None or self.relock_s <= 0
                        else max(0.0, self.rate_changed_at + self.relock_s - vt.t))

    def wait_for_clock(self, progress=None, cancelled=None):
        while True:
            left = self.clock_settling()
            if left <= 0 or (cancelled is not None and cancelled()):
                return
            if progress is not None:
                progress(left)
            vt.sleep(min(0.5, left))
    monkeypatch.setattr(QA403, "wait_for_clock", wait_for_clock)
    return vt


def _real(c, monkeypatch, clock=42.0, tone=True, trip_at=None, on_read=None):
    """The simulated analyzer as a real unit would stand (demo off), its loopback fitted, on virtual time, its clock
    settling `clock` seconds after each change (a number, or {rate: seconds}; math.inf: never): until then each 1 kHz
    reading of the timing carries noise of one of two levels in turn. tone False: no tone reaches IN L in the timing's
    readings. trip_at: that timing reading (from 1) reads past the inputs' limit. on_read(qa, k): told before each
    timing reading."""
    vt = _vclock(c, monkeypatch)
    c.settings["analyzer"]["demo"] = False
    c.qa.transport.wiring = {"IN L": "OUT L", "IN R": "OUT R"}
    rec0 = QA403.record
    rng = np.random.default_rng(7)
    vt.reads = 0

    def record(self, n, *a, **kw):
        relock = kw.get("tone_hz") == c.RELOCK_TONE_HZ and n == 32768
        if relock:
            vt.reads += 1
            if on_read is not None:
                on_read(self, vt.reads)
        start = vt.t
        rec = rec0(self, n, *a, **kw)
        vt.sleep(n / self.sample_rate)
        changed = self.rate_changed_at
        vt.log.append({"kind": "rec", "t": start, "end": vt.t, "rate": self.sample_rate, "changed": changed, "n": n,
                       "relock": relock, "outRange": rec.output_range, "armed": self.armed})
        if relock:
            settle = clock.get(self.sample_rate, 0.0) if isinstance(clock, dict) else clock
            if not tone:
                rec.left = rng.normal(0.0, 1e-5, len(rec.left))
            elif changed is not None and start - changed < settle:
                rec.left = rec.left + rng.normal(0.0, 10 ** ((-40.0 if vt.reads % 2 else -50.0) / 20.0), len(rec.left))
            if trip_at is not None and vt.reads == trip_at:
                self.input_over = {"channel": "L", "peakV": 12.0, "read": "IN L read 12.0 V peak",
                                   "words": "IN L read 12.0 V peak, more than the 10 V peak this app lets the analyzer's "
                                            "inputs take: the outputs were silenced."}
                self.ceiling_dbv = None
                rec.over_input = True
        return rec
    monkeypatch.setattr(QA403, "record", record)
    return vt


def _kept(c):
    return c.store.baselines().get(c.qa.info.serial) or {}


def _script(c, monkeypatch, vt, log_rates=False):
    """Ready for POST /analyzer/relock on the simulated analyzer: its connections kept (never a real one), each call a
    change of rate on the virtual clock, the loopback cabled as the Signal path says (balanced, by default), the hookup
    confirmed."""
    def connect(**kw):
        c.qa.rate_changed_at = vt.t
        if log_rates:
            vt.log.append({"kind": "rate", "t": vt.t, "rate": kw.get("rate")})
    monkeypatch.setattr(c, "connect", connect)
    c.qa.transport.wiring = {"IN L": "OUT L±", "IN R": "OUT R±"}
    hk = c.hookup_info()
    c.confirm_hookup([True] * len(hk["checks"]), by=BY, key=hk["key"])


def _d(rate):
    """How long one of the timing's records lasts at `rate` (its readings are timed at their record's end)."""
    return 32768 / rate


def _ending(j, rate):
    return next(x["words"] for x in j["results"][0]["endingRates"] if x["rate"] == rate)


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
        # readings start a second apart from the change back; the first clean one starts 42 s after it, and is timed
        # at its record's end
        assert e["relock"] == pytest.approx(42.0 + _d(r), abs=0.01) and e["relockAt"], e
        assert all(x["tone"] for x in e["relockReadings"]) and e["relockReadings"][-1]["t"] - e["relock"] >= 10.0
        assert e["relockOnly"] is True and e["wiring"] == wiring and e["rate"] == r and "relockGaveUp" not in e
        assert BL.key(r, "balanced" if wiring == "unbalanced" else "unbalanced") not in kept
    # the driver's wait at the rate in use is the new figure's, 1.5 times, with no restart
    here = kept[BL.key(ctl.qa.sample_rate, wiring)]["relock"]
    assert ctl.qa.relock_s == pytest.approx(1.5 * here)
    rw = ctl.status()["rateWait"]
    assert rw["source"] == "timed" and rw["seconds"] == round(1.5 * here, 1) and rw["relockS"] == here
    assert rw["rate"] == ctl.qa.sample_rate and rw["gaveUpAt"] is None
    # the option's own figure stays as it was: waitsS from the 87 s records, in the characterisation's records
    fig = CH.kept(ctl.store, 48000, wiring, unit=ctl.qa.info.serial)
    assert set(fig["waitsS"]) == {"48000", "96000", "192000"} and "relock" not in fig
    # each rate's line says what was timed (F7)
    for r in RATES:
        fig = kept[BL.key(r, wiring)]["relock"]
        assert _ending(j, r).endswith(f" The clock took {fig:.0f} s to settle after a change to {r / 1000:g} kHz. Measured "
                                      f"now waits {1.5 * fig:.0f} s."), _ending(j, r)


def test_the_same_readings_as_the_script_route(ctl, monkeypatch):
    # one code path: measure_relock and the characterisation both time with _time_relock
    calls = []
    real = Controller._time_relock

    def spy(self, qa, chans, stop, holds, expect=None):
        calls.append(chans)
        return real(self, qa, chans, stop, holds, expect)
    monkeypatch.setattr(Controller, "_time_relock", spy)
    vt = _real(ctl, monkeypatch)
    assert _run(ctl, ["rate-wait"])["state"] == "done"
    assert calls == ["L", "L", "L"]
    _script(ctl, monkeypatch, vt)
    out = ctl.measure_relock(by=BY)
    assert len(calls) == 4 and out["relockS"] == pytest.approx(42.0 + _d(48000), abs=0.01)
    assert out["waitS"] == pytest.approx(1.5 * out["relockS"])


def test_a_timing_that_gives_up_saves_it_beside_and_says_so(ctl, monkeypatch):
    _real(ctl, monkeypatch, clock=math.inf)
    j = _run(ctl, ["rate-wait"])
    assert j["state"] == "done", j
    for r in RATES:
        e = _kept(ctl)[BL.key(r, "unbalanced")]
        assert "relock" not in e and "relockAt" not in e and e["relockGaveUp"]["at"] and e["relockGaveUp"]["readings"]
        assert _ending(j, r).endswith(f" THD+N did not hold steady within 120 s after a change to {r / 1000:g} kHz, so the "
                                      "clock was not timed. Measured waits 45 s.")
    assert ctl.qa.relock_s == 45.0
    rw = ctl.status()["rateWait"]
    assert rw["source"] == "gaveUp" and rw["gaveUpAt"] and rw["relockS"] is None


def test_never_under_45_s(ctl, monkeypatch):
    _real(ctl, monkeypatch, clock=0.0)                    # steady at once: the first reading, at its record's end
    assert _run(ctl, ["rate-wait"])["state"] == "done"
    assert _kept(ctl)[BL.key(48000, "unbalanced")]["relock"] == pytest.approx(_d(48000), abs=0.01)
    assert ctl.qa.relock_s == 45.0 and ctl.status()["rateWait"]["seconds"] == 45.0
    assert BL.relock_wait("Measured", {"relock": 6.0}) == 45.0 and BL.relock_wait("Measured", {}) == 45.0


def test_the_option_not_ticked_times_nothing(ctl, monkeypatch):
    _real(ctl, monkeypatch)
    plays = []
    real = Controller._time_relock
    monkeypatch.setattr(Controller, "_time_relock", lambda self, *a: plays.append(1) or real(self, *a))
    j = _run(ctl, ["shorted"])                             # (a run of its own, on the bench the simulation has)
    assert j["state"] == "done", j
    assert plays == [] and not any("relockAt" in e or "relockGaveUp" in e for e in _kept(ctl).values())
    assert not any("clock" in x["words"] for x in j["results"][0]["endingRates"])
    assert ctl.status()["rateWait"]["source"] == "untimed"
    # the sheet's plan without the option makes no unwaited change of rate
    assert all(w for _r, w in CH.plan_changes(["unbalanced", "baseline:unbalanced"], 48000))


def test_the_sheet_counts_the_new_part(ctl):
    with_clock = CH.plan_changes(["rate-wait"], 48000)
    # each rate: the change into it for the 87 s record, then away and back for the clock (unwaited), then back
    assert [r for r, _ in with_clock] == [96000, 48000, 96000, 48000, 96000, 48000, 96000, 192000, 96000, 192000, 48000]
    assert [w for _, w in with_clock].count(False) == 10
    assert CH.RUN_MINUTES["rate-wait"] == 9.0 and CH.PART_MINUTES["rate-wait"] == 9.0
    sheet = ctl.characterisation()["sheet"]
    opt = next(o for o in sheet["options"] if o["key"] == "rate-wait")
    # (F7) its minutes as the sheet's estimate gives them, said once
    m = round(sheet["minutes"]["rate-wait"]["minutes"])
    assert opt["beside"] == (f"Takes about {m} minutes. At 48, 96 and 192 kHz it changes to that sample rate and times "
                             "two things: when the sampling phase of a recorded tone stops stepping, from an 87-second "
                             "record, and how long the analyzer's clock takes to settle, until the THD+N of a 1 kHz tone "
                             "holds steady. With Sample-rate settling time set to Measured, the analyzer then waits 1.5 "
                             "times the clock's time at that rate, and at least 45 s.")
    stages = [s["words"] for s in sheet["stages"] + sheet["stagesBalanced"] if s["stage"].startswith("rate-wait")]
    assert stages and not any("minute" in w for w in stages)


# ---- B5: demo mode -----------------------------------------------------------------------------------------------

def test_demo_mode_runs_the_part_saves_nothing_and_says_so(ctl, monkeypatch):
    vt = _vclock(ctl, monkeypatch)
    slept = []
    sleep0 = ctl._relock_sleep
    ctl._relock_sleep = lambda stop, s: (slept.append(s), sleep0(stop, s))[1]
    timed = []
    real = Controller._time_relock

    def spy(self, *a):
        out = real(self, *a)
        timed.append(out)
        return out
    monkeypatch.setattr(Controller, "_time_relock", spy)
    j = _run(ctl, ["rate-wait"])
    assert j["state"] == "done", j
    assert len(timed) == 3 and all(o == "steady" for _, _, o in timed)      # the simulated clock steady at once
    assert not any("relockAt" in e or "relockGaveUp" in e for e in _kept(ctl).values())
    lines = j["results"][0]["endingRates"]
    assert {"rate": None, "words": "The simulated analyzer has no clock to settle, so no clock time was saved."} in lines
    assert not any("The clock took" in x["words"] for x in lines)
    assert ctl.status()["rateWait"]["source"] == "demo"
    # the simulated analyzer is not held at the other rate (no clock to leave): only the timing's own waits
    assert slept and max(slept) <= 1.0 and len([x for x in vt.log if x["kind"] == "rate"]) >= 9
    with pytest.raises(ApiError) as e:                                     # the script route still refuses demo mode
        ctl.measure_relock(by=BY)
    assert e.value.code == "demo"


# ---- Stop, Outputs off and a withdrawn hookup during the new part ------------------------------------------------

@pytest.mark.parametrize("how", ["stop", "outputs_off", "withdraw"])
def test_a_stop_during_the_timing_ends_it_with_nothing_saved_for_it(ctl, monkeypatch, how):
    reached, gate = threading.Event(), threading.Event()

    def on_read(qa, k):
        if k == 3:
            reached.set()
            assert gate.wait(20)
    _real(ctl, monkeypatch, clock=math.inf, on_read=on_read)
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
    assert not any("relockAt" in e or "relockGaveUp" in e for e in _kept(ctl).values())   # nothing saved for the new part
    # the option's own figure for the rate read before it stands
    assert "48000" in (CH.kept(ctl.store, 48000, "unbalanced", unit=ctl.qa.info.serial) or {}).get("waitsS", {})
    assert ctl.qa.armed is False
    # (F7) the cause, said on that rate's line
    cause = "the hookup was withdrawn" if how == "withdraw" else "the run was stopped"
    assert _ending(j, 48000).endswith(f" The clock was not timed: {cause}."), _ending(j, 48000)


# ---- F1: no later record starts on a clock that has not settled ----------------------------------------------------

@pytest.mark.parametrize("setting", ["Measured", 0, 20, 60])
def test_the_swap_at_192_khz_starts_no_sooner_than_the_new_wait_after_the_last_change(ctl, monkeypatch, setting):
    # the reviewers' case: from 48 kHz with the swap, the straight readings end at 192 kHz, the clock is timed last at
    # 192 kHz, and no change of rate follows it before the swap
    assert ctl.qa.sample_rate == 48000
    if setting != "Measured":
        ctl.patch_settings({"analyzer": {"relock": setting}})
    vt = _real(ctl, monkeypatch, clock={48000: 20.0, 96000: 20.0, 192000: 50.0})
    j = _run(ctl, ["rate-wait", "swap"], wire=True)
    assert j["state"] == "done", j
    fig = _kept(ctl)[BL.key(192000, "unbalanced")]["relock"]
    assert fig == pytest.approx(50.0 + _d(192000), abs=0.01)
    recs = [x for x in vt.log if x["kind"] == "rec"]
    last = max(i for i, x in enumerate(recs) if x["relock"] and x["rate"] == 192000)
    after = recs[last + 1]                                 # the next record: the swap's, at 192 kHz, no change between
    assert after["rate"] == 192000 and after["changed"] == recs[last]["changed"]
    assert after["t"] - after["changed"] >= 75.0 and after["t"] - after["changed"] >= 1.5 * fig - 1e-6


def test_after_a_timing_with_no_figure_the_wait_is_at_least_the_runs_own(ctl, monkeypatch):
    ctl.patch_settings({"analyzer": {"relock": 60}})
    # the tone never reaches the timing at 192 kHz: no figure; the others settle at once
    state = {"tone": True}
    vt = _real(ctl, monkeypatch, clock=0.0, on_read=lambda qa, k: state.update(tone=qa.sample_rate != 192000))
    rec1 = QA403.record

    def record(self, n, *a, **kw):
        rec = rec1(self, n, *a, **kw)
        if kw.get("tone_hz") == ctl.RELOCK_TONE_HZ and n == 32768 and not state["tone"]:
            rec.left = np.random.default_rng(3).normal(0.0, 1e-5, len(rec.left))      # (a cable off: noise alone)
        return rec
    monkeypatch.setattr(QA403, "record", record)
    j = _run(ctl, ["rate-wait", "swap"], wire=True)
    assert j["state"] == "done", j
    assert _ending(j, 192000).endswith(" The tone did not arrive on IN L, so the clock was not timed. Check the loopback.")
    assert "relock" not in _kept(ctl).get(BL.key(192000, "unbalanced"), {})
    recs = [x for x in vt.log if x["kind"] == "rec"]
    last = max(i for i, x in enumerate(recs) if x["relock"] and x["rate"] == 192000)
    after = recs[last + 1]
    assert after["changed"] == recs[last]["changed"] and after["t"] - after["changed"] >= 60.0


# ---- F2: a new timing never shortens a wait, and one figure serves a rate ------------------------------------------

def _entry(rate, wiring, at, relock=None, relock_at=None, gave=None):
    e = {"rate": rate, "wiring": wiring, "at": at, "serial": "S", "relockOnly": True}
    if relock is not None:
        e["relock"], e["relockAt"] = relock, relock_at
    if gave is not None:
        e["relockGaveUp"] = {"at": gave, "readings": []}
    return e


@pytest.mark.parametrize("dates", ["balanced older", "balanced newer"])
def test_the_longest_figure_serves_the_rate_whatever_the_wiring_and_the_dates(tmp_path, dates):
    b_at, u_at = ("2026-12-10T10:00:00", "2026-12-15T10:00:00") if dates == "balanced older" else \
        ("2026-12-15T10:00:00", "2026-12-10T10:00:00")
    kept = {"96000|balanced": _entry(96000, "balanced", b_at, 60.0, "2026-12-21T10:00:00"),
            "96000|unbalanced": _entry(96000, "unbalanced", u_at, 20.0, "2026-12-16T10:00:00")}
    assert BL.relock_of(kept, 96000)["relock"] == 60.0
    for w in ("balanced", "unbalanced"):
        assert BL.unit_of(kept, 96000, w)["relock"] == 60.0
    assert BL.rate_wait_info("Measured", kept, 96000, False)["seconds"] == 90.0
    # the newer figure the shorter: still the longest
    kept["96000|unbalanced"]["relockAt"] = "2026-12-22T10:00:00"
    assert BL.relock_of(kept, 96000)["relock"] == 60.0
    # an undated figure of an earlier version counts
    kept["96000|unbalanced"] = dict(_entry(96000, "unbalanced", u_at), relock=70.0)
    # (the latest dated timing, the balanced 60 s, is said as not used: the longest figure stands)
    assert BL.relock_of(kept, 96000) == {"relock": 70.0, "relockAt": None, "wiring": "unbalanced", "gaveUpAt": None,
                                         "notUsedAt": "2026-12-21T10:00:00", "notUsedS": 60.0}
    # through the driver, the status line and a reload
    c = _make(tmp_path)
    try:
        serial = c.qa.info.serial
        kept = {"96000|balanced": dict(_entry(96000, "balanced", b_at, 60.0, "2026-12-21T10:00:00"), serial=serial),
                "96000|unbalanced": dict(_entry(96000, "unbalanced", u_at, 20.0, "2026-12-16T10:00:00"), serial=serial)}
        c.store.save_baselines({serial: kept})
        c._baselines = None
        c.qa.sample_rate = 96000
        for w in ("unbalanced", "balanced"):
            s = dict(c.settings, analyzer=dict(c.settings["analyzer"], demo=False),
                     path=dict(c.settings["path"], mode=w.capitalize()))
            c.qa.relock_s = 0.0
            c._apply_unit(c.qa, s)
            assert c.qa.relock_s == 90.0
    finally:
        c.shutdown()


def test_a_timing_that_gives_up_after_60_s_leaves_the_wait_and_survives_a_reload(ctl, monkeypatch, tmp_path):
    vt = _real(ctl, monkeypatch, clock=math.inf)
    serial = ctl.qa.info.serial
    ctl.store.save_baselines({serial: {"48000|balanced": dict(_entry(48000, "balanced", "2026-12-01T10:00:00", 60.0,
                                                                     "2026-12-01T10:00:00"), serial=serial)}})
    ctl._baselines = None
    _script(ctl, monkeypatch, vt)
    out = ctl.measure_relock(by=BY)
    assert out["steady"] is False and out["relockS"] is None and out["waitS"] == 90.0
    e = _kept(ctl)["48000|balanced"]
    assert e["relock"] == 60.0 and e["relockAt"] == "2026-12-01T10:00:00" and e["relockGaveUp"]["at"]
    # after a reload: the same wait, and the window says both
    c2 = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    try:
        info = BL.rate_wait_info("Measured", c2.store.baselines()[serial], 48000, False)
        assert info["seconds"] == 90.0 and info["source"] == "timed" and info["relockS"] == 60.0
        assert info["gaveUpAt"] == e["relockGaveUp"]["at"]
    finally:
        c2.shutdown()


def test_a_first_short_figure_on_the_other_wiring_does_not_shorten_the_wait(ctl, monkeypatch, tmp_path):
    serial = ctl.qa.info.serial
    ctl.store.save_baselines({serial: {BL.key(r, "unbalanced"): dict(_entry(r, "unbalanced", "2026-12-01T10:00:00", 60.0,
                                                                           "2026-12-01T10:00:00"), serial=serial)
                                       for r in RATES}})
    ctl._baselines = None
    _real(ctl, monkeypatch, clock=12.0)
    ctl.qa.transport.wiring = {"IN L": "OUT L±", "IN R": "OUT R±"}
    j = _run(ctl, ["rate-wait"], wiring="balanced")
    assert j["state"] == "done", j
    kept = _kept(ctl)
    for r in RATES:
        assert kept[BL.key(r, "balanced")]["relock"] == pytest.approx(12.0 + _d(r), abs=0.01)
        assert kept[BL.key(r, "unbalanced")]["relock"] == 60.0
        fig = kept[BL.key(r, "balanced")]["relock"]
        assert _ending(j, r).endswith(f" The clock took {fig:.0f} s to settle after a change to {r / 1000:g} kHz. Measured "
                                      "now waits 90 s.")
    assert ctl.qa.relock_s == 90.0
    c2 = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    try:
        for r in RATES:
            assert BL.rate_wait_info("Measured", c2.store.baselines()[serial], r, False)["seconds"] == 90.0
    finally:
        c2.shutdown()


# ---- F3: the generator's output range is not pinned during the timing ----------------------------------------------

def test_the_timing_plays_on_the_automatic_output_range_and_the_pin_comes_back(ctl, monkeypatch):
    ctl.patch_settings({"analyzer": {"outRange": -12}})
    vt = _real(ctl, monkeypatch)
    j = _run(ctl, ["rate-wait"])
    assert j["state"] == "done", j                         # (on a -12 dBV pin, the -10 dBV tone was refused)
    timing = [x for x in vt.log if x["kind"] == "rec" and x["relock"]]
    auto = {x["outRange"] for x in timing}
    assert timing and -12 not in auto and len(auto) == 1
    assert all(_kept(ctl)[BL.key(r, "unbalanced")]["relock"] for r in RATES)
    assert ctl.qa.output_pin == -12                        # the page's pin, back after the run
    # the script route the same: +18 dBV pinned, the tone on the automatic range, the pin back after
    ctl.patch_settings({"analyzer": {"outRange": 18}})
    _script(ctl, monkeypatch, vt)
    n0 = len(vt.log)
    ctl.measure_relock(by=BY)
    script = {x["outRange"] for x in vt.log[n0:] if x["kind"] == "rec" and x["relock"]}
    assert script and 18 not in script and len(script) == 1 and ctl.qa.output_pin == 18


# ---- F4: the timing is a sound measurement -------------------------------------------------------------------------

class _Stub:
    """A driver for _time_relock alone: each record moves the virtual clock by record_s (or its length), and its
    reading is level(t) = (fundamental dBV, THD+N dB), t from the change; over_at: that record reads past the limit."""

    def __init__(self, vt, level, fs=48000, changed=1000.0, record_s=None, over_at=None, overloaded=False):
        self.vt, self.level, self.sample_rate, self.rate_changed_at = vt, level, fs, changed
        self.record_s, self.over_at, self.overloaded = record_s, over_at, overloaded
        self.output_pin, self.input_over, self.starts, self.pins = 18, None, [], []

    def set_input_range(self, r):
        pass

    def record(self, n, tone_hz=None, tone_dbv=None, channels="L"):
        t = self.vt.t - self.rate_changed_at
        self.starts.append(t)
        self.pins.append(self.output_pin)
        self.vt.sleep(self.record_s if self.record_s is not None else n / self.sample_rate)
        over = self.over_at is not None and len(self.starts) == self.over_at
        if over:
            self.input_over = {"words": "IN L read 12.0 V peak, more than the 10 V peak this app lets the analyzer's inputs "
                                        "take: the outputs were silenced.", "read": "IN L read 12.0 V peak", "channel": "L"}
        f, thdn = self.level(t)
        return types.SimpleNamespace(left=np.array([f, thdn]), right=np.array([f, thdn]), tone_hz=1000.0,
                                     over_input=over, overloaded=self.overloaded)


@pytest.fixture
def timing(ctl, monkeypatch):
    """_time_relock on a stub driver and the virtual clock: (vt, run(stub) -> (reads, figure, outcome))."""
    vt = VT()
    vt.t = 1000.0
    ctl._relock_clock = vt.now
    ctl._relock_sleep = lambda stop, s: (vt.sleep(s), stop.is_set())[1]
    monkeypatch.setattr(M, "analyse_tone", lambda x, *a, **kw: types.SimpleNamespace(
        fundamental_dbv=float(x[0]), thdn_db=float(x[1])))
    return vt, lambda qa, stop=None: ctl._time_relock(qa, "L", stop or threading.Event(), lambda: True, -10.0)


def test_the_timing_counts_from_the_change_and_starts_its_readings_a_second_apart(timing):
    vt, run = timing
    qa = _Stub(vt, lambda t: (-10.0, -100.0), changed=995.0)            # 5 s after the change (the reopen and the arming)
    reads, fig, outcome = run(qa)
    assert outcome == "steady"
    assert qa.starts[0] == pytest.approx(5.0) and reads[0]["t"] == pytest.approx(5.0 + _d(48000), abs=0.01)
    assert fig == reads[0]["t"]
    assert [round(b - a, 6) for a, b in zip(qa.starts, qa.starts[1:])] == [1.0] * (len(qa.starts) - 1)
    # a record longer than the second: the next starts at once
    vt.t = 2000.0
    qa = _Stub(vt, lambda t: (-10.0, -100.0), changed=2000.0, record_s=1.3)
    run(qa)
    assert [round(b - a, 6) for a, b in zip(qa.starts, qa.starts[1:])] == [1.3] * (len(qa.starts) - 1)


def test_a_reading_without_the_tone_is_not_steady_and_a_timing_without_it_saves_no_figure(timing):
    vt, run = timing
    for level in (lambda t: (-60.0, -100.0), lambda t: (-13.5, -100.0), lambda t: (-6.4, -100.0)):
        reads, fig, outcome = run(_Stub(vt, level, changed=vt.t))
        assert outcome == "noTone" and fig is None and not any(x["tone"] for x in reads)
    reads, fig, outcome = run(_Stub(vt, lambda t: (-10.0, -100.0), changed=vt.t, overloaded=True))
    assert outcome == "noTone" and fig is None
    # the tone in some readings only: never steady across the gaps
    reads, fig, outcome = run(_Stub(vt, lambda t: (-10.0 if int(t) % 3 else -60.0, -100.0), changed=vt.t))
    assert outcome == "gaveUp" and fig is None and reads[-1]["t"] >= 119.0


def test_a_slow_decay_does_not_pass_early(timing):
    """The reviewers' case: THD+N -107.5 + 12.5 exp(-t/25) dB falls 0.2 dB/s near 22 s; five readings within 1 dB (the
    rule before) passed there with THD+N still 5 dB high. Chosen: every reading over at least 10 s within 0.5 dB, and
    the later half's mean within 0.25 dB of the earlier half's."""
    vt, run = timing
    decay = lambda t: -107.5 + 12.5 * math.exp(-t / 25.0)                 # noqa: E731
    reads, fig, outcome = run(_Stub(vt, lambda t: (-10.0, decay(t)), changed=vt.t))
    # the old rule on the same readings: five in a row within 1 dB
    old = next(reads[i]["t"] for i in range(len(reads) - 4) if
               max(x["thdn"] for x in reads[i:i + 5]) - min(x["thdn"] for x in reads[i:i + 5]) < 1.0)
    assert old < 25.0 and decay(old) > -103.0
    assert outcome == "steady" and fig > 50.0 and decay(fig) < -105.5
    assert 1.5 * fig > 75.0 and decay(1.5 * fig) < -107.0
    # each rule on its own: a 0.04 dB/s drift lies within 0.5 dB over 10 s, and its halves fail the 0.25 dB
    drift = [{"t": float(k), "thdn": -100.0 - 0.045 * k, "tone": True} for k in range(12)]
    assert BL.relock_steady(drift, 10.0, 0.5, 0.25) is None
    assert BL.relock_steady(drift, 10.0, 0.6, 0.5) == 1


def test_an_input_past_its_limit_ends_the_timing_at_once(timing):
    vt, run = timing
    qa = _Stub(vt, lambda t: (-10.0, -100.0), changed=vt.t, over_at=5)
    with pytest.raises(NotArmed) as e:
        run(qa)
    assert "12.0 V peak" in str(e.value) and len(qa.starts) == 5 and qa.output_pin == 18     # the pin back too


def test_the_pin_is_off_for_the_readings_and_back_however_the_timing_ends(timing):
    vt, run = timing
    qa = _Stub(vt, lambda t: (-10.0, -100.0), changed=vt.t)
    run(qa)
    assert set(qa.pins) == {None} and qa.output_pin == 18
    stop = threading.Event()
    qa = _Stub(vt, lambda t: (stop.set() or -10.0, -100.0), changed=vt.t)
    assert run(qa, stop)[2] == "stopped" and qa.output_pin == 18


def test_the_clock_is_held_at_the_other_rate_for_10_s_silent_before_the_return(ctl, monkeypatch):
    vt = _real(ctl, monkeypatch)
    assert _run(ctl, ["rate-wait"])["state"] == "done"
    log = vt.log
    firsts = [i for i, x in enumerate(log) if x["kind"] == "rec" and x["relock"]
              and not (log[i - 1]["kind"] == "rec" and log[i - 1]["relock"])]
    assert len(firsts) == 3
    for i in firsts:
        back = max(k for k in range(i) if log[k]["kind"] == "rate")
        away = max(k for k in range(back) if log[k]["kind"] == "rate")
        assert log[away]["rate"] == BL.relock_away(log[back]["rate"]) and log[back]["t"] - log[away]["t"] >= 10.0
        assert not any(x["kind"] == "rec" for x in log[away + 1:back])            # nothing recorded or played there
    # and the script route
    _script(ctl, monkeypatch, vt, log_rates=True)
    n0 = len(vt.log)
    ctl.measure_relock(by=BY)
    rates = [x for x in vt.log[n0:] if x["kind"] == "rate"]
    assert [x["rate"] for x in rates] == [96000, 48000] and rates[1]["t"] - rates[0]["t"] >= 10.0


def test_the_script_route_says_when_the_tone_did_not_arrive_and_saves_nothing(ctl, monkeypatch):
    vt = _real(ctl, monkeypatch, tone=False)
    _script(ctl, monkeypatch, vt)
    with pytest.raises(ApiError) as e:
        ctl.measure_relock(by=BY)
    assert e.value.code == "no_tone"
    assert e.value.message.startswith("The tone did not arrive on IN L, so the clock was not timed. Nothing was saved.")
    assert not _kept(ctl)


# ---- F5: nothing is saved after the run was ended or the input limit tripped ---------------------------------------

class _LockSpy:
    """The controller's lock, with a callback run once when it is next taken (after the timing, before the save)."""

    def __init__(self, lock):
        self.lock, self.then = lock, None

    def __enter__(self):
        f, self.then = self.then, None
        if f is not None:
            f()
        return self.lock.__enter__()

    def __exit__(self, *a):
        return self.lock.__exit__(*a)

    def acquire(self, *a, **kw):
        return self.lock.acquire(*a, **kw)

    def release(self):
        return self.lock.release()


@pytest.mark.parametrize("how", ["stop", "outputs_off", "withdraw"])
def test_a_stop_after_the_last_look_saves_nothing(ctl, monkeypatch, how):
    _real(ctl, monkeypatch)
    spy = _LockSpy(ctl.lock)
    real = Controller._time_relock

    def timed(self, *a):
        out = real(self, *a)
        jid = self.job.id
        spy.then = {"stop": lambda: self.cancel_job(jid), "outputs_off": self.outputs_off,
                    "withdraw": self.revoke_hookup}[how]
        return out
    monkeypatch.setattr(Controller, "_time_relock", timed)
    monkeypatch.setattr(ctl, "lock", spy)
    j = _run(ctl, ["rate-wait"])
    assert j["state"] == "cancelled", j
    assert not any("relockAt" in e or "relockGaveUp" in e for e in _kept(ctl).values())


def test_an_input_past_its_limit_during_the_timing_ends_the_run_as_any_step(ctl, monkeypatch):
    _real(ctl, monkeypatch, trip_at=5)
    j = _run(ctl, ["rate-wait"])
    assert j["state"] == "failed" and "12.0 V peak" in j["error"], j
    assert not any("relock" in e or "relockGaveUp" in e for e in _kept(ctl).values())
    assert ctl.hookup is None and "inputLimit" in ctl.alerts


def test_the_script_route_trips_as_any_run_and_saves_nothing(ctl, monkeypatch):
    vt = _real(ctl, monkeypatch, trip_at=5)
    _script(ctl, monkeypatch, vt)
    with pytest.raises(ApiError) as e:
        ctl.measure_relock(by=BY)
    assert e.value.code == "input_limit" and "12.0 V peak" in e.value.message
    assert not _kept(ctl) and ctl.hookup is None


def test_a_lost_analyzer_during_the_timing_ends_as_a_lost_analyzer(ctl, monkeypatch):
    def on_read(qa, k):
        if k == 3:
            with ctl.lock:
                ctl._lost(qa)
    _real(ctl, monkeypatch, clock=math.inf, on_read=on_read)
    monkeypatch.setattr(ctl, "_start_reconnect", lambda: None)            # (no looking for it again in a test)
    j = _run(ctl, ["rate-wait"])
    assert j["state"] == "failed", j
    assert not any("relockAt" in e or "relockGaveUp" in e for e in (ctl.store.baselines().get("") or {}).values())
    assert not any("relockAt" in e or "relockGaveUp" in e for v in ctl.store.baselines().values() for e in v.values())


def test_a_write_error_says_the_folders_words_not_its_path(ctl, monkeypatch):
    _real(ctl, monkeypatch)
    save0 = ctl.store.save_baselines

    def save(allb):
        if any("relockAt" in e for v in allb.values() for e in v.values()):
            raise PermissionError(13, "Permission denied", "/private/secret/config/baselines.json")
        return save0(allb)
    monkeypatch.setattr(ctl.store, "save_baselines", save)
    j = _run(ctl, ["rate-wait"])
    assert j["state"] == "failed", j
    assert "the program's settings folder couldn't be written (Permission denied)" in j["error"]
    assert "/private/secret" not in j["error"] and "/private/secret" not in str(j["results"])


# ---- F6: a job's waits come from the job's own settings ------------------------------------------------------------

def test_no_setting_changes_while_the_characterisation_runs_so_its_waits_are_its_own(ctl, monkeypatch):
    """F6 does not hold as stated: a change of Sample-rate settling time can't be made during the run (main's guard,
    16 December 2026: no settings change while a characterisation or the 384 kHz check runs or waits), so the live
    settings the driver's reopening reads are the run's own throughout."""
    ctl.patch_settings({"analyzer": {"relock": 60}})
    refused = []

    def on_read(qa, k):
        if k == 1:
            for ask in (lambda: ctl.patch_settings({"analyzer": {"relock": 0}}), lambda: ctl.undo()):
                try:
                    ask()
                except ApiError as e:
                    refused.append(e.code)
    _real(ctl, monkeypatch, clock=0.0, on_read=on_read)
    seen = []
    real = Controller._rate_in_job

    def spy(self, ctx, rate, *a, **kw):
        real(self, ctx, rate, *a, **kw)
        seen.append(ctx.qa.relock_s)
    monkeypatch.setattr(Controller, "_rate_in_job", spy)
    j = _run(ctl, ["rate-wait"])
    assert j["state"] == "done", j
    assert refused == ["busy", "busy"] and ctl.settings["analyzer"]["relock"] == 60
    assert len(seen) > 3 and min(seen) == 60.0, seen


# ---- B3, F7: the words of the wait in force ------------------------------------------------------------------------

def test_the_wait_in_force_and_its_source_in_each_state():
    kept = {"96000|unbalanced": {"rate": 96000, "wiring": "unbalanced", "at": "2026-12-21T10:00:00", "relock": 42.0,
                                 "relockAt": "2026-12-21T10:00:00"},
            "48000|unbalanced": {"rate": 48000, "wiring": "unbalanced", "at": "2026-12-21T10:00:00",
                                 "relockGaveUp": {"at": "2026-12-21T10:00:00", "readings": []}}}
    f = BL.rate_wait_info
    assert f("Measured", kept, 96000, False) == {"seconds": 63.0, "setting": "Measured", "rate": 96000, "source": "timed",
                                                 "relockS": 42.0, "relockAt": "2026-12-21T10:00:00", "gaveUpAt": None,
                                                 "notUsedAt": None, "notUsedS": None}
    assert f("Measured", kept, 48000, False)["source"] == "gaveUp"
    assert f("Measured", kept, 48000, False)["seconds"] == 45.0
    assert f("Measured", kept, 192000, False)["source"] == "untimed"
    assert f("Measured", kept, 192000, False)["seconds"] == 45.0
    assert f("Measured", kept, 384000, False)["source"] == "capture"
    assert f(60, kept, 96000, False)["source"] == "fixed" and f(60, kept, 96000, False)["seconds"] == 60.0
    assert f(0, kept, 96000, False)["source"] == "none"
    assert f("Measured", kept, 96000, True)["source"] == "demo"
    # a later timing that gave up beside the figure: the figure stands, and the date is given
    kept["96000|balanced"] = {"rate": 96000, "wiring": "balanced", "at": "2026-12-22T10:00:00",
                              "relockGaveUp": {"at": "2026-12-22T10:00:00", "readings": []}}
    info = f("Measured", kept, 96000, False)
    assert info["source"] == "timed" and info["seconds"] == 63.0 and info["gaveUpAt"] == "2026-12-22T10:00:00"
    # (before 0.53.0 a timing that gave up was saved as relock null with relockAt)
    old = {"48000|unbalanced": {"rate": 48000, "relock": None, "relockAt": "2026-12-01T10:00:00"}}
    assert f("Measured", old, 48000, False)["source"] == "gaveUp"


def test_the_window_says_the_wait_in_force_as_a_figure_and_warns_with_its_cause():
    """(the figure and where it comes from in one line; a clock not timed, one that would not settle and a wait of the
    person's own that is short are warnings; how the clock is timed is in the setting's topic)"""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    js = (root / "app" / "ui" / "js" / "panels.js").read_text(encoding="utf-8")
    assert "QA.rateWait = " in js and js.count("QA.rateWait(") == 1
    part = js[js.index("QA.rateWait = "):js.index("const C384_CHOICE")]
    for words in ("fact: 'Not used in demo mode'", "warn: 'No wait: measurements start at once. THD+N can be up to 15 dB high for the first 40 s or so.'",
                  "': the time you chose. '", "'If this analyzer’s clock needs longer, THD+N can be up to 15 dB high.'",
                  "'One QA403 needed 36 s, so THD+N may still be high when a measurement starts.'",
                  "fact: '1.5 × the time that the clock took to settle, at least 45 s'", "', the minimum'",
                  "' · the clock settled in ' + ck + ' at '", "', the minimum: on ' + QA.fmtDay(rw.gaveUpAt) + ' THD+N did not hold steady within 120 s at '",
                  "', so the clock was not timed. Check the loopback, then run Characterise with Sample-rate settling time ticked again.'", "', timed on '",
                  "' · no tone can time the clock at '"):
        assert words in part, words
    for gone in ("half again", "1.5 times over", "rate change", "Once a script has timed", "ticked times it"):
        assert gone not in part, gone
    topic = " ".join(json.loads((root / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]["relock"]["paras"])
    assert "To time it, run Characterise with Sample-rate settling time ticked" in topic
    assert "Measured waits 1.5 times the time that this analyzer’s clock took to settle at the rate in use, and at least 45 s" in topic


# ---- N1: a repeat on the same wiring never replaces a longer figure ------------------------------------------------

def _reload_info(tmp_path, serial, rate):
    c2 = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    try:
        return BL.rate_wait_info("Measured", c2.store.baselines()[serial], rate, False)
    finally:
        c2.shutdown()


def test_a_shorter_repeat_on_the_same_wiring_by_the_procedure_keeps_the_longer_figure(ctl, monkeypatch, tmp_path):
    serial = ctl.qa.info.serial
    old = {r: dict(_entry(r, "balanced", "2026-12-01T10:00:00", 60.0, "2026-12-01T10:00:00"), serial=serial,
                   relockReadings=[{"t": 60.0, "thdn": -107.0, "dbv": -10.0, "tone": True}]) for r in RATES}
    ctl.store.save_baselines({serial: {BL.key(r, "balanced"): e for r, e in old.items()}})
    ctl._baselines = None
    _real(ctl, monkeypatch, clock=12.0)
    ctl.qa.transport.wiring = {"IN L": "OUT L±", "IN R": "OUT R±"}
    j = _run(ctl, ["rate-wait"], wiring="balanced")
    assert j["state"] == "done", j
    for r in RATES:
        e = _kept(ctl)[BL.key(r, "balanced")]
        # the longer figure stays with its own readings and date; the shorter one beside it as the latest attempt
        assert e["relock"] == 60.0 and e["relockAt"] == "2026-12-01T10:00:00"
        assert e["relockReadings"] == old[r]["relockReadings"]
        nu = e["relockNotUsed"]
        assert nu["relock"] == pytest.approx(12.0 + _d(r), abs=0.01) and nu["at"] > "2026-12-01" and nu["readings"]
        info = _reload_info(tmp_path, serial, r)
        assert info["seconds"] == 90.0 and info["relockS"] == 60.0 and info["source"] == "timed"
        assert info["notUsedAt"] == nu["at"] and info["notUsedS"] == nu["relock"] and info["gaveUpAt"] is None
    assert ctl.qa.relock_s == 90.0


def test_a_shorter_repeat_on_the_same_wiring_by_the_api_keeps_the_longer_figure(ctl, monkeypatch, tmp_path):
    clock = {48000: 12.0}
    vt = _real(ctl, monkeypatch, clock=clock)
    serial = ctl.qa.info.serial
    reads0 = [{"t": 60.0, "thdn": -107.0, "dbv": -10.0, "tone": True}]
    ctl.store.save_baselines({serial: {"48000|balanced": dict(_entry(48000, "balanced", "2026-12-01T10:00:00", 60.0,
                                                                     "2026-12-01T10:00:00"), serial=serial,
                                                              relockReadings=reads0)}})
    ctl._baselines = None
    _script(ctl, monkeypatch, vt)
    out = ctl.measure_relock(by=BY)
    assert out["steady"] is True and out["relockS"] == pytest.approx(12.0 + _d(48000), abs=0.01)
    assert out["waitS"] == 90.0 and ctl.qa.relock_s == 90.0
    e = _kept(ctl)["48000|balanced"]
    assert e["relock"] == 60.0 and e["relockAt"] == "2026-12-01T10:00:00" and e["relockReadings"] == reads0
    assert e["relockNotUsed"]["relock"] == out["relockS"] and e["relockNotUsed"]["readings"] == out["readings"]
    info = _reload_info(tmp_path, serial, 48000)
    assert info["seconds"] == 90.0 and info["notUsedS"] == out["relockS"] and info["notUsedAt"] == e["relockNotUsed"]["at"]
    # a longer repeat replaces it, and the shorter attempt is no longer the latest
    clock[48000] = 80.0
    vt.t += 5.0
    out = ctl.measure_relock(by=BY)
    e = _kept(ctl)["48000|balanced"]
    assert e["relock"] == out["relockS"] and out["relockS"] > 80.0 and e["relockReadings"] == out["readings"]
    info = BL.rate_wait_info("Measured", _kept(ctl), 48000, False)
    assert info["relockS"] == out["relockS"] and info["notUsedAt"] is None


def test_the_latest_attempt_that_was_not_used_is_said():
    kept = {"96000|balanced": dict(_entry(96000, "balanced", "2026-12-01T10:00:00", 60.0, "2026-12-01T10:00:00"),
                                   relockNotUsed={"at": "2026-12-05T10:00:00", "relock": 12.0, "readings": []})}
    t = BL.relock_of(kept, 96000)
    assert t["relock"] == 60.0 and t["notUsedAt"] == "2026-12-05T10:00:00" and t["notUsedS"] == 12.0
    # a later timing that gave up is the latest attempt: that is said instead
    kept["96000|balanced"]["relockGaveUp"] = {"at": "2026-12-06T10:00:00", "readings": []}
    t = BL.relock_of(kept, 96000)
    assert t["gaveUpAt"] == "2026-12-06T10:00:00" and t["notUsedAt"] is None
    # a gave-up older than the shorter figure is not the latest
    kept["96000|balanced"]["relockGaveUp"]["at"] = "2026-12-03T10:00:00"
    t = BL.relock_of(kept, 96000)
    assert t["gaveUpAt"] is None and t["notUsedAt"] == "2026-12-05T10:00:00"
    # a shorter figure on the other wiring, timed later, is the latest attempt too
    kept = {"96000|balanced": _entry(96000, "balanced", "x", 60.0, "2026-12-01T10:00:00"),
            "96000|unbalanced": _entry(96000, "unbalanced", "x", 20.0, "2026-12-04T10:00:00")}
    t = BL.relock_of(kept, 96000)
    assert t["relock"] == 60.0 and t["notUsedAt"] == "2026-12-04T10:00:00" and t["notUsedS"] == 20.0
    info = BL.rate_wait_info("Measured", kept, 96000, False)
    assert info["notUsedAt"] == "2026-12-04T10:00:00" and info["notUsedS"] == 20.0
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "panels.js").read_text(encoding="utf-8")
    assert "'A timing on ' + QA.fmtDay(rw.notUsedAt) + ' found ' + secs(rw.notUsedS) + ' and was not used: the longest figure stands.'" in js
    assert "'A timing on ' + QA.fmtDay(rw.gaveUpAt) + ' did not hold steady and was not used.'" in js


# ---- N2: the API route's timing holds its hookup and its wait ------------------------------------------------------

def _during_away(c, fn):
    """fn() run once, during the API route's 10 s at the other rate."""
    sleep0 = c._relock_sleep
    done = []

    def sleep(stop, s):
        if not done and s == c.RELOCK_AWAY_S:
            done.append(1)
            fn()
        return sleep0(stop, s)
    c._relock_sleep = sleep


def _spy_arm(c, monkeypatch):
    arms = []
    arm0 = QA403.arm

    def arm(self, *a, **kw):
        arms.append(kw.get("channels"))
        return arm0(self, *a, **kw)
    monkeypatch.setattr(QA403, "arm", arm)
    return arms


@pytest.mark.parametrize("how", ["rechannelled", "lapsed", "confirmed_again"])
def test_the_api_timing_is_cancelled_when_its_hookup_confirmation_lapses_or_is_replaced(ctl, monkeypatch, how):
    vt = _real(ctl, monkeypatch)
    _script(ctl, monkeypatch, vt)
    ctl._apply_unit(ctl.qa)
    assert ctl.qa.relock_s == 45.0
    arms = _spy_arm(ctl, monkeypatch)

    def change():
        if how in ("rechannelled", "lapsed"):
            ctl.patch_settings({"path": {"chan": "Right"}})
        if how in ("rechannelled", "confirmed_again"):
            hk = ctl.hookup_info()
            ctl.confirm_hookup([True] * len(hk["checks"]), by=BY, key=hk["key"])
    _during_away(ctl, change)
    with pytest.raises(ApiError) as e:
        ctl.measure_relock(by=BY)
    assert e.value.code == "relock_stopped", e.value.message
    assert arms == [] and not _kept(ctl)
    assert ctl.qa.relock_s == 45.0 and ctl._relocking is None and not ctl.qa.armed


def test_the_api_timing_is_cancelled_when_its_confirmation_is_replaced_during_the_readings(ctl, monkeypatch):
    def on_read(qa, k):
        if k == 3:
            hk = ctl.hookup_info()
            ctl.confirm_hookup([True] * len(hk["checks"]), by=BY, key=hk["key"])
    vt = _real(ctl, monkeypatch, on_read=on_read)
    _script(ctl, monkeypatch, vt)
    ctl._apply_unit(ctl.qa)
    with pytest.raises(ApiError) as e:
        ctl.measure_relock(by=BY)
    assert e.value.code == "relock_stopped" and not _kept(ctl) and ctl.qa.relock_s == 45.0


def test_an_error_before_the_readings_puts_the_drivers_wait_back(ctl, monkeypatch):
    vt = _real(ctl, monkeypatch)
    _script(ctl, monkeypatch, vt)
    ctl._apply_unit(ctl.qa)
    assert ctl.qa.relock_s == 45.0

    def arm(self, *a, **kw):
        raise RuntimeError("the arming failed")
    monkeypatch.setattr(QA403, "arm", arm)
    with pytest.raises(RuntimeError):
        ctl.measure_relock(by=BY)
    assert ctl.qa.relock_s == 45.0 and ctl._relocking is None and not _kept(ctl)


class _CountLock(_LockSpy):
    """The controller's lock, with a callback run when it is taken for the n-th time from now (counted from `arm`)."""

    def __init__(self, lock):
        super().__init__(lock)
        self.n = None

    def arm(self, n, f):
        self.n, self.f = n, f

    def __enter__(self):
        if self.n is not None:
            self.n -= 1
            if self.n == 0:
                self.n = None
                self.f()
        return self.lock.__enter__()


@pytest.mark.parametrize("k", [1, 2, 3])
def test_outputs_off_after_the_readings_saves_nothing_unless_the_figure_is_already_saved(ctl, monkeypatch, k):
    vt = _real(ctl, monkeypatch)
    _script(ctl, monkeypatch, vt)
    spy = _CountLock(ctl.lock)
    seen = {}

    def off():
        seen["savedBefore"] = any("relockAt" in e for e in _kept(ctl).values())
        seen["relocking"] = ctl._relocking is not None
        ctl.outputs_off()
    real = Controller._time_relock

    def timed(self, *a):
        out = real(self, *a)
        spy.arm(k, off)
        return out
    monkeypatch.setattr(Controller, "_time_relock", timed)
    monkeypatch.setattr(ctl, "lock", spy)
    try:
        out = ctl.measure_relock(by=BY)
    except ApiError as e:
        out = e
    if "savedBefore" not in seen:
        assert not isinstance(out, ApiError)
        return
    if not seen["savedBefore"]:
        # Outputs off before the figure was saved: it reached the timing, and nothing was saved
        assert seen["relocking"], "Outputs off could not reach the timing before its figure was saved"
        assert isinstance(out, ApiError) and out.code == "relock_stopped" and not _kept(ctl)
    assert ctl.qa.relock_s in (45.0, pytest.approx(1.5 * (42.0 + _d(48000)), abs=0.05))


# ---- N3: no record of the analyzer is deleted while a characterisation or the timing runs -------------------------

def test_the_baseline_is_not_deleted_during_the_api_timing(ctl, monkeypatch):
    refused = []

    def on_read(qa, k):
        if k == 2:
            try:
                ctl.forget_baseline()
            except ApiError as e:
                refused.append((e.status, e.code, e.message))
    vt = _real(ctl, monkeypatch, on_read=on_read)
    serial = ctl.qa.info.serial
    ctl.store.save_baselines({serial: {"48000|balanced": dict(_entry(48000, "balanced", "2026-12-01T10:00:00", 60.0,
                                                                     "2026-12-01T10:00:00"), serial=serial)}})
    ctl._baselines = None
    _script(ctl, monkeypatch, vt)
    ctl.measure_relock(by=BY)
    assert refused == [(409, "busy", "The sample-rate settling time is being measured. Wait for it to finish, or turn the outputs off to "
                                     "stop it, before you forget the baseline.")]
    assert _kept(ctl)["48000|balanced"]["relock"] == 60.0


def test_the_baseline_is_not_deleted_during_a_characterisation(ctl, monkeypatch):
    refused = []

    def on_read(qa, k):
        if k == 2 and not refused:
            try:
                ctl.forget_baseline()
            except ApiError as e:
                refused.append((e.status, e.code, e.message))
    _real(ctl, monkeypatch, on_read=on_read)
    serial = ctl.qa.info.serial
    ctl.store.save_baselines({serial: {BL.key(r, "unbalanced"): dict(_entry(r, "unbalanced", "2026-12-01T10:00:00", 60.0,
                                                                           "2026-12-01T10:00:00"), serial=serial)
                                       for r in RATES}})
    ctl._baselines = None
    j = _run(ctl, ["rate-wait"])
    assert j["state"] == "done", j
    assert len(refused) == 1 and refused[0][:2] == (409, "busy")
    assert refused[0][2].startswith("A measurement is running (job ") and refused[0][2].endswith(
        "): wait for it or cancel it before you forget the baseline.")
    assert all(_kept(ctl)[BL.key(r, "unbalanced")]["relock"] == 60.0 for r in RATES)
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "pages.js").read_text(encoding="utf-8")
    assert "data-act=\"baseline-forget\"${QA.jobActive(st.job) ? ' disabled title=\"Wait for the job running now\"' : " in js


# ---- N4: the API route's tone check allows for what the hookup declares ---------------------------------------------

@pytest.mark.parametrize("ext", [0.0, 6.0])
def test_the_api_timing_allows_for_a_declared_attenuator_and_input_gain(ctl, monkeypatch, ext):
    vt = _real(ctl, monkeypatch)
    ctl.patch_settings({"path": {"pad": 10.0, "extL": ext, "extR": ext}})
    ctl.qa.transport.dut_gain = 10 ** (ext / 20)          # the preamp before the inputs, as fitted
    _script(ctl, monkeypatch, vt)
    levels = []
    arm0 = QA403.arm

    def arm(self, dbv, *a, **kw):
        levels.append(dbv)
        return arm0(self, dbv, *a, **kw)
    monkeypatch.setattr(QA403, "arm", arm)
    out = ctl.measure_relock(by=BY)
    assert levels == [-10.0]                               # the generator still plays -10 dBV
    assert out["steady"] is True and out["relockS"] == pytest.approx(42.0 + _d(48000), abs=0.01)
    assert all(abs(x["dbv"] - (-20.0 + ext)) < 1.0 for x in out["readings"] if x["tone"])
    assert all(x["tone"] for x in out["readings"])


# ---- N5: the sentences -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fixed", [0, 20, 60])
def test_the_api_timings_log_says_the_chosen_wait_and_what_measured_would_wait(ctl, monkeypatch, fixed):
    vt = _real(ctl, monkeypatch)
    ctl.patch_settings({"analyzer": {"relock": fixed}})
    _script(ctl, monkeypatch, vt)
    said = []
    log0 = ctl._log
    monkeypatch.setattr(ctl, "_log", lambda kind, text, *a, **kw: (said.append(text), log0(kind, text, *a, **kw))[1])
    out = ctl.measure_relock(by=BY)
    fig = out["relockS"]
    assert (f"The clock took {fig:.0f} s to settle after a change to 48 kHz. The wait you chose is {fixed} s. "
            f"Measured would wait {1.5 * fig:.0f} s.") in said, said
    assert not any("Measured now waits" in x for x in said)


def test_the_docs_and_the_help_say_it_in_the_sentences_given():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    api = (root / "docs" / "api.md").read_text(encoding="utf-8")
    help_ = (root / "app" / "ui" / "help.json").read_text(encoding="utf-8")
    api = " ".join(api.split())                           # (the reference wraps its lines)
    assert "The means of the earlier and the later half of the span must differ by less than 0.25 dB." in api
    assert "a slow drift does not pass" not in api
    assert "A change of Sample-rate settling time is refused while a characterisation or the 384 kHz check runs." in api
    assert "`analyzer.relock` changed during the run can lengthen" not in api
    assert "At 384 kHz, Measured waits 45 s." in help_ and "the wait there is 45 s" not in help_
