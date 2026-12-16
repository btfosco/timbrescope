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
    c.connect()
    yield c
    c.shutdown()


def _base(rate, wiring, at="2026-12-12T10:00:00Z", flags=(), **over):
    return dict({"rate": rate, "wiring": wiring, "at": at, "flags": list(flags), "floors": {}, "thd": {}}, **over)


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
    assert got["words"].startswith(f"Nothing is saved for this analyzer at 48 kHz with {got['wiring']} inputs")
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
                                      "and distortion failed their limits.")
    _put(ctl, serial, [_base(48000, "balanced", flags=["thd"])])
    assert _bases(ctl.characterisation())["balanced"]["words"].endswith("flagged: its distortion failed its limit.")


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
    assert "no harmonics kept" in bare["words"] and "no harmonics saved" in bare["why"]
    assert CH.standing(None, "unbalanced")["why"] == [] and CH.standing(None, "balanced")["why"] == []
    assert CH.standing(None, "balanced")["words"] == ("Balanced: not supported in this version, which cannot characterise "
                                                       "balanced inputs for DAC measurements. DAC readings with balanced "
                                                       "inputs run, but read 'not judged'.")
    none = CH.standing(None, "unbalanced")
    assert none["words"] == "Unbalanced: not characterised. DAC readings with unbalanced inputs will read 'not judged' until it is."
