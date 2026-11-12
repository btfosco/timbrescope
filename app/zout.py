"""Output impedance and damping factor: the same tones into two loads, with a pause between for the person at the bench
to swap them. The output's Thevenin impedance follows from how much the level drops:

    V = Vs * R' / (R' + Z),  R' = the load in parallel with the analyzer's input (100 kΩ unbalanced, 200 kΩ balanced)
    Z = (V2 - V1) / (V1 / R1' - V2 / R2')                  (complex, per frequency)

Both passes play the same generator level on the same input range, so the analyzer's own gain and delay cancel:
the difference between the passes is the whole measurement. A pass with no load (open) is allowed only on request:
an output transformer with signal on it and no load is how valve amplifiers are damaged."""
from __future__ import annotations

import math
from typing import List, Optional

import numpy as np

from qa403 import sweep as SW
from qa403.measure import window

from . import engine as E
from . import speaker as SPK
from .settings import wiring

SMALL_CHANGE_DB = 0.003          # a level change below this between the passes: the load was probably never swapped
MAX_ROOM_DB = 30.0               # the most room left on the input range for the second pass's rise


def loads_of(s: dict):
    """(first load, second load), ohms; 0 is no load (open)."""
    return E.load_ohms(s), float(s["zout"]["load2"])


def problem(s: dict) -> Optional[str]:
    """Why the measurement can't run as set, before anything plays; None if it can."""
    g = s["zout"]
    if s["session"]["dut"] != "device":
        return "Output impedance measures a device: name it, and its load, on the Project page."
    r1, r2 = loads_of(s)
    if (r1 <= 0 or r2 <= 0) and not g["openOk"]:
        return ("A pass with no load is off: never run a valve amplifier's output transformer unloaded. Name the first "
                "load on the Project page and type the second, or allow a pass with no load (line stages only).")
    if r1 == r2:
        return f"The two loads are the same ({r1:g} Ω): the second must differ from the first."
    return E.drive_problem("zout", s)


def frequencies(g: dict, fs: int, n: int) -> List[float]:
    return E.distinct_bins(E.step_points({"start": g["start"], "stop": g["stop"], "pts": g["pts"], "spacing": "Log"}, "tvf"), fs, n)


def swap_text(r1: float, r2: float, power_w: Optional[float]) -> str:
    def name(r):
        return "no load (the analyzer's inputs only)" if r <= 0 else f"the {r:g} Ω load"
    p = f" (rated for at least {power_w:.2g} W)" if power_w else ""
    if r2 <= 0:
        return f"Take {name(r1)} off each measured output, leaving the analyzer's inputs across it, then Continue."
    if r1 <= 0:
        return f"Connect {name(r2)}{p} across each measured output, with the analyzer's inputs across it, then Continue."
    return f"Swap {name(r1)} for {name(r2)}{p} on each measured output, then Continue."


def acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["zout"], wiring(s["path"])
    why = problem(s)
    if why:
        raise E.MeasureError(why)
    if ctx.pause is None:
        raise E.MeasureError("Output impedance stops for the person at the bench to swap the load: run it from the app.")
    chans = w["channels"]
    fs, n = qa.sample_rate, int(g["fft"])
    r1, r2 = loads_of(s)
    pts = frequencies(g, fs, n)
    if not pts:
        raise E.MeasureError("no frequencies between From and To")
    drive, gen, gain = E._drive_and_level(ctx, "zout", E.PROBE_HZ, chans)
    if drive is None:
        # Set by the generator: read the level once at 1 kHz, on +42 dBV, for the range and the power into load 2.
        E._set_range(ctx, 42)
        rec = qa.record(8192, tone_hz=E.PROBE_HZ, tone_dbv=gen, channels=chans)
        gain = max(E.M.dbv(float(np.sqrt(np.mean((x - x.mean()) ** 2)))) for x in (rec.left, rec.right)) - gen
    # The second pass reads higher when its load is larger: at most by the ratio of the loads (an output impedance far
    # above both), so leave that much room on the range both passes share.
    rin = float(g["rin"])
    up = min(MAX_ROOM_DB, max(0.0, 20 * math.log10(_par(r2, rin) / _par(r1, rin))))
    rng = E.auto_range(qa, gen + gain + up) if g["range"] == "Auto" else int(g["range"])
    E._set_range(ctx, rng)
    passes = []
    for k, load in enumerate((r1, r2)):
        if k == 1:
            v1 = 10 ** ((gen + gain) / 20)
            ctx.pause(swap_text(r1, r2, v1 * v1 / r2 * 2 if r2 > 0 else None),
                      {"from": r1, "to": r2, "measurement": "zout"})
            E._set_range(ctx, rng)
        res = SW.frequency_sweep(qa, pts, gen, n=n, channels=chans, input_range=rng, dwell_s=float(g["dwell"]),
                                 keep_raw=True, should_stop=ctx.should_stop,
                                 progress=lambda i, m, v, k=k: ctx.progress(i + k * m, 2 * m, f"Load {k + 1}: {v:g} Hz"))
        if res.stopped:
            raise E.Cancelled(res.stopped) if res.stopped.startswith("cancelled") else E.MeasureError(res.stopped)
        passes.append(res)
    steps, arrays = [], {}
    for k, res in enumerate(passes, 1):
        arrays[f"L{k}"] = np.stack([st.raw[0].astype(np.float32) for st in res.steps])
        arrays[f"R{k}"] = np.stack([st.raw[1].astype(np.float32) for st in res.steps])
    for a, b in zip(*(p.steps for p in passes)):
        steps.append({"f": a.freq_hz, "dbv": a.level_dbv, "input_range": a.input_range, "start1": int(a.raw[2]),
                      "start2": int(b.raw[2]), "overloaded": bool(a.overloaded or b.overloaded)})
    return E.Raw("zout", fs, arrays, {"channels": chans, "dbv": gen, "load1": r1, "load2": r2, "drive": drive,
                                      "load_ohms": r1, "input_range": rng, "steps": steps, "out_wiring": w["out"],
                                      "in_wiring": w["in"]})


def _phasor(x: np.ndarray, f: float, fs: int, start: int) -> complex:
    """The tone in x against a unit sine at the generator's phase: volts peak, as a complex number."""
    wdw = window("hann", len(x))
    k = np.arange(len(x))
    rot = np.exp(-2j * np.pi * f * k / fs)
    ref = np.sum(np.sin(2 * np.pi * f * (start + k) / fs) * wdw * rot)
    return complex(np.sum(x * wdw * rot) / ref)


def _par(r: float, rin: float) -> float:
    return rin if r <= 0 else r * rin / (r + rin)


