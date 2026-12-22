"""The analyzer's own readings, kept as a baseline, and how far above them a result stands.

"Check the analyzer" (the recipe: cables only, each output to its input) reads the analyzer's noise on every input
range, its distortion and level at 0 dBV, its response and its crosstalk. When it passes, those readings are kept, for
that analyzer (its serial), sample rate and wiring. A later noise or distortion reading is then set against them: so
many dB above the analyzer's own, or so close to it that what was read is mostly the analyzer.

What the analyzer itself reads for THD+N at some level is worked out from two things it showed on the loopback: its
noise on the input range in use, which a smaller signal stands less far above, and its distortion at 0 dBV, taken as
the same ratio at other levels (it is not quite: it is a guide, and said to be "about").
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

# nearer than this to the analyzer's own, a reading is partly the analyzer's (noise, THD+N, and a crosstalk point against
# the analyzer's own loopback curve): the three-times rule, equipment three times better than what it verifies,
# 20 lg 3 = 9.54 dB [AES17 5.2.11, Table 2 note (1)], the one margin the DAC measurements use as well (dac.thresholds,
# the package that never imports the app, keeps it)
from dac.thresholds import THREE_TIMES_DB

SAME_DB = 1.0            # nearer than this: it can't be told from the analyzer's own (the program's own figure)
ALONE_UNDER_DB = 10.0    # the device alone is given under this far above the analyzer's own, where the analyzer's share
                         # raises the reading by more than 0.46 dB, 10 lg(10/9) (the program's own figure; it judges nothing)
BAND = [20.0, 20000.0]   # the band the baseline's noise is kept in

# QuantAsylum's published figures for the QA403 (product sheet REVH, February 2022), which Check the analyzer grades
# against with SPEC_TOL_DB of tolerance (they are typical figures, read under the sheet's own conditions: noise with the
# inputs shorted, 32k FFT, 5 averages, rectangular window; THD and THD+N on a single-ended loopback at -2 dBV, 128k Hann)
SPEC = {"noiseDbv": -115.0, "thdDb": -115.0, "thdnDb": -105.0, "outputsIdleDbv": -124.0, "outputsAt0DbvDbv": -110.0, "outputsAt15DbvDbv": -100.0,
        "accuracyPct": 2.0}
SPEC_TOL_DB = 3.0
# the driver's waits from the unit's own figures (Check the analyzer times them), with a margin, and cautious until measured
RELEASE_FACTOR = 1.5     # the attenuator's release: the measured time, this much over ...
SETTLE_MIN_S = 0.3       # ... never under the driver's old fixed wait ...
SETTLE_UNMEASURED_S = 1.5    # ... and this until it is measured (one unit read 24 dB low for about a second after the attenuator)
RELOCK_FACTOR = 1.5
RELOCK_MIN_S = 45.0      # the clock's relock after a rate change: never under this, measured or not


def shown_margin(margin: float) -> float:
    """A margin over the analyzer's own as it is shown, to a tenth of a decibel: the nearest tenth, or where that would
    carry it across a rule judged on the margin itself (SAME_DB, THREE_TIMES_DB) the nearest tenth on its own side, so
    that the figure and the judgement never disagree (9.5424 dB, the three-times rule exactly, is shown 9.6, never 9.5;
    0.96 dB, under SAME_DB, is shown 0.9). The rules are judged on the margin, never on this."""
    shown = round(float(margin), 1)
    for rule in (SAME_DB, THREE_TIMES_DB):
        if margin >= rule > shown:
            shown = math.ceil(rule * 10) / 10                 # the smallest tenth at or over the rule
        elif margin < rule <= shown:
            shown = (math.ceil(rule * 10) - 1) / 10           # the largest tenth under it
    return round(shown, 1)


def key(rate: int, wiring: str) -> str:
    return f"{int(rate)}|{wiring}"


def collect(steps: Dict[str, dict]) -> Optional[dict]:
    """A baseline from the results of the analyzer recipe's steps ({measurement: results}); None when the noise step
    didn't read every range (an older recipe) or the distortion step isn't there. Besides the floors and the distortion:
    the outputs' own noise per output range, how long the inputs took to settle on each range, how long the attenuator
    took to release, the loopback delay the response fitted, the inputs' low corner from a square, and the loopback
    crosstalk curve, each where its step ran."""
    noise, thd = steps.get("noise"), steps.get("thd")
    if not noise or not thd or not noise.get("floorsOwn"):
        return None
    out = {"floors": noise["floorsOwn"], "noiseRange": noise.get("inputRange"),
           "thd": {"level": thd.get("level"), "inputRange": thd.get("inputRange"),
                   **{c: {"thd": ch.get("thd"), "thdn": ch.get("thdn"), "level": ch.get("level")}
                      for c, ch in (thd.get("channels") or {}).items()}}}
    if noise.get("outputsOwn"):
        out["outputs"] = noise["outputsOwn"]
    if noise.get("settleS"):
        out["settle"] = {r: max((v for v in d.values() if v is not None), default=None) for r, d in noise["settleS"].items()}
    if thd.get("releaseS"):
        vals = [v for v in thd["releaseS"].values() if v is not None]
        out["release"] = max(vals) if vals and len(vals) == len(thd["releaseS"]) else None     # None: never settled within the record
    else:
        out["release"] = None                                                                  # not timed (an older recipe, or a copy without it)
    fr, xt, wv = steps.get("fr"), steps.get("xtalk"), steps.get("wave")
    if fr:
        out["response"] = {c: [ch.get("flatMin"), ch.get("flatMax")] for c, ch in (fr.get("channels") or {}).items()}
        fitted = [ch.get("fittedDelayFrames") for ch in (fr.get("channels") or {}).values() if ch and ch.get("fittedDelayFrames") is not None]
        if fitted:
            out["loopbackDelayFrames"] = round(sum(fitted) / len(fitted), 4)
    if xt:
        out["crosstalk"] = {c: ch.get("worst") if ch.get("worst") is not None else ch.get("under") for c, ch in (xt.get("channels") or {}).items()}
        curves = {}
        for d in ("LR", "RL"):
            x = (xt.get("directions") or {}).get(d)
            if x and x.get("f"):
                curves[d] = {"f": list(x["f"]), "db": list(x.get("db") or []), "bound": list(x.get("bound") or [])}
        if curves:
            out["crosstalkCurve"] = curves
    if wv:
        corners = [ch.get("lfCornerHz") for ch in (wv.get("channels") or {}).values() if ch and ch.get("lfCornerHz") is not None]
        tilts = [ch.get("tiltPct") for ch in (wv.get("channels") or {}).values() if ch and ch.get("tiltPct") is not None]
        out["inputCornerHz"] = round(sum(corners) / len(corners), 3) if corners else None       # None: no tilt to read a corner from
        out["tiltPct"] = round(sum(tilts) / len(tilts), 3) if tilts else None
        out["tiltHz"] = wv.get("freq") or (wv.get("signal") or {}).get("hz")
    return out


def marks(steps: Dict[str, dict]) -> List[dict]:
    """The check's readings against the published figures (SPEC, SPEC_TOL_DB): [{what, read, spec, pass}] for the noise
    on the 0 dBV range, THD and THD+N at the check's level, for each channel read."""
    out = []
    noise, thd = steps.get("noise") or {}, steps.get("thd") or {}
    f0 = (noise.get("floorsOwn") or {}).get("0") or {}
    for c in "LR":
        v = (f0.get(c) or {}).get("flat")
        if v is not None:
            out.append({"what": f"noise {c}", "read": v, "spec": SPEC["noiseDbv"], "unit": "dBV", "pass": v <= SPEC["noiseDbv"] + SPEC_TOL_DB})
    for c, ch in (thd.get("channels") or {}).items():
        for k, sk, what in (("thd", "thdDb", "THD"), ("thdn", "thdnDb", "THD+N")):
            v, bound = ch.get(k), False
            if v is None and k == "thd" and ch.get("thdBound") is not None:
                v, bound = ch["thdBound"], True                   # no harmonic stood clear: THD is under this bound
            if v is not None:
                out.append({"what": f"{what} {c}", "read": v, "bound": bound, "spec": SPEC[sk], "unit": "dB", "pass": v <= SPEC[sk] + SPEC_TOL_DB})
    return out


