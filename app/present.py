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
from typing import Any, Dict, List, Optional, Sequence

from dac import names as NM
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
MINUS = "−"


def present(m: str, got: Dict[str, Any], mode: str = "as measured") -> Optional[Dict[str, Any]]:
    res = (got or {}).get("results")
    if m not in PAGES or not isinstance(res, dict):
        return None
    out = _dac(res, got) if (res.get("generic") or res.get("dac")) else _analogue(res, got)
    out.update(v=V, measurement=m, mode={"analysis": mode if mode in MODES else MODES[0], "runId": got.get("runId"),
                                         "created": got.get("created")})
    out["grade"] = _grade(got.get("verdict"), got.get("ungraded"), out)
    out["line"], out["problems"] = _line(out)
    return out


# -- small words -------------------------------------------------------------------------------------------------------

def _ok(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _m(v: float, dp: int) -> str:
    s = f"{float(v):.{dp}f}"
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
        if all(a.get(k) == b.get(k) for k in ("value", "text", "unit", "bound", "interval", "standing", "why", "alt", "kind")):
            return {"LR": a}
    return per


def _rank(st: Optional[str]) -> int:
    order = ("withheld", "clipped", "not measured", "limited by the analyzer", "limited by the window",
             "limited by the test signal", "not judged", "below the noise", "a bound", "between", "measured", "verified")
    return order.index(st) if st in order else len(order)


def _figure(fid: str, name: str, per: Dict[str, Dict[str, Any]], card: bool, order: int, stimulus: Optional[str] = None,
            detail: Optional[List[Dict[str, Any]]] = None, graded: bool = False, unit_word: str = "") -> Dict[str, Any]:
    """A figure: the card's standing and reason are the weaker channel's (each channel's own in its cell)."""
    cells = [c for c in per.values() if c]
    weak = min(cells, key=lambda c: _rank(c.get("standing"))) if cells else {}
    return {"id": fid, "name": name, "card": card, "order": order, "stimulus": stimulus, "per": _merge(per),
            "standing": weak.get("standing"), "why": weak.get("why", ""), "detail": detail or [], "graded": graded}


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

    def own_standing(c: str) -> (Optional[str], str):
        """A THD+N's standing against the analyzer's own, the channel's own (never the other's), its margin in the
        reason; none where no baseline figure of this weighting exists (a weighted figure: no standing at all)."""
        if weighted or not own:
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
        elif _ok(x.get("thdBound")):
            per[c] = cell(x["thdBound"], "<" + _m(_outward(x["thdBound"], 1, True), 1), "dB", "ratio", bound="<",
                          standing="below the noise", why="no harmonic above the noise")
        else:
            per[c] = dash("no harmonic above the noise", "below the noise")
    figures.append(_figure("thd", "THD", per, True, 2, stim_id, detail=_harm_detail(res)))

    # THD+N
    per = {}
    for c in "LR":
        x = C.get(c) or {}
        r = reason(x, c, "thdn") if x.get("thdn") is None else None
        if clipped:
            per[c] = dash(CLIPPED_WHY, "clipped")
        elif _ok(x.get("thdn")):
            st, why = own_standing(c)
            leak = "thdn" in (x.get("leakLimited") or {}) if isinstance(x.get("leakLimited"), dict) else False
            if leak and st in (None, "measured"):
                st, why = "limited by the window", "the window's leakage is over the noise here"
            per[c] = cell(x["thdn"], _m(x["thdn"], 1), "dB", "ratio", standing=st or "measured", why=why, alt=_pct(x["thdn"]))
        else:
            per[c] = dash(r or "no reading")
    figures.append(_figure("thdn", "THD+N", per, True, 3, stim_id, graded=True, detail=_thdn_detail(res, own)))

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
                          why="at least: " + CLIPPED_WHY)
        else:
            ph = f"{_sg(x['phase'], 2)}°" if _ok(x.get("phase")) else ""
            per[c] = cell(x["gain"], _sg(x["gain"], 3), "dB", "db", standing="measured", alt=ph)
    figures.append(_figure("gain", "Gain", per, True, 5, stim_id))

    # Channel match: R−L, its own sign convention said
    mt = res.get("match")
    per = {"R−L": cell(mt["db"], _sg(mt["db"], 3), "dB", "db", standing="measured",
                       alt=f"{_sg(mt['deg'], 3)}°" if _ok(mt.get("deg")) else "", sign="right less left")
           if isinstance(mt, dict) and _ok(mt.get("db")) else dash("needs both channels playing")}
    figures.append(_figure("match", "Channel match", per, True, 6, stim_id))

    # Crosstalk: driven → heard, never reversed
    xt = res.get("crosstalk")
    per = {}
    for d, k, fl, dp in (("L→R", "LR", "floorLR", "dpLR"), ("R→L", "RL", "floorRL", "dpRL")):
        if not isinstance(xt, dict):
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
    rest = [("sinad", "SINAD", "sinad", "db", 1), ("enob", "ENOB", "enob", "bits", 2), ("noiseLevel", "Noise", "noiseLevel", "level", 1),
            ("thdnLevel", "THD+N as a level", "thdnLevel", "level", 1), ("asym", "The two peaks", "asym", "db", 2),
            ("rmsWide", "Wideband level", "rmsWide", "level", 2), ("crest", "Crest factor", "crest", "db", 2)]
    for i, (fid, name, key, kind, dp) in enumerate(rest):
        per = {}
        for c in "LR":
            x = C.get(c) or {}
            if clipped and fid not in ("asym",):
                per[c] = dash(CLIPPED_WHY, "clipped")
            elif _ok(x.get(key)):
                unit = {"level": "dBV", "bits": "bits"}.get(kind, "dB")
                per[c] = cell(x[key], (_sg if fid == "asym" else _m)(x[key], dp), unit, kind, standing="measured")
            else:
                per[c] = dash(reason(x, c, key) or "no reading")
        figures.append(_figure(fid, name, per, False, 20 + i, stim_id))
    if tone and (res.get("drive") or res.get("loadOhms")):
        per = {}
        for c in "LR":
            x = C.get(c) or {}
            on = c in played
            if not on or not x:
                per[c] = dash("not playing")
            elif res.get("loadOhms") and _ok(x.get("watts")):
                per[c] = cell(x["watts"], T.num(x["watts"], "W"), "", "watts", standing="clipped" if clipped else "measured",
                              bound=">" if clipped else None, why=("at least: " + CLIPPED_WHY) if clipped else "")
            elif _ok(x.get("volts")):
                per[c] = cell(x["volts"], T.num(x["volts"], "V"), "", "volts", standing="clipped" if clipped else "measured",
                              bound=">" if clipped else None, why=("at least: " + CLIPPED_WHY) if clipped else "")
            else:
                per[c] = dash("no reading")
        figures.insert(1, _figure("output", "Output power" if res.get("loadOhms") else "Output level", per, False, 9, stim_id))

    checks = [_analogue_check(i, c) for i, c in enumerate(res.get("checks") or [])]
    missing = [{"id": f["id"], "name": f["name"]} for f in figures if f["card"] and all(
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


def _pct(db: Optional[float]) -> str:
    if not _ok(db):
        return ""
    p = 100 * 10 ** (float(db) / 20)
    t = (f"{p:.5f}" if p < 0.01 else f"{p:.4f}" if p < 1 else f"{p:.2f}")
    return t + " %"


def _harm_detail(res: Dict[str, Any]) -> List[Dict[str, Any]]:
    """THD's detail: how many harmonics it counts, even, odd and the group, each channel."""
    C = res.get("channels") or {}
    rows = []
    for c in "LR":
        x = C.get(c) or {}
        if not x:
            continue
        ev, od = x.get("thdEven"), x.get("thdOdd")
        rows.append({"what": "Even / odd harmonics", "channel": c,
                     "value": f"{'—' if ev is None else _m(ev, 1)} / {'—' if od is None else _m(od, 1)} dB",
                     "note": "both below the noise" if ev is None and od is None else ""})
        if _ok(x.get("thdTop")):
            rows.append({"what": "Harmonics counted", "channel": c, "value": f"H2 to H{int(x['thdTop'])}", "note": ""})
    return rows


def _thdn_detail(res: Dict[str, Any], own: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rows = []
    b = res.get("band")
    if b:
        rows.append({"what": "Band", "channel": "", "value": f"{_hz(b[0])} – {_hz(b[1])}", "note": ""})
    w = res.get("weighting")
    if w and w != "None" or res.get("weightingUser"):
        rows.append({"what": "Weighting", "channel": "", "value": str(w), "note": "your curve" if res.get("weightingUser") else ""})
    for c in "LR":
        x = (res.get("channels") or {}).get(c) or {}
        if x.get("notchWords"):
            rows.append({"what": "Notch", "channel": c, "value": str(x["notchWords"]), "note": ""})
    if own:
        for c, x in sorted((own.get("channels") or {}).items()):
            rows.append({"what": "The analyzer's own", "channel": c, "value": f"{_m(x['own'], 1)} {own.get('unit', 'dB')}",
                         "note": f"{_m(x['above'], 1)} dB above it" + (f" · the device alone {_m(x['alone'], 1)}" if _ok(x.get("alone")) else "")
                         + (f" · against the baseline of {str(own.get('at'))[:10]}" if own.get("at") else "")})
    return rows


def _analogue_views(res: Dict[str, Any]) -> List[Dict[str, Any]]:
    g = res.get("graph") or {}
    names = {"spectrum": "Spectrum", "bands": "Bands", "waveform": "Waveform", "transfer": "Transfer", "envelope": "Envelope",
             "spectrogram": "Spectrogram"}
    return [{"id": k, "name": n, "stimuli": ["tone"], "trace": "full" if g.get(k) else "none"} for k, n in names.items()]


# the analogue after-run checks: a check made before checks carried their own (an older run) keeps its words and level,
# and is never read as confirmed: ok is "noted", warn "cannot tell", bad "failed"
_LEVEL_WORD = {"ok": "noted", "warn": "cannot tell", "bad": "failed"}
_ANALOGUE_NAMES = {
    "thd.clipped": "Input not clipped", "thd.clipped_retaken": "Input not clipped", "thd.thd_over_thdn": "THD against THD+N",
    "thd.window_chosen": "Window", "thd.skirt_past_notch": "Tone settled", "thd.notch_widened": "Notch",
    "thd.notch_departs": "Notch", "thd.leak_read_nothing": "Leakage", "thd.leak_near_floor": "Leakage",
    "thd.tone_wanders": "Tone settled", "thd.harmonics_beside": "Harmonics apart", "thd.spread_crowded": "Harmonics apart",
    "thd.harmonics_unread": "Harmonics apart", "thd.release_unsettled": "Range settled", "thd.release_settled": "Range settled",
    "thd.no_signal": "A tone to read", "thd.no_tone_near_typed": "A tone to read", "thd.moved_onto_bin": "Tone on a bin",
    "thd.sync_off_bin": "Tone on a bin", "path.loopback": "What is connected", "path.gain": "Gain", "path.unheard": "Each input hears",
    "parts.clipped_level": "Parts' ratings", "parts.over_rating": "Parts' ratings", "step.held_to_ceiling": "Recipe step",
    "step.note": "Recipe step", "step.referred": "Recipe step",
}


def _analogue_check(i: int, c: Dict[str, Any]) -> Dict[str, Any]:
    cid = c.get("id")
    verdict = c.get("outcome") if c.get("outcome") in VERDICTS else _LEVEL_WORD.get(c.get("level"), "cannot tell")
    affects = list(c.get("affects") or [])
    return {"id": cid or f"check{i + 1}", "name": _ANALOGUE_NAMES.get(cid, "After-run check"), "verdict": verdict,
            "symbol": VERDICTS[verdict], "channel": c.get("channel"), "affects": affects,
            "material": verdict == "failed" and bool(affects or cid is None),
            "why": "", "evidence": {"head": [], "rows": [], "words": c.get("text") or ""}, "kept": cid is not None}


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
                by_key[k].append(dict(r, procedure=p.get("procedure"), _parts=list(((p.get("record") or {}).get("parts") or {}))
                                      if isinstance((p.get("record") or {}).get("parts"), dict) else []))
    headline = list(d.get("headline") or [])
    cards = [k for k in headline] + [k for k in _DAC_CARDS if k not in headline and k in by_key]
    figures = []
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
        name = NM.reading_name(k)
        if k.startswith("polarity"):
            name = "Polarity"
        figures.append(_figure(k, name, per, k in cards, i + 1, stim, detail=_dac_detail(rs, levels)))
    checks = _dac_checks(res)
    missing = [{"id": f["id"], "name": f["name"]} for f in figures if f["card"] and all(
        (x or {}).get("value") is None and (x or {}).get("text") in ("—", "") for x in f["per"].values())]
    return {"source": "dac", "stimuli": stimuli, "views": _dac_views(res, stimuli), "figures": figures, "missing": missing,
            "checks": checks}


def _unit_of(results: Sequence[Dict[str, Any]], key: str) -> Optional[str]:
    for p in results:
        for r in p.get("readings") or []:
            if r.get("key") == key and r.get("unit") is not None:
                return str(r["unit"])
    return None


def _dac_stimuli(tests: Dict[str, Any], l1: Optional[float], record: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Each part played, by its real level: {id (private), name, level, re, hz, default}; the default the tone 1 dB
    below the maximum usable level (L1)."""
    out = []
    sig = record.get("signals") or {}
    for part, t in tests.items():
        lvl = (t or {}).get("level")
        spec = ((sig.get(part) or {}).get("spec")) or {}
        fmt = spec.get("fmt") or "pcm"
        out.append({"id": part, "name": NM.level_name(lvl, fmt), "kind": spec.get("kind"),
                    "level": None if lvl is None else {"value": float(lvl), "unit": "dB SA-CD" if fmt == "dsd" else "dBFS"},
                    "re": None if (t or {}).get("levelRe") is None else {"value": float(t["levelRe"]), "unit": "dB re L1"},
                    "hz": spec.get("freq"), "default": False})
    out.sort(key=lambda s: -(s["level"]["value"] if s["level"] else -1e9))
    best = next((s for s in out if s["re"] and abs(s["re"]["value"] + 1.0) < 1e-6), None) or (out[0] if out else None)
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
    for bit in key.split(":")[1:]:
        if bit in tests:
            return bit
    last = key.split(":")[-1] if ":" in key else None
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
        return max(parts, key=lambda p: float((tests.get(p) or {}).get("level") or -1e9))
    return None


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
    return cell(float(v), text, unit, "dac", bound=b, interval=[None if iv[0] is None else float(iv[0]), float(iv[1])] if iv else None,
                standing=standing if standing in STANDINGS else (standing and "not judged"), why=why,
                alt=((f"{b} " if b else "") + vv) if vv else "")


def _dac_detail(rs: Sequence[Dict[str, Any]], levels: Any) -> List[Dict[str, Any]]:
    """A figure's detail rows: its method as a claim of the standard, and each departure from it, per channel."""
    out = []
    for r in rs:
        named = str(r.get("named") or "")
        if named:
            out.append({"what": "Method", "channel": r.get("channel") or "", "value": named[0].upper() + named[1:], "note": ""})
        for dp in r.get("departures") or []:
            out.append({"what": "Departs from", "channel": r.get("channel") or "", "value": str(dp).split(":")[0],
                        "note": str(dp).split(":", 1)[1].strip() if ":" in str(dp) else ""})
    return out


def _dac_views(res: Dict[str, Any], stimuli: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The graph's views and, for each, the stimuli it holds a trace of: "full" where the run's views hold one, "reduced"
    where only its procedures' series do (an older run), "none" for a stimulus with no trace kept."""
    views = ((res.get("graph") or {}).get("views")) or {}
    procs = (res.get("dac") or {}).get("results") or []
    names = {"spectrum": "Spectrum", "spectrum-near": "Spectrum, near the tone", "spectrum-log": "Spectrum, log frequency",
             "density": "Density", "checks": "Checks", "methods": "Methods", "clock": "Clock"}
    out = []
    for vid, name in names.items():
        keys = [s.get("key") or "" for s in (views.get(vid) or {}).get("series") or []]
        trace = "full" if keys else "none"
        if not keys:
            keys = [s.get("key") or "" for p in procs for s in p.get("series") or [] if s.get("view") == vid]
            trace = "reduced" if keys else "none"
        have = [s["id"] for s in stimuli if any(f":{s['id']}:" in k or k.endswith(f":{s['id']}") for k in keys)]
        if keys or vid in ("spectrum",):
            out.append({"id": vid, "name": name, "trace": trace, "stimuli": have if vid.startswith("spectrum") or vid == "density" else None,
                        "per": {s["id"]: ("none" if s["id"] not in have else trace) for s in stimuli}
                        if vid.startswith("spectrum") or vid == "density" else None})
    return out


def _dac_checks(res: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every check of the run once: each procedure's own (a path check is not listed again from the run's list of
    paths), with its word and coverage as the producer gave them, its evidence as rows where the run kept them; the
    stream's own (a slip, a glitch, a procedure that failed) with what they withheld."""
    d = res.get("dac") or {}
    out = []
    seen = set()
    for p in d.get("results") or []:
        for k in p.get("checks") or []:
            name = k.get("name")
            if (p.get("procedure"), name) in seen:
                continue
            seen.add((p.get("procedure"), name))
            ev = k.get("evidence") or {}
            fam, plain = (ev.get("family"), ev.get("name")) if ev else NM.family(name)
            word = k.get("word") if k.get("word") in VERDICTS else "cannot tell"
            stim = (ev.get("stimulus") or {}).get("name") if ev else None
            if stim is None:
                part = next((t for t in str(name).replace("(", " ").replace(")", " ").replace(",", " ").replace(":", " ").split()
                             if t in ((d.get("record") or {}).get("testLevels") or {})), None)
                t = ((d.get("record") or {}).get("testLevels") or {}).get(part) if part else None
                stim = NM.level_name(t.get("level")) if t else None
            aff = NM.AFFECTS.get(fam, {})
            rows = ev.get("rows") if ev else None
            out.append({"id": f"{p.get('procedure')}#{len(out)}", "family": fam, "name": plain, "verdict": word,
                        "symbol": VERDICTS[word], "stimulus": stim, "coverage": stim or "the whole run",
                        "affects": list(aff.get("keys") or ([] if not aff.get("all") else ["*"])),
                        "standings": bool(aff.get("standings")), "material": word == "failed",
                        "why": "", "evidence": rows if rows and rows.get("rows") else
                        {"head": [], "rows": [], "notKept": "not kept in this run's record"}, "kept": bool(ev)})
    for i, c in enumerate(res.get("checks") or []):
        if c.get("id") in ("stream.slip", "stream.glitch", "procedure.failed"):
            word = c.get("outcome") if c.get("outcome") in VERDICTS else "cannot tell"
            name = {"stream.slip": "Continuity of the stream", "stream.glitch": "Continuity of the stream",
                    "procedure.failed": "A procedure ran"}[c["id"]]
            out.append({"id": f"{c['id']}:{i}", "family": c["id"], "name": name, "verdict": word, "symbol": VERDICTS[word],
                        "stimulus": None, "coverage": "the whole run", "affects": list(c.get("affects") or []),
                        "standings": False, "material": word == "failed", "why": "",
                        "evidence": {"head": [], "rows": [], "notKept": "not kept in this run's record"}, "kept": True})
    return out


# -- the grade, the verdict line ------------------------------------------------------------------------------------------

_METRIC_FIGURE = {"THD+N": "thdn", "THD": "thd", "SNR": "snr", "Level": "level", "Gain": "gain"}


def _grade(v: Optional[Dict[str, Any]], ungraded: Optional[Dict[str, Any]], out: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The grade as the grader gave it: its own metric and the figure it was of (the chip goes on that figure only),
    the channels it graded and those it couldn't (partial), marginal, the rules beyond it, and the reasons a limit
    graded nothing. None where nothing was graded and no limit stood."""
    if not v and not ungraded:
        return None
    if not v:
        return {"state": "ungraded", "metric": None, "figure": None, "channels": {}, "why": " ".join(str(x) for x in (ungraded or {}).values())}
    per = v.get("perChannel") or {}
    unsure = v.get("unsure") or {}
    state = "fail" if v.get("pass") is False else "marginal" if v.get("marginal") else "partial" if (v.get("pass") and unsure) else "pass"
    fig = _METRIC_FIGURE.get(str(v.get("metric") or ""))
    if fig and not any(f["id"] == fig for f in out.get("figures") or []):
        fig = None
    return {"state": state, "metric": v.get("metric"), "figure": fig, "limit": v.get("limit"), "qualifier": v.get("qualifier"),
            "channels": per, "unsure": unsure, "inForce": v.get("limitsOn") is not False, "atLeast": bool(v.get("atLeast")),
            "rules": [{"name": x.get("label") or x.get("reading"), "state": x.get("state"), "channels": x.get("passes")}
                      for x in v.get("more") or []],
            "curve": None if not v.get("curve") else {"pass": v["curve"].get("pass")}}


def _line(out: Dict[str, Any]) -> (Dict[str, Any], List[Dict[str, Any]]):
    """The page's one verdict line and its problem lines (material checks only, one line each)."""
    checks = out.get("checks") or []
    counts: Dict[str, int] = {}
    for c in checks:
        counts[c["verdict"]] = counts.get(c["verdict"], 0) + 1
    failed = [c for c in checks if c["verdict"] == "failed"]
    material = [c for c in checks if c.get("material")]
    withheld = sum(1 for f in out.get("figures") or [] if f["card"] and any((x or {}).get("standing") == "withheld" for x in f["per"].values()))
    said = ", ".join(f"{n} {w}" for w, n in sorted(counts.items(), key=lambda t: list(VERDICTS).index(t[0])))
    g = out.get("grade") or {}
    limit = ""
    if g.get("state") == "fail" and g.get("inForce"):
        limit = f" · limit failed: {g.get('metric')}"
    elif g.get("state") == "partial" and g.get("inForce"):
        limit = f" · limit passed on some channels only: {g.get('metric')}"
    if failed:
        head = f"{len(failed)} check{'s' if len(failed) > 1 else ''} failed" + (f" · {withheld} figure{'s' if withheld > 1 else ''} withheld" if withheld else "")
        line = {"level": "bad", "head": head, "text": f"{len(checks)} checks: {said}{limit}"}
    elif material:
        line = {"level": "warn", "head": "Read with a reservation", "text": f"{len(checks)} checks: {said}{limit}"}
    else:
        line = {"level": "bad" if limit else "ok", "head": "Measured cleanly" if not limit else "Measured cleanly, but",
                "text": f"{len(checks)} check{'s' if len(checks) != 1 else ''}: {said or 'none made'} · none affects the figures above{limit}"}
    problems = [{"check": c["id"], "text": f"{c['name']}: {c['verdict']}" + (f" ({c['coverage']})" if c.get("coverage") and c["coverage"] != "the whole run" else "")}
                for c in material]
    return line, problems
