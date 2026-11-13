"""Crosstalk against frequency: each output alone steps through the band, and the other channel's input is read at the
same tone: L→R with only the left playing, then R→L. Capacitance between the channels' wiring and a shared power
supply make it rise with frequency, so one reading at 1 kHz (Level & distortion) doesn't tell the whole story.

The victim channel's input should be driven by nothing (its device input shorted or terminated), with both device
outputs loaded as in use. The victim's reading is its tone's lobe power less the noise beside it (as a harmonic is
read), and a reading within 6 dB of that floor is reported as under it, with the floor given: at the analyzer's own
-130 dB that is usually what a loopback reads."""
from __future__ import annotations

import dataclasses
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


SWEEP_PER_OCTAVE = 6           # the log sweep method reads this many bands to the octave
SWEEP_GATE = (0.010, 0.040)    # and only what arrives from 10 ms before the sweep to 40 ms after it: most noise stays out
SWEEP_REST_S = 1.0             # silence before each sweep, for an input just driven to settle (see acquire_sweep, settled)


def acquire_sweep(ctx: E.Ctx) -> E.Raw:
    """One log sweep on each output alone, both inputs recorded."""
    s, qa = ctx.settings, ctx.qa
    g, w = s["xtalk"], wiring(s["path"])
    fs, n = qa.sample_rate, int(g["len"])
    f1, f2 = float(g["start"]), min(float(g["stop"]), fs * 0.49)
    if not f1 < f2:
        raise E.MeasureError("From must be below To")
    drive, gen, gain = E._drive_and_level(ctx, "xtalk", E.PROBE_HZ, "LR")
    full, block = E.signals.log_sweep(f1, f2, gen, fs, n)
    rng = E._range_for(qa, g["range"], gen + gain)
    arrays, over = {"stim": block.astype(np.float32)}, False
    while True:
        E._set_range(ctx, rng)
        for k, drv in enumerate("LR"):
            ctx.check()
            ctx.progress(k, 2, f"{drv} driven: sweeping")
            # The input that listens may have been driven a moment ago (by the sweep before this one, or by whatever ran
            # before this measurement), and a signal's onset through the analyzer's 0.4 Hz input coupling leaves a
            # decaying step that takes seconds to go: on the bench it read as crosstalk of -83 dB at 31 Hz, R to L, where
            # tone by tone reads -123 dB. So each sweep has SWEEP_REST_S of silence played ahead of it, and what is left
            # of the settling is fitted and taken out of the recording before it is read (settled).
            pre = int(math.ceil(SWEEP_REST_S * fs / 2048)) * 2048
            x = np.concatenate([np.zeros(pre), full]) if pre else full
            rec = qa.record_waveform(n + pre, left=x if drv == "L" else None, right=x if drv == "R" else None)
            if pre:
                rec = dataclasses.replace(rec, left=rec.left[pre:], right=rec.right[pre:])
            arrays[drv + "L"], arrays[drv + "R"] = rec.left.astype(np.float32), rec.right.astype(np.float32)
            over = rec.overloaded
            if over:
                break
        if not (over and g["range"] == "Auto" and rng < SW.P.INPUT_RANGES_DBV[-1]):
            break
        rng = SW.P.INPUT_RANGES_DBV[SW.P.INPUT_RANGES_DBV.index(rng) + 1]
    return E.Raw("xtalk", fs, arrays, {"method": "Sweep", "dbv": gen, "drive": drive, "f1": f1, "f2": f2, "input_range": qa.input_range,
                                       "overloaded": over, "load_ohms": E.load_ohms(s), "out_wiring": w["out"],
                                       "in_wiring": w["in"], "channels": "LR"})


SETTLING_TAUS = (0.2, 0.35, 0.5, 0.7, 1.0, 1.5, 3.0)          # seconds: the slow decays taken out of a recording by settled()


