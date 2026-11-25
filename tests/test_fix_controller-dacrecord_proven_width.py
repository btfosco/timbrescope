"""[AES17 3.7, 5.1.3, 6.7.3 b; design errata E8]: the word length the controller carries into later runs is the one
their dither is made at, so it must be the input word length the toggle check found. Where the check says
"cannot tell", even when every toggle is seen by the standard's criterion and the only doubt is that a shorter word's
dither explains the later toggles, the width the noise proves (figures.bitsInUse) is only a lower bound: dithering at
it would dither too coarsely, so nothing is carried and later runs dither at the width stated (dac.inputBits) or the
format's. The check's figures still show both counts. A "confirmed" check carries its width; a "failed" one carries
the width it stops at, and none where a shorter word's dither explains the later toggles. Parts are built with
tests/test_dac_pathcheck.py's helpers."""
from __future__ import annotations

from app.controller import Controller, TOGGLE_CHECK
from dac import pathcheck as PC
from dac.sim.faults import fault

from tests.test_dac_pathcheck import _native_dir, _toggles  # noqa: F401  (the module's fixture)


def _res(word, figs):
    return {"paths": [{"name": TOGGLE_CHECK, "word": word, "figures": figs}]}


def _figs(found=True, proven=21, dithered=22, word="cannot tell"):
    per = {c: {"word": word, "bitsInUse": proven, "bitsByCriterion": 24, "lastToggleSeen": 24,
               "ditheredFrom": dithered} for c in ("L", "R")}
    return {"bitsInUse": proven, "bitsInUseFound": False, "bitsByCriterion": 24, "bitsByCriterionFound": found,
            "bits": 24, "channels": per}


def test_every_toggle_seen_and_the_noise_proving_21_bits_carries_nothing():
    assert Controller._dac_bits_in_use(_res("cannot tell", _figs())) is None


def test_a_check_on_a_perfect_dac_over_the_analyzers_floor_carries_nothing_and_shows_both_counts():
    pc = PC.wordlength_toggle(_toggles(), 24)
    f = pc.figures
    assert pc.word == "cannot tell" and f["bitsByCriterionFound"] and f["bitsByCriterion"] == 24, pc.detail
    assert any(c["ditheredFrom"] is not None for c in f["channels"].values()), f
    assert f["bitsInUse"] < 24, f                              # the proven width is still shown, beside the count
    assert Controller._dac_bits_in_use(_res(pc.word, f)) is None


def test_a_confirmed_check_still_carries_its_width():
    pc = PC.wordlength_toggle(_toggles(noise_dbv=-150.0), 24)
    assert pc.word == "confirmed", pc.detail
    assert Controller._dac_bits_in_use(_res(pc.word, pc.figures)) == 24


def test_a_failed_check_carries_the_width_it_stops_at_and_never_more():
    pc = PC.wordlength_toggle(_toggles(noise_dbv=-150.0, faults=[fault("keep-bits", keep=20, rule="floor")]), 24)
    assert pc.word == "failed", pc.detail
    assert Controller._dac_bits_in_use(_res(pc.word, pc.figures)) == 20


def test_a_failed_check_whose_later_toggles_a_shorter_words_dither_explains_carries_nothing():
    assert Controller._dac_bits_in_use(_res("failed", _figs(word="failed"))) is None


def test_no_width_where_the_criterion_is_not_found():
    assert Controller._dac_bits_in_use(_res("cannot tell", _figs(found=False))) is None


def test_no_width_where_no_dither_explains_the_doubt():
    assert Controller._dac_bits_in_use(_res("cannot tell", _figs(dithered=None))) is None
