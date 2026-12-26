"""The characterisation at every rate the analyzer plays and captures at, in one run (the owner, 16 December 2026:
"Have char run at all possible rates is the way to go ... these char results should be transparent and obvious to
the user"; "Don't mix 192 and 384"): each hookup asked for once, every part read at 48, 96 and 192 kHz and saved per
rate as it completes, the 384 kHz check with nothing playing read on the shorted inputs by the check's own code, the
analyzer put back at its rate however the run ends; and every reader of "is this rate characterised" reads that
rate's own record and no other.

Demo mode only: a Controller over the simulated analyzer (unpaced); nothing is played to the computer's audio devices,
and the store and config folders are the test's own."""
import time

import pytest

import dac.native as N
from app import characterise as CH
from app import engine as E
from app.controller import Controller
from app.store import Store
from conftest import quick_settle


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _ctl(tmp_path, rate=48000):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    quick_settle(c, rate=rate)
    c.connect()
    c.qa.settle_s = 0.0
    return c


@pytest.fixture
def ctl(tmp_path):
    c = _ctl(tmp_path)
    yield c
    c.shutdown()


def _wait(c, jid, states, timeout=240.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never reached {states}: {c.job_info(jid)}")


def _through(c, job, stop_at=None):
    asked = []
    while True:
        j = _wait(c, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            return j, asked
        p = j["prompt"]
        asked.append(p["step"])
        if p["step"] == stop_at:
            c.cancel_job(job["id"])
            return _wait(c, job["id"], ("done", "failed", "cancelled")), asked
        kw = {"choice": "skip"} if p.get("needs") == "choice" else {}
        c.continue_job(job["id"], by="test", prompt=p["n"], **kw)
        _wait(c, job["id"], ("running", "done", "failed", "cancelled"))


def _start(c, **kw):
    hk = c.characterisation()["hookup"]
    return c.characterise(by="test", confirm={"key": hk["key"], "checks": [True] * len(hk["checks"])}, **kw)


def _serial(c):
    return c.qa.info.serial if c.qa.info else ""


def _rates_visited(c, monkeypatch):
    """Every rate the job asks the analyzer for, in order (the controller's own change of rate, logged)."""
    seen = []
    orig = c._rate_in_job

    def logged(ctx, rate, *a, **k):
        seen.append(int(rate))
        return orig(ctx, rate, *a, **k)
    monkeypatch.setattr(c, "_rate_in_job", logged)
    return seen


def test_one_run_reads_every_part_at_every_rate_asking_for_each_hookup_once(ctl, monkeypatch):
    seen = _rates_visited(ctl, monkeypatch)
    j, asked = _through(ctl, _start(ctl, steps=["shorted", "loopback", "swap", "polarity"], baseline="unbalanced",
                                    check384=True))
    assert j["state"] == "done", j
    assert asked == ["shorted", "loopback", "swap", "polarity"], asked       # each stop once, never per rate
    unit = _serial(ctl)
    for r in CH.CHAR_RATES:
        fig = CH.kept(ctl.store, r, "unbalanced", unit=unit)
        assert fig and fig["rate"] == r and set(fig["stepsRun"]) == {"shorted", "loopback", "swap"}, (r, fig and fig["stepsRun"])
        assert fig["harmonics"] and fig["channelDiff"]["levelDb"] is not None
        assert ctl.store.baselines()[unit][f"{r}|unbalanced"]["rate"] == r
    # the 384 kHz check with nothing playing, kept by the check's own rules beside the characterisation
    assert ctl.capture_384_state()["parts"]["quiet"] == "passed"
    # the analyzer back at its rate, the outputs off, the settings at the rate it started at, 384 kHz not left on
    assert ctl.qa.sample_rate == 48000 and ctl.settings["analyzer"]["rate"] == 48000 and not ctl.qa.armed
    assert ctl.settings["analyzer"]["capture384"] == "Off"
    # the fewest changes of rate: each stop's rates in a row (2 each), 2 for the 384 kHz check, 1 back
    changes = sum(1 for a, b in zip([48000] + seen, seen) if a != b)
    ticked = ["unbalanced", "baseline:unbalanced", "polarity", "check384"]
    assert changes == len(CH.rate_changes(ticked, 48000)), (seen, CH.rate_changes(ticked, 48000))
    end = j["results"][0]
    assert end["endingLead"].startswith("Characterisation finished")
    lines = {x["rate"]: x["words"] for x in end["endingRates"]}
    assert set(lines) == {48000, 96000, 192000, 384000}
    for r in CH.CHAR_RATES:
        assert lines[r] == f"{r // 1000} kHz: saved for analogue measurements and for DAC measurements (unbalanced inputs).", lines[r]
    assert lines[384000] == "384 kHz: part 1 of 2 of the 384 kHz check (nothing playing) passed; part 2 (with a DAC) is still to run: Run part 2 (with a DAC) on the Analyzer characterisation card's 384 kHz line."
    assert "kept" not in end["ending"]                                          # "saved", never "kept"
    assert set(end["readouts"]) == {"48000", "96000", "192000"}
    assert end["kept"]["partRates"]["loopback"] == [48000, 96000, 192000]


def test_without_the_384_khz_check_asked_for_it_is_not_read_and_the_check_is_left_as_it_was(ctl):
    # (over the API check384 left out is false: a program's job is never taken to 384 kHz unasked)
    j, _ = _through(ctl, _start(ctl, steps=["shorted"]))
    assert j["state"] == "done", j
    assert ctl.capture_384_state()["parts"]["quiet"] == "none"
    assert 384000 not in {x["rate"] for x in j["results"][0]["endingRates"]}


def test_a_failed_384_khz_check_is_saved_said_with_its_figure_and_keeps_the_rate_greyed(tmp_path):
    from test_check384_flow import _make
    c = _make(tmp_path, "noise80")
    try:
        j, _ = _through(c, _start(c, steps=["shorted"], check384=True))
        assert j["state"] == "done", j
        assert c.capture_384_state()["parts"]["quiet"] == "failed" and not c.capture_384_state()["available"]
        line = {x["rate"]: x["words"] for x in j["results"][0]["endingRates"]}[384000]
        assert line.startswith("384 kHz: part 1 of 2 of the 384 kHz check (nothing playing) failed: Noise, 20 Hz to 80 kHz"), line
        assert "limit ±1 dB" in line and ("+" in line or "−" in line), line
        row = c.characterisation()["check384"]
        assert row["failed"]["part"] == "quiet" and row["failed"]["words"].startswith("Noise, 20 Hz to 80 kHz"), row
        assert c.qa.sample_rate == 48000 and c.settings["analyzer"]["capture384"] == "Off"
    finally:
        c.shutdown()


def test_a_cancel_at_a_stop_keeps_every_rate_saved_before_it_and_puts_the_analyzer_back(ctl):
    j, asked = _through(ctl, _start(ctl, steps=["shorted", "loopback", "swap"], baseline="unbalanced"), stop_at="swap")
    assert j["state"] == "cancelled" and asked == ["shorted", "loopback", "swap"]
    unit = _serial(ctl)
    for r in CH.CHAR_RATES:
        assert set(CH.kept(ctl.store, r, "unbalanced", unit=unit)["stepsRun"]) == {"shorted", "loopback"}
    end = j["results"][0]
    assert end["endingLead"].startswith("The characterisation stopped before it finished")
    lines = {x["rate"]: x["words"] for x in end["endingRates"]}
    for r in CH.CHAR_RATES:
        assert "for DAC measurements, only the shorted inputs' noise and the loopback" in lines[r], lines[r]
        assert "saved for analogue measurements and for DAC measurements" in lines[r] and "not read: the swap" in lines[r], lines[r]
    assert ctl.qa.sample_rate == 48000 and not ctl.qa.armed


def test_a_cancel_between_rates_keeps_the_rates_before_it(ctl, monkeypatch):
    orig = ctl._rate_in_job

    def stopping(ctx, rate, *a, **k):
        if getattr(ctx, "char_bench", None) == "loopback" and int(rate) == 96000 and not k.get("capture384"):
            ctl.job.cancel.set()
            raise E.Cancelled("cancelled between rates")
        return orig(ctx, rate, *a, **k)
    monkeypatch.setattr(ctl, "_rate_in_job", stopping)
    j, _ = _through(ctl, _start(ctl, steps=["shorted", "loopback", "swap"]))
    assert j["state"] == "cancelled", j
    unit = _serial(ctl)
    have = {r: set((CH.kept(ctl.store, r, "unbalanced", unit=unit) or {}).get("stepsRun") or []) for r in CH.CHAR_RATES}
    assert "loopback" in have[192000] or "loopback" in have[48000], have   # the rate read before the stop stands
    assert "loopback" not in have[96000], have
    lines = {x["rate"]: x["words"] for x in j["results"][0]["endingRates"]}
    assert "not read: the loopback and the swap" in lines[96000], lines
    assert ctl.qa.sample_rate == 48000 and not ctl.qa.armed


def test_a_failure_inside_a_part_keeps_the_rates_saved_before_it(ctl, monkeypatch):
    calls = {"n": 0}
    orig = CH._imd

    def failing(job):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("the simulated analyzer stopped answering")
        return orig(job)
    monkeypatch.setattr(CH, "_imd", failing)
    j, _ = _through(ctl, _start(ctl, steps=["shorted", "loopback", "swap"]))
    assert j["state"] == "failed", j
    unit = _serial(ctl)
    with_loop = [r for r in CH.CHAR_RATES if "loopback" in ((CH.kept(ctl.store, r, "unbalanced", unit=unit) or {}).get("stepsRun") or [])]
    assert len(with_loop) == 1, with_loop                                       # the first rate's loopback stands
    assert all("shorted" in CH.kept(ctl.store, r, "unbalanced", unit=unit)["stepsRun"] for r in CH.CHAR_RATES)
    assert ctl.qa.sample_rate == 48000 and not ctl.qa.armed


def test_a_rate_the_analyzer_refuses_is_said_and_the_other_rates_are_read(ctl, monkeypatch):
    orig = ctl._rate_in_job

    def refusing(ctx, rate, *a, **k):
        if getattr(ctx, "char_bench", None) == "loopback" and int(rate) == 96000:
            raise ValueError("the analyzer did not take 96 kHz")
        return orig(ctx, rate, *a, **k)
    monkeypatch.setattr(ctl, "_rate_in_job", refusing)
    j, _ = _through(ctl, _start(ctl, steps=["shorted", "loopback", "swap"], baseline="unbalanced"))
    assert j["state"] == "done", j
    unit = _serial(ctl)
    assert "loopback" in CH.kept(ctl.store, 48000, "unbalanced", unit=unit)["stepsRun"]
    assert "loopback" in CH.kept(ctl.store, 192000, "unbalanced", unit=unit)["stepsRun"]
    assert "loopback" not in CH.kept(ctl.store, 96000, "unbalanced", unit=unit)["stepsRun"]
    assert "96000|unbalanced" not in ctl.store.baselines()[unit]
    lines = {x["rate"]: x["words"] for x in j["results"][0]["endingRates"]}
    assert lines[96000] == ("96 kHz: saved for DAC measurements, only the shorted inputs' noise (unbalanced inputs); not read: the loopback, "
                            "the swap and the figures for analogue measurements (unbalanced inputs) (the analyzer could not be put at 96 kHz)."), lines


# -- every reader reads its own rate's record, and no other ---------------------------------------------------------------

def _records_at(c, monkeypatch, rates):
    """A run whose loopback, swap and baseline are read at `rates` only (as an earlier version read one rate a time);
    everything else as one full run makes it."""
    orig = CH.run
    monkeypatch.setattr(CH, "run", lambda ctx, steps=None, rates_=None: orig(ctx, steps, rates=list(rates)))
    try:
        j, _ = _through(c, _start(c, steps=["shorted", "loopback", "swap"]))
    finally:
        monkeypatch.setattr(CH, "run", orig)
    assert j["state"] == "done", j
    return j


def test_each_reader_reads_the_record_of_its_own_rate_only(ctl, monkeypatch):
    _records_at(ctl, monkeypatch, [48000, 96000])
    unit = _serial(ctl)
    assert "loopback" not in (CH.kept(ctl.store, 192000, "unbalanced", unit=unit) or {}).get("stepsRun", [])
    with ctl.lock:
        st96 = ctl.char_state(unit, "unbalanced", 96000, "dac")[0]
        st48 = ctl.char_state(unit, "unbalanced", 48000, "dac")[0]
        st384 = ctl.char_state(unit, "unbalanced", 384000, "dac")[0]
        # the judging of a DAC run at each capture rate
        fig96, why96 = ctl._char_for_dac(96000, "unbalanced")
        fig48, _ = ctl._char_for_dac(48000, "unbalanced")
        fig384, why384 = ctl._char_for_dac(384000, "unbalanced")
    assert st96["state"] in ("current", "skipped") and st48["state"] in ("current", "skipped")
    assert st384["state"] == "notSupported"
    assert fig96 is not None and fig96["rate"] == 96000 and fig48 is not None and fig48["rate"] == 48000
    assert fig384 is None and "384 kHz" in why384
    with ctl.lock:
        st192 = ctl.char_state(unit, "unbalanced", 192000, "dac")[0]
        fig192, why192 = ctl._char_for_dac(192000, "unbalanced")
    assert st192["state"] == "partial" and fig192 is None and why192
    # the card, the banner and a DAC result's notice: each rate its own line; the capture rate DAC measurements use
    # (a project's: with none open the program's defaults)
    ctl.new_project("Judged")
    ctl.patch_settings({"path": {"mode": "Unbalanced"}})
    C = ctl.characterisation()
    dac = {x["rate"]: x["state"] for x in C["chars"]["unbalanced"]["dac"]}
    assert dac == {48000: st48["state"], 96000: st96["state"], 192000: "partial"}
    # DAC measurements capture at 192 kHz (or 384 kHz): judged there, whatever is saved at 48 and 96 kHz
    got = C["dacJudged"]
    assert got["rate"] == 192000 and got["state"] == "partial" and got["wiring"] == "unbalanced", got


def test_a_baseline_at_another_rate_never_stands_for_this_one(ctl):
    unit = _serial(ctl)
    allb = {unit: {"48000|unbalanced": {"serial": unit, "rate": 48000, "wiring": "unbalanced", "at": "2026-12-01T10:00:00Z",
                                        "flags": [], "floors": {"0": {"L": {"flat": -110.0}}}, "thd": {"L": {"thdn": -100.0}}}}}
    with ctl.lock:
        assert ctl.char_state(unit, "unbalanced", 96000, "analogue", allb=allb)[0]["state"] == "none"
        assert ctl.char_state(unit, "unbalanced", 48000, "analogue", allb=allb)[0]["state"] == "current"
        assert ctl.char_state(unit, "balanced", 48000, "analogue", allb=allb)[0]["state"] == "none"


def test_a_record_of_one_rate_from_an_earlier_version_reads_characterised_there_and_not_characterised_elsewhere(ctl, monkeypatch):
    # an earlier version's run at 48 kHz: its loopback at 48 kHz only, its noise copied to the other rates' records
    _records_at(ctl, monkeypatch, [48000])
    C = ctl.characterisation()
    dac = {x["rate"]: x for x in C["chars"]["unbalanced"]["dac"]}
    assert dac[48000]["state"] in ("current", "skipped") and dac[48000]["made"]
    assert dac[96000]["state"] == "partial" and dac[192000]["state"] == "partial"
    assert dac[96000]["steps"] == ["shorted"]
    assert C["check384"]["rate"] == 384000


# -- the fix round: the guards, the way back, the outputs, the ledger, a record whole, the waits, the time --------------

def _spy_changes(c, monkeypatch, armed=None):
    """Every real change of rate the job makes (its destination), and whether the outputs were armed as it began."""
    seen = []
    orig = c._rate_in_job

    def spy(ctx, rate, *a, **k):
        if int(rate) != int(ctx.qa.sample_rate):
            seen.append(int(rate))
            if armed is not None:
                armed.append(bool(getattr(ctx.qa, "armed", False)))
        return orig(ctx, rate, *a, **k)
    monkeypatch.setattr(c, "_rate_in_job", spy)
    return seen


@pytest.mark.parametrize("start", (48000, 96000, 192000))
def test_the_sheets_count_of_rate_changes_is_the_runs_from_each_start_rate(tmp_path, monkeypatch, start):
    c = _ctl(tmp_path, start)
    try:
        armed = []
        seen = _spy_changes(c, monkeypatch, armed)
        j, _ = _through(c, _start(c, steps=["shorted", "loopback", "swap"], baseline="balanced", check384=True))
        assert j["state"] == "done", j
        ticked = ["unbalanced", "baseline:balanced", "check384"]
        assert seen == CH.rate_changes(ticked, start), (start, seen, CH.rate_changes(ticked, start))
        assert not any(armed), armed                    # never armed across a change of rate
        assert c.qa.sample_rate == start and not c.qa.armed
    finally:
        c.shutdown()


def test_the_sheet_states_what_the_plan_gives_each_wait_its_destinations(ctl):
    plans = ctl.characterisation()["sheet"]["plans"]
    p = plans["unbalanced,baseline:unbalanced,polarity,check384"]
    assert p["changes"] == len(CH.rate_changes(["unbalanced", "baseline:unbalanced", "polarity", "check384"], 48000))
    assert p["everyRate"] is True
    only = plans["polarity"]
    assert only["changes"] == 0 and only["everyRate"] is False
    waits = {48000: 10.0, 96000: 0.0, 192000: 60.0, 384000: 45.0}
    got = CH.run_plan(["shorted"], 48000, {"shorted": {"minutes": 2.0, "measured": True}}, waits)
    # 48 -> 96 (no wait timed: 0 s) -> 192 (60 s), then back to 48 (10 s)
    assert got["changes"] == 3 and abs(got["waitMinutes"] - round(70 / 60, 1)) < 1e-9 and got["measured"] is True


def test_a_baseline_only_run_is_never_left_armed_between_rates(ctl, monkeypatch):
    armed = []
    seen = _spy_changes(ctl, monkeypatch, armed)
    j, asked = _through(ctl, _start(ctl, steps=[], baseline="unbalanced"))
    assert j["state"] == "done" and asked == ["baseline"], (j, asked)
    assert len(seen) >= 2 and not any(armed), (seen, armed)
    assert not ctl.qa.armed


def test_during_the_384_khz_part_the_guards_hold_and_the_project_file_keeps_its_rate(ctl, monkeypatch):
    import json
    import threading
    from app import check384 as CK
    from app.controller import ApiError
    ctl.new_project("Rate kept")
    ctl.patch_settings({"path": {"mode": "Unbalanced"}})
    gate, inside = threading.Event(), threading.Event()
    orig = CK.run_quiet

    def held(ctx):
        ctx.set_rate(192000)
        ctx.set_rate(384000)
        inside.set()
        gate.wait(60)
        return orig(ctx)
    monkeypatch.setattr(CK, "run_quiet", held)
    job = _start(ctl, steps=["shorted"], check384=True)
    j = _wait(ctl, job["id"], ("waiting",))
    ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
    assert inside.wait(60)
    try:
        assert ctl.qa.sample_rate == 384000
        with pytest.raises(ApiError) as e:
            ctl.patch_settings({"thd": {"fft": 16384}})
        assert e.value.code == "busy"
        for start in (lambda: _start(ctl, steps=["shorted"]), lambda: ctl.check_384("quiet", by="test")):
            with pytest.raises(ApiError) as e:
                start()
            assert e.value.code == "busy" and ctl.qa.sample_rate == 384000      # nothing touched: still at 384 kHz
    finally:
        gate.set()
    j = _wait(ctl, job["id"], ("done", "failed", "cancelled"))
    assert j["state"] == "done", j
    assert ctl.qa.sample_rate == 48000 and ctl.settings["analyzer"]["rate"] == 48000
    on_disk = json.loads((ctl.session.path / "project.json").read_text())
    assert on_disk["settings"]["analyzer"]["rate"] == 48000, on_disk["settings"]["analyzer"]


def test_a_failed_reopen_ends_the_run_as_a_lost_analyzer_saying_what_was_saved(tmp_path, monkeypatch):
    from test_check384_flow import _make
    c = _make(tmp_path)
    try:
        orig = c._rate_in_job

        def failing(ctx, rate, *a, **k):
            if getattr(ctx, "char_bench", None) == "loopback" and int(rate) == 96000:
                c.qa.transport.fail_opens = 5
            return orig(ctx, rate, *a, **k)
        monkeypatch.setattr(c, "_rate_in_job", failing)
        j, asked = _through(c, _start(c, steps=["shorted", "loopback", "swap"]))
        assert j["state"] in ("failed", "cancelled"), j
        assert "swap" not in asked, asked                      # no cable asked for on a unit that is gone
        assert "stopped answering" in (c.status().get("error") or "") or c.status()["analyzer"].get("reconnecting")
        lines = {x["rate"]: x["words"] for x in j["results"][0]["endingRates"]}
        assert lines[192000].startswith("192 kHz: saved for DAC measurements, only the shorted inputs' noise and the loopback"), lines
        assert "not read: the loopback" in lines[96000], lines
    finally:
        c.shutdown()


def test_an_analyzer_unplugged_inside_the_384_khz_part_ends_the_run_there(ctl, monkeypatch):
    from app import check384 as CK
    orig = CK.run_quiet

    def unplugging(ctx):
        ctx.qa.transport.unplug_during_next_stream()
        return orig(ctx)
    monkeypatch.setattr(CK, "run_quiet", unplugging)
    j, asked = _through(ctl, _start(ctl, steps=["shorted", "loopback"], check384=True))
    assert j["state"] in ("failed", "cancelled") and asked == ["shorted"], (j["state"], asked)
    lines = {x["rate"]: x["words"] for x in j["results"][0]["endingRates"]}
    assert lines[384000] == "384 kHz: part 1 of 2 of the 384 kHz check (nothing playing) not read (the analyzer was lost).", lines
    for r in CH.CHAR_RATES:
        assert lines[r].startswith(f"{r // 1000} kHz: saved for DAC measurements, only the shorted inputs' noise"), lines


def test_a_way_back_that_fails_is_said_and_the_settings_show_the_rate_the_analyzer_is_at(ctl, monkeypatch):
    orig = ctl._rate_in_job

    def refusing(ctx, rate, *a, **k):
        if getattr(ctx, "char_bench", None) == "swap" and int(rate) == 48000:
            raise ValueError("the analyzer did not take 48 kHz")
        return orig(ctx, rate, *a, **k)
    monkeypatch.setattr(ctl, "_rate_in_job", refusing)
    j, _ = _through(ctl, _start(ctl, steps=["shorted", "loopback", "swap"]))
    assert j["state"] == "done", j
    now = ctl.qa.sample_rate
    assert now != 48000 and ctl.settings["analyzer"]["rate"] == now and not ctl.qa.armed
    end = j["results"][0]
    assert end["ending"].endswith(f"The analyzer is at {now // 1000} kHz, not at 48 kHz as before the run: it could not "
                                  "be put back."), end["ending"]


def test_a_cancel_inside_the_noise_sweep_keeps_the_noise_of_the_rates_read_before_it(ctl, monkeypatch):
    orig = ctl._rate_in_job

    def stopping(ctx, rate, *a, **k):
        if getattr(ctx, "char_bench", None) == "shorted" and int(rate) == 96000:
            ctl.job.cancel.set()
            raise E.Cancelled("cancelled during the noise")
        return orig(ctx, rate, *a, **k)
    monkeypatch.setattr(ctl, "_rate_in_job", stopping)
    j, _ = _through(ctl, _start(ctl, steps=["shorted", "loopback"]))
    assert j["state"] == "cancelled", j
    fig = CH.kept(ctl.store, 48000, "unbalanced", unit=_serial(ctl))
    assert fig and "shorted" in fig["stepsRun"] and any(k.endswith("|48000") for k in fig["noiseDbv"])
    lines = {x["rate"]: x["words"] for x in j["results"][0]["endingRates"]}
    assert lines[48000].startswith("48 kHz: saved for DAC measurements, only the shorted inputs' noise"), lines
    assert lines[96000] == "96 kHz: not read: the shorted inputs' noise and the loopback.", lines
    assert j["results"][0]["kept"]["partRates"] == {"shorted": [48000]}


def test_a_balanced_baseline_at_a_rate_refused_is_skipped_and_said(ctl, monkeypatch):
    orig = ctl._rate_in_job

    def refusing(ctx, rate, *a, **k):
        if getattr(ctx, "char_bench", None) == "balanced" and int(rate) == 96000:
            raise ValueError("the analyzer did not take 96 kHz")
        return orig(ctx, rate, *a, **k)
    monkeypatch.setattr(ctl, "_rate_in_job", refusing)
    j, asked = _through(ctl, _start(ctl, steps=[], baseline="balanced"))
    assert j["state"] == "done" and asked == ["baseline-balanced"], (j, asked)
    b = ctl.store.baselines()[_serial(ctl)]
    assert "48000|balanced" in b and "192000|balanced" in b and "96000|balanced" not in b
    lines = {x["rate"]: x["words"] for x in j["results"][0]["endingRates"]}
    assert lines[96000].startswith("96 kHz: not read: the figures for analogue measurements (balanced inputs) (the analyzer could not be put at 96 kHz"), lines
    assert lines[48000] == "48 kHz: saved for analogue measurements (balanced inputs).", lines


def test_a_record_without_its_swap_is_not_characterised_by_any_reader(ctl):
    j, _ = _through(ctl, _start(ctl, steps=["shorted", "loopback", "swap"]), stop_at="swap")
    assert j["state"] == "cancelled"
    C = ctl.characterisation()
    assert {x["state"] for x in C["chars"]["unbalanced"]["dac"]} == {"partial"}
    assert {w["wiring"]: w for w in C["wirings"]}["unbalanced"]["state"] == "none"
    assert all(x["state"] == "none" for x in C["wirings"][0]["savedRates"]), C["wirings"][0]["savedRates"]
    with ctl.lock:
        fig, why = ctl._char_for_dac(48000, "unbalanced")
    assert fig is None and "not characterised" in why
    with ctl.lock:
        assert ctl.char_state(_serial(ctl), "balanced", 384000, "dac")[0]["state"] == "notSupported"


def test_an_entry_with_no_measured_figures_is_no_baseline():
    assert CH.base_rate_state({"rate": 48000, "wiring": "unbalanced", "at": "2026-12-01T10:00:00Z"}, "unbalanced",
                              48000)["state"] == "none"
    full = {"rate": 48000, "at": "2026-12-01T10:00:00Z", "floors": {"0": {"L": {"flat": -110}}}, "thd": {"L": {"thdn": -100}}}
    assert CH.base_rate_state(full, "unbalanced", 48000)["state"] == "current"


def test_the_wait_after_each_change_is_waited_out_by_the_job_seen_and_cancellable(ctl, monkeypatch):
    from qa403.analyzer import QA403
    ctl.qa.relock_s = 0.4
    ctl.qa.wait_for_clock()                             # (the connect's own change of rate waited out first)
    early = []
    orig = QA403.record

    def checked(self, *a, **k):
        if self.clock_settling() > 0.05:
            early.append((self.sample_rate, self.clock_settling()))
        return orig(self, *a, **k)
    monkeypatch.setattr(QA403, "record", checked)
    said = []
    j = _start(ctl, steps=["shorted", "loopback"], check384=True)
    while True:
        st = ctl.job_info(j["id"])
        msg = ((st.get("progress") or {}).get("message") or "") if isinstance(st.get("progress"), dict) else ""
        if "Waiting for the analyzer to settle" in msg:
            said.append(msg)
        if st["state"] == "waiting":
            ctl.continue_job(j["id"], by="test", prompt=st["prompt"]["n"])
            _wait(ctl, j["id"], ("running", "done", "failed", "cancelled"))
        elif st["state"] in ("done", "failed", "cancelled"):
            break
        time.sleep(0.01)
    assert st["state"] == "done", st
    assert not early, early                             # no reading began before the wait after its change was over
    assert said and any(" kHz: " in m and m.endswith(" s") for m in said), said[:3]
    # a long wait: Cancel honoured within a second
    ctl.qa.relock_s = 30.0
    j = _start(ctl, steps=["shorted"])
    st = _wait(ctl, j["id"], ("waiting",))
    ctl.continue_job(j["id"], by="test", prompt=st["prompt"]["n"])
    end = time.monotonic() + 20
    while time.monotonic() < end and "Waiting" not in (((ctl.job_info(j["id"]).get("progress") or {}).get("message")) or ""):
        time.sleep(0.02)
    t0 = time.monotonic()
    ctl.cancel_job(j["id"])
    assert _wait(ctl, j["id"], ("cancelled", "failed", "done"), 20)["state"] == "cancelled"
    # (the wait itself answers within half a second; the way back after it is the rest, and never the 30 s wait)
    assert time.monotonic() - t0 < 15.0


def test_a_genuine_record_of_the_previous_version_reads_as_it_was_made(tmp_path):
    """tests/fixtures/char036/baselines_48k.json.gz: what 0.36.0 saved on the simulated analyzer for a characterisation
    (shorted, loopback, swap) with the unbalanced baseline at 48 kHz, and the balanced baseline alone. Read as it is, with
    no migration: characterised at 48 kHz, not at the others, and judged there only."""
    import gzip
    import shutil
    from pathlib import Path
    cfg = tmp_path / "config"
    cfg.mkdir()
    src = Path(__file__).parent / "fixtures" / "char036" / "baselines_48k.json.gz"
    with gzip.open(src, "rb") as a, open(cfg / "baselines.json", "wb") as b:
        shutil.copyfileobj(a, b)
    c = Controller(Store(tmp_path / "projects", config_dir=cfg), demo=True, fake_realtime=False)
    try:
        c.connect()
        C = c.characterisation()
        dac = {x["rate"]: x["state"] for x in C["chars"]["unbalanced"]["dac"]}
        assert dac[48000] in ("current", "skipped") and dac[96000] == "partial" and dac[192000] == "partial", dac
        for w in ("unbalanced", "balanced"):
            ana = {x["rate"]: x["state"] for x in C["chars"][w]["analogue"]}
            assert ana == {48000: "current", 96000: "none", 192000: "none"}, (w, ana)
        with c.lock:
            assert c._char_for_dac(48000, "unbalanced")[0] is not None
            assert c._char_for_dac(96000, "unbalanced")[0] is None
    finally:
        c.shutdown()


# -- the second round: settings held, an analyzer lost, interrupted sweeps, what storage holds, the first wait ---------

def _whole_three(c):
    j, _ = _through(c, _start(c, steps=["shorted", "loopback", "swap"]))
    assert j["state"] == "done", j
    unit = _serial(c)
    return {r: CH.kept(c.store, r, "unbalanced", unit=unit) for r in CH.CHAR_RATES}


def _noise_at(fig, rate):
    return {k: v for k, v in (fig.get("noiseDbv") or {}).items() if k.endswith(f"|{rate}")}


@pytest.mark.parametrize("how", ("cancel", "refuse"))
def test_an_interrupted_noise_sweep_leaves_the_records_saved_before_whole(ctl, monkeypatch, how):
    before = _whole_three(ctl)
    orig = ctl._rate_in_job

    def interrupt(ctx, rate, *a, **k):
        if getattr(ctx, "char_bench", None) == "shorted" and int(rate) == 96000:
            if how == "cancel":
                ctl.job.cancel.set()
                raise E.Cancelled("cancelled during the noise")
            raise ValueError("the analyzer did not take 96 kHz")
        return orig(ctx, rate, *a, **k)
    monkeypatch.setattr(ctl, "_rate_in_job", interrupt)
    j, _ = _through(ctl, _start(ctl, steps=["shorted"]))
    unit = _serial(ctl)
    after = {r: CH.kept(ctl.store, r, "unbalanced", unit=unit) for r in CH.CHAR_RATES}
    # (cancelled at 96 kHz: neither 96 nor 192 kHz read; refused at 96 kHz: the sweep goes on to 192 kHz)
    untouched = (96000, 192000) if how == "cancel" else (96000,)
    for r in untouched:
        assert _noise_at(after[r], r) == _noise_at(before[r], r), r          # its own noise as it was
        assert after[r]["parts"]["shorted"]["made"] == before[r]["parts"]["shorted"]["made"], r
    states = {x["rate"]: x["state"] for x in ctl.characterisation()["chars"]["unbalanced"]["dac"]}
    assert states[96000] in ("current", "skipped") and states[192000] in ("current", "skipped"), states
    lines = {x["rate"]: x["words"] for x in j["results"][0]["endingRates"]}
    assert lines[48000].startswith("48 kHz: saved for DAC measurements, only the shorted inputs' noise"), lines
    assert "not read: the shorted inputs' noise" in lines[96000], lines
    want = [48000] if how == "cancel" else [48000, 192000]
    assert j["results"][0]["kept"]["partRates"] == {"shorted": want}


def test_no_setting_changes_while_a_characterisation_waits_at_a_stop(ctl):
    from app.controller import ApiError
    job = _start(ctl, steps=["shorted"])
    _wait(ctl, job["id"], ("waiting",))
    with pytest.raises(ApiError) as e:
        ctl.patch_settings({"thd": {"fft": 16384}})
    assert e.value.code == "busy" and "The characterisation is running" in e.value.message
    ctl.cancel_job(job["id"])
    _wait(ctl, job["id"], ("cancelled", "done", "failed"))
    ctl.patch_settings({"thd": {"fft": 16384}})                # free again once it has ended


def test_an_analyzer_lost_inside_the_job_leaves_the_settings_at_the_start_rate(tmp_path, monkeypatch):
    from test_check384_flow import _make
    c = _make(tmp_path)
    try:
        orig = c._rate_in_job

        def failing(ctx, rate, *a, **k):
            if getattr(ctx, "char_bench", None) == "loopback" and int(rate) == 96000:
                c.qa.transport.fail_opens = 5
            return orig(ctx, rate, *a, **k)
        monkeypatch.setattr(c, "_rate_in_job", failing)
        j, _ = _through(c, _start(c, steps=["shorted", "loopback", "swap"]))
        assert j["state"] == "failed", j
        assert c.settings["analyzer"]["rate"] == 48000, c.settings["analyzer"]
        assert j["results"][0]["ending"].endswith("The analyzer was lost: nothing more was read, and the settings are at "
                                                  "48 kHz, as before the run.")
    finally:
        c.shutdown()


def test_a_failed_hand_back_from_the_384_khz_part_is_a_lost_analyzer_with_no_later_prompt(tmp_path, monkeypatch):
    from test_check384_flow import _make
    c = _make(tmp_path)
    try:
        orig = c._rate_in_job

        def failing(ctx, rate, *a, **k):
            if int(rate) == 192000 and k.get("capture384") is not None and int(ctx.qa.sample_rate) == 384000:
                c.qa.transport.fail_opens = 5                  # the part's own way back to 192 kHz
            return orig(ctx, rate, *a, **k)
        monkeypatch.setattr(c, "_rate_in_job", failing)
        j, asked = _through(c, _start(c, steps=["shorted", "loopback"], check384=True))
        assert j["state"] == "failed" and asked == ["shorted"], (j["state"], asked)
        assert c.settings["analyzer"]["rate"] == 48000
        assert "The analyzer was lost" in j["results"][0]["ending"]
    finally:
        c.shutdown()


def test_a_cancel_with_only_the_384_khz_part_saved_says_something_was_saved(tmp_path, monkeypatch):
    c = _ctl(tmp_path, 192000)
    try:
        def stop(job, *a, **k):
            c.job.cancel.set()
            raise E.Cancelled("cancelled before the noise")
        monkeypatch.setattr(CH, "_noise", stop)
        j, _ = _through(c, _start(c, steps=["shorted"], check384=True))
        k = j["results"][0]["kept"]
        assert j["state"] == "cancelled" and k["stepsRun"] == [] and k["anySaved"] is True, k
        lines = {x["rate"]: x["words"] for x in j["results"][0]["endingRates"]}
        assert lines[384000] == "384 kHz: part 1 of 2 of the 384 kHz check (nothing playing) passed; part 2 (with a DAC) is still to run: Run part 2 (with a DAC) on the Analyzer characterisation card's 384 kHz line.", lines
    finally:
        c.shutdown()


def test_a_baseline_and_a_384_khz_part_that_cant_be_written_are_read_not_saved(ctl, monkeypatch):
    from app import check384 as CK

    def no_room(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(CK, "keep", no_room)
    j, _ = _through(ctl, _start(ctl, steps=["shorted"], check384=True))
    lines = {x["rate"]: x["words"] for x in j["results"][0]["endingRates"]}
    assert lines[384000].startswith("384 kHz: part 1 of 2 of the 384 kHz check (nothing playing) read but not saved (the program's "
                                    "settings folder couldn't be written"), lines
    monkeypatch.setattr(ctl.store, "save_baselines", no_room)
    j, _ = _through(ctl, _start(ctl, steps=[], baseline="unbalanced"))
    assert j["state"] == "failed", j
    lines = {x["rate"]: x["words"] for x in j["results"][0]["endingRates"]}
    assert lines[48000].startswith("48 kHz: read but not saved: the figures for analogue measurements (unbalanced inputs) (the program's settings folder "
                                   "couldn't be written"), lines


def test_the_polarity_cue_comes_only_once_the_wait_after_a_change_of_rate_is_over(ctl, monkeypatch):
    from qa403.analyzer import QA403
    ctl.qa.relock_s = 0.6
    ctl.patch_settings({"analyzer": {"rate": 96000}})          # a change of rate on the page, just before
    cues = []
    orig = ctl._pause

    def watched(job, qa, wiring, text, info, **k):
        if str(info.get("step") or "").startswith("polarity:"):
            cues.append(ctl.qa.clock_settling())
        return orig(job, qa, wiring, text, info, **k)
    monkeypatch.setattr(ctl, "_pause", watched)
    job = _start(ctl, steps=["polarity"])
    while True:
        st = _wait(ctl, job["id"], ("waiting", "done", "failed", "cancelled"))
        if st["state"] != "waiting":
            break
        kw = {"choice": "check"} if st["prompt"].get("needs") == "choice" else {}
        ctl.continue_job(job["id"], by="test", prompt=st["prompt"]["n"], **kw)
        _wait(ctl, job["id"], ("running", "done", "failed", "cancelled"))
    assert cues and all(x <= 0.05 for x in cues), cues


def test_the_plan_counts_no_wait_the_settling_times_skip():
    waits = {48000: 60.0, 96000: 60.0, 192000: 60.0, 384000: 60.0}
    seq = CH.plan_changes(["rate-wait"], 48000)
    assert [r for r, _ in seq] == CH.rate_changes(["rate-wait"], 48000)
    got = CH.run_plan(["rate-wait"], 48000, {"rate-wait": {"minutes": 5.0, "measured": False}}, waits)
    assert abs(got["waitMinutes"] - sum(1 for _r, w in seq if w)) < 1e-9 and any(not w for _r, w in seq)


def test_an_interrupted_settling_times_sweep_leaves_the_waits_saved_before(ctl, monkeypatch):
    monkeypatch.setattr(CH, "RATE_WAIT_S", 1.2)          # 87 s on the bench
    j, _ = _through(ctl, _start(ctl, steps=["shorted", "loopback", "swap", "rate-wait"]))
    assert j["state"] == "done", j
    unit = _serial(ctl)
    before = CH.kept(ctl.store, 192000, "unbalanced", unit=unit)
    assert "192000" in before["waitsS"]
    orig = ctl._rate_in_job

    def stopping(ctx, rate, *a, **k):
        if getattr(ctx, "char_no_settle", False) and int(rate) == 192000:
            ctl.job.cancel.set()
            raise E.Cancelled("cancelled during the settling times")
        return orig(ctx, rate, *a, **k)
    monkeypatch.setattr(ctl, "_rate_in_job", stopping)
    j, _ = _through(ctl, _start(ctl, steps=["rate-wait"]))
    assert j["state"] == "cancelled", j
    after = CH.kept(ctl.store, 192000, "unbalanced", unit=unit)
    assert after["waitsS"].get("192000") == before["waitsS"]["192000"]
    assert after["parts"]["rate-wait"]["made"] == before["parts"]["rate-wait"]["made"]
    assert {x["rate"]: x["state"] for x in ctl.characterisation()["chars"]["unbalanced"]["dac"]}[192000] in ("current", "skipped")


@pytest.mark.parametrize("dac, tail", [
    ("failed", "; part 2 (with a DAC) failed when it was last run. To run it again, choose Go to the 384 kHz check."),
    ("otherFirmware", "; part 2 (with a DAC) was made with other firmware. To run it again, choose Go to the 384 kHz check."),
    ("notJudged", "; part 2 (with a DAC) was not judged when it was last run. To run it again, choose Go to the 384 kHz check."),
    ("passed", "; part 2 (with a DAC) had passed, so 384 kHz is offered.")])
def test_the_ending_s_384_khz_line_says_what_is_true_of_part_2(ctl, monkeypatch, dac, tail):
    """The closing round, C3: the ending never sends the person to a button the card does not offer."""
    orig = ctl.capture_384_state

    def told():
        st = orig()
        return dict(st, parts=dict(st.get("parts") or {}, dac=dac))
    monkeypatch.setattr(ctl, "capture_384_state", told)
    j, _ = _through(ctl, _start(ctl, steps=["shorted"], check384=True))
    lines = {x["rate"]: x["words"] for x in j["results"][0]["endingRates"]}
    assert lines[384000] == "384 kHz: part 1 of 2 of the 384 kHz check (nothing playing) passed" + tail, lines[384000]