def analyse(raw: E.Raw, s: dict) -> dict:
    g, meta, fs = s["zout"], raw.meta, raw.fs
    played = meta.get("channels") or "LR"
    rin = float(g.get("rin", 100e3))
    r1, r2 = float(meta["load1"]), float(meta["load2"])
    p1, p2 = _par(r1, rin), _par(r2, rin)
    nominal = float(g["nominal"])
    steps = meta["steps"]
    f = [st["f"] for st in steps]
    chans, graph, checks, still = {}, {"f": [E.num(x, 4) for x in f]}, [], {}
    zs, spk_name = SPK.speaker_z(g.get("spk", "Off"), s.get("speaker"))
    if zs is None and spk_name:
        checks.append({"level": "warn", "text": spk_name + " Import one (a file, or an Impedance run of this project), or choose a simulated one."})
    if zs is not None:
        graph["spkZ"] = [E.num(float(x), 4) for x in np.abs(zs(np.asarray(f, dtype=float)))]
    for c in "LR":
        if c not in played:
            chans[c] = None
            continue
        v1 = np.array([_phasor(raw.arrays[c + "1"][i].astype(float), st["f"], fs, st["start1"]) for i, st in enumerate(steps)])
        v2 = np.array([_phasor(raw.arrays[c + "2"][i].astype(float), st["f"], fs, st["start2"]) for i, st in enumerate(steps)])
        z = (v2 - v1) / (v1 / p1 - v2 / p2)
        mag, ph = np.abs(z), np.degrees(np.angle(z))
        change = 20 * np.log10(np.abs(v2) / np.abs(v1))
        df = nominal / np.maximum(mag, 1e-12)
        omega = 2 * np.pi * np.asarray(f)
        low = np.asarray(f) <= 2000
        fit_r = float(np.median(z.real[low] if low.any() else z.real))
        fit_l = float(np.sum(z.imag * omega) / np.sum(omega ** 2))
        z1k = E._interp(f, mag, 1000.0)
        worst = int(np.argmax(mag))
        chans[c] = {"z20": E.num(E._interp(f, mag, 20.0), 5), "z1k": E.num(z1k, 5), "z20k": E.num(E._interp(f, mag, 20000.0), 5),
                    "worst": E.num(float(mag[worst]), 5), "worstAt": E.num(f[worst], 4),
                    "df1k": E.num(nominal / z1k, 3) if z1k else None, "dfMin": E.num(float(df.min()), 3),
                    "seriesR": E.num(fit_r, 5), "seriesLuH": E.num(fit_l * 1e6, 4),
                    "change1k": E.num(E._interp(f, change, 1000.0), 5), "changeMin": E.num(float(np.min(np.abs(change))), 5),
                    "watts2": E.num(float(np.max(np.abs(v2) ** 2 / 2 / r2)), 5) if r2 > 0 else None}
        graph[c] = {"mag": [E.num(x, 6) for x in mag], "phase": [E.num(x, 3) for x in ph], "r": [E.num(x, 6) for x in z.real],
                    "x": [E.num(x, 6) for x in z.imag], "df": [E.num(x, 4) for x in df], "change": [E.num(x, 5) for x in change]}
        if zs is not None:
            # into the loudspeaker: the divider its impedance makes with this output's, against 1 kHz
            rel = SPK.response(f, z, zs)
            lo_i, hi_i = int(np.argmin(rel)), int(np.argmax(rel))
            chans[c]["spk"] = {"min": E.num(float(rel[lo_i]), 3), "minAt": E.num(f[lo_i], 4), "max": E.num(float(rel[hi_i]), 3),
                               "maxAt": E.num(f[hi_i], 4), "span": E.num(float(rel[hi_i] - rel[lo_i]), 3)}
            graph[c]["spk"] = [E.num(x, 4) for x in rel]
        side = "left" if c == "L" else "right"
        still[c] = bool(float(np.max(np.abs(change))) < SMALL_CHANGE_DB)
        if still[c]:
            checks.append({"level": "warn", "text": f"The {side} output's level changed by at most {np.max(np.abs(change)):.4f} dB "
                                                    "between the passes: was the load swapped? If it was, the output impedance "
                                                    "is too small to read with these loads (use loads further apart)."})
        elif (p2 < p1) == (float(np.median(change)) > 0):
            checks.append({"level": "bad", "text": f"The {side} output got {'louder' if p2 < p1 else 'quieter'} with the "
                                                   f"{'smaller' if p2 < p1 else 'larger'} load: the loads look swapped the "
                                                   "other way round, or a cable moved between the passes."})
    if any(st["overloaded"] for st in steps):
        checks.append({"level": "bad", "text": "The input clipped in a pass: choose a higher input range."})
    z1 = [chans[c]["z1k"] for c in played if chans.get(c)]
    d1 = [chans[c]["df1k"] for c in played if chans.get(c)]
    if still and all(still.values()):
        summary = "No level change between the loads: was the load swapped?"
    else:
        summary = ("Zout " + " / ".join("—" if v is None else f"{v:.3g}" for v in z1) + " Ω at 1 kHz · damping factor "
                   + " / ".join("—" if v is None else f"{v:.3g}" for v in d1))
    spans = [chans[c]["spk"] for c in played if chans.get(c) and chans[c].get("spk")]
    if spans and not (still and all(still.values())):
        summary += " · into " + spk_name + ": " + " / ".join(f"{x['max']:+.2f} to {x['min']:+.2f}" for x in spans) + " dB"
    return {"meas": "zout", "fs": fs, "channelsPlayed": played, "level": meta["dbv"], "drive": meta.get("drive"),
            "speaker": {"name": spk_name, "refHz": SPK.REF_HZ, "which": g.get("spk")} if zs is not None else None,
            "loads": [r1, r2], "inputOhms": rin, "nominal": nominal, "inputRange": meta.get("input_range"),
            "channels": chans, "graph": graph, "summary": summary, "checks": checks}