def _psum(*db: float) -> float:
    return 10 * math.log10(sum(10 ** (x / 10) for x in db))


def _floor(base: dict, rng, c: str, which: str = "flat") -> Optional[float]:
    f = (base.get("floors") or {}).get(str(rng)) if rng is not None else None
    v = ((f or {}).get(c) or {}).get(which)
    return float(v) if v is not None else None


def outputs_noise(base: dict, out_range, c: str) -> Optional[Tuple[float, bool]]:
    """(the outputs' own noise on that output range, dBV; whether estimated) from the baseline: measured where the check
    read it clear of the inputs' floor; else estimated from the nearest range it did read, the attenuator's step taken
    off (10 dB a range), never under the sheet's idle figure; None where nothing was read."""
    outs = base.get("outputs") or {}
    if not outs or out_range is None:
        return None
    r0 = int(out_range)
    v = ((outs.get(str(r0)) or {}).get(c) or {}).get("alone")
    if v is not None:
        return float(v), False
    known = [(int(r), ((d.get(c) or {}).get("alone"))) for r, d in outs.items() if ((d.get(c) or {}).get("alone")) is not None]
    if not known:
        return None
    r1, v1 = min(known, key=lambda rv: abs(rv[0] - r0))
    return max(float(v1) - (r1 - r0), SPEC["outputsIdleDbv"]), True


