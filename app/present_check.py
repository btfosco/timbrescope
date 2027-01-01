"""The DAC check page ("DAC: device and path", measurement `dac`) as its run's presentation, built as the other pages'
are (app.present): what the check found of the converter and the path to it, from the run as it was kept, nothing
judged again.

First, open: one line of what this DAC and path are good for (`summary.line`), counted from the checks and the figures,
and the summary table (`summary.rows`): a row a check (the checks' own rows, by their plain names, with what each found
in figures, how it stands and why) or a finding the check reads (polarity, read on a DSD stream; on PCM read by Level &
distortion, said so). Then the cards: the maximum input level, the output there, the full-scale output and the clock
offset (a DSD check: its highest usable level, its output at 0 dB SA-CD, its DSD-to-PCM offset and the clock). Then
"The DAC, as this run played it" (`asPlayed`): the route, device, format, what the device reported, and what was said
of it, each as the run recorded it (the window sets what is set now beside it). The graph's views: the clock per
block, the mains on digital zero, the level ladder. All results: the figures, the mains lines, and the run's other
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
from . import terms as TM
from . import words as W

NR = "not recorded with the run"                 # (the old page's words for what a run did not record)
VIEW_NAMES = {"clock": "Clock per block", "spectrum": "Mains on digital zero", "levels": "Level ladder",
              "clock-s-ns": "Timing per block"}
VIEW_ORDER = ("clock", "spectrum", "levels", "clock-s-ns")
NAMES = {"l1Dbfs": "Maximum input level", "l2V": "Maximum output level", "#fullScale": "Extrapolated full-scale output",
         "clockPpm": "Clock offset", "#drift": "Clock drift over the check", "#sigma": "Clock timing scatter",
         "gainDbVfs": "Gain", "compressionFs": "Compression at full scale", "powerLine": "Mains hum on digital zero",
         "powerLineReL2": "Mains hum re maximum output level", "#l1sacd": "Maximum input level (DSD)",
         "sacdV": "Output at 0 dB SA-CD", "dsdOffsetDb": "DSD-to-PCM offset", "dsdPolarity": "Polarity",
         "#l2dsd": "Maximum output level (DSD)"}
HOVER = {"l1Dbfs": "The highest level it plays before its distortion or output gives way.",
         "l2V": "Its output voltage at the maximum input level.",
         "#fullScale": "The output a full-scale sine would make, from the gain.",
         "clockPpm": "How fast its clock runs against the analyzer's, parts per million.",
         "#drift": "How the clock offset moved while the check played.",
         "#sigma": "How far the timing scatters about the fitted clock.",
         "gainDbVfs": "Full-scale output in dB re 1 V, read from −20 dBFS.",
         "compressionFs": "The output at full scale less what the gain predicts.",
         "powerLine": "The mains lines summed, with digital zero playing.",
         "powerLineReL2": "The mains lines against the output at the maximum input level.",
         "#l1sacd": "The highest DSD level it plays cleanly, in dB SA-CD.",
         "sacdV": "Its output for the DSD reference level, 0 dB SA-CD.",
         "dsdOffsetDb": "Its output at 0 dB SA-CD against its PCM full scale.",
         "dsdPolarity": "Whether a DSD tone comes out the same way up.",
         "#l2dsd": "Its output at the maximum DSD input level."}
TOPIC = {"l1Dbfs": "max_input_level", "l2V": "max_output_level", "#fullScale": "dac_extrapolated_fs", "clockPpm": "dac_clock_offset",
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


def _bound_alt(x: Dict[str, Any]) -> str:
    """A volts cell's dBV and dBu, with its bound's "<" or ">" before each where the cell is a bound."""
    b = x.get("bound") if x.get("bound") in ("<", ">") else ""
    if not b:
        return _dbv_dbu(float(x["value"]))
    toward = T.UP if b == "<" else T.DOWN
    return " · ".join(f"{b} {w}" for w in _dbv_dbu(float(x["value"]), toward).split(" · "))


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


def run_channels(res: Dict[str, Any]) -> List[str]:
    """The channels the run measured: those its readings or its record's per-channel levels name; both where none
    names one (an older record that kept a figure of both)."""
    d = res.get("dac") or {}
    rec = d.get("record") or {}
    have = set()
    for p in d.get("results") or []:
        for r in p.get("readings") or []:
            if r.get("channel") in ("L", "R") and r.get("value") is not None:
                have.add(r["channel"])
    # (an older record's channels block may hold one channel's gain beside a figure of both: it names no channel alone)
    for c in ("L", "R"):
        for k in ("l2VByChannel", "gainDbVfsByChannel"):
            if _ok((rec.get(k) or {}).get(c)):
                have.add(c)
    if not have:
        # (an older record whose readings name no channel: the channels its channels block keeps figures of; one
        # alone is a record of that channel)
        have = {c for c in ("L", "R") if any(_ok(v) for v in ((res.get("channels") or {}).get(c) or {}).values())}
    return [c for c in ("L", "R") if c in have] or ["L", "R"]


def _has_value(per: Dict[str, Dict[str, Any]]) -> bool:
    return any(_ok((c or {}).get("value")) for c in per.values())


def _has_why(per: Dict[str, Dict[str, Any]]) -> bool:
    return any((c or {}).get("why") for c in per.values())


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
    clock = d.get("clock") or (rec.get("clock") if isinstance(rec.get("clock"), dict) else None) or {}
    chs = run_channels(res)
    figs: List[Dict[str, Any]] = []
    order = iter(range(1, 100))
    l1 = None if dsd else val("l1Dbfs")
    hi = val("l1DbSacd") if dsd else None
    l1_known = _ok(hi) if dsd else _ok(l1)

    if not dsd:
        # the maximum input level: each channel's reading, else the run's figure; a bound under the ladder's lowest step;
        # a dash with the reason the check recorded (its clock's gate, a break in the stream)
        per = _per_reading(by, "l1Dbfs")
        if not _has_value(per) and not (_has_why(per) and not rec.get("l1Why") and not l1_known and not _ok(rec.get("l1UnderDbfs"))):
            under = rec.get("l1UnderDbfs")
            # (the output measured there beside it, as the old tile had it; else the volts the gain makes there)
            l2v = val("l2V")
            vv = (f"{W.volts(float(l2v))} out" if _ok(l2v) and float(l2v) > 0 else levels.volts(float(l1), "dBFS", "")) if l1_known else None
            per = ({"LR": dict(_fig(l1, "dBFS"), alt=vv or "")} if l1_known else
                   {"LR": PR.cell(float(under), T.bound("<", float(under), "dBFS"), "dBFS", "dac", bound="<", standing="a bound",
                                  why="under the ladder's lowest step")} if _ok(under) else
                   {"LR": _dash(rec.get("l1Why") or "not found in this check")})
        # (its output there beside it, in volts with dBu, as the old tile had it: each channel's own where kept)
        # (each channel's output was read at the pair's level, the lower channel's: beside a channel whose own
        # maximum is higher, it says the level it was read at)
        out_by = {c: v for c, v in (rec.get("l2VByChannel") or {}).items() if _ok(v) and v > 0}
        for c, x in list(per.items()):
            v = out_by.get(c, val("l2V") if c == "LR" or not out_by else None)
            if _ok((x or {}).get("value")) and _ok(v) and float(v) > 0:
                at = (f" at {T.num(float(l1), 'dBFS')}" if _ok(l1) and abs(float(x["value"]) - float(l1)) > 0.005 else "")
                per[c] = dict(x, alt=f"{W.volts(float(v))} out{at} · {T.num(20 * math.log10(float(v) / math.sqrt(0.6)), 'dBu', signed=True)}")
        detail = [["Against", "a full-scale sine, RMS (dBFS)"]]
        if l1_known and len([c for c in per.values() if _ok((c or {}).get("value"))]) > 1:
            detail.append(["Later runs play to", f"the lower of the two channels, {T.num(l1, 'dBFS')}"])
        figs.append(_figure("l1Dbfs", per, True, next(order), detail))

    # the output at the maximum input level (L2): each channel's, else the run's; a dash with its reason
    l2_by = {c: v for c, v in (rec.get("l2VByChannel") or {}).items() if _ok(v) and v > 0 and c in chs}
    l2 = val("l2V")
    per = {} if dsd else _per_reading(by, "l2V")
    if _has_value(per):
        # (the readings as the run kept them, each channel's with its bound and standing; dBV and dBu beside its volts)
        per = {c: (dict(x, alt=_bound_alt(x)) if _ok((x or {}).get("value")) and float(x["value"]) > 0 else x)
               for c, x in per.items()}
    elif l2_by:
        per = {c: _volts(l2_by[c]) for c in ("L", "R") if c in l2_by}
    elif _ok(l2) and l2 > 0:
        per = {"LR": _volts(l2)}
    elif _has_why(per) and not rec.get("l2Why"):
        pass                                            # (the readings' own dashes, each with its own reason)
    else:
        why = rec.get("l2Why") or (("not known while the highest level is not" if dsd else
                                    "not known while the maximum input level is not") if not l1_known else "not measured")
        per = {"LR": _dash(why)}
    figs.append(_figure("#l2dsd" if dsd else "l2V", per, not dsd, next(order),
                        [["At", "the maximum input level (DSD)" if dsd else "the maximum input level, through the low-pass, RMS"]]))

    # the output a full-scale sine makes: from the gain the check read at −20 dBFS, else from L1 and L2, said which
    answers = rec.get("answers") if isinstance(rec.get("answers"), dict) else {}
    maker = answers.get("fullScaleV", rec.get("fullScaleV"))
    fs_from = {c: levels.full_scale_from(c) for c in ("L", "R", "")}
    per = {}
    own = [c for c in chs if c in levels.gain_by or c in levels.l2_by]
    # (beside the other channel's gain, a channel with none takes the run's one output where none was saved by channel, as
    # the volts beside its levels do)
    own = [c for c in chs if c in own or (own and levels.full_scale_v(c) is not None)]

    def fs_own(c: str) -> Optional[float]:
        if not c or c in levels.gain_by:
            return levels.full_scale_v(c)
        return levels._from_l2(c)                       # (its own output and L1: never the other channel's gain)
    for c in (own or [""]):
        v = fs_own(c)
        if v is not None and v > 0:
            per[c or ("LR" if len(chs) > 1 else chs[0])] = _volts(
                v, "from the gain" + levels.gain_at() if (not c or c in levels.gain_by) and fs_from[c] == DV.FULL_SCALE_FROM_GAIN else
                "from the maximum input level and the output there: no gain measured")
    for c in chs:
        if per and own and c not in own:                # (never the other channel's: a dash, with its cause)
            per[c] = _dash("not known: this channel's gain and maximum output level were not measured")
    if not per and dsd:
        # (a DSD check: the PCM full scale its DSD decoding check held the decoded tone against, as that check kept it)
        dop = (_raw_checks(res).get("dop") or {}).get("figures") or {}
        per = {c: _volts(float(x["fullScaleV"]), "the PCM full scale used by the DSD decoding check"
                         + (" (estimated or entered, not measured)" if x.get("fullScaleMeasured") is False else ""))
               for c, x in (dop.get("channels") or {}).items() if c in chs and _ok((x or {}).get("fullScaleV")) and float(x["fullScaleV"]) > 0}
    if not per:
        per = {"LR": _dash("not known: no PCM gain measured in this check" if dsd else
                           "not known: no gain measured, and the maximum input level or the output there not known")}
    said_maker = "fullScaleV" in answers or "fullScaleV" in rec         # (recorded, even as not given)
    detail = [["The maker gives", W.volts(float(maker)) if _ok(maker) and float(maker) > 0 else
               (NR if maker is None and d and not said_maker else "not entered")]]
    figs.append(_figure("#fullScale", per, not dsd, next(order), detail))

    if dsd:
        # a DSD check: its levels in dB SA-CD; the highest usable level is read by the level sweep (this check plays
        # nothing above 0 dB SA-CD), the output at 0 dB SA-CD and the offset against PCM full scale by the check
        # (its highest usable level in All results: the level sweep reads it, this check never does; a card is
        # kept for a reading the check makes)
        figs.insert(0, _figure("#l1sacd", {"LR": _fig(hi, "dB SA-CD", signed=True) if _ok(hi) else
                                           _dash("the level sweep reads it, not this check")}, _ok(hi), 0,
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
        scale = next((q["record"]["pcmFullScale"] for q in d.get("results") or []
                      if isinstance((q.get("record") or {}).get("pcmFullScale"), dict)), {})
        for c, x in per.items():
            if _ok(x.get("value")):
                # (an offset against a full scale that was not measured is an estimate, and says so)
                said = [s for k, s in scale.items() if isinstance(s, dict) and (c == "LR" or k == c)]
                x["where"] = ("0 dB SA-CD against PCM full scale"
                              + (" (estimated or entered)" if any(s.get("measured") is False for s in said) else ""))
        figs.insert(2, _figure("dsdOffsetDb", per, True, 0))

    # the clock: its offset against the analyzer's, then its drift and scatter over the check, as the run fitted them,
    # each named by the part it was fitted on (All results' "Clock" is another part's fit, named by its own)
    fitted = ([["Fitted on", next((x["name"] for x in out["stimuli"] if x["id"] == clock.get("fromPart")), "a record of this run")]]
              if clock.get("fromPart") else [])
    ppm = _first(clock.get("ppm"), ((by.get("clockPpm") or {}).get("per") or {}).get("LR", {}).get("value"))
    figs.append(_figure("clockPpm", {"LR": _fig(ppm, "ppm", signed=True, where="against the analyzer's clock, of unknown accuracy") if _ok(ppm)
                                     else _dash("no clock fit in this check")}, True, next(order),
                        [["Against", str(clock.get("label") or "the analyzer's clock")]] + fitted))
    drift = clock.get("driftPpmPerS")
    figs.append(_figure("#drift", {"LR": _fig(drift, "ppm/s", signed=True) if _ok(drift) else _dash("no clock fit in this check")},
                        False, next(order), fitted))
    sigma = clock.get("sigmaNs")
    if _ok(sigma):
        figs.append(_figure("#sigma", {"LR": PR.cell(float(sigma), DV._time_words(float(sigma)), "ns", "dac", standing="measured")},
                            False, next(order), fitted))

    # the gain and the compression at full scale as the check read them (each channel's), else as its channels keep
    # them (a DSD check's too, where its run kept them, as the old page's "Output at full scale" had them)
    per = _per_reading(by, "gainDbVfs") or {c: _fig(chans[c]["gainDbVfs"], "dB(V/FS)", signed=True)
                                            for c in ("L", "R") if _ok((chans.get(c) or {}).get("gainDbVfs"))}
    per = {c: (dict(x, text=T.num(float(x["value"]), "dB(V/FS)", signed=True)) if _ok((x or {}).get("value")) else x)
           for c, x in per.items()}                         # (a gain over 0 dB keeps its plus sign)
    if per:
        figs.append(_figure("gainDbVfs", per, False, next(order), [["Read from", levels.gain_from()]]))
    if dsd:
        per = _per_reading(by, "compressionFs") or {c: _fig(chans[c]["compressionFs"], "dB", signed=True)
                                                    for c in ("L", "R") if _ok((chans.get(c) or {}).get("compressionFs"))}
        if per:
            figs.append(_figure("compressionFs", per, False, next(order)))
    if not dsd:
        off = val("dsdOffsetDb")
        if _ok(off):                                    # (a PCM record that keeps a DSD-to-PCM offset: as the old page showed it)
            figs.append(_figure("dsdOffsetDb", {"LR": dict(_fig(off, "dB", signed=True), where="0 dB SA-CD against PCM full scale")},
                                False, next(order)))
        per = _per_reading(by, "compressionFs") or {c: _fig(chans[c]["compressionFs"], "dB", signed=True)
                                                    for c in ("L", "R") if _ok((chans.get(c) or {}).get("compressionFs"))}
        if per:                                         # (only where the run read it: never worked out here)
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
                    # (its figure in degrees, a number as every card's is; the word it means beside it)
                    per[c] = dict(x, text=T.num(float(x["value"]), "°"),
                                  where=("inverting" if abs(deg) > 90 else "non-inverting") + ", on a DSD tone")
            figs.append(_figure("dsdPolarity", per, True, next(order)))
    for i, f in enumerate(sorted(figs, key=lambda x: (not x["card"], x["order"]))):
        f["order"] = i + 1
        for c in (f.get("per") or {}).values():                # (a figure the run gave no standing has one)
            if isinstance(c, dict) and c.get("value") is not None and not c.get("standing"):
                c["standing"] = "a bound" if c.get("bound") in ("<", ">") else "measured"
            if isinstance(c, dict) and c.get("why") and c.get("why") == c.get("standing"):
                c["why"] = ""                               # (its standing said once: never "not judged: not judged")
        g = PR._figure(f["id"], f["name"], f["per"], f["card"], f["order"])
        f["per"], f["standing"], f["why"] = g["per"], g["standing"], g.get("why") or f.get("why")
        if f["why"] and f["why"] == f["standing"]:
            f["why"] = ""                                   # (its standing said once)
        f["record"] = (by.get(f["id"]) or {}).get("record") or []
    figs.sort(key=lambda x: x["order"])
    for f in figs:                                    # (the clock: one figure of both channels, never a channel's)
        if len(chs) == 1 and "LR" in f["per"]:
            # (a run of one channel: its figures are that channel's, never said as both)
            f["per"] = {chs[0] if k == "LR" else k: v for k, v in f["per"].items() if k in ("LR", chs[0])}
        elif len(chs) == 1:
            # (the channel the run did not measure: no dash of its own beside the one it did)
            f["per"] = {k: v for k, v in f["per"].items() if k == chs[0] or (v or {}).get("value") is not None} or f["per"]
        f["both"] = f["id"] in ("clockPpm", "#drift", "#sigma") and len(chs) > 1
    out["figures"] = figs
    out["views"] = _views(out["views"])
    out["tables"] = _mains_table(res)
    # (the path checks' own section of the record: each is a row of the summary, its words in its evidence)
    out["record"] = [sec for sec in out.get("record") or [] if not str(sec.get("title")).startswith("Path checks")]
    # (and a check's words kept with no reason of its own: the summary gives its reason, its row its words; a design's
    # code for the measurement that reads switching said as what it is)
    for sec in out["record"]:
        if sec.get("title") == "Clock":
            _clock_section(sec)
        sec["rows"] = [[_rec_words(c) for c in row] for row in sec.get("rows") or []]
        sec["notes"] = [_rec_words(n) for n in sec.get("notes") or []]
    out["record"] = tidy_record(out["record"], {x["id"]: x["name"] for x in out.get("stimuli") or []})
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
        said = [re.sub(r"^the true value lies in this range; ", "", PP._cell_standing(r)) if r and r.get("value") is not None else "" for r in pair]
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


def _raw_checks(res: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Each family's first check as the run kept it: {family: {"figures", "detail", "word"}}."""
    out: Dict[str, Dict[str, Any]] = {}
    for p in (res.get("dac") or {}).get("results") or []:
        for k in p.get("checks") or []:
            fm = (k.get("evidence") or {}).get("family") or NM.family(k.get("name"))[0] or NM.CHECK_PAGE_FAMILIES.get(str(k.get("name")))
            out.setdefault(fm, {"figures": k.get("figures") if isinstance(k.get("figures"), dict) else {},
                                "detail": str(k.get("detail") or ""), "word": k.get("word"), "reasons": k.get("reasons")})
    return out


