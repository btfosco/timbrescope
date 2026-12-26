"""How a reading is graded against a limit (0.52.0): every reading of both sources by the rules Three-tone's totals
were built with (0.49.0, 0.50.0). G1, the figure before rounding; G2, a range by the whole range; G3, a product under
the noise at the level it would be seen at; G4, a limit on both channels never passed on one channel's figure; G5, a
run saved by an earlier version shown with the verdict it saved; G6, a sequence's step that is not judged."""
import copy
import gzip
import json
import math
from pathlib import Path

import pytest

import app.engine  # noqa: F401  (the measurement modules are loaded through the engine, as the program does)
from app import dacviews as DV
from app import limits as LM
from app import readings as RD

FIX = Path(__file__).resolve().parent / "fixtures" / "present"


def _load(name):
    p = FIX / name
    return json.load(gzip.open(p) if name.endswith(".gz") else open(p))


def rule(meas, reading, mx=None, mn=None, channel="LR", margin=0.0):
    return {"meas": meas, "reading": reading, "channel": channel, "min": mn, "max": mx, "margin": margin}


def row_of(m, res, name):
    return next(r for r in RD.readings_rows(m, res) if r[0] == name)


# -- the fixtures: an analogue two-tone run (CCIF), an analogue level sweep (SMPTE), a DAC Level & distortion run ------

def ccif(**per):
    """An analogue CCIF run, each channel's fields changed as given ({"L": {...}, "R": {...}})."""
    r = copy.deepcopy(_load("pages_an_imd_ccif.json.gz")["results"])
    for c, kv in per.items():
        r["channels"][c].update(kv)
    return r


def sweep(**per):
    r = copy.deepcopy(_load("pages_an_imd_sweep.json.gz")["results"])
    for c, kv in per.items():
        r["channels"][c].update(kv)
    return r


NARROW = "THD+N, narrow notch (the tone's line and the guard taken out)"


def dac(**per):
    """A DAC Level & distortion run, its narrow-notch THD+N (AES17's procedure) changed per channel as given."""
    r = copy.deepcopy(_load("dac_thd.json")["results"])
    for res in r["dac"]["results"]:
        if res.get("procedure") != "aes17.thdn":
            continue
        for x in res["readings"]:
            if x.get("key") == "thdnNarrow" and x.get("channel") in per:
                x.update(per[x["channel"]])
    return r


def thd(**per):
    """An analogue Level & distortion result with the fields a THD+N limit and a Gain rule read."""
    base = {"thdn": -90.0, "gain": 0.0, "level": -1.0, "fundamental": -1.0, "snr": 100.0, "thd": -100.0}
    r = {"channels": {c: dict(base) for c in "LR"}, "channelsPlayed": "LR", "summary": "THD+N"}
    for c, kv in per.items():
        r["channels"][c].update(kv)
    return r


# == G1: graded on the figure before rounding ===========================================================================

def test_g1_dac_a_figure_printed_onto_its_limit_is_graded_unrounded():
    """−100.6 dB, printed −101 dB, fails a limit of at most −101 dB (it passed as printed); the edge itself passes."""
    r = dac(L={"value": -100.6}, R={"value": -100.6})
    assert row_of("thd", r, NARROW)[1].startswith("−101 dB")
    g = LM.grade_rules("thd", r, [rule("thd", NARROW, mx=-101.0)])[0]
    assert g["state"] == "fail" and g["values"]["L"] == pytest.approx(-100.6), g
    edge = dac(L={"value": -101.0}, R={"value": -101.0})
    assert LM.grade_rules("thd", edge, [rule("thd", NARROW, mx=-101.0)])[0]["state"] == "pass"


def test_g1_dac_a_bound_is_graded_on_its_own_figure():
    r = dac(L={"value": -100.6, "bound": "<"}, R={"value": -100.6, "bound": "<"})
    assert row_of("thd", r, NARROW)[1].startswith("< −100 dB")
    assert LM.grade_rules("thd", r, [rule("thd", NARROW, mx=-100.5)])[0]["state"] == "pass"
    g = LM.grade_rules("thd", r, [rule("thd", NARROW, mx=-100.7)])[0]
    assert g["state"] != "pass" and g["ok"] is not True, g


def test_g1_analogue_a_bound_under_the_noise_is_graded_unrounded():
    """A two-tone d2 under the noise at −79.96 dB was printed "< −80.0 dB" and passed "at most −80 dB"."""
    r = ccif(L={"orderBounds": {"2": -79.96, "3": -120.0}}, R={"orderBounds": {"2": -79.96, "3": -120.0}})
    assert row_of("imd", r, "d2")[1] == "< -79.9 dB"
    g = LM.grade_rules("imd", r, [rule("imd", "d2", mx=-80.0)])[0]
    assert g["ok"] is not True, g
    assert LM.grade_rules("imd", r, [rule("imd", "d2", mx=-79.9)])[0]["state"] == "pass"


def test_g1_analogue_thd_bound_kept_unrounded():
    r = thd(L={"thd": None, "thdBound": -94.96}, R={"thd": None, "thdBound": -94.96})
    g = LM.grade_rules("thd", r, [rule("thd", "THD", mx=-95.0)])[0]
    assert g["ok"] is not True, g
    r2 = thd(L={"thd": None, "thdBound": -95.04}, R={"thd": None, "thdBound": -95.04})
    assert LM.grade_rules("thd", r2, [rule("thd", "THD", mx=-95.0)])[0]["state"] == "pass"


