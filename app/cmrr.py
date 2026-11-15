"""Common-mode rejection of a balanced input, against frequency, in two passes.

Pass 1, wired as usual: the tones go in across the two legs (differential), and the output's level at each is read.
Then the app stops and asks for a rewiring: both legs of the device's input tied together and fed from one generator
leg, the device's ground to the analyzer's. Pass 2 plays the same tones into both legs at once (common mode); a perfect
balanced input puts out nothing. CMRR is how much less comes out for the same voltage in:

    CMRR = (output / input, differential) / (output / input, common mode), in dB.

With the outputs wired balanced, one leg carries half the differential voltage, so the common-mode pass drives 6 dB
less than the first; that is taken into account. The second pass is read as a harmonic is (the tone's lobe less the
noise beside it); under 6 dB clear of the floor it is reported as better than the floor allows.

IEC 60268-3 also asks for the test with 10 ohms in series with one leg (a source that isn't perfectly balanced): put
the resistor in for the second pass to measure that.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional

import numpy as np

from qa403 import measure as M
from qa403 import sweep as SW

from . import engine as E
from .settings import wiring

WINDOW = "hann"
SEEN = 7.0                     # the common-mode tone counts 9 dB clear of its floor (noise alone passes once in 10,000 steps; at 6 dB once in 150)
MAINS = (50.0, 60.0)


def rewire_text(out_wiring: str) -> str:
    leg = "OUT+" if out_wiring == "balanced" else "the output's centre pin"
    return (f"Tie the two legs of the device's input together and feed both from {leg} of the analyzer, the device's "
            "ground to the analyzer's ground (the shell). Leave its output on the analyzer's inputs as it is. Then Continue.")


def frequencies(g: dict, fs: int, n: int) -> List[float]:
    return E.distinct_bins(E.step_points({"start": g["start"], "stop": g["stop"], "pts": g["pts"], "spacing": "Log"}, "tvf"), fs, n)


def _tone(x: np.ndarray, f: float, fs: int):
    """(power, floor power) of the tone at f in x: the lobe's power less the noise beside it."""
    sp = M.spectrum(x, fs, WINDOW)
    lobe = M._LOBE[WINDOW]
    k = int(round(f / sp.bin_hz))
    raw = float(sp.pwr[max(k - lobe, 1):k + lobe + 1].sum())
    noise = (2 * lobe + 1) * M._local_noise(sp.pwr, k, lobe) / M._median_factor(sp.averages)
    return max(raw - noise, 0.0), noise


def acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["cmrr"], wiring(s["path"])
    if ctx.pause is None:
        raise E.MeasureError("Common-mode rejection stops for the person at the bench to rewire the input: run it from the app.")
    chans = w["channels"]
    fs, n = qa.sample_rate, int(g["fft"])
    gen = float(g["level"])
    pts = frequencies(g, fs, n)
    if not pts:
        raise E.MeasureError("no frequencies between From and To")
    # a tone on a mains multiple would read the device's own hum as the common-mode tone: moved a few bins off it
    pts, moved = E.off_mains(pts, fs, n, float(s["noise"]["mains"]))
    passes = []
    for k in range(2):
        if k == 1:
            ctx.pause(rewire_text(w["out"]), {"measurement": "cmrr", "step": "common mode"})
        # the first pass picks its ranges as it goes; the second reads something small on the most sensitive range
        # that doesn't clip (the rejected signal: far under the first pass's level)
        res = SW.frequency_sweep(qa, pts, gen, n=n, channels=chans, input_range="auto" if g["range"] == "Auto" else int(g["range"]),
                                 gain_guess_db=0.0 if k == 0 else -40.0, dwell_s=float(g["dwell"]), keep_raw=True,
                                 should_stop=ctx.should_stop, stop_level_dbv=E.input_limit_dbv(s),
                                 on_step=E.step_feed(ctx, trace="Differential" if k == 0 else "Common mode", first="level"),
                                 progress=lambda i, m, v, k=k: ctx.progress(i + k * m, 2 * m, ("Differential" if k == 0 else "Common mode") + f": {v:g} Hz"))
        if res.stopped:
            raise E.Cancelled(res.stopped) if res.stopped.startswith("cancelled") else E.MeasureError(res.stopped)
        passes.append(res)
    arrays, steps = {}, []
    for k, res in enumerate(passes, 1):
        arrays[f"L{k}"] = np.stack([st.raw[0].astype(np.float32) for st in res.steps])
        arrays[f"R{k}"] = np.stack([st.raw[1].astype(np.float32) for st in res.steps])
    for a, b in zip(*(p.steps for p in passes)):
        steps.append({"f": a.freq_hz, "dbv": a.level_dbv, "range1": a.input_range, "range2": b.input_range,
                      "overloaded": bool(a.overloaded or b.overloaded)})
    return E.Raw("cmrr", fs, arrays, {"channels": chans, "dbv": gen, "steps": steps, "out_wiring": w["out"], "in_wiring": w["in"],
                                      "cm_drive_db": -6.0206 if w["out"] == "balanced" else 0.0, "load_ohms": E.load_ohms(s), "moved": moved})


