"""What a measurement page shows of a run, built from the run as it was kept: figures (cards, then every reading),
the stimuli they were read at, the checks with their verdicts and evidence, the grade against the limits and one
verdict line. The window draws Level & distortion from it alone, from either source (the analyzer's outputs, or a DAC
fed codes); the result itself is unchanged, and so is everything the API, the report and the CSV read.

The rule it is built to: no claim moves. A reading, its bound, its interval, its standing, a check's verdict and a
grade come out exactly as the program measured and worded them, only shorter: copied, never judged again; a bound and
an interval's ends rounded outward; L and R one figure only where every part of the two agrees; a qualification a
claim needs ("at most …, perhaps nothing", "relative to an unverified input") kept beside the value, whatever its
length (the eight-word rule is for editorial words, never a claim). Words come from fixed lists (STANDINGS,
VERDICTS); names from dac.names, never from a reading's label or a check's prose, which stay for the report and CSV.

`present(m, got, mode)`: got as Controller.results gives it ({results, verdict, own, ungraded, runId, created}),
mode "as measured" (the run's stored results, settings and verdict) or "analysed again" (under today's analysis
settings), said on the page. None for a page not built on it yet."""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Sequence

from dac import names as NM

from . import limits as LM
from dac import text as T

V = 1
PAGES = ("thd",)                                       # the pages the window draws from `present`
STANDINGS = ("verified", "measured", "between", "a bound", "below the noise", "limited by the analyzer",
             "limited by the test signal", "limited by the window", "not judged", "withheld", "clipped", "not measured")
# a check's word and its sign beside it, never a colour alone: "noted" for an after-run note that explains a figure
# and claims nothing either way (an analogue check's "ok" is never read as "confirmed")
VERDICTS = {"confirmed": "✓", "not shown": "○", "cannot tell": "?", "failed": "✗", "noted": "i", "not applicable": "–"}
MODES = ("as measured", "analysed again")
CLIPPED_WHY = "analyzer input clipped: not the device's figure"
# the tiles of a clipped run that are a dash (tiles.js CLIP_DASH: a test holds the two alike), and the figure each
# tile shows; on a clipped run these figures are dashed for that reason, the level, power and gain kept as bounds
CLIP_DASH_TILES = ("thd", "thdn", "thdn_made", "snr", "snr_measured", "harm_groups", "residual_levels", "sinad", "peaks",
                   "wideband", "oob", "match", "xtalk", "baseline", "noise", "noise_blocks", "weight", "hum_hiss",
                   "noise_bands", "hum", "snrnoise", "rated", "noise_density")
FIGURE_TILE = {"level": "level", "thd": "thd", "thdn": "thdn", "snr": "snr", "gain": "gain", "match": "match", "xtalk": "xtalk",
               "polarity": "polarity", "output": "drive", "sinad": "sinad", "enob": "sinad", "noiseLevel": "residual_levels",
               "thdnLevel": "residual_levels", "density:1000": "residual_levels", "asym": "peaks", "rmsWide": "wideband",
               "crest": "wideband", "peakV": "wideband", "peakPos": "peaks", "peakNeg": "peaks", "thdEven": "harm_groups",
               "thdOdd": "harm_groups", "thdGroup": "harm_groups", "snrMeasured": "snr_measured",
               "dynamicRange": "snr_measured", "noiseOff": "snr_measured"}


def clip_dashed(fid: str) -> bool:
    return FIGURE_TILE.get(fid) in CLIP_DASH_TILES
MINUS = "−"


def present(m: str, got: Dict[str, Any], mode: str = "as measured", limits: Optional[Dict[str, Any]] = None
            ) -> Optional[Dict[str, Any]]:
    res = (got or {}).get("results")
    if m not in PAGES or not isinstance(res, dict):
        return None
    dac = bool(res.get("generic") or res.get("dac"))
    out = _dac(res, got) if dac else _analogue(res, got)
    for f in out.get("figures") or []:                 # the tile the page has always drawn this figure in
        f["tile"] = ("dac_" + re.sub(r"[^A-Za-z0-9]", "_", f["id"])) if dac else FIGURE_TILE.get(f["id"])
    out.update(v=V, measurement=m, mode={"analysis": mode if mode in MODES else MODES[0], "runId": got.get("runId"),
                                         "created": got.get("created")})
    out["grade"] = _grade(got.get("verdict"), got.get("ungraded"), out, limits)
    out["stopped"] = res.get("stopped") or None
    out["line"], _ = _line(out)
    own = next((k for k in out.get("checks") or [] if k.get("family") == "own"), None)
    names = {x["id"]: x["name"] for x in out.get("stimuli") or []}
    for f in out.get("figures") or []:
        f["said"] = card_said(f, own.get("reason") if own else None, names.get(f.get("stimulus") or "", ""))
    return _public(out)


CARD_WORDS = 8
# a standing's reason on a card, in a few words; everything else the figure says is in its Detail
_CARD_REASON = {
    "verified": "clear of the analyzer's own", "limited by the analyzer": "within three times the analyzer's own",
    "limited by the test signal": "within three times the test signal's own", "a bound": "under the noise: an upper bound",
    "between": "near the analyzer's own: a range", "below the noise": "no harmonic above the noise",
    "clipped": "analyzer input clipped", "limited by the window": "the window's leakage limits it",
}


def card_said(f: Dict[str, Any], own_reason: Optional[str], stim_name: str) -> Dict[str, Any]:
    """What a card says beside its figures: its standing once ({standing} where both channels share it, else {per:
    {channel: standing}}), and its reason in at most CARD_WORDS words: the weaker channel's own where it is that short,
    else its standing's few words."""
    st = {c: (x or {}).get("standing") for c, x in (f.get("per") or {}).items()}
    words = [w for w in st.values() if w]
    one = words[0] if words and len(set(words)) == 1 and len(words) == len(st) else None
    weak = f.get("standing")
    why = str(f.get("why") or "")
    if weak == "clipped":
        reason = _CARD_REASON["clipped"]
    elif weak == "withheld":
        reason = "the stream broke" + (f" at {stim_name}" if stim_name else "")
    elif weak == "not judged":
        reason = "analyzer not characterised" if own_reason == "no-characterisation" else "no analyzer figure at this level"
    elif why and len(why.split()) <= CARD_WORDS and "; " not in why and why not in st.values():
        reason = why
    elif weak in _CARD_REASON:
        reason = _CARD_REASON[weak]
    elif weak == "not measured":
        reason = "not read"
    else:
        reason = ""
    if not one and len(set(words)) > 1 and reason and weak:
        # two channels that stand apart: the reason is the weaker channel's, and says which
        ch = next((c for c, w in st.items() if w == weak), None)
        if ch and ch not in ("LR",) and len(reason.split()) < CARD_WORDS:
            reason = f"{ch}: {reason}"
    return {"standing": one, "per": None if one or not words else st, "reason": reason}


# what the page prints names a standard, never its clause numbers, and no design reference: a citation is left out of
# the words, never a qualification a claim needs ("relative to an unverified input" stays whole)
_CITED = re.compile(r"\s*\((?:clauses? |section |design )?(?:\d+(?:\.\d+)*[a-z]?|\d+\.\d+(?:\.\d+)* item \d+)"
                    r"(?:[;,] (?:\d+\.\d+(?:\.\d+)*[a-z]?(?: item \d+)?))*\)|\s*\(SB [A-Z](?:\.\d+)*\)")
_CLAUSE = re.compile(r"\b(AES17|IEC 60268-3|BS\.468)((?:-\d+)?)\s\d+(?:\.\d+)+[a-z]?(?:(?:,| and) \d+(?:\.\d+)+[a-z]?)*")
# a clause number at the end of a bracket ("(it has not been characterised, 7.6)"), and one naming a thing ("the 6.7.3
# toggle"): left out, the words round it kept
_CITED_TAIL = re.compile(r",\s(?:clauses?\s)?\d+(?:\.\d+)+[a-z]?(?=\))")
_NAMED_BY = re.compile(r"(?:(?<='s )|(?<=the ))\d+\.\d+\.\d+[a-z]? (?=[a-z])")
# what a record keeps to find itself by, never printed: a reading's key beside its label, a header's file name
_RECORD_KEYS = re.compile(r"(?:(?<=^)|(?<=; ))(?:key|manifest): [^;]*(?:; |$)")
_KEEP = ("id", "family", "stimulus", "check", "affects", "measurement", "runId", "created", "source", "metric", "figure")


_DECIDED = re.compile(r"\s*\((?:design\s+)?(?:Decision|Appendix)\s+\d+[^)]*\)")
_CLAUSE_OF = re.compile(r"\bclauses?\s\d+(?:\.\d+)*[a-z]?(?:(?:,| and) \d+(?:\.\d+)*[a-z]?)*")
_CODE = re.compile(r"\b[KX]\d{1,2}\b\s*")


def public(text: str) -> str:
    """Words as the page prints them: a standard named without its clause numbers, no design reference in brackets,
    no check or procedure code."""
    t = _CLAUSE.sub(lambda m: m.group(1) + m.group(2), _CITED.sub("", _CITED_TAIL.sub("", _DECIDED.sub("", text))))
    return _CODE.sub("", _CLAUSE_OF.sub("the standard", _NAMED_BY.sub("", t)))


def _public(v: Any, key: str = "") -> Any:
    if isinstance(v, str):
        return v if key in _KEEP else public(v)
    if isinstance(v, dict):
        return {k: _public(x, k) for k, x in v.items()}
    if isinstance(v, list):
        return [_public(x, key) for x in v]
    return v


# -- small words -------------------------------------------------------------------------------------------------------

