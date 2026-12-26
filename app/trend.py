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
from qa403 import signals
from qa403 import sweep as SW
from qa403.acquisitions import acquiring
from qa403.errors import NotArmed

from . import engine as E
from . import words as W
from .settings import WINDOW_KEYS, wiring

KEYS = ("level", "fund", "thdn", "thd", "hz", "dc")
MAX_POINTS = 20000
MAX_HAND = 200                  # readings in one run by hand


def _read(x: np.ndarray, fs: int, f0: Optional[float], lo: float, hi: float, win: str, wt: str, family: int = 2) -> Dict[str, float]:
    """One block's readings. f0 None: the largest tone in the band is taken as the fundamental. `family`: the spectra
    one reading's THD is the worst of (both channels, and every block of an interval), over which the harmonics' gate
    is shared, so noise alone makes a THD figure in no more than 0.1 % of readings, however many blocks each takes in.
    THD with nothing above the floor is minus infinity (counted as below the floor); NaN is no reading at all."""
    x = np.asarray(x, dtype=float)
    dc = float(x.mean())
    sp = M.spectrum(x - dc, fs, win)
    band = (sp.f >= lo) & (sp.f <= hi)
    k = int(np.flatnonzero(band)[int(np.argmax(sp.amp[band]))])
    if f0 is not None:
        k0 = int(round(f0 / sp.bin_hz))
        k = max(1, k0 - 2) + int(np.argmax(sp.amp[max(1, k0 - 2):k0 + 3]))
    hz = (k + M._peak_offset(sp.amp, k)) * sp.bin_hz
    if f0 is None and hz > 0:
        hz = M.tone_frequency(x - dc, fs, hz)           # refined (the interpolated peak is biased by up to 204 ppm through a flat top)
    r = M.analyse_tone_spectrum(sp, f0 if f0 is not None else float(sp.f[k]), lo, hi, wt, 10, family=max(2, int(family)))   # both inputs are read

    def fin(v):
        return float(v) if v is not None and math.isfinite(v) else float("nan")
    # the level: the band through the weighting (as the Noise page reads it), so Listen + A reads A-weighted noise;
    # it was the unweighted band whatever the weighting said, and the run recorded the weighting anyway
    # nothing above the floor (no harmonic stood clear of the noise, the tone and its residual read): minus infinity, a
    # value counted as below the floor, apart from NaN, no reading (the harmonics unread, THD+N with no figure)
    floor = (r.thd_db is not None and np.isneginf(r.thd_db) and not r.harmonics_unread
             and r.thdn_db is not None and math.isfinite(r.thdn_db))
    return {"level": fin(E._band_rms(sp, lo, hi, wt)), "fund": fin(r.fundamental_dbv), "thdn": fin(r.thdn_db),
            "thd": float("-inf") if floor else fin(r.thd_db),
            "hz": float(hz), "dc": dc}


def quiet_first(ctx: E.Ctx, f: float, dbv: float, n: int, chans: str, what: str = "Data logging", auto_8k: bool = False,
                tail: str = "") -> None:
    """The quiet first reading (0.45.0, app.idle) before the tone plays at `dbv`: the same tone 40 dB lower on the top
    range, both inputs read, at the frequency the run plays it (on a bin of its n-frame blocks) and, `auto_8k`, at the
    one the automatic range's 8192-frame reading plays (on a bin of 8192 frames) too."""
    fs = ctx.qa.sample_rate

    def piece(hz, size):
        x = math.sqrt(2) * 10 ** (float(dbv) / 20) * np.sin(2 * np.pi * hz * np.arange(size) / fs)
        z = np.zeros(size)
        return {"left": x if "L" in chans else z, "right": x if "R" in chans else z, "lines": [hz], "short": True}
    hz = signals.bin_centred(float(f), fs, n)
    pieces = [piece(hz, n)]
    hz8 = signals.bin_centred(float(f), fs, 8192)
    if auto_8k and abs(hz8 - hz) > 1e-9:
        pieces.append(piece(hz8, 8192))
    E.quiet_first(ctx, f"{what} at {W.minus(f'{float(dbv):g}')} dBV", dbv, chans, pieces, tail=tail)


FINISH = "finish"          # the choice that ends a run by hand (from the third reading's prompt on)


