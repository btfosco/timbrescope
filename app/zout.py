"""Output impedance and damping factor: the same tones into two loads, with a pause between for the person at the bench
to swap them. The output's Thevenin impedance follows from how much the level drops:

    V = Vs * R' / (R' + Z),  R' = the load in parallel with the analyzer's input (100 kΩ unbalanced, 200 kΩ balanced)
                                  and the input's and cable's capacitance (zout.cin, where it is typed)
    Z = (V2 - V1) / (V1 Y1 - V2 Y2),  Y = 1 / R'           (complex, per frequency)

Both passes play the same generator level on the same input range, so the analyzer's own gain and delay cancel:
the difference between the passes is the whole measurement. A pass with no load (open) is allowed only on request:
an output transformer with signal on it and no load is how valve amplifiers are damaged."""
from __future__ import annotations

import math
import types
from typing import List, Optional

import numpy as np

from qa403 import sweep as SW
from qa403.acquisitions import acquiring
from qa403.measure import window

from . import engine as E
from . import idle as _idle
from . import speaker as SPK
from . import words as W
from .settings import wiring

SMALL_CHANGE_DB = 0.003          # a level change below this between the passes: the load was probably never swapped
HIGH_Z_OHM = 5000.0              # an output impedance over this at the top of the band wants the input's capacitance counted (zout.cin)
MAX_ROOM_DB = 30.0               # the most room left on the input range for the second pass's rise
SPEAKER_LOAD_MAX_OHM = 16.0      # with no kind of device named: a first load this low or lower stands for a loudspeaker


def loads_of(s: dict):
    """(first load, second load), ohms; 0 is no load (open)."""
    return E.load_ohms(s), float(s["zout"]["load2"])


def problem(s: dict) -> Optional[str]:
    """Why the measurement can't run as set, before anything plays; None if it can."""
    g = s["zout"]
    if s["session"]["dut"] != "device":
        return ("Input impedance measures a device: name it on the Project page." if g.get("side") == "Input"
                else "Output impedance measures a device: name it, and its load, on the Project page.")
    if g.get("side") == "Input":                 # the input's impedance: no load is swapped, a resistor goes in series
        return E.drive_problem("zout", s)
    r1, r2 = loads_of(s)
    if (r1 <= 0 or r2 <= 0) and not g["openOk"]:
        return ("Open-circuit measurement is off: never run a valve amplifier's output transformer unloaded. Name the first "
                "load on the Project page and type the second, or allow a pass with no load (line stages only).")
    if r1 == r2:
        return f"The two loads are the same ({r1:g} Ω): the second must differ from the first."
    return E.drive_problem("zout", s)


def frequencies(g: dict, fs: int, n: int) -> List[float]:
    return E.distinct_bins(E.step_points({"start": g["start"], "stop": g["stop"], "pts": g["pts"], "spacing": "Log"}, "tvf"), fs, n)


def device_of(kind) -> Optional[str]:
    """The kind of device the project is ("amp", "line", "headphone", ...), from the built-in recipe that "What it is"
    (session.kind) names; None when it names none, or a recipe of the user's (the measurement reads only the built-in
    ones)."""
    if not kind or not isinstance(kind, str):
        return None
    from . import canned
    return next((r.get("device") for r in canned.load() if r["id"] == kind), None)


def swap_text(r1: float, r2: float, power_w: Optional[float], device: Optional[str] = None, rated_w: float = 0.0) -> str:
    """The pause between the passes, worded for the kind of device: a power amplifier into a loudspeaker's load (its
    output terminals, the speaker cable), or a line or headphone stage into a load resistor (its output connector, the
    lead to the resistor). device: the project's kind (device_of); none known, the first load says it (16 Ω or less
    stands for a loudspeaker). power_w: the power the highest voltage the first pass read, at any of its tones, puts
    into the second load (V² ÷ R2: the recipe card and the check of Your loads have it at 1 kHz, but a response that rises
    away from 1 kHz puts more into the load there). Into a smaller second load (or after no load) the output falls by
    the output impedance's share at every tone, so that is the most it takes; into a larger one it rises, so that is the
    least, and the most is R2 ÷ R1 times the voltage (an output impedance far above both loads: V² × R2 ÷ R1²). The load
    asked for is rated for twice the most it takes, the common derating of a resistor without a heatsink (_swap_bits).
    rated_w: the second load's rating in Your loads (0 for none listed), at which the second pass stops (acquire).

    The words are the window's (swap_prompt), in its order: what to know first (what the result rests on, the rating,
    how the inputs sense), then what to do."""
    sw = swap_prompt(r1, r2, power_w, device, rated_w)
    return " ".join(list(sw.get("caution") or []) + sw["steps"] + ["Then Continue."])


def _sensing(power_amp: bool) -> str:
    return ("The analyzer's inputs stay on the amplifier's own output terminals, with separate wires from there to the "
            "load: speaker-cable resistance in the sensing path reads as output impedance." if power_amp else
            "The analyzer's inputs stay on the device's own output connector, with a separate lead from there to the load "
            "resistor: a lead's resistance in the sensing path reads as output impedance.")


