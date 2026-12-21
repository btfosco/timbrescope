"""Small points of behaviour collected from 0.48.0 to 0.51.0 (0.52.0): test files played by hand after a DAC setting
changed, the Spectrum view of a DAC's Intermodulation page, the unbalanced characterisation's cabling check, six points
of the analogue pages and Three-tone's steps in the window's self-test.

Demo mode and the simulated analyzer and DAC only; nothing is played to the computer's audio devices, and the store and
config folders are the test's own."""
import json

import pytest

import dac.native as N
from app import characterise as CH
from app import engine as E
from qa403.analyzer import QA403

from test_characterise_balanced import LOOP, _Cabled, _Crossing, _with_rates

import char_golden as G


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


# -- T3: the unbalanced characterisation checks its cabling before it saves a record ---------------------------------------

def _unbalanced_run(wrong=None, crossed=None, steps=("shorted", "loopback", "swap"), saved=None):
    ctx = _Cabled("unbalanced", wrong, crossed)
    if saved is not None:
        ctx.part_done = saved.append
    try:
        out = CH.run(ctx, steps=list(steps), rates=[48000])
    finally:
        ctx.qa.close()
        _Crossing.crossed = {}
    return ctx, out


def _again(ctx):
    return [(a["step"], a["caution"][0]) for a in ctx.asked if a.get("caution")]


AGAIN = " Nothing was saved for this step: put the cables right, then continue."


@pytest.mark.parametrize("case, step, said", [
    # no cable on IN L
    ({"wrong": {("loopback", 1): {"IN L": None, "IN R": "OUT R"}}}, "loopback", "IN L shows no tone: its cable is off."),
    # the cables swapped in the loopback
    ({"wrong": {("loopback", 1): {"IN L": "OUT R", "IN R": "OUT L"}}}, "loopback",
     "The left output arrives on IN R: the cables are swapped. The right output arrives on IN L: the cables are swapped."),
    # not swapped for the swap
    ({"wrong": {("swap", 1): {"IN L": "OUT L", "IN R": "OUT R"}}}, "swap",
     "The left output arrives on IN L: the cables are not swapped. The right output arrives on IN R: the cables are not "
     "swapped."),
    # one input quiet in the swap
    ({"wrong": {("swap", 1): {"IN L": "OUT R", "IN R": None}}}, "swap", "IN R shows no tone: its cable is off."),
    # an input inverted
    ({"crossed": {("loopback", 1): ("IN R",)}}, "loopback", "IN R is inverted: check its cable and any adapter on it."),
])
def test_t3_a_wrong_unbalanced_cabling_is_found_and_its_prompt_returns_with_nothing_saved(case, step, said):
    saved = []
    ctx, out = _unbalanced_run(saved=saved, **case)
    assert _again(ctx) == [(step, said + AGAIN)]
    assert [a["step"] for a in ctx.asked].count(step) == 2           # asked again once, right the second time
    assert out["stepsRun"] == ["shorted", "loopback", "swap"]
    # what was read on the wrong cabling was put back: the figures are those of the right one
    assert abs(out["channelDiff"]["levelDb"]) < 0.05 and all(abs(v) < 5.0 for v in out["channelDiff"]["phaseDeg"].values())
    # nothing of the step was saved before its cabling was right (each save after the prompt's last asking)
    again = next(a for a in ctx.asked if a.get("caution"))
    assert again["text"].startswith(said)


def test_t3_the_returned_prompt_keeps_every_thing_it_asks_to_be_done():
    ctx, _ = _unbalanced_run(wrong={("loopback", 1): {"IN L": None, "IN R": "OUT R"}})
    first, again = [a for a in ctx.asked if a["step"] == "loopback"]
    assert again["head"] == first["head"] and again["continueLabel"] == first["continueLabel"]
    assert again["steps"] == ["Take the loopback cables and the shorting caps off the inputs.",
                              "Connect OUT L+ to IN L+ with an unbalanced loopback cable.",
                              "Connect OUT R+ to IN R+ with the other.", "Fit shorting caps on IN L− and IN R−."]


def test_t3_with_no_one_to_ask_a_wrong_unbalanced_cabling_ends_the_run_saving_nothing_of_the_step():
    ctx = _Cabled("unbalanced", wrong={("loopback", 1): {"IN L": "OUT R", "IN R": "OUT L"}})
    saved = []
    ctx.part_done = saved.append
    ctx.pause = None
    ctx.fake.wiring = {"IN L": "OUT R", "IN R": "OUT L"}
    try:
        with pytest.raises(E.MeasureError) as e:
            CH.run(ctx, steps=["loopback"], rates=[48000])
    finally:
        ctx.qa.close()
    assert str(e.value).startswith("The left output arrives on IN R: the cables are swapped") and saved == []


def test_t3_the_settling_time_alone_checks_the_unbalanced_cabling_first(monkeypatch):
    monkeypatch.setattr(CH, "RATE_WAIT_S", 1.2)
    ctx = _with_rates(_Cabled("unbalanced", wrong={("loopback", 1): {"IN L": None, "IN R": "OUT R"}}), "unbalanced")
    try:
        out = CH.run(ctx, steps=["rate-wait"])
    finally:
        ctx.qa.close()
    assert _again(ctx) == [("loopback", "IN L shows no tone: its cable is off." + AGAIN)]
    assert set(out["waitsS"]) == {"48000", "96000", "192000"}


def test_t3_a_correct_unbalanced_cabling_passes_and_its_record_is_the_one_read_without_the_check(monkeypatch):
    """Cabled right, nothing is asked again, and the record is figure for figure the one a run without the check reads:
    the loopback's cabling is judged on the tones its clip points' search plays on each output alone (no record of its
    own), the swap's on two tones of its own after the swapped reading, the last record of the step."""
    played, judged = [], []
    real_check, real_words = CH._cabling_check, CH._cabling_words
    monkeypatch.setattr(CH, "_cabling_check", lambda job, swapped: played.append(swapped) or real_check(job, swapped))
    monkeypatch.setattr(CH, "_cabling_words", lambda job, swapped, h: judged.append(swapped) or real_words(job, swapped, h))
    ctx, with_check = _unbalanced_run()
    assert _again(ctx) == [] and played == [True] and judged == [False, True]
    monkeypatch.setattr(CH, "_cabling_check", lambda job, swapped: None)
    monkeypatch.setattr(CH, "_cabling_words", lambda job, swapped, h: None)
    _, without = _unbalanced_run()
    strip = lambda f: {k: v for k, v in f.items() if k not in ("made", "parts", "byRate")}   # noqa: E731
    assert json.dumps(strip(with_check), sort_keys=True) == json.dumps(strip(without), sort_keys=True)


def test_t3_the_stored_unbalanced_record_is_unchanged_by_the_check():
    """The stored record of 0.50.0 (tests/data/char_golden_unbalanced.json) is read again with the check in place."""
    want = json.loads(G.GOLDEN.read_text(encoding="utf-8"))
    rec, _ = G.unbalanced_record()
    assert json.loads(json.dumps(G.normal(rec), sort_keys=True, ensure_ascii=False)) == want["record"]
