"""[AES17 6.7.3 b; design 6.2; design 0, rule 2; design errata E8]: a toggle that fails after toggles a shorter word's
dither explains does not make the last visible toggle a word length found.

A path that keeps 21 to 23 bits and then adds TPDF dither at 18 or 20 bits shows its toggles past the dithered word
(their mean is kept) and then loses the next toggle outright. The failure is real, but the bits the noise proves kept
are only the dithered word's: the check must not give the last visible toggle as the bits in use, must not call that
count found, and the controller must carry no word length from it into later runs."""
from __future__ import annotations

import pytest

from app.controller import Controller, TOGGLE_CHECK
from dac import pathcheck as PC
from dac.sim.faults import fault

from tests.test_dac_pathcheck import _native_dir, _toggles  # noqa: F401  (the module's fixture)


@pytest.mark.parametrize("keep,word", ((23, 20), (22, 20), (21, 18)))
def test_a_failure_after_dither_explained_toggles_carries_no_wider_word(keep, word):
    tog = _toggles(12, 24, faults=[fault("keep-bits", keep=keep, rule="floor"), fault("add-dither", word=word)],
                   seconds=2.0)
    pc = PC.wordlength_toggle(tog, 24)
    assert pc.word != "confirmed", pc.detail
    for ch, f in pc.figures["channels"].items():
        assert f["bitsInUse"] is not None and f["bitsInUse"] <= word, (keep, word, ch, f)
    assert pc.figures["bitsInUse"] <= word, pc.figures
    assert not pc.figures["bitsInUseFound"], pc.figures
    res = {"paths": [{"name": TOGGLE_CHECK, "word": pc.word, "figures": pc.figures}]}
    assert Controller._dac_bits_in_use(res) is None, (pc.word, pc.figures["channels"])


def test_a_stored_failed_check_with_a_dithered_channel_carries_no_word():
    """A run stored before this was put right: "failed", each channel's count the last toggle seen, past the bit its
    noise showed dithered. The controller carries no word length from it."""
    per = {c: {"word": "failed", "bitsInUse": 23, "lastToggleSeen": 23, "ditheredFrom": 21} for c in ("L", "R")}
    res = {"paths": [{"name": TOGGLE_CHECK, "word": "failed",
                      "figures": {"bitsInUse": 23, "bitsInUseFound": True, "channels": per}}]}
    assert Controller._dac_bits_in_use(res) is None


def test_a_plain_failure_is_still_carried():
    per = {c: {"word": "failed", "bitsInUse": 16, "lastToggleSeen": 16, "ditheredFrom": None} for c in ("L", "R")}
    res = {"paths": [{"name": TOGGLE_CHECK, "word": "failed",
                      "figures": {"bitsInUse": 16, "bitsInUseFound": True, "channels": per}}]}
    assert Controller._dac_bits_in_use(res) == 16