def _load_error_words(r1: float, r2: float) -> str:
    """How far each load's error carries into the output impedance read, in words, each load named. Z read against Z
    is about (1/R1 - 1/R2) true over (1/R1 - 1/R2) typed, so a load off by x % moves the figure by x % times that
    load's conductance over the difference of the two (8 and 4 Ω: about once for the 8 Ω, 2 times for the 4 Ω). That is
    with no output impedance: with Zo it is 1/(R + Zo) over the difference of 1/(R1 + Zo) and 1/(R2 + Zo), larger for
    both loads; both off in opposite directions add."""
    if r1 <= 0 or r2 <= 0 or abs(1 / r1 - 1 / r2) < 1e-15:
        return "a load a few % off its value puts as much or more into the figure"

    def k(r):
        x = (1 / r) / abs(1 / r1 - 1 / r2)
        # plain figures, never an exponent (8 and 7.99 Ω: 800 times, not 8e+02); a load whose share is under a hundredth
        # of its error puts next to nothing in (8 Ω and 100 kΩ: the 100 kΩ load's 0.00008)
        if x < 0.01:
            return "next to nothing"
        return "about as much" if 0.95 <= x < 1.05 else f"about {W.sig(x, 2)} times that"
    return (f"the {W.ohms(r1)} load a few % off its value puts {k(r1)} into the figure, "
            f"the {W.ohms(r2)} load {k(r2)}")


SOURCE_OHM_PER_LEG = 100.0       # the analyzer's own output impedance, each leg (the QA403's)


def series_prompt(rs: float, balanced: bool) -> dict:
    """The series resistors' stop as the window shows it: series_text's words, one thing to do a line."""
    return {"head": f"a {rs:g} Ω resistor in series with each output", "continueLabel": "Done: resistors in",
            "steps": [f"Put a {rs:g} Ω resistor in series with each generator leg that plays, between the analyzer's output "
                      "and the device's input" + (" (one in OUT+ and one in OUT− of each channel)." if balanced
                                                  else " (in the signal conductor of each channel)."),
                      "Fit it close to the device.", "Leave everything else as it is."],
            "bench": {"series": rs}}


def most_taken(r1: float, r2: float, power_w: float) -> float:
    """The most the second load takes, watts, from the power the first pass's level puts into it (power_w, V² ÷ R2):
    that power where the output falls into it (a smaller load, or after none), else R2 ÷ R1 times the voltage, (R2 ÷
    R1)² times the power (an output impedance far above both loads)."""
    return power_w if (r1 <= 0 or r2 < r1) else power_w * (r2 / r1) ** 2


def _swap_bits(r1: float, r2: float, power_w: Optional[float], rated_w: float = 0.0) -> dict:
    """What the load swap's stop says of the loads, worked out once for its words and its banner alike: each load's
    name, the power the second takes (at most, or at least and up to), the rating asked for (twice the most it takes:
    a load is best run at half its rating), the run's stop at its rating, and what the result rests on (the loads as
    given)."""
    def name(r):
        return "no load (the analyzer's inputs only)" if r <= 0 else f"the {W.ohms(r)} load"
    most = most_taken(r1, r2, power_w) if power_w else 0.0
    takes = (f"it takes at most {W.power(power_w)} at this level" if r1 <= 0 or r2 < r1 else
             f"it takes at least {W.power(power_w)} at this level, more with the output’s own impedance, up to "
             f"{W.power(most)}") if power_w else ""
    stops = f"; the run stops if it passes the {W.power(rated_w)} Saved loads rates it for" if power_w and rated_w > 0 else ""
    rating = (f"rated for at least {W.power(2 * most)}: {takes}, and a load is best run at half its rating{stops}"
              if power_w else "")
    nominal = (f"The result uses the loads as given, {W.ohms(r1)} and {W.ohms(r2)}, not their measured values: "
               f"{_load_error_words(r1, r2)}; more where the output impedance is a sizeable part of the loads, and when "
               "both are off in opposite directions.") if r1 > 0 and r2 > 0 else ""
    return {"name1": name(r1), "name2": name(r2), "rating": rating, "nominal": nominal, "most": most}


def swap_prompt(r1: float, r2: float, power_w: Optional[float], device: Optional[str] = None, rated_w: float = 0.0) -> dict:
    """The load swap's stop as the window shows it, from the same calculation as swap_text (which is these words in
    this order): what to know before the load is touched (what the result rests on, the second load's rating, how the
    analyzer's inputs sense the output, and why), then one thing to do a line."""
    b = _swap_bits(r1, r2, power_w, rated_w)
    rating = [f"The {W.ohms(r2)} load must be {b['rating']}."] if b["rating"] and r2 > 0 else []
    if r2 <= 0:
        return {"head": f"take the {W.ohms(r1)} load off", "bench": {"load": 0.0}, "continueLabel": "Done: load taken off",
                "steps": [f"Take {b['name1']} off each measured output.", "Leave the analyzer's inputs across it."]}
    power_amp = (device == "amp") if device else ((r1 if r1 > 0 else r2) <= SPEAKER_LOAD_MAX_OHM)
    keep = ("Leave the analyzer's inputs on the amplifier's own output terminals, and connect the load by its own wires."
            if power_amp else
            "Leave the analyzer's inputs on the device's own output connector, and connect the load resistor by its own lead.")
    if r1 <= 0:                                        # a load where there was none: how the inputs sense, first
        return {"head": f"second load, {W.ohms(r2)}", "bench": {"load": r2, "sense": True},
                "caution": rating + [_sensing(power_amp)], "continueLabel": "Done: load connected",
                "steps": [f"Connect {b['name2']} across each measured output.", keep]}
    # the head names the stop (a name, not an instruction): what to know first comes before the first "Swap"
    return {"head": f"second load, {W.ohms(r2)}", "bench": {"load": r2, "sense": True},
            "caution": [b["nominal"]] + rating + [_sensing(power_amp)], "continueLabel": "Done: load swapped",
            "steps": [f"Swap {b['name1']} for {b['name2']} on each measured output.", keep]}


