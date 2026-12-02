"""Public names, and what each reading, series and check was made from, for anything a person reads: a part by the
level it was played at ("−1 dBFS", never "t1"), a check by what it looks at ("Range consistency", never "K2"), a
reading by its plain name. One registry, read by the window's projection (app/present.py); the procedures' own labels,
keys and check names stay as they are (analysis and the repeat procedure read them).

stamp() runs where a procedure's result is made (dac.meas.run): it sets each reading's and series' `stimulus` from the
parts the procedure read (codes, never English: the part named in the reading's key, the one part the procedure read,
or, for the procedures whose unsuffixed readings belong to the highest-level part read, that part), and adds to each
check's figures what it was made from (its family, the part, the channels) and its evidence as rows. Nothing it adds is
a figure: a reading, a bound, a standing or a word is never touched."""
from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable, List, Optional

from . import text as _text

# the procedures whose readings with no part in their key belong to the highest-level part the procedure read
# (spectra.x2_figures: "sinad", "enob" and the rest are the loudest tone's; the others carry ":<level re L1>")
HIGHEST_UNSUFFIXED = ("spectra.x2_figures",)
# readings whose key names no part though each is of one: polarity's two signals
KEY_PART = {"polarityBurst": "pol:burst", "polarityTwoTone": "pol:two-tone"}
# keys whose last code is a count, never a level re L1 (a repeat's index)
COUNTED = ("repeat:",)


def code_in(text: str, codes: Iterable[str]) -> Optional[str]:
    """The part code that a name or key names among `codes`, the longest first so "pol:two-tone" is never read as a
    part "pol"; None where it names none."""
    t = str(text or "")
    for code in sorted((str(c) for c in codes), key=len, reverse=True):
        if re.search(r"(?<![\w-])" + re.escape(code) + r"(?![\w-])", t):
            return code
    return None

# a reading's plain name, by its key's code (the key's first part: "thdn", "h2", "dynamicRange", "floor:-1" ...)
READINGS = {
    "thdn": "THD+N", "thdnRemovedBins": "THD+N, the removed bins", "thdnNarrow": "THD+N, narrow notch",
    "thdnClose": "Close to the tone", "thdnWide": "THD+N, beyond the band", "thdnUp": "THD+N one range up",
    "thdnAgain": "THD+N read again", "thdn22k4": "THD+N to 22.4 kHz", "thdnReach": "THD+N to the analyzer's reach",
    "thdnFull": "THD+N, the whole band", "dynamicRange": "Dynamic range", "dynamicRangeRemovedBins": "Dynamic range, the removed bins",
    "dynamicRangeNoNotch": "Dynamic range, no notch", "dynamicRangeUnweighted": "Dynamic range, unweighted",
    "drA": "Dynamic range, A-weighted", "drUnweighted": "Dynamic range, unweighted", "dr468Qp": "Dynamic range, ITU-R 468 quasi-peak",
    "gainMatching": "Channel match", "polarityBurst": "Polarity, burst", "polarityTwoTone": "Polarity, two tones",
    "sinad": "SINAD", "snr": "SNR", "enob": "ENOB", "sfdr": "SFDR", "excessNoise": "Excess noise",
    "floor": "Noise floor", "floorDensity": "Noise density", "foldCandidates": "Folded harmonics",
    "crosstalkFull": "Crosstalk, the whole band", "fullScaleV": "Full-scale output", "smallestSlipNs": "Smallest slip seen",
    "repeatSpread": "Spread over the repeats", "repeatSd": "Standard deviation over the repeats", "repeatMean": "Mean of the repeats",
}
for _h in range(2, 11):
    READINGS[f"h{_h}"] = f"H{_h}"
# a check's own readings with no plain name of their own above ("k1Noise", "k1IdleNoise")
CHECK_READINGS = {"noise": "Residual's level", "idleNoise": "Idle channel noise"}

# a check's family, by the code its name begins with or its path name (the procedures' own names, dac.model.PATH_CHECKS
# and the run's own checks by id), and its plain name; FAMILIES says what each guards and the scope its producer
# makes it at
CHECKS = {
    "K1": "own", "K2": "ranges", "K3 with and without": "lowpass", "K3 for DSD": "lowpass", "K4": "known",
    "K5 two methods": "methods", "K5 split": "split", "K8": "averages", "two two-clock methods": "clock",
    "readback": "readback", "rate": "rate", "level": "level", "word length (toggle)": "wordlength",
    "word length (sub-LSB tone)": "sublsb", "word length (dither)": "dither", "continuity": "continuity",
    "channels": "channels", "dop": "dop", "de-emphasis": "deemphasis", "bit for bit": "bitforbit",
    "staircase monotonic": "staircase", "DSD profile check": "dsdprofile",
}
# the run's own checks, by the id they are kept under, and the family each is a member of (a slip in the stream is
# continuity's own evidence: one check, never two rows)
# the reason each of the run's own checks stands for, where a run kept before reasons were recorded holds its id alone
RUN_REASONS = {"stream.slip": "slip", "stream.glitch": "glitch", "procedure.failed": "procedure-failed",
               "dac.mute": "mute-suspected", "clock.gate": "gated", "not.built": "not-built",
               "part.unreadable": "part-unreadable", "part.left": "left-out"}
