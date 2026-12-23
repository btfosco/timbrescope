"""What the characterisation keeps: each part kept when it is finished (not when the job ends); a part run
again over an earlier record replaces only itself, every other part keeping its own date, firmware, level and notes;
nothing missing made to look present, nothing old made to look new; "current" only with real coverage; a relock timed
alone is not a baseline; the readout's attributions (the swap's sense, a shared legacy clip point).

Demo mode only: a Controller over the simulated analyzer (unpaced), or app.characterise's functions on records made
here; nothing is played to the computer's audio devices."""
import copy
import time

import pytest

import dac.native as N
from app import baseline as BL
from app import characterise as CH
from app.controller import Controller
from app.store import Store
from dac import capture as C
from conftest import quick_settle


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
    quick_settle(c)
    c.connect()
    c.qa.settle_s = 0.0
    yield c
    c.shutdown()


def _confirm(c, level=0.0):
    hk = next(x for x in c.characterisation()["sheet"]["levels"] if x["dbv"] == level)["hookup"]
    return {"key": hk["key"], "checks": [True] * len(hk["checks"])}


def _full(**over):
    """A complete record as a run at +16.5 dBV made it on 1 Nov 2026, with firmware 60."""
    noise = {f"{r}|{rate}": {"L": -110.0, "R": -110.0} for r in C.RANGES_DBV for rate in CH.CHAR_RATES}
    harm = {f"{r}|2": {c: {str(h): -150.0 for h in CH.HARMONICS} for c in "LR"} for r in (0, 6, 12, 18)}
    made = "2026-11-01T10:00:00Z"
    fig = {"noiseDbv": noise, "mainsDbv": {k: {} for k in noise}, "harmonics": harm, "clipDbv": {"0": 0.55},
           "clipByInputDbv": {"0": {"L": 0.55, "R": 0.56}}, "rangeStepsDb": {"0|6": 0.01}, "rangeStepRepeatDb": {},
           "channelDiff": {"levelDb": 0.01, "phaseDeg": {"997": 0.1, "20000": 0.2}}, "polarityKnown": True,
           "polarity": {"L": "non-inverting", "R": "non-inverting"}, "made": made, "ceilingDbv": 16.5,
           "aboveCeiling": [], "rate": 48000, "wiring": "unbalanced",
           "stepsRun": ["shorted", "loopback", "swap", "polarity"], "ratesRead": list(CH.CHAR_RATES), "missingRates": [],
           "notes": ["a loopback note"],
           "parts": {k: {"made": made, "firmware": 60, "ceilingDbv": 16.5 if k in ("loopback", "swap") else None,
                         "notes": ["a loopback note"] if k == "loopback" else [], "above": []}
                     for k in ("shorted", "loopback", "swap", "polarity")}}
    fig.update(over)
    return fig


# ---- each part kept when it is finished -----------------------------------------------------------------------------

def test_the_parts_finished_are_kept_while_the_job_still_waits(ctl):
    job = ctl.characterise(by="test", steps=["shorted", "loopback", "swap"], confirm=_confirm(ctl))
    while True:
        j = _wait(ctl, job["id"], ("waiting", "done", "failed"))
        assert j["state"] == "waiting", j
        if j["prompt"]["step"] == "swap":
            break
        ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        _wait(ctl, job["id"], ("running",))
    fig = CH.kept(ctl.store, 48000, "unbalanced", unit=ctl.qa.info.serial)      # read while it waits at the swap
    assert fig and set(fig["stepsRun"]) == {"shorted", "loopback"} and set(fig["parts"]) == {"shorted", "loopback"}
    assert all(fig["parts"][k]["made"] and fig["parts"][k]["seconds"] is not None for k in ("shorted", "loopback"))
    ctl.cancel_job(job["id"])
    _wait(ctl, job["id"], ("cancelled",))


# ---- merging and standing -------------------------------------------------------------------------------------------

