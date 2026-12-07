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
                "ARM": "CCIR-ARM", "CCIR-RMS": "CCIR-RMS", "RIAA": "RIAA playback", "RIAA inv": "RIAA inverse"}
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
    return "no analyzer figure kept for this setup"


def _noise(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    own = got.get("own") or None
    clipped = res.get("overloaded") is True
    det = res.get("detector") or "RMS"
    eg = float(got.get("extGain") or 0.0) if _ok(got.get("extGain")) else 0.0      # the gain before the analyzer, taken off the noise
    # the analyzer's own of this weighting and detector, or none (never another's under this reading's name)
    if own and (res.get("weighting") not in (None, "None", "A") or res.get("weightingUser") is True or det != "RMS"
                or str(own.get("what") or "") != ("A-weighted noise" if res.get("weighting") == "A" else "Noise")):
        own = None
    qp = det != "RMS" and any(_ok((C.get(c) or {}).get("detected")) for c in "LR")
    figs: List[Dict[str, Any]] = []
    CLIP = PR.CLIPPED_WHY

    def lvl(v, why: str = "", standing: str = "measured", dp: int = 1, **kw) -> Dict[str, Any]:
        if clipped:
            return dash(CLIP, "clipped")
        if not _ok(v):
            return dash(why or "no reading")
        return PR.cell(float(v), _m(v, dp), "dBV", "level", standing=standing, why=why if standing != "measured" or why else "",
                       alt=SW._out_text(10 ** (float(v) / 20), "V"), **kw)

    # the noise, as the detector chosen reads it, its weighting and detector in its name; its standing against the
    # analyzer's own where the run kept one; its reason what it is mostly made of
    name = f"Noise, {weight_words(res)}, {DETECTOR_WORDS.get(det, str(det).lower())}" + (
        ", highest block" if qp and det == "Quasi-peak" and res.get("qpRead") == "Highest" else "")
    per = {}
    for c in "LR":
        x = C.get(c) or {}
        v = x.get("detected") if qp else x.get("rms")
        st, why = _own_cell(own, c) if not qp else (None, "")
        # with an external gain typed, the noise referred to the device's input (the window's way since the tiles), the
        # analyzer's own reading beside it; every other level stays at the analyzer's inputs, said in its Detail
        per[c] = lvl(float(v) - eg if eg and _ok(v) else v, why, st or "measured")
        if eg and per[c].get("value") is not None:
            per[c]["alt"] = f"{_m(v, 1)} dBV at the analyzer"
        hs = x.get("humShare")
        if per[c].get("value") is not None and not per[c].get("why") and _ok(hs) and not x.get("humCoarse") and not x.get("humOther") and hs >= 0.5:
            per[c]["why"] = "almost all of it hum" if hs >= 0.995 else f"{PR._made_pct(hs)} % of it hum"
    detail = [["Band", band_words(res.get("band")) or DASH], ["Weighting", weight_words(res)],
              ["Detector", DETECTOR_WORDS.get(det, str(det)) + (", the mean of the blocks" if det == "Quasi-peak" and res.get("qpRead") != "Highest"
                                                                 else ", the highest block" if det == "Quasi-peak" else "")],
              ["The device's input", str(res.get("inputCondition") or "not stated")],
              ["Read at", ("the device's input: the external gain of " + _db(eg, 1, signed=True) + " taken off" if eg else "the analyzer's inputs")
               + (f", the {_sg(res['inputRange'], 0)} dBV range" if _ok(res.get("inputRange")) else "")]]
    w = res.get("windowCosts") or {}
    if res.get("window"):
        detail.append(["Window", str(res["window"]) + (f", {int(w['n']) // 1024}k points" if _ok(w.get("n")) else "")])
    if isinstance(w, dict) and _ok(w.get("highestSideLobeDb")):
        # the window's four costs at the length in use (tiles.js QA.windowCostsSaid's words)
        bins = lambda b: f"{float(b):g} bins" if _ok(b) else DASH                      # noqa: E731
        detail.append(["The window's costs", f"highest side lobe {_m(w['highestSideLobeDb'], 1)} dB · main lobe {bins(w.get('mainLobeBins'))} wide"
                       f" · noise bandwidth {bins(w.get('enbwBins'))} · worst error between bins "
                       + (f"{_m(w['betweenBinsDb'], 2)} dB" if _ok(w.get("betweenBinsDb")) else DASH)])
    if _ok(res.get("effectiveAverages")):
        from . import readings as RD
        detail.append(["Averages", RD.averaging_text(res.get("overlapPct"), res.get("effectiveAverages"),
                                                     res.get("blocksAveraged") or res.get("averages"))])
    figs.append(_fig("noise", name, per, True, 1, detail=detail, graded=True))

    # how far above the analyzer's own: a signed figure, or why there is none (never a standing of another weighting)
    per = {}
    for c in "LR":
        x = ((own or {}).get("channels") or {}).get(c)
        if clipped:
            per[c] = dash(CLIP, "clipped")
        elif qp or not x:
            per[c] = dash(no_own_why(res), "not judged")
        else:
            st, why = _own_cell(own, c)
            per[c] = PR.cell(float(x["above"]), _sg(x["above"], 1), "dB", "db", standing=st, why=why or "",
                             where=f"its own {_m(x['own'], 1)} {(own or {}).get('unit') or 'dBV'}")
    figs.append(_fig("ownMargin", "Above the analyzer's own", per, True, 2,
                     detail=[["Against", f"the analyzer's own {str((own or {}).get('what') or 'noise').lower()}, kept by Check the analyzer"]] if own else
                     [["Against", "nothing: " + no_own_why(res)]]))

    # the hum: every mains line together, then the largest one, where it stands and how far over the noise
    per = {}
    for c in "LR":
        x = C.get(c) or {}
        if clipped:
            per[c] = dash(CLIP, "clipped")
        elif x.get("humCoarse"):
            per[c] = dash("bins too coarse to tell hum from noise")
        elif x.get("humOther"):
            per[c] = dash(f"mains reads {_nominal(x['humOther'])} Hz: set Mains")
        elif _ok(x.get("hum")):
            hs = x.get("humShare")
            per[c] = lvl(x["hum"], f"{PR._made_pct(hs)} % of the noise" if _ok(hs) else "")
        else:
            per[c] = dash("no mains line clear of the noise", "below the noise")
    lines = _lines_table(res)
    kinds = [((C.get(c) or {}).get("humKind") or {}).get("name") for c in "LR"]
    figs.append(_fig("hum", "Hum, every mains line", per, True, 3, table="lines", rows=range(len(lines["rows"])),
                     detail=[["Mains", f"{_m(res['mainsHz'], 2)} Hz, as read" if _ok(res.get("mainsHz")) else f"{res.get('mains')} Hz, as set"]]
                     + ([["What kind", str(next(k for k in kinds if k))]] if any(kinds) else [])))
    per, at = {}, []
    for c in "LR":
        b = (C.get(c) or {}).get("biggestLine")
        if clipped:
            per[c] = dash(CLIP, "clipped")
        elif isinstance(b, dict) and _ok(b.get("dbv")):
            per[c] = lvl(b["dbv"], f"{_sg(b['above'], 0)} dB over the noise" if _ok(b.get("above")) else "", where="at " + _hz(b.get("hz")))
            at.append(next((i for i, r in enumerate(lines["_hz"]) if _ok(b.get("hz")) and abs(r - float(b["hz"])) < 0.5), None))
        else:
            x = C.get(c) or {}
            per[c] = dash(f"mains reads {_nominal(x['humOther'])} Hz: set Mains" if x.get("humOther") else
                          "bins too coarse: a larger FFT" if x.get("humCoarse") else "no mains line found",
                          "not measured" if x.get("humOther") or x.get("humCoarse") else "below the noise")
    figs.append(_fig("largestLine", "Largest mains line", per, True, 4, table="lines", rows=[i for i in at if i is not None]))

    def plain(fid, key, name, card, order, detail=None, why_none="no reading"):
        figs.append(_fig(fid, name, {c: lvl((C.get(c) or {}).get(key), why_none if not _ok((C.get(c) or {}).get(key)) else "")
                                     for c in "LR"}, card, order, detail=detail))

    if res.get("weighting") != "A" or res.get("weightingUser") is True or qp:
        plain("a", "a", "Noise, A-weighted", False, 19.5)          # (six cards: the result on the first screen at 1280)
    per = {}
    for c in "LR":
        x = C.get(c) or {}
        per[c] = (dash("the hum's skirts hide it") if x.get("hiss") is None and x.get("hissCovered") and not clipped
                  else lvl(x.get("hiss")))
    for c in "LR":
        x = C.get(c) or {}
        if x.get("humOther") and per[c].get("value") is None:
            per[c] = dash(f"mains reads {_nominal(x['humOther'])} Hz: set Mains")
        _leaked(per[c], x, "hiss")
    figs.append(_fig("hiss", "Noise without the hum", per, True, 6))
    # the noise's density at 1 kHz, printed no finer than it is known; at 100 Hz and 10 kHz in "Every reading"
    for i, (k, card) in enumerate((("1000", True), ("100", False), ("10000", False))):
        per = {}
        for c in "LR":
            dn = (C.get(c) or {}).get("density") or {}
            inp = (dn.get("input") or {}).get(k)
            v = inp if _ok(inp) else (dn.get("at") or {}).get(k)
            hw = (dn.get("inputHw") if _ok(inp) else dn.get("atHw")) or {}
            per[c] = (dash(CLIP, "clipped") if clipped else
                      PR.cell(float(v), PR._density(float(v), hw.get(k)), "nV/√Hz", "density", standing="measured",
                              why="referred to the device's input" if _ok(inp) else "") if _ok(v) else dash("no reading"))
            _leaked(per[c], (C.get(c) or {}), f"density:{k}")
        figs.append(_fig(f"density:{k}", f"Noise density at {_hz(float(k))}", per, card, 7 + i * 0.1))
    if res.get("weighting") != "C" or res.get("weightingUser") is True:
        plain("c", "c", "Noise, C-weighted", False, 20)
    if res.get("weighting") not in (None, "None") or res.get("weightingUser") is True or qp:
        plain("unweighted", "unweighted", "Noise, unweighted, RMS", False, 21)
    if qp:
        plain("rms", "rms", f"Noise, {weight_words(res)}, RMS", False, 22)
        other = "detectedMean" if res.get("qpRead") == "Highest" else "detectedHighest"
        plain("qpOther", other, f"Noise, {weight_words(res)}, quasi-peak, " + ("mean of the blocks" if other == "detectedMean" else "highest block"),
              False, 23)
    if any(_ok((C.get(c) or {}).get("itu468")) for c in "LR") and res.get("weighting") != "468":
        plain("itu468", "itu468", "Noise, ITU-R 468, RMS", False, 24)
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
            per[c] = lvl(o["rms"], f"a strong tone: oscillation?" if o.get("suspect") else "",
                         where=("peak at " + _hz(pk.get("hz"))) if _ok(pk.get("hz")) else "")
        else:
            per[c] = dash(f"not seen at {_m((res.get('fs') or 48000) / 1000, 0)} kHz" if (res.get("fs") or 48000) <= 48000 else "nothing above the band")
    figs.append(_fig("oob", "Above the audio band", per, False, 35))
    ref = res.get("snrRef") if _ok(res.get("snrRef")) else 0.0
    figs.append(_fig("snr", f"SNR against {_sg(ref, 1)} dBV",
                     {c: (dash(CLIP, "clipped") if clipped else PR.cell(float(C[c]["snr"]), _m(C[c]["snr"], 1), "dB", "db", standing="measured")
                          if _ok((C.get(c) or {}).get("snr")) else dash("no reading")) for c in "LR"}, False, 40))
    if res.get("rated"):
        sr = res.get("snrRated") or {}
        figs.append(_fig("snrRated", "SNR against the rated output",
                         {c: PR.cell(float(sr[c]), _m(sr[c], 1), "dB", "db", standing="measured") if _ok(sr.get(c)) else dash("no reading")
                          for c in "LR"}, False, 41, detail=[["Rated output", str(res["rated"])]]))
    if any(isinstance((C.get(c) or {}).get("blocks"), dict) for c in "LR"):
        n = ((C.get("L") or C.get("R") or {}).get("blocks") or {}).get("n")
        figs.append(_fig("blocksMax", f"Loudest of the {n} blocks" if n else "Loudest block",
                         {c: lvl(((C.get(c) or {}).get("blocks") or {}).get("max")) for c in "LR"}, False, 45))
        b0 = (C.get("L") or C.get("R") or {}).get("blocks") or {}
        # (overlapping blocks: Welch's effective count is a spectral bin's; the band's noise readings can amount to fewer)
        over = [["Averages", f"the blocks overlap: about {_m(b0['effective'], 0)} effective averages for a spectral bin "
                             "(the band's noise readings can amount to fewer)"]] if b0.get("overlap") and _ok(b0.get("effective")) else []
        figs.append(_fig("blocksSd", "Spread over the blocks, one standard deviation",
                         {c: (PR.cell(float(b["sd"]), _m(b["sd"], 2), "dB", "db", standing="measured") if _ok(b.get("sd")) else dash("no reading"))
                          for c in "LR" for b in [((C.get(c) or {}).get("blocks") or {})]}, False, 46, detail=over))
    figs.append(_fig("offset", "DC at the analyzer's inputs",
                     {c: (PR.cell(float(C[c]["dc_mv"]), _sg(C[c]["dc_mv"], 2), "mV", "dc", standing="measured", why="the analyzer's own")
                          if _ok((C.get(c) or {}).get("dc_mv")) else dash("no reading")) for c in "LR"}, False, 50,
                     detail=[["Note", "the inputs are AC-coupled: a device's DC does not show"]]))
    if eg:
        for f in figs:
            if f["id"] != "noise" and any((c or {}).get("unit") == "dBV" for c in f["per"].values()):
                f["detail"] = list(f.get("detail") or []) + [["Read at", "the analyzer's inputs: the external gain is taken off the noise alone"]]
    tables = [lines]
    fl = _floors_table(res)
    if fl:
        tables.append(fl)
    for t in tables:
        t.pop("_hz", None)
    return {"figures": figs, "tables": tables, "gradeFigure": "noise",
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
    return {"id": "lines", "title": "Mains hum, line by line", "head": head, "top": [["", 2], ["Level", 2], ["Over the noise", 2]],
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

STD_WORDS = {"Custom": "your pair", "Multitone": "multitone", "NPR": "noise power ratio"}


def _pct_alt(v: float, b: str = "") -> str:
    return PR._pct(v, b)


def _imd_cell(x: Dict[str, Any], key: str = "imd") -> Dict[str, Any]:
    """An IMD reading as the tile read it: a figure; a range where the products under the noise could add 0.5 dB or more;
    below the noise, its bound; a dash with why where no signal or the reading is not given."""
    if x.get("noSignal"):
        return dash("no signal on this input")
    if x.get("imdNotGiven"):
        return dash("not given: " + {"humOnTone": "a hum line on or beside a tone's bin",
                                     "humLeft": "a hum line left in, the hum left out"}.get(x["imdNotGiven"], "not given"))
    v, mx = x.get(key), x.get("imdMax")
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
    for nm, r in sorted(by.items(), key=lambda t: (int(t[1]["p"].get("order") or 0), float(t[1]["p"].get("hz") or 0))):
        p = r["p"]
        cells = []
        for c in "LR":
            q = r.get(c)
            if not q:
                cells.append(DASH)
            elif _ok(q.get("dbc")):
                cells.append(_db(q["dbc"], 1))
            elif _ok(q.get("floorDbc")):
                cells.append("< " + _db(PR._outward(float(q["floorDbc"]), 0, True), 0))
            else:
                cells.append(DASH)
        rows.append([f"d{int(p.get('order'))}" if _ok(p.get("order")) else DASH, _product_words(nm, res.get("kind")),
                     SW._hz_col(p.get("hz"))] + cells)
    return {"id": "products", "title": "The products, one by one", "head": ["Order", "Product", "Frequency", "L", "R"],
            "top": [["", 3], ["Against " + str(res.get("reference") or "the tones"), 2]], "numeric": [2, 3, 4], "rows": rows,
            "note": "<: under the noise there, the bound it lies below." if any("<" in str(x) for r in rows for x in r) else "",
            "empty": "No product was read one by one in this run."}


def _imd(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    played = _played(res)
    std, mode = str(res.get("std") or ""), str(res.get("mode") or "Single")
    figs: List[Dict[str, Any]] = []
    tables: List[Dict[str, Any]] = []
    clipped = res.get("overloaded") is True

    def per(fn):
        return {c: (dash(PR.CLIPPED_WHY, "clipped") if clipped and c in played else fn(C.get(c) or {}, c)) if c in played
                else dash("not playing") for c in "LR"}

    level_fig = _fig("level", "Level, peak as a sine", per(lambda x, c: (
        PR.cell(float(x["watts"]), T.num(float(x["watts"]), "W"), "", "watts", standing="measured", alt=_db(x.get("level"), 2, unit="dBV"))
        if _ok(x.get("watts")) else PR.cell(float(x["level"]), _m(x["level"], 2), "dBV", "level", standing="measured",
                                            alt=SW._out_text(10 ** (float(x["level"]) / 20), "V")) if _ok(x.get("level")) else dash("no reading"))),
        True, 8, detail=[["Load", f"{res['loadOhms']:g} Ω"]] if _ok(res.get("loadOhms")) else [])
    if mode != "Single":
        return _imd_sweep(res, figs, tables, per)
    if std == "Multitone":
        figs.append(_fig("imd", "TD+N, multitone", per(lambda x, c: _imd_cell(x)), True, 1, graded=True,
                         detail=[["Tones", f"{res.get('tonesN')} tones, {res.get('mtDensity') or 3} to an octave, {_hz(res.get('f1'))} to {_hz(res.get('f2'))}"],
                                 ["Hum", "counted in TD+N" if res.get("humInTdn") is True else "left out" if res.get("humInTdn") is False else DASH]]))
        for fid, key, name in (("even", "even", "Even orders"), ("odd", "odd", "Odd orders")):
            figs.append(_fig(fid, name, per(lambda x, c, key=key: PR.cell(float(x[key]), _m(x[key], 1), "dB", "ratio", standing="measured", alt=_pct_alt(x[key]))
                                            if _ok(x.get(key)) else dash("below the noise", "below the noise")), True, 2 if fid == "even" else 3))
        figs.append(_fig("noiseWith", "Noise, with the tones playing", per(lambda x, c: PR.cell(float(x["noise"]), _m(x["noise"], 1), "dB", "ratio", standing="measured",
                                                                                                 alt=_db(x.get("noiseDbv"), 1, unit="dBV"))
                                                                            if _ok(x.get("noise")) else dash("a hum line left in" if x.get("humLeft") else
                                                                                                             "the hum's level not known" if (x.get("hum") or {}).get("unread") else
                                                                                                             "no noise above the floor")), False, 19.5))
        xt = res.get("crosstalk") or {}
        if xt:
            pe = {}
            for d, k in (("L→R", "LR"), ("R→L", "RL")):
                x = xt.get(k) or {}
                wst = x.get("worst") or {}
                if x.get("noSignal"):
                    pe[d] = dash(f"no signal on IN {k[0]}")
                elif _ok(wst.get("db")):
                    pe[d] = (PR.cell(float(wst["db"]), _lt(wst["db"], 1), "dB", "db", bound="<", standing="a bound", why="too near the noise to read closer",
                                     where="at " + _hz(wst.get("hz"))) if wst.get("bound") else
                             PR.cell(float(wst["db"]), _m(wst["db"], 1), "dB", "db", standing="measured", where="at " + _hz(wst.get("hz"))))
                elif _ok(x.get("floorWorst")):
                    pe[d] = PR.cell(float(x["floorWorst"]), _lt(x["floorWorst"], 0), "dB", "db", bound="<", standing="below the noise", why="no tone leaked above the noise")
                else:
                    pe[d] = dash("below the noise", "below the noise")
            figs.append(_fig("xtalk", "Crosstalk, worst tone", pe, True, 5, detail=[["How", "the multitone on one output alone, each way"]]))
        figs[0].update(hover="Distortion and noise in the gaps between the tones, against them.", topic="imd_multi")
        if any("snr" in (C.get(c) or {}) for c in "LR"):
            figs.append(_fig("snr", "SNR, the tones against silence", per(lambda x, c: PR.cell(float(x["snr"]), _m(x["snr"], 1), "dB", "db", standing="measured",
                                                                                               where=("as a sine of the same peak " + _m(x["snrSine"], 1) + " dB") if _ok(x.get("snrSine")) else "")
                                                                          if _ok(x.get("snr")) else dash("no reading")), True, 6))
        for fid, key, name in (("flatMin", "flatMin", "Response across the tones, lowest"), ("flatMax", "flatMax", "Response across the tones, highest")):
            figs.append(_fig(fid, name, per(lambda x, c, key=key: PR.cell(float(x[key]), _sg(x[key], 1), "dB", "db", standing="measured")
                                            if _ok(x.get(key)) else dash("no reading")), False, 20 if fid == "flatMin" else 21,
                             detail=[["Against", "the tone nearest 1 kHz"]]))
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
                               why="a line fills that notch", where="at " + _hz(wst.get("hz")))
            return PR.cell(float(v), _m(v, dp), "dB", "db", standing="measured", where="at " + _hz(wst.get("hz")))
        figs.append(_fig("npr", "Noise power ratio, worst notch", per(npr), True, 1, graded=True, table="notches",
                         detail=[["Signal", "pink noise with three notches; higher is cleaner"]]))
        figs.append(level_fig)
        tables.append(_notches_table(res))
        return {"figures": figs, "tables": tables, "gradeFigure": "npr", "views": [{"id": "graph", "name": "Graph", "stimuli": None, "trace": "full"}]}
    # a pair of tones: its IMD, its orders, the largest higher order; the products one by one
    sums = {"am": "AM only, each pair as a demodulator reads it", "power": "every product added as powers",
            "volts": "an order's products added as voltages, the orders as powers"}
    k0 = (C.get(played[0]) or {}).get("summing")
    name = "IMD, " + STD_WORDS.get(std, std)
    figs.append(_fig("imd", name, per(lambda x, c: _imd_cell(x)), True, 1, graded=True, table="products",
                     detail=[["Tones", f"{_hz(res.get('f1'))} and {_hz(res.get('f2'))}" + (f", {res['ratio']:g} : 1" if _ok(res.get("ratio")) else "")
                              + (f", off the {res['offMains']} Hz mains" if res.get("offMains") else "")],
                             ["Against", str(res.get("reference") or DASH)], ["Products added", sums.get(k0, str(res.get("summing") or DASH))],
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
            seen = [p for p in ps if _ok(p.get("dbc"))]
            return PR.cell(len(seen), f"{len(seen)} of {len(ps)}", "", "count", standing="measured", word=f"{len(seen)} of {len(ps)}") if ps else dash("no reading")
        figs.append(_fig("dimSeen", "Products clear of the floor", per(nine), True, 2, table="products"))
    else:
        figs.append(_fig("d2", "Second order, d2", per(order(2)), True, 2, table="products", rows=rows_of(2)))
        figs.append(_fig("d3", "Third order, d3", per(order(3)), True, 3, table="products", rows=rows_of(3)))
    highs = sorted({int(k) for c in played for k in ((C.get(c) or {}).get("orders") or {}) if str(k).isdigit() and int(k) > 3})
    if highs:
        def higher(x, c):
            if x.get("noSignal"):
                return dash("no signal on this input")
            o, ob = x.get("orders") or {}, x.get("orderBounds") or {}
            seen = [k for k in highs if _ok(o.get(str(k)))]
            if seen:
                k = max(seen, key=lambda k: o[str(k)])
                return PR.cell(float(o[str(k)]), _m(o[str(k)], 1), "dB", "ratio", standing="measured", alt=_pct_alt(o[str(k)]), where=f"order {k}")
            bs = [float(ob[str(k)]) for k in highs if _ok(ob.get(str(k)))]
            if bs:
                return PR.cell(max(bs), _lt(max(bs), 0), "dB", "ratio", bound="<", standing="below the noise", why="every higher order")
            return dash("below the noise", "below the noise")
        figs.append(_fig("higher", "Largest higher order", per(higher), True, 4, table="products",
                         rows=[i for k in highs for i in rows_of(k)], detail=[["Orders", ", ".join(str(k) for k in highs)]]))
    if res.get("kind") == "Sidebands" and any(isinstance((C.get(c) or {}).get("amfm"), dict) for c in played):
        for fid, key, bk, name in (("am", "am", "amBound", "AM part: the level moving"), ("fm", "fm", "fmBound", "FM part: the timing moving")):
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
    for i, st in enumerate(steps):
        r = [said[i]]
        for key in ("imd", "d2", "d3"):
            for c in "LR":
                x = st.get(c) if c in played else None
                if not isinstance(x, dict):
                    r.append(DASH)
                    continue
                if key == "imd":
                    cl = _imd_cell(x, key)
                    r.append(DASH if cl.get("value") is None else (cl["text"] if cl["text"].startswith("<") else cl["text"] + " dB"))
                    continue
                b = (x.get("orderBounds") or {}).get(key[1])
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
    table = {"id": "steps", "title": "Every step" + ("" if across else ", by the level at the device's input"),
             "head": ["Tones" if across else "Level", "L", "R", "L", "R", "L", "R", "Note"],
             "top": [["", 1], ["IMD", 2], ["d2", 2], ["d3", 2], ["", 1]], "numeric": [1, 2, 3, 4, 5, 6], "rows": rows,
             "empty": "No step was read."}
    unit = "Hz" if across else "dBV"

    def at_x(v):
        return next((i for i, x in enumerate(xs) if _ok(x) and _ok(v) and abs(float(x) - float(v)) <= max(abs(float(v)) * 2e-3, 0.01)), None)

    def extreme(key, fn):
        def cellf(x, c):
            v = x.get(key)
            if x.get("notGivenSteps"):
                return dash(f"not given at {x['notGivenSteps']} step{'s' if x['notGivenSteps'] != 1 else ''}")
            # the most any step can be (a step's products under the noise counted at their bounds), the best's bound
            top = x.get("worstMax") if _ok(x.get("worstMax")) else x.get("unseenBound")
            line = "a line in a notch"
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
            return PR.cell(float(v), _m(v, 1), "dB", "ratio", standing="measured", alt=_pct_alt(v), where=where, row=i)
        return cellf
    pw = per(extreme("worst", max))
    figs.append(_fig("worst", "Worst IMD, " + STD_WORDS.get(str(res.get("std")), str(res.get("std"))), pw, True, 1, graded=True, table="steps",
                     rows=[x["row"] for x in pw.values() if x.get("row") is not None]))
    pb = per(extreme("best", min))
    figs.append(_fig("best", "Best IMD", pb, True, 2, table="steps", rows=[x["row"] for x in pb.values() if x.get("row") is not None]))
    if not across:
        def at1(x, c):
            a = x.get("levelAt1pct")
            if not isinstance(a, dict):
                why = {"notGiven": "not read: not given at a step it may lie at", "over": "over 1 % from the first step"}.get(x.get("levelAt1pctWhy"), "not reached in this sweep")
                return dash(why)
            if a.get("between"):
                lo, hi = a["between"]
                return PR.cell(None, f"{_m(lo['dbv'], 1)} to {_m(hi['dbv'], 1)}", "dBV", "level", standing="between",
                               interval=[float(lo["dbv"]), float(hi["dbv"])], why="between these two steps")
            return PR.cell(float(a["dbv"]), _m(a["dbv"], 1), "dBV", "level", standing="measured",
                           alt=(T.num(a["watts"], "W") if _ok(a.get("watts")) and (res.get("drive") or {}).get("unit") == "W" else T.num(a["volts"], "V") if _ok(a.get("volts")) else ""),
                           why="refined to 0.1 dB" if a.get("refined") else "")
        figs.append(_fig("at1pct", "Output where IMD reaches 1 %", per(at1), True, 3,
                         detail=[["Read at", "the device's output, as the sine with the same peak"]]))
    last = steps[-1] if steps else {}
    figs.append(_fig("last", "IMD at the last step", per(lambda x, c: _imd_cell(last.get(c) or {}) if isinstance(last.get(c), dict) else dash("no reading")),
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


TREND_Q = (("level", "Level", "dBV", 3), ("thdn", "THD+N", "dB", 1), ("hz", "Frequency", "Hz", 3), ("dc", "DC", "mV", 3))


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

    def at_row(t):
        if hand:
            return labels.index(t) if t in labels else None
        return next((i for i, x in enumerate(xs) if _ok(x) and _ok(t) and abs(float(x) - float(t)) < 0.006), None)
    lv = "level"
    figs.append(_fig("levelDrift", "Level, first to last", per(lv, lambda x, c: PR.cell(float(x["drift"]), _sg(x["drift"], 3), "dB", "db", standing="measured",
                                                                                     where=f"{_m(x['first'], 2)} to {_m(x['last'], 2)} dBV") if _ok(x.get("drift")) else dash("no reading")),
                     True, 1, table="readings", rows=[0, len(said) - 1] if said else [],
                     detail=[["What", "the tone's level" if tone else "everything in the band"], ["Band", band_words(res.get("band")) or DASH],
                             ["Weighting", weight_words(res)]]))
    figs.append(_fig("levelSpan", "Level, highest less lowest", per(lv, lambda x, c: PR.cell(float(x["span"]), _m(x["span"], 3), "dB", "db", standing="measured")
                                                                     if _ok(x.get("span")) else dash("no reading")), True, 2,
                     table="readings", rows=[i for c in "LR" if st(c, lv) for i in (at_row(st(c, lv).get("minAt")), at_row(st(c, lv).get("maxAt"))) if i is not None]))
    figs.append(_fig("levelJump", "Level, largest jump", per(lv, lambda x, c: PR.cell(float(x["step"]), _m(x["step"], 3), "dB", "db", standing="measured",
                                                                                                    where="at " + (clock(x.get("stepAt")) if not hand else str(x.get("stepAt"))))
                                                                             if _ok(x.get("step")) else dash("no reading")), False, 19.5,
                     table="readings", rows=[i for c in "LR" if st(c, lv) for i in [at_row(st(c, lv).get("stepAt"))] if i is not None]))
    if tone:
        figs.append(_fig("thdnMax", "THD+N, highest", per("thdn", lambda x, c: PR.cell(float(x["max"]), _m(x["max"], 1), "dB", "ratio", standing="measured", alt=PR._pct(x["max"]),
                                                                                   where="at " + (clock(x.get("maxAt")) if not hand else str(x.get("maxAt"))))
                                                           if _ok(x.get("max")) else dash("no reading")), True, 4,
                         table="readings", rows=[i for c in "LR" if st(c, "thdn") for i in [at_row(st(c, "thdn").get("maxAt"))] if i is not None]))
        figs.append(_fig("thdnMin", "THD+N, lowest", per("thdn", lambda x, c: PR.cell(float(x["min"]), _m(x["min"], 1), "dB", "ratio", standing="measured", alt=PR._pct(x["min"]),
                                                                                  where="at " + (clock(x.get("minAt")) if not hand else str(x.get("minAt"))))
                                                          if _ok(x.get("min")) else dash("no reading")), True, 5,
                         table="readings", rows=[i for c in "LR" if st(c, "thdn") for i in [at_row(st(c, "thdn").get("minAt"))] if i is not None]))
    B = res.get("balance") if isinstance(res.get("balance"), dict) else None
    if B:
        figs.append(_fig("balance", "Balance R−L, largest", {"R−L": PR.cell(float(B["worst"]), _sg(B["worst"], 3), "dB", "db", standing="measured",
                                                                             where="at " + (clock(B.get("at")) if not hand else str(B.get("at"))), sign="right less left")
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
        figs.append(_fig("dcSpan", "DC, highest less lowest", per("dc", lambda x, c: PR.cell(float(x["span"]) * 1e3, _m(float(x["span"]) * 1e3, 3), "mV", "dc", standing="measured")
                                                                   if _ok(x.get("span")) else dash("no reading")), False, 8,
                         detail=[["Note", "the inputs are AC-coupled: only a change shows"]]))
    # each quantity's statistics, channel by channel: one row each in "Every reading"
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
                          detail=[["Over", clock(res.get("duration"))], ["Every", (T.num(float(res["every"]), "s") if _ok(res.get("every")) and float(res["every"]) > 0 else "block")]])))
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
            "empty": "No reading was kept."}


# == the DAC source ==========================================================================================================

# a DAC's figures on each page: (key, card) in order; a key with a part's code after it ("ownNoise:zero") as written
DAC_FIGS = {
    "noise": (("idleNoise", True), ("powerLine", True), ("#largestLine", True), ("#ownMargin", True), ("ownNoise:zero", False),
              ("idleNoiseZeroCodes", False), ("zeroCodesBetter", False), ("ownNoise:t60", False), ("ownNoiseModulation", False),
              ("powerLineReL2", False)),
    "imd": (("diffFreq", True), ("modDist", True), ("pairProducts:60-7k", True), ("pairProducts:19-20k", True),
            ("pairProducts:700-1700", True), ("multitoneResidue", True), ("multitoneGapWorst", False), ("pairProducts:hf", False),
            ("pairProducts:mod", False), ("modDistAnalyzer", False), ("iecDiffFreq:hf", False), ("phaseLinearity", False),
            ("groupDelayVariation", False)),            # (the notched noise's depth: not measured in this version, in its record)
    "trend": (("gainStability", True), ("clockPpm", True), ("clockDriftOverTime", True), ("clockSigma", True),
              ("clockDrift", False)),
}
DAC_NAMES = {
    "idleNoise": "Idle channel noise", "powerLine": "Mains hum, every line", "idleNoiseZeroCodes": "Idle noise on all-zero codes",
    "zeroCodesBetter": "All-zero codes against the −60 dBFS tone's noise", "ownNoise:zero": "The DAC's own noise, at digital zero",
    "ownNoise:t60": "The DAC's own noise, with the −60 dBFS tone", "ownNoiseModulation": "The DAC's own noise, with a tone against idle",
    "powerLineReL2": "Mains hum, against the full-level output", "diffFreq": "Difference-frequency distortion",
    "modDist": "Modulation distortion", "multitoneResidue": "Multitone, between the tones", "multitoneGapWorst": "Multitone, the worst gap",
    "modDistAnalyzer": "Modulation distortion, the analyzer's own", "phaseLinearity": "Phase less a straight line, largest",
    "groupDelayVariation": "Group delay, its spread", "notchDepth": "Notched noise, the notch's depth",
    "gainStability": "Gain stability", "clockPpm": "Clock offset", "clockDriftOverTime": "Clock drift over the run",
    "clockSigma": "Clock timing scatter", "clockDrift": "Clock drift within a record",
}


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
        return "Products of " + pair_words(key.split(":", 1)[1])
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
        elif i.startswith("stab:"):
            s["name"] = f"reading {int(i.split(':')[1]) + 1}"


def dac(m: str, res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    from . import dacviews as DV
    out = PR._dac(res, got, page=m)
    dac_stimulus_names(out["stimuli"])
    by = {f["id"]: f for f in out["figures"]}
    levels = DV._Levels(res)
    unverified = any((p.get("record") or {}).get("polarityRelativeToUnverifiedInput") for p in (res.get("dac") or {}).get("results") or [])
    reads: Dict[str, Dict[str, dict]] = {}
    procs = PR.page_procedures(m)
    for p in (res.get("dac") or {}).get("results") or []:
        if p.get("procedure") in procs:
            for r in p.get("readings") or []:
                reads.setdefault(str(r.get("key")), {}).setdefault(str(r.get("channel") or "LR"), r)
    figs = []
    for i, (key, card) in enumerate(DAC_FIGS[m]):
        if key == "#largestLine":
            f = _dac_largest_line(res, out)
        elif key == "#ownMargin":
            f = _dac_own_margin(by.get("idleNoise"), res)
        elif key in by:
            # each channel's figure as a card says it: a dash's or a standing's reason in a few words, its whole in Detail
            per = PR._merge({c: SW._dac_cell(r, levels, unverified) for c, r in (reads.get(key) or {}).items()}) or by[key]["per"]
            f = dict(by[key], **{k: v for k, v in PR._figure(key, by[key]["name"], per, card, i + 1, by[key].get("stimulus")).items()
                                 if k in ("per", "standing", "why")})
        else:
            f = None
        if not f:
            continue
        f = dict(f, card=card, order=i + 1, name=dac_name(key) if not key.startswith("#") else f["name"])
        f.setdefault("detail", [])
        f.setdefault("table", None)
        f.setdefault("rows", [])
        figs.append(f)
    for f in figs:
        topic, hover = DAC_HELP.get(re.sub(r":.*$", "", f["id"]).lstrip("#")) or (None, "")
        f["topic"], f["hover"] = card_topic(f, m, True) or topic or "dac_standing", hover
        for c in (f.get("per") or {}).values():          # (a figure the run gave no standing has one, as on the sweeps)
            if isinstance(c, dict) and c.get("value") is not None and not c.get("standing") and c.get("kind") != "count":
                c["standing"] = "a bound" if c.get("bound") in ("<", ">") else "measured"
                if c.get("bound") in ("<", ">") and not c.get("why"):
                    c["why"] = "under the noise there"
        f["standing"] = PR._figure(f["id"], f["name"], f["per"], f["card"], f["order"])["standing"] if f.get("per") else f.get("standing")
        _same_decimals(f)
    SW._merge_shown(figs)
    tables = {"noise": _dac_lines, "imd": _dac_products, "trend": _dac_readings}[m](res, out)
    for f in figs:
        if f["id"] in ("powerLine", "#largestLine") and m == "noise":
            f["table"] = "lines"
        if f["id"].startswith(("pairProducts:", "diffFreq", "modDist")) and m == "imd":
            f["table"] = "products"
            pair = f["id"].split(":", 1)[1] if ":" in f["id"] else {"diffFreq": "hf", "modDist": "mod"}.get(f["id"])
            f["rows"] = [i for i, r in enumerate(tables[0]["rows"]) if r[0] == pair_words(pair or "")]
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
    names = {x["id"]: x["name"] for x in out["stimuli"]}
    for f in figs:                                     # (a name that says its signal already: never said twice)
        if f.get("stimulus") and re.split(r",| at ", names.get(f["stimulus"], ""))[0].lower() in f["name"].lower():
            f["stimulus"] = None
    out.update(figures=figs, kind="tables", tables=tables, stimWord="Signal")
    out["missing"] = [{"id": f["id"], "name": f["name"], "why": PR._one_why(f)} for f in figs if f["card"] and all(
        (x or {}).get("value") is None and (x or {}).get("text") in ("—", "") for x in f["per"].values())]
    return out


def _same_decimals(f: Dict[str, Any]) -> None:
    """One number of decimals to a figure: the channels' texts of one unit, where they differ ("−0.04 dB" beside
    "0.035 dB"), each to the larger count of decimals (a bound keeps its own, rounded outward)."""
    cells = [c for c in (f.get("per") or {}).values() if isinstance(c, dict) and _ok(c.get("value")) and not c.get("bound")
             and c.get("kind") in ("dac", "db") and re.match(r"^[+−-]?\d", str(c.get("text") or ""))]
    if len(cells) < 2:
        return
    dps = []
    for c in cells:
        mm = re.match(r"^[+−-]?\d+(?:\.(\d+))?", str(c["text"]))
        dps.append(len(mm.group(1) or "") if mm else 0)
    if len(set(dps)) < 2:
        return
    dp = max(dps)
    for c in cells:
        mm = re.match(r"^([+−-]?\d+(?:\.\d+)?)(.*)$", str(c["text"]))
        signed = str(c["text"]).startswith("+")
        c["text"] = (_sg if signed else _m)(float(c["value"]), dp) + (mm.group(2) if mm else "")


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
    mains = 60.0
    m = re.search(r"at (\d+(?:\.\d+)?) Hz", next((str(r.get("label")) for x in rows.values() for r in x.values()), ""))
    out_rows = []
    for n in sorted(rows):
        lab = next((str(r.get("label")) for r in rows[n].values()), "")
        mm = re.search(r"at (\d+(?:\.\d+)?) Hz", lab)
        hz = float(mm.group(1)) if mm else (mains * n if m else None)
        cells = [SW._fixed_cell(rows[n][c], ("", "dBV", 1, False)) if c in rows[n] else DASH for c in "LR"]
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
    f = _fig("#largestLine", "Largest mains line", per, True, 3, table="lines", rows=rows)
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
                cells.append(SW._fixed_cell(r, ("", "dB", 1, False)))
        note = next((str(r.get("reason")) for r in x.values() if r.get("value") is None and r.get("reason")), "")
        out_rows.append([pair_words(pair), mm.group(1) if mm else code, f"d{mm.group(3)}" if mm else DASH,
                         SW._hz_col(float(mm.group(2))) if mm else DASH] + cells + [note[:1].upper() + note[1:] if note else ""])
    return [{"id": "products", "title": "The products, pair by pair", "head": ["Pair", "Product", "Order", "Frequency", "L", "R", "Note"],
             "top": [["", 4], ["Against the tones", 2], ["", 1]], "numeric": [3, 4, 5], "rows": out_rows,
             "note": "<: under the noise there, the bound it lies below." if any("<" in str(c) for r in out_rows for c in r) else "",
             "empty": "No product of a pair was read in this run."}]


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
             "empty": "The run kept no reading of its level over time."}]


# == what each figure's name says on hover (at most twelve words) and the Guide's topic its (i) opens ======================

HELP = {"noise": ("noise", "Everything at the input with no signal, as the detector reads it."),
        "ownMargin": ("baseline", "How far the noise stands above the analyzer's own noise."),
        "hum": ("hum_hiss", "Every line of the mains and its multiples, summed."),
        "largestLine": ("hum", "The strongest single mains line, and where it stands."),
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
        "offset": ("dc", "The DC at the analyzer's own inputs."),
        "imd": ("imd_ratio", "The products against the reference tone, every order summed."),
        "d2": ("imd_orders", "The second-order products against the reference tone."),
        "d3": ("imd_orders", "The third-order products against the reference tone."),
        "higher": ("imd_orders", "The largest of the orders above the third."),
        "dimSeen": ("imd_dim", "How many of the nine products stand clear of the floor."),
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
        "npr": ("imd_npr", "Noise against what fills the quietest notch; higher is cleaner."),
        "worst": ("imd_ratio", "The highest IMD of any step, and where."),
        "best": ("imd_ratio", "The lowest IMD of any step, and where."),
        "at1pct": ("imd_ratio", "The output level at which IMD first reaches 1 %."),
        "last": ("imd_ratio", "IMD at the sweep's last step."), "steps": ("steps", "How many steps the sweep read."),
        "levelDrift": ("trend", "The level's change from the first reading to the last."),
        "levelSpan": ("trend", "The level's highest reading less its lowest."),
        "levelJump": ("trend", "The largest change between two readings in a row."),
        "thdnMax": ("trend", "The highest THD+N of any reading, and when."),
        "thdnMin": ("trend", "The lowest THD+N of any reading, and when."),
        "balance": ("trend_show", "The right input's level less the left's, at its largest."),
        "hz": ("trend_show", "The tone's mean frequency, and how far it wandered."),
        "dcSpan": ("trend_show", "How far the DC at the inputs moved."),
        "glitches": ("trend", "Clicks and dropouts counted in every block read."),
        "points": ("trend", "How many readings the run kept.")}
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
            "powerLineReL2": ("dac_standing", "The mains lines against the full-level output."),
            "diffFreq": ("dac_standing", "Products of 18 and 20 kHz near 2 kHz, against the tones."),
            "modDist": ("dac_standing", "Sidebands of 41 Hz on 7.993 kHz, against the high tone."),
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
            "clockDrift": ("dac_standing", "How the clock moved within one record.")}


# == the run line's stop, and the notices: one a cause, counted from the run's own record ==================================

def stopped_words(m: str, res: Dict[str, Any]) -> Optional[str]:
    """What the run line says of a run stopped before its end, from its record: readings over time stopped by hand
    ("stopped at 0:06 of 1:00:00: the readings so far are kept"); an IMD sweep's own stop (an overload, its limit) is
    the sweep's end, said in its checks, not a stop."""
    if m == "trend" and res.get("stopped"):
        # (said after "Stopped before its end: ", so never "stopped" again)
        if isinstance(res.get("hand"), dict):
            return f"after {res.get('points')} readings by hand; the readings so far are kept"
        return f"at {clock(res.get('duration'))} of {clock(res.get('asked'))}; the readings so far are kept"
    return None


def notices(m: str, table: Dict[str, Any], checks: List[Dict[str, Any]], p: Dict[str, Any], res: Dict[str, Any],
            names: Dict[str, str], again: bool = False) -> List[Dict[str, Any]]:
    """These pages' notices, most severe first, one a cause: a DAC run's as Level & distortion's (a failed check, the
    analyzer's characterisation, a reason with something to do); an analogue run's from its checks by id, each the fault
    it found, with the run's own figures and the one thing that helps, as the page names it. A note that changes
    nothing a person can act on is its row in the checks, never a notice."""
    if p.get("source") == "dac":
        out = PR._notices(table, checks, names, p.get("figures") or [], again, res)
        # the readings the characterisation leaves unjudged, counted from this page's figures (a channel each), never
        # from the analyzer's check's own count of the readings it held
        n = sum(2 if c == "LR" else 1 for f in p.get("figures") or [] for c, x in (f.get("per") or {}).items()
                if (x or {}).get("standing") == "not judged")
        for x in out:
            if x.get("cause") == "characterisation" and n:
                why = x["text"].split(": ", 1)[1] if ": " in x["text"] else ""
                x.update(count=n, head=f"{n} reading{'s' if n != 1 else ''} not judged",
                         text=PR._shorten(f"{n} reading{'s' if n != 1 else ''} not judged" + (f": {why}" if why else ".")))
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
            do = "No figure read then is the device's. Raise Range, dBV, then measure again."
        elif cid in ("mains.other", "npr.other_mains"):
            mm = re.search(r"reads (\d+(?:\.\d+)?) Hz", text) or re.search(r"hum on (\d+(?:\.\d+)?) Hz mains", text)
            other = mm.group(1) if mm else None
            head = f"Hum on {other} Hz mains, not the {mains:g} Hz set" if other else "Hum at another mains frequency than the one set"
            do = (f"Set Mains to {other} Hz{' on Noise & hum' if m != 'noise' else ''}, then measure again." if other else
                  "Set Mains to the frequency found, then measure again.")
        elif cid == "imd.low_on_mains":
            smpte = str(res.get("std")) == "SMPTE" and "Off the mains plays" in text
            head = "The low tone sits on the mains: hum and ripple read as IMD"
            do = ("Set SMPTE low tone to Off the mains, then measure again." if smpte else
                  "Choose a low tone clear of the mains, then measure again." if str(res.get("std")) == "Custom" else None)
        elif cid == "imd.bins_coarse":
            head = "The multitone's lowest tones share coarse bins"
            do = "Raise FFT size, then measure again."
        elif cid == "npr.near_mains":
            head = "Hum in a notch can't be told from distortion"
            do = "Raise FFT size, then measure again."
        elif cid == "imd.unheard":
            mm = re.match(r"IN ([LR])", text)
            ch = mm.group(1) if mm else ""
            head = f"IN {ch} heard none of the tones" if ch else "An input heard none of the tones"
            do = f"Check the lead to IN {ch}, then measure again." if ch else "Check the leads, then measure again."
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
    "card_noise": ("Noise", "The level at each input with nothing played, in the band, weighting and detector the run kept, "
                   "which the card's name gives. With an external gain typed it is referred to the device's input; its Detail "
                   "gives the band, the window and the averages."),
    "card_noise_own": ("Above the analyzer's own", "How far the noise stands above the analyzer's own noise on the same "
                       "input range, as Check the analyzer kept it. Under 9.5 dB (three times) part of what is read is the "
                       "analyzer's; a figure is given only where the analyzer's own was read through the same weighting, "
                       "detector and band."),
    "card_hum": ("Hum", "The mains and its multiples summed, each line read where it stands clear of the noise beside it, "
                 "and its share of the noise. Each line is a row of Mains hum, line by line, under Every reading."),
    "card_hum_line": ("Largest mains line", "The strongest single line of the mains or its multiples, where it stands, and "
                      "how far it stands over the noise round it. Hum at another mains frequency than Mains is set to is "
                      "said, not read as a line."),
    "card_noise_weighted": ("Noise through a weighting", "The same noise through another weighting curve, read RMS: A "
                            "follows hearing at low levels, C is nearly flat, ITU-R 468 weights the band where hiss is heard "
                            "most. It is read from the same blocks as the noise."),
    "card_noise_nohum": ("Noise without the hum", "The noise with every mains line taken out: the device's own hiss. Where "
                         "the lines' skirts through the window cover the band, no figure is given."),
    "card_noise_density": ("Noise density", "The noise in one hertz at this frequency, in nV/√Hz, given no finer than it is "
                           "known from the blocks read. With an external gain typed it is referred to the device's input."),
    "card_noise_band": ("Noise in a band", "The noise unweighted in a band of its own: the audio band, from 400 Hz up clear "
                        "of the hum, and as wide as the sample rate reads. It is read from the same blocks as the noise."),
    "card_oob": ("Above the audio band", "What reaches the input above 20 kHz, as far as the sample rate shows, and its "
                 "strongest line. A strong line there can be an oscillation, a switching supply or a transmitter."),
    "card_snr": ("Signal-to-noise", "A reference level less the noise: the level set under SNR against, or the rated "
                 "output named on the Project page. It is read from the same noise as the card's."),
    "card_blocks": ("Across the blocks", "The noise read block by block: the loudest block, and how far the blocks spread "
                    "about their mean. Pops, crackle or a beating hum spread them; steady hiss does not."),
    "card_offset": ("DC at the analyzer's inputs", "The DC the analyzer's own inputs read. They are AC-coupled, so a "
                    "device's DC does not show here."),
    "card_imd": ("Intermodulation", "The products of the two tones against the reference tone, every order read summed as "
                 "the card's Detail says, in dB and per cent. Each product is a row under Every reading."),
    "card_imd_orders": ("An order's products", "The products of one order against the reference tone: d2 the first pair "
                        "beside it, d3 the second. Under the noise, the bound it lies below; not read, why."),
    "card_imd_higher": ("Higher orders", "The largest of the orders above the third that stands clear of the floor, and which "
                        "order it is. With none clear, the largest of their bounds."),
    "card_imd_amfm": ("AM and FM parts", "The sidebands round the high tone split into the part that moves its level (AM) "
                      "and the part that moves its timing (FM), each against the high tone."),
    "card_imd_tones": ("The two tones", "Each tone's level as it came back at the analyzer's inputs, the ratio between "
                       "them as the standard sets it."),
    "card_imd_level": ("Level, peak as a sine", "The output level given as the sine with the same peak, in watts into the "
                       "load the run named or else in dBV. A two-tone or multitone signal is set by its peak."),
    "card_mt": ("Multitone TD+N", "Distortion and noise read in the gaps between the multitone's tones, against the tones. "
                "Each gap is a row under Every reading."),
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
                 "fills it with. The worst notch is the card's; each notch is a row under Every reading."),
    "card_imd_sweep": ("IMD over a sweep", "Intermodulation read at each step of a sweep over level or frequency, the worst "
                       "and the best of them and where. Each step is a row under Every reading."),
    "card_imd_at1": ("Output where IMD reaches 1 %", "The device's output level, as the sine with the same peak, at which "
                     "IMD first rises through 1 %, refined between the steps either side where the sweep did so."),
    "card_trend_level": ("The level over time", "The level read at each reading: its change from the first to the last, "
                         "its highest less its lowest, and its largest jump between two readings in a row."),
    "card_trend_thdn": ("THD+N over time", "THD+N read at each reading against the tone, its highest and lowest and when "
                        "each was read."),
    "card_trend_balance": ("Balance", "The right input's level less the left's at each reading, at its largest. It is read "
                           "from the tone's own level where a tone plays."),
    "card_trend_freq": ("Frequency over time", "The mean frequency of the largest tone over the readings, and how far it "
                        "wandered, in parts per million."),
    "card_trend_dc": ("DC over time", "How far the DC at the analyzer's inputs moved over the readings. The inputs are "
                      "AC-coupled, so only a change shows."),
    "card_trend_stats": ("A statistic over the readings", "One figure of a quantity over every reading of the run, each "
                         "channel's own. Each reading is a row under Every reading."),
    "card_trend_glitch": ("Glitches", "Clicks and dropouts counted in every block read, not only those kept as readings."),
    "card_trend_points": ("Readings", "How many readings the run kept, over how long, and how far apart."),
    "card_dac_idle": ("Idle channel noise", "The DAC playing digital zero as dither alone, read through the CCIR-RMS "
                      "weighting in the band. Beside it the same on codes of exactly zero, where a DAC that mutes reads "
                      "lower."),
    "card_dac_mains": ("Mains hum on a DAC's output", "The mains and its multiples on the DAC's output while it plays "
                       "digital zero, each line a row under Every reading."),
    "card_dac_own": ("Above the analyzer's own", "How far the idle noise stands above the analyzer's own noise, from its "
                     "characterisation for these inputs. Under 9.5 dB part of what is read is the analyzer's."),
    "card_dac_ownnoise": ("The DAC's own noise", "The noise of the DAC's output with the signal's own dither taken out, at "
                          "digital zero and under a −60 dBFS tone."),
    "card_dac_diff": ("Difference-frequency distortion", "The products of 18 and 20 kHz near 2 kHz and its neighbours, "
                      "against the tones. Each product is a row under Every reading."),
    "card_dac_mod": ("Modulation distortion", "The sidebands of 41 Hz on 7.993 kHz, against the high tone. Each product is "
                     "a row under Every reading."),
    "card_dac_pairs": ("A pair's products", "Every product of the pair over the noise, summed against its tones. Each "
                       "product is a row under Every reading."),
    "card_dac_multi": ("Multitone on a DAC", "What lies between the multitone's tones against them, and the worst single "
                       "gap."),
    "card_dac_phase": ("Phase and delay", "The phase's largest departure from a straight line over the band, and how much "
                       "the group delay varies across it."),
    "card_dac_gain": ("Gain stability", "How far the DAC's gain moved over the run, the tone read again and again. Each "
                      "reading is a row under Every reading."),
    "card_dac_clock": ("The DAC's clock", "The DAC's sample clock against the analyzer's, in parts per million, how it "
                       "drifted, and how far the blocks' timing scatters about the fit."),
}
# each figure's (i), by its id or the code before a colon
CARD_TOPIC_OF = {
    "noise": "card_noise", "rms": "card_noise", "qpOther": "card_noise", "ownMargin": "card_noise_own", "hum": "card_hum",
    "largestLine": "card_hum_line", "a": "card_noise_weighted", "c": "card_noise_weighted", "unweighted": "card_noise_weighted",
    "itu468": "card_noise_weighted", "hiss": "card_noise_nohum", "density": "card_noise_density", "band": "card_noise_band",
    "oob": "card_oob", "snr": "card_snr", "snrRated": "card_snr", "blocksMax": "card_blocks", "blocksSd": "card_blocks",
    "offset": "card_offset", "imd": "card_imd", "d2": "card_imd_orders", "d3": "card_imd_orders", "higher": "card_imd_higher",
    "dimSeen": "card_imd", "am": "card_imd_amfm", "fm": "card_imd_amfm", "tone1": "card_imd_tones", "tone2": "card_imd_tones",
    "level": "card_imd_level", "even": "card_mt_orders", "odd": "card_mt_orders", "noiseWith": "card_mt_noise",
    "xtalk": "card_mt_xtalk", "flatMin": "card_mt_flat", "flatMax": "card_mt_flat", "npr": "card_npr",
    "worst": "card_imd_sweep", "best": "card_imd_sweep", "last": "card_imd_sweep", "at1pct": "card_imd_at1", "steps": "steps",
    "levelDrift": "card_trend_level", "levelSpan": "card_trend_level", "levelJump": "card_trend_level",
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
}


def card_topic(f: Dict[str, Any], m: str, dac: bool) -> Optional[str]:
    """A figure's (i): its own topic, by its id, the code before a colon, a statistic of readings over time by its kind."""
    fid = str(f["id"])
    if dac and fid.startswith("#"):
        return CARD_TOPIC_OF.get(fid.lstrip("#") + "#dac")
    base = re.sub(r"[:#].*$", "", fid)
    if m == "trend" and ":" in fid and base in ("level", "thdn", "hz", "dc"):
        return "card_trend_stats"
    if m == "imd" and fid == "imd" and (f.get("name") or "").startswith("TD+N"):
        return "card_mt"
    if m == "imd" and fid == "snr":
        return "card_mt_snr"
    return CARD_TOPIC_OF.get(fid) or CARD_TOPIC_OF.get(base)


def card_topics() -> Dict[str, Dict[str, Any]]:
    """Every card topic as app/ui/help.json holds it (a test holds the two the same), titled by its page so the Guide
    tells it from the page's own topic of the same name."""
    page = lambda k: ("Noise & hum" if k.startswith(("card_noise", "card_hum", "card_oob", "card_snr", "card_blocks", "card_offset"))
                      else "Intermodulation" if k.startswith(("card_imd", "card_mt", "card_npr"))
                      else "Readings over time" if k.startswith("card_trend") else
                      "Readings over time, DAC" if k in ("card_dac_gain", "card_dac_clock") else
                      "Intermodulation, DAC" if k in ("card_dac_diff", "card_dac_mod", "card_dac_pairs", "card_dac_multi", "card_dac_phase")
                      else "Noise & hum, DAC")       # noqa: E731
    return {k: {"title": f"{page(k)}: {t}", "paras": [p]} for k, (t, p) in CARD_TOPICS.items()}
