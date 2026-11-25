"""A standing's sentence names a reading short of, level with or clear of the analyzer's own (or the test signal's)
as it is: a noise level of −116.3 dBV against the analyzer's −116.0 dBV is 0.3 dB below it, not "−0.3 dB clear"
[design 11.2]. A dynamic range or an SNR (larger is better) beyond the analyzer's own is above it."""
import re

from dac import standing as ST
from dac import text as T

MINUS_CLEAR = T.MINUS


def _no_clearance_of_nought_or_less(text: str) -> None:
    # no "−0.3 dB clear of", "0 dB clear of" or "0.000 dB clear of"
    assert not re.search(r"(\u2212[0-9.]+|\b0(\.0+)?) dB clear of", text), text


def test_a_noise_level_below_the_analyzers_own_is_below_it():
    st = ST.standing(-116.3, -116.0, kind="noise")
    assert st.word == "limited by the analyzer"
    _no_clearance_of_nought_or_less(st.text)
    assert st.text.startswith(f"0.3 dB below the analyzer's own, {MINUS_CLEAR}116 dB"), st.text


def test_a_noise_level_at_the_analyzers_own_is_level_with_it():
    st = ST.standing(-116.0, -116.0, kind="noise")
    assert st.text.startswith(f"Level with the analyzer's own, {MINUS_CLEAR}116 dB"), st.text
    _no_clearance_of_nought_or_less(st.text)


def test_a_noise_level_over_the_analyzers_own_is_still_clear_of_it():
    st = ST.standing(-110.0, -116.0, kind="noise")
    assert st.text.startswith("Only 6 dB clear of the analyzer's own"), st.text


def test_a_dynamic_range_beyond_the_analyzers_own_is_above_it():
    # larger is better: a DR of 114 dB against the analyzer's own 112 dB is 2 dB above it, not "−2 dB clear"
    st = ST.standing(114.0, 112.0, kind="noise", larger_is_better=True)
    assert st.text.startswith("2 dB above the analyzer's own, 112 dB"), st.text
    st = ST.standing(112.0, 112.0, kind="noise", larger_is_better=True)
    assert st.text.startswith("Level with the analyzer's own, 112 dB"), st.text
    st = ST.standing(108.0, 112.0, kind="noise", larger_is_better=True)
    assert st.text.startswith("Only 4 dB clear of the analyzer's own, 112 dB"), st.text


def test_a_level_holding_the_analyzers_harmonics_and_one_not_characterised():
    st = ST.standing(-116.3, -116.0, kind="noise", coherent_db=-125.0)
    assert st.text.startswith("0.3 dB below the analyzer's own"), st.text
    st = ST.standing(-116.3, -116.0, kind="noise", harmonics_known=False)
    assert st.text.startswith("0.3 dB below the analyzer's noise and the harmonics of its own that are "
                              "characterised"), st.text


def test_the_test_signals_own_figure_above_the_reading_is_above_it():
    # a harmonic read at −100 dBc with the signal's own line at −98 dBc (vectors may cancel): the signal's is 2 dB
    # above this one
    st = ST.standing(-100.0, -130.0, signal_db=-98.0)
    assert st.word == "limited by the test signal"
    assert f"The test signal's own figure, {MINUS_CLEAR}98 dB, is 2 dB above this one" in st.text, st.text
    st = ST.standing(-100.0, -130.0, signal_db=-100.0)
    assert f"The test signal's own figure, {MINUS_CLEAR}100 dB, is level with this one" in st.text, st.text
    st = ST.standing(-100.0, -130.0, signal_db=-105.0)
    assert f"The test signal's own figure, {MINUS_CLEAR}105 dB, is only 5 dB clear of this one" in st.text, st.text
    # a dynamic range: the signal's own 110 dB against a reading of 112 dB is below it
    st = ST.standing(112.0, 130.0, signal_db=110.0, kind="noise", larger_is_better=True)
    assert "The test signal's own figure, 110 dB, is 2 dB below this one" in st.text, st.text
    st = ST.standing(112.0, 130.0, signal_db=115.0, kind="noise", larger_is_better=True)
    assert "The test signal's own figure, 115 dB, is only 3 dB clear of this one" in st.text, st.text
