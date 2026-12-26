"""The path checks' corrections beside a player that converts the files (dac.conversion, since 0.62.0) [design 6.2].

Not stated, the corrected reading of each check holds, and where no image is seen and the strongest line is at no rate's
image place the check says so in 0.62.0's words. Stated, the rate, the word length and DoP are reported and not judged as
0.62.0 reports them: the same word, reason and sentences whatever a correction adds, the figures in them corrected.

Parts are the other dacfix tests' own; the levels are this file's."""
from __future__ import annotations

import dataclasses
import importlib

import numpy as np
import pytest

from dac import names as NM
from dac import pathcheck as PC
from dac.meas import run as meas_run
from dac.model import MeasInput
from dac.sim.faults import fault
from test_converting_player import BY_HAND, STATED, _native_dir, _rate_of  # noqa: F401  (a fixture)
from test_dac_pathcheck import FS_HI, _make, _part, _tone
from test_dacfix_pc import _bin, _with_line

_DSD = importlib.import_module("test_dacfix_pc_dsd")
native, streams, clean = _DSD.native, _DSD.streams, _DSD.clean                      # the module's fixtures
FT = _make("ratecheck", rate=44100).lines[0].freq
SAID = PC.CONVERTED_RATE_WORDS


def _both(name, parts, **kw):
    """The check of a run whose player is not stated as converting the files, and is."""
    return [meas_run(name, MeasInput(parts=parts, settings={"dac": dict(d, rate=44100, bits=24)}, **kw)) for d in (BY_HAND, STATED)]


# ---------------------------------------------------------------------------------------------------------------- rate

def test_a_line_over_the_image_at_no_rate_s_place_is_unexplained_and_said_in_0_62_0_s_words_where_stated():
    parts = _rate_of(1.0, 0.1, [(44100.0 - FT, 1e-4), (26496.0, 1e-3)])
    was, now = (r.checks[0] for r in _both("path.rate", parts))
    assert was.word == "failed" and was.figures["unexplained"] is True and was.figures["imageSeen"]
    assert (was.reason or NM.path_reason("rate", was.word, was.figures)) == "line-unexplained"
    assert "is stronger than the rate-check tone's image at 22.1 kHz" in was.detail and "resampled the signal to some other rate, or another signal" in was.detail
    assert (now.word, now.reason) == ("not shown", "player-converts")
    assert now.detail.startswith(f"{SAID} a line at 26.5 kHz is stronger than the rate-check tone's image at 22.1 kHz (the tone at 22 kHz ")


def test_no_image_and_a_line_at_no_rate_s_place_has_one_reason_and_the_figure_beside_it():
    was = _both("path.rate", _rate_of(1.0, 0.1, [(23152.0, 1e-3)]))[0].checks[0]
    assert (was.word, was.reason, was.figures["unexplained"]) == ("failed", "image-filtered", True)
    assert "is not at the image frequency of any PCM sample rate." in was.detail and "another signal" not in was.detail


def test_a_line_that_may_be_usb_s_is_said_so_only_where_the_check_is_judged():
    was, now = (r.checks[0] for r in _both("path.rate", _rate_of(1.0, 0.1, [(48000.0 - FT, 1e-3)])))
    assert was.word == "failed" and was.detail.startswith("The rate-check tone's image sits at 26 kHz, not at 22.1 kHz: the path resampled")
    assert was.detail.endswith("so it may be a USB frame-rate line.") and was.figures["usbLineHz"] == pytest.approx(26000.0, abs=5.0)
    assert now.word == "not shown" and now.detail.startswith(f"{SAID} an image of the rate-check tone at 26 kHz, where a converter at another rate puts it (")
    assert "USB" not in now.detail


def test_the_reference_of_one_channel_each_is_the_first_alone_where_the_conversion_is_stated():
    gone = [fault("balance", left_db=0.0, right_db=-200.0)]
    kw = {"faults": gone, "fs": FS_HI, "seconds": 0.5}
    parts = {"ratecheck": _part("ratecheck", _make("ratecheck", rate=44100), **kw),
             "left": _part("left", _tone(-20.0, channels="L", rate=44100), **kw),
             "right": _part("right", _tone(-20.0, channels="R", rate=44100), **kw)}
    was, now = (r.checks[0] for r in _both("path.rate", parts))
    assert was.word == "failed" and was.figures["channels"]["R"]["referenceSeen"] is False
    assert now.word == "cannot tell" and "referenceSeen" not in now.figures["channels"]["R"]             # 0.62.0's own answer


# --------------------------------------------------------------------------------------------------------- word length

