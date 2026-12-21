"""What Noise & hum, Intermodulation and Readings over time say, held to what their tiles said before 0.12.0 and to
what is true of every run: each figure, unit, bound, sign, range, qualifier and reason a tile gave is given by the
presentation (on a card, in its Detail or in Every reading), and no sentence is false for a run that can show it. The
tiles' own tests, removed with them, come back here with the same cases. Then opening a saved run of these pages, which
reads nothing of its recording (the calls to the analysis and to the recording are counted), and a stored grade, which
is shown with the rule it was graded by."""
from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_present_pages import _cell, _fig, got_of, pres, rec  # noqa: E402

from app import present as PR  # noqa: E402
from app import present_pages as PP  # noqa: E402
from dac import names as NM  # noqa: E402


def present(r: dict, **got) -> dict:
    return PR.present(r["meas"], dict(got_of(r), **got))


def figs(p: dict) -> dict:
    return {f["id"]: f for f in p["figures"]}


def every_word(p: dict) -> str:
    out = [p["line"]["head"], p["line"]["text"], str(p.get("stopped") or "")] + [n["text"] for n in p["notices"]]
    for f in p["figures"]:
        out += [f["name"], f.get("hover") or ""] + [" ".join(str(x) for x in d) for d in f.get("detail") or []]
        for c in f["per"].values():
            out += [str(c.get(k) or "") for k in ("text", "unit", "alt", "where", "why")]
    for t in p.get("tables") or []:
        out += [t["title"], " ".join(t["head"])] + [" ".join(str(x) for x in r) for r in t["rows"]]
    return "\n".join(out)


# -- Noise & hum: the Display panel's units, an external gain, the detector, the weighting of each card -------------------

def test_the_noise_card_follows_the_display_units_each_with_the_same_level_beside_it():
    r = rec("an_noise")
    rms = r["results"]["channels"]["L"]["rms"]
    c = _cell(_fig(present(r, units="dBu"), "noise"), "L")
    assert c["unit"] == "dBu" and c["text"] == PP._m(rms + 2.2185, 1) and c["alt"] == f"{PP._m(rms, 3)} dBV"
    c = _cell(_fig(present(r, units="V"), "noise"), "L")
    assert c["unit"] in ("mV", "µV") and c["alt"].endswith(" dBV")
    c = _cell(_fig(present(r, units="W"), "noise"), "L")                       # the run's own 8 ohms
    assert c["unit"].endswith("W") and c["alt"].endswith(" dBW"), c
    r2 = copy.deepcopy(r)
    r2["results"]["loadOhms"] = None
    c = _cell(_fig(present(r2, units="W"), "noise"), "L")
    assert c["value"] is None and c["why"] == "the run named no load"
    assert _cell(_fig(present(r, units="dBV"), "noise"), "L")["alt"].endswith("V")      # dBV: its volts beside it


def test_the_quasi_peak_through_the_468_curve_in_dbu_is_dbqps_and_any_other_stays_dbu():
    r = rec("an_noise_qp")
    c = _cell(_fig(present(r, units="dBu"), "noise"), "L")
    assert c["unit"] == "dBqps", c
    r["results"]["weightingUser"] = True
    assert _cell(_fig(present(r, units="dBu"), "noise"), "L")["unit"] == "dBu"


def test_with_an_external_gain_the_noise_is_the_device_input_s_and_every_other_level_says_it_is_the_analyzer_s():
    r = rec("ax_noise_eg")
    p = pres("ax_noise_eg")
    F = figs(p)
    n = _cell(F["noise"], "L")
    rms = r["results"]["channels"]["L"]["rms"]
    assert n["text"] == PP._m(rms - 20.0, 1) and n["alt"].endswith("µV") and "analyzer" not in n["alt"], n
    assert F["noise"]["note"] == "Referred to the device's input"
    for fid in ("hum", "largestLine", "hiss"):
        assert F[fid]["note"] == "At the analyzer's inputs", F[fid]["name"]
    d = _cell(F["density:1000"], "L")                                          # the input's density, the output's beside it
    dn = r["results"]["channels"]["L"]["density"]
    assert d["value"] == dn["input"]["1000"] and d["alt"].endswith("nV/√Hz at the output") and "input-referred" in F["density:1000"]["name"]
    assert any(k == "Read at" and "analyzer's inputs" in v for k, v in F["snr"]["detail"])


def test_the_live_view_is_drawn_with_today_s_gain_and_units_as_a_run_kept_from_it():
    """Live listening reads with today's settings: its presentation takes today's external gain and units, as the run
    kept from it does (the controller's one rule, _drawn_with)."""
    from app.controller import Controller
    snap = {"noise": {"extGain": 20.0, "units": "dBu"}, "session": {"dut": "device", "load": 8.0}}
    fake = type("C", (), {"settings": snap})()
    got = Controller._drawn_with(fake, "noise", snap)
    assert got == {"extGain": 20.0, "units": "dBu", "dut": "device", "load": 8.0}


