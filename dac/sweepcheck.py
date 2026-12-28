"""Whether a recorded sweep is whole: what was recorded held against the sweep that was written (dac.signals.response), not
against anything made of the recording itself.

A device that does the same at every instant can do little to a sweep abruptly. As the sweep passes a frequency f its
response is spread over the time t_F = sqrt(L / f) (L the time in which the frequency rises e times), whatever the device: a
filter's sharpest edge, or its narrowest notch, takes the output about that long to fall. So

- silence: the recording stands far under the sweep for longer than a sine's own passage through zero, within the band,
  and falls to it, or comes back from it, within about a cycle: something went silent;
- the sweep's gain, its size and phase against the written one, is read in blocks an eighth of t_F long (a cycle and a half
  at least). A block that the ones before it and after it do not foresee, or a phase that is somewhere else after it than
  before it and stays there, is a break. How much time was lost there is what the sweep after the break is out against the
  sweep before it: the slope of its phase against the frequency.

A break in a stretch the device lets nothing through, above its band, is seen only where other sweeps show it (compare). A
mute that lasts to the sweep's end leaves nothing after it to be held against, and is what a filter that ends the band there
looks like. With several sweeps the others show it; of one sweep, ends_at says where its response ends, for the caller to say
that it cannot tell the two apart. [The method is the program's own.]"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import numpy as np

from dac.signals import response as _SR

PARTS = 8                    # blocks to t_F
CYCLES = 1.5                 # a block's least length
SIDE = 4                     # the blocks either side that foresee one
FAR = 24                     # the blocks either side whose delay is compared, past the SIDE nearest
SILENT = 0.03                # of the sweep's own size there: silence ...
QUIET_TIMES = 6.0            # ... or this many times the noise's RMS, where that is more
CLEAR_TIMES = 2.0            # the sweep beside a silence stands over this many times what counts as one there ...
ABRUPT = ((3.0, 0.85), (6.0, 0.6))  # ... and beside one of fewer cycles than the first has the second of its size at the edge
LEAP = 12.0                  # ... or comes back, where a mute ends within a cycle, at this many times what counts as silence
SMEARED = 0.2                # a mute's edge, smeared by a filter, is this share of the mute at most
STRAIGHT = 0.05              # a gain that goes through nothing on a line (a notch) is off that line by no more than this
OUT = 10.0                   # a block this many times as far out as its neighbours usually are
NOISE_OUT = 8.0              # ... and this many times as far as the noise puts it
JUMP_LEAST = 0.02            # and at least this (of the gain; rad)
SLIP_LINE = 0.1              # a loss leaves the phase either side on a line to this (rad) ...
SLIP_TURN = 0.6              # ... turns it by what it delays, to this ...
SLIP_SIZE = 0.5              # ... leaves the size, to this (of its logarithm) ...
SLIP_BEND = (0.0015, 0.02)   # ... and bends it no more, on the straighter side, than this: rad, and a share of that turn
BAND_DB = -3.0               # the band ends where the gain has fallen by this
NEAR_EDGE = 6.0              # ... and is read to within this many t_F of it
GONE_DB = -40.0              # the response has ended where the gain stays under this of its usual size ...
GONE_SHARE = 0.88            # ... and has ended early under this share of the highest frequency it could reach
FAR_UNDER = 0.4              # a sweep is silent where its gain is under this of another sweep's there ...
FAR_LEAST = 4                # ... for this many blocks on end


@dataclass
class Break:
    """One break: `at` seconds after the sweep's first frame, `kind` "silent", "slip" or "broken", long_s how long it lasts
    (silent) or how much later (negative: earlier) the sweep comes after it (slip)."""
    at: float
    kind: str
    long_s: float = 0.0


@dataclass
class Gain:
    """The sweep's gain, a block each: where it lies (s from the sweep's first frame), its frequency, its length, its
    complex gain."""
    t: np.ndarray
    f: np.ndarray
    long: np.ndarray
    g: np.ndarray


def _blocks(lay: _SR.Layout, L: float) -> np.ndarray:
    """The edges (s) of the blocks, from the sweep's first frame to its last."""
    T = lay.sweep_s
    edges = [0.0]
    while edges[-1] < T:
        t = edges[-1]
        f = lay.f1 * math.exp((T - t if lay.direction == _SR.DOWN else t) / L)
        edges.append(t + max(CYCLES / f, math.sqrt(L / f) / PARTS, 4.0 / lay.rate))
    return np.array(edges[:-1])