def test_a_toggle_a_usb_line_could_stand_in_for_is_not_counted_and_is_still_a_level_that_was_read():
    parts = {f"toggle:{k}": _part(f"toggle:{k}", _make("toggle", params={"n_bits": k}), seconds=1.4, fit="unity",
                                  faults=[fault("keep-bits", keep=23, rule="floor")]) for k in range(12, 25)}
    amp = _bin(parts["toggle:23"])[0] * 10 ** (-6.0 / 20.0)
    parts["toggle:24"] = _with_line(parts["toggle:24"], amp, _bin(parts["toggle:24"])[1])
    zero = _with_line(_part("zero", _make("zero", dither="off", zero="codes"), seconds=1.4, fit="unity"), amp, 0.0)
    was, now = _both("path.toggle", dict(parts, zero=zero))
    assert was.checks[0].figures["bitsByCriterion"] == 23 and was.checks[0].figures["lastToggleSeen"] == 24
    pc, rd = now.checks[0], now.readings[0]
    assert (pc.word, pc.reason) == ("not shown", "player-converts")
    assert pc.detail.startswith(PC.CONVERTED_WORD_WORDS + " L: The toggles of bits 12 to 24 were detected, each 5"), pc.detail
    assert "The noise in the record of bit " in pc.detail and "not clearly above" not in pc.detail, pc.detail
    assert rd.is_dash and rd.bound is None and rd.reason.startswith("a bit count was not found for every channel: ")


def test_a_count_that_is_a_lower_bound_is_no_count_through_a_converting_player():
    """The same path to 16 bits on both channels, the noise on one of them hiding whose bits they are."""
    figs = {"bitsInUse": 21, "bitsByCriterion": 21, "bitsByCriterionFound": True, "bitsInUseFound": False, "band": "narrow band: x",
            "departure": "d", "channels": {c: {"word": "cannot tell", "why": "w", "bitsInUse": 21, "bitsByCriterion": 21,
                                               "lastToggleSeen": 21, "levelsDb": {"20": -120.0, "21": -126.0}} for c in "LR"}}
    parts = {"toggle:12": _part("toggle:12", _make("toggle", params={"n_bits": 12}), seconds=0.3, fit="unity")}
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(PC, "wordlength_toggle", lambda *a, **k: PC.PathCheck("word length (toggle)", "cannot tell", "", figs))
        was, now = (r.readings[0] for r in _both("path.toggle", parts))
    assert (was.value, was.bound) == (21, ">") and now.is_dash


@pytest.mark.parametrize("basis,moved", ((6, 0.4), (None, 0.0)), ids=("put on the tone's range", "range not saved"))
def test_the_sub_lsb_tone_s_level_is_corrected_in_0_62_0_s_sentence(basis, moved):
    p = _part("sublsb", _make("sublsb", freq=1000.0), fit="unity")
    p.capture.input_range = 12
    gain = 20.0 * np.log10(2.0)
    rec = {"gainDbVfsByChannel": {c: gain - 0.4 for c in "LR"}, **({} if basis is None else {"gainBasisRange": basis})}
    char = importlib.import_module("test_dacfix_cures").STEP
    was, now = _both("path.sublsb", {"sublsb": p}, record=rec, analyzer=char)
    pc, rd = now.checks[0], now.readings[0]
    assert rd.value == was.readings[0].value == pytest.approx(-109.6 - moved, abs=0.2)
    assert (pc.word, pc.reason) == ("not shown", "player-converts") and pc.detail.startswith(
        f"{PC.CONVERTED_WORD_WORDS} The sub-LSB tone sent at −110 dBFS came out at −110 dBFS with no harmonic over the noise; the noise is ")
    assert rd.notes[0] == PC.CONVERTED_WORD_WORDS and any("compared without a correction" in n for n in rd.notes) is (basis is None), rd.notes


# ----------------------------------------------------------------------------------------------------------------- DoP

def test_a_hiss_in_a_further_capture_fails_dop_and_is_not_looked_for_where_the_conversion_is_stated(clean, streams):  # noqa: F811
    at = streams["dsd:t0"].lead // 16 + int(0.2 * _DSD.CARRIER)
    lost = _DSD.Player(_DSD._dac()).part("dsd:t0", streams["dsd:t0"], faults=[fault("lose-dop-marker", at=at)])
    parts = dict(clean, **{"dsd:t0": dataclasses.replace(clean["dsd:t0"], up=lost)})
    for name in ("path.dop", "dsd.s11_lock"):
        was, now = (r.checks[0] for r in _both(name, parts))
        assert was.word == "failed" and "dsd:t0 one range up" in was.detail, was.detail
        assert (now.word, now.reason) == ("not shown", "player-converts") and now.detail.endswith(" Measured on dsd:t20; hiss in dsd:t0: none.")
        assert now.figures["lockLookedAtFurther"] == [] and now.figures["lockLookedAt"] == ["dsd:t0"]
    # its own capture is
    now = _both("path.dop", dict(clean, **{"dsd:t0": lost}))[1].checks[0]
    assert (now.word, now.reason) == ("failed", "dsd-hiss") and "hiss in dsd:t0: dsd:t0 L: a burst of hiss" in now.detail