def test_g1_a_figure_saved_only_as_printed_is_not_judged_where_its_rounding_reaches_the_limit():
    """A row with no figure behind its text (a sweep's FM component: "-77.9 dB"): graded as printed where its rounding
    can't reach the limit, not judged where it can."""
    r = sweep()
    cell = row_of("imd", r, "  FM component")[1]
    assert cell == "-77.9 dB"
    assert LM.grade_rules("imd", r, [rule("imd", "  FM component", mn=-78.5)])[0]["state"] == "pass"
    assert LM.grade_rules("imd", r, [rule("imd", "  FM component", mn=-77.0)])[0]["state"] == "fail"
    g = LM.grade_rules("imd", r, [rule("imd", "  FM component", mn=-77.9)])[0]
    assert g["ok"] is None and set(g["unsure"]) == {"L", "R"}, g
    assert g["unsure"]["L"] == ("FM component on L is saved only to the digits shown, −77.9 dB, and the limit (at least "
                                "−77.9 dB) lies within their rounding.")


def test_g1_the_verdicts_line_gives_a_figure_at_its_limit_with_enough_decimals():
    """THD+N −79.96 dB is printed −80.0 dB on its card and fails at most −80 dB: the line under the cards and the
    chip's hover give the figure to two decimals, so the reader sees which side it lies on."""
    from app import present as PR
    r = thd(L={"thdn": -79.96}, R={"thdn": -90.0})
    v = LM.grade("thd", r, {"thd": -80.0, "on": True})
    assert v["pass"] is False
    assert LM.side_text(-79.96, -80.0, 1, "dB") == "−79.96 dB"
    assert LM.side_text(-90.0, -80.0, 1, "dB") is None
    assert LM.side_text(-80.0, -80.0, 1, "dB") is None              # on the limit itself: the figure says so as printed
    assert LM.side_text(-100.6, -101.0, 0, "dB") == "−100.6 dB"
    got = {"results": r, "verdict": v, "runId": "r1"}
    p = PR.present("thd", got, limits={"thd": -80.0, "on": True})
    assert p["grade"]["atLimit"] == {"L": "−79.96 dB"}, p["grade"]
    assert "−79.96 dB" in p["line"]["limit"], p["line"]


# == G2: a range by the whole range =====================================================================================

RANGED = {"imd": -81.0, "imdMax": -78.0, "productsRead": 10, "productsSeen": 7}


def test_g2_analogue_two_tone_range_inside_outside_and_cut():
    r = ccif(L=dict(RANGED), R=dict(RANGED))
    assert row_of("imd", r, "IMD")[1].startswith("-81.0 to -78.0 dB")
    assert LM.grade_rules("imd", r, [rule("imd", "IMD", mx=-77.5)])[0]["state"] == "pass"     # wholly under
    assert LM.grade_rules("imd", r, [rule("imd", "IMD", mx=-82.0)])[0]["state"] == "fail"     # wholly over
    assert LM.grade_rules("imd", r, [rule("imd", "IMD", mx=-82.0)])[0]["values"]["L"] == pytest.approx(-81.0)
    g = LM.grade_rules("imd", r, [rule("imd", "IMD", mx=-80.0)])[0]                            # cut: not judged (G1)
    assert g["state"] == "not read" and g["ok"] is None and set(g["unsure"]) == {"L", "R"}, g
    assert g["unsure"]["L"] == ("IMD on L: the limit lies inside the range −81.0 to −78.0 dB: whether it is at most −80 dB "
                                "can't be told.")
    # an "at least": passed only by the whole range over it, failed only by the whole range under it
    assert LM.grade_rules("imd", r, [rule("imd", "IMD", mn=-80.0)])[0]["ok"] is None
    assert LM.grade_rules("imd", r, [rule("imd", "IMD", mn=-82.0)])[0]["state"] == "pass"
    assert LM.grade_rules("imd", r, [rule("imd", "IMD", mn=-77.0)])[0]["state"] == "fail"


def test_g2_a_sweeps_worst_imd_is_graded_by_the_most_it_can_be():
    r = sweep(L={"worst": -81.0, "worstMax": -78.0}, R={"worst": -81.0, "worstMax": -78.0})
    assert row_of("imd", r, "Worst IMD")[1].startswith("-81.0 dB (< -78.0 dB")
    assert LM.grade_rules("imd", r, [rule("imd", "Worst IMD", mx=-80.0)])[0]["ok"] is None      # cut: not judged
    assert LM.grade_rules("imd", r, [rule("imd", "Worst IMD", mx=-77.0)])[0]["state"] == "pass"
    assert LM.grade_rules("imd", r, [rule("imd", "Worst IMD", mx=-82.0)])[0]["state"] == "fail"


def test_g2_dac_a_reading_given_as_a_range():
    iv = {"value": -81.0, "interval": [-81.0, -78.0], "standing": {"word": "interval", "text": "between"}}
    r = dac(L=dict(iv), R=dict(iv))
    assert LM.grade_rules("thd", r, [rule("thd", NARROW, mx=-80.0)])[0]["ok"] is None          # cut: not judged
    assert LM.grade_rules("thd", r, [rule("thd", NARROW, mx=-77.0)])[0]["state"] == "pass"
    assert LM.grade_rules("thd", r, [rule("thd", NARROW, mx=-82.0)])[0]["state"] == "fail"


# == G3: under the noise, at the level a product would be seen at ======================================================

def test_g3_two_tone_bound_printed_as_three_tone_prints_it_and_graded_there():
    r = ccif(L={"imd": None, "imdMax": None, "bound": -100.04}, R={"imd": None, "imdMax": None, "bound": -100.04})
    assert row_of("imd", r, "IMD")[1] == "< -100.0 dB"
    r2 = ccif(L={"imd": None, "imdMax": None, "bound": -99.96}, R={"imd": None, "imdMax": None, "bound": -99.96})
    assert row_of("imd", r2, "IMD")[1] == "< -99.9 dB"                 # rounded up, never under the level itself
    assert LM.grade_rules("imd", r2, [rule("imd", "IMD", mx=-99.95)])[0]["state"] == "pass"
    assert LM.grade_rules("imd", r2, [rule("imd", "IMD", mx=-100.0)])[0]["ok"] is not True


