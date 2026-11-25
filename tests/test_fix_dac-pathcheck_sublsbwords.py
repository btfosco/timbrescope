"""[design 6.2], the sub-LSB tone come out clean: "cannot tell", in words that say what the tone did show and what it
can't.

A clean tone rules out a path that rounds, floors or truncates toward zero to a short word (the tone would be gone, a
square wave or distorted) and a 16-bit dither (the noise would be at that word's); its noise also rules out dither to
any word whose own noise would stand over it. It can't rule out dither to a longer word, nor a word shortened by a bit
or two, so it never says "confirmed" (a path dithered to 20 bits passes the same tone clean)."""
from __future__ import annotations

import re

import pytest

from dac import pathcheck as PC
from dac.meas import run as meas_run
from dac.model import MeasInput
from dac.sim.faults import fault

from tests.test_dac_pathcheck import FULL_V, TONE, _make, _native_dir, _part  # noqa: F401  (the module's fixture)

QUIET = {"noise_v": FULL_V * 10 ** (-120.0 / 20.0)}   # a true 24-bit DAC, its noise -120 dBFS in 20 Hz to 20 kHz


def _ruled(detail):
    m = re.search(r"any word of (\d+) bits or fewer", detail)
    assert m, detail
    return int(m.group(1))


def test_a_clean_tone_says_what_it_showed_and_what_it_cannot():
    sub = _part("sublsb", _make("sublsb", freq=TONE), fit="unity", dac_kw=QUIET)
    pc = PC.sublsb(sub, FULL_V)
    f = pc.figures
    assert pc.word == "cannot tell" and f["way"] == "clean", pc.detail
    # what it showed: not rounded, floored or truncated toward zero to a short word; no 16-bit dither, and none to
    # any word whose noise would stand over this record's
    for words in ("does not round, floor or truncate toward zero", "nor dither to 16 bits",
                  "16-bit word with TPDF dither"):
        assert words in pc.detail, (words, pc.detail)
    n = _ruled(pc.detail)
    assert f["ditherRuledOutToBits"] == n
    assert f["noiseDbfs"] < PC._dithered_word_dbfs(n, 48000) - PC.DITHER16_MARGIN_DB
    assert f["noiseDbfs"] >= PC._dithered_word_dbfs(n + 1, 48000) - PC.DITHER16_MARGIN_DB
    assert 16 <= n < 24
    # what it can't: dither to a longer word, or a word a bit or two short
    assert "dithers to a longer word" in pc.detail and "a bit or two" in pc.detail, pc.detail
    # the reading is the tone's level, not a dash
    res = meas_run("path.sublsb", MeasInput(parts={"sublsb": sub}, settings={}, l2_v=FULL_V))
    rd = res.readings[0]
    assert rd.value is not None and abs(rd.value - (-110.0)) < 1.0, rd


@pytest.mark.parametrize("word", (18, 20))
def test_a_path_dithered_short_is_still_never_confirmed_and_not_ruled_out(word):
    # the earlier fault stays fixed: a path dithered to 18 or 20 bits passes the tone clean, and is never confirmed;
    # the words never rule out the word it dithers to
    sub = _part("sublsb", _make("sublsb", freq=TONE), faults=[fault("add-dither", word=word)], fit="unity",
                dac_kw=QUIET)
    pc = PC.sublsb(sub, FULL_V)
    assert pc.word == "cannot tell" and pc.figures["way"] == "clean", pc.detail
    assert "true 24-bit" not in pc.detail and "24-bit path" not in pc.detail
    for c in (pc.figures.get("channels") or {"": pc.figures}).values():
        assert c["ditherRuledOutToBits"] < word, (word, c["ditherRuledOutToBits"], pc.detail)
