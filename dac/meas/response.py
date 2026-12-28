"""The procedure of the impulse and step response: dac.response's analysis of the part "irsweep" as readings, traces, a
check and a record.

A ringing time that is not clearly longer than this measurement gives a perfect wire is the measurement's own, and is given
as a bound; one that would end where a harmonic's copy of the response falls is a dash that says so. Each channel is read on its own. Where
a channel's recording is not whole, or its marks were not found, nothing is read from it: every reading is a dash that
says what was found. Nothing is read either from a recording on which the analyzer's input was overloaded, or of which a
part may be missing (Recording.losses): the figures of either would look like the DAC's."""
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
NO_STEP = "the step does not settle in the window"
NO_RING = "no ringing seen"
STEP_COPY = "cannot tell: distortion of order {order} falls where the step is read"
NO_COUPLING = "the low end is no plain high-pass, so its sag is not known"
LONGER = "longer than the window"
BELOW = "below the floor"
NOT_WHOLE = "the recording is not whole: {what}"
MAY_NOT_BE_WHOLE = "the recording may not be whole: {what}"
NO_SIGNAL = "no signal on this input"
NO_MARK = "the {which} mark of the test file was not found"
NOISY_MARK = "the {which} mark of the test file is too close to the noise to be timed"
OVERLOADED = "the analyzer's input was overloaded on this capture"
MISSING = "part of a recording may be missing"
MARKS = {"start": "start", "end": "end"}
WHOLE_WORDS = ("Every sweep arrived when the two marks, {apart} apart, say it should, to {within} of a sample, and holds no "
               "break.")
UNSURE_WORDS = ("The timing of this recording is good to {within} samples of the file only, so a smaller loss between the marks "
                "would not be seen. The figures are given. A higher DAC peak level or a longer sweep times it closer.")
ENDS_WORDS = ("The response ends at {at}, below the {top} that the {which} reaches. In one sweep, a filter that ends there and a "
              "mute look the same. Two or more sweeps tell them apart (Sweep averages).")
GIVEN = " The figures are given."
BROKEN_WORDS = "{what}: no response is read from {which}."
STEP_WORDS = "{what}. The recording does not show which, so no response is read from {which}."
FLOOR_ONE = "measured in the silences: noise that appears only while the sweep plays is not in it; two or more sweeps measure that too"
FLOOR_MORE = "the higher of the noise in the silences and the noise that differs from sweep to sweep"
MARK_WORDS = ("The {which} mark of the test file was not found in the recording, so no response is read. Play the whole file, "
              "from its beginning to its end, with nothing else playing and at a volume that the analyzer hears.")
NOISY_WORDS = ("The {which} mark of the test file is too close to the noise of the recording to be timed, so no response is read. A "
               "higher DAC peak level raises it.")
SILENT_WORDS = "No signal was heard on either input, so no response is read."
OVERLOADED_WORDS = "The analyzer's input was overloaded on this capture, so no response is read from it."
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


def _why(why: str, order: Optional[int]) -> str:
    return why if order or why == _R.OWN_LONGER else BELOW if why == _R.BELOW_FLOOR else LONGER


def _times(ch: str, t: _R.Times) -> List[Reading]:
    lv = level_words(t.level_db)
    out = []
    for key, label, side in ((before_key(t.level_db), f"Before the peak, to {lv}", "before"),
                             (after_key(t.level_db), f"After the peak, to {lv}", "after")):
        v, why, order, most, own_s, less, more = (getattr(t, k) for k in (
            f"{side}_s", f"{side}_why", f"{side}_order", f"{side}_most_s", f"own_{side}_s", f"{side}_less_s", f"{side}_more_s"))
        over = f"{lv} is {_W.num(abs(t.over_floor_db), 'dB')} {'over' if t.over_floor_db > 0 else 'under'} the floor"
        if why == _R.OWN_LIMIT:
            # (not clearly longer than a perfect wire's: at most this, and it may be the measurement's alone)
            out.append(Reading(key=key, label=label, value=1000.0 * most, unit="ms", channel=ch, bound="<",
                               notes=[over, f"a perfect wire reads {_W.num(1000.0 * own_s, 'ms')} here"]))
            continue
        if v is None:
            out.append(dash(key, label, "ms", _why(why, order), channel=ch, notes=[over]))
            continue
        notes = [over, f"another run may read {_W.num(1000.0 * less, 'ms', n=2)} less to {_W.num(1000.0 * more, 'ms', n=2)} more"]
        out.append(Reading(key=key, label=label, value=1000.0 * v, unit="ms", channel=ch, notes=notes))
    return out


