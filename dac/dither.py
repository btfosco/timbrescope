"""TPDF dither per pass of a looped signal, the quantiser and its five rounding rules [design 5.1, 5.2].

Everything here works in LSBs of the signal's own word length: an input value of 1.0 is one step of the quantiser.

Dither [design 5.2]: triangular, +-1 LSB peak, white to the upper band-edge and beyond [AES17 3.13, 5.1.3], made as
the difference of two independent uniform values, as the NOTE of [AES17 5.1.3] suggests. [AES17 5.1.3] sets the
dither at the device's input word length [AES17 3.7]; here it is at the signal's, and where the two differ the
caller says so ([design errata E8]). The repetition interval: [AES17 5.1.3] asks that a pseudorandom dither not
repeat within a meter's measurement interval and that it come from a maximum-length polynomial. The program departs
from the second: numpy's generator (PCG64, its period far longer than any reading) is used instead, with a stream
of its own per pass of the period, seeded from the signal's seed and the pass number, which also lets any pass be
made again on its own.

The quantiser rounds to nearest by default [design 5.2; Dunn AN-5 p.141]: a floor differs from it by half an LSB of
DC. [design Appendix B]'s five rules are all offered because a path that keeps fewer bits may use any of them, and
the word-length checks name which one it used.
"""
from __future__ import annotations

from typing import Tuple

import numpy as np

# [design Appendix B]'s five rules, in its order: floor; nearest with ties upward; nearest with ties to even (the
# default of IEEE 754 floating-point arithmetic); nearest with ties away from zero; toward zero.
RULES: Tuple[str, ...] = ("floor", "nearest-up", "nearest-even", "nearest-away", "toward-zero")

# The words each rule is stated in beside a signal ([design 5.2]: the convention is stated with every signal).
RULE_WORDS = {
    "floor": "floor",
    "nearest-up": "nearest, ties upward",
    "nearest-even": "nearest, ties to even",
    "nearest-away": "nearest, ties away from zero",
    "toward-zero": "toward zero",
}

TPDF_PEAK_LSB = 1.0          # [AES17 3.13, 5.1.3; design 5.2]: triangular, +-1 LSB peak
TPDF_VARIANCE_LSB2 = 1.0 / 6.0   # two uniforms of +-0.5 LSB, 1/12 each: twice the quantiser's own 1/12, so the total
                                 # noise is three times the undithered [Dunn AN-5 p.143: "a 4.77 dB increase"]

# The dither's own stream [design 5.2], the first word of its SeedSequence spawn key, so that the dither never shares
# bits with anything else seeded from the signal's recorded seed (a periodic noise drawn by default_rng(seed), say).
# Any fixed non-zero word would do; this one spells "DITH".
DITHER_STREAM = 0x44495448


def tpdf(rng: np.random.Generator, shape) -> np.ndarray:
    """Triangular dither, +-1 LSB peak, white: the sum of two independent uniform values of +-0.5 LSB [AES17 5.1.3;
    design 5.2].

    Every sample draws its own two values, so successive samples are independent and the dither is white to half the
    sample rate. float64 of the given shape, in LSBs.
    """
    if not isinstance(rng, np.random.Generator):
        raise ValueError("tpdf needs a numpy Generator (numpy.random.default_rng)")
    # (u1 - 0.5) + (u2 - 0.5) written as u1 - u2: the same distribution, one subtraction fewer
    return rng.random(shape) - rng.random(shape)


def pass_generator(seed: int, pass_no: int) -> np.random.Generator:
    """The generator of one pass: the seed as entropy, (DITHER_STREAM, pass number) as the spawn key.

    Passes never share a stream, and the dither is kept apart from other uses of the same seed. The seed is not put
    in a list with the pass number, because numpy's SeedSequence reads [s, 0] as [s] (pass 0 would be
    default_rng(s)) and splits a seed of 2**32 or more into two words (seed 5 + 3 * 2**32, pass 0 would be seed 5,
    pass 3). A spawn key is hashed after the entropy padded to the pool's four words, so neither can happen for
    any seed below 2**128.
    """
    for name, v in (("seed", seed), ("pass number", pass_no)):
        if isinstance(v, bool) or not isinstance(v, (int, np.integer)) or v < 0:
            raise ValueError(f"the dither's {name} must be a whole number of 0 or more, not {v!r}")
    return np.random.default_rng(np.random.SeedSequence(int(seed), spawn_key=(DITHER_STREAM, int(pass_no))))


def pass_dither(seed: int, pass_no: int, n: int, channels: int = 2) -> np.ndarray:
    """Fresh TPDF dither for one pass of a looped signal: float64 [n, channels] in LSBs.

    Pass p of a signal with seed s always gets the same values, made by a generator of its own, so the feeder can
    regenerate any pass alone, and no two passes of a reading share dither [design 5.2; AES17 5.1.3].
    """
    if isinstance(n, bool) or not isinstance(n, (int, np.integer)) or n < 0:
        raise ValueError(f"the number of frames must be a whole number of 0 or more, not {n!r}")
    if isinstance(channels, bool) or not isinstance(channels, (int, np.integer)) or channels < 1:
        raise ValueError(f"the number of channels must be a whole number of 1 or more, not {channels!r}")
    return tpdf(pass_generator(seed, pass_no), (int(n), int(channels)))


def quantise(x: np.ndarray, rule: str = "nearest-even") -> np.ndarray:
    """Values in LSBs to integer codes (int64) by one of RULES. Codes are not clipped (see clip_codes).

    The ties rules are worked from the fractional part, not by adding a half and taking the floor, so that a value
    a hair under a half (0.49999999999999994) does not round up through the addition.
    """
    if rule not in RULES:
        raise ValueError(f"unknown rounding rule {rule!r}; the rules are {', '.join(RULES)}")
    x = np.asarray(x, dtype=np.float64)
    if not np.all(np.isfinite(x)):
        raise ValueError("cannot quantise a value that is not a finite number")
    if rule == "floor":
        q = np.floor(x)
    elif rule == "toward-zero":
        q = np.trunc(x)
    elif rule == "nearest-even":
        q = np.rint(x)                                   # IEEE round-half-to-even
    elif rule == "nearest-up":
        f = np.floor(x)
        q = f + ((x - f) >= 0.5)                         # x - floor(x) is exact for the values met here
    else:                                                # nearest-away
        a = np.abs(x)
        f = np.floor(a)
        q = np.copysign(f + ((a - f) >= 0.5), x)
    return q.astype(np.int64)


def clip_codes(codes, bits) -> np.ndarray:
    """Codes clipped to the word's range, [-2**(bits-1), 2**(bits-1) - 1], as int64."""
    if isinstance(bits, bool) or not isinstance(bits, (int, np.integer)) or not 1 <= bits <= 32:
        raise ValueError(f"a word length must be a whole number of bits from 1 to 32, not {bits!r}")
    lo, hi = -(1 << (int(bits) - 1)), (1 << (int(bits) - 1)) - 1
    return np.clip(np.asarray(codes, dtype=np.int64), lo, hi)
