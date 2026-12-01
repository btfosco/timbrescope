"""[design 2.2, 7.2 item 4, 11.2]: a loopback figure held from a quieter tone is no limit on the analyzer's own, and
the difference between ranges is not the analyzer's share (near a range's top the lower range's own term can be three
to four times it). So:

- a held low-frequency second harmonic beside an interpolated (louder) 1 kHz grid figure is reported with where it
  was held from, and the words built from it do not fail;
- K2 never clears a harmonic ("not limited by the analyzer", "confirmed") against the difference between ranges alone:
  the analyzer in loopback at the operating level has to be known too;
- the record's limitedByAnalyzer (the two-ranges check's answer) takes no held figure as a limit, and says nothing
  (None) where it can't tell.
Simulated DAC and analyzer only."""
import math

import pytest

import tests.test_dac_checks as TK
from dac import meas
from dac.capture import Characterisation
from dac.meas import aes17 as A17
from dac.sim.dac import SimulatedDac


def _mixed():
    # the 1 kHz grid's second harmonic measured either side of 4 dB under the range (interpolated, -110 dBc); the
    # low-frequency one only at 8 dB under (held from a quieter tone, -130 dBc)
    return Characterisation(harmonics={"0|1": {"L": {"2": -110.0}}, "0|10": {"L": {"2": -110.0}}},
                            low_freq={"0|8|50": {"L": -130.0}})


def test_a_held_low_frequency_figure_beside_an_interpolated_grid_says_where_it_was_held_from():
    lb = _mixed().loopback(0, 4.0, 2, "L", freq_hz=50.0)
    assert lb["heldNearerTop"] is True
    assert lb["heldFromDb"] == 8.0, lb
    assert lb["source"] == "lowFreq" and lb["dbc"] == -130.0, lb
    words = A17._held_words(lb)
    assert "8" in words and "quieter tone" in words


def test_a_loopback_figure_measured_at_the_level_is_unchanged():
    lb = _mixed().loopback(0, 4.0, 2, "L", freq_hz=1000.0)
    assert lb["heldNearerTop"] is False and lb["heldFromDb"] is None and lb["dbc"] == pytest.approx(-110.0)


@pytest.fixture(scope="module")
def k2_same():
    sig = TK._sine(-1.0)
    amp = sig.lines[0].amp
    r_own = 10 ** (-100 / 20)
    a3 = 4.0 * r_own / (amp * amp * (1.0 - 3.0 * r_own))
    return TK._two_range_part(SimulatedDac(filter="sharp", a3=a3, noise_v=1e-6), sig)


def _k2_harmonic_notes(res, ch):
    return " ".join(res.reading("k2Harmonic:h3:t1", ch).notes)


def test_k2_is_not_confirmed_against_the_difference_alone(k2_same):
    res = meas.run("checks.k2_ranges", TK._inp({"t1": k2_same}))
    TK._readable(res)
    for ch in "LR":
        assert "not limited by the analyzer" not in _k2_harmonic_notes(res, ch)
    assert res.checks[0].word != "confirmed", res.checks[0]


def test_k2_is_not_confirmed_against_a_held_loopback_figure(k2_same):
    # the analyzer's own third known only from 20 and 30 dB further under the range than the tone
    rows = {c: {"3": -150.0} for c in "LR"}
    rng = k2_same.capture.input_range
    tone = max((lf for lf in k2_same.split.lines["L"] if lf.line.role == "tone"), key=lambda lf: lf.amp_v)
    u = float(rng) - 20.0 * math.log10(tone.amp_v / math.sqrt(2.0))
    char = Characterisation(harmonics={f"{rng}|{round(u + 20.0, 3)}": rows,
                                       f"{rng}|{round(u + 30.0, 3)}": rows}).to_json()
    res = meas.run("checks.k2_ranges", TK._inp({"t1": k2_same}, analyzer=char))
    TK._readable(res)
    for ch in "LR":
        assert "not limited by the analyzer" not in _k2_harmonic_notes(res, ch)
    assert res.checks[0].word != "confirmed", res.checks[0]


def test_k2_is_confirmed_with_the_loopback_figure_known(k2_same):
    rows = {c: {"3": -150.0} for c in "LR"}
    rng = k2_same.capture.input_range
    char = Characterisation(harmonics={f"{rng}|0": rows, f"{rng}|60": rows}).to_json()
    res = meas.run("checks.k2_ranges", TK._inp({"t1": k2_same}, analyzer=char))
    assert res.checks[0].word == "confirmed", res.checks[0]
    for ch in "LR":
        assert "not limited by the analyzer" in _k2_harmonic_notes(res, ch)


def _held_char(part, dbc=-150.0, over=(20.0, 30.0)):
    """The analyzer's own third known only from `over` dB further under the range than the tone."""
    rows = {c: {"3": dbc} for c in "LR"}
    rng = part.capture.input_range
    tone = max((lf for lf in part.split.lines["L"] if lf.line.role == "tone"), key=lambda lf: lf.amp_v)
    u = float(rng) - 20.0 * math.log10(tone.amp_v / math.sqrt(2.0))
    return Characterisation(harmonics={f"{rng}|{round(u + o, 3)}": rows for o in over})


def test_limited_by_analyzer_in_the_record_takes_no_held_figure(k2_same):
    # the record takes the two-ranges check's answers (app.dacanalyse._two_ranges_answers)
    from app import dacanalyse as DA
    from dac import run as R

    def record(char):
        k2 = meas.run("checks.k2_ranges", TK._inp({"t1": k2_same}, analyzer=None if char is None else char.to_json()))
        rec = {"twoRanges": {"t1": R._two_ranges(k2_same, char)}}
        DA._two_ranges_answers(rec, [k2], {"t1": k2_same})
        return rec["twoRanges"]["t1"]
    held = record(_held_char(k2_same))
    known = record(_held_char(k2_same, over=(-20.0, 30.0)))
    none = record(None)
    for ch in "LR":
        h_held = held["channels"][ch]["harmonics"]["3"]
        assert h_held["loopback"]["heldNearerTop"] is True
        # 50 dB over a held figure and clear of the difference between ranges: nothing can be said either way
        assert h_held["limitedByAnalyzer"] is None, h_held
        assert none["channels"][ch]["harmonics"]["3"]["limitedByAnalyzer"] is None
        assert known["channels"][ch]["harmonics"]["3"]["limitedByAnalyzer"] is False


def test_thdn_removed_bins_says_a_held_figure_as_thdn_does():
    import tests.test_dac_aes17 as TA
    import importlib
    HL = importlib.import_module("tests.test_fix_dac-capture_held_loopback")
    pcm = TA._part("t1", TA._sine(48000, level=-1.0), SimulatedDac(filter="sharp", noise_v=2e-6, a3=1e-4), fs=192000)
    res = meas.run("aes17.thdn", TA._inp({"t1": pcm}, analyzer=HL._char(pcm, held=True)))
    for c in "LR":
        assert any("quieter tone" in n for n in res.reading("thdnRemovedBins", c).notes)
