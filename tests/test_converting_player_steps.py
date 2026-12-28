"""A step of DC, two shifts, and a slip where little of the record shows it, the player stated as converting the files (issue 7).

Each record is a cosine whose time moves by known amounts at known places, with a step of its offset at a known place, in white
noise from a seeded generator: what was planted is known without the code under test. A change of DC is noted and not judged; a
slip of 100 ns or more fails, whatever is beside it."""
import dataclasses
import re

import numpy as np
import pytest

from dac import names as NM
from dac import pathcheck as PC
from dac import signals
from dac.model import spec
from test_converting_player_periods import FLAGGED, NONE, VOLTS, _judged, _part

FRAME = 32 / 45.1584e6                                   # a DSD1024 device frame of 32 bits, 709 ns
BENCH = dict(hz=997.0, period_s=1.0, seconds=2.0)        # the bench's record: two periods of a second
SPLICE = "the predictor finds a splice near capture frame "


def _step(volts, at, over=0.0, only="LR", cut=None):
    """The offset higher by `volts` from `at` on, reached over `over` seconds, or as a filter that ends at `cut` Hz leaves it."""
    def add(t, c):
        if c not in only:
            return np.zeros(len(t))
        if cut:                                          # the step response of a windowed sinc of 64 samples either side
            k = np.arange(-64, 65)
            h = np.sinc(2 * cut * k * (t[1] - t[0])) * np.blackman(129)
            return volts * np.interp(t, t[0] + (np.argmax(t >= at) + k) * (t[1] - t[0]), np.cumsum(h) / np.sum(h))
        return volts * (np.clip((t - at) / over, 0.0, 1.0) if over else (t >= at))
    return add


# -- a step of DC alone ------------------------------------------------------------------------------------------------------

HOW = {"abrupt": dict(), "over 1 ms": dict(over=1e-3), "over 30 us": dict(over=30e-6), "filtered": dict(cut=20000.0)}


@pytest.mark.parametrize("at", (0.7, 1.05, 1.3))
@pytest.mark.parametrize("volts", (0.2e-3, 0.5e-3, -2e-3))
@pytest.mark.parametrize("how", HOW)
def test_a_step_of_dc_alone_fails_nothing_and_is_said(volts, how, at):
    part = _part(add=_step(volts, at, **HOW[how]), noise=2e-6, **BENCH)
    pc, info = _judged(part)
    assert info["flags"] == [] and pc.word == "confirmed", (pc.detail, info["periods"])
    assert info["predictor"]["R"]["flagged"] or how != "abrupt"
    if info["predictor"]["R"]["flagged"]:                # (a slower one, or a smaller, the search for splices does not see)
        (step,) = info["predictor"]["R"]["dcSteps"]
        assert step["volts"] == pytest.approx(volts, rel=0.05) and step["atS"] == pytest.approx(at, abs=2e-4)
        said = next(w for w in info["notes"] if w.endswith("(R)"))
        assert re.match(r"the DC offset changes by [\d.]+ (µV|mV) [\d.]+ m?s into the record \(R\)$", said), said
        assert re.match(r"a DC offset change of [\d.]+ (µV|mV)$", NM.short_finding(said).replace(" (R)", "")), NM.short_finding(said)
        assert any(w.startswith(SPLICE) for w in _judged(part, NONE)[1]["flags"])


@pytest.mark.parametrize("at", (0.0013, 0.0022, 0.01, 0.03, 1.98, 1.99, 1.996))
@pytest.mark.parametrize("volts", (0.2e-3, 2e-3))
@pytest.mark.parametrize("how", HOW)
def test_a_step_of_dc_near_the_record_s_ends_fails_nothing(volts, how, at):
    """There it can leave a small difference between periods, which is a doubt and no failure."""
    pc, info = _judged(_part(add=_step(volts, at, **HOW[how]), noise=2e-6, **BENCH))
    assert info["flags"] == [] and pc.word in ("confirmed", "cannot tell"), (pc.detail, info["periods"])


def test_two_steps_of_dc_are_both_said():
    pc, info = _judged(_part(add=lambda t, c: _step(0.3e-3, 0.6)(t, c) - _step(0.5e-3, 1.4)(t, c), noise=2e-6, **BENCH))
    assert pc.word == "confirmed" and [round(d["volts"] * 1e4) for d in info["predictor"]["L"]["dcSteps"]] == [3, -5]


@pytest.mark.parametrize("slip", (FRAME, -FRAME, 1 / 44100, 150e-9))
@pytest.mark.parametrize("volts", (0.0, 0.2e-3, 2e-3))
def test_a_real_splice_fails_with_and_without_a_step_of_dc_beside_it(volts, slip):
    for beside in (0.0, 1e-3):
        pc, info = _judged(_part(add=_step(volts, 1.3 + beside), slip=slip, at=1.3, noise=2e-6, **BENCH))
        assert pc.word == "failed" and any(w.startswith(SPLICE) for w in info["flags"]), (volts, slip, beside, pc.detail)


