"""The path checks say what they saw and no more, channel by channel [design 6.2, 7.3, 8.3, 8.5; design 0, rule 2].

Rate: a line that stands over the rate-check tone's image still fails the check, but is called a resampled path only at a
place where a converter at another of the program's rates puts the image, and a line on a multiple of the USB frame rate
with no image to hold it against is said to be possibly that; each channel is read beside a reference that drives it.
Continuity: the ends a block check left unread, the records left out of a failed run's word and what two pilots can't
show are said. Level: an answer over both channels is not "ok" while one was not compared. Toggle: the count found is
shown, a count of one channel is that channel's, a dash keeps its notes, and a USB frame-rate line is not credited as a
bit. Dither: each channel against its own full scale. Volts beside dB SA-CD: each channel's own.

Parts are built with tests/test_dac_pathcheck.py's helpers; the levels and tolerances are this file's own."""
from __future__ import annotations

import dataclasses
import importlib

import numpy as np
import pytest

from app import dacviews as V
from app import present_check as CP
from dac import names as NM
from dac import native as N
from dac import pathcheck as PC
from dac.model import MeasInput
from dac.sim.faults import fault
from dac.sink.base import StreamStatus
from test_dac_pathcheck import (FS_HI, FULL_V, TONE, _make, _part, _pilot_part, _pilot_root, _toggles,  # noqa: F401
                                _tone)
from conftest import run_native_dir  # noqa: E402

_RATE = importlib.import_module("test_fix_dac-pathcheck_rate")
_USB = importlib.import_module("test_fix_dac-pathcheck_toggleusb")
_plus_line = _RATE._plus_line


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


# ---------------------------------------------------------------------------------------------------------------- rate

def test_a_line_over_the_image_at_no_known_rates_place_fails_without_being_called_resampling():
    rc, ref = _RATE._slow_pair()
    v = 10.0 * PC._Rec(rc, "L").amp(PC._ratecheck(rc, ref).figures["imageHz"])
    pc = PC.rate(_plus_line(rc, 26496.0, v), ref)
    assert pc.word == "failed", pc.detail                                  # no looser: still a failure
    assert PC._hz(pc.figures["elsewhereHz"]) in pc.detail and "another signal" in pc.detail, pc.detail
    assert "tone's image sits at" not in pc.detail and ": the path resampled the signal (" not in pc.detail, pc.detail
    assert pc.figures["unexplained"] is True, pc.figures
    assert NM.path_reason("rate", pc.word, pc.figures) == "line-unexplained"


def test_a_path_that_resampled_is_still_called_so():
    flt = [fault("resample", from_rate=44100, to_rate=48000)]
    pc = PC.rate(_part("ratecheck", _make("ratecheck", rate=44100), faults=flt, fs=FS_HI, seconds=0.5),
                 _part("t20", _tone(-20.0, rate=44100), faults=flt, fs=FS_HI, seconds=0.5))
    assert pc.word == "failed" and "the path resampled the signal" in pc.detail, pc.detail
    assert NM.path_reason("rate", pc.word, pc.figures) == "resampled"


def test_a_line_on_a_usb_multiple_with_no_image_to_hold_it_against_fails_and_says_it_may_be_usb():
    rc = _part("ratecheck", _make("ratecheck", rate=44100), fs=FS_HI, seconds=0.5)
    ref = _part("t20", _tone(-20.0, rate=44100), fs=FS_HI, seconds=0.5)
    # a filter that keeps the tone and removes its image: the image's line taken off the record
    g, img = rc.grid, PC._ratecheck(rc, ref).figures["imageHz"]
    off = {s: PC._without_lines(np.asarray(getattr(g, s), dtype=float), float(g.fs), [img]) for s in ("left", "right")}
    rc = dataclasses.replace(rc, grid=dataclasses.replace(g, **off), split=None)
    clean = PC.rate(rc, ref)
    assert clean.figures["toneSeen"] and not clean.figures["imageSeen"], clean.figures
    v = 10.0 ** (40.0 / 20.0) * float(np.sqrt(PC._Rec(rc, "L").noise(26000.0)))
    pc = PC.rate(_plus_line(rc, 26000.0, v), ref)
    assert pc.word == "failed", pc.detail
    assert "USB frame rate" in pc.detail and "may be a USB frame-rate line" in pc.detail, pc.detail