def own_thdn(base: dict, level_dbv: float, rng, c: str, gen_dbv: Optional[float] = None, out_range=None) -> Optional[float]:
    """About what the analyzer itself reads for THD+N (dB) with a tone of `level_dbv` on input range `rng`: its inputs'
    noise on that range against the level, its outputs' own noise on `out_range` against the generator's level
    (`gen_dbv`: it comes through the device with the signal, so no gain or pad changes it), and its distortion, summed as
    powers. Without the generator's figures, the inputs and the distortion alone (as before)."""
    n = _floor(base, rng, c)
    if n is None or level_dbv is None:
        return None
    terms = [n - level_dbv]
    d = ((base.get("thd") or {}).get(c) or {}).get("thd")
    if d is not None:
        terms.append(d)
    if gen_dbv is not None:
        o = outputs_noise(base, out_range, c)
        if o is not None:
            terms.append(o[0] - gen_dbv)
    return _psum(*terms)


def unit_of(kept: Dict[str, dict], rate, wiring: str) -> dict:
    """This unit's own figures for the driver and the measurements, from every baseline kept for it ({"rate|wiring":
    baseline}): the loopback delay and the relock for the rate in use, the attenuator's release, the inputs' settling per
    range and their low corner from any baseline (the newest first), the outputs' noise from the one at this rate and
    wiring. Keys: release, settle, relock, loopbackDelayFrames, inputCornerHz, tiltPct, outputs."""
    out: dict = {}
    mine = sorted(kept.values(), key=lambda b: b.get("at") or "", reverse=True)
    here = [b for b in mine if int(b.get("rate") or 0) == int(rate or 0)]
    for b in here:
        if b.get("wiring") == wiring:
            for k in ("outputs", "crosstalkCurve"):
                if b.get(k) is not None and k not in out:
                    out[k] = b[k]
        for k in ("loopbackDelayFrames",):
            if b.get(k) is not None and k not in out:
                out[k] = b[k]
    # (0.53.0) the clock's relock at this rate: one figure for the unit, whatever the wiring (relock_of)
    rl = relock_of(kept, rate)["relock"]
    if rl is not None:
        out["relock"] = rl
    for b in mine:
        for k in ("release", "settle", "inputCornerHz", "tiltPct"):
            if b.get(k) is not None and k not in out:
                out[k] = b[k]
    return out


def settle_wait(setting, unit: Optional[dict]) -> float:
    """The driver's wait after an input-range change: the setting's seconds, or "Measured": the unit's attenuator release
    as Check the analyzer timed it, RELEASE_FACTOR over and never under SETTLE_MIN_S; SETTLE_UNMEASURED_S until it is."""
    if setting != "Measured":
        return float(setting)
    rel = (unit or {}).get("release")
    return SETTLE_UNMEASURED_S if rel is None else max(SETTLE_MIN_S, RELEASE_FACTOR * float(rel))


def relock_wait(setting, unit: Optional[dict]) -> float:
    """The driver's wait after a sample-rate change: the setting's seconds, or "Measured": the unit's own relock at
    this rate (measure_relock), RELOCK_FACTOR over and never under RELOCK_MIN_S, which stands until it is measured."""
    if setting != "Measured":
        return float(setting)
    rl = (unit or {}).get("relock")
    return RELOCK_MIN_S if rl is None else max(RELOCK_MIN_S, RELOCK_FACTOR * float(rl))


def relock_away(rate) -> int:
    """The rate the relock's timing changes to and back from, to time a change into `rate`."""
    return 96000 if int(rate) != 96000 else 48000