def gain(y: np.ndarray, fo: float, lay: _SR.Layout, delay_s: float) -> Tuple[Gain, np.ndarray]:
    """The gain of a recorded sweep y (at fo, its index 0 the sweep's first frame) that comes delay_s late, and the
    written sweep at y's frames."""
    L = lay.sweep_s / math.log(lay.f2 / lay.f1)
    t = np.arange(len(y)) / fo - delay_s
    phase, f, size = _SR.sweep_at(lay, t)
    on = (t >= 0) & (t < lay.sweep_s)
    size = np.where(on, size, 0.0)
    if lay.direction == _SR.DOWN:
        phase = np.pi - phase                                  # the same sine, its phase rising
    c, s = size * np.cos(phase), size * np.sin(phase)
    edges = _blocks(lay, L)
    at = np.clip(np.round((edges + delay_s) * fo).astype(int), 0, len(y) - 1)
    keep = np.flatnonzero(np.diff(at) > 3)
    cut = np.unique(np.concatenate([at[keep], at[keep + 1]]))

    def add(v):
        return np.add.reduceat(v, cut)[:-1]
    ss, cc, sc, ys, yc = add(s * s), add(c * c), add(s * c), add(y * s), add(y * c)
    det = ss * cc - sc * sc
    det = np.where(det > 1e-6 * (ss + cc) ** 2, det, np.inf)
    g = (ys * cc - yc * sc) / det + 1j * (yc * ss - ys * sc) / det
    mid = 0.5 * (cut[:-1] + cut[1:]) / fo - delay_s
    return Gain(t=mid, f=np.interp(mid, t, f), long=np.diff(cut) / fo, g=g), size * np.sin(phase)


def _around(v: np.ndarray, r: int) -> np.ndarray:
    """The median of v over r values either side of each."""
    n = len(v)
    idx = np.clip(np.arange(n)[:, None] + np.arange(-r, r + 1)[None, :], 0, n - 1)
    return np.median(v[idx], axis=1)


def _band(G: Gain, down: bool) -> np.ndarray:
    """The blocks within the device's band, clear of its edge."""
    size = np.abs(G.g)
    level = float(np.median(size))
    smooth = _around(size, 6)
    order = np.argsort(G.f)
    over = smooth[order] > level * 10.0 ** (BAND_DB / 20.0)
    top = float(G.f[order][np.flatnonzero(over)[-1]]) if np.any(over) else 0.0
    return G.f < top


def _abrupt(away: np.ndarray, cyc: float, least: float, long: int, quiet: float) -> bool:
    """Whether a sweep stops at once: `away` is what was recorded from the edge of a stretch of `long` samples outwards, cyc a
    cycle's length; under `quiet` is silence. It is over `least` within a cycle or so, or, as a filter smears a mute's edge,
    within SMEARED of the stretch: two tones that fade through each other do so by a line, and are not yet half as high again
    there as they were at the edge. Beside a stretch of few cycles, which such a line can make too, it leaps up from it in a
    small part of a cycle, or its first half cycle stands nearly as high as the few after it."""
    def most(samples: float) -> float:
        return float(np.max(np.abs(away[:int(samples)]), initial=0.0))
    share = next((v for few, v in ABRUPT if long < few * cyc), None)
    if share is None:
        return most(1.2 * cyc + 4 + SMEARED * long) > least
    if most(1.2 * cyc + 4) <= least:
        return False
    return (cyc > 40.0 and most(0.02 * cyc + 4) > LEAP * quiet) or most(0.5 * cyc + 3) > share * most(4.0 * cyc + 4)