SIDE_AT = {"own": "its own input", "other": "the other input", "unseen": "neither input"}


def found(row: Dict[str, Any], checks: List[Dict[str, Any]], res: Dict[str, Any]) -> str:
    """What a check of the path found, in figures from its own record (never its verdict again), and never more than
    the record says: the image the rate shows (or what lies past the capture), the output against the maker's figure,
    the bits shown in use (at least so many, where the check found no end), the tone under one bit as it came out, the
    rounding the path was tested for, the records searched, where each channel's tone arrived by the check's own rule,
    the decoded tone against the stream's own, the moments out of lock."""
    fam = row.get("family")
    raw = _raw_checks(res).get(fam) or {}
    f, detail = raw.get("figures") or {}, raw.get("detail") or ""
    ch = {c: x for c, x in (f.get("channels") or {}).items() if isinstance(x, dict)} if isinstance(f.get("channels"), dict) else {}
    if fam == "rate":
        img = {c: x.get("imageHz") for c, x in (ch or {"": f}).items() if x.get("imageSeen") and _ok(x.get("imageHz"))}
        tone = _first(*[x.get("toneHz") for x in [f] + list(ch.values())])
        if img:
            return "image " + _chan_words({c: W.hz(float(v), 4) for c, v in img.items()}) + (
                f", tone {W.hz(float(tone), 4)}" if _ok(tone) else "")
        if not _ok(tone):
            return ""
        if f.get("beyondReach"):
            reach = f.get("reachHz")
            past_tone = _ok(reach) and float(tone) >= float(reach)
            return (f"tone {W.hz(float(tone), 4)}, past the capture's reach ({W.hz(float(reach))})" if past_tone and _ok(reach) else
                    f"tone {W.hz(float(tone), 4)}; its image past the capture's reach" + (f" ({W.hz(float(reach))})" if _ok(reach) else ""))
        return f"tone {W.hz(float(tone), 4)}, no image seen"
    if fam == "level":
        maker = f.get("makerV")
        out = {c: T.num(float(x["l2V"]), "V") for c, x in ch.items() if _ok(x.get("l2V"))} or (
            {"": T.num(float(f["l2V"]), "V")} if _ok(f.get("l2V")) else {})
        diff = {c: T.num(float(x["makerDb"]), "dB", signed=True) for c, x in ch.items() if _ok(x.get("makerDb"))}
        if not out:
            return ""
        return (_chan_words(out) if "" not in out else out[""]) + (
            f", {_chan_words(diff)} on the maker's {W.volts(float(maker))}" if diff and _ok(maker) else "")
    if fam == "wordlength" and f.get("converting"):    # (what was read, never a word length: the player converts the files)
        last = {c: f"bit {int(x['lastToggleSeen'])}" for c, x in ch.items() if _ok(x.get("lastToggleSeen"))}
        return f"toggles detected down to {_chan_words(last)}" if last else ""
    if fam == "wordlength":
        n, of = f.get("bitsInUse"), f.get("bits")
        # (each channel's count with its own "at least", from where that channel's count ended; toggles played on one
        # channel give that channel's count, named)
        per = {c: str(int(of)) if int(x["bitsInUse"]) >= int(of) else NM.toggle_count_words(x)
               for c, x in ch.items() if _ok(x.get("bitsInUse"))} if _ok(of) else {}
        if _ok(n) and _ok(of):
            least = "" if f.get("bitsInUseFound") or int(n) >= int(of) else "at least "
            if len(set(per.values())) > 1:
                return f"{_chan_words(per)} of {int(of)} bits shown in use"
            one = f.get("channelsPlayed") or []
            only = f", {'left' if one[0] == 'L' else 'right'} channel only" if len(one) == 1 else ""
            return f"{least}{int(n)} of {int(of)} bits shown in use{only}"
        return f"no bits shown in use of {int(of)}" if _ok(of) and row.get("label") not in ("missing",) and "bitsInUse" in f else ""
    if fam == "sublsb":
        out = {c: T.num(float(x["toneDbfs"]), "dBFS") for c, x in ch.items() if _ok(x.get("toneDbfs"))} or (
            {"": T.num(float(f["toneDbfs"]), "dBFS")} if _ok(f.get("toneDbfs")) else {})
        sent = f.get("sentDbfs")
        if not out:
            return ""
        return f"sent at {T.num(float(sent), 'dBFS')}, out at {_chan_words(out) if '' not in out else out['']}" if _ok(sent) else \
            f"out at {_chan_words(out) if '' not in out else out['']}"
    if fam == "dither" and f.get("converting"):
        return ""
    if fam == "dither":
        from dac import dither as _D
        if f.get("rule"):
            return "matches " + str(_D.RULE_WORDS.get(f["rule"], f["rule"]))
        m = re.search(r"No rounding to (\d+) bits shown", detail)
        return f"No rounding to {m.group(1)} bits detected" if m and row.get("label") == "confirmed" else ""
    if fam == "channels":
        sides = NM.channel_sides(f)
        said = []
        for side, at in sides.items():
            x = f.get(side) or {}
            words = SIDE_AT.get(at) or (f"both inputs, {T.num(abs(float(x['apartDb'])), 'dB')} apart" if _ok(x.get("apartDb")) else "both inputs")
            said.append((side, words))
        if len(said) == 2 and said[0][1] == said[1][1]:
            return f"each tone on {said[0][1]}"
        return ", ".join(f"{a} tone on {b}" for a, b in said)
    if fam == "continuity":
        m = re.search(r"in (\d+) of (\d+) records", detail)
        ks = [k for k in checks if k["id"] in row.get("members", [])]
        recs = NM._continuity_records(f, (ks[0].get("reasons") if ks else None) or {}) if f else []
        bad = [r for r in recs if str(r.get("said") or "").endswith("failed")]
        if bad:
            return f"a break in {len(bad)} of {len(recs)} records"
        if m:
            return f"no break in {m.group(1)} of {m.group(2)} records"
        return f"no break in {len(recs)} records searched" if recs else ""
    if fam == "readback":
        rb = f.get("readback") if isinstance(f.get("readback"), dict) else None
        if rb and _ok(rb.get("rate")):
            return readback_words(rb)
        return ""
    if fam == "dop":
        th = {c: T.num(float(x["thdnDb"]), "dB") for c, x in ch.items() if _ok(x.get("thdnDb"))}
        own = {c: T.num(float(x["ownThdnDb"]), "dB") for c, x in ch.items() if _ok(x.get("ownThdnDb"))}
        return (f"{'' if f.get('converting') else 'decoded '}THD+N {_chan_words(th)}" + (f"; the stream's own {_chan_words(own)}" if own else "")) if th else ""
    if fam == "dsdlock":
        if not ch:
            return ""
        tones = 1 + len(f.get("lockLookedAt") or [])
        on = f"on {tones} tone{'s' if tones != 1 else ''}"
        # (a burst on both channels at once is one moment out of lock: the moments, by their times, merged within 50 ms)
        times = sorted(float(t) for x in ch.values() for t in (x.get("bursts") or []) if _ok(t))
        moments = [t for i, t in enumerate(times) if i == 0 or t - times[i - 1] > 0.05]
        lost = len(moments) + len(f.get("lockLostElsewhere") or [])
        if f.get("converting"):                        # (what came out, never a lock: the player converts the files)
            return (f"{lost} burst{'s' if lost != 1 else ''} of hiss {on}" if lost else f"no burst of hiss {on}" if row.get("label") != "failed" else
                    f"hiss with the tone {on}" if any(_ok(x.get("thdnDb")) for x in ch.values()) else f"no tone {on}")
        if lost:
            return f"out of lock {lost} time{'s' if lost != 1 else ''} {on}"
        if row.get("label") == "failed":
            return f"not locked {on}: the decoded tone sits in hiss" if any(
                _ok(x.get("thdnDb")) for x in ch.values()) else f"no decoded tone {on}"
        return f"no moment out of lock {on}"
    return ""


