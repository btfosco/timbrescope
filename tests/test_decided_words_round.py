"""The decided words of 0.43.0, held where they could cost a program or a person something: a renamed reading keeps its
CSV key, a person's own words and file names are never translated, a run recalculated by this version is not called
different for a word the program renamed, and a log an earlier version wrote reads in today's words. Demo only."""
from __future__ import annotations

from app import reanalyse as RA
from app import shown as SH
from app import terms as TM


def test_the_renamed_burst_reading_keeps_its_csv_key_and_its_limits():
    assert TM.reading_was("gen", "Burst compression") == "Burst squashed by"
    assert TM.reading_was("gen", "Burst compression (negative: expanded)") == "Burst squashed by (negative: expanded)"
    assert TM.reading_now("gen", "Burst squashed by") == "Burst compression"
    assert TM.reading_now("gen", "Burst squashed by (negative: expanded)") == "Burst compression (negative: expanded)"


def test_a_person_s_words_and_a_file_name_are_never_translated():
    pres = {"source": "analogue"}
    w = SH.Words("gen", pres, ["The two peaks.wav", "Burst squashed by me"])
    assert w.plain("Played The two peaks.wav at −10 dBV") == "Played The two peaks.wav at −10 dBV"
    assert w.plain("Burst squashed by me, a note") == "Burst squashed by me, a note"
    assert w.plain("The two peaks failed its limit") == "Peak asymmetry failed its limit"
    # (a file name held back by where it comes from, though it has no figure in it)
    assert "The two peaks.wav" in SH.typed_of(["The two peaks.wav"])
    # never part of a hyphenated or an accented word
    for t in ("Pre-The two peaks", "éThe two peaks", "The two peaksé", "The two peaks-x", "xBurst squashed by", "Burst squashed byé"):
        assert SH.saved_words(t) == t, t


def test_a_run_recalculated_is_not_different_for_a_word_the_program_renamed():
    old = {"xcorr": {"live": True, "words": "Cross-correlation is read when the run is made: live mode shows the ordinary average of each input."},
           "summary": "In this run, confirmed: Word-length reduction (none found).",
           "dac": {"pathsWords": "In this run, confirmed: Word-length reduction (none found)."}}
    new = {"xcorr": {"live": True, "words": "Cross-correlation is read when the run is made: continuous mode shows the ordinary average of each input."},
           "summary": "In this run, confirmed: Word-length reduction (No rounding detected).",
           "dac": {"pathsWords": "In this run, confirmed: Word-length reduction (No rounding detected)."}}
    assert not RA.same_figures({"results": RA.as_read(new)}, {"results": RA.as_read(old)})
    vo = {"failed": [{"reading": "Burst squashed by", "text": "Burst squashed by over its limit"}]}
    vn = {"failed": [{"reading": "Burst compression", "text": "Burst compression over its limit"}]}
    assert not RA.same_figures({"verdict": RA.saved_deep(vn)}, {"verdict": RA.saved_deep(vo)})


def test_a_log_an_earlier_version_wrote_reads_in_today_s_words():
    pairs = [("The input clipped: live Level & distortion.", "The input clipped: Level & distortion in continuous mode."),
             ("The analyzer's inputs read more than they take: live Noise & hum: 12 V peak.",
              "The analyzer's inputs read more than they take: Noise & hum in continuous mode: 12 V peak."),
             ("Cleared as live mode started: The input clipped once, last in live Level & distortion at 12:01.",
              "Cleared as continuous mode started: The input clipped once, last in Level & distortion in continuous mode at 12:01."),
             ("Cleared as job j3 started: Live mode lost data twice, last in live Noise & hum at 09:30.",
              "Cleared as job j3 started: Continuous mode lost data twice, last in Noise & hum in continuous mode at 09:30."),
             ("Live stopped: no live block within 1.0 s", "Continuous mode stopped: no block from continuous mode within 1.0 s"),
             ('Level & distortion: the setup "Ann\'s amp" applied', 'Level & distortion: the preset "Ann\'s amp" applied')]
    for old, new in pairs:
        assert SH.saved_log(old) == new, (old, SH.saved_log(old))
    assert SH.log_kind("live") == "continuous" and SH.log_kind("run") == "run"
