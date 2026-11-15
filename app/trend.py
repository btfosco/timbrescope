"""Readings over time: a data logger. The analyzer streams without a break (its tone playing all the while, or
nothing at all), and every so often one block is read: level, THD+N, THD, the frequency of the largest tone, and DC.

For what changes slowly or now and then: a valve amplifier warming up, bias drifting, a level that sags as a supply
heats, an oscillator's frequency settling, a connection that crackles once a minute.

Only the readings are kept, not the audio: an hour is a few thousand numbers. So the band, weighting and window belong
to the run; they can't be changed afterwards as on the other pages.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional

import numpy as np

from qa403 import measure as M
from qa403 import sweep as SW

from . import engine as E
from .settings import WINDOW_KEYS, wiring

KEYS = ("level", "fund", "thdn", "thd", "hz", "dc")
MAX_POINTS = 20000
MAX_HAND = 200                  # readings in one run by hand


def _read(x: np.ndarray, fs: int, f0: Optional[float], lo: float, hi: float, win: str, wt: str) -> Dict[str, float]:
    """One block's readings. f0 None: the largest tone in the band is taken as the fundamental."""
    x = np.asarray(x, dtype=float)
    dc = float(x.mean())
    sp = M.spectrum(x - dc, fs, win)
    band = (sp.f >= lo) & (sp.f <= hi)
    k = int(np.flatnonzero(band)[int(np.argmax(sp.amp[band]))])
    if f0 is not None:
        k0 = int(round(f0 / sp.bin_hz))
        k = max(1, k0 - 2) + int(np.argmax(sp.amp[max(1, k0 - 2):k0 + 3]))
    hz = (k + M._peak_offset(sp.amp, k)) * sp.bin_hz
    r = M.analyse_tone_spectrum(sp, f0 if f0 is not None else float(sp.f[k]), lo, hi, wt, 10)

    def fin(v):
        return float(v) if v is not None and math.isfinite(v) else float("nan")
    # the level: the band through the weighting (as the Noise page reads it), so Listen + A reads A-weighted noise;
    # it was the unweighted band whatever the weighting said, and the run recorded the weighting anyway
    return {"level": fin(E._band_rms(sp, lo, hi, wt)), "fund": fin(r.fundamental_dbv), "thdn": fin(r.thdn_db), "thd": fin(r.thd_db),
            "hz": float(hz), "dc": dc}


def acquire_by_hand(ctx: E.Ctx) -> E.Raw:
    """A sweep stepped by hand: the person at the bench sets something the analyzer can't (a volume control's position,
    a bias current, the next valve of a batch), types what it now is, and one reading is taken; and again, until they
    Continue with nothing typed. The outputs are silent while it waits. What was typed is each reading's place on the
    graph where every entry is a number, and its name otherwise. On Auto the input range is chosen afresh at every step:
    the level may be anything after a turn of a volume control."""
    s, qa = ctx.settings, ctx.qa
    g, w = s["trend"], wiring(s["path"])
    fs, n, chans = qa.sample_rate, int(g["fft"]), w["channels"]
    tone = g["signal"] == "Tone"
    lo, hi = E.band_of(g, fs)
    win, wt = WINDOW_KEYS[g["win"]], E.weighting_of(g, s)
    what = str(g.get("what") or "").strip() or "The setting"
    if ctx.pause is None:
        raise E.MeasureError("Readings by hand need someone at the bench to say when: run it from the window or the API, as a job.")
    f, dbv = (float(g["freq"]), float(g["level"])) if tone else (None, None)
    labels, cols = [], {c + k: [] for c in "LR" for k in KEYS}
    ranges, over, cancelled = [], 0, False
    while len(labels) < MAX_HAND:
        k = len(labels)
        ctx.progress(k, max(k + 1, 2), f"Reading {k + 1}: waiting for {what[0].lower() + what[1:]}")
        try:
            ans = ctx.pause((f"Reading {k + 1}. Set {what[0].lower() + what[1:]}, type what it now is, then Continue for a reading."
                             if k == 0 else f"Reading {k + 1}. Set the next one and type it, then Continue."
                             + (" Continue with nothing typed to finish." if k >= 2 else "")) + " The outputs are off while you do.",
                            {"measurement": "trend", "step": "hand", "note": what, "reading": k + 1})
        except E.Cancelled:
            cancelled = True                         # Stop while it waits: the readings so far are the run
            break
        ans = str(ans or "").strip()
        if not ans:
            if k >= 2:
                break
            raise E.MeasureError("Nothing was typed" + (" for the first reading" if k == 0 else " and there is only one reading")
                                 + ": a run by hand needs at least two, each with what it was set to.")
        if tone:
            if g["range"] == "Auto":
                E._set_range(ctx, E._auto_measure_range(ctx, f, dbv, chans, False))
            else:
                E._set_range(ctx, int(g["range"]))
            rec = E._record_tone(ctx, n, f, dbv, chans, False)
            f_read = getattr(rec, "tone_hz", None) or f
        else:
            rec = E._quiet_range(ctx, g["range"], n)
            f_read = None
        over += bool(rec.overloaded)
        ranges.append(int(qa.input_range))
        for c, x in (("L", rec.left[:n]), ("R", rec.right[:n])):
            r = _read(x, fs, f_read, lo, hi, win, wt)
            for key in KEYS:
                cols[c + key].append(r[key])
        labels.append(ans[:60])
    if len(labels) < 2:
        if cancelled:
            raise E.Cancelled("cancelled")
        raise E.MeasureError("fewer than two readings")
    arrays = {"t": np.arange(len(labels), dtype=np.float64)}
    arrays.update({key: np.asarray(v, dtype=np.float64) for key, v in cols.items()})
    return E.Raw("trend", fs, arrays, {"signal": g["signal"], "f": f, "dbv": dbv, "channels": chans, "fft": n, "every": 0.0,
                                       "duration": float(len(labels)), "input_range": max(ranges), "input_ranges": ranges,
                                       "overloaded": over, "cancelled": cancelled, "band": [lo, hi], "weighting": g["weight"],
                                       "window": g["win"], "out_wiring": w["out"], "in_wiring": w["in"],
                                       "load_ohms": E.load_ohms(s), "hand": {"what": what, "labels": labels,
                                                                             "stopped": cancelled}})