def test_an_average_detector_is_never_called_quasi_peak_and_a_fallback_rms_is_called_rms():
    p = pres("an_noise_qp")
    assert _cell(_fig(p, "hum"), "L")["why"].endswith("% of the noise, read RMS")       # (the share is an RMS one)
    r = rec("an_noise_qp")
    r["results"]["detector"] = "Average"
    p = present(r)
    assert "qpOther" not in figs(p) and "quasi-peak" not in every_word(p)
    assert _fig(p, "noise")["name"].endswith("average-responding")
    r = rec("an_noise_qp")
    for ch in r["results"]["channels"].values():
        ch["detected"] = None
    p = present(r)
    assert _fig(p, "noise")["name"] == "Noise, ITU-R 468, RMS" and "qpOther" not in figs(p)
    assert any(k == "Detector" and v.startswith("RMS: the quasi-peak") for k, v in _fig(p, "noise")["detail"])


def test_each_card_says_its_weighting_so_the_hum_never_looks_smaller_than_one_of_its_lines():
    r = rec("an_noise")
    r["results"]["weighting"] = "A"
    F = figs(present(r))
    assert F["hum"]["name"] == "Hum, every mains line, A-weighted" and F["largestLine"]["name"].endswith(", unweighted")
    assert F["hiss"]["name"].endswith("A-weighted")
    assert "unweighted" in next(t for t in pres("an_noise")["tables"] if t["id"] == "lines")["title"]
    assert _cell(F["largestLine"], "L")["why"].endswith("dB over the noise round it")


def test_what_the_noise_is_made_of_is_said_once_and_the_analyzer_s_margin_is_on_the_noise_card():
    p = pres("an_noise")
    F = figs(p)
    assert not _cell(F["noise"], "L").get("why") and "% of the noise" in _cell(F["hum"], "L")["why"]
    assert not F["ownMargin"]["card"] and F["snr"]["card"]
    r = rec("an_noise")
    r["own"] = {"what": "Noise", "unit": "dBV", "close": False, "same": False, "at": "2026-12-01",
                "channels": {"L": {"own": -118.0, "above": 27.9, "alone": None, "close": False, "same": False},
                             "R": {"own": -118.0, "above": 27.9, "alone": None, "close": False, "same": False}}}
    c = _cell(_fig(present(r), "noise"), "L")
    assert c["where"] == "+27.9 dB above the analyzer's own"


def test_the_hum_says_its_peak_to_peak_its_kind_or_why_it_has_none_and_the_mains_found():
    p = pres("an_noise")
    h = _fig(p, "hum")
    assert _cell(h, "L")["where"].endswith(" p-p")
    assert any(k == "What kind" for k, v in h["detail"])
    r = rec("an_noise")
    for ch in r["results"]["channels"].values():
        ch.update(hum=None, humShare=None, humKind=None, humCoarse=False, humLines=[], lines=[], biggestLine=None)
    h = _fig(present(r), "hum")
    assert ["Why none", "no multiple of the mains stands clear of the noise"] in h["detail"]


def test_the_plain_468_reading_stays_on_a_run_through_the_468_curve_and_the_user_s():
    r = rec("an_noise_qp")
    r["results"]["weightingUser"] = True
    r["results"]["weightingUserName"] = "Mic"
    assert "itu468" in figs(present(r))


def test_the_device_s_input_is_said_only_where_a_device_is_connected():
    r = rec("an_noise")
    assert any(k == "Input termination" for k, v in _fig(present(r, dut="device"), "noise")["detail"])
    assert not any(k == "Input termination" for k, v in _fig(present(r, dut="none"), "noise")["detail"])


def test_coarse_bins_give_no_hiss_and_its_card_never_calls_the_whole_noise_the_device_s_hiss():
    r = rec("an_noise")
    for ch in r["results"]["channels"].values():
        ch.update(hum=None, humCoarse=True)
    c = _cell(_fig(present(r), "hiss"), "L")
    assert c["value"] is None and "larger FFT" in c["why"]
    assert "own hiss" not in PP.CARD_TOPICS["card_noise_nohum"][1]


def test_the_largest_hum_line_with_no_line_clear_says_none_was_found_not_a_figure_from_noise():
    """Ported: tones2-27."""
    r = rec("an_noise")
    for ch in r["results"]["channels"].values():
        ch.update(biggestLine=None, humOther=None, humCoarse=False)
    c = _cell(_fig(present(r), "largestLine"), "L")
    assert c["value"] is None and c["why"] == "no mains line found" and "at 60 Hz" not in str(c.get("where"))


def test_other_peaks_leave_the_mains_lines_to_their_own_table_one_figure_a_column():
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "pages.js").read_text(encoding="utf-8")
    body = js[js.index("function spurs(page)"):js.index("// -- the film strip")]
    assert "/^mains ×/" in body and "· above noise floor, dB" in body and "' · +' + m(p.above" not in body


# -- Intermodulation: bounds with their sign, ranges, the products named, a sweep's ends -----------------------------------

def test_imd_orders_under_the_noise_each_say_their_own_bound_and_the_higher_orders_the_largest():
    """Ported: each order its own bound; the higher orders the largest bound, rounded outward."""
    r = rec("an_imd_smpte")
    for ch in r["results"]["channels"].values():
        if ch:
            ch.update(d2=None, d3=None, orders={k: None for k in ("2", "3", "4", "5")},
                      orderBounds={"2": -121.0, "3": -124.0, "4": -125.0, "5": -126.0})
    F = figs(present(r))
    assert _cell(F["d2"], "L")["text"] == "<−121.0" and _cell(F["d3"], "L")["text"] == "<−124.0"
    assert _cell(F["higher"], "L")["text"] == "<−125"