def series_text(rs: float, balanced: bool) -> str:
    return (f"Put a {rs:g} Ω resistor in series with each generator leg that plays, between the analyzer's output and the "
            "device's input" + (" (one in OUT+ and one in OUT− of each channel)" if balanced else " (in the signal conductor of each channel)")
            + ", close to the device. Leave everything else as it is, then Continue.")


def _proved(res, retaken: list, missing: list) -> List[float]:
    """A pass's proof (qa403.sweep's prove: each tone's block held its tone, retaken once or left out): its retaken and
    left-out tones added to the run's, and the tones it kept, which the next pass plays, so both passes have the same."""
    if not res.steps:
        raise E.MeasureError(W.minus("Every tone of a pass was left out: none held the tone asked for, even taken again (the first: "
                                     + (res.missing[0]["why"] if res.missing else "nothing measured") + ")."))
    retaken += [f for f in res.retaken if all(abs(f - x) > 1e-6 for x in retaken)]
    missing += [dict(m, why=W.minus(m["why"])) for m in res.missing]
    return [float(st.set_value) for st in res.steps]


def _common(passes: list, retaken: list, missing: list) -> list:
    """The first pass's steps the second kept too (a tone the second left out is left out of both), and the retaken list
    less any tone then left out."""
    kept = {float(st.set_value) for st in passes[-1].steps}
    passes[0].steps = [st for st in passes[0].steps if float(st.set_value) in kept]
    retaken[:] = [f for f in retaken if all(abs(f - m["f"]) > 1e-3 for m in missing)]
    return passes


def _acquire_input(ctx: E.Ctx) -> E.Raw:
    """A device's input impedance, read at its output: the same sweep twice, the second with a known resistor in series
    with the generator. The input and the resistor form a divider, so the output falls by a ratio that gives the
    input's impedance; the device's own gain and response cancel, being the same both times."""
    s, qa = ctx.settings, ctx.qa
    g, w = s["zout"], wiring(s["path"])
    chans = w["channels"]
    fs, n = qa.sample_rate, int(g["fft"])
    rs = float(g["rs"])
    pts = frequencies(g, fs, n)
    if not pts:
        raise E.MeasureError("no frequencies between Start frequency and Stop frequency")
    drive, gen, gain = E._drive_and_level(ctx, "zout", E.PROBE_HZ, chans)
    if drive is None:
        E._set_range(ctx, 42)
        with acquiring(counts=False):
            rec = qa.record(8192, tone_hz=E.PROBE_HZ, tone_dbv=gen, channels=chans)
        gain = max(E.M.dbv(float(np.sqrt(np.mean((x - x.mean()) ** 2)))) for x in (rec.left, rec.right)) - gen
    rng = E.auto_range(qa, gen + gain) if g["range"] == "Auto" else int(g["range"])       # the second pass only reads lower
    E._set_range(ctx, rng)
    passes, retaken, missing = [], [], []
    for k in range(2):
        if k == 1:
            ctx.pause(series_text(rs, w["out"] == "balanced"), dict(series_prompt(rs, w["out"] == "balanced"), measurement="zout",
                                                                    step="series", rs=rs, reads="the pass through the resistors",
                                                                    share=0.5))
            E._set_range(ctx, rng)
        # each pass proves its tones (the first against the gain read at 1 kHz, the second, whose level the resistor
        # lowers, against its own steps) and plays only those the pass before kept
        res = SW.frequency_sweep(qa, pts, gen, n=n, channels=chans, input_range=rng, dwell_s=float(g["dwell"]),
                                 keep_raw=True, should_stop=ctx.should_stop, gain_guess_db=gain if k == 0 else 0.0,
                                 on_step=E.step_feed(ctx, trace="Direct" if k == 0 else "Through the resistor", first="level"),
                                 progress=lambda i, m, v, k=k: ctx.progress(i + k * m, 2 * m, f"{'Direct' if k == 0 else 'Through the resistor'}: {v:g} Hz"),
                                 prove=E.prove_of(s, E.PROBE_HZ if k == 0 else None))
        if res.stopped:
            raise E.Cancelled(res.stopped) if res.stopped.startswith("cancelled") else E.MeasureError(res.stopped)
        pts = _proved(res, retaken, missing)
        passes.append(res)
    _common(passes, retaken, missing)
    steps, arrays = [], {}
    for k, res in enumerate(passes, 1):
        arrays[f"L{k}"] = np.stack([st.raw[0].astype(np.float32) for st in res.steps])
        arrays[f"R{k}"] = np.stack([st.raw[1].astype(np.float32) for st in res.steps])
    for a, b in zip(*(p.steps for p in passes)):
        steps.append({"f": a.freq_hz, "dbv": a.level_dbv, "input_range": a.input_range, "start1": int(a.raw[2]),
                      "start2": int(b.raw[2]), "overloaded": bool(a.overloaded or b.overloaded)})
    return E.Raw("zout", fs, arrays, {"channels": chans, "dbv": gen, "side": "input", "rs": rs, "drive": drive,
                                      "load_ohms": E.load_ohms(s), "load1": E.load_ohms(s), "load2": E.load_ohms(s),
                                      "input_range": rng, "steps": steps, "out_wiring": w["out"], "in_wiring": w["in"],
                                      "retaken": retaken, "missing": missing})