def _ok(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _m(v: float, dp: int) -> str:
    s = f"{float(v):.{dp}f}"
    if s.startswith("-") and float(s) == 0.0:        # a value that rounds to nothing has no sign (as the tiles print it)
        s = s[1:]
    return (MINUS + s[1:]) if s.startswith("-") else s


def _sg(v: float, dp: int) -> str:
    return ("+" if float(v) > 0 else "") + _m(v, dp)


def _outward(v: float, dp: int, up: bool) -> float:
    k = 10 ** dp
    return (math.ceil(v * k - 1e-9) if up else math.floor(v * k + 1e-9)) / k


def cell(value: Optional[float] = None, text: str = "—", unit: str = "", kind: str = "", bound: Optional[str] = None,
         interval: Optional[List[Optional[float]]] = None, standing: Optional[str] = None, why: str = "",
         alt: str = "", **extra: Any) -> Dict[str, Any]:
    """One channel's figure: its value and text, unit, how the window may restate it (kind), bound, interval and
    standing as three independent fields, the reason beside it, and a second form (alt: volts beside dBFS, the
    percentage beside dB)."""
    if standing is not None and standing not in STANDINGS:
        raise ValueError(f"a standing is one of {STANDINGS}, not {standing!r}")
    return dict({"value": value, "text": text, "unit": unit if value is not None or bound else "", "kind": kind,
                 "bound": bound, "interval": interval, "standing": standing, "why": why, "alt": alt}, **extra)


def _merge(per: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """L and R as one figure only when value, text, unit, bound, interval, standing, reason and second form all agree."""
    if set(per) == {"L", "R"}:
        a, b = per["L"], per["R"]
        if all(a.get(k) == b.get(k) for k in ("value", "text", "unit", "bound", "interval", "standing", "why", "alt", "kind",
                                              "vectorRange")):
            return {"LR": a}
    return per


def _rank(st: Optional[str]) -> int:
    order = ("withheld", "clipped", "not measured", "limited by the analyzer", "limited by the window",
             "limited by the test signal", "not judged", "below the noise", "a bound", "between", "measured", "verified")
    return order.index(st) if st in order else len(order)


def _figure(fid: str, name: str, per: Dict[str, Dict[str, Any]], card: bool, order: int, stimulus: Optional[str] = None,
            graded: bool = False) -> Dict[str, Any]:
    """A figure: the card's standing and reason are the weaker channel's (each channel's own in its cell). Its detail
    is not its own: the window shows the figure's tile, or its rows of the record (a DAC run's `record` by key)."""
    cells = [c for c in per.values() if c]
    # the weaker channel; between equals, the one that carries the range its own lies in
    weak = min(cells, key=lambda c: (_rank(c.get("standing")), not c.get("vectorRange"))) if cells else {}
    why = weak.get("why", "")
    tied = [(k, c) for k, c in per.items() if c and _rank(c.get("standing")) == _rank(weak.get("standing"))]
    if any(c.get("vectorRange") for _, c in tied) and len({c.get("why", "") for _, c in tied}) > 1:
        # two channels of one standing with ranges of their own: each channel's, never one for both
        why = "; ".join(f"{k}: {c.get('why', '')}" for k, c in tied if c.get("why"))
    return {"id": fid, "name": name, "card": card, "order": order, "stimulus": stimulus, "per": _merge(per),
            "standing": weak.get("standing"), "why": why, "graded": graded}


# -- the analogue source ------------------------------------------------------------------------------------------------

def _analogue(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    C = res.get("channels") or {}
    tone = res.get("tone") or {}
    played = (tone.get("channels") or res.get("channelsPlayed") or "LR") if tone else "LR"
    clipped = res.get("overloaded") is True
    own = got.get("own") or None
    weighted = res.get("weighting") not in (None, "None") or res.get("weightingUser") is True
    stim_id = "tone"
    hz = tone.get("hz") or res.get("fundamentalHz")
    stimuli = [{"id": stim_id, "name": (_hz(hz) + (f" at {_m(tone['dbv'], 1)} dBV" if _ok(tone.get("dbv")) else "")) if hz else "what came back",
                "level": {"value": tone.get("dbv"), "unit": "dBV"} if _ok(tone.get("dbv")) else None, "hz": hz, "default": True}]
    # (the spectrum draws the tone: the readings taken with the generator off or the tone 60 dB down are named so)
    figures: List[Dict[str, Any]] = []

    def idle(c: str) -> bool:
        return c not in played

    def dash(why: str, standing: str = "not measured") -> Dict[str, Any]:
        return cell(None, "—", why=why, standing=standing)

    def reason(x: Dict[str, Any], c: str, key: str) -> Optional[str]:
        """Why a channel has no figure of `key`, in today's words (tiles.js T.thd): not playing, no tone, …"""
        if idle(c) and x.get(key) is None:
            return "not playing"
        if res.get("toneless"):
            return "no tone in this signal"
        if res.get("notOneTone"):
            return "not one steady tone"
        if x.get("noSignal"):
            return "no signal found"
        if x.get(key) is None and x.get("harmonicsBeside"):
            return "a harmonic beside the tone’s skirt"
        if x.get(key) is None and x.get("harmonicsUnread"):
            return "the tone spreads too far: a smaller FFT reads it" if x.get("spreadCrowded") else "too few bins up: a larger FFT reads it"
        if x.get(key) is None and x.get("leakageOver"):
            return "the window leaks too much here"
        return None

    def leaked(x: Dict[str, Any], keys) -> str:
        """The window's leakage over the noise on these readings (the producer's leakLimited: readings and each, an older
        record's keys at its top), as its words; '' where none of them is limited."""
        lk = x.get("leakLimited")
        if not isinstance(lk, dict):
            return ""
        each = lk.get("each") or {}
        named = list(lk.get("readings") or each.keys() or [k for k in lk if k not in ("window", "toneHz", "leakDbc", "floorDbc", "per")])
        hit = [k for k in named if (k in keys if not callable(keys) else keys(k))]
        if not hit:
            return ""
        return "limited by the window: the tone leaks over the noise into the bins read"

    def own_standing(c: str) -> (Optional[str], str):
        """A THD+N's standing against the analyzer's own, the channel's own (never the other's), its margin in the
        reason; none where no baseline figure of this weighting exists (a weighted figure: no standing at all)."""
        if weighted or not own:
            return None, ""
        if own.get("weighted") or own.get("detector") not in (None, "RMS"):
            return None, ""
        x = (own.get("channels") or {}).get(c)
        if not x:
            return None, ""
        close = x.get("close", own.get("close"))
        same = x.get("same", own.get("same"))
        margin = f"{_m(x['above'], 1)} dB above the analyzer's own" if _ok(x.get("above")) else ""
        if same:
            return "limited by the analyzer", "can't be told from the analyzer's own: the device is at least this good"
        if close:
            return "limited by the analyzer", f"only {margin}: part of it is the analyzer's"
        return "measured", margin

    # Level
    per = {}
    for c in "LR":
        x = C.get(c) or {}
        if clipped and _ok(x.get("level")):
            per[c] = cell(x["level"], ">" + _m(_outward(x["level"], 3, False), 3), "dBV", "level", bound=">", standing="clipped",
                          why="at least: " + CLIPPED_WHY)
        elif _ok(x.get("level")):
            per[c] = cell(x["level"], _m(x["level"], 3), "dBV", "level", standing="measured")
        else:
            per[c] = dash(reason(x, c, "level") or "no reading")
    figures.append(_figure("level", "Level", per, True, 1, stim_id))

    # THD
    per = {}
    for c in "LR":
        x = C.get(c) or {}
        r = reason(x, c, "thd") if x.get("thd") is None else None
        if clipped:
            per[c] = dash(CLIPPED_WHY, "clipped")
        elif x.get("thd") is not None and _ok(x.get("thd")):
            per[c] = cell(x["thd"], _m(x["thd"], 1), "dB", "ratio", standing="measured", alt=_pct(x["thd"]))
        elif r:
            per[c] = dash(r)
        elif _ok(x.get("thdTop")) and x["thdTop"] < 2:
            per[c] = dash("no harmonic in the band")
        elif _ok(x.get("thdBound")):
            per[c] = cell(x["thdBound"], "<" + _m(_outward(x["thdBound"], 1, True), 1), "dB", "ratio", bound="<",
                          alt=_pct(_outward(x["thdBound"], 1, True), "<"),
                          standing="below the noise", why="no harmonic above the noise")
        else:
            per[c] = dash("no harmonic above the noise", "below the noise")
        lw = leaked(x, lambda k: str(k).startswith("H")) if per[c].get("value") is not None else ""
        if lw and per[c].get("standing") == "measured":
            per[c].update(standing="limited by the window", why=lw)
    figures.append(_figure("thd", "THD", per, True, 2, stim_id))

    # THD+N
    per = {}
    for c in "LR":
        x = C.get(c) or {}
        r = reason(x, c, "thdn") if x.get("thdn") is None else None
        if clipped:
            per[c] = dash(CLIPPED_WHY, "clipped")
        elif _ok(x.get("thdn")):
            st, why = own_standing(c)
            lw = leaked(x, ("thdn",))
            if lw and st in (None, "measured"):
                st, why = "limited by the window", lw
            per[c] = cell(x["thdn"], _m(x["thdn"], 1), "dB", "ratio", standing=st or "measured", why=why, alt=_pct(x["thdn"]))
        else:
            per[c] = dash(r or "no reading")
    # a notch that departs from the one stated: said beside the figure, its words whole
    for c in "LR":
        w = str((C.get(c) or {}).get("notchWords") or "")
        if per.get(c) and per[c].get("value") is not None and "departs" in w:
            per[c]["why"] = "; ".join(x for x in (per[c].get("why"), w) if x)
    # what it is mostly made of, in the card's reason line where no standing needs that line ("94 % noise")
    for c in "LR":
        d = (C.get(c) or {}).get("made")
        if per.get(c) and per[c].get("value") is not None and not per[c].get("why") and isinstance(d, dict) and d.get("most"):
            names = MADE_COARSE if d.get("humCoarse") or d.get("humOther") else MADE
            share = (d.get("share") or {}).get(d["most"])
            if _ok(share) and d["most"] in names:
                per[c]["why"] = f"{_made_pct(share)} % {names[d['most']]}"
    figures.append(_figure("thdn", "THD+N", per, True, 3, stim_id, graded=True))

    # SNR
    per = {}
    for c in "LR":
        x = C.get(c) or {}
        if clipped:
            per[c] = dash(CLIPPED_WHY, "clipped")
        elif _ok(x.get("snr")):
            per[c] = cell(x["snr"], _m(x["snr"], 1), "dB", "db", standing="measured")
        else:
            per[c] = dash(reason(x, c, "snr") or "no reading")
    figures.append(_figure("snr", "SNR", per, True, 4, stim_id))

    # Gain and phase
    per = {}
    for c in "LR":
        x = C.get(c) or {}
        if not tone or idle(c) or not _ok(x.get("gain")):
            per[c] = dash("not playing" if tone and idle(c) else "no reading")
        elif clipped:
            per[c] = cell(x["gain"], ">" + _sg(_outward(x["gain"], 3, False), 3), "dB", "db", bound=">", standing="clipped",
                          why="at least: " + CLIPPED_WHY, alt=f"{_sg(x['phase'], 2)}°" if _ok(x.get("phase")) else "")
        else:
            ph = f"{_sg(x['phase'], 2)}°" if _ok(x.get("phase")) else ""
            per[c] = cell(x["gain"], _sg(x["gain"], 3), "dB", "db", standing="measured", alt=ph)
    figures.append(_figure("gain", "Gain", per, True, 5, stim_id))

    # Channel match: R−L, its own sign convention said
    mt = res.get("match")
    per = {"R−L": dash(CLIPPED_WHY, "clipped")} if clipped else {"R−L": cell(mt["db"], _sg(mt["db"], 3), "dB", "db", standing="measured",
                       alt=f"{_sg(mt['deg'], 3)}°" if _ok(mt.get("deg")) else "", sign="right less left")
           if isinstance(mt, dict) and _ok(mt.get("db")) else dash("needs both channels playing")}
    figures.append(_figure("match", "Channel match", per, True, 6, stim_id))

    # Crosstalk: driven → heard, never reversed
    xt = res.get("crosstalk")
    per = {}
    for d, k, fl, dp in (("L→R", "LR", "floorLR", "dpLR"), ("R→L", "RL", "floorRL", "dpRL")):
        if clipped:
            per[d] = dash(CLIPPED_WHY, "clipped")
        elif not isinstance(xt, dict):
            per[d] = dash("not measured live" if res.get("live") else "not measured")
        elif _ok(xt.get(k)):
            per[d] = cell(xt[k], _m(xt[k], int(xt.get(dp)) if _ok(xt.get(dp)) else 1), "dB", "db", standing="measured")
        elif _ok(xt.get(fl)):
            per[d] = cell(xt[fl], "<" + _m(_outward(xt[fl], 0, True), 0), "dB", "db", bound="<", standing="below the noise",
                          why="below the listening input’s noise")
        else:
            per[d] = dash("not measured")
    figures.append(_figure("xtalk", "Crosstalk", per, True, 7, stim_id))

    # Polarity: one tone can't tell an inversion from a half-cycle delay: said beside it
    if tone and any((C.get(c) or {}).get("polarity") for c in "LR"):
        words = {"same": "normal", "inverted": "inverted", "unclear": "unclear"}
        per = {}
        for c in "LR":
            x = C.get(c) or {}
            p = x.get("polarity")
            if not p:
                per[c] = dash("not playing" if idle(c) else "no reading")
                continue
            q = "" if p == "same" else ("assumes the device adds no delay of its own" + (f" (half a cycle at {_hz(hz)} is "
                                                                                       f"{_secs(1 / (2 * hz))})" if hz else ""))
            per[c] = cell(None, words.get(p, p), kind="word", standing="measured", why=q,
                          alt=f"phase {_sg(x['phase'], 1)}°" if _ok(x.get("phase")) else "", word=words.get(p, p))
        figures.append(_figure("polarity", "Polarity", per, True, 8, stim_id))

    # the rest: in "All readings"
    rest = [("sinad", "SINAD", "sinad", "db", 1), ("enob", "ENOB", "enob", "bits", 2),
            ("noiseLevel", "Noise, at the analyzer's inputs", "noiseLevel", "dbv", 1),
            ("thdnLevel", "THD+N as a level, at the analyzer's inputs", "thdnLevel", "dbv", 1), ("asym", "The two peaks", "asym", "db", 2),
            ("rmsWide", "Wideband level, at the analyzer's inputs", "rmsWide", "dbv", 2), ("crest", "Crest factor", "crest", "db", 2),
            ("thdEven", "Even harmonics", "thdEven", "ratio", 1), ("thdOdd", "Odd harmonics", "thdOdd", "ratio", 1),
            ("thdGroup", "Harmonic group", "thdGroup", "ratio", 1),
            ("snrMeasured", "SNR, measured with the generator off", "snrMeasured", "db", 1),
            ("dynamicRange", "Dynamic range, the tone 60 dB down", "dynamicRange", "db", 1)]
    below = ("thdEven", "thdOdd", "thdGroup")             # none read: every harmonic of the group under the noise
    for i, (fid, name, key, kind, dp) in enumerate(rest):
        if not any(key in (C.get(c) or {}) for c in "LR"):
            continue                                      # a reading this run did not make (generator off, ...)
        per = {}
        for c in "LR":
            x = C.get(c) or {}
            if clipped and clip_dashed(fid):
                per[c] = dash(CLIPPED_WHY, "clipped")
            elif _ok(x.get(key)):
                unit = {"level": "dBV", "dbv": "dBV", "bits": "bits"}.get(kind, "dB")
                per[c] = cell(x[key], (_sg if fid == "asym" else _m)(x[key], dp), unit, kind, standing="measured")
            elif fid in below and key in x and _ok(x.get("thd") if x.get("thd") is not None else x.get("thdBound")):
                per[c] = dash("below the noise", "below the noise")
            else:
                per[c] = dash(reason(x, c, key) or "no reading")
        sid = None if fid in ("snrMeasured", "dynamicRange") else stim_id      # its signal in its name
        figures.append(_figure(fid, name, per, False, 20 + i, sid))
    # the noise's density at 1 kHz, printed no finer than it is known (tiles.js QA.density)
    if any(((C.get(c) or {}).get("density") or {}).get("at", {}).get("1000") is not None for c in "LR"):
        per = {}
        for c in "LR":
            dn = (C.get(c) or {}).get("density") or {}
            v = (dn.get("at") or {}).get("1000")
            per[c] = (dash(CLIPPED_WHY, "clipped") if clipped else
                      cell(float(v), _density(float(v), (dn.get("atHw") or {}).get("1000")), "nV/√Hz", "density", standing="measured")
                      if _ok(v) else dash(reason(C.get(c) or {}, c, "density") or "no reading"))
            lw = leaked(C.get(c) or {}, ("density:1000",))
            if lw and per[c].get("standing") == "measured":
                per[c].update(standing="limited by the window", why=lw)
        figures.append(_figure("density:1000", "Noise density at 1 kHz", per, False, 40, stim_id))
    if tone and (res.get("drive") or res.get("loadOhms")):
        per = {}
        for c in "LR":
            x = C.get(c) or {}
            on = c in played
            if not on or not x:
                per[c] = dash("not playing")
            elif res.get("loadOhms") and _ok(x.get("watts")):
                per[c] = cell(x["watts"], (">" if clipped else "") + T.num(x["watts"], "W", toward=T.TOWARD.get(">") if clipped else None),
                              "", "watts", standing="clipped" if clipped else "measured",
                              bound=">" if clipped else None, why=("at least: " + CLIPPED_WHY) if clipped else "")
            elif _ok(x.get("volts")):
                per[c] = cell(x["volts"], (">" if clipped else "") + T.num(x["volts"], "V", toward=T.TOWARD.get(">") if clipped else None),
                              "", "volts", standing="clipped" if clipped else "measured",
                              bound=">" if clipped else None, why=("at least: " + CLIPPED_WHY) if clipped else "")
            else:
                per[c] = dash("no reading")
        figures.insert(1, _figure("output", "Output power" if res.get("loadOhms") else "Output level", per, True, 1.5, stim_id))

    checks = [_analogue_check(i, c) for i, c in enumerate(res.get("checks") or [])]
    for k in checks:                                   # the figures it bears on, as its producer named them
        k["bears"] = [f["id"] for f in figures if f["id"] in k["affects"]]
    missing = [{"id": f["id"], "name": f["name"], "why": _one_why(f)} for f in figures if f["card"] and all(
        (x or {}).get("value") is None and (x or {}).get("standing") == "not measured" for x in f["per"].values())]
    return {"source": "analogue", "stimuli": stimuli, "views": _analogue_views(res), "figures": figures,
            "missing": missing, "checks": checks}


def _hz(f: Optional[float]) -> str:
    if not _ok(f):
        return ""
    f = float(f)
    return (T.num(f / 1000, "kHz") if f >= 1000 else T.num(f, "Hz"))


def _secs(s: float) -> str:
    return T.num(s * 1e6, "µs") if s < 1e-3 else T.num(s * 1e3, "ms")


def _plain(x: float, n: int) -> str:
    """x to n significant figures, fixed point (the window's QA.plain)."""
    if x == 0:
        return f"{0:.{max(0, n - 1)}f}"
    return f"{x:.{min(100, max(0, n - 1 - math.floor(math.log10(abs(x)))))}f}"


MADE = {"thd": "distortion", "hum": "hum", "noise": "noise"}          # tiles.js MADE, MADE_COARSE
MADE_COARSE = {"thd": "distortion", "humNoise": "hum and noise"}


def _made_pct(x: float) -> str:
    return "100" if x >= 0.995 else "<1" if x < 0.005 else f"{100 * x:.0f}"


def _density(v: float, hw: Optional[float]) -> str:
    """A noise density no finer than it is known (tiles.js QA.density, readings.density_text)."""
    if v == 0:
        return _m(0, 0)
    e = math.ceil(math.log10(hw / 10) - 1e-9) if _ok(hw) and hw > 0 else math.floor(math.log10(abs(v))) - 2
    st = 10.0 ** e
    return _m(math.floor(v / st + 0.5) * st, max(0, -e))


def _pct(db: Optional[float], bound: str = "") -> str:
    """A ratio in dB as a percentage, as the window's tiles print it (QA.pct); a bound with its sign, rounded outward."""
    if not _ok(db):
        return ""
    p = 100 * 10 ** (float(db) / 20)
    up = bound.strip() == "<"
    dn = bound.strip() == ">"
    if p < 0.001:
        n = max(0, 1 - math.floor(math.log10(abs(p))))      # two significant figures, as QA.plain(p, 2)
    else:
        n = 5 if p < 0.01 else 4 if p < 1 else 2
    if up or dn:                                           # a bound rounded outward after the conversion, never inward
        k = 10 ** n
        p = (math.ceil(p * k - 1e-9) if up else math.floor(p * k + 1e-9)) / k
    return bound + f"{p:.{n}f}" + " %"


def _analogue_views(res: Dict[str, Any]) -> List[Dict[str, Any]]:
    g = res.get("graph") or {}
    names = {"spectrum": "Spectrum", "bands": "Bands", "waveform": "Waveform", "transfer": "Transfer", "envelope": "Envelope",
             "spectrogram": "Spectrogram"}
    return [{"id": k, "name": n, "stimuli": ["tone"], "trace": "full" if g.get(k) else "none"} for k, n in names.items()]


# the analogue after-run checks: a check made before checks carried their own (an older run) keeps its words and level,
# and is never read as confirmed: ok is "noted", warn "cannot tell", bad "failed"
_LEVEL_WORD = {"ok": "noted", "warn": "cannot tell", "bad": "failed"}


def _analogue_check(i: int, c: Dict[str, Any]) -> Dict[str, Any]:
    cid = c.get("id")
    verdict = c.get("outcome") if c.get("outcome") in VERDICTS else _LEVEL_WORD.get(c.get("level"), "cannot tell")
    affects = list(c.get("affects") or [])
    fam, name, guards = NM.ANALOGUE.get(cid) or NM.ANALOGUE_UNNAMED
    d = NM.describe(fam, verdict, c.get("reason"))
    return dict({"id": cid or f"check{i + 1}", "family": fam, "name": name, "guards": guards, "verdict": verdict,
                 "symbol": VERDICTS[verdict], "channel": c.get("channel"), "affects": affects,
                 "material": c.get("level") == "bad" or verdict == "failed"
                             or (c.get("level") == "warn" and (bool(affects) or cid is None)),
                 "severity": c.get("level"), "coverage": f"channel {c['channel']}" if c.get("channel") else "the whole run",
                 "scope": "channel" if c.get("channel") else "run", "part": None, "stimulus": None,
                 "why": "", "evidence": {"head": [], "rows": [], "words": c.get("text") or ""}, "kept": cid is not None},
                **_said(d))


def _said(d: Dict[str, Any]) -> Dict[str, Any]:
    """A check's result as the window says it (dac.names.describe): its label, mark and word, its words for a cell, and
    why, what it means and what to do."""
    return {"label": d["label"], "mark": d["mark"], "labelWord": d["word"], "cell": d["cell"], "whyWords": d["why"],
            "means": d["means"], "do": d["do"], "reason": d["reason"]}


# -- the DAC source -----------------------------------------------------------------------------------------------------

# the figures a DAC's Level & distortion shows on cards, in order: its headline keys first (dacanalyse HEADLINES), then
# polarity; every other reading of the page's own procedures is in "All readings"
_DAC_PROCS = ("aes17.thdn", "aes17.dynamic_range", "aes17.gain_matching", "aes17.polarity", "spectra.x1_spectra",
              "spectra.x2_figures", "spectra.x3_variants", "spectra.x13_folding", "lowlevel.x23_repeat")
_DAC_CARDS = ("thdn", "dynamicRange", "enob", "gainMatching", "polarityTwoTone")


def _dac(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    from . import dacviews as DV
    d = res.get("dac") or {}
    record = d.get("record") or {}
    levels = DV._Levels(res)
    tests = record.get("testLevels") or {}
    l1 = d.get("l1Dbfs")
    stimuli = _dac_stimuli(tests, l1, record)
    results = d.get("results") or []
    by_key: Dict[str, List[Dict[str, Any]]] = {}
    order: List[str] = []
    for p in results:
        if p.get("procedure") not in _DAC_PROCS:
            continue
        for r in p.get("readings") or []:
            k = r.get("key")
            if k not in by_key:
                by_key[k] = []
                order.append(k)
            if not any((x.get("channel") or "") == (r.get("channel") or "") for x in by_key[k]):
                by_key[k].append(dict(r, procedure=p.get("procedure"), _parts=_part_names((p.get("record") or {}).get("parts"))))
    headline = list(d.get("headline") or [])
    cards = [k for k in headline] + [k for k in _DAC_CARDS if k not in headline and k in by_key]
    figures = []
    named0 = {x["id"]: x["name"] for x in stimuli}
    unverified = any((p.get("record") or {}).get("polarityRelativeToUnverifiedInput") for p in results)
    for i, k in enumerate(cards + [k for k in order if k not in cards]):
        rs = [r for r in by_key.get(k) or [] if (r.get("channel") or "") in ("L", "R", "")]
        per = {}
        if not rs:
            # a figure kept only in channels (an older run): its value and bound from channels and channelBounds
            for c in "LR":
                v = ((res.get("channels") or {}).get(c) or {}).get(k)
                b = ((d.get("channelBounds") or {}).get(c) or {}).get(k)
                unit = _unit_of(results, k)
                if not _ok(v):
                    per[c] = cell(None, "—", why="not read on this channel", standing="not measured")
                elif unit is None:
                    per[c] = cell(None, "—", why="the result gave this figure without its unit", standing="not measured")
                else:
                    per[c] = cell(float(v), (f"{b} " if b in ("<", ">") else "") + T.num(float(v), unit, toward=T.TOWARD.get(b)), unit,
                                  bound=b if b in ("<", ">") else None, standing="a bound" if b in ("<", ">") else None,
                                  why="a bound" if b in ("<", ">") else "")
        else:
            for r in rs:
                c = r.get("channel") or ""
                per[c or "LR"] = _dac_cell(r, levels, unverified)
        stim = _dac_stimulus_of(rs[0] if rs else {"key": k}, tests, l1)
        if stim is None and k.startswith("repeat:"):            # a repeat: the stimulus of the figure it repeats
            base = next((f for f in figures if f["id"] == k.split(":")[1]), None)
            stim = base["stimulus"] if base else None
        name = NM.reading_name(k)
        if k in ("polarityTwoTone", "polarityBurst"):
            name = "Polarity" if k in cards else {"polarityTwoTone": "Polarity, two tones", "polarityBurst": "Polarity, burst"}[k]
        f = _figure(k, name, per, k in cards, i + 1, stim)
        # its detail: its rows of the record, procedure by procedure, as every reading prints them, notes and all
        f["record"] = [{"title": _section_title(DV._procedure_title(str(p.get("procedure") or ""))),
                        "rows": [[_by_name(str(x), named0) for x in row] for row in DV._rows_of(rk, levels)],
                        "notes": [_by_name(str(x), named0) for x in DV._notes_of(rk)]}
                       for p in results for rk in [[r for r in p.get("readings") or [] if r.get("key") == k]] if rk]
        figures.append(f)
    checks = _dac_checks(res)
    shown = {f["id"]: f.get("stimulus") for f in figures if f["card"]}
    names = {x["id"]: x["name"] for x in stimuli}
    for k in checks:
        hit = [a for a in k["affects"] if a in shown or a == "*"]
        at = [a for a in hit if a == "*" or shown.get(a) is None or k.get("part") in (None, shown.get(a))
              or k.get("stimulus") in (None, names.get(shown.get(a)))]
        k["material"] = k["material"] or k["verdict"] == "failed" or (k["verdict"] == "cannot tell" and bool(at))
        # the figures it bears on, as its producer scoped it: its quantity and its part (Detail says it there only)
        k["bears"] = [f["id"] for f in figures if (f["id"] in k["affects"] or "*" in k["affects"])
                      and (k.get("part") is None or f.get("stimulus") is None or k["part"] == f["stimulus"])]
        if k["material"] and at and at != ["*"]:
            k["why"] = "bears on " + ", ".join(NM.reading_name(a) for a in at if a != "*")
    named = dict({str(p.get("procedure")): _section_title(DV._procedure_title(str(p.get("procedure") or "")))
                  for p in results if p.get("procedure")}, **{x["id"]: x["name"] for x in stimuli})
    for k in checks:
        ev = k.get("evidence") or {}
        if ev.get("words"):                        # a procedure named by its display name, never its code
            ev = k["evidence"] = dict(ev, words=_by_name(str(ev["words"]), {c: n for c, n in named.items() if "." in c}))
        if ev.get("rows"):                         # a copy: the run's own record is never touched
            k["evidence"] = dict(ev, rows=[[_by_name(x, named) if isinstance(x, str) else x for x in r] for r in ev["rows"]])
    missing = [{"id": f["id"], "name": f["name"], "why": _one_why(f)} for f in figures if f["card"] and all(
        (x or {}).get("value") is None and (x or {}).get("text") in ("—", "") for x in f["per"].values())]
    record = []
    for sec in DV.report_section(res):
        title = _section_title(sec.get("title") or "")
        record.append({"title": title,
                       "rows": [[_RECORD_KEYS.sub("", _by_name(str(x), named)) for x in row] for row in sec.get("rows") or []],
                       "notes": [_by_name(str(x), named) for x in sec.get("notes") or []]})
    return {"source": "dac", "stimuli": stimuli, "views": _dac_views(res, stimuli, (got or {}).get("display")), "figures": figures, "missing": missing,
            "checks": checks, "record": record, "tones": _tones(results, tests, l1, levels, unverified)}


TONE_QUANTITIES = ("thdn",) + tuple(f"h{n}" for n in range(2, 11))


def _tones(results: Sequence[Dict[str, Any]], tests: Dict[str, Any], l1: Optional[float], levels: Any,
           unverified: bool) -> Dict[str, Dict[str, Any]]:
    """Each part's recorded THD+N and harmonics, as the run read them at that part: {part: {quantity: {name,
    procedure, per: {channel: cell}}}}, the page's own procedures first, then any other that read it there (an
    analyzer's own check's THD+N at −60 dBFS); a channel's first reading kept. What the graph says of a tone and its
    markers look up here, and nowhere else."""
    from . import dacviews as DV
    out: Dict[str, Dict[str, Any]] = {}
    order = sorted(results, key=lambda p: 0 if p.get("procedure") in _DAC_PROCS else 1)
    for p in order:
        parts = _part_names((p.get("record") or {}).get("parts"))
        for r in p.get("readings") or []:
            key = str(r.get("key") or "")
            q = _figure_key(key.split(":")[0])
            if q not in TONE_QUANTITIES:
                continue
            part = _dac_stimulus_of(dict(r, procedure=p.get("procedure"), _parts=parts), tests, l1)
            if part is None:
                continue
            got = out.setdefault(part, {}).setdefault(q, {"name": NM.reading_name(q), "procedure": DV._procedure_title(str(p.get("procedure") or "")),
                                                          "per": {}})
            c = r.get("channel") or "LR"
            if c not in got["per"] and (got["procedure"] == DV._procedure_title(str(p.get("procedure") or ""))):
                got["per"][c] = _dac_cell(r, levels, unverified)
    return out


def _section_title(title: str) -> str:
    """A report section's title as the page names it: a check's or a procedure's code put as its plain name."""
    fam, plain = NM.family(title)
    if fam is not None:
        return plain
    t = re.sub(r"^[KX]\d+\s+", "", title).strip() or title
    return t[:1].upper() + t[1:]


def _part_names(parts: Any) -> List[str]:
    """The parts a procedure's record says it read: a map's keys, or a list's names (an older record)."""
    if isinstance(parts, dict):
        return list(parts)
    if isinstance(parts, list):
        return [str(p.get("name")) for p in parts if isinstance(p, dict) and p.get("name")]
    return []


def _unit_of(results: Sequence[Dict[str, Any]], key: str) -> Optional[str]:
    for p in results:
        for r in p.get("readings") or []:
            if r.get("key") == key and r.get("unit") is not None:
                return str(r["unit"])
    return None


def dac_stimuli(res: Dict[str, Any]) -> List[Dict[str, Any]]:
    """A digital run's stimuli, as its page names them (the tones, levels and pairs it played)."""
    d = (res or {}).get("dac") or {}
    record = d.get("record") or {}
    return _dac_stimuli(record.get("testLevels") or {}, d.get("l1Dbfs"), record)


def _dac_stimuli(tests: Dict[str, Any], l1: Optional[float], record: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Each part played, by its real level: {id (private), name, level, re, hz, default}; the default the tone 1 dB
    below the maximum usable level (L1)."""
    out = []
    sig = record.get("signals") or {}
    for part, t in tests.items():
        lvl = (t or {}).get("level")
        spec = ((sig.get(part) or {}).get("spec")) or {}
        fmt = spec.get("fmt") or "pcm"
        kind = spec.get("kind")
        what = "" if kind in (None, "sine") else ", " + str(kind).replace("-", " ").replace("_", " ")
        ref = (t or {}).get("reference") or "L1"
        out.append({"id": part, "name": NM.level_name(lvl, fmt) + what, "kind": kind,
                    "level": None if lvl is None else {"value": float(lvl), "unit": "dB SA-CD" if fmt == "dsd" else "dBFS"},
                    "re": None if (t or {}).get("levelRe") is None else {"value": float(t["levelRe"]), "unit": "dB re " + ref,
                                                                           "reference": ref},
                    "hz": spec.get("freq"), "default": False, "belowL1": False})
    out.sort(key=lambda s: -(s["level"]["value"] if s["level"] else -1e9))
    best = next((s for s in out if s["re"] and s["re"]["reference"] == "L1" and abs(s["re"]["value"] + 1.0) < 1e-6), None)
    if best:
        best["belowL1"] = True                             # 1 dB below the maximum usable level: said so on the page
    best = best or next((s for s in out if s.get("kind") in (None, "sine")), None) or (out[0] if out else None)
    if best:
        best["default"] = True
    return out


def _dac_stimulus_of(r: Dict[str, Any], tests: Dict[str, Any], l1: Optional[float]) -> Optional[str]:
    """The part a reading was read at: its own stimulus (a run made since readings carry it), else by the codes of
    its key and its procedure's parts (an older run), else None: the figure is kept, its stimulus not named."""
    st = r.get("stimulus")
    if isinstance(st, dict) and st.get("part"):
        return st["part"]
    key = str(r.get("key") or "")
    if NM.KEY_PART.get(key) in tests:
        return NM.KEY_PART[key]
    if ":" in key:
        code = NM.code_in(key.split(":", 1)[1], tests)
        if code:
            return code
    last = key.split(":")[-1] if ":" in key and not key.startswith(NM.COUNTED) else None
    try:
        want = float(last) if last is not None else None
    except ValueError:
        want = None
    if want is not None:
        for p, t in tests.items():
            if (t or {}).get("levelRe") is not None and abs(float(t["levelRe"]) - want) < 1e-6:
                return p
    parts = [p for p in (r.get("_parts") or []) if p in tests]
    if len(parts) == 1:
        return parts[0]
    if r.get("procedure") in NM.HIGHEST_UNSUFFIXED and parts and ":" not in key:
        def lvl(p):                                  # a part at 0 dBFS is the loudest, not one with no level
            x = (tests.get(p) or {}).get("level")
            return float(x) if _ok(x) else -1e9
        return max(parts, key=lvl)
    return None


PCT_KEYS = ("thdn", "thd")


def _dac_cell(r: Dict[str, Any], levels: Any, unverified: bool) -> Dict[str, Any]:
    """A DAC reading's figure: its value, bound, interval and standing copied as they are; its text as the report's
    cell has it (each bound and interval end rounded outward); its volts beside a dBFS level; its standing's words
    (with "at most …, perhaps nothing" where the interval has no lower end) beside the value."""
    from . import dacviews as DV
    from dac.meas import aes17 as A17
    v = r.get("value")
    if v is None or not _ok(v):
        why = str(r.get("reason") or "the reading came without its reason")
        st = "withheld" if why.startswith("withheld") else "not measured"
        return cell(None, "—", why=why, standing=st)
    unit = str(r.get("unit") or "")
    b = r.get("bound") if r.get("bound") in ("<", ">") else None
    word = A17.reading_word(r)
    std = (r.get("standing") or {}).get("word")
    standing = {"interval": "between", "bound": "a bound", None: None}.get(std, std)
    iv = r.get("interval")
    why = DV._standing_words(r) or ""
    if word is not None:
        q = "relative to an unverified input" if unverified else ""
        return cell(float(v), word, "", "word", standing=standing or ("not judged" if unverified else None),
                    why="; ".join(x for x in (q, why) if x), word=word, degrees=float(v))
    text = (f"{b} " if b else "") + (T.num(float(v), unit, toward=T.TOWARD.get(b)) if not b else T.bound(b, float(v), unit).split(" ", 1)[1])
    vv = levels.volts(float(v), unit, str(r.get("channel") or ""), T.TOWARD.get(b)) if unit in DV.LEVEL_UNITS else None
    alt = ((f"{b} " if b else "") + vv) if vv else ""
    if not alt and unit == "dB" and str(r.get("key") or "").split(":")[0] in PCT_KEYS:     # THD and THD+N: % beside dB
        alt = _pct(_outward(float(v), 2, b == "<") if b else float(v), f"{b} " if b else "")
    # the range beside a verified harmonic, as the reading carries it: a field of its own, never the interval
    vr = r.get("vectorRange")
    ok_vr = isinstance(vr, (list, tuple)) and len(vr) > 1 and _ok(vr[1])
    extra = {"vectorRange": [float(vr[0]) if _ok(vr[0]) else None, float(vr[1])]} if ok_vr else {}
    # the interval or range a figure lies in, as its standing's words say it, to stand beside the figure on a card
    span = why.split("; ", 1)[1] if "; " in why else why if standing == "between" else ""
    return cell(float(v), text, unit, "dac", bound=b, interval=[None if iv[0] is None else float(iv[0]), None if iv[1] is None else float(iv[1])] if iv else None,
                standing=standing if standing in STANDINGS else (standing and "not judged"), why=why, alt=alt, span=span, **extra)


REDUCED = "remainder floor and fitted lines"
REDUCED_WHY = "the raw capture was not kept: what the run kept is drawn, the floor left after the fitted tones and each tone as a stem"


def _dac_views(res: Dict[str, Any], stimuli: List[Dict[str, Any]], display: Optional[Dict[str, Any]] = None
               ) -> List[Dict[str, Any]]:
    """The graph's views and, for each, what it holds of each stimulus: "full" where the spectrum can be drawn from
    the raw capture (display, by part: a display product), "reduced" where only what the run kept is there (the
    remainder floor and fitted lines, from its views or, older, its procedures' series), "none" for a stimulus with no
    trace kept. The views of an older run's own names (spectrum-near, spectrum-log) are the one spectrum zoomed or on a
    log axis: they are not views of their own here."""
    views = ((res.get("graph") or {}).get("views")) or {}
    procs = (res.get("dac") or {}).get("results") or []
    shown = ((display or {}).get("spectrum")) or {}
    names = {"spectrum": "Spectrum", "density": "Density", "checks": "Checks", "methods": "Methods", "clock": "Clock"}
    out = []
    for vid, name in names.items():
        own = [vid] + (["spectrum-near", "spectrum-log"] if vid == "spectrum" else [])
        keys = [s.get("key") or "" for v in own for s in (views.get(v) or {}).get("series") or []]
        if not keys:
            keys = [s.get("key") or "" for p in procs for s in p.get("series") or [] if s.get("view") in own]
        kept = [s["id"] for s in stimuli if any(f":{s['id']}:" in k or k.endswith(f":{s['id']}") for k in keys)]
        per_stim = vid in ("spectrum", "density")
        if per_stim:
            per = {s["id"]: ("full" if vid == "spectrum" and shown.get(s["id"]) else "reduced" if s["id"] in kept else "none")
                   for s in stimuli}
            have = [k for k, v in per.items() if v != "none"]
            trace = "full" if any(v == "full" for v in per.values()) else "reduced" if have else "none"
        else:
            per, have, trace = None, None, ("reduced" if keys else "none")
        if keys or have or vid == "spectrum":
            out.append({"id": vid, "name": name, "trace": trace, "stimuli": have, "per": per,
                        "reduced": REDUCED if trace == "reduced" or (per and "reduced" in per.values()) else None})
            if vid == "spectrum" and kept:                 # what the run kept, always to be drawn under its own name
                out.append({"id": "kept", "name": "Remainder floor and fitted lines", "trace": "reduced", "stimuli": kept,
                            "per": {s["id"]: ("reduced" if s["id"] in kept else "none") for s in stimuli}, "reduced": REDUCED})
    return out


def _one_why(f: Dict[str, Any]) -> str:
    """A figure's reason in one: the channels' own where they agree, else each named."""
    ws = [(c, (x or {}).get("why") or "") for c, x in f["per"].items()]
    if len({w for _, w in ws}) == 1:
        return ws[0][1]
    return "; ".join(f"{c}: {w}" for c, w in ws if w)


def _by_name(text: str, named: Dict[str, str]) -> str:
    """A record's name with each part's code put as the stimulus it played ("t1 one range up": "−1 dBFS one range up")."""
    for code in sorted(named, key=len, reverse=True):
        text = re.sub(r"(?<![\w-])" + re.escape(code) + r"(?![\w-])", named[code], text)
    return text


def _figure_key(key: str) -> str:
    """The figure a check's own reading of it stands for: "k1Thdn:t0" is THD+N's ("thdn"), "k1H2:t0" H2's."""
    code = key.split(":")[0]
    m = re.fullmatch(r"k\d+([A-Z]\w*)", code)
    return (m.group(1)[0].lower() + m.group(1)[1:]) if m else code


# an older run's warnings, kept before they carried an id: each read by its words as the check it is
_OLD_RUN_WARNINGS = (
    (re.compile(r"^(?P<label>.+?)(?: \((?P<ch>[LR])\))? is (?P<st>limited by the analyzer|limited by the test signal): "
                r"(?P<value>.*?)\.?$", re.S), "reading.limited"),
    (re.compile(r"^The DAC may mute on"), "dac.mute"),
    (re.compile(r"^\d+ readings? shown as a dash by the clock's gate"), "clock.gate"),
    (re.compile(r"^Not built yet, shown as dashes"), "not.built"),
    (re.compile(r"^The (?:description|signal|capture) of part "), "part.unreadable"),
    (re.compile(r"^A slip in the stream"), "stream.slip"),
    (re.compile(r"^The block check(?: \(7\.3\))? flagged the record"), "stream.glitch"),
    (re.compile(r"^The procedure \S+ failed"), "procedure.failed"),
)
SHORT_WORDS = NM.SHORT_WORDS
said_words = NM.said_words


def _old_warning(c: Dict[str, Any]) -> Optional[str]:
    if c.get("id"):
        return c["id"]
    for rx, cid in _OLD_RUN_WARNINGS:
        if rx.search(str(c.get("text") or "")):
            return cid
    return None


def _dac_checks(res: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every check the producer made, once: each procedure's own (a path check is not listed again from the run's
    list of paths), with its word, reason and scope as the producer gave them, what the window says of it
    (dac.names.describe), its evidence as rows where the run kept them; then every check of the run's own list that
    is not a copy of one of those (a slip, a glitch, a procedure that failed, the clock's gate, the readings limited
    by the analyzer, an older run's warnings), each a member of the family its id names."""
    from dac import text as W
    d = res.get("dac") or {}
    tests = (d.get("record") or {}).get("testLevels") or {}
    sig = (d.get("record") or {}).get("signals") or {}

    def stim_of(part: Optional[str]) -> Optional[str]:
        if part not in tests:
            return None
        return NM.level_name((tests[part] or {}).get("level"), ((sig.get(part) or {}).get("spec") or {}).get("fmt"))

    out = []
    seen = set()
    copies = set()                                 # the run's list repeats each procedure's check in these words
    for p in d.get("results") or []:
        for k in p.get("checks") or []:
            name = k.get("name")
            n = str(name or "")
            copies.add(W.minus(f"{n[:1].upper() + n[1:]} {k.get('word')}: {k.get('detail')}"))
            if (p.get("procedure"), name) in seen:
                continue
            seen.add((p.get("procedure"), name))
            ev = k.get("evidence") or {}
            fam, plain = (ev.get("family"), ev.get("name")) if ev and ev.get("family") else NM.family(name)
            word = k.get("word") if k.get("word") in VERDICTS else "cannot tell"
            part = ev.get("part") if ev else None
            part = part or NM.code_in(name, tests)
            stim = (ev.get("stimulus") or {}).get("name") if ev else None
            stim = stim or stim_of(part)
            # a check of one quantity of several at a stimulus ("two methods (THD+N, t60)"): the quantity in its name
            what = [x.strip() for x in re.findall(r"\(([^)]*)\)", str(name))[:1] for x in x.split(",")
                    if x.strip() and NM.code_in(x.strip(), tests) is None and x.strip() not in tests]
            if what and fam in ("methods",):
                plain = f"{plain}: {what[0]}"
            channel = None
            if fam == "known" and what and what[0] in ("L", "R"):
                channel = what[0]
            aff = NM.AFFECTS.get(fam, {})
            f = k.get("figures") if isinstance(k.get("figures"), dict) else {}
            affects = list(aff.get("keys") or ([] if not aff.get("all") else ["*"]))
            if aff.get("standings"):
                # a check of the figures' standing: it bears on every figure it names
                affects += [x for x in dict.fromkeys(_figure_key(str(s).split("|")[0]) for s in (f.get("standings") or {}))
                            if x not in affects]
            reasons = k.get("reasons") if isinstance(k.get("reasons"), dict) else {}
            if fam == "continuity":
                rows = {"head": NM.CONTINUITY_HEAD, "rows": NM.continuity_rows(f, reasons)}
            elif fam == "own":
                rows = {"head": ["Reading", "Channel", "Standing", "Why"],
                        "rows": [r + [NM.REASONS.get(reasons.get(key), {}).get("cell", "") if reasons else ""]
                                 for key, r in NM.own_rows(f) if (f.get("standings") or {}).get(key) != "verified"]}
            else:
                rows = ev.get("rows") if ev else None
            words = str(k.get("detail") or "")
            if fam == "continuity" and rows and rows.get("rows") and word == "failed":
                words = ""                         # each record's finding is its row: never said again above them
            item = {"id": f"{p.get('procedure')}#{len(out)}", "family": fam, "name": plain, "guards": NM.guards(fam),
                    "scope": "channel" if channel else NM.scope(fam) if not (NM.scope(fam) == "tone" and part is None) else "run",
                    "verdict": word, "symbol": VERDICTS[word], "stimulus": stim, "part": part, "channel": channel,
                    "coverage": stim or (f"channel {channel}" if channel else "the whole run"),
                    "affects": affects, "standings": bool(aff.get("standings")), "material": False, "severity": word,
                    "why": "", "evidence": _evidence(rows, words, word, k.get("reason")), "kept": bool(ev) or bool(words),
                    "reasons": reasons, "count": _count(fam, f, reasons)}
            item.update(_said(NM.describe(fam, word, k.get("reason"))))
            if fam == "continuity" and reasons:
                item["at"] = [x for x in dict.fromkeys(NM.code_in(r, tests) for r, v in reasons.items()
                                                       if v == ("slip" if word == "failed" else v)) if x]
            out.append(item)
    for i, c in enumerate(res.get("checks") or []):
        text = str(c.get("text") or "")
        cid = _old_warning(c)
        if cid is None and W.minus(text) in copies:
            continue                               # a procedure's check, already listed as its producer gave it
        if cid is None and NM.family(text)[0] is not None:
            continue                               # a procedure's check in an older run's words
        word = c.get("outcome") if c.get("outcome") in VERDICTS else _LEVEL_WORD.get(c.get("level"), "cannot tell")
        fam = NM.RUN_CHECKS.get(cid)
        plain = NM.FAMILIES[fam][0] if fam in NM.FAMILIES else NM.UNKNOWN_CHECK
        part = c.get("part") or NM.code_in(text, tests)
        stim = stim_of(part)
        reason = c.get("reason") or NM.RUN_REASONS.get(cid)
        rows = None
        if cid == "reading.limited":
            m = _OLD_RUN_WARNINGS[0][0].search(text)
            st = m.group("st") if m else ""
            reason = reason or ("analyzer-limited" if st == "limited by the analyzer" else "signal-limited" if st else None)
            label = NM.reading_name(str(c["reading"])) if c.get("reading") else (m.group("label") if m else text)
            rows = {"head": ["Reading", "Channel", "Standing", "Figure"],
                    "rows": [[label, c.get("channel") or (m.group("ch") if m and m.group("ch") else ""), st or "",
                              m.group("value") if m else ""]]}
        item = {"id": f"{cid or 'check'}:{i}", "family": fam or cid, "name": plain, "guards": NM.guards(fam),
                "scope": "run", "verdict": word, "symbol": VERDICTS[word], "stimulus": stim, "part": part, "channel": None,
                "coverage": stim or "the whole run", "affects": list(c.get("affects") or []), "standings": False,
                "material": c.get("level") == "bad" or word == "failed" or (c.get("level") == "warn" and not c.get("id")),
                "severity": c.get("level") or word, "why": "", "kept": True, "reasons": {}, "count": None,
                "evidence": _evidence(rows, text, word, reason)}
        item.update(_said(NM.describe(fam, word, reason)))
        out.append(item)
    return out


def _evidence(rows: Optional[Dict[str, Any]], words: str, word: str, reason: Optional[str]) -> Dict[str, Any]:
    """A check's evidence: its rows where the run kept them; its words where short (a sentence with counts, as a run
    made now keeps them); a long stored text (a run kept before) only where no rows say it, behind a control."""
    have = bool(rows and rows.get("rows"))
    out = {"head": list(rows.get("head") or []) if have else [], "rows": list(rows.get("rows") or []) if have else []}
    w = said_words(words)
    listed = len(re.findall(r"; |, ", w)) >= 3
    if len(w) <= SHORT_WORDS or (not listed and len(w) <= 3 * SHORT_WORDS and not have):
        out["words"] = w                           # a sentence or two, not a list: said as it is
    elif not have:
        out["stored"] = w                          # never printed as a paragraph: behind a control, in a bounded box
    if not have and not w:
        out["notKept"] = "not kept in this run's record"
    return out


def _count(fam: Optional[str], f: Dict[str, Any], reasons: Dict[str, str]) -> Optional[Dict[str, int]]:
    """How many members a check judged and how many fell short ({of, short}), where it has members a person counts:
    the analyzer's own margin's figures, continuity's records."""
    from collections import Counter
    common = ("slip" if "slip" in reasons.values() else Counter(reasons.values()).most_common(1)[0][0]) if reasons else None
    if fam == "own" and isinstance(f.get("standings"), dict):
        st = f["standings"]
        n = sum(1 for v in reasons.values() if v == common) if reasons else sum(1 for v in st.values() if v != "verified")
        return {"of": len(st), "short": n, "what": "readings"}
    if fam == "continuity" and isinstance(f.get("parts"), dict):
        return {"of": len(f["parts"]), "short": sum(1 for v in reasons.values() if v == common) if reasons else 0, "what": "records"}
    return None


# -- the grade, the verdict line ------------------------------------------------------------------------------------------

_METRIC_FIGURE = {"THD+N": "thdn", "THD": "thd", "SNR": "snr", "Level": "level", "Gain": "gain"}


def _grade(v: Optional[Dict[str, Any]], ungraded: Optional[Dict[str, Any]], out: Dict[str, Any],
           limits: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The grade as the grader gave it: its own metric and the figure it was of (the chip goes on that figure only),
    the channels it graded and those it couldn't (partial), marginal, the rules beyond it, and the reasons a limit
    graded nothing. None where nothing was graded and no limit stood."""
    if not v and not ungraded:
        return None
    if not v:
        return {"state": "ungraded", "metric": None, "figure": None, "channels": {}, "why": " ".join(str(x) for x in (ungraded or {}).values())}
    unsure = v.get("unsure") or {}
    rules, curve = v.get("more") or [], v.get("curve")
    # the page's own limit apart from the limits on other readings and the curve (limits.grade folds them into pass and
    # perChannel, and keeps the own limit's in `own`): the chip on the figure says the own limit's state only
    own = v.get("own") if "own" in v else v.get("pass")
    if own is None:
        state = None
    elif own is False:
        state = "fail"
    elif unsure:
        state = "partial"
    elif v.get("marginal") and not rules:
        state = "marginal"
    else:
        state = "pass"
    overall = "fail" if v.get("pass") is False else "marginal" if v.get("marginal") else "pass"
    fig = _METRIC_FIGURE.get(str(v.get("metric") or "")) if own is not None else None
    if fig and not any(f["id"] == fig for f in out.get("figures") or []):
        fig = None
    per = (v.get("ownPerChannel") if "ownPerChannel" in v else (v.get("perChannel") if not rules and not curve else None)) or {}
    return {"state": state or overall, "own": state, "overall": overall, "metric": v.get("metric"), "figure": fig,
            "limit": v.get("limit"), "qualifier": v.get("qualifier"),
            "channels": per, "unsure": unsure, "atLeast": bool(v.get("atLeast")),
            # in force as the window shows a verdict: graded with limits on (limits.in_force: an older verdict by the
            # limits it was graded with, today's where they stand unchanged) and the limits on now
            "inForce": LM.in_force(v, limits) and (limits is None or bool(limits.get("on", True))),
            "rules": [{"name": x.get("label") or x.get("reading"), "state": x.get("state"), "channels": x.get("passes")}
                      for x in v.get("more") or []],
            "curve": None if not v.get("curve") else {"pass": v["curve"].get("pass")},
            "why": " ".join(str(x) for x in unsure.values()) if state == "partial" else ""}


WEAKEST = ("failed", "cannot tell", "not shown", "noted", "confirmed", "not applicable")
# the labels from the most to the least that needs the person: a row's label is its weakest member's or cell's
LABEL_ORDER = ("failed", "unrecorded", "missing", "unusable", "inconclusive", "limited", "signal", "noted", "confirmed", "none")
# the reasons that come of the analyzer's characterisation: one notice says them, with the way to the Analyzer page
CHARACTERISATION = ("no-characterisation", "no-own-figure", "no-loopback")
NOTICE_MAX = 160
_NOTHING_TO_DO = re.compile(r"^Nothing (?:to do|for this run)")


def _worst_of(items: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    return min(items, key=lambda k: (LABEL_ORDER.index(k.get("label") or "unrecorded"), WEAKEST.index(k["verdict"])))


def _where(parts: Sequence[str], names: Dict[str, str]) -> str:
    """Where a check fell short: " at 0 dBFS", " at 0 and −1 dBFS"... never more than two named: " at 3 tones"."""
    ps = [p for p in dict.fromkeys(parts) if p]
    if not ps:
        return ""
    if len(ps) == 1:
        return " at " + names.get(ps[0], ps[0])
    if len(ps) == 2:
        a, b = names.get(ps[0], ps[0]), names.get(ps[1], ps[1])
        return f" at {a} and {b}"
    return f" at {len(ps)} tones"


def check_rows(checks: List[Dict[str, Any]], stimuli: Sequence[Dict[str, Any]] = ()) -> Dict[str, Any]:
    """The checks as the page tables them, a row a check (by its plain name): the checks of the whole run (or of a
    channel), each with its result, what it means and its evidence; and those made tone by tone as a matrix, a row a
    check and a column a tone, each cell the result there. A run with one tone (every analogue run) is one flat table.
    Counts are of rows, by label; a row's label is its weakest member's."""
    # a column a tone, the sines by level first, then the other signals named by what they are ("polarity two tone")
    names = {s["id"]: (s["name"] if s.get("kind") in (None, "sine") or ", " not in s["name"] else s["name"].split(", ", 1)[1])
             for s in stimuli}
    order = [s["id"] for s in stimuli if s.get("kind") in (None, "sine")] + [s["id"] for s in stimuli if s.get("kind") not in (None, "sine")]
    run_rows: Dict[str, Dict[str, Any]] = {}
    tone_rows: Dict[str, Dict[str, Any]] = {}
    for k in checks:
        tone = k.get("scope") == "tone" and k.get("part")
        book = tone_rows if tone else run_rows
        r = book.get(k["name"])
        if r is None:
            r = book[k["name"]] = {"id": k["id"], "name": k["name"], "family": k.get("family"), "guards": k.get("guards") or "",
                                   "scope": "tone" if tone else k.get("scope") or "run", "members": [], "cells": {} if tone else None,
                                   "affects": [], "material": False, "at": [], "count": None}
        r["members"].append(k["id"])
        r["material"] = r["material"] or bool(k.get("material"))
        r["affects"] += [a for a in k.get("affects") or [] if a not in r["affects"]]
        if k.get("count"):
            r["count"] = k["count"]
        if tone:
            old = r["cells"].get(k["part"])
            if old is None or _worst_of([old, k]) is k:
                r["cells"][k["part"]] = k
        if k["label"] not in ("confirmed", "noted", "none"):
            r["at"] += [p for p in (k.get("at") or ([k["part"]] if k.get("part") else [])) if p not in r["at"]]
    columns = [p for p in order if any(p in (r["cells"] or {}) for r in tone_rows.values())]
    columns += sorted({p for r in tone_rows.values() for p in r["cells"] if p not in columns})
    flat = len(columns) <= 1
    every = {k["id"]: k for k in checks}

    def finish(r: Dict[str, Any]) -> Dict[str, Any]:
        ms = [every[i] for i in r["members"]]
        w = _worst_of(ms)
        r.update({k: w[k] for k in ("label", "mark", "labelWord", "cell", "whyWords", "means", "do", "reason", "verdict")})
        r["symbol"] = VERDICTS[r["verdict"]]
        r["where"] = _where([p for p in r["at"] if p in names] or [], names)
        heads = [tuple((m.get("evidence") or {}).get("head") or []) for m in ms]
        if r["cells"] is None or flat:
            # its evidence: the members' rows as one table where they share a head, else each member's in turn
            ev = {"head": list(heads[0]) if heads and heads[0] else [], "rows": [], "words": [], "stored": [], "members": []}
            if len(set(heads)) == 1 and heads[0]:
                for m in ms:
                    ev["rows"] += (m.get("evidence") or {}).get("rows") or []
            else:
                ev["members"] = [m["id"] for m in ms]
            for m in ms if not ev["members"] else ():   # (each member says its own words under its own result)
                e = m.get("evidence") or {}
                if e.get("words") and e["words"] not in ev["words"]:
                    ev["words"].append(e["words"])
                if e.get("stored"):
                    ev["stored"].append(e["stored"])
            r["evidence"] = ev
        if r["cells"] is not None:
            r["cells"] = {p: {"id": c["id"], "label": c["label"], "mark": c["mark"], "labelWord": c["labelWord"],
                              "cell": c["cell"], "whyWords": c["whyWords"], "means": c["means"], "do": c["do"],
                              "verdict": c["verdict"], "stimulus": c.get("stimulus")}
                          for p, c in r["cells"].items()}
        return r
    rows_run = [finish(r) for r in run_rows.values()]
    rows_tone = [finish(r) for r in tone_rows.values()]
    if flat:
        rows_run += rows_tone
        rows_tone = []
    # what needs the person first: failed before every other label, the rest in the order the producers made them
    rows_run.sort(key=lambda r: 0 if r["label"] == "failed" else 1)
    rows_tone.sort(key=lambda r: 0 if r["label"] == "failed" else 1)
    counts: Dict[str, int] = {}
    for r in rows_run + rows_tone:
        counts[r["labelWord"]] = counts.get(r["labelWord"], 0) + 1
    return {"run": rows_run, "tone": rows_tone, "columns": [{"id": p, "name": names.get(p, p)} for p in columns],
            "flat": flat, "counts": counts}


def _notices(table: Dict[str, Any], checks: List[Dict[str, Any]], figures: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One notice per cause, most severe first: a failed check (each), the analyzer's characterisation (whatever
    checks it kept from judging), and each other reason that bears on a card's figure and has something to do. Each
    a sentence of at most NOTICE_MAX characters, the consequence and what to do, the checks' rows it opens, an action
    where the program has one; never a check's own words, never a list."""
    rows = table["run"] + table["tone"]
    out: List[Dict[str, Any]] = []
    for r in rows:
        if r["label"] == "failed":
            means = (r["means"] or "").rstrip(".")
            text = f"{r['name']} failed{r['where']}: {means[:1].lower() + means[1:]}. {r['do']}"
            out.append({"id": "failed:" + r["name"], "level": "bad", "cause": "failed", "text": text, "rows": [r["id"]],
                        "action": None})
    every = {k["id"]: k for k in checks}
    char = [k for k in checks if k.get("reason") in CHARACTERISATION or any(
        v in CHARACTERISATION for v in (k.get("reasons") or {}).values())]
    if char:
        own = next((k for k in char if k.get("family") == "own"), None)
        if own is not None and own.get("reason") == "no-characterisation":
            text = "No reading is judged: the analyzer was not characterised for this run."
        else:
            n = sum(1 for v in ((own or {}).get("reasons") or {}).values() if v in CHARACTERISATION) if own else 0
            text = ((f"{n} readings are not judged: " if n else "Some readings are not judged: ")
                    + "the analyzer's characterisation does not reach them.")
        hit = [r["id"] for r in rows if any(m in {k["id"] for k in char} for m in r["members"])]
        out.append({"id": "characterisation", "level": "warn", "cause": "characterisation", "text": text, "rows": hit,
                    "action": "characterise", "noCharacterisation": own is not None and own.get("reason") == "no-characterisation"})
    by_reason: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        if r["label"] in ("failed", "confirmed", "noted", "none") or not r["material"]:
            continue
        members = [every[i] for i in r["members"] if i in every]
        for m in members:
            code = m.get("reason")
            if not code or code in CHARACTERISATION or m["label"] in ("confirmed", "noted", "none"):
                continue
            rs = NM.REASONS.get(code)
            if not rs or _NOTHING_TO_DO.match(rs["do"]):
                continue
            n = by_reason.setdefault(code, {"rows": [], "parts": []})
            if r["id"] not in n["rows"]:
                n["rows"].append(r["id"])
            if m.get("part"):
                n["parts"].append(m["part"])
    # checks that bear on a figure on show and were kept without their reason (a run kept before reasons were
    # recorded, or an older producer's warning): one notice, its rows the way to their stored words
    unrec = [r for r in rows if r["material"] and r["label"] == "unrecorded"]
    if unrec:
        text = (f"{unrec[0]['name']} bears on these readings; its reason was not recorded, its evidence keeps what the run said."
                if len(unrec) == 1 else
                f"{len(unrec)} checks bear on these readings; their reasons were not recorded, their evidence keeps what the run said.")
        out.append({"id": "unrecorded", "level": "warn", "cause": "unrecorded", "text": text, "rows": [r["id"] for r in unrec],
                    "action": None})
    names = {c["id"]: c["name"] for c in table["columns"]}
    for code, n in by_reason.items():
        rs = NM.REASONS[code]
        means = rs["means"].rstrip(".")
        text = f"{rs['cell'][:1].upper() + rs['cell'][1:]}{_where(n['parts'], names)}: {means[:1].lower() + means[1:]}. {rs['do']}"
        out.append({"id": "reason:" + code, "level": "warn", "cause": code, "text": text, "rows": n["rows"], "action": None})
    for x in out:
        if len(x["text"]) > NOTICE_MAX:                # never cut a claim: said shorter, the rest in its rows
            x["text"] = x["text"].split(": ")[0] + ". " + (x["text"].rsplit(". ", 1)[-1] if ". " in x["text"] else "")
    covered = {i for x in out for i in x["rows"]}
    for r in rows:
        r["notice"] = r["id"] in covered
    return out


def _flags(table: Dict[str, Any], notices: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The run's flag: its worst first (a failed check), then its first reservation; each in a few words."""
    out = []
    failed = [x for x in notices if x["level"] == "bad"]
    rows = {r["id"]: r for r in table["run"] + table["tone"]}
    if failed:
        r = rows.get(failed[0]["rows"][0]) if failed[0]["rows"] else None
        out.append({"level": "bad", "mark": "✗", "text": f"{r['name']} failed{r['where']}" if r else failed[0]["text"],
                    "more": len(failed) - 1})
    warn = [x for x in notices if x["level"] != "bad"]
    if warn:
        x = warn[0]
        if x["cause"] == "unrecorded":
            text = f"{len(x['rows'])} check{'s' if len(x['rows']) != 1 else ''} kept without a reason"
        elif x["cause"] == "characterisation":
            m = re.match(r"(\d+) readings are not judged", x["text"])
            text = f"{m.group(1)} readings not judged" if m else "readings not judged against the analyzer"
        else:
            text = NM.REASONS.get(x["cause"], {}).get("cell", x["cause"]) + (rows[x["rows"][0]]["where"] if x["rows"] and x["rows"][0] in rows else "")
        out.append({"level": "warn", "mark": "!", "text": text, "more": len(warn) - 1})
    return out


def _line(out: Dict[str, Any]) -> (Dict[str, Any], List[Dict[str, Any]]):
    """The page's checks as it tables and counts them, its notices and its flag; and the one line under them: the
    counts by label, the limits' grade (PASS and FAIL are the limits' alone)."""
    table = check_rows(out.get("checks") or [], out.get("stimuli") or [])
    out["checkTable"] = table
    out["notices"] = _notices(table, out.get("checks") or [], out.get("figures") or [])
    out["flags"] = _flags(table, out["notices"])
    rows = table["run"] + table["tone"]
    counts = table["counts"]
    said = " · ".join(f"{n} {w}" for w, n in sorted(counts.items(), key=lambda t: [NM.LABELS[x][1] for x in LABEL_ORDER].index(t[0])))
    g = out.get("grade") or {}
    limit = ""
    if g.get("inForce"):
        # every limit that failed, by name: the page's own, a limit on another reading, the curve
        failed_limits = ([g.get("metric")] if g.get("own") == "fail" else []) + \
            [r.get("name") for r in g.get("rules") or [] if r.get("state") == "fail"] + \
            (["the limit curve" + ("" if (g.get("curve") or {}).get("pass") is False else ", not read in full")]
             if g.get("curve") and (g.get("curve") or {}).get("pass") is not True else [])
        if failed_limits:
            limit = f" · limit FAIL: {', '.join(str(x) for x in failed_limits)}"
        elif g.get("own") == "partial":
            limit = f" · limit PASS on some channels only: {g.get('metric')}"
    stopped = out.get("stopped")
    failed = [r for r in rows if r["label"] == "failed"]
    if stopped:
        line = {"level": "warn", "head": "Stopped before its end", "text": f"{stopped} · {said}" + limit}
    elif failed:
        line = {"level": "bad", "head": f"{len(failed)} check{'s' if len(failed) > 1 else ''} failed", "text": said + limit}
    elif not rows:
        line = {"level": "bad" if limit else "warn", "head": "No checks made", "text": "nothing was checked after this run" + limit}
    elif out["notices"] or any(r["material"] and r["label"] not in ("confirmed", "noted", "none") for r in rows):
        line = {"level": "warn", "head": "Read with a reservation", "text": said + limit}
    else:
        line = {"level": "bad" if limit else "ok", "head": "Measured cleanly" if not limit else "Measured cleanly, but",
                "text": said + limit}
    return line, out["notices"]