def test_the_largest_higher_order_found_says_a_larger_one_under_the_noise_beside_it():
    """Ported: order 4 read at -90, order 5 under -70.6: the largest found is 4, the others under -70 (never -71)."""
    r = rec("an_imd_smpte")
    for ch in r["results"]["channels"].values():
        if ch:
            ch.update(orders={"2": -60.0, "3": -70.0, "4": -90.0, "5": None}, orderBounds={"2": -120.0, "3": -120.0, "4": -120.0, "5": -70.6})
    c = _cell(_fig(present(r), "higher"), "L")
    assert c["where"] == "order 4, the largest found" and c["why"] == "the others <−70 dB"
    r["results"]["channels"]["L"]["noSignal"] = True
    assert _fig(present(r), "higher")["per"]["L"]["why"] == "no signal on this input"


def test_an_order_bound_rounds_outward_at_the_decimals_shown():
    """Ported: -80.06 shown to one decimal is <-80.0, never the stricter <-80.1."""
    r = rec("an_imd_smpte")
    for ch in r["results"]["channels"].values():
        if ch:
            ch.update(d2=None, orders={"2": None, "3": -90.0}, orderBounds={"2": -80.06, "3": -120.0})
    assert _cell(_fig(present(r), "d2"), "L")["text"] == "<−80.0"


def test_the_third_order_names_its_products_at_positive_frequencies_and_one_read_alone():
    """Ported: imd2-11."""
    r = rec("an_imd_ccif")
    for ch in r["results"]["channels"].values():
        for p in ch.get("products") or []:
            if p.get("order") == 3 and p["hz"] < 19000:
                p["hz"] = -abs(p["hz"])                  # (a product below zero, as the run lists it)
    c = _cell(_fig(present(r), "d3"), "L")
    assert c["where"] == "at 18 kHz and 21 kHz" and "−" not in c["where"]
    for ch in r["results"]["channels"].values():
        ch["products"] = [p for p in ch["products"] if not (p.get("order") == 3 and abs(p["hz"]) < 19000)]
    assert _cell(_fig(present(r), "d3"), "L")["where"] == "at 21 kHz, one product read"


def test_an_order_not_read_says_why_never_below_the_noise():
    """Ported: up to order 2 chosen; d2 left out for the pair."""
    r = rec("an_imd_ccif")
    r["results"]["maxOrder"] = 2
    for ch in r["results"]["channels"].values():
        ch.update(d3=None, orders=dict(ch.get("orders") or {}, **{"3": None}))
    c = _cell(_fig(present(r), "d3"), "L")
    assert c["why"] == "not read: up to order 2 chosen" and c["standing"] != "below the noise"
    r = rec("an_imd_ccif")
    for ch in r["results"]["channels"].values():
        ch.update(d2=None, orders=dict(ch.get("orders") or {}, **{"2": None}), products=[p for p in ch["products"] if p["order"] != 2])
    c = _cell(_fig(present(r), "d2"), "L")
    assert c["why"] == "not read for this pair"


def test_the_imd_card_says_am_only_where_it_was_read_so():
    """Ported."""
    r = rec("an_imd_smpte")
    for ch in r["results"]["channels"].values():
        ch["summing"] = "am"
    d = dict(_fig(present(r), "imd")["detail"])
    assert d["Products added"] == "AM only, each pair as a demodulator reads it"


def test_a_single_reading_with_products_under_the_noise_is_its_range_and_how_many():
    """Ported: imd2-8."""
    r = rec("an_imd_smpte")
    r["results"]["channels"]["L"].update(imd=-117.06, imdMax=-111.44, productsRead=24, productsSeen=12)
    c = _fig(present(r), "imd")["per"]["L"]
    assert c["text"] == "−117.1 to −111.4" and c["why"] == "12 of 24 products under the noise" and c["standing"] == "between"


def test_the_noise_power_ratio_is_given_to_the_decimals_its_bins_allow_and_a_filled_notch_is_more_than():
    """Ported: imd2-23; and a filled notch's ratio is "more than", a line called a line."""
    r = rec("an_imd_npr")
    for ch in r["results"]["channels"].values():
        ch["npr"] = 87.46
        ch["notches"] = [dict(x, npr=v, bins=b, nprAtLeast=False) for x, v, b in zip(ch["notches"], (87.46, 95.0, 99.0), (20, 70, 300))]
    assert _cell(_fig(present(r), "npr"), "L")["text"] == "87"
    for ch in r["results"]["channels"].values():
        ch["notches"][0]["bins"] = 300
    assert _cell(_fig(present(r), "npr"), "L")["text"] == "87.5"
    for alone in (True, False):
        for ch in r["results"]["channels"].values():
            ch["notches"][0].update(nprAtLeast=True, lineAlone=alone)
            ch.update(nprAtLeast=True)
        c = _cell(_fig(present(r), "npr"), "L")
        assert c["text"].startswith(">") and c["bound"] == ">" and c["why"] == ("a line" if alone else "a hum line") + " fills that notch"
    assert "quietest" not in PP.HELP["npr"][1] and "worst notch" in PP.CARD_TOPICS["card_npr"][1]


