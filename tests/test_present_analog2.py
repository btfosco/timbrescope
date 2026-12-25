"""Square & triangle, Maximum output, Switching transients, the Signal generator and Wow & flutter drawn from their run's
presentation (app/present_analog2.py): their cards each a reading the run stored, to the decimals the page's tiles gave
it, with its bound and its unit; every other reading in "Every reading", a maximum search's levels and frequencies as
rows; their checks named, hovered and explained, each in the word the run stored; their notices one a cause, with the
one thing that helps; nothing the old tiles said lost; a saved run opened without its recording read; and every
sentence true of each run that can show it (one channel, a clipped input, a bound, no pop, no tone, a limit failed, a
search stopped short, a run saved by an earlier version, a record with an empty result). The fixtures are runs saved by
0.14.0 on the simulated analyzer (tests/fixtures/present/make_analog2_fixtures.py)."""
from __future__ import annotations

import copy
import gzip
import json
import re
from pathlib import Path

import pytest

from app import present as PR
from app import present_analog2 as A2
from dac import names as NM

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "tests" / "fixtures" / "present"
HELP = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))["topics"]
ALL = tuple(sorted(p.name[len("analog2_"):-len(".json.gz")] for p in HERE.glob("analog2_*.json.gz")))
FULL = tuple(n for n in ALL if not n.startswith("ae_"))           # (the records that keep a result)


