"""Compressors, limiters and expanders: the static curve read from a stepped level sweep (Metzler, Audio Measurement
Handbook, on dynamic processors: the output level plotted against the input level, its slope above the threshold
giving the ratio).

The sweep's output (the fundamental alone, dBV) against the generator's level is fitted with two straight lines that
meet at a knee, the knee placed where the fit is best. A device is called linear when one line fits nearly as well
or the two slopes hardly differ. Otherwise:

  compression   the slope above the knee is lower: ratio = slope below / slope above (4 : 1 is 4 dB in for 1 dB out);
                10 : 1 or more is called limiting
  expansion     the slope below the knee is steeper: ratio 1 : (slope below / slope above), a gate at its extreme
  upward compression and upward expansion, the same turned round: quiet sounds brought up, or loud ones pushed further

The knee's input level is the threshold, and the output there is given too. Steps whose THD+N is above -10 dB (more
noise or distortion than tone) or that clipped the input are left out of the fit. The attack and release times come
from the Signal generator's burst with a quieter tone between bursts (app/recovery.py).
"""
from __future__ import annotations

from typing import List, Optional

import numpy as np

MIN_EACH = 3                 # points each side of a knee
KNEE_SLOPES = 0.1            # the two slopes must differ by this much ...
KNEE_FIT = 0.25              # ... and two lines must leave under a quarter of one line's squared error
LIMITING = 10.0              # a ratio of 10 : 1 or more is limiting
RATIO_MAX = 100.0            # past this the slope above is flat to within the readings: "100 : 1 or more"
CLIP_THDN_DB = -40.0         # a bend whose steps above the knee reach 1 % THD+N ...
CLIP_RISE_DB = 20.0          # ... 20 dB or more over the steps below it, is clipping, not a compressor: no ratio is given


def _line(x: np.ndarray, y: np.ndarray):
    s, b = np.polyfit(x, y, 1)
    return float(s), float(b), float(np.sum((y - (s * x + b)) ** 2))


def fit(rows: List[dict], c: str) -> Optional[dict]:
    """The static curve of channel c from a level sweep's steps (each with dbv and c's fundamental): {kind, ratio,
    ratioAtLeast, thresholdIn, thresholdOut, slopeBelow, slopeAbove, fitDb, points}; None with too few usable steps."""
    pts = [(float(st["dbv"]), float(st[c]["fundamental"]), float(st[c]["thdn"])) for st in rows
           if st.get(c) and st[c].get("fundamental") is not None and st[c].get("thdn") is not None and st[c]["thdn"] < -10.0
           and not st.get("overloaded") and st.get("dbv") is not None]
    pts.sort()
    thdn = [p[2] for p in pts]
    if len(pts) < 3:
        return None
    x, y = np.array([p[0] for p in pts]), np.array([p[1] for p in pts])
    s1, b1, e1 = _line(x, y)
    straight = {"kind": "linear", "ratio": round(1.0 / s1, 3) if s1 > 0 else None, "ratioAtLeast": False, "thresholdIn": None,
                "thresholdOut": None, "slopeBelow": round(s1, 4), "slopeAbove": round(s1, 4),
                "fitDb": round(float(np.sqrt(e1 / len(x))), 3), "points": len(x)}
    if len(x) < 2 * MIN_EACH:
        return straight
    best = None
    for k in range(MIN_EACH - 1, len(x) - MIN_EACH + 1):          # the knee's step belongs to both lines
        sa, ba, ea = _line(x[:k + 1], y[:k + 1])
        sb, bb, eb = _line(x[k:], y[k:])
        if best is None or ea + eb < best[0]:
            best = (ea + eb, k, sa, ba, sb, bb)
    e2, k, sa, ba, sb, bb = best
    if abs(sa - sb) < KNEE_SLOPES or e2 > KNEE_FIT * e1:
        return straight
    xk = (bb - ba) / (sa - sb)                                     # where the two lines meet
    if not x[max(k - 1, 0)] <= xk <= x[min(k + 1, len(x) - 1)]:
        xk = float(x[k])
    yk = sa * xk + ba
    out = {"thresholdIn": round(float(xk), 2), "thresholdOut": round(float(yk), 2), "slopeBelow": round(sa, 4),
           "slopeAbove": round(sb, 4), "fitDb": round(float(np.sqrt(e2 / len(x))), 3), "points": len(x), "ratioAtLeast": False}
    below = abs(sa - 1.0) > abs(sb - 1.0)                         # which side of the knee departs from one for one
    hi, lo = (sa, sb) if sa > sb else (sb, sa)
    r = hi / lo if lo > hi / RATIO_MAX else RATIO_MAX             # the steeper slope over the shallower
    if not below and sb < sa:                                     # flatter above: compression, limiting at 10 : 1
        kind = "limiting" if r >= LIMITING else "compression"
    elif below and sa > sb:                                       # steeper below: downward expansion, a gate at its extreme
        kind = "expansion"
    elif below:                                                   # flatter below: quiet sounds brought up
        kind = "upward compression"
    else:                                                         # steeper above
        kind = "upward expansion"
    out.update(kind=kind, ratio=round(r, 3), ratioAtLeast=r >= RATIO_MAX, clipping=False)
    if kind in ("compression", "limiting"):
        # a plain amplifier swept past clipping flattens too, and two lines fit it with a 'ratio' that is only how far
        # past clipping the sweep ran (a tanh stage read 1.42 : 1 at 4 to 11 % THD+N): its steps above the knee distort,
        # a compressor's hardly do. Such a bend is called clipping, and no ratio is read from it.
        above = [d for xx, d in zip(x, thdn) if xx > xk]
        below = [d for xx, d in zip(x, thdn) if xx <= xk]
        if above and below and max(above) >= CLIP_THDN_DB and max(above) - float(np.median(below)) >= CLIP_RISE_DB:
            out.update(clipping=True, thdnAbove=round(max(above), 2))
    # AMH p.100 takes the ratio from the slope above the knee alone (one over it), and a soft knee reads short of its
    # ratio until the sweep is well past it: the slope of the top MIN_EACH steps gives the ratio at the top
    out["ratioAbove"] = round(1.0 / sb, 3) if sb > 1.0 / RATIO_MAX else RATIO_MAX
    st, _, _ = _line(x[-MIN_EACH:], y[-MIN_EACH:])
    out["ratioTop"] = round(1.0 / st, 3) if st > 1.0 / RATIO_MAX else RATIO_MAX
    return out


def text(d: Optional[dict]) -> str:
    """The static curve in words: '4.00 : 1 above -20.0 dBV in'."""
    if not d:
        return "—"
    if d["kind"] == "linear":
        return "linear" + (f", {d['slopeAbove']:.3f} dB out per dB in" if d.get("slopeAbove") is not None else "")
    r = ("≥ " if d.get("ratioAtLeast") else "") + f"{d['ratio']:.2f}"
    at = f"{d['thresholdIn']:+.1f} dBV in ({d['thresholdOut']:+.1f} dBV out)"
    if d.get("clipping"):
        pct = 100 * 10 ** (d["thdnAbove"] / 20)
        return f"flattens above {at}, THD+N reaching {pct:.2g} % there: that reads as clipping, so no ratio is given"
    return {"compression": f"compresses {r} : 1 above {at}", "limiting": f"limits, {r} : 1 above {at}",
            "expansion": f"expands 1 : {r} below {at}", "upward compression": f"compresses {r} : 1 below {at} (upward)",
            "upward expansion": f"expands 1 : {r} above {at} (upward)"}[d["kind"]]
