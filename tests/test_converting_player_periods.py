"""Stream continuity's period comparison where the player is stated as converting the files (Player conversion "Resampled or
converted", issue 7).

At a bench, a faultless run failed its DAC check: in one record of 30, in one channel, a few blocks of about 1 ms differed from
the same places a period earlier with 10.6 times the usual power. As a slip that is 9.4 ns; one frame of the file is 22.7 us, and
the least that such a player loses or repeats, a DSD1024 device frame, 0.7 us. Now a flagged period block fails where a slip of 100 ns
or more could have made it, and so does any other in a record whose tone is shifted for good; the rest reads "cannot tell", with
its size. With Player conversion "None" every flag fails, as before. What a change of DC does: test_converting_player_fit.py.

The records are made here from a cosine whose time moves by a known amount at a known place, in white noise from a seeded
generator: what was planted is known without the code under test. Nothing plays a sound."""
import dataclasses
import json
import math

import numpy as np
import pytest

from app import present as PR
from dac import names as NM
from dac import pathcheck as PC
from dac import signals
from dac.clock import fit as CF
from dac.clock import resample as R
from dac.meas import run as meas_run
from dac.model import Capture, GridRecord, MeasInput, Part, spec

NONE, CONVERTS = "None", "Resampled or converted"
PCM_RATES = (44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000, 705600, 768000)
DSD64 = 2822400
VOLTS = 3.1                      # a -1 dBFS tone of the bench's DAC, peak
NOISE = 20e-6                    # V RMS, in every sample
FLAGGED = "a period departs from the periods beside it "


