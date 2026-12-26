"""How a run is read and named, after a second reading of its corrections: the frequency a tone on an offset is gated at,
what a withdrawn reading leaves in the run, the one sentence on an L2 saved without its input range, the polarity
signals' level, and the view named Compression. Expected values are worked out by hand in each test."""
import dataclasses
import math
import types

import pytest

import tests.test_dac_aes17 as TA
import tests.test_dac_app_analyse as TP
from app import dacanalyse as DA
from app import plots
from dac import meas
from dac import model as M
from dac import run as RUN
from dac import signals
from dac.meas import aes17 as A
from dac.model import Reading, Result, spec
from dac.sim.dac import SimulatedDac

_native_dir = TA._native_dir


# ---- the gate on a tone on an offset ---------------------------------------------------------------------------------------

def _offset_part(freq, rate=44100, lsb=4096):
    sig = signals.make(spec("offset-tone", rate, bits=24, freq=freq, params={"offset_lsb": lsb}))
    return types.SimpleNamespace(sent=sig, spec=sig.spec)


def _gate(readings, tones, sigma_s=10e-9):
    rep = types.SimpleNamespace(sigma_s=sigma_s, predicted_s=4.6e-12, blocks=6)
    return DA._gate_result("lowlevel.x8_offset", readings, rep, 997.0, 100e-9, 10.0, {}, tones=tones)


def test_a_tone_near_half_the_rate_is_gated_at_its_own_frequency():
    """20 kHz at 44.1 kHz stands over 0.45 of the rate, where the block check times nothing. 10 ns there leaks at
    20 log10(2 pi 20000 x 10e-9) = -58.0 dBc, over a THD of -60 dBc; at 997 Hz it is -84.1 dBc, 26 dB too easy."""
    tones = DA._offset_tones({"offset:4096": _offset_part(20000.0), "t1": _offset_part(997.0)})
    assert list(tones) == ["offset:4096"] and tones["offset:4096"] == pytest.approx(20000.0, abs=1.0)
    assert 20.0 * math.log10(2.0 * math.pi * 20000.0 * 10e-9) == pytest.approx(-58.0, abs=0.05)
    out, n, _ = _gate([Reading("offsetThd:4096", "THD", -60.0, "dBc", channel="L")], tones)
    assert n == 1 and out[0].is_dash and "−58" in out[0].reason, out[0]


def test_the_spreads_across_offsets_are_gated_at_the_highest_tone_played():
    r = [Reading("offsetToneSpread", "Spread", -60.0, "dB", channel="L"),
         Reading("offsetNoiseSpread", "Spread", -60.0, "dB", channel="L")]
    for tones, dashed in (({"offset:0": 997.0, "offset:4096": 20000.0}, 2), ({"offset:0": 997.0}, 0)):
        out, n, _ = _gate(r, tones)
        assert n == dashed, (tones, out)


@pytest.mark.parametrize("key", ["offsetTone:7", "offsetThd:7", "offsetNoise:7", "offsetToneSpread", "offsetNoiseSpread"])
def test_an_offset_tone_not_known_is_a_dash_with_its_reason_never_a_guess(key):
    out, n, _ = _gate([Reading(key, "A reading", -40.0, "dBc", channel="L")], {})
    assert n == 1 and out[0].is_dash and "tone played with this offset is not known" in out[0].reason, out[0]


# ---- what a withdrawn reading leaves ---------------------------------------------------------------------------------------

PLAYED = ("AES17 5.1.3: the stimulus is not dithered", "AES17 6.3.3: the tone was played at −40.4 dB re L1 (0 dBFS), not −40 dB",
          "AES17 6.4.1: the tone's level is not stated, so it can't be checked against −60 dB re L1",
          "AES17 6.4.1: the tone is at 1000 Hz, not 997 Hz",
          "AES17 6.4.2: the part read as digital zero carried all-zero codes, not dither alone (3.14)")
READ = ("AES17 6.3.3: the sweep ends at −70 dB re L1, not −80 dB", "AES17 6.2.3: the sweep starts at 25 Hz, not 20 Hz",
        "AES17 5.2.11: the analyzer is not shown three times better than this figure (limited by the analyzer)",
        "AES17 5.2.5: captured at 48 kHz, under 176.4 kHz", "AES17 6.3.7: the steps played end at −70 dB re L1",
        "AES17 6.3.2: no reading of the sweep at −20 dB re L1 on this channel")