def hand_places(labels: List[str]) -> Optional[List[float]]:
    """Where each reading goes on the graph: the numbers typed (a unit after one is let be: "3 o'clock", "35 mA"), if
    every entry starts with one and no two are the same; None otherwise (they are names: the graph goes by reading)."""
    import re
    xs = []
    for t in labels:
        m = re.match(r"^\s*([-+−]?(?:\d+[.,]?\d*|[.,]\d+))", t)
        if not m:
            return None
        xs.append(float(m.group(1).replace("−", "-").replace(",", ".")))
    return xs if len(set(xs)) == len(xs) else None


def acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["trend"], wiring(s["path"])
    if g.get("by") == "By hand":
        return acquire_by_hand(ctx)
    fs, n, chans = qa.sample_rate, int(g["fft"]), w["channels"]
    tone = g["signal"] == "Tone"
    dur, every = float(g["duration"]), float(g["every"])
    lo, hi = E.band_of(g, fs)
    win, wt = WINDOW_KEYS[g["win"]], E.weighting_of(g, s)
    if dur / max(every, n / fs) > MAX_POINTS:
        raise E.MeasureError(f"that is more than {MAX_POINTS} readings: a longer time between them, or a shorter run")
    f = None
    ctx.progress(0, 1, "Setting the input range")
    if tone:
        # one reading first, to choose the input range: 3 dB to spare over what the tone reads, for what may drift up
        res = SW.level_sweep(qa, [float(g["level"])], float(g["freq"]), n=n, channels=chans,
                             input_range="auto" if g["range"] == "Auto" else int(g["range"]), stop_level_dbv=E.input_limit_dbv(s))
        if not res.steps:
            raise E.MeasureError(res.stopped or "the level is more than the inputs may take")
        st = res.steps[0]
        f = st.freq_hz
        if g["range"] == "Auto":
            E._set_range(ctx, E.auto_range(qa, max(r.level_dbv for r in st.readings.values()) + 3.0))
    else:
        E._quiet_range(ctx, g["range"], n)
    kw = dict(tone_hz=f, tone_dbv=float(g["level"]), channels=chans) if tone else {}
    t, cols = [], {c + k: [] for c in "LR" for k in KEYS}
    over, cancelled, due, t0 = 0, False, 0.0, None
    total = max(1, int(dur / max(every, n / fs)))
    with qa.live(block=n, queue_blocks=4, **kw) as sess:
        while True:
            if ctx.should_stop():
                cancelled = True
                break
            blk = sess.next_block()
            if blk is None:
                break
            if not blk.settled:
                continue
            at = blk.frame_start / fs if blk.segment == 1 else blk.index * n / fs
            if t0 is None:
                t0 = at
            el = at - t0
            if el + 1e-9 < due:
                continue
            due = el + every if every > 0 else el
            t.append(el)
            over += bool(blk.overloaded)
            for c, x in (("L", blk.left), ("R", blk.right)):
                r = _read(x, fs, blk.tone_hz if tone else None, lo, hi, win, wt)
                for k in KEYS:
                    cols[c + k].append(r[k])
            c0 = chans[0]
            ctx.point(dict({"trace": "", "x": E.num(el, 2), "unit": "s"},
                           **{c: dict({"level": E.num(cols[c + "level"][-1], 3)}, **({"thdn": E.num(cols[c + "thdn"][-1], 2)} if tone else {})) for c in chans}))
            ctx.progress(min(len(t), total), total, f"{_clock(el)} of {_clock(dur)} · IN {c0} {cols[c0 + 'level'][-1]:+.2f} dBV"
                         + (f", THD+N {cols[c0 + 'thdn'][-1]:.1f} dB" if tone else ""))
            if el >= dur - 1e-9 or len(t) >= MAX_POINTS:
                break
    if len(t) < 2:
        if cancelled:
            raise E.Cancelled("cancelled")
        raise E.MeasureError("fewer than two readings: a longer run, or a shorter time between them")
    arrays = {"t": np.asarray(t, dtype=np.float64)}
    arrays.update({k: np.asarray(v, dtype=np.float64) for k, v in cols.items()})
    return E.Raw("trend", fs, arrays, {"signal": g["signal"], "f": f, "dbv": float(g["level"]) if tone else None, "channels": chans,
                                       "fft": n, "every": every, "duration": dur, "input_range": qa.input_range,
                                       "overloaded": over, "cancelled": cancelled, "band": [lo, hi], "weighting": g["weight"],
                                       "window": g["win"], "out_wiring": w["out"], "in_wiring": w["in"],
                                       "load_ohms": E.load_ohms(s)})


