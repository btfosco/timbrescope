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
    """A row with no figure behind its text (Where IMD reaches 1 %: "2.4 dBV"): graded as printed where its rounding
    can't reach the limit, not judged where it can."""
    r = sweep()
    cell = row_of("imd", r, "Where IMD reaches 1 %")[1]
    assert cell == "2.4 dBV"
    assert LM.grade_rules("imd", r, [rule("imd", "Where IMD reaches 1 %", mn=2.0)])[0]["state"] == "pass"
    assert LM.grade_rules("imd", r, [rule("imd", "Where IMD reaches 1 %", mn=3.0)])[0]["state"] == "fail"
    g = LM.grade_rules("imd", r, [rule("imd", "Where IMD reaches 1 %", mn=2.4)])[0]
    assert g["ok"] is None and set(g["unsure"]) == {"L", "R"}, g
    assert "within their rounding" in g["unsure"]["L"] and "so L is not judged" in g["unsure"]["L"]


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
    g = LM.grade_rules("imd", r, [rule("imd", "IMD", mx=-80.0)])[0]                            # cut: as Three-tone, no pass
    assert g["state"] == "fail" and g["values"]["L"] == pytest.approx(-78.0), g
    # an "at least" is held to the range's lower end, the end that can break it
    assert LM.grade_rules("imd", r, [rule("imd", "IMD", mn=-80.0)])[0]["state"] == "fail"
    assert LM.grade_rules("imd", r, [rule("imd", "IMD", mn=-82.0)])[0]["state"] == "pass"


def test_g2_a_sweeps_worst_imd_is_graded_by_the_most_it_can_be():
    r = sweep(L={"worst": -81.0, "worstMax": -78.0}, R={"worst": -81.0, "worstMax": -78.0})
    assert row_of("imd", r, "Worst IMD")[1].startswith("-81.0 dB (< -78.0 dB")
    assert LM.grade_rules("imd", r, [rule("imd", "Worst IMD", mx=-80.0)])[0]["state"] == "fail"
    assert LM.grade_rules("imd", r, [rule("imd", "Worst IMD", mx=-77.0)])[0]["state"] == "pass"


def test_g2_dac_a_reading_given_as_a_range():
    iv = {"value": -81.0, "interval": [-81.0, -78.0], "standing": {"word": "interval", "text": "between"}}
    r = dac(L=dict(iv), R=dict(iv))
    assert LM.grade_rules("thd", r, [rule("thd", NARROW, mx=-80.0)])[0]["state"] == "fail"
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
    assert set(why) == {"R"} and why["R"].startswith("R:") and "so R is not judged" in why["R"]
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
    assert p["line"]["limit"] == "limit not judged: R: THD+N has no figure on R, so R is not judged."