def test_each_channel_is_read_beside_a_reference_that_drives_it():
    gone = [fault("balance", left_db=0.0, right_db=-200.0)]
    kw = {"faults": gone, "fs": FS_HI, "seconds": 0.5}
    parts = {"ratecheck": _part("ratecheck", _make("ratecheck"), **kw),
             "left": _part("left", _tone(-20.0, channels="L"), **kw),
             "right": _part("right", _tone(-20.0, channels="R"), **kw)}
    pc = PC.rate(MeasInput(parts=parts, settings={})).checks[0]
    ch = pc.figures["channels"]
    assert ch["L"]["word"] == "confirmed" and "toneDbRe997" in ch["L"], ch["L"]
    assert ch["R"]["referenceSeen"] is False and ch["R"]["word"] == "failed", ch["R"]


def test_a_confirmed_rate_summary_says_what_is_confirmed():
    kw = {"fs": FS_HI, "seconds": 0.5}
    parts = {"ratecheck": _part("ratecheck", _make("ratecheck", rate=44100), **kw),
             "t20": _part("t20", _tone(-20.0, rate=44100), **kw)}
    res = PC.rate(MeasInput(parts=parts, settings={}))
    assert res.checks[0].word == "confirmed", res.checks[0].detail
    assert res.summary.startswith("rate: the signal's sample rate through the path is confirmed; the converter's own "
                                  "clock is not checked. "), res.summary
    assert res.checks[0].detail in res.summary, res.summary
    odd = _plus_line(parts["ratecheck"], 26496.0, 3e-4)
    res = PC.rate(MeasInput(parts=dict(parts, ratecheck=odd), settings={}))
    pc = res.checks[0]
    assert pc.word != "confirmed" and res.summary == f"rate: {pc.word}. {pc.detail}", res.summary


# ---------------------------------------------------------------------------------------------------------- continuity

def test_the_ends_the_block_check_left_unread_are_said_whatever_shows_the_slip():
    p = _part("t20", _tone(-20.0), seconds=0.9)
    rep = {"word": "confirmed", "smallestSlipS": 1e-5, "text": "Confirmed: written by the test.",
           "unreadS": [0.0004, 0.0007]}
    pc = PC.continuity([dataclasses.replace(p, blocks=rep)], StreamStatus())
    assert pc.word == "confirmed" and pc.figures["slipByBlocks"] == [], pc.figures     # the predictor's slip is quoted
    assert "did not read t20's first 400 µs and last 700 µs" in pc.detail, pc.detail
    assert pc.figures["parts"]["t20"]["unreadS"] == [0.0004, 0.0007]
    row = NM.continuity_rows(pc.figures, pc.reasons)[0]
    assert "the block check did not read the first 400 µs and last 700 µs" in row[3], row
    whole = PC.continuity([dataclasses.replace(p, blocks=dict(rep, unreadS=[0.0, 0.0]))], StreamStatus())
    assert "did not read" not in whole.detail and "unreadS" not in whole.figures["parts"]["t20"], whole.detail


def test_a_failed_run_still_names_the_records_left_out_of_it():
    t20 = dataclasses.replace(_part("t20", _tone(-20.0), seconds=0.5), blocks={"word": "failed", "text": "Failed: x."})
    rc = _part("ratecheck", _make("ratecheck"), fs=FS_HI, seconds=0.5)
    pc = PC.continuity([rc, t20], StreamStatus())
    assert pc.word == "failed" and pc.figures["setAside"] == ["ratecheck"], pc.figures
    assert "Not judged for continuity: ratecheck." in pc.detail, pc.detail