def test_g3_two_tone_products_under_the_noise_at_their_threshold():
    from app import present_pages as PP
    r = ccif()
    t = PP._products_table(r)
    p = next(p for p in r["channels"]["L"]["products"] if p.get("dbc") is None and p.get("floorDbc") is not None)
    gate = 10 * math.log10(10 ** (p["seenDb"] / 10) - 1)
    cell = next(row for row in t["rows"] if row[2] and row[1])[3]
    want = math.ceil(p["floorDbc"] + gate + 0.11 - 1e-9)
    assert any(row[3] == "< " + f"{want:d} dB".replace("-", "−") for row in t["rows"]), (t["rows"], want, cell)
    assert "below the level a product must pass to be seen" in t["note"]


# == G4: a limit on both channels is not passed on one channel's figure =================================================

def test_g4_analogue_own_limit_one_channel_without_a_figure():
    r = thd(R={"thdn": None})
    lim = {"thd": -80.0, "on": True}
    assert LM.grade("thd", r, lim) is None
    why = LM.ungraded("thd", r, lim)
    assert why == {"R": "THD+N has no figure on R."}
    bad = thd(L={"thdn": -70.0}, R={"thdn": None})
    assert LM.grade("thd", bad, lim)["pass"] is False                   # a fail on either channel is a fail
    one = thd(R={"thdn": None})
    one["channelsPlayed"] = "L"                                          # a one-channel project: R is no part of it
    assert LM.grade("thd", one, lim)["pass"] is True


def test_g4_analogue_imd_straddle_beside_a_pass_is_not_judged():
    """Before: "PASS on R, L not judged". Now the verdict is not judged, with L's words."""
    r = ccif(L=dict(RANGED), R={"imd": -90.0, "imdMax": None})
    lim = {"imd": -80.0, "on": True}
    assert LM.grade("imd", r, lim) is None
    assert set(LM.ungraded("imd", r, lim)) == {"L"}


def test_g4_a_rule_with_one_channel_dashed_and_the_other_passing_or_failing():
    r = thd(R={"gain": None})
    g = LM.grade_rules("thd", r, [rule("thd", "Gain", mn=-1.0)])[0]
    assert g["ok"] is None and set(g["unsure"]) == {"R"}, g
    extra = {"rules": [rule("thd", "Gain", mn=-1.0)]}
    assert LM.grade("thd", r, {"on": True}, extra) is None
    assert set(LM.ungraded("thd", r, {"on": True}, extra)) == {"R"}
    failing = thd(L={"gain": -3.0}, R={"gain": None})
    assert LM.grade("thd", failing, {"on": True}, extra)["pass"] is False
    one = thd(R={"gain": None})
    one["channelsPlayed"] = "L"
    assert LM.grade("thd", one, {"on": True}, extra)["pass"] is True


def test_g4_dac_one_channel_dashed():
    r = dac(R={"value": None, "reason": "nothing read"})
    extra = {"rules": [rule("thd", NARROW, mx=-100.0)]}
    assert LM.grade("thd", r, {"on": True}, extra) is None
    assert set(LM.ungraded("thd", r, {"on": True}, extra)) == {"R"}
    worse = dac(L={"value": -90.0}, R={"value": None, "reason": "nothing read"})
    assert LM.grade("thd", worse, {"on": True}, extra)["pass"] is False


def test_g4_a_bound_that_cannot_settle_the_limit_beside_a_pass():
    r = ccif(L={"imd": None, "imdMax": None, "bound": -70.0}, R={"imd": -95.0, "imdMax": None})
    extra = {"rules": [rule("imd", "IMD", mx=-80.0)]}
    assert LM.grade("imd", r, {"on": True}, extra) is None
    assert "L" in LM.ungraded("imd", r, {"on": True}, extra)


# == G5: a run saved by an earlier version ==============================================================================

def test_g5_a_saved_partial_pass_is_shown_as_saved():
    """A run saved before 0.52.0 with "PASS on R, L not judged" keeps it, in the window's grade and the report's line."""
    from app import present as PR
    from app import report as RP
    r = ccif(L=dict(RANGED), R={"imd": -90.0, "imdMax": None})
    saved = {"metric": "IMD", "limit": -80.0, "values": {"R": -90.0}, "pass": True, "perChannel": {"R": True},
             "atLeast": False, "unsure": {"L": "L: IMD lies between -81.0 and -78.0 dB, so L is not judged."}, "limitsOn": True}
    p = PR.present("imd", {"results": r, "verdict": saved, "runId": "r1", "analysis": "as measured"}, limits={"imd": -80.0, "on": True})
    assert p["grade"]["state"] == "partial"
    g = RP.grade("imd", saved)
    assert RP._grade_line(dict(g, measurement="imd", runId="r1")).split(" · ")[3].startswith("PASS on R")


# == G6: a sequence's step ==============================================================================================

def test_g6_a_step_not_judged_has_no_verdict_and_says_why():
    from app.controller import Controller
    rows = [{"runId": "r1", "verdict": None, "summary": "THD+N", "checks": [],
             "notJudged": {"R": "R: THD+N has no figure on R, so R is not judged."}}]
    out = Controller._step_outcome(rows)
    assert out["pass"] is None and out["ungraded"] == {"R": "R: THD+N has no figure on R, so R is not judged."}