def test_a_part_run_again_replaces_only_itself_and_dates_the_record_by_its_oldest_part():
    old = _full()
    new = {"noiseDbv": {"0|48000": {"L": -111.0, "R": -111.0}}, "mainsDbv": {}, "rate": 48000, "wiring": "unbalanced",
           "stepsRun": ["shorted"], "made": "2026-11-28T10:00:00Z", "notes": ["a shorted note"],
           "parts": {"shorted": {"made": "2026-11-28T10:00:00Z", "firmware": 61, "ceilingDbv": None,
                                 "notes": ["a shorted note"], "above": []}}, "notRun": ["loopback", "swap"]}
    got = CH._merge(old, new)
    assert got["parts"]["loopback"]["made"] == "2026-11-01T10:00:00Z" and got["parts"]["loopback"]["firmware"] == 60
    assert got["parts"]["shorted"]["firmware"] == 61 and got["made"] == "2026-11-01T10:00:00Z"   # never newer than its oldest part
    assert got["ceilingDbv"] == 16.5 and "notRun" not in got
    assert got["notes"] == ["a shorted note", "a loopback note"]                # each part keeps its own words
    # the part run again replaces the whole of itself: its other rates' noise read before is not kept under its new
    # date and firmware (they were kept before)
    assert got["noiseDbv"] == {"0|48000": {"L": -111.0, "R": -111.0}}


def test_a_single_step_run_never_makes_figures_an_older_record_lacks_look_present():
    old = _full()
    for k in ("mainsDbv", "clipByInputDbv", "rangeStepRepeatDb", "parts"):
        old.pop(k)
    assert CH.standing(old, "unbalanced")["state"] == "outOfDate"
    new = {"polarityKnown": True, "polarity": {"L": "non-inverting", "R": "non-inverting"}, "rate": 48000,
           "wiring": "unbalanced", "stepsRun": ["polarity"], "made": "2026-11-28T10:00:00Z", "notes": [],
           "parts": {"polarity": {"made": "2026-11-28T10:00:00Z", "firmware": 60, "notes": [], "above": []}}}
    got = CH._merge(old, new)
    assert "mainsDbv" not in got and "clipByInputDbv" not in got and "rangeStepRepeatDb" not in got
    st = CH.standing(got, "unbalanced")
    assert st["state"] == "outOfDate" and "1 Nov 2026" in st["words"]          # still the old record's date


def test_current_needs_every_range_rate_and_channel_and_the_same_firmware():
    assert CH.standing(_full(), "unbalanced", firmware=60)["state"] == "current"
    thin = _full(noiseDbv={f"0|{r}": {"L": -110.0, "R": -110.0} for r in CH.CHAR_RATES})
    st = CH.standing(thin, "unbalanced", firmware=60)
    assert st["state"] == "outOfDate" and "ranges" in st["words"]
    one = _full()
    one["noiseDbv"]["6|48000"] = {"L": -110.0}                 # (its own rate's: 48 kHz)
    assert CH.standing(one, "unbalanced", firmware=60)["state"] == "outOfDate"
    # since 0.37.0 a record is judged at its own rate only: a range missing at another rate does not put it out of date
    other = _full()
    other["noiseDbv"]["6|96000"] = {"L": -110.0}
    assert CH.standing(other, "unbalanced", firmware=60)["state"] == "current"
    st = CH.standing(_full(), "unbalanced", firmware=61)
    assert st["state"] == "outOfDate" and "firmware" in st["words"]
    none = _full(harmonics={})
    assert CH.standing(none, "unbalanced", firmware=60)["state"] == "outOfDate"


def test_another_rates_record_keeps_its_date_and_says_its_own_rate(tmp_path):
    f = tmp_path / "baselines.json"
    fig = _full()
    CH.keep(f, 48000, "unbalanced", fig, unit="U")
    at96 = CH.kept(f, 96000, "unbalanced", unit="U")
    assert at96["rate"] == 96000 and at96["made"] == "2026-11-01T10:00:00Z"
    # (since 0.37.0 a record without its loopback and swap is no characterisation: it says what it holds, at its rate)
    st = CH.standing(at96, "unbalanced")
    assert st["state"] == "none" and "at 96 kHz (only the shorted inputs' noise saved there)" in st["words"], st


