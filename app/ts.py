"""A loudspeaker driver's Thiele–Small parameters, read from its impedance curve (the Impedance page's jig).

A driver in free air reads as its voice coil's resistance Re and inductance Le in series with the motional impedance:
the moving mass, the suspension's compliance and its losses, which the magnet turns into a parallel resonant circuit
across the coil. At the resonance fs the motional part is a pure resistance, so |Z| peaks (Zmax) and the phase crosses
zero, from inductive below to capacitive above. From that peak:

    r0 = Zmax / Re,   f1 and f2 where |Z| = sqrt(r0) x Re either side of fs,
    Qms = fs sqrt(r0) / (f2 - f1),   Qes = Qms / (r0 - 1),   Qts = Qms Qes / (Qms + Qes).

Vas by the added-mass method: a mass M on the cone lowers the resonance from fs (free air) to fs', and

    Mms = M / ((fs / fs')^2 - 1),   Cms = 1 / ((2 pi fs)^2 Mms),   Vas = rho c^2 Sd^2 Cms,

with the air at 20 °C and 1013 hPa (rho 1.204 kg/m^3, c 343 m/s). A resonance no driver could have is not read: a
transformer's or a choke's winding with its own capacitance peaks too, but its Qes would be far under any driver's and
its lowest |Z| is no resistance. Plain Python: readout() is a pure function of the curve and the figures typed, so
tests feed it synthetic curves."""
from __future__ import annotations

import math
from typing import Optional

import numpy as np

from . import words as W

RHO, C_AIR = 1.204, 343.0          # air at 20 °C and 1013 hPa: kg/m^3, m/s
MIN_R0 = 1.5                       # a peak at least half as high again as Re counts as a resonance
NEAR = 3                           # climbing from the phase's zero crossing to the |Z| peak, a dip this many points wide is stepped over
MIN_QES = 0.05                     # a resonance giving a Qes below this is no driver's (theirs are about 0.15 and up): a winding and its capacitance
RE_PHASE = 30.0                    # the lowest |Z| is the coil's DC resistance only where the phase is within this many degrees of 0
MIN_SHIFT = 0.02                   # (fs / fs')^2 - 1 below this: the mass moved the resonance too little to read
RE_UNDER = 0.8                     # a typed Re under this times the lowest |Z|: a driver's lowest |Z| is seldom so far above its Re
RE_OVER = 1.02                     # a typed Re more than this times the curve's lowest |Z| is contradicted by the curve
STEPS_WARN = 3.0                   # the peak's own width, fs / Qms, in the sweep's frequency steps: under this Qms and Zmax read low
STEPS_HOLD = 1.5                   # under this they read far too low to give (15 to 40 %): not given
STEPS_MARGIN = 1.5                 # the width is read wide when the steps are coarse: a Length this much past the bare need
MIN_DEPARTURE = 0.98               # f1 x f2 / fs^2 under this: the coil's inductance moves Qes and Qts up by more than a few %
NO_RESONANCE = "no resonance in this range"


def _r(v: Optional[float], dp: int) -> Optional[float]:
    return None if v is None or not math.isfinite(v) else round(float(v), dp)


def _crossing(x: np.ndarray, ph: np.ndarray, k: int) -> float:
    """ln f where the phase crosses zero between points k and k+1, linearly between them."""
    return float(x[k] + (x[k + 1] - x[k]) * ph[k] / (ph[k] - ph[k + 1]))


def _climb(mag: np.ndarray, i: int) -> int:
    """The |Z| peak reached from point i by climbing: to the highest point within NEAR either side, again and again,
    until none is higher (so a dip of noise narrower than that is stepped over)."""
    n = len(mag)
    while True:
        lo, hi = max(0, i - NEAR), min(n - 1, i + NEAR)
        j = lo + int(np.argmax(mag[lo:hi + 1]))
        if mag[j] <= mag[i]:
            return i
        i = j


def _level_at(x: np.ndarray, mag: np.ndarray, p: int, level: float, step: int) -> Optional[float]:
    """ln f where |Z| first falls to `level` going from the peak p down (step -1) or up (step +1), linearly between the
    points either side of it; None when it never does inside the curve."""
    i = p
    while 0 <= i + step < len(mag):
        j = i + step
        if mag[j] <= level:
            return float(x[j] + (x[i] - x[j]) * (level - mag[j]) / (mag[i] - mag[j])) if mag[i] != mag[j] else float(x[j])
        i = j
    return None


