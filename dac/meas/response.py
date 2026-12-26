"""The procedure of the impulse and step response: dac.response's analysis of the part "irsweep" as readings, traces, a
check and a record.

The step figures and the frequency of the ring are read as Frequency response reads them (qa403.response.ir_views). A
ringing time no longer than this measurement gives a perfect wire is the measurement's own, and is given as a bound.
Where the recording is not whole between its marks, nothing is read from it: every reading is a dash that says what was
found."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import response as _R
from dac import text as _W
from dac.model import MeasInput, PathCheck, Reading, Result, Series, _plain, dash

PART = "irsweep"
RECORD = "response"                       # the key of the run's record that holds this measurement's figures
VIEW_ENVELOPE, VIEW_EVEN, VIEW_IMPULSE, VIEW_STEP = "envelope", "envelopeLinear", "impulseResponse", "stepResponse"

STEP_KEYS = (("stepOvershootPct", "Overshoot", "%"), ("stepRiseUs", "Rise time (10 to 90 %)", "µs"),
             ("stepSagPct", "Sag", "%"), ("ringKhz", "Ringing frequency", "kHz"))
NO_STEP = "the step does not rise to one settled level"
NO_RING = "no ringing seen on the step"
NOT_LEVELLED = "the step has no level to sag from"
LONGER = "longer than the window"
BELOW = "below the floor"
NOT_WHOLE = "the recording is not whole: {what}"
WHOLE_WORDS = ("The two marks are {apart} apart by the DAC's clock and nothing between them was lost, played twice or "
               "silent (to half a frame).")
CHECK = "continuity"


def _level(v: float) -> str:
    return f"{float(v):g}"


def level_words(v: float) -> str:
    return f"{_level(v).replace('-', '−')} dB"


def before_key(level: float) -> str:
    return f"ringBefore:{_level(level)}"


def after_key(level: float) -> str:
    return f"ringAfter:{_level(level)}"


def _read(part: Any, levels: Sequence[float]) -> _R.Response:
    """The part's response, worked out once for each list of levels while the part is held."""
    held = getattr(part, "_response", None)
    key = tuple(levels)
    if held is not None and held[0] == key:
        return held[1]
    cap = part.capture
    chans = [c for c in ("L", "R") if c in part.spec.channels]
    got = _R.analyse(cap.left, cap.right, int(cap.fs), part.sent.layout, float(cap.meta.get("playedFrom") or 0.0),
                     levels, channels=chans)
    part._response = (key, got)
    return got


def _times(ch: str, t: _R.Times) -> List[Reading]:
    lv = level_words(t.level_db)
    out = []
    for key, label, v, why, own, own_s, tol in (
            (before_key(t.level_db), f"Before the peak, to {lv}", t.before_s, t.before_why, t.before_own, t.own_before_s,
             t.before_tol_s),
            (after_key(t.level_db), f"After the peak, to {lv}", t.after_s, t.after_why, t.after_own, t.own_after_s,
             t.after_tol_s)):
        over = f"{lv} is {_W.num(abs(t.over_floor_db), 'dB')} {'over' if t.over_floor_db > 0 else 'under'} the floor"
        if v is None:
            out.append(dash(key, label, "ms", BELOW if why == _R.BELOW_FLOOR else LONGER, channel=ch, notes=[over]))
            continue
        notes = [over, f"within {_W.num(1000.0 * tol, 'ms', n=2)} from run to run"]
        if own:
            notes.append(f"a perfect wire reads {_W.num(1000.0 * own_s, 'ms')} here")
        if key.startswith("ringBefore") and t.before_echo:
            notes.append("ends against the copy a harmonic leaves")
        out.append(Reading(key=key, label=label, value=1000.0 * max(v, own_s if own else 0.0), unit="ms", channel=ch,
                           bound="<" if own else None, notes=notes))
    return out


def _step(ch: str, step: Dict[str, Any], own: Dict[str, Any]) -> List[Reading]:
    why = {"stepOvershootPct": NO_STEP, "stepRiseUs": NO_STEP, "stepSagPct": NOT_LEVELLED,
           "ringKhz": NO_RING if step.get("stepOvershootPct") is not None else NO_STEP}
    out = []
    for key, label, unit in STEP_KEYS:
        v = step.get(key)
        if v is None:
            out.append(dash(key, label, unit, why[key], channel=ch))
            continue
        w = own.get(key)
        out.append(Reading(key=key, label=label, value=float(v), unit=unit, channel=ch,
                           notes=[] if w is None or key == "stepSagPct" else
                           [f"a perfect wire reads {_W.num(w, unit)} here"]))
    return out


def _lists(xy: Tuple[np.ndarray, np.ndarray]) -> Tuple[List[float], List[float]]:
    return ([float(f"{1000.0 * v:.6g}") for v in xy[0]], [round(float(v), 2) for v in xy[1]])


