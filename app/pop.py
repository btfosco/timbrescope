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
"""
from __future__ import annotations

import math
import time
from typing import Dict, Optional

import numpy as np

from . import engine as E
from .settings import wiring
from qa403 import measure as M

BLOCK = 8192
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
SETTLE_FACTOR = 1.5                # the unit's own settling as Check the analyzer timed it, with this margin ...
SETTLE_MIN_S = 1.0                 # ... and never under this
COARSE_FROM_DBV = 24


def _settle(ctx: E.Ctx) -> None:
    """Wait until the settle for the input range has passed since it last changed, saying so (the person mustn't switch
    yet)."""
    qa = ctx.qa
    rng = int(getattr(qa, "input_range", 0) or 0)
    need = SETTLE_COARSE_S if rng >= COARSE_FROM_DBV else SETTLE_S
    # this unit's own settling on this range, as Check the analyzer timed it (with a margin), where it is known: the
    # fixed figures were one unit's drift
    own = ((getattr(qa, "unit", None) or {}).get("settle") or {}).get(str(rng))
    if own is not None:
        need = max(SETTLE_MIN_S, SETTLE_FACTOR * float(own))
    end = float(getattr(qa, "input_changed_at", 0.0) or 0.0) + need
    while True:
        left = end - time.monotonic()
        if left <= 0:
            return
        ctx.check()
        ctx.progress(0, 1, f"The inputs settling after the range change, {math.ceil(left):.0f} s: don't switch yet")
        time.sleep(min(0.25, left))


def _resting(x: np.ndarray, fs: int) -> float:
    """The analyzer's resting level on this input: the mean of the quietest QUIET_S stretch (least RMS about its mean).
    On the idle loopback (14 Nov 2026) -1.2 mV on L and 8.5 mV on R on the 0 dBV range, 6.4 and -9.9 mV on +42 dBV,
    the same 12 s after a range change as at once: read as it was, an idle input "found" a pop that size."""
    x = np.asarray(x, dtype=float)
    q = max(8, int(QUIET_S * fs))
    m = len(x) // q
    if m < 1:
        return float(np.median(x)) if len(x) else 0.0
    seg = x[:m * q].reshape(m, q)
    mean = seg.mean(axis=1)
    rms = np.sqrt(np.mean((seg - mean[:, None]) ** 2, axis=1))
    return float(mean[int(np.argmin(rms))])


def acquire(ctx: E.Ctx) -> E.Raw:
    s, qa = ctx.settings, ctx.qa
    g, w = s["pop"], wiring(s["path"])
    fs = qa.sample_rate
    dur = float(g["duration"])
    E._set_range(ctx, int(g["range"]))
    _settle(ctx)
    need = int(math.ceil(dur * fs / BLOCK)) * BLOCK
    ls, rs, got, peak, over, cancelled = [], [], 0, 0.0, False, False
    meds = []                          # each block's median: the resting level so far, for the largest-so-far shown
    ctx.progress(0, need, "Listening: switch the device now")
    with qa.live(block=BLOCK, queue_blocks=8) as sess:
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
            meds.append((float(np.median(blk.left)), float(np.median(blk.right))))
            rl, rr = (float(np.median([m[i] for m in meds])) for i in (0, 1))
            peak = max(peak, float(np.max(np.abs(blk.left - rl))), float(np.max(np.abs(blk.right - rr))))
            ctx.progress(min(got, need), need, f"Listening, {got / fs:.0f} of {dur:.0f} s · the largest so far {_volts(peak)}")
    lost = int(getattr(sess.stats, "dropped", 0) + getattr(sess.stats, "underruns", 0))      # blocks the reader missed: a pop in one is missed
    if got < fs // 2:
        if cancelled:
            raise E.Cancelled("cancelled")
        raise E.MeasureError("less than half a second recorded")
    return E.Raw("pop", fs, {"lost": lost, "L": np.concatenate(ls), "R": np.concatenate(rs)},
                 {"input_range": qa.input_range, "overloaded": over, "cancelled": cancelled, "asked": dur,
                  "in_wiring": w["in"], "load_ohms": E.load_ohms(s)})


def _volts(v: float) -> str:
    a = abs(v)
    return f"{v:.2f} V" if a >= 1 else f"{v * 1e3:.1f} mV" if a >= 1e-3 else f"{v * 1e6:.0f} µV"


def _channel(x: np.ndarray, fs: int, load: float) -> dict:
    x = np.asarray(x, dtype=float)
    n = len(x)
    i = int(np.argmax(np.abs(x)))
    pk = float(x[i])
    # the true peak, between the samples round the largest, beside it: a switch's edge can be sharper than the inputs'
    # band, and then the band-limited waveform between the samples rings over the voltage there was; the largest sample
    # stays the peak (and what the limit grades)
    tp = M.true_peak_signed(x[max(0, i - 256):i + 257])           # with its own sign, not the largest sample's
    q = max(8, int(QUIET_S * fs))
    # the baseline: the quietest stretch of the recording (its RMS), which the pop has to stand clear of
    m = n // q
    seg = x[:m * q].reshape(m, q) if m else x.reshape(1, -1)
    rms = np.sqrt(np.mean((seg - seg.mean(axis=1, keepdims=True)) ** 2, axis=1))
    quiet = float(rms.min())
    # the A-weighted 20 Hz to 20 kHz peak, dBV: how click-and-pop figures are quoted (TI SLAAED0, Maxim: a 20 Hz high-pass,
    # an AES17 20 kHz low-pass, A-weighting; 1 mV is -60 dBV), beside the full-band sample peak the cone has to take
    X = np.fft.rfft(x - x.mean())
    fx = np.fft.rfftfreq(n, 1 / fs)
    ga = np.sqrt(M.a_weighting(np.maximum(fx, 1e-3))) * ((fx >= 20.0) & (fx <= 20000.0))
    xa = np.fft.irfft(X * ga, n)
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
    rest = {c: _resting(raw.arrays[c], fs) for c in "LR"}
    xs = {c: raw.arrays[c].astype(float) - rest[c] for c in "LR"}
    n = len(xs["L"])
    chans = {c: dict(_channel(xs[c], fs, load), restV=E.num(rest[c], 7)) for c in "LR"}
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
    if meta.get("lost"):
        checks.append({"level": "warn", "text": f"{meta['lost']} block{'s' if meta['lost'] > 1 else ''} of the listening were lost (the Mac fell behind the stream): a pop "
                                                "in one of them was missed. Listen again with less running on the Mac."})
    if meta.get("overloaded"):
        checks.append({"level": "bad", "text": "The input clipped: the peak is larger than this range reads. Choose a higher input "
                                               "range and switch again."})
    if not found:
        checks.append({"level": "warn", "text": "Nothing stood out of the noise: was the device switched while the app listened? "
                                                "A small pop may need a more sensitive input range."})
    if meta.get("cancelled"):
        checks.append({"level": "warn", "text": "Stopped early: what was recorded is kept."})
    return {"meas": "pop", "fs": fs, "duration": E.num(n / fs, 3), "asked": meta.get("asked"), "inputRange": meta["input_range"],
            "overloaded": bool(meta.get("overloaded")), "loadOhms": load or None, "channels": chans, "graph": graph,
            "stopped": "cancelled" if meta.get("cancelled") else None, "summary": summary, "checks": checks}
