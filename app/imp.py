"""Impedance through a series resistor: a loudspeaker, an output transformer's primary, a choke, a capacitor.

    OUT L+ --[ rs ]--+-- IN R+         Z = rs x V(node) / (V(OUT) - V(node)),  then the analyzer's own input
              |      |                     (100 kOhm) is taken off: 1/Z = 1/Z' - 1/R_in
    IN L+ ----+     part
                     |
    ground ----------+--- IN L-, IN R-

A log sweep on OUT L alone; both inputs read it, IN L before the resistor and IN R at the node, so the analyzer's
own response and delay cancel in their ratio. Unbalanced, one channel: the Project page names the jig (What's
connected: Impedance jig) and its resistor, and the hookup check asks for exactly this wiring. Small signals only: at
0 dBV and 1 kOhm the part sees a milliamp. The resistor should be within a decade or so of the impedances read: far
from them the level difference is too small (or too large) to read precisely, and a check says so."""
from __future__ import annotations

import math
from typing import Dict, List, Optional

import numpy as np

from qa403 import measure as M
from qa403 import signals
from qa403 import sweep as SW

from . import engine as E
from . import ts as TS
from . import words as W
from .settings import wiring

PRECISE_DECADES = 2.0          # |Z| within this many decades of rs reads precisely
X_GATE = 4.0                   # a reactance is named an L or a C only beyond this many standard errors of its own noise:
                               # 3.3 is two-sided 0.1 %, the rest for an error estimated from some 60 points
X_FIT_OCT = 1 / 12             # the reactance at 1 kHz is fitted over the finest curve's points this far either side: narrow
                               # enough that a resonance near 1 kHz bends the quadratic little (a Q 4 tank 0.38 octave off
                               # reads within 0.01 %; a series L + C over a third of an octave read it 5 to 28 % off)


def si(v: float, unit: str) -> str:
    """3 significant figures with an SI prefix, chosen after rounding: 20 H, 500 µH, 1 µF (not 1e+03 nF), 470 pF."""
    return W.si(v, unit)


def problem(s: dict) -> Optional[str]:
    sess = s["session"]
    if sess["dut"] != "jig":
        return "Impedance needs the jig: choose Test configuration: Impedance jig on the Project page, with its series resistor."
    w = wiring(s["path"])
    if w["out"] != "unbalanced" or w["in"] != "unbalanced":
        return "The impedance jig is wired unbalanced at both ends: set Wiring to Unbalanced."
    if not float(sess.get("rs") or 0) > 0:
        return "Type the jig's series resistor on the Project page."
    return None


def acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    why = problem(s)
    if why:
        raise E.MeasureError(why)
    g = s["imp"]
    fs, n = qa.sample_rate, int(g["len"])
    f1, f2 = float(g["start"]), min(float(g["stop"]), fs * 0.49)
    dbv = float(g["level"])
    full, block = signals.log_sweep(f1, f2, dbv, fs, n, fade_s=0.005)
    rng = E.auto_range(qa, dbv) if g["range"] == "Auto" else int(g["range"])     # IN L reads the generator: the larger
    while True:
        E._set_range(ctx, rng)
        ctx.check()
        ctx.progress(0, 1, f"Sweeping {f1:g} Hz to {f2 / 1000:g} kHz through the {float(s['session']['rs']):g} Ω resistor")
        rec = qa.record_waveform(n, left=full, right=None)
        if not (rec.overloaded and g["range"] == "Auto" and rng < 42):
            break
        rng = SW.P.INPUT_RANGES_DBV[SW.P.INPUT_RANGES_DBV.index(rng) + 1]
    return E.Raw("imp", fs, {"stim": block.astype(np.float32), "L": rec.left.astype(np.float32), "R": rec.right.astype(np.float32)},
                 {"f1": f1, "f2": f2, "dbv": dbv, "rs": float(s["session"]["rs"]), "part": s["session"]["device"].strip(),
                  "input_range": qa.input_range, "overloaded": rec.overloaded, "channels": "L"})


def reactance_fit(f, z, at: float):
    """The reactance at `at` and its standard error, (x, sigma) in ohms: a quadratic in log frequency fitted by least
    squares to the finest curve's points within X_FIT_OCT octave of it (a cubic where an end of the points cuts that
    span: _local_fit), the error from the fit's residuals. A local
    curve, not a model of the part: over that span any part's reactance is that close to a quadratic, a resonance's too,
    and where it is less so the residuals and the error grow with it. None where too few points lie there."""
    return _local_fit(f, np.imag(np.asarray(z)), at)