def relock_of(kept: Dict[str, dict], rate) -> dict:
    """(0.53.0) The one selector of a unit's clock relock at `rate`, for the driver's wait (unit_of), the window's line
    (rate_wait_info), a characterisation's result and the API alike: {relock, relockAt, wiring, gaveUpAt, notUsedAt,
    notUsedS}. The clock does not depend on the inputs' wiring, so every baseline entry of the unit at that rate
    counts, and the wait follows the LONGEST figure timed there, whenever it was timed (an undated figure of an earlier
    version counts; equal figures: the newer). A timing that never held steady never removes or replaces a figure: it is saved beside it
    (`relockGaveUp`: {at, readings}; before 0.53.0 an entry with relockAt and relock null), and gaveUpAt is its date
    where it is the latest attempt at this rate (newer than every figure's date, or no figure at all), else None. A
    later timing at a rate and wiring that found less than the figure saved there replaces nothing either: it is saved
    beside it (`relockNotUsed`: {at, relock, readings}). notUsedAt and notUsedS: the date and figure of the latest
    attempt at this rate where it found a figure other than the one in force (a shorter one, on either wiring), else
    None."""
    rate = int(rate or 0)
    figs: List[Tuple[float, str, Optional[str]]] = []
    tried: List[Tuple[float, str]] = []
    gave: List[str] = []
    for b in kept.values():
        if not isinstance(b, dict) or int(b.get("rate") or 0) != rate:
            continue
        rl = b.get("relock")
        if rl is not None:
            try:
                figs.append((float(rl), str(b.get("relockAt") or ""), b.get("wiring")))
            except (TypeError, ValueError):
                pass
        elif b.get("relockAt"):
            gave.append(str(b["relockAt"]))                       # (an earlier version's timing that gave up)
        g = b.get("relockGaveUp")
        if isinstance(g, dict) and g.get("at"):
            gave.append(str(g["at"]))
        u = b.get("relockNotUsed")
        if isinstance(u, dict) and u.get("at") and u.get("relock") is not None:
            try:
                tried.append((float(u["relock"]), str(u["at"])))
            except (TypeError, ValueError):
                pass
    best = max(figs, key=lambda x: (x[0], x[1])) if figs else None
    found = [(x[0], x[1]) for x in figs if x[1]] + tried         # every dated attempt that found a figure
    latest = max(found, key=lambda x: x[1]) if found else None
    last_gave = max(gave, default=None)
    gave_up_at = last_gave if last_gave and (latest is None or last_gave > latest[1]) else None
    not_used = (latest if latest is not None and gave_up_at is None and best is not None and latest[0] != best[0]
                else None)
    return {"relock": None if best is None else best[0], "relockAt": None if best is None else (best[1] or None),
            "wiring": None if best is None else best[2], "gaveUpAt": gave_up_at,
            "notUsedAt": None if not_used is None else not_used[1], "notUsedS": None if not_used is None else not_used[0]}


def rate_wait_info(setting, kept: Dict[str, dict], rate, demo: bool, seconds: Optional[float] = None) -> dict:
    """The wait after a change of sample rate in force at `rate`, and where it comes from, for the window: {seconds,
    setting, rate, source, relockS, relockAt, gaveUpAt, notUsedAt, notUsedS}. source: "demo" (the simulated analyzer does not wait), "fixed" (a
    number of seconds chosen; "none" for 0), or on Measured "timed" (this unit's clock timed at this rate: relock_of's
    figure, relockS, timed on relockAt), "gaveUp" (no figure, and the latest timing never held steady: gaveUpAt),
    "capture" (384 kHz, capture only: no tone can time the clock there) or "untimed" (the least wait until it is timed).
    gaveUpAt beside "timed": a later timing that never held steady, not used. notUsedAt, notUsedS beside "timed": a
    later timing that found a shorter figure, not used (the longest figure stands). seconds: what the driver waits,
    where known; else what relock_wait gives."""
    rate = int(rate or 0)
    none = {"relockS": None, "relockAt": None, "gaveUpAt": None, "notUsedAt": None, "notUsedS": None}
    if demo:
        return dict(none, seconds=0.0, setting=setting, rate=rate, source="demo")
    if setting != "Measured":
        s = float(setting)
        return dict(none, seconds=s, setting=setting, rate=rate, source="fixed" if s > 0 else "none")
    t = relock_of(kept, rate)
    s = relock_wait(setting, {"relock": t["relock"]}) if seconds is None else float(seconds)
    src = ("timed" if t["relock"] is not None else "gaveUp" if t["gaveUpAt"] else
           "capture" if rate == CAPTURE_ONLY_RATE else "untimed")
    return {"seconds": round(s, 1), "setting": setting, "rate": rate, "source": src, "relockS": t["relock"],
            "relockAt": t["relockAt"], "gaveUpAt": t["gaveUpAt"], "notUsedAt": t["notUsedAt"], "notUsedS": t["notUsedS"]}


CAPTURE_ONLY_RATE = 384000      # the analyzer captures only at this rate: nothing plays, so no tone can time its clock


