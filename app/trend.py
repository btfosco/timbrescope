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
    return {"level": fin(r.level_dbv), "fund": fin(r.fundamental_dbv), "thdn": fin(r.thdn_db), "thd": fin(r.thd_db),
            "hz": float(hz), "dc": dc}


def acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["trend"], wiring(s["path"])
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
            "channels": chans, "graph": {"t": [round(float(v), 3) for v in t], "L": series["L"], "R": series["R"]},
            "stopped": "cancelled" if meta.get("cancelled") else None, "summary": summary, "checks": checks,
            "levelSpan": lv["span"] if lv else None}
