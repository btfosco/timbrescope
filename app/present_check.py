"""The DAC check page ("DAC: device and path", measurement `dac`) as its run's presentation, built as the other pages'
are (app.present): what the check found of the converter and the path to it, from the run as it was kept, nothing
judged again.

First, open: one line of what this DAC and path are good for (`summary.line`), counted from the checks and the figures,
and the summary table (`summary.rows`): a row a check (the checks' own rows, by their plain names, with what each found
in figures, how it stands and why) or a finding the check reads (polarity, read on a DSD stream; on PCM read by Level &
distortion, said so). Then the cards: the maximum usable level, the output there, the full-scale output and the clock
offset (a DSD check: its highest usable level, its output at 0 dB SA-CD, its DSD-to-PCM offset and the clock). Then
"The DAC, as this run played it" (`asPlayed`): the route, device, format, what the device reported, and what was said
of it, each as the run recorded it (the window sets what is set now beside it). The graph's views: the clock per
block, the mains on digital zero, the level ladder. Every reading: the figures, the mains lines, and the run's other
readings procedure by procedure.

Each figure is what the old page drew, from the same fields: the run's readings where it kept them, else its record's
and its channels' (an older record), each dash with the reason the run recorded or the old page gave."""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional

from dac import names as NM
from dac import text as T

from . import present as PR
from . import words as W

NR = "not recorded with the run"                 # (the old page's words for what a run did not record)
VIEW_NAMES = {"clock": "Clock per block", "spectrum": "Mains on digital zero", "levels": "Level ladder",
              "clock-s-ns": "Timing per block"}
VIEW_ORDER = ("clock", "spectrum", "levels", "clock-s-ns")
NAMES = {"l1Dbfs": "Maximum usable level", "l2V": "Output at the maximum usable level", "#fullScale": "Full-scale output",
         "clockPpm": "Clock offset", "#drift": "Clock drift over the check", "#sigma": "Clock timing scatter",
         "gainDbVfs": "Gain", "compressionFs": "Compression at full scale", "powerLine": "Mains hum on digital zero",
         "powerLineReL2": "Mains hum against the full-level output", "#l1sacd": "Highest usable level",
         "sacdV": "Output at 0 dB SA-CD", "dsdOffsetDb": "DSD-to-PCM offset", "dsdPolarity": "Polarity",
         "#l2dsd": "Output at the highest usable level"}
HOVER = {"l1Dbfs": "The highest level it plays before its distortion or output gives way.",
         "l2V": "Its output voltage at the maximum usable level.",
         "#fullScale": "The output a full-scale sine would make, from the gain.",
         "clockPpm": "How fast its clock runs against the analyzer's, parts per million.",
         "#drift": "How the clock offset moved while the check played.",
         "#sigma": "How far the timing scatters about the fitted clock.",
         "gainDbVfs": "Full-scale output in dB re 1 V, read from −20 dBFS.",
         "compressionFs": "The output at full scale less what the gain predicts.",
         "powerLine": "The mains lines summed, with digital zero playing.",
         "powerLineReL2": "The mains lines against the output at the maximum usable level.",
         "#l1sacd": "The highest DSD level it plays cleanly, in dB SA-CD.",
         "sacdV": "Its output for the DSD reference level, 0 dB SA-CD.",
         "dsdOffsetDb": "Its output at 0 dB SA-CD against its PCM full scale.",
         "dsdPolarity": "Whether a DSD tone comes out the same way up.",
         "#l2dsd": "Its output at the highest usable DSD level."}
TOPIC = {"l1Dbfs": "max_input_level", "l2V": "max_input_level", "#fullScale": "dac_full_scale", "clockPpm": "dac_gate",
         "#drift": "dac_gate", "#sigma": "dac_gate", "gainDbVfs": "dac_full_scale", "compressionFs": "dac_full_scale",
         "powerLine": "dac_standing", "powerLineReL2": "dac_standing", "#l1sacd": "db_sacd", "sacdV": "db_sacd",
         "dsdOffsetDb": "db_sacd", "dsdPolarity": "dac_standing", "#l2dsd": "db_sacd"}