def relock_steady(reads: List[dict], span_s: float, band_db: float, halves_db: float, min_n: int = 2) -> Optional[int]:
    """(0.53.0) Whether the clock's timing has found THD+N steady, at its newest reading: the index of the first reading
    of the shortest span ending at the newest one that lasts at least span_s (by the readings' times, `t`), when every
    reading in it shows the tone (`tone`) with a THD+N (`thdn`), all of them lie within band_db of each other, and the
    mean of its later half lies within halves_db of the mean of its earlier half (a slow drift fails it); else None.
    Both bounds are strict."""
    if not reads:
        return None
    j = len(reads) - 1
    i = j
    while i > 0 and reads[j]["t"] - reads[i]["t"] < span_s:
        i -= 1
    win = reads[i:j + 1]
    if reads[j]["t"] - reads[i]["t"] < span_s or len(win) < max(2, int(min_n)):
        return None
    if any(not x.get("tone") or x.get("thdn") is None for x in win):
        return None
    vals = [float(x["thdn"]) for x in win]
    if not max(vals) - min(vals) < band_db:
        return None
    h = len(vals) // 2
    if not abs(sum(vals[-h:]) / h - sum(vals[:h]) / h) < halves_db:
        return None
    return i


def _interp_db(f: float, fs: List[float], vals: List[Optional[float]]) -> Optional[float]:
    """vals at f, interpolated in log frequency over the points that have a value."""
    pts = [(math.log(x), v) for x, v in zip(fs, vals) if v is not None and x > 0]
    if not pts or f <= 0:
        return None
    lf = math.log(f)
    pts.sort()
    if lf <= pts[0][0]:
        return pts[0][1]
    if lf >= pts[-1][0]:
        return pts[-1][1]
    for (a, va), (b, vb) in zip(pts, pts[1:]):
        if a <= lf <= b:
            return va + (vb - va) * (lf - a) / (b - a) if b > a else va
    return None


def against(meas: str, res: dict, base: Optional[dict], ext_db=(0.0, 0.0)) -> Optional[dict]:
    """How a result stands against the analyzer's own: {"channels": {c: {"own", "above", "alone"?}}, "what", "unit",
    "close", "text", "at"}; None where there is nothing to say (no baseline for this rate and wiring, a measurement or a
    band it doesn't cover). ext_db is the gain before IN L, IN R the run's readings were divided by (a divider negative,
    a preamp positive): the analyzer's floor is referred to the device the same way before the two are compared."""
    if not base or not res:
        return None
    if meas == "xtalk":
        return _against_xtalk(res, base)
    chans, what, unit, raw = {}, None, "dB", {}
    ext = {"L": float((ext_db or (0.0, 0.0))[0] or 0.0), "R": float((ext_db or (0.0, 0.0))[1] or 0.0)}
    if meas == "noise":
        if [float(x) for x in (res.get("band") or [])] != BAND:
            return None
        # only a figure the baseline has its own of: unweighted or A-weighted, RMS, no curve of the user's; under any
        # other weighting or detector there is no standing to give, never the unweighted one under its name
        if (res.get("weighting") not in (None, "None", "A") or res.get("weightingUser") is True
                or (res.get("detector") or "RMS") != "RMS"):
            return None
        which, k = ("a", "a") if res.get("weighting") == "A" else ("flat", "unweighted")
        what, unit = ("A-weighted noise" if which == "a" else "Noise"), "dBV"
        for c, ch in (res.get("channels") or {}).items():
            own, v = _floor(base, res.get("inputRange"), c, which), ch.get(k)
            if own is None or v is None:
                continue
            own -= ext.get(c, 0.0)                      # the analyzer's floor as it stands at the device
            d = v - own
            # the device alone, the analyzer's own taken off as powers: only where the two can be told apart
            alone = 10 * math.log10(10 ** (v / 10) - 10 ** (own / 10)) if SAME_DB <= d < ALONE_UNDER_DB else None
            raw[c] = d
            chans[c] = {"own": round(own, 1), "above": shown_margin(d), "alone": None if alone is None else round(alone, 1)}
    elif meas == "thd":
        if ([float(x) for x in (res.get("band") or [])] != BAND or res.get("weighting") not in (None, "None")
                or res.get("weightingUser") is True):
            return None
        what = "THD+N"
        gen = (res.get("tone") or {}).get("dbv")
        for c, ch in (res.get("channels") or {}).items():
            v, lvl = ch.get("thdn"), ch.get("level")
            # the level the analyzer saw: the device's plus the gain before the input; the generator's own noise at its
            # level and output range comes through the device with the signal
            own = own_thdn(base, lvl + ext.get(c, 0.0) if lvl is not None else None, res.get("inputRange"), c, gen, res.get("outputRange")) if v is not None else None
            if own is None:
                continue
            raw[c] = v - own
            chans[c] = {"own": round(own, 1), "above": shown_margin(v - own), "alone": None}
    if not chans:
        return None
    # each channel judged on its own margin, unrounded: a channel is marked only where the rule is true of it
    for c, d in raw.items():
        chans[c]["close"], chans[c]["same"] = d < THREE_TIMES_DB, d < SAME_DB
    # judged on the margin itself, as dac.standing judges it; shown to a tenth on its own side of each rule (shown_margin)
    margin = min(raw.values())
    least = shown_margin(margin)
    about = "about " if meas == "thd" else ""
    on = f"on the {int(res['inputRange']):+d} dBV range" if res.get("inputRange") else "on the 0 dBV range"

    def said(cs) -> str:
        """The words for the channels `cs`, judged on the smaller of their margins."""
        mg = min(raw[c] for c in cs)
        lst = shown_margin(mg)
        owns = " / ".join(f"{chans[c]['own']:.1f}" for c in sorted(cs))
        if mg < SAME_DB:
            return (f"{what} here can't be told from the analyzer's own ({about}{owns} {unit} {on}): what is read is the "
                    "analyzer, and the device is at least that good.")
        if mg < THREE_TIMES_DB:
            return (f"{what} is only {lst:.1f} dB above the analyzer's own ({about}{owns} {unit} {on}), short of three times "
                    f"it ({THREE_TIMES_DB:.2f} dB): part of what is read is the analyzer's."
                    + (" A lower input range, if the signal allows one, leaves more room." if (res.get("inputRange") or 0) > 0 else ""))
        # to a tenth while the device alone may be given beside it, whole decibels from ALONE_UNDER_DB up
        return (f"{lst:.1f}" if mg < ALONE_UNDER_DB else f"{lst:.0f}") + f" dB above the analyzer's own ({about}{owns} {unit} {on})."

    # where the rule says one thing of one channel and another of the other, each channel's own words, named
    kinds = {c: (raw[c] < SAME_DB, raw[c] < THREE_TIMES_DB) for c in raw}
    if len(set(kinds.values())) > 1:
        text = " ".join(f"{'Left' if c == 'L' else 'Right' if c == 'R' else c}: " + said([c])[0].lower() + said([c])[1:]
                        for c in sorted(raw))
    else:
        text = said(sorted(raw))
    return {"channels": chans, "what": what, "unit": unit, "close": margin < THREE_TIMES_DB, "same": margin < SAME_DB, "least": least,
            "text": text, "at": base.get("at")}