def _analyse_input(raw: E.Raw, s: dict) -> dict:
    meta, fs = raw.meta, raw.fs
    played = meta.get("channels") or "LR"
    legs = 2.0 if meta.get("out_wiring") == "balanced" else 1.0
    rs_total, ro = float(meta["rs"]) * legs, SOURCE_OHM_PER_LEG * legs
    steps = meta["steps"]
    f = np.array([st["f"] for st in steps], dtype=float)
    omega = 2 * np.pi * f
    chans, graph, checks = {}, {"f": [E.num(x, 4) for x in f]}, []
    for c in "LR":
        if c not in played:
            chans[c] = None
            continue
        v1 = np.array([_phasor(raw.arrays[c + "1"][i].astype(float), st["f"], fs, st["start1"]) for i, st in enumerate(steps)])
        v2 = np.array([_phasor(raw.arrays[c + "2"][i].astype(float), st["f"], fs, st["start2"]) for i, st in enumerate(steps)])
        r = v2 / v1                                    # (Zin + Ro) / (Zin + Ro + Rs): the divider the resistor made
        z = rs_total * r / (1 - r) - ro
        mag, ph = np.abs(z), np.degrees(np.angle(z))
        change = 20 * np.log10(np.abs(r))
        y = 1 / z                                      # as a resistance with a capacitance across it
        low = f <= 2000
        gp = float(np.median(y.real[low] if low.any() else y.real))
        cp = float(np.sum(y.imag * omega) / np.sum(omega ** 2))
        z1k = E._interp(f, mag, 1000.0)
        lo_i = int(np.argmin(mag))
        chans[c] = {"z20": E.num(E._interp(f, mag, 20.0), 5), "z1k": E.num(z1k, 5), "z20k": E.num(E._interp(f, mag, 20000.0), 5),
                    "zLo": E.num(float(mag[0]), 5), "zHi": E.num(float(mag[-1]), 5),          # at the series' ends (ends)
                    "worst": E.num(float(mag[lo_i]), 5), "worstAt": E.num(float(f[lo_i]), 4),
                    "rp": E.num(1 / gp, 5) if gp > 0 else None, "cpPf": E.num(cp * 1e12, 1) if cp > 0 else None,
                    "change1k": E.num(E._interp(f, change, 1000.0), 5), "df1k": None, "dfMin": None, "seriesR": None, "seriesLuH": None,
                    "watts2": None}
        graph[c] = {"mag": [E.num(x, 6) for x in mag], "phase": [E.num(x, 3) for x in ph], "r": [E.num(x, 6) for x in z.real],
                    "x": [E.num(x, 6) for x in z.imag], "df": [None] * len(f), "change": [E.num(x, 5) for x in change]}
        side = "left" if c == "L" else "right"
        drop = float(np.median(-change))
        if drop < 0.05:
            checks.append({"level": "warn", "text": f"The {side} output fell by only {drop:.3f} dB with the resistor in: was it put in? If "
                                                    f"it was, the input's impedance is far above {rs_total:g} Ω: use a larger resistor."})
        elif drop > 26:
            checks.append({"level": "warn", "text": f"The {side} output fell by {drop:.0f} dB with the resistor in: the input's impedance is far "
                                                    f"below {rs_total:g} Ω, and what is left is read near the noise. Use a smaller resistor."})
    if any(st["overloaded"] for st in steps):
        checks.append({"level": "bad", "text": "The input clipped in a pass: choose a higher input range."})
    z1 = [chans[c]["z1k"] for c in played if chans.get(c)]

    ohms = W.ohms
    caps = [chans[c]["cpPf"] for c in played if chans.get(c) and chans[c]["cpPf"]]
    summary = ("Input impedance " + " / ".join(ohms(v) for v in z1) + " at 1 kHz"
               + (" · " + " / ".join(f"{v:.0f} pF" for v in caps) + " across it" if caps else ""))
    return {"meas": "zout", "fs": fs, "side": "input", "rs": float(meta["rs"]), "rsTotal": rs_total, "sourceOhms": ro,
            "channelsPlayed": played, "level": meta["dbv"], "drive": meta.get("drive"), "loads": [], "inputOhms": None,
            "nominal": float(s["zout"]["nominal"]), "inputRange": meta.get("input_range"), "speaker": None,
            "ends": E.series_ends(f, s["zout"]), "channels": chans, "graph": graph,
            "summary": summary + E.proof_note(meta), "checks": checks + E.proof_checks(meta, meas="zout"),
            "retaken": list(meta.get("retaken") or []), "missing": list(meta.get("missing") or [])}


def acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["zout"], wiring(s["path"])
    why = problem(s)
    if why:
        raise E.MeasureError(why)
    if ctx.pause is None:
        raise E.MeasureError("Output impedance stops for the person at the bench to swap the load: run it from the app.")
    if g.get("side") == "Input":
        return _acquire_input(ctx)
    chans = w["channels"]
    fs, n = qa.sample_rate, int(g["fft"])
    r1, r2 = loads_of(s)
    pts = frequencies(g, fs, n)
    if not pts:
        raise E.MeasureError("no frequencies between Start frequency and Stop frequency")
    drive, gen, gain = E._drive_and_level(ctx, "zout", E.PROBE_HZ, chans)
    if drive is None:
        # Set by the generator: read the level once at 1 kHz, on +42 dBV, for the range and the power into load 2.
        E._set_range(ctx, 42)
        with acquiring(counts=False):
            rec = qa.record(8192, tone_hz=E.PROBE_HZ, tone_dbv=gen, channels=chans)
        gain = max(E.M.dbv(float(np.sqrt(np.mean((x - x.mean()) ** 2)))) for x in (rec.left, rec.right)) - gen
    lim, lim_why = E.parts_limit(s)
    if lim is not None and gen + gain > lim + 0.1:
        # a level set at the generator turns out to drive the first load past what the bench's parts are rated for:
        # refused before the sweeps play it at every frequency (and the second load gets as much again)
        vo = 10 ** ((gen + gain) / 20)
        raise E.MeasureError(f"At {gen:+.1f} dBV from the generator the output reads {vo:.3g} V RMS"
                             + (f", {vo * vo / r1:.3g} W into the {W.ohms(r1)} load" if r1 > 0 else "")
                             + f": more than {lim_why}. Lower the level, or fit a part rated for it.")
    # The second pass reads higher when its load is larger: at most by the ratio of the loads (an output impedance far
    # above both), so leave that much room on the range both passes share.
    rin = float(g["rin"])
    up = min(MAX_ROOM_DB, max(0.0, 20 * math.log10(_par(r2, rin) / _par(r1, rin))))
    rng = E.auto_range(qa, gen + gain + up) if g["range"] == "Auto" else int(g["range"])
    E._set_range(ctx, rng)
    # the second load's rating in Your loads (the controller's `_load2Watts`, 0 for none listed): the second pass stops at
    # the level that puts it into the load, since into a larger load the output's own impedance raises the voltage the
    # first pass set, up to R2 ÷ R1 times (a current source), past what the first pass's level would put into it
    w2 = float(s.get("_load2Watts") or 0.0)
    stop2 = 10 * math.log10(w2 * r2) if w2 > 0 and r2 > 0 else None
    passes, retaken, missing = [], [], []
    for k, load in enumerate((r1, r2)):
        if k == 1:
            _hold_second_pass(qa, passes[0], chans, gen, r1, r2, rin)
            # the highest level the first pass read, at any tone and on either output: the second pass plays the same
            # generator level, so where the response rises away from 1 kHz the second load takes more there than the
            # level read at 1 kHz would put into it
            v1 = max([10 ** (rd.fundamental_dbv / 20) for st in passes[0].steps for rd in st.readings.values()
                      if rd is not None and rd.fundamental_dbv is not None and math.isfinite(rd.fundamental_dbv)]
                     + [10 ** ((gen + gain) / 20)])
            dev = device_of((s.get("session") or {}).get("kind"))
            ctx.pause(swap_text(r1, r2, v1 * v1 / r2 if r2 > 0 else None, dev, w2),
                      dict(swap_prompt(r1, r2, v1 * v1 / r2 if r2 > 0 else None, dev, w2), **{"from": r1, "to": r2},
                           measurement="zout", reads=f"the second pass, into {'no load' if r2 <= 0 else W.ohms(r2)}",
                           share=0.5))
            E._set_range(ctx, rng)
        # each pass proves its tones (the first against the gain read at 1 kHz, the second, whose level the load swap
        # moves, against its own steps) and plays only those the pass before kept
        # (the second pass's gain guess is the first's: nothing proves against it there, its gainHz being None, but the
        # stop at the second load's rating expects its first tone at the level the first pass set)
        res = SW.frequency_sweep(qa, pts, gen, n=n, channels=chans, input_range=rng, dwell_s=float(g["dwell"]),
                                 keep_raw=True, should_stop=ctx.should_stop, gain_guess_db=gain,
                                 stop_level_dbv=stop2 if k == 1 else None,
                                 on_step=E.step_feed(ctx, trace=f"Load {k + 1}", first="level"),
                                 progress=lambda i, m, v, k=k: ctx.progress(i + k * m, 2 * m, f"Load {k + 1}: {v:g} Hz"),
                                 prove=E.prove_of(s, E.PROBE_HZ if k == 0 else None))
        if k == 1 and res.stop_reason == "level":
            raise E.MeasureError(_over_rating_words(res, r1, r2, w2, gen + gain))
        if res.stopped:
            raise E.Cancelled(res.stopped) if res.stopped.startswith("cancelled") else E.MeasureError(res.stopped)
        pts = _proved(res, retaken, missing)
        passes.append(res)
    _common(passes, retaken, missing)
    steps, arrays = [], {}
    for k, res in enumerate(passes, 1):
        arrays[f"L{k}"] = np.stack([st.raw[0].astype(np.float32) for st in res.steps])
        arrays[f"R{k}"] = np.stack([st.raw[1].astype(np.float32) for st in res.steps])
    for a, b in zip(*(p.steps for p in passes)):
        steps.append({"f": a.freq_hz, "dbv": a.level_dbv, "input_range": a.input_range, "start1": int(a.raw[2]),
                      "start2": int(b.raw[2]), "overloaded": bool(a.overloaded or b.overloaded)})
    return E.Raw("zout", fs, arrays, {"channels": chans, "dbv": gen, "load1": r1, "load2": r2, "drive": drive,
                                      "load_ohms": r1, "input_range": rng, "steps": steps, "out_wiring": w["out"],
                                      "in_wiring": w["in"], "retaken": retaken, "missing": missing})


