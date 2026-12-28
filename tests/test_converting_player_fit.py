"""What a flagged period block is, the player stated as converting the files (issue 7): a slip, a change of DC, or neither.

The difference of two periods is fitted with what a slip would leave in it, at every place it could lie, together with an offset
that drifts or steps. Each record is a cosine whose time moves by a known amount at a known place, in white noise from a seeded
generator, with what else is said added in volts; what was planted is known without the code under test."""
import json
import math
import re
from pathlib import Path

import numpy as np
import pytest

from dac import names as NM
from dac import pathcheck as PC
from dac.model import Line
from test_converting_player_periods import CONVERTS, FLAGGED, NOISE, NONE, VOLTS, _burst, _judged, _part

FRAME = 32 / 45.1584e6                                   # a DSD1024 device frame of 32 bits, 709 ns
BENCH = dict(hz=997.0, period_s=1.0, seconds=2.0)        # the bench's record: two periods of a second
LOSES = "a slip of 100 ns or more there can't be ruled out"


def _tones(tones, slip=0.0, at=1.0, only="LR", also=None):
    """What to add to a silent _part to make it hold these (Hz, V peak, rad), their time moved by `slip` from `at` on."""
    def add(t, c):
        tt = t - np.where((t >= at) & (c in only), slip, 0.0)
        return sum(v * np.cos(2 * np.pi * f * tt + p) for f, v, p in tones) + (also(t, c) if also else 0.0)
    return add


def _lines(*tones):
    return tuple(Line(freq=f, cycles=int(f), amp=v, phase=0.0, channel=c) for c in "LR" for f, v, _ in tones)


def _tone(phase, slip=0.0, at=1.0, only="LR", volts=VOLTS, also=None, **kw):
    """_part's record with the tone at a phase of one's own."""
    kw = dict(BENCH, **kw)
    return _part(volts=0.0, add=_tones([(kw["hz"], volts, phase)], slip, at, only, also), **kw)


def _drift(volts=170e-6, tau=0.05, only="R"):
    """The input's offset, lower at the record's start and settling."""
    return lambda t, c: -volts * np.exp(-t / tau) if c in only else 0.0 * t


# -- 1. a change of DC is not a slip ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("db", (-1, -20, -40, -60))
def test_an_offset_that_drifts_is_no_flag_at_any_level_and_a_slip_beside_it_fails(db):
    """At -60 dBFS the noise is that of a lower input range: 5 uV. It could hide a slip of 100 ns there, which the row says."""
    volts, noise = VOLTS * 10 ** ((db + 1) / 20), 5e-6 if db < -50 else NOISE
    for shape in (_drift(), lambda t, c: np.where((t >= 0.3) & (c == "R"), 150e-6, 0.0)):        # (one that drifts, one that steps)
        part = _part(volts=volts, noise=noise, add=shape, **BENCH)
        assert any(w.startswith(FLAGGED) for w in _judged(part, NONE)[1]["flags"]) or shape(1.0, "R") > 0
        pc, info = _judged(part)
        r = info["periods"]["R"]
        assert info["flags"] == [] and r["flagged"] == [] and "slipS" not in r, (db, pc.detail)
        assert info.get("doubts", []) == [] or db == -60 and all("A slip of 100 ns or more near it can't be ruled out" in w for w in info["doubts"])
        if "dcChange" in r:
            assert 100e-6 < abs(r["dcChange"]["volts"]) < 200e-6 and r["dcChange"]["atS"][0] < 1.0
            assert info["notes"][0].startswith("the DC offset changes by ") and info["notes"][0].endswith(" into the record (R)")
        plain = _judged(_part(volts=volts, noise=noise, **BENCH))[0]
        assert pc.word == plain.word, (db, pc.detail)                       # (as the same record without it)
        for add in (None, shape):
            pc, info = _judged(_part(volts=volts, noise=noise, slip=100.5e-9, at=1.4, add=add, **BENCH))
            assert pc.word == "failed", (db, pc.detail)