def _clock(sec: float) -> str:
    sec = int(round(sec))
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


def _stats(t: np.ndarray, v: np.ndarray, dp: int) -> Optional[dict]:
    ok = np.isfinite(v)
    if ok.sum() < 1:
        return None
    x, tt = v[ok], t[ok]
    step = np.abs(np.diff(x)) if len(x) > 1 else np.array([0.0])
    j = int(np.argmax(step)) if len(step) else 0
    return {"first": E.num(x[0], dp), "last": E.num(x[-1], dp), "min": E.num(x.min(), dp), "max": E.num(x.max(), dp),
            "mean": E.num(x.mean(), dp), "span": E.num(x.max() - x.min(), dp), "drift": E.num(x[-1] - x[0], dp),
            "sd": E.num(float(x.std(ddof=1)) if len(x) > 1 else 0.0, dp),
            "minAt": E.num(tt[int(np.argmin(x))], 2), "maxAt": E.num(tt[int(np.argmax(x))], 2),
            "step": E.num(float(step[j]) if len(step) else 0.0, dp), "stepAt": E.num(tt[min(j + 1, len(tt) - 1)], 2)}


DP = {"level": 4, "fund": 4, "thdn": 2, "thd": 2, "hz": 4, "dc": 7}


def analyse(raw: E.Raw, s: dict) -> dict:
    meta, fs = raw.meta, raw.fs
    t = raw.arrays["t"].astype(float)
    played = meta.get("channels") or "LR"
    tone = meta["signal"] == "Tone"
    chans, series = {}, {}
    for c in "LR":
        cols = {k: raw.arrays[c + k].astype(float) for k in KEYS}
        if not tone:                                # nothing played: no distortion to speak of, the level is what there is
            cols["thdn"] = cols["thd"] = np.full(len(t), np.nan)
        series[c] = {k: [None if not math.isfinite(v) else round(float(v), DP[k] + 1) for v in cols[k]] for k in KEYS}
        chans[c] = {k: _stats(t, cols[k], DP[k]) for k in KEYS}
        chans[c]["listening"] = not tone or c not in played
    c0 = played[0]
    lv = chans[c0]["level"]
    # the balance: the right input's level less the left's, reading by reading (a volume control's tracking, a pair's match)
    bal = raw.arrays["Rlevel"].astype(float) - raw.arrays["Llevel"].astype(float)
    balance = [None if not math.isfinite(v) else round(float(v), 4) for v in bal]
    fin = np.isfinite(bal)
    worst = int(np.argmax(np.where(fin, np.abs(bal), -1))) if fin.any() else None
    hand = meta.get("hand")
    if hand:
        return _analyse_by_hand(raw, meta, t, chans, series, balance, worst, played, tone)
    summary = (f"{len(t)} readings over {_clock(float(t[-1]))} · level " + " / ".join(
        f"{chans[c]['level']['drift']:+.3f}" for c in "LR" if chans[c]["level"]) + " dB from first to last"
        + (" · THD+N " + " / ".join(f"{chans[c]['thdn']['min']:.1f} to {chans[c]['thdn']['max']:.1f}" for c in played if chans[c]["thdn"]) + " dB"
           if tone else ""))
    checks = []
    if meta.get("overloaded"):
        checks.append({"level": "bad", "text": f"The input clipped in {meta['overloaded']} reading(s): choose a higher input range."})
    if meta.get("cancelled"):
        checks.append({"level": "warn", "text": f"Stopped early, {_clock(float(t[-1]))} into {_clock(meta['duration'])}: the readings so far are kept."})
    return {"meas": "trend", "fs": fs, "signal": meta["signal"], "freq": E.num(meta.get("f"), 4), "level": meta.get("dbv"),
            "channelsPlayed": played, "inputRange": meta["input_range"], "fft": meta["fft"], "every": meta["every"],
            "duration": E.num(float(t[-1]), 2), "asked": meta["duration"], "points": len(t), "band": meta["band"],
            "weighting": meta["weighting"], "window": meta["window"], "loadOhms": meta.get("load_ohms") or None,
            "channels": chans, "graph": {"t": [round(float(v), 3) for v in t], "L": series["L"], "R": series["R"], "balance": balance},
            "balance": None if worst is None else {"worst": balance[worst], "at": round(float(t[worst]), 3),
                                                   "first": balance[0], "last": balance[-1]},
            "stopped": "cancelled" if meta.get("cancelled") else None, "summary": summary, "checks": checks,
            "levelSpan": lv["span"] if lv else None}