def _hold_second_pass(qa, first, chans: str, gen: float, r1: float, r2: float, rin: float) -> None:
    """Before the load is swapped: each input that doesn't play held to the line (app.idle) by what it read at every tone
    of the first pass, the output raised by the most the second load can raise it (the loads' true ratio against the
    input's impedance, not the range's allowance). MeasureError where one would pass it, or a reading couldn't be read."""
    rise = max(0.0, 20 * math.log10(_par(r2, rin) / _par(r1, rin)))
    if not _idle.idle_of(chans):
        return
    peak = _idle.sine_peak(gen)
    worst = None
    for st in first.steps:
        raw = st.raw if st.raw is not None else (None, None)
        rec = types.SimpleNamespace(left=raw[0], right=raw[1], fs=qa.sample_rate, input_range=st.input_range,
                                    overloaded=bool(st.overloaded))
        n = int(st.n) * int(st.averages or 1) if st.n else None              # the length it was recorded at
        hit = _idle.figure(_idle.look(qa, rec, chans, peak, [st.freq_hz], n), peak * 10 ** (rise / 20))
        if hit is not None and (hit[1] is None or worst is None or (worst[1] is not None and hit[1] > worst[1])):
            worst = hit
    if worst is not None:
        into = "no load" if r2 <= 0 else W.ohms(r2)
        raise E.MeasureError(_idle.refusal(f"the second pass, into {into}, which can raise the output by up to {rise:.1f} dB,",
                                           *worst, quietest="the first pass"))


def _over_rating_words(res, r1: float, r2: float, w2: float, first_dbv: float) -> str:
    """Why the second pass stopped at the second load's rating: the highest level its last step read, at that tone (or,
    stopped before its first tone, the level the first pass set at 1 kHz, which it expected there), and the power that
    puts into the load."""
    reads = [(rd.level_dbv, st.freq_hz) for st in res.steps[-1:] for rd in st.readings.values()
             if rd is not None and rd.level_dbv is not None and math.isfinite(rd.level_dbv)]
    dbv, f = max(reads) if reads else (first_dbv, E.PROBE_HZ)
    v = 10 ** (dbv / 20)
    why = "Into a larger load the output's own impedance raises the voltage the first pass set. " if 0 < r1 < r2 else ""
    return (f"Into the {W.ohms(r2)} second load the output {'reached' if reads else 'was to reach'} {W.sig(v)} V RMS "
            f"({W.power(v * v / r2)}) at {W.hz(f)}, more than the {W.power(w2)} Saved loads rates it for: stopped. {why}"
            "Fit a load rated for more, or lower the level.")


def _phasor(x: np.ndarray, f: float, fs: int, start: int) -> complex:
    """The tone in x against a unit sine at the generator's phase: volts peak, as a complex number."""
    wdw = window("hann", len(x))
    k = np.arange(len(x))
    rot = np.exp(-2j * np.pi * f * k / fs)
    ref = np.sum(np.sin(2 * np.pi * f * (start + k) / fs) * wdw * rot)
    return complex(np.sum(x * wdw * rot) / ref)


def _par(r: float, rin: float) -> float:
    return rin if r <= 0 else r * rin / (r + rin)


def _admittance(r: float, rin: float, c_f: float, f: np.ndarray) -> np.ndarray:
    """The load as the output sees it, per frequency: the load (none when r <= 0) with the analyzer's input across it
    and the input's and cable's capacitance (a shared shunt looks like one at the source, so any pair of loads reads
    the same error without it: 38 kohm read 10 % low at 10 kHz and 28 % at 20 kHz with 200 pF)."""
    g = (0.0 if r <= 0 else 1.0 / r) + 1.0 / rin
    return g + 2j * np.pi * np.asarray(f, dtype=float) * c_f