@pytest.mark.parametrize("volts", (0.0, 0.5e-3, 2e-3))
def test_samples_lost_and_given_back_beside_a_step_of_dc_still_fail(volts):
    """Four samples of silence: no slip after them, and no step from one level to another."""
    gone = lambda t, c: np.where((t >= 1.3) & (t < 1.3 + 4 / 88200), -VOLTS * np.cos(2 * np.pi * 997.0 * t + 0.4), 0.0)
    pc, info = _judged(_part(add=lambda t, c: gone(t, c) + _step(volts, 1.3)(t, c), noise=2e-6, **BENCH))
    assert pc.word == "failed" and any(w.startswith(SPLICE) for w in info["flags"])


# -- two shifts --------------------------------------------------------------------------------------------------------------

def _two(a, first, b, second, volts=VOLTS):
    def add(t, c):
        moved = np.where(t >= a, first, 0.0) + np.where(t >= b, second, 0.0)
        return volts * (np.cos(2 * np.pi * 997.0 * (t - moved) + 0.4) - np.cos(2 * np.pi * 997.0 * t + 0.4))
    return add


@pytest.mark.parametrize("steps", ((90e-9, -120e-9), (-120e-9, 90e-9), (90e-9, 120e-9)))
@pytest.mark.parametrize("a, b", ((1.0, 1.94), (0.06, 1.0), (0.7, 1.3), (0.4, 1.97), (0.03, 1.6)))
def test_the_larger_of_two_shifts_decides(a, b, steps):
    """At -1 dBFS, and at -20 dBFS, where the search for splices sees neither."""
    for volts in (VOLTS, VOLTS / 9):
        pc, info = _judged(_part(add=_two(a, steps[0], b, steps[1], volts), volts=volts, noise=20e-6, **BENCH))
        assert pc.word == "failed", (volts, pc.detail, info["periods"]["L"]["lastingShift"])


@pytest.mark.parametrize("apart", (0.01, 0.02, 0.03, 0.05))
def test_two_shifts_too_close_to_be_told_apart_are_not_confirmed(apart):
    """What is left of 90 ns less 120 ns is a lasting 30 ns."""
    for a in (0.7, 1.0, 1.3):
        for one, two in ((90e-9, -120e-9), (-120e-9, 90e-9)):
            for volts in (VOLTS, VOLTS / 9):
                pc, info = _judged(_part(add=_two(a, one, a + apart, two, volts), volts=volts, noise=20e-6, **BENCH))
                assert info["flags"] or info.get("smallDeparture"), (a, apart, volts, pc.detail)


# -- a slip beside a change of DC --------------------------------------------------------------------------------------------

LOW = dict(rate=96000, hz=20.0, volts=0.35, noise=20e-6, period_s=0.05, seconds=1.0)


@pytest.mark.parametrize("only", ("R", "LR"))
def test_a_slip_beside_a_change_of_dc_is_not_dropped_with_it(only):
    """31 uV of a slip under a step of 150 uV, 20 cycles of the tone and 20 uV of noise."""
    step = _step(150e-6, 0.5, only=only)
    pc, info = _judged(_part(add=step, slip=FRAME, at=0.5, only=only, **LOW))
    r = info["periods"]["R"]
    assert pc.word == "failed" and r["judged"] == "failed" and r["slipS"] == pytest.approx(FRAME, rel=0.05), (pc.detail, r)
    assert r["dcChange"]["volts"] == pytest.approx(150e-6, rel=0.05) and any(w.startswith(FLAGGED) for w in info["flags"])
    assert _judged(_part(add=step, only=only, **LOW))[1]["flags"] == []


def test_where_a_slip_near_the_change_of_dc_can_t_be_ruled_out_the_row_says_so():
    """The same offset beside a tone at -60 dBFS: nothing of a slip is seen, and one of 100 ns would not be."""
    drift = lambda t, c: -170e-6 * np.exp(-t / 0.05) if c == "R" else 0.0 * t
    pc, info = _judged(_part(add=drift, volts=VOLTS / 890, noise=12e-6, **BENCH))
    r = info["periods"]["R"]
    assert pc.word == "cannot tell" and info["flags"] == [] and r["flagged"] == [] and r["judged"] == "cannot tell", (pc.detail, r)
    (said,) = info["doubts"]
    assert said.startswith("Successive periods differ because the DC offset changes ") and said.endswith(
        " into the record (R). A slip of 100 ns or more near it can't be ruled out, because the tone is too weak compared with the noise there.")
    assert NM.short_finding(said) == "a small difference between periods (R)"