def test_one_rule_says_what_a_withdrawn_reading_leaves():
    assert A.withdrawn_departures(READ + PLAYED) == PLAYED


def test_a_withdrawn_step_leaves_only_what_was_played():
    """Both sweeps' functions: neither the sweep's words nor the analyzer's share stay with a reading not shown."""
    dash = Reading("thdnLevel:-40", "THD+N", None, "dB", channel="L", reason="the clock moved", departures=READ + PLAYED)
    res = Result("aes17.thdn_vs_level", readings=[dash], record={A.LEVEL_SWEEP_RECORD: {"L": [-40.0]}})
    assert A.level_sweep_departures(res).readings[0].departures == PLAYED
    dash = dataclasses.replace(dash, key="response:1000")
    res = Result("aes17.response", readings=[dash], record={A.SWEEP_COVERAGE_RECORD: [
        A.coverage_group("6.2.3", "L", {"response:1000": 1000.0}, step="octave", edge=20000.0, rate=48000)]})
    assert A.sweep_coverage_departures(res).readings[0].departures == PLAYED


def _run(folder, meas_, plans, *, bench=None, **kw):
    b = TP.Bench(folder, **{"fs": 96000, **(bench or {})})
    try:
        return TP.make_raw(b, meas_, plans, **kw)
    finally:
        b.close()


def test_an_undithered_stimulus_is_said_in_the_runs_notes_where_its_reading_is_withdrawn(tmp_path):
    """A clock wandering by a microsecond dashes the one reading there is: that its tone was undithered is a fact of the
    run, and stays; the gate's dash carries no departure."""
    sig = spec("sine", TP.RATE, bits=24, freq=997.0, level=-1.0, dither="off")
    raw = _run(tmp_path, "thd", [RUN.Plan("t1", sig, 1.0, "one")], bench={"fs": 48000, "wander_ppm": 2.5, "wander_hz": 5.0})
    DA.clear_cache()
    res = DA.analyse(raw, TP.settings())
    rs = [M.Reading.from_json(r) for p in res["dac"]["results"] for r in p["readings"]]
    gone = [r for r in rs if r.key == "thdn" and r.channel == "L"]
    assert gone and gone[0].is_dash and gone[0].departures == ()
    rec = res["dac"]["record"]
    standing = {d for r in rs if not r.is_dash for d in r.departures}
    what = "the stimulus is not dithered"
    said = [n for n in rec["notes"] if what in n]
    if any(what in d for d in standing):
        assert said == [] and any(what in d for ds in rec["departures"].values() for d in ds)
    else:
        assert said == [f"The signal played for a reading that is shown as a dash departs from AES17: {what}."], rec["notes"]


# ---- an L2 saved without its input range ------------------------------------------------------------------------------------

def _notes(raw):
    DA.clear_cache()
    return DA.analyse(raw, TP.settings())["dac"]


@pytest.mark.parametrize("basis", [None, {}])
def test_an_l2_without_its_range_is_said_in_one_sentence_where_it_is_used(tmp_path, basis):
    """Dynamic range is held against L2: its note and the run's are one sentence, whether the map of ranges is missing or
    empty. A run that uses no L2 says nothing of it."""
    raw = _run(tmp_path / "dr", "thd", [RUN.Plan("t60", TP._sine(-60.0), 1.0, "one")], l1=0.0, l2=2.0)
    if basis is not None:
        raw.meta["l2BasisRange"] = basis
    out = _notes(raw)
    dr = next(M.Reading.from_json(r) for p in out["results"] for r in p["readings"]
              if r["key"] == "dynamicRange" and r["channel"] == "L")
    said = [n for n in dr.notes if "did not save its input range" in n]
    assert len(said) == 1 and A.L2_RANGE_NOT_SAVED in said[0], dr.notes
    assert "made with an earlier version" in A.L2_RANGE_NOT_SAVED and "run the DAC check again" in A.L2_RANGE_NOT_SAVED
    assert A.L2_NOT_SAVED_DEPARTURE in dr.departures
    run = [n for n in out["record"]["notes"] if "input range" in n]
    assert run == [A.L2_RANGE_NOT_SAVED[0].upper() + A.L2_RANGE_NOT_SAVED[1:] + "."], out["record"]["notes"]


