"""Intermodulation distortion: two tones at once, and the products a nonlinear device makes between them, which a
single tone's harmonics can miss (they fall where nothing else does, often inside the band).

  SMPTE (RP120)  60 Hz + 7 kHz, 4:1    the sidebands 7 kHz ± n x 60 Hz, n = 1..4, against the 7 kHz tone
  DIN (45403)    250 Hz + 8 kHz, 4:1   the same, around 8 kHz
  CCIF (ITU-R)   19 + 20 kHz, 1:1      d2 at 1 kHz (f2 - f1) and d3 at 18 and 21 kHz (2f1 - f2, 2f2 - f1), against one tone

The level is the composite's peak, given as the sine with the same peak (as the APx500 sets it): the ceiling is a
peak, and a two-tone signal at "0 dBV" peaks where a 0 dBV sine does. Every product is read like a harmonic, its lobe's
power less the noise beside it, and none is claimed within 3 dB of the floor. IMD is the products' RMS sum against the
reference tone (each counted only 6 dB clear of its floor, so a clean device reads "under" the floor's own sum); d2 and d3 are the second- and third-order products alone. Both tones are bin-centred for the block.
A sweep steps the level (by the generator, or at the device's output from a probe of the gain) and can stop at an IMD
limit, as the level sweep does at THD+N."""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

import numpy as np

from qa403 import measure as M
from qa403 import signals
from qa403 import sweep as SW

from . import engine as E
from .settings import CEILING_DBV, wiring

STANDARDS = {"SMPTE": (60.0, 7000.0, 4.0), "DIN": (250.0, 8000.0, 4.0), "CCIF": (19000.0, 20000.0, 1.0)}
WINDOW = "blackmanharris"
SIDEBANDS = 4                  # SMPTE and DIN: 7 kHz +/- n x 60 Hz up to n = 4 (2nd to 5th order)
SEEN = 3.0                     # a product counts when its power, the floor taken off, is 3 x the floor's (6 dB above):
                               # with eight products to read, 3 dB lets the noise pass for one too often


def tones(std: str, fs: int, n: int) -> Tuple[float, float, float]:
    f1, f2, ratio = STANDARDS[std]
    return signals.bin_centred(f1, fs, n), signals.bin_centred(f2, fs, n), ratio


def amplitudes(level_dbv: float, ratio: float) -> Tuple[float, float]:
    """Each tone's peak volts for a composite peaking where a sine of level_dbv does."""
    peak = math.sqrt(2) * 10 ** (level_dbv / 20)
    return peak * ratio / (ratio + 1), peak / (ratio + 1)


def products(std: str, f1: float, f2: float, fs: int) -> List[Tuple[str, float, int]]:
    """(name, Hz, order) of the products read."""
    if std == "CCIF":
        out = [("d2", f2 - f1, 2), ("d3 low", 2 * f1 - f2, 3), ("d3 high", 2 * f2 - f1, 3)]
    else:
        out = []
        for n in range(1, SIDEBANDS + 1):
            out += [(f"{n + 1}, −{n}×", f2 - n * f1, n + 1), (f"{n + 1}, +{n}×", f2 + n * f1, n + 1)]
    return [p for p in out if 0 < p[1] < 0.45 * fs]


def _read(sp: M.Spectrum, f: float) -> Tuple[float, float]:
    """(power less the noise beside it, the noise in the lobe) at f: volts squared."""
    lobe = M._LOBE[WINDOW]
    k = int(round(f / sp.bin_hz))
    a = max(k - 1, 1)
    k = a + int(np.argmax(sp.amp[a:k + 2]))
    raw = float(sp.pwr[max(k - lobe, 1):k + lobe + 1].sum())
    noise = (2 * lobe + 1) * M._local_noise(sp.pwr, k, lobe) / M._median_factor(sp.averages)
    return max(raw - noise, 0.0), noise