def limited_note(row: Dict[str, Any]) -> str:
    """The readings limited by the analyzer or the test signal, counted as they are: readings and their channels, and
    by which (never "a channel each", never all the analyzer's)."""
    ev = row.get("evidence") or {}
    rows = ((ev.get("shown") or {}).get("rows")) or []
    if not rows:
        return ""
    # (a reading is its name, tone and unit: its channels are its figures)
    readings = {(r[0], r[1], re.sub(r"^[<>]?\s*[−+-]?[\d.]+\s*", "", str(r[3]))) for r in rows}
    by = {}
    for r in rows:
        w = str(r[4] or "")
        k = "the test signal" if "signal" in w else "the analyzer"
        by[k] = by.get(k, 0) + 1
    n, m = len(readings), len(rows)
    head = f"{n} reading{'s' if n != 1 else ''}" + (f" ({m} channel figures)" if m != n else "")
    return head + " limited: " + ", ".join(f"{v} by {k}" for k, v in sorted(by.items(), key=lambda kv: kv[0] != "the analyzer")) + "."


def _clock_section(sec: Dict[str, Any]) -> None:
    """The record's clock fit, made on one part of the run, named by that part (the cards' clock is the run's own fit,
    on another part: one name, one value); each offset and drift signed as the cards sign them; what it is measured
    against said once above its rows, never in each."""
    part = next((m.group(1).strip() for n in sec.get("notes") or [] for m in [re.search(r"from part ([^;]+?)\.?$", str(n))] if m), None)
    rows = []
    for r in sec.get("rows") or []:
        name, v = str(r[0]), r[1]
        if part and name.startswith(("Clock", "Timing")) and "over the run" not in name:
            name = f"{name}, fitted on {part}"
        elif "over the run" in name:
            name = f"{name}, across its records"
        if isinstance(v, str) and re.match(r"^\d", v) and re.search(r"ppm", v):
            v = "+" + v
        rows.append([name, v] + list(r[2:]))
    sec["rows"] = rows
    sec["notes"] = ([f"Fitted on {part} (the drift over the run across its records), each against the analyzer's clock, of unknown accuracy."] if part else
                    [n for n in dict.fromkeys(sec.get("notes") or [])][:1])