def rec(name: str) -> dict:
    with gzip.open(HERE / f"analog2_{name}.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def got_of(r: dict, **extra) -> dict:
    return dict({"results": r["results"], "verdict": r.get("verdict"), "runId": r.get("id") or "r0001", "created": r.get("created"),
                 "appVersion": r.get("appVersion")}, **extra)


def pres(name: str, r: dict = None, limits: dict = None) -> dict:
    r = r or rec(name)
    return PR.present(r["meas"], got_of(r), "as measured", limits if limits is not None else {"on": True})


def fig(p: dict, fid: str) -> dict:
    return next(f for f in p["figures"] if f["id"] == fid)


def cells(f: dict) -> dict:
    """Each channel's cell, a figure both share under each."""
    per = f["per"]
    return {"L": per.get("L") or per.get("LR"), "R": per.get("R") or per.get("LR")} if "LR" in per or "L" in per else per


def sg(v: float, dp: int) -> str:
    """A figure with its sign as these pages write it: +8.909, −10.00, and no sign on a zero."""
    s = f"{v:+.{dp}f}"
    return s[1:] if float(s) == 0 else s.replace("-", "−")


def text(c: dict) -> str:
    return str(c.get("text")) + ((" " + c["unit"]) if c.get("unit") and c.get("text") != "—" else "")


def _words(p: dict):
    out = [n["text"] for n in p["notices"]] + [n["head"] for n in p["notices"]] + [f["text"] for f in p["flags"]]
    out += [p["line"]["head"], p["line"]["text"], p.get("stopped") or ""]
    for f in p["figures"]:
        out += [f["name"], f.get("hover") or "", (f.get("said") or {}).get("reason") or "", f.get("note") or ""]
        out += [str((c or {}).get(k) or "") for c in f["per"].values() for k in ("text", "why", "where", "alt")]
        out += [str(x) for d in f.get("detail") or [] for x in d]
    for r in p["checkTable"]["run"] + p["checkTable"]["tone"]:
        out += [r["name"], r.get("cell") or "", r.get("whyWords") or "", r.get("do") or "", r.get("hover") or ""]
    for t in p.get("tables") or []:
        out += [t["title"], t.get("note") or "", t.get("empty") or ""] + [str(h) for h in t["head"]] + [str(c) for row in t["rows"] for c in row]
    return [w for w in out if w]


def test_the_fixtures_are_there_and_were_saved_by_0_14_0():
    for page in A2.PAGES:
        assert any(rec(n)["meas"] == page for n in ALL), page
    assert len(ALL) >= 45
    assert all(rec(n).get("appVersion") == ("0.8.0" if n.startswith("ao_") else "0.14.0") for n in ALL)


# -- what each page is --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", FULL)
def test_each_page_presents_in_its_own_words_with_no_code_clause_or_file(name):
    p = pres(name)
    assert p["kind"] == "tables" and p["source"] == "analogue" and p["measurement"] in A2.PAGES
    for f in p["figures"]:
        for c in f["per"].values():
            assert c.get("standing") in PR.STANDINGS + (None,), (f["id"], c)
    bad = [w for w in _words(p) if re.search(r"\b[KXS]\d{1,2}\b|\(\d+\.\d+(?:\.\d+)?\)|\.wav\b|−0\.0+\b(?![\d.])|\bNone\b|\bnan\b|…|"
                                              r"\b(?:wave|maxout|pop|wf|gen)\.[a-z_]+|\bkeys?:", w)]
    assert bad == [], (name, bad[:6])
    gone = {x["id"] for x in p["missing"]}
    cards = [f for f in p["figures"] if f["card"] and f["id"] not in gone]
    assert len([f for f in p["figures"] if f["card"]]) <= 4, [f["id"] for f in p["figures"] if f["card"]]
    assert len({f["name"] for f in p["figures"]}) == len(p["figures"]), [f["name"] for f in p["figures"]]
    assert len({f["id"] for f in p["figures"]}) == len(p["figures"])
    for f in cards:
        assert f.get("hover") and len(f["hover"].split()) <= NM.HOVER_MAX, (f["id"], f.get("hover"))
        assert f.get("topic") in HELP, (f["id"], f.get("topic"))
        reason = (f.get("said") or {}).get("reason") or ""
        assert len(reason.split()) <= PR.CARD_WORDS + 1, (f["id"], reason)


@pytest.mark.parametrize("name", FULL)
def test_every_figure_and_check_has_a_hover_line_and_an_i_written_for_it(name):
    p = pres(name)
    for f in p["figures"]:
        assert f.get("hover") and len(f["hover"].split()) <= NM.HOVER_MAX, (name, f["id"])
        assert f.get("topic") in HELP and 1 <= len(re.findall(r"[.!?](?:\s|$)", HELP[f["topic"]]["paras"][0])) <= 3, (name, f["id"], f.get("topic"))
    for r in p["checkTable"]["run"] + p["checkTable"]["tone"]:
        assert r["hover"] and len(r["hover"].split()) <= NM.HOVER_MAX, (name, r["name"])
        assert r["topic"] in HELP and HELP[r["topic"]]["title"] == r["name"], (name, r["name"], r["topic"])
        if r["label"] not in ("confirmed", "noted", "none"):
            assert r.get("whyWords") or r.get("cell"), (name, r["name"])     # a reason for every verdict not confirmed


def test_the_guide_holds_each_card_topic_as_the_module_says_it():
    for k, v in A2.card_topics().items():
        assert HELP.get(k) == v, k
        assert 2 <= len(re.findall(r"[.!?](?:\s|$)", v["paras"][0])) <= 3, k
    for k, v in NM.check_topics().items():
        assert HELP.get(k) == v, k


@pytest.mark.parametrize("name", FULL)
def test_presenting_a_run_changes_nothing_it_stored(name):
    r = rec(name)
    before = json.dumps(r, sort_keys=True)
    pres(name, r)
    assert json.dumps(r, sort_keys=True) == before


# -- rule 1: everything the old tiles said, on the page with the same figure, bound, sign and unit -----------------------------

def test_square_figures_as_the_tiles_gave_them():
    r = rec("an_wave_square")
    p = pres("an_wave_square", r)
    C = r["results"]["channels"]
    st = r["results"]["stimulus"]
    for c in "LR":
        x = C[c]
        assert text(cells(fig(p, "overshoot"))[c]) == f"{x['overshootPct']:.2f} %"
        assert cells(fig(p, "overshoot"))[c]["alt"] == f"undershoot {x['undershootPct']:.2f} %"
        assert text(cells(fig(p, "rise"))[c]) == f"{x['riseUs']:.2f} µs" and cells(fig(p, "rise"))[c]["alt"] == f"fall {x['fallUs']:.2f} µs"
        assert text(cells(fig(p, "tilt"))[c]) == f"{x['tiltPct']:.2f} %"
        assert cells(fig(p, "tilt"))[c]["alt"] == f"corner ≈ {x['lfCornerHz']:.{2 if x['lfCornerHz'] < 10 else 1}f} Hz"
        ring = cells(fig(p, "ring"))[c]
        # (none found: not "measured" with a dash, a bound on its size; its settling to the decimal Every reading gives it)
        assert x["ringKhz"] is None and ring["text"] == "—" and ring["standing"] == "a bound"
        assert ring["why"] == "no ringing over 0.5 % of the step" and ring["alt"] == f"settles in {x['settleUs']:.1f} µs"
        assert text(cells(fig(p, "settle"))[c]) == f"{x['settleUs']:.1f} µs"
        assert text(cells(fig(p, "slew"))[c]) == f"{x['slewVus']:.3f} V/µs"
        assert cells(fig(p, "slew"))[c]["alt"] == f"up {x['slewRiseVus']:.3f} · down {x['slewFallVus']:.3f}"
        assert text(cells(fig(p, "gain"))[c]) == ("+" if x["gainDb"] > 0 else "") + f"{x['gainDb']:.2f} dB".replace("-", "−")
    # the stimulus's own edge: one value wherever the page says it (the card's note, the Detail, Every reading)
    edge = f"{st['riseUs']:.2f} µs"
    assert fig(p, "rise")["note"].startswith(f"The stimulus's own rise time is {edge}")
    assert text(fig(p, "stim:riseUs")["per"]["LR"]) == edge
    assert edge in dict(fig(p, "rise")["detail"])["The stimulus's own"] and edge in dict(fig(p, "overshoot")["detail"])["The edge"]
    # no ringing found: no card for it; the slew rate takes its place (four cards)
    assert [f["id"] for f in sorted(p["figures"], key=lambda f: f["order"]) if f["card"]] == ["overshoot", "rise", "slew", "tilt"]
    assert any(d[1].startswith(f"{st['slewVus']:.3f} V/µs") for d in fig(p, "slew")["detail"])
    # graded against the limit set: its rule from the grade, the chip on the overshoot alone
    assert p["grade"]["figure"] == "overshoot" and p["grade"]["rule"] == r["verdict"]["metric"] + ", at most 10.0 %"


def test_triangle_figures_as_the_tiles_gave_them():
    r = rec("an_wave_triangle_flat")
    p = pres("an_wave_triangle_flat", r)
    st = r["results"]["stimulus"]
    for c in "LR":
        x = r["results"]["channels"][c]
        assert text(cells(fig(p, "linearity"))[c]) == f"{x['linearityPct']:.3f} %"
        assert text(cells(fig(p, "flat"))[c]) == f"{x['flatPct']:.1f} %" and cells(fig(p, "flat"))[c]["alt"] == f"the stimulus's own {st['flatPct']:.1f} %"
        assert text(cells(fig(p, "slew"))[c]) == f"{x['slewVus']:.4f} V/µs"
        assert cells(fig(p, "symmetry"))[c]["text"] in (f"{x['symmetryPct']:+.2f}".replace("-", "−"), f"{abs(x['symmetryPct']):.2f}")
    # the flat peaks a row of the checks, in the word the run stored (warn: inconclusive), its reason the finding
    row = next(r for r in p["checkTable"]["run"] if r["family"] == "flatpeaks")
    assert row["labelWord"] == "inconclusive" and "clipping or slew limiting" in row["whyWords"]


def test_an_inverted_channel_says_it_may_be_half_a_cycle_late():
    """(The level tile's hedge, now the polarity's own figure.) One channel inverted: that channel's word says both, its
    Detail what half a cycle is at the wave's frequency; the other channel's says normal."""
    r = rec("an_wave_square")
    r["results"]["channels"]["L"]["polarity"] = "inverted"
    p = pres("an_wave_square", r)
    f = fig(p, "polarity")
    assert f["per"]["L"]["text"] == "inverted, or half a cycle late" and f["per"]["R"]["text"] == "normal"
    assert any(re.search(r"half a cycle at (999\.8 Hz|1 kHz) is 500 µs", d[1]) for d in f["detail"]), f["detail"]


def test_maximum_output_figures_as_the_tile_gave_them_and_its_bound_kept_in_every_unit():
    r = rec("an_maxout_one")
    p = pres("an_maxout_one", r)
    for c in "LR":
        x = r["results"]["channels"][c]
        assert text(cells(fig(p, "max"))[c]) == f"{x['watts']:.3f} W"
        assert cells(fig(p, "max"))[c]["alt"] == f"{sg(x['dbv'], 2)} dBV · {sg(x['againstRatedDb'], 1)} dB on rated"
        assert text(cells(fig(p, "input"))[c]) == f"{10 ** (x['genDbv'] / 20) * 1000:.1f} mV"
        assert cells(fig(p, "input"))[c]["value"] == pytest.approx(10 ** (x["genDbv"] / 20))       # (volts, as its unit says)
        assert cells(fig(p, "input"))[c]["alt"] == f"{sg(x['genDbv'], 2)} dBV · gain {sg(x['gain'], 2)} dB"
        assert text(cells(fig(p, "rated"))[c]) == f"{x['againstRatedDb']:+.1f} dB".replace("-", "−")      # (one figure, one rounding)
    assert fig(p, "levels")["per"]["LR"]["text"] == str(len(r["results"]["steps"]))
    steps = next(t for t in p["tables"] if t["id"] == "steps")
    assert len(steps["rows"]) == len(r["results"]["steps"]) and steps["head"][0] == "Generator"
    # short of the target: more than the figure in W and in dBV; its input the level played there, exactly (the tile's)
    r = rec("ay_maxout_short")
    p = pres("ay_maxout_short", r)
    c = cells(fig(p, "max"))["L"]
    assert c["text"].startswith("> ") and c["bound"] == ">" and c["alt"].startswith("> ") and c["alt"].endswith("dBV")
    assert (fig(p, "max")["said"] or {}).get("words") == "at least this"
    x = r["results"]["channels"]["L"]
    import math
    assert c["alt"] == f"> {sg(math.floor(x['dbv'] * 100 + 1e-9) / 100, 2)} dBV"     # (rounded down: never more than read)
    i = cells(fig(p, "input"))["L"]
    assert i["text"] == "316.2" and i["unit"] == "mV" and i["bound"] is None and i["standing"] == "measured"
    assert i["alt"].startswith("−10.00 dBV") and i["why"] == "the level the maximum was read at"
    assert fig(p, "gainMax")["name"] == "Gain at the level found" and cells(fig(p, "gainMax"))["L"]["why"] == "where the search stopped, short of the target"
    assert fig(p, "max")["detail"][0][0] == "Searched for" and p["stimWord"] == "Target"
    assert fig(p, "input").get("stimulus") is None                    # (an input carries no output load beside its title)
    # in volts where the run named no load
    p = pres("ax_maxout_noload")
    assert cells(fig(p, "max"))["L"]["unit"] == "V" and any("the run named no load" in d[1] for d in fig(p, "max")["detail"])


def test_a_maximum_output_over_the_target_at_every_level_shows_a_dash_and_why():
    r = rec("an_maxout_one")
    for c in "LR":
        r["results"]["channels"][c].update(reached=False, bound="none", why="over the target at every level tried", watts=0.0993)
    p = pres("x", r)
    for c in "LR":
        x = cells(fig(p, "max"))[c]
        assert x["text"] == "—" and x["why"] == "over the target at every level tried"
    assert "99.3" not in json.dumps(fig(p, "max")) and "<" not in json.dumps(fig(p, "max")["per"])
    # the input it applied is kept (the tile's): the lowest level tried, already over the target
    for c in "LR":
        i = cells(fig(p, "input"))[c]
        assert i["value"] == pytest.approx(10 ** (r["results"]["channels"][c]["genDbv"] / 20)) and i["why"] == "the lowest level tried: already over the target"


def test_a_maximum_the_gain_fell_before_is_at_most_the_figure():
    r = rec("an_maxout_one")
    for c in "LR":
        r["results"]["channels"][c].update(reached=False, bound="le", why="compression", compressedDb=1.0)
    p = pres("x", r)
    x = cells(fig(p, "max"))["L"]
    assert x["text"].startswith("≤ ") and x["alt"].startswith("≤ ") and x["why"] == "the gain fell 1 dB first"
    assert x["bound"] == "≤" and (fig(p, "max")["said"] or {}).get("words") == "at most this"     # (the sign it shows, inside too)
    assert not cells(fig(p, "input"))["L"]["text"].startswith("≤") and cells(fig(p, "input"))["L"]["bound"] is None


def _across(lo, hi, ref, bw=None, rated=None, by_volts=False):
    r = rec("an_maxout_across")
    for c in "LR":
        r["results"]["channels"][c].update(refHz=ref, hz=ref, bandwidth=bw or {"lo": {"hz": lo, "beyond": True}, "hi": {"hz": hi, "beyond": True}},
                                           ratedBandwidth=rated)
    r["results"].update(ratedByVolts=by_volts, ratedVoltsText="20 V" if by_volts else None, loadOhms=4.0 if by_volts else 8.0)
    return pres("x", r)


def test_the_half_power_edges_are_marked_by_their_end_and_name_their_reference():
    """(The tile's cases, loads2-24.) An edge beyond the sweep: < at the low end, > at the high; already under at the
    reference, said with the reference; read off a point only at most a figure, ≤, and the key names only what shows."""
    p = _across(2003.9, 8988.3, 2003.9)
    c = cells(fig(p, "halfPower"))["L"]
    # (a bound rounded away from what it bounds: ">" down, "<" up)
    assert c["text"] == "> 8.98" and c["unit"] == "kHz" and c["alt"] == "from <2.01 kHz" and c["bound"] == ">"
    lo = cells(fig(p, "halfPowerLo"))["L"]
    assert lo["text"] == "< 2.01" and lo["bound"] == "<" and lo["why"] == "beyond the sweep"     # (the low end's reason too)
    p = _across(99.6094, 632.8125, 632.8125)
    c = cells(fig(p, "halfPower"))["L"]
    assert c["text"] == "> 632.8" and c["unit"] == "Hz" and c["alt"] == "from <99.7 Hz"
    p = _across(20.1416, 632.8125, 632.8125)
    assert cells(fig(p, "halfPowerLo"))["L"]["text"] == "< 20.2"
    p = _across(None, None, 632.8125, {"lo": None, "hi": None, "underAtRef": True, "refDbv": 21.2, "atRefDbv": 20.0})
    for fid in ("halfPower", "halfPowerLo"):                         # (already under at the reference: said at both ends)
        c = cells(fig(p, fid))["L"]
        assert c["text"] == "—" and c["why"] == "already 1.2 dB under at 632.8 Hz", fid
    p = _across(None, None, 1000.0, {"lo": {"hz": 20.0, "beyond": True}, "hi": {"hz": 7600.0, "beyond": False, "atMost": True}})
    f = fig(p, "halfPower")
    assert cells(f)["L"]["text"] == "≤ 7.6" and cells(f)["L"]["alt"] == "from <20 Hz" and cells(f)["L"]["bound"] == "≤"
    p = _across(None, None, 1000.0, {"lo": {"hz": 30.04, "beyond": False, "atMost": True}, "hi": {"hz": 7604.0, "beyond": False, "atMost": True}})
    assert cells(fig(p, "halfPower"))["L"]["text"] == "≤ 7.61" and cells(fig(p, "halfPowerLo"))["L"]["text"] == "≥ 30"
    assert cells(f)["L"]["why"] == "read off a point only at most a figure"
    keys = [d[0] for d in f["detail"]]
    assert "≥, ≤" in keys and "<, >" in keys and "?" not in keys, keys
    pts = next(t for t in p["tables"] if t["id"] == "points")
    assert len(pts["rows"]) == len(rec("an_maxout_across")["results"]["points"])


def test_the_maximum_names_the_rated_voltage_into_another_load():
    """(loads2-12.) Rated 50 W into 8 Ω with 4 Ω connected: the comparison is of the rating's 20 V, named."""
    rb = {"lo": {"hz": 20.0, "beyond": True}, "hi": {"hz": 5000.0, "beyond": True}}
    p = _across(20.0, 5000.0, 1000.0, rated=rb, by_volts=True)
    assert not fig(p, "powerBw")["card"]                             # (the same edges as the half-power band: one card)
    p2 = _across(20.0, 5000.0, 1000.0, rated={"lo": {"hz": 40.0, "beyond": False}, "hi": {"hz": 3000.0, "beyond": False}}, by_volts=True)
    assert fig(p2, "powerBw")["card"] and fig(p2, "halfPower")["card"]
    c = cells(fig(p, "max"))["L"]
    assert "dB on the rated 20 V" in c["alt"] and fig(p, "rated")["name"] == "Maximum output re rated 20 V"
    assert any("falls 3 dB under the rated output's voltage (20 V)" in d[1] for d in fig(p, "powerBw")["detail"])
    p = _across(20.0, 5000.0, 1000.0, rated=rb, by_volts=False)
    assert "dB on rated" in cells(fig(p, "max"))["L"]["alt"] and "the rated 20 V" not in json.dumps(p)
    assert any("half the rated power" in d[1] for d in fig(p, "powerBw")["detail"])


def test_the_dynamic_headroom_gives_the_burst_s_own_length():
    r = rec("an_maxout_burst")
    r["results"]["burst"].update(hz=100.0, cyclesOn=20, cyclesBefore=21, downDb=20.0)
    p = pres("x", r)
    assert any("what the supply gives for 200 ms" in d[1] for d in fig(p, "headroom")["detail"])
    assert any(d[1].startswith("20 cycles at 100 Hz after 21 at −20 dB") for d in fig(p, "burst")["detail"])
    x = r["results"]["channels"]["L"]["burst"]
    assert text(cells(fig(p, "headroom"))["L"]) == f"{sg(x['headroomDb'], 2)} dB"
    # every level the search played counted, the steady ones as the run line counts them, the burst's apart
    assert fig(p, "levels")["per"]["LR"]["text"] == str(len(r["results"]["steps"]))
    assert fig(p, "burstLevels")["per"]["LR"]["text"] == str(len(r["results"]["burst"]["steps"])) and len(r["results"]["burst"]["steps"]) > 0


def test_pop_figures_as_the_tiles_gave_them():
    r = rec("an_pop_found")
    p = pres("an_pop_found", r)
    for c in "LR":
        x = r["results"]["channels"][c]
        v = abs(x["peakV"])
        want = (f"{v:.3f} V" if v >= 1 else f"{v * 1000:.4g} mV")
        assert text(cells(fig(p, "peak"))[c]) == ("−" if x["peakV"] < 0 else "+") + want
        assert cells(fig(p, "peak"))[c]["where"] == f"{x['atS']:.2f} s in"
        assert text(cells(fig(p, "aPeak"))[c]) == f"{sg(x['peakADbv'], 1)} dBV"
        w = x["widthMs"]
        assert text(cells(fig(p, "width"))[c]) == f"{w:.{2 if w < 10 else 1}f} ms"
        assert text(cells(fig(p, "quiet"))[c]) == f"{sg(x['quietDbv'], 1)} dBV"
    assert fig(p, "energy")["name"] == "Energy into 8 Ω" and cells(fig(p, "energy"))["L"]["unit"] == "mJ"
    # graded: a pop over the 1 V limit fails, its chip on the peak, the line says the limit
    assert p["grade"]["own"] == "fail" and p["grade"]["figure"] == "peak" and "limit FAIL: Pop, peak, at most 1 V" in p["line"]["text"]
    # no load named: no energy; what it stands out of a card in its place
    p = pres("ax_pop_noload")
    assert not any(f["id"] == "energy" for f in p["figures"]) and fig(p, "quiet")["card"]


def test_wow_and_flutter_figures_as_the_tiles_gave_them_and_name_the_peak_and_band_in_use():
    from app.flutter import pct_text
    r = rec("an_wf_flutter")
    p = pres("an_wf_flutter", r)
    for c in "LR":
        x = r["results"]["channels"][c]
        assert cells(fig(p, "reading"))[c]["text"] == pct_text(x["reading"])
        assert cells(fig(p, "w:wowRms"))[c]["text"] == pct_text(x["wowRms"])
        assert cells(fig(p, "speed"))[c]["alt"] == f"{x['carrierHz']:.2f} Hz against 3150"
    assert fig(p, "reading")["name"] == "Wow & flutter, IEC/DIN" and p["grade"]["own"] == "fail"
    # the peak and the flutter band as the run read them (time2: "Two-sigma" whatever was chosen, "6–200 Hz" under AES6)
    r["results"].update(peakHow="highest peak", flutterBand=[6.0, 100.0])
    p = pres("x", r)
    names = [f["name"] for f in p["figures"]]
    assert "Unweighted, highest peak" in names and "Weighted, highest peak" in names and "Flutter, 6 to 100 Hz, RMS" in names
    assert not any("2σ" in n or "200 Hz" in n for n in names)


def test_the_generator_reads_what_came_back_as_level_and_distortion_does():
    r = rec("an_gen_sine")
    p = pres("an_gen_sine", r)
    assert [f["id"] for f in sorted(p["figures"], key=lambda f: f["order"]) if f["card"]] == ["level", "thd", "thdn", "snr"]
    x = r["results"]["channels"]["L"]
    assert cells(fig(p, "level"))["L"]["text"] == sg(x["level"], 3) and cells(fig(p, "level"))["L"]["alt"].endswith("V")
    assert fig(p, "made")["per"]["LR"]["alt"].startswith("distortion")
    assert any(d[1].startswith("sine, 1000.12 Hz at −10.0 dBV") for d in fig(p, "level")["detail"])
    assert not any(f["id"] in ("gain", "match", "xtalk") for f in p["figures"])          # (no tone of the generator's own: as its tiles)


def test_the_generator_s_burst_and_noise_are_dashes_that_say_why():
    """(time2-17, time2-18.) A burst's THD+N and SNR, and a noise's, are dashes with the reason; no density; a noise
    names no line, and its level says what came back."""
    for name, why in (("an_gen_burst", "not one steady tone"), ("an_gen_noise", "no tone in this signal"), ("an_gen_twotone", "not one steady tone")):
        p = pres(name)
        for fid in ("thd", "thdn", "snr", "sinad"):
            for c in cells(fig(p, fid)).values():
                assert c["text"] == "—" and c["why"] == why, (name, fid, c)
        assert not any(f["id"].startswith("density") for f in p["figures"]), name
        assert "below the noise" not in json.dumps(p) and "%" not in cells(fig(p, "thdn"))["L"]["text"], name
        cards = [f["id"] for f in p["figures"] if f["card"]]
        assert cards[:3] == ["level", "rmsWide", "crest"], (name, cards)
    p = pres("an_gen_noise")
    assert "strongest line" not in json.dumps(fig(p, "level")) and any("no tone in it" in d[1] for d in fig(p, "level")["detail"])
    # the recovery after a burst: its own card, as the tile said it
    p = pres("an_gen_burst")
    f = fig(p, "recovery")
    assert f["card"] and f["name"] == "Burst compression" and f["tile"] == "recovery" and "not overloaded" in cells(f)["L"]["alt"]


def test_a_noise_from_the_generator_with_little_back_on_one_input_says_so_there():
    r = rec("an_gen_noise")
    r["results"]["channels"]["R"]["repeats"] = 12.0
    r["results"]["channels"]["L"]["repeats"] = 99.0
    p = pres("x", r)
    f = fig(p, "level")
    assert f["per"]["R"]["why"] == "little of the noise played came back" and not f["per"]["L"].get("why")


# -- rule 2: a saved run opens as measured, at once ----------------------------------------------------------------------

@pytest.fixture
def saved(tmp_path):
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    c.new_project("Saved runs", {"dut": "device"})
    path = Path(c.session.path)
    pj = json.loads((path / "project.json").read_text(encoding="utf-8"))
    ids = {}
    (path / "runs").mkdir(exist_ok=True)
    for i, name in enumerate(ALL, start=1):
        r = copy.deepcopy(rec(name))
        rid = f"r{i:04d}"
        r["id"] = rid
        (path / "runs" / f"{rid}.json").write_text(json.dumps(r), encoding="utf-8")
        pj["runs"].append({"id": rid, "meas": r["meas"], "created": r["created"], "summary": "", "verdict": None,
                           "appVersion": r.get("appVersion")})
        ids[name] = rid
    pj["runCount"] = len(ALL)
    (path / "project.json").write_text(json.dumps(pj), encoding="utf-8")
    c.close_project()
    c.open_project(str(path))
    yield c, ids
    c.shutdown()


def test_opening_a_saved_run_of_these_pages_reads_nothing_of_its_recording(saved, monkeypatch):
    """Each run opened as a person opens it, its page asked for again, under another axis and another window: the
    analysis and the loading of the recording counted, never once; an empty stored result says so."""
    from app import engine as E
    c, ids = saved
    calls = {"analyse": 0, "raw": 0}

    def counting(raw, s):
        calls["analyse"] += 1
        raise AssertionError("analysed")
    for m in list(E.ANALYSE):
        monkeypatch.setitem(E.ANALYSE, m, counting)
    raw0 = c.session.raw

    def raw(rid):
        calls["raw"] += 1
        return raw0(rid)
    monkeypatch.setattr(c.session, "raw", raw)
    c.patch_settings({"gen": {"win": "Blackman-Harris", "view": "Recovery"}, "maxout": {"view": "Burst waveform"},
                      "wave": {"view": "Rising edge"}, "pop": {"view": "Whole recording"}})
    for name, rid in ids.items():
        c.error = None
        got = c.open_run(rid)
        assert c.error is None, (name, c.error)
        assert got["runId"] == rid and got["analysis"] == "as measured", name
        if name.startswith("ae_"):
            assert got.get("noResults") is True and got["results"] is None, name
            assert c.run_results(rid, "measured").get("noResults") is True, name
            continue
        assert got["results"] == c.session.run_record(rid)["results"], name
        assert got["present"]["kind"] == "tables" and got["present"]["mode"]["analysis"] == "as measured", name
        again = c.results(got["measurement"])
        assert again["present"]["figures"] and again["runId"] == rid, name
    assert calls == {"analyse": 0, "raw": 0}, calls


def test_a_saved_generator_run_on_another_axis_or_zoomed_takes_its_spectrum_s_columns_only(tmp_path, monkeypatch):
    """The Signal generator's spectrum of a run opened as measured (made here on the simulated analyzer): on today's
    other axis, and zoomed (as the window restores a zoom), its columns are drawn from the recording, nothing of it
    read or analysed again (Level & distortion's rule); its readings stay the stored ones."""
    from app import engine as E
    from app.controller import Controller
    from app.store import Store
    c = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        c.new_project("Generator", {"dut": "none"})
        c.patch_settings({"analyzer": {"settle": 0.1}, "gen": {"fft": 8192, "duration": 1.0}})
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="the generator test")
        assert c.wait_job(c.run("gen")["id"], 120)["state"] == "done"
        rid = c.current["gen"]
        stored = c.session.run_record(rid)["results"]["channels"]["L"]["thdn"]
        # its picture named as the window shows it: as measured plainly, analysed again said so
        assert "analysed-again" not in Path(c.export_png(rid, "gen", None)["path"]).name
        assert "analysed-again" in Path(c.export_png(rid, "gen", None, analysis="analysed again")["path"]).name
        seen = []
        thd0 = E.analyse_thd

        def columns_only(raw, s):
            assert s.get("_columns") is True, "analysed"
            seen.append(s.get("_zoom"))
            return thd0(raw, s)

        def refuse(raw, s):
            raise AssertionError("analysed")
        for m in list(E.ANALYSE):
            monkeypatch.setitem(E.ANALYSE, m, refuse)
        monkeypatch.setattr(E, "analyse_thd", columns_only)
        c.open_run(rid)
        assert c.error is None and not seen                          # (opened on its own axis: nothing of it drawn again)
        c.patch_settings({"gen": {"fscale": "Linear"}})
        got = c.results("gen")
        assert got["drawnAgain"] is True and got["results"]["graph"]["spectrum"].get("lin") is True
        assert got["results"]["channels"]["L"]["thdn"] == stored and len(seen) == 1
        z = c.spectrum_zoom("gen", 900.0, 1100.0)
        assert z["analysis"] == "as measured" and z["spectrum"] and seen[-1] == (900.0, 1100.0)
    finally:
        c.shutdown()


