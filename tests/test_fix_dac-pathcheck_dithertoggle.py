"""[AES17 6.7.3 b; design 6.2]: a toggle seen is not a bit kept where a shorter word's dither explains it.

A path that adds TPDF dither at 16, 18 or 20 bits and rounds to that word keeps the mean of every toggle, so in the
narrow band at a quarter of the rate each toggle past the word still falls by about 6 dB from the one before, over a
long enough record. What tells the two apart is the noise: dithered to W bits, the record's noise is that of a W-bit
dithered word at least (6.02 W - 3.01 dB under full scale to half the rate [design Appendix B], in the share of
20 Hz to 20 kHz). The check reports the last toggle seen apart from the bits it shows kept, never confirms a word its
noise does not rule out, and gives the next run no word length (only "confirmed" and "failed" carry one,
app.controller's TOGGLE_WORD_FOUND). A path that keeps every bit over a quiet analyzer is still confirmed."""
from __future__ import annotations

import pytest

from dac import pathcheck as PC
from dac.sim.faults import fault

from tests.test_dac_pathcheck import _native_dir, _toggles  # noqa: F401  (the module's fixture)

CARRIED = ("confirmed", "failed")      # app.controller.TOGGLE_WORD_FOUND: the words whose count later runs use


@pytest.mark.parametrize("seconds", (0.3, 2.0))
@pytest.mark.parametrize("word", (16, 18, 20))
def test_toggles_through_a_shorter_words_dither_are_not_bits_kept(word, seconds):
    tog = _toggles(12, 24, faults=[fault("add-dither", word=word)], seconds=seconds)
    pc = PC.wordlength_toggle(tog, 24)
    assert pc.word not in CARRIED, (word, seconds, pc.word, pc.detail)
    for ch, f in pc.figures["channels"].items():
        assert f["word"] not in CARRIED, (ch, f)
        assert f["bitsInUse"] is not None and f["bitsInUse"] <= word, (word, seconds, ch, f["bitsInUse"])
        assert f["lastToggleSeen"] >= f["bitsInUse"], (ch, f)
    assert pc.figures["bitsInUse"] <= word and not pc.figures["bitsInUseFound"], pc.figures
    # the reading is no plain count either: a dash, or the standard's count with the width the noise proves beside it
    rd = PC.toggle(_Inp(tog)).readings[0]
    assert rd.is_dash or any(f"a path dithered to {pc.figures['bitsInUse']} bits would read the same" in n
                             for n in rd.notes), rd.words()


def test_a_path_that_keeps_every_bit_over_a_quiet_analyzer_is_confirmed():
    pc = PC.wordlength_toggle(_toggles(12, 24, noise_dbv=-150.0), 24)
    assert pc.word == "confirmed" and pc.figures["bitsInUse"] == 24, pc.detail


class _Inp:
    def __init__(self, tog):
        self._t = tog
        self.settings = {"dac": {"bits": 24}}

    def parts_like(self, prefix):
        return {f"toggle:{k}": p for k, p in self._t.items()}