def test_the_drift_s_size_is_said_in_the_record_s_row():
    pc, info = _judged(_part(add=_drift(), **BENCH))
    v = info["periods"]["R"]["dcChange"]["volts"]
    assert v == pytest.approx(170e-6 * (math.exp(-0.0025 / 0.05) - math.exp(-1.0025 / 0.05)), rel=0.05)      # (later less earlier)
    (row,) = NM.continuity_rows(pc.figures, pc.reasons)
    assert row[2].endswith("confirmed") and f"the DC offset changes by {v * 1e6:.0f} µV between two periods, " in row[3], row
    assert "a DC offset change of " in NM.continuity_shown(pc.figures, pc.reasons)["rows"][0][5]
    json.dumps(pc.to_json(), allow_nan=False)


def test_a_low_tone_s_slip_near_its_crossing_is_not_taken_for_dc():
    """At 20 Hz a slip changes a millisecond near a crossing by all but a constant, which is what an offset does: the fit over
    whole cycles tells them apart."""
    for at in (1.2, 1.2125):                                                 # (a crest and a crossing)
        pc, info = _judged(_tone(0.0, 2e-6, at, hz=20.0, noise=2e-6, seconds=3.0))
        assert pc.word == "failed", (at, pc.detail)
        for ch, size in ((c, PC._period_size(_tone(0.0, 2e-6, at, hz=20.0, noise=2e-6, seconds=3.0), c)) for c in "LR"):
            if size["hits"]:
                assert size["slipS"] == pytest.approx(2e-6, rel=0.05) and size["dc"] is None, (at, ch, size)


# -- 2. the record's ends ---------------------------------------------------------------------------------------------------

def _edge(end, samples=5):
    """Where a slip lies that leaves `samples` samples of the first judged block, or of the last, to tell of it."""
    part = _part(**BENCH)
    b, k = PC._period_blocks(part, "L"), PC.BURST_EDGE_BLOCKS
    n = k * b.blk + samples if end == "start" else b.P * b.L - (b.L - (b.k - k) * b.blk) - samples
    return n / b.fs


@pytest.mark.parametrize("only", ("L", "R", "LR"))
@pytest.mark.parametrize("cycle", (0.0, 0.125, 0.25), ids=("crest", "between", "crossing"))
@pytest.mark.parametrize("end", ("start", "end"))
def test_a_device_frame_lost_at_the_record_s_very_end_fails_whatever_the_tone_does_there(end, cycle, only):
    """Five samples of one judged block tell of it, at a crest by almost nothing; the unjudged blocks beside them hold the rest."""
    at = _edge(end)
    phase = 2 * np.pi * (cycle - 997.0 * at)
    pc, info = _judged(_tone(phase, FRAME, at, only))
    hit = {c for c, p in info["periods"].items() if p["flagged"]}
    assert pc.word == "failed", (pc.detail, info["periods"])
    for c in hit:
        assert c in only and info["periods"][c]["judged"] == "failed" and info["periods"][c]["slipS"] == pytest.approx(FRAME, rel=0.02)


def test_a_flag_that_leaves_room_for_a_slip_fails_and_says_why():
    """The same 8 ms of noise beside a tone 40 dB lower: a slip of 100 ns there would not stand out of it."""
    pc, info = _judged(_part(volts=VOLTS / 100, add=_burst("R", 88e-6), **BENCH))
    r = info["periods"]["R"]
    assert pc.word == "failed" and r["judged"] == "failed" and r["slipS"] < 100e-9 <= r["slipMostS"]
    (flag,) = info["flags"]
    assert flag == (f"{FLAGGED}1.3 s into the record, and {LOSES}, because the tone is too weak compared with the rest of the "
                    "difference between the periods (R)")
    assert NM.short_finding(flag) == "a period unlike its neighbours at 1.3 s (R)"