def test_the_counting_test_would_see_a_page_that_reads_its_recording(saved, monkeypatch):
    """The control: these pages taken off the pages built on their presentation (as before this version), and the
    Signal generator's run opened reads its recording and analyses it."""
    from app import engine as E
    c, ids = saved
    monkeypatch.setattr(PR, "PAGES", tuple(x for x in PR.PAGES if x not in A2.PAGES))
    seen = []
    monkeypatch.setitem(E.ANALYSE, "gen", lambda raw, s: seen.append(1) or {})
    monkeypatch.setattr(c.session, "raw", lambda r: seen.append("raw") or object())
    c.open_run(ids["an_gen_sine"])
    assert "raw" in seen and 1 in seen


# -- rule 3: no sentence, count, name or hover line false for a run that can show it -------------------------------------

def test_a_clean_run_says_nothing_failed_and_no_caveat():
    for name in ("an_wave_square", "an_maxout_one", "an_gen_sine", "an_wf_clean", "an_pop_small"):
        p = pres(name)
        assert p["line"]["level"] == "ok" and not p["notices"] and not p["flags"], (name, p["line"])
        assert "failed" not in p["line"]["text"] and "caveat" not in p["line"]["head"], name


def test_two_things_failed_are_two_notices_counted_from_the_rows():
    r = rec("an_wave_unheard")
    r["results"]["overloaded"] = True
    r["results"]["checks"].insert(0, {"level": "bad", "text": "The input clipped: choose a higher input range."})
    p = pres("x", r)
    assert p["line"]["head"] == "2 checks failed" and len([n for n in p["notices"] if n["level"] == "bad"]) == 2
    assert p["checkTable"]["counts"].get("failed") == 2 and p["checkTable"]["failedCount"] == 2
    assert [n["head"] for n in p["notices"]][:2] == ["The input clipped", "IN R heard no wave of its own"]