def covers(fs: List[float], f: float, rel: float = 0.02, vals: Optional[List[Optional[float]]] = None) -> bool:
    """Whether a curve kept at the frequencies fs reaches f (2 % either side of its ends): an own figure is never
    carried beyond what was characterised. vals: the curve's figures, a frequency without one being no end of it."""
    have = [float(x) for i, x in enumerate(fs) if x is not None and x > 0 and (vals is None or (i < len(vals) and vals[i] is not None))]
    return bool(have) and min(have) * (1 - rel) <= f <= max(have) * (1 + rel)


def _own_is_bound(f: float, fs: List[float], dbs: List[Optional[float]], vals: List[Optional[float]]) -> bool:
    """Whether the analyzer's own figure at f (interpolated as _interp_db does) leans on a bound: true where any own point it
    is drawn from has no counted reading, only the bound its noise could hide."""
    pts = sorted((math.log(x), d is not None) for x, d, v in zip(fs, dbs, vals) if v is not None and x > 0)
    if not pts or f <= 0:
        return False
    lf = math.log(f)
    if lf <= pts[0][0]:
        return not pts[0][1]
    if lf >= pts[-1][0]:
        return not pts[-1][1]
    for (a, ra), (b, rb) in zip(pts, pts[1:]):
        if a <= lf <= b:
            return not (ra if lf == a else rb if lf == b else ra and rb)
    return False