def test_g4_the_window_says_not_judged_on_the_figure_and_in_the_line():
    from app import present as PR
    r = thd(R={"thdn": None})
    lim = {"thd": -80.0, "on": True}
    got = {"results": r, "verdict": None, "ungraded": LM.ungraded("thd", r, lim), "runId": "r1", "analysis": "as measured"}
    p = PR.present("thd", got, limits=lim)
    assert p["grade"]["state"] == "ungraded" and p["grade"]["inForce"] is True and p["grade"]["figure"] == "thdn"
    assert p["line"]["limit"] == "Limit not judged: THD+N has no figure on R."           # (G-c: one plain cause)
    from app.present import plain_why
    assert plain_why("R: THD+N has no figure on R, so R is not judged.") == "THD+N has no figure on R."
    assert plain_why("L: IMD lies between -81.0 and -78.0 dB: whether it is under the -80 dB limit can't be told, so L "
                     "is not judged.") == "L: IMD lies between -81.0 and -78.0 dB: whether it is under the -80 dB limit can't be told."


# == The fix round (part B): one rule for a range or a bound, everywhere; no pass on one channel; nothing graded rounded ==

def test_b_g1_one_evaluator_for_a_range_and_a_bound():
    """engine.span_judged: pass only where the whole span passes, fail only where the whole of it fails, else None."""
    from app import engine as E
    J = E.span_judged
    assert J(-81.0, -78.0, most=-77.5) == (True, -78.0)          # wholly under an "at most"
    assert J(-81.0, -78.0, most=-82.0) == (False, -81.0)         # wholly over it
    assert J(-81.0, -78.0, most=-80.0) == (None, None)           # cut by it
    assert J(-81.0, -78.0, least=-82.0) == (True, -81.0)
    assert J(-81.0, -78.0, least=-77.0) == (False, -78.0)
    assert J(-81.0, -78.0, least=-80.0) == (None, None)
    assert J(None, -95.0, most=-90.0, hi_open=True)[0] is True   # "< −95" under an "at most −90": a pass
    assert J(None, -95.0, most=-100.0, hi_open=True)[0] is None  # above it: not judged
    assert J(None, -95.0, least=-95.0, hi_open=True)[0] is False   # "< −95" at an "at least −95": a fail
    assert J(None, -95.0, least=-90.0, hi_open=True)[0] is False   # under it: a fail
    assert J(None, -95.0, least=-100.0, hi_open=True)[0] is None
    assert J(48.5, None, least=40.0, lo_open=True)[0] is True     # "> 48.5" over an "at least 40"


def test_b_g1_the_pages_own_limit_grades_a_range_as_a_rule_does():
    """The page's own IMD limit and a rule on the IMD row give the same verdict on a range: inside, outside and cut."""
    r = ccif(L=dict(RANGED), R=dict(RANGED))
    for lim, want in ((-77.5, True), (-82.0, False), (-80.0, None)):
        v = LM.grade("imd", r, {"imd": lim, "on": True})
        own = None if v is None else v["pass"]
        rule_ = LM.grade_rules("imd", r, [rule("imd", "IMD", mx=lim)])[0]["ok"]
        assert own is want and rule_ is want, (lim, v, rule_)
    assert "−81.0" in " ".join(LM.ungraded("imd", r, {"imd": -80.0, "on": True}).values()).replace("-", "−")


def test_b_g2_a_placed_rule_with_one_channel_dashed_is_not_judged_on_that_channel():
    """Crosstalk's "  worst at" (a placed rule) where R names no one tone (none stands clear): R is not judged, so the
    rule is, where L alone passed it before."""
    x = copy.deepcopy(_load("sweep_aw_xtalk.json.gz")["results"])
    x["directions"]["RL"]["worst"]["noneClear"] = True
    placed_rule = dict(rule("xtalk", "worst at", mn=1000.0), under=["At 20 kHz, L→R / R→L"])
    g = LM.grade_rules("xtalk", x, [placed_rule])[0]
    assert g["passes"] == {"L": True} and g["ok"] is None and g["unsure"] == {"R": "worst at has no figure on R."}, g
    # a channel the run did not measure plays no part: the same rule on L alone passes
    assert LM.grade_rules("xtalk", x, [dict(placed_rule, channel="L")])[0]["state"] == "pass"


def test_b_g2_an_absent_channel_entry_and_a_curve_without_a_series_are_not_judged():
    r = thd()
    del r["channels"]["R"]                                       # played on both, no entry for R at all
    lim = {"thd": -80.0, "on": True}
    assert LM.grade("thd", r, lim) is None and LM.ungraded("thd", r, lim) == {"R": "THD+N has no figure on R."}
    one = thd()
    del one["channels"]["R"]
    one["channelsPlayed"] = "L"                                  # a run that played L alone: R no part of it
    assert LM.grade("thd", one, lim)["pass"] is True
    # a response with no series on R: the curve is not judged on R, never passed on L alone
    f = [20.0, 100.0, 1000.0, 10000.0, 20000.0]
    fr = {"channelsPlayed": "LR", "refHz": 1000.0, "channels": {c: {"flatMin": -0.1, "flatMax": 0.1} for c in "LR"},
          "graph": {"L": {"f": f, "gain": [0.0] * 5}}}
    curve = {"name": "Flat", "points": [[20.0, -1.0, 1.0], [20000.0, -1.0, 1.0]]}
    extra = {"curves": {"fr": curve}}
    assert LM.grade("fr", fr, {"on": True}, extra) is None
    assert LM.ungraded("fr", fr, {"on": True}, extra) == {"R": "The limit curve has no figure on R."}