def test_both_inputs_named_where_both_had_the_fault():
    p = pres("an_wave_clip")
    heads = [n["head"] for n in p["notices"]]
    assert "IN L and IN R had not settled when the next edge came" in heads, heads


@pytest.mark.parametrize("name", ("an_wave_left", "an_maxout_left", "an_gen_left", "an_wf_left"))
def test_one_channel_played_says_not_playing_on_the_other_and_never_its_figure(name):
    p = pres(name)
    r = rec(name)["results"]
    for f in p["figures"]:
        if f.get("both") or f.get("count") or "LR" in f["per"] and f["id"] in ("stim:riseUs", "stim:slewVus", "blocks", "levels", "window", "averages"):
            continue
        if name == "an_wf_left":
            continue                                   # (wow and flutter reads each input it heard a tone on: R heard L's)
        if name == "an_gen_left" and f["id"] in ("level", "rmsWide", "crest", "asym", "noiseLevel", "density:1000", "truePeak", "oob"):
            continue                                   # (what the silent input held: as read, as the tiles gave it)
        assert "LR" not in f["per"], (name, f["id"])
        if name in ("an_wave_left", "an_maxout_left"):
            # (a square or a search of one channel: no cell for the other, Every reading under its one column)
            assert "R" not in f["per"] and "L" in f["per"] and p["columns"] == [["L", "L"]], (name, f["id"], f["per"])
            continue
        assert f["per"]["R"]["text"] == "—" and f["per"]["R"]["why"] in ("not playing",), (name, f["id"], f["per"]["R"])
    if name == "an_wf_left":
        assert r["channels"]["R"]["level"] < -60 and fig(p, "level")["per"]["R"]["text"] == f"{r['channels']['R']['level']:.1f}".replace("-", "−")