def _part(rate=44100, *, slip=0.0, at=1.0, seconds=2.0, hz=1000.0, period_s=0.1, only="LR", volts=VOLTS, noise=NOISE, add=None,
          capture_fs=96000, fmt="pcm", seed=1, lines=None):
    """A record on the DAC's grid, `seconds` long, of a tone whose time moves by `slip` seconds from `at` on in the channels
    `only`; add(t, channel) is added to it, in volts."""
    kw = {"bits": 1, "fmt": "dsd"} if fmt == "dsd" else {}
    base = signals.make(spec("sine", 44100, freq=997.0, level=-1.0))
    sent = dataclasses.replace(base, lines=tuple(dataclasses.replace(ln, freq=hz) for ln in base.lines) if lines is None else lines)
    fs = R.grid_rate(rate, capture_fs, kind="pcm")
    n = int(round(seconds * fs))
    t = np.arange(n) / fs
    both = []
    for i, ch in enumerate("LR"):
        x = volts * np.cos(2.0 * np.pi * hz * (t - np.where((t >= at) & (ch in only), slip, 0.0)) + 0.4)
        x += np.random.default_rng([seed, i]).normal(0.0, noise, n)
        both.append(x + (add(t, ch) if add else 0.0))
    s = spec("sine", rate, freq=997.0, level=-1.0, **kw)
    period = int(round(period_s * fs))
    fit = CF.unity(fs, rate)
    return Part("tone", s, sent, Capture(fs, *both, 0, False, s, base.digest, meta={}),
                GridRecord(fs=fs, left=both[0], right=both[1], period=period, periods=n // period, fit=fit, start_t=0.0))


def _judged(part, conversion=CONVERTS):
    dac = {"source": "Test files", "player": "I play them", "bits": 24, "rate": 44100, "conversion": conversion}
    pc = meas_run("path.continuity", MeasInput(parts={part.name: part}, settings={"dac": dac})).checks[0]
    return pc, pc.figures["parts"][part.name]


def _burst(ch, volts, at=1.3, long=0.008):
    """Noise in the channels `ch` for `long` seconds."""
    def add(t, c):
        x = np.where((t >= at) & (t < at + long), 1.0, 0.0) if c in ch else 0.0
        return x * np.random.default_rng([5, "LR".index(c)]).normal(0.0, volts, len(t))
    return add


@pytest.fixture
def size_alone(monkeypatch):
    """The judgement by the block's size with no lasting shift to go by."""
    monkeypatch.setattr(PC, "_lasting_shift", lambda *a, **k: {"available": False, "why": "it is too short"})


# -- the bench's case ----------------------------------------------------------------------------------------------------

def _bench(**kw):
    """The bench's record: the 997 Hz tone at 44.1 kHz, whose period is a second, two periods long; noise on R for 8 ms."""
    return _part(hz=997.0, period_s=1.0, seconds=2.0, **dict({"add": _burst("R", 88e-6)}, **kw))


def test_a_few_blocks_of_noise_in_one_channel_read_cannot_tell_with_their_size_only_with_the_conversion_stated():
    part = _bench()
    was, info = _judged(part, NONE)
    assert was.word == "failed" and was.detail == f"Continuity: tone: {FLAGGED}1.3 s into the record (R)."
    assert not {"slipS", "judged", "lastingShift", "frameS"} & set(info["periods"]["R"]) and "smallDeparture" not in info
    now, info = _judged(part)
    r, l = info["periods"]["R"], info["periods"]["L"]
    assert 10.0 < r["worstTimes"] < 12.0 and not l["flagged"]
    assert now.word == "cannot tell" and info["flags"] == [] and now.figures["smallDepartures"] == ["tone"]
    assert now.reason == "small-departure" and now.detail == "Nothing flagged in 1 record; 1 has a small difference between periods."
    # by hand: 8 ms of 88 uV of noise holds a 997 Hz tone's slope to about 88 uV sqrt(2 / 1058 samples) = 3.8 uV, 0.2 ns of a slip
    # beside 3.1 V; four times that and what is found, some 1 to 2 ns
    assert r["slipS"] < 0.8e-9 and 0.5e-9 < r["slipMostS"] < 3e-9 and r["judged"] == "cannot tell" and r["frameS"] == 1 / 44100
    assert "slipS" not in l and l["lastingShift"]["shifted"] is False
    (said,) = info["doubts"]
    assert said.startswith("Successive periods differ in ") and f" blocks of about 1 ms, by up to {r['worstTimes']:.1f} times the usual power. " in said
    json.dumps(now.to_json(), allow_nan=False)


def test_an_offset_that_drifts_is_no_doubt():
    """What the bench's record held on a closer look: no noise, but the input's offset 0.12 mV lower in the record's first
    moments than a second later, which one period less the next shows and nothing else does."""
    pc, info = _judged(_bench(add=lambda t, c: -170e-6 * np.exp(-t / 0.05) if c == "R" else 0.0))
    assert pc.word == "confirmed" and "doubts" not in info and "judged" not in info["periods"]["R"]
    assert info["periods"]["R"]["lastingShift"]["shifted"] is False
    assert " ms or 1 s into the record (R)" in info["notes"][0], info["notes"]


def test_the_place_is_said_once_where_the_periods_show_which_one_it_is():
    """A period between two others differs from both; one of two, or a record's last, may be either's."""
    _, info = _judged(_part(add=_burst("R", 100e-6, at=1.032, long=0.004)))
    assert " The first block is 1.03 s into the record (R)" in info["doubts"][0], info["doubts"]


# -- a slip still fails ----------------------------------------------------------------------------------------------------

SLIPS = {"a DSD1024 device frame": 32 / 45.1584e6, "0.33 us": 0.33e-6, "0.1 us": 0.1e-6}


@pytest.mark.parametrize("rate", PCM_RATES)
def test_a_slip_from_a_tenth_of_a_microsecond_on_fails_at_every_rate(rate):
    frame = 1.0 / rate
    for k, slip in enumerate(list(SLIPS.values()) + [frame, 2 * frame, 100 * frame]):
        slip = slip if k % 2 else -slip                              # (a repeat delays what follows, a loss brings it on)
        part = _part(rate, slip=slip, at=1.0 + 0.1 * PC.SLIP_AT[k % 3])
        pc, info = _judged(part)
        assert pc.word == "failed" and any(w.startswith(FLAGGED) for w in info["flags"]), (rate, slip, pc.detail)
        assert _judged(part, NONE)[0].word == "failed"


@pytest.mark.parametrize("at", PC.SLIP_AT)
@pytest.mark.parametrize("only", ("L", "R", "LR"))
def test_a_slip_of_one_frame_fails_wherever_it_lies_and_on_whichever_channel(only, at, size_alone):
    pc, info = _judged(_part(slip=1 / 44100, at=0.7 + 0.1 * at, only=only))
    assert pc.word == "failed" and any(w.startswith(FLAGGED) and w.endswith(f"({', '.join(only)})") for w in info["flags"]), pc.detail
    assert {ch for ch, p in info["periods"].items() if p.get("judged") == "failed"} == set(only)
    for ch in only:                                                 # (never read smaller than it is)
        assert 0.98 / 44100 < info["periods"][ch]["slipS"] < 1.2 / 44100, info["periods"][ch]["slipS"]


@pytest.mark.parametrize("samples", (1, 2, 16, 32, 160))
def test_a_slip_in_a_dsd_record_fails_from_one_sample_on(samples):
    """One DSD64 sample is 0.35 us, a DoP frame 16 of them."""
    pc, info = _judged(_part(DSD64, slip=samples / DSD64, at=1.05, fmt="dsd"))
    assert pc.word == "failed" and info["frameDsdSamples"] == 16 and any(w.startswith(FLAGGED) for w in info["flags"]), pc.detail


@pytest.mark.parametrize("slip", (50e-9, -22.1e-9), ids=("50 ns", "one DSD1024 bit"))
def test_a_slip_too_small_for_its_block_fails_by_the_shift_it_leaves(slip):
    part = _part(slip=slip, at=1.05)
    pc, info = _judged(part)
    shifted = info["periods"]["L"]["lastingShift"]
    assert pc.word == "failed" and info["periods"]["L"]["slipS"] < 100e-9
    assert shifted["shifted"] and abs(shifted["shiftS"] - slip) < 0.3e-9 and abs(shifted["atS"] - 1.05) < 0.005, shifted
    said = f"from {PC._time(shifted['atS'])} into the record, the tone is shifted by "
    assert any(w.startswith(said) and w.endswith("(L, R)") for w in info["flags"]), info["flags"]
    assert "smallDepartures" not in pc.figures and pc.reason == "flagged" and "doubts" not in info


@pytest.mark.parametrize("slip", (50e-9, -22.1e-9), ids=("50 ns", "one DSD1024 bit"))
def test_by_its_block_alone_the_same_slip_is_a_doubt(slip, size_alone):
    pc, info = _judged(_part(slip=slip, at=1.05))
    assert pc.word == "cannot tell" and info["doubts"][0].endswith(
        " This record could not be tested for a lasting shift, because it is too short.")
    assert abs(slip) * 0.98 < info["periods"]["L"]["slipS"] < 100e-9


def test_the_bound_is_a_tenth_of_a_microsecond(size_alone):
    assert PC.PERIOD_SLIP_FAILS_S == 1e-7
    for slip, judged in ((90e-9, "cannot tell"), (101e-9, "failed")):
        # (the predictor follows the samples themselves and finds both: it is judged as ever)
        assert _judged(_part(slip=slip, at=1.05, noise=2e-6))[1]["periods"]["L"]["judged"] == judged, slip


def test_a_shift_on_the_other_channel_fails_a_record_flagged_on_one():
    """The channels are one stream: a shift found on either is the stream's."""
    part = _part(slip=22.1e-9, at=1.05, only="L", add=_burst("R", 100e-6, at=0.51, long=0.004))
    pc, info = _judged(part)
    assert info["periods"]["R"]["flagged"] and pc.word == "failed"
    assert any(" into the record, the tone is shifted by " in w and w.endswith("(L)") for w in info["flags"]), info["flags"]


# -- what passes, and what is as large as the tone --------------------------------------------------------------------------

def test_noise_in_both_channels_is_two_doubts():
    pc, info = _judged(_part(add=_burst("LR", 100e-6, at=1.032, long=0.004)))
    assert pc.word == "cannot tell" and [("(L)" in d, "(R)" in d) for d in info["doubts"]] == [(True, False), (False, True)]
    assert pc.detail == "Nothing flagged in 1 record; 1 has a small difference between periods."


@pytest.mark.parametrize("only", ("L", "LR"))
def test_a_mute_a_dropout_and_a_repeat_of_5_ms_fail(only):
    def mute(t, c):
        return -np.where((t >= 1.03) & (t < 1.035) & (c in only), VOLTS * np.cos(2 * np.pi * 1000.3 * t + 0.4), 0.0)
    kw = {"hz": 1000.3, "period_s": 1.0, "seconds": 3.0}            # (5 ms is no whole number of its cycles)
    assert _judged(_part(add=mute, **kw))[0].word == "failed"
    for slip in (0.005, -0.005):
        for rate in (44100, 384000):
            assert _judged(_part(rate, slip=slip, at=1.05, hz=1010.0, only=only))[0].word == "failed", (rate, slip)


def test_the_same_disturbance_beside_a_tone_20_db_lower_is_larger_as_a_slip():
    """A size in time is held against the tone: what 8 ms of 88 uV of noise leaves room for is ten times as much 20 dB lower."""
    most = _judged(_bench())[1]["periods"]["R"]["slipMostS"]
    for db, word in ((-20, "cannot tell"), (-30, "cannot tell"), (-40, "failed")):
        pc, info = _judged(_bench(volts=VOLTS * 10 ** (db / 20)))
        assert pc.word == word, (db, pc.detail)
        assert info["periods"]["R"]["slipMostS"] * 10 ** (db / 20) == pytest.approx(most, rel=0.1)


# -- where the shift can't be told, and where the size is not known ----------------------------------------------------------

def test_a_record_that_can_t_show_a_shift_says_why():
    burst = _burst("R", 100e-6, at=0.13, long=0.004)
    _, info = _judged(_part(seconds=0.2, period_s=0.1, add=burst))
    assert info["periods"]["R"]["lastingShift"] == {"available": False, "why": "it is too short"}
    assert info["doubts"][0].endswith(" This record could not be tested for a lasting shift, because it is too short.")
    # a tone whose timing wanders by nanoseconds: what would show is said, larger
    late = np.cumsum(np.random.default_rng(3).normal(0.0, 1.5e-9, 200))

    def wander(t, c):
        moved = np.interp(t, (np.arange(200) + 0.5) * 0.01, late)
        return VOLTS * (np.cos(2 * np.pi * 1000.0 * (t - moved) + 0.4) - np.cos(2 * np.pi * 1000.0 * t + 0.4))
    noise = _burst("R", 100e-6, at=1.032, long=0.004)
    _, info = _judged(_part(add=lambda t, c: wander(t, c) + noise(t, c)))
    assert info["periods"]["R"]["lastingShift"]["wouldShowS"] > 20e-9 and info["flags"] == []


def test_a_flag_whose_size_is_not_known_fails():
    """An impulse has no line to work a slip out from: any flag of it fails, as with a player that converts nothing."""
    part = _part(add=_burst("R", 100e-6, at=1.032, long=0.004), lines=())
    pc, info = _judged(part)
    assert info["periods"]["R"]["slipS"] is None and info["periods"]["R"]["judged"] == "failed" and pc.word == "failed"


# -- the words ----------------------------------------------------------------------------------------------------------------

def test_the_window_knows_the_new_sentences():
    said = ("Successive periods differ in 3 blocks of about 1 ms, by up to 10.6 times the usual power. The first block is 300 ms or 1.3 s "
            "into the record (R), and the largest difference is at 302 ms or 1.3 s. Any slip there is estimated at 1.49 ns or less. A slip "
            "of 100 ns or more would fail the check. No lasting shift of the tone was found. A shift of 1.2 ns or more would show in most "
            "cases.")
    assert NM.short_finding(said) == "a small difference between periods (R)" and NM.said_words(said) == said
    fails = f"{FLAGGED}1 s into the record (R); from 1.21 s into the record, the tone is shifted by 22 ns (L, R)"
    assert NM.short_finding(fails) == "a period unlike its neighbours at 1 s (R); a lasting shift of 22 ns at 1.21 s (L, R)"
    pc = PC.PathCheck("continuity", "cannot tell", "", {"parts": {"t": {"flags": [], "smallDeparture": True, "doubts": [said]},
                                                                  "u": {"flags": []}}, "checked": ["u"], "smallDepartures": ["t"]})
    pc = PC._short_continuity(pc)
    assert pc.detail == "No dropout, repeat or splice in 1 of 2 records; 1 has a small difference between periods."
    assert pc.reasons == {"t": "small-departure"}
    row = NM.continuity_rows(pc.figures, pc.reasons)[0]
    assert row[0] == "t" and row[2].endswith("inconclusive") and row[3] == said
    for kept in ("1 has a small difference between periods", "4 have a small difference between periods"):
        got = PR._several_said("continuity", f"No dropout, repeat or splice in 5 of 10 records; {kept}.", {})
        assert got["cell"] == kept and got["whyWords"] == f"No break in 5 of 10 records; {kept}."


@pytest.mark.parametrize("shift, last", (
    ({"available": True, "wouldShowS": 1.2e-9}, "No lasting shift of the tone was found. A shift of 1.2 ns or more would show in most cases."),
    ({"available": False, "why": "it is too short"}, "This record could not be tested for a lasting shift, because it is too short."),
), ids=("tested", "not tested"))
@pytest.mark.parametrize("ch", ("L", "R"))
@pytest.mark.parametrize("times, by", ((10.62, "10.6 times the usual power"), (math.inf, None)), ids=("with the power", "without"))
@pytest.mark.parametrize("count, at, top, where", (
    (1, [1.3], None, "The block is 1.3 s into the record ({ch})."),
    (1, [0.3, 1.3], None, "The block is 300 ms or 1.3 s into the record ({ch})."),
    (3, [1.3], None, "The first block is 1.3 s into the record ({ch})."),
    (3, [0.3, 1.3], [0.302, 1.302], "The first block is 300 ms or 1.3 s into the record ({ch}), and the largest difference is at 302 ms or 1.3 s."),
    (2, [0.3], [0.31], "The first block is 300 ms into the record ({ch}), and the largest difference is at 310 ms."),
))
def test_a_small_difference_is_said_right_and_known_in_every_case(count, at, top, where, times, by, ch, shift, last):
    said = PC._small_words(ch, {"count": count, "times": times, "at": at, "largestAt": top, "blockS": 0.001, "mostS": 1.49e-9}, shift)
    blocks = "1 block" if count == 1 else f"{count} blocks"
    much = f", by {'up to ' if count > 1 else ''}{by}" if by else ""
    assert said == (f"Successive periods differ in {blocks} of about 1 ms{much}. {where.format(ch=ch)} Any slip there is estimated at 1.49 ns or "
                    f"less. A slip of 100 ns or more would fail the check. {last}")
    assert NM.short_finding(said) == f"a small difference between periods ({ch})" and NM.said_words(said) == said


@pytest.mark.parametrize("ch", ("L", "R"))
@pytest.mark.parametrize("at, where", (([0.00249, 1.00249], "between two periods, at either 2.49 ms or 1 s"), ([1.3], "between two periods, at 1.3 s"),
                                       ([1.3, 1.3001], "between two periods, at 1.3 s"), (1.3, "1.3 s")), ids=("two places", "one", "alike", "a step"))
def test_a_change_of_dc_is_said_right_and_known_in_every_case(at, where, ch):
    for volts, size in ((127e-6, "127 µV"), (-2e-3, "2 mV")):
        said = PC._dc_words(ch, {"volts": volts, "atS": at})
        assert said == f"the DC offset changes by {size} {where} into the record ({ch})", said
        assert NM.short_finding(f"nothing flagged; {said}") == f"nothing found; a DC offset change of {size} ({ch})"