def test_b_g2_two_withheld_cells_of_a_dac_reading_are_not_judged():
    r = dac(L={"value": None, "reason": "withheld"}, R={"value": None, "reason": "withheld"})
    extra = {"rules": [rule("thd", NARROW, mx=-100.0)]}
    assert LM.grade("thd", r, {"on": True}, extra) is None
    assert set(LM.ungraded("thd", r, {"on": True}, extra)) == {"L", "R"}


def test_b_g3_a_figure_a_hair_over_its_limit_is_graded_unrounded():
    """−79.9996 dB fails at most −80 dB: the run stores THD+N rounded to −80.000 (a pass, graded so before) and keeps it
    as measured beside, which every limit grades; the verdict gives the figure graded where the rounding hides its side."""
    from app import engine as E
    assert E.exact(-79.9996) == -79.9996 and E.num(-79.9996, 3) == -80.0
    r = thd(L={"thdn": -80.0, "exact": {"thdn": -79.9996}}, R={"thdn": -90.0, "exact": {"thdn": -90.0001}})
    v = LM.grade("thd", r, {"thd": -80.0, "on": True})
    assert v["pass"] is False and v["values"] == {"L": -79.9996, "R": -90.0}, v
    assert LM.grade_rules("thd", r, [rule("thd", "THD+N", mx=-80.0)])[0]["state"] == "fail"
    held = thd(L={"thdn": -80.0, "exact": {"thdn": -80.0004}}, R={"thdn": -90.0})
    assert LM.grade("thd", held, {"thd": -80.0, "on": True})["pass"] is True


def test_b_g3_a_new_thd_run_keeps_its_graded_figures_unrounded(tmp_path):
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "p", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.new_project("Unrounded")
        c.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192}})
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
        c.wait_job(c.run("thd")["id"], 120)
        ch = c.results("thd")["results"]["channels"]["L"]
        ex = ch["exact"]                       # (beside the figures rounded to the thousandth, which stay as they were)
        assert ch["thdn"] == round(ch["thdn"], 3) and ex["thdn"] != round(ex["thdn"], 3) and round(ex["thdn"], 3) == ch["thdn"]
        # the verdict holds the figure as measured: a limit a hair under it fails, though its rounding equals the limit
        lim = round(ex["thdn"], 3)
        r = c.results("thd")["results"]
        v = LM.grade("thd", r, {"thd": lim, "on": True})
        assert v["perChannel"]["L"] is (ex["thdn"] <= lim) and (v["values"]["L"] == ex["thdn"] or ex["thdn"] <= lim), v
    finally:
        c.shutdown()


def test_b_g3_a_dac_time_in_ns_printed_in_ps_is_graded_in_ns():
    r = copy.deepcopy(_load("dac_thd.json")["results"])

    def walk(o):
        if isinstance(o, dict):
            if o.get("key") == "smallestSlipNs":
                o["value"] = 0.0214
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(r)
    name = "Smallest slip the records could show"
    assert row_of("thd", r, name)[1] == "21.4 ps"
    g = LM.grade_rules("thd", r, [rule("thd", name, mx=1.0, channel="L")])[0]          # a limit in ns
    assert g["state"] == "pass" and g["unit"] == "ns" and g["values"]["L"] == pytest.approx(0.0214), g
    assert LM.grade_rules("thd", r, [rule("thd", name, mx=0.02, channel="L")])[0]["state"] == "fail"


def test_b_g3_crosstalk_and_the_1pct_level_hold_their_figures():
    """Crosstalk's rows are graded on their figure, a bound on its own level (never a whole dB rounded up with half a
    step more); the level where IMD reaches 1 % on its own figure."""
    x = copy.deepcopy(_load("sweep_aw_xtalk.json.gz")["results"])
    x["directions"]["LR"]["worst"] = {"hz": 10000.0, "db": -105.28, "bound": True, "dp": 1}
    x["directions"]["RL"]["worst"] = {"hz": 10000.0, "db": -105.28, "bound": True, "dp": 1}
    row = row_of("xtalk", x, "Worst, L→R / R→L")
    assert row[1].startswith("< -105 dB")
    g = LM.grade_rules("xtalk", x, [rule("xtalk", "Worst, L→R / R→L", mx=-105.2)])[0]
    assert g["state"] == "pass" and g["values"]["L"] == pytest.approx(-105.28), g       # (−104.5 graded before: not judged)
    s = sweep()
    s["channels"]["L"]["levelAt1pct"] = {"dbv": 2.44}
    s["channels"]["R"]["levelAt1pct"] = {"dbv": 2.44}
    assert LM.grade_rules("imd", s, [rule("imd", "Where IMD reaches 1 %", mn=2.43)])[0]["state"] == "pass"
    assert LM.grade_rules("imd", s, [rule("imd", "Where IMD reaches 1 %", mn=2.45)])[0]["state"] == "fail"


def test_b_g5_the_cards_limit_line_gives_the_limit_and_figure_with_the_decimals_that_show_the_side():
    """−80.04 dB printed −80.0 against at most −80.02 dB: the limit said to its own decimals, the figure graded to two."""
    from app import present as PR
    r = thd(L={"thdn": -80.04}, R={"thdn": -90.0})
    lim = {"thd": -80.02, "on": True}
    v = LM.grade("thd", r, lim)
    p = PR.present("thd", {"results": r, "verdict": v, "runId": "r1", "analysis": "as measured"}, limits=lim)
    assert p["grade"]["rule"].endswith("at most −80.02 dB"), p["grade"]["rule"]
    assert p["grade"]["atLimit"] == {"L": "−80.04 dB"}