def test_a_noise_power_ratio_step_with_a_line_in_its_notch_is_an_upper_bound_never_measured():
    r = rec("an_imd_sweep")
    res = r["results"]
    for st in res["steps"]:
        for c in "LR":
            if st.get(c):
                st[c].update(imd=-40.0, imdAtMost=True, imdMax=None, notches=[{"hz": 1000.0, "npr": 40.0, "nprAtLeast": True, "lineAlone": False}])
    p = present(r)
    last = _cell(_fig(p, "last"), "L")
    assert last["text"] == "<−40.0" and last["bound"] == "<" and last["standing"] == "a bound" and "hum line" in last["why"]
    steps = next(t for t in p["tables"] if t["id"] == "steps")
    assert all(row[1].startswith("<") for row in steps["rows"])


def test_a_sweep_s_worst_gives_the_bound_of_its_steps_below_the_noise_and_a_range_above():
    """Ported."""
    r = rec("an_imd_sweep")
    res = r["results"]
    res["channels"]["L"].update(worst=None, best=None, unseenBound=-66.0, worstMax=-66.0)
    res["channels"]["R"].update(worst=-93.4, best=-93.4, unseenBound=-66.0, worstMax=-66.0)
    F = figs(present(r))
    assert _cell(F["worst"], "L")["text"] == "<−66.0"
    assert _cell(F["worst"], "R")["text"] == "−93.4 to −66.0" and _cell(F["worst"], "R")["standing"] == "between"
    res["channels"]["L"].update(worst=-80.0, worstMax=-76.04, best=None, bestUnder=-100.04, unseenBound=None)
    c = _cell(figs(present(r))["best"], "L")
    assert c["text"] == "<−100.0" and c["why"] == "some products under the noise"


def test_a_missing_multitone_step_keeps_the_known_bound_and_its_reason():
    """Ported: gate-b13-n1, a sweep's worst not given at some steps."""
    r = rec("an_imd_sweep")
    for ch in r["results"]["channels"].values():
        ch.update(worst=None, best=None, bestUnder=None, worstMax=None, unseenBound=None, worstSeen=-60.4, notGivenSteps=4,
                  notGivenWhy="humOnTone", levelAt1pct=None, levelAt1pctWhy="notGiven")
    F = figs(present(r))
    w = _cell(F["worst"], "L")
    # (the worst may be the figure itself: "≥", rounded down, never ">")
    assert w["text"] == "≥−60.4" and w["bound"] == "≥" and w["why"] == "not given at 4 steps: a hum line on or beside a tone's bin"
    assert _cell(F["best"], "L")["why"] == "not given at 4 steps: a hum line on or beside a tone's bin"
    assert _cell(F["at1pct"], "L")["why"] == "not read: not given at a step it may lie at"
    assert "below the noise" not in every_word(present(r))


def test_a_clipped_last_step_leaves_the_good_steps_before_it_standing():
    r = rec("an_imd_sweep")
    r["results"]["overloaded"] = True
    r["results"]["steps"][-1]["overloaded"] = True
    F = figs(present(r))
    assert _cell(F["best"], "L")["value"] is not None and _cell(F["best"], "L")["standing"] == "measured"
    assert _cell(F["last"], "L")["standing"] == "clipped"
    w = _cell(F["worst"], "L")
    assert w["value"] is not None and (w["standing"] == "clipped") == (w.get("row") == len(r["results"]["steps"]) - 1)


def test_a_sweep_stopped_by_hand_says_so_and_its_check_names_it():
    r = rec("an_imd_sweep")
    r["results"]["stopped"] = "cancelled during step 4 of 6"
    r["results"]["checks"] = list(r["results"].get("checks") or []) + [{"level": "warn", "text": "cancelled during step 4 of 6"}]
    p = present(r)
    assert p["stopped"] == "cancelled during step 4 of 6; the steps so far are saved" and p["line"]["head"] == "Stopped before its end"
    assert any(x["name"] == "IMD sweep ran to its end" and x["labelWord"] == "not checked" for x in p["checkTable"]["run"])


def test_the_one_percent_output_is_in_the_drive_s_unit_and_its_two_ends_never_alike():
    r = rec("an_imd_sweep")
    r["results"]["drive"] = {"unit": "V"}
    lo = {"dbv": 2.41, "volts": 1.32, "watts": 0.22}
    hi = {"dbv": 2.44, "volts": 1.324, "watts": 0.221}
    for ch in r["results"]["channels"].values():
        ch.update(levelAt1pct={"between": [lo, hi]})
    c = _cell(_fig(present(r), "at1pct"), "L")
    # (the closing patch: the ends told apart with the figures it takes, the unit said with them, for V, W and dBV)
    assert c["text"] == "1.320 to 1.324 V", c                  # (its unit in its text: a range has no value of its own)
    # (two decimals where one would make both ends alike; each level signed since 0.18.1, app.figs)
    assert c["alt"] == "+2.41 to +2.44 dBV"
    r["results"]["drive"] = {"unit": "W"}
    c = _cell(_fig(present(r), "at1pct"), "L")
    assert c["text"] == "220 to 221 mW", c
    r["results"]["drive"] = {}
    for ch in r["results"]["channels"].values():
        ch.update(levelAt1pct={"between": [{"dbv": 2.41}, {"dbv": 2.414}]})
    assert _cell(_fig(present(r), "at1pct"), "L")["text"] == "+2.410 to +2.414 dBV"      # (each level signed: app.figs)
    r["results"]["drive"] = {"unit": "W"}
    for ch in r["results"]["channels"].values():
        ch.update(levelAt1pct={"dbv": 2.4, "volts": 1.32, "watts": 0.218, "refined": True})
    c = _cell(_fig(present(r), "at1pct"), "L")
    assert c["unit"] == "mW" and c["text"] == "218" and c["alt"] == "+2.4 dBV"