def analyse_block(x: np.ndarray, fs: int, std: str, f1: float, f2: float) -> dict:
    sp = M.spectrum(x, fs, WINDOW)
    p1, _ = _read(sp, f1)
    p2, _ = _read(sp, f2)
    ref = p2 if std != "CCIF" else p1                 # the high tone; for CCIF either (equal)
    rows, total, by_order, floor = [], 0.0, {}, 0.0
    for name, f, order in products(std, f1, f2, fs):
        p, noise = _read(sp, f)
        seen = p > SEEN * noise                       # clearly above the floor: only those count
        floor += noise
        if seen:
            total += p
            by_order[order] = by_order.get(order, 0.0) + p
        rows.append({"name": name, "hz": E.num(f, 3), "order": order,
                     "dbc": E.num(M.db_power(p / ref), 2) if seen and ref > 0 else None,
                     "dbv": E.num(M.db_power(p), 2) if seen else None,
                     "floorDbc": E.num(M.db_power(noise / ref), 1) if ref > 0 and noise > 0 else None})

    def db(p):
        return E.num(M.db_power(p / ref), 3) if ref > 0 and p > 0 else None
    level = M.dbv(math.sqrt(2 * p1) + math.sqrt(2 * p2)) - M.dbv(math.sqrt(2)) if p1 > 0 and p2 > 0 else None
    return {"imd": db(total), "d2": db(by_order.get(2, 0.0)), "d3": db(by_order.get(3, 0.0)), "floor": db(floor),
            "tone1": E.num(M.db_power(p1), 3) if p1 > 0 else None, "tone2": E.num(M.db_power(p2), 3) if p2 > 0 else None,
            "level": E.num(level, 3), "products": rows}


def plan(s: dict) -> Tuple[Optional[dict], List[float], List[Optional[float]]]:
    """(drive, generator levels, output targets) before the probe: levels for the generator, targets for the output."""
    g = s["imd"]
    drive = E.drive_of("imd", s)
    if g["mode"] == "Single":
        return drive, [float(g["level"])] if drive is None else [], [None] if drive is None else [drive["targetDbv"]]
    if drive is None:
        return None, E.step_points({"from": g["from"], "to": g["to"], "step": g["step"]}, "tvl"), []
    return drive, [], E.step_points({"from": drive["fromDbv"], "to": drive["targetDbv"], "step": g["step"]}, "tvl")


def acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["imd"], wiring(s["path"])
    fs, n = qa.sample_rate, int(g["fft"])
    chans = w["channels"]
    std = g["std"]
    f1, f2, ratio = tones(std, fs, n)
    if std == "CCIF" and len(products(std, f1, f2, fs)) < 3:
        raise E.MeasureError(f"CCIF's 21 kHz product needs a higher sample rate than {fs // 1000} kHz.")
    drive, levels, targets = plan(s)
    gain, note = 0.0, None
    if drive is not None:
        pr = E.probe_gain(ctx, drive["targetDbv"], E.PROBE_HZ, chans)
        gain = max(pr["gainDb"].values())
        levels = [round(t - gain, 4) for t in targets]
        keep = [lv for lv in levels if lv <= CEILING_DBV + 1e-9]
        if not keep:
            E.drive_generator(drive, pr, targets[0])        # raises: above the ceiling
        if len(keep) < len(levels):
            note = (f"The sweep ends short of the target: the gain reads {gain:+.2f} dB, so the next step takes more than "
                    f"the {CEILING_DBV:+.1f} dBV ceiling at the device.")
        levels, targets = keep, targets[:len(keep)]
        drive.update(pr, generatorDbv=levels[-1], generatorFrom=levels[0])
    stop = None if g["stopAt"] == "Off" or g["mode"] == "Single" else 20 * math.log10(float(g["stopAt"]) / 100)
    lead = signals.lead_frames(fs)
    t = (np.arange(2 * lead + n) - lead) / fs
    rng = None
    blocks_l, blocks_r, steps, stopped = [], [], [], None
    expect = None
    for i, lv in enumerate(levels):
        ctx.check()
        ctx.progress(i, len(levels), f"{std} at {lv:+.1f} dBV" + (f" ({E._out_value(targets[i], drive)} out)" if drive else ""))
        ahead = (lv + gain) if expect is None else expect + (lv - levels[i - 1])
        if ahead > E.INPUT_LIMIT_DBV + 1e-9:
            stopped = f"the next step would put about {ahead:+.1f} dBV on the inputs, above the {E.INPUT_LIMIT_DBV:+.1f} dBV this sweep may reach"
            break
        want = SW.auto_range(ahead) if g["range"] == "Auto" else int(g["range"])
        if want != rng:
            E._set_range(ctx, want)
            rng = want
        a1, a2 = amplitudes(lv, ratio)
        x = a1 * np.sin(2 * np.pi * f1 * t) + a2 * np.sin(2 * np.pi * f2 * t)
        while True:
            rec = qa.record_waveform(n, left=x if "L" in chans else None, right=x if "R" in chans else None)
            if not (rec.overloaded and g["range"] == "Auto" and qa.input_range < SW.P.INPUT_RANGES_DBV[-1]):
                break
            rng = SW.P.INPUT_RANGES_DBV[SW.P.INPUT_RANGES_DBV.index(qa.input_range) + 1]
            E._set_range(ctx, rng)
        blocks_l.append(rec.left.astype(np.float32))
        blocks_r.append(rec.right.astype(np.float32))
        steps.append({"dbv": lv, "target": targets[i] if drive else None, "input_range": qa.input_range,
                      "overloaded": rec.overloaded})
        reads = [analyse_block(b, fs, std, f1, f2) for c, b in (("L", rec.left), ("R", rec.right)) if c in chans]
        levels_seen = [r["level"] for r in reads if r["level"] is not None]
        expect = max(levels_seen) if levels_seen else ahead
        if rec.overloaded:
            stopped = f"the input overloaded on its +{qa.input_range} dBV range at step {len(steps)}"
            break
        worst = max((r["imd"] for r in reads if r["imd"] is not None), default=None)
        if stop is not None and worst is not None and worst > stop:
            stopped = f"IMD reached {worst:.1f} dB ({100 * 10 ** (worst / 20):.2g} %), above the {stop:.1f} dB stop, at step {len(steps)}"
            break
    if not steps:
        raise E.MeasureError(stopped or "nothing measured")
    return E.Raw("imd", fs, {"L": np.stack(blocks_l), "R": np.stack(blocks_r)},
                 {"std": std, "f1": f1, "f2": f2, "ratio": ratio, "mode": g["mode"], "steps": steps, "channels": chans,
                  "drive": drive, "load_ohms": E.load_ohms(s), "stopped": stopped, "note": note,
                  "out_wiring": w["out"], "in_wiring": w["in"]})


