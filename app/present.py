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

import json
import math
import contextvars
import re
from typing import Any, Dict, List, Optional, Sequence

from dac import names as NM

from . import dacviews as DV
from . import dsdfiles as DF
from . import figs as FG
from . import limits as LM
from . import lost as LO
from . import terms as TM
from dac import text as T

V = 2
DAC_ONLY = ("nmod", "oob", "lowlevel", "jtest", "impulse")    # the measurement pages only a DAC plays (not its check page)
CHECK = ("dac",)                                          # the DAC check page, "DAC: device and path" (app.present_check)
ANALOGUE_ONLY = ("fr", "zout", "imp", "cmrr")             # pages only the analyzer's generator plays (app.present_analog)
PAGES = ("thd", "tvf", "tvl", "xtalk", "noise", "imd", "trend") + DAC_ONLY + CHECK + ANALOGUE_ONLY     # the pages the window draws from `present`
SWEEPS = ("tvf", "tvl", "xtalk")                         # ... of which the stepped sweeps (app.present_sweeps)
TABLED = ("noise", "imd", "trend") + DAC_ONLY            # ... and those whose readings are rows of tables (app.present_pages)
#                                                          (the check page's are too, its own adapter's)
TONELESS = SWEEPS + TABLED + CHECK                       # a DAC run's page that draws no one tone's spectrum (its parts
#                                                          are no sine kept for display: nothing of its recording read)
ANALOG2 = ("wave", "maxout", "pop", "gen", "wf")         # analogue-only pages whose readings are rows too (app.present_analog2)
PAGES += ANALOG2
TABLED += ANALOG2
STANDINGS = ("verified", "measured", "between", "a bound", "below the noise", "limited by the analyzer",
             "limited by the test signal", "limited by the window", "not judged", "withheld", "clipped", "not measured")
# a check's word and its sign beside it, never a colour alone: "noted" for an after-run note that explains a figure
# and claims nothing either way (an analogue check's "ok" is never read as "confirmed")
VERDICTS = {"confirmed": "✓", "not shown": "○", "cannot tell": "?", "failed": "✗", "noted": "•", "not applicable": "–"}
MODES = ("as measured", "analysed again")
# (0.52.0) why Recalculate is off on a run it can't act on (present's mode.recalcWhy)
RECALC_NONE_WHY = "This run saved its readings, not a recording of its inputs: there is nothing to read again."
FAULT_NAMES = {"continuity": "Dropouts"}               # a failed check's fault, as the checks line names it
# (a check whose name already says the fault, "Input clipped": named alone, never "Input clipped failed")
FAULT_SAID = set(NM.FAULT_IS_NAME)              # (a name that says its fault: the one list, dac.names)
FLOOR_CANCELLED = "cancelled during the noise floor: every step was measured, the floor is left out"   # app.engine's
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
    # (drawn for the window: a DAC record's readings each written one way on the page, app.dacviews._FOR_WINDOW)
    token = DV._FOR_WINDOW.set(True)
    try:
        return _present(m, got, mode, limits)
    finally:
        DV._FOR_WINDOW.reset(token)


def _present(m: str, got: Dict[str, Any], mode: str = "as measured", limits: Optional[Dict[str, Any]] = None
             ) -> Optional[Dict[str, Any]]:
    if m == "nmod":
        from . import present_pages as _PP
        got = _PP.steady_display(got)              # (its display rule, before anything is drawn: fix 2, item 6)
    res = (got or {}).get("results")
    if m not in PAGES or not isinstance(res, dict):
        return None
    limits = LM.judging_run(m, limits, res)
    dac = bool(res.get("generic") or res.get("dac"))
    if (m in DAC_ONLY or m in CHECK) and not dac:
        return None                                 # (a page only a DAC plays: no presentation of a result that is none)
    if m in ANALOGUE_ONLY and (dac or not res):
        return None                                 # (a page only the analyzer's generator plays: nothing of a DAC's)
    if m in ANALOGUE_ONLY:
        from . import present_analog as PA
        out = PA.analogue(m, res, got, limits)
    elif m in CHECK:
        from . import present_check as PC
        out = PC.check(res, got)
        out["checks"] = dac_checks_named(PC.with_paths(res), got, out.get("stimuli") or [], out["figures"], page=m)
    elif m in SWEEPS:
        from . import present_sweeps as SW
        out = SW.dac(m, res, got) if dac else SW.analogue(m, res, got)
        if dac:
            out["checks"] = dac_checks_named(res, got, out.get("parts") or [], out["figures"])
    elif m in ANALOG2:
        from . import present_analog2 as A2
        if dac or not res:
            return None                             # (an analogue page: a DAC run is none of its; an empty result none)
        out = A2.analogue(m, res, dict(got or {}, _limits=limits))
    elif m in TABLED:
        from . import present_pages as PP
        out = PP.dac(m, res, got) if dac else PP.analogue(m, res, got)
        if dac:
            out["checks"] = dac_checks_named(res, got, out.get("stimuli") or [], out["figures"])
    else:
        out = _dac(res, got) if dac else _analogue(res, got)
    out["appVersion"] = (got or {}).get("appVersion")         # (the version the run was made by, as the store keeps it)
    for f in out.get("figures") or []:                 # the tile the page has always drawn this figure in
        f["tile"] = (f.get("tile") if m in ANALOGUE_ONLY else (None if dac else SW.SWEEP_TILE.get(f["id"])) if m in SWEEPS else
                     ("dac_" + re.sub(r"[^A-Za-z0-9]", "_", f["id"].lstrip("#"))) if dac else
                     f.get("tile", f.get("topic")) if m in TABLED else FIGURE_TILE.get(f["id"]))
    out.update(v=V, measurement=m, mode={"analysis": mode if mode in MODES else MODES[0], "runId": got.get("runId"),
                                         "created": got.get("created")})
    if m == "trend" and not dac:
        # (0.52.0) Data logging from the analyzer saves its readings, never a recording of its inputs, and its page has no
        # setting that reads them another way: Recalculate would give the same figures, so it is offered off, with why
        out["mode"].update(recalc=False, recalcWhy=RECALC_NONE_WHY)
    out["grade"] = _grade(got.get("verdict"), got.get("ungraded"), out, limits)
    if m in ANALOG2 and (out["grade"] or {}).get("own") == "partial":
        # (a pass of some channels only, named by them wherever it is said: "PASS on L", as the graph says it)
        out["grade"]["passOn"] = " and ".join(c for c in "LR" if (out["grade"].get("channels") or {}).get(c) is True)
    if m in ANALOGUE_ONLY and not (out["grade"] or {}).get("inForce"):
        # (where each channel stays inside the limit: said only where the limit's verdict is in force, as it always was)
        out["figures"] = [f for f in out["figures"] if not f.get("whenGraded")]
    if m == "noise" and (out["grade"] or {}).get("rule") and _ok((got or {}).get("extGain")) and float(got["extGain"]):
        # (with an external gain typed the noise card is the device's input's, but the grade was taken where the
        # analyzer read it: the rule says so)
        out["grade"]["rule"] += ", at the analyzer's inputs"
    if dac and (((res.get("dac") or {}).get("record") or {}).get("playback") or {}).get("conversion"):
        from .dacanalyse import CONVERTED_RUN_WORDS, said_of_files    # (a player stated as converting the files: said over the cards)
        out["pageNote"] = " ".join(x for x in (CONVERTED_RUN_WORDS, out.get("pageNote")) if x)
        out = said_of_files(out)
    out["stopped"] = res.get("stopped") or None
    if m in TABLED and not dac:
        from . import present_pages as PP
        out["stopped"] = PP.stopped_words(m, res)
    if m in ANALOG2:
        out["stopped"] = A2.stopped_words(m, res)
    if out["stopped"] == FLOOR_CANCELLED:             # every step was read: only the floor after them is left out
        out["stopped"], out["floorOnly"] = "stopped during the noise floor, after every step: the floor trace is left out", True
    out["line"] = _line(out, res)
    again = LO.repeated_words(res)
    if again:                                          # (said beside the count of All results, no warning)
        out["repeated"] = again
    out["headline"] = headline(out)
    inf = inferred_of(m, got)
    if inf:                                            # (a setting its record does not hold, as it was made: inferred)
        out["inferred"] = inf
    if m in CHECK:                                    # (the check page's verdict line and summary table, first on it)
        from . import present_check as PC
        out["summary"] = PC.summary(out, res, got)
    own = next((k for k in out.get("checks") or [] if k.get("family") == "own"), None)
    names = {x["id"]: x["name"] for x in out.get("stimuli") or []}
    first: Dict[str, str] = {}
    for f in out.get("figures") or []:
        f["said"] = card_said(f, own.get("reason") if own else None, names)
        # (that no bound can be given, said once on the page: a later card sharing it names the card that says it, fix 3)
        r = (f["said"] or {}).get("reason") if f.get("card") else None
        if r in (NO_BOUND_WHY, NO_BOUND_CANCEL):
            if r in first:
                f["said"]["reason"] = f"no bound, as for {first[r]}"
            else:
                first[r] = str(f.get("name") or "")
    typed = typed_words(res, got)
    out["typed"] = typed                               # (the window sets the same words aside: P.typedNow)
    token = _TYPED_NOW.set(typed)
    own = _OWN_NOW.set(own_words(res, got))
    try:
        if dac:
            out = _reach_named(out, res)
            if DF.played(res):                         # (DSD from test files: no word names DoP, which their player may not use)
                out = DF.said(out)
        return _public(out)
    finally:
        _TYPED_NOW.reset(token)
        _OWN_NOW.reset(own)