def test_b_g5_one_cause_one_wording_on_a_card_with_a_channel_dashed():
    from app import present as PR
    r = thd(R={"thdn": None})
    lim = {"thd": -80.0, "on": True}
    p = PR.present("thd", {"results": r, "verdict": None, "ungraded": LM.ungraded("thd", r, lim), "runId": "r1",
                           "analysis": "as measured"}, limits=lim)
    f = next(x for x in p["figures"] if x["id"] == "thdn")
    said = f.get("said") or {}
    assert (said.get("perWords") or {}).get("R") in (None, "no reading") and "no reading" not in str(said.get("reason") or ""), said


def _report_text(monkeypatch, ctl, rid):
    from app import report as RP
    got = []
    save = RP._Book.save

    def keep(book, fig):
        if not book.dry:
            got.append(" ".join(t.get_text() for t in fig.texts))
        save(book, fig)
    monkeypatch.setattr(RP._Book, "save", keep)
    out = RP.make_report(ctl, "pdf", [rid])
    return " ".join(" ".join(got).split()), out


def test_b_g4_one_run_one_account_in_the_window_the_api_the_report_and_the_csv(tmp_path, monkeypatch):
    """A THD+N run with no figure on R under a THD+N limit: not judged, with the cause and the limits it was graded
    against, alike in the window's data (its presentation), the API (results), the report and the CSV; after Regrade
    against today's limits (a rule failing L added), every one of the four says FAIL and that it was graded against
    today's limits."""
    from app import engine as E
    from app import present as PR
    from app.controller import Controller
    from app.store import Store
    orig = E.ANALYSE["thd"]

    def blank_r(raw, s, _o=orig):
        out = _o(raw, s)
        out["channels"]["R"]["thdn"] = None
        return out
    monkeypatch.setitem(E.ANALYSE, "thd", blank_r)
    c = Controller(Store(tmp_path / "p", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.new_project("One account")
        c.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192}, "limits": {"on": True, "thd": -40.0}})
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
        c.wait_job(c.run("thd")["id"], 120)
        got = c.results("thd")
        rid = got["runId"]
        cause = "THD+N has no figure on R."
        # the API and the window's data
        assert got["verdict"] is None and got["gradedAgainst"] == "saved" and set(got["ungraded"]) == {"R"}
        p = got["present"]
        assert p["grade"]["state"] == "ungraded" and p["line"]["limit"] == "Limit not judged: " + cause
        # the CSV
        csv = c.run_csv(rid)
        assert "verdict,Not judged: " + cause + "\n" in csv.replace("\r", "") and "graded against" not in csv, csv[:3000]
        # the report
        text, out = _report_text(monkeypatch, c, rid)
        assert "Not judged: " + cause in text and "graded against the limits saved" not in text, text[:2000]
        # Regrade against today's limits, a rule that L fails added: FAIL everywhere, said as today's
        c.set_limit_rules([{"meas": "thd", "reading": "THD+N", "channel": "LR", "max": -200.0}])
        now = c.set_analysis("thd", "as measured", regrade=True, run=rid)
        now = c.results("thd")
        assert now["gradedAgainst"] == "today" and now["verdict"]["pass"] is False
        csv = c.run_csv(rid)
        assert "verdict,FAIL: THD+N (graded against today" in csv, csv[:3000]
        text, out = _report_text(monkeypatch, c, rid)
        assert [g["grade"] for g in out["grades"]] == ["fail"] and out["grades"][0]["basis"] == "today"
        assert "graded against today's limits" in text.replace("’", "'")
        # Show the saved verdict: back to not judged, everywhere
        c.set_analysis("thd", "as measured", regrade=False, run=rid)
        assert c.results("thd")["verdict"] is None and "verdict,Not judged: " + cause in c.run_csv(rid)
    finally:
        c.shutdown()


# == the closing read's cures (N5 to N8) ==================================================================================

def _listened(x_l, x_r, n=8192, fs=48000):
    """Level & distortion by the strongest peak on blocks x_l, x_r (the generator off), as engine.analyse_thd reads them."""
    import numpy as np
    from app import engine as E
    from app import settings as ST
    s = ST.validate_patch(ST.defaults(), {"thd": {"wave": "Off: listen only", "fft": n, "fund": "Strongest peak", "xtalk": "Off"}})
    raw = E.Raw("thd", fs, {"L": np.asarray(x_l, np.float32)[None, :], "R": np.asarray(x_r, np.float32)[None, :]},
                {"tone": False, "f": None, "dbv": None, "channels": "LR", "input_range": 6, "output_range": None, "fft": n,
                 "avg": 1, "overloaded": False, "block_starts": [0], "phase0": 0.0, "out_wiring": None,
                 "in_wiring": "balanced", "drive": None, "load_ohms": 0.0})
    return E.analyse_thd(raw, s)


def _no_exact_beside_a_dash(r):
    """Every key of every channel's `exact`: a figure only where the stored reading gives one."""
    for c, ch in (r.get("channels") or {}).items():
        for k, v in ((ch or {}).get("exact") or {}).items():
            assert ch.get(k) is not None, (c, k, v, ch.get(k))


