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
from typing import Dict, Optional

CLOSE_DB = 6.0           # nearer than this to the analyzer's own: the reading is partly the analyzer's
SAME_DB = 1.0            # nearer than this: it can't be told from the analyzer's own
BAND = [20.0, 20000.0]   # the band the baseline's noise is kept in


def key(rate: int, wiring: str) -> str:
    return f"{int(rate)}|{wiring}"


def collect(steps: Dict[str, dict]) -> Optional[dict]:
    """A baseline from the results of the analyzer recipe's steps ({measurement: results}); None when the noise step
    didn't read every range (an older recipe) or the distortion step isn't there."""
    noise, thd = steps.get("noise"), steps.get("thd")
    if not noise or not thd or not noise.get("floorsOwn"):
        return None
    out = {"floors": noise["floorsOwn"], "noiseRange": noise.get("inputRange"),
           "thd": {"level": thd.get("level"), "inputRange": thd.get("inputRange"),
                   **{c: {"thd": ch.get("thd"), "thdn": ch.get("thdn"), "level": ch.get("level")}
                      for c, ch in (thd.get("channels") or {}).items()}}}
    fr, xt = steps.get("fr"), steps.get("xtalk")
    if fr:
        out["response"] = {c: [ch.get("flatMin"), ch.get("flatMax")] for c, ch in (fr.get("channels") or {}).items()}
    if xt:
        out["crosstalk"] = {c: ch.get("worst") if ch.get("worst") is not None else ch.get("under") for c, ch in (xt.get("channels") or {}).items()}
    return out


def _psum(*db: float) -> float:
    return 10 * math.log10(sum(10 ** (x / 10) for x in db))


def _floor(base: dict, rng, c: str, which: str = "flat") -> Optional[float]:
    f = (base.get("floors") or {}).get(str(rng)) if rng is not None else None
    v = ((f or {}).get(c) or {}).get(which)
    return float(v) if v is not None else None


def own_thdn(base: dict, level_dbv: float, rng, c: str) -> Optional[float]:
    """About what the analyzer itself reads for THD+N (dB) with a tone of `level_dbv` on input range `rng`."""
    n = _floor(base, rng, c)
    if n is None or level_dbv is None:
        return None
    d = ((base.get("thd") or {}).get(c) or {}).get("thd")
    return _psum(n - level_dbv, d) if d is not None else n - level_dbv


def against(meas: str, res: dict, base: Optional[dict], ext_db=(0.0, 0.0)) -> Optional[dict]:
    """How a result stands against the analyzer's own: {"channels": {c: {"own", "above", "alone"?}}, "what", "unit",
    "close", "text", "at"}; None where there is nothing to say (no baseline for this rate and wiring, a measurement or a
    band it doesn't cover). ext_db is the gain before IN L, IN R the run's readings were divided by (a divider negative,
    a preamp positive): the analyzer's floor is referred to the device the same way before the two are compared."""
    if not base or not res:
        return None
    chans, what, unit = {}, None, "dB"
    ext = {"L": float((ext_db or (0.0, 0.0))[0] or 0.0), "R": float((ext_db or (0.0, 0.0))[1] or 0.0)}
    if meas == "noise":
        if [float(x) for x in (res.get("band") or [])] != BAND:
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
            alone = 10 * math.log10(10 ** (v / 10) - 10 ** (own / 10)) if SAME_DB <= d < 10 else None
            chans[c] = {"own": round(own, 1), "above": round(d, 1), "alone": None if alone is None else round(alone, 1)}
    elif meas == "thd":
        if [float(x) for x in (res.get("band") or [])] != BAND or res.get("weighting") not in (None, "None"):
            return None
        what = "THD+N"
        for c, ch in (res.get("channels") or {}).items():
            v, lvl = ch.get("thdn"), ch.get("level")
            # the level the analyzer saw: the device's plus the gain before the input
            own = own_thdn(base, lvl + ext.get(c, 0.0) if lvl is not None else None, res.get("inputRange"), c) if v is not None else None
            if own is None:
                continue
            chans[c] = {"own": round(own, 1), "above": round(v - own, 1), "alone": None}
    if not chans:
        return None
    least = min(ch["above"] for ch in chans.values())
    owns = " / ".join(f"{chans[c]['own']:.1f}" for c in sorted(chans))
    about = "about " if meas == "thd" else ""
    on = f"on the {int(res['inputRange']):+d} dBV range" if res.get("inputRange") else "on the 0 dBV range"
    if least < SAME_DB:
        text = (f"{what} here can't be told from the analyzer's own ({about}{owns} {unit} {on}): what is read is the analyzer, "
                "and the device is at least that good.")
    elif least < CLOSE_DB:
        text = (f"{what} is only {least:.1f} dB above the analyzer's own ({about}{owns} {unit} {on}): part of what is read is "
                "the analyzer's." + (" A lower input range, if the signal allows one, leaves more room."
                                     if (res.get("inputRange") or 0) > 0 else ""))
    else:
        text = f"{least:.0f} dB above the analyzer's own ({about}{owns} {unit} {on})."
    return {"channels": chans, "what": what, "unit": unit, "close": least < CLOSE_DB, "same": least < SAME_DB, "least": round(least, 1),
            "text": text, "at": base.get("at")}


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
            "floors": {r: {c: (v.get(c) or {}).get("flat") for c in "LR"} for r, v in (base.get("floors") or {}).items()}}