def find(f, mag, phase_deg, re: Optional[float] = None) -> dict:
    """The resonance on an impedance curve: {"found": True, re, reAt, fs, fsHow, vertex, zmax, r0, f1, f2, level}, or
    {"found": False, "why", "driver"}. A resonance is a |Z| peak (climbed to from where the phase crosses zero from
    positive to negative) at least MIN_R0 times Re, with that crossing inside its own width (between f1 and f2), whose
    sides fall to sqrt(r0) x Re inside the curve. Re: the one typed, else the lowest |Z| on the curve (|Z| is never below
    Re: the motional part only adds a resistance, so a typed Re more than RE_OVER times the lowest |Z| is refused: the
    nominal impedance typed for the measured resistance, say). More than one resonance is a loudspeaker in a box or a
    system (a vented box's two peaks, a crossover's), not a driver in free air: refused, with the frequencies.

    A resonance no driver could have is refused: a Qes under MIN_QES (a transformer's or a choke's winding with its own
    capacitance, or a large inductor with the cable's), or, with Re untyped, a curve whose lowest |Z| isn't a resistance
    (its phase more than RE_PHASE from 0, where a driver's comes back to 0 at Re). "driver" is True when the curve does
    show a driver's resonance but its sides run off the sweep: worth saying even when nothing about a driver is typed."""
    f, mag, ph = (np.asarray(a, dtype=float) for a in (f, mag, phase_deg))
    keep = np.isfinite(f) & np.isfinite(mag) & np.isfinite(ph) & (f > 0) & (mag > 0)
    f, mag, ph = f[keep], mag[keep], ph[keep]
    n = len(f)
    if n < 5:
        return {"found": False, "why": "Too few points on the curve to look for a resonance.", "driver": False}
    x = np.log(f)
    typed = re is not None and re > 0
    imin = int(np.argmin(mag))
    rdc = float(re) if typed else float(mag[imin])
    if typed and re > RE_OVER * mag[imin]:
        return {"found": False, "driver": False,
                "why": f"DC resistance typed as {W.ohms(re)} is above the curve's lowest |Z|, {W.ohms(mag[imin])} at "
                       f"{W.hz(f[imin])}: a driver's |Z| never falls below its Re. The nominal impedance may have been "
                       "typed: type the ohmmeter's reading, or leave it empty."}
    resistive = typed or abs(ph[imin]) <= RE_PHASE
    span = f"between {W.hz(f[0])} and {W.hz(f[-1])}"
    # each peak climbed to from a + to - crossing of the phase, with the crossing nearest it
    peaks = {}
    for k in np.nonzero((ph[:-1] > 0) & (ph[1:] <= 0))[0]:
        p = _climb(mag, int(k) if mag[k] >= mag[k + 1] else int(k) + 1)
        if 1 <= p <= n - 2:
            xc = _crossing(x, ph, int(k))
            if p not in peaks or abs(xc - x[p]) < abs(peaks[p] - x[p]):
                peaks[p] = xc
    best, refused = None, []                          # refused: (|Z| at the peak, why, a driver's)
    resonances = []                                    # ln f of every peak that passes as a resonance, read or not
    for p, xc in peaks.items():
        if mag[p] < MIN_R0 * rdc:
            if mag[p] > 1.05 * rdc:                    # a peak of some size that isn't a resonance: say why
                refused.append((mag[p], f"The |Z| peak at {W.hz(f[p])} ({W.ohms(mag[p])}) stands less than {MIN_R0:g} "
                                        f"times Re ({W.ohms(rdc)}{', as typed' if typed else ''}): not a resonance to read.", False))
            continue
        xs, ys = x[p - 1:p + 2], mag[p - 1:p + 2]
        a, b, c = np.polyfit(xs - x[p], ys, 2)
        xv = x[p] + (-b / (2 * a) if a < 0 else 0.0)
        xv = min(max(xv, xs[0]), xs[-1])
        # refined from the phase's zero crossing, where it lies inside the three points the parabola went through
        on = xs[0] <= xc <= xs[-1]
        xf = xc if on else xv
        zmax = float(np.polyval([a, b, c], xf - x[p])) if a < 0 else float(mag[p])
        r0 = zmax / rdc
        level = math.sqrt(r0) * rdc
        x1, x2 = _level_at(x, mag, p, level, -1), _level_at(x, mag, p, level, +1)
        # a side that runs off the sweep, to judge the peak by: mirrored from the other (f1 x f2 = fs x fs), and past
        # the sweep's end at least; both off, the sweep's ends (narrower than the true width: a Qes above the true one)
        w1 = x1 if x1 is not None else min(2 * xf - x2, x[0]) if x2 is not None else x[0]
        w2 = x2 if x2 is not None else max(2 * xf - x1, x[-1]) if x1 is not None else x[-1]
        if not w1 <= xc <= w2:
            continue                                   # the phase crosses zero, but outside this peak's own width
        at = f"The |Z| peak at {W.hz(math.exp(xf))} ({W.ohms(zmax)})"
        if not resistive:
            refused.append((zmax, f"{at} isn't a driver's resonance: the curve never comes down to a resistance, as a "
                                  f"driver's does at its DC resistance Re (the lowest |Z|, {W.ohms(mag[imin])} at "
                                  f"{W.hz(f[imin])}, has a phase of {W.sig(abs(ph[imin]), 2)}°). A transformer's or a "
                                  "choke's winding with its own capacitance reads like this. For a driver, sweep wider "
                                  "or type its DC resistance, measured.", False))
            continue
        if r0 > 1:
            qes = math.exp(xf) * math.sqrt(r0) / (math.exp(w2) - math.exp(w1)) / (r0 - 1)
            if qes < MIN_QES:
                refused.append((zmax, f"{at} isn't a driver's resonance: it would give a Qes of {W.sig(qes)}, and no "
                                      f"driver's is under {MIN_QES:g}. A transformer's or a choke's winding with its own "
                                      "capacitance reads like this.", False))
                continue
        resonances.append(xf)
        if x1 is None or x2 is None:
            low = x1 is None
            refused.append((zmax, f"The resonance at {W.hz(math.exp(xf))} reaches past the {'bottom' if low else 'top'} "
                                  f"of the sweep: |Z| doesn't fall to √r0 × Re ({W.ohms(level)}) {'below' if low else 'above'} "
                                  f"it. Sweep from {'lower' if low else 'higher'} to read it.", x1 is not None or x2 is not None))
            continue
        cand = {"found": True, "re": rdc, "reTyped": typed, "reAt": None if typed else float(f[imin]),
                "fs": math.exp(xf), "fsHow": "phase" if on else "peak", "vertex": math.exp(xv), "zmax": zmax, "r0": r0,
                "f1": math.exp(x1), "f2": math.exp(x2), "level": level, "lowest": float(mag[imin])}
        if best is None or cand["zmax"] > best["zmax"]:
            best = cand
    if len(resonances) > 1:
        at = sorted(math.exp(v) for v in resonances)
        return {"found": False, "driver": False,
                "why": f"The curve has resonances at {', '.join(W.hz(v) for v in at[:-1])} and {W.hz(at[-1])}: a "
                       "loudspeaker in a box or a system, not a driver in free air. Thiele–Small parameters are a "
                       "driver's alone, measured out of any box."}
    if best is not None:
        return best
    if refused:
        _, why, drv = max(refused, key=lambda t: t[0])
        return {"found": False, "why": why, "driver": drv}
    return {"found": False, "why": f"No |Z| peak with the phase crossing zero beside it {span}.", "driver": False}