def test_a_run_that_uses_no_l2_says_nothing_of_its_range(tmp_path):
    raw = _run(tmp_path, "oob", [RUN.Plan(f"sweep{d}:997", TP._sine(-float(d)), 0.5, "one") for d in (0, 20)],
               l1=-3.0, l2=2.0)
    out = _notes(raw)
    assert not [n for n in out["record"]["notes"] if "input range" in n], out["record"]["notes"]


def test_the_basis_range_is_written_with_its_sign():
    moved, left = A._basis_words([6, 12, 18], [18], 6)
    assert moved.startswith("levels measured on the +12 dBV range corrected to the +6 dBV range"), moved
    assert left.startswith("the step from the +6 dBV range to the +18 dBV range is not characterised"), left
    assert "corrected to the 0 dBV range" in A._basis_words([6], [])[0]


# ---- the polarity signals' level --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("off, departs", [(0.0, False), (0.005, False), (-0.005, False), (0.02, True), (-0.4, True)])
def test_a_polarity_signal_is_held_to_a_hundredth_of_a_db(off, departs):
    """AES17 6.2.8 sets -20 dB re the maximum input level, and a generator's level holds within 0.01 dB."""
    parts = {n: dataclasses.replace(p, spec=dataclasses.replace(p.spec, level=-20.0 + off))
             for n, p in TA._pol_parts().items()}
    r = meas.run("aes17.polarity", TA._inp(parts, analyzer=TA._char(polarity_known=True))).reading("polarityTwoTone", "L")
    own = [d for d in r.departures if d.startswith("AES17 6.2.8: the signal at")]
    assert bool(own) == departs, r.departures
    assert r.named == ("by the method of AES17 6.2.8" if departs else "AES17 6.2.8")
    if off == 0.02:
        assert "−19.98 dB" in own[0] and "not −20 dB" in own[0], own


def test_a_polarity_signal_with_no_level_stated_departs():
    parts = {n: dataclasses.replace(p, spec=dataclasses.replace(p.spec, level=None)) for n, p in TA._pol_parts().items()}
    r = meas.run("aes17.polarity", TA._inp(parts, analyzer=TA._char(polarity_known=True))).reading("polarityTwoTone", "L")
    assert any("the signal's level is not stated" in d for d in r.departures), r.departures


# ---- the view Compression ---------------------------------------------------------------------------------------------------

def test_the_view_compression_has_one_name_and_is_a_choice_of_the_dac_pages_graph():
    """The DAC page's Graph setting lists it beside Levels, the ladder's other graph, so it is chosen and saved as the
    others are; Out-of-band tests' lies under More (a view its map named would be refused when chosen)."""
    from app import settings as ST
    assert plots.DAC_VIEW_MAP["dac"]["Compression"] == "compression"
    s = ST.validate_patch(ST.defaults(), {"dac": {"view": "Compression"}})
    assert s["dac"]["view"] == "Compression" and plots.view_setting("dac", s) == "Compression"
    assert "compression" not in plots.DAC_VIEW_MAP["oob"].values()
    assert DA.VIEW_TITLES["compression"] == "Compression"
    s = M.Series("ladderShortfall:L", "Shortfall from the gain", A.SHORTFALL_GRAPH[0], [-1.0, 0.0], [0.0, 0.1], "dBFS",
                 A.SHORTFALL_GRAPH[1], channel="L")
    assert DA._views([Result("aes17.max_levels", series=[s])], [])["compression"]["title"] == "Compression"
    # a run saved while the shortfall lay on the graph of the ladder's THD+N: that view, by the name it was saved under
    old = DA._views([Result("aes17.max_levels", series=[dataclasses.replace(s, view="levels", y_unit="dB")])], [])
    assert list(old) == ["levels"] and old["levels"]["title"] == "Levels"
    assert plots.DAC_VIEW_MAP["dac"]["Levels"] == "levels"
