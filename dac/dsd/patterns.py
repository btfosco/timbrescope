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


class ShiftRuns:
    """The stretches of a stream that equal the stream shifted by P bits, of a given length or more: exactly the runs
    _runs(b[:-P] == b[P:]) gives of that length or more, found without comparing every bit at every shift.

    A run of L equal bits holds at least (L - 63) // 64 whole blocks of 64 bits that start at a multiple of 64, one
    after the other. So with the stream packed 64 bits to a word it is enough to compare every (L - 63) // 64-th word
    with the 64 bits P further on: a shift with no equal pair there has no run of L or more. Where a pair is equal and
    a neighbouring pair is too, the run's two ends are read on the bits themselves. Streams of other values than 0 and
    1, and lengths too short to hold two blocks, are compared bit by bit. (The program's own arrangement; the rule for
    what counts as a repetition is repetition's.)"""

    def __init__(self, b: np.ndarray):
        self.b = b
        self.words: Optional[np.ndarray] = None
        if b.size >= 128 and int(b.max()) <= 1:
            pad = -b.size % 64
            packed = np.packbits(b, bitorder="little")
            packed = np.concatenate([packed, np.zeros((b.size + pad) // 8 - packed.size + 8, dtype=np.uint8)])
            self.words = packed.view("<u8").astype(np.uint64)       # one more word of zeros at the end

    def _equal(self, j: np.ndarray, p: int) -> np.ndarray:
        """Whether the 64 bits from 64 j equal those from 64 j + p, for block numbers j inside the shorter stream."""
        w, k, s = self.words, j + p // 64, p % 64
        far = w[k]
        if s:
            far = (far >> np.uint64(s)) | (w[k + 1] << np.uint64(64 - s))
        return w[j] == far

    def _end(self, at: int, p: int, step: int) -> int:
        """The first place from `at` on, going up (step 1) or down (-1), where the stream and its shift differ, or the
        place just past the end."""
        b, n, size = self.b, self.b.size - p, 256
        while 0 <= at < n:
            if step > 0:
                stop = min(n, at + size)
                d = np.flatnonzero(b[at:stop] != b[at + p:stop + p])
                if d.size:
                    return at + int(d[0])
                at = stop
            else:
                lo = max(0, at + 1 - size)
                d = np.flatnonzero(b[lo:at + 1] != b[lo + p:at + 1 + p])
                if d.size:
                    return lo + int(d[-1])
                at = lo - 1
            size = min(size * 2, 1 << 20)
        return at

    def at(self, p: int, need: int):
        """(starts, lengths) of the runs of `need` or more at shift p, in the stream's order."""
        n = self.b.size - p
        every = (need - 63) // 64
        if self.words is None or every < 2:
            starts, lengths = _runs(self.b[:-p] == self.b[p:])
            ok = lengths >= need
            return starts[ok], lengths[ok]
        blocks = n // 64
        j = np.arange(0, blocks, every)
        j = j[self._equal(j, p)]
        if j.size:
            up, down = np.minimum(j + 1, blocks - 1), np.maximum(j - 1, 0)
            j = j[((up > j) & self._equal(up, p)) | ((down < j) & self._equal(down, p))]
        starts, lengths, done = [], [], 0
        for a in (64 * j).tolist():
            if a < done:
                continue                                              # inside the run just read
            lo, hi = self._end(a, p, -1) + 1, self._end(a, p, 1)
            done = hi
            if hi - lo >= need:
                starts.append(lo)
                lengths.append(hi - lo)
        return np.array(starts, dtype=np.int64), np.array(lengths, dtype=np.int64)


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
    runs = ShiftRuns(b)
    best = None          # (covered, -period, start, length, starts of all qualifying stretches)
    for p in range(1, min(int(max_period), b.size - 1) + 1):
        need = max(int(min_length), (int(min_copies) - 1) * p)
        if b.size - p < min_length:
            break
        if b.size - p < need:
            continue
        starts, lengths = runs.at(p, need)
        if not starts.size:
            continue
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