def analyse(raw: E.Raw, s: dict) -> dict:
    meta, fs = raw.meta, raw.fs
    std, f1, f2 = meta["std"], meta["f1"], meta["f2"]
    played = meta.get("channels") or "LR"
    load = float(meta.get("load_ohms") or 0.0)
    steps = []
    for i, st in enumerate(meta["steps"]):
        row = {"dbv": st["dbv"], "target": st.get("target"), "inputRange": st["input_range"], "overloaded": st["overloaded"]}
        for c in "LR":
            if c not in played:
                row[c] = None
                continue
            r = analyse_block(raw.arrays[c][i].astype(float), fs, std, f1, f2)
            r["volts"], r["watts"] = E.output_power(r["level"], load)
            row[c] = r
        steps.append(row)
    chans: Dict[str, Optional[dict]] = {}
    for c in "LR":
        every = [st for st in steps if st[c] is not None]
        if not every:
            chans[c] = None
            continue
        last = every[-1][c]
        rows = [st for st in every if st[c]["imd"] is not None and st[c]["level"] is not None]
        chans[c] = {"imd": last["imd"], "floor": last["floor"], "d2": last["d2"], "d3": last["d3"], "tone1": last["tone1"],
                    "tone2": last["tone2"], "level": last["level"], "volts": last["volts"], "watts": last["watts"],
                    "products": last["products"], "worst": max((st[c]["imd"] for st in rows), default=None),
                    "best": min((st[c]["imd"] for st in rows), default=None), "levelAt1pct": None}
        if len(rows) > 1:
            x = E._crossing([{c: {"thdn": st[c]["imd"], "level": st[c]["level"]}} for st in rows], c, 20 * math.log10(0.01))
            if x is not None:
                v, wt = E.output_power(x, load)
                chans[c]["levelAt1pct"] = {"dbv": E.num(x, 3), "volts": v, "watts": wt}
    single = meta["mode"] == "Single" or len(steps) == 1
    graph = {}
    if single and steps:
        sps = {c: M.spectrum(raw.arrays[c][0].astype(float), fs, WINDOW) for c in "LR"}
        graph["spectrum"] = E.spectrum_graph(sps, fs)
    on = [c for c in played if chans.get(c)]
    def pct(v, floor=None):
        if v is None:
            return "under " + (f"{100 * 10 ** (floor / 20):.2g} %" if floor is not None else "the floor")
        return f"{100 * 10 ** (v / 20):.3g} %"
    summary = (f"{std} IMD " + " / ".join(pct(chans[c]["imd"] if single else chans[c]["worst"], chans[c]["floor"]) for c in on)
               + ("" if single else " at worst"))
    checks = [{"level": "warn", "text": t} for t in (meta.get("note"), meta.get("stopped")) if t]
    if any(st["overloaded"] for st in steps):
        checks.append({"level": "bad", "text": "The input clipped: choose a higher input range."})
    return {"meas": "imd", "fs": fs, "std": std, "f1": E.num(f1, 4), "f2": E.num(f2, 4), "ratio": meta["ratio"],
            "mode": "Single" if single else "Sweep", "channelsPlayed": played, "drive": meta.get("drive"),
            "loadOhms": load or None, "level": steps[0]["dbv"] if steps else None, "steps": steps, "channels": chans,
            "stopped": meta.get("stopped"), "graph": graph, "summary": summary, "checks": checks}