def analyse(raw: E.Raw, s: dict) -> dict:
    meta, fs = raw.meta, raw.fs
    played = meta.get("channels") or "LR"
    cm_drive = float(meta.get("cm_drive_db", 0.0))          # the common-mode pass's input against the differential one's
    chans: Dict[str, Optional[dict]] = {}
    graph = {"f": [E.num(st["f"], 4) for st in meta["steps"]]}
    f = np.array(graph["f"], dtype=float)
    for c in "LR":
        if c not in played:
            chans[c], graph[c] = None, None
            continue
        db, floor, gain_d, gain_c = [], [], [], []
        for i, st in enumerate(meta["steps"]):
            pd, _ = _tone(raw.arrays[c + "1"][i].astype(float), st["f"], fs)
            pc, nc = _tone(raw.arrays[c + "2"][i].astype(float), st["f"], fs)
            gd = M.db_power(pd) - st["dbv"] if pd > 0 else None
            seen = pc > SEEN * nc and pd > 0
            gain_d.append(E.num(gd, 3))
            gain_c.append(E.num(M.db_power(pc) - (st["dbv"] + cm_drive), 2) if seen else None)
            db.append(E.num(gd - (M.db_power(pc) - (st["dbv"] + cm_drive)), 2) if seen and gd is not None else None)
            # the most the floor lets this step read: a rejection better than that reads "more than". The common-mode
            # tone counts only SEEN times its floor over it, so an uncounted one can still be floor x (1 + SEEN): the
            # floor alone overstated the bound by 6 dB
            floor.append(E.num(gd - (M.db_power(nc * (1.0 + SEEN)) - (st["dbv"] + cm_drive)), 1) if gd is not None and nc > 0 else None)
        graph[c] = {"cmrr": db, "floor": floor, "gainDiff": gain_d, "gainCm": gain_c}

        def at(hz, db=db, floor=floor):
            """The rejection at hz, read between the tones either side (log frequency), as the Crosstalk page reads its
            marks; a bound where either is under the floor. The nearest tone, labelled with the frequency asked, was
            1.25 kHz for 'At 1 kHz' and 12.5 kHz for 'At 10 kHz' on the default list."""
            if not len(f) or hz < f[0] / 1.06 or hz > f[-1] * 1.06:
                return None
            j = int(np.searchsorted(f, hz))
            pair = [i for i in (j - 1, j) if 0 <= i < len(f)]
            if not pair:
                return None
            if any(db[i] is None for i in pair):
                fl = [floor[i] for i in pair if floor[i] is not None]
                return {"hz": hz, "db": None, "floor": min(fl) if fl else None, "tones": [E.num(float(f[i]), 4) for i in pair]}
            v = E._interp(f, [x if x is not None else 0.0 for x in db], hz)
            return {"hz": hz, "db": E.num(v, 2), "floor": None, "tones": [E.num(float(f[i]), 4) for i in pair]}
        seen = [(v, graph["f"][i]) for i, v in enumerate(db) if v is not None]
        unc = [(fl, graph["f"][i]) for i, (v, fl) in enumerate(zip(db, floor)) if v is None and fl is not None]   # bounds where nothing came through
        # the lowest: the lower of the lowest counted rejection and the lowest uncounted bound (more than), and which
        low_seen, low_unc = (min(seen) if seen else None), (min(unc) if unc else None)
        if low_seen is not None and (low_unc is None or low_seen[0] <= low_unc[0]):
            worst = {"db": low_seen[0], "hz": low_seen[1], "bound": False}
        elif low_seen is not None:                     # something came through, but an uncounted tone's bound is lower
            worst = {"db": low_unc[0], "hz": low_unc[1], "bound": True}
        else:
            worst = None                               # nothing came through anywhere: more than floorWorst
        chans[c] = {"worst": worst, "counted": len(seen),
                    "floorWorst": low_unc[0] if low_unc is not None else None,
                    "at50": at(50.0), "at60": at(60.0), "at1k": at(1000.0), "at10k": at(10000.0), "at20k": at(20000.0)}
    checks = []
    if any(st["overloaded"] for st in meta["steps"]):
        checks.append({"level": "bad", "text": "The input clipped: choose a higher input range."})
    if all(chans[c] is None or chans[c]["counted"] == 0 for c in "LR"):
        checks.append({"level": "ok", "text": "Nothing came through in the common-mode pass clear of the floor: the rejection is "
                                              "better than this level and FFT size can read."})
    if meta.get("moved"):
        mv = meta["moved"]
        checks.append({"level": "ok", "text": (f"{len(mv)} tone{'s' if len(mv) > 1 else ''} moved off a multiple of the mains, so the device's own hum "
                                               "isn't read as the common-mode tone: " + ", ".join(f"{a:.4g} → {b:.4g} Hz" for a, b in mv[:4]) + (", …" if len(mv) > 4 else ""))})
    low = [c for c in played if chans[c] and chans[c]["worst"] and not chans[c]["worst"]["bound"] and chans[c]["worst"]["db"] < 10]
    if low:
        checks.append({"level": "warn", "text": "The second pass reads about what the first did: was the input rewired for common "
                                                "mode (both legs tied together, fed from one generator leg)?"})

    def fmt(c):
        ch = chans[c]
        if ch["worst"] is None:
            return "more than " + (f"{ch['floorWorst']:.0f}" if ch["floorWorst"] is not None else "—")
        if ch["worst"]["bound"]:
            return f"more than {ch['worst']['db']:.0f} at {_hz(ch['worst']['hz'])} (a bound: the floor there)"
        return f"{ch['worst']['db']:.1f} at {_hz(ch['worst']['hz'])}"
    return {"meas": "cmrr", "fs": fs, "level": meta["dbv"], "channelsPlayed": played, "cmDriveDb": E.num(cm_drive, 2),
            "loadOhms": meta.get("load_ohms") or None, "channels": chans, "graph": graph,
            "summary": "CMRR, lowest: " + " / ".join(fmt(c) for c in played) + " dB", "checks": checks}


def _hz(f: float) -> str:
    return f"{f / 1000:g} kHz" if f >= 1000 else f"{f:g} Hz"