def _silences(y: np.ndarray, fo: float, lay: _SR.Layout, G: Gain, noise: float, delay_s: float) -> List[Break]:
    L = lay.sweep_s / math.log(lay.f2 / lay.f1)
    amp = _around(np.abs(G.g), 40)
    t = np.arange(len(y)) / fo - delay_s
    local = np.interp(t, G.t, amp)
    f = np.interp(t, G.t, G.f)
    in_band = np.interp(t, G.t, _band(G, lay.direction == _SR.DOWN).astype(float)) > 0.5
    inside = in_band & (t > 0) & (t < lay.sweep_s)
    # (a mute as long as half the sweep pulls its own surroundings down: held against the sweep's usual size as well)
    local = np.maximum(local, 0.5 * float(np.median(np.abs(G.g))))
    _, _, size = _SR.sweep_at(lay, np.clip(t, 0.0, lay.sweep_s))
    out = []
    # silent: under SILENT of the sweep for half a cycle, or down in the noise for less (a sine's own passage through zero is
    # shorter than either)
    for share, least in ((SILENT, 0.5), (0.0, 0.12)):
        under = np.maximum(share * local * size, QUIET_TIMES * noise)
        low = inside & (np.abs(y) < under) & (size > 0.2)
        edges = np.flatnonzero(np.diff(np.concatenate([[0], low.astype(int), [0]])))
        for a, b in zip(edges[::2], edges[1::2]):
            cyc = fo / f[a]
            ratio = under[a] / max(local[a] * size[a], 1e-300)
            if ratio > 0.5 or b - a < max(3.0, (least + ratio) * cyc):
                continue
            # abruptly: the sweep stood near its usual size, and clear of what counts as silence, within a cycle or so before it,
            # or after it, and at once. Two tones that cancel for a moment (the sweep, and a resonance still ringing or, near
            # half the rate, the sweep's own image) fade into it and out of it over a few cycles, however large they are; so
            # does a sweep through a notch.
            beside = max(0.5 * local[a], CLEAR_TIMES * under[a])
            if any(_abrupt(side, cyc, beside, b - a, under[a]) for side in (y[:a][::-1], y[b:])):
                out.append(Break(at=float(t[a]), kind="silent", long_s=(b - a) / fo))
    out.sort(key=lambda b: b.at)
    # (one silence broken by a click is one)
    merged: List[Break] = []
    for b in out:
        if merged and b.at - (merged[-1].at + merged[-1].long_s) < 0.003:
            merged[-1].long_s = max(merged[-1].long_s, b.at + b.long_s - merged[-1].at)
        else:
            merged.append(b)
    return merged