def test_the_multitone_figures_the_tiles_gave_are_all_given():
    r = rec("an_imd_multitone")
    p = present(r)
    F = figs(p)
    for fid in ("noiseOff", "td", "gain1k", "xtalk", "snr", "flatMin", "flatMax", "noiseWith"):
        assert fid in F, fid
    assert ["Crest factor", f"{PP._m(r['results']['crestDb'], 1)} dB as played"] in F["level"]["detail"]


def test_a_multitone_not_given_says_why_and_its_check_s_reason_is_true_of_either_cause():
    r = rec("an_imd_multitone")
    for ch in r["results"]["channels"].values():
        ch["imdNotGiven"] = "humLeft"
    c = _cell(_fig(present(r), "imd"), "L")
    assert c["why"] == "not given: a hum line left in, the hum left out"
    words = NM.REASONS["not-given"]
    assert "some steps" not in str(words) and "left in" in str(words)


def test_the_dim_card_has_its_own_topic_and_says_its_largest_product_or_no_signal():
    """Ported: a DIM run with no signal says so, never all below the noise."""
    r = rec("ax_imd_dim")
    p = present(r)
    f = _fig(p, "dimSeen")
    assert f["topic"] == "card_imd_dim" and "two tones" not in PP.CARD_TOPICS["card_imd_dim"][1]
    assert _cell(f, "L")["where"].startswith("largest ")
    assert dict(_fig(p, "imd")["detail"])["Signal"].startswith("a 3.15 kHz square wave")
    for ch in r["results"]["channels"].values():
        ch.update(noSignal=True, products=[dict(x, dbc=None) for x in ch.get("products") or []])
    c = _cell(_fig(present(r), "dimSeen"), "L")
    assert c["why"] == "no signal on this input"


def test_both_inputs_unheard_are_named_in_the_one_notice():
    r = rec("an_imd_smpte")
    r["results"]["checks"] = [{"level": "bad", "text": "IN L: none of the signal played is on this input."},
                              {"level": "bad", "text": "IN R: none of the signal played is on this input."}]
    n = [x for x in present(r)["notices"] if x["cause"] == "imd.unheard"]
    assert len(n) == 1 and "IN L and IN R" in n[0]["text"] and "leads to IN L and IN R" in n[0]["text"], n


def test_the_multitone_s_bins_are_never_said_an_odd_number_apart():
    assert "odd number of bins" not in NM.INFO["imdbins"]


# -- Readings over time: by hand, said once ----------------------------------------------------------------------------------

def test_a_run_by_hand_says_what_was_stepped_and_each_reading_by_its_label():
    p = pres("ax_trend_hand")
    F = figs(p)
    assert F["levelRange"]["card"] and not F["levelDrift"]["card"] and not F["levelSpan"]["card"]
    assert ["Against", "volume, o'clock"] in F["levelRange"]["detail"]
    assert _cell(F["thdnMax"], "L")["where"] in ("at 8", "at 10", "at 12")
    d = dict(F["points"]["detail"])
    assert d == {"Taken": "by hand, each when asked", "Against": "volume, o'clock"}
    w = every_word(p)
    assert "time set" not in w and "Every: block" not in w and "0:03" not in w


def test_a_run_by_hand_stopped_after_one_reading_says_one_reading():
    r = rec("ax_trend_hand")
    r["results"].update(stopped="cancelled", points=1)
    assert PP.stopped_words("trend", r["results"]) == "after 1 reading by hand; the readings so far are saved"
    assert NM.ANALOGUE["trend.stopped"][1] == "Ran to its end" and "time set" not in NM.INFO["trendstop"].split(":")[0]


def test_a_run_stopped_early_says_so_once():
    p = pres("an_trend_stopped")
    row = next(x for x in p["checkTable"]["run"] if x["name"] == "Ran to its end")
    assert "stopped" not in str(row.get("whyWords") or "").lower() and p["stopped"]
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "graph.js").read_text(encoding="utf-8")
    trend = js[js.index("M.title = { level: 'Level'"):][:900]
    assert "stopped early" not in trend


def test_the_trend_s_frequency_card_gives_each_channel_its_own_unit_and_none_where_none_played():
    """Ported."""
    r = rec("an_trend")
    R = r["results"]["channels"]["R"]
    R["hz"] = dict(r["results"]["channels"]["L"]["hz"], mean=997.413, span=0.5)
    c = _fig(present(r), "hz")["per"]["R"]
    assert c["text"] == "997.413 Hz"           # (never kHz; the pair at the finer of its two places, app.figs)


# -- a DAC run: one count, one scheme of names, what a reading sums, a range a range, said once -----------------------------

