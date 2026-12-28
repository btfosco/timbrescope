"""Noise & hum, Intermodulation and Readings over time as app.present builds a page: their figures (the cards' and every
other), what they read as rows of a table (the mains lines, the products, the readings one by one), their checks and
their notices, from either source (a run from the analyzer's generator, or a DAC fed test signals). It is app.present's
own adapter for these pages, built on its pieces (cell, the figures, the check table, the verdict line) as the stepped
sweeps' is (app.present_sweeps): the window draws what it gives with the one page code (app/ui/js/present.js).

The rule is app.present's: no claim moves. Every figure is a reading the run stored, copied with its bound and its
standing; where a card picks one of several readings (the largest mains line, the worst step) it is that reading as
stored. Counts are counted from the run's figures; a word that cannot be made true for every run that can show it is
left out."""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from dac import names as NM
from dac import text as T

from . import figs as FG
from . import present as PR
from . import present_sweeps as SW

DASH = "—"
MINUS = "−"
PAGES = ("noise", "imd", "trend")


def _ok(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _m(v: float, dp: int) -> str:
    t = PR._m(v, dp)
    return t.replace(MINUS, "") if float(t.replace(MINUS, "-")) == 0 else t          # (never "−0.000")


def _sg(v: float, dp: int) -> str:
    s = PR._sg(v, dp)
    return s.lstrip("+").replace(MINUS, "") if float(s.replace(MINUS, "-").lstrip("+") or 0) == 0 else s


def _db(v: Any, dp: int = 1, signed: bool = False, unit: str = "dB") -> str:
    return SW._db(v, dp, signed, unit)


def _hz(f: Any) -> str:
    return PR._hz(f) if _ok(f) else DASH


def dash(why: str, standing: str = "not measured") -> Dict[str, Any]:
    return PR.cell(None, DASH, why=why, standing=standing)


def _fig(fid: str, name: str, per: Dict[str, Dict[str, Any]], card: bool, order: float, *, detail=None, short: str = "",
         table: Optional[str] = None, rows: Sequence[int] = (), graded: bool = False) -> Dict[str, Any]:
    f = PR._figure(fid, name, per, card, order, None, graded)
    f["detail"] = [list(d) for d in detail or []]          # [what, said] rows the Detail shows under the figure
    f["table"], f["rows"] = table, sorted(set(rows))       # the table of the page it was read in, and its rows there
    if short:
        f["short"] = short
    return f


def _cnt(f: Dict[str, Any]) -> Dict[str, Any]:
    f["count"] = True
    return f


def _played(res: Dict[str, Any]) -> str:
    return str(res.get("channelsPlayed") or "LR")


def _lt(v: float, dp: int = 1, unit: str = "dB") -> str:
    return "<" + _m(PR._outward(float(v), dp, True), dp)


WEIGHT_WORDS = {None: "unweighted", "None": "unweighted", "A": "A-weighted", "C": "C-weighted", "468": "ITU-R 468",
                "ARM": "CCIR-ARM", "CCIR-RMS": "CCIR-RMS", "RIAA": "RIAA playback", "RIAA inv": "Inverse RIAA"}
DETECTOR_WORDS = {"RMS": "RMS", "Quasi-peak": "quasi-peak", "Average": "average-responding"}


def weight_words(res: Dict[str, Any]) -> str:
    """The weighting a reading was read through, as the run kept it: a standard curve by its name, the user's curve as
    "through your curve (Mic)", or beside a standard one ("A-weighted + your curve (Mic)")."""
    w = res.get("weighting")
    curve = "your curve" + (f" ({res['weightingUserName']})" if res.get("weightingUserName") else "")
    if w == "User" or (res.get("weightingUser") is True and w in (None, "None")):
        return "through " + curve
    said = WEIGHT_WORDS.get(w, str(w))
    return said + " + " + curve if res.get("weightingUser") is True else said


def band_words(band: Any) -> str:
    return f"{_hz(band[0])} to {_hz(band[1])}" if isinstance(band, (list, tuple)) and len(band) == 2 and all(_ok(x) for x in band) else ""


# == the analogue source =====================================================================================================

def analogue(m: str, res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    out = {"noise": _noise, "imd": _imd, "trend": _trend}[m](res, got)
    for f in out["figures"]:
        base = re.sub(r"[:#].*$", "", f["id"])
        topic, hover = (TREND_HELP.get(base) if m == "trend" and ":" in f["id"] else None) or HELP.get(f["id"]) or HELP.get(base) or (None, "")
        f.setdefault("hover", hover)
        f["tile"] = topic                              # (the tile this figure was drawn in before: the window's `tile` keys)
        f["topic"] = card_topic(f, m, False) or topic
    SW._one_percent(out["figures"])
    SW._merge_shown(out["figures"])
    checks = [PR._analogue_check(i, c, m) for i, c in enumerate(res.get("checks") or [])]
    for k, c in zip(checks, res.get("checks") or []):
        aff = [str(a) for a in k.get("affects") or []]
        k["bears"] = [f["id"] for f in out["figures"] if f["id"] in aff or f.get("quantity") in aff or "*" in aff]
        k["material"] = k["verdict"] == "failed" or (k["label"] not in ("noted", "confirmed", "none") and (
            any(f["card"] for f in out["figures"] if f["id"] in k["bears"]) or bool(k.get("do"))))
    out.update(source="analogue", kind="tables", checks=checks, stimuli=[])
    out["missing"] = _missing(out["figures"])
    return out


def _missing(figs: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{"id": f["id"], "name": f["name"], "why": PR._one_why(f)} for f in figs if f["card"] and all(
        (x or {}).get("value") is None and (x or {}).get("standing") == "not measured" and not (x or {}).get("word")
        for x in f["per"].values())]


def _per(fn, chans: str = "LR", idle: str = "not playing") -> Dict[str, Dict[str, Any]]:
    return {c: fn(c) if c in chans else dash(idle) for c in "LR"}


# -- Noise & hum ---------------------------------------------------------------------------------------------------------

def _own_cell(own: Optional[dict], c: str) -> Tuple[Optional[str], str]:
    """The noise's standing against the analyzer's own, the channel's own (app.baseline.against's words), and a reason
    where it is limited; (None, '') where the run kept no such comparison."""
    x = ((own or {}).get("channels") or {}).get(c)
    if not x:
        return None, ""
    if x.get("same", (own or {}).get("same")):
        return "limited by the analyzer", "can't be told from the analyzer's own"
    if x.get("close", (own or {}).get("close")):
        return "limited by the analyzer", f"only {_m(x['above'], 1)} dB above the analyzer's own"
    return "measured", ""


def no_own_why(res: Dict[str, Any]) -> str:
    """Why a noise reading has no standing against the analyzer's own, in a few words: the weighting, detector or band
    the analyzer's figures are not kept for (app.baseline.against's rule), else none kept for this setup."""
    if res.get("weighting") not in (None, "None", "A") or res.get("weightingUser") is True:
        return f"no analyzer figure for {weight_words(res)}"
    if (res.get("detector") or "RMS") != "RMS":
        return f"no analyzer figure for {DETECTOR_WORDS.get(res.get('detector'), str(res.get('detector')).lower())}"
    if [float(x) for x in res.get("band") or [] if _ok(x)] != [20.0, 20000.0]:
        return "no analyzer figure for this band"
    return "no analyzer figure saved for this setup"


def _volts(dbv: float) -> str:
    """A level in volts as the window has always written it (core.js QA.volts)."""
    v = 10 ** (float(dbv) / 20)
    return f"{v:.3f} V" if v >= 1 else f"{v * 1e3:.1f} mV" if v >= 1e-3 else f"{v * 1e6:.2f} µV"


def _watts(w: float) -> Tuple[str, str]:
    """A power with its prefix, as tiles.js QA.watts wrote it."""
    return ((_m(w, 1 if w >= 100 else 3), "W") if w >= 1 else (_m(w * 1e3, 3), "mW") if w >= 1e-3 else
            (_m(w * 1e6, 3), "µW") if w >= 1e-6 else (_m(w * 1e9, 3), "nW") if w >= 1e-9 else (_m(w * 1e12, 3), "pW"))


def noise_level(dbv: float, units: str, res: Dict[str, Any], got: Dict[str, Any], quasi468: bool = False) -> Dict[str, Any]:
    """The noise card's figure in the Display panel's units, as tiles.js QA.fmtLevel drew the Noise tile: dBV with its
    volts beside it; dBu (dBqps for the quasi-peak through the 468 curve, BS.468-4's own) with the same level in dBV
    beside it; V, mV or µV with its dBV beside it; watts into the run's load with its dBW. `dbv` is already referred
    where the run's external gain puts it."""
    if units == "dBu":
        return PR.cell(float(dbv), _m(dbv + 2.2185, 1), "dBqps" if quasi468 else "dBu", "level", standing="measured",
                       alt=f"{_m(dbv, 3)} dBV")
    if units == "V":
        v = 10 ** (float(dbv) / 20)
        t, u = ((f"{v:.4f}", "V") if v >= 1 else (f"{v * 1e3:.3f}", "mV") if v >= 1e-3 else (f"{v * 1e6:.3f}", "µV"))
        return PR.cell(float(dbv), t, u, "level", standing="measured", alt=f"{_m(dbv, 3 if v >= 1e-3 else 1)} dBV")
    if units == "W":
        r = res.get("loadOhms")
        load = float(r) if _ok(r) and float(r) > 0 else 0.0 if "loadOhms" in res and r is None else float(got.get("load") or 0.0)
        if load <= 0:
            return dash("the run named no load" if "loadOhms" in res and r is None else "name the load first")
        dbw = float(dbv) - 10 * math.log10(load)
        t, u = _watts(10 ** (dbw / 10))
        return PR.cell(float(dbv), t, u, "watts", standing="measured", alt=f"{_m(dbw, 1)} dBW")
    return PR.cell(float(dbv), _m(dbv, 1), "dBV", "level", standing="measured", alt=_volts(dbv))


def _noise(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    own = got.get("own") or None
    clipped = res.get("overloaded") is True
    det = res.get("detector") or "RMS"
    eg = float(got.get("extGain") or 0.0) if _ok(got.get("extGain")) else 0.0      # the gain before the analyzer, taken off the noise
    units = str(got.get("units") or "dBV")
    # the analyzer's own of this weighting and detector, or none (never another's under this reading's name)
    if own and (res.get("weighting") not in (None, "None", "A") or res.get("weightingUser") is True or det != "RMS"
                or str(own.get("what") or "") != ("A-weighted noise" if res.get("weighting") == "A" else "Noise")):
        own = None
    # the detector chosen, where every channel read through it (a quasi-peak record too short falls back to RMS: the run
    # says RMS then); the quasi-peak's other reading beside it only for the quasi-peak, never the average detector's
    read_det = det != "RMS" and all(_ok((C.get(c) or {}).get("detected")) for c in "LR" if C.get(c))
    qp468 = read_det and det == "Quasi-peak" and res.get("weighting") == "468" and res.get("weightingUser") is not True
    figs: List[Dict[str, Any]] = []
    CLIP = PR.CLIPPED_WHY
    wt = weight_words(res)
    at_inputs = " at the analyzer's inputs" if eg else ""

    def lvl(v, why: str = "", standing: str = "measured", dp: int = 1, **kw) -> Dict[str, Any]:
        if clipped:
            return dash(CLIP, "clipped")
        if not _ok(v):
            return dash(why or "no reading")
        return PR.cell(float(v), _m(v, dp), "dBV", "level", standing=standing, why=why if standing != "measured" or why else "",
                       alt=_volts(v), **kw)

    # the noise, as the detector chosen reads it, in the Display panel's units, referred to the device's input with an
    # external gain typed (both figures then the input's); its weighting and detector in its name; how far it stands above
    # the analyzer's own beside it (or why it is limited by it); what it is mostly made of
    name = f"Noise, {wt}, {DETECTOR_WORDS.get(det, str(det).lower()) if read_det else 'RMS'}" + (
        ", highest block" if read_det and det == "Quasi-peak" and res.get("qpRead") == "Highest" else "")
    per = {}
    for c in "LR":
        x = C.get(c) or {}
        v = x.get("detected") if read_det else x.get("rms")
        if clipped:
            per[c] = dash(CLIP, "clipped")
            continue
        if not _ok(v):
            per[c] = dash("no reading")
            continue
        cl = noise_level(float(v) - eg, units, res, got, qp468)
        if cl.get("value") is not None and read_det:
            # the RMS beside the detector's figure (and the quasi-peak's other reading), referred as the figure is
            other = (x.get("detectedMean") if res.get("qpRead") == "Highest" else x.get("detectedHighest")) if det == "Quasi-peak" else None
            cl["alt"] = (f"RMS {_m(float(x['rms']) - eg, 1)}" if _ok(x.get("rms")) else "") + (
                f" · {'mean' if res.get('qpRead') == 'Highest' else 'highest'} {_m(float(other) - eg, 1)}" if _ok(other) else "") + " dBV"
        st, why = _own_cell(own, c)
        if st and cl.get("value") is not None:
            cl["standing"], cl["why"] = st, why
            ox = ((own or {}).get("channels") or {}).get(c) or {}
            if st == "measured" and _ok(ox.get("above")):
                cl["where"] = f"{_sg(ox['above'], 1)} dB above the analyzer's own"
        # (what it is made of is the hum card's to say, once: its share of the noise)
        per[c] = cl
    dut = str(got.get("dut") or "")
    detail = [["Band", band_words(res.get("band")) or DASH], ["Weighting", wt],
              ["Detector", (DETECTOR_WORDS.get(det, str(det)) + (", the mean of the blocks" if det == "Quasi-peak" and res.get("qpRead") != "Highest"
                                                               else ", the highest block" if det == "Quasi-peak" else "")) if read_det or det == "RMS"
               else f"RMS: the {DETECTOR_WORDS.get(det, str(det).lower())} reading was not made for every channel"]]
    if res.get("inputCondition") or dut == "device":
        detail.append(["Input termination", str(res.get("inputCondition") or "not stated")])
    detail.append(["Read at", ("the DUT input: the analyzer's result less the DUT gain of " + _db(eg, 1, signed=True) if eg else "the analyzer's inputs")
                   + (f", the {_sg(res['inputRange'], 0)} dBV range" if _ok(res.get("inputRange")) else "")])
    if units == "W":
        detail.append(["Power into", f"{float(res['loadOhms']):g} Ω, the run's load" if _ok(res.get("loadOhms")) and float(res["loadOhms"]) > 0 else
                       f"{float(got.get('load') or 0):g} Ω, the Project page's load" if float(got.get("load") or 0) > 0 else "no load named"])
    if own:
        ch = own.get("channels") or {}
        detail.append(["Against the analyzer's own", "; ".join(
            f"{c}: its own {_m(x['own'], 1)} {own.get('unit') or 'dBV'}{at_inputs}" + (f", the device alone {_m(x['alone'], 1)} {own.get('unit') or 'dBV'}{at_inputs}" if _ok(x.get("alone")) else "")
            for c, x in sorted(ch.items()) if isinstance(x, dict) and _ok(x.get("own"))) + (", saved by the Analyzer baseline sequence" + (f" on {str(own['at'])[:10]}" if own.get("at") else ""))])
    else:
        detail.append(["Against the analyzer's own", no_own_why(res)])
    w = res.get("windowCosts") or {}
    if res.get("window"):
        detail.append(["Window", str(res["window"]) + (f", {int(w['n']) // 1024}k points" if _ok(w.get("n")) else "")])
    if isinstance(w, dict) and _ok(w.get("highestSideLobeDb")):
        # the window's four costs at the length in use (tiles.js QA.windowCostsSaid's words)
        bins = lambda b: f"{float(b):g} bins" if _ok(b) else DASH                      # noqa: E731
        detail.append(["The window's costs", f"peak sidelobe level {_m(w['highestSideLobeDb'], 1)} dB · main lobe {bins(w.get('mainLobeBins'))} wide"
                       f" · ENBW {bins(w.get('enbwBins'))} · worst error between bins "
                       + (f"{_m(w['betweenBinsDb'], 2)} dB" if _ok(w.get("betweenBinsDb")) else DASH)])
    if _ok(res.get("effectiveAverages")):
        from . import readings as RD
        detail.append(["Averages", RD.averaging_text(res.get("overlapPct"), res.get("effectiveAverages"),
                                                     res.get("blocksAveraged") or res.get("averages"))])
    figs.append(_fig("noise", name, per, True, 1, detail=detail, graded=True))

    # how far above the analyzer's own, in All results: a signed figure, or why there is none (never a standing of
    # another weighting); the card says it in the noise card's own words
    per = {}
    for c in "LR":
        x = ((own or {}).get("channels") or {}).get(c)
        if clipped:
            per[c] = dash(CLIP, "clipped")
        elif read_det or not x:
            per[c] = dash(no_own_why(res), "not judged")
        else:
            st, why = _own_cell(own, c)
            per[c] = PR.cell(float(x["above"]), _sg(x["above"], 1), "dB", "db", standing=st, why=why or "",
                             where=f"its own {_m(x['own'], 1)} {(own or {}).get('unit') or 'dBV'}{at_inputs}")
    figs.append(_fig("ownMargin", "Above the analyzer's own", per, False, 19,
                     detail=[["Against", f"the analyzer's own {str((own or {}).get('what') or 'noise').lower()}, saved by the Analyzer baseline sequence"]] if own else
                     [["Against", "nothing: " + no_own_why(res)]]))

    # the hum: every mains line together, through the run's weighting; then the largest one, unweighted, where it stands
    # and how far over the noise round it
    per = {}
    for c in "LR":
        x = C.get(c) or {}
        if clipped:
            per[c] = dash(CLIP, "clipped")
        elif x.get("humCoarse"):
            per[c] = dash("not told apart from the noise: a larger FFT")
        elif x.get("humOther"):
            per[c] = dash(f"mains reads {_nominal(x['humOther'])} Hz: set Mains frequency")
        elif _ok(x.get("hum")):
            hs = x.get("humShare")
            # (its share is of the band's power, read RMS: said so beside a noise card read through another detector)
            per[c] = lvl(x["hum"], (f"{PR._made_pct(hs)} % of the noise" + (", read RMS" if read_det else "")) if _ok(hs) else "")
            if _ok(x.get("humPp")) and per[c].get("value") is not None:
                per[c]["where"] = SW._out_text(float(x["humPp"]), "V") + " p-p"
        else:
            per[c] = dash("no mains line clear of the noise", "below the noise")
    lines = _lines_table(res)
    kinds = [((C.get(c) or {}).get("humKind") or {}).get("name") for c in "LR"]
    found = any(_ok((C.get(c) or {}).get("hum")) for c in "LR")
    other = next(((C.get(c) or {}).get("humOther") for c in "LR" if (C.get(c) or {}).get("humOther")), None)
    coarse = any((C.get(c) or {}).get("humCoarse") for c in "LR")
    hd = [["Mains", f"{_m(res['mainsHz'], 2)} Hz, as read" if _ok(res.get("mainsHz")) else f"{res.get('mains')} Hz, as set"],
          ["Weighting", wt + ": each line's power through it, the noise under it taken off"]]
    if other:
        hd.append(["Mains found", f"{_nominal(other)} Hz, not the {res.get('mains')} Hz set: set Mains frequency under Hum"])
    elif any(kinds):
        hd.append(["What kind", "mostly " + str(next(k for k in kinds if k))])
    elif coarse:
        hd.append(["Why none", "the bins are too coarse to tell hum from noise: a larger FFT"])
    elif found:
        hd.append(["What kind", "too little hum to say: under a tenth of the noise, no line 15 dB clear"])
    else:
        hd.append(["Why none", "no multiple of the mains stands clear of the noise"])
    hiss_with = [f"{c}: {_m(float((C.get(c) or {}).get('rms')), 1)} dBV" for c in "LR" if (C.get(c) or {}).get("humCoarse") or (C.get(c) or {}).get("humOther")
                 if _ok((C.get(c) or {}).get("rms"))]
    if hiss_with:
        hd.append(["Hum and hiss together", "; ".join(hiss_with)])
    if eg:
        hd.append(["Read at", "the analyzer's inputs: the DUT gain is taken off the noise alone"])
    figs.append(_fig("hum", f"Hum, every mains line, {wt}", per, True, 3, table="lines", rows=range(len(lines["rows"])), detail=hd))
    per, at = {}, []
    for c in "LR":
        b = (C.get(c) or {}).get("biggestLine")
        if clipped:
            per[c] = dash(CLIP, "clipped")
        elif isinstance(b, dict) and _ok(b.get("dbv")):
            per[c] = lvl(b["dbv"], f"{_sg(b['above'], 0)} dB over the noise round it" if _ok(b.get("above")) else "", where="at " + _hz(b.get("hz")))
            at.append(next((i for i, r in enumerate(lines["_hz"]) if _ok(b.get("hz")) and abs(r - float(b["hz"])) < 0.5), None))
        else:
            x = C.get(c) or {}
            per[c] = dash(f"mains reads {_nominal(x['humOther'])} Hz: set Mains frequency" if x.get("humOther") else
                          "bins too coarse: a larger FFT" if x.get("humCoarse") else "no mains line found",
                          "not measured" if x.get("humOther") or x.get("humCoarse") else "below the noise")
    figs.append(_fig("largestLine", "Largest mains line, unweighted", per, True, 4, table="lines", rows=[i for i in at if i is not None],
                     detail=[["Of", f"the {res.get('mains')} Hz family: the mains and its first multiples"]]
                     + ([["Read at", "the analyzer's inputs"]] if eg else [])))

    def plain(fid, key, name, card, order, detail=None, why_none="no reading"):
        figs.append(_fig(fid, name, {c: lvl((C.get(c) or {}).get(key), why_none if not _ok((C.get(c) or {}).get(key)) else "")
                                     for c in "LR"}, card, order, detail=detail))

    if res.get("weighting") != "A" or res.get("weightingUser") is True or read_det:
        plain("a", "a", "Noise, A-weighted, RMS", False, 19.5, detail=[["Band", band_words(res.get("band")) or DASH]])
    per = {}
    for c in "LR":
        x = C.get(c) or {}
        if x.get("humCoarse") and not clipped:
            per[c] = dash("not told apart from the hum: a larger FFT")
        elif x.get("hiss") is None and x.get("hissCovered") and not clipped:
            per[c] = dash("the hum's skirts hide it")
        else:
            per[c] = lvl(x.get("hiss"))
        if x.get("humOther") and per[c].get("value") is None:
            per[c] = dash(f"mains reads {_nominal(x['humOther'])} Hz: set Mains frequency")
        _leaked(per[c], x, "hiss")
    figs.append(_fig("hiss", f"Noise less the hum, {wt}", per, True, 6,
                     detail=[["What", "the band's noise with every mains line clear of it taken out"]]
                     + ([["Where a dash", "the lines' skirts through this window cover the band: a window with lower side lobes reads it"]]
                        if any((C.get(c) or {}).get("hissCovered") for c in "LR") else [])))
    # the noise's density at 1 kHz, printed no finer than it is known (referred to the device's input with an external
    # gain typed, the output's beside it); at 100 Hz and 10 kHz in "All results"
    for i, (k, card) in enumerate((("1000", True), ("100", False), ("10000", False))):
        per = {}
        for c in "LR":
            dn = (C.get(c) or {}).get("density") or {}
            inp = (dn.get("input") or {}).get(k)
            v = inp if _ok(inp) else (dn.get("at") or {}).get(k)
            hw = (dn.get("inputHw") if _ok(inp) else dn.get("atHw")) or {}
            outv = (dn.get("at") or {}).get(k)
            per[c] = (dash(CLIP, "clipped") if clipped else
                      PR.cell(float(v), PR._density(float(v), hw.get(k)), "nV/√Hz", "density", standing="measured",
                              alt=(f"{PR._density(float(outv), (dn.get('atHw') or {}).get(k))} nV/√Hz at the output" if _ok(inp) and _ok(outv) else ""))
                      if _ok(v) else dash("no reading"))
            _leaked(per[c], (C.get(c) or {}), f"density:{k}")
        figs.append(_fig(f"density:{k}", f"Noise spectral density at {_hz(float(k))}" + (", input-referred" if k == "1000" and eg else ""), per, card, 7 + i * 0.1,
                         detail=[["Referred to", f"the DUT input: the output's, less the {_db(eg, 1, signed=True)} DUT gain" if eg and k == "1000" else
                                  "the analyzer's inputs" + ("" if eg else ": type the device's gain in DUT gain (input-referred), under Display, for its input noise")]]))
    if res.get("weighting") != "C" or res.get("weightingUser") is True:
        plain("c", "c", "Noise, C-weighted, RMS", False, 20, detail=[["Band", band_words(res.get("band")) or DASH]])
    if res.get("weighting") not in (None, "None") or res.get("weightingUser") is True or read_det:
        plain("unweighted", "unweighted", "Noise, unweighted, RMS", False, 21, detail=[["Band", band_words(res.get("band")) or DASH]])
    if read_det:
        plain("rms", "rms", f"Noise, {wt}, RMS", False, 22)
        if det == "Quasi-peak":
            other_k = "detectedMean" if res.get("qpRead") == "Highest" else "detectedHighest"
            plain("qpOther", other_k, f"Noise, {wt}, quasi-peak, " + ("mean of the blocks" if other_k == "detectedMean" else "highest block"), False, 23)
    # the plain ITU-R 468 reading, RMS, wherever the run read it beside another weighting (the user's curve on the 468 too)
    if any(_ok((C.get(c) or {}).get("itu468")) for c in "LR") and (res.get("weighting") != "468" or res.get("weightingUser") is True):
        plain("itu468", "itu468", "Noise, ITU-R 468, RMS", False, 24, detail=[["Band", band_words(res.get("band")) or DASH]])
    wide = res.get("bandsWide") or [10.0, 20000.0]
    for j, (k, nm) in enumerate((("audio", "20 Hz to 20 kHz"), ("noHum", "400 Hz to 20 kHz, clear of the hum"),
                                 ("wide", f"{_hz(wide[0])} to {_hz(wide[1])}"))):
        figs.append(_fig(f"band:{k}", f"Noise, {nm}, unweighted", {c: lvl(((C.get(c) or {}).get("bands") or {}).get(k)) for c in "LR"},
                         False, 30 + j))
    per = {}
    for c in "LR":
        o = (C.get(c) or {}).get("oob")
        if clipped:
            per[c] = dash(CLIP, "clipped")
        elif isinstance(o, dict) and _ok(o.get("rms")):
            pk = o.get("peak") or {}
            per[c] = lvl(o["rms"], "a strong tone up there: oscillation?" if o.get("suspect") else "",
                         where=(f"peak {_m(pk['dbv'], 1)} dBV at {_hz(pk.get('hz'))}") if _ok(pk.get("hz")) and _ok(pk.get("dbv")) else "no peak stands clear")
        else:
            per[c] = dash(f"not seen at {_m((res.get('fs') or 48000) / 1000, 0)} kHz: 96 or 192 kHz looks further" if (res.get("fs") or 48000) <= 48000 else "nothing above the band")
    oo = next(((C.get(c) or {}).get("oob") for c in "LR" if isinstance((C.get(c) or {}).get("oob"), dict)), None) or {}
    figs.append(_fig("oob", "Out-of-band noise", per, False, 35,
                     detail=[["From", f"{_hz(oo.get('from'))} to {_hz(oo.get('to'))}"]] if _ok(oo.get("from")) and _ok(oo.get("to")) else []))
    ref = res.get("snrRef") if _ok(res.get("snrRef")) else 0.0
    snr_det = DETECTOR_WORDS.get(det, str(det).lower()) if read_det else "RMS"
    figs.append(_fig("snr", f"SNR re {_sg(ref, 1)} dBV",
                     {c: (dash(CLIP, "clipped") if clipped else PR.cell(float(C[c]["snr"]), _m(C[c]["snr"], 1), "dB", "db", standing="measured")
                          if _ok((C.get(c) or {}).get("snr")) else dash("no reading")) for c in "LR"}, True, 5, graded=True,
                     detail=[["Reference", f"{_sg(ref, 1)} dBV, set under Display"], ["Against", f"the noise, {wt}, {snr_det}"],
                             ["Read at", "the analyzer's inputs: the reference and the noise alike, the DUT gain not taken off" if eg else "the analyzer's inputs"]]))
    if res.get("rated"):
        sr = res.get("snrRated") or {}
        figs.append(_fig("snrRated", "SNR re rated output",
                         {c: PR.cell(float(sr[c]), _m(sr[c], 1), "dB", "db", standing="measured") if _ok(sr.get(c)) else dash("no reading")
                          for c in "LR"}, False, 41, detail=[["Rated output", str(res["rated"]) + " (Project page)"]]))
    if any(isinstance((C.get(c) or {}).get("blocks"), dict) for c in "LR"):
        n = ((C.get("L") or C.get("R") or {}).get("blocks") or {}).get("n")
        bdet = [["In", f"the band and weighting: {band_words(res.get('band')) or DASH}, {wt}"]]
        figs.append(_fig("blocksMax", f"Loudest of the {n} blocks" if n else "Loudest block",
                         {c: lvl(((C.get(c) or {}).get("blocks") or {}).get("max")) for c in "LR"}, False, 45, detail=bdet))
        figs.append(_fig("blocksMean", "The blocks' mean",
                         {c: lvl(((C.get(c) or {}).get("blocks") or {}).get("mean")) for c in "LR"}, False, 45.5, detail=bdet))
        b0 = (C.get("L") or C.get("R") or {}).get("blocks") or {}
        # (overlapping blocks: Welch's effective count is a spectral bin's; the band's noise readings can amount to fewer)
        over = [["Averages", f"the blocks overlap: about {_m(b0['effective'], 0)} effective averages for a spectral bin "
                             "(the band's noise readings can amount to fewer)"]] if b0.get("overlap") and _ok(b0.get("effective")) else []
        figs.append(_fig("blocksSd", "Spread over the blocks, one standard deviation",
                         {c: (dash(CLIP, "clipped") if clipped else PR.cell(float(b["sd"]), _m(b["sd"], 2), "dB", "db", standing="measured") if _ok(b.get("sd")) else dash("no reading"))
                          for c in "LR" for b in [((C.get(c) or {}).get("blocks") or {})]}, False, 46, detail=bdet + over))
    figs.append(_fig("offset", "DC at the analyzer's inputs",
                     {c: (PR.cell(float(C[c]["dc_mv"]), _sg(C[c]["dc_mv"], 2), "mV", "dc", standing="measured", why="the analyzer's own")
                          if _ok((C.get(c) or {}).get("dc_mv")) else dash("no reading")) for c in "LR"}, False, 50,
                     detail=[["Note", "the inputs are AC-coupled: a device's DC does not show"]]))
    if eg:
        # (an external gain typed: the noise card's figure is the device's input's, every other level the analyzer's
        # inputs', and each says which it is, on its card and in its Detail)
        for f in figs:
            if f["id"] not in ("noise", "hum", "largestLine") and any((c or {}).get("unit") == "dBV" for c in f["per"].values()):
                f["detail"] = list(f.get("detail") or []) + [["Read at", "the analyzer's inputs: the DUT gain is taken off the noise alone"]]
            if f["card"] and any((c or {}).get("unit") == "dBV" for c in f["per"].values()) or f["id"] == "noise":
                f["note"] = "Referred to the device's input" if f["id"] == "noise" else "At the analyzer's inputs"
    if isinstance(res.get("xcorr"), dict):             # cross-correlation: its figures beside the ordinary ones
        from . import xcorr_cards as XK
        figs = XK.place(figs, XK.figures(res, got, {f["id"]: f["name"] for f in figs}))
    tables = [lines]
    fl = _floors_table(res)
    if fl:
        tables.append(fl)
    for t in tables:
        t.pop("_hz", None)
    graded_snr = str(res.get("grade") or "").startswith("S/N")
    return {"figures": figs, "tables": tables, "gradeFigure": "snr" if graded_snr else "noise",
            "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}


def _leaked(cell: Dict[str, Any], x: Dict[str, Any], key: str) -> None:
    """A reading the analysis flagged as limited by the window's leakage (its leakLimited): said by its standing."""
    lk = x.get("leakLimited")
    if not isinstance(lk, dict) or cell.get("value") is None or cell.get("standing") != "measured":
        return
    if key in (lk.get("readings") or list((lk.get("each") or {}).keys())):
        cell.update(standing="limited by the window", why="a line leaks through the window into it")


def _nominal(hz: Any) -> str:
    return "50" if _ok(hz) and abs(float(hz) - 50) <= abs(float(hz) - 60) else "60"


def _lines_table(res: Dict[str, Any]) -> Dict[str, Any]:
    """Each mains line a row: which multiple, its frequency, each channel's level and how far over the noise beside it."""
    C = res.get("channels") or {}
    rows: Dict[int, Dict[str, Any]] = {}
    for c in "LR":
        for x in (C.get(c) or {}).get("humLines") or (C.get(c) or {}).get("lines") or []:
            if not isinstance(x, dict) or not _ok(x.get("hz")):
                continue
            n = int(x.get("n") or round(float(x["hz"]) / float(res.get("mainsHz") or res.get("mains") or 60)))
            rows.setdefault(n, {"hz": float(x["hz"])})[c] = x
    head = ["Line", "Frequency", "L", "R", "L", "R"]
    out = []
    hz = []
    for n in sorted(rows):
        r = rows[n]
        hz.append(r["hz"])
        out.append([("The mains" if n == 1 else f"{n} × the mains"), SW._hz_col(r["hz"])]
                   + [_db((r.get(c) or {}).get("dbv"), 1, unit="dBV") for c in "LR"]
                   + [_db((r.get(c) or {}).get("above"), 0, signed=True) for c in "LR"])
    return {"id": "lines", "title": "Mains hum, line by line, unweighted", "head": head, "top": [["", 2], ["Level", 2], ["Over the noise round it", 2]],
            "numeric": [1, 2, 3, 4, 5], "rows": out, "_hz": hz,
            "empty": "No line of the mains stood clear of the noise."}


def _floors_table(res: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    fl = res.get("floors") or {}
    if not isinstance(fl, dict) or not fl:
        return None
    rows = []
    for k in sorted(fl, key=lambda r: float(r)):
        x = fl[k] or {}
        rows.append([f"{_sg(float(k), 0)} dBV"] + [_db(x.get(c), 1, unit="dBV") for c in "LR"])
    # (each a short reading of the same input on another range, the device connected: higher ranges, more noise)
    return {"id": "floors", "title": "The noise read on each input range", "head": ["Input range", "L", "R"],
            "numeric": [1, 2], "rows": rows}


# -- Intermodulation ------------------------------------------------------------------------------------------------------

STD_WORDS = {"Custom": "your pair", "Multitone": "multitone", "NPR": "noise power ratio", "Three-tone": "three tones"}


def _pct_alt(v: float, b: str = "") -> str:
    return PR._pct(v, b)


def _imd_cell(x: Dict[str, Any], key: str = "imd") -> Dict[str, Any]:
    """An IMD reading as the tile read it: a figure; a range where the products under the noise could add 0.5 dB or more;
    below the noise, its bound; a dash with why where no signal or the reading is not given."""
    if x.get("noSignal"):
        return dash("no signal on this input")
    if x.get("imdNotGiven"):
        return dash("not given: " + NOT_GIVEN.get(x["imdNotGiven"], "not given"))
    v, mx = x.get(key), x.get("imdMax")
    if _ok(v) and key == "imd" and x.get("imdAtMost"):
        # (noise power ratio: a line fills the worst notch, so its −NPR is only what IMD is at most)
        return PR.cell(float(v), _lt(float(v), 1), "dB", "ratio", bound="<", standing="a bound",
                       why=_line_words(x) + " fills a notch", alt=_pct_alt(PR._outward(float(v), 1, True), "<"))
    if _ok(v) and key == "imd" and _ok(mx) and float(mx) - float(v) >= 0.5:
        n, k = x.get("productsRead"), x.get("productsSeen")
        return PR.cell(float(v), f"{_m(v, 1)} to {_m(PR._outward(float(mx), 1, True), 1)}", "dB", "ratio", standing="between",
                       interval=[float(v), float(mx)], why=f"{int(n) - int(k)} of {int(n)} products under the noise" if _ok(n) and _ok(k) else "",
                       alt=_pct_alt(v))
    if _ok(v):
        return PR.cell(float(v), _m(v, 1), "dB", "ratio", standing="measured", alt=_pct_alt(v))
    b = x.get("bound") if _ok(x.get("bound")) else x.get("floor")
    if _ok(b):
        return PR.cell(float(b), _lt(float(b), 1), "dB", "ratio", bound="<", standing="below the noise",
                       why="no product above the noise", alt=_pct_alt(PR._outward(float(b), 1, True), "<"))
    return dash("no product above the noise", "below the noise")


def _line_words(x: Dict[str, Any]) -> str:
    """What fills a noise power ratio's notch, as its check and its notch's row call it: a line standing on its own, or
    a hum line."""
    return "a line" if any(n.get("nprAtLeast") and n.get("lineAlone") for n in x.get("notches") or [] if isinstance(n, dict)) else "a hum line"


NOT_GIVEN = {"humOnTone": "a hum line on or beside a tone's bin", "humLeft": "a hum line left in, the hum left out"}


def _product_words(name: str, kind: str) -> str:
    """A product by its formula: "f2 − 2 f1" (a sideband of the high tone), "2 f1 − f2" (a difference product)."""
    m = re.fullmatch(r"(\d+), ([−+-])(\d+)×", str(name))
    if m:
        k = int(m.group(3))
        return f"f2 {'−' if m.group(2) in '−-' else '+'} {'' if k == 1 else str(k) + ' '}f1"
    return {"d2": "f2 − f1", "d3 low": "2 f1 − f2", "d3 high": "2 f2 − f1", "d4 low": "3 f1 − f2", "d4 high": "3 f2 − f1"}.get(str(name), str(name))


def _products_table(res: Dict[str, Any], x_of=None) -> Dict[str, Any]:
    C = res.get("channels") or {}
    by: Dict[str, Dict[str, Any]] = {}
    for c in _played(res):
        for p in (C.get(c) or {}).get("products") or []:
            if not isinstance(p, dict):
                continue
            r = by.setdefault(str(p.get("name")), {"p": p})
            r[c] = p
    rows = []
    seen = False                                   # (a bound worked out from the gate a product had to pass)
    for nm, r in sorted(by.items(), key=lambda t: (int(t[1]["p"].get("order") or 0), float(t[1]["p"].get("hz") or 0))):
        p = r["p"]
        cells = []
        for c in "LR":
            q = r.get(c)
            if not q:
                cells.append(DASH)
            elif _ok(q.get("dbc")):
                cells.append(_db(q["dbc"], 1))
            elif _ok(product_bound(q)):
                seen = seen or _ok(q.get("seenDb"))
                cells.append("< " + _db(PR._outward(float(product_bound(q)), 0, True), 0))
            else:
                cells.append(DASH)
        rows.append([f"d{int(p.get('order'))}" if _ok(p.get("order")) else DASH, _product_words(nm, res.get("kind")),
                     SW._hz_col(p.get("hz"))] + cells)
    under = any("<" in str(x) for r in rows for x in r)
    return {"id": "products", "title": "The products, one by one", "head": ["Order", "Product", "Frequency", "L", "R"],
            "top": [["", 3], ["Against " + str(res.get("reference") or "the tones"), 2]], "numeric": [2, 3, 4], "rows": rows,
            # (0.52.0) as Three-tone's table says it: a product under the noise lies below the level it would be seen at
            "note": ("<: under the noise there, below the level a product must pass to be seen." if seen
                     else "<: under the noise there, the bound it lies below.") if under else "",
            "empty": "No product was read one by one in this run."}


# (0.52.0) a two-tone product's level against the tones is saved to 0.1 dB, the gate it had to pass as dB over the noise
# to 0.1 dB: worked out from the two, the level it would be seen at may lie this far from the figure (both roundings)
PRODUCT_BOUND_SLACK_DB = 0.11


def product_bound(q: Dict[str, Any]) -> Optional[float]:
    """(0.52.0) What a product under the noise lies below, in dB against the run's reference: the level a product must
    pass to be seen there, as Three-tone's products give it (boundDbc); for a pair's product, which saves its noise
    (floorDbc) and the gate over it (seenDb, as 10 log10 (1 + gate)) but no threshold of its own, the noise times the
    gate, taken PRODUCT_BOUND_SLACK_DB higher for the two figures' rounding; a run saved with neither, its noise."""
    if _ok(q.get("boundDbc")):
        return float(q["boundDbc"])
    if not _ok(q.get("floorDbc")):
        return None
    if _ok(q.get("seenDb")) and float(q["seenDb"]) > 0:
        gate = 10 ** (float(q["seenDb"]) / 10) - 1
        if gate > 0:
            return float(q["floorDbc"]) + 10 * math.log10(gate) + PRODUCT_BOUND_SLACK_DB
    return float(q["floorDbc"])


THREE_GROUP = {"d2": "Second order", "d3": "Third order", "beat": "Triple beat"}


def _three_products_table(res: Dict[str, Any]) -> Dict[str, Any]:
    """Three-tone: every product of the orders read, one a row: its formula, its group, where it fell, its level against
    the reference and in dBV per channel, and a note: why it was left out of the totals where it can't be read alone, or
    that it lies on a mains multiple (read and counted, as CCIF's 1 kHz product is, but a hum line there adds to it).
    Under the noise a product lies below its detection threshold (boundDbc; a run from before it was kept: the noise)."""
    C = res.get("channels") or {}
    by: Dict[str, Dict[str, Any]] = {}
    for c in _played(res):
        for p in (C.get(c) or {}).get("products") or []:
            if isinstance(p, dict):
                r = by.setdefault(str(p.get("name")), {"p": p})
                r[c] = p
    order = {"d2": 0, "d3": 1, "beat": 2}
    rows = []
    for nm, r in sorted(by.items(), key=lambda t: (order.get(str(t[1]["p"].get("cls")), 3), float(t[1]["p"].get("hz") or 0))):
        p = r["p"]
        dbc, dbv = [], []
        for c in "LR":
            q = r.get(c)
            bound = (q or {}).get("boundDbc") if _ok((q or {}).get("boundDbc")) else (q or {}).get("floorDbc")
            if not q or q.get("on"):
                dbc.append(DASH)
                dbv.append(DASH)
            elif _ok(q.get("dbc")):
                dbc.append(_db(q["dbc"], 1))
                dbv.append(_db(q.get("dbv"), 1, unit="dBV") if _ok(q.get("dbv")) else DASH)
            elif _ok(bound):
                dbc.append("< " + _db(PR._outward(float(bound), 0, True), 0))
                dbv.append(DASH)
            else:
                dbc.append(DASH)
                dbv.append(DASH)
        why = str(p.get("why") or "")
        note = ("Excluded: " + why) if why else (str(p["hum"])[:1].upper() + str(p["hum"])[1:] + ": may include hum") if p.get("hum") else ""
        rows.append([nm, THREE_GROUP.get(str(p.get("cls")), DASH), SW._hz_col(p.get("hz"))] + [dbc[0], dbv[0], dbc[1], dbv[1]] + [note])
    names = "f1, f2 and f3 are the lower, middle and upper tone"
    return {"id": "products", "title": "The products, one by one", "head": ["Product", "Group", "Frequency", "dB", "dBV", "dB", "dBV", "Note"],
            "top": [["", 3], ["L", 2], ["R", 2], ["", 1]], "numeric": [2, 3, 4, 5, 6], "rows": rows,
            "note": (names + ". dB against " + str(res.get("reference") or "the tones") + "; dBV as read. Excluded: not in the totals."
                     + (" <: under the noise there, below the level a product must pass to be seen." if any("<" in str(x) for r in rows for x in r) else "")),
            "empty": "No product was read in this run."}


def _imd_three(res: Dict[str, Any], per, level_fig: Dict[str, Any]) -> Dict[str, Any]:
    """Three-tone: the total, each order's and the triple beats', every product a row, each tone's level."""
    C = res.get("channels") or {}
    t3 = res.get("tones3") or {}
    hz = list(t3.get("hz") or [res.get("f1"), res.get("f2"), res.get("f3")])
    rel = list(t3.get("relDb") or [0.0, 0.0, 0.0])
    tones = ", ".join(_hz(f) for f in hz[:2]) + " and " + _hz(hz[2]) if len(hz) == 3 else DASH
    levels = ("equal" if all(_ok(v) and abs(float(v)) < 0.005 for v in rel)
              else f"middle tone {_sg(rel[1], 1)} dB, upper tone {_sg(rel[2], 1)} dB against the lower")
    ref = str(res.get("reference") or DASH)
    top = int(res["maxOrder"]) if _ok(res.get("maxOrder")) else 3
    prod = _three_products_table(res)
    rows_of = lambda grp: [i for i, r in enumerate(prod["rows"]) if r[1] in grp]           # noqa: E731

    def total(k: str):
        def fn(x, c):
            t = dict((x.get("totals") or {}).get(k) or {}, noSignal=x.get("noSignal"))
            if k in ("d3", "beat") and top < 3:
                return dash("not read: up to order 2 chosen")
            if not t.get("productsRead") and not x.get("noSignal"):
                return dash("no product of it can be read alone")
            return _imd_cell(t)
        return fn

    def read_words(k: str) -> str:
        p0 = next(((C.get(c) or {}).get("products") for c in _played(res) if isinstance((C.get(c) or {}).get("products"), list)), None) or []
        grp = {"imd": ("d2", "d3", "beat"), "d2": ("d2",), "d3": ("d3", "beat"), "beat": ("beat",)}[k]
        ps = [p for p in p0 if isinstance(p, dict) and p.get("cls") in grp]
        n_read = sum(1 for p in ps if not p.get("on"))
        return f"{n_read} of {len(ps)} read alone" if ps else DASH
    figs = [_fig("imd", "Three-tone IMD", per(total("imd")), True, 1, graded=True, table="products", rows=rows_of(("Second order", "Third order", "Triple beat")),
                 detail=[["Tones", f"{tones}, {levels}"], ["Against", ref], ["Products added", "every product added as a power"],
                         ["Orders read", "2 and 3" if top >= 3 else "2"], ["Products", read_words("imd")]]),
            _fig("d2", "Second-order IMD", per(total("d2")), True, 2, table="products", rows=rows_of(("Second order",)),
                 detail=[["Products", "sums and differences of two tones: " + read_words("d2")], ["Against", ref]]),
            _fig("d3", "Third-order IMD", per(total("d3")), True, 3, table="products", rows=rows_of(("Third order", "Triple beat")),
                 detail=[["Products", "2 f1 − f2 and the like, and the triple beats: " + (read_words("d3") if top >= 3 else "not read: up to order 2 chosen")],
                         ["Against", ref]]),
            _fig("beat", "Triple beat", per(total("beat")), True, 4, table="products", rows=rows_of(("Triple beat",)),
                 detail=[["Products", "f1 ± f2 ± f3: " + (read_words("beat") if top >= 3 else "not read: up to order 2 chosen")], ["Against", ref]])]
    figs[0].update(hover="Every product of the three tones against the reference, added as powers.", topic="card_imd3")
    figs[1].update(hover="The sums and differences of two tones alone, against the reference.", topic="card_imd3_orders")
    figs[2].update(hover="Every third-order product, triple beats included, against the reference.", topic="card_imd3_orders")
    figs[3].update(hover="The products f1 ± f2 ± f3 alone, against the reference.", topic="card_imd3_beat")
    for i, fid in enumerate(("tone1", "tone2", "tone3")):
        figs.append(_fig(fid, ("Lower tone", "Middle tone", "Upper tone")[i], per(lambda x, c, fid=fid: PR.cell(float(x[fid]), _m(x[fid], 1), "dBV", "level", standing="measured")
                                                   if _ok(x.get(fid)) else dash("no reading")), False, 30 + i,
                         detail=[["Frequency", _hz(hz[i]) if i < len(hz) else DASH]]))
        figs[-1].update(hover=f"The {('lower', 'middle', 'upper')[i]} tone's level as it came back.", topic="card_imd3_tones")
    figs.append(level_fig)
    return {"figures": figs, "tables": [prod], "gradeFigure": "imd", "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}


def _imd(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    played = _played(res)
    std, mode = str(res.get("std") or ""), str(res.get("mode") or "Single")
    figs: List[Dict[str, Any]] = []
    tables: List[Dict[str, Any]] = []
    clipped = res.get("overloaded") is True

    sweep = mode != "Single"

    def lvl_cell(v) -> Dict[str, Any]:
        return PR.cell(float(v), _m(v, 1), "dBV", "level", standing="measured", alt=_volts(float(v))) if _ok(v) else dash("no reading")

    def per(fn):
        # (a single reading of a clipped input is no reading of the device; a sweep's clipped step is its own row's,
        # never a blank over the steps read before it)
        return {c: (dash(PR.CLIPPED_WHY, "clipped") if clipped and not sweep and c in played else fn(C.get(c) or {}, c)) if c in played
                else dash("not playing") for c in "LR"}

    def lv_alt(x):
        return f"RMS {_m(x['rms'], 1)} dBV" if _ok(x.get("rms")) and std in ("Multitone", "NPR") else ""
    level_fig = _fig("level", "Level (equivalent sine)", per(lambda x, c: (
        PR.cell(float(x["watts"]), T.num(float(x["watts"]), "W"), "", "watts", standing="measured", alt=lv_alt(x) or _db(x.get("level"), 2, unit="dBV"))
        if _ok(x.get("watts")) else PR.cell(float(x["level"]), _m(x["level"], 2), "dBV", "level", standing="measured",
                                            alt=lv_alt(x) or _volts(float(x["level"]))) if _ok(x.get("level")) else dash("no reading"))),
        True, 8, detail=([["Load", f"{res['loadOhms']:g} Ω"]] if _ok(res.get("loadOhms")) else [])
        + ([["Crest factor", f"{_m(res['crestDb'], 1)} dB as played"]] if _ok(res.get("crestDb")) else [])
        + [["What", "the sine with the same peak as the signal played"]])
    if mode != "Single":
        return _imd_sweep(res, figs, tables, per)
    if std == "Multitone":
        figs.append(_fig("imd", "TD+N, multitone", per(lambda x, c: _imd_cell(x)), True, 1, graded=True,
                         detail=[["Tones", f"{res.get('tonesN')} tones, " + ("the number typed, logarithmically spaced" if res.get("mtCount") else f"{res.get('mtDensity') or 3} to an octave")
                                  + f", {_hz(res.get('f1'))} to {_hz(res.get('f2'))}"],
                                 ["Hum", "counted in TD+N" if res.get("humInTdn") is True else "left out" if res.get("humInTdn") is False else DASH]]))
        for fid, key, name in (("even", "even", "Even orders"), ("odd", "odd", "Odd orders")):
            figs.append(_fig(fid, name, per(lambda x, c, key=key: PR.cell(float(x[key]), _m(x[key], 1), "dB", "ratio", standing="measured", alt=_pct_alt(x[key]))
                                            if _ok(x.get(key)) else dash("below the noise", "below the noise")), True, 2 if fid == "even" else 3))
        def hum_said(x):
            h = x.get("hum") or {}
            return ("a line left in" if x.get("humLeft") else "a line's level not known" if h.get("unread") else
                    f"{_m(h['dbv'], 1)} dBV" + (f" ± {_m(h['pm'], 1)} dB" if _ok(h.get("pm")) and float(h["pm"]) >= 0.1 else "") if _ok(h.get("dbv")) else "")
        hums = [f"{c}: {hum_said(C.get(c) or {})}" for c in played if hum_said(C.get(c) or {})]
        figs.append(_fig("noiseWith", "Noise, with the tones playing", per(lambda x, c: PR.cell(float(x["noise"]), _m(x["noise"], 1), "dB", "ratio", standing="measured",
                                                                                                 alt=_db(x.get("noiseDbv"), 1, unit="dBV"))
                                                                            if _ok(x.get("noise")) else dash("a hum line left in" if x.get("humLeft") else
                                                                                                             "the hum's level not known" if (x.get("hum") or {}).get("unread") else
                                                                                                             "no noise above the floor")), False, 19.5,
                         detail=[["Read in", "the odd bins, which no product reaches, " + ("the hum fitted and counted" if res.get("humInTdn") is True else "the hum left out")
                                  + ": against the tones"]] + ([["Hum", "; ".join(hums)]] if hums else [])))
        figs.append(_fig("noiseOff", "Noise, with nothing playing", per(lambda x, c: lvl_cell(x.get("noiseOff"))), False, 19.6,
                         detail=[["Read", "the same bins with the outputs silent: noise above it comes with the signal"]]))
        figs.append(_fig("td", "Multitone TD", per(lambda x, c: PR.cell(float(x["td"]), _m(x["td"], 1), "dB", "ratio", standing="measured", alt=_pct_alt(x["td"]))
                                                                             if _ok(x.get("td")) else dash("no product above the noise", "below the noise")), False, 19.7))
        xt = res.get("crosstalk") or {}
        if xt:
            pe = {}
            for d, k in (("L→R", "LR"), ("R→L", "RL")):
                x = xt.get(k) or {}
                wst = x.get("worst") or {}
                if x.get("noSignal"):
                    pe[d] = dash(f"no signal on IN {k[0]}")
                elif _ok(wst.get("db")):
                    pe[d] = (PR.cell(float(wst["db"]), _lt(wst["db"], 1), "dB", "db", bound="<", standing="a bound", why="no tone leaks more than this",
                                     where="a bound set at " + _hz(wst.get("hz"))) if wst.get("bound") else
                             PR.cell(float(wst["db"]), _m(wst["db"], 1), "dB", "db", standing="measured", where="at " + _hz(wst.get("hz"))))
                elif _ok(x.get("floorWorst")):
                    pe[d] = PR.cell(float(x["floorWorst"]), _lt(x["floorWorst"], 0), "dB", "db", bound="<", standing="below the noise", why="no tone leaked above the noise")
                else:
                    pe[d] = dash("below the noise", "below the noise")
            figs.append(_fig("xtalk", "Crosstalk, worst tone", pe, True, 5, detail=[["How", "the multitone on one output alone, each way"]]
                             + ([["<", "too near the noise to read closer: no tone leaks more than this"]] if any(
                                 (xt.get(k) or {}).get("worst", {}) and (xt.get(k) or {}).get("worst", {}).get("bound") for k in ("LR", "RL")) else [])))
        figs[0].update(hover="Distortion and noise in the gaps between the tones, against them.", topic="imd_multi")
        if any("snr" in (C.get(c) or {}) for c in "LR"):
            figs.append(_fig("snr", "SNR, the tones against silence", per(lambda x, c: PR.cell(float(x["snr"]), _m(x["snr"], 1), "dB", "db", standing="measured",
                                                                                               where=("as a sine of the same peak " + _m(x["snrSine"], 1) + " dB") if _ok(x.get("snrSine")) else "")
                                                                          if _ok(x.get("snr")) else dash("no signal on this input" if x.get("noSignal") else "no reading")), True, 6,
                             detail=[["Against", "the noise with nothing playing" + (", its hum counted" if res.get("humInTdn") is True else ", the hum left out" if res.get("humInTdn") is False else "")]]))
        from . import readings as RD                         # (the reference tone as played, as the readings name it)
        for fid, key, name in (("flatMin", "flatMin", "Response across the tones, lowest"), ("flatMax", "flatMax", "Response across the tones, highest")):
            figs.append(_fig(fid, name, per(lambda x, c, key=key: PR.cell(float(x[key]), _sg(x[key], 1), "dB", "db", standing="measured")
                                            if _ok(x.get(key)) else dash("no reading")), False, 20 if fid == "flatMin" else 21,
                             detail=[["Against", ("the tone at " + _hz(RD._mt_ref_hz(res)) + ", the nearest 1 kHz") if res.get("mtCount") and RD._mt_ref_hz(res)
                                      else "the tone nearest 1 kHz"]]))
        figs.append(_fig("gain1k", "Gain at the tone nearest 1 kHz", per(lambda x, c: PR.cell(float(x["gain1k"]), _sg(x["gain1k"], 2), "dB", "db", standing="measured")
                                                                          if _ok(x.get("gain1k")) else dash("no reading")), False, 22))
        for f in figs:
            if f["id"] == "snr":
                f.update(hover="The tones' RMS against the noise with nothing playing.", topic="imd_multi")
        figs.append(level_fig)
        tables.append(_gaps_table(res))
        return {"figures": figs, "tables": tables, "gradeFigure": "imd", "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}
    if std == "NPR":
        def npr(x, c):
            v = x.get("npr")
            if not _ok(v):
                return dash("no signal on this input" if x.get("noSignal") else "no reading")
            nts = [n for n in x.get("notches") or [] if _ok(n.get("npr"))]
            wst = min(nts, key=lambda n: n["npr"]) if nts else {}
            dp = 1 if _ok(wst.get("bins")) and 1.96 * 4.343 / math.sqrt(float(wst["bins"])) < 1 else 0
            if x.get("nprAtLeast"):
                return PR.cell(float(v), ">" + _m(PR._outward(float(v), dp, False), dp), "dB", "db", bound=">", standing="a bound",
                               why=("a line" if wst.get("lineAlone") else "a hum line") + " fills that notch", where="at " + _hz(wst.get("hz")))
            return PR.cell(float(v), _m(v, dp), "dB", "db", standing="measured", where="at " + _hz(wst.get("hz")))
        figs.append(_fig("npr", "Noise power ratio, worst notch", per(npr), True, 1, graded=True, table="notches",
                         detail=[["Signal", "pink noise with three notches; higher is cleaner"]]))
        figs.append(level_fig)
        tables.append(_notches_table(res))
        return {"figures": figs, "tables": tables, "gradeFigure": "npr", "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}
    if std == "Three-tone" and not sweep:
        return _imd_three(res, per, level_fig)
    # a pair of tones: its IMD, its orders, the largest higher order; the products one by one
    sums = {"am": "AM only, each pair as a demodulator reads it", "power": "every product added as powers",
            "volts": "an order's products added as voltages, the orders as powers"}
    k0 = (C.get(played[0]) or {}).get("summing")
    # (a run kept before the summation method was kept with it: the method it was made with, said to be inferred)
    inf = next((x for x in PR.inferred_of("imd", got) if x["key"] == "sum"), None)
    added = sums.get(k0, str(res.get("summing") or DASH))
    if inf is not None:
        from . import settings as ST
        added = f"{sums['power' if inf['value'] == 'Powers' else 'volts']} ({ST.INFERRED_WORD})"
    name = "IMD, " + STD_WORDS.get(std, std)
    figs.append(_fig("imd", name, per(lambda x, c: _imd_cell(x)), True, 1, graded=True, table="products",
                     detail=[(["Signal", f"a {_hz(res.get('f1'))} square wave and a {_hz(res.get('f2'))} sine" + (f", {res['ratio']:g} : 1" if _ok(res.get("ratio")) else "")]
                              if res.get("kind") == "DIM" else
                              ["Tones", f"{_hz(res.get('f1'))} and {_hz(res.get('f2'))}" + (f", {res['ratio']:g} : 1" if _ok(res.get("ratio")) else "")
                               + (f", off the {res['offMains']} Hz mains" if res.get("offMains") else "")]),
                             ["Against", str(res.get("reference") or DASH)], ["Products added", added],
                             ["Orders read", f"2 to {res['maxOrder']}" if _ok(res.get("maxOrder")) else DASH]]))
    chosen = res.get("maxOrder") if _ok(res.get("maxOrder")) else None

    def order(k: int):
        def fn(x, c):
            if x.get("noSignal"):
                return dash("no signal on this input")
            v = (x.get("orders") or {}).get(str(k)) if (x.get("orders") or {}).get(str(k)) is not None else x.get(f"d{k}")
            if _ok(v):
                return PR.cell(float(v), _m(v, 1), "dB", "ratio", standing="measured", alt=_pct_alt(v))
            if chosen is not None and chosen < k:
                return dash(f"not read: up to order {int(chosen)} chosen")
            ps = x.get("products")
            if isinstance(ps, list) and not any(isinstance(p, dict) and p.get("order") == k for p in ps):
                return dash("not read for this pair")
            b = (x.get("orderBounds") or {}).get(str(k))
            if _ok(b):                                 # (its standing says where it lies: no second word, no percentage)
                return PR.cell(float(b), _lt(b, 1), "dB", "ratio", bound="<", standing="below the noise")
            return dash("below the noise", "below the noise")
        return fn
    prod = _products_table(res)
    rows_of = lambda k: [i for i, r in enumerate(prod["rows"]) if r[0] == f"d{k}"]           # noqa: E731
    if res.get("kind") == "DIM":
        def nine(x, c):
            if x.get("noSignal"):
                return dash("no signal on this input")
            ps = x.get("products") or []
            seen = sorted([p for p in ps if _ok(p.get("dbc"))], key=lambda p: -float(p["dbc"]))
            if not ps:
                return dash("no reading")
            return PR.cell(len(seen), f"{len(seen)} of {len(ps)}", "", "count", standing="measured", word=f"{len(seen)} of {len(ps)}",
                           where=(f"largest {_m(seen[0]['dbc'], 1)} dB at {_hz(abs(float(seen[0]['hz'])))}" if seen and _ok(seen[0].get("hz"))
                                  else "" if seen else "all below the noise"))
        figs.append(_fig("dimSeen", "Products clear of the floor", per(nine), True, 2, table="products",
                         detail=[["How", "the sine against each harmonic of the square: the nine products the standard names"]]))
    else:
        p0 = next(((C.get(c) or {}).get("products") for c in played if isinstance((C.get(c) or {}).get("products"), list)), None) or []

        def order_where(k: int) -> str:
            """The products an order read, by frequency (each at its positive frequency), as the d2 and d3 tiles named them."""
            if chosen is not None and chosen < k:
                return ""
            ps = [p for p in p0 if isinstance(p, dict) and p.get("order") == k and _ok(p.get("hz"))]
            if res.get("kind") != "Difference" and k in (2, 3):
                return ("the first sidebands, ±" if k == 2 else "the second sidebands, ±2 × ") + _hz(res.get("f1"))
            if not ps:
                return ""
            hz = " and ".join(_hz(abs(float(p["hz"]))) for p in ps)
            return ("at " + hz) + (", one product read" if len(ps) == 1 and k == 3 else "")
        for k, fid, nm in ((2, "d2", "Second order, d2"), (3, "d3", "Third order, d3")):
            f = _fig(fid, nm, per(order(k)), True, k, table="products", rows=rows_of(k),
                     detail=[["Products", order_where(k) or ("not read: up to order " + str(int(chosen)) + " chosen" if chosen is not None and chosen < k else "not read for this pair")],
                             ["Against", str(res.get("reference") or DASH)]])
            w = order_where(k)
            for c in f["per"].values():
                if (c or {}).get("value") is not None and w:
                    c["where"] = w
            figs.append(f)
    highs = sorted({int(k) for c in played for k in ((C.get(c) or {}).get("orders") or {}) if str(k).isdigit() and int(k) > 3})
    if highs:
        def higher(x, c):
            if x.get("noSignal"):
                return dash("no signal on this input")
            o, ob = x.get("orders") or {}, x.get("orderBounds") or {}
            seen = [k for k in highs if _ok(o.get(str(k)))]
            # an order under the noise may be larger than the largest found: its bound beside it, rounded outward
            unseen = [float(ob[str(k)]) for k in highs if not _ok(o.get(str(k))) and _ok(ob.get(str(k)))]
            top = max(unseen) if unseen else None
            if seen:
                k = max(seen, key=lambda k: o[str(k)])
                return PR.cell(float(o[str(k)]), _m(o[str(k)], 1), "dB", "ratio", standing="measured", alt=_pct_alt(o[str(k)]),
                               where=f"order {k}, the largest found", why=(f"the others {_lt(math.ceil(top), 0)} dB" if top is not None and top > float(o[str(k)]) else ""))
            if top is not None:
                return PR.cell(top, _lt(math.ceil(top), 0), "dB", "ratio", bound="<", standing="below the noise", why="every higher order")
            return dash("below the noise", "below the noise")
        figs.append(_fig("higher", "Largest higher order", per(higher), True, 4, table="products",
                         rows=[i for k in highs for i in rows_of(k)], detail=[["Orders", ", ".join(str(k) for k in highs)]]))
    if res.get("kind") == "Sidebands" and any(isinstance((C.get(c) or {}).get("amfm"), dict) for c in played):
        for fid, key, bk, name in (("am", "am", "amBound", "AM component"), ("fm", "fm", "fmBound", "FM component")):
            def part(x, c, key=key, bk=bk):
                s = x.get("amfm") or {}
                if _ok(s.get(key)):
                    return PR.cell(float(s[key]), _m(s[key], 1), "dB", "ratio", standing="measured", alt=_pct_alt(s[key]))
                if _ok(s.get(bk)):
                    return PR.cell(float(s[bk]), _lt(s[bk], 0), "dB", "ratio", bound="<", standing="below the noise")
                return dash("no sideband clear of the noise", "below the noise")
            figs.append(_fig(fid, name, per(part), False, 20 if fid == "am" else 21, detail=[["Against", "the high tone"]]))
    for fid, key, name in (("tone1", "tone1", "Lower tone"), ("tone2", "tone2", "Upper tone")):
        figs.append(_fig(fid, name, per(lambda x, c, key=key: PR.cell(float(x[key]), _m(x[key], 1), "dBV", "level", standing="measured")
                                        if _ok(x.get(key)) else dash("no reading")), False, 30 if fid == "tone1" else 31,
                         detail=[["Frequency", _hz(res.get("f1" if fid == "tone1" else "f2"))]]))
    figs.append(level_fig)
    tables.append(prod)
    return {"figures": figs, "tables": tables, "gradeFigure": "imd", "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}


def _sig3(x: float, u: str, n: int = 3) -> Tuple[str, str]:
    """A level refined to 0.1 dB in watts or volts: three figures (n where more tell two apart) and a prefix (tiles.js's
    sig3)."""
    return ((PR._plain(x, n), u) if x >= 1 else (PR._plain(x * 1e3, n), "m" + u) if x >= 1e-3 else (PR._plain(x * 1e6, n), "µ" + u))


def _gaps_table(res: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    segs = {c: (C.get(c) or {}).get("segments") or [] for c in "LR"}
    n = max(len(v) for v in segs.values()) if segs else 0
    rows = []
    for i in range(n):
        s = next((segs[c][i] for c in "LR" if i < len(segs[c])), {})
        cells = []
        for c in "LR":
            x = segs[c][i] if i < len(segs[c]) else {}
            cells.append(_db(x.get("tdn"), 1) if _ok(x.get("tdn")) else DASH)
        rows.append([f"{_hz(s.get('lo'))} to {_hz(s.get('hi'))}"] + cells + ["hum line in it" if any((segs[c][i] if i < len(segs[c]) else {}).get("hum") for c in "LR") else ""])
    return {"id": "gaps", "title": "Between the tones, gap by gap", "head": ["Gap", "L", "R", "Note"], "top": [["", 1], ["TD+N", 2], ["", 1]],
            "numeric": [1, 2], "rows": rows, "empty": "No gap was read in this run."}


def _notches_table(res: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    nts = {c: (C.get(c) or {}).get("notches") or [] for c in "LR"}
    n = max(len(v) for v in nts.values()) if nts else 0
    rows = []
    for i in range(n):
        x0 = next((nts[c][i] for c in "LR" if i < len(nts[c])), {})
        cells, notes = [], []
        for c in "LR":
            x = nts[c][i] if i < len(nts[c]) else {}
            v = x.get("npr")
            if not _ok(v):
                cells.append(DASH)
            else:
                dp = 1 if _ok(x.get("bins")) and 1.96 * 4.343 / math.sqrt(float(x["bins"])) < 1 else 0
                cells.append((">" + _m(PR._outward(float(v), dp, False), dp) if x.get("nprAtLeast") else _m(v, dp)) + " dB")
            if x.get("nprAtLeast"):
                notes.append(f"{c}: {'a line' if x.get('lineAlone') else 'a hum line'} fills it")
            elif x.get("humIn"):
                notes.append(f"{c}: hum taken out")
        rows.append([SW._hz_col(x0.get("hz"))] + cells + ["; ".join(notes)])
    return {"id": "notches", "title": "Each notch", "head": ["Notch", "L", "R", "Note"], "top": [["", 1], ["Noise power ratio", 2], ["", 1]],
            "numeric": [1, 2], "rows": rows, "empty": "No notch was read.",
            "note": "Each notch is given to the decimals its bins allow: a narrow notch's figure scatters more."}


def _imd_sweep(res, figs, tables, per) -> Dict[str, Any]:
    C = res.get("channels") or {}
    played = _played(res)
    across = res.get("mode") == "Frequency"
    steps = [st for st in res.get("steps") or [] if isinstance(st, dict)]
    xs = [((float(st["f1"]) + float(st["f2"])) / 2 if across and _ok(st.get("f1")) and _ok(st.get("f2")) else st.get("dbv")) for st in steps]
    said = [(f"{_hz(st.get('f1'))} and {_hz(st.get('f2'))}" if across else _db(st.get("dbv"), 2, signed=True, unit="dBV")) for st in steps]
    rows, flags = [], []
    # (the orders' columns where a step read one: a multitone's or a noise power ratio's steps have none)
    keys = ["imd"] + [k for k in ("d2", "d3") if any(isinstance(st.get(c), dict) and (_ok(st[c].get(k)) or _ok((st[c].get("orderBounds") or {}).get(k[1])))
                                                   for st in steps for c in played)]
    if res.get("std") == "Three-tone":            # (three tones: the triple beats' column too)
        keys.append("beat")
    for i, st in enumerate(steps):
        r = [said[i]]
        for key in keys:
            for c in "LR":
                x = st.get(c) if c in played else None
                if not isinstance(x, dict):
                    r.append(DASH)
                    continue
                if key == "imd":
                    cl = _imd_cell(x, key)
                    r.append(DASH if cl.get("value") is None else (cl["text"] if cl["text"].startswith("<") else cl["text"] + " dB"))
                    continue
                b = ((x.get("totals") or {}).get("beat") or {}).get("bound") if key == "beat" else (x.get("orderBounds") or {}).get(key[1])
                r.append(_db(x[key], 1) if _ok(x.get(key)) else ("< " + _db(PR._outward(float(b), 0, True), 0)) if _ok(b) else DASH)
        note = []
        if st.get("overloaded"):
            note.append("input overloaded")
        if any(isinstance(st.get(c), dict) and st[c].get("noSignal") for c in played):
            note.append("no signal on " + " and ".join(c for c in played if isinstance(st.get(c), dict) and st[c].get("noSignal")))
        if _ok(st.get("inputRange")) and i and _ok(steps[i - 1].get("inputRange")) and st["inputRange"] != steps[i - 1]["inputRange"]:
            note.append(f"input range {_sg(st['inputRange'], 0)} dBV")
        r.append("; ".join(note))
        rows.append(r)
        flags.append(note)
    table = {"id": "steps", "title": "Sweep data" + ("" if across else ", by the level at the device's input"),
             "head": ["Tones" if across else "Level"] + ["L", "R"] * len(keys) + ["Note"],
             "top": [["", 1]] + [[{"imd": "IMD", "d2": "d2", "d3": "d3", "beat": "Triple beat"}[k], 2] for k in keys] + [["", 1]],
             "numeric": list(range(1, 1 + 2 * len(keys))), "rows": rows, "empty": "No step was read."}
    unit = "Hz" if across else "dBV"

    def at_x(v):
        return next((i for i, x in enumerate(xs) if _ok(x) and _ok(v) and abs(float(x) - float(v)) <= max(abs(float(v)) * 2e-3, 0.01)), None)

    def lines_in(c) -> str:
        """What fills a notch at the sweep's steps: a line on its own wherever one does, else a hum line."""
        return "a line in a notch" if any(isinstance(st.get(c), dict) and any(n.get("nprAtLeast") and n.get("lineAlone")
                                                                           for n in st[c].get("notches") or [] if isinstance(n, dict))
                                          for st in steps) else "a hum line in a notch"

    def extreme(key, fn):
        def cellf(x, c):
            v = x.get(key)
            if x.get("notGivenSteps"):
                n = int(x["notGivenSteps"])
                why = f"not given at {n} step{'s' if n != 1 else ''}: {NOT_GIVEN.get(x.get('notGivenWhy'), 'not given')}"
                if key == "worst" and _ok(x.get("worstSeen")):
                    # (the worst is at least the worst read at a step that gave one: a bound, and why)
                    # (at least the worst read at a step that gave one, and it may be that: "≥", rounded down)
                    w = float(x["worstSeen"])
                    return PR.cell(w, "≥" + _m(PR._outward(w, 1, False), 1), "dB", "ratio", bound="≥", standing="a bound", why=why,
                                   alt=_pct_alt(PR._outward(w, 1, False), "≥"))
                return dash(why)
            # the most any step can be (a step's products under the noise counted at their bounds), the best's bound
            top = x.get("worstMax") if _ok(x.get("worstMax")) else x.get("unseenBound")
            line = lines_in(c)
            if key == "worst" and x.get("worstAtMost") and _ok(v):
                return PR.cell(float(v), _lt(v, 1), "dB", "ratio", bound="<", standing="a bound", why=line)
            if key == "worst" and _ok(v) and _ok(top) and float(top) - float(v) >= 0.5:
                return PR.cell(float(v), f"{_m(v, 1)} to {_m(PR._outward(float(top), 1, True), 1)}", "dB", "ratio", standing="between",
                               interval=[float(v), float(top)], why="with the products under the noise")
            if key == "best" and not _ok(v) and _ok(x.get("bestUnder")):
                return PR.cell(float(x["bestUnder"]), _lt(x["bestUnder"], 1), "dB", "ratio", bound="<", standing="a bound",
                               why=line if x.get("bestAtMost") else "some products under the noise")
            if not _ok(v):
                if x.get("noSignalSteps") and not _ok(top):
                    return dash("no signal on this input")
                if key == "worst" and _ok(top):
                    return PR.cell(float(top), _lt(top, 1), "dB", "ratio", bound="<", standing="below the noise")
                return dash("below the noise", "below the noise")
            vals = [(i, (st.get(c) or {}).get("imd")) for i, st in enumerate(steps) if isinstance(st.get(c), dict) and _ok((st.get(c) or {}).get("imd"))]
            i = next((j for j, w in vals if abs(float(w) - float(v)) < 5e-4), None)
            where = ("at " + said[i]) if i is not None else ""
            if i is not None and steps[i].get("overloaded"):
                # (read at a step whose input clipped: the figure is that step's, not the device's)
                return PR.cell(float(v), _m(v, 1), "dB", "ratio", standing="clipped", why="the input clipped at that step",
                               alt=_pct_alt(v), where=where, row=i)
            return PR.cell(float(v), _m(v, 1), "dB", "ratio", standing="measured", alt=_pct_alt(v), where=where, row=i)
        return cellf
    pw = per(extreme("worst", max))
    figs.append(_fig("worst", "Worst IMD, " + STD_WORDS.get(str(res.get("std")), str(res.get("std"))), pw, True, 1, graded=True, table="steps",
                     rows=[x["row"] for x in pw.values() if x.get("row") is not None]))
    pb = per(extreme("best", min))
    figs.append(_fig("best", "Best IMD, " + STD_WORDS.get(str(res.get("std")), str(res.get("std"))), pb, True, 2, table="steps",
                     rows=[x["row"] for x in pb.values() if x.get("row") is not None]))
    if not across:
        def at1(x, c):
            a = x.get("levelAt1pct")
            if not isinstance(a, dict):
                why = {"notGiven": "not read: not given at a step it may lie at", "over": "over 1 % from the first step"}.get(x.get("levelAt1pctWhy"), "not reached in this sweep")
                return dash(why)
            unit = (res.get("drive") or {}).get("unit")

            def out(y, dp, n=3):
                """A level as the sweep's drive sets it: watts or volts to n figures, else dBV to dp decimals."""
                if unit == "W" and _ok(y.get("watts")):
                    return _sig3(float(y["watts"]), "W", n)
                if unit == "V" and _ok(y.get("volts")):
                    return _sig3(float(y["volts"]), "V", n)
                return _m(y["dbv"], dp), "dBV"
            if a.get("between"):
                lo, hi = a["between"]
                # (two ends never written alike: as many decimals, or figures, as tell them apart; the unit said)
                dp, n = 1, 3
                while dp < 4 and _m(lo["dbv"], dp) == _m(hi["dbv"], dp):
                    dp += 1
                while n < 6 and out(lo, dp, n) == out(hi, dp, n):
                    n += 1
                (t0, u0), (t1, u1) = out(lo, dp, n), out(hi, dp, n)
                return PR.cell(None, (t0 if u0 == u1 else f"{t0} {u0}") + f" to {t1} {u1}", u1, "level", standing="between",
                               interval=[float(lo["dbv"]), float(hi["dbv"])], why="between these two steps",
                               alt=(f"{_m(lo['dbv'], dp)} to {_m(hi['dbv'], dp)} dBV" if u1 != "dBV" else ""))
            t, u = out(a, 1)
            return PR.cell(float(a["dbv"]), t, u, "level", standing="measured",
                           alt=(f"{_m(a['dbv'], 1)} dBV" if u != "dBV" else T.num(a["volts"], "V") if _ok(a.get("volts")) else ""),
                           why="refined to 0.1 dB" if a.get("refined") else "")
        figs.append(_fig("at1pct", "Output where IMD reaches 1 %", per(at1), True, 3,
                         detail=[["Read at", "the device's output, as the sine with the same peak"]]))
    last = steps[-1] if steps else {}
    figs.append(_fig("last", "IMD at the last step", per(lambda x, c: dash(PR.CLIPPED_WHY, "clipped") if last.get("overloaded") else
                                                         _imd_cell(last.get(c) or {}) if isinstance(last.get(c), dict) else dash("no reading")),
                     False, 4, table="steps", rows=[len(steps) - 1] if steps else [], detail=[["The last step", said[-1] if said else DASH]]))
    figs.append(_cnt(_fig("steps", "Steps", {"LR": PR.cell(len(steps), str(len(steps)), "", "count", word=str(len(steps)))}, False, 9)))
    table["allRows"] = []
    tables.append(table)
    return {"figures": figs, "tables": tables, "gradeFigure": "worst", "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}


# -- Readings over time ---------------------------------------------------------------------------------------------------

def clock(sec: Any) -> str:
    if not _ok(sec):
        return DASH
    s = int(round(float(sec)))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


TREND_Q = (("level", "RMS level", "dBV", 3), ("thdn", "THD+N", "dB", 1), ("hz", "Frequency", "Hz", 3), ("dc", "DC", "mV", 3))


def _trend(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    tone = res.get("signal") == "Tone"
    played = _played(res) if tone else "LR"
    hand = res.get("hand") if isinstance(res.get("hand"), dict) else None
    figs: List[Dict[str, Any]] = []
    g = res.get("graph") or {}
    xs = list(g.get("t") or [])
    labels = list((hand or {}).get("labels") or [])
    said = labels if hand else [clock(t) for t in xs]

    def st(c, k):
        x = (C.get(c) or {}).get(k)
        return x if isinstance(x, dict) else None

    def per(k, fn):
        return {c: (fn(st(c, k), c) if st(c, k) else dash("not playing" if tone and c not in played else "no reading")) for c in "LR"}

    def hand_i(t):
        """A by-hand reading's place: its label, or the reading's number the statistics keep (0 for the first)."""
        if isinstance(t, str) and t in labels:
            return labels.index(t)
        if _ok(t) and float(t) == int(float(t)) and 0 <= int(float(t)) < len(labels):
            return int(float(t))
        return None

    def at_row(t):
        if hand:
            return hand_i(t)
        return next((i for i, x in enumerate(xs) if _ok(x) and _ok(t) and abs(float(x) - float(t)) < 0.006), None)

    def when(t) -> str:
        """When a reading was taken: its time, or by hand the label typed for it."""
        if hand:
            i = hand_i(t)
            return labels[i] if i is not None else str(t)
        return clock(t)
    lv = "level"
    what = str((hand or {}).get("what") or "")
    lv_detail = [["What", "the tone's level" if tone else "everything in the band"], ["Band", band_words(res.get("band")) or DASH],
                 ["Weighting", weight_words(res)]] + ([["Against", what[:1].lower() + what[1:]]] if hand and what else [])
    if hand:
        # (by hand: the level's range over the readings, as the tile gave it; each reading's label is its own)
        figs.append(_fig("levelRange", "RMS level, lowest to highest", per(lv, lambda x, c: PR.cell(float(x["min"]), f"{_m(x['min'], 2)} to {_m(x['max'], 2)}", "dBV", "level",
                                                                                         standing="between", interval=[float(x["min"]), float(x["max"])],
                                                                                         why=f"span {_m(x['span'], 2)} dB" if _ok(x.get("span")) else "")
                                                                   if _ok(x.get("min")) and _ok(x.get("max")) else dash("no reading")),
                         True, 1, table="readings", detail=lv_detail))
    figs.append(_fig("levelDrift", "RMS level, first to last", per(lv, lambda x, c: PR.cell(float(x["drift"]), _sg(x["drift"], 3), "dB", "db", standing="measured",
                                                                                     where=f"{_m(x['first'], 2)} to {_m(x['last'], 2)} dBV") if _ok(x.get("drift")) else dash("no reading")),
                     not hand, 1 if not hand else 18, table="readings", rows=[0, len(said) - 1] if said else [], detail=lv_detail))
    figs.append(_fig("levelSpan", "RMS level, highest less lowest", per(lv, lambda x, c: PR.cell(float(x["span"]), _m(x["span"], 3), "dB", "db", standing="measured")
                                                                     if _ok(x.get("span")) else dash("no reading")), not hand, 2,
                     table="readings", rows=[i for c in "LR" if st(c, lv) for i in (at_row(st(c, lv).get("minAt")), at_row(st(c, lv).get("maxAt"))) if i is not None]))
    figs.append(_fig("levelJump", "RMS level, largest jump", per(lv, lambda x, c: PR.cell(float(x["step"]), _m(x["step"], 3), "dB", "db", standing="measured",
                                                                                                    where="at " + when(x.get("stepAt")))
                                                                             if _ok(x.get("step")) else dash("no reading")), False, 19.5,
                     table="readings", rows=[i for c in "LR" if st(c, lv) for i in [at_row(st(c, lv).get("stepAt"))] if i is not None]))
    if tone:
        figs.append(_fig("thdnMax", "THD+N, highest", per("thdn", lambda x, c: PR.cell(float(x["max"]), _m(x["max"], 1), "dB", "ratio", standing="measured", alt=PR._pct(x["max"]),
                                                                                   where="at " + when(x.get("maxAt")))
                                                           if _ok(x.get("max")) else dash("no reading")), True, 4,
                         table="readings", rows=[i for c in "LR" if st(c, "thdn") for i in [at_row(st(c, "thdn").get("maxAt"))] if i is not None]))
        figs.append(_fig("thdnMin", "THD+N, lowest", per("thdn", lambda x, c: PR.cell(float(x["min"]), _m(x["min"], 1), "dB", "ratio", standing="measured", alt=PR._pct(x["min"]),
                                                                                  where="at " + when(x.get("minAt")))
                                                          if _ok(x.get("min")) else dash("no reading")), True, 5,
                         table="readings", rows=[i for c in "LR" if st(c, "thdn") for i in [at_row(st(c, "thdn").get("minAt"))] if i is not None]))
    B = res.get("balance") if isinstance(res.get("balance"), dict) else None
    if B:
        figs.append(_fig("balance", "Balance R−L, largest", {"R−L": PR.cell(float(B["worst"]), _sg(B["worst"], 3), "dB", "db", standing="measured",
                                                                             where="at " + when(B.get("at")), sign="right less left")
                                                              if _ok(B.get("worst")) else dash("no reading")}, True, 6,
                         detail=[["First", _db(B.get("first"), 3, signed=True)], ["Last", _db(B.get("last"), 3, signed=True)],
                                 ["Read from", "the tone's level" if B.get("of") == "tone" or res.get("balanceOf") == "tone" else "the level in the band"]]))
    if tone and not hand:
        def freq(x, c):
            if not _ok(x.get("mean")):
                return dash("no reading")
            ppm = (float(x["span"]) / float(x["mean"]) * 1e6) if _ok(x.get("span")) and float(x["mean"]) else None
            return PR.cell(float(x["mean"]), T.num(float(x["mean"]), "Hz", 6), "", "hz", standing="measured",
                           why=f"wandered {_m(ppm, 1)} ppm" if ppm is not None else "")
        figs.append(_fig("hz", "Frequency, the mean", per("hz", freq), True, 7))
    if not hand:
        figs.append(_fig("dcSpan", "DC span", per("dc", lambda x, c: PR.cell(float(x["span"]) * 1e3, _m(float(x["span"]) * 1e3, 3), "mV", "dc", standing="measured")
                                                                   if _ok(x.get("span")) else dash("no reading")), False, 8,
                         detail=[["Note", "the inputs are AC-coupled: only a change shows"]]))
    # each quantity's statistics, channel by channel: one row each in "All results"
    o = 20
    for k, name, unit, dp in TREND_Q:
        if (k == "thdn" and not tone) or (hand and k in ("hz", "dc")):
            continue
        scale = 1e3 if k == "dc" else 1.0
        for sk, sn in (("first", "first"), ("last", "last"), ("min", "lowest"), ("max", "highest"), ("mean", "mean"), ("sd", "standard deviation")):
            o += 0.1
            u = "dB" if k == "level" and sk == "sd" else unit             # (a spread of levels in dBV is so many dB)
            figs.append(_fig(f"{k}:{sk}", f"{name}, {sn}", per(k, lambda x, c, sk=sk, u=u: (
                PR.cell(float(x[sk]) * scale, _m(float(x[sk]) * scale, dp if k != "hz" else 3), u, "db", standing="measured")
                if _ok(x.get(sk)) else dash("every reading below the floor" if x.get("belowFloor") else "no reading"))), False, o))
    gl = [c for c in "LR" if _ok((C.get(c) or {}).get("glitches"))]
    if gl:
        figs.append(_fig("glitches", "Glitches counted", {c: PR.cell(int(C[c]["glitches"]), str(int(C[c]["glitches"])), "", "count", standing="measured", word=str(int(C[c]["glitches"])))
                                                         if c in gl else dash("no reading") for c in "LR"}, False, 40))
    figs.append(_cnt(_fig("points", "Readings", {"LR": PR.cell(len(said), str(len(said)), "", "count", word=str(len(said)))}, False, 41,
                          detail=([["Taken", "by hand, each when asked"], ["Against", what[:1].lower() + what[1:] or DASH]] if hand else
                                  [["Over", clock(res.get("duration"))],
                                   ["Every", (T.num(float(res["every"]), "s") if _ok(res.get("every")) and float(res["every"]) > 0 else
                                              "as often as a reading allows: one a block")]]))))
    return {"figures": figs, "tables": [_readings_table(res, said, tone, played, hand)], "gradeFigure": None,
            "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}


def _readings_table(res, said, tone, played, hand) -> Dict[str, Any]:
    g = res.get("graph") or {}
    cols = [("level", "Level", 3, "dBV")] + ([("thdn", "THD+N", 1, "dB")] if tone else []) + ([("hz", "Frequency", 3, "Hz")] if tone and not hand else [])
    head, top, numeric = ["Label" if hand else "Time"], [["", 1]], []
    for k, name, dp, unit in cols:
        top.append([f"{name}, {unit}", 2])
        for c in "LR":
            numeric.append(len(head))
            head.append(c)
    bal = g.get("balance") or []
    if any(_ok(b) for b in bal):
        top.append(["Balance, dB", 1])
        numeric.append(len(head))
        head.append("R−L")
    head.append("Note")
    top.append(["", 1])
    rows, flags = [], []
    for i, t in enumerate(said):
        r = [str(t)]
        for k, name, dp, unit in cols:
            for c in "LR":
                v = ((g.get(c) or {}).get(k) or [None] * (i + 1))
                v = v[i] if i < len(v) else None
                r.append(_m(v, dp) if _ok(v) else DASH)
        if any(_ok(b) for b in bal):
            r.append(_sg(bal[i], 3) if i < len(bal) and _ok(bal[i]) else DASH)
        note = []
        for c in "LR":
            gs = (g.get(c) or {}).get("glitches") or []
            if i < len(gs) and gs[i]:
                note.append(f"{c}: {gs[i]} glitch{'es' if gs[i] != 1 else ''}")
        r.append("; ".join(note))
        rows.append(r)
        flags.append(note)
    return {"id": "readings", "title": "The readings, one by one", "head": head, "top": top, "numeric": numeric, "rows": rows,
            "empty": "No reading was saved."}


# == the DAC source ==========================================================================================================

# a DAC's figures on each page: (key, card) in order; a key with a part's code after it ("ownNoise:zero") as written
DAC_FIGS = {
    "noise": (("idleNoise", True), ("idleNoiseZeroCodes", True), ("powerLine", True), ("#largestLine", True), ("#ownMargin", False),
              ("ownNoise:zero", False), ("zeroCodesBetter", False), ("ownNoise:t60", False), ("ownNoiseModulation", False),
              ("powerLineReL2", False)),
    "imd": (("diffFreq", True), ("modDist", True), ("pairProducts:60-7k", True), ("pairProducts:19-20k", True),
            ("pairProducts:700-1700", True), ("multitoneResidue", True), ("multitoneGapWorst", False), ("pairProducts:hf", False),
            ("pairProducts:mod", False), ("modDistAnalyzer", False), ("iecDiffFreq:hf", False), ("phaseLinearity", False),
            ("groupDelayVariation", False),            # (the notched noise's depth: not measured in this version, in its record)
            # (0.50.0) Three-tone's four totals, last: made by the analogue result's presentation (_dac_three), listed
            # here so a page before its first run and the Next run card name them
            ("threeImd", True), ("threeD2", True), ("threeD3", True), ("threeBeat", True)),
    "trend": (("gainStability", True), ("clockPpm", True), ("clockDriftOverTime", True), ("clockSigma", True),
              ("clockDrift", False)),
    "nmod": (("sigModNoise", True), ("noiseModLow", True), ("noiseModLowExpected", True)),
    "oob": (("oobNoise", True), ("images", True), ("wideImage", True), ("stopAtten:1", True), ("passEdge", True),
            ("overloadLevel", True), ("headroomClip:square", True), ("stepOvershoot", True), ("compression", True),
            ("oobNoiseReL2", False), ("wideHarmonic", False), ("wideResidual", False),
            ("atHalfRate", False), ("stopEdge", False), ("passDeviation", False), ("ripple", False),
            ("headroomClip:mls", False)),
    "lowlevel": (("lowtoneDbfs", True), ("staircaseSmallestStep", True), ("staircaseWorstError", True), ("idleSpectrum:slow", True),
                 ("truncWorst", True), ("offsetToneSpread", True), ("lowtoneShape", False), ("lowtone", False),
                 ("offsetNoiseSpread", False), ("idleFloor", False), ("truncLines", False)),
    "jtest": (("jtest", True), ("jtestControl", True), ("jitter", True), ("jitterSkirt:hi:*", True),
              ("jitterSkirt:mid:*", False)),
    # (the ringing times by the level: on the cards the one nearest RING_CARD_DB of those the run asked)
    "impulse": (("stepOvershootPct", True), ("stepRiseUs", True), ("ringBefore:*", True), ("ringAfter:*", True),
                ("ringKhz", False), ("stepSagPct", False), ("envelopeFloor", False)),
    # (their DSD forms: what the stream carries above the band, and whose a low-level artefact is)
    "oob/dsd": (("ultra20to50k", True), ("ultra40to100k", True), ("ultraReach", True), ("dsdFilterCut", True),
                ("ultra20to50kSent", False), ("ultra40to100kSent", False), ("ultraReachSent", False)),
    "lowlevel/dsd": (("h2:-60", True), ("h3:-60", True), ("whose:h2", True), ("whose:h3", True), ("whoseOffsets", False)),
}
DAC_NAMES = {
    "#largestLine": "Largest mains line",
    "idleNoise": "Idle channel noise", "powerLine": "Mains hum, every line", "idleNoiseZeroCodes": "Idle noise on all-zero codes",
    "zeroCodesBetter": "All-zero codes against the −60 dBFS tone's noise", "ownNoise:zero": "The DAC's own noise, at digital zero",
    "ownNoise:t60": "The DAC's own noise, with the −60 dBFS tone", "ownNoiseModulation": "The DAC's own noise, with a tone against idle",
    "powerLineReL2": "Mains hum re maximum output level", "diffFreq": "Difference-frequency distortion, 18 and 20 kHz",
    "modDist": "Modulation distortion, 41 Hz and 7.993 kHz", "multitoneResidue": "Multitone TD+N", "multitoneGapWorst": "Multitone, the worst gap",
    "modDistAnalyzer": "Modulation distortion, the analyzer's own", "phaseLinearity": "Deviation from linear phase, largest",
    "groupDelayVariation": "Group delay, its spread", "notchDepth": "Notched noise, the notch's depth",
    "threeImd": "Three-tone IMD", "threeD2": "Second-order IMD", "threeD3": "Third-order IMD", "threeBeat": "Triple beat",
    "gainStability": "Gain stability", "clockPpm": "Clock offset", "clockDriftOverTime": "Clock drift over the run",
    "clockSigma": "Clock timing scatter", "clockDrift": "Clock drift within a record",
    "sigModNoise": "Signal modulation noise, the loudest band", "noiseModLow": "Low-level noise modulation, the largest change",
    "noiseModLowExpected": "Steady noise, the change it shows alone",
    "oobNoise": "Out-of-band noise, digital zero", "oobNoiseReL2": "Out-of-band noise re maximum output level",
    "images": "Image products, the worst tone", "wideImage": "Largest image above the band",
    "wideHarmonic": "Largest harmonic above the band", "wideResidual": "Wideband residual",
    "stopAtten:1": "Stop-band attenuation, the least", "passEdge": "Pass-band edge", "overloadLevel": "Output 3 dB over the maximum input level",
    "atHalfRate": "Attenuation at half the rate", "stopEdge": "Stop-band edge", "passDeviation": "Pass-band deviation against 1 kHz",
    "ripple": "Pass-band ripple, peak to peak", "stepOvershoot": "Step overshoot", "compression": "Compression at full scale, the largest",
    "headroomClip:square": "Headroom: where a square wave's ringing clips", "headroomClip:mls": "Headroom: where a noise sequence's ringing clips",
    "lowtoneDbfs": "Low-level tone, its level", "lowtone": "Low-level tone, its level at the output",
    "lowtoneShape": "Low-level tone, its shape against the codes", "staircaseSmallestStep": "Staircase, the smallest rise",
    "staircaseWorstError": "Staircase, the largest step error", "offsetToneSpread": "Tone on an offset, its level's spread",
    "offsetNoiseSpread": "Tone on an offset, the noise's spread", "idleSpectrum:slow": "Idle tones, the strongest line",
    "idleFloor": "Floor under a −80 dBFS tone", "truncWorst": "Truncation, the strongest line", "truncLines": "Truncation, lines seen",
    "jtest": "J-test, the largest line beside the tone", "jtestControl": "Its control, the largest line beside the tone",
    "ultra20to50k": "Noise above the band, 20 to 50 kHz", "ultra40to100k": "Noise above the band, 40 to 100 kHz",
    "ultraReach": "Noise above the band, 20 kHz to the capture's reach", "dsdFilterCut": "The DSD filter's 3 dB point",
    "ultra20to50kSent": "The stream's own, 20 to 50 kHz", "ultra40to100kSent": "The stream's own, 40 to 100 kHz",
    "ultraReachSent": "The stream's own, 20 kHz to the capture's reach", "whose:h2": "Harmonic 2, its change between modulator profiles",
    "whose:h3": "Harmonic 3, its change between modulator profiles", "whoseOffsets": "Across small DC offsets",
    "h2:-60": "Harmonic 2, the lowest level", "h3:-60": "Harmonic 3, the lowest level",
    "jitter": "Sidebands as jitter, the largest", "jitterSkirt:hi:*": "Skirt as jitter, RMS, the high tone",
    "jitterSkirt:mid:*": "Skirt as jitter, RMS, the middle tone",
    "stepOvershootPct": "Overshoot", "stepRiseUs": "Rise time", "ringBefore:*": "Ringing before the peak",
    "ringAfter:*": "Ringing after the peak", "ringKhz": "Ringing frequency", "stepSagPct": "Sag",
    "envelopeFloor": "Noise floor of the envelope",
}
RING_CARD_DB = -60.0
RING_KEY = re.compile(r"^ring(?:Before|After):(-?\d+(?:\.\d+)?)$")


def pair_words(name: str) -> str:
    """A tone pair by its tones: "18 and 20 kHz", "41 Hz and 7.993 kHz"."""
    from dac.signals import AES17_PAIRS
    p = AES17_PAIRS.get(name)
    if not p:
        return str(name)
    a, b = float(p[0]), float(p[1])
    hz = lambda f: f"{f / 1000:g} kHz" if f >= 1000 else f"{f:g} Hz"          # noqa: E731
    if a >= 1000 and b >= 1000:
        return f"{a / 1000:g} and {hz(b)}"
    return f"{hz(a)} and {hz(b)}"


def dac_name(key: str) -> str:
    if key in DAC_NAMES:
        return DAC_NAMES[key]
    if key.startswith("pairProducts:"):
        # (one scheme: a method by its plain name and its tones; a pair's products, summed, named by its tones the same way)
        return "Products, " + pair_words(key.split(":", 1)[1])
    if key.startswith("iecDiffFreq:"):
        return "Difference-frequency distortion, as IEC 60268 reads it"
    return NM.reading_name(key)


def dac_stimulus_names(stimuli: List[Dict[str, Any]]) -> None:
    """The parts these pages play, by what they are: digital zero as dither, all-zero codes, a tone pair by its tones."""
    for s in stimuli:
        i = s["id"]
        if i == "zero":
            s["name"] = "digital zero"
        elif i == "zero:codes":
            s["name"] = "all-zero codes"
        elif i.startswith("pair:"):          # (named whole, never split at a comma into its level alone)
            s["name"] = pair_words(i.split(":", 1)[1]) + (f" at {s['name'].split(',')[0]}" if s.get("name") else "")
        elif i == "multitone":
            s["name"] = "multitone" + (f" at {s['name'].split(',')[0]}" if s.get("name") else "")
        elif i == "threetone":                   # (three tones by their frequencies as played, and the level written)
            s["name"] = three_words(s.get("_hz")) + (f" at {s['name'].split(',')[0]}" if s.get("name") else "")
        elif i.startswith("stab:"):
            s["name"] = f"reading {int(i.split(':')[1]) + 1}"


PART_ROLES = {"image": "for the images", "sweep0": "at full scale, for compression", "sweep20": "for compression",
              "filter": "for the filter", "t20": "the reference", "t0": "the reference", "wide": "seen wide",
              "hi": "for jitter", "mid": "for jitter", "floor": "for the floor", "trunc": "for truncation"}
KIND_NAMES = {"sigmod": "the tone at half the upper band-edge", "jtest": "the J-test", "jtest-control": "the J-test's control",
              "lowlevel-undithered": "the low-level tone", "lowlevel": "the low-level tone", "staircase": "the staircase",
              "noise": "periodic noise", "impulse": "an impulse", "square": "a square wave", "irsweep": "the logarithmic sweep"}


def dac_only_names(stimuli: List[Dict[str, Any]], res: Dict[str, Any]) -> None:
    """The parts the pages only a DAC plays play, by what each is: a tone by its frequency and level ("20 kHz at −1 dBFS"),
    a signal of its own by its kind ("the J-test", "the tone on +0.5 of full scale"); never a level it was not played at."""
    sig = (((res.get("dac") or {}).get("record") or {}).get("signals")) or {}
    for s in stimuli:
        spec = (sig.get(s["id"]) or {}).get("spec") or {}
        kind, params, lvl = spec.get("kind") or s.get("kind"), spec.get("params") or {}, (s.get("level") or {}).get("value")
        level = s["name"].split(", ")[0] if lvl is not None else ""
        if kind == "zero":
            continue
        if kind in (None, "sine") and _ok(s.get("hz")):
            s["name"] = (f"{_hz(s['hz'])} at {level}" if level else _hz(s["hz"])) + (
                ", the other modulator profile" if ":profile" in s["id"] else "")
        elif kind == "sigmod":
            # (0.4999 of the upper band-edge it was made for, at 5 dB under full scale: by its frequency and level)
            from dac.signals import tones as TN
            edge = params.get("band_edge_hz")
            s["name"] = (f"{_hz_name(TN.SIGMOD_SHARE * float(edge))} at {NM.level_name(TN.SIGMOD_DBFS)}" if _ok(edge)
                         else f"{KIND_NAMES[kind]} at {NM.level_name(TN.SIGMOD_DBFS)}")
        elif kind == "offset-tone" and _ok(params.get("offset_lsb")) and _ok(spec.get("bits")):
            s["name"] = f"the tone on {PR._sg(float(params['offset_lsb']) / 2 ** (int(spec['bits']) - 1), 3).rstrip('0').rstrip('.')} of full scale"
        elif kind == "slow-sweep":
            s["name"] = "a slow offset sweep" + (" under a tone" if params.get("under_tone") else " alone")
        elif kind in ("headroom-square", "headroom-mls"):
            frac = s["id"].rsplit(":", 1)[-1]
            s["name"] = ("a square wave" if kind == "headroom-square" else "a noise sequence") + f" at {frac} of full scale"
        elif kind == "peaks-between":
            n = s["id"].rsplit(":", 1)[-1]
            frac = _peaks_row(n)[1] if n.isdigit() else "a quarter of the rate"
            s["name"] = ("the lower copy of the tone at " if ":ref" in s["id"] else "a tone at ") + frac + (f", {level}" if level else "")
        elif kind in KIND_NAMES:
            s["name"] = KIND_NAMES[kind] + (f", {level}" if level else "")
        elif lvl is None:
            s["name"] = str(kind or s["id"]).replace("-", " ")
    # (one signal played for two purposes, "997 Hz at −20 dBFS" as the reference and as a tone of the images: each named
    # for what it was played for)
    seen: Dict[str, int] = {}
    for s in stimuli:
        seen[s["name"]] = seen.get(s["name"], 0) + 1
    for s in stimuli:
        role = PART_ROLES.get(s["id"].split(":")[0])
        if seen[s["name"]] > 1 and role:
            s["name"] += ", " + role


THREE_IDS = {"imd": "threeImd", "d2": "threeD2", "d3": "threeD3", "beat": "threeBeat", "tone1": "threeTone1",
             "tone2": "threeTone2", "tone3": "threeTone3"}           # the analogue result's figures, by the DAC reading's key


def _hz4(f: float) -> str:
    return f"{float(f) / 1000:.4g} kHz" if float(f) >= 1000 else f"{float(f):.4g} Hz"


def three_words(hz: Any) -> str:
    """Three tones by their frequencies as played, "9, 10.05 and 20 kHz" (a frequency moved onto the loop's bin said to
    the figures it moved by); "three tones" where the run kept none."""
    if not isinstance(hz, (list, tuple)) or len(hz) != 3 or not all(_ok(f) for f in hz):
        return "three tones"
    if all(float(f) >= 1000 for f in hz):
        k = [f"{float(f) / 1000:.4g}" for f in hz]
        return f"{k[0]}, {k[1]} and {k[2]} kHz"
    return ", ".join(_hz4(f) for f in hz[:2]) + " and " + _hz4(hz[2])


def _channel_cells(per: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """A figure's cells channel by channel: the two channels a cell for both was written from (app.present.merged's
    held), or that cell for each, or the cells as they are."""
    held = getattr(per, "held", None)
    if isinstance(held, dict) and held:
        return {c: dict(x) for c, x in held.items()}
    if "LR" in per:
        return {c: dict(per["LR"]) for c in "LR"}
    return {c: dict(x) for c, x in per.items()}


def _dac_three(res: Dict[str, Any], by: Dict[str, Dict[str, Any]], dsd: bool) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """(0.50.0) A DAC run's Three-tone, presented by the analogue result's own code (_imd_three): its four cards, the three
    tones' levels and the products table with its note, made from the analogue-shaped result the DAC's procedure
    (spectra.three_tone) kept; the tones' levels in dBFS where the run knew the DAC's full scale. A figure the DAC's
    gate or a broken record withheld keeps the DAC's cell. A run whose set lacked the three tones (test files written
    before them, or played after the setting changed) gives one card saying why and what to do; a run made before them,
    or a DSD run, nothing. Also what the view Three-tone spectrum marks: {hz, unit, reference, channels {c: {tone1..3, products [{hz, order, level, ...}]}}}."""
    p = next((x for x in (res.get("dac") or {}).get("results") or [] if x.get("procedure") == "spectra.three_tone"), None)
    three = ((p or {}).get("record") or {}).get("three")
    if not isinstance(three, dict) or not isinstance(three.get("channels"), dict) or not three["channels"]:
        if p is None or dsd:
            # (a run made before Three-tone, or a DSD run, whose set has none: shown as it was; the Intermodulation
            # page's Signal source line says why a DSD run has none)
            return [], [], None
        why = str(((p or {}).get("record") or {}).get("absent") or "not measured in this run")
        f = _fig("threeImd", "Three-tone IMD", {c: dash(why) for c in "LR"}, True, 40)
        f.update(topic="card_imd3", hover="Every product of the three tones against the reference, added as powers.", short=why)
        return [f], [], None
    chans = {c: dict(x) for c, x in three["channels"].items() if isinstance(x, dict)}
    fsv = three.get("fullScaleV") or {}
    dbfs = {c: (20 * math.log10(float(fsv[c])) if _ok(fsv.get(c)) and float(fsv[c]) > 0 else None) for c in chans}
    if not all(v is not None for v in dbfs.values()):
        # one full scale for every level of the part, the run's fit (dac.meas.spectra.three_tone): where a channel has
        # none, every level is in dBV, as measured
        dbfs = {c: None for c in chans}
    hz = list(three.get("hz") or [])
    # a channel whose totals the run withheld (the clock's gate, a break in the stream): its products give no figure in
    # the table or on the markers either, the cause the cards give said in their place
    held = {c: str(x.get("why") or "withheld") for c, x in _channel_cells((by.get("threeImd") or {}).get("per") or {}).items()
            if c in chans and _withheld_cell(x)}
    shown = {c: (dict(x, products=[dict(q, dbc=None, dbv=None, boundDbc=None, floorDbc=None) if isinstance(q, dict) else q
                                   for q in x.get("products") or []]) if c in held else x) for c, x in chans.items()}
    sub = {"std": "Three-tone", "kind": "Three-tone", "channels": shown, "channelsPlayed": "".join(c for c in "LR" if c in chans),
           "tones3": {"hz": hz, "relDb": list(three.get("relDb") or [0.0, 0.0, 0.0])}, "reference": three.get("reference"),
           "maxOrder": three.get("maxOrder") or 3}
    if len(hz) == 3:
        sub.update(f1=hz[0], f2=hz[1], f3=hz[2])

    def per(fn):
        return {c: fn(chans[c], c) if c in chans else dash("not playing") for c in "LR"}
    got = _imd_three(sub, per, {})
    figs = [f for f in got["figures"] if f.get("id") in THREE_IDS]
    prod = dict(got["tables"][0], id="products3", title="Three tones: the products, one by one")
    if held and set(held) == set(chans):
        # (no channel's products given: the table's place says why, in the cards' words)
        why = next(iter(held.values()))
        prod.update(rows=[], note="", empty=why[:1].upper() + why[1:].rstrip(".") + ".")
        for f in figs:
            if f.get("rows"):
                f["rows"] = []
    elif held:
        prod["note"] = str(prod.get("note") or "").rstrip() + "".join(
            f" {c}: no figure given, {w.rstrip('.')}." for c, w in sorted(held.items()))
    tone_held: Dict[Tuple[str, str], str] = {}
    for f in figs:
        k = f["id"]
        f["id"] = THREE_IDS[k]
        f["order"] = 40 + float(f.get("order") or 0)
        if f.get("table") == "products":
            f["table"] = "products3"
        if k.startswith("tone") and len(hz) == 3:    # (each tone said to the figures the loop's bin moved it by)
            f["detail"] = [["Frequency", _hz4(hz[int(k[-1]) - 1]) + " as played"]]
        # each channel's own cell first (the presentation writes equal channels as one), changed channel by channel,
        # then equal ones written as one again
        cells = _channel_cells(f["per"])
        if k.startswith("tone"):                     # (a tone's level as the DAC pages give levels: dBFS, its volts beside;
            for c, x in chans.items():               # in dBV, as read, where the run did not fit the DAC's full scale)
                v = x.get(k)
                if _ok(v) and dbfs.get(c) is not None:
                    cells[c] = PR.cell(float(v) - dbfs[c], _m(float(v) - dbfs[c], 1), "dBFS", "level", standing="measured",
                                       alt=_db(v, 1, unit="dBV"))
        for c, x in _channel_cells((by.get(f["id"]) or {}).get("per") or {}).items():
            # (gated by the clock or withheld for a broken record: the DAC's cell)
            if c in cells and _withheld_cell(x):
                cells[c] = x
        if k.startswith("tone"):
            gone = {c: str(x.get("why") or "withheld") for c, x in cells.items() if _withheld_cell(x)}
            tone_held.update({(c, k): w for c, w in gone.items()})
        f["per"] = PR._merge(cells)
    if len(hz) == 3:
        figs[0]["detail"] = [["Tones", f"{three_words(hz)}, equal"] if d[0] == "Tones" else d for d in figs[0]["detail"]]
    level = three.get("levelDbfs")
    if _ok(level):
        figs[0]["detail"] = [d for d in figs[0]["detail"]] + [["Level", f"{NM.level_name(float(level))}, where the three tones' "
                                                                         "peaks meet, before dither"]]
    if _ok(three.get("bandHz")):
        # (as the pairs on this page count theirs: to the capture's reach, the sums above half the DAC's rate among them
        # only where it reaches past it, as for a 44.1 or 48 kHz file)
        rate = next((float(x.get("rate")) for x in ((p or {}).get("record") or {}).get("parts", {}).values()
                     if isinstance(x, dict) and _ok(x.get("rate"))), None)
        said = f"up to {_hz4(float(three['bandHz']))}, the capture's reach" + (
            f", so the sums above {_hz4(rate / 2)}, half the DAC's rate, count too"
            if rate and float(three["bandHz"]) > rate / 2 else "")
        figs[0]["detail"] = figs[0]["detail"] + [["Band", said]]
        prod["note"] = str(prod.get("note") or "").rstrip() + f" Products are counted {said}."
    # what the view Three-tone spectrum marks (app/ui/js/graph.js, by the analogue painter): each tone's level and each
    # product's, in dBFS where the run fitted the DAC's full scale on every channel, else in dBV as read, as the capture's
    # spectrum is drawn (app.dacdisplay); a product's dB against the reference as read
    unit = "dBFS" if chans and all(dbfs.get(c) is not None for c in chans) else "dBV"

    def lv(v, c):
        return None if not _ok(v) else float(v) - (dbfs[c] if unit == "dBFS" else 0.0)

    def mark(c, x):
        # (a tone whose card the run withheld, and every product of a channel whose totals it withheld: no figure, the
        # cause beside it, as the cards give it)
        m = {k: None if (c, k) in tone_held else lv(x.get(k), c) for k in ("tone1", "tone2", "tone3")}
        m["products"] = [{"hz": q.get("hz"), "order": q.get("order"), "name": q.get("name"), "dbc": q.get("dbc"),
                          "boundDbc": q.get("boundDbc"), "why": q.get("why"), "hum": q.get("hum"), "level": lv(q.get("dbv"), c)}
                         for q in shown[c].get("products") or []]
        why = {k: tone_held[(c, k)] for k in ("tone1", "tone2", "tone3") if (c, k) in tone_held}
        if c in held:
            m["withheld"] = held[c]
        if why:
            m["tonesWithheld"] = why
        return m
    marks = {"hz": hz, "unit": unit, "reference": three.get("reference"), "channels": {c: mark(c, x) for c, x in chans.items()}}
    return figs, [prod], marks


_PAIR_PRODUCT = re.compile(r"^pairProduct:([^:]+):([+-]?\d+)f1([+-]\d+)f2$")


def _pair_name(a: int, b: int) -> str:
    """A product's name as the analogue page writes them: "f2 − f1", "2f1 − f2", "f1 + f2"."""
    terms = [(a, "f1"), (b, "f2")]
    terms.sort(key=lambda t: -t[0])                   # (the positive term first)
    out = ""
    for i, (k, f) in enumerate(terms):
        if k == 0:
            continue
        mag = "" if abs(k) == 1 else str(abs(k))
        if not out:
            out = ("−" if k < 0 else "") + mag + f
        else:
            out += (" − " if k < 0 else " + ") + mag + f
    return out


def _dac_pairs(res: Dict[str, Any]) -> Dict[str, Any]:
    """(0.52.0) What the Intermodulation page's Spectrum view marks on each pair's capture (app/ui/js/graph.js, by the
    analogue painter, as Three-tone spectrum marks its tones): {part: {hz: [f1, f2], reference, channels {c: {products
    [{hz, order, name, db, bound, why}]}}}}, each product as spectra.x16_pairs read it (dB re the higher-frequency tone;
    a bound under the noise), the tones' frequencies from the pair's definition (dac.signals.AES17_PAIRS)."""
    from dac.signals import AES17_PAIRS
    p = next((x for x in (res.get("dac") or {}).get("results") or [] if x.get("procedure") == "spectra.x16_pairs"), None)
    if p is None:
        return {}
    out: Dict[str, Any] = {}
    for r in p.get("readings") or []:
        m = _PAIR_PRODUCT.match(str(r.get("key") or ""))
        if not m or m.group(1) not in AES17_PAIRS:
            continue
        code, a, b = m.group(1), int(m.group(2)), int(m.group(3))
        f1, f2, _ratio = AES17_PAIRS[code]
        one = out.setdefault(f"pair:{code}", {"hz": [float(f1), float(f2)],
                                               "reference": "the higher-frequency tone", "channels": {}})
        ch = str(r.get("channel") or "L")
        v = r.get("value")
        one["channels"].setdefault(ch, {"products": []})["products"].append(
            {"hz": abs(a * float(f1) + b * float(f2)), "order": abs(a) + abs(b), "name": _pair_name(a, b),
             "db": float(v) if _ok(v) else None, "bound": r.get("bound"), "why": r.get("reason")})
    return out


def _withheld_cell(x: Any) -> bool:
    """A DAC cell the run withheld: no figure, withheld for a broken record or gated by the clock."""
    return isinstance(x, dict) and x.get("value") is None and (
        x.get("standing") == "withheld" or "clock" in str(x.get("why") or ""))


def dac(m: str, res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    from . import dacviews as DV
    out = PR._dac(res, got, page=m)
    if m not in PR.DAC_ONLY:                           # (a page only a DAC plays has its parts named in app.present._dac)
        p3 = next((x for x in (res.get("dac") or {}).get("results") or [] if x.get("procedure") == "spectra.three_tone"), None)
        for x in out["stimuli"]:
            if x["id"] == "threetone":
                x["_hz"] = (((p3 or {}).get("record") or {}).get("three") or {}).get("hz")
        dac_stimulus_names(out["stimuli"])
        for x in out["stimuli"]:
            x.pop("_hz", None)
    by = {f["id"]: f for f in out["figures"]}
    levels = DV._Levels(res)
    unverified = any((p.get("record") or {}).get("polarityRelativeToUnverifiedInput") for p in (res.get("dac") or {}).get("results") or [])
    reads: Dict[str, Dict[str, dict]] = {}
    procs = PR.page_procedures(m, res)
    for p in (res.get("dac") or {}).get("results") or []:
        if p.get("procedure") in procs:
            for r in p.get("readings") or []:
                reads.setdefault(str(r.get("key")), {}).setdefault(str(r.get("channel") or "LR"), r)
    figs = []
    dsd = PR.is_dsd(res)
    for i, (want, card) in enumerate(DAC_FIGS.get(f"{m}/dsd") if dsd and f"{m}/dsd" in DAC_FIGS else DAC_FIGS[m]):
        # (a key whose part is named by the run, "jitterSkirt:hi:*": the first reading of it the run kept at one level)
        key = next((k for k in by if re.fullmatch(re.escape(want[:-1]) + r"[^:]+", k)), want) if want.endswith("*") else want
        if want.endswith("*") and RING_KEY.match(key):
            key = min((k for k in by if k.startswith(want[:-1])), key=lambda k: abs(float(RING_KEY.match(k).group(1)) - RING_CARD_DB))
        if m == "imd" and key in THREE_IDS.values():
            continue                                   # (Three-tone's: the analogue result's presentation makes them)
        if key == "#largestLine":
            f = _dac_largest_line(res, out)
        elif key == "#ownMargin":
            f = _dac_own_margin(by.get("idleNoise"), res)
        elif key in by:
            # each channel's figure as a card says it: a dash's or a standing's reason in a few words, its whole in Detail
            own = {c: SW._dac_cell(r, levels, unverified) for c, r in (reads.get(key) or {}).items()}
            for c in [c for c in "LR" if own and "LR" not in own and c not in own and c in (by[key]["per"] or {})]:
                own[c] = by[key]["per"][c]             # (an older record's channel kept only in channels, as app.present has it)
            per = PR._merge(own) or by[key]["per"]
            f = dict(by[key], **{k: v for k, v in PR._figure(key, by[key]["name"], per, card, i + 1, by[key].get("stimulus")).items()
                                 if k in ("per", "standing", "why")})
        else:
            f = None
        if not f:
            continue
        f = dict(f, card=card, order=i + 1, name=dac_name(want) if not key.startswith("#") else f["name"])
        if RING_KEY.match(key):
            f["name"] += f", to {_ring_level(RING_KEY.match(key).group(1))}"
        f.setdefault("detail", [])
        f.setdefault("table", None)
        f.setdefault("rows", [])
        figs.append(f)
    for f in figs:
        topic, hover = DAC_HELP.get(re.sub(r":.*$", "", f["id"]).lstrip("#")) or (None, "")
        f["topic"], f["hover"] = card_topic(f, m, True) or topic or "dac_standing", hover
        for ch, c in (f.get("per") or {}).items():       # (a figure the run gave no standing has one, as on the sweeps)
            if isinstance(c, dict) and c.get("value") is not None and not c.get("standing") and c.get("kind") != "count":
                c["standing"] = "a bound" if c.get("bound") in ("<", ">") else "measured"
                if c.get("bound") in ("<", ">") and not c.get("why"):
                    c["why"] = (_bound_why(reads.get(f["id"]) or {}, ch, c["bound"]) if m in PR.DAC_ONLY
                                else "under the noise there")
        # a margin over the analyzer's own said one way on every card: to a tenth, rounded down (never on the far side
        # of the rule it was judged by), the weaker channel's
        for ch, c in (f.get("per") or {}).items():
            r = (reads.get(f["id"]) or {}).get(ch) or {}
            mg = (r.get("standing") or {}).get("marginDb") if isinstance(r.get("standing"), dict) else None
            if isinstance(c, dict) and c.get("standing") == "limited by the analyzer" and _ok(mg) and \
                    re.match(r"^(?:only [\d.]+ dB clear of the analyzer's own|DAC's own [≤≥] this, only [\d.]+ dB clear)", str(c.get("why") or "")):
                # (C6, A15, 0.39.0: which way the DAC's own lies only where the reading carries a bound, from its sign
                # alone (PR.limited_why); the margin to a tenth, rounded down, beside it)
                c["marginDb"] = float(mg)
                if c.get("bound") in PR.BOUNDS:
                    c["why"] = f"DAC's own {'≥' if c['bound'] in ('>', '≥') else '≤'} this, only {_m(math.floor(float(mg) * 10 + 1e-9) / 10, 1)} dB clear"
        if f.get("per"):
            g = PR._figure(f["id"], f["name"], f["per"], f["card"], f["order"])
            f["standing"], f["why"] = g["standing"], g.get("why") or f.get("why")
            lim = [c for c in f["per"].values() if isinstance(c, dict) and _ok(c.get("marginDb"))]
            if len(lim) > 1 and g["standing"] == "limited by the analyzer":
                f["why"] = min(lim, key=lambda c: c["marginDb"])["why"]
        if m not in PR.DAC_ONLY:                       # (a page only a DAC plays gives its figures as its tables and the report do)
            _same_decimals(f)
        else:
            _same_place(f)
    three_tables: List[Dict[str, Any]] = []
    if m == "imd":
        # (0.50.0) Three-tone: the analogue result's own presentation, its figures after the pairs' and the multitone's
        tf, three_tables, marks = _dac_three(res, by, dsd)
        figs += tf
        from .runpage import CARDS
        n_cards = sum(1 for f in figs if f.get("card"))
        if tf and n_cards > CARDS:
            # (0.50.0) every card of the set at once: AES17's two pairs, the other three pairs and the multitone, and
            # Three-tone's four totals, one measurement's set never cut in two (present.js and the report read it)
            out["cardsMost"] = n_cards
        if marks:
            out["three"] = dict(marks, stimulus="threetone")
        # (0.52.0) what the Spectrum view marks on each pair's capture
        pairs = _dac_pairs(res)
        if pairs:
            out["pairs"] = pairs
    # the idle noise's margin over the analyzer's own, said on its card (beside it where it is clear of it; its
    # standing's reason says it where it is not), never on a card of its own
    marg = next((f for f in figs if f["id"] == "#ownMargin"), None)
    idle = next((f for f in figs if f["id"] == "idleNoise"), None)
    if marg and idle:
        for c, x in (idle.get("per") or {}).items():
            mc = (marg.get("per") or {}).get(c) or (marg.get("per") or {}).get("LR") or {}
            if isinstance(x, dict) and x.get("value") is not None and mc.get("value") is not None and mc.get("standing") == "measured":
                x["where"] = f"{mc['text']} dB above the analyzer's own"
    SW._merge_shown(figs)
    tables = ({"noise": _dac_lines, "imd": _dac_products, "trend": _dac_readings}[m](res, out) if m in PAGES
              else _family_tables(m, res, {s["id"]: s["name"] for s in out["stimuli"]}) + _own_tables(m, res, out))
    if m == "imd":
        tables += _dac_bands(res) + three_tables
    if m == "trend":
        _said_once(out)
    for f in figs:
        if f["id"] in ("powerLine", "#largestLine") and m == "noise":
            f["table"] = "lines"
        if f["id"].startswith("pairProducts:") and m == "imd":
            f["table"] = "products"
            pair = f["id"].split(":", 1)[1]
            f["rows"] = [i for i, r in enumerate(tables[0]["rows"]) if r[0] == pair_words(pair or "")]
        if f["id"] == "diffFreq" and m == "imd":
            # (what it sums: three 500 Hz bands at the difference products, against the band at the lower tone)
            bands = next((t for t in tables if t["id"] == "bands"), None)
            f["table"], f["rows"] = ("bands", list(range(len(bands["rows"])))) if bands else (None, [])
            f["detail"] = list(f.get("detail") or []) + [["Sums", "the level in 500 Hz bands at 2, 16 and 22 kHz, the difference products"],
                                                         ["Against", "the level in the same band at the 18 kHz tone"]]
        if f["id"] == "modDist" and m == "imd":
            f["table"], f["rows"] = None, []
            f["detail"] = list(f.get("detail") or []) + [["Sums", "the level in 40 Hz bands at the two sidebands, 7.952 and 8.034 kHz"],
                                                         ["Against", "the level in the same band at the 7.993 kHz tone"]]
        if f["id"] == "gainStability":
            f["table"] = "readings"
    if m == "trend":                                  # (its graph opens on the gain over time; no tone's spectrum)
        out["views"] = sorted([v for v in out["views"] if v["id"] not in ("spectrum", "kept")], key=lambda v: v["id"] != "stability")
        # a reading whose record a failed stream check named: said on its row (its part's number, never its place)
        broke = {str(a).split(",")[0].strip() for k in out.get("checks") or [] if k.get("family") == "continuity"
                 and k.get("verdict") == "failed" for a in k.get("at") or []}
        for r in tables[0]["rows"]:
            if f"stab:{int(r[0]) - 1}" in broke:
                r[-1] = "; ".join(x for x in (r[-1], "a dropout in its record") if x)
    if m in PR.DAC_ONLY:
        # at most four cards, those the run read first; one the run read past them is a figure of All results
        for f in [f for f in figs if f["card"] and any((x or {}).get("value") is not None or (x or {}).get("standing") == "withheld"
                                                       for x in (f.get("per") or {}).values())][CARDS_MOST:]:
            f["card"] = False
        _dac_only_cards(m, res, figs, tables, {s["id"]: s["name"] for s in out["stimuli"]})
    names = {x["id"]: x["name"] for x in out["stimuli"]}
    for f in figs:                                     # (a name that says its signal already: never said twice)
        if f.get("stimulus") and re.split(r",| at ", names.get(f["stimulus"], ""))[0].lower() in f["name"].lower():
            f["stimulus"] = None
    if m == "nmod":
        _within_steady(figs)
    out.update(figures=figs, kind="tables", tables=tables, stimWord="Signal")
    # (a card withheld for a broken record stays a card, its standing saying so: never in the line of what was not measured)
    out["missing"] = [{"id": f["id"], "name": f["name"], "why": f.get("short") or PR._one_why(f)} for f in figs if f["card"] and all(
        (x or {}).get("value") is None and (x or {}).get("text") in ("—", "") and (x or {}).get("standing") != "withheld"
        for x in f["per"].values())]
    if m in PR.DAC_ONLY:
        # (what the run played and could give no figure for, apart from what it never played; on Noise modulation the
        # weak tones that could not be timed, said as that)
        untimed = m == "nmod" and any(str(a).startswith("lowmod:") for k in (res.get("dac") or {}).get("paths") or []
                                      if k.get("name") == "continuity" for a in (k.get("figures") or {}).get("notChecked") or [])
        for x in out["missing"]:
            if untimed and x["id"] in ("noiseModLow", "noiseModLowExpected") and str(x["why"]).startswith("fewer than two levels"):
                x["why"] = "the weak tones could not be timed on this route"
            x["measured"] = not NOT_PLAYED.search(str(x["why"]))
        # (whether any reading of this page is of a kind its characterisation judges: only then is the next run's
        # characterisation worth a word)
        out["judgesOwn"] = any(r.get("standing") is not None and str(r.get("key") or "").split(":")[0] not in NEVER_JUDGED
                               for p in (res.get("dac") or {}).get("results") or [] if p.get("procedure") in PR.page_procedures(m, res)
                               for r in p.get("readings") or [])
    return out


# Low-level noise modulation read no larger than what steady noise alone shows (1.4, 0.39.0, a rule of how it is shown:
# the stored reading, its bound and its standing are not changed): its "> " and any direction left off the card, which
# says in a few words that the change is within steady noise and that the analyzer's noise could hide one; Detail
# gives both figures. Above the steady-noise figure the bound and its direction stand.
STEADY_WHY = "within steady noise, analyzer noise may hide changes"


def _within_steady(figs: List[Dict[str, Any]]) -> None:
    by = {f["id"]: f for f in figs}
    low, exp = by.get("noiseModLow"), by.get("noiseModLowExpected")
    if not low or not exp:
        return
    ev = {ch: (c or {}).get("value") for ch, c in (exp.get("per") or {}).items() if _ok((c or {}).get("value"))}
    if not ev:
        return
    within = []
    for ch, c in (low.get("per") or {}).items():
        e = ev.get(ch) if ch in ev else ev.get("LR") if "LR" in ev else max(ev.values())
        if not isinstance(c, dict) or not _ok(c.get("value")) or e is None or float(c["value"]) > float(e) + 1e-9:
            continue
        shown = re.sub(r"^[<>≤≥]\s*", "", str(c.get("text") or ""))
        c["bound"] = None
        c["text"] = shown
        c["alt"] = re.sub(r"^[<>≤≥]\s*", "", str(c.get("alt") or ""))
        c["why"] = STEADY_WHY
        c["whyWhole"] = (f"The largest change read, {shown}, is no larger than steady noise alone shows "
                         f"({T.num(float(e), 'dB')}): no change is shown, and the analyzer's own noise could hide one.")
        within.append(ch)
    read = [ch for ch, c in (low.get("per") or {}).items() if isinstance(c, dict) and _ok(c.get("value"))]
    if within and len(within) == len(read):
        low["why"] = STEADY_WHY
    elif within:                                  # (one channel within, one above: each channel's said, fix 2 item 6)
        above = [ch for ch in read if ch not in within]
        low["why"] = f"{', '.join(within)} within steady noise, {', '.join(above)} above it"


def steady_display(got: Dict[str, Any]) -> Dict[str, Any]:
    """Noise modulation's display rule (fix 2, item 6) applied before anything is drawn from the run: a copy of `got`
    in which each low-level noise modulation reading no larger than steady noise shows on its channel carries no bound,
    and the procedure's own summary words drop their ">" for those channels; so the card, its Detail, All results, the
    checks' evidence and the run card say one thing. The stored run and its CSV are not touched."""
    import copy
    res = (got or {}).get("results") or {}
    procs = ((res.get("dac") or {}).get("results")) or []
    if not any(p.get("procedure") == "aes17more.noise_mod_low" for p in procs if isinstance(p, dict)):
        return got
    out = copy.deepcopy(got)
    for p in out["results"]["dac"]["results"]:
        if not isinstance(p, dict) or p.get("procedure") != "aes17more.noise_mod_low":
            continue
        rs = [r for r in p.get("readings") or [] if isinstance(r, dict)]
        e = {str(r.get("channel") or ""): float(r["value"]) for r in rs if r.get("key") == "noiseModLowExpected" and _ok(r.get("value"))}
        if not e:
            continue
        least = min(e.values())
        within = set()
        for r in rs:
            k = str(r.get("key") or "")
            if (k == "noiseModLow" or k.startswith("noiseModLow:")) and r.get("bound") in (">", "≥") and _ok(r.get("value")):
                lim = e.get(str(r.get("channel") or ""), least)
                if float(r["value"]) <= lim + 1e-9:
                    r["bound"] = None
                    within.add(str(r.get("channel") or ""))

        def strip(text: str) -> str:
            def one(m):
                ch, v = m.group(1), float(m.group(2))
                lim = e.get(ch, least) if ch else least
                return (ch + " " if ch else "") + m.group(2) + " dB" if v <= lim + 1e-9 else m.group(0)
            return re.sub(r"(?:\b([LR]) )?> ?(\d+(?:\.\d+)?) dB", one, text)

        def walk(x):
            if isinstance(x, str):
                return strip(x)
            if isinstance(x, list):
                return [walk(y) for y in x]
            if isinstance(x, dict):
                return {k: walk(v) for k, v in x.items()}
            return x
        for k in ("summary", "record", "checks"):        # (its own words, its record and its checks' evidence)
            if k in p:
                p[k] = walk(p[k])
        # (the run's list of checks, whose words name these readings: the evidence's rows are read from them)
        out["results"]["checks"] = [dict(c, text=strip(str(c.get("text")))) if isinstance(c, dict) and "noise modulation" in str(c.get("text")).lower()
                                    and "Low-level" in str(c.get("text")) else c for c in out["results"].get("checks") or []]
    return out


# a card's reason that says the run never played its part (else it played it and could give no figure)
NOT_PLAYED = re.compile(r"too near full scale|within 3 dB of full scale|was played|not measured in this run|not asked")


_NUM_TEXT = re.compile(r"^([<>]\s)?([+−-]?)(\d+(?:\.(\d+))?)(\s.+)$")


def _same_place_row(texts: List[str], values: List[Any]) -> List[str]:
    """A row's channels to the same place, as their card reads them."""
    per = {str(i): {"text": x, "value": v} for i, (x, v) in enumerate(zip(texts, values)) if _ok(v)}
    _same_place({"per": per})
    return [per[str(i)]["text"] if str(i) in per else x for i, x in enumerate(texts)]


def _same_place(f: Dict[str, Any]) -> None:
    """The channels of one card written to one place ("< −91.1" beside "< −91.0", "48.9 kHz" beside "50.0 kHz"): the one
    rule, app.figs.pair. Its value stays the run's."""
    FG.pair([c for c in (f.get("per") or {}).values() if isinstance(c, dict)])


def _same_decimals(f: Dict[str, Any]) -> None:
    """One number of decimals to a figure ("−0.04 dB" beside "0.035 dB"): the same rule, app.figs.pair."""
    _same_place(f)


def _dac_readings_of(res: Dict[str, Any], prefix: str) -> List[Dict[str, Any]]:
    return [dict(r, procedure=p.get("procedure")) for p in ((res.get("dac") or {}).get("results") or [])
            for r in p.get("readings") or [] if str(r.get("key") or "").startswith(prefix)]


def _dac_lines(res: Dict[str, Any], out: Dict[str, Any]) -> List[Dict[str, Any]]:
    from . import dacviews as DV
    levels = DV._Levels(res)
    rows: Dict[int, Dict[str, Any]] = {}
    for r in _dac_readings_of(res, "powerLine:"):
        try:
            n = int(str(r["key"]).split(":")[1])
        except (ValueError, IndexError):
            continue
        rows.setdefault(n, {})[str(r.get("channel") or "LR")] = r
    # the mains as the run read it (its procedure's record), else from a line its label places; never one assumed
    mains = next((float(rc["mainsHz"]) for p in (res.get("dac") or {}).get("results") or []
                  for rc in [((p.get("record") or {}).get("powerLine") or p.get("record") or {})] if _ok(rc.get("mainsHz"))), None)
    if mains is None:
        for n, x in rows.items():
            mm = re.search(r"at (\d+(?:\.\d+)?) Hz", next((str(r.get("label")) for r in x.values()), ""))
            if mm:
                mains = float(mm.group(1)) / n
                break
    out_rows = []
    for n in sorted(rows):
        lab = next((str(r.get("label")) for r in rows[n].values()), "")
        mm = re.search(r"at (\d+(?:\.\d+)?) Hz", lab)
        hz = float(mm.group(1)) if mm else (mains * n if mains else None)
        # (each line as its card and the record write it, one reading one way on the page: "−142 dBV", never "−141.5"
        # in this table and "−142" in the next)
        cells = [_dac_table_cell(rows[n][c], levels, "dBV", as_card=True) if c in rows[n] else DASH for c in "LR"]
        out_rows.append([("The mains" if n == 1 else f"{n} × the mains"), SW._hz_col(hz)] + cells)
    return [{"id": "lines", "title": "Mains hum, line by line", "head": ["Line", "Frequency", "L", "R"], "top": [["", 2], ["Level", 2]],
             "numeric": [1, 2, 3], "rows": out_rows, "empty": "No mains line was read in this run."}]


def _dac_largest_line(res: Dict[str, Any], out: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    from . import dacviews as DV
    levels = DV._Levels(res)
    per, rows = {}, []
    lines = _dac_readings_of(res, "powerLine:")
    if not lines:
        return None
    for c in "LR":
        rs = [r for r in lines if (r.get("channel") or "") == c and _ok(r.get("value"))]
        if not rs:
            per[c] = dash("no line read on this channel")
            continue
        r = max(rs, key=lambda r: float(r["value"]))
        cl = SW._dac_cell(r, levels, False)
        mm = re.search(r"at (\d+(?:\.\d+)?) Hz", str(r.get("label")))
        cl["where"] = "at " + _hz(float(mm.group(1))) if mm else ""
        per[c] = cl
        try:
            rows.append(int(str(r["key"]).split(":")[1]) - 1)
        except (ValueError, IndexError):
            pass
    f = _fig("#largestLine", DAC_NAMES["#largestLine"], per, True, 3, table="lines", rows=rows)
    return f


def _dac_own_margin(f: Optional[Dict[str, Any]], res: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The idle noise against the analyzer's own, as its reading's standing kept the margin: a signed figure, or why
    there is none."""
    if not f:
        return None
    per = {}
    rs = {str(r.get("channel") or "LR"): r for r in _dac_readings_of(res, "idleNoise") if r.get("key") == "idleNoise"}
    for c in "LR":
        r = rs.get(c) or {}
        mg = (r.get("standing") or {}).get("marginDb")
        st = (r.get("standing") or {}).get("word")
        if _ok(mg):
            per[c] = PR.cell(float(mg), _sg(float(mg), 1), "dB", "db",
                             standing="limited by the analyzer" if st == "limited by the analyzer" else "measured",
                             why="under 9.5 dB clear of it" if st == "limited by the analyzer" else "")
        elif r.get("value") is None:
            per[c] = dash("no idle noise read")
        else:
            per[c] = dash("no analyzer figure for these inputs", "not judged")
    return _fig("#ownMargin", "Above the analyzer's own", per, True, 4,
                detail=[["Of", "the idle channel noise"], ["Against", "the analyzer's own noise, from its characterisation"]])


def _dac_products(res: Dict[str, Any], out: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every product of every pair a row: the pair, the product, its order and frequency, each channel's level."""
    rows: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in _dac_readings_of(res, "pairProduct:"):
        bits = str(r["key"]).split(":")
        if len(bits) < 3:
            continue
        rows.setdefault((bits[1], bits[2]), {})[str(r.get("channel") or "LR")] = r
    order = list(dict.fromkeys(k[0] for k in rows))
    out_rows = []
    for (pair, code), x in sorted(rows.items(), key=lambda t: (order.index(t[0][0]), _order_of(next(iter(t[1].values()))), _freq_of(next(iter(t[1].values()))))):
        r0 = next(iter(x.values()))
        lab = str(r0.get("label") or "")
        mm = re.match(r"Product (.+?) at (\d+(?:\.\d+)?) Hz, order (\d+)", lab)
        cells = []
        for c in "LR":
            r = x.get(c)
            if not r:
                cells.append(DASH)
            elif r.get("value") is None:
                cells.append(DASH)
            else:
                cells.append(_dac_table_cell(r, None, "dB"))
        note = next((str(r.get("reason")) for r in x.values() if r.get("value") is None and r.get("reason")), "")
        out_rows.append([pair_words(pair), mm.group(1) if mm else code, f"d{mm.group(3)}" if mm else DASH,
                         SW._hz_col(float(mm.group(2))) if mm else DASH] + cells + [note[:1].upper() + note[1:] if note else ""])
    return [{"id": "products", "title": "The products, pair by pair", "head": ["Pair", "Product", "Order", "Frequency", "L", "R", "Note"],
             "top": [["", 4], ["Against the tones", 2], ["", 1]], "numeric": [3, 4, 5], "rows": out_rows,
             "note": "<: under the noise there, the bound it lies below." if any("<" in str(c) for r in out_rows for c in r) else "",
             "empty": "No product of a pair was read in this run."}]


def _dac_table_cell(r: Dict[str, Any], levels: Any, unit: str, as_card: bool = False) -> str:
    """A reading in a table's cell as its card gives it: a bound rounded outward; a range where the reading is one
    (the card's figure and the range it lies in), never the bare figure in its place. as_card: the figure written as
    the card and the record write it (one reading one way on the page), else to one decimal, the column's."""
    if not _ok(r.get("value")):
        return DASH
    iv = r.get("interval") if isinstance(r.get("interval"), (list, tuple)) else ((r.get("standing") or {}).get("interval") if isinstance(r.get("standing"), dict) else None)
    t = _dac_cell_text(r, unit) if as_card else SW._fixed_cell(r, ("", unit, 1, False))
    if isinstance(iv, (list, tuple)) and len(iv) == 2 and all(_ok(x) for x in iv) and not r.get("bound"):
        return f"{t} ({_m(PR._outward(float(iv[0]), 0, False), 0)} to {_m(PR._outward(float(iv[1]), 0, True), 0)})"
    return t


def _dac_bands(res: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Difference-frequency distortion's bands, a row each: what the reading sums, each channel's level against the
    band at the lower tone."""
    rows: Dict[str, Dict[str, Any]] = {}
    for r in _dac_readings_of(res, "diffFreqBand:"):
        rows.setdefault(str(r["key"]).split(":", 1)[1], {})[str(r.get("channel") or "LR")] = r
    out = []
    for k in sorted(rows, key=lambda k: float(re.sub(r"[^\d.]", "", k) or 0)):
        x = rows[k]
        r0 = next(iter(x.values()))
        note = next((str(r.get("reason")) for r in x.values() if r.get("value") is None and r.get("reason")), "")
        out.append([f"Near {k.replace('k', ' kHz')}"] + [_dac_table_cell(x[c], None, "dB") if c in x else DASH for c in "LR"]
                   + [note[:1].upper() + note[1:] if note else ""])
    return [{"id": "bands", "title": "Difference-frequency bands, 500 Hz each", "head": ["Band", "L", "R", "Note"],
             "top": [["", 1], ["Against the 18 kHz band", 2], ["", 1]], "numeric": [1, 2], "rows": out,
             "empty": "No band of the difference products was read."}] if out else []


def _said_once(out: Dict[str, Any]) -> None:
    """Readings over time on a DAC: what its every reading shares said once. Its readings all play the one signal, so
    the record's rows of each part's signal, digest and levels are one row each for every reading (the level figures a
    row each), and a list of every reading in a check's words is said as every reading."""
    names = {s["id"]: s for s in out.get("stimuli") or []}
    stab = [s for i, s in names.items() if i.startswith("stab:")]
    for sec in out.get("record") or []:
        seen, rows = set(), []
        for r in sec.get("rows") or []:
            label, val = str(r[0]), str(r[1]) if len(r) > 1 else ""
            key = (re.sub(r"(?:−|-)?\d+(?:\.\d+)? dBFS$", "", label).strip(), val)
            if stab and re.match(r"^(Signal|Digest of|Level figures of) ", label) and len(stab) > 1:
                if key in seen:
                    continue
                seen.add(key)
                head = re.sub(r" (?:−|-)?\d+(?:\.\d+)? dBFS$", "", label)
                if head == "Level figures of":
                    rows.append(["Level figures of every reading", "", ""] if len(r) > 2 else ["Level figures of every reading", ""])
                    for part in [p.strip() for p in val.split(",") if p.strip()]:
                        mm = re.match(r"^(.*?)\s+((?:−|-)?\d.*)$", part)
                        rows.append(["  " + (mm.group(1) if mm else part), mm.group(2) if mm else ""] + ([""] if len(r) > 2 else []))
                    continue
                rows.append([("Signal of every reading" if head == "Signal" else "Digest of every reading")] + list(r[1:]))
                continue
            rows.append(r)
        sec["rows"] = rows
        sec["notes"] = [_once(str(n)) for n in sec.get("notes") or []]
    for k in out.get("checks") or []:
        ev = k.get("evidence") or {}
        if ev.get("words"):
            ev["words"] = [_once(str(w)) for w in (ev["words"] if isinstance(ev["words"], list) else [ev["words"]])]


def _once(t: str) -> str:
    """A list of one name over and over said once ("in −6 dBFS, −6 dBFS, … −6 dBFS" as "in every reading"), and the
    same clause said once with how many it is said of."""
    t = re.sub(r"((?:−|-)?\d+(?:\.\d+)? dBFS)(?:, \1){2,}", "every reading", t)
    parts = t.split("; ")
    out, n = [], {}
    for p in parts:
        n[p] = n.get(p, 0) + 1
        if n[p] == 1:
            out.append(p)
    return "; ".join(p + (f" (each of {n[p]})" if n[p] > 1 else "") for p in out)


def _order_of(r: Dict[str, Any]) -> int:
    mm = re.search(r"order (\d+)", str(r.get("label") or ""))
    return int(mm.group(1)) if mm else 0


def _freq_of(r: Dict[str, Any]) -> float:
    mm = re.search(r"at (\d+(?:\.\d+)?) Hz", str(r.get("label") or ""))
    return float(mm.group(1)) if mm else 0.0


def _dac_readings(res: Dict[str, Any], out: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Each reading of the gain over time a row, by the part it played: when it was read and each channel's level, as the
    gain-stability procedure's record keeps them; a reading it left out a row of its own saying so."""
    rec = next(((p.get("record") or {}).get("gainStability") for p in (res.get("dac") or {}).get("results") or []
                if p.get("procedure") == "aes17more.gain_stability"), None) or {}
    played = sorted([k for k in ((res.get("dac") or {}).get("record") or {}).get("testLevels") or {} if str(k).startswith("stab:")],
                    key=lambda k: int(k.split(":")[1]) if k.split(":")[1].isdigit() else 0)
    parts, times = list(rec.get("parts") or []), list(rec.get("times") or [])
    lv = {c: list(((rec.get(c) or {}).get("levelsDbv")) or []) for c in "LR"}
    rows = []
    for k in played or parts:
        i = parts.index(k) if k in parts else None
        n = int(k.split(":")[1]) + 1 if k.split(":")[1].isdigit() else len(rows) + 1
        if i is None:
            rows.append([str(n), DASH, DASH, DASH, "left out of the run's figures"])
            continue
        rows.append([str(n), clock(times[i]) if i < len(times) else DASH]
                    + [_sg(lv[c][i], 3) if i < len(lv[c]) and _ok(lv[c][i]) else DASH for c in "LR"] + [""])
    return [{"id": "readings", "title": "The readings, one by one", "head": ["Reading", "Time", "L", "R", "Note"],
             "top": [["", 2], ["Level, dBV", 2], ["", 1]], "numeric": [2, 3], "rows": rows,
             "empty": "The run saved no reading of its level over time."}]


# == the four pages only a DAC plays: Noise modulation, Out of band, Low-level signals, J-test and jitter ===================
# Their cards are readings the run stored (DAC_FIGS above), each said where it was read (WHERE: the band, the tone or the
# frequency its own notes or label give); what they read band by band, tone by tone or line by line is a table a family
# of keys, a row a key's suffix (FAMILY_TABLES); every other reading stays in "All results", procedure by procedure.

def _suffix_hz(s: str) -> Optional[float]:
    """A key's suffix as the frequency it names ("12500", "31.5", "12k5"): None where it names none."""
    t = str(s).replace("k", ".") if re.fullmatch(r"\d+k\d*", str(s)) else str(s)
    try:
        v = float(t) * (1000.0 if re.fullmatch(r"\d+k\d*", str(s)) else 1.0)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def _hz_of(text: str) -> Optional[float]:
    """The frequency a name says ("8.498 kHz", "50 Hz"), or None."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?) (k?Hz)", str(text).strip())
    return float(m.group(1)) * (1000.0 if m.group(2) == "kHz" else 1.0) if m else None


def _hz_name(f: Optional[float]) -> str:
    """A frequency as a row or a card names it, every digit it has: "50 Hz", "10.25 kHz", "31.5 Hz"."""
    if f is None or not _ok(f):
        return DASH
    f = float(f)
    return (f"{f / 1000:g} kHz" if abs(f) >= 1000 else f"{f:g} Hz").replace("-", MINUS)


# a page's tables, a family of keys each: (id, title, the first column's heading, how a row's suffix is named,
# [(key family, its columns' heading, unit), ...], what an empty table says)
def _row_hz(s: str, r: Optional[Dict[str, Any]] = None) -> Tuple[Any, str]:
    f = _suffix_hz(s)
    return (f if f is not None else 1e18, _hz_name(f) if f is not None else str(s))  # noqa


def _row_level(s: str, r: Optional[Dict[str, Any]] = None) -> Tuple[Any, str]:
    try:
        v = float(str(s).replace(MINUS, "-"))
    except ValueError:
        return (1e18, str(s))
    return (-v, NM.level_name(v))


def _row_plain(s: str, r: Optional[Dict[str, Any]] = None) -> Tuple[Any, str]:
    return (0, str(s))


def _peaks_row(s: str, r: Optional[Dict[str, Any]] = None) -> Tuple[Any, str]:
    try:
        n = int(s)
    except ValueError:
        return (1e9, str(s))
    return (n, {2: "a half", 3: "a third", 4: "a quarter", 6: "a sixth", 8: "an eighth"}.get(n, f"1/{n}") + " of the rate")


def _row_lsb(s: str, r: Optional[Dict[str, Any]] = None) -> Tuple[Any, str]:
    try:
        return (int(s), f"±{int(s)} LSB")
    except ValueError:
        return (1e9, str(s))


def _row_label(rx: str):
    """A row named by its reading's own label (the part of it rx takes), in the order the run read them."""
    def name(s: str, r: Optional[Dict[str, Any]] = None) -> Tuple[Any, str]:
        m = re.search(rx, str((r or {}).get("label") or ""))
        return (0, m.group(1) if m else str(s))
    return name


def _row_dsd_level(s: str, r: Optional[Dict[str, Any]] = None) -> Tuple[Any, str]:
    """A DSD level as a row names it ("−20 dB SA-CD"); the stream's own copy of a reading ("−20Sent") is not a row."""
    try:
        v = float(str(s).replace(MINUS, "-"))
    except ValueError:
        return (1e18, "")
    return (-v, NM.level_name(v, "dsd"))


_row_part = "part"                     # a row named by the part it was read at, as the page names that part


FAMILY_TABLES = {
    "nmod": (("sigbands", "Signal modulation noise, band by band", "Band", _row_hz,
              (("sigModNoise", "dB re the tone", "dB"),), "No band of the signal modulation noise was read."),
             ("lowbands", "Low-level noise modulation, band by band", "Band", _row_hz,
              (("noiseModLow", "Highest less lowest level", "dB"),), "No band of the low-level noise modulation was read.")),
    "oob": (("images", "Images, tone by tone", "Tone", _row_hz,
             (("images", "Image products, dB re the reference", "dB"), ("imageNarrow", "First image alone", "dB")),
             "No image was read in this run."),
            ("compression", "Compression at full scale, tone by tone", "Tone", _row_hz,
             (("compression", "Compression", "dB"), ("image0", "Its image, dBc", "dBc")),
             "No compression against frequency was read in this run."),
            ("peaks", "Intersample peaks, by the tone's fraction of the rate", "Tone at", None,
             (("peaksCompression", "Peak against the lower copy", "dB"), ("peaksProducts", "Products against the lower copy", "dBc")),
             "No intersample peaks were read in this run.")),
    "lowlevel": (("staircase", "The staircase, step by step", "Step", _row_lsb,
                  (("staircase", "Level read", "LSB"),), "No staircase was read in this run."),
                 ("offsets", "The tone on each offset", "Offset", _row_label(r"Tone on (.+?), "),
                  (("offsetTone", "Tone's level", "dBV"), ("offsetThd", "THD", "dBc"), ("offsetNoise", "Noise, 20 Hz to 20 kHz", "dBV")),
                  "No offset was played in this run."),
                 ("idle", "Idle tones, signal by signal", "Signal", "part",
                  (("idleLines", "Lines over the floor", ""), ("idleSpectrum", "Strongest line over the floor", "dB")),
                  "No idle-tone signal was read in this run.")),
    "oob/dsd": (("dsdfilter", "The DSD filter, band by band", "Band", _row_hz,
                 (("dsdFilter", "Response against 1 kHz", "dB"),), "No band of the DSD filter was read."),),
    "lowlevel/dsd": (("whose", "Whose artefact, line by line", "Line", _row_label(r"Whose artefact: (.+)$"),
                      (("whose", "Spread across the profiles", "dB"),), "No artefact was compared."),
                     ("harmonics", "Harmonic 2 at each level", "Level", _row_dsd_level,
                      (("h2", "Harmonic 2", "dBc"),), "No harmonic was read."),
                     ("harmonics3", "Harmonic 3 at each level", "Level", _row_dsd_level,
                      (("h3", "Harmonic 3", "dBc"),), "No harmonic was read.")),
    "jtest": (("skirts", "Skirt as jitter, tone by tone", "Tone", "part",
               (("jitterSkirt", "Jitter RMS", "ns"),), "No skirt was read in this run."),
              ),
}


# what a table's figures are, said once under it (the old page's foot for these readings)
TABLE_NOTES = {"peaks": "Against the lower copy: the same tone 3.01 dB lower, scaled up and taken off as vectors, so what a "
                        "linear DAC does to both cancels, its images included; clipping between the samples does not."}


def _family_rows(res: Dict[str, Any], fam: str) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """Each reading of a key family with a suffix ("sigModNoise:400"), by suffix and channel."""
    out: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for r in _dac_readings_of(res, fam + ":"):
        k = str(r.get("key"))
        if k.split(":")[0] != fam:
            continue
        out.setdefault(k.split(":", 1)[1], {}).setdefault(str(r.get("channel") or "LR"), r)
    return out


def _family_tables(m: str, res: Dict[str, Any], parts: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    out = []
    dsd = PR.is_dsd(res)
    for tid, title, first, name_of, fams, empty in FAMILY_TABLES.get(f"{m}/dsd" if dsd else m, ()):
        if name_of == "part":
            order = list(parts or {})
            name_of = (lambda s, r=None: (order.index(s) if s in order else len(order), (parts or {}).get(s, s)))
        name_of = name_of or _peaks_row
        got = {fam: _family_rows(res, fam) for fam, _, _ in fams}
        sufs = list(dict.fromkeys(s for g in got.values() for s in g))
        if not sufs:
            continue
        rows = []
        lead = {s: next((x for g in got.values() for x in g.get(s, {}).values()), None) for s in sufs}
        for s in sorted((s for s in sufs if name_of(s, lead[s])[1]), key=lambda s: name_of(s, lead[s])[0]):
            cells, notes = [], []
            for fam, _, unit in fams:
                x = got[fam].get(s) or {}
                said_by: Dict[str, str] = {}
                pair = [x.get(c) or x.get("LR") for c in "LR"]
                texts = _same_place_row([_dac_cell_text(r, unit) if r else DASH for r in pair],
                                        [(r or {}).get("value") for r in pair])
                for c, r, shown in zip("LR", pair, texts):
                    cells.append(shown)
                    if r and r.get("value") is None and r.get("reason") and str(r["reason"]) not in notes:
                        notes.append(str(r["reason"]))
                    said_by[c] = _cell_standing(r) if r and r.get("value") is not None else ""
                # (how each channel's reading stands: once where both stand alike, else each its own)
                if said_by.get("L") and said_by.get("L") == said_by.get("R"):
                    notes.append(said_by["L"])
                else:
                    notes += [f"{c}: {w}" for c, w in said_by.items() if w]
            note = PR._by_name("; ".join(notes), {k: v for k, v in (parts or {}).items()})
            rows.append([name_of(s, lead[s])[1][:1].upper() + name_of(s, lead[s])[1][1:]] + cells + [note[:1].upper() + note[1:] if note else ""])
        n = len(fams)
        every = []
        if len(rows) > 1 and len({r[-1] for r in rows}) == 1 and rows[0][-1]:
            every = [rows[0][-1]]                    # (a note every row shares: said once, above the table)
            rows = [r[:-1] + [""] for r in rows]
        out.append({"allRows": every, "id": tid, "title": title, "head": [first] + ["L", "R"] * n + ["Note"],
                    "top": [["", 1]] + [[g, 2] for _, g, _ in fams] + [["", 1]], "numeric": list(range(1, 1 + 2 * n)),
                    "rows": rows, "empty": empty,
                    "note": " ".join(x for x in (TABLE_NOTES.get(tid, ""), "<: at most this, >: at least this; each cell's reason in its "
                                                  "reading's row under the other readings." if any(
                        str(c).startswith(("<", ">")) for r in rows for c in r[1:-1]) else "") if x)})
    return out


def _bound_why(rs: Dict[str, Dict[str, Any]], ch: str, bound: str) -> str:
    """Why a reading of a page only a DAC plays is a bound, as its own notes say it: under the noise where they say so;
    an upper bound by what it takes in (a skirt taken wholly as jitter); nothing clipped up to the most played; else
    only what its sign says."""
    r = rs.get(ch) or rs.get("LR") or rs.get("L") or {}
    notes = " | ".join(str(n) for n in r.get("notes") or []).lower()
    if "everything in the skirt taken as jitter" in notes:
        return "the whole skirt taken as jitter"
    if "no clipping up to the highest" in notes:
        return "no clipping up to the most played"
    if "meets the reference trace" in notes:
        return "the floor there limited it"
    key = str(r.get("key") or "").split(":")[0]
    if re.search(r"under the noise|clear of the noise|over the noise", notes) or key in ("jtest", "jtestControl"):
        return "under the noise there"
    if key == "idleSpectrum":
        return "no line stood out from the noise"
    if key in ("ringBefore", "ringAfter"):
        return "about the same as a perfect wire"
    return "at most this" if bound == "<" else "at least this"


def _time_text(ns: float, bound: Optional[str]) -> str:
    """A time read in ns as the report and every reading give it (ps under a nanosecond, µs from a thousand), a bound
    rounded outward."""
    from . import dacviews as DV
    b = bound if bound in ("<", ">") else None
    return (f"{b} " if b else "") + DV._time_words(ns, T.TOWARD.get(b))


def _cell_standing(r: Dict[str, Any]) -> str:
    """How a reading stands where it is more than measured, as "All results" says it: its standing's word and the
    range it lies in ("limited by the test signal; between −115 and −88.3 dBc"); '' for a plain reading or a bound,
    whose sign says it."""
    c = PR._dac_cell(r, None, False)
    st = c.get("standing")
    if st in (None, "measured", "a bound"):
        return ""
    span = str(c.get("span") or "")
    return PR.STANDING_WORDS(st, c.get("limitOf")) + (f"; {span}" if span and span not in str(st) else "")


def _dac_cell_text(r: Dict[str, Any], unit: str) -> str:
    """A reading in a table's cell exactly as its card gives it (the same rounding, a bound rounded outward, its unit),
    so one reading never reads two ways on one page; a dash where it has no value."""
    if not _ok(r.get("value")):
        return DASH
    if str(r.get("unit") or "") == "ns":
        return _time_text(float(r["value"]), r.get("bound"))
    c = PR._dac_cell(r, None, False)
    txt = str(c.get("text") or DASH)
    u = str(r.get("unit") or "")
    return txt if not u or txt.endswith(u) else f"{txt} {u}"


def _note_where(r: Dict[str, Any]) -> str:
    """Where a reading was read, as its own notes or label say it: the band a largest band lies in, the frequency of a
    line, the band a noise was summed over; '' where they say none."""
    notes = " | ".join(str(n) for n in r.get("notes") or [])
    lab = str(r.get("label") or "")
    m = re.search(r"largest in the band at (\d+(?:\.\d+)?) Hz", notes)
    if m:
        return f"in the {_hz_name(float(m.group(1)))} band"
    m = re.search(r"(?:^|\| )[Aa]t (\d+(?:\.\d+)?) (k?Hz)\b", notes)
    if m:
        return f"at {_hz_name(float(m.group(1)) * (1000.0 if m.group(2) == 'kHz' else 1.0))}"
    m = re.search(r"(?:^|\| )band (\d+(?:\.\d+)?) kHz to (\d+(?:\.\d+)?) kHz", notes)
    if m:                                         # (the band a DSD stream's noise was read in, cut at the capture's reach)
        return f"{_hz_name(float(m.group(1)) * 1000)} to {_hz_name(float(m.group(2)) * 1000)}"
    m = re.search(r"high-pass as a sum of bins from (\d+(?:\.\d+)?) kHz to (\d+(?:\.\d+)?) kHz", notes)
    if m:
        return f"{_hz_name(float(m.group(1)) * 1000)} to {_hz_name(float(m.group(2)) * 1000)}"
    m = re.search(r", tone at (\d+(?:\.\d+)?) Hz", lab)
    if m:
        return f"tone at {_hz_name(float(m.group(1)))}"
    m = re.search(r"round (\d+(?:\.\d+)?) kHz", lab)
    if m:
        return f"round {_hz_name(float(m.group(1)) * 1000)}"
    return ""


def _largest_suffix(res: Dict[str, Any], fam: str, c: str, value: Any) -> Optional[str]:
    """The suffix of the family's reading whose value is the headline's (the band or tone the largest was read at)."""
    if not _ok(value):
        return None
    for s, x in _family_rows(res, fam).items():
        r = x.get(c) or x.get("LR") or {}
        if _ok(r.get("value")) and abs(float(r["value"]) - float(value)) < 1e-9:
            return s
    return None


# a card of one of these pages and the table its figure was read in: (the table's id, the key family whose row the card's
# figure is, by its value); a card whose own reading names no family row points at the table alone
CARD_TABLE = {"compression": ("compression", "compression"), "headroomClip": (None, None), "sigModNoise": ("sigbands", "sigModNoise"), "noiseModLow": ("lowbands", "noiseModLow"),
              "noiseModLowExpected": ("lowbands", None), "images": ("images", "images"), "jtest": ("lines", None),
              "jtestControl": ("lines", None), "jitter": ("pairs", None), "jitterSkirt": ("skirts", None),
              "staircaseSmallestStep": ("staircase", None), "staircaseWorstError": ("staircase", None),
              "offsetToneSpread": ("offsets", None), "offsetNoiseSpread": ("offsets", None), "idleSpectrum": ("idle", None),
              "stopAtten": (None, None), "whose": ("whose", "whose"), "ringBefore": ("ringing", None), "ringAfter": ("ringing", None)}
# a card's dash whose reason runs long, said short on the card (the whole reason in its Detail): by the reason's words
SHORT_WHY = ((re.compile(r"^L1 is .* less than 3 dB"), "maximum input level too near full scale"),
             (re.compile(r"^no sideband pair holds every check"), "no sideband pair passed every check"),
             (re.compile(r"^one period only"), "one period only: no noise to judge by"),
             (re.compile(r"^fewer than two levels read"), "fewer than two levels read"),
             (re.compile(r"^no image of any tone of the sweep"), "no image within the capture's reach"),
             (re.compile(r"^the reference: the part was not analysed"), "its reference tone could not be read"),
             (re.compile(r"^the part was not analysed onto the DAC's grid"), "its tone could not be read"))


CARDS_MOST = 4                 # (two rows of two at 1280 by 800: the result, its checks line too, on the first screen)
ACROSS = ("staircaseSmallestStep", "staircaseWorstError", "offsetToneSpread", "offsetNoiseSpread", "noiseModLowExpected")


def _dac_only_cards(m: str, res: Dict[str, Any], figs: List[Dict[str, Any]], tables: List[Dict[str, Any]],
                    names: Optional[Dict[str, str]] = None) -> None:
    """Each card said where it was read (its band, its tone, its line's frequency, as its reading's notes or label say),
    and the row of its table it is, marked in its Detail."""
    reads: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for p in (res.get("dac") or {}).get("results") or []:
        for r in p.get("readings") or []:
            reads.setdefault(str(r.get("key")), {}).setdefault(str(r.get("channel") or "LR"), r)
    by_id = {t["id"]: t for t in tables}
    judged = judges_own(res)
    bands: Dict[str, str] = {}
    for f in figs:
        rs = reads.get(f["id"]) or {}
        tid, fam = CARD_TABLE.get(f["id"], CARD_TABLE.get(f["id"].split(":")[0], (None, None)))
        rows = []
        per = f.get("per") or {}
        def place(c: str) -> str:
            """Where channel c's reading was read: the line's own frequency (J-test), the worst tone (images), else as
            its notes say."""
            r = rs.get(c) or rs.get("LR") or {}
            v = r.get("value")
            if f["id"] in ("jtest", "jtestControl"):
                hz = _jtest_line_hz(res, f["id"], c, v)
                if hz is not None:
                    tone = _jtest_tone(res)
                    return f"at {_jline_hz(hz)}" + (f", {_offset_words(hz - tone)} from the tone" if tone is not None else "")
            if fam == "images" and _ok(v):
                s = _largest_suffix(res, fam, c, v)
                if s is not None:
                    return f"the {_hz_name(_suffix_hz(s))} tone" + _against(r)
            own = _card_where(f["id"], r, rs, res, c)
            if f["id"].startswith("stopAtten"):
                return own                               # (the range searched, never "round 48 kHz")
            return ", ".join(x for x in (_note_where(r), own) if x)
        if set(per) == {"LR"} and {"L", "R"} <= set(rs) and place("L") != place("R"):
            # (one figure for both channels, read at two places: each channel its own, never one place for both)
            from . import dacviews as DV
            f["per"] = per = {c: dict(SW._dac_cell(rs[c], DV._Levels(res), False), **{k: v for k, v in per["LR"].items()
                                                                                     if k in ("standing", "why")}) for c in "LR"}
        for x in per.values():                           # (a time as every reading gives it: ps, ns or µs)
            if isinstance(x, dict) and x.get("unit") == "ns" and _ok(x.get("value")):
                x["text"] = _time_text(float(x["value"]), x.get("bound"))      # (its value and unit stay the run's ns)
        _same_place(f)                                   # (both channels to one place, as its table's row)
        for c, x in per.items():                         # (what limits it, by how far: the signal's own, as sent)
            r = rs.get(c) or rs.get("L") or {}
            mg = (r.get("standing") or {}).get("marginDb") if isinstance(r.get("standing"), dict) else None
            if isinstance(x, dict) and x.get("standing") == "limited by the test signal" and _ok(mg):
                x["whyWhole"] = x.get("whyWhole") or x.get("why")
                x["marginSignal"] = float(mg)
                # (to a tenth, rounded toward the signal's own: never said further from it than it is)
                x["why"] = (f"only {_m(math.floor(float(mg) * 10 + 1e-9) / 10, 1)} dB over the signal's own" if mg >= 0 else
                            f"{_m(math.floor(-float(mg) * 10 + 1e-9) / 10, 1)} dB under the signal's own")
        lim = {c: x for c, x in per.items() if isinstance(x, dict) and _ok(x.get("marginSignal"))}
        if lim:
            weak = min(lim, key=lambda c: abs(lim[c]["marginSignal"]))
            same = len({x["why"] for x in lim.values()}) == 1
            f["why"] = lim[weak]["why"] if same or weak == "LR" else f"{weak}: {lim[weak]['why']}"
        whys = [str((x or {}).get("whyWhole") or (x or {}).get("why") or "") for x in per.values() if (x or {}).get("value") is None]
        for rx, short in SHORT_WHY:
            if whys and all(rx.search(w) for w in whys):
                f["short"] = short
                for x in per.values():                   # (each channel's dash says it short too, its whole in Detail)
                    if isinstance(x, dict) and x.get("value") is None:
                        x["whyWhole"] = x.get("whyWhole") or x.get("why")
                        x["why"] = short
                break
        for c, x in (f.get("per") or {}).items():
            r = rs.get(c) or rs.get("LR") or (rs.get("L") if c == "LR" else None) or {}
            if not isinstance(x, dict) or x.get("value") is None:
                continue
            # (a merged card is said where both channels were read alike: place() is the same for both, or it was split)
            w = place(c if c != "LR" else "L")
            if w and not x.get("where"):
                x["where"] = w
            if _card_only(f["id"], r):
                x["cardWhere"] = _card_only(f["id"], r)
            if tid in by_id and fam:
                s = _largest_suffix(res, fam, c if c != "LR" else "L", x.get("value"))
                name = None
                for (tt, _, _, name_of, _, _) in FAMILY_TABLES.get(m, ()) + FAMILY_TABLES.get(f"{m}/dsd", ()):
                    if name_of == "part":
                        name_of = (lambda s, r=None: (0, s))
                    if tt == tid and s is not None:
                        name = (name_of or _peaks_row)(s, (_family_rows(res, fam).get(s) or {}).get("L") or next(iter((_family_rows(res, fam).get(s) or {"": None}).values())))[1]
                rows += [i for i, row in enumerate(by_id[tid]["rows"]) if name is not None and str(row[0]).lower() == name.lower()]
        if f["id"].split(":")[0] in NEVER_JUDGED:
            for x in per.values():                       # (said as it is, on a run characterised or not)
                if isinstance(x, dict) and x.get("standing") == "not judged":
                    x["why"] = NEVER_JUDGED_WHY
                    x["whyWhole"] = ("Not judged: the analyzer's characterisation holds no figure of its own for this reading, "
                                     "so there is nothing to set beside it.")
            if any(isinstance(x, dict) and x.get("standing") == "not judged" for x in per.values()):
                f["why"] = NEVER_JUDGED_WHY
        if f["id"] in ("oobNoise", "oobNoiseReL2"):
            _own_noise_said(f, rs)
        if re.fullmatch(r"h[23]:-?\d+", f["id"]) and "h2" in by_id:
            # (a DSD low-level harmonic at one level: its row of that harmonic's table)
            lv = NM.level_name(float(f["id"].split(":")[1]), "dsd")
            tid2 = "harmonics" if f["id"].startswith("h2") else "harmonics3"
            if tid2 in by_id:
                f["table"], f["rows"] = tid2, [i for i, row in enumerate(by_id[tid2]["rows"]) if str(row[0]) == lv]
        if judged and not f["id"].split(":")[0] in NEVER_JUDGED:
            for x in per.values():                       # (a run whose characterisation judged others of its readings)
                if isinstance(x, dict) and x.get("standing") == "not judged" and "not known here" in str(x.get("why") or ""):
                    x["why"] = "its characterisation holds no figure for this one"
            if any(isinstance(x, dict) and x.get("why") == "its characterisation holds no figure for this one" for x in per.values()):
                f["why"] = "its characterisation holds no figure for this one"
        if f["id"].startswith("ultra"):
            # (a band of the stream's noise by its frequencies as read, cut at the capture's reach: never "its lower part";
            # the stream's own as sent through the same band, named by its output reading's band)
            band = {str((x or {}).get("where") or "") for x in per.values()} - {""}
            if f["id"].endswith("Sent") and not band and f["id"][:-4] in bands:
                band = {bands[f["id"][:-4]]}
            if len(band) == 1:
                bands[f["id"]] = b1 = band.pop()
                f["name"] = ("The stream's own, " if f["id"].endswith("Sent") else "Noise above the band, ") + b1
                for x in per.values():
                    if isinstance(x, dict):
                        x.pop("where", None)
        if f.get("table") and f.get("rows"):
            continue
        if tid in by_id and RING_KEY.match(f["id"]):         # (a ringing time: its level's row)
            lv = _ring_level(RING_KEY.match(f["id"]).group(1))
            rows = [i for i, row in enumerate(by_id[tid]["rows"]) if str(row[0]) == lv]
        if tid in by_id and not rows and f["id"] in ACROSS:
            rows = list(range(len(by_id[tid]["rows"])))          # (a figure over every row: every row is it)
        if tid in by_id and not rows and f.get("stimulus") in (names or {}):
            rows = [i for i, row in enumerate(by_id[tid]["rows"]) if str(row[0]).lower() == names[f["stimulus"]].lower()]
        if tid in by_id and not rows:
            # (the rows at the place the card says it was read: "at 9.75 kHz", "in the 400 Hz band")
            at = {re.sub(r"^(?:at|in the|tone at) | band$", "", str((x or {}).get("where") or "").split(",")[0]) for x in per.values()} - {""}
            hz = [_hz_of(a) for a in at]
            rows = [i for i, row in enumerate(by_id[tid]["rows"]) if str(row[0]).lower() in {a.lower() for a in at} or any(
                h is not None and _hz_of(str(row[0])) is not None and abs(_hz_of(str(row[0])) - h) <= max(1.0, 1e-3 * h) for h in hz)]
        if tid in by_id:
            f["table"], f["rows"] = tid, sorted(set(rows))


def judges_own(res: Dict[str, Any]) -> bool:
    """Whether a run judged any reading against the analyzer's own (verified, limited by it, an interval): only then
    does its characterisation bear on what the page says."""
    for p in (res.get("dac") or {}).get("results") or []:
        for r in p.get("readings") or []:
            st = r.get("standing")
            w = st.get("word") if isinstance(st, dict) else st
            if w in ("verified", "limited by the analyzer", "between", "within the range given"):
                return True
    return False


def _against(r: Dict[str, Any]) -> str:
    """", against the 997 Hz reference": the reference a reading's notes say it is relative to; '' where they name none."""
    notes = " | ".join(str(n) for n in r.get("notes") or [])
    m = re.search(r"relative to the (\d+(?:\.\d+)?) Hz reference", notes)
    return f", against the {_hz_name(float(m.group(1)))} reference" if m else ""


# the figures a DAC-only page never judges against the analyzer's own: its characterisation holds no figure for them
NEVER_JUDGED = ("sigModNoise",)
NEVER_JUDGED_WHY = PR.NOT_JUDGED_WHY_ONE                # (0.39.0: "not judged" said one way)
# out-of-band noise not judged says why, from its reading's own departure: (what it says, the same in a card's few words),
# the first in dac.meas.aes17more's words (HIGH_NOISE_OLDER and its neighbours; tests/test_dacfix_ae_out_of_band_noise.py
# fails where the two drift apart)
OWN_NOISE_CAUSE = re.compile(r"^AES17 5\.2\.11: (the analyzer's own noise from .+? to .+? is .+)$")
OWN_NOISE_WHY = (("made with a version that did not measure it", "the characterisation is from before this noise was measured"),
                 ("did not save whether a preamplifier or an attenuator", "gain before the inputs not saved with this run"),
                 ("it is not characterised for this input range", NEVER_JUDGED_WHY))


def _own_noise_said(f: Dict[str, Any], rs: Dict[str, Dict[str, Any]]) -> None:
    """Each cell of an out-of-band noise figure that is not judged given its reading's own cause, whole and short."""
    for c, x in (f.get("per") or {}).items():
        r = rs.get(c) or rs.get("LR") or (rs.get("L") if c == "LR" else None) or {}
        m = next((m for d in r.get("departures") or [] for m in [OWN_NOISE_CAUSE.match(str(d))] if m), None)
        if m and isinstance(x, dict) and x.get("standing") == "not judged":
            x["whyWhole"] = f"Not judged: {m.group(1)}."
            x["why"] = f["why"] = next((w for k, w in OWN_NOISE_WHY if k in m.group(1)), NEVER_JUDGED_WHY)


def _card_only(fid: str, r: Dict[str, Any]) -> str:
    """What stands beside a figure on its card alone, never in a table's cell: that a ringing time is at most this."""
    return T.OWN_LIMIT_WORDS if T.own_limit(fid.split(":")[0], r.get("bound")) else ""


def _card_where(fid: str, r: Dict[str, Any], rs: Dict[str, Dict[str, Any]], res: Dict[str, Any], c: str) -> str:
    """What a card's figure is against, or over what it was read, where its unit alone does not say: the tone, the 1 kHz
    response, the noise there, the range summed or searched; and the low-level tone's waveform error beside its level."""
    notes = " | ".join(str(n) for n in r.get("notes") or [])
    base = fid.split(":")[0]
    if base == "sigModNoise":
        return "against the tone"
    if base == "wideImage":
        return "against the tone"                        # (its tone named beside the card's name)
    if base == "stopAtten":
        m = re.search(r"from (\d+(?:\.\d+)?) kHz to (\d+(?:\.\d+)?) kHz", notes)
        return (f"searched {_hz_name(float(m.group(1)) * 1000)} to {_hz_name(float(m.group(2)) * 1000)}" if m else "") + \
            (", " if m else "") + "against 1 kHz"
    if base in ("passEdge", "dsdFilterCut"):
        return "against 1 kHz"
    if base == "idleSpectrum":
        return "over the noise there"
    if base == "staircaseWorstError":
        return "against a line through every step"
    if base == "staircaseSmallestStep":
        return "between steps one LSB apart"
    if base == "whose":
        return "highest less lowest"
    if base == "jitterSkirt":
        m = re.search(r"offsets (\d+(?:\.\d+)? k?Hz) to (\d+(?:\.\d+)? k?Hz)", notes)
        return f"offsets {m.group(1)} to {m.group(2)} summed" if m else ""
    if base == "lowtoneDbfs":
        shape = None
        for p in (res.get("dac") or {}).get("results") or []:
            for x in p.get("readings") or []:
                if x.get("key") == "lowtoneShape" and str(x.get("channel") or "LR") in (c, "LR") and _ok(x.get("value")):
                    shape = x
        return f"its waveform {T.sig(float(shape['value']))} LSB RMS off the codes sent" if shape else ""
    return ""


def _jitter_pairs(res: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Each sideband pair the analysis read as jitter, called or not: its peak jitter on each channel, and whether it
    was called jitter, by the verdict the analysis kept with it (its first reason where it was not)."""
    rows: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for r in _dac_readings_of(res, "jitterPeak:"):
        rows.setdefault(str(r["key"]), {})[str(r.get("channel") or "LR")] = r
    out = []
    for k, x in rows.items():
        r0 = next(iter(x.values()))
        m = re.search(r"Sidebands at (.+?) as ", str(r0.get("label") or ""))
        said = {}
        for c in "LR":
            v = next((str(n) for n in (x.get(c) or {}).get("notes") or [] if re.match(r"(?:Not c|C)alled jitter", str(n))), "")
            said[c] = ("yes" if v.startswith("Called") else "no" if v else "")
        # (its first check that failed, in the analysis's own words: never one it passed)
        why = next((part.rstrip(".") for c in "LR" for n in (x.get(c) or {}).get("notes") or [] if str(n).startswith("Not called jitter: ")
                    for part in str(n).split(": ", 1)[1].split("; ") if re.search(r"\bnot\b|\bno\b", part)), "")
        why = re.sub(r": not jitter$", "", why)
        called = said["L"] if said["L"] == said["R"] else "; ".join(f"{c} {w}" for c, w in said.items() if w)
        out.append([m.group(1) if m else k.split(":", 1)[1]] + [_dac_cell_text(x[c], "ns") if c in x else DASH for c in "LR"]
                   + [called, why[:1].upper() + why[1:]])
    if not out:
        return []
    return [{"id": "pairs", "title": "Sideband pairs read as jitter", "head": ["Sidebands", "L", "R", "Called jitter", "Why not"],
             "top": [["", 1], ["Jitter, peak", 2], ["", 2]], "numeric": [1, 2], "rows": out,
             "note": "A pair is called jitter only where it is symmetric, scales with the tone and is gone at digital zero.",
             "empty": "No sideband pair was read."}]


def _jtest_tone(res: Dict[str, Any]) -> Optional[float]:
    """The J-test's tone: a quarter of the rate its signal was played at (the signal's period is four samples), from
    the run's stored signal; None where the run kept no rate for it."""
    sig = ((((res.get("dac") or {}).get("record") or {}).get("signals")) or {}).get("jtest") or {}
    rate = (sig.get("spec") or {}).get("rate")
    return float(rate) / 4.0 if _ok(rate) else None


def _jtest_line_hz(res: Dict[str, Any], fam: str, c: str, value: Any, near: Optional[float] = None) -> Optional[float]:
    """A J-test line's own frequency as the run's record keeps it: the line whose level is the reading's (the largest),
    or the line nearest a key's rounded frequency."""
    rec = next(((p.get("record") or {}).get("jtest") for p in (res.get("dac") or {}).get("results") or []
                if p.get("procedure") == "lowlevel.x14_jtest"), None) or {}
    lines = (((rec.get(fam) or {}).get(c) or {}).get("lines")) or []
    if _ok(value):
        hit = [x for x in lines if _ok(x.get("dbc")) and abs(float(x["dbc"]) - float(value)) < 1e-6]
        if hit:
            return float(hit[0]["hz"])
    if near is not None:
        hit = [x for x in lines if _ok(x.get("hz")) and abs(float(x["hz"]) - near) < 1.0]
        if hit:
            return float(hit[0]["hz"])
    return None


def _jline_hz(f: float) -> str:
    """A J-test line's frequency, to a hertz: "10.795 kHz"."""
    return f"{f / 1000:.3f}".rstrip("0").rstrip(".") + " kHz" if f >= 1000 else f"{f:.0f} Hz"


def _offset_words(off: float) -> str:
    """A line's signed offset from the tone, to a tenth of a hertz: "−229.7 Hz", "+1.1484 kHz" never."""
    return ("+" if off > 0 else MINUS if off < 0 else "") + f"{abs(off):.1f}".rstrip("0").rstrip(".") + " Hz"


def _jtest_lines(res: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The J-test's lines, a row each: its frequency, its offset from the tone (the middle of the lines read, the tone at
    a quarter of the rate), then the J-test's level and its control's on each channel."""
    jt, ct = _family_rows(res, "jtest"), _family_rows(res, "jtestControl")
    sufs = sorted({s for s in list(jt) + list(ct) if _suffix_hz(s) is not None}, key=lambda s: _suffix_hz(s))
    if not sufs:
        return []
    hz = [_jtest_line_hz(res, "jtest", "L", None, _suffix_hz(s)) or _jtest_line_hz(res, "jtestControl", "L", None, _suffix_hz(s))
          or _suffix_hz(s) for s in sufs]
    tone = _jtest_tone(res)
    rows = []
    for s, f in zip(sufs, hz):
        cells, notes = [], []
        for g in (jt, ct):
            for c in "LR":
                r = (g.get(s) or {}).get(c)
                cells.append(_dac_cell_text(r, "dBc") if r else DASH)
                if r and r.get("value") is None and r.get("reason") and str(r["reason"]) not in notes:
                    notes.append(str(r["reason"]))
        rows.append([_jline_hz(f), _offset_words(f - tone) if tone is not None else DASH] + cells
                    + ["; ".join(notes)[:1].upper() + "; ".join(notes)[1:]])
    return [{"id": "lines", "title": "The lines beside the tone, J-test and control", "head": ["Line", "From the tone", "L", "R", "L", "R", "Note"],
             "top": [["", 2], ["J-test, dBc", 2], ["Control, dBc", 2], ["", 1]], "numeric": [1, 2, 3, 4, 5], "rows": rows,
             "note": "<: under the noise there, the bound it lies below." if any(str(c).startswith("<") for r in rows for c in r) else "",
             "empty": "No line beside the tone was read."}]


def _nmod_hz() -> float:
    from dac.meas import aes17more as AM
    return float(AM.NOISE_MOD_FREQ_HZ)


def _ring_level(level: Any) -> str:
    """A ringing level as it was asked for: −60 dB, −62.5 dB."""
    return f"{float(level):g} dB".replace("-", "−")


RINGING_NOTE = "The response covers {band}. It includes the analyzer's own input filter."
RINGING_FLOOR_ONE = ("The floor is measured in the silences. It does not include noise that appears only while the sweep plays. To "
                     "include it, use two or more sweeps.")
RINGING_WHY = {"belowFloor": "below the floor", "beyondWindow": "longer than the window"}


def _ringing_tables(res: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Impulse & step response: the ringing times at each level asked, and the echoes that the harmonics leave."""
    from . import dacviews as DV
    rec = next(((p.get("record") or {}).get("response") for p in (res.get("dac") or {}).get("results") or []
                if p.get("procedure") == "response.impulse_step"), None) or {}
    chans = rec.get("channels") or {}
    by = {c: {float(t["levelDb"]): t for t in (chans.get(c) or {}).get("times") or []} for c in "LR"}

    def time(c: str, lv: float, side: str) -> str:
        t = by[c].get(lv)
        if not t:
            return DASH
        v = t.get(side + "Ms")
        if t.get(side + "Code") == "analysisLimited" and _ok(t.get(side + "AtMostMs")):
            return T.at_most(t[side + "AtMostMs"], "ms")
        if v is None:
            k = t.get(side + "Order")
            return f"{DASH} (H{k} echo)" if k else RINGING_WHY.get(t.get(side + "Code"), str(t.get(side + "Why") or DASH))
        return T.num(v, "ms", zeros=True)

    def change(c: str, lv: float) -> str:
        """The run-to-run variation: less and more, of the two sides the larger."""
        t = by[c].get(lv) or {}
        less, more = ([t[f"{s}{k}Ms"] for s in ("before", "after") if _ok(t.get(f"{s}{k}Ms"))] for k in ("Less", "More"))
        return f"−{T.num(max(less), '', n=2, zeros=True).strip()}, +{T.num(max(more), '', n=2, zeros=True).strip()}" if less and more else DASH

    rows = []
    for lv in rec.get("levelsDb") or []:
        lv = float(lv)
        over = [T.num(by[c][lv]["overFloorDb"], "dB", signed=True, zeros=True) if lv in by[c] else DASH for c in "LR"]
        rows.append([_ring_level(lv)] + [time(c, lv, s) for s in ("before", "after") for c in "LR"] + over
                    + [change(c, lv) for c in "LR"])
    notes = ["“≤” marks an upper limit: a perfect wire gives about the same time."] if any(str(c).startswith("≤") for r in rows for c in r) else []
    orders = sorted({int(t[s + "Order"]) for c in "LR" for t in by[c].values() for s in ("before", "after") if t.get(s + "Order")})
    if orders:
        side = "after" if rec.get("direction") == "Down" else "before"
        which, way = ", ".join(f"H{k} echo" for k in orders), "Up" if side == "after" else "Down"
        notes.append(f"{which}: the ringing time would end at this harmonic's echo, and one sweep cannot tell the two apart. With Sweep "
                     f"direction {way}, the echo falls on the other side of the peak." if len(orders) == 1 else
                     f"{which}: the ringing times would end at these echoes, and one sweep cannot tell an echo from ringing. With Sweep "
                     f"direction {way}, the echoes fall on the other side of the peak.")
    if chans and int(rec.get("sweeps") or 0) == 1:
        notes.append(RINGING_FLOOR_ONE)
    if DV.band_of(rec):
        notes.append(RINGING_NOTE.format(band=DV.band_of(rec)))
    out = [{"id": "ringing", "title": "Ringing times", "head": ["Level", "L", "R", "L", "R", "L", "R", "L", "R"],
            "top": [["", 1], ["Before the peak", 2], ["After the peak", 2], ["Above the floor", 2], ["Run-to-run variation, ms", 2]],
            "numeric": [1, 2, 3, 4, 5, 6, 7, 8], "rows": rows,
            "note": " ".join(notes), "empty": "No ringing times."}]
    seen: Dict[int, Dict[str, Dict[str, Any]]] = {}
    for c in "LR":
        for e in (chans.get(c) or {}).get("echoes") or []:
            seen.setdefault(int(e["order"]), {})[c] = e
    if seen:
        side = str(next(iter(next(iter(seen.values())).values())).get("side") or "before")
        out.append({"id": "echoes", "title": "Harmonic echoes", "head": ["Harmonic", f"{side.capitalize()} the peak", "L", "R", "Note"],
                    "numeric": [1, 2, 3],
                    "rows": [[f"H{k}", T.num(next(iter(e.values()))["atMs"], "ms")]
                             + [T.num(e[c]["levelDb"], "dB", zeros=True) if c in e else "below the floor" if chans.get(c) else DASH for c in "LR"]
                             + ["In the window: a ringing time that would end here is not given" if any(x.get("inWindow") for x in e.values())
                                else "Outside the window"] for k, e in sorted(seen.items())],
                    "note": f"Each harmonic leaves an echo at a fixed time {side} the peak. The level there can be distortion, ringing or "
                            "both. One sweep cannot show which.", "empty": ""})
    return out


def _own_tables(m: str, res: Dict[str, Any], out: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What a page's procedure keeps in its record and no reading carries, as rows: Noise modulation's levels played,
    each with whether it was read and its tone's level as read."""
    if m == "jtest":
        return _jtest_lines(res) + _jitter_pairs(res)
    if m == "impulse":
        return _ringing_tables(res)
    if m != "nmod":
        return []
    rec = next(((p.get("record") or {}).get("noiseModLow") for p in (res.get("dac") or {}).get("results") or []
                if p.get("procedure") == "aes17more.noise_mod_low"), None) or {}
    played = {float(v) for c in "LR" for v in ((rec.get(c) or {}).get("levelsPlayedDb") or []) if _ok(v)}
    # (every level the run played, as its parts say, the weak ones its timing tones could not time among them)
    parts = [s for s in out.get("stimuli") or [] if str(s.get("id") or "").startswith("lowmod:")]
    untimed = {str(a) for k in (res.get("dac") or {}).get("paths") or [] if k.get("name") == "continuity"
               for a in (k.get("figures") or {}).get("notChecked") or []}
    by_part = {}
    for s in parts:
        try:
            by_part[float(str(s["id"]).split(":")[1])] = str(s["id"])
        except ValueError:
            pass
    levels = sorted(played | set(by_part), reverse=True)
    if not levels:
        return []
    rows = []
    for lv in levels:
        cells, read = [], []
        for c in "LR":
            x = rec.get(c) or {}
            tone = (x.get("toneDbvByLevel") or {}).get(f"{lv:g}")
            cells.append(T.num(float(tone), "dBV") if _ok(tone) else DASH)
            read.append(any(_ok(y) and abs(float(y) - lv) < 1e-9 for y in x.get("levelsReadDb") or []))
        note = ("" if all(read) else "its timing tones could not be read on this route" if by_part.get(lv) in untimed
                else "not read" if not any(read) else "read on " + " and ".join(c for c, k in zip("LR", read) if k) + " only")
        rows.append([f"{_m(lv, 0)} dB from the maximum input level"] + cells + [note[:1].upper() + note[1:]])
    idle = [T.num(float((rec.get(c) or {})["idleDbv"]), "dBV") if _ok((rec.get(c) or {}).get("idleDbv")) else DASH for c in "LR"]
    out_t = [{"id": "levels", "title": "Levels played for the low-level noise modulation", "head": ["Level", "L", "R", "Note"],
              "top": [["", 1], [f"The {_hz(_nmod_hz())} tone as read", 2], ["", 1]], "numeric": [1, 2], "rows": rows,
              "empty": "No level was played."}]
    if any(x != DASH for x in idle):
        # (the idle noise it steps down to: a table of its own, never under the tone as read)
        out_t.append({"id": "idle", "title": "Idle noise, digital zero", "head": ["Played", "L", "R", "Note"], "numeric": [1, 2],
                      "rows": [["Digital zero, dither alone"] + idle + ["CCIR-RMS, 20 Hz to the band-edge"]], "empty": ""})
    return out_t


# == what each figure's name says on hover (at most twelve words) and the Guide's topic its (i) opens ======================

HELP = {"noise": ("noise", "Everything at the input with no signal, as the detector reads it."),
        "ownMargin": ("baseline", "How far the noise stands above the analyzer's own noise."),
        "hum": ("hum_hiss", "Every mains line summed, through the run's weighting."),
        "largestLine": ("hum", "The strongest single mains line, unweighted, and where it stands."),
        "a": ("weight", "The noise through the A-weighting curve."), "c": ("weight", "The noise through the C-weighting curve."),
        "unweighted": ("weight", "The noise in the band, no weighting, RMS."),
        "rms": ("noise", "The same noise read RMS, beside the detector chosen."),
        "qpOther": ("noise", "The quasi-peak meter's other reading of the same noise."),
        "itu468": ("weight", "The noise through the ITU-R 468 curve, read RMS."),
        "hiss": ("hum_hiss", "The noise with every mains line taken out."),
        "density": ("noise_density", "The noise in one hertz at this frequency."),
        "band": ("noise_bands", "The noise in this band, unweighted."),
        "oob": ("oob", "What lies above the audio band, as far as the rate shows."),
        "snr": ("snrnoise", "The reference level against the noise."), "snrRated": ("rated", "The rated output against the noise."),
        "blocksMax": ("noise_blocks", "The noisiest of the blocks read."), "blocksSd": ("noise_blocks", "How much the blocks differ."),
        "blocksMean": ("noise_blocks", "The blocks' levels, averaged as powers."),
        "offset": ("dc", "The DC at the analyzer's own inputs."),
        "imd": ("imd_ratio", "The products against the reference tone, every order summed."),
        "d2": ("imd_orders", "The second-order products against the reference tone."),
        "d3": ("imd_orders", "The third-order products against the reference tone."),
        "higher": ("imd_orders", "The largest of the orders above the third."),
        "dimSeen": ("imd_dim", "How many of the nine products stand clear of the floor."),
        "noiseOff": ("imd_noise", "The same noise with the outputs silent."),
        "td": ("imd_multi", "The products alone in the gaps, the noise taken off."),
        "gain1k": ("imd_multi", "The device's gain at the multitone's tone nearest 1 kHz."),
        "am": ("imd_amfm", "The sidebands' part that moves the high tone's level."),
        "fm": ("imd_amfm", "The sidebands' part that moves the high tone's timing."),
        "tone1": ("imd_std", "The lower tone's level as it came back."), "tone2": ("imd_std", "The upper tone's level as it came back."),
        "level": ("imd_level", "The output level, as a sine with the same peak."),
        "even": ("imd_multi", "Products in the gaps where even orders land."),
        "odd": ("imd_multi", "Products in the gaps where odd orders land."),
        "noiseWith": ("imd_noise", "The noise between the products while the tones play."),
        "xtalk": ("imd_multi", "The most of the multitone heard on the other channel."),
        "flatMin": ("imd_multi", "The lowest tone against the tone nearest 1 kHz."),
        "flatMax": ("imd_multi", "The highest tone against the tone nearest 1 kHz."),
        "npr": ("imd_npr", "The noise beside a notch against what fills it; higher is cleaner."),
        "worst": ("imd_ratio", "The highest IMD of any step, and where."),
        "best": ("imd_ratio", "The lowest IMD of any step, and where."),
        "at1pct": ("imd_ratio", "The output level at which IMD first reaches 1 %."),
        "last": ("imd_ratio", "IMD at the sweep's last step."), "steps": ("steps", "How many steps the sweep read."),
        "levelDrift": ("trend", "The level's change from the first reading to the last."),
        "levelRange": ("trend_hand", "The level's lowest and highest over the readings by hand."),
        "levelSpan": ("trend", "The level's highest reading less its lowest."),
        "levelJump": ("trend", "The largest change between two readings in a row."),
        "thdnMax": ("trend", "The highest THD+N of any reading, and when."),
        "thdnMin": ("trend", "The lowest THD+N of any reading, and when."),
        "balance": ("trend_show", "The right input's level less the left's, at its largest."),
        "hz": ("trend_show", "The tone's mean frequency, and how far it wandered."),
        "dcSpan": ("trend_show", "How far the DC at the inputs moved."),
        "glitches": ("trend", "Clicks and dropouts counted in every block read."),
        "points": ("trend", "How many readings the run saved.")}
TREND_HELP = {"level": ("trend", "One statistic of the level over the readings."), "thdn": ("trend", "One statistic of THD+N over the readings."),
              "hz": ("trend_show", "One statistic of the tone's frequency over the readings."),
              "dc": ("trend_show", "One statistic of the DC at the inputs over the readings.")}
DAC_HELP = {"idleNoise": ("dac_standing", "Digital zero played as dither: the DAC's noise, CCIR-RMS weighted."),
            "powerLine": ("dac_standing", "Every mains line on the output, summed."),
            "largestLine": ("dac_standing", "The strongest single mains line, and where it stands."),
            "ownMargin": ("dac_standing", "How far the idle noise stands above the analyzer's own."),
            "ownNoise": ("dac_standing", "The DAC's noise with the signal's own dither taken out."),
            "idleNoiseZeroCodes": ("dac_standing", "The same reading on codes of exactly zero."),
            "zeroCodesBetter": ("dac_standing", "Zero codes against a tone's noise: a DAC that mutes reads lower."),
            "ownNoiseModulation": ("dac_standing", "How the DAC's own noise moves when a tone plays."),
            "powerLineReL2": ("dac_standing", "The mains lines against the maximum output level."),
            "diffFreq": ("dac_standing", "Bands at 2, 16 and 22 kHz, against the 18 kHz band."),
            "modDist": ("dac_standing", "Bands at the two sidebands, against the 7.993 kHz band."),
            "pairProducts": ("dac_standing", "Every product of this pair over the noise, summed."),
            "multitoneResidue": ("dac_standing", "What lies between the multitone's tones, against them."),
            "multitoneGapWorst": ("dac_standing", "The worst single gap between two tones."),
            "modDistAnalyzer": ("dac_standing", "The same reading in loopback: the analyzer's own."),
            "iecDiffFreq": ("dac_standing", "The difference product as the IEC standard reads it."),
            "phaseLinearity": ("dac_standing", "The phase's largest departure from a straight line."),
            "groupDelayVariation": ("dac_standing", "How much the delay varies across the band."),
            "notchDepth": ("dac_standing", "How deep the notched noise's notch reads."),
            "gainStability": ("dac_standing", "How far the gain moved over the run."),
            "clockPpm": ("dac_standing", "The DAC's clock against the analyzer's, in parts per million."),
            "clockDriftOverTime": ("dac_standing", "How the clock offset moved over the run."),
            "clockSigma": ("dac_standing", "How far the blocks' timing scatters about the fit."),
            "clockDrift": ("dac_standing", "How the clock moved within one record."),
            "sigModNoise": ("dac_standing", "Noise riding on a high tone, its loudest third-octave band, against it."),
            "noiseModLow": ("dac_standing", "How far the noise moves as a low tone steps down."),
            "noiseModLowExpected": ("dac_standing", "The movement steady noise alone would show at this averaging."),
            "oobNoise": ("dac_standing", "Noise above the audio band while the DAC plays digital zero."),
            "oobNoiseReL2": ("dac_standing", "The same noise against the maximum output level."),
            "images": ("dac_standing", "What lies above the band for the worst tone, against the reference."),
            "wideImage": ("dac_standing", "The strongest image of a high tone, against the tone."),
            "wideHarmonic": ("dac_standing", "The strongest harmonic of a high tone above the band."),
            "wideResidual": ("dac_standing", "Everything but the high tone, up to what the capture reads."),
            "stopAtten": ("dac_standing", "How far the filter cuts in its stop band, at least."),
            "passEdge": ("dac_standing", "Where the filter's pass band ends."),
            "overloadLevel": ("dac_standing", "The output when asked for 3 dB over the maximum input level."),
            "atHalfRate": ("dac_standing", "How far the filter cuts at half the sample rate."),
            "stopEdge": ("dac_standing", "Where the filter's stop band begins."),
            "passDeviation": ("dac_standing", "The pass band's departure from its level at 1 kHz."),
            "ripple": ("dac_standing", "The pass band's ripple, peak to peak."),
            "stepOvershoot": ("dac_standing", "How far a step overshoots before it settles."),
            "compression": ("dac_standing", "How far a full-scale tone falls short, at its worst frequency."),
            "headroomClip": ("dac_standing", "How far over full scale the output rings before it clips."),
            "lowtoneDbfs": ("dac_standing", "The low-level tone's level as read, in dBFS."),
            "lowtone": ("dac_standing", "The same tone's level at the output, in dBV."),
            "lowtoneShape": ("dac_standing", "How far its averaged waveform departs from the codes sent."),
            "staircaseSmallestStep": ("dac_standing", "The least rise between two steps one LSB apart."),
            "staircaseWorstError": ("dac_standing", "The largest step's error against a straight line."),
            "offsetToneSpread": ("dac_standing", "How far a low tone's level moves as its offset moves."),
            "offsetNoiseSpread": ("dac_standing", "How far the noise moves as the offset moves."),
            "idleSpectrum": ("dac_standing", "The strongest line over the noise while a slow offset sweep plays."),
            "idleFloor": ("dac_standing", "The noise floor under a 1 kHz tone at −80 dBFS."),
            "truncWorst": ("dac_standing", "The strongest line related to a low dithered tone, over the noise."),
            "truncLines": ("dac_standing", "How many lines related to the tone stand clear."),
            "jtest": ("dac_standing", "The largest line the J-test signal brings beside its tone."),
            "jtestControl": ("dac_standing", "The same lines with the square wave left out of the signal."),
            "jitter": ("dac_standing", "The largest sideband pair that passed every check, as peak jitter."),
            "jitterSkirt": ("dac_standing", "Everything in the tone's skirt taken as jitter: an upper bound."),
            "ultra20to50k": ("dac_standing", "Noise the DAC puts out above the audio band, in this band."),
            "ultra40to100k": ("dac_standing", "Noise the DAC puts out above the audio band, in this band."),
            "ultraReach": ("dac_standing", "Noise the DAC puts out above the band, to the capture's reach."),
            "ultra20to50kSent": ("dac_standing", "The same band read from the stream as sent."),
            "ultra40to100kSent": ("dac_standing", "The same band read from the stream as sent."),
            "ultraReachSent": ("dac_standing", "The same band read from the stream as sent."),
            "dsdFilterCut": ("dac_standing", "Where the DAC's DSD filter is 3 dB down."),
            "whose": ("dac_standing", "How far a harmonic moves from one modulator profile to the other."),
            "h2": ("dac_standing", "The second harmonic of the 1 kHz tone, against the tone."),
            "h3": ("dac_standing", "The third harmonic of the 1 kHz tone, against the tone."),
            "whoseOffsets": ("dac_standing", "How far an artefact moves with small DC offsets."),
            "stepOvershootPct": ("card_ir_step", "How far the step goes past its settled level."),
            "stepRiseUs": ("card_ir_step", "The step's time from 10 to 90 % of its settled level."),
            "stepSagPct": ("card_ir_step", "How far the step falls after it settles."),
            "ringKhz": ("card_ir_step", "The frequency at which the step rings."),
            "ringBefore": ("card_ir_times", "Time from the envelope first reaching this level to the peak."),
            "ringAfter": ("card_ir_times", "Time from the peak to the envelope last reaching this level."),
            "envelopeFloor": ("card_ir_floor", "The highest noise level in the time window.")}


# == the run line's stop, and the notices: one a cause, counted from the run's own record ==================================

def stopped_words(m: str, res: Dict[str, Any]) -> Optional[str]:
    """What the run line says of a run stopped before its end, from its record: readings over time stopped by hand
    ("stopped at 0:06 of 1:00:00: the readings so far are kept"); an IMD sweep's own stop (an overload, its limit) is
    the sweep's end, said in its checks, not a stop."""
    if m == "trend" and res.get("stopped"):
        # (said after "Stopped before its end: ", so never "stopped" again)
        if isinstance(res.get("hand"), dict):
            n = int(res.get("points") or 0)
            return f"after {n} reading{'s' if n != 1 else ''} by hand; the readings so far are saved"
        return f"at {clock(res.get('duration'))} of {clock(res.get('asked'))}; the readings so far are saved"
    if m == "imd" and str(res.get("stopped") or "").startswith("cancelled"):
        # (stopped by hand: said, the steps it read kept; a sweep's own stop is its end, in its checks)
        return f"{res['stopped']}; the steps so far are saved"
    return None


def notices(m: str, table: Dict[str, Any], checks: List[Dict[str, Any]], p: Dict[str, Any], res: Dict[str, Any],
            names: Dict[str, str], again: bool = False) -> List[Dict[str, Any]]:
    """These pages' notices, most severe first, one a cause: a DAC run's as Level & distortion's (a failed check, the
    analyzer's characterisation, a reason with something to do); an analogue run's from its checks by id, each the fault
    it found, with the run's own figures and the one thing that helps, as the page names it. A note that changes
    nothing a person can act on is its row in the checks, never a notice."""
    if p.get("source") == "dac":
        out = PR._notices(table, checks, names, p.get("figures") or [], again, res)
        # the readings the characterisation leaves unjudged: one definition, counted from the rows that say so, each
        # reading of the record once (its row in All results, both channels together), the same in the notice, the
        # flags, the checks' row of the analyzer's share and its evidence, and All results' shared note
        unjudged = []
        for sec in p.get("record") or []:
            for r in sec.get("rows") or []:
                if str(r[0]).startswith(" ") or not any(re.search(r"\bnot judged\b", str(x)) for x in r[1:]):
                    continue
                label = re.sub(r"\s*\((?:by the method of |a reading of )?AES17[^)]*\)", "", str(r[0])).strip()
                chs = "".join(c for c, x in zip("LR", r[1:3]) if re.search(r"\bnot judged\b", str(x))) or "LR"
                unjudged.append((label, "L and R" if chs == "LR" else chs))
        n = len(unjudged)
        for r in table["run"]:
            if r.get("family") == "own" and n and (r.get("count") or {}).get("by", {}).get("not judged"):
                r["count"] = dict(r.get("count") or {}, by=dict((r.get("count") or {}).get("by") or {}, **{"not judged": n}))
                ev = r.get("evidence") or {}
                if isinstance(ev.get("rows"), list) and ev.get("head") and len(ev["head"]) >= 4:
                    why = next((str(x[3]) for x in ev["rows"] if len(x) > 3), "no characterisation")
                    ev["rows"] = [[nm, ch, "not judged", why] for nm, ch in unjudged]
        for x in out:
            if x.get("cause") == "characterisation" and n:
                why = x["text"].split(": ", 1)[1] if ": " in x["text"] else ""
                x.update(count=n, head=f"{n} reading{'s' if n != 1 else ''} of the record not judged",
                         text=PR._shorten(f"{n} reading{'s' if n != 1 else ''} of the record not judged" + (f": {why}" if why else ".")))
        for r in table["run"]:
            # a row of the whole run whose members found different things: what is true of it, never "each cell says
            # its own" (it has no cells): the analyzer's share by its counts, a record or a part by its evidence
            if r.get("reason") == NM.SEVERAL and not r.get("whyWords"):
                by = (r.get("count") or {}).get("by") or {}
                if r.get("family") == "own" and by:
                    words = {"a bound": "upper bounds", "between": "within a range"}
                    said = " and ".join(f"{n} {words.get(w, w)}" for w, n in sorted(by.items(), key=lambda t: -t[1]))
                    r["whyWords"] = f"Of the readings beside the analyzer's own: {said}."
                else:
                    r["whyWords"] = "Its {} did not all find the same: its evidence lists each.".format(
                        "records" if r.get("family") == "continuity" else "parts")
        return out
    rows = table["run"] + table["tone"]
    out: List[Dict[str, Any]] = []

    def row_of(k):
        return next((r for r in rows if k["id"] in r["members"]), None)
    mains = (res.get("mains") or 60)
    for k in checks:
        cid = str(k["id"]).rsplit(":", 1)[0]
        text = str((k.get("evidence") or {}).get("words") or "")
        head = do = None
        level = "bad" if k["verdict"] == "failed" else "warn"
        if cid == "run.clipped":
            mm = re.search(r"in (\d+) reading", text)
            head = "The input clipped" + (f" in {mm.group(1)} reading{'s' if mm.group(1) != '1' else ''}" if mm else "")
            do = "No figure read then is the device's. Raise the Analyzer input range, then measure again."
        elif cid in ("mains.other", "npr.other_mains"):
            mm = re.search(r"reads (\d+(?:\.\d+)?) Hz", text) or re.search(r"hum on (\d+(?:\.\d+)?) Hz mains", text)
            other = mm.group(1) if mm else None
            head = f"Hum on {other} Hz mains, not the {mains:g} Hz set" if other else "Hum at another mains frequency than the one set"
            do = (f"Set Mains frequency to {other} Hz{' on Noise & hum' if m != 'noise' else ''}, then measure again." if other else
                  "Set Mains frequency to the frequency found, then measure again.")
        elif cid == "imd.low_on_mains":
            smpte = str(res.get("std")) == "SMPTE" and "Off the mains plays" in text
            head = "The low tone sits on the mains: hum and ripple read as IMD"
            do = ("Set SMPTE low tone to Away from mains, then measure again." if smpte else
                  "Choose a low tone clear of the mains, then measure again." if str(res.get("std")) == "Custom" else None)
        elif cid == "imd.bins_coarse":
            head = "The multitone's lowest tones share coarse bins"
            do = "Raise FFT size, then measure again."
        elif cid == "npr.near_mains":
            head = "Hum in a notch can't be told from distortion"
            do = "Raise FFT size, then measure again."
        elif cid == "imd.unheard":
            # (every input that heard none, named in the one notice: never the second dropped)
            chs = sorted({mm.group(1) for x in checks if str(x["id"]).rsplit(":", 1)[0] == "imd.unheard"
                          for mm in [re.match(r"IN ([LR])", str((x.get("evidence") or {}).get("words") or ""))] if mm})
            ins = " and ".join(f"IN {c}" for c in chs)
            head = f"{ins} heard none of the tones" if chs else "An input heard none of the tones"
            do = (f"Check the lead{'s' if len(chs) > 1 else ''} to {ins}, then measure again." if chs else "Check the leads, then measure again.")
        if not head or (level == "warn" and not do) or k["label"] in ("confirmed", "noted", "none"):
            continue
        r = row_of(k)
        nid = "notice:" + cid
        if any(n["id"] == nid for n in out):
            continue
        out.append({"id": nid, "level": level, "cause": cid, "head": head, "text": PR._shorten(f"{head}. {do}" if do else f"{head}."),
                    "rows": [r["id"]] if r else [], "action": None})
    out.sort(key=lambda n: 0 if n["level"] == "bad" else 1)
    covered = {i for x in out for i in x["rows"]}
    for r in rows:
        r["notice"] = r["id"] in covered
    return out


# == the (i) of each card: two or three sentences about that figure only, written from the code that reads it ===========
# (the Guide holds each as a topic of its own: app/ui/help.json, kept the same as this list by a test; the hover line is
# the card's own, above)
CARD_TOPICS = {
    "card_noise": ("Noise", "The level at each input with nothing played, in the band, weighting and detector the run saved, "
                   "which the card's name gives, in the units the Display panel chooses. With a DUT gain typed, the "
                   "level is referred to the device's input, and so is any RMS or quasi-peak figure beside it. The card also "
                   "shows how far the noise is above the analyzer's own noise, if the Analyzer baseline sequence has saved it "
                   "for the same measurement."),
    "card_noise_own": ("Above the analyzer's own", "How far the noise stands above the analyzer's own noise on the same "
                       "input range, as the Analyzer baseline sequence saved it. Under 9.5 dB (three times) part of what is "
                       "read is the analyzer's. A figure is given only if the analyzer's own noise was measured with the same "
                       "weighting, detector and band."),
    "card_hum": ("Hum", "The mains and its multiples summed through the run's weighting, each line read where it stands "
                 "clear of the noise round it, the noise under it taken off, and its share of the noise. Mains hum, line "
                 "by line, under All results lists each line unweighted."),
    "card_hum_line": ("Largest mains line", "The strongest single line of the mains or its first multiples, unweighted, "
                      "where it stands, and how far it stands over the noise round it. Hum at the other mains frequency is "
                      "reported separately and left out of this result."),
    "card_noise_weighted": ("Weighted noise", "The same noise through another weighting curve, read RMS: A "
                            "follows hearing at low levels, C is nearly flat, ITU-R 468 weights the band where hiss is heard "
                            "most. It is read from the same blocks as the noise."),
    "card_noise_nohum": ("Noise less the hum", "The noise in the band through the run's weighting with every mains line "
                         "clear of the noise taken out. Where the lines' skirts through the window cover the band, or the "
                         "bins are too coarse to tell the lines from the noise, no figure is given."),
    "card_noise_density": ("Noise spectral density", "The noise in one hertz at this frequency, in nV/√Hz, given no finer than it is "
                           "known from the blocks read. With a DUT gain typed it is referred to the device's input."),
    "card_noise_band": ("Noise in a band", "The noise unweighted in a band of its own: the audio band, from 400 Hz up clear "
                        "of the hum, and as wide as the sample rate reads. It is read from the same blocks as the noise."),
    "card_oob": ("Out-of-band noise", "What reaches the input above 20 kHz, as far as the sample rate shows, and its "
                 "strongest line. A strong line there can be an oscillation, a switching supply or a transmitter."),
    "card_snr": ("Signal-to-noise", "A reference level less the noise as the detector reads it, both at the analyzer's "
                 "inputs: the level set under SNR reference level, or the rated output named on the Project page. A DUT gain "
                 "is taken off neither."),
    "card_blocks": ("Across the blocks", "The noise read block by block: the loudest block, and how far the blocks spread "
                    "about their mean. Pops, crackle or a beating hum spread them; steady hiss does not."),
    "card_offset": ("DC at the analyzer's inputs", "The DC the analyzer's own inputs read. They are AC-coupled, so a "
                    "device's DC does not show here."),
    "card_imd": ("Intermodulation", "The intermodulation products against the reference the standard names, every order "
                 "read summed as the card's Detail says, in dB and per cent. Each product is a row under All results."),
    "card_imd_dim": ("DIM's nine products", "DIM (TIM) plays a square wave with a sine on it; the nine products the standard "
                     "names are read against the sine, and the card counts those that stand clear of the floor, the "
                     "largest named. Each is a row under All results."),
    "card_imd_orders": ("An order's products", "The products of one order against the reference tone: d2 the first pair "
                        "beside it, d3 the second. Under the noise, the bound it lies below; not read, why."),
    "card_imd_higher": ("Higher orders", "The largest of the orders above the third that stands clear of the floor, and which "
                        "order it is. With none clear, the largest of their bounds."),
    "card_imd_amfm": ("AM and FM parts", "The sidebands round the high tone split into the part that moves its level (AM) "
                      "and the part that moves its timing (FM), each against the high tone."),
    "card_imd_tones": ("The two tones", "Each tone's level as it came back at the analyzer's inputs, the ratio between "
                       "them as the standard sets it."),
    "card_imd3": ("Three-tone IMD", "Every product of the three tones that can be read alone, added as powers, against the "
                  "reference the card's Detail names, in dB and per cent. Each product is a row under All results, with why where "
                  "it is left out."),
    "card_imd3_orders": ("An order's products, three tones", "Second-order IMD holds the sums and differences of two tones; "
                         "Third-order IMD every third-order product, the triple beats among them. Under the noise, the bound it "
                         "lies below."),
    "card_imd3_beat": ("Triple beat", "The products f1 ± f2 ± f3 alone, against the reference: those of the three tones "
                       "together, which no pair of them makes."),
    "card_imd3_tones": ("The three tones", "Each tone's level as it came back at the analyzer's inputs."),
    "card_imd_level": ("Level (equivalent sine)", "The output level given as the sine with the same peak, in watts into the "
                       "load the run named or else in dBV. A two-tone or multitone signal is set by its peak."),
    "card_mt": ("Multitone TD+N", "Distortion and noise read in the gaps between the multitone's tones, against the tones. "
                "Each gap is a row under All results."),
    "card_mt_orders": ("Even and odd orders", "The products alone in the gaps where even orders land, and where odd ones "
                       "do, the noise taken off. Together they are the distortion of TD+N."),
    "card_mt_noise": ("Noise with the tones playing", "The noise read between the products while the tones play, against "
                      "the tones. Above the noise with nothing playing, it is noise that comes with the signal."),
    "card_mt_xtalk": ("Multitone crosstalk", "The multitone played on one output alone, and the most of it heard on the "
                      "other channel at any tone, each way."),
    "card_mt_snr": ("Multitone SNR", "The tones' RMS against the noise with nothing playing; beside it, what a sine of the "
                    "same peak would give."),
    "card_mt_flat": ("Response across the tones", "The lowest or highest tone against the tone nearest 1 kHz: how flat the "
                     "device is over the multitone's band."),
    "card_npr": ("Noise power ratio", "Pink noise with three notches: the noise beside a notch against what the device "
                 "fills it with, higher cleaner. The worst notch, the most filled, is the card's; where a line fills it the "
                 "figure is only what the ratio is at least. Each notch is a row under All results."),
    "card_imd_sweep": ("IMD over a sweep", "IMD read at each step of a sweep over level or frequency, the worst "
                       "and the best of them and where. Each step is a row under All results."),
    "card_imd_at1": ("Output where IMD reaches 1 %", "The device's output level, as the sine with the same peak, at which "
                     "IMD first rises through 1 %, refined between the steps either side where the sweep did so."),
    "card_trend_level": ("The level over time", "The level read at each sample: its change from the first to the last, "
                         "its lowest and highest and their difference, and its largest jump between two samples in a row."),
    "card_trend_thdn": ("THD+N over time", "THD+N read at each sample against the tone, its highest and lowest and when "
                        "each was read."),
    "card_trend_balance": ("Balance", "The right input's level less the left's at each sample, at its largest. It is read "
                           "from the tone's own level where a tone plays."),
    "card_trend_freq": ("Frequency over time", "The mean frequency of the largest tone over the samples, and how far it "
                        "wandered, in parts per million."),
    "card_trend_dc": ("DC over time", "How far the DC at the analyzer's inputs moved over the samples. The inputs are "
                      "AC-coupled, so only a change shows."),
    "card_trend_stats": ("A statistic over the readings", "One figure of a quantity over every sample of the run, each "
                         "channel's own. Each sample is a row under All results."),
    "card_trend_glitch": ("Glitches", "Clicks and dropouts counted in every block read, not only those saved as samples."),
    "card_trend_points": ("Readings", "How many samples the run saved: over how long and how far apart, or, taken by hand, "
                          "against what was changed between them."),
    "card_dac_idle": ("Idle channel noise", "The DAC playing digital zero as dither alone, read through the CCIR-RMS "
                      "weighting in the band, and how far it stands above the analyzer's own. On codes of exactly zero, "
                      "the same measurement: a DAC that mutes reads lower there."),
    "card_dac_mains": ("Mains hum on a DAC's output", "The mains and its multiples on the DAC's output while it plays "
                       "digital zero, each line a row under All results."),
    "card_dac_own": ("Above the analyzer's own", "How far the idle noise stands above the analyzer's own noise, from its "
                     "characterisation for these inputs. Under 9.5 dB part of what is read is the analyzer's."),
    "card_dac_ownnoise": ("The DAC's own noise", "The noise of the DAC's output with the signal's own dither taken out, at "
                          "digital zero and under a −60 dBFS tone."),
    "card_dac_diff": ("Difference-frequency distortion", "Two tones of 18 and 20 kHz at equal level: the level in 500 Hz "
                      "bands at 2, 16 and 22 kHz, where the difference products fall, summed against the level in the same "
                      "band at the 18 kHz tone. Each band is a row under All results."),
    "card_dac_mod": ("Modulation distortion", "41 Hz and 7.993 kHz at four to one: the level in 40 Hz bands at the two "
                     "sidebands, 7.952 and 8.034 kHz, summed against the level in the same band at the 7.993 kHz tone."),
    "card_dac_pairs": ("A pair's products", "Every product of the pair over the noise, summed against its tones. Each "
                       "product is a row under All results."),
    "card_dac_multi": ("Multitone on a DAC", "What lies between the multitone's tones against them, and the worst single "
                       "gap."),
    "card_dac_phase": ("Phase and delay", "The phase's largest departure from a straight line over the band, and how much "
                       "the group delay varies across it."),
    "card_dac_gain": ("Gain stability", "How far the DAC's gain moved over the run, the tone read again and again. Each "
                      "sample is a row under All results."),
    "card_nmod_sig": ("Signal modulation noise", "A tone at 0.4999 of the upper band-edge (near 10 kHz for a 20 kHz band) at 5 dB under full scale; its "
                      "envelope taken round the tone (not by rectifying) and read in third-octave bands from 50 to 500 Hz, each against the tone's own level. The "
                      "card is the loudest band, and where it is; each band is a row under All results."),
    "card_nmod_low": ("Low-level noise modulation", "A 41 Hz tone stepped down 10 dB at a time from 40 dB under the maximum "
                      "input level until it is under the idle noise; the noise read in 100 Hz bands from 200 Hz up, and in "
                      "each band its highest level less its lowest. Beside it, what steady noise alone would show at the "
                      "same averaging: a figure near that is within what steady noise alone gives."),
    "card_out_noise": ("Out-of-band noise", "The DAC playing digital zero, its output summed above the audio band up to what "
                       "the capture reads, in dBV. The card says the band it was summed over."),
    "card_out_images": ("Image products", "Tones stepped across the band at 20 dB under the maximum input level; for each, "
                        "everything above the band against a 997 Hz reference at the same level. The card is the worst tone; "
                        "each tone is a row under All results."),
    "card_out_wide": ("Above the band, a high tone", "One high tone near the band's top, seen as far as the capture reads: "
                      "its largest image and its largest harmonic there, each against the tone, and where."),
    "card_out_filter": ("The reconstruction filter", "Read from noise played in step and from the stepped tones' images: "
                        "where the pass band ends, how far the stop band cuts at least, and the ripple in between."),
    "card_out_compression": ("Compression at full scale", "A full-scale tone stepped across the band, each read against the "
                             "same tone 20 dB lower: how far the full-scale one falls short, and its image. Each tone is a "
                             "row under All results."),
    "card_out_overload": ("Output 3 dB over the maximum", "A tone asked for 3 dB over the maximum input level: the output "
                          "level that comes back. Where the maximum input level is full scale itself it can't be played."),
    "card_out_peaks": ("Intersample peaks (ISP)", "Tones at fractions of the rate whose peaks fall between samples, read "
                       "against a copy 3 dB lower; and the headroom a square wave's ringing leaves "
                       "over full scale before it clips."),
    "card_low_tone": ("The low-level tone", "A tone a few steps of the code high, averaged in step over hundreds of "
                      "periods and set beside the codes sent: its level, and how far its shape departs from theirs, in "
                      "LSB RMS, noise included."),
    "card_low_stair": ("The staircase", "A slow staircase of the smallest steps, one LSB at a time: each rise read, the "
                       "least of them, and the largest step's error against a straight line through every step. Each step "
                       "is a row under All results."),
    "card_low_offset": ("The tone on an offset", "A small tone moved along the codes by a DC offset: its level, distortion "
                        "and noise at each offset, and how far each moves across them. Each offset is a row under All "
                        "results."),
    "card_low_idle": ("Idle tones", "A slow sweep of offsets with almost no signal, the sweep filtered off and what is left "
                      "searched for lines over the floor, for a waveform unlike noise and for a repeating pattern."),
    "card_low_trunc": ("Truncation", "A low dithered tone averaged in step: the lines related to it, harmonics and their "
                       "aliases, each seen over the noise. A DAC that drops low bits adds such lines."),
    "card_jt_jtest": ("The J-test", "A tone at a quarter of the rate with a low-bit square wave under it: the lines beside "
                      "the tone, the signal's own taken off, each a row under All results. Its control plays the tone "
                      "without the square wave, so a line in both is not caused by the bit pattern. Over USB this shows bit "
                      "activity coupling into the analogue side, not cable jitter."),
    "card_jt_jitter": ("Sidebands and skirts as jitter", "A high tone and a middle one: a sideband pair is called jitter "
                       "only if it is symmetric, scales with the tone and is gone at digital zero, given as peak jitter. "
                       "The skirt round each tone taken wholly as jitter is an upper bound, RMS."),
    "card_out_dsd": ("Above the band, DSD", "A DSD stream carries much noise above the audio band. The DAC's output is "
                     "read in bands above 20 kHz with digital zero played, beside the same bands of the stream as sent; and "
                     "the DAC's DSD filter, band by band against 1 kHz, with where it is 3 dB down."),
    "card_low_dsd": ("Whose artefact, DSD", "The same tone played with two modulator profiles: a harmonic that moves "
                     "from one to the other comes from the stream or the DAC's handling of it; one that stays does not "
                     "depend on the profile. Beside it, each harmonic at each level, against the stream's own."),
    "card_ir_step": ("Step figures",
                     "These figures come from the step response over the whole time window. They include the "
                     "analyzer's own input filter. The settled level is measured after the envelope has fallen below "
                     "−60 dB and stays there.\nA perfect wire, band-limited to half the file's sample rate, also "
                     "overshoots and rings. All results shows its figures beside the DAC's. Overshoot, rise time and "
                     "sag are not given if a harmonic echo falls after the peak and inside the window."),
    "card_ir_times": ("Ringing times",
                     "The time from where the envelope of the impulse response first reaches the level to the peak, "
                     "and from the peak to where it last reaches the level. The cards show the level nearest −60 dB. "
                     "The table shows every level.\nNo time is given if the level is too close to the noise floor or if"
                     " the time would end at a harmonic echo. “≤” marks an upper limit: a perfect wire gives about the"
                     " same time. The analyzer's own input filter is included."),
    "card_ir_floor": ("Noise floor",
                     "The highest level that the noise in the silences reaches in the window, after the same "
                     "calculation as the sweeps. With two or more sweeps, the noise that differs between sweeps is "
                     "also measured, and the higher of the two is shown. One sweep cannot show noise that appears only"
                     " while it plays.\nMore sweeps or longer sweeps lower the floor."),
    "card_dac_clock": ("The DAC's clock", "The DAC's sample clock against the analyzer's, in parts per million, how it "
                       "drifted, and how far the blocks' timing scatters about the fit."),
}
# each figure's (i), by its id or the code before a colon
CARD_TOPIC_OF = {
    "noise": "card_noise", "rms": "card_noise", "qpOther": "card_noise", "ownMargin": "card_noise_own", "hum": "card_hum",
    "largestLine": "card_hum_line", "a": "card_noise_weighted", "c": "card_noise_weighted", "unweighted": "card_noise_weighted",
    "itu468": "card_noise_weighted", "hiss": "card_noise_nohum", "density": "card_noise_density", "band": "card_noise_band",
    "oob": "card_oob", "snr": "card_snr", "snrRated": "card_snr", "blocksMax": "card_blocks", "blocksSd": "card_blocks", "blocksMean": "card_blocks",
    "offset": "card_offset", "imd": "card_imd", "d2": "card_imd_orders", "d3": "card_imd_orders", "higher": "card_imd_higher",
    "dimSeen": "card_imd_dim", "am": "card_imd_amfm", "noiseOff": "card_mt_noise", "td": "card_mt_orders", "gain1k": "card_mt_flat", "fm": "card_imd_amfm", "tone1": "card_imd_tones", "tone2": "card_imd_tones",
    "level": "card_imd_level", "even": "card_mt_orders", "odd": "card_mt_orders", "noiseWith": "card_mt_noise",
    "xtalk": "card_mt_xtalk", "flatMin": "card_mt_flat", "flatMax": "card_mt_flat", "npr": "card_npr",
    "worst": "card_imd_sweep", "best": "card_imd_sweep", "last": "card_imd_sweep", "at1pct": "card_imd_at1", "steps": "steps",
    "levelDrift": "card_trend_level", "levelSpan": "card_trend_level", "levelJump": "card_trend_level", "levelRange": "card_trend_level",
    "thdnMax": "card_trend_thdn", "thdnMin": "card_trend_thdn", "balance": "card_trend_balance", "hz": "card_trend_freq",
    "dcSpan": "card_trend_dc", "glitches": "card_trend_glitch", "points": "card_trend_points",
    "idleNoise": "card_dac_idle", "idleNoiseZeroCodes": "card_dac_idle", "zeroCodesBetter": "card_dac_idle",
    "powerLine": "card_dac_mains", "powerLineReL2": "card_dac_mains", "largestLine#dac": "card_dac_mains",
    "ownMargin#dac": "card_dac_own", "ownNoise": "card_dac_ownnoise", "ownNoiseModulation": "card_dac_ownnoise",
    "diffFreq": "card_dac_diff", "iecDiffFreq": "card_dac_diff", "modDist": "card_dac_mod", "modDistAnalyzer": "card_dac_mod",
    "pairProducts": "card_dac_pairs", "multitoneResidue": "card_dac_multi", "multitoneGapWorst": "card_dac_multi",
    "phaseLinearity": "card_dac_phase", "groupDelayVariation": "card_dac_phase",
    "gainStability": "card_dac_gain", "clockPpm": "card_dac_clock", "clockDriftOverTime": "card_dac_clock",
    "clockSigma": "card_dac_clock", "clockDrift": "card_dac_clock",
    "sigModNoise": "card_nmod_sig", "noiseModLow": "card_nmod_low", "noiseModLowExpected": "card_nmod_low",
    "oobNoise": "card_out_noise", "oobNoiseReL2": "card_out_noise", "images": "card_out_images", "wideImage": "card_out_wide",
    "wideHarmonic": "card_out_wide", "wideResidual": "card_out_wide", "stopAtten": "card_out_filter", "passEdge": "card_out_filter",
    "atHalfRate": "card_out_filter", "stopEdge": "card_out_filter", "passDeviation": "card_out_filter", "ripple": "card_out_filter",
    "stepOvershoot": "card_out_filter", "overloadLevel": "card_out_overload", "headroomClip": "card_out_peaks",
    "compression": "card_out_compression",
    "lowtoneDbfs": "card_low_tone", "lowtone": "card_low_tone", "lowtoneShape": "card_low_tone",
    "staircaseSmallestStep": "card_low_stair", "staircaseWorstError": "card_low_stair", "offsetToneSpread": "card_low_offset",
    "offsetNoiseSpread": "card_low_offset", "idleSpectrum": "card_low_idle", "idleFloor": "card_low_idle",
    "truncWorst": "card_low_trunc", "truncLines": "card_low_trunc", "jtest": "card_jt_jtest", "jtestControl": "card_jt_jtest",
    "jitter": "card_jt_jitter", "jitterSkirt": "card_jt_jitter",
    "ultra20to50k": "card_out_dsd", "ultra40to100k": "card_out_dsd", "ultraReach": "card_out_dsd", "ultra20to50kSent": "card_out_dsd",
    "ultra40to100kSent": "card_out_dsd", "ultraReachSent": "card_out_dsd", "dsdFilterCut": "card_out_dsd",
    "whose": "card_low_dsd", "whoseOffsets": "card_low_dsd",
    "stepOvershootPct": "card_ir_step", "stepRiseUs": "card_ir_step", "stepSagPct": "card_ir_step", "ringKhz": "card_ir_step",
    "ringBefore": "card_ir_times", "ringAfter": "card_ir_times", "envelopeFloor": "card_ir_floor",
}


def card_topic(f: Dict[str, Any], m: str, dac: bool) -> Optional[str]:
    """A figure's (i): its own topic, by its id, the code before a colon, a statistic of readings over time by its kind."""
    fid = str(f["id"])
    if dac and fid.startswith("#"):
        return CARD_TOPIC_OF.get(fid.lstrip("#") + "#dac")
    base = re.sub(r"[:#].*$", "", fid)
    if m == "lowlevel" and base in ("h2", "h3"):             # (a DSD low-level run's harmonics at its lowest level)
        return "card_low_dsd"
    if m == "trend" and ":" in fid and base in ("level", "thdn", "hz", "dc"):
        return "card_trend_stats"
    if m == "imd" and fid == "imd" and (f.get("name") or "").startswith("TD+N"):
        return "card_mt"
    if m == "imd" and fid == "snr":
        return "card_mt_snr"
    if m == "imd" and str(f.get("topic") or "").startswith("card_imd3"):
        return f["topic"]                                  # (Three-tone's figures name their own: _imd_three)
    return CARD_TOPIC_OF.get(fid) or CARD_TOPIC_OF.get(base)


def card_topics() -> Dict[str, Dict[str, Any]]:
    """Every card topic as app/ui/help.json holds it (a test holds the two the same), titled by its page so the Guide
    tells it from the page's own topic of the same name. A new line in a text starts its next paragraph, which the (i)
    holds folded: the first one has three sentences at most."""
    page = lambda k: ("Noise & hum" if k.startswith(("card_noise", "card_hum", "card_oob", "card_snr", "card_blocks", "card_offset"))
                      else "IMD" if k.startswith(("card_imd", "card_mt", "card_npr"))
                      else "Data logging" if k.startswith("card_trend") else
                      "Data logging, DAC" if k in ("card_dac_gain", "card_dac_clock") else
                      "IMD, DAC" if k in ("card_dac_diff", "card_dac_mod", "card_dac_pairs", "card_dac_multi", "card_dac_phase")
                      else "Noise modulation" if k.startswith("card_nmod") else "Out-of-band tests" if k.startswith("card_out")
                      else "Low-level signals" if k.startswith("card_low") else "J-test & jitter" if k.startswith("card_jt")
                      else "Impulse & step response" if k.startswith("card_ir_")
                      else "Noise & hum, DAC")       # noqa: E731
    return {k: {"title": f"{page(k)}: {t}", "paras": p.split("\n")} for k, (t, p) in CARD_TOPICS.items()}