def _against_xtalk(res: dict, base: dict) -> Optional[dict]:
    """A crosstalk result against the analyzer's own loopback curve (kept per direction by Check the analyzer): for
    each direction the own figure at each of the device's frequencies (its counted reading, or its bound), whether it is
    a bound (ownBound), the margin, how many counted points lie within THREE_TIMES_DB of an own counted reading (partly the
    analyzer's, or its cabling: analyzers) and how many within THREE_TIMES_DB of an own bound (couldBe: the analyzer read
    nothing over its noise there, so they could be partly its own, no more). channels: per direction at the device's worst
    point, as the window's tile reads them, with ownIsBound. close and same follow only from a counted own reading; set
    against a bound, couldBe says the worst point could be partly the analyzer's."""
    curves = base.get("crosstalkCurve") or {}
    chans, dirs, worst = {}, {}, {}
    for d in ("LR", "RL"):
        x, own = (res.get("directions") or {}).get(d) or {}, curves.get(d)
        if not x or not own or not x.get("f") or not own.get("f"):
            continue
        own_db = list(own.get("db") or [])
        own_vals = [a if a is not None else b for a, b in zip(own_db, own.get("bound") or [])]
        if not own_vals or len(own_vals) != len(own["f"]):
            own_vals = own_db
        if len(own_db) != len(own_vals):
            own_db = list(own_vals)
        owns, above, raw, bound = [], [], [], []
        for f, db, bd in zip(x["f"], x.get("db") or [], x.get("bound") or []):
            # never beyond what was characterised: no own figure outside its curve's span (2 % either side)
            o = _interp_db(float(f), own["f"], own_vals) if covers(own["f"], float(f), vals=own_vals) else None
            dev = db if db is not None else bd
            owns.append(None if o is None else round(o, 1))
            raw.append(None if o is None or dev is None else dev - o)
            above.append(None if raw[-1] is None else shown_margin(raw[-1]))
            bound.append(None if o is None else _own_is_bound(float(f), own["f"], own_db, own_vals))
        # judged on the margin itself, shown to a tenth on its own side of the rule (shown_margin)
        close = [a is not None and db is not None and a < THREE_TIMES_DB for a, db in zip(raw, x.get("db") or [])]
        near = sum(1 for c, b in zip(close, bound) if c and b is False)
        could = sum(1 for c, b in zip(close, bound) if c and b)
        dirs[d] = {"own": owns, "ownBound": bound, "above": above, "aboveRaw": [None if v is None else float(v) for v in raw],
                   "analyzers": near, "couldBe": could,
                   "counted": sum(1 for v in (x.get("db") or []) if v is not None)}
        w = x.get("worst")
        if w and w.get("hz") is not None and w.get("db") is not None and covers(own["f"], float(w["hz"]), vals=own_vals):
            o = _interp_db(float(w["hz"]), own["f"], own_vals)
            if o is not None:
                worst[d] = float(w["db"]) - o
                chans[d] = {"own": round(o, 1), "above": shown_margin(worst[d]), "aboveRaw": float(worst[d]), "alone": None, "hz": w["hz"],
                            "ownIsBound": _own_is_bound(float(w["hz"]), own["f"], own_db, own_vals)}
    if not dirs:
        return None
    parts = []
    for d, v in dirs.items():
        if v["counted"]:
            said = []
            if v["analyzers"] or not v["couldBe"]:
                said.append(f"{v['analyzers']} of {v['counted']} counted points within {THREE_TIMES_DB:.2f} dB of the analyzer's own loopback reading")
            if v["couldBe"]:
                said.append(f"{v['couldBe']}{'' if said else ' of ' + str(v['counted']) + ' counted points'} within {THREE_TIMES_DB:.2f} dB"
                            " of what the analyzer's own loopback could hide there (it read nothing over its noise)")
            parts.append(f"{d[0]}→{d[1]}: " + ", ".join(said))
    least = min((ch["above"] for ch in chans.values()), default=None)
    least_read = min((worst[d] for d, ch in chans.items() if not ch["ownIsBound"]), default=None)
    text = ("Crosstalk against the analyzer's own loopback curve, by the three-times rule. " + "; ".join(parts) + "."
            + (" Points that close to a reading are partly the analyzer's (or its cabling), not the device's." if any(v["analyzers"] for v in dirs.values()) else "")
            + (" Points that close to what it could hide could be partly the analyzer's: how much isn't known." if any(v["couldBe"] for v in dirs.values()) else ""))
    return {"channels": chans, "directions": dirs, "what": "Crosstalk", "unit": "dB", "close": least_read is not None and least_read < THREE_TIMES_DB,
            "same": least_read is not None and least_read < SAME_DB,
            "couldBe": any(ch["ownIsBound"] and worst[d] < THREE_TIMES_DB for d, ch in chans.items()),
            "least": least, "text": text, "at": base.get("at")}


# -- the characterisation for DAC work [design 7.6, 12.1], kept beside the baselines ---------------------------------
# In the same file as the baselines, under a key of its own at the top so that nothing that reads a unit's baselines
# ({unit: {"rate|wiring": baseline}}) meets it: {CHARACTERISATIONS: {unit: {"rate|wiring": figures}}}, keyed by unit,
# rate and wiring as the baselines are. The file's layout is the program's own.
CHARACTERISATIONS = "dacCharacterisations"
BASELINES_FILE = "baselines.json"     # the file Store keeps the baselines in, inside its config folder