def test_the_readings_not_judged_are_one_count_on_the_flags_in_the_notice_and_in_the_checks():
    p = pres("dx_noise")
    n = next(x for x in p["notices"] if x.get("cause") == "characterisation")["count"]
    assert p["flags"][0]["text"].startswith(f"{n} readings of the record not judged")
    row = next(x for x in p["checkTable"]["run"] if x.get("family") == "own")
    assert row["count"]["by"]["not judged"] == n
    assert len([x for x in row["evidence"]["rows"] if x[2] == "not judged"]) == n
    # (one definition: each reading of the record marked not judged, the mains lines' among them, as Every reading
    # counts it)
    rows = [r for sec in p["record"] for r in sec["rows"] if not str(r[0]).startswith(" ") and any("not judged" in str(x) for x in r[1:])]
    assert n == len(rows) and any(str(r[0]).startswith("Power-line product at 120 Hz") for r in rows)
    shared = [x for x in p.get("recordShared") or [] if "not judged" in x["text"]]
    assert all(x["count"] == n for x in shared)


def test_a_dac_s_idle_noise_card_carries_its_margin_and_no_card_repeats_it():
    p = pres("dc_noise")
    F = figs(p)
    assert not F["#ownMargin"]["card"] and F["idleNoiseZeroCodes"]["card"]
    cards = [f for f in p["figures"] if f["card"]]
    # (no card repeats another: never the same figures with the same reason; two readings at one margin over the
    # analyzer's own say it in the one wording, "only 4.5 dB clear of the analyzer's own", each of its own figures)
    said = [(tuple(sorted((c, x.get("text")) for c, x in f["per"].items())), (f.get("said") or {}).get("reason")) for f in cards]
    assert len(set(said)) == len(said)
    # (0.39.0: a card the analyzer limits says its margin in one wording beside the bound's direction, the margin to
    # a tenth: the old "only 4.5 dB clear of the analyzer's own" check found nothing to check and went)
    # (0.39.0, A15: a card limited by the analyzer says which way the DAC's own lies, one thing, its margin in its Detail)
    lim = [f for f in cards if f.get("standing") == "limited by the analyzer"]
    assert lim and all(re.fullmatch(r"DAC's own ≤ this, only \d+\.\d dB clear", str((f.get("said") or {}).get("reason"))) for f in lim), lim
    assert all(c.get("bound") == "<" for f in lim for c in f["per"].values()), lim       # (the direction from the reading's own bound)


def test_a_dac_s_lines_take_the_mains_the_run_read_and_a_range_in_the_table_as_on_its_card():
    r = rec("dc_noise")
    t = next(x for x in pres("dc_noise", r)["tables"] if x["id"] == "lines")
    assert any("(" in c and " to " in c for row in t["rows"] for c in row[2:4]), t["rows"]
    for p in r["results"]["dac"]["results"]:
        rc = (p.get("record") or {}).get("powerLine") or p.get("record") or {}
        if rc.get("mainsHz"):
            rc["mainsHz"] = 50.0
        for x in p.get("readings") or []:
            if str(x.get("key")).startswith("powerLine:"):
                x["label"] = "Power-line product"
    t = next(x for x in pres("dc_noise", r)["tables"] if x["id"] == "lines")
    assert [row[1] for row in t["rows"]][:2] == ["50.0 Hz", "100.0 Hz"], t["rows"]


def test_the_dac_s_cards_name_each_method_and_pair_by_its_tones():
    p = pres("dc_imd")
    names = [f["name"] for f in p["figures"] if f["card"]]
    assert "Difference-frequency distortion, 18 and 20 kHz" in names and "Modulation distortion, 41 Hz and 7.993 kHz" in names
    assert all(n.startswith("Products, ") for n in names if "products" in n.lower())


def test_difference_frequency_distortion_says_what_it_sums_and_marks_those_bands():
    p = pres("dc_imd")
    f = _fig(p, "diffFreq")
    assert f["table"] == "bands" and dict(f["detail"])["Sums"].startswith("the level in 500 Hz bands at 2, 16 and 22 kHz")
    assert "2, 16 and 22 kHz" in PP.DAC_HELP["diffFreq"][1] and "neighbours" not in PP.CARD_TOPICS["card_dac_diff"][1]
    bands = next(t for t in p["tables"] if t["id"] == "bands")
    assert [r[0] for r in bands["rows"]] == ["Near 2 kHz", "Near 16 kHz", "Near 22 kHz"]
    m = _fig(p, "modDist")
    assert m["table"] is None and dict(m["detail"])["Sums"].startswith("the level in 40 Hz bands")


def test_a_bound_s_card_says_in_plain_words_what_its_figure_is_with_its_sign():
    p = pres("dx_imd")
    seen = 0
    for f in p["figures"]:
        if f["card"] and any((c or {}).get("bound") for c in f["per"].values()):
            said = f.get("said") or {}
            assert said.get("words") == "below noise floor" or said.get("reason"), (f["name"], said)
            seen += 1
    assert seen
    assert PR.STANDING_WORDS("a bound", None, ">", False) == "at least this" and PR.STANDING_WORDS("a bound", None, "<", False) == "at most this"


def test_readings_over_time_on_a_dac_say_what_every_reading_shares_once():
    p = pres("dx_trend")
    rec_rows = [r for s in p["record"] for r in s["rows"]]
    assert sum(1 for r in rec_rows if str(r[0]).startswith("Signal")) <= 1
    assert sum(1 for r in rec_rows if str(r[0]).startswith("Level figures")) <= 1
    assert any(str(r[0]).strip() == "true peak" for r in rec_rows)
    words = " ".join(str(w) for k in p["checks"] for w in ((k.get("evidence") or {}).get("words") or []))
    assert "−6 dBFS, −6 dBFS" not in words