@pytest.mark.parametrize("at", (0.003, 1.996), ids=("start", "end"))
def test_a_slip_near_either_end_of_the_record_can_t_be_ruled_out_because_of_the_place(at):
    """Less than two cycles of a 200 Hz tone are left there to tell a slip by, at the start as at the end."""
    part = _part(volts=VOLTS / 10, hz=200.0, period_s=1.0, seconds=2.0, add=_burst("R", 100e-6, at=at, long=0.0015))
    pc, info = _judged(part)
    (flag,) = info["flags"]
    assert pc.word == "failed" and f", and {LOSES}, because it is too close to the start or end of the record (R)" in flag, flag
    assert re.fullmatch(r"a period unlike its neighbours at \S+ \S+ \(R\)", NM.short_finding(flag)), NM.short_finding(flag)


def test_a_record_of_one_cycle_periods_says_so_and_not_that_the_place_is_near_an_end():
    """A 100 Hz tone in periods of 10 ms: no place in the record shows two cycles of a slip, the middle no more than the ends."""
    part = _part(48000, volts=VOLTS / 10, hz=100.0, period_s=0.01, seconds=0.6, add=_burst("R", 200e-6, at=0.3, long=0.0015))
    pc, info = _judged(part)
    flags = [w for w in info["flags"] if w.startswith(FLAGGED)]
    assert pc.word == "failed" and flags, (pc.detail, info["flags"])
    for flag in flags:
        assert f", and {LOSES}, because a period of this record is shorter than two cycles of its lowest tone (R)" in flag, flag
        assert "too close to the start or end" not in flag
        assert re.fullmatch(r"a period unlike its neighbours at \S+ \S+ \(R\)", NM.short_finding(flag)), NM.short_finding(flag)


# -- 3. where a lasting shift can't be looked for ----------------------------------------------------------------------------

def _doubt(part):
    pc, info = _judged(part)
    assert pc.word == "cannot tell" and info["flags"] == [], (pc.detail, info["periods"])
    return info


def test_a_record_too_short_for_the_timing_says_that_the_test_could_not_be_made():
    info = _doubt(_part(seconds=0.2, period_s=0.1, slip=22.1e-9, at=0.17))
    assert info["periods"]["L"]["lastingShift"] == {"available": False, "why": "it is too short"}
    assert info["doubts"][0].endswith(" This record could not be tested for a lasting shift, because it is too short.")
    assert "No lasting shift" not in info["doubts"][0]


def test_two_tones_say_that_the_test_could_not_be_made():
    tones = ((1000.0, 1.5, 0.3), (1300.0, 1.5, 1.1))
    for slip, word in ((22.1e-9, "cannot tell"), (110e-9, "failed"), (FRAME, "failed")):
        pc, info = _judged(_part(volts=0.0, seconds=2.0, add=_tones(tones, slip, 1.05), lines=_lines(*tones)))
        assert pc.word == word, (slip, pc.detail, info["periods"])
        assert info["periods"]["L"]["slipS"] == pytest.approx(slip, rel=0.1)
        if word == "cannot tell":
            assert info["doubts"][0].endswith(" This record could not be tested for a lasting shift, because its signal is not one steady tone.")


def test_a_place_without_a_reading_says_so():
    """A disturbed piece whose timing stands alone is left out; where the slip could lie only there, no shift would show."""
    shift = PC._lasting_shift(_part(**BENCH), "L", [(1.9999, 2.0)])
    assert shift["wouldShowS"] is None and shift["why"] == "the tone's timing could not be read everywhere the slip could be"
    size = {"count": 1, "times": 11.0, "at": [1.5], "largestAt": None, "blockS": 0.001, "mostS": 1e-9}
    assert PC._small_words("L", size, shift).endswith(f"This record could not be tested for a lasting shift, because {shift['why']}.")


