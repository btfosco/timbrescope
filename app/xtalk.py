"""Crosstalk against frequency: each output alone steps through the band, and the other channel's input is read at the
same tone: L→R with only the left playing, then R→L. Capacitance between the channels' wiring and a shared power
supply make it rise with frequency, so one reading at 1 kHz (Level & distortion) doesn't tell the whole story.

The victim channel's input should be driven by nothing (its device input shorted or terminated), with both device
outputs loaded as in use. The victim's reading is its tone's lobe power less the noise beside it (as a harmonic is
read), and a reading within 6 dB of that floor is reported as under it, with the floor given: at the analyzer's own
-130 dB that is usually what a loopback reads."""
from __future__ import annotations

import math
from typing import Dict, List, Optional

import numpy as np

from qa403 import measure as M
from qa403 import sweep as SW

from . import engine as E
from .settings import wiring

WINDOW = "hann"
SEEN = 3.0                     # the victim's tone counts 6 dB clear of its floor (its power, the floor off, 3 x the floor)


def _tone(x: np.ndarray, f: float, fs: int):
    """(power, floor power) of the tone at f in x, volts squared: the lobe's power less the noise beside it."""
    sp = M.spectrum(x, fs, WINDOW)
    lobe = M._LOBE[WINDOW]
    k = int(round(f / sp.bin_hz))
    raw = float(sp.pwr[max(k - lobe, 1):k + lobe + 1].sum())
    noise = (2 * lobe + 1) * M._local_noise(sp.pwr, k, lobe) / M._median_factor(sp.averages)
    return max(raw - noise, 0.0), noise


def acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["xtalk"], wiring(s["path"])
    fs, n = qa.sample_rate, int(g["fft"])
    pts = E.distinct_bins(E.step_points({"start": g["start"], "stop": g["stop"], "pts": g["pts"], "spacing": "Log"}, "tvf"), fs, n)
    if not pts:
        raise E.MeasureError("no frequencies between From and To")
    drive, gen, gain = E._drive_and_level(ctx, "xtalk", E.PROBE_HZ, "LR")
    rng = "auto" if g["range"] == "Auto" else int(g["range"])
    arrays, meta_steps = {}, {}
    for k, drv in enumerate("LR"):
        res = SW.frequency_sweep(qa, pts, gen, n=n, channels=drv, input_range=rng, gain_guess_db=gain, dwell_s=float(g["dwell"]),
                                 keep_raw=True, should_stop=ctx.should_stop, stop_level_dbv=E.input_limit_dbv(s),
                                 progress=lambda i, m, v, k=k, drv=drv: ctx.progress(i + k * m, 2 * m, f"{drv} driven: {v:g} Hz"))
        if res.stopped:
            raise E.Cancelled(res.stopped) if res.stopped.startswith("cancelled") else E.MeasureError(res.stopped)
        arrays[drv + "L"] = np.stack([st.raw[0].astype(np.float32) for st in res.steps])
        arrays[drv + "R"] = np.stack([st.raw[1].astype(np.float32) for st in res.steps])
        meta_steps[drv] = [{"f": st.freq_hz, "input_range": st.input_range, "overloaded": st.overloaded} for st in res.steps]
    return E.Raw("xtalk", fs, arrays, {"dbv": gen, "drive": drive, "steps": meta_steps, "load_ohms": E.load_ohms(s),
                                       "out_wiring": w["out"], "in_wiring": w["in"], "channels": "LR"})


def analyse(raw: E.Raw, s: dict) -> dict:
    fs, meta = raw.fs, raw.meta
    out: Dict[str, dict] = {}
    for drv, vic in (("L", "R"), ("R", "L")):
        steps = meta["steps"][drv]
        f, db, floor, levels = [], [], [], []
        for i, st in enumerate(steps):
            pd, _ = _tone(raw.arrays[drv + drv][i].astype(float), st["f"], fs)
            pv, nv = _tone(raw.arrays[drv + vic][i].astype(float), st["f"], fs)
            f.append(E.num(st["f"], 4))
            seen = pv > SEEN * nv and pd > 0
            db.append(E.num(M.db_power(pv / pd), 2) if seen else None)
            floor.append(E.num(M.db_power(nv / pd), 1) if pd > 0 and nv > 0 else None)
            levels.append(E.num(M.db_power(pd), 3) if pd > 0 else None)
        vals = [v for v in db if v is not None]

        def at(hz):
            """Read between the tones either side (log frequency), or the floor there if either is under it."""
            if not f or hz < f[0] / 1.05 or hz > f[-1] * 1.05:
                return None
            j = int(np.searchsorted(f, hz))
            pair = [i for i in (j - 1, j) if 0 <= i < len(f)]
            if any(db[i] is None for i in pair):
                fl = [floor[i] for i in pair if floor[i] is not None]
                return {"hz": hz, "db": None, "floor": max(fl) if fl else None}
            return {"hz": hz, "db": E.num(E._interp(f, [v if v is not None else -999 for v in db], hz), 2), "floor": None}
        worst = int(np.argmax([v if v is not None else -999 for v in db])) if vals else None
        out[drv + vic] = {"f": f, "db": db, "floor": floor, "driven": levels,
                          "at1k": at(1000.0), "at10k": at(10000.0), "at20k": at(20000.0),
                          "worst": None if worst is None else {"hz": f[worst], "db": db[worst]},
                          "floorBest": min((x for x in floor if x is not None), default=None)}
    checks = []
    if any(st["overloaded"] for drv in "LR" for st in meta["steps"][drv]):
        checks.append({"level": "bad", "text": "The input clipped: choose a higher input range."})
    if all(out[d]["worst"] is None for d in ("LR", "RL")):
        checks.append({"level": "ok", "text": "No crosstalk clear of the floor either way: the channels are separated better "
                                              "than the analyzer can read at this level."})

    def fmt(d):
        w = out[d]["worst"]
        return f"under {out[d]['floorBest']:.0f}" if w is None else f"{w['db']:.1f} at {w['hz'] / 1000:.3g} kHz"
    summary = "Crosstalk, worst: L→R " + fmt("LR") + " · R→L " + fmt("RL") + " dB"
    return {"meas": "xtalk", "fs": fs, "level": meta["dbv"], "drive": meta.get("drive"), "loadOhms": meta.get("load_ohms") or None,
            "channelsPlayed": "LR", "directions": out, "summary": summary, "checks": checks,
            "channels": {"L": {"worst": (out["LR"]["worst"] or {}).get("db")}, "R": {"worst": (out["RL"]["worst"] or {}).get("db")}}}