def _delays(G: Gain, k: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """How much later the sweep comes after each block k than before it, s, by the slope of its phase against the frequency
    over FAR blocks either side, and how far each slope's own line leaves the phase, rad."""
    ph = np.unwrap(np.angle(G.g))
    out, left = np.zeros(len(k)), np.zeros(len(k))
    for i, c in enumerate(k):
        got = []
        for a, b in ((c - 2 - FAR, c - 1), (c + 2, c + 2 + FAR)):
            a, b = max(0, a), min(len(ph), b)
            if b - a < 6:
                break
            f, p = G.f[a:b], ph[a:b]
            fm, pm = f.mean(), p.mean()
            m = float(np.sum((f - fm) * (p - pm)) / np.sum((f - fm) ** 2))
            got.append(-m / (2.0 * math.pi))
            left[i] = max(left[i], float(np.std(p - pm - m * (f - fm))))
        out[i] = got[1] - got[0] if len(got) == 2 else 0.0
    return out, left


def _through_nothing(g: np.ndarray, c: int) -> bool:
    """Whether the gain goes through nothing at block c as a notch's does: its size to nothing and its phase half round, but
    the gain itself on a straight line."""
    v = g[max(0, c - 3):c + 4]
    return len(v) == 7 and float(np.max(np.abs(np.diff(v, 2)))) < 2.0 * STRAIGHT * float(np.max(np.abs(v)))


def _breaks(G: Gain, lay: _SR.Layout, fo: float, noise: float) -> List[Break]:
    n = len(G.g)
    if n < 4 * SIDE:
        return []
    L = lay.sweep_s / math.log(lay.f2 / lay.f1)
    size = np.maximum(np.abs(G.g), 1e-300)
    z = np.log(size) + 1j * np.unwrap(np.angle(G.g))
    w = np.array([-0.5, 0.0, 0.5, 1.0])
    k = np.arange(SIDE, n - SIDE)
    fore = sum(w[j] * z[k - SIDE + j] for j in range(SIDE))
    back = sum(w[j] * z[k + SIDE - j] for j in range(SIDE))
    jump = np.zeros(n, dtype=complex)
    miss = np.zeros(n)
    jump[k] = back - fore
    miss[k] = np.abs(np.exp(np.clip((z[k] - 0.5 * (fore + back)).real, -20, 5) + 1j * (z[k] - 0.5 * (fore + back)).imag) - 1.0)
    turn = np.abs(np.angle(np.exp(1j * jump.imag)))
    band = _band(G, lay.direction == _SR.DOWN)
    edge = float(np.max(G.f[band])) if np.any(band) else 0.0
    band &= np.abs(G.f - edge) * L / np.maximum(G.f, 1.0) > NEAR_EDGE * np.sqrt(L / np.maximum(G.f, 1.0))
    usual_turn, usual_miss = _around(turn, 40), _around(miss, 40)
    # (what the noise puts into a block's gain, against the gain: a short block holds more of it)
    unsure = NOISE_OUT * noise * np.sqrt(2.0 / np.maximum(G.long * fo, 1.0)) / size
    out: List[Break] = []
    # a stretch the sweep around it does not foresee, and that ends where it began
    hit = np.flatnonzero(band & (miss > np.maximum(0.2, OUT * usual_miss) + unsure))
    # a phase that is somewhere else afterwards
    cand = np.flatnonzero(band & (turn > np.maximum(JUMP_LEAST, OUT * usual_turn) + unsure))
    both = np.unique(np.concatenate([hit, cand]))
    frame = 1.0 / lay.rate
    if both.size:
        # each group of neighbours by the one furthest out
        groups = np.split(both, np.flatnonzero(np.diff(both) > SIDE + 1) + 1)
        tops = np.array([g[int(np.argmax(np.maximum(turn[g] / np.maximum(usual_turn[g], 1e-9),
                                                    miss[g] / np.maximum(usual_miss[g], 1e-9))))] for g in groups])
        moved, left = _delays(G, tops)
        for c, d, q in zip(tops, moved, left):
            # (a loss turns the phase by just what it delays, within one block, and leaves its slope a line and the size as
            # it was: a sharp resonance the sweep passes bends the phase over many)
            out_by = abs(np.angle(np.exp(1j * (jump[c].imag + 2.0 * math.pi * G.f[c] * d))))
            bend = min(np.max(np.abs(np.diff(z.imag[max(0, c - 6):c], 2)), initial=0.0),
                       np.max(np.abs(np.diff(z.imag[c + 1:c + 7], 2)), initial=0.0))
            if abs(d) > 0.6 * frame and q < SLIP_LINE and out_by < SLIP_TURN and abs(jump[c].real) < SLIP_SIZE \
                    and bend < SLIP_BEND[0] + SLIP_BEND[1] * 2.0 * math.pi * G.f[c] * abs(d):
                out.append(Break(at=float(G.t[c]), kind="slip", long_s=float(d)))
            elif miss[c] > max(0.5, OUT * usual_miss[c]) + unsure[c] and q < 0.05 and not _through_nothing(G.g, c):
                out.append(Break(at=float(G.t[c]), kind="broken"))
    return out


def check(y: np.ndarray, fo: float, lay: _SR.Layout, delay_s: float, noise: float) -> Tuple[List[Break], Gain]:
    """The breaks of one recorded sweep y (at fo, its index 0 the sweep's first frame), which comes delay_s late, over a
    noise of RMS `noise`, in order; and its gain."""
    G, _ = gain(y, fo, lay, delay_s)
    silent = _silences(y, fo, lay, G, noise, delay_s)
    rest = [b for b in _breaks(G, lay, fo, noise) if not any(s.at - 0.02 - 2.0 / lay.f1 <= b.at <= s.at + s.long_s + 0.02 + 2.0 / lay.f1
                                                  for s in silent)]
    return sorted(silent + rest, key=lambda b: b.at), G


def ends_at(G: Gain, reach_hz: float, fo: float, noise: float) -> Optional[float]:
    """The frequency at which the response of a sweep ends, Hz, where that lies early: under GONE_SHARE of reach_hz, the highest
    the file and the recording could show. None where it does not. It ends at the highest block whose gain stands over GONE_DB
    of the usual one, and over what the noise puts there.

    A filter that ends the band at 0.45 of the file's rate or higher is still well over GONE_DB at 0.44 of it (GONE_SHARE of
    half the rate), however steep; a gentle fall, an analogue filter's, does not reach GONE_DB within the band."""
    size = _around(np.abs(G.g), 1)
    level = float(np.median(np.abs(G.g)))
    unsure = NOISE_OUT * noise * np.sqrt(2.0 / np.maximum(G.long * fo, 1.0))
    there = size > np.maximum(level * 10.0 ** (GONE_DB / 20.0), unsure)
    top = float(np.max(G.f[there], initial=0.0))
    return top if 0.0 < top < GONE_SHARE * float(reach_hz) else None


def compare(gains: Sequence[Gain], fo: float, noise: float) -> List[Tuple[int, Break]]:
    """Breaks that one sweep of several has and the others do not, wherever the device lets anything through: (the sweep's
    place, the break)."""
    n = min(len(G.g) for G in gains)
    if len(gains) < 2 or n < 8:
        return []
    g = np.stack([G.g[:n] for G in gains])
    level = float(np.median(np.abs(g)))
    unsure = NOISE_OUT * noise * np.sqrt(2.0 / np.maximum(gains[0].long[:n] * fo, 1.0))
    size = np.abs(g)
    most = np.max(size, axis=0)
    out = []
    for i in range(len(gains)):
        # far under another sweep for a while, however long (a clock that wanders turns a sweep's phase, never its size)
        silent = (most > 0.03 * level) & (size[i] < FAR_UNDER * most - unsure)
        ends = np.flatnonzero(np.diff(np.concatenate([[0], silent.astype(int), [0]])))
        long = [(a, b) for a, b in zip(ends[::2], ends[1::2]) if b - a >= FAR_LEAST]
        if long:
            a, b = long[0]
            t = gains[i].t
            out.append((i, Break(at=float(t[a]), kind="silent", long_s=float(t[b - 1] - t[a] + gains[i].long[b - 1]))))
            continue
        rest = np.delete(g, i, axis=0)
        ref = np.median(rest.real, axis=0) + 1j * np.median(rest.imag, axis=0)
        use = np.abs(ref) > 0.03 * level
        d = np.where(use, np.abs(g[i] / np.where(use, ref, 1.0) - 1.0), 0.0)
        spread = np.max(np.abs(rest / np.where(use, ref, 1.0) - 1.0), axis=0) if len(gains) > 2 else np.zeros(n)
        hit = np.flatnonzero((d > np.maximum(0.3, OUT * _around(d, 40)) + unsure / np.maximum(np.abs(ref), 1e-300)) & (d > 4.0 * spread))
        if hit.size and (len(gains) > 2 or np.abs(g[i][hit[0]]) < np.abs(ref[hit[0]])):
            out.append((i, Break(at=float(gains[i].t[hit[0]]), kind="broken")))
    return out