# what a record keeps for the program, never a reader's row on this page: the input range's index behind the full-level
# output, the DSD reference output per channel again (its figures say it), the table of DSD rates as data (its section
# says it)
REC_DROP = ("L2Basis range", "Sacd VBy channel", "Dsd rates table")
# a record's rows of one signal each, folded into one table a row a signal (S1)
PER_SIGNAL = re.compile(r"^(Signal|Digest of|Level figures of|Points of|DSD modulator of|File header of) (.+)$")
AES = " (by the method of AES17)"


def _listed(v: str) -> Dict[str, str]:
    """A record's list of one entry per signal, "name: value; name: value", as {name: value}."""
    out = {}
    for part in str(v or "").split("; "):
        name, sep, val = part.partition(": ")
        if sep:
            out[name.strip()] = val.strip()
    return out


def tidy_record(secs: List[Dict[str, Any]], names: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    """All results on the check page, readable (nothing lost): the mains lines once (their table; the record's
    power-line section said the same), a row a signal for what the record keeps of each (its description, test level,
    input range, points, level figures and digest) in one table folded closed, last; "(by the method of AES17)" once in
    a section's title where each of its readings is so; the program's own keys left out; every cell kept whole (never
    split into rows by its punctuation)."""
    out, signals = [], {}
    for sec in secs:
        if str(sec.get("title")).startswith("Power-line products"):
            continue                                    # (the figures and the mains lines' table say it, once)
        rows, keep = sec.get("rows") or [], []
        lists = {}
        for r in rows:
            name = str(r[0]).strip()
            m = PER_SIGNAL.match(name)
            if name in REC_DROP:
                continue
            if m:
                signals.setdefault(m.group(2), {})[m.group(1)] = str(r[1] or "")
                continue
            if name in ("Test levels", "Input ranges") and isinstance(r[1], str) and len(_listed(r[1])) > 1:
                lists[name] = _listed(r[1])
                continue
            sig = next((g for g in signals if name == "Note" and str(r[1]).startswith(g + ": ")), None)
            if sig:                                     # (a note on one signal: with that signal, in the fold)
                signals[sig]["Note"] = str(r[1])[len(sig) + 2:]
                continue
            if name == "Gain":                          # (a gain over 0 dB keeps its plus sign, as its card has it)
                r = [r[0]] + [("+" + c if isinstance(c, str) and re.match(r"^\d", c) else c) for c in r[1:3]] + list(r[3:])
            keep.append(list(r))
        for what, by in lists.items():
            for sig, v in by.items():
                signals.setdefault(sig, {})[what] = v
        named = [r for r in keep if str(r[0]).strip()]
        title = str(sec.get("title"))
        if named and all(AES in str(r[0]) for r in named):
            title += AES
            keep = [[str(r[0]).replace(AES, "")] + list(r[1:]) for r in keep]
        notes = list(dict.fromkeys(n.replace(AES, "") for n in sec.get("notes") or []))     # (a note said once)
        if keep or notes:
            typed = [i for i, r in enumerate(keep) if any(TM.is_typed(x) for x in r[1:])]       # (the mark, at the rows' places now)
            out.append({k: v for k, v in dict(sec, title=title, rows=keep, notes=notes, whole=True, typed=typed).items() if k != "typed" or typed})
    if signals:
        rows = []
        for sig, x in signals.items():
            said = [x.get("Signal") or x.get("DSD modulator of") or ""]
            said += [f"test level {x['Test levels']}" if x.get("Test levels") else "",
                     f"input range {x['Input ranges']}" if x.get("Input ranges") else "",
                     x.get("Points of") or "", f"levels: {x['Level figures of']}" if x.get("Level figures of") else "",
                     ("digest " + re.sub(r"^(sha256:[0-9a-f]{12})[0-9a-f]+", r"\1…", x["Digest of"])) if x.get("Digest of") else ""]
            if x.get("Signal") and x.get("DSD modulator of"):
                said.append("modulator: " + x["DSD modulator of"])
            if x.get("Note"):
                said.append(x["Note"])
            rows.append([(names or {}).get(sig, sig), " · ".join(w for w in said if w), ""])     # (a signal by its name)
        out.append({"title": "Each signal played", "rows": rows, "notes": [], "whole": True, "fold": True, "family": None})
    return out


# a record's words on this page: a check's own word put as the page says it ("rate: cannot tell." is "Inconclusive:"),
# a design's section, a book's page or an annex left out, the program's names for its modules never printed
_CHECK_HEAD = re.compile(r"^(?:rate|level|continuity|dop|channels|readback|de-emphasis|lock and switching|word length \([^)]*\)): "
                         r"(confirmed|failed|cannot tell|not shown)\. ")
_REC_WORDS = [(re.compile(r", as \d+\.\d+ words "), ": "), (re.compile(r" \(Dunn pp?\.\s?[\d–-]+\)"), ""),
              (re.compile(r" \(\d+\.\d+, Appendix [A-Z]\)"), ""), (re.compile(r" \(AES17 [a-z]\)"), ""),
              (re.compile(r"the Scarlet Book's [A-Z]\.\d+(?:\.\d+)*"), "the Scarlet Book's"),
              (re.compile(r"^SB [A-Z]\.\d+(?:\.\d+)*: "), "the Scarlet Book: "), (re.compile(r"\bfrom part "), "from "),
              (re.compile(r" \(dac\.[a-z_.]+\)"), ""), (re.compile(r"\bnot judged: not judged\b"), "not judged")]


def _rec_words(c):
    """A record cell in the check page's words: "reason not recorded: " left out (the summary gives the reason), and
    a design's code for the measurement that reads switching said as "a switching measurement"."""
    if not isinstance(c, str) or TM.is_typed(c):      # (a person's typed words, marked where made: as typed)
        return c
    c = re.sub(r"\b[A-Z]\d+'s switching measurement", "a switching measurement", re.sub(r"^reason not recorded: ", "", c))
    m = _CHECK_HEAD.match(c)
    if m:
        w = NM.LABELS[PR.STORED_LABEL[m.group(1)]][1]
        c = w[:1].upper() + w[1:] + ": " + c[m.end():]
    m = re.match(r"^([A-Z][^:;.]{2,40}): (confirmed|failed|cannot tell|not shown)\.?$", c)
    if m:
        c = f"{m.group(1)}: {NM.LABELS[PR.STORED_LABEL[m.group(2)]][1]}."
    for rx, put in _REC_WORDS:
        c = rx.sub(put, c)
    # (the Scarlet Book's annex cited in a bracket's tail, and a design section owning a figure: left out)
    c = re.sub(r",\s(?:SB [A-Z](?:\.\d+)*)(?=\))", "", c)
    return re.sub(r"\b\d+\.\d+(?:\.\d+)?'s (?=\d)", "the ", c)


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


def summary(out: Dict[str, Any], res: Dict[str, Any], got: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The verdict line and the summary table: a row a check of this run (the checks' own rows, in their order, failed
    first), with what it found and why it stands as it does; every row counted in the line. What is not a check of
    this run is said under the table (`notes`): the polarity (read on a DSD stream; on PCM read by Level & distortion),
    and the readings limited by the analyzer or the test signal."""
    t = out.get("checkTable") or {"run": [], "tone": []}
    checks = out.get("checks") or []
    res = with_paths(res)
    rows, notes = [], []
    for r in t["run"] + t["tone"]:
        if r.get("family") == "limited":
            text = limited_note(r)
            if text:
                notes.append({"id": r["id"], "name": r["name"], "text": text, "hover": r.get("hover") or "",
                              "topic": r.get("topic"), "label": r["label"]})
            continue
        fnd = found(r, checks, res)
        if fnd and r.get("family") in NM.FAULT_NAMED and r.get("label") in ("confirmed", "failed"):  # (its finding: the table's Found)
            r["finding"] = fnd
        rows.append({"id": r["id"], "kind": "check", "name": r["name"], "family": r.get("family"), "found": fnd,
                     "label": r["label"], "mark": r["mark"], "labelWord": r["labelWord"],
                     "why": "" if r["label"] == "confirmed" else _why(r), "do": "" if r["label"] == "confirmed" else (r.get("do") or ""),
                     "reason": r.get("reason") or "",
                     "where": (r.get("where") or "").strip(), "hover": r.get("hover") or "", "topic": r.get("topic"),
                     **({"nothingToCompare": True} if r.get("nothingToCompare") else {})})
    # (a DSD check's lock is judged with what DoP decoded: its word and its reason are that row's, said so, never one
    # reason standing twice as though found twice)
    dop = next((x for x in rows if x.get("family") == "dop" and x.get("why")), None)
    for x in rows:
        if dop is not None and x is not dop and x.get("family") == "dsdlock" and x.get("why") == dop["why"] and x["label"] == dop["label"]:
            x["why"] = "as " + dop["name"] + ": " + dop["why"]
    hover = "Whether a tone comes out the same way up."
    if not PR.is_dsd(res):                            # (a DSD check reads it: its card says it)
        notes.append({"id": "#polarity", "name": "Polarity", "hover": hover, "topic": "dac_polarity", "label": "none",
                      "text": "not measured by the DAC check; Level & distortion measures it."})
    line = _verdict(out, res, rows, bool((got or {}).get("reanalysedFrom")))
    for sec in out.get("record") or []:                # (the record's old path sentence: this run's verdict line, S4)
        sec["rows"] = [[r[0], line["text"]] + list(r[2:]) if str(r[0]).strip() == "Path" else r for r in sec.get("rows") or []]
    return {"line": line, "rows": rows, "notes": notes}


def _count(rows: List[Dict[str, Any]]) -> str:
    """The rows counted, every one: how many confirmed of how many, then each other word, and the checks the shorter
    set did not play (no fault of the DAC) apart."""
    n = len(rows)
    played = [r for r in rows if r.get("reason") != "not-played"]
    by: Dict[str, int] = {}
    for r in played:
        by[r["labelWord"]] = by.get(r["labelWord"], 0) + 1
    parts = [f"{by.pop('confirmed', 0)} of {n} checks confirmed"]
    parts += [f"{v} {k}" for k, v in sorted(by.items(), key=lambda kv: ["failed", "inconclusive", "not checked"].index(kv[0])
                                             if kv[0] in ("failed", "inconclusive", "not checked") else 9)]
    skipped = n - len(played)
    if skipped:
        parts.append(f"{skipped} not played with the shorter set of checks")
    return "; ".join(parts) + "."


def _verdict(out: Dict[str, Any], res: Dict[str, Any], rows: List[Dict[str, Any]], copied: bool = False) -> Dict[str, str]:
    """One line: what failed (each by its fault), then what later runs can take from this check, each clause no more
    than its record says (the image where the rate sent puts it, never the converter's own rate; the maximum input
    level and the output there, or that no step of the ladder was usable; at least so many bits; left and right in
    order), then every row counted."""
    checks = [r for r in rows if r["kind"] == "check"]
    failed = [r for r in checks if r["label"] == "failed"]
    fam = {r.get("family"): r for r in checks}
    by = {f["id"]: f for f in out.get("figures") or []}
    d = res.get("dac") or {}
    dsd = PR.is_dsd(res)
    fmt = str(d.get("format") or ((d.get("record") or {}).get("format")) or "")
    said = []
    rate = fam.get("rate")
    hz = re.search(r"(\d+(?:\.\d+)?) kHz", fmt)
    # (the rate as the check found it: the image where the rate sent puts it, never the converter's own rate, which
    # samples repeated into a multiple of it would show alike)
    if rate and rate["label"] == "confirmed" and hz:
        said.append(f"{fmt}, the rate-check tone's image where {hz.group(1)} kHz puts it")
    elif fmt:
        said.append(fmt)

    def card(fid: str) -> Dict[str, Dict[str, Any]]:
        f = by.get(fid)
        return {c: x for c, x in (f or {}).get("per", {}).items() if (x or {}).get("value") is not None}

    def text(cells: Dict[str, Dict[str, Any]]) -> str:
        xs = {c: str(x.get("text") or "") for c, x in cells.items()}
        return xs.get("LR") or _chan_words(xs)
    top = card("#l1sacd") if dsd else card("l1Dbfs")
    out_v = text(card("#l2dsd") if dsd else card("l2V"))
    rec = d.get("record") or {}
    pair = _first(d.get("l1Dbfs"), rec.get("l1Dbfs")) if not dsd else None
    if not dsd and top and not _ok(pair) and not any(x.get("bound") in ("<", ">") for x in top.values()):
        # (a channel's maximum with the pair's withheld: the line says only what the run gives for the pair)
        said.append("no maximum input level for both channels")
    elif not dsd and _ok(pair) and len(top) > 1:
        said.append(f"usable to {T.num(float(pair), 'dBFS')} on both channels" + (f", giving {out_v}" if out_v else ""))
    elif top and any(x.get("bound") in ("<", ">") for x in top.values()):
        said.append(f"no step of the level ladder usable ({text(top)})")
    elif top:
        said.append(f"usable to {text(top)}" + (f", giving {out_v}" if out_v else ""))
    elif dsd and card("sacdV"):
        said.append(f"{text(card('sacdV'))} at 0 dB SA-CD")
    else:
        said.append("no maximum input level found")
    wl = fam.get("wordlength")
    if wl and wl.get("found") and wl.get("reason") not in ("not-played", "not-measured", "player-converts"):
        said.append(wl["found"])
    ch = fam.get("channels")
    if ch and ch["label"] == "confirmed":
        said.append("left and right in order")
    body = said[0][:1].upper() + said[0][1:] + ("; " + "; ".join(said[1:]) if said[1:] else "") + "."
    if not checks:
        return {"level": "warn", "text": T.minus(body + " No check of the path in this run.")}
    counted = _count(checks)
    # first what a person can act on: whether measurements of this DAC and format can go ahead, by the controller's own
    # rule (app/controller.py Controller._dac_failed_paths: a failed path check stops them, word length's aside), then
    # the facts, then the counts
    from .controller import Controller as _C
    stops = _C._dac_failed_paths(res)
    # (a recalculation with a part left out clears nothing that failed before it, so it doesn't say that they can:
    # Controller._dac_stopped_by)
    less = copied and _C._dac_part_left_out(res)
    if failed:
        names = (out.get("checkTable") or {}).get("failedNames") or [r["name"] for r in failed]
        head, tail = (("Measurements wait: ", " Put right what it found, then run the DAC check again.") if stops
                      else ("A test signal is left out of this check: " if less else "Measurements can go ahead: ", ""))
        return {"level": "bad", "text": T.minus(head + ". ".join(names) + "." + tail + " " + body + " " + counted[:1].upper() + counted[1:])}
    short = [r for r in checks if r["label"] != "confirmed" and r.get("reason") != "not-played" and not r.get("nothingToCompare")]
    level = "warn" if short else "ok"
    return {"level": level, "text": T.minus(("Measurements wait: put right what it found, then run the DAC check again. " if stops
                                             else "A test signal is left out of this check. " if less
                                             else "Measurements can go ahead. ") + body + " " + counted[:1].upper() + counted[1:])}


_SAMPLE_KIND = {"int": "integer", "float": "floating point"}


def sample_words(physical: Any, width: Any = None) -> str:
    """A sample format a device reports, in words: "int24" as "24-bit integer", "float32" as "32-bit floating point";
    the bits it says it uses beside, where they differ ("32-bit integer, 24 bits used"). The window says it so too."""
    m = re.fullmatch(r"(int|float)(\d+)", str(physical or ""))
    said = f"{m.group(2)}-bit {_SAMPLE_KIND[m.group(1)]}" if m else str(physical or "format not named")
    if _ok(width) and not (m and int(m.group(2)) == int(width)):
        said += f", {int(width)} bits used"
    return said


def readback_words(rb: Dict[str, Any]) -> str:
    """What a device reported of the stream it opened: its rate and sample format, in words."""
    return f"{W.hz(float(rb['rate']), 6)}, " + sample_words(rb.get("physical"), rb.get("width"))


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
    play = rec.get("playback") if isinstance(rec.get("playback"), dict) else {}
    # (since 0.30.0: test files this computer played itself to a device, with sole use: the device and its read-backs)
    played = str(play.get("playedTo") or "") if files else ""
    held = (("Open while it played" + (", for this program alone" if rb.get("soleUse") is True else
                                       ", not exclusively" if rb.get("soleUse") is False else "")) if rb else
            (played + (", for this program alone" if play.get("soleUse") is True else "")) if played else
            "No readback on this route" if files else None)
    reported = (readback_words(rb) if rb and _ok(rb.get("rate")) else
                str(play.get("readBack")) if played and play.get("readBack") else None)

    kept = set()                                       # (what the run recorded, even as not known: never "not recorded")

    def from_run(name: str, keys) -> Dict[str, Any]:
        o = rec.get(name) if isinstance(rec.get(name), dict) else {}
        kept.update(k for k in keys if k in o or k in rec)
        return {k: (o[k] if k in o else rec.get(k)) for k in keys}
    ans = from_run("answers", ["shownRate", "shownFormat", "volume", "fullScaleV", "shows", "shownFilter", "shownMode", "shownFirmware"])
    ds = from_run("dacSettings", ["output", "control"])
    pw = from_run("power", ["supply", "mainsV", "computer"])
    wu = rec.get("warmUp")
    temp = rec.get("temperatureC")
    emph = rec.get("emphasis")

    def row(key, group, name, v, why=NR):
        return {"key": key, "group": group, "name": name, "run": v if v not in (None, "") else None,
                "why": None if v not in (None, "") else why}
    out = [row("source", "device", "Signal source", TM.choice_label("dac", "source", route) if route else route)]   # (the stored value by its name)
    if not (files and str(dev.get("name") or "").lower() == str(route or "").lower()):
        out.append(row("device", "device", "Device", dev.get("name")))      # (on the test-file route the route is the device)
    out += [
           row("format", "device", "Format", d.get("format") or (rec.get("format") if isinstance(rec.get("format"), str) and " " in rec.get("format") else None)),
           row("held", "device", "Playback device", held),
           row("reported", "device", "Format the device reported", reported, "not known on this route" if files else NR)]
    if files:
        out.append(row("player", "device", "Playback mode", TM.choice_label("dac", "player", play.get("player")) if play.get("player") else None))
        if play.get("conversion"):                     # (stated for this run: a player that converts the files)
            out.append(row("conversion", "device", "Player conversion", TM.choice_label("dac", "conversion", play["conversion"])))
    # (what later runs of this DAC and format take from a check: this run's, beside the project's now)
    if PR.is_dsd(res):
        hi = _first(d.get("l1DbSacd"), rec.get("l1DbSacd"))
        out.append(row("hinow", "device", "Maximum input level (DSD), used by the measurements", T.num(float(hi), "dB SA-CD", signed=True) if _ok(hi) else None,
                       "not measured by this check: the level sweep reads it"))
    else:
        l1 = _first(d.get("l1Dbfs"), rec.get("l1Dbfs"))
        out.append(row("l1now", "device", "Maximum input level, used by the measurements", T.num(float(l1), "dBFS") if _ok(l1) else None,
                       rec.get("l1Why") or "not found in this check"))
    l2 = _first(d.get("l2V"), rec.get("l2V"))
    out.append(row("l2now", "device", "Maximum output level, used by the measurements",
                   f"{W.volts(float(l2))} · {T.num(20 * math.log10(float(l2) / math.sqrt(0.6)), 'dBu', signed=True)}" if _ok(l2) and float(l2) > 0 else None,
                   rec.get("l2Why") or "not measured"))
    if dev.get("about") and not files:               # (the test-file route's own words are the program's, not a DAC's)
        out.append(row("about", "device", "About it", dev.get("about")))
    NE = "not entered"                                 # a field of the person's left empty: one wording, plain (0.39.0)
    said = lambda v, dflt, k=None: dflt if v is not None or (k in kept) else NR      # noqa: E731
    out += [row("shownRate", "said", "DUT sample rate", ans["shownRate"], said(ans["shownRate"], NE, "shownRate")),
            # (a format not asked in the record's own words, "Not asked": 0.31.0, it was the dash "— (not asked)")
            row("shownFormat", "said", "DUT audio format", None if ans["shownFormat"] == "Not asked" else ans["shownFormat"], said(ans["shownFormat"], NE, "shownFormat")),
            row("volume", "said", "DUT volume setting", ans["volume"], said(ans["volume"], NE, "volume")),
            row("fullScaleV", "said", "Rated full-scale output", W.volts(float(ans["fullScaleV"])) if _ok(ans["fullScaleV"]) and float(ans["fullScaleV"]) > 0 else None,
                said(ans["fullScaleV"], NE, "fullScaleV")),
            # (0.25.0: the filter, mode and firmware in three fields; a run of an earlier version kept them in one, shown as typed)
            # (every run: an earlier one's Set now column shows today's three beside the one field it kept)
            *[row(k, "said", n, ans[k], said(ans[k], NE, k)) for k, n in (("shownFilter", "DUT filter"), ("shownMode", "DUT mode"),
                                                                                  ("shownFirmware", "DUT firmware"))],
            *([row("shows", "said", "DUT filter, mode and firmware", ans["shows"], said(ans["shows"], NE, "shows"))]
              if not ({"shownFilter", "shownMode", "shownFirmware"} & kept and not ans["shows"]) else []),
            row("emphasis", "said", "DUT de-emphasis", None if str(emph or "").lower() in ("", "not stated") else emph,
                NE if "emphasis" in rec else NR),
            row("output", "said", "DUT output configuration", ds["output"], said(ds["output"], NE, "output")),
            row("control", "said", "DUT volume control", ds["control"], said(ds["control"], NE, "control")),
            row("supply", "said", "DUT power supply", pw["supply"], said(pw["supply"], NE, "supply")),
            row("mainsV", "said", "Mains voltage", f"{T.sig(float(pw['mainsV']))} V" if _ok(pw["mainsV"]) and float(pw["mainsV"]) > 0 else None,
                said(pw["mainsV"], NE, "mainsV")),
            row("computer", "said", "Computer earthing", None if pw["computer"] == "Not stated" else TM.choice_label("dac", "computer", pw["computer"]) if isinstance(pw["computer"], str) else pw["computer"], said(pw["computer"], NE, "computer")),
            row("temperatureC", "said", "Room temperature", f"{T.sig(float(temp))} °C" if _ok(temp) and float(temp) > 0 else None,
                NE if "temperatureC" in rec else NR),
            row("warmupMin", "said", "Warm-up time", (f"{T.sig(float(wu['statedMin']))} min, " + ("timed by the program" if wu.get("timed") else "as entered, not timed"))
                if isinstance(wu, dict) and _ok(wu.get("statedMin")) and float(wu["statedMin"]) > 0 else None,
                NE if isinstance(wu, dict) else NR)]
    return out