def analyse(raw: E.Raw, s: dict) -> dict:
    if raw.meta.get("side") == "input":
        return _analyse_input(raw, s)
    g, meta, fs = s["zout"], raw.meta, raw.fs
    played = meta.get("channels") or "LR"
    rin = float(g.get("rin", 100e3))
    cin = float(g.get("cin", 0.0)) * 1e-12
    r1, r2 = float(meta["load1"]), float(meta["load2"])
    nominal = float(g["nominal"])
    steps = meta["steps"]
    f = [st["f"] for st in steps]
    y1, y2 = _admittance(r1, rin, cin, f), _admittance(r2, rin, cin, f)
    p1, p2 = _par(r1, rin), _par(r2, rin)                  # the loads as resistances, for the words below
    chans, graph, checks, still = {}, {"f": [E.num(x, 4) for x in f]}, [], {}
    zs, spk_name = SPK.speaker_z(g.get("spk", "Off"), s.get("speaker"))
    if zs is None and spk_name:
        checks.append({"level": "warn", "text": spk_name + " Import one (a file, or an Impedance run of this project), or choose a simulated one."})
    spk_in, spk_ref = None, SPK.REF_HZ
    if zs is not None:
        # the tones the loudspeaker's impedance is known at: an imported curve's own range (5 % of slack at each end);
        # beyond it the curve only holds its end values, so nothing is predicted there
        fa = np.asarray(f, dtype=float)
        cov = SPK.covered(g.get("spk", "Off"), s.get("speaker"))
        spk_in = np.ones(len(fa), dtype=bool) if cov is None else (fa >= cov[0] / 1.05) & (fa <= cov[1] * 1.05)
        if not spk_in.any():
            checks.append({"level": "warn", "text": f"The imported curve covers {W.hz(cov[0])} to {W.hz(cov[1])}: none of the sweep's tones lie "
                                                    "inside it, so there is no prediction into the loudspeaker."})
            zs = None
        else:
            spk_ref = SPK.ref_hz(fa[spk_in], *(cov or (None, None)))
            if cov is not None and not spk_in.all():
                checks.append({"level": "warn", "text": f"The imported curve covers {W.hz(cov[0])} to {W.hz(cov[1])}: {int((~spk_in).sum())} of "
                                                        f"{len(fa)} tones lie outside it and are left out of the prediction."})
            if spk_ref != SPK.REF_HZ:
                what = "sweep" if not (fa[0] <= SPK.REF_HZ <= fa[-1]) else "imported curve"
                checks.append({"level": "warn", "text": f"The {what} doesn't reach 1 kHz: the response into {spk_name} is against its value "
                                                        f"at {W.hz(spk_ref)}."})
            graph["spkZ"] = [E.num(float(x), 4) if k else None for x, k in zip(np.abs(zs(fa)), spk_in)]
    for c in "LR":
        if c not in played:
            chans[c] = None
            continue
        v1 = np.array([_phasor(raw.arrays[c + "1"][i].astype(float), st["f"], fs, st["start1"]) for i, st in enumerate(steps)])
        v2 = np.array([_phasor(raw.arrays[c + "2"][i].astype(float), st["f"], fs, st["start2"]) for i, st in enumerate(steps)])
        z = (v2 - v1) / (v1 * y1 - v2 * y2)
        top1 = float(np.max(np.abs(v1))) / math.sqrt(2)          # the highest output on the first load, volts RMS
        mag, ph = np.abs(z), np.degrees(np.angle(z))
        change = 20 * np.log10(np.abs(v2) / np.abs(v1))
        df = nominal / np.maximum(mag, 1e-12)
        # AP's scalar form from the two levels alone, Z = R (|V_open| / |V_load| - 1) generalised to two loads (their
        # resistances, the analyzer's input across them): the same as |Z| for a resistive output, far from it where the
        # output is inductive (0.01 + j0.126 ohm at 20 kHz: |Z| gives DF 63, the scalar form about 730), so published
        # APx figures above a few kHz match this one
        a1, a2 = np.abs(v1), np.abs(v2)
        den = a1 / p1 - a2 / p2
        z_scalar = np.where(np.abs(den) > 1e-15, (a2 - a1) / np.where(np.abs(den) > 1e-15, den, 1.0), np.nan)
        df_scalar = nominal / np.maximum(np.abs(z_scalar), 1e-12)
        scalar_form = str(g.get("dfForm", "Complex |Z|")).startswith("Scalar")
        omega = 2 * np.pi * np.asarray(f)
        low = np.asarray(f) <= 2000
        fit_r = float(np.median(z.real[low] if low.any() else z.real))
        fit_l = float(np.sum(z.imag * omega) / np.sum(omega ** 2))
        if cin <= 0 and float(np.max(mag[np.asarray(f) >= 5000.0])) > HIGH_Z_OHM if (np.asarray(f) >= 5000.0).any() else False:
            checks.append({"level": "warn", "text": f"IN {c}: the output impedance reads over {HIGH_Z_OHM / 1000:g} kΩ at the top of the band and no input or cable "
                                                    "capacitance is typed under Analysis: a shunt both loads share reads as part of the output (200 pF: 10 % low at "
                                                    "10 kHz for 38 kΩ, 28 % at 20 kHz). Type what the analyzer's input and the cable amount to."})
        z1k = E._interp(f, mag, 1000.0)
        worst = int(np.argmax(mag))
        zs1k = E._interp(f, np.nan_to_num(np.abs(z_scalar), nan=1e12), 1000.0)
        chans[c] = {"z20": E.num(E._interp(f, mag, 20.0), 5), "z1k": E.num(z1k, 5), "z20k": E.num(E._interp(f, mag, 20000.0), 5),
                    "zLo": E.num(float(mag[0]), 5), "zHi": E.num(float(mag[-1]), 5),          # at the series' ends (ends)
                    "worst": E.num(float(mag[worst]), 5), "worstAt": E.num(f[worst], 4),
                    # the tile's damping factor: the chosen form; both kept beside it
                    "df1k": E.num((nominal / zs1k) if scalar_form else (nominal / z1k), 3) if z1k and zs1k else None,
                    "dfMin": E.num(float(np.nanmin(df_scalar)) if scalar_form else float(df.min()), 3),
                    "dfComplex1k": E.num(nominal / z1k, 3) if z1k else None, "dfComplexMin": E.num(float(df.min()), 3),
                    "dfScalar1k": E.num(nominal / zs1k, 3) if zs1k else None, "dfScalarMin": E.num(float(np.nanmin(df_scalar)), 3),
                    "zScalar1k": E.num(zs1k, 5), "dfForm": "scalar" if scalar_form else "complex",
                    "seriesR": E.num(fit_r, 5), "seriesLuH": E.num(fit_l * 1e6, 4),
                    "change1k": E.num(E._interp(f, change, 1000.0), 5), "changeMin": E.num(float(np.min(np.abs(change))), 5),
                    "watts2": E.num(float(np.max(np.abs(v2) ** 2 / 2 / r2)), 5) if r2 > 0 else None,
                    # the first pass's output on the first load (the one the Project page names and rates), dBV: the
                    # run's check against the load's rating reads it
                    "level": E.num(20 * math.log10(top1), 3) if top1 > 0 else None}
        graph[c] = {"mag": [E.num(x, 6) for x in mag], "phase": [E.num(x, 3) for x in ph], "r": [E.num(x, 6) for x in z.real],
                    "x": [E.num(x, 6) for x in z.imag], "df": [E.num(x, 4) for x in df], "change": [E.num(x, 5) for x in change]}
        if zs is not None:
            # into the loudspeaker: the divider its impedance makes with this output's, against spk_ref; with the
            # amplifier's own open-circuit response (its e.m.f., from the first pass's level and the loads' divider) in
            emf = 20 * np.log10(np.abs(v1 * (1 + z / p1)))
            rel_div = SPK.response(f, z, zs, ref=spk_ref)
            rel = SPK.response(f, z, zs, emf_db=emf, ref=spk_ref)
            # highest and lowest over the tones the curve covers only
            lo_i, hi_i = (int(np.argmin(np.where(spk_in, rel, np.inf))), int(np.argmax(np.where(spk_in, rel, -np.inf))))
            chans[c]["spk"] = {"min": E.num(float(rel[lo_i]), 3), "minAt": E.num(f[lo_i], 4), "max": E.num(float(rel[hi_i]), 3),
                               "maxAt": E.num(f[hi_i], 4), "span": E.num(float(rel[hi_i] - rel[lo_i]), 3),
                               "dividerSpan": E.num(float(rel_div[spk_in].max() - rel_div[spk_in].min()), 3)}
            graph[c]["spk"] = [E.num(x, 4) if k else None for x, k in zip(rel, spk_in)]
            graph[c]["spkDivider"] = [E.num(x, 4) if k else None for x, k in zip(rel_div, spk_in)]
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
        summary = ("Zout " + " / ".join("—" if v is None else W.sig(v) for v in z1) + " Ω at 1 kHz · damping factor "
                   + " / ".join("—" if v is None else W.sig(v) for v in d1))
    spans = [chans[c]["spk"] for c in played if chans.get(c) and chans[c].get("spk")]
    if spans and not (still and all(still.values())):
        summary += W.minus(" · into " + spk_name + ": " + " / ".join(f"{x['max']:+.2f} to {x['min']:+.2f}" for x in spans) + " dB")
    return {"meas": "zout", "fs": fs, "channelsPlayed": played, "level": meta["dbv"], "drive": meta.get("drive"),
            "speaker": {"name": spk_name, "refHz": E.num(spk_ref, 4), "which": g.get("spk"),
                        "covered": [E.num(float(f[int(np.argmax(spk_in))]), 4), E.num(float(f[len(f) - 1 - int(np.argmax(spk_in[::-1]))]), 4)]}
            if zs is not None else None,
            "loads": [r1, r2], "inputOhms": rin, "nominal": nominal, "inputRange": meta.get("input_range"),
            "ends": E.series_ends(f, g), "channels": chans, "graph": graph,
            "summary": summary + E.proof_note(meta), "checks": checks + E.proof_checks(meta, meas="zout"),
            "retaken": list(meta.get("retaken") or []), "missing": list(meta.get("missing") or [])}