def _length_for(rate: float, width: float) -> Optional[int]:
    """The shortest Length (settings.FR_LEN) whose frequency steps, rate / Length, fit STEPS_WARN x STEPS_MARGIN of
    them in a peak `width` Hz wide; None when even the longest doesn't."""
    from .settings import FR_LEN
    need = STEPS_WARN * STEPS_MARGIN * rate / width
    return next((n for n in FR_LEN if n >= need), None)


def _resolution_check(width: float, step: float, rate: Optional[float], hold: bool) -> str:
    """Words for a resonance whose peak, `width` Hz wide (fs / Qms), spans few of the sweep's `step` Hz frequency steps."""
    k = width / step
    head = (f"The resonance's peak (fs ÷ Qms, {W.hz(width)} wide) spans only {W.sig(k, 2)} of the sweep's "
            f"{W.hz(step)} frequency steps: ")
    head += ("Qms, Qes, Qts and Zmax would read well low, so they are not given." if hold else
             "Qms and Zmax read low here, and Qes and Qts may too.")
    if not rate:
        return head + " A longer sweep reads it."
    here = _length_for(rate, width)
    low = _length_for(48000.0, width) if rate > 48000 else None
    if here and low:
        return head + f" A Length of {here} or more reads it, or {low} or more at 48 kHz."
    if here or low:
        return head + f" A Length of {here or low} or more{'' if here else ' at 48 kHz'} reads it."
    return head + " No Length is long enough to read it."