def _local_fit(f, y, at: float):
    """(y at `at`, its standard error) from a quadratic in log frequency over the points within X_FIT_OCT octave either
    side, None with fewer than 8 there. Where an end of the points cuts that span (a sweep stopping at or just past 1 kHz
    reads 1 kHz near its last point) it reaches further in on the other side, to the same width in all: on one side
    alone half the points fell short of 8, and a sweep stopping at 1 kHz named no L or C where one a little longer did.
    Read so near one end of its span, a quadratic is as far off as the curve departs from one there, which its residuals
    understate (a tank's -14.9 ohm read -18.1 ohm, 2 standard errors off): there a cubic over the same points is read
    instead (-15.4 ohm), its error taking in how far the quadratic reads from it and how far the cubic misses the two
    points nearest `at`: through a resonance the cubic is as far off as the curve departs from one, and the quadratic
    with it, so neither its residuals nor the quadratic showed it (a tank's 4.96 ohm at the curve's first band read
    2.74 ohm with an error of 0.54, and '400 uH' was named for 756 uH); the points either side of `at` hold the curve
    there to their noise, and the cubic missed them by 2.1 ohm. None where `at` lies outside the points: carried past
    its last point the quadratic read that tank -25.2 ohm, 6.5 standard errors off, and nothing in the error showed it."""
    f, y = np.asarray(f, dtype=float), np.asarray(y, dtype=float)
    if not len(f):
        return None
    t = np.log2(f / at)
    if float(t.min()) > 1e-9 or float(t.max()) < -1e-9:
        return None                    # never carried past the points: what the part does there isn't read
    lo, hi = max(-X_FIT_OCT, float(t.min())), min(X_FIT_OCT, float(t.max()))      # the span, as far as the points go
    cut = hi < X_FIT_OCT or lo > -X_FIT_OCT
    lo, hi = (min(lo, hi - 2 * X_FIT_OCT) if hi < X_FIT_OCT else lo), (max(hi, lo + 2 * X_FIT_OCT) if lo > -X_FIT_OCT else hi)
    sel = (t >= lo - 1e-12) & (t <= hi + 1e-12)
    n = int(sel.sum())
    if n < 8:
        return None
    t = np.log2(f[sel] / at)

    def fit(deg):
        A = np.column_stack([t ** k for k in range(deg + 1)])
        coef, *_ = np.linalg.lstsq(A, y[sel], rcond=None)
        res = y[sel] - A @ coef
        cov = float(res @ res) / (n - deg - 1) * np.linalg.inv(A.T @ A)
        return float(coef[0]), math.sqrt(max(float(cov[0, 0]), 0.0)), res   # at t = 0: the constant term
    v, se, _ = fit(2)
    if cut:
        # one-sided: the cubic, with how far the quadratic stood from it and how far it misses the points nearest `at`
        v3, se3, res3 = fit(3)
        miss = float(np.abs(res3[np.argsort(np.abs(t))[:2]]).max())
        v, se = v3, math.hypot(math.hypot(se3, v3 - v), miss)
    return v, se


def _figures(v: float, rel: float, most: int = 3) -> int:
    """How many significant figures v holds, its 95 % half-width `rel` of itself: no more than `most`, and none whose
    step is finer than a tenth of the half-width."""
    if not rel > 0:
        return most
    e = math.floor(math.log10(abs(v)))
    return int(max(1, min(most, math.floor(e + 1 - math.log10(0.1 * rel * abs(v))))))


def _round_sig(v: float, n: int) -> float:
    return float(f"{v:.{n}g}")


def equivalent(z: complex, f: float, fit=None, r_sigma: Optional[float] = None) -> dict:
    """The part at one frequency as a resistance in series with a reactance, the reactance named an inductance or a
    capacitance only where it stands clear of its own noise: fit is (x, sigma) from reactance_fit, and |x| must pass
    X_GATE sigma. Otherwise lH and cF are None and xBoundOhm says how small it is, |x| + X_GATE sigma (the gate alone
    is no bound: a reactance a few sigma out falls under it in some runs); with no fit, nothing is named. L or
    C to the figures the reading holds (three at most). r_sigma, the resistance's standard error, rounds r to the step
    it holds and gives rFigures, its significant figures (four at most) for the rows and tiles: a capacitor's R is its
    noise, and four figures of it ("-0.0007500 Ω") were three more than it holds."""
    w = 2 * math.pi * f
    x, sigma = fit if fit else (z.imag, None)
    out = {"r": E.num(z.real, 5), "rFigures": None, "x": E.num(x, 5), "lH": None, "cF": None, "xBoundOhm": None}
    if r_sigma is not None and r_sigma > 0:
        dp = min(5, math.floor(-math.log10(0.1 * 1.96 * r_sigma)))       # no step finer than a tenth of the 95 % half-width
        r = round(z.real, dp) + 0.0
        out["r"] = r
        out["rFigures"] = int(max(1, min(4, dp + math.floor(math.log10(abs(r))) + 1))) if r else 1
    if sigma is None:
        return out
    if not abs(x) > X_GATE * sigma:       # the gate is no bound on |X|: one a few sigma out falls under it often enough
        out["xBoundOhm"] = _round_sig(abs(x) + X_GATE * sigma, 3) if sigma > 0 else None
        return out
    n = _figures(x, 1.96 * sigma / abs(x))
    if x > 0:
        out["lH"] = _round_sig(x / w, n)
    else:
        out["cF"] = _round_sig(-1 / (w * x), n)
    return out


