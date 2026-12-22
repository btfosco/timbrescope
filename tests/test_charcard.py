"""The Analyzer characterisation card made plain (the owner, 16 December 2026), the app's side: what GET
/analyzer/characterisation says of what is saved, in "saved" words, with what the card needs to say it a row per wiring
(the baseline's other sample rates, the reasons a characterisation is out of date), and the words that feed a DAC
run's record left as they were.

Demo mode only: a Controller over the simulated analyzer (unpaced); nothing is played to the computer's audio devices,
and the store and config folders are the test's own."""
import pytest

import dac.native as N
from app import baseline as BL
from app import characterise as CH
from app.controller import Controller
from app.store import Store

from test_characterise_kept import _full


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def ctl(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.patch_settings({"analyzer": {"settle": 0.1}})        # (every part is read at three rates since 0.37.0: no long waits)
    c.connect()
    c.qa.settle_s = 0.0
    yield c
    c.shutdown()


def _base(rate, wiring, at="2026-12-12T10:00:00Z", flags=(), **over):
    # (with measured figures: an entry without them is no baseline, since 0.37.0)
    return dict({"rate": rate, "wiring": wiring, "at": at, "flags": list(flags), "floors": {"0": {"L": {"flat": -110.0}}},
                 "thd": {"L": {"thdn": -100.0}}}, **over)


def _put(ctl, serial, records):
    allb = ctl.store.baselines()
    allb.setdefault(serial, {}).update({BL.key(b["rate"], b["wiring"]): b for b in records})
    ctl.store.save_baselines(allb)


def _bases(got):
    return {b["wiring"]: b for b in got["baselines"]}


def test_nothing_saved_says_not_characterised_and_never_kept(ctl):
    got = ctl.characterisation()
    b = _bases(got)
    assert b["unbalanced"]["words"] == "Unbalanced, 48 kHz: not characterised."
    assert b["balanced"]["words"] == "Balanced, 48 kHz: not characterised."
    assert b["unbalanced"]["savedRates"] == [] and b["balanced"]["savedRates"] == []
    # about the DAC characterisation alone, never "nothing" beside a baseline that may be saved
    # (since 0.51.0 both wirings are characterised: the same words for each, naming it)
    assert got["words"].startswith(f"No DAC characterisation is saved for this analyzer at 48 kHz with {got['wiring']} "
                                   "inputs"), got["words"]
    beside = {p["key"]: p for p in got["sheet"]["parts"]}["baseline"]["beside"]
    assert beside == "Not characterised for this wiring and rate."
    said = [got["words"], beside] + [x["words"] for x in got["baselines"]]
    assert not any("kept" in s.lower() for s in said), said


def test_a_saved_baseline_says_characterised_on_its_day_and_a_flagged_one_what_failed_in_words(ctl):
    serial = ctl.qa.info.serial
    _put(ctl, serial, [_base(48000, "unbalanced"), _base(48000, "balanced", flags=["noise", "thd"])])
    b = _bases(ctl.characterisation())
    assert b["unbalanced"]["state"] == "current"
    assert b["unbalanced"]["words"] == f"Unbalanced, 48 kHz: characterised {CH._day('2026-12-12T10:00:00Z')}."
    assert b["balanced"]["state"] == "flagged" and b["balanced"]["flags"] == ["noise", "thd"]
    assert b["balanced"]["words"] == (f"Balanced, 48 kHz: characterised {CH._day('2026-12-12T10:00:00Z')}, flagged: its noise "
                                      "and distortion failed their limit or a healthy analyzer's figures.")
    _put(ctl, serial, [_base(48000, "balanced", flags=["thd"])])
    assert _bases(ctl.characterisation())["balanced"]["words"].endswith(
        "flagged: its distortion failed its limit or a healthy analyzer's figures.")


def test_a_baseline_saved_only_at_another_rate_is_said_with_that_rate(ctl):
    serial = ctl.qa.info.serial
    _put(ctl, serial, [_base(96000, "balanced", at="2026-12-10T10:00:00Z"), _base(192000, "balanced"),
                       # a record holding only the relock's time is no baseline, at any rate
                       {"rate": 96000, "wiring": "unbalanced", "relockOnly": True, "at": "2026-12-11T10:00:00Z"}])
    b = _bases(ctl.characterisation())
    assert b["balanced"]["state"] == "none"
    assert b["balanced"]["words"] == "Balanced, 48 kHz: not characterised (characterised at 96 and 192 kHz)."
    assert [x["rate"] for x in b["balanced"]["savedRates"]] == [96000, 192000]
    assert b["balanced"]["savedRates"][0]["at"] == "2026-12-10T10:00:00Z"
    assert b["unbalanced"]["savedRates"] == [] and b["unbalanced"]["words"] == "Unbalanced, 48 kHz: not characterised."


def test_the_other_analyzers_carry_a_baseline_per_wiring(ctl):
    _put(ctl, "OTHER_1", [_base(48000, "balanced")])
    BL.keep_characterisation(ctl.store, 48000, "unbalanced", _full(), unit="OTHER_1")
    got = ctl.characterisation()
    (o,) = got["others"]
    assert [b["wiring"] for b in o["baselines"]] == ["unbalanced", "balanced"]
    assert o["baselines"][1]["state"] == "current" and o["baselines"][0]["state"] == "none"
    assert "OTHER_1" not in str(got)                                              # by label, never the serial


def test_with_no_analyzer_the_words_say_saved(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    try:
        got = c.characterisation()
        assert got["connected"] is False
        assert got["words"] == ("No analyzer is connected: its own figures are saved for the unit. Connect it to see "
                                "them, or to make them.")
    finally:
        c.shutdown()


def test_the_standing_gives_its_reasons_apart_and_its_words_as_before():
    """The words feed a DAC run's note when the characterisation is out of date: they stay as they were. The card
    takes the reasons apart (`why`), in its own words."""
    st = CH.standing(_full(), "unbalanced", firmware=60)
    assert st["state"] == "current" and st["why"] == []
    old = CH.standing(_full(), "unbalanced", firmware=61)
    assert old["state"] == "outOfDate"
    assert old["why"] == ["made with firmware 60, and this unit now runs 61"]
    assert old["words"] == (f"Unbalanced: characterised {CH._day('2026-11-01T10:00:00Z')}, at 48, 96 and 192 kHz, "
                            "made with firmware 60, and this unit now runs 61.")
    bare = CH.standing(_full(harmonics={}), "unbalanced", firmware=60)
    assert "no harmonics saved" in bare["words"] and "no harmonics saved" in bare["why"]
    assert CH.standing(None, "unbalanced")["why"] == [] and CH.standing(None, "balanced")["why"] == []
    # (since 0.51.0 balanced inputs are characterised: their standing reads as the unbalanced one's; a wiring this
    # version does not know is still "not supported", in the same words as before)
    assert CH.standing(None, "balanced")["words"] == ("Balanced: not characterised. DAC readings with balanced inputs will "
                                                       "read 'not judged' until it is.")
    other = CH.standing(None, "mixed")
    assert other["state"] == "notBuilt" and other["words"] == ("Mixed: not supported in this version, which cannot "
                                                               "characterise mixed inputs for DAC measurements. DAC readings "
                                                               "with mixed inputs run, but read 'not judged'.")
    none = CH.standing(None, "unbalanced")
    assert none["words"] == "Unbalanced: not characterised. DAC readings with unbalanced inputs will read 'not judged' until it is."


# ---- the fix round: one rate per state, the DAC capture rate, 384 kHz, the timed wait carried, what a run wrote ----

import time  # noqa: E402

from app import export as XP  # noqa: E402


def test_the_dac_standing_is_given_at_each_rate_and_the_capture_rate_is_named(ctl):
    """The loopback's parts stay with the rate they were read at; only the noise and the waits cover the others."""
    serial = ctl.qa.info.serial
    CH.keep(ctl.store, 48000, "unbalanced", _full(), unit=serial)
    got = ctl.characterisation()
    w = {x["wiring"]: x for x in got["wirings"]}["unbalanced"]
    sr = {x["rate"]: x for x in w["savedRates"]}
    assert sr[48000]["state"] == "current"
    # its noise alone there: not characterised (since 0.37.0 every reader says so, the legacy members too)
    assert set(sr) == {48000, 96000, 192000} and sr[192000]["state"] == "none"
    assert got["dacCapture"] == {"rate": 192000} and got["cardRate"] == 48000
    CH.keep(ctl.store, 192000, "unbalanced", _full(rate=192000), unit=serial)
    sr = {x["rate"]: x for x in {x["wiring"]: x for x in ctl.characterisation()["wirings"]}["unbalanced"]["savedRates"]}
    assert sr[192000]["state"] == "current"
    assert {x["wiring"]: x for x in got["wirings"]}["balanced"]["savedRates"] == []


def test_at_384_khz_the_card_speaks_for_192_khz(ctl, monkeypatch):
    serial = ctl.qa.info.serial
    _put(ctl, serial, [_base(192000, "unbalanced")])
    monkeypatch.setattr(ctl.qa, "sample_rate", 384000)
    got = ctl.characterisation()
    assert got["rate"] == 384000 and got["cardRate"] == 192000
    assert _bases(got)["unbalanced"]["state"] == "current" and _bases(got)["unbalanced"]["rate"] == 192000


def _confirm(c):
    hk = c.characterisation()["hookup"]
    return {"key": hk["key"], "checks": [True] * len(hk["checks"])}


def _through(c, job, stop_at=None):
    while True:
        end = time.monotonic() + 300     # (0.53.0) the settling option also times the clock: about 35 s more between two stops
        while c.job_info(job["id"])["state"] not in ("waiting", "done", "failed", "cancelled"):
            assert time.monotonic() < end
            time.sleep(0.01)
        j = c.job_info(job["id"])
        if j["state"] != "waiting":
            return j
        p = j["prompt"]
        if p["step"] == stop_at:
            c.cancel_job(job["id"])
            stop_at = "__done__"
            # (a stopped job is ending its step: nothing more is answered, its end is waited for)
            while c.job_info(job["id"])["state"] == "waiting":
                time.sleep(0.01)
            continue
        kw = {"choice": "skip"} if p.get("needs") == "choice" else {}
        c.continue_job(job["id"], by="test", prompt=p["n"], **kw)
        while c.job_info(job["id"])["state"] == "waiting" and c.job_info(job["id"])["prompt"]["n"] == p["n"]:
            time.sleep(0.01)


def test_a_baseline_saved_keeps_the_sample_rate_settling_wait_timed_there(ctl):
    """The one change to what is stored: the wait measure_relock timed is carried into the baseline written anew."""
    serial = ctl.qa.info.serial
    ctl.store.save_baselines({serial: {BL.key(48000, "unbalanced"): {
        "relockOnly": True, "serial": serial, "rate": 48000, "wiring": "unbalanced", "at": "2026-12-01T10:00:00Z",
        "relock": 40.0, "relockReadings": [[1.0, -100.0]], "relockAt": "2026-12-01T10:00:00Z"}}})
    ctl._baselines = None
    j = _through(ctl, ctl.characterise(by="test", steps=[], baseline="unbalanced", confirm=_confirm(ctl)))
    assert j["state"] == "done", j
    e = ctl.store.baselines()[serial][BL.key(48000, "unbalanced")]
    assert not e.get("relockOnly") and e.get("floors")                          # a baseline now
    assert (e["relock"], e["relockReadings"], e["relockAt"]) == (40.0, [[1.0, -100.0]], "2026-12-01T10:00:00Z")
    unit = BL.unit_of(ctl.store.baselines()[serial], 48000, "unbalanced")
    assert BL.relock_wait("Measured", unit) == 60.0                             # still used: 1.5 x 40 s


def test_the_ending_says_what_this_run_wrote_and_names_the_unit(ctl):
    serial = ctl.qa.info.serial
    CH.keep(ctl.store, 48000, "unbalanced", _full(), unit=serial)            # noise at every rate, from before
    j = _through(ctl, ctl.characterise(by="test", steps=["loopback"], confirm=_confirm(ctl)))
    k = j["results"][0]["kept"]
    # never the noise it inherited; the loopback at every rate (since 0.37.0)
    assert k["stepsRun"] == ["loopback"] and k["rates"] == [48000, 96000, 192000]
    assert k["unitLabel"] == XP.unit_label(ctl.store, serial) and k["notSaved"] is None


def test_cancelled_before_the_first_part_saves_nothing_and_during_one_keeps_those_before(ctl):
    j = _through(ctl, ctl.characterise(by="test", steps=["shorted", "loopback", "swap"], confirm=_confirm(ctl)),
                 stop_at="shorted")
    assert j["state"] == "cancelled" and j["results"][0]["kept"]["stepsRun"] == []
    assert j["results"][0]["kept"]["rates"] == []
    j = _through(ctl, ctl.characterise(by="test", steps=["shorted", "loopback", "swap"], confirm=_confirm(ctl)),
                 stop_at="swap")
    k = j["results"][0]["kept"]
    assert j["state"] == "cancelled" and k["stepsRun"] == ["shorted", "loopback"]
    assert k["rates"] == [48000, 96000, 192000]


def test_a_write_that_fails_part_way_says_which_part_and_the_rates_it_reached(ctl, monkeypatch):
    calls = {"n": 0}
    real = BL.keep_characterisation

    def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 2:                                                   # the shorted noise's second rate
            raise OSError(28, "No space left on device")
        return real(*a, **kw)
    monkeypatch.setattr(BL, "keep_characterisation", flaky)
    j = _through(ctl, ctl.characterise(by="test", steps=["shorted", "loopback", "swap"], confirm=_confirm(ctl)))
    k = j["results"][0]["kept"]
    # (since 0.37.0 each rate's noise is saved as it is read: 48 kHz's reached the file, 96 kHz's write failed)
    assert j["state"] == "failed" and k["stepsRun"] == ["shorted"] and k["partRates"] == {"shorted": [48000]}
    assert k["notSaved"]["part"] == "shorted" and k["notSaved"]["rate"] == 96000 and k["notSaved"]["rates"] == [48000]


def test_a_failed_last_rewrite_says_every_part_was_saved_and_stops_nothing(ctl, monkeypatch):
    real = CH.keep
    seen = {"n": 0}

    def last_fails(store, rate, wiring, figures, *, unit=""):
        seen["n"] += 1
        # after each rate's noise (three), the noise again whole (three) and each rate's loopback (three): the last
        # rewrite's first rate
        if seen["n"] == 10:
            raise OSError(13, "Permission denied")
        return real(store, rate, wiring, figures, unit=unit)
    monkeypatch.setattr(CH, "keep", last_fails)
    j = _through(ctl, ctl.characterise(by="test", steps=["shorted", "loopback"], confirm=_confirm(ctl)))
    end = j["results"][0]["ending"]
    assert j["state"] == "done", j
    assert j["results"][0]["kept"]["stepsRun"] == ["shorted", "loopback"]
    assert "couldn't be kept" not in end and "Every part was saved as it finished, and stands" in end
    assert "loses nothing" not in end


# ---- the second round: what each rate's own record holds, the rate in every answer, the ending per part ----------


def test_the_standing_words_say_the_rate_its_loopback_is_held_at():
    st = CH.standing(_full(), "unbalanced", firmware=60)
    assert st["words"] == (f"Unbalanced: characterised {CH._day('2026-11-01T10:00:00Z')}, at 48 kHz (its noise at 48, 96 "
                           "and 192 kHz). DAC readings with unbalanced inputs are judged against it.")


def test_each_rates_record_says_what_it_was_read_with(ctl):
    serial = ctl.qa.info.serial
    CH.keep(ctl.store, 48000, "unbalanced", _full(), unit=serial)
    w = {x["wiring"]: x for x in ctl.characterisation()["wirings"]}["unbalanced"]
    sr = {x["rate"]: x for x in w["savedRates"]}
    assert "loopback" in sr[48000]["steps"] and sr[96000]["steps"] == ["shorted"] and "loopback" in w["steps"]


def test_with_no_analyzer_the_answer_still_names_the_rate_the_card_speaks_for(tmp_path):
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    try:
        c.settings["analyzer"]["rate"] = 384000
        got = c.characterisation()
        assert got["connected"] is False and got["rate"] == 384000 and got["cardRate"] == 192000
    finally:
        c.shutdown()


def test_the_ending_names_the_rates_of_each_part(ctl):
    j = _through(ctl, ctl.characterise(by="test", steps=["shorted", "loopback"], confirm=_confirm(ctl)))
    k = j["results"][0]["kept"]
    # (since 0.37.0 the loopback at every rate)
    assert k["partRates"] == {"shorted": [48000, 96000, 192000], "loopback": [48000, 96000, 192000]}
    j = _through(ctl, ctl.characterise(by="test", steps=["rate-wait"], confirm=_confirm(ctl)))
    k = j["results"][0]["kept"]
    assert j["state"] == "done" and k["stepsRun"] == ["rate-wait"]
    assert k["partRates"]["rate-wait"] == [48000, 96000, 192000]


def test_a_part_written_in_part_is_said_so_in_the_ending_too(ctl, monkeypatch):
    calls = {"n": 0}
    real = BL.keep_characterisation

    def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError(28, "No space left on device")
        return real(*a, **kw)
    monkeypatch.setattr(BL, "keep_characterisation", flaky)
    j = _through(ctl, ctl.characterise(by="test", steps=["shorted", "loopback"], confirm=_confirm(ctl)))
    end = j["results"][0]["ending"]
    assert "nothing of it was kept" not in end and "couldn't be kept" not in end
    # (since 0.37.0 each rate's noise saved as read, a line per rate from the ledger of what was written)
    lines = {x["rate"]: x["words"] for x in j["results"][0]["endingRates"]}
    assert lines[48000].startswith("48 kHz: saved for DAC measurements, only the shorted inputs' noise"), lines
    assert lines[96000].startswith("96 kHz: read but not saved: the shorted inputs' noise (the program's settings folder "
                                   "couldn't be written (No space left on device))"), lines
    assert lines[192000].startswith("192 kHz: not read: the shorted inputs' noise"), lines
