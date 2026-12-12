"""A record the program itself does not time is named, and left out of continuity's word [design 7.3, 8.5; design
errata E19].

[design 7.3, 8.5] and E19 time a tone too weak to time by the pilots either side of it. Some records the program
chooses not to time at all, and plays without pilots: the rate-check tone and any tone over CONTINUITY_TOP_SHARE of the
rate (the 20 kHz point of a 44.1 kHz sweep), whose image lies beside it, and tones too weak to time (the toggles of the
lowest bits, the sub-LSB tone). Such a record is named in the text and the figures ("setAside") and does not keep the
run from "confirmed"; before, every device check over a perfect path read "cannot tell" for its rate-check part.

A record that could have been timed and was not still holds the run at "cannot tell" (design 7.3): one played between
pilots that could not be timed, one with a strong tone whose smallest slip is over a frame, one with no tone at all.
Parts are built with tests/test_dac_pathcheck.py's helpers."""
from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from dac import native as N
from dac import pathcheck as PC
from dac import thresholds as T
from dac.clock import blocks as BK
from dac.sink.base import StreamStatus
from test_dac_pathcheck import FS_HI, RATE, _make, _part, _tone
from conftest import run_native_dir  # noqa: E402

FRAME_S = 1.0 / RATE


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


@pytest.fixture(scope="module")
def clean():
    return (_part("t20", _tone(-20.0), seconds=0.5), _part("t0", _tone(-1.0), seconds=0.4),
            _part("ratecheck", _make("ratecheck"), fs=FS_HI, seconds=0.5))


def test_the_device_checks_rate_check_part_does_not_keep_a_clean_run_from_confirmed(clean):
    t20, t0, rc = clean
    pc = PC.continuity([rc, t20, t0], StreamStatus())
    assert pc.word == "confirmed", pc.detail
    assert pc.figures["setAside"] == ["ratecheck"] and pc.figures["notTimed"] == [], pc.figures
    assert "Not judged for continuity: ratecheck" in pc.detail and "no pilots were played" in pc.detail, pc.detail
    assert pc.figures["parts"]["ratecheck"]["setAside"], pc.figures["parts"]["ratecheck"]


def test_a_band_edge_point_over_the_share_at_44k_is_named_not_held_against_the_run():
    t20 = _part("t20", _tone(-20.0, rate=44100), seconds=0.5)
    edge = _part("f:20000:-20", _tone(-20.0, freq=20000.0, rate=44100), fs=FS_HI, seconds=0.5)
    assert 20000.0 > PC.CONTINUITY_TOP_SHARE * 44100
    pc = PC.continuity([t20, edge], StreamStatus())
    assert pc.word == "confirmed", pc.detail
    assert pc.figures["setAside"] == ["f:20000:-20"], pc.figures


def test_a_toggle_too_weak_to_time_is_named_not_held_against_the_run(clean):
    t20 = clean[0]
    weak = _part("toggle:24", _make("toggle", params={"n_bits": 24}), seconds=0.6, fit="unity")
    # without a block report nothing says the tone is too weak to time: the record holds the run, as before
    assert PC.continuity([t20, weak], StreamStatus()).word == "cannot tell"
    f = float(PC._main_line(weak, "L").freq)
    rep = BK.block_check(np.asarray(weak.capture.left), int(weak.capture.fs), f, weak.grid.fit).to_json()
    assert rep["predictedS"] > T.WEAK_TONE_SCATTER_S and rep["word"] != "failed", rep["text"]
    pc = PC.continuity([t20, dataclasses.replace(weak, blocks=rep)], StreamStatus())
    assert pc.word == "confirmed", pc.detail
    assert pc.figures["setAside"] == ["toggle:24"], pc.figures
    assert "too weak to time" in pc.detail, pc.detail


# the controls: records that could have been timed and were not keep the run at "cannot tell" [design 7.3]

def test_a_record_played_between_pilots_that_could_not_be_timed_still_holds_the_run(clean):
    t20, _, rc = clean
    cap = dataclasses.replace(rc.capture, meta=dict(rc.capture.meta or {},
                                                    pilots={"why": "The pilots were not found in the record."}))
    pc = PC.continuity([t20, dataclasses.replace(rc, capture=cap)], StreamStatus())
    assert pc.word == "cannot tell", pc.detail
    assert pc.figures["setAside"] == [] and pc.figures["notTimed"] == ["ratecheck"], pc.figures


def test_a_strong_tone_that_could_not_show_one_frame_still_holds_the_run(clean):
    t20 = clean[0]
    p = _part("pair", _make("pair", params={"name": "hf"}), fs=FS_HI, seconds=1.2)
    one = dataclasses.replace(p.grid, left=p.grid.left[:p.grid.period], right=p.grid.right[:p.grid.period], periods=1)
    poor = dataclasses.replace(p, grid=one, blocks={"word": "confirmed", "smallestSlipS": 4 * FRAME_S,
                                                    "predictedS": 1e-12, "text": "Confirmed: written by the test."})
    pc = PC.continuity([t20, poor], StreamStatus())
    assert pc.word == "cannot tell", pc.detail
    assert pc.figures["notChecked"] == ["pair"] and pc.figures["setAside"] == [], pc.figures


def test_a_record_with_no_tone_and_nothing_to_time_it_still_holds_the_run(clean):
    t20 = clean[0]
    zero = _part("zero", _make("zero"), seconds=0.3, fit="unity")
    pc = PC.continuity([t20, zero], StreamStatus())
    assert pc.word == "cannot tell", pc.detail
    assert pc.figures["notTimed"] == ["zero"] and pc.figures["setAside"] == [], pc.figures
