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

# a check's family, by the code its name begins with or its path name, and its plain name
CHECKS = {
    "K1": ("own", "Analyzer's own margin"), "K2": ("ranges", "Range consistency"),
    "K3": ("lowpass", "With and without the low-pass"), "K4": ("known", "Known distortion"),
    "K5 two methods": ("methods", "Two methods agree"), "K5 split": ("split", "Lines and noise add up"),
    "K8": ("averages", "Two averages agree"), "two two-clock methods": ("clock", "Two clock methods agree"),
    "level": ("level", "Level"), "continuity": ("continuity", "Continuity"), "rate": ("rate", "Sample rate"),
    "wordlength": ("wordlength", "Word length"), "sublsb": ("sublsb", "Below the last bit"),
    "dop": ("dop", "DSD over PCM"),
}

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
    for a check the registry doesn't know."""
    name = str(check_name or "")
    for code in sorted(CHECKS, key=len, reverse=True):
        if name == code or name.startswith(code + " ") or name.startswith(code + ":"):
            return CHECKS[code]
    return None, "A check of this run"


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
    m = re.fullmatch(r"k\d+([A-Z]\w*)", code)
    if m:
        inner = m.group(1)[0].lower() + m.group(1)[1:]
        return READINGS.get(inner, READINGS.get(inner.lower(), "a reading of this run"))
    return "a reading of this run"