# an older run's own checks, kept before they carried an id: each read by its words as the check it is (the window,
# the report and the film strip read them by this one list)
RUN_WARNINGS = (
    (re.compile(r"^(?P<label>.+?)(?: \((?P<ch>[LR])\))? is (?P<st>limited by the analyzer|limited by the test signal): "
                r"(?P<value>.*?)\.?$", re.S), "reading.limited"),
    (re.compile(r"^The DAC may mute on"), "dac.mute"),
    (re.compile(r"^\d+ readings? shown as a dash by the clock's gate"), "clock.gate"),
    (re.compile(r"^Not built yet, shown as dashes"), "not.built"),
    (re.compile(r"^The (?:description|signal|capture) of part "), "part.unreadable"),
    (re.compile(r"^\S.* was left out: it was not heard in "), "part.left"),
    (re.compile(r"^A slip in the stream"), "stream.slip"),
    (re.compile(r"^The block check(?: \(7\.3\))? flagged the record"), "stream.glitch"),
    (re.compile(r"^The procedure \S+ failed"), "procedure.failed"),
)


def procedure_copies(res: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """The run's list repeats each procedure's check in these words ("<Name> <word>: <detail>"): each, by its words."""
    out = {}
    for p in ((res or {}).get("dac") or {}).get("results") or []:
        for k in p.get("checks") or []:
            n = str(k.get("name") or "")
            out[_text.minus(f"{n[:1].upper() + n[1:]} {k.get('word')}: {k.get('detail')}")] = k
    return out


def run_check_id(c: Dict[str, Any]) -> Optional[str]:
    """The id of one of the run's own checks: its own, else the one its words name (an older run's); None for a
    procedure's check copied into the run's list."""
    if c.get("id"):
        return str(c["id"])
    for rx, cid in RUN_WARNINGS:
        if rx.search(str(c.get("text") or "")):
            return cid
    return None
RUN_CHECKS = {"stream.slip": "continuity", "stream.glitch": "continuity", "procedure.failed": "procedure",
              "reading.limited": "limited", "dac.mute": "mute", "clock.gate": "gate", "not.built": "notbuilt",
              "part.unreadable": "parts", "part.left": "parts"}
# each family: its plain name, what it guards (a few words), and the scope its producer makes it at: the whole run, a
# tone (one check per part played), a channel
FAMILIES = {
    "own": ("Analyzer's own margin", "each figure stands clear of the analyzer's own", "run"),
    "ranges": ("Range consistency", "harmonics against a change of input range", "tone"),
    "lowpass": ("With and without the low-pass", "nothing above the band upsets the input", "run"),
    "known": ("Known distortion", "a harmonic sent is read as sent", "channel"),
    "methods": ("Two methods agree", "a second method reads the same figure", "tone"),
    "split": ("Lines and noise add up", "the fitted lines and noise match the capture", "tone"),
    "averages": ("Two averages agree", "harmonics locked to the tone", "tone"),
    "clock": ("Two clock methods agree", "the harmonics by a second clock method", "tone"),
    "readback": ("What the device plays", "the device plays the format asked", "run"),
    "rate": ("Sample rate", "the DAC plays at the rate sent", "run"),
    "level": ("Level", "the full-scale output against its reference", "run"),
    "wordlength": ("Word length", "every bit sent reaches the output", "run"),
    "sublsb": ("Below the last bit", "the lowest bits pass unchanged", "run"),
    "dither": ("Word length, by dither", "the bits in use, by dither", "run"),
    "continuity": ("Continuity", "an unbroken stream to the DAC", "run"),
    "channels": ("Left and right", "each channel on its own input", "run"),
    "dop": ("DSD over PCM", "the DSD stream reaches the DAC whole", "run"),
    "deemphasis": ("De-emphasis", "no de-emphasis in the path", "run"),
    "bitforbit": ("Bit for bit", "the codes pass unchanged", "run"),
    "staircase": ("Staircase rises", "each step of the staircase rises", "run"),
    "dsdprofile": ("DSD profile", "the modulator profile's own figures", "run"),
    "procedure": ("Each procedure ran", "every procedure ran to its end", "run"),
    "limited": ("Readings at a limit", "each reading against what limits it", "run"),
    "mute": ("Silence played", "the DAC plays silence, not mute", "run"),
    "gate": ("The clock's gate", "readings that need the clock timed", "run"),
    "notbuilt": ("Not built yet", "readings this version does not make", "run"),
    "parts": ("Every part read", "every part played is analysed", "run"),
}
# the analogue after-run checks, by their id: the family each is a member of, its plain name and what it guards
ANALOGUE = {
    "thd.clipped": ("clipped", "Input headroom", "the readings come from an unclipped input"),
    "thd.clipped_retaken": ("clipped", "Input headroom", "the readings come from an unclipped input"),
    "thd.thd_over_thdn": ("thdthdn", "THD against THD+N", "THD and THD+N count the same harmonics"),
    "thd.window_chosen": ("window", "Window", "the window suits the tone"),
    "thd.skirt_past_notch": ("settled", "Tone settled", "a steady tone through the notch"),
    "thd.tone_wanders": ("settled", "Tone settled", "a steady tone through the notch"),
    "thd.notch_widened": ("notch", "Notch", "THD+N's notch as stated"),
    "thd.notch_departs": ("notch", "Notch", "THD+N's notch as stated"),
    "thd.leak_read_nothing": ("leakage", "Leakage", "the tone's leakage stays under the noise"),
    "thd.leak_near_floor": ("leakage", "Leakage", "the tone's leakage stays under the noise"),
    "thd.harmonics_beside": ("apart", "Harmonics apart", "each harmonic read apart from the tone"),
    "thd.spread_crowded": ("apart", "Harmonics apart", "each harmonic read apart from the tone"),
    "thd.harmonics_unread": ("apart", "Harmonics apart", "each harmonic read apart from the tone"),
    "thd.release_unsettled": ("range", "Range settled", "the input range settled before reading"),
    "thd.release_settled": ("range", "Range settled", "the input range settled before reading"),
    "thd.no_signal": ("tone", "A tone to read", "a tone stands clear of the noise"),
    "thd.no_tone_near_typed": ("tone", "A tone to read", "a tone stands clear of the noise"),
    "thd.moved_onto_bin": ("bin", "Tone on a bin", "the tone sits on an FFT bin"),
    "thd.sync_off_bin": ("bin", "Tone on a bin", "the tone sits on an FFT bin"),
    "path.loopback": ("connected", "What is connected", "the device named is the one in the loop"),
    "path.gain": ("gain", "Gain", "the gain is as expected"),
    "path.unheard": ("heard", "Each input hears", "each input hears its tone"),
    "parts.clipped_level": ("ratings", "Parts' ratings", "the output stays within the parts' ratings"),
    "parts.over_rating": ("ratings", "Parts' ratings", "the output stays within the parts' ratings"),
    "step.held_to_ceiling": ("step", "Recipe step", "the recipe's step as asked"),
    "step.note": ("step", "Recipe step", "the recipe's step as asked"),
    "step.referred": ("step", "Recipe step", "the recipe's step as asked"),
    "tone.mains": ("mains", "Clear of the mains", "hum is not read as the device's"),
    "mains.other": ("mains", "Clear of the mains", "hum is not read as the device's"),
    "band.reach": ("band", "The band read", "the band asked for is the band read"),
    "input.out_of_band": ("oob", "Above the band", "nothing strong above the audio band"),
    "input.peak": ("inpeak", "Input peak", "the inputs take no more than they may"),
}
# an analogue check made before checks carried an id (an older run): one row of its own, its words kept
ANALOGUE_UNNAMED = ("note", "After-run note", "what the run noticed after it ended")

# what a check bears on: the readings (by key code) a family's outcome can move, and whether it bears on every
# reading's standing rather than a value
AFFECTS = {
    "own": {"standings": True}, "ranges": {"keys": ["h2", "h3", "h4", "h5", "h6", "h7", "h8", "h9", "h10", "thdn"]},
    "methods": {"keys": ["thdn", "dynamicRange"]}, "split": {"keys": ["thdn", "sinad", "snr", "enob"]},
    "averages": {"keys": ["h2", "h3", "h4", "h5", "h6", "h7", "h8", "h9", "h10"]}, "clock": {"keys": ["thdn", "sinad", "snr"]},
    "level": {"keys": ["fullScaleV"]}, "continuity": {"all": True}, "rate": {"all": True}, "wordlength": {"all": True},
    "lowpass": {"keys": ["thdn"]}, "known": {"keys": ["thdn"]},
}


def _part_entry(part: Any) -> Dict[str, Any]:
    spec = getattr(part, "spec", None)
    return {"level": getattr(spec, "level", None), "freq": getattr(spec, "freq", None), "fmt": getattr(spec, "fmt", None),
            "kind": getattr(spec, "kind", None)}


def level_name(level: Optional[float], fmt: Optional[str] = "pcm") -> str:
    """A level as a person reads it: "−1 dBFS", "0 dBFS", "digital zero" (none), "−6 dB SA-CD" (DSD)."""
    if level is None:
        return "digital zero"
    unit = "dB SA-CD" if str(fmt or "").lower() == "dsd" else "dBFS"
    v = round(float(level), 2) + 0.0
    return _text.minus(f"{v:g}") + " " + unit


def stimulus(name: str, part: Any, l1_dbfs: Optional[float]) -> Dict[str, Any]:
    """What was played as a part: {part, name, level {value, unit}, re {value, unit} (re L1), hz, kind}: its public
    name is its real level, never "re L1" and never its code."""
    e = _part_entry(part)
    lvl = e["level"]
    unit = "dB SA-CD" if str(e["fmt"] or "").lower() == "dsd" else "dBFS"
    out = {"part": name, "name": level_name(lvl, e["fmt"]), "kind": e["kind"],
           "level": None if lvl is None else {"value": float(lvl), "unit": unit},
           "re": None if lvl is None or l1_dbfs is None else {"value": round(float(lvl) - float(l1_dbfs), 6), "unit": "dB re L1"},
           "hz": None if e["freq"] is None else float(e["freq"])}
    return out


def _used(res: Any, inp: Any) -> List[str]:
    """The parts the procedure's record says it read, as the input holds them (the record's parts, a map or a list)."""
    parts = (getattr(res, "record", None) or {}).get("parts")
    names = list(parts.keys()) if isinstance(parts, dict) else [p.get("name") for p in parts or [] if isinstance(p, dict)]
    return [n for n in names if n in (getattr(inp, "parts", None) or {})]


def _by_key(key: str, inp: Any, used: Iterable[str], l1: Optional[float]) -> Optional[str]:
    """The part a key names: one of its colon-separated codes that is a part the input holds ("k1Thdn:t0", "spectrum:
    t1:L:floor"), or a level re L1 as its last code ("floor:-1", "sinad:-60") matched to a part read at that level."""
    parts = getattr(inp, "parts", None) or {}
    if KEY_PART.get(str(key)) in parts:
        return KEY_PART[str(key)]
    bits = str(key).split(":")
    for i in range(len(bits)):
        for j in range(len(bits), i, -1):
            cand = ":".join(bits[i:j])
            if cand in parts and (i > 0 or j < len(bits)):
                return cand
    last = bits[-1] if len(bits) > 1 and not str(key).startswith(COUNTED) else None
    if last is not None and re.fullmatch(r"-?\d+(?:\.\d+)?", last) and l1 is not None:
        want = float(last)
        for n in used or parts:
            lvl = _part_entry(parts[n])["level"]
            if lvl is not None and abs((float(lvl) - float(l1)) - want) < 1e-6:
                return n
    return None


def stamp(res: Any, inp: Any) -> Any:
    """Each reading's and series' stimulus, and each check's family, part, channels and evidence rows, set from what
    the procedure read (see the module's words). Returns res."""
    parts = getattr(inp, "parts", None) or {}
    l1 = getattr(inp, "l1_dbfs", None)
    used = _used(res, inp)
    tones = [n for n in used if _part_entry(parts[n])["level"] is not None]
    only = used[0] if len(used) == 1 else None
    highest = max(tones, key=lambda n: float(_part_entry(parts[n])["level"])) if tones else None

    def which(key: str, unsuffixed_ok: bool) -> Optional[str]:
        n = _by_key(key, inp, used, l1)
        if n is None and unsuffixed_ok:
            n = only or (highest if res.procedure in HIGHEST_UNSUFFIXED else None)
        return n

    for r in getattr(res, "readings", []) or []:
        if getattr(r, "stimulus", None) is None:
            n = which(r.key, ":" not in r.key)
            if n is not None:
                r.stimulus = stimulus(n, parts[n], l1)
    for s in getattr(res, "series", []) or []:
        if getattr(s, "stimulus", None) is None:
            n = which(s.key, False)
            if n is not None:
                s.stimulus = stimulus(n, parts[n], l1)
    for c in getattr(res, "checks", []) or []:
        if getattr(c, "evidence", None) is not None:
            continue
        fam, plain = family(c.name)
        f = c.figures if isinstance(c.figures, dict) else {}
        # the part a check was made on: a part's code among its name's codes ("K2 two ranges (t1)"), else the one part
        # the procedure read
        part = code_in(c.name, parts) or only
        ch = f.get("channels") if isinstance(f.get("channels"), dict) else f
        c.evidence = {"family": fam, "name": plain, "part": part,
                      "stimulus": stimulus(part, parts[part], l1) if part in parts else None,
                      "channels": sorted(k for k in ("L", "R") if k in ch), "rows": rows(fam, f)}
    return res


def family(check_name: str) -> tuple:
    """(family id, plain name) of a check, by the code its name begins with or its path name; (None, a neutral name)
    for a check the registry doesn't know (a test pins that no check this version makes is one)."""
    name = str(check_name or "")
    for code in sorted(CHECKS, key=len, reverse=True):
        if any(n == code or n.startswith(code + " ") or n.startswith(code + ":") for n in (name, name[:1].lower() + name[1:])):
            return CHECKS[code], FAMILIES[CHECKS[code]][0]
    return None, UNKNOWN_CHECK


UNKNOWN_CHECK = "A check of this run"


def _db(v: Any, unit: str = "dB", signed: bool = False) -> str:
    try:
        return _text.num(float(v), unit, signed=signed) if v is not None and math.isfinite(float(v)) else _text.DASH
    except (TypeError, ValueError):
        return _text.DASH


def rows(fam: Optional[str], f: Dict[str, Any]) -> Dict[str, Any]:
    """A check's evidence as a table, from its structured figures: {head, rows}; empty rows where the family keeps
    none (the table then says so, never a row made up)."""
    ch = f.get("channels") if isinstance(f.get("channels"), dict) else {}
    if fam == "level":
        return {"head": ["Channel", "Full-scale output now", "Earlier", "Difference", "Within"],
                "rows": [[c, _text.num(x.get("nowL2V") or x.get("l2V"), "V"), _text.num(x.get("earlierV"), "V") if x.get("earlierV") else _text.DASH,
                          _db(x.get("earlierDb"), signed=True), "yes" if x.get("earlierOk") else "no" if x.get("earlierOk") is False else _text.DASH]
                         for c, x in sorted(ch.items())]}
    if fam == "continuity":
        return {"head": PILOT_HEAD, "rows": pilot_rows(f)}
    if fam == "methods":
        return {"head": ["Channel", "One method", "The other", "Difference"],
                "rows": [[c, _db(x.get("chain")), _db(x.get("bands")), _db(x.get("diff"), signed=True)]
                         for c, x in sorted(f.items()) if c in ("L", "R") and isinstance(x, dict)]}
    if fam == "split":
        out = []
        for c, x in sorted(f.items()):
            if c in ("L", "R") and isinstance(x, dict):
                for k, label in (("band", "In the band"), ("awayFromTone", "Away from the tone")):
                    y = x.get(k) or {}
                    out.append([c, label, _db(y.get("splitDbv"), "dBV"), _db(y.get("rawDbv"), "dBV"), _db(y.get("diffDb"), signed=True)])
        return {"head": ["Channel", "Where", "Lines and noise", "Raw capture", "Difference"], "rows": out}
    if fam == "ranges":
        out = []
        for c, x in sorted(ch.items()):
            for h, y in sorted(((x or {}).get("harmonics") or {}).items(), key=lambda t: int(t[0]) if str(t[0]).isdigit() else 0):
                d = (y or {}).get("difference") or {}
                out.append([c, f"H{h}", _difference_words(d), _db(d.get("overNoiseDb"), signed=True)])
        return {"head": ["Channel", "Harmonic", "Difference between ranges", "Over the noise"], "rows": out}
    if fam == "clock":
        return {"head": ["Agreement needed", "Least over the noise", "Largest difference"],
                "rows": [[_db(f.get("tolDb")), _db(f.get("minOverNoiseDb")), _db(f.get("largestDiffDb"))]] if f else []}
    if fam == "averages":
        return {"head": ["Flagged"], "rows": [[str(len(f.get("flagged") or [])) if f.get("flagged") else "none"]]}
    if fam == "own":
        st = f.get("standings") if isinstance(f.get("standings"), dict) else {}
        said = f.get("standingWords") if isinstance(f.get("standingWords"), dict) else {}
        return {"head": ["Reading", "Channel", "Standing"],
                "rows": [[reading_name(k.split("|")[0]), k.split("|")[1] if "|" in k else "", said.get(k) or v]
                         for k, v in st.items()]}
    return {"head": [], "rows": []}


def _difference_words(d: Dict[str, Any]) -> str:
    """A difference between ranges as the two-ranges check's verdict used it (dac.capture.difference_as_printed): its
    figure where it stands over its noise, else its "<" bound, rounded outward."""
    from dac import capture as _CP
    try:
        v, seen = _CP.difference_as_printed(d)
    except (KeyError, TypeError, ValueError):
        return _db(d.get("dbc"), "dBc")
    if v is None:
        return _text.DASH
    return _db(v, "dBc") if seen else _text.bound("<", v, "dBc")


PILOT_HEAD = ["Record", "Channel", "Verdict", "What the pilots found"]
PILOT_WORDS = ("confirmed", "not shown", "cannot tell", "failed")


def pilot_rows(f: Dict[str, Any]) -> List[List[str]]:
    """Continuity's evidence: each part played between pilots, what its pilots found ([design 7.3, 8.5]; the check's
    figures.parts, a map by part or, older, a list of parts by name), a row each: the part, the channel, the word and
    the words after it, as the page has always drawn them under the check."""
    parts = f.get("parts") if isinstance(f, dict) else None
    items = (list(parts.items()) if isinstance(parts, dict) else
             [(p.get("name"), p) for p in parts if isinstance(p, dict)] if isinstance(parts, list) else [])
    out = []
    for name, x in items:
        pl = x.get("pilots") if isinstance(x, dict) else None
        if not isinstance(pl, dict):
            continue
        word = pl.get("word") if pl.get("word") in PILOT_WORDS else None
        text = str(pl.get("text") or "").strip()
        if word and text.lower().startswith(word + ": "):
            text = text[len(word) + 2:]
        ch = pl.get("channel") if pl.get("channel") in ("L", "R") else "L R"
        out.append([str(name), ch, word or _text.DASH, text if word else "came back without one of the four words"])
    return out


def reading_name(key: str) -> str:
    """A reading's plain name by its key's codes: its first code's name, a part as its level never named ("k1Thdn:t0"
    reads "THD+N"); a key the registry doesn't know: "a reading of this run"."""
    code = str(key).split(":")[0]
    if code in READINGS:
        return READINGS[code]
    m = re.fullmatch(r"repeat:(\w+):(\d+)", str(key))            # one of the repeats, by what it read and its place
    if m:
        return f"{reading_name(m.group(1))}, reading {int(m.group(2)) + 1}"
    m = re.fullmatch(r"k\d+([A-Z]\w*)", code)
    if m:
        inner = m.group(1)[0].lower() + m.group(1)[1:]
        return READINGS.get(inner, CHECK_READINGS.get(inner, READINGS.get(inner.lower(), "a reading of this run")))
    return "a reading of this run"


# -- what a check's result says to a person: its label, and for each reason why, and what to do where that is true -----
# A check's word is one of the producer's four; what the window says of it is one of these labels, chosen from the word
# and the reason the producer recorded beside it (the mark beside the word: never a colour alone).
LABELS = {
    "confirmed": ("✓", "confirmed"), "failed": ("✗", "failed"),
    "missing": ("○", "not checked"), "unusable": ("○", "not checked"),
    "inconclusive": ("?", "inconclusive"), "limited": ("◐", "limited by the analyzer"),
    "signal": ("◐", "limited by the test signal"),
    "noted": ("i", "noted"), "unrecorded": ("◇", "reason not recorded"), "none": ("–", "does not apply"),
}
# the labels from the most to the least that needs the person
LABEL_ORDER = ("failed", "unrecorded", "missing", "unusable", "inconclusive", "limited", "signal", "noted", "confirmed", "none")
# limits on what the table below holds, so a cell and a row stay short (tests/test_check_reasons.py)
CELL_MAX, WHY_MAX, DO_MAX = 18, 150, 100


def _r(label: str, cell: str, why: str = "", do: str = "") -> Dict[str, str]:
    return {"label": label, "cell": cell, "why": why, "do": do}


# Every reason a producer records (dac.meas.checks, dac.clock.turnback, dac.pathcheck, app.dacanalyse, app.engine): the
# label it gives a check that is not "confirmed", one or two words for a cell, and why and what to do only where those
# words are true at every place the code is written (the producer's own words, kept with the check, say the rest).
# What a failure means for the readings is never said here: the page counts it from the figures.
REASONS = {
    # not checked: something it needs is missing
    "no-characterisation": _r("missing", "none usable", "The run had no usable characterisation of the analyzer for these inputs.",
                              "Characterise the analyzer for these inputs, then measure again."),
    "no-own-figure": _r("missing", "no own figure", "The analyzer's characterisation holds no figure of its own here."),
    "no-loopback": _r("missing", "no loopback"),
    "no-figure": _r("missing", "nothing to judge", "No figure was read for this check to judge."),
    "not-read-up": _r("missing", "one range only", "The tone was not read one range up."),
    "one-side-only": _r("missing", "one side only", "A figure was read with or without the low-pass, not both."),
    "not-comparable": _r("missing", "not comparable", "The two figures could not be compared."),
    "few-phases": _r("missing", "too few phases", "A circle needs three phases or more of the known harmonic."),
    "no-sent-level": _r("missing", "no sent level", "The level the harmonic was sent at is not known."),
    "no-reference": _r("missing", "no reference", "", "Give the maker's full-scale output on the DAC page."),
    "no-l2-now": _r("missing", "no L2 now", "This run gives no L2 at L1 to hold against the earlier run's."),
    "no-tone-sent": _r("missing", "no tone sent", "No tone was sent on this channel."),
    "averaged": _r("missing", "read by periods", "The signal was read by averaging its periods, not as lines."),
    "untimed": _r("missing", "nothing to time", "Nothing in the records could show a slip."),
    "left-out": _r("missing", "left out", "A part was left out of the run: it was never heard."),
    "not-measured": _r("missing", "not measured", "Nothing was measured for this check."),
    "not-built": _r("missing", "not built yet", "This version does not make these readings yet."),
    "off-bin": _r("missing", "tone off a bin", "Synchronous averaging needs the tone on an FFT bin.", "Turn Round to the FFT on."),
    "l1-moved": _r("missing", "L1 moved", "L1 differs from the earlier run's, and no gain at a linear drive was given."),
    "channel-unseen": _r("missing", "not seen", "A channel was not seen over the noise."),
    # not checked: the recording was unusable
    "overloaded": _r("unusable", "overloaded", "The analyzer's input was overloaded on this capture."),
    "not-on-grid": _r("unusable", "clock not timed", "The capture was not brought onto the DAC's grid."),
    "no-split": _r("unusable", "not split", "The capture could not be split into lines and noise."),
    "no-tone-found": _r("unusable", "no tone found", "The tone was not found in the capture.",
                        "Check the connection and the level, then measure again."),
    "empty-band": _r("unusable", "nothing in band", "Nothing was read in the band."),
    "no-harmonic-line": _r("unusable", "no line", "The harmonic was not among the lines fitted."),
    "no-raw-span": _r("unusable", "no raw capture", "The stretch of the raw capture could not be found."),
    "too-short": _r("unusable", "too short", "The capture is shorter than one block.",
                    "Use longer readings (Each reading lasts, on the DAC page)."),
    "few-periods": _r("unusable", "too short", "The record holds fewer than two of the signal's periods.",
                      "Use longer readings (Each reading lasts, on the DAC page)."),
    "no-circle": _r("unusable", "no circle", "No circle could be fitted through the phases read."),
    "unreadable": _r("unusable", "unreadable", "The capture could not be read for this check."),
    "part-unreadable": _r("unusable", "part unreadable", "A part could not be analysed and is left out."),
    "part-missing": _r("unusable", "capture missing", "A part's capture is not in the run's recording."),
    "clipped-level": _r("unusable", "input clipped", "The input clipped, so the level the output reached is not known.",
                        "Choose a higher input range and measure again."),
    "digest-differs": _r("unusable", "not as sent", "A part's signal made again does not match what was played."),
    # inconclusive
    "under-noise": _r("inconclusive", "in noise", "No harmonic stood far enough over the noise to compare."),
    "bound": _r("inconclusive", "a bound", "The figure is known only as a bound."),
    "weak-phase": _r("inconclusive", "a phase not clear", "A phase step did not stand clear of the noise."),
    "moved": _r("inconclusive", "DAC moved", "The range read again differs: the DAC moved between captures."),
    "in-doubt-band": _r("inconclusive", "within doubt", "The difference is within what the repeat can resolve."),
    "one-method-only": _r("inconclusive", "one method only", "A harmonic was read by one method only."),
    "pilots-unclear": _r("inconclusive", "pilots unclear", "The pilots or the block check could not tell."),
    "partial-records": _r("inconclusive", "not every record", "Not every record could show a slip of one frame."),
    "coarse-slip": _r("inconclusive", "coarse timing", "The smallest slip it could show is over one frame."),
    "pilots-depart": _r("inconclusive", "pilots depart", "The pilots round a record depart from where they were expected."),
    "set-aside": _r("inconclusive", "not timed", "A record the program does not time, played without pilots."),
    "glitch": _r("inconclusive", "glitch", "The block check flagged a glitch with no slip in the stream."),
    "mute-suspected": _r("inconclusive", "may mute", "The DAC may mute on silence."),
    "gated": _r("inconclusive", "gated", "The clock's gate held back readings it could not time."),
    "skirt-past-notch": _r("inconclusive", "tone wanders", "The tone's skirt reaches past THD+N's notch."),
    "tone-wanders": _r("inconclusive", "tone wanders", "The tone wanders within the block."),
    "leakage": _r("inconclusive", "leakage", "The tone's leakage through the window reaches near the noise."),
    "harmonics-unresolved": _r("inconclusive", "not apart"),
    "unsettled": _r("inconclusive", "not settled", "The tone had not settled after the range changed."),
    "mains-near": _r("inconclusive", "near the mains", "The tone sits on or near the mains."),
    "mains-other": _r("inconclusive", "other mains", "The input hums at another mains frequency than the one set.",
                      "Set Mains to the frequency found, then run again."),
    "band-reach": _r("inconclusive", "band cut short", "The band asked for is wider than this sample rate reaches."),
    "out-of-band": _r("inconclusive", "above the band", "Strong energy above the audio band reaches the input."),
    "device-in-loop": _r("inconclusive", "not a loopback"),
    "device-missing": _r("inconclusive", "device missing?", "A device is named, but this reads like a bare loopback."),
    # limited by the analyzer or the signal
    "analyzer-limited": _r("limited", "analyzer's share"),
    "signal-limited": _r("signal", "test signal"),
    "near-analyzer": _r("limited", "near analyzer", "Near the analyzer's own: the figure lies in a range."),
    # what a failed check records beside its word
    "slip": _r("failed", "stream broke", "", "Check the player and the connection, then measure again."),   # (an earlier run's)
    "flagged": _r("failed", "flagged", "", "Check the player and the connection, then measure again."),
    "stream-reported": _r("failed", "stream reported", "The stream reported underruns or overloads.",
                          "Check the player and the connection, then measure again."),
    "disagree": _r("failed", "disagree", "The two readings differ by more than they may."),
    "power-only": _r("failed", "power only", "The power average shows more than the vector average: part of the line is "
                                             "not locked to the signal."),
    "vector-only": _r("failed", "vector only", "The vector average shows more than the power average holds."),
    "level-moved": _r("failed", "level moved", "The level differs from its reference."),
    "channel-gone": _r("failed", "channel gone", "A channel's output is gone."),
    "procedure-failed": _r("failed", "did not run", "A procedure failed while it ran."),
    "clipped": _r("failed", "clipped", "The analyzer's input clipped.", "Choose a higher input range and measure again."),
    "over-rating": _r("failed", "over rating", "The output went over a part's rating.", "Lower the level."),
    "unheard": _r("failed", "unheard", "An input heard no tone.", "Check the connection, then measure again."),
    "input-peak": _r("failed", "input peak", "An input read more than the peak this program lets it take.",
                     "Lower the level, or put a divider before the inputs."),
    "retaken": _r("noted", "taken again", "A peak the first look missed clipped the input: the reading was taken again."),
}
NOT_RECORDED = "reason not recorded"
SEVERAL = "several"


def _codes(v: Any) -> List[str]:
    """A member's reasons: one code, or a list of them."""
    return [str(x) for x in v] if isinstance(v, (list, tuple)) else [str(v)] if v else []


def describe(family: Optional[str], word: str, reason: Optional[str], reasons: Optional[Dict[str, Any]] = None
             ) -> Dict[str, Any]:
    """What the window says of a check's result: {label, mark, word, cell, why, do, reason}, from the producer's word
    and the reason it recorded beside it; "several" (its members differ) takes the weakest of its members' labels. A
    check kept with no reason (a run kept before reasons were recorded) says "reason not recorded" unless it failed."""
    if word == "confirmed":
        label, r = "confirmed", {"cell": "confirmed", "why": "", "do": ""}
    elif word == "noted":
        label, r = "noted", {"cell": "noted", "why": "", "do": ""}
    elif word == "not applicable":
        label, r = "none", {"cell": "–", "why": "", "do": ""}
    elif reason == SEVERAL:
        labels = [REASONS[c]["label"] for v in (reasons or {}).values() for c in _codes(v) if c in REASONS]
        label = "failed" if word == "failed" else min((x for x in labels if x != "failed"), key=LABEL_ORDER.index,
                                                      default="inconclusive")
        r = {"cell": "several reasons", "why": "", "do": ""}
    elif reason in REASONS:
        r = dict(REASONS[reason])
        label = "failed" if word == "failed" else (r["label"] if r["label"] != "failed" else "inconclusive")
    elif word == "failed":
        label, r = "failed", {"cell": "failed", "why": "", "do": ""}
    else:
        label, r = "unrecorded", {"cell": "not recorded", "why": "", "do": ""}
    mark, said = LABELS[label]
    return {"label": label, "mark": mark, "word": said, "cell": r["cell"], "why": r["why"], "do": r["do"],
            "reason": reason if reason in REASONS or reason == SEVERAL else None}


def guards(family: Optional[str]) -> str:
    """What a check guards, in a few words ('' for a family the registry doesn't know)."""
    if family in FAMILIES:
        return FAMILIES[family][1]
    for fam, name, g in ANALOGUE.values():
        if fam == family:
            return g
    return ""


def scope(family: Optional[str]) -> str:
    """The scope a family's producer makes its check at: "run", "tone" or "channel"."""
    return FAMILIES[family][2] if family in FAMILIES else "run"


CONTINUITY_HEAD = ["Record", "Channel", "Result", "What was found"]
# what a record that kept the run from confirmed is said to be, by its reason, in its row
RECORD_WORDS = {"untimed": "nothing in it could show a slip: no tone to time, no pilots round it and no periods to compare",
                "coarse-slip": "it could not show a slip of one frame", "set-aside": "not judged for continuity: a record the "
                "program does not time, played without pilots", "pilots-depart": "the pilots round it depart from where the "
                "first predicts the second", "left-out": "left out of the run"}


def _parts_of(f: Dict[str, Any]) -> Dict[str, Any]:
    """A continuity check's records by name: its map, or an older record's list of them."""
    parts = f.get("parts") if isinstance(f, dict) else None
    if isinstance(parts, list):
        return {str(x.get("name")): x for x in parts if isinstance(x, dict) and x.get("name")}
    return parts if isinstance(parts, dict) else {}


def continuity_rows(f: Dict[str, Any], reasons: Optional[Dict[str, Any]] = None) -> List[List[str]]:
    """Continuity's evidence, a row a finding: the records it was found in (a part's own, one range up, read again),
    the channels, the result with its mark, and what was found in the producer's own words. A record is confirmed only
    where the run recorded it among those checked; a run kept before reasons were recorded gives a record its status
    from the lists it kept (not timed, could not show one frame, set aside), else "reason not recorded". What failed
    comes first; records with the same finding are one row."""
    parts = _parts_of(f)
    reasons = reasons or {}
    lists = {code: set(f.get(key) or []) for key, code in (("notTimed", "untimed"), ("notChecked", "coarse-slip"),
                                                         ("setAside", "set-aside"), ("pilotDeparts", "pilots-depart"))}
    checked = set(f.get("checked") or [])
    found: Dict[tuple, List[str]] = {}
    for label, x in parts.items():
        if not isinstance(x, dict):
            continue
        pl = x.get("pilots") if isinstance(x.get("pilots"), dict) else {}
        ch = pl.get("channel") if pl.get("channel") in ("L", "R") else "L R"
        flags = [str(w) for w in x.get("flags") or []]
        codes = _codes(reasons.get(label)) or [c for c, ls in lists.items() if label in ls]
        text = str(pl.get("text") or "").strip()
        for w in PILOT_WORDS:
            if text.lower().startswith(w + ": "):
                text = text[len(w) + 2:]
        if flags:
            row = ("failed", "; ".join(flags))
        elif x.get("doubts"):
            row = ("cannot tell", "; ".join(str(w) for w in x["doubts"]))
        elif pl.get("word") in PILOT_WORDS and pl.get("word") != "confirmed":
            row = ("failed" if pl["word"] == "failed" else "cannot tell", f"the pilots around {label}: {text}")
        elif codes:
            row = ("cannot tell", RECORD_WORDS.get(codes[0]) or REASONS.get(codes[0], {}).get("why", "").rstrip("."))
        elif label in checked or pl.get("word") == "confirmed":
            slip = x.get("smallestSlipS") if not pl else pl.get("smallestSlipS", x.get("smallestSlipS"))
            row = ("confirmed", (f"the pilots around {label}: {text}" if pl.get("word") == "confirmed" else "nothing flagged")
                   + (f"; the smallest slip it could show {_slip_words(slip)}"
                      if not pl and isinstance(slip, (int, float)) and math.isfinite(slip) else ""))
        else:
            row = ("unrecorded", "")
        d = (describe("continuity", row[0], codes[0] if codes else None) if row[0] != "unrecorded"
             else {"mark": LABELS["unrecorded"][0], "word": NOT_RECORDED})
        found.setdefault((ch, f"{d['mark']}\u00a0{d['word']}", row[1]), []).append(str(label))   # (mark and word kept together)
    out = [["; ".join(labels), ch, said, words] for (ch, said, words), labels in found.items()]   # (a name may hold a comma)
    out.sort(key=lambda r: 0 if r[2].startswith(LABELS["failed"][0]) else 1)
    return out


def _slip_words(s: float) -> str:
    return _text.num(s * 1e9, "ns") if s < 1e-6 else _text.num(s * 1e6, "µs") if s < 1e-3 else _text.num(s * 1e3, "ms")


def own_rows(f: Dict[str, Any]) -> List[tuple]:
    """The analyzer's own margin's evidence, a row a figure and channel: (its key, [reading, channel, standing])."""
    st = f.get("standings") if isinstance(f.get("standings"), dict) else {}
    said = f.get("standingWords") if isinstance(f.get("standingWords"), dict) else {}
    return [(k, [reading_name(k.split("|")[0]) + _part_of(k), k.split("|")[1] if "|" in k else "", said.get(k) or v])
            for k, v in st.items()]


def _part_of(key: str) -> str:
    """The part a reading's key names after its code ("k1H3:t1|L": " · t1"), put as its level by the page."""
    bits = key.split("|")[0].split(":")
    return (" · " + bits[1]) if len(bits) > 1 and bits[1] else ""


SHORT_WORDS = 200          # a check's words printed whole up to this long; longer, a run kept before they were short


def said_words(text: str) -> str:
    """A check's stored words as a person reads them: the window's word for the producer's "cannot tell"."""
    return re.sub(r"\b([Cc])annot tell\b", lambda m: ("I" if m.group(1) == "C" else "i") + "nconclusive", str(text or ""))


def check_said(c: Dict[str, Any]) -> tuple:
    """A kept check (its JSON) as the record and the report print it: (its plain name, its label's word and its words,
    the rows of what fell short). Its words whole where short (a run made now); a run kept before, whose words list
    its members, said in counts from its figures, the members then rows."""
    fam, plain = family(c.get("name"))
    d = describe(fam, c.get("word"), c.get("reason"), c.get("reasons"))
    words = said_words(c.get("detail") or "")
    f = c.get("figures") if isinstance(c.get("figures"), dict) else {}
    short = []
    if fam == "own":
        st = f.get("standings") if isinstance(f.get("standings"), dict) else {}
        short = [[f"{row[0]}, {row[1]}" if row[1] else row[0], row[2]] for k, row in own_rows(f) if st.get(k) != "verified"]
        if len(words) > SHORT_WORDS:
            # an older run's list of figures, said in counts by standing (each figure is a row below)
            by: Dict[str, int] = {}
            for v in st.values():
                if v != "verified":
                    by[{"bound": "a bound", "interval": "between"}.get(v, v)] = by.get({"bound": "a bound", "interval": "between"}.get(v, v), 0) + 1
            words = f"Of {len(st)} figures beside the analyzer's own: " + ", ".join(f"{n} {w}" for w, n in by.items()) + "."
    elif fam == "continuity" and len(words) > SHORT_WORDS and c.get("word") != "failed":
        # (a failed check keeps its own words: they name the record that broke and what broke it)
        parts = _parts_of(f)
        words = (f"{len(f.get('checked') or [])} of {len(parts)} records could show a slip of one frame, and none was "
                 f"flagged; {len(f.get('notChecked') or []) + len(f.get('notTimed') or [])} could not.")
    elif len(words) > SHORT_WORDS and c.get("word") != "failed":
        cut = words[:SHORT_WORDS].rsplit(". ", 1)[0]
        words = cut + ("." if not cut.endswith(".") else "") + " (shortened: the run's record keeps it whole)"
    head = d["word"] + (f" ({d['cell']})" if d["label"] not in ("confirmed", "failed", "unrecorded", "noted") and d["cell"] else "")
    return plain if fam else str(c.get("name") or "check"), head + (f": {words}" if words else ""), short
