"""Overload recovery: what a device does in the moments after it has been driven hard.

The Signal generator's burst is the stimulus: a tone at full level for some cycles, then the same tone 10, 20 or 40 dB
lower until the next burst (IEC 60268-3 has it so, 10 dB over rated level and back). A device that isn't overloaded
passes both parts at the same gain, and the quiet part stands the same number of dB under the burst as it was played.
One that is overloaded squashes the burst, and may then take time to come back: a valve stage whose coupling capacitor
charged through grid current sits with its bias shifted (blocking), the quiet tone comes back small or not at all, and
the output's mean wanders until the capacitor has discharged; a supply that sagged takes time to recover; a protection
circuit may mute.

Read here, per channel, from one block of the recording:
  compression   how many dB less than played the burst stands over the settled quiet tone (0: not overloaded)
  attack        how long after the burst starts it is within 1 dB of where it settles, and how far it overshot first
                (a compressor's or limiter's attack; recovery below is its release)
  recovery      how long after the burst ends the quiet tone is back within 1 dB of where it settles, and within 0.1 dB
  dip           its deepest departure in that time, dB, and when
  baseline      the largest shift of the output's mean (the tone averaged out) after the burst, volts, and how long it
                takes to come back to a tenth of that
The tone's amplitude is followed a cycle at a time (each cycle multiplied by sine and cosine at the tone's frequency),
and the burst periods in the block are laid over each other and averaged, so noise doesn't pass for a slow recovery.
"""
from __future__ import annotations

import math
from typing import Dict, Optional

import numpy as np

WITHIN_DB = 1.0
FINE_DB = 0.1
SQUASHED = 1.12                 # a burst under this many times (1 dB) the settled quiet tone is squashed flat: no timing to read
NO_BURST = 1.02                 # ... and under this (0.17 dB) there is no burst in what came back at all
# How the attack and the release are read (gen.timing): within so many dB of where the level settles, after the step up
# and after the step down; or the time constant, the time to make 63 % of the change in dB
RULES = {"Within 1 dB": (1.0, 1.0), "ANSI S3.22": (3.0, 4.0), "Time constant": None}
ANSI_STEP_DB = 35.0             # ANSI S3.22-1996 times attack and release on a 55 to 90 dB SPL step (35 dB), at 250-4000 Hz
RULE_NAMES = {"Within 1 dB": "within 1 dB", "ANSI S3.22": "3 dB / 4 dB (the criteria of ANSI S3.22)", "Time constant": "time constant (63 %)"}
ALIGN_TRIES = 8                 # offsets within a cycle tried to align the cycle grid to the burst's start
SLOW_CLEAR = 5.0                # a slow return is said only of a dip this many times the quiet tone's own cycle-to-cycle scatter (dB)
EXPANDED_DB = 0.5               # the quiet tone this much further down than played: expansion or gating, not overload
TAU = 1.0 - 1.0 / math.e
TREND_DB = 0.1                  # a reference stretch (the quiet part's last 30 %, the burst's second half) still moving by more than
                                # this from its first cycle to its last isn't settled: the times and the compression read short
POINTS = 600                    # points of the graph, across one burst period


def _per_cycle(x: np.ndarray, spc: int):
    """(amplitude, mean) of each whole cycle of x (spc frames to the cycle). The mean is the DC of a fit of DC, sine,
    cosine and the sine and cosine growing linearly across the cycle: a tone whose size changes within the cycle has a
    plain average of about -a'/omega (its envelope's slope over the angular frequency), which read as a shift of the
    output's mean where the device put none (1.2 mV at 100 Hz for 12 dB of gain coming back over 50 ms on 0.1 V)."""
    n = len(x) // spc
    seg = x[:n * spc].reshape(n, spc)
    k = np.arange(spc)
    s, c = np.sin(2 * np.pi * k / spc), np.cos(2 * np.pi * k / spc)
    mean = seg.mean(axis=1)
    d = seg - mean[:, None]
    amp = np.hypot(d @ s, d @ c) * 2 / spc
    if spc >= 10:                                     # five terms need room: under 10 frames a cycle the plain mean stands
        u = (k - (spc - 1) / 2) / spc
        mean = seg @ np.linalg.pinv(np.stack([np.ones(spc), s, c, u * s, u * c], axis=1))[0]
    return amp, mean