def test_continuity_says_what_the_pilots_round_a_record_cannot_show(_pilot_root):  # noqa: F811
    p = _pilot_part(_pilot_root, "zero")
    pc = PC.continuity([p], StreamStatus())
    assert pc.word == "confirmed" and "timed with the pilot tones around them: zero" in pc.detail, pc.detail
    assert "A clock that moved between them and came back is not detected" in pc.detail, pc.detail
    meta = {k: v for k, v in p.capture.meta.items() if k not in ("pilots", "pilotFit")}
    meta["closingPilot"] = {"movedPpm": 0.0}
    files = dataclasses.replace(p, capture=dataclasses.replace(p.capture, meta=meta))
    pc = PC.continuity([files], StreamStatus())
    assert pc.word == "cannot tell", pc.detail
    assert "moved between them and came back" in str(pc.figures["parts"]["zero"]["pilots"]["text"]), pc.figures


# --------------------------------------------------------------------------------------------------------------- level

def test_the_answer_over_both_channels_is_not_ok_while_one_was_not_compared():
    both = {"L": 2.0, "R": 2.0}
    pc = PC._level(both, None, both, now_l2_v={"L": 2.0})
    assert pc.word == "cannot tell" and pc.figures["channels"]["R"]["earlierL2Missing"], pc.figures
    assert pc.figures["earlierOk"] is None, pc.figures
    assert PC._level(both, None, both, now_l2_v={"L": 1.0}).figures["earlierOk"] is False      # one that moved is known
    assert PC._level(both, None, both, now_l2_v=both).figures["earlierOk"] is True
    seen = PC._level({"L": 2.0}, 2.0, None, missing={"R": False})
    assert seen.word == "cannot tell" and seen.figures["makerOk"] is None, seen.figures
    assert PC._level(both, 2.0, None).figures["makerOk"] is True


# -------------------------------------------------------------------------------------------------------------- toggle

def _toggle(parts, bits=24):
    return PC.toggle(MeasInput(parts={f"toggle:{k}": p for k, p in parts.items()}, settings={"dac": {"bits": bits}}))


def test_a_count_that_is_a_lower_bound_on_one_channel_is_said_to_be_one(monkeypatch):
    """A 24-bit word over the analyzer's noise, -116 dBV (-122 dBFS on 2 V): a word dithered to 21 bits has -94.1 dBFS
    less 5 times 6.02 dB, -124.2 dBFS, in the band, one dithered to 20 has -118.2: by the 3 dB margin the noise rules
    out 20 bits, not 21. So the left's 24 toggles prove 21 bits, "at least 21"; the right really keeps 21."""
    left = _toggles()
    right = _toggles(faults=[fault("keep-bits", keep=21, rule="floor")])
    by_name = {p.name: right[k] for k, p in left.items()}
    real = PC._Rec
    monkeypatch.setattr(PC, "_Rec", lambda part, ch: real(by_name[part.name] if ch == "R" else part, ch))
    res = _toggle(left)
    f = res.checks[0].figures
    assert [f["channels"][c]["bitsByCriterion"] for c in "LR"] == [24, 21], f
    assert [f["channels"][c]["bitsInUse"] for c in "LR"] == [21, 21] and not f["bitsInUseFound"], f
    rd = res.readings[0]
    assert rd.value == 21 and rd.bound == ">", rd
    assert "by channel, L: at least 21 bits, R: 21 bits" in rd.notes, rd.notes
    assert res.checks[0].detail.startswith("At least 21 of 24 bits are in use."), res.checks[0].detail
    assert _said(f, "failed") == "L at least 21, R 21 of 24 bits shown in use"


def _said(figures, word):
    """What the check's page says it found, from the figures a run saves."""
    res = {"dac": {"results": [{"checks": [{"name": "word length (toggle)", "word": word, "figures": figures}]}]}}
    return CP.found({"family": "wordlength", "label": word}, [], res)


def test_a_toggle_played_on_one_channel_counts_that_channel_only():
    parts = {k: _part(f"toggle:{k}", _make("toggle", params={"n_bits": k}, channels="L"), seconds=0.3, fit="unity",
                      noise_dbv=-150.0) for k in range(12, 25)}
    res = _toggle(parts)
    rd = res.readings[0]
    assert rd.value == 24 and rd.channel == "L", rd
    assert "on channel L only" in res.checks[0].detail and "Channel R was not tested" in res.checks[0].detail, res.checks[0].detail
    assert res.checks[0].figures["channelsPlayed"] == ["L"], res.checks[0].figures
    assert _said(res.checks[0].figures, "confirmed") == "24 of 24 bits shown in use, left channel only"