def _curve(raw: E.Raw, g: dict, n_oct: int, reach: Optional[float] = None):
    """(frequencies, the part's complex impedance) from the sweep, averaged over 1/n_oct-octave bands. `reach`: the
    bands go on up to it where it lies past the usual top (the sweep's top over 1.05), as a coarser curve's last band,
    reaching past that top, does: only the frequencies the sweep played are read whatever the bands span."""
    meta, fs = raw.meta, raw.fs
    stim = raw.arrays["stim"].astype(float)
    lo, hi = max(meta["f1"] * 1.05, 2.0), meta["f2"] / 1.05
    hi = hi if reach is None else max(hi, float(reach))
    sweep = (meta["f1"], meta["f2"], len(stim) - 2 * E.SWEEP_MARGIN)
    delay = E.loop_delay(raw)
    frs = {c: M.frequency_response(stim, raw.arrays[c].astype(float), fs, lo, hi, n_oct, delay_frames=delay, sweep=sweep) for c in "LR"}
    f = frs["L"].f
    H = {c: 10 ** (frs[c].gain_db / 20) * np.exp(1j * np.radians(frs[c].phase_deg)) for c in "LR"}
    ratio = H["R"] / H["L"]
    rs, rin = float(meta["rs"]), float(g["rin"])
    cin = float(g.get("cin", 0.0)) * 1e-12
    zm = rs * ratio / (1 - ratio)
    # the analyzer's input across the part, taken off: its resistance, and the node's capacitance (the input's and the
    # cable's, imp.cin) where it is typed; a shared shunt reads as part of the part otherwise (28 % at 20 kHz for 38 kohm with 200 pF)
    return f, 1 / (1 / zm - (1 / rin + 2j * np.pi * f * cin))


def driver(raw: E.Raw, s: dict, f=None, z=None) -> Optional[dict]:
    """A loudspeaker driver's parameters from the run (app/ts.py): read on the curve at its finest (the bands of
    "None"), whatever smoothing the graph is drawn with, so the peak and its sides keep their shape. f, z: that curve,
    where the caller has it already. None for a part with no resonance, when nothing about a driver is typed. The
    sweep's frequency step (its sample rate over the frames recorded) goes with it: a narrow peak spanning few of them
    reads low in Qms and Zmax, and the readout says so."""
    g = s["imp"]
    if f is None:
        f, z = _curve(raw, g, E.SMOOTH_PER_OCTAVE["None"])
    n = len(raw.arrays["stim"])
    return TS.readout(f, np.abs(z), np.degrees(np.angle(z)), re=float(g.get("re") or 0.0), sd_cm2=float(g.get("sd") or 0.0),
                      mass_g=float(g.get("mass") or 0.0), free=s.get("_tsFree"),
                      resolution_hz=float(raw.fs) / n if n else None, rate_hz=float(raw.fs))