def _step_why(c: _R.Channel) -> Dict[str, Tuple[str, str]]:
    """Why each of the step's figures that is not there is not: (words, the code a script reads)."""
    settles = c.step.get("stepOvershootPct") is not None
    copy = (STEP_COPY.format(order=c.step_order), _R.CODE_COPY) if c.step_order else None
    unsettled = copy or (NO_STEP, "notSettled")
    why = {"stepOvershootPct": unsettled, "stepRiseUs": unsettled,
           "stepSagPct": copy or ((NO_COUPLING, "noHighPass") if settles else unsettled), "ringKhz": (NO_RING, "noRinging")}
    return {k: w for k, w in why.items() if c.step.get(k) is None}


def _step(ch: str, c: _R.Channel, own: Dict[str, Any]) -> List[Reading]:
    step, tol = c.step, c.step_tol
    why = _step_why(c)
    out = []
    for key, label, unit in STEP_KEYS:
        v = step.get(key)
        if v is None:
            out.append(dash(key, label, unit, why[key][0], channel=ch))
            continue
        w = own.get(key)
        notes = [f"another run may read {_W.num(tol[key], unit, n=2)} less or more"] if tol.get(key) else []
        if w is not None and key != "stepSagPct":
            notes.append(f"a perfect wire reads {_W.num(w, unit)} here")
        out.append(Reading(key=key, label=label, value=float(v), unit=unit, channel=ch, notes=notes))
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
        for e in c.echoes:
            if not e["inWindow"]:
                continue
            # (the stretch each takes up, along the floor: what stands over it there is distortion or ringing, and one
            # sweep cannot tell which)
            sign = 1.0 if e["side"] == "after" else -1.0
            ends = sorted(sign * min(window_ms, float(e[k])) for k in ("fromMs", "toMs"))
            out.append(Series(key=f"{view}Echo{e['order']}:{ch}", label=f"H{e['order']} echo, {ch}", x=ends,
                              y=[round(c.floor_db, 2)] * 2, role="reference", **at))
    n = len(c.views["h"])
    x = [float(f"{c.views['t0Ms'] + i * c.views['dtMs']:.6g}") for i in range(n)]
    for view, k, name in ((VIEW_IMPULSE, "h", "Impulse"), (VIEW_STEP, "step", "Step")):
        out.append(Series(key=f"{view}:{ch}", label=f"{name}, {ch}", view=view, x=x,
                          y=[None if v is None else round(100.0 * v, 3) for v in c.views[k]], x_unit="ms", y_unit="%",
                          channel=ch))
    return out


def _channel_json(c: _R.Channel) -> Dict[str, Any]:
    r = _R._r
    why = _step_why(c)
    return {**{k: c.step.get(k) for k, _, _ in STEP_KEYS}, "stepCode": {k: why[k][1] if k in why else None for k, _, _ in STEP_KEYS},
            "stepOrder": c.step_order, "stepTolerance": {k: c.step_tol.get(k) for k, _, _ in STEP_KEYS},
            "stepSettled": dict(c.settled), "peakV": float(f"{c.peak_v:.6g}"), "inverted": bool(c.inverted),
            "delayUs": r(1e6 * c.peak_s, 3), "heardS": r(c.heard_s, 6),
            "floorDb": r(c.floor_db, 1), "floorSilencesDb": r(c.floor_silences_db, 1),
            "floorSweepsDb": r(c.floor_sweeps_db, 1), "clearDb": r(c.clear_db, 1), "noiseDb": r(c.noise_db, 1), "loweredDb": r(c.lowered_db, 1),
            "times": [t.to_json() for t in c.times], "echoes": [dict(e) for e in c.echoes],
            "coupling": {"cornerHz": r(c.low["cornerHz"], 3), "plain": bool(c.low["plain"])}, "weakBins": int(c.weak_bins)}


def _within(v: _R.Verdict, rate: int) -> float:
    """What a loss in one of the silences would have to come to for this recording's timing to show it, in the file's
    samples."""
    return max((_R.told_from(x["sigmaUs"]) for x in v.timing.get("silences") or []), default=0.0) * 1e-6 * rate