def _file_of(path) -> "Path":
    from pathlib import Path
    p = Path(path).expanduser()
    return p / BASELINES_FILE if p.is_dir() else p


def _read_all(store_or_path) -> Dict[str, dict]:
    if hasattr(store_or_path, "baselines") and hasattr(store_or_path, "save_baselines"):
        return store_or_path.baselines()
    import json
    f = _file_of(store_or_path)
    try:
        with open(f, encoding="utf-8") as fh:
            t = json.load(fh)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ValueError(f"the baselines file {f} can't be read: {e}") from None
    return t if isinstance(t, dict) else {}


def _write_all(store_or_path, allb: Dict[str, dict]) -> None:
    if hasattr(store_or_path, "baselines") and hasattr(store_or_path, "save_baselines"):
        store_or_path.save_baselines(allb)
        return
    import json
    from .store import _replace_with      # a temporary file made new (O_EXCL), as the Store's own files are
    f = _file_of(store_or_path)
    f.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(allb, ensure_ascii=False, indent=1)
    _replace_with(f, lambda fh: fh.write(text.encode("utf-8")))


def keep_characterisation(store_or_path, rate, wiring: str, figures: dict, *, unit: str = "") -> None:
    """Keep characterisation figures (app.characterise.run's JSON) for a unit at a capture rate and input wiring,
    beside its baselines. store_or_path: the app's Store (its baselines), or a baselines file or the folder holding
    one. What else the file holds is left as it was."""
    import copy
    allb = _read_all(store_or_path)
    top = allb.get(CHARACTERISATIONS)
    top = top if isinstance(top, dict) else {}
    top.setdefault(unit or "", {})[key(rate, wiring)] = copy.deepcopy(figures)
    allb[CHARACTERISATIONS] = top
    _write_all(store_or_path, allb)


def kept_characterisation(store_or_path, rate, wiring: str, *, unit: str = "") -> Optional[dict]:
    """The characterisation kept for a unit at a capture rate and input wiring, or None."""
    import copy
    top = _read_all(store_or_path).get(CHARACTERISATIONS)
    got = ((top if isinstance(top, dict) else {}).get(unit or "") or {}).get(key(rate, wiring))
    return copy.deepcopy(got) if isinstance(got, dict) else None


def own_for_dac(char, rng, rate, ch: str) -> Optional[float]:
    """The analyzer's own noise for a DAC measurement [design 12.1, 7.5]: the input range's alone, read with the inputs
    shorted, so without the generator's noise that a loopback baseline carries; dBV in 20 Hz to 20 kHz
    [AES17 3.4, 4.3], the figure the three-times rule weighs a DAC's noise against [AES17 5.2.11]. char: the
    characterisation (its JSON or a dac.capture.Characterisation); None when there is none, or that range, capture rate and channel
    weren't measured (never another rate's figure)."""
    if char is None:
        return None
    from dac.capture import Characterisation
    c = char if isinstance(char, Characterisation) else Characterisation.from_json(char)
    return c.own_noise(rng, rate, ch)


def summary(base: Optional[dict]) -> Optional[dict]:
    """The short form the window lists: when, for what, and the headline readings."""
    if not base:
        return None
    f0 = (base.get("floors") or {}).get("0") or {}
    thd = base.get("thd") or {}
    return {"at": base.get("at"), "serial": base.get("serial"), "rate": base.get("rate"), "wiring": base.get("wiring"),
            "project": base.get("project"), "recipeRun": base.get("recipeRun"), "demo": bool(base.get("demo")),
            "noise": {c: (f0.get(c) or {}).get("flat") for c in "LR"},
            "thdn": {c: (thd.get(c) or {}).get("thdn") for c in "LR"},
            "flags": base.get("flags") or [], "marks": base.get("marks"),
            "release": base.get("release"), "settle": base.get("settle"), "relock": base.get("relock"),
            "loopbackDelayFrames": base.get("loopbackDelayFrames"), "inputCornerHz": base.get("inputCornerHz"), "tiltPct": base.get("tiltPct"),
            "outputs": {r: {c: (d.get(c) or {}).get("alone") for c in "LR"} for r, d in (base.get("outputs") or {}).items()} or None,
            "floors": {r: {c: (v.get(c) or {}).get("flat") for c in "LR"} for r, v in (base.get("floors") or {}).items()}}
