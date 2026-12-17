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


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


def _ctl(tmp_path, rate=48000):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.patch_settings({"analyzer": {"settle": 0.1, "rate": rate}})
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
    j, asked = _through(ctl, _start(ctl, steps=["shorted", "loopback", "swap", "polarity"], baseline="unbalanced"))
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
    assert changes <= 9, seen
    end = j["results"][0]
    assert end["endingLead"].startswith("Characterisation finished")
    lines = {x["rate"]: x["words"] for x in end["endingRates"]}
    assert set(lines) == {48000, 96000, 192000, 384000}
    for r in CH.CHAR_RATES:
        assert lines[r] == f"{r // 1000} kHz: saved the DAC characterisation (unbalanced) and the unbalanced baseline.", lines[r]
    assert lines[384000] == "384 kHz: the capture check with nothing playing passed."
    assert "kept" not in end["ending"]                                          # "saved", never "kept"
    assert set(end["readouts"]) == {"48000", "96000", "192000"}
    assert end["kept"]["partRates"]["loopback"] == [48000, 96000, 192000]


def test_without_the_384_khz_check_ticked_it_is_not_read_and_the_check_is_left_as_it_was(ctl):
    j, _ = _through(ctl, _start(ctl, steps=["shorted"], check384=False))
    assert j["state"] == "done", j
    assert ctl.capture_384_state()["parts"]["quiet"] == "none"
    assert 384000 not in {x["rate"] for x in j["results"][0]["endingRates"]}


def test_a_failed_384_khz_check_is_saved_said_with_its_figure_and_keeps_the_rate_greyed(tmp_path):
    from test_check384_flow import _make
    c = _make(tmp_path, "noise80")
    try:
        j, _ = _through(c, _start(c, steps=["shorted"]))
        assert j["state"] == "done", j
        assert c.capture_384_state()["parts"]["quiet"] == "failed" and not c.capture_384_state()["available"]
        line = {x["rate"]: x["words"] for x in j["results"][0]["endingRates"]}[384000]
        assert line.startswith("384 kHz: the capture check with nothing playing failed: Noise, 20 Hz to 80 kHz"), line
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
        assert "saved the DAC characterisation's shorted inputs' noise and loopback" in lines[r], lines[r]
        assert "the unbalanced baseline" in lines[r] and "not read: the swap" in lines[r], lines[r]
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
    assert "not read: the analyzer could not be put at 96 kHz" in lines[96000], lines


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
                                        "flags": []}}}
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