def _marks_json(v: _R.Verdict, rate: int) -> Optional[Dict[str, Any]]:
    """What the marks and the sweeps of a channel's recording gave of the DAC's clock."""
    m = v.marks
    if m is None:
        return None
    r = _R._r
    clock = m.base_clock()
    out = {"ppm": r(clock.ppm, 4), "startPpm": r(1e6 * (m.start.ratio - 1.0), 4), "endPpm": r(1e6 * (m.end.ratio - 1.0), 4),
           "apartS": r(m.apart_s, 6), "offFrames": r(-m.off_s * rate, 4), "offSigmaFrames": r(m.off_sigma_s * rate, 5),
           "rmsV": [float(f"{x.rms_v:.5g}") for x in (m.start, m.end)]}
    if v.timing:
        out.update(wanderPpm=v.timing["walkPpm"], ppmSigma=float(f"{v.timing['ratioSigmaPpm']:.2g}"),
                   silences=[{"offFrames": r(1e-6 * x["offUs"] * rate, 4), "sigmaFrames": float(f"{1e-6 * x['sigmaUs'] * rate:.2g}"),
                              "said": x["said"]} for x in v.timing["silences"]])
    return out


def _check(got: _R.Response, chans: Sequence[str]) -> PathCheck:
    rate = got.layout.rate
    vs = {c: got.verdicts[c] for c in chans if c in got.verdicts}
    figs = {"channels": {c: {"kind": v.kind, "found": v.words or None, "marks": _marks_json(v, rate)} for c, v in vs.items()}}
    rows = []
    for c, v in vs.items():
        m = v.marks
        lost = v.words if v.kind in (_R.SLIP, _R.STEP) else "none" if v.kind in (_R.WHOLE, _R.DROPOUT) else "not looked for"
        silent = v.words if v.kind == _R.DROPOUT else "none" if v.kind == _R.WHOLE else "not looked for"
        rows.append([c, _W.num(m.apart_s, "s", n=5) if m is not None else "not found", lost, silent])
    ev = {"family": "continuity", "name": "Stream continuity", "part": PART, "stimulus": None, "channels": list(chans),
          "rows": {"head": ["Channel", "Between the marks", "Lost or repeated", "Silent or broken"], "rows": rows}}

    def pc(word: str, words: str, reason: Optional[str] = None) -> PathCheck:
        return PathCheck(CHECK, word, words, figs, evidence=ev).why(reason)
    bad = [(c, v) for c, v in vs.items() if v.kind in _R.NOT_WHOLE]
    if bad:
        words = list(dict.fromkeys(v.words for _, v in bad))
        which = "this recording" if not got.channels else " and ".join({"L": "the left", "R": "the right"}[c] for c, _ in bad) + " channel"
        said = "; ".join(words)
        step = all(v.kind == _R.STEP for _, v in bad)
        return pc("failed", (STEP_WORDS if step else BROKEN_WORDS).format(what=said[:1].upper() + said[1:], which=which),
                  "timing-step" if step else "slip" if any(v.kind == _R.SLIP for _, v in bad) else "flagged")
    if not got.channels:
        near = next((v for v in vs.values() if v.kind == _R.NOISY_MARK), None)
        if near is not None:
            return pc("cannot tell", NOISY_WORDS.format(which=MARKS.get(near.mark, "start")), "mark-noisy")
        lost = next((v for v in vs.values() if v.kind == _R.NO_MARK), None)
        # (an input with nothing on it holds no mark either: where all are so, nothing was heard)
        return (pc("cannot tell", MARK_WORDS.format(which=MARKS.get(lost.mark, "start")), "mark-missing") if lost is not None
                else pc("cannot tell", SILENT_WORDS, "no-tone-found"))
    heard = [vs[c] for c in got.channels]
    most = max(_within(v, rate) for v in heard)
    short = [v.ends_hz for v in heard if v.ends_hz]
    if short:
        top, half = got.band_hz[1], 0.5 * rate
        return pc("cannot tell", ENDS_WORDS.format(at=_W.num(min(short) / 1000.0, "kHz"), top=_W.num(min(top, half) / 1000.0, "kHz"),
                                                   which="file" if top >= half else "recording")
                  + (" " + UNSURE_WORDS.format(within=_W.num(most, "", n=2).strip()) if any(v.unsure for v in heard) else GIVEN),
                  "ends-early")
    if any(v.unsure for v in heard):
        return pc("cannot tell", UNSURE_WORDS.format(within=_W.num(most, "", n=2).strip()), "timing-coarse")
    return pc("confirmed", WHOLE_WORDS.format(apart=_W.num(heard[0].marks.apart_s, "s", n=5),
                                              within=_W.num(max(most, 0.001), "", n=1).strip()))


def _summary(res: Result) -> str:
    r = res.reading("stepOvershootPct")
    return f"Overshoot: {_W.num(r.value, '%')} ({r.channel})." if r is not None and not r.is_dash else "Impulse and step response."