# -- opening a saved run reads nothing of its recording --------------------------------------------------------------------

@pytest.fixture
def opened(tmp_path):
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("Saved runs", {"dut": "none"})
    path = Path(c.session.path)
    pj = json.loads((path / "project.json").read_text(encoding="utf-8"))
    ids = {}
    for i, name in enumerate(("an_noise", "dc_imd", "dc_noise", "an_trend"), start=1):
        r = copy.deepcopy(rec(name))
        rid = f"r{i:04d}"
        r["id"] = rid
        (path / "runs" / f"{rid}.json").write_text(json.dumps(r), encoding="utf-8")
        pj["runs"].append({"id": rid, "meas": r["meas"], "created": r["created"], "summary": "", "verdict": None,
                           "appVersion": r.get("appVersion")})
        ids[name] = rid
    pj["runCount"] = len(ids)
    (path / "project.json").write_text(json.dumps(pj), encoding="utf-8")
    c.close_project()
    c.open_project(str(path))
    yield c, ids
    c.shutdown()


def _count(c, monkeypatch):
    from app import engine as E
    calls = {"analyse": 0, "raw": 0}

    def analyse(*a, **k):
        calls["analyse"] += 1
        raise AssertionError("analysed")

    def raw(*a, **k):
        calls["raw"] += 1
        raise KeyError("no recording read")
    for m in list(E.ANALYSE):
        monkeypatch.setitem(E.ANALYSE, m, analyse)
    monkeypatch.setattr(c.session, "raw", raw)
    return calls


def test_opening_reads_nothing_of_a_recording_on_another_axis_an_older_run_or_a_dac_s_intermodulation(opened, monkeypatch):
    c, ids = opened
    c.patch_settings({"noise": {"fscale": "Linear"}})
    calls = _count(c, monkeypatch)
    for name, rid in ids.items():
        got = c.open_run(rid)
        assert got["analysis"] == "as measured" and got["drawnAgain"] is False, name
        assert got["results"] == c.session.run_record(rid)["results"], name
    # an older run that kept no axis at all
    path = Path(c.session.path) / "runs" / f"{ids['an_noise']}.json"
    r = json.loads(path.read_text(encoding="utf-8"))
    r["settings"]["noise"].pop("fscale", None)
    path.write_text(json.dumps(r), encoding="utf-8")
    c.open_run(ids["an_noise"])
    c.results("noise")
    assert calls == {"analyse": 0, "raw": 0}, calls


def test_an_overlay_as_measured_of_a_run_with_no_results_reads_nothing_and_says_so(opened, monkeypatch):
    c, ids = opened
    path = Path(c.session.path) / "runs" / f"{ids['an_trend']}.json"
    r = json.loads(path.read_text(encoding="utf-8"))
    r["results"] = None
    path.write_text(json.dumps(r), encoding="utf-8")
    calls = _count(c, monkeypatch)
    got = c.run_results(ids["an_trend"], "measured")
    assert got["results"] is None and got["noResults"] is True
    shown = c.open_run(ids["an_trend"])
    assert shown["noResults"] is True and shown["results"] is None
    assert calls == {"analyse": 0, "raw": 0}, calls


def test_a_run_opened_on_a_page_listened_to_live_is_what_is_on_show(opened):
    c, ids = opened
    stopped = []
    c.live = type("Live", (), {"meas": "noise", "stop": lambda self: stopped.append(1), "error": None, "latest": None, "blocks": []})()
    got = c.open_run(ids["an_noise"])
    assert c.live is None and stopped == [1] and got["runId"] == ids["an_noise"] and c.frozen is None


def test_the_window_draws_no_other_run_s_presentation_and_says_a_run_kept_no_results():
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js").joinpath("present.js").read_text(encoding="utf-8")
    assert "if (r && cur && r.runId && r.runId !== cur) return null;" in js and "saved no results.</b>" in js
    main = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js").joinpath("main.js").read_text(encoding="utf-8")
    assert "r.results || (r.noResults && r.runId) ? r : null" in main


# -- a stored grade with the rule it was graded by -------------------------------------------------------------------------

def test_a_stored_grade_carries_its_rule_and_the_line_says_it():
    r = rec("an_noise")
    rms = r["results"]["channels"]["L"]["rms"]
    v = {"metric": "S/N against −6.02 dBV", "limit": 115.0, "values": {"L": 90.0, "R": 90.0}, "pass": False,
         "perChannel": {"L": False, "R": False}, "atLeast": True, "limitsOn": True}
    r["results"]["grade"] = "S/N against the reference"
    p = PR.present("noise", dict(got_of(r), verdict=v), "as measured", {"on": True})
    assert p["grade"]["rule"] == "S/N against −6.02 dBV, at least 115.0 dB" and p["gradeFigure"] == "snr"
    assert p["grade"]["figure"] == "snr" and "at least 115.0 dB" in p["line"]["limit"]
    v2 = {"metric": "Noise", "limit": -100.0, "values": {"L": rms}, "pass": rms <= -100.0, "perChannel": {"L": rms <= -100.0}, "limitsOn": True}
    assert PR.rule_words("noise", v2) == "Noise, at most −100.0 dBV"


