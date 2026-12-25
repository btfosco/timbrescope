"""Switching transients: the pop or thump a device puts out when it is switched on or off, a relay closes or an input
is changed.

Nothing plays. The analyzer listens for as long as asked, on a fixed input range, while the person at the bench throws
the switch; afterwards the recording is searched for its largest excursion. The readings are that peak (in volts: it
is what a loudspeaker's cone, or the next stage's input, has to take), when it came, how long the disturbance lasted,
and, with a load named, the energy it put into it.

The inputs are AC-coupled, so a steady DC offset doesn't show: only its arrival does, as a step that decays over a
fraction of a second. What is steady is the analyzer's own resting level after the coupling, a few mV: it is taken off
before the peak is looked for. The input range is fixed (nothing can be tried twice): start on the least sensitive,
+42 dBV, which takes the largest peaks, and come down if the pop turns out small. After a change of range the inputs
drift for seconds, so listening waits SETTLE_S from the change.

The run asks its session to throw no block away (qa403.live) and lists what was lost all the same: `losses`, entries as a
recording of the inputs has them in its `lost`. A loss that was counted has silence in its place, which the analysis leaves
out; one only estimated from when the transfers came is listed, and what follows it stands that much too early.
"""
from __future__ import annotations

import math
import time
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import awake
from . import engine as E
from .settings import wiring
from qa403 import measure as M

BLOCK = 8192
AHEAD_S = 0.8                      # queued with the analyzer: how long the program may be held up before the stream runs dry
REPORT_S = 0.25                    # between two reports of progress, at least: each waits for the controller's lock
ENVELOPE_POINTS = 1500             # the whole recording, as the largest and smallest sample in each of this many slices
ZOOM_S = (0.05, 0.25)              # around the peak: this long before it and after it, sample by sample
WIDTH_FRACTION = 0.1               # the pop lasts from the first to the last sample over a tenth of its peak
QUIET_S = 0.25                     # the baseline: the quietest stretch this long
# After an input-range change, before listening. On the idle loopback (14 Nov 2026) the inputs drifted by millivolts
# after a change, falling over seconds (on R, +42 to 0 dBV: 1.5 mV half a second in, 0.3 mV at 2 s), so a recording
# started at once found a "pop". What counts is the found-threshold: from +24 dBV up it is near 1 mV and 3 s clears it
# (15 idle runs on +24, +30, +42: nothing found); on +18 dBV and below it is 20 to 90 microvolts and the drift stays near
# it for seconds (0 dBV: 5 s, 3 of 5 idle runs found something; 6.5 s, 2; 8 s, none; +6, +12, +18 at 8 s: none of 15).
SETTLE_S = 8.0                     # +18 dBV and the more sensitive ranges (one unit's drift: the fallback where the unit's own isn't known)
SETTLE_COARSE_S = 3.0              # +24 dBV and up
SETTLE_MIN_S = 1.0                 # the wait is never under this, and after the unit's own settling (or the fixed figures) the
SETTLE_CAP_S = 20.0                # inputs are watched until they stop moving, at most this long
COARSE_FROM_DBV = 24


def _settle(ctx: E.Ctx) -> dict:
    """Wait until the inputs have settled after the range change, saying so (the person mustn't switch yet): at least
    this unit's own settling on this range as Analyzer baseline timed it (else the fixed figures, one unit's drift),
    then watching the inputs until they stop moving, up to SETTLE_CAP_S (E2). Returns what wait_settled does."""
    qa = ctx.qa
    rng = int(getattr(qa, "input_range", 0) or 0)
    own = E.unit_settle_s(qa, rng)
    need = float(own) if own is not None else (SETTLE_COARSE_S if rng >= COARSE_FROM_DBV else SETTLE_S)
    return E.wait_settled(ctx, max(SETTLE_MIN_S, need), SETTLE_CAP_S, "The inputs settling after the range change")


Spans = Sequence[Tuple[int, int]]  # (first frame, past the last), in order