def readout(f, mag, phase_deg, re: Optional[float] = None, sd_cm2: float = 0.0, mass_g: float = 0.0,
            free: Optional[dict] = None, resolution_hz: Optional[float] = None,
            rate_hz: Optional[float] = None) -> Optional[dict]:
    """The driver's parameters from one impedance curve (frequencies, |Z| in ohms, phase in degrees), as an Impedance
    result's `ts`. re: the DC resistance as measured (ohms; None or 0: the lowest |Z| is taken). sd_cm2: the cone's
    effective area. mass_g: the mass added to the cone for this run (0: free air). free: for a run with a mass, the
    free-air run it pairs with, {"id", "fs", "why"} (fs None: that run gave none, `why` its readout's reason where it
    gave one, else it shows no resonance), or None when there is none.

    None when the curve shows no driver's resonance and nothing about a driver was typed (a resistor, a capacitor, a
    transformer's winding: nothing to say); {"found": False, "why"} when something was typed and there is none, or when
    a driver's resonance runs off the end of the sweep (sweeping wider reads it); else the figures, each with how it was
    found in `how`. Mms (g), Cms (mm/N) and, given Sd, Vas (litres) come with a mass and a free-air run.

    resolution_hz: the sweep's frequency step (its sample rate / its length; rate_hz that rate, to name a Length that
    reads it). A peak, fs / Qms wide, spanning under STEPS_WARN of them reads low in Qms and Zmax (a check); under
    STEPS_HOLD, Qms, Qes, Qts, Zmax and r0 are None, `how` saying why. `checks` [{level, text}]: where the figures
    depart from what they measure (that, the coil's inductance: f1 x f2 / fs^2, `departure`, under MIN_DEPARTURE; a
    typed Re far under the lowest |Z|), for the run's checks."""
    typed = bool((re or 0) > 0 or (sd_cm2 or 0) > 0 or (mass_g or 0) > 0)
    r = find(f, mag, phase_deg, re if (re or 0) > 0 else None)
    if not r["found"]:
        return {"found": False, "why": r["why"]} if typed or r.get("driver") else None
    fs, rdc, r0, f1, f2 = r["fs"], r["re"], r["r0"], r["f1"], r["f2"]
    qms = fs * math.sqrt(r0) / (f2 - f1)
    qes = qms / (r0 - 1)
    qts = qms * qes / (qms + qes)
    checks, hold = [], False
    if resolution_hz and resolution_hz > 0 and fs / qms < STEPS_WARN * resolution_hz:
        hold = fs / qms < STEPS_HOLD * resolution_hz
        checks.append({"level": "warn", "text": _resolution_check(fs / qms, resolution_hz, rate_hz, hold)})
    departure = f1 * f2 / fs ** 2
    if departure < MIN_DEPARTURE:
        checks.append({"level": "warn", "text": f"f1 × f2 ÷ fs² is {departure:.3f}, under the 1 an inductance-free driver "
                                                "gives: the voice coil's inductance makes Qes and Qts read high here (by a "
                                                "few %, more as it falls), and Qms a little."})
    if r["reTyped"] and r.get("lowest") and rdc < RE_UNDER * r["lowest"]:
        checks.append({"level": "warn", "text": f"The DC resistance typed, {W.ohms(rdc)}, is well under the curve's lowest "
                                                f"|Z|, {W.ohms(r['lowest'])}: a driver's lowest |Z| is seldom more than "
                                                "a few % above its Re. Check the ohmmeter's reading, its leads' own "
                                                "resistance taken off: a low Re makes Qes and Qts read low."})
    mass = float(mass_g or 0.0)
    with_mass = f" with the {W.sig(mass)} g mass on the cone" if mass > 0 else ""
    how = {
        "re": "as typed (DC resistance, measured)" if r["reTyped"] else
              f"the lowest |Z| on the curve, at {W.hz(r['reAt'])}: a little above the true DC resistance, which can be typed",
        "fs": (f"the |Z| peak{with_mass}, found by a parabola through its three highest points and refined to where the "
               "phase crosses zero") if r["fsHow"] == "phase" else
              f"the |Z| peak{with_mass}, by a parabola through its three highest points",
        "zmax": "|Z| at fs, on the same parabola",
        "r0": "Zmax ÷ Re",
        "f1f2": f"where |Z| = √r0 × Re = {W.ohms(r['level'])}, either side of fs",
        "qms": "fs × √r0 ÷ (f2 − f1)",
        "qes": "Qms ÷ (r0 − 1)",
        "qts": "Qms × Qes ÷ (Qms + Qes)",
    }
    if mass > 0:
        # the Qs of this run are the driver's with the mass on its cone, beside Mms, Cms and Vas, which are its own
        for k in ("qms", "qes", "qts"):
            how[k] += f",{with_mass} (the driver's own are the free-air run's)"
    out = {"found": True, "re": _r(rdc, 4), "reTyped": r["reTyped"], "fs": _r(fs, 3), "zmax": _r(r["zmax"], 4),
           "r0": _r(r0, 4), "f1": _r(f1, 3), "f2": _r(f2, 3), "qms": _r(qms, 4), "qes": _r(qes, 4), "qts": _r(qts, 4),
           "departure": _r(departure, 4), "how": how, "checks": checks}
    if hold:
        for k in ("zmax", "r0", "qms", "qes", "qts"):
            out[k] = None
            how[k] = "not given: the sweep's frequency steps are too coarse for the resonance's peak (see the checks)"
    if mass > 0:
        out["massG"] = mass
        out["pairedWith"] = None
        ffs = (free or {}).get("fs")
        if free is None:
            out["unpaired"] = ("No Impedance run before this one was made without an added mass: measure the driver in free "
                               "air first (Added mass 0), then with the mass.")
        elif not ffs and free.get("why"):
            # refused for its own reason (a typed Re over its lowest |Z|): not 'shows no resonance', which it may well show
            why = str(free["why"])                     # its first sentence: the rest is that run's remedy, and this a tile's foot
            first = why[:next((i + 1 for i in range(len(why) - 2) if why[i:i + 2] == ". " and why[i + 2].isupper()), len(why))]
            out["unpaired"] = f"Run {free.get('id')}, the free-air run before this one, gave no fs to pair with: {first}"
        elif not ffs:
            out["unpaired"] = f"Run {free.get('id')}, the free-air run before this one, shows no resonance to pair with."
        elif (ffs / fs) ** 2 - 1 < MIN_SHIFT:
            out["unpaired"] = (f"The mass moved the resonance too little to read: {W.hz(ffs)} in free air (run {free.get('id')}), "
                               f"{W.hz(fs)} with it. A heavier mass, enough to lower it by a quarter or so, reads Mms well.")
        else:
            mms = mass / 1000.0 / ((ffs / fs) ** 2 - 1)                  # kg
            cms = 1.0 / ((2 * math.pi * ffs) ** 2 * mms)                 # m/N
            out.update(pairedWith=free.get("id"), freeFs=_r(ffs, 3), mms=_r(mms * 1000.0, 4), cms=_r(cms * 1000.0, 5))
            how["mms"] = (f"by the added mass: {W.sig(mass)} g moved fs from {W.hz(ffs)} (run {free.get('id')}, free air) "
                          f"to {W.hz(fs)}; Mms = M ÷ ((fs ÷ fs′)² − 1)")
            how["cms"] = "1 ÷ ((2π fs)² × Mms), with the free-air fs"
            if (sd_cm2 or 0) > 0:
                sd = float(sd_cm2) / 1e4                                 # m^2
                out["vas"] = _r(RHO * C_AIR ** 2 * sd ** 2 * cms * 1000.0, 4)
                out["sdCm2"] = float(sd_cm2)
                how["vas"] = (f"ρc² × Sd² × Cms, with Sd {W.sig(sd_cm2)} cm² and the air at 20 °C, 1013 hPa "
                              f"(ρ {RHO:g} kg/m³, c {C_AIR:g} m/s)")
            else:
                out["vas"] = None
                how["vas"] = "needs the cone's area, Sd, typed on the Impedance page"
    return out


def summary(ts: Optional[dict]) -> str:
    """The driver's figures for a run's summary line: "fs 42 Hz, Qts 0.374 as a driver in free air"; on an added-mass run
    both with the mass on, "fs 33.7 Hz and Qts 0.479 with 10 g, Vas 19.7 litres"; Qts left out where it isn't given;
    '' without a resonance."""
    if not ts or not ts.get("found"):
        return ""
    qts = "" if ts.get("qts") is None else f" and Qts {W.sig(ts['qts'])}" if ts.get("massG") else f", Qts {W.sig(ts['qts'])}"
    if ts.get("massG"):
        parts = [f"fs {W.hz(ts['fs'])}{qts} with {W.sig(ts['massG'])} g"]
    else:
        parts = [f"fs {W.hz(ts['fs'])}{qts} as a driver in free air"]
    if ts.get("vas") is not None:
        parts.append(f"Vas {W.sig(ts['vas'])} litres")
    return ", ".join(parts)
