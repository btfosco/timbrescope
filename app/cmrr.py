"""Common-mode rejection of a balanced input, against frequency, in two passes.

Pass 1, wired as usual: the tones go in across the two legs (differential), and the output's level at each is read.
Then the app stops and asks for a rewiring: both legs of the device's input tied together and fed from one generator
leg, the device's ground to the analyzer's. Pass 2 plays the same tones into both legs at once (common mode); a perfect
balanced input puts out nothing. CMRR is how much less comes out for the same voltage in:

    CMRR = (output / input, differential) / (output / input, common mode), in dB.

With the outputs wired balanced, one leg carries half the differential voltage, so the common-mode pass drives 6 dB
less than the first; that is taken into account. The second pass is read as a harmonic is (the tone's lobe less the
noise beside it); not clear of the floor (Crosstalk's gate, xtalk.need) it is reported as better than the floor allows.

IEC 60268-3 (edition 3 on, clause 15.15 in 2018) tests with 10 ohms in series with one leg, then the other, and reports
the lower rejection: a source that isn't perfectly balanced, as real ones aren't, which an input's common-mode
impedance (10-50 kohm) then limits to about 20 log(Zcm / 10 ohm), 60-74 dB however well it is trimmed. Method "IEC
60268-3, 10 Ω imbalance" adds those two passes after the balanced one and reports their lower figure as CMRR, the
balanced-source figure beside it (Audio Precision ships both as "CMRR" and "CMRR IEC").
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional

import numpy as np

from qa403 import measure as M
from qa403 import sweep as SW

from . import engine as E
from . import xtalk as XT
from .settings import wiring

WINDOW = "hann"
MAINS = (50.0, 60.0)


def _feed(w: dict, c: str) -> str:
    """The generator leg that feeds both input legs on channel c: OUT L+ wired balanced, OUT L (the centre pin) unbalanced."""
    return f"OUT {c}+" if w["out"] == "balanced" else f"OUT {c}"


def rewire_text(w: dict, dut: str = "device", chans: str = "L") -> str:
    """The common-mode hookup, named connector by connector: a BNC tee on the feeding leg, a cable from each side of it to
    the two input legs (IN L+ and IN L- on a loopback, the device's XLR pins 2 and 3 with a device)."""
    loop = dut == "none"
    parts = []
    for c in chans:
        feed = _feed(w, c)
        legs = f"IN {c}+ and IN {c}−" if loop else ("the device's + and − legs (XLR pins 2 and 3)" if len(chans) == 1 else f"the device's {c} + and − legs (XLR pins 2 and 3)")
        parts.append(f"a BNC tee on {feed} and a cable from each side of it to {legs}, so both legs are fed from {feed} together")
    spare = ("; " + " and ".join(f"OUT {c}−" for c in chans) + " with nothing on it") if w["out"] == "balanced" else ""
    ground = "" if loop else "; the device's ground (pin 1) to the analyzer's shell, its output left on the analyzer's inputs as it is"
    return "Tie the two legs of the input together: " + "; ".join(parts) + spare + ground + ". Then Continue."


IEC_OHMS = 10.0


def rewire_prompt(w: dict, dut: str = "device", chans: str = "L") -> dict:
    """The common-mode stop as the window shows it: its head, each thing to do on its own line, and the change at the
    bench for the drawing (the tee: one output leg to both input legs)."""
    loop = dut == "none"
    steps = []
    for c in chans:
        feed = _feed(w, c)
        legs = f"IN {c}+ and IN {c}−" if loop else ("XLR pins 2 and 3 (+ and −)" if len(chans) == 1
                                                     else f"the {c} input's XLR pins 2 and 3")
        steps += [f"Put a BNC tee on {feed}.", f"Cable each side of the tee to {legs}."]
    if w["out"] == "balanced":
        steps.append("Leave " + " and ".join(f"OUT {c}−" for c in chans) + " with nothing on it.")
    if not loop:
        steps += ["Connect the device's ground (pin 1) to the analyzer's shell.",
                  "Leave the device's output on the analyzer's inputs as it is."]
    return {"head": "tie the two legs of the input together", "steps": steps, "bench": {"tee": True},
            "notes": ["Both legs are then fed from the one output together."], "continueLabel": "Done: legs tied together"}


def imbalance_prompt(which: str, dut: str = "device", chans: str = "L") -> dict:
    """The imbalance stop as the window shows it: the resistor's place, one channel at a time."""
    other = "−" if which == "+" else "+"
    loop, pin = dut == "none", 2 if which == "+" else 3
    steps = []
    other_pin = 3 if which == "+" else 2
    for c in chans:
        where = f"IN {c}{which}" if loop else (f"the device's {c} {which} leg (XLR pin {pin})" if len(chans) > 1
                                               else f"the device's {which} leg (XLR pin {pin})")
        back = f"IN {c}{other}" if loop else (f"the device's {c} {other} leg (XLR pin {other_pin})" if len(chans) > 1
                                              else f"the device's {other} leg (XLR pin {other_pin})")
        if which == "+":
            steps.append(f"Put a {IEC_OHMS:g} Ω resistor in the cable from the tee to {where}.")
        else:                                          # the second imbalance: the resistor moves, never one in each leg
            steps += [f"Take the {IEC_OHMS:g} Ω resistor out of the cable to {back} and connect that leg straight to the tee.",
                      f"Put it in the cable from the tee to {where}."]
    if which == "+":
        steps.append(f"Leave the {other} leg{'s' if len(chans) > 1 else ''} fed straight from the tee.")
    return {"head": f"the imbalance: a {IEC_OHMS:g} Ω resistor in the {which} leg" + ("" if which == "+" else " only"),
            "steps": steps, "bench": {"imbalance": which},
            "continueLabel": "Done: resistor" + ("s" if len(chans) > 1 else "") + (" in" if which == "+" else " moved")}


def imbalance_text(which: str, dut: str = "device", chans: str = "L") -> str:
    """The resistor's place: one leg of each channel measured (both channels need it, or the one without reads the
    balanced figure again, some 20 dB too good)."""
    other = "−" if which == "+" else "+"
    loop, pin, two = dut == "none", 2 if which == "+" else 3, len(chans) > 1
    if loop:
        where, as_was = " and ".join(f"IN {c}{which}" for c in chans), " and ".join(f"IN {c}{other}" for c in chans)
    elif two:
        where, as_was = "the device's " + " and ".join(f"{c} {which}" for c in chans) + f" legs (XLR pin {pin} of each)", f"the {other} legs"
    else:
        where, as_was = f"the device's {which} leg (XLR pin {pin})", f"the {other} leg"
    if which != "+":                                   # the second imbalance: the resistor moves from + to −
        if two:
            return (f"IEC 60268-3's imbalance, the other leg: move each {IEC_OHMS:g} Ω resistor from {as_was} to {where}, "
                    f"one a channel, connecting {as_was} straight to the tee again. Then Continue.")
        return (f"IEC 60268-3's imbalance, the other leg: move the {IEC_OHMS:g} Ω resistor from {as_was} to {where}, connecting "
                f"{as_was} straight to the tee again. Then Continue.")
    if two:
        return (f"IEC 60268-3's imbalance: put a {IEC_OHMS:g} Ω resistor in each cable from a tee to {where}, one a channel, "
                f"with {as_was} fed as they were. Then Continue.")
    return (f"IEC 60268-3's imbalance: put a {IEC_OHMS:g} Ω resistor in the cable from the tee to {where}, with {as_was} fed as it was. "
            "Then Continue.")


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
    dut = str((s.get("session") or {}).get("dut") or "device")
    fs, n = qa.sample_rate, int(g["fft"])
    gen = float(g["level"])
    pts = frequencies(g, fs, n)
    if not pts:
        raise E.MeasureError("no frequencies between From and To")
    # a tone whose lobe meets a mains multiple's would read the device's own hum as the common-mode tone: moved to the
    # nearest bin clear of every multiple (MAINS_CLEAR_BINS), or left out where no bin between its neighbours is
    pts, moved, dropped = E.off_mains(pts, fs, n, float(s["noise"]["mains"]), float(g["start"]), float(g["stop"]))
    if not pts:
        raise E.MeasureError(f"Every tone between From and To lies within {E.MAINS_CLEAR_BINS} bins of a multiple of the mains at this "
                             "FFT size, where the device's own hum would read as the common-mode tone: choose a larger FFT.")
    iec = g.get("method", "Balanced source").startswith("IEC")
    passes = []
    retaken, missing = [], []
    for k in range(4 if iec else 2):
        if k == 1:
            ctx.pause(rewire_text(w, dut, chans), dict(rewire_prompt(w, dut, chans), measurement="cmrr", step="common mode",
                                                       reads="the common-mode pass", share=0.5))
        elif k == 2:
            ctx.pause(imbalance_text("+", dut, chans), dict(imbalance_prompt("+", dut, chans), measurement="cmrr",
                                                            step="imbalance +", reads="the pass with the + leg imbalanced",
                                                            share=0.5))
        elif k == 3:
            ctx.pause(imbalance_text("−", dut, chans), dict(imbalance_prompt("−", dut, chans), measurement="cmrr",
                                                            step="imbalance −", reads="the pass with the − leg imbalanced",
                                                            share=0.5))
        # the first pass picks its ranges as it goes; the second reads something small on the most sensitive range
        # that doesn't clip (the rejected signal: far under the first pass's level)
        # The first pass proves each tone held (the device's output carries it); a common-mode pass reads what the input
        # rejects, which may lie under the noise by design, so it has nothing to prove its tone by, and plays only the
        # tones the first pass kept, so every pass has the same ones.
        res = SW.frequency_sweep(qa, pts, gen, n=n, channels=chans, input_range="auto" if g["range"] == "Auto" else int(g["range"]),
                                 gain_guess_db=0.0 if k == 0 else -40.0, dwell_s=float(g["dwell"]), keep_raw=True,
                                 should_stop=ctx.should_stop, stop_level_dbv=E.input_limit_dbv(s), stop_level_why=E.limit_words(s)[1],
                                 on_step=E.step_feed(ctx, trace=PASS_NAMES[k], first="level"),
                                 progress=lambda i, m, v, k=k: ctx.progress(i + k * m, (4 if iec else 2) * m, PASS_NAMES[k] + f": {v:g} Hz"),
                                 prove=E.prove_of(s, None) if k == 0 else None)
        if res.stopped:
            raise E.Cancelled(res.stopped) if res.stopped.startswith("cancelled") else E.MeasureError(res.stopped)
        if k == 0:
            if not res.steps:
                raise E.MeasureError(E.W.minus(f"Every tone of the first pass was left out: none held the tone asked for, even taken again "
                                                f"(the first: {res.missing[0]['why'] if res.missing else 'nothing measured'})."))
            retaken, missing = list(res.retaken), [dict(m, why=E.W.minus(m["why"])) for m in res.missing]
            pts = [float(st.set_value) for st in res.steps]
        passes.append(res)
    arrays, steps = {}, []
    for k, res in enumerate(passes, 1):
        arrays[f"L{k}"] = np.stack([st.raw[0].astype(np.float32) for st in res.steps])
        arrays[f"R{k}"] = np.stack([st.raw[1].astype(np.float32) for st in res.steps])
    for row in zip(*(p.steps for p in passes)):
        a, b = row[0], row[1]
        steps.append({"f": a.freq_hz, "dbv": a.level_dbv, "range1": a.input_range, "range2": b.input_range,
                      "overloaded": bool(any(st.overloaded for st in row))})
    return E.Raw("cmrr", fs, arrays, {"channels": chans, "dbv": gen, "steps": steps, "out_wiring": w["out"], "in_wiring": w["in"],
                                      "cm_drive_db": -6.0206 if w["out"] == "balanced" else 0.0, "load_ohms": E.load_ohms(s), "moved": moved, "dropped": dropped,
                                      "mains": float(s["noise"]["mains"]),
                                      "method": "IEC 60268-3, 10 Ω imbalance" if iec else "Balanced source", "passes": len(passes),
                                      "retaken": retaken, "missing": missing})


PASS_NAMES = ("Differential", "Common mode", "Imbalance, + leg", "Imbalance, − leg")


def analyse(raw: E.Raw, s: dict) -> dict:
    meta, fs = raw.meta, raw.fs
    played = meta.get("channels") or "LR"
    cm_drive = float(meta.get("cm_drive_db", 0.0))          # the common-mode pass's input against the differential one's
    chans: Dict[str, Optional[dict]] = {}
    graph = {"f": [E.num(st["f"], 4) for st in meta["steps"]]}
    f = np.array(graph["f"], dtype=float)
    mains = float(meta.get("mains") or s["noise"]["mains"])
    other: Dict[str, dict] = {}                        # where a common-mode pass's input hums at the other nominal's multiples
    for c in "LR":
        if c not in played:
            chans[c], graph[c] = None, None
            continue
        db, floor, gain_d, gain_c, dps, edges = [], [], [], [], [], []
        powers: List[Optional[tuple]] = []             # per tone, the figure's (common-mode tone, floor) powers: None where uncounted
        iec_passes = [k for k in (3, 4) if f"{c}{k}" in raw.arrays]        # the imbalance passes (IEC 60268-3), where run
        per_pass = {k: [] for k in [2] + iec_passes}                         # each common-mode pass's rejection per step
        # the gate for every common-mode tone read (the tones x the channels played x the common-mode passes): noise
        # alone counts one in at most xtalk.TONE_FALSE of measurements
        tests = len(meta["steps"]) * len(played) * (1 + len(iec_passes))
        m = raw.arrays[f"{c}2"].shape[1]
        # what each common-mode pass's input holds at each tone in every other step (a hum line's skirt): a tone that
        # doesn't stand need x over it is the device's hum as much as the rejected tone, and gives a bound (more than)
        spectra = {k: E.step_spectra(raw.arrays[f"{c}{k}"], fs, WINDOW) for k in [2] + iec_passes}
        steady = {k: E.steady_lobes(spectra[k], [st["f"] for st in meta["steps"]], fs, M._LOBE[WINDOW]) for k in spectra}
        # and what the mains' own lines put in each tone's lobe through the window's skirt (any number of steps)
        skirt = {k: E.hum_skirts(spectra[k], [st["f"] for st in meta["steps"]], fs, mains, WINDOW) for k in spectra}
        # the input humming at the other nominal's multiples (Mains set to 60 on a 50 Hz device): the tones beside those
        # lines read that hum, and give a bound (more than, at most their reading) whatever they read
        found = E.other_mains(np.concatenate([spectra[k] for k in spectra]), fs, mains, WINDOW)
        if found:
            other[c] = found
        off = set(E.other_mains_hits(found, [st["f"] for st in meta["steps"]], fs))
        hummed, off_f = [], []
        for i, st in enumerate(meta["steps"]):
            pd, _ = _tone(raw.arrays[c + "1"][i].astype(float), st["f"], fs)
            gd = M.db_power(pd) - st["dbv"] if pd > 0 else None
            gain_d.append(E.num(gd, 3))
            reads, edge, pw = {}, {}, {}
            need, widen = XT.need(st["f"], fs, m, tests), XT.allowance(st["f"], fs, m)
            q1 = XT._need(XT.floor_bins(st["f"], fs, m), 1)   # the lobe's noise at its 99.9 % point, x the floor (one test)
            for k in [2] + iec_passes:
                pk, nk = _tone(raw.arrays[f"{c}{k}"][i].astype(float), st["f"], fs)
                pw[k] = (pk, nk)
                seen_k = pk > need * nk and pd > 0
                hum_k = seen_k and gd is not None and (E.on_steady(pk, nk, steady[k][i], need) or skirt[k][i] * need > pk)
                # (the rejection, the bound: the floor x (1 + need) widened for the floor's own scatter, the common
                # mode's gain, the places the rejection is printed to)
                reads[k] = (E.num(gd - (M.db_power(pk) - (st["dbv"] + cm_drive)), 2) if seen_k and gd is not None else None,
                            E.num(gd - (M.db_power(nk * (1.0 + need) * widen) - (st["dbv"] + cm_drive)), 1) if gd is not None and nk > 0 else None,
                            E.num(M.db_power(pk) - (st["dbv"] + cm_drive), 2) if seen_k else None,
                            XT.places(pk, nk))
                # the rejection's lower 99.9 % edge: the common-mode tone with the lobe's noise at its most added in
                # amplitude (the lowest of readings near the floor is given as more than this: see `lowest` below)
                edge[k] = (E.num(gd - (M.db_power((math.sqrt(pk) + math.sqrt(q1 * nk)) ** 2) - (st["dbv"] + cm_drive)), 2)
                           if seen_k and gd is not None else None)
                if hum_k or (i in off and gd is not None):
                    # the hum is in the reading, so the rejection is at least it: a bound no higher than the reading
                    fl = [x for x in (reads[k][1], reads[k][0]) if x is not None]
                    reads[k] = (None, min(fl) if fl else None, None, None)
                    if hum_k and st["f"] not in hummed:
                        hummed.append(st["f"])
                    if i in off and st["f"] not in off_f:
                        off_f.append(st["f"])
                per_pass[k].append(reads[k][0])
            # the figure: the balanced source's pass, or with IEC's imbalance passes the lower of the two (a bound only
            # where both are bounds; a counted reading beats a bound)
            use = [reads[k] for k in iec_passes] if iec_passes else [reads[2]]
            counted = [r for r in use if r[0] is not None]
            if counted:
                pick = min(counted, key=lambda r: r[0])
                db.append(pick[0]); floor.append(pick[1]); gain_c.append(pick[2]); dps.append(pick[3])
                edges.append(next(edge[k] for k in (iec_passes or [2]) if reads[k] is pick))
                powers.append(next(pw[k] for k in (iec_passes or [2]) if reads[k] is pick))
            else:
                fl = [r[1] for r in use if r[1] is not None]
                db.append(None); floor.append(min(fl) if fl else None); gain_c.append(None); dps.append(None)
                edges.append(None); powers.append(None)
            # the most the floor lets this step read: a rejection better than that reads "more than". The common-mode
            # tone counts only need times its floor over it, so an uncounted one can still be floor x (1 + need), and
            # more where the floor (a median of 32 bins of one spectrum) read low: the floor alone overstated the bound
        graph[c] = {"cmrr": db, "floor": floor, "gainDiff": gain_d, "gainCm": gain_c,
                    "dp": dps,                         # per tone, the places the rejection is printed to (whole dB near the floor)
                    "cmrrBalanced": per_pass[2], "cmrrPlus": per_pass.get(3), "cmrrMinus": per_pass.get(4),
                    "hum": [E.num(x, 4) for x in sorted(hummed)], "mainsOther": [E.num(x, 4) for x in sorted(off_f)]}

        # the tones given as a bound because the input's hum was in their reading (this family's or the other nominal's)
        hum_at = {i for i, st in enumerate(meta["steps"]) if st["f"] in hummed or st["f"] in off_f}

        def at(hz, db=db, floor=floor, hum_at=hum_at):
            """The rejection at hz, read between the tones either side (log frequency), as the Crosstalk page reads its
            marks; a bound where either is under the floor. The nearest tone, labelled with the frequency asked, was
            1.25 kHz for 'At 1 kHz' and 12.5 kHz for 'At 10 kHz' on the default list."""
            if not len(f) or hz < f[0] / 1.06 or hz > f[-1] * 1.06:
                return None
            j = int(np.searchsorted(f, hz))
            pair = [i for i in (j - 1, j) if 0 <= i < len(f)]
            if not pair:
                return None
            if len(pair) == 2 and any(f[pair[0]] < x < f[pair[1]] for x in meta.get("dropped") or []):
                return None                            # a tone asked for between them was left out (off the mains): not read
            if any(db[i] is None for i in pair):
                # the uncounted tone's bound, and the counted one's reading (not its bound, which sits far over it): the
                # rejection between them is more than the smaller
                fl = [floor[i] if db[i] is None else db[i] for i in pair if (floor[i] if db[i] is None else db[i]) is not None]
                # mixed: one of the two came through, so the bound may be that tone's reading: the words beside it say a
                # tone beside the mark is under the noise, not that the leak at the mark is
                # hum: a tone beside the mark is a bound because the hum was in it, not because its leak was under the noise
                return {"hz": hz, "db": None, "floor": min(fl) if fl else None, "tones": [E.num(float(f[i]), 4) for i in pair],
                        "mixed": any(db[i] is not None for i in pair), "hum": any(db[i] is None and i in hum_at for i in pair)}
            v = E._interp(f, [x if x is not None else 0.0 for x in db], hz)
            return {"hz": hz, "db": E.num(v, 2), "floor": None, "tones": [E.num(float(f[i]), 4) for i in pair],
                    "dp": min(dps[i] for i in pair)}      # no finer than the coarser of its two tones
        seen = [(v, graph["f"][i], dps[i]) for i, v in enumerate(db) if v is not None]
        unc = [(fl, graph["f"][i]) for i, (v, fl) in enumerate(zip(db, floor)) if v is None and fl is not None]   # bounds where nothing came through
        # the lowest: the lower of the lowest counted rejection and the lowest uncounted bound (more than), and which
        low_seen, low_unc = (min(seen) if seen else None), (min(unc) if unc else None)
        near, spread, none_clear = None, None, False
        if low_seen is not None and low_seen[2] != 0:
            # further over the floor, Crosstalk's rule (xtalk: noneClear): where no one reading stands clear of the rest
            # (a flat rejection, every tone alike), the lowest of them is still the truth less the largest noise
            # excursion, at a frequency that is only where the noise took away. It stands clear where its upper edge
            # (the common-mode tone less the lobe's noise at its most, all the tones at once) is under every other
            # reading's lower edge; else, unless its own 95 % scatter is under the 0.1 dB it is printed to, it is given
            # as a bound: the lowest of the readings' lower 99.9 % edges, whole dB rounded down, at no one tone
            cnt = [i for i, v in enumerate(db) if v is not None and powers[i] is not None and powers[i][0] > 0]
            li = min(cnt, key=lambda i: db[i]) if cnt else None

            def rel(i, sign):
                """Tone i's rejection with the lobe's noise at its 99.9 % point (all the counted tones at once) taken off
                the common-mode tone (sign -1, the upper edge) or added (+1, the lower edge), in amplitude; None where
                taking it off leaves nothing."""
                pk, nk = powers[i]
                q = math.sqrt(XT._need(XT.floor_bins(float(f[i]), fs, m), len(cnt)) * nk / pk)
                return db[i] - 20 * math.log10(1 + sign * q) if 1 + sign * q > 0 else None
            if li is not None and len(cnt) > 1:
                hi = rel(li, -1)
                alone = hi is not None and all(rel(j, 1) > hi for j in cnt if j != li)
                pk, nk = powers[li]
                spread = 20 * math.log10(1 + 1.96 * math.sqrt(nk / (2 * pk)))
                low_edges = [edges[i] for i in cnt if edges[i] is not None]
                if not alone and spread >= 0.05 and low_edges:
                    near, none_clear = float(math.floor(min(low_edges) + 1e-9)), True
        if low_seen is not None and low_seen[2] == 0:
            # the lowest counted rejection stands near its floor (XT.PRECISE_DB), where each reading scatters about
            # +/-2 dB: the lowest of them is the truth less the largest noise excursion. It is given as a bound at its
            # lower 99.9 % edge, whole dB rounded down (outward), at no one tone (the mirror of Crosstalk's worst)
            li = min((i for i, v in enumerate(db) if v is not None), key=lambda i: db[i])
            if edges[li] is not None:
                near = float(math.floor(edges[li] + 1e-9))
        if none_clear and (low_unc is None or near <= low_unc[0]):
            worst = {"db": near, "hz": low_seen[1], "bound": True, "noneClear": True, "spread": E.num(math.ceil(spread * 10 - 1e-9) / 10, 1),
                     "reading": low_seen[0], "counted": len(seen)}
        elif near is not None and (low_unc is None or near <= low_unc[0]):
            worst = {"db": near, "hz": low_seen[1], "bound": True, "nearFloor": True, "reading": low_seen[0], "counted": len(seen)}
        elif low_seen is not None and near is None and (low_unc is None or low_seen[0] <= low_unc[0]):
            worst = {"db": low_seen[0], "hz": low_seen[1], "bound": False, "dp": low_seen[2]}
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
    if all(chans[c] is None or chans[c]["counted"] == 0 for c in "LR") and not any(graph[c] and (graph[c]["hum"] or graph[c]["mainsOther"]) for c in "LR"):
        checks.append({"level": "ok", "text": "Nothing came through in the common-mode pass clear of the floor: the rejection is "
                                              "better than this level and FFT size can read."})
    checks += E.mains_move_checks(meta, "the common-mode tone")
    found = other.get("L") or other.get("R")
    if found:
        lines = sorted({ln for c in other for ln, h in zip(other[c]["lines"], other[c]["bins"])
                        if any(abs(x / (fs / other[c]["n"]) - h) < E.MAINS_CLEAR_BINS for x in graph[c]["mainsOther"])})
        checks.append({"level": "warn", "text": E.other_mains_text(found, mains, lines, "the common-mode tone")})
    hum = sorted({x for c in played if graph.get(c) for x in graph[c]["hum"]})
    if hum:
        checks.append({"level": "warn", "text": (
            f"{len(hum)} tone{'s' if len(hum) > 1 else ''} of the common-mode pass read no more than the hum beside "
            f"{'them' if len(hum) > 1 else 'it'} puts there: given as 'more than' {'their' if len(hum) > 1 else 'its'} own reading, "
            "not as the rejection: " + ", ".join(E.W.hz(x) for x in hum[:6]) + (", …" if len(hum) > 6 else "") + ".")})
    low = [c for c in played if chans[c] and chans[c]["worst"] and (not chans[c]["worst"]["bound"] or chans[c]["worst"].get("nearFloor") or chans[c]["worst"].get("noneClear"))
           and chans[c]["worst"].get("reading", chans[c]["worst"]["db"]) < 10]
    if low:
        checks.append({"level": "warn", "text": "The second pass reads about what the first did: was the input rewired for common "
                                                "mode (both legs tied together, fed from one generator leg)?"})

    def fmt(c):
        ch = chans[c]
        if ch["worst"] is None:
            return "more than " + (f"{_down(ch['floorWorst'])} dB" if ch["floorWorst"] is not None else "—")
        if ch["worst"].get("nearFloor"):
            k = ch["worst"].get("counted") or 1
            return (f"more than {_down(ch['worst']['db'])} dB (near the floor: "
                    + (f"the lowest of {k} readings, each" if k > 1 else "one reading,") + " within about ±2 dB)")
        if ch["worst"].get("noneClear"):
            return (f"more than {_down(ch['worst']['db'])} dB (no one tone stands clear: the lowest of {ch['worst'].get('counted')} readings, "
                    f"each within about ±{ch['worst']['spread']:.1f} dB)")
        if ch["worst"]["bound"]:
            hummed = E.num(ch["worst"]["hz"], 4) in (graph[c]["hum"] + graph[c]["mainsOther"])
            return f"more than {_down(ch['worst']['db'])} dB at {_hz(ch['worst']['hz'])} (a bound: the {'hum' if hummed else 'floor'} there)"
        return f"{ch['worst']['db']:.{ch['worst'].get('dp', 1)}f} dB at {_hz(ch['worst']['hz'])}"
    if meta.get("method", "").startswith("IEC"):
        checks.append({"level": "ok", "text": f"IEC 60268-3's method: {IEC_OHMS:g} Ω in series with each leg in turn, the lower rejection of the two "
                                              "reported; the balanced-source pass is kept beside it (cmrrBalanced)."})
    return {"meas": "cmrr", "fs": fs, "level": meta["dbv"], "channelsPlayed": played, "cmDriveDb": E.num(cm_drive, 2),
            "method": meta.get("method", "Balanced source"),
            "loadOhms": meta.get("load_ohms") or None, "channels": chans, "graph": graph,
            # each figure named for its input, as the readings put them under L and R
            "summary": "CMRR, lowest: " + " / ".join(f"{c} {fmt(c)}" for c in played) + E.proof_note(meta), "checks": checks + E.proof_checks(meta, meas="cmrr"),
            "retaken": list(meta.get("retaken") or []), "missing": list(meta.get("missing") or []),
            "mainsOther": {c: {"hz": other[c]["other"], "lines": other[c]["lines"]} for c in other} or None}


def _down(v: float) -> str:
    """A 'more than' bound in whole dB, rounded down (outward): 110.6 is 'more than 110', never the tighter 111."""
    t = f"{math.floor(v + 1e-9):.0f}"
    return "0" if t == "-0" else t


def _hz(f: float) -> str:
    """A tone's frequency as words, 3 significant figures: a bin's 16000.4883 reads 16 kHz, 68.8477 reads 68.8 Hz."""
    return f"{float(f'{f / 1000:.3g}'):g} kHz" if f >= 1000 else f"{float(f'{f:.3g}'):g} Hz"