def _ok(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _first(*xs):
    return next((x for x in xs if x is not None), None)


def _dbv_dbu(v: float, toward: Optional[str] = None) -> str:
    """A voltage's dBV and dBu, beside it (0 dBu: 0.775 V, the square root of 0.6)."""
    return (f"{T.num(20 * math.log10(v), 'dBV', signed=True, toward=toward)} · "
            f"{T.num(20 * math.log10(v / math.sqrt(0.6)), 'dBu', signed=True, toward=toward)}")


def _volts(v: float, where: str = "", standing: str = "measured", why: str = "") -> Dict[str, Any]:
    return PR.cell(float(v), W.volts(float(v)), "V", "dac", standing=standing, why=why, alt=_dbv_dbu(float(v)),
                   **({"where": where} if where else {}))


def _fig(value: float, unit: str, signed: bool = False, where: str = "", standing: str = "measured",
         why: str = "") -> Dict[str, Any]:
    return PR.cell(float(value), T.num(float(value), unit, signed=signed), unit, "dac", standing=standing, why=why,
                   **({"where": where} if where else {}))


def _dash(why: str, standing: str = "not measured") -> Dict[str, Any]:
    return PR.cell(None, "—", why=why, standing=standing)


def _figure(fid: str, per: Dict[str, Dict[str, Any]], card: bool, order: int, detail=None, record=None) -> Dict[str, Any]:
    f = PR._figure(fid, NAMES[fid], per, card, order)
    f.update(detail=list(detail or []), table=None, rows=[], record=list(record or []), topic=TOPIC.get(fid, "dac_standing"),
             hover=HOVER.get(fid, ""))
    return f


def _per_reading(by: Dict[str, Dict[str, Any]], key: str, both: bool = False) -> Dict[str, Dict[str, Any]]:
    """A reading's cells as the run read them, a channel each (its reading of both channels too only where both)."""
    f = by.get(key)
    if not f:
        return {}
    per = dict(f.get("per") or {})
    if not both and "LR" in per and ("L" in per or "R" in per):
        per.pop("LR")                              # (the reading of both channels: the lower of the two, said in Detail)
    return per


def check(res: Dict[str, Any], got: Dict[str, Any]) -> Dict[str, Any]:
    """The page's presentation before its checks are named against its figures (app.present does that, and its line,
    notices and summary after)."""
    from . import dacviews as DV
    out = PR._dac(res, got, page="dac")
    by = {f["id"]: f for f in out["figures"]}
    d = res.get("dac") or {}
    rec = d.get("record") or {}
    chans = res.get("channels") or {}
    levels = DV._Levels(res)
    dsd = PR.is_dsd(res)
    val = lambda k: _first(d.get(k), rec.get(k))       # noqa: E731  (the run's own, else its record's, as the old page read it)
    clock = d.get("clock") or {}
    figs: List[Dict[str, Any]] = []
    order = iter(range(1, 100))
    l1 = None if dsd else val("l1Dbfs")
    hi = val("l1DbSacd") if dsd else None
    l1_known = _ok(hi) if dsd else _ok(l1)

    if not dsd:
        # the maximum usable level: each channel's reading, else the run's figure; a bound under the ladder's lowest step;
        # a dash with the reason the check recorded (its clock's gate, a break in the stream)
        per = _per_reading(by, "l1Dbfs")
        if not any(_ok((c or {}).get("value")) for c in per.values()):
            under = rec.get("l1UnderDbfs")
            # (the output measured there beside it, as the old tile had it; else the volts the gain makes there)
            l2v = val("l2V")
            vv = (f"{W.volts(float(l2v))} out" if _ok(l2v) and float(l2v) > 0 else levels.volts(float(l1), "dBFS", "")) if l1_known else None
            per = ({"LR": dict(_fig(l1, "dBFS"), alt=vv or "")} if l1_known else
                   {"LR": PR.cell(float(under), T.bound("<", float(under), "dBFS"), "dBFS", "dac", bound="<", standing="a bound",
                                  why="under the ladder's lowest step")} if _ok(under) else
                   {"LR": _dash(rec.get("l1Why") or "not found in this check")})
        detail = [["Against", "a full-scale sine, RMS (dBFS)"]]
        if l1_known and len([c for c in per.values() if _ok((c or {}).get("value"))]) > 1:
            detail.append(["Later runs play to", f"the lower of the two channels, {T.num(l1, 'dBFS')}"])
        figs.append(_figure("l1Dbfs", per, True, next(order), detail))

    # the output at the maximum usable level (L2): each channel's, else the run's; a dash with its reason
    l2_by = {c: v for c, v in (rec.get("l2VByChannel") or {}).items() if _ok(v) and v > 0}
    l2 = val("l2V")
    if len(l2_by) > 1:
        per = {c: _volts(l2_by[c]) for c in ("L", "R") if c in l2_by}
    elif _ok(l2) and l2 > 0:
        per = {"LR": _volts(l2)}
    else:
        why = rec.get("l2Why") or (("not known while the highest level is not" if dsd else
                                    "not known while the maximum usable level is not") if not l1_known else "not measured")
        per = {"LR": _dash(why)}
    figs.append(_figure("#l2dsd" if dsd else "l2V", per, not dsd, next(order),
                        [["At", "the highest usable level" if dsd else "the maximum usable level, through the low-pass, RMS"]]))

    # the output a full-scale sine makes: from the gain the check read at −20 dBFS, else from L1 and L2, said which
    answers = rec.get("answers") if isinstance(rec.get("answers"), dict) else {}
    maker = answers.get("fullScaleV", rec.get("fullScaleV"))
    fs_from = {c: levels.full_scale_from(c) for c in ("L", "R")}
    per = {}
    for c in ("L", "R"):
        v = levels.full_scale_v(c)
        if v is not None and v > 0:
            per[c] = _volts(v, "from the gain at −20 dBFS" if fs_from[c] == DV.FULL_SCALE_FROM_GAIN else
                            "from the maximum usable level and the output there: no gain measured")
    if not per:
        per = {"LR": _dash("not known: no PCM gain measured in this check" if dsd else
                           "not known: no gain measured, and the maximum usable level or the output there not known")}
    detail = [["The maker gives", W.volts(float(maker)) if _ok(maker) and float(maker) > 0 else
               (NR if maker is None and d else "not given")]]
    figs.append(_figure("#fullScale", per, not dsd, next(order), detail))

    if dsd:
        # a DSD check: its levels in dB SA-CD; the highest usable level is read by the level sweep (this check plays
        # nothing above 0 dB SA-CD), the output at 0 dB SA-CD and the offset against PCM full scale by the check
        figs.insert(0, _figure("#l1sacd", {"LR": _fig(hi, "dB SA-CD", signed=True) if _ok(hi) else
                                           _dash("the level sweep reads it, not this check")}, True, 0,
                               [["Against", "0 dB SA-CD; found by the level sweep, up to +3.10 dB SA-CD"]]))
        per = _per_reading(by, "sacdV")
        if not any(_ok((c or {}).get("value")) for c in per.values()):
            sacd = val("sacdV")
            per = ({"LR": _volts(sacd)} if _ok(sacd) and sacd > 0 else
                   {"LR": _volts(levels.sacd, "from the DSD-to-PCM offset and the output at full scale")} if levels.sacd else
                   {"LR": _dash("not measured in this check")})
        else:
            per = {c: dict(x, alt=_dbv_dbu(float(x["value"]))) if _ok((x or {}).get("value")) else x for c, x in per.items()}
        figs.insert(1, _figure("sacdV", per, True, 0, [["At", "0 dB SA-CD, a 1 kHz tone"]]))
        per = _per_reading(by, "dsdOffsetDb")
        if not any(_ok((c or {}).get("value")) for c in per.values()):
            off = val("dsdOffsetDb")
            per = {"LR": _fig(off, "dB", signed=True) if _ok(off) else _dash("not measured in this check")}
        for x in per.values():
            if _ok(x.get("value")):
                x["where"] = "0 dB SA-CD against PCM full scale"
        figs.insert(2, _figure("dsdOffsetDb", per, True, 0))

    # the clock: its offset against the analyzer's, then its drift and scatter over the check, as the run fitted them
    ppm = _first(clock.get("ppm"), ((by.get("clockPpm") or {}).get("per") or {}).get("LR", {}).get("value"))
    figs.append(_figure("clockPpm", {"LR": _fig(ppm, "ppm", signed=True, where="against the analyzer's clock") if _ok(ppm)
                                     else _dash("no clock fit in this check")}, True, next(order),
                        [["Against", str(clock.get("label") or "the analyzer's clock")]] +
                        ([["Read from", next((x["name"] for x in out["stimuli"] if x["id"] == clock.get("fromPart")), "a record of this run")]]
                         if clock.get("fromPart") else [])))
    drift = clock.get("driftPpmPerS")
    figs.append(_figure("#drift", {"LR": _fig(drift, "ppm/s", signed=True) if _ok(drift) else _dash("no clock fit in this check")},
                        False, next(order)))
    sigma = clock.get("sigmaNs")
    if _ok(sigma):
        figs.append(_figure("#sigma", {"LR": PR.cell(float(sigma), DV._time_words(float(sigma)), "ns", "dac", standing="measured")},
                            False, next(order)))

    if not dsd:
        # the gain and the compression at full scale as the check read them (each channel's), else as its channels
        # keep them; the compression, where not read, the output at L1 less the gain
        per = _per_reading(by, "gainDbVfs") or {c: _fig(chans[c]["gainDbVfs"], "dB(V/FS)", signed=True)
                                                for c in ("L", "R") if _ok((chans.get(c) or {}).get("gainDbVfs"))}
        if per:
            figs.append(_figure("gainDbVfs", per, False, next(order), [["Read from", "the tone at −20 dBFS, scaled up 20 dB"]]))
        per = _per_reading(by, "compressionFs") or {c: _fig(chans[c]["compressionFs"], "dB", signed=True)
                                                    for c in ("L", "R") if _ok((chans.get(c) or {}).get("compressionFs"))}
        if not per:
            g = levels._gain("")
            l2v = min(l2_by.values()) if l2_by else l2
            per = ({"LR": _fig(20 * math.log10(l2v) - g, "dB", signed=True, where="the output at the maximum usable level less the gain")}
                   if g is not None and _ok(l2v) and l2v > 0 else
                   {"LR": _dash("not known without the gain and the output at the maximum usable level")})
        figs.append(_figure("compressionFs", per, False, next(order)))
        for k in ("powerLine", "powerLineReL2"):
            per = _per_reading(by, k)
            if per:
                figs.append(_figure(k, per, False, next(order), [["Read on", "digital zero: the mains lines' band-passes summed"]]))
    else:
        per = _per_reading(by, "dsdPolarity")
        if per:
            # (a polarity in degrees in its word, as the standard reports it: more than 90° either way inverting)
            for c, x in list(per.items()):
                if _ok((x or {}).get("value")):
                    deg = ((float(x["value"]) + 180) % 360) - 180
                    per[c] = dict(x, text="inverting" if abs(deg) > 90 else "non-inverting", kind="word",
                                  where=f"{T.num(float(x['value']), '°')} on a DSD tone")
            figs.append(_figure("dsdPolarity", per, False, next(order)))
    for i, f in enumerate(sorted(figs, key=lambda x: (not x["card"], x["order"]))):
        f["order"] = i + 1
        for c in (f.get("per") or {}).values():                # (a figure the run gave no standing has one)
            if isinstance(c, dict) and c.get("value") is not None and not c.get("standing"):
                c["standing"] = "a bound" if c.get("bound") in ("<", ">") else "measured"
        g = PR._figure(f["id"], f["name"], f["per"], f["card"], f["order"])
        f["per"], f["standing"], f["why"] = g["per"], g["standing"], g.get("why") or f.get("why")
        f["record"] = (by.get(f["id"]) or {}).get("record") or []
    figs.sort(key=lambda x: x["order"])
    for f in figs:                                    # (the clock: one figure of both channels, never a channel's)
        f["both"] = f["id"] in ("clockPpm", "#drift", "#sigma")
    out["figures"] = figs
    out["views"] = _views(out["views"])
    out["tables"] = _mains_table(res)
    # (the path checks' own section of the record: each is a row of the summary, its words in its evidence)
    out["record"] = [sec for sec in out.get("record") or [] if not str(sec.get("title")).startswith("Path checks")]
    # (and a check's words kept with no reason of its own: the summary gives its reason, its row its words; a design's
    # code for the measurement that reads switching said as what it is)
    for sec in out["record"]:
        sec["rows"] = [[_rec_words(c) for c in row] for row in sec.get("rows") or []]
        sec["notes"] = [_rec_words(n) for n in sec.get("notes") or []]
    for f in figs:
        if f["id"] == "powerLine" and out["tables"]:
            f["table"], f["rows"] = "mains", list(range(len(out["tables"][0]["rows"])))
    out["missing"] = [{"id": f["id"], "name": f["name"], "why": PR._one_why(f),
                       "measured": not re.search(r"not this check|was not played|not asked", PR._one_why(f))}
                      for f in figs if f["card"] and all((x or {}).get("value") is None for x in f["per"].values())]
    # (whether any reading of the check is of a kind the analyzer's characterisation judges: only then is the next
    # run's characterisation worth a word)
    procs = PR.page_procedures("dac", res)
    judges = any(r.get("standing") is not None for p in d.get("results") or [] if p.get("procedure") in procs
                 for r in p.get("readings") or [])
    out.update(kind="tables", stimWord="Signal", judgesOwn=judges, asPlayed=as_played(res))
    return out


def with_paths(res: Dict[str, Any]) -> Dict[str, Any]:
    """The run as its checks are read: a path check the run's list keeps (`dac.paths`) that no procedure of the record
    carries (an older record, kept with its list alone) read as its procedure's, as the old page drew it; a copy, the
    run's own record untouched."""
    d = res.get("dac") or {}
    have = {str(k.get("name")) for p in d.get("results") or [] for k in p.get("checks") or []}
    more = [{"procedure": "path." + re.sub(r"\W+", "_", str(k.get("name") or "check")), "readings": [], "checks": [k]}
            for k in d.get("paths") or [] if isinstance(k, dict) and str(k.get("name")) not in have]
    if not more:
        return res
    return dict(res, dac=dict(d, results=list(d.get("results") or []) + more))


def _views(views: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The check's own views by what they draw, the clock first; a view with nothing kept left out."""
    out = [dict(v, name=VIEW_NAMES.get(v["id"], v["name"]), more=False) for v in views
           if v["trace"] != "none" and v["id"] != "kept"]
    out.sort(key=lambda v: VIEW_ORDER.index(v["id"]) if v["id"] in VIEW_ORDER else len(VIEW_ORDER))
    return out


def _mains_table(res: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The mains lines on digital zero, a row a line by its frequency (the mains the run recorded, times its order)."""
    from . import present_pages as PP
    rows_by = PP._family_rows(res, "powerLine")
    if not rows_by:
        return []
    rec = ((res.get("dac") or {}).get("record") or {})
    mains = ((rec.get("power") or {}).get("mainsHz")) or ((res.get("noise") or {}).get("mains"))
    rows = []
    for s in sorted(rows_by, key=lambda x: int(x) if str(x).isdigit() else 99):
        pair = [rows_by[s].get(c) or rows_by[s].get("LR") for c in "LR"]
        texts = PP._same_place_row([PP._dac_cell_text(r, "dBV") if r else T.DASH for r in pair],
                                   [(r or {}).get("value") for r in pair])
        # (each channel's range where its line lies near the analyzer's own; its standing's words else)
        said = [re.sub(r"^within the range given; ", "", PP._cell_standing(r)) if r and r.get("value") is not None else "" for r in pair]
        note = said[0] if said[0] and said[0] == said[1] else "; ".join(f"{c}: {w}" for c, w in zip("LR", said) if w)
        name = f"{W.hz(float(mains) * int(s))}" if _ok(mains) and str(s).isdigit() else f"line {s}"
        rows.append([name] + texts + [note[:1].upper() + note[1:] if note else ""])
    every = []
    if len(rows) > 1 and len({r[-1] for r in rows}) == 1 and rows[0][-1]:
        every, rows = [rows[0][-1]], [r[:-1] + [""] for r in rows]
    return [{"allRows": every, "id": "mains", "title": "Mains lines on digital zero", "head": ["Line", "L", "R", "Note"],
             "numeric": [1, 2], "rows": rows, "empty": "No mains line was read in this run.", "note": ""}]


# the parts the check plays, by what each is (app.present_pages.dac_only_names names the sines by frequency and level)
PART_WORDS = {"left": "left only", "right": "right only", "t20": "for the gain", "ladder": "a step of the level ladder"}


def _names(stimuli: List[Dict[str, Any]], res: Dict[str, Any]) -> None:
    """The check's own parts named by what each is: a bit toggled by its number, the tone under one bit and the
    rate-check tone by their frequency and level where the run kept them, the low-level tones by their word length."""
    d = res.get("dac") or {}
    sig = ((d.get("record") or {}).get("signals")) or {}
    figs = {}
    for p in d.get("results") or []:
        for k in p.get("checks") or []:
            figs[str(k.get("name"))] = k.get("figures") if isinstance(k.get("figures"), dict) else {}
    for s in stimuli:
        spec = (sig.get(s["id"]) or {}).get("spec") or {}
        kind, params = spec.get("kind") or s.get("kind"), spec.get("params") or {}
        head = s["id"].split(":")[0]
        if kind == "zero" and spec.get("fmt") == "dsd":
            s["name"] = "the DSD modulator fed zero"
        elif kind == "polarity-two-tone":
            lv = (s.get("level") or {})
            s["name"] = "the two-tone polarity signal" + (f" at {T.num(float(lv['value']), str(lv.get('unit') or 'dBFS'), signed=True)}"
                                                         if _ok(lv.get("value")) else "")
        elif kind == "ratecheck":
            hz = (figs.get("rate") or {}).get("toneHz")
            s["name"] = f"the rate-check tone at {W.hz(float(hz), 4)}" if _ok(hz) else "the rate-check tone, near half the rate"
        elif kind == "toggle" and _ok(params.get("n_bits")):
            s["name"] = f"bit {int(params['n_bits'])} toggled"
        elif kind == "sublsb":
            f = figs.get("word length (sub-LSB tone)") or {}
            s["name"] = (f"a {W.hz(float(f['toneHz']))} tone at {T.num(float(f['sentDbfs']), 'dBFS')}, under one 16-bit step"
                         if _ok(f.get("toneHz")) and _ok(f.get("sentDbfs")) else "a tone under one 16-bit step")
        elif kind == "lowlevel-dithered" and _ok(spec.get("bits")):
            s["name"] = f"a low-level tone in {int(spec['bits'])}-bit words, dithered"
        elif kind == "lowbits":
            s["name"] = "a sine in the lowest bits" + (", on an offset" if params.get("offset") else "")
        elif kind in (None, "sine") and head in PART_WORDS and ", " not in s["name"]:
            s["name"] += ", " + PART_WORDS[head]
        elif kind in (None, "sine") and head in PART_WORDS and s["name"].endswith(", the reference"):
            s["name"] = s["name"][: -len(", the reference")] + ", " + PART_WORDS[head]


# == the summary: what this DAC and path are good for, in one line, then a row a check or finding =====================

def _chan_words(xs: Dict[str, str]) -> str:
    """Two channels' words once where they agree, else each its own: "L 2 V, R 1.99 V"."""
    vals = [v for v in xs.values() if v]
    if len(set(vals)) == 1 and len(vals) == len(xs):
        return vals[0]
    return ", ".join(f"{c} {v}" for c, v in xs.items() if v)


def found(row: Dict[str, Any], checks: List[Dict[str, Any]], res: Dict[str, Any]) -> str:
    """What a check of the path found, in figures from its own record (never its verdict again): the image the rate
    shows, the output against the maker's figure, the bits shown in use, the tone under one bit as it came out, the
    rule a path that shortens words matches, the records searched, where each channel's tone arrived."""
    fam = row.get("family")
    ks = [k for k in checks if k["id"] in row.get("members", [])]
    d = res.get("dac") or {}
    raw = {}
    for p in d.get("results") or []:
        for k in p.get("checks") or []:
            fm = (k.get("evidence") or {}).get("family") or NM.family(k.get("name"))[0]
            raw.setdefault(fm, k.get("figures") if isinstance(k.get("figures"), dict) else {})
    f = raw.get(fam) or {}
    ch = {c: x for c, x in (f.get("channels") or {}).items() if isinstance(x, dict)} if isinstance(f.get("channels"), dict) else {}
    if fam == "rate":
        img = {c: x.get("imageHz") for c, x in (ch or {"": f}).items() if x.get("imageSeen") and _ok(x.get("imageHz"))}
        tone = _first(*[x.get("toneHz") for x in [f] + list(ch.values())])
        if img:
            return "image " + _chan_words({c: W.hz(float(v), 4) for c, v in img.items()}) + (
                f", tone {W.hz(float(tone), 4)}" if _ok(tone) else "")
        return (f"tone {W.hz(float(tone), 4)}, " + ("past the capture's reach" if f.get("beyondReach") else "no image seen")) if _ok(tone) else ""
    if fam == "level":
        maker = f.get("makerV")
        out = {c: T.num(float(x["l2V"]), "V") for c, x in ch.items() if _ok(x.get("l2V"))} or (
            {"": T.num(float(f["l2V"]), "V")} if _ok(f.get("l2V")) else {})
        diff = {c: T.num(float(x["makerDb"]), "dB", signed=True) for c, x in ch.items() if _ok(x.get("makerDb"))}
        if not out:
            return ""
        return (_chan_words(out) if "" not in out else out[""]) + (
            f", {_chan_words(diff)} on the maker's {W.volts(float(maker))}" if diff and _ok(maker) else "")
    if fam == "wordlength":
        n, of = f.get("bitsInUse"), f.get("bits")
        if _ok(n) and _ok(of):
            return f"{'at least ' if row.get('label') == 'failed' and not f.get('bitsInUseFound') else ''}{int(n)} of {int(of)} bits shown in use"
        return f"no bits shown in use of {int(of)}" if _ok(of) and row.get("label") not in ("missing",) and "bitsInUse" in f else ""
    if fam == "sublsb":
        out = {c: T.num(float(x["toneDbfs"]), "dBFS") for c, x in ch.items() if _ok(x.get("toneDbfs"))} or (
            {"": T.num(float(f["toneDbfs"]), "dBFS")} if _ok(f.get("toneDbfs")) else {})
        sent = f.get("sentDbfs")
        if not out:
            return ""
        return f"sent at {T.num(float(sent), 'dBFS')}, out at {_chan_words(out) if '' not in out else out['']}" if _ok(sent) else \
            f"out at {_chan_words(out) if '' not in out else out['']}"
    if fam == "dither":
        from dac import dither as _D
        if f.get("rule"):
            return "matches " + str(_D.RULE_WORDS.get(f["rule"], f["rule"]))
        return "no rounding shown" if row.get("label") == "confirmed" else ""
    if fam == "channels":
        said = []
        for side in ("left", "right"):
            x = f.get(side) if isinstance(f.get(side), dict) else None
            if not x:
                continue
            at = ("its own input" if x.get("ownSeen") and not x.get("otherSeen") else
                  "the other input" if x.get("otherSeen") and not x.get("ownSeen") else
                  "both inputs" if x.get("ownSeen") and x.get("otherSeen") else "neither input")
            said.append((side, at))
        # (both on their own input, or both crossed: said once)
        if len(said) == 2 and said[0][1] == said[1][1]:
            return f"each tone on {said[0][1]}"
        return ", ".join(f"{a} tone on {b}" for a, b in said)
    if fam == "continuity":
        recs = NM._continuity_records(f, (ks[0].get("reasons") if ks else None) or {}) if f else []
        if not recs:
            return ""
        bad = [r for r in recs if str(r.get("said") or "").endswith("failed")]
        return f"{len(recs)} records searched" + (f", a break in {len(bad)}" if bad else "")
    if fam == "readback":
        rb = f.get("readback") if isinstance(f.get("readback"), dict) else None
        if rb and _ok(rb.get("rate")):
            return f"{W.hz(float(rb['rate']))}, {rb.get('physical') or 'format not named'}" + (f", {int(rb['width'])} bits" if _ok(rb.get('width')) else "")
        return ""
    if fam in ("dop", "dsdlock"):
        th = {c: T.num(float(x["thdnDb"]), "dB") for c, x in ch.items() if _ok(x.get("thdnDb"))}
        return f"decoded tone's THD+N {_chan_words(th)}" if th else ""
    if fam == "limited":
        ev = row.get("evidence") or {}
        n = len(((ev.get("shown") or {}).get("rows")) or ev.get("rows") or [])
        return f"{n} reading{'s' if n != 1 else ''}, a channel each" if n else ""
    return ""


def _rec_words(c):
    """A record cell in the check page's words: "reason not recorded: " left out (the summary gives the reason), and
    a design's code for the measurement that reads switching said as "a switching measurement"."""
    if not isinstance(c, str):
        return c
    return re.sub(r"\b[A-Z]\d+'s switching measurement", "a switching measurement", re.sub(r"^reason not recorded: ", "", c))


def _why(r: Dict[str, Any]) -> str:
    """A row's reason in a few words: its reason's own (dac.names.REASONS), else the check's own first words (a check
    kept with no reason of its own: its words in its evidence)."""
    if r.get("cell") and r.get("cell") != r.get("labelWord"):
        return r["cell"]
    words = [w for w in (r.get("evidence") or {}).get("words") or [] if w]
    if not words:
        return ""
    first = re.split(r"(?<=[a-z0-9)])[.;:] ", str(words[0]).strip())[0].rstrip(".")
    return first if len(first) <= 60 else first[:59].rsplit(" ", 1)[0] + "…"


def summary(out: Dict[str, Any], res: Dict[str, Any]) -> Dict[str, Any]:
    """The verdict line and the summary table: a row a check (the checks' own rows, in their order, failed first), with
    what it found and why it stands as it does; then the polarity, a finding (read on a DSD stream; on PCM the check
    does not read it). The line counts from the rows and figures: what later runs take from this check, and what failed
    or was not shown."""
    t = out.get("checkTable") or {"run": [], "tone": []}
    checks = out.get("checks") or []
    res = with_paths(res)
    rows = []
    for r in t["run"] + t["tone"]:
        rows.append({"id": r["id"], "kind": "check", "name": r["name"], "family": r.get("family"), "found": found(r, checks, res),
                     "label": r["label"], "mark": r["mark"], "labelWord": r["labelWord"],
                     "why": "" if r["label"] == "confirmed" else _why(r),
                     "where": (r.get("where") or "").strip(), "hover": r.get("hover") or "", "topic": r.get("topic")})
    dsd = PR.is_dsd(res)
    pol = next((f for f in out.get("figures") or [] if f["id"] == "dsdPolarity"), None)
    if pol:
        words = {c: (x or {}).get("text") for c, x in pol["per"].items() if (x or {}).get("value") is not None}
        rows.append({"id": "#polarity", "kind": "finding", "name": "Polarity", "found": _chan_words(words) if "LR" not in words else words["LR"],
                     "label": "measured", "mark": "", "labelWord": "measured", "why": "", "where": "",
                     "hover": "Whether a tone comes out the same way up.", "topic": "dac_standing"})
    elif not dsd:
        rows.append({"id": "#polarity", "kind": "finding", "name": "Polarity", "found": "not read by this check",
                     "label": "none", "mark": "–", "labelWord": "not read here", "why": "Level & distortion reads it",
                     "where": "", "hover": "Whether a tone comes out the same way up.", "topic": "dac_standing"})
    return {"line": _verdict(out, res, rows), "rows": rows}


def _verdict(out: Dict[str, Any], res: Dict[str, Any], rows: List[Dict[str, Any]]) -> Dict[str, str]:
    """One line: what failed (by name), else what later runs can take from this check (the format it plays at the rate
    sent, the maximum usable level and the output there, the bits shown), and what it could not show, counted."""
    checks = [r for r in rows if r["kind"] == "check"]
    failed = [r["name"] for r in checks if r["label"] == "failed"]
    short = [r for r in checks if r["label"] not in ("confirmed", "failed", "noted", "none")]
    fam = {r.get("family"): r for r in checks}
    by = {f["id"]: f for f in out.get("figures") or []}
    d = res.get("dac") or {}
    fmt = str(d.get("format") or ((d.get("record") or {}).get("format")) or "")
    said = []
    rate = fam.get("rate")
    if rate and rate["label"] == "confirmed":
        said.append(f"plays {fmt} at the rate sent" if fmt else "plays at the rate sent")
    elif fmt:
        said.append(fmt)

    def card_text(fid: str) -> str:
        f = by.get(fid)
        if not f:
            return ""
        xs = {c: str((x or {}).get("text") or "") for c, x in f["per"].items() if (x or {}).get("value") is not None}
        return xs.get("LR") or _chan_words(xs)
    top = card_text("#l1sacd") if PR.is_dsd(res) else card_text("l1Dbfs")
    out_v = card_text("#l2dsd") if PR.is_dsd(res) else card_text("l2V")
    if top:
        said.append(f"usable to {top}" + (f", giving {out_v}" if out_v else ""))
    elif PR.is_dsd(res) and card_text("sacdV"):
        said.append(f"{card_text('sacdV')} at 0 dB SA-CD")
    else:
        said.append("no maximum usable level found")
    wl = fam.get("wordlength")
    if wl and wl.get("found"):
        said.append(wl["found"])
    ch = fam.get("channels")
    if ch and ch["label"] == "confirmed":
        said.append("left and right in order")
    if failed:
        # (a failed check by its fault, as the checks line names it; then what the check read all the same)
        level = "bad"
        names = (out.get("checkTable") or {}).get("failedNames") or failed
        text = ". ".join(names) + ". " + said[0][:1].upper() + said[0][1:] + ("; " + "; ".join(said[1:2]) if said[1:2] else "") + "."
    else:
        level = "warn" if short else "ok"
        text = (said[0][:1].upper() + said[0][1:] + ("; " + "; ".join(said[1:]) if said[1:] else "") + "."
                + (f" Not confirmed: {len(short)} of {len(checks)} checks." if short else ""))
    return {"level": level, "text": T.minus(text)}


# == the DAC, as this run played it: its record's route, device, format and what was said of it ======================

def as_played(res: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Each thing the run recorded of the DAC and how it was set, {key, group, name, run, why}: `run` its words as the
    run recorded them, else None and why (not recorded with the run; not known on this route). The window sets what
    is set now beside each, by its key."""
    d = res.get("dac") or {}
    rec = d.get("record") or {}
    dev = d.get("device") if isinstance(d.get("device"), dict) else rec.get("device") if isinstance(rec.get("device"), dict) else {}
    route = d.get("route") or rec.get("route")
    rb = rec.get("readback") if isinstance(rec.get("readback"), dict) else None
    files = bool(re.match(r"test files", str(route or ""), re.I))
    held = (("Open while it played" + (", for this program alone" if rb.get("soleUse") is True else
                                       ", not exclusively" if rb.get("soleUse") is False else "")) if rb else
            "No readback on this route" if files else None)
    reported = (f"{T.sig(float(rb['rate']), 6)} Hz, {rb.get('physical') or 'format not named'}"
                + (f", {int(rb['width'])} bits" if _ok(rb.get("width")) else "")) if rb and _ok(rb.get("rate")) else None
    play = rec.get("playback") if isinstance(rec.get("playback"), dict) else {}

    def from_run(name: str, keys) -> Dict[str, Any]:
        o = rec.get(name) if isinstance(rec.get(name), dict) else {}
        return {k: (o[k] if k in o else rec.get(k)) for k in keys}
    ans = from_run("answers", ["shownRate", "shownFormat", "volume", "fullScaleV", "shows"])
    ds = from_run("dacSettings", ["output", "control"])
    pw = from_run("power", ["supply", "mainsV", "computer"])
    wu = rec.get("warmUp")

    def row(key, group, name, v, why=NR):
        return {"key": key, "group": group, "name": name, "run": v if v not in (None, "") else None,
                "why": None if v not in (None, "") else why}
    out = [row("source", "device", "Signal from", route),
           row("device", "device", "Device", dev.get("name")),
           row("format", "device", "Format", d.get("format") or (rec.get("format") if isinstance(rec.get("format"), str) and " " in rec.get("format") else None)),
           row("held", "device", "Playback device", held),
           row("reported", "device", "Format the device reported", reported, "not known on this route" if files else NR)]
    if files:
        out.append(row("player", "device", "Who plays the files", play.get("player")))
    # (what later runs of this DAC and format take from a check: this run's, beside the project's now)
    if PR.is_dsd(res):
        hi = _first(d.get("l1DbSacd"), rec.get("l1DbSacd"))
        out.append(row("hinow", "device", "Highest usable level, for later runs", T.num(float(hi), "dB SA-CD", signed=True) if _ok(hi) else None,
                       "not measured by this check: the level sweep reads it"))
    else:
        l1 = _first(d.get("l1Dbfs"), rec.get("l1Dbfs"))
        out.append(row("l1now", "device", "Maximum usable level, for later runs", T.num(float(l1), "dBFS") if _ok(l1) else None,
                       rec.get("l1Why") or "not found in this check"))
    l2 = _first(d.get("l2V"), rec.get("l2V"))
    out.append(row("l2now", "device", "Output there, for later runs",
                   f"{W.volts(float(l2))} · {T.num(20 * math.log10(float(l2) / math.sqrt(0.6)), 'dBu', signed=True)}" if _ok(l2) and float(l2) > 0 else None,
                   rec.get("l2Why") or "not measured"))
    if dev.get("about"):
        out.append(row("about", "device", "About it", dev.get("about")))
    said = lambda v, dflt: NR if v is None else dflt          # noqa: E731
    out += [row("shownRate", "said", "The rate its display shows", ans["shownRate"], said(ans["shownRate"], "not given")),
            row("shownFormat", "said", "PCM or DSD, as it shows", None if ans["shownFormat"] == "Not asked" else ans["shownFormat"],
                said(ans["shownFormat"], "not asked")),
            row("volume", "said", "Its volume setting", ans["volume"], said(ans["volume"], "not given")),
            row("fullScaleV", "said", "The maker’s full-scale output", W.volts(float(ans["fullScaleV"])) if _ok(ans["fullScaleV"]) and float(ans["fullScaleV"]) > 0 else None,
                said(ans["fullScaleV"], "not given")),
            row("shows", "said", "Filter or mode selected", ans["shows"], said(ans["shows"], "not given")),
            row("output", "said", "Output used", ds["output"], said(ds["output"], "not given")),
            row("control", "said", "Its volume control", ds["control"], said(ds["control"], "not given")),
            row("supply", "said", "Power supply", pw["supply"], said(pw["supply"], "not given")),
            row("mainsV", "said", "Mains voltage", f"{T.sig(float(pw['mainsV']))} V" if _ok(pw["mainsV"]) and float(pw["mainsV"]) > 0 else None,
                said(pw["mainsV"], "not known")),
            row("computer", "said", "The computer", None if pw["computer"] == "Not stated" else pw["computer"], said(pw["computer"], "not stated")),
            row("warmupMin", "said", "Warm-up", (f"{T.sig(float(wu['statedMin']))} min, " + ("timed by the program" if wu.get("timed") else "as stated, not timed"))
                if isinstance(wu, dict) and _ok(wu.get("statedMin")) and float(wu["statedMin"]) > 0 else None,
                "not stated" if isinstance(wu, dict) else NR)]
    return out