def test_two_opposite_steps_do_not_hide_each_other():
    """22 ns lost at 0.5 s and given back at 1.5 s: each is the largest elsewhere to the other."""
    def out(t, c):
        moved = np.where((t >= 0.5) & (t < 1.5), 22.1e-9, 0.0)
        return VOLTS * np.cos(2 * np.pi * 1000.0 * (t - moved) + 0.4)
    pc, info = _judged(_part(volts=0.0, add=out))
    s = info["periods"]["L"]["lastingShift"]
    assert pc.word == "failed" and s["shifted"] and {round(s["atS"], 1), round(s["second"]["atS"], 1)} == {0.5, 1.5}, s
    assert abs(s["shiftS"]) == pytest.approx(22.1e-9, abs=0.5e-9) and s["shiftS"] * s["second"]["shiftS"] < 0


# -- 4. the size at the bound ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("sign", (1, -1))
def test_the_size_is_the_slip_s_own_on_both_sides_of_the_bound(sign, monkeypatch):
    monkeypatch.setattr(PC, "_lasting_shift", lambda *a, **k: {"available": False, "why": "it is too short"})
    for slip, judged in ((95e-9, "cannot tell"), (98e-9, "cannot tell"), (100e-9, "failed"), (103e-9, "failed")):
        for hz, period in ((1000.0, 0.1), (997.0, 1.0)):
            r = _judged(_part(slip=sign * slip, at=1.25, hz=hz, period_s=period, seconds=2.0 if period < 1 else 5.0))[1]["periods"]["L"]
            assert r["judged"] == judged and r["slipS"] == pytest.approx(slip, abs=0.5e-9) and slip < r["slipMostS"] < slip + 2e-9, (slip, hz, r)


def test_short_periods_read_together_have_the_slip_s_own_size(monkeypatch):
    """A tone at a quarter of the rate: a period of a few samples, a slip in one difference of the many in a block."""
    monkeypatch.setattr(PC, "_lasting_shift", lambda *a, **k: {"available": False, "why": "it is too short"})
    for slip, judged in ((80e-9, "cannot tell"), (110e-9, "failed")):
        r = _judged(_part(48000, slip=slip, at=0.3, hz=12000.0, period_s=1 / 12000, seconds=0.6, noise=2e-6))[1]["periods"]["L"]
        assert r["judged"] == judged and r["slipS"] == pytest.approx(slip, rel=0.02), (slip, r)


# -- 5. the words --------------------------------------------------------------------------------------------------------------

def test_the_doubt_claims_what_the_fit_knows():
    pc, info = _judged(_part(add=_burst("R", 88e-6), **BENCH))
    r = info["periods"]["R"]
    (said,) = info["doubts"]
    where = lambda at: " or ".join(PC._time(t) for t in at)
    size = PC._period_size(_part(add=_burst("R", 88e-6), **BENCH), "R")
    first, top = where(size["at"]), where(size["largestAt"] or size["at"])
    assert said == (f"Successive periods differ in {len(r['flagged'])} blocks of about 1 ms, by up to {r['worstTimes']:.1f} times the usual power. "
                    f"The first block is {first} into the record (R){'' if top == first else ', and the largest difference is at ' + top}. "
                    f"Any slip there is estimated at {PC._time(r['slipMostS'])} or less. A slip of 100 ns or more would fail the check. No lasting "
                    f"shift of the tone was found. A shift of {PC._time(r['lastingShift']['wouldShowS'])} or more would show in most cases.")
    assert NM.short_finding(said) == "a small difference between periods (R)"


def test_the_shared_words_are_as_they_were():
    assert NM.INFO["continuity"].endswith("Inconclusive: a record could not show a slip as small as one sample.")


# -- 7. what else a stream does ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("only", ("R", "LR"))
@pytest.mark.parametrize("held", (False, True), ids=("silence", "held samples"))
@pytest.mark.parametrize("at", (0.0025, 0.7, 1.05, 1.994))
def test_a_dropout_of_milliseconds_fails_whatever_fills_it(at, held, only):
    def gone(t, c):
        x = VOLTS * np.cos(2 * np.pi * 997.0 * t + 0.4)
        k = (t >= at) & (t < at + 0.003)
        return np.where(k & (c in only), (x[np.argmax(k)] if held else 0.0) - x, 0.0)
    pc, info = _judged(_part(add=gone, **BENCH))
    assert pc.word == "failed", (pc.detail, info["periods"])