def settled(y: np.ndarray, fs: int) -> np.ndarray:
    """y less whatever in it is only an input settling: its mean, a drift, and decaying steps with time constants from
    0.2 to 3 s, fitted together by least squares. A stream starting or stopping, a range relay, the signal before:
    each leaves a few millivolts' step at an input, and through the 4.7 uF coupling it dies away over seconds. That is
    30 dB or more above the crosstalk being looked for, and at the bottom of the band it was read as crosstalk on the
    bench however long the sweep waited. A sweep's own content is at 20 Hz and up: the fit takes under a twentieth of a
    steady 31.5 Hz tone with it (0.4 dB), and less the higher the frequency."""
    y = np.asarray(y, dtype=float)
    t = np.arange(len(y)) / fs
    basis = np.stack([np.ones_like(t), t / t[-1]] + [np.exp(-t / tau) for tau in SETTLING_TAUS], axis=1)
    step = max(1, len(y) // 8192)                          # the fit needs no more points than this to be exact enough
    coef, *_ = np.linalg.lstsq(basis[::step], y[::step], rcond=None)
    return y - basis @ coef


def _gated_bands(stim: np.ndarray, y: np.ndarray, fs: int, f1: float, f2: float, floor_windows: int = 0):
    """(band centres, power per band, independent readings per band, floor per band) of y's response to stim (volts
    squared per volt squared played), from the part of its impulse response inside SWEEP_GATE. The floor is the same
    reading with the gate moved away from the response, to `floor_windows` places across the middle half of the
    record, averaged: the noise the gate lets in, from the same recording."""
    n = len(stim)
    X, Y = np.fft.rfft(stim), np.fft.rfft(settled(y, fs))
    f = np.fft.rfftfreq(n, 1 / fs)
    strong = np.abs(X) > np.abs(X).max() * 1e-3
    h = np.fft.irfft(np.where(strong, Y / np.where(strong, X, 1), 0), n)
    a, b = int(SWEEP_GATE[0] * fs), int(SWEEP_GATE[1] * fs)
    w = np.zeros(n)
    w[:b] = 1.0
    w[n - a:] = 1.0
    t = max(2, a // 2)
    w[b - t:b] = 0.5 + 0.5 * np.cos(np.pi * (np.arange(t) + 1) / (t + 1))
    w[n - a:n - a + t] = 0.5 - 0.5 * np.cos(np.pi * (np.arange(t) + 1) / (t + 1))
    lo, hi = f1 * 1.05, f2 / 1.05
    edges = lo * 2 ** (np.arange(int(np.log2(hi / lo) * SWEEP_PER_OCTAVE) + 2) / SWEEP_PER_OCTAVE)
    masks = [(e0, e1, (f >= e0) & (f < e1) & strong) for e0, e1 in zip(edges[:-1], edges[1:])]
    masks = [(e0, e1, m) for e0, e1, m in masks if m.sum()]

    def bands(shift):
        P = np.abs(np.fft.rfft(np.roll(h, -shift) * w)) ** 2
        return np.array([float(P[m].mean()) for _, _, m in masks])
    floor = None
    if floor_windows:
        floor = np.mean([bands(n // 4 + k * (n // 2) // floor_windows) for k in range(floor_windows)], axis=0).tolist()
    return ([float(np.sqrt(e0 * e1)) for e0, e1, _ in masks], bands(0).tolist(),
            [max(1.0, (e1 - e0) * sum(SWEEP_GATE)) for e0, e1, _ in masks],       # one independent reading per 1/gate Hz
            floor)


FLOOR_WINDOWS = 16


def _sweep_directions(raw: E.Raw) -> Dict[str, tuple]:
    """Per direction, what the stepped analysis reads tone by tone: (f, the driven input's power, the listening
    input's less its floor, the floor, how many times the floor a reading must be to count), each per band, as powers
    against the sweep played. A band holding few independent readings scatters widely, so it must stand further above
    the floor to count: about 1 chance in 10,000 of noise passing, whatever the band."""
    fs, meta = raw.fs, raw.meta
    stim = raw.arrays["stim"].astype(float)
    out = {}
    for drv, vic in (("L", "R"), ("R", "L")):
        f, pd, dof, _ = _gated_bands(stim, raw.arrays[drv + drv].astype(float), fs, meta["f1"], meta["f2"])
        _, pv, _, nv = _gated_bands(stim, raw.arrays[drv + vic].astype(float), fs, meta["f1"], meta["f2"], FLOOR_WINDOWS)
        nv = [float(np.mean(nv[max(0, i - 2):i + 3])) for i in range(len(nv))]       # noise is smooth across frequency
        need = [max(SEEN, 1.0 + 10.0 / d ** 0.75) for d in dof]
        out[drv + vic] = (f, pd, [max(p - q, 0.0) for p, q in zip(pv, nv)], nv, need)
    return out


def acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["xtalk"], wiring(s["path"])
    if g.get("method") == "Sweep":
        return acquire_sweep(ctx)
    fs, n = qa.sample_rate, int(g["fft"])
    pts = E.distinct_bins(E.step_points({"start": g["start"], "stop": g["stop"], "pts": g["pts"], "spacing": "Log"}, "tvf"), fs, n)
    if not pts:
        raise E.MeasureError("no frequencies between From and To")
    drive, gen, gain = E._drive_and_level(ctx, "xtalk", E.PROBE_HZ, "LR")
    rng = "auto" if g["range"] == "Auto" else int(g["range"])
    arrays, meta_steps = {}, {}

    def feed(st, drv):
        # the point as it is measured: the other input's tone against the driven one's, or the floor it is under
        x = {"L": st.raw[0].astype(float), "R": st.raw[1].astype(float)}
        other = "R" if drv == "L" else "L"
        pd, _ = _tone(x[drv] - x[drv].mean(), st.freq_hz, fs)
        pv, nv = _tone(x[other] - x[other].mean(), st.freq_hz, fs)
        if pd > 0:
            ctx.point({"trace": f"{drv}→{other}", "x": E.num(st.freq_hz, 4), "unit": "Hz",
                       drv: {"xtalk": E.num(M.db_power(max(pv, nv) / pd), 2), "level": E.num(M.db_power(pd), 3)}})
    for k, drv in enumerate("LR"):
        res = SW.frequency_sweep(qa, pts, gen, n=n, channels=drv, input_range=rng, gain_guess_db=gain, dwell_s=float(g["dwell"]),
                                 keep_raw=True, should_stop=ctx.should_stop, stop_level_dbv=E.input_limit_dbv(s),
                                 on_step=lambda st, drv=drv: feed(st, drv),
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
    swept = _sweep_directions(raw) if meta.get("method") == "Sweep" else None
    played = 10 ** (meta["dbv"] / 10) if swept else 1.0          # the sweep's own power: the bands are against it
    for drv, vic in (("L", "R"), ("R", "L")):
        f, db, floor, levels = [], [], [], []
        if swept:
            readings = [(fc, pd * played, pv * played, nv * played, need) for fc, pd, pv, nv, need in zip(*swept[drv + vic])]
        else:
            readings = []
            for i, st in enumerate(meta["steps"][drv]):
                pd, _ = _tone(raw.arrays[drv + drv][i].astype(float), st["f"], fs)
                pv, nv = _tone(raw.arrays[drv + vic][i].astype(float), st["f"], fs)
                readings.append((st["f"], pd, pv, nv, SEEN))
        clear = [pv > need * nv and pd > 0 for fc, pd, pv, nv, need in readings]
        if swept:
            # Crosstalk is smooth from one band to the next (a stray capacitance, a shared ground), and noise isn't: a
            # band of the sweep counts only if a neighbour stands clear too. On the bench a lone band near the mains
            # frequency now and then stood 11 dB over its floor and became the "worst" figure, 26 dB over what tone by
            # tone reads there.
            clear = [ok and ((i > 0 and clear[i - 1]) or (i + 1 < len(clear) and clear[i + 1])) for i, ok in enumerate(clear)]
        for (fc, pd, pv, nv, need), seen in zip(readings, clear):
            f.append(E.num(fc, 4))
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
    if meta.get("overloaded") if swept else any(st["overloaded"] for drv in "LR" for st in meta["steps"][drv]):
        checks.append({"level": "bad", "text": "The input clipped: choose a higher input range."})
    if all(out[d]["worst"] is None for d in ("LR", "RL")):
        checks.append({"level": "ok", "text": "No crosstalk clear of the floor either way: the channels are separated better "
                                              "than the analyzer can read at this level."})

    def fmt(d):
        w = out[d]["worst"]
        if w is None:
            return f"below the noise (< {out[d]['floorBest']:.0f} dB)"
        hz = float(f"{w['hz']:.3g}")                               # 20.5 Hz is said in hertz, 12.6 kHz in kilohertz
        return f"{w['db']:.1f} dB at " + (f"{hz / 1000:g} kHz" if hz >= 1000 else f"{hz:g} Hz")
    def under(d):
        fl = [x for x in out[d]["floor"] if x is not None]
        return max(fl) if fl and out[d]["worst"] is None else None
    summary = "Crosstalk, worst: L→R " + fmt("LR") + " · R→L " + fmt("RL")
    return {"meas": "xtalk", "fs": fs, "method": "Sweep" if swept else "Stepped",
            "level": meta["dbv"], "drive": meta.get("drive"), "loadOhms": meta.get("load_ohms") or None,
            "channelsPlayed": "LR", "directions": out, "summary": summary, "checks": checks,
            # under: where nothing stood clear of the floor, the crosstalk is below the floor everywhere, so below its highest
            "channels": {"L": {"worst": (out["LR"]["worst"] or {}).get("db"), "under": under("LR")},
                         "R": {"worst": (out["RL"]["worst"] or {}).get("db"), "under": under("RL")}}}