def acquire_by_hand(ctx: E.Ctx) -> E.Raw:
    """A sweep stepped by hand: the person at the bench sets something the analyzer can't (a volume control's position,
    a bias current, the next valve of a batch), types what it now is, and one reading is taken; and again, until they
    press Finish (offered from the third reading on). The outputs are silent while it waits. What was typed is each
    reading's place on the graph where every entry is a number, and its name otherwise. On Auto the input range is chosen afresh at every step:
    the level may be anything after a turn of a volume control."""
    s, qa = ctx.settings, ctx.qa
    g, w = s["trend"], wiring(s["path"])
    fs, n, chans = qa.sample_rate, int(g["fft"]), w["channels"]
    tone = g["signal"] == "Tone"
    lo, hi = E.band_of(g, fs)
    win, wt = WINDOW_KEYS[g["win"]], E.weighting_of(g, s)
    what = str(g.get("what") or "").strip() or "The setting"
    if ctx.pause is None:
        raise E.MeasureError("Readings by hand need someone at the bench to say when: run it from the window or the API, as a job.")
    f, dbv = (float(g["freq"]), float(g["level"])) if tone else (None, None)
    labels, cols = [], {c + k: [] for c in "LR" for k in KEYS}
    ranges, over, cancelled, held = [], 0, False, None
    while len(labels) < MAX_HAND:
        k = len(labels)
        ctx.progress(k, max(k + 1, 2), f"Reading {k + 1}: waiting for {what[0].lower() + what[1:]}")
        # what was typed is the reading's name; a plain Continue is never taken as an answer (the controller refuses
        # one), so from the third reading on the prompt offers Finish as a choice of its own
        info = {"measurement": "trend", "step": "hand", "note": what, "reading": k + 1, "continueLabel": "Take the reading",
                "needs": "answer"}
        if k >= 2:
            info.update(needs="choice or answer", choices=[{"id": FINISH, "label": "Finish: no more readings"}])
        # as the window shows it: one thing to do a line, what it reads next and about how long (one reading's record)
        set_it = f"Set {what[0].lower() + what[1:]}." if k == 0 else "Set the next one."
        info.update(head=f"reading {k + 1}: set it, type it, take it",
                    steps=[set_it, "Type what it now is.", "Press Take the reading."]
                    + (["Or press Finish, with the readings so far."] if k >= 2 else []),
                    reads=f"reading {k + 1}, the outputs off until then",
                    seconds=n / fs + 1.0)
        try:
            ans = ctx.pause((f"Reading {k + 1}. Set {what[0].lower() + what[1:]}, type what it now is, then Take the reading."
                             if k == 0 else f"Reading {k + 1}. Set the next one and type it, then Take the reading."
                             + (" Or Finish, with the readings so far." if k >= 2 else "")) + " The outputs are off while you do.",
                            info)
        except E.Cancelled:
            cancelled = True                         # Stop while it waits: the readings so far are the run
            break
        done = isinstance(ans, E.Choice) and ans == FINISH
        ans = "" if done else str(ans or "").strip()
        if not ans:
            if k >= 2:
                break
            raise E.MeasureError("Nothing was typed" + (" for the first reading" if k == 0 else " and there is only one reading")
                                 + ": a run by hand needs at least two, each with what it was set to.")
        try:
            if tone:
                # each reading after a silence in which the person may have turned anything up: its own quiet first
                # reading before the tone plays at its level. One it refuses ends the run as Stop would end it there:
                # the readings so far are the run, where there are two (fewer: refused, as Stop saves nothing then)
                try:
                    quiet_first(ctx, f, dbv, n, chans, f"Reading {k + 1}", g["range"] == "Auto",
                                " for this reading" if k else "")
                except E.MeasureError as e:
                    if len(labels) < 2:
                        raise
                    cancelled, held = True, str(e)
                    break
                if g["range"] == "Auto":
                    E._set_range(ctx, E._auto_measure_range(ctx, f, dbv, chans, False))
                else:
                    E._set_range(ctx, int(g["range"]))
                rec = E._record_tone(ctx, n, f, dbv, chans, False)
                f_read = getattr(rec, "tone_hz", None) or f
            else:
                rec = E._quiet_range(ctx, g["range"], n)
                f_read = None
        except (E.Cancelled, NotArmed):
            # a Stop while this reading's tone played: the tone stopped there, this reading is dropped, and the
            # readings so far are the run, as a Stop while it waits
            if not ctx.should_stop():
                raise
            cancelled = True
            break
        over += bool(rec.overloaded)
        ranges.append(int(qa.input_range))
        for c, x in (("L", rec.left[:n]), ("R", rec.right[:n])):
            r = _read(x, fs, f_read, lo, hi, win, wt)
            for key in KEYS:
                cols[c + key].append(r[key])
        labels.append(ans[:60])
    if len(labels) < 2:
        if cancelled:
            raise E.Cancelled("cancelled")
        raise E.MeasureError("fewer than two readings")
    arrays = {"t": np.arange(len(labels), dtype=np.float64)}
    arrays.update({key: np.asarray(v, dtype=np.float64) for key, v in cols.items()})
    return E.Raw("trend", fs, arrays, {"signal": g["signal"], "f": f, "dbv": dbv, "channels": chans, "fft": n, "every": 0.0,
                                       "duration": float(len(labels)), "input_range": max(ranges), "input_ranges": ranges,
                                       "overloaded": over, "cancelled": cancelled, "band": [lo, hi], "weighting": g["weight"],
                                       "window": g["win"], "out_wiring": w["out"], "in_wiring": w["in"],
                                       "load_ohms": E.load_ohms(s), "hand": dict({"what": what, "labels": labels,
                                                                                  "stopped": cancelled},
                                                                                 **({"held": held} if held else {}))})