def _quiet_rows(x: np.ndarray, fs: int, gaps: Spans) -> np.ndarray:
    """The recording cut into stretches of QUIET_S, a row each, those with silence put in them left out; where that is all
    of them, the longest stretch without any."""
    q = max(8, int(QUIET_S * fs))
    m = len(x) // q
    rows = x[:m * q].reshape(m, q) if m else x.reshape(1, -1)
    if gaps:
        ok = np.ones(len(rows), dtype=bool)
        for a, b in gaps:
            ok[a // q:(b - 1) // q + 1] = False
        ends = [0] + [k for g in gaps for k in g] + [len(x)]
        rows = rows[ok] if ok.any() else x[slice(*max(zip(ends[::2], ends[1::2]), key=lambda g: g[1] - g[0]))].reshape(1, -1)
    return rows if rows.shape[1] else x.reshape(1, -1)


def _bridged(x: np.ndarray, gaps: Spans) -> np.ndarray:
    """x with a straight line across each gap, for what filters it: a step into silence is a click that wasn't there."""
    if not gaps:
        return x
    there = np.ones(len(x), dtype=bool)
    for a, b in gaps:
        there[a:b] = False
    if not there.any():
        return x
    k = np.arange(len(x))
    return np.interp(k, k[there], x[there])


def _resting(x: np.ndarray, fs: int, gaps: Spans = ()) -> float:
    """The analyzer's resting level on this input: the mean of the quietest QUIET_S stretch (least RMS about its mean).
    On the idle loopback (14 Nov 2026) -1.2 mV on L and 8.5 mV on R on the 0 dBV range, 6.4 and -9.9 mV on +42 dBV,
    the same 12 s after a range change as at once: read as it was, an idle input "found" a pop that size."""
    x = np.asarray(x, dtype=float)
    if len(x) < max(8, int(QUIET_S * fs)):
        return float(np.median(x)) if len(x) else 0.0
    seg = _quiet_rows(x, fs, gaps)
    mean = seg.mean(axis=1)
    rms = np.sqrt(np.mean((seg - mean[:, None]) ** 2, axis=1))
    return float(mean[int(np.argmin(rms))])


def acquire(ctx: E.Ctx) -> E.Raw:
    with awake.awake("a run listens to the analyzer's inputs"):
        return _acquire(ctx)


def _acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["pop"], wiring(s["path"])
    fs = qa.sample_rate
    dur = float(g["duration"])
    E._set_range(ctx, int(g["range"]))
    waited = _settle(ctx)
    need = int(math.ceil(dur * fs / BLOCK)) * BLOCK
    ls, rs, got, peak, over, cancelled = [], [], 0, 0.0, False, False
    meds = []                          # each block's median: the resting level so far, for the largest-so-far shown
    ctx.progress(0, need, "Listening: switch the device now")
    said = time.monotonic()
    with qa.live(block=BLOCK, queue_blocks=8, keep_when_full=True, ahead_s=AHEAD_S) as sess:
        while got < need:
            if ctx.should_stop():
                cancelled = True
                break
            blk = sess.next_block()
            if blk is None:
                break
            ls.append(blk.left.astype(np.float32))
            rs.append(blk.right.astype(np.float32))
            got += BLOCK
            over = over or bool(blk.overloaded)
            x = np.stack([blk.left, blk.right])
            if blk.filled:                 # silence put in: no part of what the inputs read
                x = np.delete(x, np.concatenate([np.arange(a, b) for a, b in blk.filled]), axis=1)
            if x.shape[1]:
                meds.append(np.median(x, axis=1))
                peak = max(peak, float(np.max(np.abs(x - np.median(meds, axis=0)[:, None]))))
            if time.monotonic() - said >= REPORT_S:
                said = time.monotonic()
                ctx.progress(min(got, need), need, f"Listening, {got / fs:.0f} of {dur:.0f} s · the largest so far {_volts(peak)}")
    losses = sess.losses(got)              # (of what is in the recording: nothing after its end counts)
    if got < fs // 2:
        if cancelled:
            raise E.Cancelled("cancelled")
        raise E.MeasureError("less than half a second recorded")
    return E.Raw("pop", fs, {"lost": len(losses), "L": np.concatenate(ls), "R": np.concatenate(rs)},
                 {"input_range": qa.input_range, "overloaded": over, "cancelled": cancelled, "asked": dur,
                  "in_wiring": w["in"], "load_ohms": E.load_ohms(s), "waited": waited,
                  "lost": len(losses), "losses": losses, "lostFrames": sum(e["frames"] or 0 for e in losses),
                  "behindMs": round(1000 * sess.behind_s(got), 1)})


def _volts(v: float) -> str:
    a = abs(v)
    return f"{v:.2f} V" if a >= 1 else f"{v * 1e3:.1f} mV" if a >= 1e-3 else f"{v * 1e6:.0f} µV"


def _span(s: float) -> str:
    return f"{s:.2f} s" if s >= 0.9995 else f"{s * 1e3:.0f} ms" if s >= 0.0095 else f"{s * 1e3:.1f} ms"


def loss_words(losses: List[dict], fs: int) -> str:
    """What a run's losses are and mean, and what to do, for its warning (its first sentence is the notice's head)."""
    guessed = [e for e in losses if e["estimated"]]
    # an entry without a length: up to its `withinFrames` where the timing says that much, else it says nothing
    length = lambda es: sum((e["frames"] if e["frames"] is not None else e["withinFrames"] or 0) for e in es) / fs  # noqa: E731
    unknown = [e for e in guessed if e["frames"] is None and e["withinFrames"] is None]
    long = _span(length(losses)) if length(losses) else ""
    if unknown:
        long = f"at least {long}" if long else "an unknown length"
    n, first = len(losses), losses[0]["frame"] / fs
    where = f", {first:.2f} s in" if n == 1 else f" at {n} places, the first {first:.2f} s in"
    text = f"Part of the recording {'may be' if len(guessed) == n else 'is'} missing: {long}{where}. "
    if guessed:
        late = length([e for e in guessed if e not in unknown])
        text += (f"A pop there may have been missed, and times after {guessed[0]['frame'] / fs:.2f} s may be "
                 + (f"about {_span(late)} too early. " if late and not unknown else "too early. "))
    else:
        text += "A pop there was missed. "
    return text + "Listen again with less running on the computer."


def _channel(x: np.ndarray, fs: int, load: float, gaps: Spans = ()) -> dict:
    x = np.asarray(x, dtype=float)
    joined = _bridged(x, gaps)
    n = len(x)
    i = int(np.argmax(np.abs(x)))
    pk = float(x[i])
    # the true peak, between the samples round the largest, beside it: a switch's edge can be sharper than the inputs'
    # band, and then the band-limited waveform between the samples rings over the voltage there was; the largest sample
    # stays the peak (and what the limit grades)
    tp = M.true_peak_signed(joined[max(0, i - 256):i + 257])           # with its own sign, not the largest sample's
    # the baseline: the quietest stretch of the recording (its RMS), which the pop has to stand clear of
    seg = _quiet_rows(x, fs, gaps)
    rms = np.sqrt(np.mean((seg - seg.mean(axis=1, keepdims=True)) ** 2, axis=1))
    quiet = float(rms.min())
    # the A-weighted 20 Hz to 20 kHz peak, dBV: how click-and-pop figures are quoted (TI SLAAED0, Maxim: a 20 Hz high-pass,
    # an AES17 20 kHz low-pass, A-weighting; 1 mV is -60 dBV), beside the full-band sample peak the cone has to take
    X = np.fft.rfft(joined - joined.mean())
    fx = np.fft.rfftfreq(n, 1 / fs)
    ga = np.sqrt(M.a_weighting(np.maximum(fx, 1e-3))) * ((fx >= 20.0) & (fx <= 20000.0))
    xa = np.fft.irfft(X * ga, n)
    for a, b in gaps:
        xa[a:b] = 0.0
    pk_a = float(np.max(np.abs(xa)))
    out = {"peakV": E.num(pk, 6), "truePeakV": E.num(tp, 6), "peakPos": E.num(float(x.max()), 6), "peakNeg": E.num(float(x.min()), 6),
           "peakAV": E.num(pk_a, 6), "peakADbv": E.num(20 * math.log10(max(pk_a, 1e-12)), 2),
           "atS": E.num(i / fs, 4), "quietRms": E.num(quiet, 9), "quietDbv": E.num(20 * math.log10(max(quiet, 1e-12)), 2),
           "found": bool(abs(pk) > max(10 * quiet, 2e-5))}
    if not out["found"]:
        out.update(widthMs=None, energyJ=None, startS=None)
        return out
    over = np.flatnonzero(np.abs(x) > max(WIDTH_FRACTION * abs(pk), 5 * quiet))
    # the burst around the peak: the samples over the threshold with no gap longer than 50 ms between them
    gap = int(0.05 * fs)
    k = int(np.searchsorted(over, i))
    a = b = min(k, len(over) - 1)
    while a > 0 and over[a] - over[a - 1] <= gap:
        a -= 1
    while b < len(over) - 1 and over[b + 1] - over[b] <= gap:
        b += 1
    i0, i1 = int(over[a]), int(over[b])
    out.update(startS=E.num(i0 / fs, 4), widthMs=E.num((i1 - i0 + 1) / fs * 1000, 3),
               energyJ=E.num(float(np.sum(x[i0:i1 + 1] ** 2)) / fs / load, 9) if load > 0 else None)
    return out


def analyse(raw: E.Raw, s: dict) -> dict:
    meta, fs = raw.meta, raw.fs
    load = float(meta.get("load_ohms") or 0.0)
    # the analyzer's own resting level taken off first: steady, a few mV, and no device's (the inputs are AC-coupled)
    # (silence that stands for lost frames is left out, and drawn at the resting level)
    losses = meta.get("losses")
    gaps = [(e["frame"], e["frame"] + e["frames"]) for e in losses or [] if e["filled"]]
    rest = {c: _resting(raw.arrays[c], fs, gaps) for c in "LR"}
    xs = {c: raw.arrays[c].astype(float) - rest[c] for c in "LR"}
    for a, b in gaps:
        xs["L"][a:b] = xs["R"][a:b] = 0.0
    n = len(xs["L"])
    chans = {c: dict(_channel(xs[c], fs, load, gaps), restV=E.num(rest[c], 7)) for c in "LR"}
    # the whole recording as an envelope, and the stretch around the larger channel's peak sample by sample
    k = max(1, n // ENVELOPE_POINTS)
    m = n // k
    graph: Dict[str, object] = {"dt": k / fs, "n": m}
    for c in "LR":
        seg = xs[c][:m * k].reshape(m, k)
        graph[c] = {"min": [E.num(v, 6) for v in seg.min(axis=1)], "max": [E.num(v, 6) for v in seg.max(axis=1)]}
    big = max("LR", key=lambda c: abs(chans[c]["peakV"]))
    i = int(round(chans[big]["atS"] * fs))
    a, b = max(0, i - int(ZOOM_S[0] * fs)), min(n, i + int(ZOOM_S[1] * fs))
    step = max(1, (b - a) // 6000)
    graph["zoom"] = {"t0": a / fs, "dt": step / fs, "peakS": i / fs,
                     **{c: [E.num(v, 6) for v in xs[c][a:b:step]] for c in "LR"}}
    found = [c for c in "LR" if chans[c]["found"]]
    summary = ("Pop " + " / ".join(_volts(chans[c]["peakV"]) if chans[c]["found"] else "none" for c in "LR")
               + (f" peak, {chans[big]['atS']:.2f} s in" if found else " in " + f"{n / fs:.0f} s"))
    checks = []
    if losses:
        checks.append({"level": "warn", "text": loss_words(losses, fs)})
    if meta.get("overloaded"):
        checks.append({"level": "bad", "text": "The input clipped: the peak is larger than this range reads. Choose a higher input "
                                               "range and switch again."})
    if not found:
        checks.append({"level": "warn", "text": "Nothing stood out of the noise: was the device switched while the app listened? "
                                                "A small pop may need a more sensitive input range."})
    if meta.get("cancelled"):
        checks.append({"level": "warn", "text": "Stopped early: what was recorded is saved."})
    return {"waited": raw.meta.get("waited"), "meas": "pop", "fs": fs, "duration": E.num(n / fs, 3), "asked": meta.get("asked"), "inputRange": meta["input_range"],
            "overloaded": bool(meta.get("overloaded")), "loadOhms": load or None, "channels": chans, "graph": graph,
            "stopped": "cancelled" if meta.get("cancelled") else None, "summary": summary, "checks": checks,
            # (a run of 0.63.0 or before has a number among its arrays, which says nothing of place or length)
            **({k: meta.get(k) for k in ("lost", "losses", "lostFrames", "behindMs")} if losses is not None else {})}