def test_a_run_saved_by_an_earlier_version_presents_its_older_record_and_says_what_it_never_read():
    p = pres("ao_pop_old")
    assert cells(fig(p, "aPeak"))["L"]["why"] == "not read by this run's version" and any(x["id"] == "aPeak" for x in p["missing"])
    assert cells(fig(p, "peak"))["L"]["text"].startswith("+")
    p = pres("ao_maxout_old")
    assert not any(f["id"] == "rated" for f in p["figures"]) and "on rated" not in json.dumps(fig(p, "max"))
    p = pres("ao_wf_old")
    assert fig(p, "unweighted")["name"] == "Unweighted, peak (2σ)" and fig(p, "w:flutterRms")["name"] == "Flutter, 6 to 200 Hz, RMS"
    for name in ("ao_wave_old", "ao_gen_old"):
        assert pres(name)["figures"], name
    # (an older pop record with no pop found: its notice in plain words, no reason code)
    r = rec("ao_pop_old")
    for c in "LR":
        r["results"]["channels"][c]["found"] = False
    r["results"]["checks"] = [{"level": "warn", "text": "Nothing stood out of the noise: no pop was found."}]
    ns = pres("x", r)["notices"]
    assert [n["head"] for n in ns] == ["No pop stood out of the noise"] and all("reason" not in n["text"] and "no-pop" not in n["text"] for n in ns)


def test_an_input_clipped_marks_every_figure_read_then_and_says_what_to_do():
    p = pres("an_wave_clip")
    assert cells(fig(p, "overshoot"))["L"]["standing"] == "clipped" and cells(fig(p, "polarity"))["L"]["standing"] == "clipped"
    n = next(x for x in p["notices"] if x["cause"] == "run.clipped")
    assert n["level"] == "bad" and "Choose a higher Input range" in n["text"] and n["text"].count(".") <= 3
    p = pres("an_pop_clip")
    assert cells(fig(p, "peak"))["L"]["standing"] == "clipped" and cells(fig(p, "quiet"))["L"]["standing"] == "measured"
    p = pres("an_gen_clip")
    assert any(x["cause"] == "thd.clipped" for x in p["notices"])


def test_no_pop_found_shows_the_peak_the_limit_graded_the_quiet_and_how_long_it_listened():
    """With no pop: the largest peak as read (what the limit graded), under the threshold; the quiet it stood in; how
    long it listened on which range. What only a pop has (how long it lasts, its energy) a dash, no card, never
    "measured"; the notice says it once."""
    r = rec("an_pop_none")
    p = pres("an_pop_none", r)
    assert [n["head"] for n in p["notices"]] == ["No pop stood out of the noise"]
    assert [f["id"] for f in sorted(p["figures"], key=lambda f: f["order"]) if f["card"]] == ["peak", "quiet", "listened"]
    for c in "LR":
        x = r["results"]["channels"][c]
        pk = cells(fig(p, "peak"))[c]
        assert pk["value"] == x["peakV"] and pk["standing"] == "below the noise" and r["results"]["channels"][c]["found"] is False
        assert abs(pk["value"]) == pytest.approx(r["verdict"]["values"][c])        # (the figure the limit graded, on the page)
    for fid in ("width", "energy"):
        assert all(c["text"] == "—" and c["standing"] == "not measured" for c in fig(p, fid)["per"].values()), fid
    assert cells(fig(p, "listened"))["L"]["alt"] == "on the +42 dBV range" and not fig(p, "peak").get("note")
    assert p["missing"] == [] and p["line"]["head"] == "Read with caveats"
    # said once in each place the page has for it: the flag, the notice, the peak's reason (never on every card)
    shown = [x["text"] for x in p["flags"]] + [n["text"] for n in p["notices"]] + [
        str((c or {}).get("why") or "") for f in p["figures"] if f["card"] for c in f["per"].values()]
    assert sum(s.lower().count("no pop") for s in shown) <= 3, shown


def test_no_tone_for_wow_and_flutter_is_a_failure_whose_advice_fits_where_the_tone_came_from():
    p = pres("an_wf_none")
    n = p["notices"][0]
    assert n["level"] == "bad" and n["head"] == "No steady 3150 Hz tone heard" and "Play the test tone while it listens" in n["text"]
    assert "analyzer play its own" not in json.dumps(p["notices"]) + json.dumps([r.get("do") for r in p["checkTable"]["run"]])
    r = rec("an_wf_none")
    r["results"]["plays"] = True
    assert "Check the leads" in pres("x", r)["notices"][0]["text"]
    assert all(x["why"] == "no test tone" for x in p["missing"])


def test_a_limit_set_and_failed_and_a_search_short_of_its_target():
    p = pres("an_wf_flutter")
    assert p["line"]["level"] == "bad" and "limit FAIL" in p["line"]["text"] and p["grade"]["figure"] == "reading"
    p = pres("ay_maxout_short")
    assert [n["head"] for n in p["notices"]] == ["The search stopped at the Stop generator level you set"]
    assert "Raise Stop generator level" in p["notices"][0]["text"]
    row = next(r for r in p["checkTable"]["run"] if r["family"] == "maxreach")
    assert row["labelWord"] == "inconclusive" and row["whyWords"]


def test_hum_under_a_square_s_harmonics_names_a_square_that_misses_it_at_50_hz_mains():
    r = rec("an_wave_square_50")
    r["results"]["checks"].append({"level": "warn", "text": "The square's harmonics 1 (50 Hz), 3 (150 Hz) sit within a bin of a multiple of the "
                                                           "mains (50 Hz): hum there is reduced by the averaging, not removed, and reads into "
                                                           "the tilt. A 47 Hz square misses them at this FFT size."})
    p = pres("x", r)
    n = next(x for x in p["notices"] if x["cause"] == "wave.on_mains")
    assert n["text"] == "The square's harmonics sit on mains multiples. A 47 Hz square misses them."
    row = next(x for x in p["checkTable"]["run"] if x["family"] == "sqmains")
    assert row["labelWord"] == "inconclusive" and "50 Hz" in row["evidence"]["words"][0]


def test_each_check_these_producers_keep_without_an_id_is_read_as_the_check_it_is():
    seen = set()
    for name in FULL:
        r = rec(name)
        for c in r["results"].get("checks") or []:
            if c.get("id"):
                continue
            cid, reason = NM.unnamed_check(r["meas"], c)
            assert cid in NM.ANALOGUE and reason in NM.REASONS, (name, c["text"][:80])
            seen.add(cid)
    assert len(seen) >= 8, seen


def test_the_producers_still_write_the_words_their_checks_are_read_by():
    eng = (ROOT / "app" / "engine.py").read_text(encoding="utf-8")       # (a run's clipping, said by the analysis it shares)
    src = {m: (ROOT / "app" / f"{f}.py").read_text(encoding="utf-8") + eng for m, f in (("wave", "wave"), ("pop", "pop"), ("wf", "flutter"), ("gen", "gen"), ("maxout", "maxout"))}
    for meas, pats in NM.UNNAMED_CHECKS.items():
        if meas not in src:
            continue
        for rx, cid, _ in pats:
            # every literal stretch of the pattern, whole, in the producer's source (an f-string's fixed words)
            words = re.sub(r"\\[.()]|\[[^\]]*\][*+?]?|\(\?:[^)]*\)\??|\\w\+|\\d\+|[\^$]|\.\+|\\s|.\?", "\x00", rx.pattern)
            parts = [w.strip() for w in words.split("\x00") if len(w.strip()) >= 4]
            assert parts, (meas, cid, rx.pattern)
            for w in parts:
                assert w.replace("\\'", "'") in src[meas], (meas, cid, w)


@pytest.mark.parametrize("name", FULL)
def test_a_standing_or_verdict_word_is_the_one_the_run_stored(name):
    word = {"ok": "noted", "warn": "inconclusive", "bad": "failed"}
    r = rec(name)
    p = pres(name, r)
    assert len({k["id"] for k in p["checks"]}) == len(p["checks"]) == len(r["results"].get("checks") or [])
    rows = {m: x for x in p["checkTable"]["run"] + p["checkTable"]["tone"] for m in x["members"]}
    for i, c in enumerate(r["results"].get("checks") or []):
        k = next(x for x in p["checks"] if x["id"].endswith(f":{i}"))
        if c.get("outcome"):
            continue
        assert k["labelWord"] == word[c["level"]], (name, c["text"][:60], k["labelWord"])
        assert rows[k["id"]]["labelWord"] == word[c["level"]] or rows[k["id"]]["labelWord"] == "failed", (name, k["id"])


@pytest.mark.parametrize("name", FULL)
def test_every_reading_is_short_with_its_folds_closed(name):
    """What "Every reading" shows with its folds closed: every figure's row and every table's rows, under 15,000
    characters for every run."""
    p = pres(name)
    n = sum(len(f["name"]) + sum(len(text(c)) + len(str(c.get("where") or "")) + len(str(c.get("alt") or "")) + len(str(c.get("why") or "")) for c in f["per"].values()) + 30
            for f in p["figures"])
    n += sum(len(" ".join(map(str, row))) + 10 for t in p.get("tables") or [] for row in t["rows"])
    assert n < 15000, (name, n)


def test_a_record_s_empty_result_on_these_pages_is_no_presentation_but_no_results(saved):
    """An empty stored result: no presentation built from it (never a triangle's from nothing), the page told there are
    no results, as measured and on asking again."""
    c, ids = saved
    names = [n for n in ALL if n.startswith("ae_")]
    assert {rec(n)["meas"] for n in names} == set(A2.PAGES)
    for name in names:
        r = rec(name)
        assert r["results"] == {} and PR.present(r["meas"], got_of(r), "as measured", {"on": True}) is None, name
        got = c.open_run(ids[name])
        assert got.get("noResults") is True and got.get("present") is None, name
        assert c.results(r["meas"]).get("noResults") is True, name