def hand_places(labels: List[str]) -> Optional[List[float]]:
    """Where each reading goes on the graph: the numbers typed (a unit after one is let be: "3 o'clock", "35 mA"), if
    every entry starts with one and no two are the same; None otherwise (they are names: the graph goes by reading)."""
    import re
    xs = []
    # a comma is a decimal point only where some entry uses it as one (1,5); else it groups thousands (1,000)
    decimal_comma = any(re.search(r"\d,\d{1,2}(?!\d)", t) for t in labels)
    for t in labels:
        s_ = t.replace("−", "-").strip()
        if not decimal_comma:
            s_ = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", s_)
        else:
            s_ = s_.replace(",", ".")
        # RKM codes (2k2, 4R7, 1M5) and SI prefixes (10k, 2.2M, 470m)
        m = re.match(r"^([-+]?\d+)([RkKMGmunp])(\d+)\b", s_)
        if m:
            whole, pre, frac = m.groups()
            s_ = f"{whole}.{frac}{pre if pre != 'R' else ''}"
        m = re.match(r"^([-+]?(?:\d+\.?\d*|\.\d+))(?!\d)\s*([kKMGmunp](?![A-Za-z]))?", s_)
        if not m:
            return None
        scale = {"k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12}.get(m.group(2) or "", 1.0)
        xs.append(float(m.group(1)) * scale)
    return xs if len(set(xs)) == len(xs) else None


def acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["trend"], wiring(s["path"])
    if g.get("by") == "By hand":
        return acquire_by_hand(ctx)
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
        # (a level over the inputs' or the parts' limit is refused by the first reading before anything plays: before
        # the quiet first reading too, so that nothing plays where 0.44.0 played nothing)
        if not float(g["level"]) > E.input_limit_dbv(s) + 1e-9:
            quiet_first(ctx, float(g["freq"]), float(g["level"]), n, chans)
        # one reading first, to choose the input range: 3 dB to spare over what the tone reads, for what may drift up
        res = SW.level_sweep(qa, [float(g["level"])], float(g["freq"]), n=n, channels=chans,
                             input_range="auto" if g["range"] == "Auto" else int(g["range"]), stop_level_dbv=E.input_limit_dbv(s),
                             stop_level_why=E.limit_words(s)[1])
        if not res.steps:
            raise E.MeasureError(res.stopped or "the level is more than the inputs may take")
        if res.stop_reason == "level":
            # the first reading already put more at the device than the inputs or the bench's parts allow: the run
            # stops there, rather than holding that level for its whole duration
            part, why = E.parts_limit(s)
            got = [float(v) for c in chans for v in res.series(c, "level_dbv") if math.isfinite(v)]
            read = f"{W.volts(10 ** (max(got) / 20), 4)} RMS ({max(got):+.1f} dBV)" if got else "more"
            if got and any(st.overloaded for st in res.steps):
                # an overloaded reading reads low, and the sweep no longer plays it again on a higher range once it is
                # past the limit already: what the device put out was more than it read
                read = f"at least {read} (the reading overloaded the input, so it reads low)"
            limit = (why if part is not None and part <= E.input_limit_dbv(s) + 1e-9
                     else f"the {E.input_limit_dbv(s):+.1f} dBV there that the analyzer's inputs allow")
            raise E.MeasureError(W.minus(f"The first reading put {read} at the device's output, more than {limit}: the run "
                                         "stopped there rather than hold that level. Lower the level."))
        st = res.steps[0]
        f = st.freq_hz
        if g["range"] == "Auto":
            # the range by the peak-as-sine rule with 3 dB of headroom ("the only safe autoranging scheme uses a
            # peak-responding detector", AMH p.13): from the band RMS, hum or a crest riding on the tone could clip it
            with acquiring(counts=False):
                rec = E._record_tone(ctx, n, f, float(g["level"]), chans, False)
            E._set_range(ctx, E.auto_range(qa, E._peak_as_sine_dbv(rec) + 3.0))
    else:
        with acquiring(counts=False):
            E._quiet_range(ctx, g["range"], n)
        if g["range"] == "Auto":                        # ... and 3 dB of headroom over what one block's peak needs
            with acquiring(counts=False):
                rec = qa.record(n)
            E._set_range(ctx, E.auto_range(qa, E._peak_as_sine_dbv(rec) + 3.0))
    kw = dict(tone_hz=f, tone_dbv=float(g["level"]), channels=chans) if tone else {}
    t, cols = [], {c + k: [] for c in "LR" for k in list(KEYS) + ["glitches"]}
    pend = {c + k: [] for c in "LR" for k in list(KEYS) + ["glitches"]}         # the interval's blocks so far
    over, cancelled, due, t0 = 0, False, 0.0, None
    total = max(1, int(dur / max(every, n / fs)))
    # a reading's THD is the worst of its interval's blocks, both channels: the harmonics' gate is shared over them all
    family = 2 * (max(1, math.ceil(every * fs / n - 1e-9)) if every > 0 else 1)
    # every block is read, so the reader must keep up: a real stream delivers a block every n / fs seconds and is read in
    # milliseconds; the simulated analyzer without real-time pacing floods the queue, so it is made to wait instead
    # (never a real stream: a stalled USB reader would lose data at the device)
    dev = getattr(qa, "transport", None)
    wait = getattr(dev, "realtime", None) is False
    with qa.live(block=n, queue_blocks=4, wait_when_full=wait, **kw) as sess:
        while True:
            if ctx.should_stop():
                cancelled = True
                break
            blk = sess.next_block()
            past = getattr(qa, "input_over", None)
            if past is not None and tone:
                # a block read past what the analyzer's inputs take: the stream has silenced the outputs, and the run ends
                # here rather than read on without its tone
                raise E.MeasureError(past["words"])
            if blk is None:
                break
            if not blk.settled:
                continue
            at = blk.frame_start / fs if blk.segment == 1 else blk.index * n / fs
            if t0 is None:
                t0 = at
            el = at - t0
            # every block is read; a reading every `every` seconds is the interval's aggregate (level and fundamental as
            # the energy mean, THD+N and THD at their worst, frequency and DC as means), and glitches are counted
            # throughout (one block per interval was read and the rest thrown away: 1 % coverage at a minute)
            over += bool(blk.overloaded)
            for c, x in (("L", blk.left), ("R", blk.right)):
                r = _read(x, fs, blk.tone_hz if tone else None, lo, hi, win, wt, family)
                for k in KEYS:
                    pend[c + k].append(r[k])
                pend[c + "glitches"].append(1 if E.glitches(np.asarray(x, dtype=float), fs, blk.tone_hz if tone else None) is not None else 0)
            if el + 1e-9 < due:
                continue
            due = (math.floor(el / every) + 1) * every if every > 0 else el     # a fixed grid, not from the last reading
            t.append(el)
            for c in "LR":
                for k in KEYS:
                    vals = np.asarray(pend[c + k], dtype=float)
                    fin = vals[np.isfinite(vals)]
                    if not len(fin):
                        # THD with nothing above the floor in every block read: below the floor (no reading: NaN)
                        cols[c + k].append(float("-inf") if k == "thd" and np.isneginf(vals).any() else float("nan"))
                    elif k in ("level", "fund"):
                        cols[c + k].append(float(10 * np.log10(np.mean(10 ** (fin / 10)))))
                    elif k in ("thdn", "thd"):
                        cols[c + k].append(float(fin.max()))
                    else:
                        cols[c + k].append(float(fin.mean()))
                    pend[c + k] = []
                cols[c + "glitches"].append(float(sum(pend[c + "glitches"])))
                pend[c + "glitches"] = []
            c0 = chans[0]
            ctx.point(dict({"trace": "", "x": E.num(el, 2), "unit": "s"},
                           **{c: dict({"level": E.num(cols[c + "level"][-1], 3)}, **({"thdn": E.num(cols[c + "thdn"][-1], 2)} if tone else {})) for c in chans}))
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
        below = int(np.sum(np.isneginf(v)))
        if below:                                   # every reading below the floor: counted, and no figure
            return {k: None for k in ("first", "last", "min", "max", "mean", "energyMean", "span", "drift", "sd", "minAt",
                                      "maxAt", "step", "stepAt")} | {"belowFloor": below}
        return None
    x, tt = v[ok], t[ok]
    step = np.abs(np.diff(x)) if len(x) > 1 else np.array([0.0])
    j = int(np.argmax(step)) if len(step) else 0
    # the mean of dB readings is a log average; an energy mean (as IEC 61672's time average, Leq) weighs the loud
    # readings as they are: 59 at -100 dBV and one at -70 average -99.5 in dB, -87.5 as energy
    energy = E.num(10 * math.log10(float(np.mean(10 ** (x / 10)))), dp) if dp <= 4 and np.all(x < 200) else None
    return {"first": E.num(x[0], dp), "last": E.num(x[-1], dp), "min": E.num(x.min(), dp), "max": E.num(x.max(), dp),
            "mean": E.num(x.mean(), dp), "energyMean": energy, "span": E.num(x.max() - x.min(), dp), "drift": E.num(x[-1] - x[0], dp),
            "belowFloor": int(np.sum(np.isneginf(v))),               # readings with nothing above the floor (THD), left out of the rest
            "sd": E.num(float(x.std(ddof=1)) if len(x) > 1 else 0.0, dp),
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
        if not tone or c not in played:             # nothing played (here): no distortion to speak of, the level is what there is;
            cols["thdn"] = cols["thd"] = np.full(len(t), np.nan)      # read against the largest noise bin it read +24 to +30 dB
        if tone and c not in played:                # nor a tone of its own: its largest bin is the other's crosstalk or noise
            cols["fund"] = cols["hz"] = np.full(len(t), np.nan)       # (-144 dBV wandering 987 to 1016 Hz), not a frequency
        series[c] = {k: [None if not math.isfinite(v) else round(float(v), DP[k] + 1) for v in cols[k]] for k in KEYS}
        chans[c] = {k: _stats(t, cols[k], DP[k]) for k in KEYS}
        if (c + "glitches") in raw.arrays:
            gl = raw.arrays[c + "glitches"].astype(float)
            series[c]["glitches"] = [int(v) for v in gl]
            chans[c]["glitches"] = int(np.nansum(gl))
        chans[c]["listening"] = not tone or c not in played
    c0 = played[0]
    lv = chans[c0]["level"]
    # the balance: the right input against the left, reading by reading (a volume control's tracking, a pair's match):
    # from the tone's own level where one plays (the band level took noise in at the bottom of a control's travel:
    # +0.5 dB at -90 dBV over -100/-96 dBV noise), from the band level with Listen; nothing with one channel played
    if len(played) < 2:
        bal, bal_of = np.full(len(t), np.nan), None
    elif tone:
        bal, bal_of = raw.arrays["Rfund"].astype(float) - raw.arrays["Lfund"].astype(float), "tone"
    else:
        bal, bal_of = raw.arrays["Rlevel"].astype(float) - raw.arrays["Llevel"].astype(float), "level"
    balance = [None if not math.isfinite(v) else round(float(v), 4) for v in bal]
    fin = np.isfinite(bal)
    worst = int(np.argmax(np.where(fin, np.abs(bal), -1))) if fin.any() else None
    hand = meta.get("hand")
    if hand:
        return _analyse_by_hand(raw, meta, t, chans, series, balance, worst, played, tone)
    # the drift to 0.01 dB, signed but never "+0.000" or "−0.000"
    # the level's drift of the channels the tone played (both when only listening); one alone is named, as its noise
    # on the other read as a drift of its own
    drifts = played if tone else "LR"
    summary = W.minus(f"{len(t)} readings over {_clock(float(t[-1]))} · " + (f"IN {drifts} " if len(drifts) == 1 else "") + "level " + " / ".join(
        W.fixed(chans[c]["level"]["drift"], 2, signed=True) for c in drifts if chans[c]["level"]) + " dB from first to last"
        + (" · THD+N " + " / ".join(f"{chans[c]['thdn']['min']:.1f} to {chans[c]['thdn']['max']:.1f}" for c in played if chans[c]["thdn"]) + " dB"
           if tone else ""))
    checks = []
    if meta.get("overloaded"):
        checks.append({"level": "bad", "text": f"The input clipped in {meta['overloaded']} reading(s): choose a higher input range."})
    if meta.get("cancelled"):
        checks.append({"level": "warn", "text": f"Stopped early, {_clock(float(t[-1]))} into {_clock(meta['duration'])}: the readings so far are saved."})
    return {"meas": "trend", "fs": fs, "signal": meta["signal"], "freq": E.num(meta.get("f"), 4), "level": meta.get("dbv"),
            "channelsPlayed": played, "inputRange": meta["input_range"], "fft": meta["fft"], "every": meta["every"],
            "duration": E.num(float(t[-1]), 2), "asked": meta["duration"], "points": len(t), "band": meta["band"],
            "weighting": meta["weighting"], "window": meta["window"], "loadOhms": meta.get("load_ohms") or None,
            "channels": chans, "graph": {"t": [round(float(v), 3) for v in t], "L": series["L"], "R": series["R"], "balance": balance},
            "balance": None if worst is None else {"worst": balance[worst], "at": round(float(t[worst]), 3),
                                                   "first": balance[0], "last": balance[-1], "of": bal_of},
            "balanceOf": bal_of,
            "stopped": "cancelled" if meta.get("cancelled") else None, "summary": summary, "checks": checks,
            "levelSpan": lv["span"] if lv else None}


def _analyse_by_hand(raw, meta, t, chans, series, balance, worst, played, tone) -> dict:
    hand = meta["hand"]
    labels = list(hand["labels"])
    places = hand_places(labels)
    x = places if places is not None else [float(i + 1) for i in range(len(labels))]
    rows = []
    for i, lab in enumerate(labels):
        rows.append({"label": lab, "x": x[i], "balance": balance[i],
                     **{c: {k: series[c][k][i] for k in KEYS} for c in "LR"}})
    what = hand["what"]
    summary = W.minus(f"{len(labels)} readings by hand against {what[0].lower() + what[1:]}"
               + (f" · balance within {max(abs(b) for b in balance if b is not None):.2f} dB" if any(b is not None for b in balance) and len(played) == 2 else "")
               + (" · THD+N " + " / ".join(f"{chans[c]['thdn']['min']:.1f} to {chans[c]['thdn']['max']:.1f}" for c in played if chans[c]["thdn"]) + " dB" if tone else ""))
    checks = []
    if meta.get("overloaded"):
        checks.append({"level": "bad", "text": f"The input clipped in {meta['overloaded']} reading(s): choose a higher input range."})
    if hand.get("held"):
        checks.append({"level": "warn", "text": f"Ended before reading {len(labels) + 1}, which was not played: {hand['held']} "
                                                "The readings so far are saved."})
    elif hand.get("stopped"):
        checks.append({"level": "warn", "text": "Stopped while it waited for the next reading: the readings so far are saved."})
    return {"meas": "trend", "fs": raw.fs, "signal": meta["signal"], "freq": E.num(meta.get("f"), 4), "level": meta.get("dbv"),
            "channelsPlayed": played, "inputRange": meta["input_range"], "inputRanges": meta.get("input_ranges"), "fft": meta["fft"],
            "every": 0.0, "duration": float(len(labels)), "asked": float(len(labels)), "points": len(labels), "band": meta["band"],
            "weighting": meta["weighting"], "window": meta["window"], "loadOhms": meta.get("load_ohms") or None,
            "channels": chans, "hand": {"what": what, "labels": labels, "numeric": places is not None, "rows": rows},
            "graph": {"t": [round(float(v), 6) for v in x], "L": series["L"], "R": series["R"], "balance": balance},
            "balance": None if worst is None else {"worst": balance[worst], "at": labels[worst], "first": balance[0], "last": balance[-1]},
            "stopped": "cancelled" if hand.get("stopped") else None, "summary": summary, "checks": checks,
            "levelSpan": chans[played[0]]["level"]["span"] if chans[played[0]]["level"] else None}
