"""[design 7.2 item 4, 2.2, 11.2]: in the record's check on two ranges, a loopback figure held from a quieter tone
clears nothing, but it still counts toward "limited by the analyzer": the analyzer's own there is at least it. A
harmonic less than the three-times margin (9.54 dB) over such a figure is marked limited (True), as the two-ranges
check marks it, and one well clear of it stays not known (None). The record takes these answers from the check
(app.dacanalyse._two_ranges_answers). Simulated DAC and analyzer only."""
import importlib

import tests.test_dac_checks as TK
from app import dacanalyse as DA
from dac import meas
from dac import run as R
from dac import thresholds as TH

HC = importlib.import_module("tests.test_fix_dac-clock-coherent_held_consumers")
k2_same = HC.k2_same


def _record(part, char):
    k2 = meas.run("checks.k2_ranges", TK._inp({"t1": part}, analyzer=char.to_json()))
    record = {"twoRanges": {"t1": R._two_ranges(part, char)}}
    DA._two_ranges_answers(record, [k2], {"t1": part})
    return record["twoRanges"]["t1"]


def test_a_harmonic_short_of_the_three_times_margin_over_a_held_figure_is_limited_in_the_record(k2_same):
    # the DAC's third is about -100 dBc; the analyzer's own known only from 20 and 30 dB further under, at -105 dBc
    out = _record(k2_same, HC._held_char(k2_same, dbc=-105.0))
    for ch in "LR":
        h = out["channels"][ch]["harmonics"]["3"]
        assert h["loopback"]["heldNearerTop"] is True
        assert h["dbc"] - h["loopback"]["dbc"] < TH.THREE_TIMES_DB, h
        assert h["limitedByAnalyzer"] is True, h


def test_a_harmonic_well_clear_of_a_held_figure_stays_not_known(k2_same):
    out = _record(k2_same, HC._held_char(k2_same, dbc=-150.0))
    for ch in "LR":
        assert out["channels"][ch]["harmonics"]["3"]["limitedByAnalyzer"] is None