def _analyse_by_hand(raw, meta, t, chans, series, balance, worst, played, tone) -> dict:
    hand = meta["hand"]
    labels = list(hand["labels"])
    places = hand_places(labels)
    x = places if places is not None else [float(i + 1) for i in range(len(labels))]
    rows = []
    for i, lab in enumerate(labels):
        rows.append({"label": lab, "x": x[i], "balance": balance[i],
                     **{c: {k: series[c][k][i] for k in KEYS} for c in "LR"}})
    what = hand["what"]
    summary = (f"{len(labels)} readings by hand against {what[0].lower() + what[1:]}"
               + (f" · balance within {max(abs(b) for b in balance if b is not None):.2f} dB" if any(b is not None for b in balance) and len(played) == 2 else "")
               + (" · THD+N " + " / ".join(f"{chans[c]['thdn']['min']:.1f} to {chans[c]['thdn']['max']:.1f}" for c in played if chans[c]["thdn"]) + " dB" if tone else ""))
    checks = []
    if meta.get("overloaded"):
        checks.append({"level": "bad", "text": f"The input clipped in {meta['overloaded']} reading(s): choose a higher input range."})
    if hand.get("stopped"):
        checks.append({"level": "warn", "text": "Stopped while it waited for the next reading: the readings so far are kept."})
    return {"meas": "trend", "fs": raw.fs, "signal": meta["signal"], "freq": E.num(meta.get("f"), 4), "level": meta.get("dbv"),
            "channelsPlayed": played, "inputRange": meta["input_range"], "inputRanges": meta.get("input_ranges"), "fft": meta["fft"],
            "every": 0.0, "duration": float(len(labels)), "asked": float(len(labels)), "points": len(labels), "band": meta["band"],
            "weighting": meta["weighting"], "window": meta["window"], "loadOhms": meta.get("load_ohms") or None,
            "channels": chans, "hand": {"what": what, "labels": labels, "numeric": places is not None, "rows": rows},
            "graph": {"t": [round(float(v), 6) for v in x], "L": series["L"], "R": series["R"], "balance": balance},
            "balance": None if worst is None else {"worst": balance[worst], "at": labels[worst], "first": balance[0], "last": balance[-1]},
            "stopped": "cancelled" if hand.get("stopped") else None, "summary": summary, "checks": checks,
            "levelSpan": chans[played[0]]["level"]["span"] if chans[played[0]]["level"] else None}