def inferred_of(m: str, got: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The settings of page m a run's record does not hold whose value it was made with is known, as the run lists them
    (app.settings.inferred_said: the IMD summation method of a run made before runs kept it): what the controller
    put beside the result (`inferred`), else read from the run's own settings where given; [] for any other run."""
    got = got or {}
    if isinstance(got.get("inferred"), list):
        return [dict(x) for x in got["inferred"] if isinstance(x, dict) and x.get("group") == m]
    from . import settings as ST
    return ST.inferred_said(m, got.get("settings")) if isinstance(got.get("settings"), dict) else []


DASH = "—"
HEADLINE_CARDS = 2                                  # the cards a run's line in the history strip names, at most
HEADLINE_FIRST = {"thd": ("thdn",)}                 # the card it names first on a page, beside the one the limit grades


def _fig_text(c: Dict[str, Any]) -> str:
    """A cell's figure as its card writes it (present.js cellHtml): its text, a space after its bound, its unit after it
    where the text lacks it, a figure of nought unsigned."""
    t = re.sub(r"(^|[\s(<>])[−-](0(?:\.0+)?)(?![\d.])", r"\1\2", str((c or {}).get("text") or DASH))
    t = re.sub(r"^([<>≥≤])(?=\S)", r"\1 ", t)
    u = (c or {}).get("unit") or ""
    if u and t != DASH and u not in t and (c or {}).get("kind") not in ("dac", "word", "count"):
        t += ("" if u == "°" else " ") + u
    return t


def headline(out: Dict[str, Any]) -> Dict[str, Any]:
    """The run's line in the history strip, made from its cards as the page shows them (never the summary the run
    stored, which stays as it was): {"text", "parts"}. parts: every card that holds a figure, in order (the one the
    limit grades and the page's chief reading, HEADLINE_FIRST, ahead of the rest), each {"id", "name", "text"}, its
    figure per channel, one figure where the channels read alike, a unit the channels share said once ("L 117, R 116
    dB"), where a figure lies after it; the window shows the first HEADLINE_CARDS the page shows, a line each. text: the
    first HEADLINE_CARDS of them in one line ("THD+N: −116 dB · Dynamic range: L 117, R 116 dB"); empty where no card
    holds a figure."""
    none = {x.get("id") for x in out.get("missing") or []}
    first = {out.get("gradeFigure") or (out.get("grade") or {}).get("figure")} | set(HEADLINE_FIRST.get(out.get("measurement"), ()))
    cards = sorted((f for f in out.get("figures") or [] if f.get("card") and f.get("id") not in none and not f.get("count")),
                   key=lambda f: (f.get("id") not in first, f.get("order") or 0))
    parts = []
    for f in cards:
        per = {k: c for k, c in (f.get("per") or {}).items() if isinstance(c, dict)}
        texts = {k: _fig_text(c) for k, c in per.items()}
        if not texts or all(t == DASH for t in texts.values()):
            continue
        # (where a figure lies, as its card says it: "−60.3 dB at 10 kHz"; a band in brackets)
        wh = {k: (_where_after(per[k].get("where")) if t != DASH else "") for k, t in texts.items()}
        if len(texts) == 1 and set(texts) <= {"L", "R"}:
            k, t = next(iter(texts.items()))
            fig = f"{k} {t}{wh[k]}"                    # (one channel played: which, with its figure)
        elif len({t + wh[k] for k, t in texts.items()}) == 1:
            fig = next(iter(texts.values())) + next(iter(wh.values()))
        else:
            # (a unit the channels share said once, after the last: "L 117, R 116 dB CCIR-RMS")
            units = {k: (re.match(r"^\S+\s(.+)$", t).group(1) if re.match(r"^[<>]?\s?[+−-]?\d", t) and " " in t.lstrip("<> ") else None)
                     for k, t in texts.items()}
            one = len(set(units.values())) == 1 and None not in units.values() and not any(wh.values())
            items = list(texts.items())
            fig = ", ".join(f"{k} {t[: -len(units[k]) - 1] if one and n < len(items) - 1 else t}{wh[k]}" for n, (k, t) in enumerate(items))
        parts.append({"id": f.get("id"), "name": str(f.get("name") or ""), "text": fig})
    said = [f"{x['name']}: {x['text']}" for x in parts[:HEADLINE_CARDS]]
    # (the method a page's cards name where it is not the usual one: IEC's imbalance on CMRR)
    marks = [m for m in HEADLINE_MARKS if said and any(m in str(f.get("short") or "") for f in cards)]
    return {"text": " · ".join(said + marks), "parts": parts, "marks": marks}


HEADLINE_MARKS = ("IEC's 10 Ω imbalance",)


def _where_after(w: Any) -> str:
    """Where a card's figure lies, after it in the run's line: " at 10 kHz", or a band in brackets " (39.6–68.8 Hz)"."""
    w = str(w or "").strip()
    if not w:
        return ""
    return " " + w if w.startswith(("at ", "read at ")) else f" ({w})"


# A person's own words and the names of the run inside a sentence the program made: set aside before any rule runs
# and put back after, so none is ever changed ("DAC (5.1.3)", "15.2's driver", "Filter 40 kHz to 100 kHz" stay)
_TYPED_NOW: "contextvars.ContextVar" = contextvars.ContextVar("present_typed", default=())


# A person's word a rule could change, held back where it stands whole (app.shown.typed_of and the window's typedOf take
# the same): one with a figure or a bracket, or a word an earlier version's stored sentence holds ("kept", "live",
# "setup", a renamed card's name: app.shown.STORED_SAVED and STORED_LOG)
TYPED_HOLD = r"[\d()\[\]]|\b(?:[Kk]ept|[Kk]eep|[Ll]ive|LR|[Ss]etup)\b|The two peaks|Burst squashed by|none found"


def typed_words(res: Optional[Dict[str, Any]], got: Optional[Dict[str, Any]] = None) -> List[str]:
    """The words of a run a person typed or the system named that a rule could change (each with a figure or a bracket
    in it): the device's and the DAC's names, what was said of the DAC (its filter, mode and firmware, its volume,
    the rate it shows), its supply, the computer, the player, the run's own name and note; longest first."""
    d = (res or {}).get("dac") or {}
    rec = d.get("record") or {}
    out: List[str] = []

    def add(x: Any) -> None:
        # (with a figure or a bracket; or a "keep" word an earlier version's stored sentence holds: app.shown.STORED_SAVED)
        if isinstance(x, str) and len(x.strip()) > 1 and re.search(TYPED_HOLD, x):
            out.append(x.strip())
    dev = d.get("device") if isinstance(d.get("device"), dict) else rec.get("device") if isinstance(rec.get("device"), dict) else {}
    add(dev.get("name"))
    for k in ("answers", "dacSettings", "power", "playback"):
        sub = rec.get(k) if isinstance(rec.get(k), dict) else {}
        for x in sub.values():
            add(x)
    for k in ("shows", "shownFilter", "shownMode", "shownFirmware", "volume", "shownRate", "supply", "computer"):
        add(rec.get(k))
    for k in ("name", "note", "device"):
        add((got or {}).get(k))
    # (and every other word of the run the person typed or named, own_words' sources: a label typed for a reading
    # taken by hand, a file played, a curve's name, a sequence's, the project's fields: "Tap L2" is never read out as
    # the maximum output level, nor "sweep re L2.wav")
    for x in own_words(res, got):
        add(x)
        if isinstance(x, str) and x[:1].isupper():     # (as the program writes it inside a sentence: "against tap L2")
            add(x[:1].lower() + x[1:])
    # (fix 2, item 10: a label typed for a point taken by hand is the person's by where it comes from, whatever its
    # words: "The DAC's supply is not stated" typed there is never translated as the program's own sentence)
    hand = (res or {}).get("hand") if isinstance((res or {}).get("hand"), dict) else {}
    for x in [hand.get("what")] + list(hand.get("labels") or []):
        if isinstance(x, str) and len(x.strip()) > 1:
            out.append(x.strip())
    return sorted(set(out), key=lambda x: (-len(x), x))           # (longest first, then as written: one order every run)


# The run's own words, of any length, for the mapping of retired names alone (app.terms.shown_words): never passed
# through it, wherever the presentation carries them, a sentence included (the Played line, advice that quotes a device)
_OWN_NOW: "contextvars.ContextVar" = contextvars.ContextVar("present_own", default=())


def own_words(res: Optional[Dict[str, Any]], got: Optional[Dict[str, Any]] = None) -> List[str]:
    """Every word of a run a person typed or a name the system or the person gave, by where it comes from: the run's
    name and note; the project's settings that hold names (the session's name, device, model, serial, valves, operator
    and notes; the DAC's and a playback's device; a file played; a DSD file; a demo device; a profile); a converter's
    device, what was said of it and how it was played; the generator's signal as played; a sequence's name."""
    res = res or {}
    got = got or {}
    out: List[str] = []

    def add(x: Any) -> None:
        if isinstance(x, str) and len(x.strip()) > 1:
            out.append(x.strip())
            if "/" in x and len(x.strip().rsplit("/", 1)[-1]) > 1:      # (a file's path: its name as a sentence says it too)
                out.append(x.strip().rsplit("/", 1)[-1])
        elif isinstance(x, dict):
            for v in x.values():
                add(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                add(v)
    for k in ("name", "note", "device", "nameTyped", "asPlayed"):
        add(got.get(k))
    # (a point of Data logging taken by hand: its labels and the sweep variable's name, as typed; a correction curve's
    # and a limit curve's name, as the person named the file)
    hand = res.get("hand") if isinstance(res.get("hand"), dict) else {}
    add(hand.get("what"))
    add(hand.get("labels"))
    add(res.get("weightingUserName"))                   # (a weighting file of the person's, by its name)
    corr = res.get("corrected") if isinstance(res.get("corrected"), dict) else {}
    add(corr.get("curve"))
    ver = got.get("verdict") if isinstance(got.get("verdict"), dict) else {}
    add((ver.get("curve") or {}).get("name") if isinstance(ver.get("curve"), dict) else None)
    st = got.get("settings") if isinstance(got.get("settings"), dict) else {}
    for g, keys in (("session", ("name", "kind", "device", "model", "serial", "tubes", "operator", "notes")), ("gen", ("file",)),
                    ("dac", ("device", "dsdFile", "profile", "shows", "shownFilter", "shownMode", "shownFirmware", "shownRate", "volume", "supply")), ("analyzer", ("demoDevice",)),
                    ("trend", ("what",))):
        sub = st.get(g) if isinstance(st.get(g), dict) else {}
        for k in keys:
            add(sub.get(k))
    d = res.get("dac") if isinstance(res.get("dac"), dict) else {}
    rec = d.get("record") if isinstance(d.get("record"), dict) else {}
    add(d.get("device"))
    for k in ("device", "answers", "dacSettings", "power", "playback", "shows", "shownFilter", "shownMode", "shownFirmware", "volume", "shownRate", "supply",
              "computer"):
        add(rec.get(k))
    sig = res.get("signal") if isinstance(res.get("signal"), dict) else {}
    for k in ("text", "file", "name"):
        add(sig.get(k))
    for k in ("recipe", "recipeRun", "sequence"):
        x = got.get(k) if k in got else res.get(k)
        add(x.get("name") if isinstance(x, dict) else x)
    return sorted(set(out), key=len, reverse=True)


def _set_aside(text: str, fn) -> str:
    """fn(text) with the run's typed words (_TYPED_NOW) set aside first and put back after: each only where fn would
    itself change it, and only where it stands whole (app.shown.held_back)."""
    from .shown import held_back
    kept: List[str] = []
    for x in _TYPED_NOW.get():
        rx = held_back(fn, x, text)
        if rx is not None:
            text = rx.sub(lambda m, k=len(kept): "\ue000" + chr(0xE100 + k) + "\ue001", text)
            kept.append(x)
    if not kept:
        return fn(text)
    return re.sub("\ue000([\ue100-\ue1ff])\ue001", lambda m: kept[ord(m.group(1)) - 0xE100], fn(text))


def _reach_named(out: Any, res: Dict[str, Any]) -> Any:
    """A band a DAC run kept as reaching 100 kHz ("Ultrasonic noise, 40 kHz to 100 kHz") on a capture that reads less far
    (at 192 kHz, to 86.4 kHz): named by what was read, the top the capture's reach. The record keeps its own words."""
    cap = (((res.get("dac") or {}).get("record") or {}).get("capture") or {}).get("nominalHz")
    reach = 0.45 * float(cap) if _ok(cap) else None
    if not reach or reach >= 100000.0:
        return out
    top = T.num(reach / 1000.0, "kHz") if hasattr(T, "num") else f"{reach / 1000:g} kHz"
    rx = re.compile(r"\b(\d+(?:\.\d+)?)( kHz)? to 100 kHz\b")

    def fix(v: Any, key: str = "") -> Any:
        if isinstance(v, str):
            # (the stream's own figure over the whole band, read from the codes, keeps its band; the stream as sent through
            # the band as read is the band as read; a person's words are never touched)
            if key in _KEEP or TM.is_typed(v):
                return v
            return _set_aside(v, lambda t: "; ".join(x if re.search(r"\bwhole\b", x) else rx.sub(lambda m: f"{m.group(1)}{m.group(2) or ' kHz'} to {top}", x)
                                                    for x in t.split("; ")))
        if isinstance(v, dict):
            return {k: (x if k in _TYPED_KEYS or k == "typed" else fix(x, k)) for k, x in v.items()}
        if isinstance(v, list):
            if len(v) >= 2 and isinstance(v[0], str) and (v[0].strip() in TYPED_ROWS or any(TM.is_typed(x) for x in v[1:])):
                return v
            return [fix(x, key) for x in v]
        return v
    return fix(out)


CARD_WORDS = 8


def _by_words(t: str) -> str:
    """An explanation by its words alone, to tell the same one written two ways."""
    return " ".join(w for w in re.findall(r"[^\W_]+", t.lower()) if w != "so")


def card_said(f: Dict[str, Any], own_reason: Optional[str], names: Dict[str, str]) -> Dict[str, Any]:
    """What a card says beside its figures: its standing once ({standing} where both channels share it, else {per:
    {channel: standing}}), and its reason: the reading's own qualification where it has one of at most CARD_WORDS
    words that does not only repeat its standing (a withheld figure: the record that broke, as its own reason names
    it), else nothing, its Detail saying the rest. Never a statement in its place. (own_reason: kept for callers.)
    cardReason, only where the card's own note says some of the reason already: what is left of it, for the card."""
    st = {c: (x or {}).get("standing") for c, x in (f.get("per") or {}).items()}
    words = [w for w in st.values() if w]
    one = words[0] if words and len(set(words)) == 1 and len(words) == len(st) else None
    weak = f.get("standing")
    why = str(f.get("why") or "").strip()

    def few(w: str) -> bool:
        """An explanation short enough for a card, and not only the standing said again."""
        return bool(w) and len(w.split()) <= CARD_WORDS and "; " not in w and not any(
            re.search(r"\b" + re.escape(s) + r"\b", w) for s in st.values() if s)
    if f.get("short"):
        reason = f["short"]                        # the reading's own qualification, made short where it is made
    elif weak == "withheld":
        # the record that broke, as the reading's own reason names it (never the card's own tone)
        m = re.search(r"record of ([^,(]+?)(?:,| \(|$)", why)
        reason = "the stream broke" + (f" at {_by_name(m.group(1).strip(), names)}" if m else "")
    elif few(why):
        reason = why
    else:
        reason = ""
    # two channels measured whose explanations differ: each channel's own, said which ("L: almost all of it noise"), and
    # what only their first figure sets apart said once ("L: +61, R: +60 dB over the noise round it")
    each = {c: str((x or {}).get("why") or "").strip() for c, x in (f.get("per") or {}).items()}
    if one == "measured" and not f.get("short") and len(set(each.values())) > 1 and why in each.values():
        own = {c: w for c, w in each.items() if few(w)}
        rest = {w.partition(" ")[2] for w in own.values()}
        same = len(own) == len(each) and len(rest) == 1 and "" not in rest
        reason = ", ".join(f"{c}: {w.partition(' ')[0]}" for c, w in own.items()) + " " + rest.pop() if same else "; ".join(f"{c}: {w}" for c, w in own.items())
    if not one and len(set(words)) > 1 and reason and weak:
        # two channels that stand apart: the reason is the weaker channel's, and says which
        ch = next((c for c, w in st.items() if w == weak), None)
        if ch and ch not in ("LR",) and len(reason.split()) < CARD_WORDS:
            reason = f"{ch}: {reason}"
    of = {c: (x or {}).get("limitOf") for c, x in (f.get("per") or {}).items()}
    # a bound's standing in plain words with its sign: a figure under the noise is "below noise floor"
    # (said once, so its reason does not say it again); any other "<" is at most it, a ">" at least it
    sign = {c: (x or {}).get("bound") for c, x in (f.get("per") or {}).items()}
    noisy = {c: bool(re.search(r"\bnoise\b", str((x or {}).get("why") or ""))) for c, x in (f.get("per") or {}).items()}
    if one == "a bound" and all(noisy.get(c) for c in st) and re.fullmatch(r"(?:[LR]: )?(?:under|below) the noise(?: there)?", reason or ""):
        reason = ""
    # (0.52.0, G-c) a channel measured with nothing read: one cause, one wording, its pill "no reading" (never "not
    # measured" beside a line "R: no reading")
    # measured "no reading" beside a channel with a figure: the pill says the cause the line below it said
    blank = {c for c, x in (f.get("per") or {}).items() if (x or {}).get("standing") == "not measured"
             and str((x or {}).get("why") or "").strip() == "no reading"} if not one else set()
    if blank and re.fullmatch(r"(?:[LR]: )?no reading", reason or ""):
        reason = ""
    out = {"standing": one, "per": None if one or not words else st, "reason": reason}
    noted = {_by_words(x) for x in str(f.get("note") or "").split("; ")}
    parts = reason.split("; ") if reason else []
    left = [x for x in parts if not ({_by_words(x)} | {_by_words(f"{c}: {x}") for c in st}) & noted]
    if len(left) < len(parts):
        out["cardReason"] = "; ".join(left)
    said = {c: ("no reading" if c in blank else STANDING_WORDS(w, of.get(c), sign.get(c), noisy.get(c))) for c, w in st.items() if w}
    if one and len({of.get(c) for c in st}) == 1:
        out["words"] = said[next(iter(st))]
    elif not one and words:
        out["perWords"] = said
    return out


def STANDING_WORDS(standing: Optional[str], of: Optional[str], bound: Optional[str] = None, noisy: bool = False) -> str:     # noqa: N802
    """A standing as a card's pill says it: "limited by the analyzer's own noise" where the run recorded which of its
    figures the reading was held against; a bound by what it is, with its sign (under the noise: "below noise floor";
    else "at most this" or "at least this"); the standing's own word otherwise (never a guess)."""
    if standing == "limited by the analyzer" and of:
        return f"limited by the analyzer's own {of}"
    if standing == "between":                      # (what lies between: the figure's own range, beside it)
        return "the true value lies in this range"
    if standing == "a bound" and bound in ("<", ">", "≥", "≤"):
        return BELOW_NOISE_FLOOR if bound == "<" and noisy else "at most this" if bound in ("<", "≤") else "at least this"
    if standing == "below the noise":              # (the stored standing's value unchanged; shown by the list's name)
        return BELOW_NOISE_FLOOR
    return str(standing or "")


# the state "Below noise floor" (app/ui/terms.json) as a card's pill and Every row say it, in running text: the stored
# standing "below the noise" and a bound under the noise ("below what this reading can show" before 0.24.0)
BELOW_NOISE_FLOOR = "below noise floor"


# The clause and section numbers the words a run kept can hold, each as earlier releases wrote it (read from the source
# of every release): the list below takes out only these where no word says what the number is ("clause", "section",
# "design", a standard's name), so that it can never take a version alone in brackets ("(1.0.0)", "(0.17.1)") or a
# figure ("(2.83)") out of the words. Runs made now still store them (what a run stores is not changed by the window);
# the window and the presentation say none of them. app/ui/js/present.js keeps the same list (P.STORED_SECTIONS).
STORED_SECTIONS = ("2.2", "2.3", "2.5", "3.3", "3.4", "3.7", "3.9", "3.12.1", "3.12.2", "3.12.3", "3.13", "3.14", "4.1", "4.2",
                   "4.3", "4.4", "4.5", "4.6", "5.1", "5.1.3", "5.2", "5.2.4", "5.2.5", "5.2.6", "5.2.7", "5.2.8", "5.2.9",
                   "5.2.10", "5.2.11", "5.3", "5.4", "5.5", "5.5.2", "5.5.3", "6.1", "6.2", "6.2.1", "6.2.3", "6.2.3.1",
                   "6.2.3.2", "6.2.4", "6.2.5", "6.2.6", "6.2.7", "6.2.8", "6.3.1", "6.3.2", "6.3.3", "6.3.4", "6.3.5", "6.3.6",
                   "6.3.7", "6.4", "6.4.1", "6.4.2", "6.4.3", "6.4.4", "6.4.5", "6.5", "6.5.1", "6.5.2", "6.6", "6.6.7",
                   "6.6.8", "6.7.3", "6.8.1", "6.8.2", "6.8.3", "6.8.4", "7.1", "7.2", "7.3", "7.4", "7.5", "7.6", "8.1", "8.2",
                   "8.3", "8.4", "8.5", "8.6", "9.1", "9.2", "9.3", "9.5", "10.1", "10.2", "10.3", "10.4", "10.5", "11.1",
                   "11.2", "12.1", "12.2", "12.3", "12.4", "12.5", "12.6", "12.7", "12.8", "12.9", "12.10", "13.1", "14.5",
                   "15.2")
_SEC = "(?:" + "|".join(re.escape(x) for x in sorted(STORED_SECTIONS, key=len, reverse=True)) + r")[a-z]?(?![\d.]*\d)"
# (a clause of three parts or more: one naming a thing, "the 6.7.3 toggle", never a figure before its unit, "the 12.5 kHz")
_SEC3 = "(?:" + "|".join(re.escape(x) for x in sorted(STORED_SECTIONS, key=len, reverse=True) if x.count(".") >= 2) + r")[a-z]?(?![\d.]*\d)"
# what the page prints names a standard, never its clause numbers, and no design reference: a citation is left out of
# the words, never a qualification a claim needs ("relative to an unverified input" stays whole)
_CITED = re.compile(r"\s*\((?:(?:clauses? |section |design )(?:\d+(?:\.\d+)*[a-z]?|\d+\.\d+(?:\.\d+)* item \d+)|" + _SEC +
                    r"(?: item \d+| S\d+)?)(?:[;,] (?:" + _SEC + r"(?: item \d+)?))*\)|\s*\(SB [A-Z](?:\.\d+)*\)")
_CLAUSE = re.compile(r"\b(AES17|IEC 60268-3|BS\.468)((?:-\d+)?)\s\d+(?:\.\d+)+[a-z]?(?:(?:,| and) \d+(?:\.\d+)+[a-z]?)*")
# a clause number at the end of a bracket ("(it has not been characterised, 7.6)"), and one naming a thing ("the 6.7.3
# toggle"): left out, the words round it kept
_CITED_TAIL = re.compile(r",\s(?:clauses?\s)?(?:" + _SEC + r"|SB [A-Z](?:\.\d+)*)(?=\))")
_NAMED_BY = re.compile(r"(?:(?<='s )|(?<=the ))" + _SEC3 + r" (?=[a-z])")
# a section owning what follows a figure ("read after 9.2's 50 kHz low-pass"): said as "the"
_SECTION_OWNS = re.compile(r"\b" + _SEC + r"'s (?=\d)")
# what a record keeps to find itself by, never printed: a reading's key beside its label, a header's file name
_RECORD_KEYS = re.compile(r"(?:(?<=^)|(?<=; ))(?:key|manifest): [^;]*(?:; |$)")
_KEEP = ("id", "family", "stimulus", "check", "affects", "measurement", "runId", "created", "source", "metric", "figure")
# ... and what a program addresses, never passed through the mapping of retired names
_NAME_KEEP = _KEEP + ("stimuli", "members", "tile", "topic", "standing", "raw", "typed")


_DECIDED = re.compile(r"\s*\((?:design\s+)?(?:Decision|Appendix)\s+\d+[^)]*\)")
# a page of a book in brackets ("[Dunn p.109]", "[AP 2700 pp. 34-35]") and a design section with what it reads ("(7.6
# reads 2 to 20)", "(7.2 item 4)"): left out, as every clause number is
_PAGE_REF = re.compile(r"\s*\[[A-Z][^\]]*?\bpp?\.\s?\d+[^\]]*\]")
_SECTION_SAYS = re.compile(r"\s*\(" + _SEC + r" (?:reads|item|items|and)\b[^()]*\)")
_CLAUSE_OF = re.compile(r"\bclauses?\s\d+(?:\.\d+)*[a-z]?(?:(?:,| and) \d+(?:\.\d+)*[a-z]?)*")
_CODE = re.compile(r"\b[KX]\d{1,2}\b\s*")


# a design section or a check's code where the words name a thing: said as the thing (the record itself keeps them)
_SECTION_WORDS = ((re.compile(r"(low-pass(?: of 30 dB per octave)?) of " + _SEC + r"(?![\d.]|\s?[kM]?Hz)"), r"\1"),
                  (re.compile(r"\bfound as L1 is(?: \(" + _SEC + r"\))?:"), "found the way the maximum input level is found:"),
                  (re.compile(r"\(as " + _SEC + r" for a DAC\b"), "(as for a DAC"),
                  (re.compile(r"\bK3 for DSD: not shown: K3 is not optional for DSD \(\d+(?:\.\d+)* S\d+\), and no low-pass comparison was made in this run"),
                   "The comparison through a low-pass, required for DSD, was not made in this run"),
                  (re.compile(r"\b[Dd]eparts from \d+(?:\.\d+)+: K3 is not optional for DSD \(\d+(?:\.\d+)* S\d+\)"),
                   "The comparison through a low-pass is required for DSD"),
                  (re.compile(r"\bK3 is not optional for DSD \(\d+(?:\.\d+)* S\d+\)"), "The comparison through a low-pass is required for DSD"),
                  (re.compile(r"\bK3 for DSD: not shown \(no low-pass comparison in this run\)"),
                   "The comparison through a low-pass, required for DSD, was not made in this run"),
                  (re.compile(r"\bthe gate of " + _SEC + r" does not apply"), "the clock's gate does not apply"),
                  (re.compile(r"\(" + _SEC + r" does not measure its response"), "(the characterisation does not measure its response"),
                  (re.compile(r"\b" + _SEC + r" does not measure its response"), "the characterisation does not measure its response"),
                  (re.compile(r"(?<=Departures), " + _SEC), ""),
                  (re.compile(r"\bK3 for DSD: not shown: "), "The comparison through a low-pass, required for DSD: not shown: "),
                  (re.compile(r"^" + _SEC + r": (?=[A-Za-z])"), ""),
                  (re.compile(r"(?<=from )" + _SEC + r": (?=[A-Za-z])"), "the standard: "),
                  (re.compile(r"\breason not recorded: (?=The comparison through a low-pass)"), ""),
                  (re.compile(r"\bit stays: the DAC's own\b"), "it stays as the profile changes"))


def public(text: str) -> str:
    """Words as the page prints them: a standard named without its clause numbers, no design reference in brackets,
    no check or procedure code."""
    for rx, put in _SECTION_WORDS:
        text = rx.sub(put, text)
    text = _SECTION_SAYS.sub("", _PAGE_REF.sub("", text))
    t = _SECTION_OWNS.sub("the ", _CLAUSE.sub(lambda m: m.group(1) + m.group(2), _CITED.sub("", _CITED_TAIL.sub("", _DECIDED.sub("", text)))))
    return _CODE.sub("", _CLAUSE_OF.sub("the standard", _NAMED_BY.sub("", t)))


# The rows of a run's record that hold a person's own words or a name the system gave (a device's, a player's, the
# computer's, what the DAC shows, what was typed of it): their words are never put through the list above, so that
# "fw (5.1.3)" or "macOS (15.2)" stays as it was written. The window holds the same list (P.TYPED_ROWS).
TYPED_ROWS = ("Device", "The device's identifier", "Playback mode", "The DAC's supply", "The computer",
              "System version", "The device's connection", "Rate the DAC shows", "Format the DAC shows", "Volume as set",
              "What the DAC shows and how it is set", "What the DAC shows and how it is set (the DAC's settings)",
              "Volume as set (the DAC's settings)", "Answers", "The DAC's settings",
              # (0.25.0: the filter, mode and firmware the DAC shows, typed, and the one field before them)
              "DUT filter", "DUT mode", "DUT firmware", "DUT filter, mode and firmware")
# (and the keys whose whole value is such words: "The DAC, as this run played it", a run's or a project's name and note)
_TYPED_KEYS = ("asPlayed", "note", "name" + "Typed")


_LIMITED_SAID = re.compile(r" \([LR]\) is limited by the (?:analyzer|test signal)\b")
_BY_METHOD = re.compile(r"\s*\(by the method of AES17[^()]*\)")


def _signed_public(text: str) -> str:
    """public(), then every level written in the line given its sign (app.figs: "7.73 dBV" reads "+7.73 dBV")."""
    return FG.signed_levels(public(text))


# a table's column of figures whose unit is named only over it ("Level, dBV", "Level (dBV)")
_LEVEL_HEAD = re.compile(r"(?:^|[,(·]\s?|\b[LR]\s)(%s)\)?$" % "|".join(re.escape(u) for u in FG.LEVEL_UNITS))


def _signed_columns(d: Dict[str, Any]) -> None:
    """A table's columns of levels whose cells are bare figures, their unit in the header or the group over it: each
    figure signed (app.figs), in place."""
    head, rows = d.get("head"), d.get("rows")
    if not isinstance(head, list) or not isinstance(rows, list):
        return
    over: List[str] = []
    for g in d.get("top") or []:
        if isinstance(g, (list, tuple)) and len(g) == 2 and isinstance(g[1], int):
            over += [str(g[0] or "")] * g[1]
    cols = [i for i, h in enumerate(head) if _LEVEL_HEAD.search(str(h or "")) or (i < len(over) and _LEVEL_HEAD.search(over[i]))]
    for r in rows:
        if isinstance(r, list):
            for i in cols:
                if i < len(r) and isinstance(r[i], str):
                    r[i] = FG.signed(r[i])


def _public(v: Any, key: str = "") -> Any:
    if isinstance(v, str):
        if key in _KEEP or TM.is_typed(v):           # (a person's typed words, marked where made: as typed)
            return v
        # (a run's stored words with a name the list has retired: as the list names it now where it stands as a name,
        # the run's own words set aside, never what a program addresses: app.terms.shown_words)
        t = v if key in _NAME_KEEP else TM.shown_words(v, _OWN_NOW.get())
        return _set_aside(t, _signed_public)
    if isinstance(v, dict):
        out = {k: (x if k in _TYPED_KEYS or k == "typed" else _public(x, k)) for k, x in v.items()}
        # a level carries its sign always (app.figs): a figure's text whose unit is beside it, and a table's column of
        # levels whose unit is over it
        if isinstance(out.get("text"), str) and FG.is_level(out.get("unit")):
            out["text"] = FG.signed(out["text"])
        _signed_columns(out)
        if isinstance(v, Merged):                      # (one figure for both channels: each channel's own kept beside it)
            out = merged(out["LR"], _public(v.held.get("R"), "R")) if "LR" in out else out
        return out
    if isinstance(v, list):
        if len(v) >= 2 and isinstance(v[0], str) and (v[0].strip() in TYPED_ROWS or any(TM.is_typed(x) for x in v[1:])):
            return [v[0]] + list(v[1:])                # (a row of a person's words: as written)
        out = [_public(x, key) for x in v]
        # (one reading said once: a check's own copy of a reading, "Idle channel noise (L) is limited by the analyzer:
        # …", beside the reading itself by its method's name with the same figure, is the same sentence)
        if any(isinstance(x, str) and _LIMITED_SAID.search(x) for x in out):
            seen, kept = set(), []
            for x in out:
                k = _BY_METHOD.sub("", x) if isinstance(x, str) and _LIMITED_SAID.search(x) else None
                if k is not None and k in seen:
                    continue
                seen.add(k)
                kept.append(x)
            out = kept
        return out
    return v


# -- small words -------------------------------------------------------------------------------------------------------

def _ok(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _m(v: float, dp: int) -> str:
    """v to dp decimals by the one rule (app.figs.fixed): a tie to the even digit, nought unsigned."""
    return FG.fixed(float(v), dp)


def _sg(v: float, dp: int) -> str:
    """The same with a "+" before a figure above nought once rounded."""
    return FG.fixed(float(v), dp, True)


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


class Merged(dict):
    """A figure's channels given as one ({"LR": …}) where they read alike, each channel's own cell kept beside it
    (`held`, {"L": …, "R": …}) for what writes every channel's number: the CSV's readings at full precision. It is a
    dict to everything else (the window's JSON holds the one figure alone)."""
    held: Dict[str, Dict[str, Any]] = {}


def merged(a: Dict[str, Any], b: Dict[str, Any]) -> "Merged":
    out = Merged({"LR": a})
    out.held = {"L": a, "R": b}
    return out


def _merge(per: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """L and R as one figure only when value, text, unit, bound, interval, standing, reason and second form all agree."""
    if set(per) == {"L", "R"}:
        a, b = per["L"], per["R"]
        if all(a.get(k) == b.get(k) for k in ("value", "text", "unit", "bound", "interval", "standing", "why", "alt", "kind",
                                              "vectorRange", "where", "own")):
            return merged(a, b)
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
    FG.pair(cells)                                   # (the channels of one reading written to one place: app.figs)
    for c in cells:
        c.pop("shown", None)                         # (the figure as shown, for the pair rule alone: never given out)
    # the weaker channel; between equals, the one that carries the range its own lies in
    for c in cells:
        limited_why(c)
    weak = min(cells, key=lambda c: (_rank(c.get("standing")), not c.get("vectorRange"))) if cells else {}
    why = weak.get("why", "")
    tied = [(k, c) for k, c in per.items() if c and _rank(c.get("standing")) == _rank(weak.get("standing"))]
    if any(c.get("vectorRange") for _, c in tied) and len({c.get("why", "") for _, c in tied}) > 1:
        # two channels of one standing with ranges of their own: each channel's, never one for both
        why = "; ".join(f"{k}: {c.get('why', '')}" for k, c in tied if c.get("why"))
    if weak.get("standing") == "limited by the analyzer" and not why:
        why = limited_why(dict(weak))["why"]
    elif weak.get("standing") == "limited by the analyzer" and weak.get("bound") not in BOUNDS:
        why = no_bound_card(why if len(cells) < 2 or "; " not in why else str(weak.get("why") or ""))
    return {"id": fid, "name": name, "card": card, "order": order, "stimulus": stimulus, "per": _merge(per),
            "standing": weak.get("standing"), "why": why, "graded": graded}


_ONLY_CLEAR = re.compile(r"^(?:only ([\d.]+) dB clear of the analyzer's own\b|DAC's own [≤≥] this, only ([\d.]+) dB clear$)", re.I)
BOUNDS = ("<", "≤", ">", "≥")
# a figure the analyzer limits with no bound: neither way can be said, and why (the reading's own words, in Detail)
NO_BOUND_WHY = "no bound can be given either way"
NO_BOUND_CANCEL = "no bound: analyzer harmonics may cancel the DAC's"


def limited_why(c: Dict[str, Any]) -> Dict[str, Any]:
    """A card's few words for a figure the analyzer limits (C6, A15, 0.39.0): which way the DAC's own lies only where the
    reading itself carries a bound, and from that bound's sign alone ("DAC's own ≤ this, only 4.5 dB clear", or "the
    DAC's own is at or below this"); where it carries none (an analyzer harmonic of unknown phase may cancel the DAC's,
    a level read on ranges of different noise) that no bound can be given, its own long words kept for Detail
    (whyWhole). Changes `c` in place and gives it back."""
    if c.get("standing") != "limited by the analyzer":
        return c
    why = str(c.get("why") or "").strip()
    b = c.get("bound") if c.get("bound") in BOUNDS else None
    m = _ONLY_CLEAR.match(why)
    if b:
        below = b in ("<", "≤")
        c["why"] = (f"DAC's own {'≤' if below else '≥'} this, only {m.group(1) or m.group(2)} dB clear" if m
                    else why if why and len(why.split()) <= CARD_WORDS and "; " not in why and not why.lower().startswith("limited by")
                    else f"the DAC's own is at or {'below' if below else 'above'} this")
        return c
    if why and not why.lower().startswith("limited by the analyzer") and why not in (NO_BOUND_WHY, NO_BOUND_CANCEL):
        # (a channel's own reason kept whole, with the figure it carries: "2.3 dB above the analyzer's own"; that no
        # bound can be given is added to its Detail; the card's few words are the figure's (no_bound_card): fix 3)
        whole = str(c.get("whyWhole") or why).rstrip(". ")
        if not re.search(r"no bound|may (?:partly )?cancel|neither way", whole, re.I):
            c["whyWhole"] = whole[:1].upper() + whole[1:] + "; no bound can be given either way."
        return c
    c["why"] = NO_BOUND_CANCEL if re.search(r"may (?:partly )?cancel", str(c.get("whyWhole") or "")) else NO_BOUND_WHY
    return c


def no_bound_card(why: str) -> str:
    """A card's few words for a figure the analyzer limits with no bound: its own where they are few (a figure kept),
    else that no bound can be given (the page says it once: _present)."""
    if why and len(why.split()) <= CARD_WORDS and "; " not in why and not why.lower().startswith("limited by"):
        return why
    return NO_BOUND_CANCEL if re.search(r"may (?:partly )?cancel", why or "") else NO_BOUND_WHY


# -- the analogue source ------------------------------------------------------------------------------------------------

def _level_in_units(lv: float, res: Dict[str, Any], got: Dict[str, Any], eg: float, clipped: bool) -> Dict[str, Any]:
    """Level & distortion's level in the Display panel's units (dBu, V, dBr, W: as the Signal generator's card writes it,
    app.present_analog2), the external gain already taken off (`lv`), its dBV beside it; a clipped one what it was at
    least, in both forms. Watts with no load named: the level in dBV, measured, and why there are no watts. Its shown
    figure ("shown") is kept for the pair rule (app.figs), which _figure takes off."""
    from . import present_analog2 as A2
    C = res.get("channels") or {}
    left = (C.get("L") or {}).get("level")
    # (dBr against the left channel's level: the left channel's referred as this one is)
    ref_res = dict(res, channels=dict(C, L=dict(C.get("L") or {}, level=float(left) - eg))) if _ok(left) else res
    cl = A2._level_in_units(float(lv), ref_res, dict(got, extGain=0.0))
    if cl.get("value") is None and str(got.get("units")) == "W":
        # (no watts without a load: the level as measured, in dBV, never "not measured")
        why = cl.get("why") or "no load named"
        cl = dict(_level_in_units(lv, res, dict(got, units="dBV"), eg, clipped))
        cl["why"] = "; ".join(x for x in (cl.get("why"), f"in dBV: {why}") if x)
        return cl
    shown, alt_shown, against_left = cl.get("shown"), cl.pop("altShown", None), cl.pop("againstLeft", False)
    if clipped and cl.get("value") is not None and _ok(shown):
        if against_left:
            # (in dBr against the left channel's own level, itself clipped: a ratio of two bounds is no figure; the level
            # in dBV beside it keeps its bound)
            cl.update(text=DASH, value=None, standing="clipped", why="against the left level, itself clipped", shown=None,
                      alt=f"> {_m(_outward(float(alt_shown), 3, False), 3)} dBV" if _ok(alt_shown) else "")
            cl["alt"] = FG.signed_levels(cl["alt"])
        else:
            cl.update(text=">" + A2._away(cl["text"], float(shown), False).lstrip(), bound=">", standing="clipped",
                      why="at least: " + CLIPPED_WHY,
                      alt=("> " + A2._away(cl["alt"], float(alt_shown), False)) if cl.get("alt") and _ok(alt_shown) else "")
    elif clipped:
        cl.update(standing="clipped", why=CLIPPED_WHY)
    return cl


def _one_prefix(per: Dict[str, Dict[str, Any]]) -> None:
    """Volts or watts of the two channels written in the larger's prefix, to that prefix's own decimals (the tile's:
    "998.800 mV" beside "1.0012 V" reads "0.9988 V" beside "1.0012 V"), so the pair rule sees one unit; in place. Where
    a channel would keep fewer than three figures there ("0.0000 V" for 10 µV), each keeps its own prefix."""
    cells = [c for c in per.values() if isinstance(c, dict) and _ok(c.get("shown")) and FG._split_unit(c.get("unit") or "")
             and not str(c.get("text") or "").startswith(("<", ">"))]
    if len(cells) < 2 or len({c["unit"] for c in cells}) < 2 or len({FG._split_unit(c["unit"])[1] for c in cells}) != 1:
        return
    big = max(cells, key=lambda c: abs(float(c["shown"])) * FG._fac(c["unit"]))
    m = re.match(r"^[+−-]?\d+(?:\.(\d+))?", str(big.get("text") or ""))
    dp = len((m.group(1) or "") if m else "")
    there = [(c, float(c["shown"]) * FG._fac(c["unit"]) / FG._fac(big["unit"])) for c in cells if c is not big]
    if any(FG.rounded(abs(v), dp) * 10 ** dp < 100 - 1e-6 for _, v in there):
        return
    for c, v in there:
        c.update(text=FG.fixed(v, dp), unit=big["unit"], shown=v)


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

    # Level: less the external gain the page draws this run with (extGainShown: the spectrum, Bands, Detail, the headline
    # and the readings take the same off)
    eg = float(got.get("extGainShown") or 0.0) if _ok(got.get("extGainShown")) else 0.0
    units = str(got.get("units") or "dBV")
    per = {}
    for c in "LR":
        x = C.get(c) or {}
        lv = x["level"] - eg if _ok(x.get("level")) else None
        if lv is not None and units != "dBV":
            per[c] = _level_in_units(lv, res, got, eg, clipped)
            if c == "R" and units in ("V", "W"):
                _one_prefix(per)
        elif clipped and lv is not None:
            per[c] = cell(lv, ">" + _m(_outward(lv, 3, False), 3), "dBV", "level", bound=">", standing="clipped",
                          why="at least: " + CLIPPED_WHY)
        elif lv is not None:
            per[c] = cell(lv, _m(lv, 3), "dBV", "level", standing="measured")
        else:
            per[c] = dash(reason(x, c, "level") or "no reading")
    figures.append(_figure("level", "RMS level", per, True, 1, stim_id))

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
            per[c] = cell(x["thdn"], _m(x["thdn"], 1), "dB", "ratio", standing=st or "measured", why=why, alt=_pct(x["thdn"]),
                          **({"limitOf": "THD+N"} if st == "limited by the analyzer" else {}))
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
                per[c]["why"] = (f"almost all of it {names[d['most']]}" if share >= 0.995
                                 else f"{_made_pct(share)} % of it {names[d['most']]}")
    figures.append(_figure("thdn", "THD+N", per, True, 3, stim_id, graded=True))
    # its own qualification, short, on the card: a notch that departs from the standard's, by its Q and shape (the
    # engine's words whole in the cell and its Detail)
    read = [c for c in "LR" if per.get(c) and per[c].get("value") is not None]
    dep = [c for c in read if "departs" in str((C.get(c) or {}).get("notchWords") or "")]
    if dep:
        w = str(C[dep[0]]["notchWords"])
        figures[-1]["short"] = ("" if dep == read else f"{dep[0]}: ") + ", ".join(w.split(":")[0].split(", ")[:2]) + \
            ": departs from AES17-2020's notch"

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
                          why="at least: " + CLIPPED_WHY, alt=f"phase {_sg(x['phase'], 2)}°" if _ok(x.get("phase")) else "")
        else:
            ph = f"phase {_sg(x['phase'], 2)}°" if _ok(x.get("phase")) else ""
            per[c] = cell(x["gain"], _sg(x["gain"], 3), "dB", "db", standing="measured", alt=ph)
    figures.append(_figure("gain", "Gain", per, True, 5, stim_id))

    # Gain matching: R−L, its own sign convention said
    mt = res.get("match")
    per = {"R−L": dash(CLIPPED_WHY, "clipped")} if clipped else {"R−L": cell(mt["db"], _sg(mt["db"], 3), "dB", "db", standing="measured",
                       alt=f"phase {_sg(mt['deg'], 3)}°" if _ok(mt.get("deg")) else "", sign="right less left")
           if isinstance(mt, dict) and _ok(mt.get("db")) else dash("needs both channels playing")}
    figures.append(_figure("match", "Gain matching", per, True, 6, stim_id))

    # Crosstalk: driven → heard, never reversed
    xt = res.get("crosstalk")
    per = {}
    for d, k, fl, dp in (("L→R", "LR", "floorLR", "dpLR"), ("R→L", "RL", "floorRL", "dpRL")):
        if clipped:
            per[d] = dash(CLIPPED_WHY, "clipped")
        elif not isinstance(xt, dict):
            per[d] = dash("not measured in continuous mode" if res.get("live") else "not measured")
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
            ("thdnLevel", "THD+N as a level, at the analyzer's inputs", "thdnLevel", "dbv", 1), ("asym", "Peak asymmetry", "asym", "db", 2),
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
        figures.append(_figure("density:1000", "Noise spectral density at 1 kHz", per, False, 40, stim_id))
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
    out = {"source": "analogue", "stimuli": stimuli, "views": _analogue_views(res), "figures": figures,
           "missing": missing, "checks": checks}
    if eg:                                             # (what every level card is read against, said once above them)
        out["pageNote"] = f"Levels are the device's: the analyzer's readings less the {_sg(eg, 1)} dB DUT gain."
    return out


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
    dn = bound.strip() in (">", "≥")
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
    names = {"spectrum": "Spectrum", "bands": "RTA (octave spectrum)", "waveform": "Waveform", "transfer": "Transfer characteristic", "envelope": "Envelope",
             "spectrogram": "Spectrogram"}
    return [{"id": k, "name": n, "stimuli": ["tone"], "trace": "full" if g.get(k) else "none"} for k, n in names.items()]


# the analogue after-run checks: a check made before checks carried their own (an older run) keeps its words and level,
# and is never read as confirmed: ok is "noted", warn "cannot tell", bad "failed"
_LEVEL_WORD = {"ok": "noted", "warn": "cannot tell", "bad": "failed"}


# what a check of Noise & hum, Intermodulation or Readings over time kept without an id bears on, by the id its words
# are read as (dac.names.UNNAMED_CHECKS): the figures of its page (app.present_pages) it can move
UNNAMED_AFFECTS = {"run.clipped": ["*"], "mains.other": ["hum", "largestLine", "hiss", "imd", "npr"],
                   "imd.low_on_mains": ["imd", "d2", "d3", "higher", "worst", "best", "last"],
                   "imd.product_on_mains": ["imd", "d2", "d3", "higher", "worst", "best", "last"],
                   "imd.three_on_mains": ["imd", "d2", "d3", "beat"],
                   "imd.sidebands_on_mains": ["imd", "d2", "d3", "higher", "worst", "best", "last"],
                   "imd.bins_coarse": ["imd", "even", "odd"], "imd.hum_unread": ["noiseWith"],
                   "imd.hum_left": ["imd", "even", "odd", "noiseWith"], "imd.not_given": ["imd", "worst", "best", "at1pct"],
                   "npr.line_in_notch": ["npr"], "npr.near_mains": ["npr"], "npr.other_mains": ["npr"],
                   "imd.product_shared": ["imd", "d2", "d3", "higher"], "imd.product_unread": ["d2", "d3", "higher"],
                   "imd.unheard": ["*"], "imd.ungraded": [], "imd.stopped": [], "imd.short_of_target": [], "trend.stopped": []}


def _analogue_check(i: int, c: Dict[str, Any], meas: Optional[str] = None) -> Dict[str, Any]:
    cid = c.get("id")
    if cid is None:
        # (a check these pages keep without an id: read by its opening words as the check it is, its record untouched)
        cid, why = NM.unnamed_check(meas, c)
        if cid is not None:
            c = dict(c, reason=c.get("reason") or why, affects=c.get("affects") or UNNAMED_AFFECTS.get(cid, []))
    if cid == "sweep.stopped" and str(c.get("text") or "").startswith("Stopped during the noise floor"):
        c = dict(c, reason="floor-stopped")              # (kept before the floor's stop had a reason of its own)
    verdict = c.get("outcome") if c.get("outcome") in VERDICTS else _LEVEL_WORD.get(c.get("level"), "cannot tell")
    affects = list(c.get("affects") or [])
    fam, name, guards = NM.ANALOGUE.get(cid) or NM.ANALOGUE_UNNAMED
    if cid is None and re.match(r"The input clipped\b", str(c.get("text") or "")):
        name = "Input clipped"                       # (a clipped input kept without an id: its name only, as 0.17.0 kept it)
    d = NM.describe(fam, verdict, c.get("reason"))
    if cid is None and c.get("text"):
        # a note kept before checks were named: its own sentence says why (never "reason not recorded"), its label its
        # level's word
        d = dict(NM.describe_unreasoned(verdict) if verdict not in ("noted", "confirmed") else d, why=_first_sentence(c["text"]))
    return dict({"id": f"{cid or 'check'}:{i}", "family": fam, "name": name, "guards": guards, "topic": NM.topic(fam),
                 "verdict": verdict,
                 "symbol": VERDICTS[verdict], "channel": c.get("channel"), "affects": affects,
                 "material": c.get("level") == "bad" or verdict == "failed"
                             or (c.get("level") == "warn" and (bool(affects) or cid is None)),
                 "severity": c.get("level"), "coverage": f"channel {c['channel']}" if c.get("channel") else "the whole run",
                 "scope": "channel" if c.get("channel") else "run", "part": None, "stimulus": None,
                 "why": "", "evidence": {"head": [], "rows": [], "words": c.get("text") or ""}, "kept": cid is not None},
                **_said(d))


def _first_sentence(text: str) -> str:
    """A stored sentence as a check's why: its first sentence, its own words."""
    w = NM.said_words(str(text or "")).strip()
    m = re.match(r"(.+?[.!?])(\s|$)", w)
    return (m.group(1) if m else w)[:400]


def _said(d: Dict[str, Any]) -> Dict[str, Any]:
    """A check's result as the window says it (dac.names.describe): its label, mark and word, its words for a cell, and
    why and what to do where those are true."""
    return {"label": d["label"], "mark": d["mark"], "labelWord": d["word"], "cell": d["cell"], "tip": d.get("tip") or "",
            "whyWords": d["why"], "do": d["do"], "reason": d["reason"]}


# -- the DAC source -----------------------------------------------------------------------------------------------------

# the figures a DAC's Level & distortion shows on cards, in order: its headline keys first (dacanalyse HEADLINES), then
# polarity; every other reading of the page's own procedures is in "All readings"
_DAC_PROCS = ("aes17.thdn", "aes17.dynamic_range", "aes17.gain_matching", "aes17.polarity", "spectra.x1_spectra",
              "spectra.x2_figures", "spectra.x3_variants", "spectra.x13_folding", "lowlevel.x23_repeat")
_DAC_CARDS = ("thdn", "dynamicRange", "enob", "gainMatching", "polarityTwoTone")


def is_dsd(res: Optional[Dict[str, Any]]) -> bool:
    """A DSD run: by the format its record keeps, else (an older record that keeps none) by its procedures, DSD's own."""
    d = (res or {}).get("dac") or {}
    fmt = str(((d.get("record") or {}).get("format")) or d.get("format") or "")
    if fmt:
        return fmt.upper().startswith("DSD")
    return any(str(p.get("procedure") or "").startswith("dsd.") for p in d.get("results") or [])


def page_procedures(page: str, res: Optional[Dict[str, Any]] = None) -> tuple:
    """The procedures whose readings a DAC page shows as its figures: Level & distortion's own list, else the page's
    procedures (app.dacanalyse) less the checks, whose readings are their evidence; a DSD run of a page only a DAC
    plays, its DSD procedures."""
    if page == "thd":
        return _DAC_PROCS
    from . import dacanalyse as DA
    dsd = is_dsd(res)
    if dsd and (page in DAC_ONLY or page in CHECK) and f"{page}/dsd" in DA.PROCEDURES:
        page = f"{page}/dsd"
    return tuple(p for p in DA.PROCEDURES.get(page) or () if not p.startswith(("checks.", "turnback.", "path.")))


def _dac(res: Dict[str, Any], got: Dict[str, Any], page: str = "thd") -> Dict[str, Any]:
    from . import dacviews as DV
    procs = page_procedures(page, res)
    d = res.get("dac") or {}
    record = d.get("record") or {}
    levels = DV._Levels(res)
    tests = record.get("testLevels") or {}
    l1 = d.get("l1Dbfs")
    labels = NM.reading_labels(res)                # (a reading the registry doesn't name: by the label the run kept)
    stimuli = _dac_stimuli(tests, l1, record)
    if page in DAC_ONLY or page in CHECK:
        # (a page only a DAC plays: its parts named by what each is before anything of the record is named by them)
        from . import present_pages as PP
        PP.dac_stimulus_names(stimuli)
        PP.dac_only_names(stimuli, res)
        if page in CHECK:                              # (and the check's own parts: a bit toggled, the rate-check tone)
            from . import present_check as PC
            PC._names(stimuli, res)
    results = d.get("results") or []
    by_key: Dict[str, List[Dict[str, Any]]] = {}
    order: List[str] = []
    for p in results:
        if p.get("procedure") not in procs:
            continue
        for r in p.get("readings") or []:
            k = r.get("key")
            if k not in by_key:
                by_key[k] = []
                order.append(k)
            if not any((x.get("channel") or "") == (r.get("channel") or "") for x in by_key[k]):
                by_key[k].append(dict(r, procedure=p.get("procedure"), _parts=_part_names((p.get("record") or {}).get("parts"))))
    headline = list(d.get("headline") or []) if page == "thd" else []
    cards = [k for k in headline] + [k for k in _DAC_CARDS if k not in headline and k in by_key] if page == "thd" else []
    if page in DAC_ONLY or page in CHECK:
        # (an older record's headline reading kept only in channels: a figure, from them, as its old tile gave it)
        order += [k for k in d.get("headline") or [] if k not in by_key and k not in order
                  and any(_ok(((res.get("channels") or {}).get(c) or {}).get(k)) for c in "LR")]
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
                    # (a DAC reading's cell, its unit in its text once, as the channel's own reading has it)
                    per[c] = cell(float(v), (f"{b} " if b in ("<", ">") else "") + T.num(float(v), unit, toward=T.TOWARD.get(b)), unit,
                                  kind="dac", bound=b if b in ("<", ">") else None, standing="a bound" if b in ("<", ">") else None,
                                  why="a bound" if b in ("<", ">") else "")
        else:
            for r in rs:
                c = r.get("channel") or ""
                per[c or "LR"] = _dac_cell(r, levels, unverified)
            for c in [c for c in "LR" if per and "LR" not in per and c not in per]:
                # (an older record: this channel's figure kept only in channels, its bound in channelBounds, its unit
                # the other channel's reading's; as the old tile gave it)
                v = ((res.get("channels") or {}).get(c) or {}).get(k)
                b = ((d.get("channelBounds") or {}).get(c) or {}).get(k)
                unit = str(rs[0].get("unit") or "") or _unit_of(results, k)
                if not _ok(v):
                    per[c] = cell(None, "—", why="not read on this channel", standing="not measured")
                elif not unit:
                    per[c] = cell(None, "—", why="the result gave this figure without its unit", standing="not measured")
                else:
                    # (a DAC reading's cell, its unit in its text once, as the channel's own reading has it)
                    per[c] = cell(float(v), (f"{b} " if b in ("<", ">") else "") + T.num(float(v), unit, toward=T.TOWARD.get(b)), unit,
                                  kind="dac", bound=b if b in ("<", ">") else None, standing="a bound" if b in ("<", ">") else None,
                                  why="a bound" if b in ("<", ">") else "")
        stim = _dac_stimulus_of(rs[0] if rs else {"key": k}, tests, l1)
        if stim is None and k.startswith("repeat:"):            # a repeat: the stimulus of the figure it repeats
            base = next((f for f in figures if f["id"] == k.split(":")[1]), None)
            stim = base["stimulus"] if base else None
        name = NM.reading_name(k, labels)
        if k in ("polarityTwoTone", "polarityBurst"):
            name = "Polarity" if k in cards else {"polarityTwoTone": "Polarity, two tones", "polarityBurst": "Polarity, burst"}[k]
        f = _figure(k, name, per, k in cards, i + 1, stim)
        # its detail: its rows of the record, procedure by procedure, as every reading prints them, notes and all
        f["record"] = [{"title": _section_title(DV._procedure_title(str(p.get("procedure") or ""))),
                        "rows": [[_by_name(str(x), named0) for x in row] for row in DV._rows_of(rk, levels, True, once_k)],
                        **({"once": once_k} if once_k else {}),
                        "notes": [_by_name(_glitch_said(str(x), named0, (d.get("record") or {}).get("ranges") or {}), named0) for x in DV._notes_of(rk)]}
                       for p in results for rk in [[r for r in p.get("readings") or [] if r.get("key") == k]] if rk
                       for once_k in [[]]]
        figures.append(f)
    checks = dac_checks_named(res, got, stimuli, figures)
    named = dict({str(p.get("procedure")): _section_title(DV._procedure_title(str(p.get("procedure") or "")))
                  for p in results if p.get("procedure")}, **{x["id"]: x["name"] for x in stimuli})
    ranges = (d.get("record") or {}).get("ranges") or {}
    missing = [{"id": f["id"], "name": f["name"], "why": _one_why(f)} for f in figures if f["card"] and all(
        (x or {}).get("value") is None and (x or {}).get("text") in ("—", "") for x in f["per"].values())]
    record = []
    for sec in DV.report_section(res, pair=True):
        title = _section_title(sec.get("title") or "")
        record.append({"title": title, **({"family": NM.family(sec.get("title") or "")[0]}
                                           if NM.family(sec.get("title") or "")[0] else {}),
                       **({"once": list(sec["once"])} if sec.get("once") else {}),
                       # (the rows of typed words, marked where they were made (app.terms.Typed): every later pass, the
                       # window's too, leaves them as they are)
                       **({"typed": [i for i, row in enumerate(sec.get("rows") or []) if any(TM.is_typed(x) for x in row[1:])]}
                          if any(TM.is_typed(x) for row in sec.get("rows") or [] for x in row[1:]) else {}),
                       "rows": [[TM.Typed(x) if TM.is_typed(x) else str(x) for x in row] if any(TM.is_typed(x) for x in row[1:]) or str(row[0]).strip() in TYPED_ROWS else   # (a person's words, as written)
                                [_RECORD_KEYS.sub("", _by_name(str(x), named)) if i or not str(row[0]).startswith("Procedures whose parts")
                                 else str(x) for i, x in enumerate(row)] if not str(row[0]).startswith("Procedures whose parts") else
                                [row[0], "; ".join(SECTION_PLAIN.get(p.strip(), p.strip()) for p in str(row[1]).split(";"))] + list(row[2:])
                                for row in sec.get("rows") or []],
                       "notes": [_by_name(_glitch_said(str(x), named, ranges), named) for x in sec.get("notes") or []]})
    # (a signal's row opens with its kind, "zero", which is also the dithered part's code: each said as its own part)
    pnames = [x["name"] for x in stimuli]
    for sec in record:
        for row in sec["rows"]:
            if len(row) > 1 and str(row[0]).startswith("Signal "):
                own = str(row[0])[len("Signal "):]
                for other in pnames:
                    if other != own and own in pnames and str(row[1]).startswith(other + ","):
                        row[1] = own + str(row[1])[len(other):]
    record, shared = hoist_shared(record)
    return {"source": "dac", "stimuli": stimuli, "views": _dac_views(res, stimuli, (got or {}).get("display"), page), "figures": figures, "missing": missing,
            "checks": checks, "record": record, "recordShared": shared, "tones": _tones(results, tests, l1, levels, unverified)}


# the views a DAC run's graph can give (_dac_views), in their order
DAC_VIEW_NAMES = {"spectrum": "Spectrum", "density": "Spectral density", "checks": "Checks", "methods": "Methods",
                  "clock": "Clock timing"}


def dac_planned(m: str, dsd: bool = False, reach: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Before a DAC project's first run of page m (0.44.0): the cards a DAC run of it shows, empty, named as such a run
    names them, by the selection its presentation makes (_DAC_CARDS for Level & distortion; present_pages.DAC_FIGS,
    a format's own list, and at most CARDS_MOST cards on a page only a DAC plays); and the graph views it offers before
    any series is kept (Level & distortion's from DAC_VIEW_NAMES; none on the other pages, whose views follow what the
    run keeps). None for a page with no such selection: the stepped sweeps, a page a format has no form of, and the
    DSD forms of Level & distortion, Noise & hum and Intermodulation (cards worked out from the run)."""
    from . import present_pages as PP
    if dsd and m not in ("oob", "lowlevel"):
        return None
    if m == "thd":
        keys = list(_DAC_CARDS)
        names = {k: "Polarity" if k in ("polarityTwoTone", "polarityBurst") else NM.reading_name(k) for k in keys}
        views = [{"id": v, "name": n} for v, n in DAC_VIEW_NAMES.items()]
    elif m in TABLED and m not in ANALOG2:
        figs = PP.DAC_FIGS.get(f"{m}/dsd") if dsd else PP.DAC_FIGS.get(m)
        if not figs:
            return None
        keys = [k for k, card in figs if card]
        if m in DAC_ONLY:
            keys = keys[:PP.CARDS_MOST]
        names = {k: PP.dac_name(k) for k in keys}
        # (a DSD stream's noise above the band by the band it is read in, cut at the capture's reach, as a run names it)
        top = float(reach) if reach else 0.45 * 192000.0
        bands = {"ultra20to50k": (20000.0, 50000.0), "ultra40to100k": (40000.0, 100000.0), "ultraReach": (20000.0, top)}
        for k, (lo, hi) in bands.items():
            if k in names:
                names[k] = "Noise above the band, " + PP._hz_name(lo) + " to " + PP._hz_name(min(hi, top))
        views = []
    else:
        return None
    from .runpage import CARDS
    return dict({"measurement": m, "source": "dac", "views": views,
                 "figures": [{"id": k, "name": names[k], "card": True, "order": i + 1} for i, k in enumerate(keys)]},
                **({"cardsMost": len(keys)} if len(keys) > CARDS else {}))    # (every card of the set: the IMD page's)


def analogue_planned(m: str) -> Optional[Dict[str, Any]]:
    """Before an analogue project's first run of Level & distortion: the cards a run of a sine on both channels shows,
    empty, by the selection its presentation makes (_analogue), each with the tile it is drawn in. None for every other
    page (nothing is shown there before a run)."""
    if m != "thd":
        return None
    sine = {"tone": {"hz": 1000.0, "dbv": 0.0, "channels": "LR"}, "channels": {c: {"polarity": "same"} for c in "LR"}}
    figs = sorted((f for f in _analogue(sine, {})["figures"] if f["card"]), key=lambda f: f["order"])
    return {"measurement": m, "source": "analogue", "views": [],
            "figures": [{"id": f["id"], "name": f["name"], "card": True, "order": i + 1, "tile": FIGURE_TILE.get(f["id"])}
                        for i, f in enumerate(figs)]}


def dac_checks_named(res: Dict[str, Any], got: Dict[str, Any], stimuli: List[Dict[str, Any]],
                     figures: List[Dict[str, Any]], page: Optional[str] = None) -> List[Dict[str, Any]]:
    """A DAC run's checks as a page shows them (_dac_checks), each with the figures on its page it bears on, whether it
    is material, and its records and evidence named by the stimuli the page names (stimuli: {id, name}, a part each)."""
    from . import dacviews as DV
    d = res.get("dac") or {}
    record = d.get("record") or {}
    results = d.get("results") or []
    checks = _dac_checks(res, (got or {}).get("appVersion"), page=page, short_set=short_set(got))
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
            k["why"] = "bears on " + ", ".join(NM.reading_name(a, NM.reading_labels(res)) for a in at if a != "*")
    named = dict({str(p.get("procedure")): _section_title(DV._procedure_title(str(p.get("procedure") or "")))
                  for p in results if p.get("procedure")}, **{x["id"]: x["name"] for x in stimuli})
    ranges = record.get("ranges") or {}
    for k in checks:
        if k.get("reason") == "player-tones" and k.get("part") in names:
            k["stimulus"] = k["coverage"] = names[k["part"]]     # (a record with no level of its own kept: by its name)
        ev = k.get("evidence") or {}
        if ev.get("words"):                        # a procedure named by its display name, never its code
            ev = k["evidence"] = dict(ev, words=_by_name(str(ev["words"]), {c: n for c, n in named.items() if "." in c}))
        if ev.get("rows"):                         # a copy: the run's own record is never touched
            k["evidence"] = dict(ev, rows=[[_by_name(x, named) if isinstance(x, str) else
                                            {kk: _by_name(str(vv), named) for kk, vv in x.items()} if isinstance(x, dict) else x
                                            for x in r] for r in ev["rows"]])
        if k.get("compared"):
            k["compared"] = _by_name(k["compared"], named)
        sh = (k.get("evidence") or {}).get("shown")
        if sh and k["family"] == "continuity":
            # a row a record (made here from the run's figures, NM.continuity_shown): its tone and the input range it
            # was read on, as the run recorded them
            k["evidence"]["shown"] = dict(sh, rows=[list(record_parts(r[0], named, ranges)) + r[2:] for r in sh["rows"]])
        elif sh:
            k["evidence"]["shown"] = dict(sh, rows=[[_by_name(x, named) if isinstance(x, str) else x for x in r]
                                                    for r in sh["rows"]])
        if k.get("at") and k["family"] == "continuity":
            k["atNames"] = [record_name(a, named, ranges) for a in k["at"]]
    return checks


HOIST_MIN = 4             # a caveat said of this many readings or more is said once, above "All results"
HOIST_CHARS = 40          # ... where it is a caveat (a sentence), never a short setting ("detector RMS")
# a clause that carries a reading's own figure (a signed level, a frequency, a margin) stays with its reading
_FIGURED = re.compile(r"[−-]\d|\d+(?:\.\d+)? ?k?Hz\b|\d+\.\d+ ?dB")


def hoist_shared(record: List[Dict[str, Any]]) -> tuple:
    """What "All results" says once, above its tables: a departure from the standard repeated reading after reading,
    and a clause of the readings' notes repeated note after note, each with the number of readings it is said of (a
    reading a channel; a reading with four notes is one). The record itself is returned as it was: the window leaves these out where it
    draws them ([records unchanged], [{text, raw, kind, count}])."""
    deps: Dict[str, set] = {}
    clauses: Dict[str, set] = {}
    for si, sec in enumerate(record):
        owner = None
        for ri, r in enumerate(sec.get("rows") or []):
            if str(r[0]).strip() == "departs from" and len(r) > 1:
                deps.setdefault(str(r[1]), set()).add((si, owner))
            else:
                owner = ri
        for n in sec.get("notes") or []:
            head, body = _note_parts(str(n))
            for c in body:
                # (a reading a channel, as All results marks them and the notices count them: "(left)" and "(right)"
                # two readings; one reading's several notes one)
                clauses.setdefault(c, set()).add((si, head or n))
    # (a departure said as a sentence of its own, the low-pass comparison DSD requires: never "Departs from" before it)
    shared = ([{"text": t if t.startswith("The comparison through a low-pass") else "Departs from " + t, "raw": t,
                "kind": "departure", "count": len(k)}
               for t, k in deps.items() if len(k) >= HOIST_MIN]
              + [{"text": _plain_list(t if re.match(r"^dB", t) else t[:1].upper() + t[1:]), "raw": t, "kind": "clause",
                  "count": len(k)} for t, k in clauses.items()
                 if len(k) >= HOIST_MIN and len(t) >= HOIST_CHARS and not _FIGURED.search(t)])
    return record, shared


def _plain_list(text: str) -> str:
    """A run of whole numbers listed one by one ("2, 3, 4, …, 20") said as its ends ("2 to 20")."""
    def ends(m):
        xs = [int(x) for x in re.findall(r"\d+", m.group(0))]
        return f"{xs[0]} to {xs[-1]}" if xs == list(range(xs[0], xs[-1] + 1)) else m.group(0)
    return re.sub(r"\b\d+(?:, \d+){3,}\b", ends, text)


def _note_parts(n: str) -> tuple:
    """A reading's note, "<its name> (left): a; b; c", as its head and its clauses."""
    m = re.match(r"^(.*?\((?:left|right|both channels)\)): (.*)$", n, re.S)
    if not m:
        return "", [n]
    return m.group(1), [c for c in m.group(2).split("; ") if c]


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


# the procedures of the pages only a DAC plays (and their DSD forms) by their plain names, where the report's title is
# their code ("X14 jtest", "S5 ultrasonic"): the page names a section by what it reads
SECTION_PLAIN = {"X14 jtest": "The J-test", "X15 jitter": "Sidebands and skirts as jitter", "X6 waveform": "The low-level tone",
                 "X7 staircase": "The staircase", "X8 offset": "The tone on an offset", "X8 idle tones": "Idle tones",
                 "X27 truncation": "Truncation", "X9 wide": "A high tone, seen wide", "X10 filter": "The reconstruction filter",
                 "X11 impulse": "Impulse and step", "X12 peaks": "Intersample peaks (ISP)", "X13 folding": "Aliased harmonics",
                 "X25 compression": "Compression against frequency", "X23 repeat": "Repeatability", "Impulse step": "Impulse and step response",
                 "S5 ultrasonic": "DSD: noise above the band", "S6 filter": "DSD: the low-pass filter",
                 "S12 lowpass": "DSD: readings with and without the low-pass", "S15 above band": "DSD: what the stream carries above the band",
                 "S13 whose": "DSD: whose low-level noise", "S14 low level": "DSD: low-level linearity",
                 "S1 reference": "DSD: its output at 0 dB SA-CD", "S9 polarity": "DSD: polarity",
                 "S10 rates": "DSD: across rates", "S11 lock": "DSD: lock and switching",
                 "Toggle": "Active word length (bit toggle)", "Sublsb": "Sub-LSB tone",
                 "Dither": "Word-length reduction",
                 # (a DSD procedure's and a spectrum's title by what it reads, never its code: since 0.17.1)
                 "S2 highest": "DSD: the maximum input level", "S3 thdn": "DSD: THD+N", "S4 dynamic range": "DSD: dynamic range",
                 "S7 response": "DSD: frequency response", "S8 pairs": "DSD: intermodulation pairs", "Deemphasis": "De-emphasis",
                 "X16 pairs": "Intermodulation pairs", "X26 own noise": "The analyzer's own noise"}


def _section_title(title: str) -> str:
    """A report section's title as the page names it: a check's or a procedure's code put as its plain name."""
    if title in SECTION_PLAIN:
        return SECTION_PLAIN[title]
    fam, plain = NM.family(title)
    if fam is not None:
        return plain
    t = re.sub(r"^[KXS]\d+\s+", "", title).strip() or title
    return t[:1].upper() + t[1:]


def _distinct_columns(columns: Sequence[str], names: Dict[str, str]) -> List[Dict[str, str]]:
    """The by-tone table's columns, each by its part's name; two parts of one name (the known-distortion tones) told
    apart by number, "known distortion 1", "known distortion 2" (B, 0.39.0: never one head twice). A sweep's steps,
    named by a figure (a level, a frequency), stay as they are: the step's own head says the rest."""
    said = [names.get(p, p) for p in columns]
    seen: Dict[str, int] = {}
    out = []
    for p, n in zip(columns, said):
        if said.count(n) > 1 and not re.search(r"\d", n):
            seen[n] = seen.get(n, 0) + 1
            n = f"{n} {seen[n]}"
        out.append({"id": p, "name": n})
    return out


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
    below the maximum input level (L1)."""
    out = []
    sig = record.get("signals") or {}
    for part, t in tests.items():
        lvl = (t or {}).get("level")
        spec = ((sig.get(part) or {}).get("spec")) or {}
        fmt = spec.get("fmt") or ("dsd" if str(part).startswith("dsd:") else "pcm")    # (a DSD part by its code where no spec was kept)
        kind = spec.get("kind")
        what = "" if kind in (None, "sine") else ", " + str(kind).replace("-", " ").replace("_", " ")
        ref = (t or {}).get("reference") or "L1"
        # (digital zero by what it is: the dither alone, or codes of exactly zero; never two parts named alike)
        name = (("all-zero codes" if spec.get("zero") == "codes" or spec.get("dither") == "off" else "digital zero, dither alone")
                if kind == "zero" else NM.level_name(lvl, fmt) + what)
        out.append({"id": part, "name": name, "kind": kind,
                    "level": None if lvl is None else {"value": float(lvl), "unit": "dB SA-CD" if fmt == "dsd" else "dBFS"},
                    "re": None if (t or {}).get("levelRe") is None else {"value": float(t["levelRe"]), "unit": "dB re " + ref,
                                                                           "reference": ref},
                    "hz": spec.get("freq"), "default": False, "belowL1": False})
    out.sort(key=lambda s: -(s["level"]["value"] if s["level"] else -1e9))
    best = next((s for s in out if s["re"] and s["re"]["reference"] == "L1" and abs(s["re"]["value"] + 1.0) < 1e-6), None)
    if best:
        best["belowL1"] = True                             # 1 dB below the maximum input level: said so on the page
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
        q = "analyzer input's polarity unverified" if unverified else ""
        return cell(float(v), word, "", "word", standing=standing or ("not judged" if unverified else None),
                    why="; ".join(x for x in (q, why) if x), word=word, degrees=float(v))
    zeros = T.full(r.get("key"))
    text = (f"{b} " if b else "") + (T.num(float(v), unit, zeros=zeros) if not b else T.bound(b, float(v), unit, zeros=zeros).split(" ", 1)[1])
    if T.own_limit(r.get("key"), b):
        text = T.at_most(float(v), unit)
    vv = levels.volts(float(v), unit, str(r.get("channel") or ""), T.TOWARD.get(b), str(r.get("key") or "")) if unit in DV.LEVEL_UNITS else None
    alt = ((f"{b} " if b else "") + vv) if vv else ""
    if not alt and unit == "dB" and str(r.get("key") or "").split(":")[0] in PCT_KEYS:     # THD and THD+N: % beside dB
        alt = _pct(_outward(float(v), 2, b == "<") if b else float(v), f"{b} " if b else "")
    # the range beside a verified harmonic, as the reading carries it: a field of its own, never the interval
    vr = r.get("vectorRange")
    ok_vr = isinstance(vr, (list, tuple)) and len(vr) > 1 and _ok(vr[1])
    extra = {"vectorRange": [float(vr[0]) if _ok(vr[0]) else None, float(vr[1])]} if ok_vr else {}
    # the interval or range a figure lies in, as its standing's words say it, to stand beside the figure on a card
    span = why.split("; ", 1)[1] if "; " in why else why if standing == "between" else ""
    of = limit_of(r)
    if of:
        extra["limitOf"] = of
    c = cell(float(v), text, unit, "dac", bound=b, interval=[None if iv[0] is None else float(iv[0]), None if iv[1] is None else float(iv[1])] if iv else None,
             standing=standing if standing in STANDINGS else (standing and "not judged"), why=why, alt=alt, span=span, **extra)
    if c.get("standing") == "limited by the analyzer":
        # (C6, A15, 0.39.0: the reading's own words, whole for Detail, and the card's few from them: limited_why)
        said = str((r.get("standing") or {}).get("text") or "").strip()
        if said:
            c["whyWhole"], c["why"] = said, said
        limited_why(c)
    return c


REDUCED = "remainder floor and fitted lines"
REDUCED_WHY = "the raw capture was not saved: what the run saved is drawn, the floor left after the fitted tones and each tone as a stem"


# the names of the views the other DAC pages keep of their own (app.dacviews), plain and distinct
PAGE_VIEW_NAMES = {"phase": "Deviation from linear phase", "delay": "Group delay", "imd": "Products, pair by pair",
                   "three": "Three-tone spectrum",
                   "mtdist": "Multitone TD+N vs frequency", "impulse": "Impulse response", "stability": "Gain over time", "clock-s-ns": "Clock timing over time",
                   "lowpass": "With and without the low-pass",
                   "autocorr": "Autocorrelation"}


def _dac_views(res: Dict[str, Any], stimuli: List[Dict[str, Any]], display: Optional[Dict[str, Any]] = None,
               page: str = "thd") -> List[Dict[str, Any]]:
    """The graph's views and, for each, what it holds of each stimulus: "full" where the spectrum can be drawn from
    the raw capture (display, by part: a display product), "reduced" where only what the run kept is there (the
    remainder floor and fitted lines, from its views or, older, its procedures' series), "none" for a stimulus with no
    trace kept. The views of an older run's own names (spectrum-near, spectrum-log) are the one spectrum zoomed or on a
    log axis: they are not views of their own here."""
    views = ((res.get("graph") or {}).get("views")) or {}
    procs = (res.get("dac") or {}).get("results") or []
    shown = ((display or {}).get("spectrum")) or {}
    three_full = False
    if page == "imd":
        # (0.50.0) the three tones' capture is drawn in a view of its own, Three-tone spectrum; (0.52.0) the Spectrum view
        # draws each other signal of the set from its raw capture, as Three-tone spectrum draws the three tones
        three_full, shown = bool(shown.get("threetone")), {k: v for k, v in shown.items() if k != "threetone"}
    names = DAC_VIEW_NAMES
    out = []
    spectrum_keys: List[str] = []
    for vid, name in names.items():
        own = [vid] + (["spectrum-near", "spectrum-log"] if vid == "spectrum" else [])
        keys = [s.get("key") or "" for v in own for s in (views.get(v) or {}).get("series") or []]
        if not keys:
            keys = [s.get("key") or "" for p in procs for s in p.get("series") or [] if s.get("view") in own]
        kept = [s["id"] for s in stimuli if any(f":{s['id']}:" in k or k.endswith(f":{s['id']}") for k in keys)]
        if vid == "spectrum":
            spectrum_keys = keys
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
                out.append({"id": "kept", "name": "Fitted signal and residual", "trace": "reduced", "stimuli": kept,
                            "per": {s["id"]: ("reduced" if s["id"] in kept else "none") for s in stimuli}, "reduced": REDUCED})
    if page != "thd":
        # the other pages' own views, each of the run's series: a spectrum the run kept with no tone's raw capture to
        # draw is drawn as the run kept it, whole
        for o in out:
            # (Noise & hum's spectrum is the run's own of digital zero, as its page drew it: no tone's capture in its
            # place, a tone being the least of what it plays)
            # (and a page only a DAC plays: its spectrum is its procedure's own, drawn as the run kept it, never one tone's
            # capture: nothing of its recording is read for it)
            # (an older run's spectrum kept only by its procedure, "jtestSpectrum:L", no part in its key: the same)
            if o["id"] == "spectrum" and (o["trace"] == "none" or page == "noise" or page in DAC_ONLY) and (
                    (views.get("spectrum") or {}).get("series") or ((page in DAC_ONLY or page in CHECK) and spectrum_keys)):
                o.update(trace="reduced", stimuli=None, per=None, reduced=None)
        if page == "noise" or page in DAC_ONLY:
            out = [o for o in out if o["id"] != "kept"]
        if three_full and "three" not in views:
            # (0.50.0: the three tones' capture drawn though no product stood over the noise to be kept as a stem)
            views = dict(views, three={"title": "three"})
        kept_only = {str(s.get("view")): {"title": str(s.get("view"))} for p in procs for s in p.get("series") or []
                     if s.get("view") and str(s.get("view")) not in views} if page in DAC_ONLY or page in CHECK else {}
        # (the check page too: an older check's series kept only by its procedure has a view to select it)
        for vid, v in list(views.items()) + list(kept_only.items()):
            if vid in names or vid in ("spectrum-near", "spectrum-log") or any(o["id"] == vid for o in out):
                continue
            out.append({"id": vid, "name": PAGE_VIEW_NAMES.get(vid) or str(v.get("title") or vid).split(":")[0],
                        "trace": "full" if vid == "three" and three_full else "reduced", "stimuli": None, "per": None,
                        "reduced": None})
    if page in DAC_ONLY:
        # a page only a DAC plays: its own views first, in the order its Graph setting lists them, a view with nothing
        # kept left out; two views of one name told apart by what they draw
        from . import plots as PL
        own = list((PL.DAC_VIEW_MAP.get(page) or {}).values())
        out = [o for o in out if o["trace"] != "none" or (o.get("stimuli") or [])]
        # (the DAC's clock, read beside every page's own, last)
        out.sort(key=lambda o: own.index(o["id"]) if o["id"] in own else len(own) + (1 if o["id"] == "clock" else 0))
        for o in out:
            # (a view of another quantity of one of its views, "compression-hz-db-re-the-total": that view's name and
            # what it draws, "Compression, residual re the total (dB re the total)")
            title = str(((views.get(o["id"]) or {}).get("title")) or "")
            base = next((x for x in out if o["id"] != x["id"] and o["id"].startswith(x["id"] + "-")), None)
            if base is not None and ": " in title:
                # (short, its unit said once: "Spectrum, dBc", "Compression, residual", never "level re the tone (dBc)")
                what = title.split(": ", 1)[1].split(" against ")[0]
                unit = re.search(r"\(([^)]+)\)\s*$", what)
                words = re.sub(r"\s*\([^)]*\)\s*$", "", what)
                words = re.sub(r"\s+re the [\w ]+$", "", words).strip()
                short = unit.group(1) if unit and re.match(r"^level\b", words, re.I) else words.split(", ")[-1]
                o["name"] = base["name"] + ", " + (short[:1].lower() + short[1:] if not re.match(r"^d?B|^[A-Z]{2}", short) else short)
            # (what the Graph setting lists, and the clock, in the row; the rest folded under More, none lost)
            o["more"] = o["id"] not in own and o["id"] != "clock"
        if not any(o["id"] in own for o in out):
            for o in out:                              # (a run whose views are none of the setting's, a DSD run's: all in the row)
                o["more"] = False
    return out


def _one_why(f: Dict[str, Any]) -> str:
    """A figure's reason in one: the channels' own where they agree, else each named."""
    ws = [(c, (x or {}).get("why") or "") for c, x in f["per"].items()]
    if len({w for _, w in ws}) == 1:
        return ws[0][1]
    return "; ".join(f"{c}: {w}" for c, w in ws if w)


WORD_CODES = ("floor", "square", "slow", "wide", "impulse", "staircase", "trunc", "left", "right", "n")   # ("n": the dither check's N + 1 tone, a letter of its formulas too)


_PAIR_SAID = re.compile(r"\b(?:(?P<the1>the )?pair “?(?P<named>hf|mod)”?(?![\w-])|(?<![\w:-])(?P<bare>hf|mod)(?= [<>≤≥] )|"
                        r"(?P<the2>the )?pair (?P<pair>\d[\d.]*k?-\d[\d.]*k?)(?![\w-])|(?<![\w:-])(?P<code>60-7k|19-20k|700-1700)(?![\w-]))")


def _pair_said(m: "re.Match") -> str:
    """An intermodulation pair's code in a record's words, as the pair it is ("pair 19-20k": "the pair of 19 kHz and
    20 kHz"; "pair hf": "the high-frequency pair")."""
    from . import dacsource as DS

    def tones(code: str) -> str:
        return DS.part_words("pair:" + code)[len("Two tones, "):]
    if m.group("named"):
        return ("the " if m.group("the1") else "") + tones(m.group("named"))
    if m.group("bare"):
        return tones(m.group("bare"))
    if m.group("pair"):
        return ("the pair of " if m.group("the2") else "pair of ") + tones(m.group("pair"))
    return tones(m.group("code"))


def _by_name(text: str, named: Dict[str, str]) -> str:
    """A record's name with each part's code put as the stimulus it played ("t1 one range up": "−1 dBFS one range up")."""
    text = _PAIR_SAID.sub(_pair_said, str(text))
    if any("-" in c for c in named):               # (a code as the record's words print it, its minus sign U+2212)
        named = dict(named, **{c.replace("-", MINUS): n for c, n in named.items() if "-" in c and c.replace("-", MINUS) not in named})
    codes = sorted(named, key=len, reverse=True)
    if not codes:
        return text
    rx = re.compile(r"(?<![\w-])(" + "|".join(re.escape(c) for c in codes) + r")(?![\w-])")

    def put(m: "re.Match") -> str:
        code, at = m.group(1), m.start()
        name = named[code]
        # (a part whose code is a word of the language, "floor", "square": its name only where the words name a part,
        # "the record of floor", "around floor:", or the whole text; never the word in a sentence, "the floor")
        if code in WORD_CODES and text.strip() != code and not re.search(r"(?:record of|records of|around|parts?|played|at|Signal|Points of|Digest of|Level figures of|line of) $", text[:at]) \
                and not text[m.end():].startswith(":"):
            return code
        # (a one-letter code, the dither check's "n": named only where the words name a signal, never a person's own
        # word or a letter of a formula)
        if len(code) < 2 and not re.search(r"(?:record of|records of|around|Signal|Points of|Digest of|Level figures of) $", text[:at]):
            return code
        # (one pass, so a name is never named again; and never inside the words of its own name already there:
        # "digital zero" stays itself, never "digital digital zero")
        for k in [i for i in range(len(name)) if name.startswith(code, i) and i > 0]:
            if text[max(0, at - k):at].lower() == name[:k].lower():
                return code
        return name
    return rx.sub(put, text)


def _figure_key(key: str) -> str:
    """The figure a check's own reading of it stands for: "k1Thdn:t0" is THD+N's ("thdn"), "k1H2:t0" H2's."""
    code = key.split(":")[0]
    m = re.fullmatch(r"k\d+([A-Z]\w*)", code)
    return (m.group(1)[0].lower() + m.group(1)[1:]) if m else code




def short_set(got: Optional[Dict[str, Any]]) -> bool:
    """Whether the run chose the shorter set of path checks (its settings, "Path checks": "Rate, level and continuity")."""
    st = (got or {}).get("settings") if isinstance((got or {}).get("settings"), dict) else {}
    return str(((st.get("dac") or {}) if isinstance(st.get("dac"), dict) else {}).get("checks") or "") == "Rate, level and continuity"


# the word a run stored for a check, as the window says it: on the check page the row's word is this one, whatever its
# reason (a reason explains the word, never changes it)
STORED_LABEL = {"confirmed": "confirmed", "failed": "failed", "not shown": "missing", "cannot tell": "inconclusive",
                "noted": "noted", "not applicable": "none"}


# the checks the shorter set of path checks does not play (app.dacsource: the word-length checks, only with "All")
SHORT_SET_SKIPS = ("wordlength", "sublsb", "dither")


def _stored_word(item: Dict[str, Any], word: str) -> None:
    """A check's label put back to the word the run stored (the check page's rule), its reason's words kept beside it."""
    label = STORED_LABEL.get(word)
    if label is None or item.get("family") in ("limited", "own", "notbuilt"):     # (a standing, or never built: its own)
        return                                      # (a standing, not a check's word: its own label)
    mark, said = NM.LABELS[label]
    item.update(label=label, mark=mark, labelWord=said)


def _several_said(fam: Optional[str], words: str, reasons: Dict[str, Any]) -> Dict[str, str]:
    """A check whose members fell short for different reasons, said as counts (never "several reasons"): continuity by
    its records ("no break in 17 of 30 records; 13 could not show one"); another by its members' reasons, each counted;
    what to do, its members' first."""
    codes = [c for v in (reasons or {}).values() for c in NM._codes(v) if c in NM.REASONS]
    do = next((NM.REASONS[c]["do"] for c in sorted(set(codes), key=lambda c: NM.LABEL_ORDER.index(NM.REASONS[c]["label"]))
               if NM.REASONS[c]["do"]), "")
    if fam == "continuity":
        m = re.search(r"in (\d+) of (\d+) records", words)
        if m:
            ok_, of = int(m.group(1)), int(m.group(2))
            # (each class as the record counts it: "10 could not show a slip of one frame; 3 could show no slip at all")
            parts = [x.strip().rstrip(".") for x in words.split(";")[1:]
                     if re.match(r"\s*\d+ (?:could not show|could show no slip|(?:is|are) not judged|(?:has|have) a (?:disturbed|small difference))", x)]
            # (its cell short: "10 could not show one frame, 3 could show no slip at all", never a bare "3 none")
            short = [re.sub(r" could not show a slip of one frame$", " could not show one frame", x) for x in parts]
            cell = ", ".join(short) if parts else "no break shown"
            why = f"No break in {ok_} of {of} records; " + "; ".join(parts) + "." if parts else ""
            return {"cell": cell, "whyWords": why, "do": do}
    counts: Dict[str, int] = {}
    for c in codes:
        counts[NM.REASONS[c]["cell"]] = counts.get(NM.REASONS[c]["cell"], 0) + 1
    said = "; ".join(f"{w} ({n})" for w, n in counts.items())
    return {"cell": said if len(said) <= 40 else f"{len(codes)} reasons, each in its evidence", "whyWords": said + "." if said else "",
            "do": do}


# a failed path check's fault, on the check page (the other pages name it as they did): true of every branch that fails
# it; the channels' by where each tone arrived
PATH_FAULTS = {"level": "Output level differs", "wordlength": "Fewer bits in use", "sublsb": "Lowest bits changed",
               "dither": "Path shortens words", "rate": "Rate check failed", "dop": "DoP not locked",
               "dsdlock": "DoP not locked", "deemphasis": "De-emphasis applied", "readback": "Device reports otherwise"}


def finding_of(r: Dict[str, Any]) -> Optional[str]:
    """A check named for the fault it looks for (dac.names.FAULT_NAMED): what it found, said with its verdict: "none
    found" where it passed, where it failed its reason's short words, else its fault's, else "found"; None otherwise."""
    if r.get("family") not in NM.FAULT_NAMED:
        return None
    if r.get("label") == "confirmed":
        return NM.none_found(r.get("family"))
    if r.get("label") != "failed":
        return None
    fault = str(r.get("fault") or "")
    cell = r.get("cell") if r.get("cell") not in (None, "", r.get("labelWord")) else (fault[:1].lower() + fault[1:]) or None
    return NM.finding_failed(r.get("family"), cell, r.get("labelWord"))


def failed_head(r: Dict[str, Any]) -> str:
    """A failed check's notice head (and so the run's flag): a check whose name is the fault by its name alone
    (dac.names.FAULT_IS_NAME), one named for the fault it looks for with its finding, a path check by its fault, any
    other "<name> failed", never a property's name alone."""
    where = r.get("where") or ""
    if r.get("family") in NM.FAULT_IS_NAME:
        return r["name"] + where
    if r.get("finding"):
        return NM.with_finding(r["name"], r["finding"]) + where
    return (r["fault"] + where) if r.get("fault") else f"{r['name']} failed{where}"


def failed_line(r: Dict[str, Any]) -> str:
    """A failed check as the checks line names it ("1 failed: …"): one named for the fault it looks for with its
    finding, a check with a fault by it, one whose name is the fault (the same list) by its name alone, any other
    "<name> failed"."""
    where = r.get("where") or ""
    if r.get("finding"):
        return NM.with_finding(r["name"], r["finding"]) + where
    if r.get("fault"):
        return r["fault"] + where
    return r["name"] + ("" if r.get("family") in NM.FAULT_IS_NAME else " failed") + where


def _fault(fam: Optional[str], reason: Optional[str], f: Dict[str, Any]) -> Optional[str]:
    if fam == "channels":
        if reason == "channels-mixed":
            return "Channels mixed"
        if reason == "channels-crossed":
            return "Channels crossed"
        sides = NM.channel_sides(f)
        side = next((x for x, w in sides.items() if w == "other"), None)
        return (f"{side.capitalize()} tone on the {'right' if side == 'left' else 'left'} input" if side else
                "Left and right not in order")
    if fam == "rate" and reason == "resampled":
        return "Path resampled"
    if fam == "rate" and reason == "reference-missing":
        return "997 Hz reference missing"
    if reason == "dsd-hiss":
        return "Hiss or no tone from DSD"
    return PATH_FAULTS.get(fam)


def _pilots_kept(f: Dict[str, Any], shown: Dict[str, Any]) -> None:
    """On the check page, a record whose flags or doubts are its row keeps its timing tones' own word and finding too
    (the old page's pilot rows): beside the row's whole finding."""
    parts = NM._parts_of(f)
    for i, row in enumerate(shown.get("rows") or []):
        x = parts.get(row[0]) if isinstance(parts.get(row[0]), dict) else None
        pl = (x or {}).get("pilots") if isinstance((x or {}).get("pilots"), dict) else None
        if not pl or not ((x or {}).get("flags") or (x or {}).get("doubts")):
            continue
        word = pl.get("word") if pl.get("word") in NM.PILOT_WORDS else "no word the program knows"
        text = str(pl.get("text") or "").strip()
        for w in NM.PILOT_WORDS:
            if text.lower().startswith(w + ": "):
                text = text[len(w) + 2:]
        said = f"the timing tones around it: {NM.LABELS[STORED_LABEL[word]][1] if word in STORED_LABEL else word}" + (f", {text}" if text else "")
        more = shown.setdefault("more", [None] * len(shown["rows"]))
        if text and text[:40] in str(more[i] or row[5] or ""):
            continue                                    # (its row is already the timing tones' own finding)
        more[i] = "; ".join(x for x in ((more[i] or row[5]), said) if x)


def _dac_checks(res: Dict[str, Any], version: Optional[str] = None, page: Optional[str] = None,
                short_set: bool = False) -> List[Dict[str, Any]]:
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
        t = tests[part] or {}
        fmt = ((sig.get(part) or {}).get("spec") or {}).get("fmt") or (
            "dsd" if str(t.get("unit") or "").endswith("SA-CD") or str(part).startswith("dsd:") else "pcm")
        return NM.level_name(t.get("level"), fmt)

    out = []
    seen = set()
    recorded = not NM.predates_reasons(version)
    check_page = page in CHECK                     # (the check page's own names, reasons and words: no other page's)
    copies = set()                                 # the run's list repeats each procedure's check in these words
    for p in d.get("results") or []:
        for k in p.get("checks") or []:
            name = k.get("name")
            n = str(name or "")
            copies.add(W.minus(f"{n[:1].upper() + n[1:]} {k.get('word')}: {k.get('detail')}"))
            # (a check said twice in one procedure's list is listed once; two of one name, the staircase's left and
            # right, are two)
            once = (p.get("procedure"), name, k.get("word"), k.get("detail"), json.dumps(k.get("figures"), sort_keys=True, default=str))
            if once in seen:
                continue
            seen.add(once)
            ev = k.get("evidence") or {}
            fam, plain = (ev.get("family"), ev.get("name")) if ev and ev.get("family") else NM.family(name)
            if check_page and fam is None and n in NM.CHECK_PAGE_FAMILIES:
                fam = NM.CHECK_PAGE_FAMILIES[n]        # (a check the registry keeps unnamed, named on this page)
            plain = NM.FAMILIES[fam][0] if fam in NM.FAMILIES else plain       # (its name now, never the one kept)
            word = k.get("word") if k.get("word") in VERDICTS else "cannot tell"
            # (the two-ranges check as its evidence reads: nothing to compare is quiet, noted; a channel with nothing
            # to compare beside confirmed ones is no reservation: confirmed. NM.ranges_outcome)
            outcome = NM.ranges_outcome(k)
            if outcome:
                word = outcome
            part = ev.get("part") if ev else None
            part = part or NM.code_in(name, tests)
            stim = (ev.get("stimulus") or {}).get("name") if ev else None
            stim = stim or stim_of(part)
            # a check of one quantity of several at a stimulus ("two methods (THD+N, t60)"): the quantity in its name
            what = [x.strip() for x in re.findall(r"\(([^)]*)\)", str(name))[:1] for x in x.split(",")
                    if x.strip() and NM.code_in(x.strip(), tests) is None and x.strip() not in tests]
            if what and fam in ("methods",):
                plain = f"{what[0]}: FFT vs filters"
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
            shown = None
            if fam == "continuity":
                rows = {"head": NM.CONTINUITY_HEAD, "rows": NM.continuity_rows(f, reasons)}
                shown = NM.continuity_shown(f, reasons)
                if check_page:
                    _pilots_kept(f, shown)
            elif fam == "own":
                why = lambda key: ", ".join(NM.REASONS[c]["cell"] for c in NM._codes(reasons.get(key)) if c in NM.REASONS)   # noqa: E731
                short = [(key, r) for key, r in NM.own_rows(f, NM.reading_labels(res)) if (f.get("standings") or {}).get(key) != "verified"]
                rows = {"head": ["Result", "Channel", "Standing", "Why"], "rows": [r + [why(key)] for key, r in short]}
                shown = {"head": ["Result", "Channel", "Status", "Why"],
                         "rows": [[_plain_label(r[0]), r[1], OWN_STANDING_SAID.get(r[2], r[2]), why(key) or NM.NOT_RECORDED]
                                  for key, r in short]}
            else:
                rows = ev.get("rows") if ev else None
                if fam in NM.TABLED:
                    shown = NM.evidence_table(fam, f, unit=METHOD_UNITS.get(what[0]) if what else None)
                    shown = shown if shown.get("rows") else None           # (an older record: the rows it kept)
            words = str(k.get("detail") or "")
            if fam == "continuity" and rows and word == "failed" and any(
                    str(r[2]).startswith(NM.LABELS["failed"][0]) for r in rows.get("rows") or []):
                words = ""                         # each record's finding is its row: never said again above them
            item = {"id": f"{p.get('procedure')}#{len(out)}", "family": fam, "name": plain, "guards": NM.guards(fam),
                    "topic": NM.topic(fam),
                    "scope": "channel" if channel else NM.scope(fam) if not (NM.scope(fam) == "tone" and part is None) else "run",
                    "verdict": word, "symbol": VERDICTS[word], "stimulus": stim, "part": part, "channel": channel,
                    "coverage": stim or (f"channel {channel}" if channel else "the whole run"),
                    "affects": affects, "standings": bool(aff.get("standings")), "material": False, "severity": word,
                    "why": "", "evidence": dict(_evidence(rows, words, bool(words) and word == "failed"),
                                                **({"shown": shown} if shown else {})),
                    "kept": bool(ev) or bool(words),
                    "reasons": reasons, "count": _count(fam, f)}
            if fam == "own":
                item["standingsSaid"] = {key: STANDING_SAID.get(w, w) for key, w in (f.get("standings") or {}).items()}
                item["judged"] = len(f.get("standings") or {})
                # how near the input range's top the characterisation's harmonics reach, as the figures' own words
                # say where one was held from a quieter tone (dac.meas.aes17.with_held)
                short = {key for key, w in (f.get("standings") or {}).items() if w == "not judged"}
                held = [float(m.group(1)) for r in p.get("readings") or [] if f"{r.get('key')}|{r.get('channel') or ''}" in short
                        for w in list(r.get("notes") or []) + [((r.get("standing") or {}).get("text") or "")]
                        for m in [re.search(r"held from (\d+(?:\.\d+)?) dB under the range", str(w))] if m]
                # (only where every reading not judged was held so: one missing for another cause is not said so)
                held_all = len(held) >= len(short) and all(
                    any("held from" in str(w) for w in list(r.get("notes") or []) + [((r.get("standing") or {}).get("text") or "")])
                    for r in p.get("readings") or [] if f"{r.get('key')}|{r.get('channel') or ''}" in short)
                item["heldUnder"] = min(held) if held and held_all else None
            reason = k.get("reason")
            if check_page and not reason:
                # (a path check keeps no reason of its own: the one its own figures say, where they say one; one that
                # came back with none of the four words: no answer the program knows, never a word given it)
                reason = "no-word" if k.get("word") not in VERDICTS else NM.path_reason(fam, word, f)
            if check_page and reason == "not-measured" and short_set and fam in SHORT_SET_SKIPS:
                reason = "not-played"                   # (the shorter set of path checks chosen: not played, no fault)
            item.update(_said(NM.describe(fam, word, reason, reasons)))
            if outcome == "noted":
                item["nothingToCompare"] = True        # (quiet: it never outranks a member that compared)
            if item["label"] == "unrecorded" and recorded:
                item.update(_said(NM.describe_unreasoned(word)))
            if check_page:
                _stored_word(item, word)
                if reason == NM.SEVERAL:
                    item.update(_several_said(fam, str(k.get("detail") or ""), reasons))
                if word == "failed" and _fault(fam, reason, f):
                    item["fault"] = _fault(fam, reason, f)
            item.update(_family_said(fam, item, f))
            if reason == "not-played":                  # (one word for it everywhere on the page: not played, never "not checked")
                item.update({"labelWord": "not played", "cell": "with the shorter set of checks"})
            if reason in NM.NOT_JUDGED and word != "failed":   # (given and not judged: never "not checked")
                item["labelWord"] = NM.NOT_JUDGED[reason]
                item["whyWords"] = _first_sentence(k.get("detail")) or item["whyWords"]     # (what it read, in its own words)
                if item["whyWords"] == item["evidence"].get("words"):                       # (said once: as its evidence)
                    item["whyWords"] = ""
            if fam == "continuity" and word == "failed":
                # where it failed: the records the producer flagged, by name (a part's code is put as its tone below)
                # (a run kept before reasons: the records that kept flags of their own)
                item["at"] = ([r for r, v in reasons.items() if {"flagged", "slip", "timing-step"} & set(NM._codes(v))]
                              or [n for n, x in NM._parts_of(f).items() if isinstance(x, dict) and x.get("flags")])
            out.append(item)
    for i, c in enumerate(res.get("checks") or []):
        text = str(c.get("text") or "")
        cid = NM.run_check_id(c)
        if cid is None and W.minus(text) in copies:
            continue                               # a procedure's check, already listed as its producer gave it
        word = c.get("outcome") if c.get("outcome") in VERDICTS else _LEVEL_WORD.get(c.get("level"), "cannot tell")
        fam = NM.RUN_CHECKS.get(cid)
        # (a family of the analogue pages' checks where the run's own check is theirs: Three-tone's products on the mains)
        plain = NM.FAMILIES[fam][0] if fam in NM.FAMILIES else next(
            (v[1] for v in NM.ANALOGUE.values() if v and v[0] == fam), NM.UNKNOWN_CHECK) if fam else NM.UNKNOWN_CHECK
        part = c.get("part") or NM.code_in(text, tests)
        stim = stim_of(part)
        reason = c.get("reason") or NM.RUN_REASONS.get(cid)
        # the capture a stream check names ("t0, one range up"), as continuity names its records: one capture, one name
        cap = re.search(r"record of (.+?): ", text.replace("the first range read again", "read again")) \
            if cid in ("stream.slip", "stream.glitch") else None
        rows = None
        if cid == "reading.limited":
            m = NM.RUN_WARNINGS[0][0].search(text)
            st = m.group("st") if m else ""
            reason = reason or ("analyzer-limited" if st == "limited by the analyzer" else "signal-limited" if st else None)
            r0 = _reading_of(d, c)
            # (a reading the registry doesn't name: by the label the run kept for it, never "a reading of this run")
            label = NM.reading_name(str(c["reading"]), {str(c["reading"]).split(":")[0]: str(r0.get("label") or "")} if r0 else None) \
                if c.get("reading") else (m.group("label") if m else text)
            of = limit_of(r0) if r0 else None
            margin = ((r0 or {}).get("standing") or {}).get("marginDb")
            ch = c.get("channel") or (m.group("ch") if m and m.group("ch") else "")
            rows = {"head": ["Result", "Channel", "Standing", "Figure"],
                    "rows": [[label, ch, st or "", m.group("value") if m else ""]]}
            shown = {"head": ["Result", "Tone", "Channel", "Figure", "Limited by", "Result vs what limits it"],
                     "numeric": [3, 5],
                     "rows": [[_plain_label(label), stim_of(part) or "", ch, m.group("value") if m else "",
                               STANDING_WORDS(st, of) if st else "", NM._fixed(margin, signed=True) if _ok(margin) else T.DASH]]}
        item = {"id": f"{cid or 'check'}:{i}", "family": fam or cid, "name": plain, "guards": NM.guards(fam),
                "topic": NM.topic(fam),
                "scope": "run", "verdict": word, "symbol": VERDICTS[word], "stimulus": stim, "part": part, "channel": None,
                "coverage": stim or "the whole run", "affects": list(c.get("affects") or []), "standings": False,
                "material": c.get("level") == "bad" or word == "failed" or (c.get("level") == "warn" and not c.get("id")),
                "severity": c.get("level") or word, "why": "", "kept": True, "reasons": {}, "count": None,
                "evidence": dict(_evidence(rows, text), **({"shown": shown} if cid == "reading.limited" else {}))}
        item.update(_said(NM.describe(fam, word, reason)))
        if check_page:
            _stored_word(item, word)
        if cap:
            item["at"] = [cap.group(1).replace(", ", " ")]
        out.append(item)
    # one account of a record: where the stream check failed on a record, the glitch kept for that same record is its
    # member still (and counted), but its words are not said again beside the failure
    broke = {a for k in out if k["family"] == "continuity" and k["verdict"] == "failed" for a in k.get("at") or []}
    for k in out:
        if k["family"] == "continuity" and k["verdict"] != "failed" and set(k.get("at") or []) & broke:
            k["quiet"] = True
    return out


# the unit each figure of the second method is read in (dac.meas.checks._k5_figures)
METHOD_UNITS = {"THD+N": "dB", "Noise under the tone": "dBV", "Dynamic range": "dB CCIR-RMS",
                "Idle channel noise": "dBV CCIR-RMS"}


# a figure's standing against the analyzer's own, as the own check's table says it
OWN_STANDING_SAID = {"bound": "upper bound only", "a bound": "upper bound only", "interval": "within a range",
                     "between": "within a range", "not judged": "not judged",
                     "limited by the analyzer": "limited by the analyzer"}


def _reading_of(d: Dict[str, Any], c: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The reading a run's "limited" check is of, as its procedure kept it (by procedure, key and channel)."""
    for p in d.get("results") or []:
        if c.get("procedure") and p.get("procedure") != c.get("procedure"):
            continue
        for r in p.get("readings") or []:
            if r.get("key") == c.get("reading") and (r.get("channel") or "") == (c.get("channel") or ""):
                return r
    return None


# which of the analyzer's own figures a reading is held against, by what the reading is (dac.standing.judged's kind as
# each producer calls it): a noise figure against its noise; a ratio of noise and distortion to the tone against its
# THD+N. A harmonic, or a reading held against the larger of two figures (the two-ranges check), names none
LIMIT_OF = {"snr": "noise", "dynamicRange": "noise", "dynamicRangeRemovedBins": "noise", "dynamicRangeNoNotch": "noise",
            "dynamicRangeUnweighted": "noise", "drA": "noise", "drUnweighted": "noise", "dr468Qp": "noise",
            "k1DynamicRange": "noise", "k1IdleNoise": "noise", "idleNoise": "noise", "idleNoiseZeroCodes": "noise",
            "thdn": "THD+N", "thdnRemovedBins": "THD+N", "thdnUp": "THD+N", "thdnAgain": "THD+N", "sinad": "THD+N",
            "enob": "THD+N", "k1Thdn": "THD+N"}


def limit_of(r: Dict[str, Any]) -> Optional[str]:
    """The analyzer's own figure a reading limited by the analyzer was held against, by the reading's key; None where
    it was held against something else or the larger of two (then "limited by the analyzer", plainly)."""
    if ((r.get("standing") or {}).get("word")) != "limited by the analyzer":
        return None
    return LIMIT_OF.get(str(r.get("key") or "").split(":")[0])


def _db_plain(v: float) -> str:
    """A threshold as a person reads it: "10 dB", "9.5 dB" (never signed)."""
    return f"{float(v):.1f}".rstrip("0").rstrip(".") + " dB"


def _family_said(fam: Optional[str], item: Dict[str, Any], f: Dict[str, Any]) -> Dict[str, Any]:
    """What a check of this family says beside its result that its reason alone cannot: the amount over the noise a
    figure needs to count (a signed figure), and for the two-ranges check the two input ranges compared, as the run
    recorded them."""
    from dac import thresholds as _T
    out: Dict[str, Any] = {}
    if fam == "ranges":
        rng, up = f.get("range"), f.get("upRange")
        dbv = lambda v: ("0" if float(v) == 0 else f"{float(v):+g}".replace("-", MINUS)) + " dBV"   # noqa: E731
        if _ok(rng) and _ok(up):
            out["compared"] = f"Read on the analyzer's {dbv(rng)} input range and again on its {dbv(up)} range."
        elif _ok(rng):
            out["compared"] = f"Read on the analyzer's {dbv(rng)} input range only."
        if item.get("nothingToCompare"):
            out["whyWords"] = NM.QUIET[(fam, item["reason"])]["why"]
        elif item.get("reason") == "analyzer-limited":
            out["whyWords"] = ("A harmonic stands less than about 9.5 dB over the larger of the "
                               "difference between the ranges and the analyzer's loopback figure.")
    elif fam == "level" and item.get("label") == "confirmed" and _ok(f.get("earlierV")) and not _ok(f.get("makerV")):
        # (one check, said with what it was held against: here an earlier run of this DAC, no maker's figure entered;
        # on the DAC check page with neither it is not checked: B, 0.39.0)
        out["compared"] = f"Held against an earlier run's {T.num(float(f['earlierV']), 'V')}; no maker's figure entered."
    elif fam == "clock" and item.get("reason") == "under-noise":
        out["whyWords"] = (f"No harmonic stood {_db_plain(_T.METHODS_MIN_OVER_NOISE_DB)} or more above the noise, so "
                           "the check can neither confirm nor fail it.")
    return out


def _evidence(rows: Optional[Dict[str, Any]], words: str, keep: bool = False) -> Dict[str, Any]:
    """A check's evidence: its rows where the run kept them; its words where short (a sentence with counts, as a run
    made now keeps them); a long stored text (a run kept before) only where no rows say it, or where they do not say
    what failed (keep), behind a control."""
    have = bool(rows and rows.get("rows"))
    out = {"head": list(rows.get("head") or []) if have else [], "rows": list(rows.get("rows") or []) if have else []}
    w = NM.said_words(words)
    listed = len(re.findall(r"; |, ", w)) >= 3
    if len(w) <= NM.SHORT_WORDS or (not listed and len(w) <= 3 * NM.SHORT_WORDS and (not have or keep)):
        out["words"] = w                           # a sentence or two, not a list: said as it is
    elif not have or keep:
        out["stored"] = w                          # never printed as a paragraph: behind a control, in a bounded box
    if not have and not w:
        out["notKept"] = "not saved in this run's record"
    return out


def _count(fam: Optional[str], f: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """How the analyzer's own margin's figures stand, by the window's word for each ({by: {standing: n}}): the one
    population every count of that check is of."""
    if fam == "own" and isinstance(f.get("standings"), dict):
        by: Dict[str, int] = {}
        for w in f["standings"].values():
            if w != "verified":
                said = STANDING_SAID.get(w, w)
                by[said] = by.get(said, 0) + 1
        return {"by": by}
    return None


# a figure's standing as the record keeps it, in the window's one word for it
STANDING_SAID = {"bound": "a bound", "interval": "between"}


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
        # (no verdict, and why: a limit set that could not judge a channel. `ungraded` is worked out only with limits
        # on, so it is in force; the chip goes on the page's own figure where the page's own limit is set)
        m = str(out.get("measurement") or "")
        fig = (out.get("gradeFigure") or _METRIC_FIGURE.get({"thd": "THD+N"}.get(m, ""))) \
            if (limits or {}).get(m) is not None or m == "noise" and (limits or {}).get("noiseFor") else None
        if fig and not any(f["id"] == fig for f in out.get("figures") or []):
            fig = None
        return {"state": "ungraded", "metric": None, "figure": fig, "channels": {}, "inForce": True,
                "why": " ".join(plain_why(str(x)) for x in (ungraded or {}).values())}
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
    fig = (out.get("gradeFigure") or _METRIC_FIGURE.get(str(v.get("metric") or ""))) if own is not None else None
    if fig and not any(f["id"] == fig for f in out.get("figures") or []):
        fig = None
    per = (v.get("ownPerChannel") if "ownPerChannel" in v else (v.get("perChannel") if not rules and not curve else None)) or {}
    out_g = {"state": state or overall, "own": state, "overall": overall, "metric": v.get("metric"), "figure": fig,
            "limit": v.get("limit"), "qualifier": v.get("qualifier"), "rule": rule_words(out.get("measurement"), v),
            "channels": per, "unsure": unsure, "atLeast": bool(v.get("atLeast")),
            # in force as the window shows a verdict: graded with limits on (limits.in_force: an older verdict by the
            # limits it was graded with, today's where they stand unchanged) and the limits on now
            "inForce": LM.in_force(v, limits) and (limits is None or bool(limits.get("on", True))),
            # (a verdict a run kept "as measured" names a rule as its readings table did then: as the table names it now)
            # (a rule with a place, a sub-row or one of two rows of a name: named as the limits editor's list says it)
            "rules": [{"name": x.get("label") or (LM.place_text(x) if LM.placed(x) else TM.rule_reading(str(out.get("measurement") or ""), x.get("reading"))) if x.get("reading") else x.get("label"),
                       "state": x.get("state"), "channels": x.get("passes")} for x in v.get("more") or []],
            "curve": None if not v.get("curve") else {"pass": v["curve"].get("pass")},
            "why": " ".join(str(x) for x in unsure.values()) if state == "partial" else ""}
    if fig and out.get("gradeFigures"):
        # (a page whose limit grades two figures alike, the response's lowest and highest: the chip on each)
        out_g["figures"] = [x for x in out["gradeFigures"] if any(f["id"] == x for f in out.get("figures") or [])]
    near = _at_limit(v, fig, out) if own is not None else {}
    if near:
        out_g["atLimit"] = near
    return out_g


# (0.52.0, G4) which limits the verdict shown was graded against: "saved" (the verdict saved with the run, shown as
# measured), "today" (analysed again, or regraded on request). The window reads it from the results' `gradedAgainst`,
# the CSV and the report from the record: never part of the presentation, whose words are the run's whatever grades it
BASIS_WORDS = {"saved": "graded against the limits saved with the run", "today": "graded against today’s limits"}


def plain_why(w: str) -> str:
    """(0.52.0) A channel's not-judged words as one plain cause: "R: THD+N has no figure on R, so R is not judged." was
    said "THD+N has no figure on R."; words that name their channel only at their head keep it ("L: IMD lies between
    … can't be told.")."""
    import re as _re
    w = str(w).strip()
    m = _re.match(r"^([LR]): (.*?),? so \1 is not judged\.$", w)
    if not m:
        return w
    rest = m.group(2).rstrip(":;, ")
    return (rest if _re.search(rf"\bon {m.group(1)}\b", rest) else f"{m.group(1)}: {rest}") + "."


def _at_limit(v: Dict[str, Any], fig: Optional[str], out: Dict[str, Any]) -> Dict[str, str]:
    """(0.52.0) Each channel whose graded figure, as its card prints it, reaches its limit or lies on the wrong side of
    it ("−80.0 dB" for −79.96 against at most −80 dB, a fail): the figure with enough decimals to show on which side it
    lies (limits.side_text), {channel: "−79.96 dB"}, for the verdict's line and the chip's hover to give it."""
    from .compare import _parse
    lim = v.get("limit")
    f = next((x for x in out.get("figures") or [] if x.get("id") == fig), None) if fig else None
    if not _ok(lim) or f is None:
        return {}
    said: Dict[str, str] = {}
    for c, val in (v.get("values") or {}).items():
        cell = (f.get("per") or {}).get(c) or (f.get("per") or {}).get("LR") or {}
        if not _ok(val) or cell.get("bound") or cell.get("interval"):
            continue                                   # (a bound or a range says its own side)
        num, _unit, dp = _parse(str(cell.get("text") or "").replace(MINUS, "-"))
        if num is None:
            continue
        t = LM.side_text(float(val), float(lim), dp, str(cell.get("unit") or ""))
        if t:
            said[c] = t
    return said


RULE_UNIT = {"thd": "dB", "tvf": "dB", "tvl": "dB", "xtalk": "dB", "imd": "dB", "fr": "dB"}
RULE_UNIT.update({"wave": "%", "pop": "V", "wf": "%"})
RULE_SIG = ("pop", "wf")                                 # (a limit given to its own figures, never rounded to a tenth)


def rule_words(m: Optional[str], v: Optional[Dict[str, Any]]) -> str:
    """The rule a stored grade was graded by, from the grade itself: its quantity and reference (its metric), the
    inequality and the limit with its unit ("S/N against −6.02 dBV, at least 115.0 dB"; "Noise, at most −90.0 dBV")."""
    if not isinstance(v, dict) or not v.get("metric"):
        return ""
    lim = v.get("limit")
    if not _ok(lim):
        return str(v["metric"])
    least = bool(v.get("atLeast"))
    unit = ("dB" if least else "dBV") if m == "noise" else RULE_UNIT.get(str(m), "")
    # (0.52.0, G-a) the limit to its own decimals, at least one: −80.02 dB is never said "−80.0 dB"
    lim_t = _plain_sig(float(lim)) if m in RULE_SIG else _m(float(lim), next((d for d in range(1, 7) if abs(round(float(lim), d) - float(lim)) < 1e-9), 6))
    return f"{v['metric']}, {'at least' if least else 'at most'} {lim_t}{(' ' + unit) if unit else ''}"


def _plain_sig(v: float) -> str:
    from . import words as W
    return W.sig(v, 6)


WEAKEST = ("failed", "cannot tell", "not shown", "noted", "confirmed", "not applicable")
LABEL_ORDER = NM.LABEL_ORDER
NOTICE_MAX = 160


def _worst_of(items: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    return min(items, key=lambda k: (LABEL_ORDER.index(k.get("label") or "unrecorded"), WEAKEST.index(k["verdict"])))


def _dbv(v: float) -> str:
    return ("0" if float(v) == 0 else f"{float(v):+g}".replace("-", MINUS)) + " dBV"


def record_parts(label: str, named: Dict[str, str], ranges: Dict[str, Any]) -> tuple:
    """A record as a row names it: (its tone, the input range it was read on as the run recorded it: "+12 dBV"; the
    next range up, or "repeat" for a second reading, said where the run did not record the range; "not recorded" for
    a first reading with none)."""
    m = re.fullmatch(r"(.+?)(?:,? (one range up|read again))?", str(label))
    part, how = m.group(1), m.group(2)
    rg = ranges.get(part) or {}
    if how == "one range up":
        on = _dbv(rg.get("up")) if _ok(rg.get("up")) else "the next range up"
    elif how == "read again":
        on = (_dbv(rg.get("again")) + ", repeat") if _ok(rg.get("again")) else "repeat"
    else:
        on = _dbv(rg.get("range")) if _ok(rg.get("range")) else "not recorded"
    return _by_name(part, named), on


def record_name(label: str, named: Dict[str, str], ranges: Dict[str, Any]) -> str:
    """A record as a person names it: its tone, and for a reading on the next input range that range as the run
    recorded it ("0 dBFS on the +18 dBV range"; "on the next input range" where it did not); a second reading on the
    first range "repeat"."""
    m = re.fullmatch(r"(.+?)(?:,? (one range up|read again))?", str(label))
    part, how = m.group(1), m.group(2)
    tone = _by_name(part, named)
    if how == "one range up":
        up = (ranges.get(part) or {}).get("up")
        return f"{tone} on the {_dbv(up)} range" if _ok(up) else f"{tone} on the next input range"
    if how == "read again":
        return f"{tone}, repeat"
    return tone


def _where(places: Sequence[str], names: Dict[str, str], what: str = "tones") -> str:
    """Where a check fell short, by name (a part's code put as its tone): " at 0 dBFS", " at 0 and −1 dBFS"; never
    more than two named: " at 3 tones"."""
    ps = [_by_name(p, names) for p in dict.fromkeys(places) if p]
    if not ps:
        return ""
    if len(ps) <= 2:
        return " at " + " and ".join(ps)
    return f" at {len(ps)} {what}"


def check_rows(checks: List[Dict[str, Any]], stimuli: Sequence[Dict[str, Any]] = (), dac: bool = False) -> Dict[str, Any]:
    """The checks as the page tables them, a row a check (by its plain name): the checks of the whole run (or of a
    channel), each with its result and its evidence; and those made tone by tone as a matrix, a row a check and a column
    a tone, each cell the result there. A run with one tone (every analogue run) is one flat table. Counts are of rows,
    by label; a row's label is its weakest member's."""
    # a column a tone, the sines by level first, then the other signals named by what they are ("polarity two tone")
    names = {s["id"]: (s["name"] if s.get("kind") in (None, "sine") or ", " not in s["name"] else s["name"].split(", ", 1)[1])
             for s in stimuli}
    order = [s["id"] for s in stimuli if s.get("kind") in (None, "sine")] + [s["id"] for s in stimuli if s.get("kind") not in (None, "sine")]
    rows: Dict[str, Dict[str, Any]] = {}
    for k in checks:
        tone = k.get("scope") == "tone" and k.get("part")
        # one row a check, whatever scope each of its members has (a note kept without its check's name: a row each)
        key = k["id"] if k.get("family") == NM.ANALOGUE_UNNAMED[0] else k["name"]
        r = rows.get(key)
        if r is None:
            r = rows[key] = {"id": k["id"], "name": k["name"], "family": k.get("family"), "guards": k.get("guards") or "",
                                   "hover": NM.hover(k.get("family")) or k.get("guards") or "",
                                   "topic": k.get("topic") or NM.topic(k.get("family")) or ("run_checks" if dac else None),
                                   "cells": {}, "members": [], "affects": [], "material": False, "at": [], "atNames": [],
                                   "count": None}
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
            r["atNames"] += [p for p in (k.get("atNames") or []) if p not in r["atNames"]]
    columns = [p for p in order if any(p in r["cells"] for r in rows.values())]
    # (the one signal of a page that plays no other, Impulse & step response's sweep: no place to name)
    alone = {s["id"] for s in stimuli if s.get("kind") == "response"}
    columns += sorted({p for r in rows.values() for p in r["cells"] if p not in columns})
    flat = len(columns) <= 1
    every = {k["id"]: k for k in checks}

    def finish(r: Dict[str, Any]) -> Dict[str, Any]:
        ms = [every[i] for i in r["members"]]
        # (a member with nothing to compare never outranks one that compared: only where none compared is it the note)
        w = _worst_of([m for m in ms if not m.get("nothingToCompare")] or ms)
        if all(m.get("nothingToCompare") for m in ms):
            r["nothingToCompare"] = True
        r.update({k: w.get(k, "") for k in ("label", "mark", "labelWord", "cell", "tip", "whyWords", "do", "reason", "verdict")})
        if w.get("fault"):                          # (the check page's name of a failed path check's fault)
            r["fault"] = w["fault"]
        if r["family"] in NM.FAULT_NAMED:           # (a check named for the fault: what it found, said with its verdict)
            r["finding"] = finding_of(r)
        if any(m.get("compared") for m in ms):
            r["compared"] = next(m["compared"] for m in ms if m.get("compared"))
        r["symbol"] = VERDICTS[r["verdict"]]
        r["scope"] = "tone" if r["cells"] and not flat else "run"
        # where it fell short: only where its weakest members did
        weakest = [m for m in ms if m["label"] == w["label"]]
        # (a member that names no place, a reading of the whole run, digital zero's: no place said for the row, never
        # only the places the others name)
        placed = lambda m: m.get("atNames") or m.get("at") or m.get("part")              # noqa: E731
        if r["family"] == "limited" and weakest and not all(placed(m) for m in weakest):
            weakest = []
        r["where"] = _where([p for m in weakest for p in (m.get("atNames") or m.get("at") or ([m["part"]] if m.get("part") else [])) if p not in alone],
                            names, "records" if r["family"] == "continuity" else "steps" if any("atRows" in m for m in ms) else "tones")
        heads = [tuple((m.get("evidence") or {}).get("head") or []) for m in ms]
        if r["scope"] == "run":
            # its evidence: the members' rows as one table where they share a head, else each member's in turn
            ev = {"head": list(heads[0]) if heads and heads[0] else [], "rows": [], "words": [], "stored": [], "members": []}
            if len(set(heads)) == 1 and heads[0]:
                for m in ms:
                    ev["rows"] += (m.get("evidence") or {}).get("rows") or []
                    sh = (m.get("evidence") or {}).get("shown")
                    if sh:
                        ev.setdefault("shown", dict({"head": sh["head"], "numeric": sh.get("numeric"), "rows": [], "more": []},
                                                    **({"top": sh["top"]} if sh.get("top") else {})))
                        more = sh.get("more") or [None] * len(sh["rows"])
                        for row, mo in zip(sh["rows"], more):          # (a step two members share: one row)
                            if row not in ev["shown"]["rows"]:
                                ev["shown"]["rows"].append(row)
                                ev["shown"]["more"].append(mo)
            elif len(ms) > 1:
                ev["members"] = [m["id"] for m in ms]
            for m in ms if not ev["members"] else ():   # (each member says its own words under its own result)
                e = m.get("evidence") or {}
                if e.get("words") and e["words"] not in ev["words"]:
                    ev["words"].append(e["words"])
                if e.get("stored"):
                    ev["stored"].append(e["stored"])
            r["evidence"] = ev
            r["cells"] = None
        else:
            r["cells"] = {p: {"id": c["id"], "label": c["label"], "mark": c["mark"], "labelWord": c["labelWord"],
                              "cell": c["cell"], "tip": c.get("tip") or "", "whyWords": c["whyWords"], "do": c["do"],
                              "verdict": c["verdict"], "stimulus": c.get("stimulus"), "compared": c.get("compared")}
                          for p, c in r["cells"].items()}
        return r
    done = [finish(r) for r in rows.values()]
    rows_run = [r for r in done if r["scope"] == "run"]
    rows_tone = [r for r in done if r["scope"] == "tone"]
    # what needs the person first: failed before every other label, the rest in the order the producers made them
    rows_run.sort(key=lambda r: 0 if r["label"] == "failed" else 1)
    rows_tone.sort(key=lambda r: 0 if r["label"] == "failed" else 1)
    counts: Dict[str, int] = {}
    for r in sorted(rows_run + rows_tone, key=lambda r: LABEL_ORDER.index(r["label"])):
        counts[r["labelWord"]] = counts.get(r["labelWord"], 0) + 1
    marks = {r["labelWord"]: [r["mark"], r["label"]] for r in rows_run + rows_tone}
    # the checks that failed or were noted, by name and where, for the one line that counts them ("1 failed: Stream
    # continuity at 2 tones")
    # a failed check by its fault ("Dropouts in 6 records"), never its own name ("Stream continuity at 6 records")
    def one_record(r: Dict[str, Any]) -> bool:          # (the records it names, each once whatever its minus sign)
        return len({str(a).replace(MINUS, "-") for a in r.get("at") or []}) <= 1
    failed = [(("A dropout" if one_record(r) else FAULT_NAMES[r["family"]])
               + re.sub(r"^ at ", " in " if "record" in str(r["where"] or "") else " at ", r["where"] or "")
               if r["family"] in FAULT_NAMES else failed_line(r))
              for r in rows_run + rows_tone if r["label"] == "failed"]
    failed_n = len(failed)                         # (one rule for every count: the rows of the table as shown)
    noted = [NM.with_finding(r["name"], r.get("finding")) for r in rows_run + rows_tone if r["label"] == "noted"]
    return {"run": rows_run, "tone": rows_tone,
            "columns": _distinct_columns(columns, names),
            "flat": flat, "counts": counts, "marks": marks, "names": names, "failedNames": failed, "failedCount": failed_n, "notedNames": noted,
            "topic": "run_checks" if dac else "session_check"}


def _shorten(text: str) -> str:
    """A notice at most NOTICE_MAX characters: its first sentence where the whole is longer, cut at a word only where
    that too is longer; never longer than it was."""
    if len(text) <= NOTICE_MAX:
        return text
    first = text.split(". ")[0].rstrip(".") + "."
    if len(first) <= NOTICE_MAX:
        return first
    return text[:NOTICE_MAX - 1].rsplit(" ", 1)[0] + "…"


# what played the signal, from the run's own record of its route (never a role word where a thing can be named): its
# name in a notice, and what to look at where a stream broke twice at the same tone
def played_by(res: Optional[Dict[str, Any]]) -> Dict[str, str]:
    d = (res or {}).get("dac") or {}
    rec = d.get("record") or {}
    route = str(d.get("route") or rec.get("route") or "")
    pb = rec.get("playback") if isinstance(rec.get("playback"), dict) else {}
    player = str(pb.get("player") or "")
    device = d.get("device")
    device = device.get("name") if isinstance(device, dict) else device
    if route == "Test files" and player == "This computer":
        return {"what": "this computer's sound output", "look": "this computer's sound output, the cable and the DAC"}
    if route == "Test files":
        return {"what": "the device the files were played on", "look": "the device the files were played on, its cable "
                                                                      "and the DAC"}
    if route == "Audio device":
        name = str(device or "the audio device")
        # (the device may be the DAC or feed one: both said, as on the other pages; a device named as the DAC once)
        look = f"{name} and its cable" if re.search(r"\bDAC\b", name) else f"{name}, its cable and the DAC"
        return {"what": f"this computer's output to {name}", "look": look}
    if route == "Analyzer outputs":
        return {"what": "the analyzer's own output", "look": "the cable from the analyzer's output and the DAC"}
    return {"what": "the source", "look": "the source, its cable and the DAC"}


# a procedure's label in a bench user's words where it names its method by the program's own terms: the notch that
# removes the bins round the tone is a brick-wall notch; the THD+N read beside the band's, over the wide band
_LABELS = ((re.compile(r", (?:the )?removed bins\b"), ", brick-wall notch"), (re.compile(r", out of band beside\b"), ", wide band"),
           (re.compile(r", beyond the band\b"), ", wide band"),
           (re.compile(r"relative to an unverified input: the analyzer input's own polarity"), "the analyzer input's own polarity"),
           (re.compile(r"\(?relative to an unverified input\)?"), "analyzer input's polarity unverified"))


def _plain_label(text: str) -> str:
    for rx, put in _LABELS:
        text = rx.sub(put, text)
    return text


def _found_words(checks: Sequence[Dict[str, Any]], r: Dict[str, Any]) -> str:
    """What a failed stream check found, as its records' findings say it and no more: a slip between the timing tones,
    a splice, a period or a block unlike its neighbours, or a count kept by the stream."""
    ms = [k for k in checks if k["id"] in r["members"] and k["label"] == "failed"]
    if any(k.get("reason") == "stream-reported" for k in ms):
        return "An underrun or overload was counted by the stream"
    if any(k.get("reason") == "slip" for k in ms):
        return "A slip in the stream"
    if any(k.get("reason") == "timing-step" for k in ms):
        return "Samples lost in a silence, or a clock shift"
    seen = " ".join(str(x) for k in ms for sh in [(k.get("evidence") or {}).get("shown") or {}] for x in
                    [row[-1] for row in sh.get("rows") or [] if str(row[(sh.get("head") or []).index("Result") if "Result" in (sh.get("head") or []) else 2]).startswith(NM.LABELS["failed"][0])])
    for words, said in (("a slip between the timing tones", "A slip between the timing tones"),
                        ("a splice in the samples", "A splice in the samples"),
                        ("a period unlike its neighbours", "A period unlike its neighbours"),
                        ("a block unlike those round it", "A block unlike those round it"),
                        ("the stream counted", "An underrun or overload was counted by the stream")):
        if words in seen:
            return said
    return "Something that breaks the stream"


GLITCH_NOTE = re.compile(r"where the block check flagged (?:a|either a) glitch")   # (either: a converting player's run, _TONES_SAID)


def _touched(res: Optional[Dict[str, Any]], labels: Sequence[str]) -> Dict[str, int]:
    """The readings that use the records named (codes, "t0 one range up"): those withheld for a slip there, and those
    kept but carrying the note of a glitch there (app.dacanalyse). Counted per record, never across the run, and a
    reading a row as "All results" counts them (a procedure's figure, both channels in it)."""
    want = set()
    for lb in labels:
        m = re.fullmatch(r"(.+?)(?:,? (one range up|read again))?", str(lb))
        want.add((m.group(1).replace(MINUS, "-"), m.group(2) or ""))

    def uses(text: str) -> bool:
        return any((m.group(1), m.group(2) or "") in want
                   for m in re.finditer(r"record of ([\w:.\-−]+)(?:, (one range up|read again))?", str(text).replace(MINUS, "-")))
    held, flagged = set(), set()
    for p in ((res or {}).get("dac") or {}).get("results") or []:
        for r in p.get("readings") or []:
            row = (str(p.get("procedure")), str(r.get("key")), str(r.get("channel") or ""))
            if str(r.get("reason") or "").startswith("withheld") and uses(r.get("reason")):
                held.add(row)
            elif r.get("value") is not None and any(GLITCH_NOTE.search(str(n)) and uses(n) for n in r.get("notes") or []):
                flagged.add(row)
    return {"withheld": len(held), "flagged": len(flagged - held)}


# the note the run keeps on a reading that holds a flagged record (app.dacanalyse), as the window says it: the record
# named as the notice names it, and the check that flagged it as the notice calls it
_GLITCH_SAID = re.compile(r"holds the record of (.+?), where the block check flagged a glitch with no slip in the stream"
                          r"(?: \(7\.3\))?: kept, as it may be the device's")


# ... and the note of a run through a converting player, whose own tones may be what was flagged
_TONES_SAID = re.compile(r"holds the record of (.+?), where the block check flagged either a glitch or a converting player's own "
                         r"low-level tones \(7\.3\): kept, because the check can't tell which")


def _tones_said(text: str, named: Dict[str, str], ranges: Dict[str, Any]) -> str:
    return _TONES_SAID.sub(lambda m: (
        f"holds the record of {' and '.join(record_name(x.strip(), named, ranges) for x in m.group(1).split('; '))}, which "
        f"the stream check flagged. The reading is kept, because the cause may be the player's own tones or the device"), str(text))


def _glitch_said(text: str, named: Dict[str, str], ranges: Dict[str, Any]) -> str:
    def one(m):
        recs = [record_name(x.strip(), named, ranges) for x in m.group(1).split("; ")]
        return (f"holds the record of {' and '.join(recs)}, which the stream check flagged: kept, as what it "
                f"found may be the device's")
    return _tones_said(_GLITCH_SAID.sub(one, str(text)), named, ranges)


# "not judged" said one way wherever it appears (0.39.0): its one reason; the next step is the notice's button,
# "Characterise the analyzer" (the Analyzer page's card)
NOT_JUDGED_WHY = "the analyzer's characterisation has no figure for them"
NOT_JUDGED_WHY_ONE = "the analyzer's characterisation has no figure for it"           # (eight words: a card's reason)
NOT_JUDGED_KINDS = "no figure for them in the saved characterisation, and characterising again gives none"
NOT_JUDGED_KINDS_WHY = ("They are readings of kinds the saved characterisation does not measure, or at levels beyond those it "
                        "reads near the input range's top: it holds no figure for them, and characterising again gives "
                        "none; they are shown, not judged.")


def _char_cause(own: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """Why readings are not judged against the analyzer, from what the run recorded: no usable characterisation; one
    whose harmonics reach only so near the input range's top (every reading not judged held so); else, plainly, none
    of the analyzer's own figures for them. {text (the notice), why (the check's row), head (the flag)}."""
    by = ((own.get("count") or {}).get("by") or {})
    if own.get("reason") == "no-characterisation":
        n = own.get("judged") or sum(by.values())
        why = NOT_JUDGED_WHY                           # (C4, 0.39.0: one state, said one way)
    else:
        n = by.get("not judged", 0)
        if not n:
            return None
        held = own.get("heldUnder")
        # (fix 2, item 18: a characterisation is saved and used; what it has no figure for, characterising again does
        # not give: those readings are of kinds it does not measure, or at levels nearer the range's top than it reads)
        why = (f"the analyzer is characterised only to {_m(held, 0)} dB under its input range's top" if _ok(held)
               else NOT_JUDGED_KINDS)
    long = (NOT_JUDGED_KINDS_WHY if why == NOT_JUDGED_KINDS else why[:1].upper() + why[1:] + ".")
    return {"text": f"{n} reading{'s' if n != 1 else ''} not judged: {why}.", "why": long,
            "head": f"{n} reading{'s' if n != 1 else ''} not judged",
            "again": own.get("reason") == "no-characterisation" or _ok(own.get("heldUnder"))}


def _notices(table: Dict[str, Any], checks: List[Dict[str, Any]], names: Dict[str, str], figures: Sequence[Dict[str, Any]],
             again: bool = False, res: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """A notice only where there is something to say or do, most severe first: each failed check (what was found and
    where, what it touches, the first step, then what to look at if it fails at the same tone again); the analyzer's
    characterisation, its cause as the run recorded it, with its way to characterise; a reason whose what-to-do is true
    at every writer; and on a DAC run saved before reasons were recorded, that its checks were saved without them, with
    the way to record them (analysing it again does). Never a check's own words, never a list."""
    rows = table["run"] + table["tone"]
    out: List[Dict[str, Any]] = []
    # (a figure each channel reads on its own counts once a channel)
    clipped = sum(2 if c == "LR" else 1 for f in figures for c, x in (f.get("per") or {}).items()
                  if (x or {}).get("standing") == "clipped")
    src = played_by(res)
    for r in rows:
        if r["label"] != "failed":
            continue
        if r["family"] == "continuity":
            ms = [k for k in checks if k["id"] in r["members"] and k["label"] == "failed"]
            places = list(dict.fromkeys(a for k in ms for a in k.get("atNames") or []))
            codes = list(dict.fromkeys(str(a).replace(MINUS, "-") for k in ms for a in k.get("at") or []))
            touched = _touched(res, codes)
            # (one record or several by the records the check named, never by how many names they share)
            where = (" at " + places[0]) if len(codes) == 1 and places else f" in {len(codes)} records" if codes else ""
            w, k = touched["withheld"], touched["flagged"]
            touch = ("" if len(codes) != 1 or not (w or k) else
                     f" {w + k} readings use this record: {w} withheld, {k} kept; their notes say so." if w and k else
                     f" {w + k} reading{'s use' if w + k != 1 else ' uses'} this record; "
                     f"{'they are' if w + k != 1 else 'it is'} {'withheld' if w else 'kept; their notes say so'}.")
            look = f"if it fails there again, check {src['look']}"
            r["do"] = f"Measure again; {look}: this run does not show which of them it was."
            for k in ms:                           # (each failed member of it: the same first step and the same look)
                k["do"] = r["do"]
            # (the kind of finding only where it is one record's: several records, the rows say each)
            # (one name for it: a dropout, as the check "Stream continuity" looks for it; what the record found beside it)
            first = (f"A dropout{where}: {_found_words(checks, r)[:1].lower() + _found_words(checks, r)[1:]}." if len(codes) <= 1
                     else f"Dropouts{where}.") + touch
            text = f"{first} Measure again; {look}."
            if len(text) > NOTICE_MAX:
                text = f"{first} Measure again."
            head = f"A dropout{where}" if len(codes) <= 1 else f"Dropouts{where}"
            out.append({"id": NM.notice_id(r["family"], r["name"]), "level": "bad", "cause": "failed", "text": _shorten(text), "head": head,
                        "rows": [r["id"]], "action": None})
            continue
        # a row that exists only because the fault happened (an analogue note on a fault) is named by the fault
        head = failed_head(r)
        n = clipped if r["family"] == "clipped" else 0
        shown = f"{n} reading{'s are' if n != 1 else ' is'} not the device's." if n else ""
        # (a path check's fault, then what its reason says was found)
        found = str(r.get("whyWords") or "") if r.get("fault") and not shown else ""
        text = " ".join(x for x in ((head + ":" if shown or found else head + "."), shown,
                                    (found[:1].lower() + found[1:]) if found else "", r["do"]) if x)
        out.append({"id": NM.notice_id(r["family"], r["name"]), "level": "bad", "cause": "failed", "text": _shorten(text),
                    "head": head, "rows": [r["id"]], "action": None})
    own = next((k for k in checks if k.get("family") == "own"), None)
    if own is not None and own["label"] != "confirmed":
        said = _char_cause(own)
        if said:
            n = ((own.get("count") or {}).get("by") or {}).get("not judged", 0)
            for r in rows:                         # (the check's row says the cause in the notice's words)
                if own["id"] in r["members"]:
                    r["whyWords"] = said["why"]
            out.append({"id": "characterisation", "level": "warn", "cause": "characterisation", "text": _shorten(said["text"]),
                        "head": said["head"], "count": n, "rows": [r["id"] for r in rows if own["id"] in r["members"]],
                        "action": "characterise" if said["again"] else None})
    # a reason with something to do (its what-to-do true wherever the reason is written): the rows of one reason, one
    # notice, the what-to-do its action
    held: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        if r["family"] != "own" and r["label"] not in ("failed", "confirmed", "noted", "none", "unrecorded") and r["do"]:
            held.setdefault(str(r["reason"]), []).append(r)
    for code, rs in held.items():
        r = rs[0]
        head = f"{r['name']}: {r['labelWord']}{r['where'] or ''}" if len(rs) == 1 else f"{len(rs)} checks {r['labelWord']}"
        out.append({"id": "do:" + code, "level": "warn", "cause": code, "text": _shorten(f"{head}. {r['do']}"),
                    "head": head, "rows": [x["id"] for x in rs], "action": "do"})
    unrec = [r for r in rows if r["label"] == "unrecorded"]
    if unrec and again:
        n = len(unrec)
        out.append({"id": "unrecorded", "level": "warn", "cause": "unrecorded", "count": n, "rows": [r["id"] for r in unrec],
                    "text": f"{n} check{'s' if n != 1 else ''} saved by an earlier version, without reasons: analysing the "
                            "recording again adds them.", "head": f"{n} check{'s' if n != 1 else ''} without reasons",
                    "action": "again"})
    covered = {i for x in out for i in x["rows"]}
    for r in rows:
        r["notice"] = r["id"] in covered
    return out


def _flags(notices: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The run's flag: its worst failed check, then its first reservation, each the head of its own notice."""
    out = []
    for level, mark in (("bad", "✗"), ("warn", "!")):
        x = next((n for n in notices if n["level"] == level), None)
        if x:
            out.append({"level": level, "mark": mark, "text": x["head"]})
    return out


def _line(out: Dict[str, Any], res: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The page's checks as it tables and counts them, its notices and its flag; and the one line under them: the
    counts by label, and apart from them the limits' grade (PASS and FAIL are the limits' alone)."""
    table = check_rows(out.get("checks") or [], out.get("parts") or out.get("stimuli") or [], out.get("source") == "dac")
    out["checkTable"] = table
    again = (out.get("source") == "dac" and (out.get("mode") or {}).get("analysis") != "analysed again"
             and NM.predates_reasons(out.get("appVersion")))
    if out.get("measurement") in ANALOGUE_ONLY:
        from . import present_analog as PA
        out["notices"] = PA.notices(out.get("measurement"), table, out.get("checks") or [], out, res or {}, table.pop("names"))
    elif out.get("kind") == "sweep":
        from . import present_sweeps as SW
        out["notices"] = SW.notices(out.get("measurement"), table, out.get("checks") or [], out, res or {}, table.pop("names"), again)
    elif out.get("measurement") in ANALOG2:
        from . import present_analog2 as A2
        out["notices"] = A2.notices(out.get("measurement"), table, out.get("checks") or [], out, res or {}, table.pop("names"), again)
    elif out.get("kind") == "tables":
        from . import present_pages as PP
        out["notices"] = PP.notices(out.get("measurement"), table, out.get("checks") or [], out, res or {}, table.pop("names"), again)
    else:
        out["notices"] = _notices(table, out.get("checks") or [], table.pop("names"), out.get("figures") or [], again, res)
    rows = table["run"] + table["tone"]
    lost = LO.notice(out.get("checks") or [], rows, NOTICE_MAX)
    if lost:
        # (parts of its recordings that may be missing: one notice on every page, before what only advises)
        mine = []
        for n in out["notices"]:
            if n.get("cause") in (LO.REASON, LO.REASON + "-here"):
                lost["rows"] += [x for x in n["rows"] if x not in lost["rows"]]      # (the checks not judged for it)
            elif not n["rows"] or not set(n["rows"]) <= set(lost["rows"]):
                mine.append(n)
        bad = [n for n in mine if n["level"] == "bad"]
        out["notices"] = bad + [lost] + [n for n in mine if n["level"] != "bad"]
        for r in rows:
            r["notice"] = r["notice"] or r["id"] in lost["rows"]
    out["flags"] = _flags(out["notices"])
    said = " · ".join(f"{n} {w}" for w, n in table["counts"].items())
    g = out.get("grade") or {}
    limit = ""
    if g.get("inForce"):
        # every limit that failed, by name: the page's own, a limit on another reading, the curve
        failed_limits = ([g.get("rule") or g.get("metric")] if g.get("own") == "fail" else []) + \
            [r.get("name") for r in g.get("rules") or [] if r.get("state") == "fail"] + \
            (["the limit curve" + ("" if (g.get("curve") or {}).get("pass") is False else ", not read in full")]
             if g.get("curve") and (g.get("curve") or {}).get("pass") is not True else [])
        # (0.52.0) a figure its card prints onto its limit, given with the decimals that show its side
        near = "; ".join(f"{c} {t}" for c, t in (g.get("atLimit") or {}).items())
        if failed_limits:
            limit = f"limit FAIL: {', '.join(str(x) for x in failed_limits)}" + (f" ({near})" if near and g.get("own") == "fail" else "")
        elif g.get("own") == "partial":
            limit = (f"limit PASS on {g['passOn']} only: {g.get('rule') or g.get('metric')}" if g.get("passOn") else
                     f"limit PASS on some channels only: {g.get('rule') or g.get('metric')}")
        elif near and g.get("own") in ("pass", "marginal"):
            # (a pass its card's figure, as printed, would seem to break: said with the figure's side shown)
            limit = f"limit PASS: {g.get('rule') or g.get('metric')} ({near})"
        elif not rows and g.get("state") in ("pass", "marginal"):
            # (with no checks the line is the only place a passing limit is said beside the cards)
            limit = (f"limit PASS: {g.get('rule') or g.get('metric')}" if g.get("metric") else "limit PASS") + (f" ({near})" if near else "")
    if not limit and g.get("state") == "ungraded" and g.get("why"):
        # (0.52.0) a limit set that could not judge a channel, and nothing failed: no verdict, and why, as the chip says it
        limit = f"Limit not judged: {g['why']}"
    text = lambda *xs: " · ".join(x for x in xs if x)          # noqa: E731
    stopped = out.get("stopped")
    failed = [r for r in rows if r["label"] == "failed"]
    if stopped:
        line = {"level": "warn", "head": "Noise floor left out" if out.get("floorOnly") else "Stopped before its end",
                "text": text(stopped, said, limit)}
    elif failed:
        line = {"level": "bad", "head": f"{len(failed)} check{'s' if len(failed) > 1 else ''} failed", "text": text(said, limit)}
    elif not rows and out.get("kind") in ("sweep", "tables") and out.get("source") == "analogue" and not out["notices"]:
        # an analogue sweep keeps a check only where it found something: none kept is nothing to report, not a warning
        line = {"level": "bad" if limit.startswith("limit FAIL") else "warn" if limit.startswith("Limit not judged") else "ok", "head": "Nothing to report",
                "text": text("the after-run checks found nothing to say", limit)}
    elif not rows and not out["notices"]:
        line = {"level": "bad" if limit.startswith("limit FAIL") else "warn", "head": "No checks made",
                "text": text("nothing was checked after this run", limit)}
    elif out["notices"] or any(r["material"] and r["label"] not in ("confirmed", "noted", "none") for r in rows):
        bad = any(n.get("level") == "bad" for n in out["notices"]) or limit.startswith("limit FAIL")
        line = {"level": "bad" if bad else "warn", "head": "Read with caveats", "text": text(said, limit)}
    else:
        # (a pass said only to show a figure's side is no "but")
        lvl = "ok" if not limit or limit.startswith("limit PASS: ") else "warn" if limit.startswith("Limit not judged") else "bad"
        line = {"level": lvl, "head": "Measured cleanly" if lvl == "ok" else "Measured cleanly, but",
                "text": text(said, limit)}
    line["limit"] = limit
    return line