def test_a_relock_timed_alone_is_not_a_baseline(ctl):
    serial = ctl.qa.info.serial
    allb = ctl.store.baselines()
    allb.setdefault(serial, {})[BL.key(48000, "unbalanced")] = {"relockOnly": True, "serial": serial, "rate": 48000,
                                                                 "wiring": "unbalanced", "relock": {"s": 30.0}}
    ctl.store.save_baselines(allb)
    ctl._baselines = None
    got = {b["wiring"]: b for b in ctl.characterisation()["baselines"]}
    assert got["unbalanced"]["state"] == "none"
    # the sheet ticks the baseline for that wiring: what is missing (the wiring set, the value asserted)
    ctl.new_project("Unbalanced")
    ctl.patch_settings({"path": {"mode": "Unbalanced"}})
    assert next(p for p in ctl.characterisation()["sheet"]["parts"] if p["key"] == "baseline")["ticked"] is True


# ---- the readout's attributions -------------------------------------------------------------------------------------

def test_the_readout_says_the_swaps_sense_and_a_legacy_clip_point_as_shared():
    ro = CH.readout(_full())
    assert ro["channelDiff"]["sense"] == "L less R"
    legacy = _full()
    legacy.pop("clipByInputDbv")
    r0 = CH.readout(legacy)["ranges"][0]
    assert r0["clipShared"] is True and r0["clip"] == {"L": 0.55, "R": 0.55}
    assert CH.readout(_full())["ranges"][0]["clipShared"] is False