def test_n5_no_signal_found_leaves_no_exact_figure_and_a_dash_never_passes():
    """Strongest-peak analysis that finds no signal blanks THD+N (and every reading against a tone); its `exact` kept the
    figures, so "at most +20 dB" passed a hidden +10 dB on a dash. Now `exact` holds nothing the readings withhold, and a
    dash is not judged, whatever a record kept behind it."""
    import numpy as np
    rng = np.random.default_rng(7)
    r = _listened(1e-6 * rng.standard_normal(8192), 1e-6 * rng.standard_normal(8192))
    assert r["noSignal"] and all(r["channels"][c]["thdn"] is None for c in "LR")
    _no_exact_beside_a_dash(r)
    assert all(not (r["channels"][c].get("exact") or {}).get("thdn") for c in "LR")
    g = LM.grade_rules("thd", r, [rule("thd", "THD+N", mx=20.0)])[0]
    assert g["ok"] is None and g["state"] == "not read", g
    # a record saved before the cure, with the figure kept behind its dash: still not judged
    old = thd(L={"thdn": None, "noSignal": True, "exact": {"thdn": 10.0}}, R={"thdn": None, "noSignal": True, "exact": {"thdn": 10.0}})
    assert row_of("thd", old, "THD+N")[1].startswith("—")
    g = LM.grade_rules("thd", old, [rule("thd", "THD+N", mx=20.0)])[0]
    assert g["ok"] is None, g


def test_n5_a_channel_that_did_not_play_keeps_no_exact_figure():
    """engine.blank_unplayed withholds the tone's readings of a channel the generator did not play: its `exact` too."""
    from app import engine as E
    chans = {c: {"thd": -90.0, "thdn": -80.0, "snr": 90.0, "sinad": 80.0, "enob": 13.0, "thdBound": -100.0,
                 "exact": {"thd": -90.01, "thdn": -80.004, "snr": 90.1, "sinad": 80.004, "enob": 13.001, "thdBound": -100.004}}
             for c in "LR"}
    E.blank_unplayed(chans, "L")
    assert chans["R"]["exact"] == {} and chans["L"]["exact"]["thdn"] == -80.004
    _no_exact_beside_a_dash({"channels": chans})


def test_n5_a_tone_s_run_keeps_exact_for_its_figures_alone():
    """A tone well clear of the noise: every figure `exact` holds is one the stored readings give (THD under its bound:
    the bound, not THD)."""
    import numpy as np
    n, fs = 8192, 48000
    f = round(1000 * n / fs) * fs / n
    t = np.arange(n) / fs
    rng = np.random.default_rng(3)
    x = 0.5 * np.sin(2 * np.pi * f * t) + 1e-6 * rng.standard_normal(n)
    r = _listened(x, 1e-6 * rng.standard_normal(n))
    assert not r["noSignal"] and r["channels"]["L"]["thdn"] is not None
    _no_exact_beside_a_dash(r)
    ch = r["channels"]["L"]
    if ch["thd"] is None and ch.get("thdBound") is not None:
        assert "thd" not in ch["exact"] and round(ch["exact"]["thdBound"], 2) == ch["thdBound"]


def test_n6_a_thd_bound_is_graded_unrounded():
    """"< −79.996" was kept as "< −80.00" and settled a −80 dB limit both ways: the bound as worked out settles neither."""
    r = thd(L={"thd": None, "thdBound": -80.0, "exact": {"thdBound": -79.996}},
            R={"thd": None, "thdBound": -80.0, "exact": {"thdBound": -79.996}})
    at_most = LM.grade_rules("thd", r, [rule("thd", "THD", mx=-80.0)])[0]
    at_least = LM.grade_rules("thd", r, [rule("thd", "THD", mn=-80.0)])[0]
    assert at_most["ok"] is None and at_least["ok"] is None, (at_most, at_least)
    # a limit the unrounded bound settles: settled
    assert LM.grade_rules("thd", r, [rule("thd", "THD", mx=-79.99)])[0]["state"] == "pass"
    assert LM.grade_rules("thd", r, [rule("thd", "THD", mn=-79.99)])[0]["state"] == "fail"


def test_n7_a_range_narrower_than_half_a_db_is_still_graded_as_a_range():
    """−80.2 to −79.9 dB: printed as its seen sum (under 0.5 dB apart), it went to the rules as the figure −80.2 and
    passed "at most −80" and failed "at least −80": neither is justified. Every range is graded as a range."""
    narrow = {"imd": -80.2, "imdMax": -79.9, "productsRead": 10, "productsSeen": 9}
    r = ccif(L=dict(narrow), R=dict(narrow))
    assert row_of("imd", r, "IMD")[1].startswith("-80.2 dB")              # (the cell as before)
    for lim in ({"mx": -80.0}, {"mn": -80.0}):
        g = LM.grade_rules("imd", r, [rule("imd", "IMD", **lim)])[0]
        assert g["ok"] is None and "−80.2 to −79.9 dB" in g["unsure"]["L"], (lim, g)
    assert LM.grade_rules("imd", r, [rule("imd", "IMD", mx=-79.8)])[0]["state"] == "pass"
    assert LM.grade_rules("imd", r, [rule("imd", "IMD", mn=-79.8)])[0]["state"] == "fail"
    # a sweep's worst likewise
    s = sweep(L={"worst": -80.2, "worstMax": -79.9}, R={"worst": -80.2, "worstMax": -79.9})
    for lim in ({"mx": -80.0}, {"mn": -80.0}):
        assert LM.grade_rules("imd", s, [rule("imd", "Worst IMD", **lim)])[0]["ok"] is None, lim


