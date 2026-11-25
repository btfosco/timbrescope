"""Repeating output in a 1-bit stream, found in the time domain, and the empty gap round zero in the quantiser's input
[design 5.5, checks 1 and 6; the evidence is in the design's companion rationale, R1 and R3].

A limit cycle is a repeating output pattern, and with a DC input its mean equals the input [Reefman et al. 2003,
eq. 8, p.2]. A short cycle can come and go: Perez Gonzalez and Reiss (AES paper 7108, 2007, §3.2, pp.5-6, Figs. 9-11)
show a 96-bit cycle held for about a thousand samples and entered again about 2778 times a second, which a spectrum
of the whole run shows only as a line at that rate. So a repetition is looked for on the bits themselves, a stretch
equal to itself shifted by P bits: the program's own test [design 5.5, check 1].

The gap: Vanderkooy and Lipshitz found the published seventh-order design's limit cycle held by an empty region of
the quantiser input round zero, and a peak of dither larger than that region breaks it [Vanderkooy & Lipshitz I §9,
p.10, Fig. 19]; they suggest the quantiser input's histogram as a check of a design. The verdict on whether a gap is
empty (empty_gap) is the program's own.
"""
from __future__ import annotations

import math
from typing import Dict, Optional

import numpy as np

# Starting values [design 5.5, check 1; not in 15.2], set by this program from the referees below, for what counts as
# a repetition. A stretch
# must be at least REPEAT_MIN_LENGTH bits long and hold at least REPEAT_MIN_COPIES whole copies of its pattern
# (length + P >= copies * P). A modulator's idle output near silence matches itself at many shifts for a while by
# chance: the published seventh-order design reaches 312 bits at a shift of 536 (0.58 of a copy) and 188 bits at a
# shift of 48 in its first 12,000 samples of silence, with no cycle. Counting copies as well as length rejects the
# first and the floor the second, while a 96-bit pattern held for about a thousand bits and recurring (Perez Gonzalez
# and Reiss 2007, §3.2) is found, as is the 328-bit cycle that follows [Lipshitz & Vanderkooy 2001, p.4].
REPEAT_MIN_LENGTH = 256
REPEAT_MIN_COPIES = 3

# Starting values [design 5.5, check 1, "Dither"], the program's own, for the verdict on the empty gap round zero in
# the quantiser input. Values
# that come and go at random leave a gap round zero of about two typical spacings there; a locked cycle revisits
# the same few values and leaves a gap where a flat spread at the local density would have put many samples. The
# density is taken from the GAP_NEIGHBOURS values nearest zero, and the gap counts as empty when that flat spread
# would have put GAP_EMPTY_EXPECTED samples or more in it. Measured on the seventh-order referee (step 1): 0.6 to 6.7
# for streams that do not repeat (silence before its cycle, dithered silence, noise, a sine), 23 over the first
# 2,096 samples of its 328-bit cycle and 212 over 26,096; a gap that is not empty for a moment grows with the run.
GAP_NEIGHBOURS = 64
GAP_EMPTY_EXPECTED = 15.0


def _runs(eq: np.ndarray):
    """Starts and lengths of the runs of True in a boolean array."""
    mis = np.flatnonzero(~eq)
    edges = np.concatenate(([-1], mis, [eq.size]))
    lengths = np.diff(edges) - 1
    starts = edges[:-1] + 1
    keep = lengths > 0
    return starts[keep], lengths[keep]