# -- the fix round: another page's words kept, bounds on what they bound, nothing lost or renamed ------------------------

def _literals(name: str, mine_key: str):
    """The keys of every dict literal dac/names.py builds `name` from: (those of the literal holding mine_key, the rest)."""
    import ast
    tree = ast.parse((ROOT / "dac" / "names.py").read_text(encoding="utf-8"))
    out = []
    for n in ast.walk(tree):
        d = None
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == name and isinstance(n.value, ast.Dict):
            d = n.value
        elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "update"
              and getattr(n.func.value, "id", None) == name and n.args and isinstance(n.args[0], ast.Dict)):
            d = n.args[0]
        if d is not None:
            out.append([ast.literal_eval(k) for k in d.keys if k is not None])
    mine = [ks for ks in out if mine_key in ks]
    assert len(mine) == 1, (name, len(mine))
    return mine[0], {k for ks in out if ks is not mine[0] for k in ks}


def test_no_reason_name_or_word_of_another_page_is_written_over_and_none_of_these_twice():
    """These pages' entries are keys of their own: an outside source's sweep that loses a block keeps its own reason,
    never "a pop in a missing part"."""
    for name, key in (("REASONS", "wave-inverted"), ("INFO", "inverted"), ("ANALOGUE", "wave.unheard"), ("UNNAMED_CHECKS", "wave")):
        mine, theirs = _literals(name, key)
        assert len(mine) == len(set(mine)), (name, [k for k in mine if mine.count(k) > 1])
        assert not set(mine) & theirs, (name, set(mine) & theirs)
    assert "pop" not in NM.REASONS["blocks-lost"]["why"].lower() and NM.REASONS["pop-blocks-lost"]["why"] == "Any pop in a missing part was missed."
    # every reason of these pages that is not "noted" says what to do
    mine, _ = _literals("REASONS", "wave-inverted")
    for k in mine:
        r = NM.REASONS[k]
        if r["label"] not in ("noted", "confirmed"):
            assert r["do"] and len(r["do"]) <= NM.DO_MAX, k


def test_a_search_stopped_by_the_project_s_ceiling_or_a_rating_says_what_to_raise():
    r = rec("ay_maxout_short")
    for c in r["results"]["checks"][:2]:
        c["text"] = c["text"].replace("the At most you set, -10.0 dBV", "the project's ceiling, 0.0 dBV")
    n = pres("x", r)["notices"]
    assert [x["head"] for x in n] == ["The search stopped at the project's ceiling"] and "Raise the ceiling on the Project page" in n[0]["text"]
    for c in r["results"]["checks"][:2]:
        c["text"] = c["text"].replace("the project's ceiling, 0.0 dBV", "the 8 Ω load's 50 W rating")
    n = pres("x", r)["notices"]
    assert [x["head"] for x in n] == ["The search stopped at a part's rating"]


def test_the_generator_says_what_its_level_is_and_its_strongest_line_apart():
    r = rec("an_gen_twotone")
    p = pres("an_gen_twotone", r)
    d = dict(fig(p, "level")["detail"])
    x = r["results"]["channels"]["L"]
    assert d["Read"].startswith("the RMS of what came back, everything in the band") and "strongest" not in d["Read"]
    assert f"L: {sg(x['fundamental'], 3)} dBV" in d["The strongest line"] and cells(fig(p, "level"))["L"]["text"] == sg(x["level"], 3)
    assert "strongest line" not in json.dumps(dict(fig(pres("an_gen_sine"), "level")["detail"]))      # (one tone: no second level)


@pytest.mark.parametrize("units", ("dBV", "dBu", "V", "dBr", "W"))
def test_the_generator_s_level_follows_the_page_s_units_as_its_tile_did(units):
    r = rec("an_gen_sine")
    x = r["results"]["channels"]["L"]
    lv = x["level"] - 6.0
    p = PR.present("gen", got_of(r, units=units, extGain=6.0, dbrRef="Left level", page={}), "as measured", {"on": True})
    c = cells(fig(p, "level"))["L"]
    want = {"dBV": (sg(lv, 3), "dBV"), "dBu": (sg(lv + 2.2185, 3), "dBu"), "dBr": (sg(x["level"] - x["level"], 3), "dBr")}
    if units in want:
        assert (c["text"], c["unit"]) == want[units], c
    elif units == "V":
        v = 10 ** (lv / 20)
        assert c["unit"] == ("V" if v >= 1 else "mV") and c["text"] == (f"{v:.4f}" if v >= 1 else f"{v * 1000:.3f}") and c["alt"].endswith("dBV")
    else:
        assert c["unit"] in ("W", "mW") and c["alt"].endswith("dBW")
    assert "DUT gain of +6.0 dB" in dict(fig(p, "level")["detail"])["At"]
    # a reference typed for dBr; THD in per cent where the page asks it, its dB beside it
    p = PR.present("gen", got_of(r, units="dBr", dbrRef="Typed", dbrVal=-10.0, thdUnit="%"), "as measured", {"on": True})
    assert cells(fig(p, "level"))["L"]["text"] == sg(x["level"] + 10.0, 3) and "0 dBr is −10.0 dBV typed" in cells(fig(p, "level"))["L"]["alt"]
    t = cells(fig(p, "thd"))["L"]
    assert t["unit"] == "%" and t["alt"] == f"{sg(x['thd'], 1)} dB"


def test_a_clipped_generator_run_keeps_every_reading_with_its_clipping_added():
    """(The old page showed them: a clipped generator run was not dashed.) The level a bound in both its forms; the
    distortion as read, said clipped; what was not seen at the rate keeps that reason."""
    r = rec("an_gen_clip")
    p = pres("an_gen_clip", r)
    x = r["results"]["channels"]["L"]
    lv = cells(fig(p, "level"))["L"]
    assert lv["text"].startswith("> +") and lv["bound"] == ">" and lv["alt"].startswith("> ") and lv["alt"].endswith("V")
    import math
    assert lv["text"] == "> " + sg(math.floor(x["level"] * 1000 + 1e-9) / 1000, 3)      # (rounded down: never more than read)
    for fid in ("thd", "thdn", "snr"):
        c = cells(fig(p, fid))["L"]
        assert c["value"] is not None and c["standing"] == "clipped", (fid, c)
    assert cells(fig(p, "thd"))["L"]["value"] == x["thd"]
    oob = cells(fig(p, "oob"))["L"]
    assert oob["value"] is not None and oob["standing"] == "clipped" or oob["why"].startswith("not seen at 48 kHz"), oob
    # one channel played and clipped: the silent one still "not playing", never "clipped"
    r = rec("an_gen_left")
    r["results"]["overloaded"] = True
    p = pres("x", r)
    for fid in ("thd", "made", "snr"):
        assert cells(fig(p, fid))["R"]["why"] == "not playing" and cells(fig(p, fid))["R"]["standing"] == "not measured", fid


def test_what_the_generator_s_tiles_said_beside_its_readings_is_kept():
    r = rec("an_gen_sine")
    res = r["results"]
    for c in "LR":
        res["channels"][c].update(snrMeasured=95.0, noiseOff=-100.4, ein=-120.25, dynamicRange=94.0, dynamicRangeRef=-60.0, thdTop=1)
        res["channels"][c]["made"]["humKind"] = {"name": "mains-frequency hum"}
    res.update(weighting="A", weightingUser=True, weightingUserName="Riaa-ish")
    eff = res.pop("effectiveAverages")
    for c in "LR":
        res["channels"][c].update(effectiveAverages=eff, overlapPct=0.0, averages=4)
    p = pres("x", r)
    assert cells(fig(p, "snrMeasured"))["L"]["alt"] == "noise −100.4 dBV" and "L: −120.2 dBV" in dict(fig(p, "snrMeasured")["detail"])["Input noise"]
    assert cells(fig(p, "dynamicRange"))["L"]["alt"] == "re −60.0 dBV"
    assert dict(fig(p, "made")["detail"])["The hum"] == "mains-frequency hum"
    assert dict(fig(p, "thdn")["detail"])["Band"].endswith("A-weighted and through your curve (Riaa-ish)") and "unweighted" not in json.dumps(fig(p, "thdn"))
    assert dict(fig(p, "thd")["detail"])["Harmonics"] == "none in the band"
    assert set(fig(p, "averages")["per"]) == {"L", "R"} or "LR" in fig(p, "averages")["per"]
    res["weighting"] = "None"
    assert dict(fig(pres("x", r), "thdn")["detail"])["Band"].endswith(", through your curve (Riaa-ish)")
    # an older record without the engine's count: the rule from its band and rate, by its own stored setting (never
    # today's); one whose record kept no setting names no top
    r = rec("an_gen_sine")
    for c in "LR":
        r["results"]["channels"][c].pop("thdTop", None)
    for harm, want in (("H5", "H2 to H5"), ("H10", "H2 to H10")):
        p = PR.present("gen", got_of(r, settings={"gen": {"harm": harm}}, page={"harm": "H10" if harm == "H5" else "H5"}), "as measured", {"on": True})
        assert dict(fig(p, "thd")["detail"])["Harmonics"] == want, harm
    p = PR.present("gen", got_of(r, page={"harm": "H5"}), "as measured", {"on": True})
    assert dict(fig(p, "thd")["detail"])["Harmonics"] == "from H2: no count of them was saved in this run's record"
    # a burst's recovery with the baseline it settled to (the tile's)
    r = rec("an_gen_burst")
    rv = r["results"]["recovery"]
    rv["overloaded"] = True
    for c in "LR":
        rv["channels"][c].update(squashed=False, recoveryMs=12.0, compression=3.0, dip=-1.0, baselineV=-0.0021, baselineMs=40.0)
    assert cells(fig(pres("x", r), "recovery"))["L"]["alt"].endswith(" · mean −2.1 mV, 40 ms")         # (signed: a displacement)