def test_a_run_graded_by_another_rule_keeps_its_grade_when_the_limits_move(opened):
    c, ids = opened
    rid = ids["an_noise"]
    path = Path(c.session.path) / "runs" / f"{rid}.json"
    r = json.loads(path.read_text(encoding="utf-8"))
    kept = {"metric": "S/N against 0 dBV", "limit": 115.0, "values": {"L": 90.1, "R": 90.1}, "pass": False,
            "perChannel": {"L": False, "R": False}, "atLeast": True, "limitsOn": True}
    r["verdict"] = kept
    r["results"]["grade"] = "S/N against the reference"
    r["settings"]["noise"]["grade"] = "S/N against the reference"
    r["settings"]["limits"] = dict(c.settings["limits"], on=True, noise=115.0)
    path.write_text(json.dumps(r), encoding="utf-8")
    c.patch_settings({"limits": {"on": True, "noise": -60.0}, "noise": {"grade": "Level"}})
    got = c.open_run(rid)
    assert got["verdict"]["metric"] == "S/N against 0 dBV" and got["verdict"]["pass"] is False and got["gradedNow"] is False
    assert got["present"]["grade"]["rule"].startswith("S/N against 0 dBV, at least 115.0")


def test_the_window_shows_a_grade_with_its_rule_and_never_beside_another_rule_s_limit():
    root = Path(__file__).resolve().parents[1] / "app" / "ui" / "js"
    present_js = root.joinpath("present.js").read_text(encoding="utf-8")
    assert "Limit check: ${escNb(p.grade.rule)}" in present_js and "data-tip=\"${esc(rule)}\"" in present_js
    pages_js = root.joinpath("pages.js").read_text(encoding="utf-8")
    assert "const ownPass = sameRule ? ownPass0 : null;" in pages_js and "graded by another rule" in pages_js


# -- the closing patch --------------------------------------------------------------------------------------------------

def test_with_an_external_gain_the_grade_s_rule_and_the_device_alone_say_where_they_were_read():
    r = rec("ax_noise_eg")
    v = {"metric": "Noise", "limit": -100.0, "values": {"L": -90.1}, "pass": False, "perChannel": {"L": False}, "limitsOn": True}
    p = PR.present("noise", dict(got_of(r), verdict=v), "as measured", {"on": True})
    assert p["grade"]["rule"] == "Noise, at most −100.0 dBV, at the analyzer's inputs"
    r["own"] = {"what": "Noise", "unit": "dBV", "close": False, "same": False,
                "channels": {"L": {"own": -116.8, "above": 26.7, "alone": -90.2, "close": False, "same": False}}}
    d = dict(_fig(present(r), "noise")["detail"])["Against the analyzer's own"]
    assert "the device alone −90.2 dBV at the analyzer's inputs" in d, d


def test_a_dac_s_two_digital_zeros_are_each_named_for_what_they_are():
    p = pres("dc_noise")
    names = [r[0] for sec in p["record"] for r in sec["rows"] if str(r[0]).startswith("Signal ")]
    assert "Signal digital zero, dither alone" in names and "Signal all-zero codes" in names and len(set(names)) == len(names)
    codes = next(r for sec in p["record"] for r in sec["rows"] if r[0] == "Signal all-zero codes")
    assert codes[1].startswith("all-zero codes,") and "no dither" in codes[1]
    assert "digital digital" not in json.dumps(p, ensure_ascii=False)


def test_a_bound_on_the_graph_rounds_away_from_what_it_bounds():
    """A notch a line fills is "more than": 87.46 dB is >87.4, never >87.5; a product under a floor of −80.6 dBc is
    <−80, never <−81 (the markers and popups' rounding alone)."""
    import subprocess
    root = Path(__file__).resolve().parents[1] / "app" / "ui" / "js"
    core = root.joinpath("core.js").read_text(encoding="utf-8")
    fn = core[core.index("QA.roundOut = "):].split("\n", 1)[0]
    out = subprocess.run(["node", "-e", "const QA = {}; " + fn + " console.log(JSON.stringify([QA.roundOut(87.46, 1, false), QA.roundOut(-80.6, 0, true), QA.roundOut(87.46, 0, false)]))"],
                         capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [87.4, -80, 87]
    graph = root.joinpath("graph.js").read_text(encoding="utf-8")
    # (0.52.0) a pair's product under the noise: below the level it would be seen at (QA.productBound), rounded up
    assert "QA.roundOut(b, 0, true)" in graph and "b = QA.productBound(p)" in graph and "QA.roundOut(C[c].notches[k].npr, dp, false)" in graph
    assert "x.nprAtLeast ? '>' + m(QA.roundOut(x.npr, 0, false), 0)" in graph


def test_an_other_limit_s_grade_is_beside_it_only_for_the_whole_same_rule():
    js = (Path(__file__).resolve().parents[1] / "app" / "ui" / "js" / "pages.js").read_text(encoding="utf-8")
    body = js[js.index("function moreLimits(page)"):js.index("const mine = all.filter")]
    assert "const g = whole ? g0 : null;" in body and "num0(g0.max) === num0(rule.max)" in body and "graded by another rule: " in body
    assert "const g = graded[k] && graded[k].reading === rule.reading ? graded[k] : null;" not in body