def repetition(bits: np.ndarray, max_period: int, min_length: int = REPEAT_MIN_LENGTH,
               min_copies: int = REPEAT_MIN_COPIES) -> Optional[Dict[str, int]]:
    """Find a stretch equal to itself shifted by P, for P from 1 to ``max_period``.

    A stretch ``bits[start:start+length]`` equal to ``bits[start+P:start+P+length]`` means the pattern of P bits at
    ``start`` repeats over ``length + P`` bits. It counts when ``length`` is at least ``min_length`` and the stretch
    holds at least ``min_copies`` whole copies of the pattern (``length + P >= min_copies * P``): judging by copies
    as well as length keeps a long shift that matches for a fraction of a copy by chance from counting, and lets a
    short cycle held for only about a thousand bits count. Of all such stretches, the one covering the most bits is
    reported, and of equal ones the shortest period (a cycle of 328 also matches itself at 656). Returns None when
    there is none, else {"period", "start", "length", "recurrences", "spacing", "copies"}: ``recurrences`` is the
    number of separate stretches that count at that period (a cycle that slips and falls back recurs), ``spacing``
    the median distance between their starts (0 for one; a recurring cycle makes a line at rate / spacing),
    ``copies`` the whole repeats of the pattern in the reported stretch, (length + P) // P.
    """
    b = np.asarray(bits)
    if b.ndim != 1:
        raise ValueError("bits must be one-dimensional")
    for name, v in (("max_period", max_period), ("min_length", min_length), ("min_copies", min_copies)):
        if not isinstance(v, (int, np.integer)) or isinstance(v, bool) or v < 1:
            raise ValueError(f"{name} must be a whole number of 1 or more, not {v!r}")
    b = b.astype(np.uint8, copy=False)
    best = None          # (covered, -period, start, length, starts of all qualifying stretches)
    for p in range(1, min(int(max_period), b.size - 1) + 1):
        need = max(int(min_length), (int(min_copies) - 1) * p)
        eq = b[:-p] == b[p:]
        if eq.size < min_length:
            break
        if eq.size < need:
            continue
        starts, lengths = _runs(eq)
        ok = lengths >= need
        if not np.any(ok):
            continue
        starts, lengths = starts[ok], lengths[ok]
        i = int(np.argmax(lengths))
        covered = int(lengths[i]) + p
        key = (covered, -p)
        if best is None or key > best[0]:
            best = (key, p, int(starts[i]), int(lengths[i]), starts)
    if best is None:
        return None
    _, p, start, length, starts = best
    spacing = int(np.median(np.diff(starts))) if starts.size > 1 else 0
    return {"period": p, "start": start, "length": length, "recurrences": int(starts.size), "spacing": spacing,
            "copies": (length + p) // p}


def _settled(q) -> np.ndarray:
    a = np.asarray(q, dtype=np.float64).ravel()
    if a.size == 0:
        raise ValueError("no quantiser input to look at")
    if not np.all(np.isfinite(a)):
        raise ValueError("the quantiser input must be finite")
    # A run from the zero state with zero input starts with exact zeros at the quantiser; they are the starting
    # state, not a value the loop reached, and would read as "no gap" for the whole run.
    nz = np.flatnonzero(a != 0.0)
    return a[nz[0]:] if nz.size else a


def histogram_gap(q: np.ndarray) -> float:
    """The width of the empty gap round zero in the quantiser input's values: the smallest positive value less the
    largest negative one, after any leading exact zeros (the zero state). 0.0 when a later value is exactly zero; inf
    when every value lies on one side of zero.

    This is the figure to set dither against: dither whose peak exceeds it is what breaks a limit cycle in general
    [Vanderkooy & Lipshitz I §9, p.10; §5, p.5; Vanderkooy & Lipshitz III p.6]; the referee's cycle was broken by
    0.0013 step peak-to-peak [Lipshitz & Vanderkooy 2001, p.5]. Whether the gap is empty, rather than the ordinary
    space between neighbouring values, is empty_gap's verdict.
    """
    a = _settled(q)
    if np.any(a == 0.0):
        return 0.0
    pos = a[a > 0.0]
    neg = a[a < 0.0]
    if pos.size == 0 or neg.size == 0:
        return math.inf
    return float(pos.min() - neg.max())


def empty_gap(q: np.ndarray, neighbours: int = GAP_NEIGHBOURS,
              threshold: float = GAP_EMPTY_EXPECTED) -> Dict[str, object]:
    """Whether the quantiser input's histogram has an empty gap round zero [design 5.5, check 1; Vanderkooy & Lipshitz
    I §9, p.10]: the program's own test of it.

    Returns {"gap", "expected", "empty"}: ``gap`` is histogram_gap(q); ``expected`` the number of samples a flat
    spread at the density near zero would have put in the gap (the density from the ``neighbours`` values nearest
    zero, ``neighbours / (2 r)`` with ``r`` the largest of their distances from zero); ``empty`` True when
    ``expected`` is ``threshold`` or more. A stream whose values all lie on one side of zero has an infinite gap and
    reads empty; one with an exact zero after its start reads 0 and not empty.

    A loop's bits lock into a cycle before its quantiser inputs settle on the cycle's values (one period on, in the
    seventh-order referee), so the verdict on a cycle found by repetition() is best taken from a period after its
    start; over a long run the cycle's revisits outweigh that first copy anyway.
    """
    if not isinstance(neighbours, (int, np.integer)) or isinstance(neighbours, bool) or neighbours < 1:
        raise ValueError(f"neighbours must be a whole number of 1 or more, not {neighbours!r}")
    if not (threshold > 0):
        raise ValueError(f"threshold must be positive, not {threshold!r}")
    gap = histogram_gap(q)
    if gap == 0.0:
        return {"gap": 0.0, "expected": 0.0, "empty": False}
    if math.isinf(gap):
        return {"gap": gap, "expected": math.inf, "empty": True}
    a = np.abs(_settled(q))
    k = min(int(neighbours), a.size)
    r = float(np.partition(a, k - 1)[k - 1])
    expected = gap * k / (2.0 * r)
    return {"gap": gap, "expected": float(expected), "empty": bool(expected >= threshold)}