def test_a_standing_is_true_of_its_own_reading_and_clipping_is_added_to_it():
    p = pres("an_wave_clip")
    bounds = [c for c in cells(fig(p, "settle")).values() if c["value"] is not None and c.get("bound") == ">"]
    assert bounds                                                     # (the fixture's settling is a bound: never skipped)
    for c in bounds:                                                  # (a bound keeps its bound and reason, clipped)
        assert c["standing"] == "clipped" and c["why"] == "not settled before the next edge" and c["text"].startswith("> ")
    # every reading of a clipped run clipped, a word read (the polarity) and a burst's recovery and attack too
    assert all(c["standing"] == "clipped" for c in fig(p, "polarity")["per"].values()), fig(p, "polarity")["per"]
    r = rec("an_gen_burst")
    r["results"]["overloaded"] = True
    rv = r["results"]["recovery"]
    rv["overloaded"] = True
    for c in "LR":
        rv["channels"][c].update(squashed=False, recoveryMs=12.0, compression=3.0, dip=-1.0, attackMs=4.0, overshootDb=0.5)
    q = pres("x", r)
    for fid in ("recovery", "attack"):
        assert all(c["standing"] == "clipped" for c in fig(q, fid)["per"].values()), fid
    assert "settling and tilt are not read" not in json.dumps(p)
    p = pres("an_wf_clip")
    assert all(c["standing"] == "measured" for c in fig(p, "seconds")["per"].values() if c["value"] is not None)
    assert any(c["standing"] == "clipped" for c in fig(p, "reading")["per"].values())
    p = pres("an_pop_clip")
    assert all("the peak is larger" in c["why"] for c in fig(p, "peak")["per"].values() if c["value"] is not None)
    for fid in ("width", "aPeak"):
        assert all("the peak is larger" not in c["why"] for c in fig(p, fid)["per"].values()), fid
    # nothing found is never "measured" with a dash
    for name in FULL:
        for f in pres(name)["figures"]:
            for c in f["per"].values():
                assert not (c["text"] == "—" and c["standing"] == "measured"), (name, f["id"], c)


@pytest.mark.parametrize("std", ("IEC/DIN", "NAB", "JIS", "Unweighted"))
def test_wow_and_flutter_says_what_each_card_computed_under_each_standard(std):
    r = rec("an_wf_flutter")
    res = r["results"]
    from app.flutter import HEADLINE
    key, how = HEADLINE[std]
    res.update(standard=std, how=how)
    for c in "LR":
        res["channels"][c]["reading"] = res["channels"][c][key]
    p = pres("x", r)
    second = fig(p, "unweighted")
    want = "weightedPeak" if std == "Unweighted" else "unweightedPeak"
    for c in "LR":
        assert cells(second)[c]["value"] == res["channels"][c][want]
    assert second["name"].startswith("Weighted," if std == "Unweighted" else "Unweighted,")
    assert "same statistic" not in json.dumps(p) and "(NAB)" not in json.dumps(p)
    if std in ("NAB", "JIS"):
        assert f"a peak, where {std} quotes an average" in dict(second["detail"])["What"]
    assert "something turning" not in json.dumps(fig(p, "line")) and "the flutter the analyzer added" in json.dumps(fig(p, "line"))


@pytest.mark.parametrize("name", FULL)
def test_one_figure_one_way_a_level_in_dbv_signed_a_zero_unsigned(name):
    p = pres(name)
    for f in p["figures"]:
        for c in f["per"].values():
            tx = str(c.get("text") or "")
            assert not re.fullmatch(r"[+−]0(?:\.0+)?", tx), (name, f["id"], tx)
            if c.get("unit") == "dBV" and c.get("value") is not None and re.match(r"\d", tx):
                assert float(tx) == 0, (name, f["id"], tx)            # (a positive level carries its "+")


def _window(tmp_path, saved_ctl, body: str):
    import shutil
    import sys
    if sys.platform != "darwin" or not shutil.which("osascript"):
        pytest.skip("the window's scripts are run in JavaScriptCore through osascript (macOS)")
    from test_window_js import window_js
    return window_js(tmp_path, body, saved_ctl.state(), {"groups": {}, "measurements": {}})