def _series(ch: str, c: _R.Channel, window_ms: float) -> List[Series]:
    out = []
    for view, xy, log in ((VIEW_ENVELOPE, c.trace, True), (VIEW_EVEN, c.trace_even, False)):
        x, y = _lists(xy)
        at = dict(view=view, x_unit="ms", y_unit="dB", channel=ch, log_x=log)
        out.append(Series(key=f"{view}:{ch}", label=f"Envelope, {ch}", x=x, y=y, **at))
        out.append(Series(key=f"{view}Floor:{ch}", label=f"Noise floor, {ch}", x=[-window_ms, window_ms],
                          y=[round(c.floor_db, 2)] * 2, role="reference", **at))
        seen = [e for e in c.echoes if e["atMs"] <= window_ms]
        if seen:
            out.append(Series(key=f"{view}Echoes:{ch}", label=f"Harmonic echoes, {ch}", x=[-float(e["atMs"]) for e in seen],
                              y=[float(e["levelDb"]) for e in seen], kind="points", role="reference", **at))
    n = len(c.views["h"])
    x = [float(f"{c.views['t0Ms'] + i * c.views['dtMs']:.6g}") for i in range(n)]
    for view, k, name in ((VIEW_IMPULSE, "h", "Impulse"), (VIEW_STEP, "step", "Step")):
        out.append(Series(key=f"{view}:{ch}", label=f"{name}, {ch}", view=view, x=x,
                          y=[None if v is None else round(100.0 * v, 3) for v in c.views[k]], x_unit="ms", y_unit="%",
                          channel=ch))
    return out


def _channel_json(c: _R.Channel) -> Dict[str, Any]:
    r = _R._r
    return {**{k: c.step.get(k) for k, _, _ in STEP_KEYS}, "peakV": float(f"{c.peak_v:.6g}"), "inverted": bool(c.inverted),
            "delayUs": r(1e6 * c.peak_s, 3),
            "floorDb": r(c.floor_db, 1), "noiseDb": r(c.noise_db, 1), "loweredDb": r(c.lowered_db, 1),
            "times": [t.to_json() for t in c.times], "echoes": [dict(e) for e in c.echoes],
            "coupling": {"cornerHz": r(c.low["cornerHz"], 3), "plain": bool(c.low["plain"])}}


def _check(got: _R.Response) -> PathCheck:
    m = got.marks
    figs = {"marks": _plain(m.to_json()) if m is not None else None, "kinds": list(got.kinds)}
    row = [_W.num(m.apart_s, "s", n=5), _W.num(m.slip_frames, "frames", n=2, signed=True) if m.slip else "none"] if m else []
    rows = {"head": ["Between the marks", "Lost or repeated", "Silent or broken"],
            "rows": [row + [got.broken if "dropout" in got.kinds else "not looked for" if m.slip else "none"]] if m else []}
    ev = {"family": "continuity", "name": "Stream continuity", "part": PART, "stimulus": None, "channels": ["L", "R"],
          "rows": rows}
    if got.broken:
        return PathCheck(CHECK, "failed", f"{got.broken[:1].upper() + got.broken[1:]}: no response is read from this "
                                          "recording.", figs, evidence=ev).why("slip" if "slip" in got.kinds else "flagged")
    return PathCheck(CHECK, "confirmed", WHOLE_WORDS.format(apart=_W.num(m.apart_s, "s", n=5)), figs, evidence=ev)


def _summary(res: Result) -> str:
    r = res.reading("stepOvershootPct")
    return f"Overshoot: {_W.num(r.value, '%')} ({r.channel})." if r is not None and not r.is_dash else "Impulse and step response."


def impulse_step(inp: MeasInput) -> Result:
    """The step figures, the ringing times at each level asked, before and after the peak, the floor under them and the
    harmonics' echoes, on each channel. Refused by its marks (dac.clock.marks) where one was not heard."""
    res = Result(procedure="response.impulse_step")
    levels = _R.levels_of(((inp.settings or {}).get("impulse") or {}).get("levels"))
    part = inp.part(PART)
    got = _read(part, levels)
    lay = got.layout
    res.checks.append(_check(got))
    chans = [c for c in ("L", "R") if c in part.spec.channels]
    for ch in chans:
        c = got.channels.get(ch)
        if c is None:
            why = NOT_WHOLE.format(what=got.broken) if got.broken else "no signal on this input"
            res.readings += [dash(k, lab, u, why, channel=ch) for k, lab, u in STEP_KEYS]
            for lv in levels:
                w = level_words(lv)
                res.readings += [dash(before_key(lv), f"Before the peak, to {w}", "ms", why, channel=ch),
                                 dash(after_key(lv), f"After the peak, to {w}", "ms", why, channel=ch)]
            res.readings.append(dash("envelopeFloor", "Noise floor", "dB", why, channel=ch))
            continue
        res.readings += _step(ch, c.step, got.own_step)
        for t in c.times:
            res.readings += _times(ch, t)
        res.readings.append(Reading(key="envelopeFloor", label="Noise floor", value=c.floor_db, unit="dB", channel=ch,
                                    notes=[f"lowered {_W.num(c.lowered_db, 'dB')} by averaging {len(lay.sweeps)} sweeps"]
                                    if len(lay.sweeps) > 1 else ["one sweep: nothing averaged"]))
        res.series += _series(ch, c, 1000.0 * lay.window_s)
    res.record = {RECORD: {
        "layout": lay.to_json(), "windowMs": 1000.0 * lay.window_s, "levelsDb": list(levels), "sweeps": len(lay.sweeps),
        "bandHz": {"from": lay.f1, "fullTo": got.band_hz[1], "zeroFrom": got.band_hz[2]},
        "whole": not got.broken, "found": got.broken or None,
        "marks": _plain(got.marks.to_json()) if got.marks is not None else None,
        "own": {k: got.own_step.get(k) for k in ("stepRiseUs", "stepOvershootPct", "ringKhz")},
        "channels": {ch: _channel_json(c) for ch, c in got.channels.items()}}}
    res.summary = _summary(res)
    return res