def test_a_dashed_count_keeps_its_note_of_the_usb_line():
    rd = _USB._run().readings[0]
    assert rd.is_dash, rd
    assert any("USB frame-rate line" in x for x in rd.notes) and any("narrow band" in x for x in rd.notes), rd


def _bin(part):
    x = np.asarray(part.grid.left, dtype=float)
    z = np.fft.rfft(x)[len(x) // 4]
    return 2.0 * abs(z) / len(x), float(np.angle(z))


def _with_line(part, amp, phase):
    g = part.grid
    k = np.arange(len(g.left))
    out = {s: np.asarray(getattr(g, s), dtype=float) + amp * np.cos(2.0 * np.pi * k / 4.0 + phase)
           for s in ("left", "right")}
    return dataclasses.replace(part, grid=dataclasses.replace(g, **out))


def _line_run(keep=None, under_23_db=None):
    """Toggles 12 to 24 through a path that keeps `keep` bits (None: all), with a line at the toggle's tone in bit 24's
    record and in the toneless one, under_23_db under bit 23's toggle."""
    faults = [fault("keep-bits", keep=keep, rule="floor")] if keep else []
    parts = {f"toggle:{k}": _part(f"toggle:{k}", _make("toggle", params={"n_bits": k}), seconds=1.4, fit="unity",
                                  faults=faults) for k in range(12, 25)}
    zero = _part("zero", _make("zero", dither="off", zero="codes"), seconds=1.4, fit="unity")
    if under_23_db is not None:
        amp = _bin(parts["toggle:23"])[0] * 10 ** (-under_23_db / 20.0)
        parts["toggle:24"] = _with_line(parts["toggle:24"], amp, _bin(parts["toggle:24"])[1])
        zero = _with_line(zero, amp, 0.0)
    return PC.toggle(MeasInput(parts=dict(parts, zero=zero), settings={"dac": {"bits": 24}})).checks[0]


def test_a_usb_line_standing_in_for_a_missing_bit_is_not_credited():
    pc = _line_run(keep=23, under_23_db=6.0)
    for ch, info in pc.figures["channels"].items():
        assert info["bitsByCriterion"] == 23 and info["word"] == "cannot tell", (ch, info)
        assert "toggle of bit 24" in info["why"] and "USB frame-rate line" in info["why"], info["why"]
    assert pc.figures["bitsByCriterion"] == 23 and not pc.figures["bitsByCriterionFound"], pc.figures


def test_a_toggle_that_fails_past_the_doubted_one_still_fails_the_check():
    parts = {k: _part(f"toggle:{k}", _make("toggle", params={"n_bits": k}), seconds=1.4, fit="unity",
                      faults=[fault("keep-bits", keep=22, rule="floor")]) for k in range(12, 25)}
    amp = _bin(parts[22])[0] * 10 ** (-6.0 / 20.0)
    parts[23] = _with_line(parts[23], amp, 0.0)
    parts[24] = _with_line(parts[24], 10.0 * amp, 0.0)            # a rise the line can't explain
    zero = _with_line(_part("zero", _make("zero", dither="off", zero="codes"), seconds=1.4, fit="unity"), amp, 0.0)
    pc = PC.wordlength_toggle(parts, 24, [zero])
    assert pc.word == "failed" and "toggle of bit 24" in pc.detail, pc.detail
    assert pc.figures["bitsByCriterion"] == 22 and not pc.figures["bitsByCriterionFound"], pc.figures
    assert not pc.figures["bitsInUseFound"], pc.figures


def test_without_the_line_or_with_a_weak_one_the_count_stands():
    assert _line_run(keep=23).figures["bitsByCriterion"] == 23
    assert _line_run(under_23_db=36.0).figures["bitsByCriterion"] == 24


# -------------------------------------------------------------------------------------------------------------- dither

def test_the_dither_check_holds_each_channel_against_its_own_full_scale():
    sub = _part("sublsb", _make("sublsb", freq=TONE), fit="unity")
    half = 10.0 ** (-6.0 / 20.0)
    sub = dataclasses.replace(sub, grid=dataclasses.replace(sub.grid, right=sub.grid.right * half), split=None)
    gain = 20.0 * np.log10(FULL_V)
    pc = PC.dither(MeasInput(parts={"sublsb": sub}, settings={"dac": {"bits": 24}},
                             record={"gainDbVfsByChannel": {"L": gain, "R": gain - 6.0}, "gainBasisRange": 0})).checks[0]
    for ch, info in pc.figures["channels"].items():
        assert info["sublsb"]["toneDbfs"] == pytest.approx(info["sublsb"]["sentDbfs"], abs=0.5), (ch, info["sublsb"])


@pytest.mark.parametrize("proc", ("sublsb", "dither"))
def test_a_channel_with_no_full_scale_of_its_own_is_not_held_against_the_others(proc):
    """The right channel 6 dB down and no level saved for it: neither the left's 2 V ("6 dB low, the path changes the
    lowest bits") nor "clean", which is at its level."""
    sub = _part("sublsb", _make("sublsb", freq=TONE), fit="unity")
    sub = dataclasses.replace(sub, grid=dataclasses.replace(sub.grid, right=sub.grid.right * 0.5), split=None)
    pc = getattr(PC, proc)(MeasInput(parts={"sublsb": sub}, settings={"dac": {"bits": 24}}, l2_v=2.0, l1_dbfs=0.0,
                                     record={"l2VByChannel": {"L": 2.0}, "l2BasisRange": {"L": 0}})).checks[0]
    ch = {c: (x if proc == "sublsb" else x["sublsb"]) for c, x in pc.figures["channels"].items()}
    assert ch["L"]["way"] == "clean" and ch["L"]["toneDbfs"] == pytest.approx(-110.0, abs=0.5), ch["L"]
    assert ch["R"]["way"] == "level not known" and "toneDbfs" not in ch["R"], ch["R"]
    assert pc.word == "cannot tell", pc.detail
    if proc == "sublsb":
        assert "this channel's own full-scale output is not known" in pc.detail, pc.detail
        assert NM.path_reason("sublsb", pc.word, pc.figures) == "tone-level-unknown"


# --------------------------------------------------------------------------------------------- volts beside dB SA-CD

def _levels(channels, **record):
    dop = {"name": "dop", "word": "confirmed", "detail": "decoded",
           "figures": {"fullScaleV": 2.0, "channels": channels}}
    return V._Levels({"dac": {"record": record, "paths": [dop]}})


def _at_zero(lv, ch):
    return lv.volts(0.0, "dB SA-CD", ch)


def test_the_volts_at_0_db_sacd_are_each_channels_own():
    lv = _levels({"L": {"fullScaleV": 2.0, "offsetDb": 0.0}, "R": {"fullScaleV": 1.0, "offsetDb": 0.0}})
    assert _at_zero(lv, "L") == "2 V" and _at_zero(lv, "R") == "1 V"
    # a run saved before the channels kept their own full scale: the one figure, as before
    old = _levels({"L": {"offsetDb": 0.0}, "R": {"offsetDb": 0.0}})
    assert _at_zero(old, "R") == "2 V"


def test_a_channel_whose_scale_was_withheld_shows_no_volts():
    lv = _levels({"L": {"fullScaleV": 2.0, "offsetDb": 0.0}, "R": {"fullScaleV": None}})
    assert _at_zero(lv, "L") == "2 V" and _at_zero(lv, "R") is None
    # its own output at 0 dB SA-CD, where the run measured it, is used, and before one worked out from a full scale
    # estimated at 2 V
    lv = _levels({c: {"fullScaleV": 2.0, "fullScaleMeasured": False, "offsetDb": 0.0} for c in "LR"}, sacdV=1.8,
                 sacdVByChannel={"L": 1.8, "R": 1.8})
    assert _at_zero(lv, "L") == _at_zero(lv, "R") == "1.8 V"
    lv = _levels({"L": {"fullScaleV": 2.0, "offsetDb": 0.0}, "R": {"fullScaleV": None}}, sacdV=1.0,
                 sacdVByChannel={"L": 2.0, "R": 1.0})
    assert _at_zero(lv, "R") == "1 V"


def test_a_channel_with_no_gain_or_l2_of_its_own_shows_no_volts():
    rows = ({"gainDbVfsByChannel": {"L": 6.0206}}, {"l1Dbfs": 0.0, "l2V": 2.0, "l2VByChannel": {"L": 2.0}})
    for rec in rows:
        lv = V._Levels({"dac": {"record": rec}})
        assert lv.volts(0.0, "dBFS", "L") == lv.volts(0.0, "dBFS", "") == "2 V" and lv.volts(0.0, "dBFS", "R") is None, rec


def test_the_gain_is_said_at_the_level_it_was_read_at():
    lv = V._Levels({"dac": {"record": {"gainDbVfsByChannel": {"L": 6.0}, "gainSource": {"part": "ladder:-60", "levelDbfs": -60.0}}}})
    assert lv.gain_at() == " at −60 dBFS" and lv.gain_from() == "the tone at −60 dBFS, scaled up 60 dB"
    assert V._Levels({"dac": {"record": {"gainDbVfsByChannel": {"L": 6.0}}}}).gain_at() == ""


# -------------------------------------------------------------------------------------------------------------- names

def test_a_decoded_tone_under_the_streams_own_noise_is_not_said_to_be_over_it():
    under = {"channels": {"L": {"thdnDb": -100.0, "ownThdnDb": -97.0, "noiseDb": -101.0, "ownNoiseDb": -98.0}}}
    over = {"channels": {"L": {"thdnDb": -90.0, "ownThdnDb": -97.0, "noiseDb": -91.0, "ownNoiseDb": -98.0}}}
    assert NM.path_reason("dop", "not shown", under) == "decode-differs"
    assert NM.path_reason("dop", "not shown", over) == "decode-unproven"
    assert "over" not in NM.REASONS["decode-differs"]["why"], NM.REASONS["decode-differs"]


def _dop_reason(**x):
    own = {"thdnDb": -97.0, "ownThdnDb": -97.0, "noiseDb": -98.0, "ownNoiseDb": -98.0}
    return NM.path_reason("dop", "not shown", {"channels": {"L": dict(own, **x)}})


def test_a_decoded_figure_unlike_the_streams_own_is_named_by_what_was_seen():
    assert _dop_reason(noiseDb=-90.0, thdnDb=-89.0) == "decode-unproven"
    # more distortion alone is not more noise
    assert _dop_reason(thdnDb=-90.0) == "decode-distorted"
    assert "The noise is not" in NM.REASONS["decode-distorted"]["tip"]
    # a figure of the stream's own missing: nothing is unlike anything
    assert _dop_reason(ownNoiseDb=None) == _dop_reason(ownThdnDb=None) == "decode-own-unknown"
    assert _dop_reason(ownNoiseDb=None, thdnDb=-90.0) == "decode-own-unknown"
    assert "not known" in NM.REASONS["decode-own-unknown"]["why"]
    assert _dop_reason(noiseDb=-100.0) == "decode-differs"
    assert "not known" not in NM.REASONS["decode-differs"]["why"]


@pytest.mark.parametrize("code", ("decode-unproven", "decode-distorted", "decode-differs", "decode-own-unknown",
                                  "dop-level-estimated", "range-step-unknown", "range-not-saved", "tone-level-unknown"))
def test_each_reason_fits_its_place(code):
    x = NM.REASONS[code]
    assert len(x["cell"]) <= NM.CELL_MAX and len(x["tip"].split()) <= NM.HOVER_MAX, x
    assert len(x["why"]) <= NM.WHY_MAX and len(x["do"]) <= NM.DO_MAX, x