def test_the_ending_with_the_polarity_skipped_and_a_baseline_kept_says_no_dac_characterisation_was_kept(ctl):
    job = ctl.characterise(by="test", steps=["polarity"], baseline="unbalanced", confirm=_confirm(ctl))
    while True:
        j = _wait(ctl, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            break
        p = j["prompt"]
        ctl.continue_job(job["id"], by="test", prompt=p["n"], **({"choice": "skip"} if p.get("needs") == "choice" else {}))
        _wait(ctl, job["id"], ("running", "done", "failed", "cancelled"))
    end = j["results"][0]["ending"]
    # (since 0.37.0 "saved", and the baseline said at each rate it was saved at)
    assert "nothing was saved" not in end and "no DAC characterisation was saved" in end and "for analogue measurements (unbalanced inputs)" in end, end


# ---- a part run again, what "current" needs, failures, the balanced prompt, a part not kept, the ending kept -------

def test_a_part_reread_for_some_rates_drops_that_parts_old_rates_rather_than_redate_them():
    """A part run again replaces the whole of that part, its old rates' figures with it."""
    new = {"noiseDbv": {f"{r}|48000": {"L": -111.0, "R": -111.0} for r in C.RANGES_DBV}, "rate": 48000,
           "wiring": "unbalanced", "stepsRun": ["shorted"], "made": "2026-11-28T10:00:00Z", "notes": [],
           "parts": {"shorted": {"made": "2026-11-28T10:00:00Z", "firmware": 61, "notes": [], "above": []}}}
    got = CH._merge(_full(), new)
    assert set(k.split("|")[1] for k in got["noiseDbv"]) == {"48000"}          # 96 and 192 kHz no longer claimed
    assert got["parts"]["shorted"]["firmware"] == 61
    assert CH.standing(got, "unbalanced", firmware=61)["state"] == "outOfDate"


def test_current_needs_known_firmware_both_inputs_harmonics_and_both_swap_phases():
    legacy = _full()
    legacy.pop("parts")                                                       # firmware unknown
    assert CH.standing(legacy, "unbalanced", firmware=60)["state"] == "outOfDate"
    one = _full()
    one["harmonics"] = {k: {"L": v["L"], "R": {"2": -150.0}} for k, v in one["harmonics"].items()}
    assert CH.standing(one, "unbalanced", firmware=60)["state"] == "outOfDate"
    swap = _full(channelDiff={"levelDb": 0.01, "phaseDeg": {"997": 0.1}})
    assert CH.standing(swap, "unbalanced", firmware=60)["state"] == "outOfDate"
    full = _full(channelDiff={"levelDb": 0.01, "phaseDeg": {"997": 0.1, "20000": 0.2}})
    assert CH.standing(full, "unbalanced", firmware=60)["state"] == "current"


def test_a_rate_kept_for_the_first_time_holds_only_what_was_read():
    figs = {"noiseDbv": {f"0|{r}": {"L": -110.0, "R": -110.0} for r in CH.CHAR_RATES}, "rate": 48000,
            "wiring": "unbalanced", "stepsRun": ["shorted"], "made": "2026-11-28T10:00:00Z", "notes": [],
            "parts": {"shorted": {"made": "2026-11-28T10:00:00Z", "firmware": 60, "notes": [], "above": []}}}
    part = CH._rate_part(figs, "unbalanced")
    for k in ("harmonics", "clipDbv", "channelDiff", "polarityKnown", "polarity"):
        assert k not in part, k


def test_the_level_said_against_points_left_out_is_their_own_parts():
    fig = _full(aboveCeiling=[], ceilingDbv=16.5)
    fig["parts"]["swap"]["ceilingDbv"] = 0.0
    fig["parts"]["swap"]["above"] = [{"step": "swap", "what": "the swap's tone", "toneDbv": 2.0}]
    fig["aboveCeiling"] = fig["parts"]["swap"]["above"]
    rows = CH.not_read_rows(fig)
    assert rows[0]["cause"].endswith("0 dBV") and "16.5" not in rows[0]["cause"]
    assert "0 dBV" in CH.standing(fig, "unbalanced", firmware=60)["short"]


def test_real_failures_are_their_own_rows_and_not_asked_for_only_what_was_not():
    fig = _full(polarityKnown=False, polarity={"L": None, "R": "inverting"})
    fig["parts"]["loopback"]["failures"] = [{"step": "loopback", "what": "harmonics", "where": "0.5 dB under +6 dBV",
                                             "why": "overloaded"}]
    rows = CH.not_read_rows(fig)
    causes = [r["cause"] for r in rows]
    assert any("overload" in r["what"] or "overload" in r["cause"].lower() for r in rows), rows
    pol = next(r for r in rows if "polarity" in r["what"].lower() or "polarity" in r["cause"].lower())
    assert pol["cause"] != "Not asked for, or not run" and "IN L" in pol["what"], rows
    assert not any(r["cause"] == "Not asked for, or not run" and "polarity" in r["what"] for r in rows), causes


def test_the_balanced_prompt_names_the_four_bnc_connections():
    words = " ".join(CH.BALANCED_DO)
    assert "XLR" not in words
    for c in ("OUT L+ to IN L+", "OUT L− to IN L−", "OUT R+ to IN R+", "OUT R− to IN R−"):
        assert c in words, c


def test_a_part_that_cant_be_saved_stops_the_job_and_says_which_parts_reached_storage(ctl, monkeypatch):
    calls = {"n": 0}
    real = CH.keep

    def keep(*a, **k):
        calls["n"] += 1
        if calls["n"] >= 2:
            raise PermissionError(13, "Permission denied", "/Users/someone/.timbrescope/baselines.json")
        return real(*a, **k)
    monkeypatch.setattr(CH, "keep", keep)
    job = ctl.characterise(by="test", steps=["shorted", "loopback", "swap"], confirm=_confirm(ctl))
    while True:
        j = _wait(ctl, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            break
        ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        _wait(ctl, job["id"], ("running", "waiting", "done", "failed", "cancelled"))
    assert j["state"] == "failed", j
    end = j["results"][0]["ending"]
    # (since 0.37.0 in "saved" words)
    assert "the shorted inputs' noise" in end and "couldn't be saved" in end and "/Users" not in end, end
    assert "/Users" not in (ctl.status()["error"] or "")
    assert not any("/Users" in e["text"] for e in ctl.log() if e.get("job") == job["id"])


def test_a_baseline_only_run_says_no_dac_characterisation_was_kept_and_its_ending_survives_opening_a_project(ctl):
    job = ctl.characterise(by="test", steps=[], baseline="unbalanced", confirm=_confirm(ctl))
    while True:
        j = _wait(ctl, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            break
        ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        _wait(ctl, job["id"], ("running", "waiting", "done", "failed", "cancelled"))
    assert "No DAC characterisation was saved" in j["results"][0]["ending"], j["results"][0]["ending"]
    ctl.new_project("Afterwards")
    st = ctl.state()
    assert st["job"] is None and st["charJob"]["id"] == job["id"]
    assert st["charJob"]["results"][0]["ending"] == j["results"][0]["ending"]


def test_a_not_current_characterisation_is_not_handed_to_a_dac_run(ctl):
    serial = ctl.qa.info.serial
    CH.keep(ctl.store, 48000, "unbalanced", {"noiseDbv": {"0|48000": {"L": -118.0, "R": -118.0}}, "stepsRun": ["shorted"],
                                              "rate": 48000, "wiring": "unbalanced"}, unit=serial)
    ctl.new_project("Use")
    ctl.patch_settings({"path": {"mode": "Unbalanced"}})
    with ctl.lock:
        got, why = ctl._char_for_dac(48000, "unbalanced")
    assert got is None and "not judged" in why


# ---- firmware: the required parts' decide; an optional one from another firmware is left out on its own --------------

def test_an_optional_part_from_another_firmware_is_left_out_on_its_own():
    fig = _full()
    fig["parts"]["polarity"]["firmware"] = 59
    st = CH.standing(fig, "unbalanced", firmware=60)
    assert st["state"] == "skipped", st
    assert "polarity" in st["short"] and "firmware 59" in st["short"], st
    got, why = CH.for_dac(fig, "unbalanced", firmware=60)
    assert got is not None and why is None
    assert "polarity" not in got and "polarityKnown" not in got and "polarity" not in got["parts"]
    # a required part from another firmware: the whole record is not current, as before
    fig["parts"]["loopback"]["firmware"] = 59
    assert CH.standing(fig, "unbalanced", firmware=60)["state"] == "outOfDate"
    assert CH.for_dac(fig, "unbalanced", firmware=60)[0] is None


def test_a_unit_whose_firmware_cant_be_read_has_no_current_record():
    st = CH.standing(_full(), "unbalanced", firmware=CH.FIRMWARE_UNREAD)
    assert st["state"] == "outOfDate" and "firmware can't be read" in st["words"], st
    got, why = CH.for_dac(_full(), "unbalanced", firmware=CH.FIRMWARE_UNREAD)
    assert got is None and "firmware can't be read" in why


def test_the_loopback_run_again_replaces_its_close_in_skirt_too():
    old = _full(closeInSRtHz=[[10.0, 4e-12], [100.0, 5e-13]])
    new = {"closeInSRtHz": [[10.0, 9e-12], [100.0, 7e-13]], "harmonics": {}, "rate": 48000, "wiring": "unbalanced",
           "stepsRun": ["loopback"], "made": "2026-11-28T10:00:00Z", "notes": [],
           "parts": {"loopback": {"made": "2026-11-28T10:00:00Z", "firmware": 60, "notes": [], "above": []}}}
    assert CH._merge(old, new)["closeInSRtHz"] == [[10.0, 9e-12], [100.0, 7e-13]]
    # left out, it is carried over as it was
    other = {"noiseDbv": {}, "rate": 48000, "wiring": "unbalanced", "stepsRun": ["shorted"], "made": "2026-11-28T10:00:00Z",
             "notes": [], "parts": {"shorted": {"made": "2026-11-28T10:00:00Z", "firmware": 60, "notes": [], "above": []}}}
    assert CH._merge(old, other)["closeInSRtHz"] == [[10.0, 4e-12], [100.0, 5e-13]]