def analyse(raw: E.Raw, s: dict) -> dict:
    g, meta, fs = s["imp"], raw.meta, raw.fs
    f, z = _curve(raw, g, E.SMOOTH_PER_OCTAVE[g["smooth"]])
    rs, rin = float(meta["rs"]), float(g["rin"])
    cin = float(g.get("cin", 0.0)) * 1e-12
    high = (f >= 5000.0) & (np.abs(z) > 5000.0)
    cap_note = (cin <= 0 and bool(high.any()))             # the node's capacitance matters here and isn't typed (a check below)
    mag = np.abs(z)
    imin, imax = int(np.argmin(mag)), int(np.argmax(mag))
    # read at 1 kHz, or at the curve's end where 1 kHz lies up to 5 % beyond it (E._interp's rule); further out there is
    # no reading at 1 kHz, and the end's value is not one (a sweep to 482 Hz read a 1 mH coil as 482 µH "at 1 kHz")
    f1k = E._read_hz(f, 1000.0)
    z1k = None if f1k is None else complex(E._interp(f, z.real, f1k), E._interp(f, z.imag, f1k))
    ff, zf = (f, z) if g["smooth"] == "None" else _curve(raw, g, E.SMOOTH_PER_OCTAVE["None"])     # the finest curve
    # the fit is read among its points, never past them: where the graph's curve reads 1 kHz at its end, its last band
    # reaching past the sweep's top over 1.05, the finest curve's bands stopped 1/64 octave short of it, and the fit
    # carried on past them named a tank's 10.8 µF "6.4 µF". The finest curve for it goes as far as the graph's does
    fx, zx = (_curve(raw, g, E.SMOOTH_PER_OCTAVE["None"], reach=float(f[-1]))
              if z1k is not None and len(ff) and float(ff[-1]) < f1k else (ff, zf))
    xfit = None if z1k is None else reactance_fit(fx, zx, f1k)
    graph = {"f": [E.num(x, 4) for x in f], "mag": [E.num(x, 6) for x in mag], "phase": [E.num(x, 3) for x in np.degrees(np.angle(z))],
             "r": [E.num(x, 6) for x in z.real], "x": [E.num(x, 6) for x in z.imag]}
    chans = {"Z": {"z20": E.num(E._interp(f, mag, 20.0), 5), "z1k": None if z1k is None else E.num(abs(z1k), 5),
                   "phase1k": None if z1k is None else E.num(math.degrees(math.atan2(z1k.imag, z1k.real)), 3),
                   "z20k": E.num(E._interp(f, mag, 20000.0), 5), "min": {"hz": E.num(f[imin], 4), "ohm": E.num(mag[imin], 5)},
                   "max": {"hz": E.num(f[imax], 4), "ohm": E.num(mag[imax], 5)}, "at1k": None if z1k is None else equivalent(z1k, f1k, xfit, (_local_fit(fx, zx.real, f1k) or (None, None))[1])}}
    if z1k is not None and xfit is None:
        # no L or C named and no bound given: said why, not left a bare dash (a sweep spanning too little near 1 kHz)
        chans["Z"]["at1k"]["xWhy"] = "too few points near 1 kHz"
    checks = []
    if cap_note:
        checks.append({"level": "warn", "text": "The part reads over 5 kΩ at the top of the band and no capacitance is typed for the node (the analyzer's "
                                                "input and the cable, under Analysis): it reads as part of the part there (200 pF: 10 % at 10 kHz for 38 kΩ, "
                                                "28 % at 20 kHz). Type what they amount to; a run with nothing on the node measures it."})
    if meta.get("overloaded"):
        checks.append({"level": "bad", "text": "The input clipped: choose a higher input range."})
    far = [x for x in (mag[imin], mag[imax]) if abs(math.log10(max(x, 1e-9) / rs)) > PRECISE_DECADES]
    if far:
        checks.append({"level": "warn", "text": f"The part reads {W.ohms(mag[imin])} to {W.ohms(mag[imax])}, far from the {W.ohms(rs, 4)} "
                                                "resistor in places: there the reading is less precise. A resistor nearer "
                                                "the impedances of interest reads them better."})
    part = meta.get("part") or "the part"
    a1 = chans["Z"]["at1k"]
    ts = driver(raw, s, ff, zf)
    if ts and ts.get("found"):
        checks.extend(ts.get("checks") or [])
    if a1 is None:
        head = f"{part}: swept {W.hz_span([f[0], f[-1]])}, 1 kHz not in it"
    else:
        what = (", " + si(a1["lH"], "H") if a1["lH"] else ", " + si(a1["cF"], "F") if a1["cF"] else
                f", no reactance measurable (|X| < {W.ohms(a1['xBoundOhm'])})" if a1["xBoundOhm"] else
                f", no reactance read ({a1['xWhy']}: a wider sweep reads it)" if a1.get("xWhy") else "")
        head = f"{part}: {W.ohms(abs(z1k), 4)} at 1 kHz{what}"
    summary = f"{head} · min {W.ohms(mag[imin])} at {W.hz(f[imin])} · max {W.ohms(mag[imax])} at {W.hz(f[imax])}"
    if TS.summary(ts):
        summary += " · " + TS.summary(ts)
    return {"meas": "imp", "fs": fs, "level": meta["dbv"], "rs": rs, "inputOhms": rin, "part": meta.get("part"),
            "inputRange": meta.get("input_range"), "overloaded": meta.get("overloaded"), "channelsPlayed": "L",
            "smoothing": g["smooth"], "channels": chans, "graph": graph, "ts": ts, "summary": summary, "checks": checks}