@pytest.mark.parametrize("sign", (1, -1))
def test_a_splice_by_one_cycle_and_a_bit_fails(sign):
    """Known only to whole cycles, it reads as the bit alone, and that lasts."""
    pc, info = _judged(_part(slip=sign * (1e-3 + 22.1e-9), at=1.05))
    assert pc.word == "failed" and info["periods"]["L"]["lastingShift"]["shiftS"] == pytest.approx(sign * 22.1e-9, abs=0.5e-9)


# ... and "None", to the letter: tests/period_none_v070.json is what version 0.70.0 gave for these records

RECORDS = {
    "clean": lambda: _part(), "clean, 384 kHz": lambda: _part(384000), "one frame": lambda: _part(slip=1 / 44100, at=1.05),
    "one frame, 384 kHz": lambda: _part(384000, slip=1 / 384000, at=1.05), "22 ns": lambda: _part(slip=22.1e-9, at=1.05),
    "two periods, noise": lambda: _part(add=_burst("R", 88e-6), **BENCH), "two periods, drift": lambda: _part(add=_drift(), **BENCH),
    "short periods": lambda: _part(192000, hz=48000.0, period_s=1 / 48000, capture_fs=192000, seconds=0.3),
    "short periods, slip": lambda: _part(192000, hz=48000.0, period_s=1 / 48000, capture_fs=192000, seconds=0.3, slip=1 / 192000, at=0.2),
    "DSD, one DoP frame": lambda: _part(2822400, slip=16 / 2822400, at=1.05, fmt="dsd"), "few blocks": lambda: _part(seconds=0.004, period_s=0.002),
}


def none_reads(name):
    return json.loads(json.dumps(_judged(RECORDS[name](), NONE)[0].to_json(), default=float))


def _same(a, b, where):
    if isinstance(a, dict):
        assert isinstance(b, dict) and set(a) == set(b), (where, set(a) ^ set(b))
        for k in a:
            _same(a[k], b[k], f"{where}.{k}")
    elif isinstance(a, list):
        assert len(a) == len(b), where
        for i, (x, y) in enumerate(zip(a, b)):
            _same(x, y, f"{where}[{i}]")
    elif isinstance(a, float) and isinstance(b, (int, float)):
        assert b == pytest.approx(a, rel=1e-6, abs=1e-12), where
    else:
        assert a == b, where


@pytest.mark.parametrize("name", RECORDS)
def test_with_none_every_figure_and_word_is_as_in_0_70_0(name):
    was = json.loads((Path(__file__).resolve().parent / "period_none_v070.json").read_text(encoding="utf-8"))
    _same(was[name], none_reads(name), name)


@pytest.mark.parametrize("at", [0.7, 1.0, 1.3])
def test_a_small_shift_in_the_middle_of_two_periods_is_not_passed_over(at):
    """One DSD1024 bit lost there moves most of the blocks compared, so none of them stands out: the timing alone shows it."""
    part = _part(slip=22.1e-9, at=at, hz=997.0, period_s=1.0)
    pc, info = _judged(part)
    assert pc.word == "cannot tell" and list(pc.reasons.values()) == ["small-departure"] and info["flags"] == []
    for ch, said in zip("LR", info["doubts"]):
        r = info["periods"][ch]
        assert r["flagged"] == [] and r["judged"] == "cannot tell" and r["lastingShift"]["shiftS"] == pytest.approx(22.1e-9, abs=1e-9)
        assert said == (f"Successive periods differ. From {PC._time(r['lastingShift']['atS'])} into the record ({ch}), the tone stays shifted by "
                        f"{PC._time(r['lastingShift']['shiftS'])}. A shift of less than 100 ns fails the check only if single blocks also stand "
                        "out, because a clock can shift that much without losing a sample.")
        assert NM.short_finding(said) == f"a small difference between periods ({ch})" and NM.said_words(said) == said
    assert _judged(part, NONE)[0].word == "confirmed"