def _tau_ms(dep: np.ndarray, ms: float) -> Optional[float]:
    """The time constant of a departure (dB, a cycle apart, from the first whole cycle): the time from that cycle until
    the departure is down to 37 % of what it was there (63 % of the change made). None when there is no change to time."""
    if len(dep) < 3 or abs(dep[0]) < 0.05:
        return None
    hit = np.flatnonzero(np.abs(dep) <= (1 - TAU) * abs(dep[0]))
    return float(hit[0] * ms) if len(hit) else None


def analyse_channel(x: np.ndarray, fs: int, spc: int, on: int, period: int, down_db: float, rule: str = "Within 1 dB") -> Optional[dict]:
    """One channel's recovery from a block of the recording; None when the block holds under two burst periods or no
    burst is found in it. spc: frames to the tone's cycle; on, period: cycles; down_db: how far the quiet part was
    played under the burst."""
    x = np.asarray(x, dtype=float)
    # the cycle grid aligned to the burst: of ALIGN_TRIES offsets within a cycle, the one whose folded envelope rises most
    # sharply at the burst's start (on a grid from the block's first sample the times were off by up to a cycle)
    best = None
    for o in range(0, spc, max(1, spc // ALIGN_TRIES)):
        amp_o, mean_o = _per_cycle(x[o:], spc)
        n_o = len(amp_o) // period
        if n_o < 2:
            continue
        fold_o = amp_o[:n_o * period].reshape(n_o, period).mean(axis=0)
        sharp = float(np.max(np.roll(fold_o, -1) - fold_o))
        if best is None or sharp > best[0]:
            best = (sharp, amp_o, mean_o)
    if best is None:
        return None
    _, amp, mean = best
    n_per = len(amp) // period
    if n_per < 2:
        return None
    # the block starts anywhere in the burst period: find where the bursts begin (the cycle-to-cycle rise is largest)
    fold = amp[:n_per * period].reshape(n_per, period).mean(axis=0)
    rise = np.roll(fold, -1) - fold
    start = (int(np.argmax(rise)) + 1) % period
    # whole periods from the first burst on, each burst at its start
    first = start
    usable = (len(amp) - first) // period
    if usable < 1:
        return None
    a = amp[first:first + usable * period].reshape(usable, period).mean(axis=0)
    b = mean[first:first + usable * period].reshape(usable, period).mean(axis=0)
    rest_n = period - on
    if rest_n < 6:
        return None
    burst = float(np.median(a[1:on - 1])) if on >= 4 else float(a[:on].max())
    settled = float(np.median(a[on + int(rest_n * 0.7):period - 1]))
    if burst <= 0 or settled <= 0 or burst < settled * NO_BURST:
        return None                                   # nothing came back, or no burst at all in it (a steady tone)
    if burst < settled * SQUASHED:
        # the burst comes back no louder than the quiet tone: squashed flat by the overload (or the quiet tone was
        # played too close under it). A gate at 1.5 x (3.5 dB) read nothing here, and the message blamed the block
        return {"squashed": True, "burst": 20 * math.log10(burst / math.sqrt(2)), "rest": 20 * math.log10(settled / math.sqrt(2)),
                "stands": 20 * math.log10(burst / settled), "compression": float(down_db) - 20 * math.log10(burst / settled)}
    stands = 20 * math.log10(burst / settled)
    # the references tested for a trend (E1): the quiet part's last 30 % is 'where it settles' and the burst's second
    # half 'the burst' only if neither is still moving; a compressor whose release outlasts the quiet part read its
    # recovery at half its time and its compression at half its depth, with no word (AMH p.101: the interval should let
    # full gain recovery occur before the following burst)
    late = a[on + int(rest_n * 0.7):period - 1]
    quiet_trend = float(20 * math.log10(max(late[-1], 1e-12) / max(late[0], 1e-12))) if len(late) >= 3 else 0.0
    bl = a[on // 2:on - 1]
    burst_trend = float(20 * math.log10(max(bl[-1], 1e-12) / max(bl[0], 1e-12))) if len(bl) >= 3 else 0.0
    unsettled = abs(quiet_trend) > TREND_DB or abs(burst_trend) > TREND_DB
    dep = 20 * np.log10(np.maximum(a[on:], 1e-12) / settled)            # the quiet tone against where it settles, from the burst's end
    dep = dep[1:]                                     # the first cycle after the edge holds part of the edge itself
    ms = 1000.0 * spc / fs

    def back(within):
        """How long after the burst's end the departure stays within `within` dB: the last cycle outside, and the crossing
        into the first inside interpolated between the two (whole cycles jumped from 0 to 2 cycles: 10 ms for a 5 ms
        attack at 100 Hz)."""
        out = np.flatnonzero(np.abs(dep[:-1]) > within)                 # (the last cycle is the next burst's edge)
        if len(out) == 0:
            return 0.0
        i = int(out[-1])
        a, b = abs(float(dep[i])), abs(float(dep[i + 1])) if i + 1 < len(dep) else within
        frac = (a - within) / (a - b) if a > b else 1.0
        return float((i + 1 + min(1.0, max(0.0, frac))) * ms)          # +1 for the cycle dropped
    within = RULES.get(rule, RULES["Within 1 dB"])
    k = int(np.argmax(np.abs(dep[:-1]))) if len(dep) > 1 else 0
    base = b[on + 1:period - 1] - float(np.median(b[on + int(rest_n * 0.7):period - 1]))
    kb = int(np.argmax(np.abs(base))) if len(base) else 0
    shift = float(base[kb]) if len(base) else 0.0
    quiet = float(np.std(b[on + int(rest_n * 0.7):period - 1])) if rest_n > 10 else 0.0
    base_ms = None
    if abs(shift) > max(5 * quiet, 1e-7):
        late = np.flatnonzero(np.abs(base) > max(0.1 * abs(shift), 3 * quiet))
        base_ms = float((late[-1] + 2) * ms) if len(late) else 0.0
    else:
        shift = 0.0
    noise_db = float(np.std(dep[int(len(dep) * 0.7):-1])) if len(dep) > 10 else 0.0
    # the attack: the burst against where it settles (its second half), from its first whole cycle
    attack_ms, over_db = None, None
    if on >= 8:
        b_set = float(np.median(a[on // 2:on - 1]))
        bdep = 20 * np.log10(np.maximum(a[1:on - 1], 1e-12) / b_set) if b_set > 0 else np.zeros(0)
        if len(bdep):
            if within is None:
                attack_ms = _tau_ms(bdep, ms)
            else:
                outside = np.flatnonzero(np.abs(bdep) > within[0])
                attack_ms = 0.0 if len(outside) == 0 else float((outside[-1] + 2) * ms)
            over_db = float(np.max(bdep))
    return {"burst": 20 * math.log10(burst / math.sqrt(2)), "rest": 20 * math.log10(settled / math.sqrt(2)),
            "stands": stands, "compression": float(down_db) - stands,
            "recoveryMs": back(WITHIN_DB), "settleMs": back(FINE_DB) if noise_db < FINE_DB / 3 else None,
            "releaseMs": _tau_ms(dep[:-1], ms) if within is None else back(within[1]),
            "attackMs": attack_ms, "overshootDb": over_db,
            "dip": float(dep[k]) if len(dep) else 0.0, "dipMs": float((k + 1) * ms),
            "quietTrendDb": quiet_trend, "burstTrendDb": burst_trend, "unsettled": bool(unsettled),
            "baselineV": shift, "baselineMs": base_ms, "periods": int(usable),
            "_noise": noise_db, "_dep": np.concatenate([[np.nan], dep]), "_env": a, "_base": b - float(np.median(b[on + int(rest_n * 0.7):period - 1]))}


def analyse(blocks: Dict[str, np.ndarray], fs: int, hz: float, on: int, period: int, down_db: float, played: str = "LR",
            rule: str = "Within 1 dB") -> Optional[dict]:
    """The recovery of every channel that played, with a graph over one burst period: {"downDb", "onMs", "periodMs",
    "channels": {c: {...}}, "graph": {"ms": [...], c: {"env": dB against the settled quiet tone, "base": volts}},
    "text": a sentence}. None when it can't be read (too short a block, no burst found)."""
    spc = int(round(fs / hz))
    chans, graph, scatter = {}, {}, {}
    for c in "LR":
        if c not in played or c not in blocks:
            continue
        r = analyse_channel(np.asarray(blocks[c][0], dtype=float), fs, spc, on, period, down_db, rule)
        if r is None:
            continue
        if r.get("squashed"):
            chans[c] = {k: round(float(v), 3) for k, v in r.items() if k != "squashed"}
            chans[c]["squashed"] = True
            continue
        env = 20 * np.log10(np.maximum(r.pop("_env"), 1e-12) / (10 ** (r["rest"] / 20) * math.sqrt(2)))
        base = r.pop("_base")
        r.pop("_dep")
        scatter[c] = r.pop("_noise")
        graph[c] = {"env": [round(float(v), 3) for v in env], "base": [round(float(v), 7) for v in base]}
        chans[c] = {k: (None if v is None else round(float(v), 3 if k != "baselineV" else 7) if not isinstance(v, int) else v) for k, v in r.items()}
    if not chans:
        return None
    ms = 1000.0 * spc / fs
    timed = {c: ch for c, ch in chans.items() if not ch.get("squashed")}
    comp = max(ch["compression"] for ch in chans.values())
    if timed and comp < -EXPANDED_DB:
        # the quiet tone came back further down than it was played: an expander or a gate (or a gain that rises with
        # level), not an overload; it read 'not overloaded, as played' with a negative 'squashed by'
        worst = min(timed.values(), key=lambda ch: ch["compression"])
        text = (f"Expanded: the quiet tone comes back {-comp:.1f} dB further under the burst than it was played ({down_db:g} dB): an expander or a "
                f"gate, or a gain that rises with level. It takes {worst['recoveryMs']:.0f} ms to settle within 1 dB after the burst ends"
                + (f"; the burst settles within 1 dB {worst['attackMs']:.0f} ms after it starts." if worst.get("attackMs") is not None else "."))
        return {"downDb": float(down_db), "onMs": round(on * ms, 3), "periodMs": round(period * ms, 3), "cycleMs": round(ms, 5), "rule": rule, "ruleName": RULE_NAMES.get(rule, rule),
                "channels": chans, "graph": dict(graph, ms=[round(i * ms, 4) for i in range(period)], on=on), "text": text,
                "overloaded": False, "squashed": False, "expanded": True}
    if not timed:
        sq = max(chans.values(), key=lambda ch: ch["compression"])
        text = (f"The burst comes back no louder than the quiet tone ({sq['stands']:+.1f} dB over it, played {down_db:g} dB over): the device is "
                f"squashed flat at this level, {comp:.1f} dB of compression, and there is no step for the recovery to be timed from. "
                "Lower the level, or set the quiet tone further down.")
        return {"downDb": float(down_db), "onMs": round(on * ms, 3), "periodMs": round(period * ms, 3), "cycleMs": round(ms, 5), "rule": rule, "ruleName": RULE_NAMES.get(rule, rule),
                "channels": chans, "graph": dict(graph, ms=[round(i * ms, 4) for i in range(period)], on=on), "text": text,
                "overloaded": True, "squashed": True}
    worst = max(timed.values(), key=lambda ch: ch["recoveryMs"])
    # the quiet tone's return is read from its own timing, not from the compression: a device that mutes, gates with a
    # hold or blocks after the burst while hardly squashing it is timed too (it read 'there at once' at 150 ms muted)
    # Slow only where the quiet tone stays DOWN past two cycles, by more than its own scatter: the dip alone said
    # 'takes 0 ms ... muting' of a loopback at 12 kHz (the burst's edge in the first kept cycle, +2.4 dB), a rise in the
    # last cycle before the next burst said 19 ms at 9.6 kHz, and a quiet tone 5 dB over the noise was said to mute
    late = [ch for c, ch in timed.items()
            if ch["recoveryMs"] > 2 * ms and ch["dip"] < -max(WITHIN_DB, SLOW_CLEAR * scatter.get(c, 0.0))]
    slow = comp < 0.5 and bool(late)
    if slow:
        worst = max(late, key=lambda ch: ch["recoveryMs"])
        text = ((f"The burst isn't squashed (it stands {worst['stands']:.2f} dB over the quiet tone, as played: {down_db:g} dB)" if comp < 0.1 else
                 f"The burst is hardly squashed ({comp:.2f} dB: it stands {worst['stands']:.2f} dB over the quiet tone, played {down_db:g} dB)")
                + f", but the quiet tone takes {worst['recoveryMs']:.0f} ms to come back within 1 dB after it (deepest {worst['dip']:+.1f} dB, "
                f"{worst['dipMs']:.0f} ms after the burst): muting or gating with a hold, or blocking with little compression.")
    elif comp < 0.5:
        text = (f"Not overloaded: the burst stands {worst['stands']:.2f} dB over the quiet tone, as played ({down_db:g} dB), and the quiet "
                "tone is there at once. For its recovery, raise the level until the burst is squashed.")
    else:
        text = (f"The burst is squashed by {comp:.1f} dB. " + ("The quiet tone is back within 1 dB at once" if worst["recoveryMs"] <= 2 * ms
                else f"The quiet tone takes {worst['recoveryMs']:.0f} ms to come back within 1 dB (deepest {worst['dip']:+.1f} dB, {worst['dipMs']:.0f} ms after the burst)")
                + (f"; the output's mean shifts {1000 * abs(worst['baselineV']):.3g} mV and takes {worst['baselineMs']:.0f} ms to return." if worst.get("baselineMs") else ".")
                + (f" The burst itself settles within 1 dB {worst['attackMs']:.0f} ms after it starts, overshooting {worst['overshootDb']:+.1f} dB first: "
                   "for a compressor, its attack (and the quiet tone's return, its release)." if rule == "Within 1 dB" and (worst.get("attackMs") or 0) > 2 * ms else
                   f" Read as {rule}: attack {worst['attackMs']:.0f} ms, release {worst['releaseMs']:.0f} ms (overshoot {worst['overshootDb']:+.1f} dB)."
                   if rule != "Within 1 dB" and worst.get("attackMs") is not None and worst.get("releaseMs") is not None else ""))
    if len(timed) < len(chans):
        text += " The other channel's burst is squashed flat to the quiet tone: nothing to time there."
    return {"downDb": float(down_db), "onMs": round(on * ms, 3), "periodMs": round(period * ms, 3), "cycleMs": round(ms, 5), "rule": rule, "ruleName": RULE_NAMES.get(rule, rule),
            "channels": chans, "graph": dict(graph, ms=[round(i * ms, 4) for i in range(period)], on=on), "text": text,
            "overloaded": comp >= 0.5, "squashed": False, "slowReturn": bool(slow)}