def _nothing(res: Result, chans: Sequence[str], levels: Sequence[float], why: str) -> None:
    """Every reading of `chans` as a dash with its reason."""
    for ch in chans:
        res.readings += [dash(k, lab, u, why, channel=ch) for k, lab, u in STEP_KEYS]
        for lv in levels:
            w = level_words(lv)
            res.readings += [dash(before_key(lv), f"Before the peak, to {w}", "ms", why, channel=ch),
                             dash(after_key(lv), f"After the peak, to {w}", "ms", why, channel=ch)]
        res.readings.append(dash("envelopeFloor", "Noise floor", "dB", why, channel=ch))


def _not_read(cap: Any) -> Tuple[str, Optional[PathCheck]]:
    """Why a recording is not read at all, and the check that says so: its input was overloaded, or part of it may be
    missing."""
    from dac import pathcheck as _PCK
    if cap.overloaded:
        return OVERLOADED, PathCheck(CHECK, "cannot tell", OVERLOADED_WORDS, {}).why("overloaded")
    if (cap.meta or {}).get("losses"):
        return MISSING, _PCK.lost_check(PathCheck(CHECK, "not shown", "No response is read from it.", {}), [PART])
    return "", None


def _channel_why(v: Optional[_R.Verdict]) -> str:
    if v is None or v.kind == _R.NO_SIGNAL:
        return NO_SIGNAL
    if v.kind in (_R.NO_MARK, _R.NOISY_MARK):
        return (NO_MARK if v.kind == _R.NO_MARK else NOISY_MARK).format(which=MARKS.get(v.mark, "start"))
    return (MAY_NOT_BE_WHOLE if v.kind == _R.STEP else NOT_WHOLE).format(what=v.words)


def impulse_step(inp: MeasInput) -> Result:
    """The step figures, the ringing times at each level asked, before and after the peak, the floor under them and the
    harmonics' echoes, on each channel."""
    res = Result(procedure="response.impulse_step")
    levels = _R.levels_of(((inp.settings or {}).get("impulse") or {}).get("levels"))
    part = inp.part(PART)
    lay = part.sent.layout
    chans = [c for c in ("L", "R") if c in part.spec.channels]
    base = {"layout": lay.to_json(), "windowMs": 1000.0 * lay.window_s, "levelsDb": list(levels), "sweeps": len(lay.sweeps),
            "direction": lay.direction, "secondEchoMs": round(1000.0 * lay.echo_s(2), 1)}
    why, check = _not_read(part.capture)
    if why:
        res.checks.append(check)
        _nothing(res, chans, levels, why)
        res.record = {RECORD: dict(base, bandHz=None, whole=False, found=why, marks=None, own=None, channels={})}
        res.summary = _summary(res)
        return res
    got = _read(part, levels)
    res.checks.append(_check(got, chans))
    for ch in chans:
        c = got.channels.get(ch)
        if c is None:
            _nothing(res, [ch], levels, _channel_why(got.verdicts.get(ch)))
            continue
        res.readings += _step(ch, c, got.own_step)
        for t in c.times:
            res.readings += _times(ch, t)
        res.readings.append(Reading(key="envelopeFloor", label="Noise floor", value=c.floor_db, unit="dB", channel=ch,
                                    notes=[FLOOR_MORE, f"averaging {len(lay.sweeps)} sweeps lowered the noise in the silences by "
                                                       f"{_W.num(c.lowered_db, 'dB')}"] if len(lay.sweeps) > 1 else [FLOOR_ONE]))
        res.series += _series(ch, c, 1000.0 * lay.window_s)
    timed = got.timed
    found = "; ".join(dict.fromkeys(_channel_why(v) for v in got.verdicts.values() if v.kind != _R.WHOLE))
    res.record = {RECORD: dict(
        base, bandHz={"from": _R.LOW_FROM * lay.f1, "fullTo": got.band_hz[1], "zeroFrom": got.band_hz[2]},
        whole=bool(got.channels) and all(got.verdicts[c].kind == _R.WHOLE for c in got.channels) and not any(
            v.kind in _R.NOT_WHOLE for v in got.verdicts.values()),
        found=found or None, marks=_marks_json(timed, lay.rate) if timed is not None else None,
        own={k: _R._r(got.own_step.get(k), 3) for k in ("stepRiseUs", "stepOvershootPct")},
        channels={ch: _channel_json(c) for ch, c in got.channels.items()})}
    res.summary = _summary(res)
    return res