def test_n7_a_worst_or_best_with_a_measured_step_missing_is_not_judged_unless_a_step_read_fails():
    """A sweep whose third step gave nothing to know its IMD by (no figure, no bound): the worst of the two steps read,
    −90 dB, passed "at most −80 dB". Now not judged, with the cause, on the rules and the page's own limit alike; failed
    where a step read is already over the limit. The best likewise, from the other side."""
    from app import engine as E
    gone = {"worst": -90.0, "worstMax": None, "unseenBound": None, "worstSeen": -90.0, "best": -95.0, "bestUnder": None,
            "missingSteps": 1}
    s = sweep(L=dict(gone), R=dict(gone))
    g = LM.grade_rules("imd", s, [rule("imd", "Worst IMD", mx=-80.0)])[0]
    assert g["ok"] is None and "1 of 12 steps of the sweep gave no reading of the device" in g["unsure"]["L"], g
    assert LM.grade_rules("imd", s, [rule("imd", "Worst IMD", mx=-95.0)])[0]["state"] == "fail"
    assert LM.grade_rules("imd", s, [rule("imd", "Worst IMD", mn=-100.0)])[0]["ok"] is None       # (a pass: not judged)
    assert LM.grade_rules("imd", s, [rule("imd", "Best IMD", mx=-80.0)])[0]["ok"] is None
    assert LM.grade_rules("imd", s, [rule("imd", "Best IMD", mn=-90.0)])[0]["state"] == "fail"
    v, why = E.imd_judged(s, "L", -80.0)
    assert v is None and "1 of 12 steps gave no reading" in why, (v, why)
    assert E.imd_judged(s, "L", -95.0) == (-90.0, None)
    # steps with none of the signal on the input go the same way on the rules (as the page's own limit had them)
    blank = sweep(L={"noSignalSteps": 2, "worst": -90.0}, R={"noSignalSteps": 2, "worst": -90.0})
    assert LM.grade_rules("imd", blank, [rule("imd", "Worst IMD", mx=-80.0)])[0]["ok"] is None


def test_n8_a_step_of_several_levels_fails_then_is_not_judged_then_passes():
    """One level passed and one not judged gave the step PASS. Any level failed is a fail; else any level not judged is
    not judged, with that level's cause; pass only where every level passed: the page's status and the kept step alike."""
    from app.controller import Controller, Job
    ok = {"pass": True, "limitsOn": True, "marginal": False}
    bad = {"pass": False, "limitsOn": True}
    nj = {"step": 0, "summary": "-30 dBV: THD+N −40 dB", "verdict": None, "notJudged": {"R": "THD+N has no figure on R."}}
    good = {"step": 0, "summary": "-20 dBV: THD+N −60 dB", "verdict": ok}
    failed = {"step": 0, "summary": "-10 dBV: THD+N −20 dB", "verdict": bad}

    def status(rows):
        job = Job("j1", "recipe", ["tvf"])
        job.recipe = {"id": "r", "name": "R", "steps": [{"name": "Two levels", "meas": "tvf", "load": None}]}
        job.results, job.state = [dict(r) for r in rows], "done"
        return job.step_statuses()[0]
    for rows, want in (([good, nj], None), ([nj, good], None), ([good, nj, failed], False), ([good, good], True)):
        out = Controller._step_outcome(rows)
        assert out["pass"] is want, (rows, out)
        st = status(rows)
        assert st["status"] == {None: "not judged", False: "failed", True: "passed"}[want], (rows, st)
        if want is None:
            assert st["why"] == "At -30 dBV: THD+N has no figure on R.", st
            assert out["ungraded"] == {"R": "THD+N has no figure on R."}, out


def test_n9_a_run_cut_short_is_graded_nowhere_whatever_its_words(tmp_path, monkeypatch):
    """Abort while the 1 % point was refined after the sweep had reached its stop: the stop's words stayed, so a path
    that went by them (the page analysed again, the API) passed "at most" while the saved run and the report gave no
    verdict. The record's own field goes with the result through every path: the page analysed again and regraded, the
    API's run, the report and the CSV, none with a verdict."""
    import copy as _copy
    from app import imd as I
    from app.controller import Controller, _cut_short
    from app.store import Store
    # the sweep's own words now start with the cancel, the earlier stop said after it, once
    said = I._refine_cancelled("IMD reached −34.0 dB (2 %), above the −40.0 dB stop, at step 9")
    assert said.startswith("cancelled while refining") and "IMD reached" in said and I._refine_cancelled(said) == said
    assert _cut_short({"stopped": said})
    c = Controller(Store(tmp_path / "p", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.new_project("Cut short")
        c.patch_settings({"analyzer": {"settle": 0.1}, "thd": {"fft": 8192}, "limits": {"on": True, "thd": 0.0}})
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
        c.wait_job(c.run("thd")["id"], 120)
        rid0 = c.results("thd")["runId"]
        assert c.results("thd")["verdict"]["pass"] is True              # (the limit passes the run as measured)
        with c.lock:
            rec = c.session.run_record(rid0)
            res = _copy.deepcopy(rec["results"])
            res["stopped"] = "IMD reached −34.0 dB (2 %), above the −40.0 dB stop, at step 9"     # (words of an earlier stop)
            info = c.session.add_run("thd", rec["settings"], c.session.raw(rid0), res, None, {"incomplete": True})
            rid = info["id"]
            c.current["thd"], c._results["thd"] = rid, res
        for older in (False, True):
            if older:                                  # a run saved before the list of runs said so: its record says it
                with c.lock:
                    next(x for x in c.session.runs if x["id"] == rid).pop("incomplete", None)
                    c.__dict__.pop("_incomplete_seen", None)
            c.set_analysis("thd", "analysed again", run=rid)
            got = c.results("thd")
            assert got["verdict"] is None and not got.get("ungraded"), (older, got["verdict"])
            c.set_analysis("thd", "as measured", regrade=True, run=rid)
            assert c.results("thd")["verdict"] is None, older
            c.set_analysis("thd", "as measured", regrade=False, run=rid)
            assert c.run_results(rid, "now")["verdict"] is None
            assert "\nverdict," not in c.run_csv(rid)
            text, out = _report_text(monkeypatch, c, rid)
            assert all(g.get("grade") not in ("pass", "fail", "marginal") for g in out.get("grades") or []), out.get("grades")
    finally:
        c.shutdown()
