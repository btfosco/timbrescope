"""Deliberate faults of the path between the signal and the DAC [design 13.1], and a path's five rounding rules
[design Appendix B]. The list of faults and their models are the program's own [design 13.1]; the sources of what
some imitate are named beside them.

A fault changes the codes as the path delivers them, before the simulated DAC sees them. Each is deterministic (the
same codes, fault and frame numbers give the same result) and states its truth, so a test of path verification
[design 6.2, T1, T12, T13, T24] can plant one and check that it is caught:

    resample         material at one rate resampled to another and played there (44.1 kHz to 48 kHz by default),
                     by the simulator's own interpolator (dac.sim.interp), never the analysis's resampler in dac.clock;
                     its filter's pass_edge and stop_edge (fractions of the lower rate's half) may be set, so a
                     resampler that removes the rate-check tone can be planted too ("cannot tell" [design 6.2])
    volume           a gain in dB applied in floating point and rounded back to the word, ties to even, as a mixer does
    balance          the same, a gain per channel
    keep-bits        the path keeps fewer bits, by one of the five rules of dac.dither.RULES [design Appendix B]
    add-dither       the path adds TPDF dither at its own word length and rounds to it (dither of the kind
                     [AES17 3.13, 5.1.3] defines: triangular, ±1 LSB of that word)
    dropout          frames zeroed from a frame for a count
    repeat           a block of frames played twice, delaying everything after it
    lose-dop-marker  one DoP word's marker corrupted (a receiver drops out of DSD at one missing marker and locks again
                     after 32 consecutive ones, as the DoP standard recommends [DoP 1.1 §4])
    swap             left and right exchanged
    polarity         a channel inverted

`apply` works on an array of codes; `FaultyFeed` wraps an endless feed (a frames(start, n) callable) with a list of
faults so the simulated sink can put them between the feed and the DAC. It shares nothing with dac.clock
[design 13.1].
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from dac import dither as _D
from dac import text as _text
from dac import thresholds as _T
from dac.sim import interp
from dac.sim.dac import DOP_WORD_BITS

FAULTS = ("resample", "volume", "balance", "keep-bits", "add-dither", "dropout", "repeat", "lose-dop-marker", "swap",
          "polarity")

# The resampler's filter by default (a fault [design 13.1]): flat to RESAMPLE_PASS of the lower rate's half and nothing
# from RESAMPLE_STOP of it, an infinitely smooth step between (so its response is short). It passes the rate-check tone
# (50 Hz under half the rate, 0.9977 of it at 44.1 kHz) and stops that tone's image 100 Hz above it, so a path that
# resamples 44.1 kHz material to 48 kHz moves the image to 26.0 kHz as [design 6.2] says, and nothing is left at
# 22.1 kHz. The edges are the simulator's own choice.
RESAMPLE_PASS = 0.998
RESAMPLE_STOP = 1.002
RESAMPLE_STOP_MAX = 1.1         # a stop band set no higher than this: beyond it the resampler would barely filter

# What each fault takes, with defaults (None: required).
_PARAMS: Dict[str, Dict[str, Any]] = {
    "resample": {"from_rate": 44100, "to_rate": 48000, "pass_edge": RESAMPLE_PASS,
                 "stop_edge": RESAMPLE_STOP},
    "volume": {"db": None},
    "balance": {"left_db": 0.0, "right_db": 0.0},
    "keep-bits": {"keep": None, "rule": None},
    "add-dither": {"word": None, "seed": 1},          # word None: the codes' own word length
    "dropout": {"at": None, "count": None},
    "repeat": {"at": None, "count": None},
    "lose-dop-marker": {"at": None, "channel": 0, "marker": 0x00},
    "swap": {},
    "polarity": {"channels": "LR"},
}

# Faults that move frames in time: apply() takes the codes as the stream from `start` and returns another length.
TIMING = ("resample", "repeat")


# Added dither is drawn per block of this many frames from a generator of its own, so any span can be made alone.
DITHER_BLOCK = 4096
DITHER_STREAM = 0x46415444      # "FATD": kept apart from the signal's own dither streams (an arbitrary tag)



# ----------------------------------------------------------------------------------------------------------- faults

@dataclass(frozen=True)
class Fault:
    """One deliberate path fault: its kind (one of FAULTS) and its params as sorted (name, value) pairs."""
    kind: str
    params: Tuple[Tuple[str, Any], ...] = ()

    def __post_init__(self):
        if self.kind not in FAULTS:
            raise ValueError(f"unknown path fault {self.kind!r}; one of {', '.join(FAULTS)}")
        given = dict(self.params.items() if isinstance(self.params, dict) else self.params)
        allowed = _PARAMS[self.kind]
        extra = sorted(set(given) - set(allowed))
        if extra:
            raise ValueError(f"the {self.kind} fault takes no {', '.join(extra)}")
        full = {k: given.get(k, v) for k, v in allowed.items()}
        missing = sorted(k for k, v in full.items() if v is None and not (self.kind == "add-dither" and k == "word"))
        if missing:
            raise ValueError(f"the {self.kind} fault needs {', '.join(missing)}")
        _check(self.kind, full)
        object.__setattr__(self, "params", tuple(sorted(full.items())))

    def p(self, name: str, default=None) -> Any:
        return dict(self.params).get(name, default)

    def truth(self) -> Dict[str, Any]:
        """What the fault does: its kind, its params and a plain sentence."""
        return {"kind": self.kind, "params": dict(self.params), "words": _words(self)}


def fault(kind: str, **params) -> Fault:
    """A Fault from keyword params: fault("keep-bits", keep=16, rule="floor")."""
    return Fault(kind, tuple(sorted(params.items())))


def _whole(name: str, v, lo: int = 0) -> int:
    if isinstance(v, bool) or int(v) != v or v < lo:
        raise ValueError(f"{name} must be a whole number of {lo} or more, not {v!r}")
    return int(v)


def _check(kind: str, p: Dict[str, Any]) -> None:
    if kind == "resample":
        for k in ("from_rate", "to_rate"):
            _whole(k, p[k], 1)
        if p["from_rate"] == p["to_rate"]:
            raise ValueError("a resampler from a rate to the same rate is no fault")
        lo, hi = float(p["pass_edge"]), float(p["stop_edge"])
        if not (math.isfinite(lo) and math.isfinite(hi) and 0 < lo < hi <= RESAMPLE_STOP_MAX):
            raise ValueError(f"the resampler's pass_edge and stop_edge are fractions of the lower rate's half, "
                             f"0 < pass_edge < stop_edge <= {_text.num(RESAMPLE_STOP_MAX)}")
    elif kind in ("volume", "balance"):
        for k, v in p.items():
            if not math.isfinite(float(v)):
                raise ValueError(f"{k} must be a finite number of dB")
    elif kind == "keep-bits":
        _whole("keep", p["keep"], 1)
        if p["rule"] not in _D.RULES:
            raise ValueError(f"unknown rounding rule {p['rule']!r}; one of {', '.join(_D.RULES)}")
    elif kind == "add-dither":
        if p["word"] is not None:
            _whole("word", p["word"], 1)
        _whole("seed", p["seed"])
    elif kind in ("dropout", "repeat"):
        _whole("at", p["at"])
        _whole("count", p["count"], 1)
    elif kind == "lose-dop-marker":
        _whole("at", p["at"])
        if p["channel"] not in (0, 1):
            raise ValueError("channel is 0 (left) or 1 (right)")
        if _whole("marker", p["marker"]) > 0xFF or p["marker"] in _T.DOP_MARKERS:     # [DoP 1.1 §2]
            raise ValueError("the corrupted marker is a byte other than 0x05 and 0xFA")
    elif kind == "polarity":
        if p["channels"] not in ("L", "R", "LR"):
            raise ValueError("channels is 'L', 'R' or 'LR'")


def _words(f: Fault) -> str:
    p = dict(f.params)
    k = f.kind
    if k == "resample":
        lo = min(p["from_rate"], p["to_rate"]) / 2.0
        return (f"Material at {_text.num(p['from_rate'], 'Hz', n=6)} resampled to {_text.num(p['to_rate'], 'Hz', n=6)} "
                f"and played at {_text.num(p['to_rate'], 'Hz', n=6)}, rounded to the nearest code, ties to even; "
                f"its filter flat to {_text.num(p['pass_edge'] * lo, 'Hz', n=5)} and stopping from "
                f"{_text.num(p['stop_edge'] * lo, 'Hz', n=5)}")
    if k == "volume":
        return f"A volume of {_text.db(p['db'], signed=True)} applied in floating point, rounded to the nearest code, ties to even"
    if k == "balance":
        return (f"A balance of {_text.db(p['left_db'], signed=True)} on the left and "
                f"{_text.db(p['right_db'], signed=True)} on the right, rounded to the nearest code, ties to even")
    if k == "keep-bits":
        return f"The path keeps {p['keep']} bits, by {_D.RULE_WORDS[p['rule']]}"
    if k == "add-dither":
        word = "the word's own length" if p["word"] is None else f"{p['word']} bits"
        return f"The path adds triangular dither at {word} and rounds to it"
    if k == "dropout":
        return f"{p['count']} frames from frame {p['at']} come out as zeros"
    if k == "repeat":
        return (f"The {p['count']} frames from frame {p['at']} are played twice, delaying everything after them by "
                f"{p['count']} frames")
    if k == "lose-dop-marker":
        side = "left" if p["channel"] == 0 else "right"
        return f"The DoP marker of frame {p['at']} on the {side} channel is corrupted"
    if k == "swap":
        return "Left and right are exchanged"
    return {"L": "The left channel is inverted", "R": "The right channel is inverted",
            "LR": "Both channels are inverted"}[p["channels"]]


# ----------------------------------------------------------------------------------------------------- arithmetic

def _codes(codes) -> Tuple[np.ndarray, bool]:
    c = np.asarray(codes)
    one = c.ndim == 1
    if one:
        c = c[:, None]
    if c.ndim != 2:
        raise ValueError(f"codes must be [frames] or [frames, channels], not shape {c.shape}")
    if c.size and not np.issubdtype(c.dtype, np.integer):
        raise ValueError(f"codes must be integers, not {c.dtype}")
    return c.astype(np.int64), one


def _bits(bits) -> int:
    if isinstance(bits, bool) or int(bits) != bits or not 1 <= int(bits) <= 32:
        raise ValueError(f"a word length must be a whole number of bits from 1 to 32, not {bits!r}")
    return int(bits)


def keep_bits(codes: np.ndarray, bits: int, keep: int, rule: str) -> np.ndarray:
    """Codes of a `bits` word as a path that keeps `keep` bits delivers them, by one of dac.dither.RULES
    [design Appendix B]: the rule applied to codes / 2^(bits - keep), clipped to the kept word's range, scaled back to
    the `bits` word (int64)."""
    bits = _bits(bits)
    keep = _whole("keep", keep, 1)
    if rule not in _D.RULES:
        raise ValueError(f"unknown rounding rule {rule!r}; one of {', '.join(_D.RULES)}")
    c = np.asarray(codes, dtype=np.int64)
    if keep >= bits:
        return c.copy()
    s = bits - keep
    q = _D.quantise(c.astype(np.float64) / float(1 << s), rule)     # exact: codes are far below 2^53
    return _D.clip_codes(q, keep) << s


def _gain(codes: np.ndarray, bits: int, gains: Sequence[float]) -> np.ndarray:
    g = np.asarray(gains, dtype=float)[None, :codes.shape[1]]
    return _D.clip_codes(np.rint(codes * g), bits)


def _dither(fault_seed: int, start: int, n: int, ch: int) -> np.ndarray:
    """TPDF dither (LSBs of the path's word) for frames start..start+n, per block from its own generator: triangular,
    ±1 LSB [AES17 3.13, 5.1.3], made by dac.dither.tpdf."""
    out = np.empty((n, ch))
    k = start
    while k < start + n:
        b = k // DITHER_BLOCK
        rng = np.random.default_rng(np.random.SeedSequence(int(fault_seed), spawn_key=(DITHER_STREAM, b + (1 << 40))))
        block = _D.tpdf(rng, (DITHER_BLOCK, ch))
        lo = k - b * DITHER_BLOCK
        take = min(DITHER_BLOCK - lo, start + n - k)
        out[k - start:k - start + take] = block[lo:lo + take]
        k += take
    return out


def _corrupt_marker(codes: np.ndarray, bits: int, at: int, channel: int, marker: int, start: int) -> np.ndarray:
    # A DoP word is an 8-bit marker (0x05 and 0xFA in turn) over 16 DSD bits, in a 24-bit word [DoP 1.1 §2]
    if bits < DOP_WORD_BITS:
        raise ValueError(f"DoP words are 24 bits; a {bits}-bit word can't carry them")
    out = codes.copy()
    i = at - start
    if 0 <= i < len(out) and channel < out.shape[1]:
        s = bits - DOP_WORD_BITS
        w = (int(out[i, channel]) >> s) & 0xFFFFFF
        w = (marker << 16) | (w & 0xFFFF)
        w = ((w ^ 0x800000) - 0x800000)                   # back to signed 24-bit
        out[i, channel] = w << s
    return out


def _resampler_response(fault: Fault) -> Callable[[np.ndarray], np.ndarray]:
    lo_rate = min(fault.p("from_rate"), fault.p("to_rate"))
    half = lo_rate / (2.0 * fault.p("from_rate"))              # the lower rate's half, in the input's frames
    u0, u1 = float(fault.p("pass_edge")) * half, float(fault.p("stop_edge")) * half

    def response(u):
        z = np.clip((np.abs(np.asarray(u, dtype=float)) - u0) / (u1 - u0), 0.0, 1.0)
        with np.errstate(divide="ignore", over="ignore", invalid="ignore"):
            f = np.where(z > 0, np.exp(-1.0 / np.where(z > 0, z, 1.0)), 0.0)
            g = np.where(z < 1, np.exp(-1.0 / np.where(z < 1, 1.0 - z, 1.0)), 0.0)
            return np.where(z <= 0, 1.0, np.where(z >= 1, 0.0, g / (f + g))) + 0j
    return response


def _resampler_plan(fault: Fault) -> interp.Plan:
    fr, to = fault.p("from_rate"), fault.p("to_rate")
    return interp.cached_plan(("dac.sim.faults.resample", fr, to, fault.p("pass_edge"), fault.p("stop_edge")),
                              _resampler_response(fault), to / (2.0 * fr))


def resample_response(fault: Fault, f_hz) -> np.ndarray:
    """The resampler's gain at f_hz (real: linear phase, no delay), the output's half-rate cut included."""
    fr, to = fault.p("from_rate"), fault.p("to_rate")
    u = np.abs(np.asarray(f_hz, dtype=float)) / fr
    return np.real(interp.cut_response(_resampler_response(fault), to / (2.0 * fr), u))


def _resample(get: Callable[[int, int], np.ndarray], bits: int, fault: Fault, start: int, n: int) -> np.ndarray:
    """Output frames start..start+n at to_rate from input frames got by get(first, count) (any first)."""
    fr, to = fault.p("from_rate"), fault.p("to_rate")
    plan = _resampler_plan(fault)
    pos = (start + np.arange(n, dtype=float)) * (fr / float(to))
    if n == 0:
        return np.zeros((0, 2), dtype=np.int64)
    lo = int(math.floor(pos[0])) - plan.back
    hi = int(math.ceil(pos[-1])) + plan.ahead
    vals = get(lo, hi - lo + 1).astype(float)
    y = interp.interpolate(vals, lo, pos, plan)
    return _D.clip_codes(np.rint(y), bits)


def _repeat_source(fault: Fault, m: np.ndarray) -> np.ndarray:
    at, count = fault.p("at"), fault.p("count")
    return np.where(m < at + count, m, m - count)


def apply(codes: np.ndarray, bits: int, fault: Fault, *, start: int = 0) -> np.ndarray:
    """Codes of frames start.. (int, [n] or [n, channels], in units of a `bits` word) as the faulty path delivers them.

    For the faults that move frames in time (TIMING) the codes are taken as the stream from frame `start`, nothing
    before it, and the result has another length: 'repeat' needs `start` at or before the repeated block and gives
    `count` frames more (the codes unchanged when the block starts at or after their end; a block their end cuts is
    refused); 'resample' gives the output frames whose instants fall within the input given (the first is
    frame ceil(start x to / from) of the output), frames outside the input counting as zeros. FaultyFeed does both
    on an endless feed."""
    if not isinstance(fault, Fault):
        raise ValueError("fault must be a dac.sim.faults.Fault")
    bits = _bits(bits)
    start = int(start)
    c, one = _codes(codes)
    n, ch = c.shape
    k = fault.kind
    if k == "volume":
        out = _gain(c, bits, [10 ** (fault.p("db") / 20.0)] * ch)
    elif k == "balance":
        out = _gain(c, bits, [10 ** (fault.p("left_db") / 20.0), 10 ** (fault.p("right_db") / 20.0)])
    elif k == "keep-bits":
        out = keep_bits(c, bits, fault.p("keep"), fault.p("rule"))
    elif k == "add-dither":
        word = bits if fault.p("word") is None else min(int(fault.p("word")), bits)
        s = bits - word
        x = c.astype(np.float64) / float(1 << s) + _dither(fault.p("seed"), start, n, ch)
        out = _D.clip_codes(_D.quantise(x, "nearest-even"), word) << s
    elif k == "dropout":
        out = c.copy()
        a, b = max(fault.p("at") - start, 0), min(fault.p("at") + fault.p("count") - start, n)
        if b > a:
            out[a:b] = 0
    elif k == "lose-dop-marker":
        out = _corrupt_marker(c, bits, fault.p("at"), fault.p("channel"), fault.p("marker"), start)
    elif k == "swap":
        out = c[:, ::-1].copy() if ch == 2 else c.copy()
    elif k == "polarity":
        out = c.copy()
        for i, name in enumerate("LR"[:ch]):
            if name in fault.p("channels"):
                out[:, i] = _D.clip_codes(-c[:, i], bits)
    elif k == "repeat":
        if start > fault.p("at"):
            raise ValueError("for a repeat, apply() takes the stream from a frame at or before the repeated block")
        if fault.p("at") >= start + n:                          # the block starts at or after the codes' end
            out = c.copy()
        elif fault.p("at") + fault.p("count") > start + n:
            raise ValueError("for a repeat, apply() needs the whole repeated block; the codes end inside it")
        else:
            m = np.arange(start, start + n + fault.p("count"))
            out = c[_repeat_source(fault, m) - start]
    else:                                                       # resample
        fr, to = fault.p("from_rate"), fault.p("to_rate")
        first = int(math.ceil(start * to / float(fr)))
        last = int(math.floor((start + n - 1) * to / float(fr))) if n else first - 1

        def get(a, cnt):
            return _window(c, start, a, cnt)
        out = _resample(get, bits, fault, first, max(last - first + 1, 0))
        out = out[:, :ch]
    return out[:, 0] if one else out


def _window(c: np.ndarray, first: int, a: int, n: int) -> np.ndarray:
    """Frames a..a+n of an array whose row 0 is frame `first`; zeros outside it."""
    out = np.zeros((n, c.shape[1]), dtype=np.int64)
    lo, hi = max(a, first), min(a + n, first + len(c))
    if hi > lo:
        out[lo - a:hi - a] = c[lo - first:hi - first]
    return out


# ------------------------------------------------------------------------------------------------------- the feed

class FaultyFeed:
    """A feed with a list of path faults applied in order: frames(start, n) gives the codes as the faulty path
    delivers them. `source` is a frames(start, n) callable or a feed (an object with .frames, and .bits, .channels,
    .length when known). `rate` is the source's rate; after a resample fault `rate` is the rate the DAC must play at
    (`source_rate` keeps the original). It satisfies dac.sink.base's Feed (bits, channels, length, frames)."""

    def __init__(self, source, faults: Sequence[Fault], *, bits: Optional[int] = None, rate: Optional[int] = None,
                 channels: Optional[int] = None, length: Optional[int] = None):
        get = getattr(source, "frames", source)
        if not callable(get):
            raise ValueError("source must be a frames(start, n) callable or a feed with .frames")
        bits = bits if bits is not None else getattr(source, "bits", None)
        if bits is None:
            raise ValueError("the word length (bits) of the source is needed")
        self.bits = _bits(bits)
        self.channels = int(channels if channels is not None else getattr(source, "channels", 2))
        self.source_rate = None if rate is None else _whole("rate", rate, 1)
        length = length if length is not None else getattr(source, "length", None)
        self.faults: Tuple[Fault, ...] = tuple(faults)
        for f in self.faults:
            if not isinstance(f, Fault):
                raise ValueError("every fault must be a dac.sim.faults.Fault")
        stage = self._guarded(get)
        r = self.source_rate
        for f in self.faults:
            if f.kind == "resample":
                if r is not None and r != f.p("from_rate"):
                    raise ValueError(f"a resampler from {f.p('from_rate')} Hz on a feed at {r} Hz")
                r = f.p("to_rate")
                if length is not None:
                    length = int(math.floor(length * f.p("to_rate") / float(f.p("from_rate"))))
            elif f.kind == "repeat" and length is not None and f.p("at") < length:
                length += f.p("count")
            stage = self._stage(stage, f)
        self.rate = r
        self.length = length
        self._get = stage

    def _guarded(self, get):
        """The source with frames before 0 as zeros (the DAC never asks for them; a resampler's reach may)."""
        def frames(start, n):
            out = np.zeros((n, 2), dtype=np.int64)
            a = max(start, 0)
            if start + n > a:
                got = np.asarray(get(a, start + n - a))
                got = got[:, None] if got.ndim == 1 else got
                out[a - start:, :got.shape[1]] = got
            return out
        return frames

    def _stage(self, prev, f: Fault):
        bits = self.bits
        if f.kind == "repeat":
            def frames(start, n):
                src = _repeat_source(f, np.arange(start, start + n))
                if n == 0:
                    return np.zeros((0, 2), dtype=np.int64)
                s0 = int(src.min())                      # the source jumps back where the block repeats
                blk = prev(s0, int(src.max()) - s0 + 1)
                return blk[src - s0]
            return frames
        if f.kind == "resample":
            return lambda start, n: _resample(prev, bits, f, start, n)
        return lambda start, n: apply(prev(start, n), bits, f, start=start)

    def frames(self, start: int, n: int) -> np.ndarray:
        """int64 [n, 2]: frames start..start+n as the path delivers them."""
        return self._get(int(start), int(n))

    __call__ = frames

    def lines(self, lines: Sequence[Tuple[float, float, float, str]]) -> List[Tuple[float, float, float, str]]:
        """The ideal lines (freq_hz, amp_fs, phase_rad, channel) as the faulty path carries them, for play(): gains,
        a swap, an inversion (the phase turned half a cycle) and a resampler's response. Faults that change no line
        (dropouts, repeats, word length, dither, a marker) leave them; what they do to the codes goes through the
        simulator's interpolator as a difference from the lines."""
        out = [(float(f), float(a), float(ph), str(c)) for f, a, ph, c in lines]
        for flt in self.faults:
            k = flt.kind
            nxt = []
            for f, a, ph, c in out:
                if k == "volume":
                    a *= 10 ** (flt.p("db") / 20.0)
                elif k == "balance":
                    a *= 10 ** (flt.p("left_db" if c == "L" else "right_db") / 20.0)
                elif k == "swap":
                    c = {"L": "R", "R": "L"}[c]
                elif k == "polarity" and c in flt.p("channels"):
                    ph = math.remainder(ph + math.pi, 2 * math.pi)
                elif k == "resample":
                    if f >= flt.p("to_rate") / 2.0:
                        continue
                    a *= float(resample_response(flt, f))
                    if a == 0:
                        continue
                nxt.append((f, a, ph, c))
            out = nxt
        return out

    @property
    def truth(self) -> List[Dict[str, Any]]:
        return [f.truth() for f in self.faults]

    def record(self, dac) -> None:
        """Note the faults in a SimulatedDac's truth (its `faults` list)."""
        dac.faults.extend(self.truth)
