"""The toggle of [AES17 6.7.3 b] credits bits only from a seen 12-bit baseline, one drop at a time.

The clause sets the generator word length "first ... to 12 bits", measures, then raises it a bit at a time and notes
each change from the previous word length. A lone toggle compares nothing; a toggle of bit 12 under the DAC's noise
gives no baseline, so no count of bits in use can be stated. Parts are built with tests/test_dac_pathcheck.py's
helpers (a SimulatedDac, the analyzer's floor)."""
from __future__ import annotations

import pytest

from dac import native as N
from dac import pathcheck as PC
from test_dac_pathcheck import FULL_V, _toggles
from conftest import run_native_dir  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _native_dir(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv(N.ENV_DIR, run_native_dir())
    N.reset()
    yield
    mp.undo()
    N.reset()


def test_the_toggle_needs_a_seen_12_bit_baseline_and_each_drop():
    # a quiet analyzer: over the default simulated floor (about -122 dBFS) a clean 24-bit path proves only 21 bits, as
    # the noise there cannot rule out a 21-bit word dithered [design 6.2]
    every = _toggles(12, 24, noise_dbv=-150.0)
    assert PC.wordlength_toggle(every, 24).word == "confirmed"
    # a lone final toggle: nothing compared, so nothing confirmed and no count
    lone = PC.wordlength_toggle({24: every[24]}, 24)
    assert lone.word != "confirmed", lone.detail
    assert lone.figures["bitsInUse"] is None, lone.figures
    # a toggle missing inside the sequence: not confirmed
    gap = PC.wordlength_toggle({k: p for k, p in every.items() if k != 18}, 24)
    assert gap.word != "confirmed", gap.detail
    # the 12-bit toggle under the DAC's noise: no baseline, so no count (it was given as 11)
    loud = {"noise_v": FULL_V * 10 ** (-35.0 / 20.0)}
    hidden = PC.wordlength_toggle(_toggles(12, 14, dac_kw=loud), 24)
    assert hidden.word == "cannot tell", hidden.detail
    assert hidden.figures["bitsInUse"] is None, hidden.figures
    assert "11" not in hidden.detail and "No bits shown in use of 24" in hidden.detail, hidden.detail


def test_a_sequence_that_starts_under_12_bits_gives_no_count():
    # [AES17 6.7.3 b] first sets the word length to 12 bits: toggles that start under it never show that baseline, so
    # neither a sequence wholly under 12 bits nor one with a gap under 12 may give a count of bits in use
    under = PC.wordlength_toggle(_toggles(8, 11), 24)
    assert under.word != "confirmed", under.detail
    assert under.figures["bitsInUse"] is None, (under.figures["bitsInUse"], under.detail)
    gap = PC.wordlength_toggle({8: _toggles(8, 8)[8], **_toggles(12, 14)}, 24)
    assert gap.figures["bitsInUse"] is None, (gap.figures["bitsInUse"], gap.detail)
    assert "No bits shown in use of 24" in under.detail and "12" in under.detail, under.detail