# -- a slip beside the part that is not judged --------------------------------------------------------------------------------

@pytest.mark.parametrize("noise", (2e-6, 20e-6))
@pytest.mark.parametrize("end", (False, True), ids=("start", "end"))
@pytest.mark.parametrize("off", (-20, 0, 1, 2, 5, 48))
def test_a_slip_beside_the_part_that_is_not_judged_fails(off, end, noise):
    """At -20 dBFS, the crest at sample 192 of 96 kHz, 709 ns lost `off` samples after it in R alone; and mirrored."""
    n = 2 * 96000
    crest, at = (n - 192, n - 192 - off) if end else (192, 192 + off)

    def tone(t, c):
        moved = np.where(t >= (at - 0.5) / 96000, FRAME if c == "R" else 0.0, 0.0)
        return (0.357 if c == "L" else 0.35) * np.cos(2 * np.pi * 997.0 * (t - crest / 96000 - moved))
    pc, info = _judged(_part(96000, volts=0.0, add=tone, noise=noise, **BENCH))
    assert pc.word == "failed" and all(w.endswith("(R)") for w in info["flags"]), (pc.detail, info["periods"]["R"])


# -- what a confirmed record could have shown ----------------------------------------------------------------------------------

def _two_tones(volts):
    """1000 and 5000 Hz, equally strong, twenty periods, 2 uV of noise."""
    own = signals.make(spec("sine", 44100, freq=997.0, level=-1.0)).lines
    lines = own + tuple(dataclasses.replace(ln, freq=5000.0) for ln in own)
    return _part(volts=volts, add=lambda t, c: volts * np.cos(2 * np.pi * 5000.0 * t), noise=2e-6, lines=lines)


def test_a_record_that_could_not_show_a_slip_of_100_ns_is_not_confirmed():
    part = _two_tones(VOLTS / 2800)                                            # -70 dBFS
    pc, info = _judged(part)
    could = min(r["smallestSlipS"] for r in info["periods"].values())
    assert info["flags"] == [] and 100e-9 < could < 1 / 44100 and not any(r["lastingShift"]["available"] for r in info["periods"].values())
    assert pc.word == "cannot tell" and pc.figures["slipUnseen"] == ["tone"] and pc.figures["checked"] == [] and info["slipUnseen"] is True
    assert pc.reason == "slip-unseen" and pc.detail == "Nothing flagged in 1 record; 1 could not show a slip of 100 ns."
    assert info["doubts"][0] == ("it could not show a slip of 100 ns. It could not be tested for a lasting shift, because its signal is not one "
                                 f"steady tone. The smallest slip it could show is about {PC._time(could)}")
    (row,) = NM.continuity_shown(pc.figures, pc.reasons)["rows"]
    assert NM.short_finding(info["doubts"][0]) == row[5] == "could not show a slip of 100 ns"
    none, old = _judged(part, NONE)
    assert none.word == "confirmed" and "slipUnseen" not in none.figures and "slipUnseen" not in old


def test_a_record_that_could_show_one_stays_confirmed():
    """By either test: two tones by their periods, one tone of two periods by its timing."""
    for part in (_two_tones(VOLTS / 280), _part(noise=2e-6, **BENCH), _part(volts=VOLTS / 9, noise=2e-6, **BENCH)):
        pc, info = _judged(part)
        assert pc.word == "confirmed" and "slipUnseen" not in info and "slipUnseen" not in pc.figures, (pc.detail, info["periods"])


@pytest.mark.parametrize("periods, sine, said", (
    ({"L": {"smallestSlipS": 80e-9}}, False, None),
    ({"L": {"smallestSlipS": 4e-6}, "R": {"smallestSlipS": None, "lastingShift": {"wouldShowS": 1e-9}}}, True, None),
    ({"L": {"smallestSlipS": 4e-6, "lastingShift": {"wouldShowS": 409e-9}}}, True, "The smallest slip it could show is about 409 ns"),
    ({"L": {"smallestSlipS": None, "lastingShift": {"available": False, "why": "it is too short"}}}, True,
     "It could not be tested for a lasting shift, because it is too short"),
    ({"L": {"smallestSlipS": 6e-6, "lastingShift": {"available": False, "why": "it is too short"}}}, True,
     "It could not be tested for a lasting shift, because it is too short. The smallest slip it could show is about 6 µs"),
    ({}, True, "It could not be tested for a lasting shift, because it holds fewer than two periods"),
))
def test_the_row_gives_the_size_and_the_cause(periods, sine, said):
    got = PC._slip_unseen({"periods": periods}, sine)
    assert got == (said and "it could not show a slip of 100 ns. " + said)
    assert got is None or NM.short_finding(got) == "could not show a slip of 100 ns"