def test_the_window_draws_what_the_old_tiles_said(saved, tmp_path):
    """(The window tests the old tiles had, now of what the window draws from the presentation.) An inverted channel says
    it may be half a cycle late, and the Detail what half a cycle is; the half-power band's bounds by their end; the
    burst's own length in the headroom's Detail; no pop: no "The pop" for a noise."""
    c, ids = saved
    inv = c.open_run(ids["an_wave_square"])
    inv["results"] = copy.deepcopy(inv["results"])
    rr = rec("an_wave_square")
    rr["results"]["channels"]["L"]["polarity"] = "inverted"
    inv["present"] = PR.present("wave", got_of(rr), "as measured", {"on": True})
    acr = c.open_run(ids["an_maxout_across"])
    bur = c.open_run(ids["an_maxout_burst"])
    body = ("var out = {};"
            "QA.S.server.current.wave = " + json.dumps(inv["runId"]) + "; QA.S.results.wave = " + json.dumps(inv) + "; QA.S.ui.tilesAll = { wave: true, maxout: true };"
            "QA.S.ui.presentDetail = { wave: { run: " + json.dumps(inv["runId"]) + ", fig: 'polarity' } }; out.wave = QA.tiles('wave');"
            "QA.S.server.current.maxout = " + json.dumps(acr["runId"]) + "; QA.S.results.maxout = " + json.dumps(acr) + "; QA.S.ui.tilesAll.maxout = false;"
            " out.across = QA.tiles('maxout');"
            "QA.S.server.current.maxout = " + json.dumps(bur["runId"]) + "; QA.S.results.maxout = " + json.dumps(bur) + "; QA.S.ui.presentDetail.maxout = { run: " + json.dumps(bur["runId"]) + ", fig: 'headroom' };"
            " out.burst = QA.tiles('maxout'); return out;")
    ans = _window(tmp_path, c, body)
    import html
    words = {k: html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", v))) for k, v in ans.items()}
    assert "inverted, or half a cycle late" in words["wave"] and re.search(r"half a cycle at (999\.8 Hz|1 kHz) is 500 µs", words["wave"]), words["wave"][:400]
    assert re.search(r"Half-power band, high end .*> 5\.02", words["across"]) and "from <20.2 Hz" in words["across"], words["across"][:600]
    b = rec("an_maxout_burst")["results"]["burst"]
    lasts = b["cyclesOn"] / b["hz"]
    assert f"what the supply gives for {lasts * 1000:.3g} ms" in words["burst"], words["burst"][:600]


def test_a_saved_run_s_report_and_picture_are_as_the_window_shows_it(saved):
    """The report's "as shown" of these pages takes the stored result, as measured, for the run on show."""
    from app import report as REPORT
    c, ids = saved
    rid = ids["an_wave_square"]
    c.open_run(rid)
    rec_ = dict(copy.deepcopy(c.session.run_record(rid)), id=rid)
    import datetime
    again = REPORT._as_now(c, [rec_], datetime.datetime(2026, 12, 8, 9, 0))
    assert again == [] and rec_["_mode"] == "as measured" and rec_["results"] == c.session.run_record(rid)["results"]


def test_the_limit_s_fail_stands_on_the_channel_that_fails_it_by_the_page_s_own_limit():
    r = rec("an_pop_found")
    r["results"]["channels"]["R"]["peakV"] = -0.5
    r["verdict"] = dict(r["verdict"], ownPerChannel={"L": False, "R": True}, perChannel={"L": False, "R": False})
    p = pres("x", r)
    pk = fig(p, "peak")["per"]
    assert pk["L"]["why"] == "over the 1 V limit" and not pk["R"]["why"]
    p = pres("x", r, limits={"on": False})                           # (nothing marked with the limits off)
    assert not fig(p, "peak")["per"]["L"]["why"]
    r["verdict"].pop("ownPerChannel")
    r["verdict"]["more"] = [{"metric": "another"}]                    # (another limit's channels: never this page's)
    assert not fig(pres("x", r), "peak")["per"]["L"]["why"]


@pytest.mark.parametrize("name", FULL)
def test_every_reading_takes_the_compact_form_and_every_second_form_is_in_a_detail(name):
    p = pres(name)
    assert p["compact"] is True and p["source"] == "analogue"
    for f in p["figures"]:
        alts = [x.get("alt") for x in f["per"].values() if (x or {}).get("alt")]
        if alts:
            beside = dict(f["detail"]).get("Beside it") or ""
            assert all(a in beside for a in alts), (name, f["id"], beside)
    if name in ("an_wave_left", "an_maxout_left"):
        assert p["columns"] == [["L", "L"]]
    else:
        assert "columns" not in p or name.endswith(("_left", "_one"))


def test_a_saved_run_s_graph_draws_a_view_it_has_whatever_today_s_setting_names(tmp_path):
    """A plain maximum search opened while the Graph setting is "Burst waveform", a sine from the generator while it is
    "Recovery": each draws what it has (its search, its spectrum), never an empty graph that asks to press Run."""
    import shutil
    import sys
    if sys.platform != "darwin" or not shutil.which("osascript"):
        pytest.skip("the window's scripts are run in JavaScriptCore through osascript (macOS)")
    from test_present_page import CARDS, window
    from app.client import Client
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    try:
        cl = Client(api_file=tmp_path / "api.json")
        ctl.new_project("Saved views", {"dut": "none"})
        ctl.patch_settings({"analyzer": {"settle": 0.1}, "gen": {"fft": 8192, "duration": 1.0}, "maxout": {"top": -20.0}})
        ctl.connect()
        ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the saved views test")
        for m in ("maxout", "gen"):
            assert ctl.wait_job(ctl.run(m)["id"], 240)["state"] == "done", m
        got = {m: ctl.results(m) for m in ("maxout", "gen")}
        assert not got["maxout"]["results"].get("burst") and not got["gen"]["results"].get("recovery")
        ctl.patch_settings({"maxout": {"view": "Burst waveform"}, "gen": {"view": "Recovery"}})
        js = "var out = {};"
        for m in ("maxout", "gen"):
            js += (f"QA.S.results.{m} = {json.dumps(got[m])}; QA.S.server.view.page = '{m}'; QA.graph.invalidate(); QA.graph.render('{m}');"
                   f" var M = QA.graph.model(); out.{m} = {{ kind: M ? M.kind : null, title: M ? M.title : null,"
                   " empty: (document.getElementById('plotEmpty') || {}).innerHTML || '' };")
        ans = window(tmp_path, CARDS + js + " return out;", ctl.state(), cl.schema())
    finally:
        ctl.shutdown()
        srv.stop()
    for m in ("maxout", "gen"):
        assert ans[m]["kind"] and "press Run" not in ans[m]["empty"], (m, ans[m])
    assert ans["gen"]["kind"] == "spectrum", ans["gen"]


def test_the_limit_s_channel_and_one_form_of_a_partial_pass():
    """A pop limit between the two peaks: the card's note names the channel that failed it, the limit to its own
    figures (never "0.1 V" over 80.08 mV); a pass of some channels only named by them, on the chip and the line alike."""
    r = rec("ax_pop_noload")
    C = r["results"]["channels"]
    C["L"]["peakV"], C["R"]["peakV"] = 0.080010, -0.080083
    for own in ({"L": True, "R": False}, {"L": None, "R": False}):
        r["verdict"] = dict(r["verdict"], limit=0.08005, ownPerChannel=own, pass_=False)
        f = fig(pres("x", r), "peak")
        assert f["note"].startswith("R: over the 80.05 mV limit") and f["per"]["R"]["why"] == "over the 80.05 mV limit", (own, f.get("note"))
    p = pres("an_wave_unheard")
    assert p["grade"]["own"] == "partial" and p["grade"]["passOn"] == "L" and "limit PASS on L only" in p["line"]["text"]
    js = (ROOT / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    assert "'PASS on ' + (g.passOn || 'some channels')" in js


def test_a_bound_is_rounded_away_from_what_it_bounds_in_every_unit():
    import math
    r = rec("an_maxout_clip")
    p = pres("an_maxout_clip", r)
    x = r["results"]["channels"]["L"]
    c = cells(fig(p, "max"))["L"]
    assert c["text"] == f"> {math.floor(x['watts'] * 1e4 + 1e-9) / 10:.1f}" and c["unit"] == "mW", (c, x["watts"])
    assert c["alt"].startswith(f"> {sg(math.floor(x['dbv'] * 100 + 1e-9) / 100, 2)} dBV")
    r = rec("an_gen_clip")
    lv = cells(fig(pres("an_gen_clip", r), "level"))
    for ch in "LR":
        v = 10 ** (r["results"]["channels"][ch]["level"] / 20)
        assert lv[ch]["alt"] == f"> {math.floor(v * 1000 + 1e-9) / 1000:.3f} V", (ch, lv[ch]["alt"], v)
    # in dBr against the left channel's own level, itself clipped: no bound of a ratio of two bounds
    p = PR.present("gen", got_of(r, units="dBr", dbrRef="Left level"), "as measured", {"on": True})
    L = cells(fig(p, "level"))["L"]
    assert not L["text"].startswith(">") and L["standing"] == "clipped" and "itself clipped" in L["why"]


def test_a_one_channel_square_s_own_figures_and_a_nab_average_say_what_they_are():
    p = pres("an_wave_left")
    for fid in ("stim:riseUs", "blocks"):
        assert set(fig(p, fid)["per"]) == {"L"}, (fid, fig(p, fid)["per"])
    r = rec("an_wf_flutter")
    from app.flutter import HEADLINE
    for std in ("NAB", "JIS", "IEC/DIN"):
        r["results"].update(standard=std, how=HEADLINE[std][1])
        d = dict(fig(pres("x", r), "reading")["detail"])
        assert ("Reported" in d) == (std == "IEC/DIN"), std


# -- a converter project: what each page does there, in one line, and its settings folded ----------------------------------

def test_the_window_s_line_for_a_page_not_read_on_a_dac_project_is_the_server_s():
    js = (ROOT / "app" / "ui" / "js" / "present.js").read_text(encoding="utf-8")
    m = re.search(r"const ELSEWHERE2 = \{(.*?)\n  \};", js, re.S)
    assert dict(re.findall(r"(\w+): '([^']*)'", m.group(1))) == A2.ELSEWHERE           # (word for word)
    assert set(A2.ELSEWHERE) == {"wave", "maxout", "gen"} and "P.NOT_ON_DAC = P.ANALOGUE_ONLY.concat(['wave', 'maxout', 'gen'])" in js


def test_on_a_dac_project_each_page_says_why_and_offers_the_nearest_reading(tmp_path):
    """Square & triangle, Maximum output and the Signal generator take the form of a page not read on a DAC project (its
    line, a button to where a DAC's nearest reading is, its settings folded); Wow & flutter and Switching transients,
    which listen, say in one line what they do there."""
    import shutil
    import sys
    if sys.platform != "darwin" or not shutil.which("osascript"):
        pytest.skip("the window's scripts are run in JavaScriptCore through osascript (macOS)")
    from test_window_js import window_js
    from app.controller import Controller
    from app.store import Store
    ctl = Controller(Store(tmp_path / "d", config_dir=tmp_path / "c"), demo=True, fake_realtime=False)
    try:
        ctl.new_project("Converter", {"dut": "none"})
        st = ctl.state()
        sch = {"groups": {}, "measurements": {}}
        body = ("var out = {}; ['wave', 'maxout', 'gen', 'wf', 'pop'].forEach(function (p) {"
                "  QA.S.server.settings.dac.source = 'Test files'; QA.S.server.view.page = p;"
                "  out[p] = { note: QA.present.converterNote(p), away: QA.present.converter(p), hover: QA.present.elsewhere(p), panels: QA.panels(p) };"
                "  QA.S.server.settings.dac.source = 'Analyzer outputs';"
                "  out[p].analogue = QA.present.converterNote(p) + QA.present.converter(p); });"
                " return out;")
        ans = window_js(tmp_path, body, st, sch)
    finally:
        ctl.shutdown()
    near = {"wave": "Open Out-of-band tests", "maxout": "Open DAC: device and path", "gen": "Open Level &amp; distortion"}
    for p in ("wave", "maxout", "gen", "wf", "pop"):
        a = ans[p]
        assert a["analogue"] == "", p                                       # (nothing said on an analogue project)
        if p in near:
            words = re.sub(r"<[^>]+>", " ", a["away"])
            assert "Not read on a DAC project." in words and near[p] in words and a["away"].count('data-act="nav"') == 1, (p, words)
            assert a["note"] == "" and a["hover"] == "Not read on a DAC project. " + A2.ELSEWHERE[p], p
            assert "Not used on a DAC project:" in a["panels"], p
        else:
            words = re.sub(r"<[^>]+>", " ", a["note"])
            assert a["away"] == "" and a["hover"] == "" and a["note"].count('<div class="notice ') == 1, p
            assert "Not used on a DAC project:" not in a["panels"], p
            assert ("Open J-test &amp; jitter" in words) == (p == "wf") and "DAC project" in words, (p, words)
    assert "platter" not in ans["wf"]["panels"] and "test record" not in re.sub(r"<[^>]+>", " ", ans["wf"]["panels"]).split("Signal source")[1][:300]
    assert 'data-v="The analyzer"' not in ans["wf"]["panels"]           # (only a tone played to the converter reaches it)
    # a page that plays nothing: the generator said to be off, its wiring said of the inputs alone, never "OUT+ to the device"
    assert "GeneratorOff" in re.sub(r"<[^>]*>|\s", "", ans["pop"]["panels"]) and "OUT+ to the device" not in ans["pop"]["panels"]
    assert 'data-lines="path.mode, inputs only"' in ans["pop"]["panels"]
