"""The audible header at the start of every test file, and reading it back from a capture [design 4.3].

A test file is played by something the program doesn't drive (a streamer, a disc player, a phone), so the program
recognises each file by ear. The header, its code and the way it is read back are the program's own; the clock fit it
uses is the program's own as well [design 8.1, 8.5]. Every file, PCM or DSD, starts with the same header:

1. the pilot: one second of 997 Hz at -20 dBFS (-20 dB SA-CD for DSD), which wakes a DAC that mutes, gives the clock
   ratio [design 8.5] and marks the start;
2. sixteen bits as eight symbols of 100 ms, each one of the four tones HEADER_TONES_HZ (1200, 1600, 2000, 2400 Hz,
   whole cycles in 100 ms, at the pilot's level), two bits a symbol, most significant first: a 12-bit file number
   from the manifest, then a 4-bit check, the sum of the number's three 4-bit groups modulo 16;
3. half a second of idle: dither alone for PCM, the modulator fed zero for DSD. Never all-zero codes or the DSD
   silence pattern: a DAC may mute within tens of milliseconds of those, which would undo the pilot. [design 4.3]
   gives one common chip's figure from its maker's data sheet, which is not among the program's sources: after 1024
   zero samples, 21 ms at 48 kHz. That DACs may mute on digital zero is also [Dunn AN-5 p.106].

The pilot and every symbol are shaped at their ends by a raised cosine of RAMP_S, so the header is band-limited and
its edges can be timed. The PCM header is dithered (TPDF, from a generator of its own seeded by the seed and the
number, never shared with a signal's dither), at 16 bits at most and shifted into a wider file, so that a chain that
keeps 16 bits still carries the idle's dither; the DSD header is modulated once from the zero state by the profile's
own loop, each tone divided by the loop's signal transfer at its frequency, as dac.dsd.render does.

Reading it back (read_header): the pilot is found by the energy at 997 Hz (a steady second followed by a drop as the
symbols begin); its end is timed by the half-amplitude point of its falling edge; the ratio of the two clocks is fitted
over the pilot's steady part (dac.clock.fit, [design 8.1]); the edge chooses which cycle of the pilot the fit's phase
belongs to, so the DAC's time is known at every capture frame. Each symbol is then read by the energies at the four
ratio-corrected frequencies in its middle half (a Hann window), decoded and the check verified. The edge chooses among
half cycles of the pilot, so a DAC that inverts its outputs still gives the exact start (and `inverted` says so). A
capture may hold the end of the previous file before the pilot (its 997 Hz tone, a player's gap): every pilot-like fall
is tried in order, and one is taken only when its symbols stand at the pilot's level with 997 Hz gone from them, so a
misplaced read never passes as a valid number. When the header isn't read, the program asks which file is playing, and
the result says NAMED_BY_USER [design 4.3].

A capture made through a DAC carries the DAC's own delay: the fit's time includes it, as dac.clock.fit's a0 does, so
the start frame is where the DAC put the signal, not where the file holds it.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

from dac import levels as _L
from dac import model as _M
from dac import text as _X
from dac import thresholds as _T
from dac.errors import Refused, SignalRefused

# The header's layout [design 4.3]: aliases of the thresholds' own objects.
PILOT_HZ = _T.PILOT_HZ
PILOT_DBFS = _T.PILOT_DBFS
PILOT_S = _T.PILOT_S
TONES_HZ = _T.HEADER_TONES_HZ
SYMBOL_S = _T.HEADER_SYMBOL_S
SYMBOLS = _T.HEADER_SYMBOLS
IDLE_S = _T.HEADER_IDLE_S

NUMBER_BITS = 12               # [design 4.3]: the file number, 0 to 4095
CHECK_BITS = 4                 # [design 4.3]: the sum of the number's three 4-bit groups, modulo 16
NUMBER_MAX = (1 << NUMBER_BITS) - 1
BITS_PER_SYMBOL = 2            # four tones: two bits a symbol
RAMP_S = 0.005                 # [design 4.3] "shaped at their ends": a raised cosine this long at each end of the pilot
                               # and of every symbol (a few milliseconds: the tones stay narrow, the edges stay
                               # timeable); the length is the program's choice
HEADER_BITS = 16               # [design 4.3]: the PCM header is made at this word length at most (shifted left into a
                               # wider file), so its idle's dither survives a player or transport that keeps 16 bits
                               # and never becomes all-zero codes there
HEADER_STREAM = 0x48454144     # the PCM header's dither stream ("HEAD"), apart from every signal's (dac.dither)
DSD_SEED_KEY = b"dsd-header"   # the DSD header's per-channel dither seeds, apart from a signal's (render.channel_seed)
DSD_UNIT = 16                  # [design 4.4, 5.5]: a DSD header is whole DoP words [DoP 1.1 §2], so whole DSDIFF bytes
                               # too [DSDIFF 1.5 §3.3]

# Reading it back. None of these is a threshold of [design 15.2]: they decide only whether a header was heard, and all
# are the program's own choices.
ENVELOPE_S = 0.01              # the 997 Hz envelope's smoothing (a Hann window): its sidelobes keep the first symbol
                               # (1200 Hz, 203 Hz away) and the pilot's own double frequency out of the envelope
SEARCH_HOP_S = 0.005           # the pilot's end is first looked for on this grid, then timed on every frame
STEADY_BEFORE_S = (0.4, 0.05)  # the pilot is steady from 0.4 s to 0.05 s before its end (a DAC that mutes may wake
                               # late, and a capture may start late, so its first 0.6 s are not asked for)
QUIET_AFTER_S = (0.05, 0.75)   # and 997 Hz is absent from 0.05 to 0.75 s after it (the symbols)
PILOT_STEADY_DB = 3.0          # the pilot's envelope stays within this over its steady part
PILOT_DROP_DB = 20.0           # and falls by at least this into the symbols
FIT_SPAN_S = 0.6               # the ratio is fitted over this much of the pilot before its end ...
FIT_GUARD_S = 0.02             # ... leaving this much before the end out (the falling edge)
FIT_MIN_S = 0.2                # less pilot than this in the capture: the ratio is not fitted
FIT_BLOCK_S = 0.17             # [design 7.3]'s block, for the fit's scatter
SYMBOL_MARGIN_DB = 10.0        # a symbol's strongest tone stands at least this over the next, or it is unclear
SYMBOL_LEVEL_DB = 6.0          # and lies within this of the pilot's level (the tones are sent at one level, and any
                               # DAC is flat over 1 to 2.4 kHz): otherwise what was read was not the symbols
EDGE_TOL_CYCLES = 0.15         # the edge and the fit's phase disagree by more than this share of a pilot cycle:
                               # which half cycle is meant (the edge chooses among half cycles, so that an inverted
                               # pilot still gives the exact start) is not sure, and the start may be half a cycle out

NAMED_BY_USER = "the file is named by the user"   # [design 4.3]: what a result says when the header was not read


# ---------------------------------------------------------------------------------------------------------------------
# The layout
# ---------------------------------------------------------------------------------------------------------------------

def _frames(seconds: float, rate: int) -> int:
    n = float(seconds) * int(rate)
    k = int(round(n))
    if abs(n - k) > 1e-6:
        raise ValueError(f"{_X.num(seconds, 's')} is not a whole number of frames at {rate} Hz")
    return k


def _check_rate(rate: Any) -> int:
    if isinstance(rate, bool) or int(rate) != rate or int(rate) <= 0:
        raise ValueError(f"the rate must be a whole number of hertz above 0, not {rate!r}")
    rate = int(rate)
    if 2 * max(TONES_HZ) >= rate:
        raise ValueError(f"a header's tones need a rate above {_X.num(2 * max(TONES_HZ), 'Hz')}, not {rate} Hz")
    return rate


def header_frames(rate: int) -> int:
    """The header's length in frames (PCM) or samples (DSD) at `rate`: the pilot, the symbols and the idle."""
    rate = _check_rate(rate)
    return _frames(PILOT_S, rate) + SYMBOLS * _frames(SYMBOL_S, rate) + _frames(IDLE_S, rate)


def header_seconds() -> float:
    """The header's length in seconds of the DAC's clock (2.3 s)."""
    return float(PILOT_S + SYMBOLS * SYMBOL_S + IDLE_S)


def symbol_span(j: int, rate: int) -> Tuple[int, int]:
    """Frames [start, stop) of symbol j (0 to 7) from the header's first frame."""
    rate = _check_rate(rate)
    if not 0 <= int(j) < SYMBOLS:
        raise ValueError(f"a header has symbols 0 to {SYMBOLS - 1}, not {j!r}")
    s = _frames(SYMBOL_S, rate)
    a = _frames(PILOT_S, rate) + int(j) * s
    return a, a + s


def check_of(number: int) -> int:
    """The 4-bit check of a file number: the sum of its three 4-bit groups, modulo 16 [design 4.3]."""
    n = _number(number)
    return ((n >> 8) + ((n >> 4) & 15) + (n & 15)) % 16


def _number(number: Any) -> int:
    if isinstance(number, bool) or int(number) != number or not 0 <= int(number) <= NUMBER_MAX:
        raise ValueError(f"a file number is a whole number from 0 to {NUMBER_MAX}, not {number!r}")
    return int(number)


def header_symbols(number: int) -> List[int]:
    """The eight symbols of a file number, each the index (0 to 3) of its tone in TONES_HZ: the number's twelve bits
    then the check's four, two bits a symbol, most significant first."""
    n = _number(number)
    word = (n << CHECK_BITS) | check_of(n)
    total = NUMBER_BITS + CHECK_BITS
    return [(word >> (total - BITS_PER_SYMBOL * (j + 1))) & 3 for j in range(SYMBOLS)]


def decode_symbols(symbols: Sequence[int]) -> Tuple[int, int, bool]:
    """(number, check as read, whether the check holds) from eight symbols."""
    if len(symbols) != SYMBOLS or any(int(s) not in (0, 1, 2, 3) for s in symbols):
        raise ValueError(f"a header is {SYMBOLS} symbols, each 0 to 3")
    word = 0
    for s in symbols:
        word = (word << BITS_PER_SYMBOL) | int(s)
    number, check = word >> CHECK_BITS, word & ((1 << CHECK_BITS) - 1)
    return number, check, check == check_of(number)


def _ramp_frames(rate: int) -> int:
    return max(1, int(round(RAMP_S * int(rate))))


def _ramp(r: int) -> np.ndarray:
    return 0.5 - 0.5 * np.cos(np.pi * (np.arange(r) + 0.5) / r)


_TONE_GROUP = 64          # a tone made in part begins and ends whole groups of this many frames from its start: more than
                          # any vector unit's width, so its values are to the last bit those of the tone made whole


def _tone(rate: int, f: float, start: int, stop: int, corr: complex, lo: Optional[int] = None,
          hi: Optional[int] = None) -> np.ndarray:
    """A sine of unit peak at f Hz over frames [start, stop) of the header (phase from the header's frame 0, so the
    pilot is cos(2 pi f k / rate - pi/2)), its ends shaped by the raised cosine, times the correction `corr` (the
    inverse of a loop's signal transfer, or 1). With lo and hi, frames [lo, hi) of it."""
    lo, hi = start if lo is None else int(lo), stop if hi is None else int(hi)
    a = start + (lo - start) // _TONE_GROUP * _TONE_GROUP
    b = min(stop, start - (start - hi) // _TONE_GROUP * _TONE_GROUP)
    k = np.arange(a, b, dtype=np.float64)
    ph = 2.0 * np.pi * ((f * k) % rate) / rate          # the phase reduced before scaling: exact over long headers
    w = (np.exp(1j * ph) * corr).imag
    r = _ramp_frames(rate)
    up = _ramp(r)
    if a < start + r:
        w[:start + r - a] *= up[a - start:b - start]
    if b > stop - r:
        c = max(a, stop - r)
        w[c - a:] *= up[::-1][c - (stop - r):b - (stop - r)]
    return w[lo - a:hi - a]


def _wave(rate: int, symbols: Sequence[int], stf=None, start: int = 0, stop: Optional[int] = None) -> np.ndarray:
    """The header at unit peak (the pilot and the symbols; zero in the idle), float64 [n], or its frames [start, stop).
    stf(f) gives the loop's complex signal transfer at f, by which each tone is divided (DSD), or None."""
    stop = header_frames(rate) if stop is None else int(stop)
    x = np.zeros(stop - start, dtype=np.float64)

    def corr(f):
        return 1.0 if stf is None else 1.0 / complex(stf(f))

    tones = [(PILOT_HZ, 0, _frames(PILOT_S, rate))]
    tones += [(TONES_HZ[int(s)], *symbol_span(j, rate)) for j, s in enumerate(symbols)]
    for f, a, b in tones:
        lo, hi = max(a, start), min(b, stop)
        if lo < hi:
            x[lo - start:hi - start] = _tone(rate, f, a, b, corr(f), lo, hi)
    return x


def pilot_line(channel: str, amp: float) -> _M.Line:
    """The pilot as a line the clock fit can time: 997 Hz, cosine phase -pi/2 at the header's frame 0."""
    return _M.Line(freq=float(PILOT_HZ), cycles=0, amp=float(amp), phase=-math.pi / 2.0, channel=channel, role="tone")


# ---------------------------------------------------------------------------------------------------------------------
# Making it
# ---------------------------------------------------------------------------------------------------------------------

def _pcm_amp_lsb(bits: int) -> float:
    # -20 dBFS: a sine whose RMS is 20 dB under a full-scale sine's, so a peak of 0.1 of full scale
    return 10.0 ** (PILOT_DBFS / 20.0) * _L.full_scale(bits)


def header_codes(number: int, rate: int, bits: int, seed: int = 1) -> np.ndarray:
    """The PCM header of file `number`: int32 [n, 2] codes in units of `bits` (both channels the same signal, each
    with its own dither), n = header_frames(rate). TPDF dither throughout, so the idle is dither alone and never
    all-zero codes. It is made at min(bits, HEADER_BITS) and shifted left into `bits`: dither at a 24-bit file's own
    LSB would round to all-zero codes in a chain that keeps 16 bits, and the DAC could mute in the idle."""
    from dac import dither as _D
    n_ = _number(number)
    rate = _check_rate(rate)
    if isinstance(bits, bool) or int(bits) != bits or not 8 <= int(bits) <= 32:
        raise ValueError(f"a PCM header's word length is 8 to 32 bits, not {bits!r}")
    bits = int(bits)
    if isinstance(seed, bool) or int(seed) != seed or int(seed) < 0:
        raise ValueError(f"the seed is a whole number of 0 or more, not {seed!r}")
    made = min(bits, HEADER_BITS)
    ideal = _wave(rate, header_symbols(n_)) * _pcm_amp_lsb(made)
    rng = np.random.default_rng(np.random.SeedSequence(int(seed), spawn_key=(HEADER_STREAM, n_)))
    d = _D.tpdf(rng, (ideal.size, 2))
    codes = _D.clip_codes(_D.quantise(ideal[:, None] + d, "nearest-even"), made).astype(np.int64)
    return np.ascontiguousarray(codes << (bits - made), dtype=np.int32)


def _dsd_seed(seed: int, number: int, channel: int) -> int:
    h = hashlib.sha256(DSD_SEED_KEY + b"\0" + str(int(seed)).encode() + b"\0" + str(int(number)).encode()
                       + b"\0" + str(int(channel)).encode())
    return int.from_bytes(h.digest()[:8], "little")


def header_dsd(number: int, rate: int, profile: Union[str, Any] = "quiet", seed: int = 1) -> np.ndarray:
    """The DSD header of file `number`: uint8 bits [n, 2] (1 meaning +1) at the DSD rate `rate`, n =
    header_frames(rate), a whole number of DoP words. The tones at -20 dB SA-CD, each divided by the profile's
    signal transfer at its frequency; the modulator runs once from the zero state over the pilot, the symbols and the
    idle (fed zero there). `profile` is a profile's name or a dac.dsd.profiles.Profile. SignalRefused "unstable"
    when an early integrator clipped (it never should at this level) [design 5.5]. -20 dB SA-CD is a sine of peak
    0.05 of full modulation [SA-CD Part 2 D.2]."""
    from dac.dsd import ntf as _NT
    from dac.dsd import pieces as _PC
    from dac.dsd import profiles as _P
    from dac.dsd.reference import Dither, MASK64
    n_ = _number(number)
    rate = int(rate)
    if rate not in _T.DSD_RATES:
        raise ValueError(f"a DSD rate is one of {', '.join(str(r) for r in _T.DSD_RATES)} Hz, not {rate!r}")
    prof = _P.profile(profile, rate) if isinstance(profile, str) else profile
    if int(prof.rate) != rate:
        raise ValueError(f"the profile {prof.name!r} is for {prof.rate} Hz, not {rate} Hz")
    if header_frames(rate) % DSD_UNIT:
        raise ValueError(f"a DSD header at {rate} Hz is not a whole number of DoP words")
    loop = prof.loop

    def stf(f):
        return _NT.stf_of(loop, np.array([float(f)]), rate)[0]

    symbols, amp = header_symbols(n_), _L.amp_of_sacd(PILOT_DBFS)
    n = header_frames(rate)
    bits = np.empty((n, 2), dtype=np.uint8)
    for c in range(2):
        # made and modulated in pieces: 2.3 s of DSD1024 is 0.9 GB as numbers
        r = _PC.modulate(lambda a, b: _wave(rate, symbols, stf, a, b) * amp, n, loop,
                         Dither(prof.dither.pp, _dsd_seed(seed, n_, c) & MASK64))
        if any(v > 0 for v in list(r.clips)[:prof.early]):
            raise SignalRefused("unstable", f"The {prof.name} profile's loop clipped an early integrator in the "
                                            "header: it is not issued.", profile=prof.name, rate=rate)
        bits[:, c] = r.bits
    return bits


# ---------------------------------------------------------------------------------------------------------------------
# Reading it back
# ---------------------------------------------------------------------------------------------------------------------

@dataclass
class HeaderRead:
    """What read_header heard. number: the file number, or None when the header was not read, with `words` saying
    why and ending in NAMED_BY_USER. start: the capture frame (nearest) of the first frame after the header, the
    file's signal; start_exact the same unrounded; both None when no pilot was found. fit: the DAC's time at every
    capture frame (dac.model.ClockFit, time 0 the header's first frame; a2 = 0: one ratio over the header), None
    without a pilot. symbols: the tone indices as read; margins_db: each symbol's strongest tone over the next.
    pilot_end: the capture frame of the half-amplitude point of the pilot's falling edge. edge_error_s: how far that
    edge and the fit's phase disagree (seconds of the DAC's clock); over EDGE_TOL_CYCLES of a pilot cycle the start
    may be half a cycle out, and `note` says so. inverted: the pilot was heard with its polarity inverted (both
    channels, or the only one), the start being exact all the same."""
    number: Optional[int]
    words: str = ""
    start: Optional[int] = None
    start_exact: Optional[float] = None
    fit: Optional[_M.ClockFit] = None
    symbols: Tuple[int, ...] = ()
    margins_db: Tuple[float, ...] = ()
    check_ok: bool = False
    pilot_end: Optional[float] = None
    edge_error_s: Optional[float] = None
    note: str = ""
    inverted: bool = False
    fs: int = 0
    rate: int = 0

    @property
    def named_by(self) -> str:
        """"header" when the number was read from the header, "user" when the person must name the file [design 4.3]."""
        return "header" if self.number is not None else "user"

    def capture_frame(self, file_frame: float) -> float:
        """The capture frame at which the DAC played frame `file_frame` of the file (counted from the header's first
        frame, at the file's rate). ValueError without a fit."""
        if self.fit is None:
            raise ValueError("no pilot was found, so the DAC's time at a capture frame is not known")
        return float(self.fit.capture_frame(float(file_frame) / float(self.rate)))

    def to_json(self) -> Dict[str, Any]:
        return {"number": self.number, "namedBy": self.named_by, "words": self.words, "start": self.start,
                "startExact": _M._f(self.start_exact), "fit": self.fit.to_json() if self.fit else None,
                "symbols": [int(s) for s in self.symbols], "marginsDb": [_M._f(m) for m in self.margins_db],
                "checkOk": bool(self.check_ok), "pilotEnd": _M._f(self.pilot_end),
                "edgeErrorS": _M._f(self.edge_error_s), "note": self.note, "inverted": bool(self.inverted), "fs": int(self.fs), "rate": int(self.rate)}


def _unread(why: str, **kw) -> HeaderRead:
    return HeaderRead(number=None, words=f"{why}: {NAMED_BY_USER}.", **kw)


def _as_channels(v) -> np.ndarray:
    if isinstance(v, (tuple, list)) and len(v) == 2 and np.ndim(v[0]) == 1:
        X = np.stack([np.asarray(v[0], dtype=np.float64), np.asarray(v[1], dtype=np.float64)], axis=1)
    else:
        X = np.asarray(v, dtype=np.float64)
        if X.ndim == 1:
            X = X[:, None]
    if X.ndim != 2 or X.shape[1] < 1:
        raise ValueError("the capture is [n], [n, channels] or a (left, right) pair")
    if not np.all(np.isfinite(X)):
        raise ValueError("the capture holds values that are not finite numbers")
    return X


def _envelope(X: np.ndarray, fs: int) -> np.ndarray:
    """The 997 Hz amplitude (peak) at every frame, channels taken together (their RMS), smoothed by a Hann window of
    ENVELOPE_S (zero-phase: centred on each frame)."""
    n = X.shape[0]
    w = np.hanning(max(3, int(round(ENVELOPE_S * fs))) + 2)[1:-1]
    w = w / w.sum()
    m = w.size
    nfft = 1 << int(math.ceil(math.log2(n + m)))
    k = np.arange(n, dtype=np.float64)
    rot = np.exp(-2j * np.pi * ((PILOT_HZ * k) % fs) / fs)
    W = np.fft.fft(w, nfft)
    power = np.zeros(n)
    for c in range(X.shape[1]):
        z = np.fft.ifft(np.fft.fft(X[:, c] * rot, nfft) * W)[(m - 1) // 2:(m - 1) // 2 + n]
        power += np.abs(2.0 * z) ** 2
    return np.sqrt(power / X.shape[1])


def _find_pilot_ends(e: np.ndarray, fs: int) -> List[Tuple[float, float]]:
    """Every pilot-like fall in the capture, in order: (the capture frame of its half-amplitude point, the steady
    amplitude before it). A capture may hold the end of the previous file (a 997 Hz tone, a player's gap) before this
    file's pilot, so every run of candidates is offered, not only the first (read_header tries each)."""
    hop = max(1, int(round(SEARCH_HOP_S * fs)))
    eh = e[::hop]
    tiny = 1e-30
    b0, b1 = (int(round(s / SEARCH_HOP_S)) for s in STEADY_BEFORE_S)
    a0, a1 = (int(round(s / SEARCH_HOP_S)) for s in QUIET_AFTER_S)
    m = eh.size
    if m < b0 + a1 + 2:
        return []
    lg = 20.0 * np.log10(np.maximum(eh, tiny))
    # candidate i: before window [i - b0, i - b1], after window [i + a0, i + a1] (hop units)
    from numpy.lib.stride_tricks import sliding_window_view as _win
    bw = _win(lg, b0 - b1 + 1)            # bw[j] covers j .. j + b0 - b1
    aw = _win(lg, a1 - a0 + 1)
    i = np.arange(b0, m - a1)
    before = bw[i - b0]
    after = aw[i + a0]
    bmed = np.median(before, axis=1)
    steady = (before.max(axis=1) - before.min(axis=1)) <= PILOT_STEADY_DB
    drop = bmed - np.median(after, axis=1)
    ok = steady & (drop >= PILOT_DROP_DB)
    out: List[Tuple[float, float]] = []
    j = 0
    while j < ok.size:
        if not ok[j]:
            j += 1
            continue
        first = last = j
        while last + 1 < ok.size and ok[last + 1]:
            last += 1
        j = last + 1
        level = float(10.0 ** (np.median(bmed[first:last + 1]) / 20.0))
        # the fall: within the candidates' span (and a little either side), the last frame at or over half the level
        lo = max(0, (int(i[first]) - b1) * hop)
        hi = min(e.size - 1, (int(i[last]) + a0) * hop)
        seg = e[lo:hi + 1]
        over = np.nonzero(seg >= level / 2.0)[0]
        if over.size == 0:
            continue
        k = lo + int(over[-1])
        if k + 1 >= e.size:
            continue
        y0, y1 = float(e[k]), float(e[k + 1])
        frac = 0.0 if y0 == y1 else (y0 - level / 2.0) / (y0 - y1)
        out.append((k + min(max(frac, 0.0), 1.0), level))
    return out


def _tone_power(seg: np.ndarray, fs: int, f_cap: float) -> float:
    """The power at f_cap (Hz on the analyzer's clock) in a Hann-windowed segment, channels summed."""
    n = seg.shape[0]
    w = np.hanning(n + 2)[1:-1]
    k = np.arange(n, dtype=np.float64)
    rot = np.exp(-2j * np.pi * f_cap * k / fs) * w
    z = rot @ seg
    return float(np.sum(np.abs(z) ** 2))


def _amp_of_power(power: float, n: int, channels: int) -> float:
    """The peak amplitude (channels taken together, their RMS, as the envelope takes them) of a tone whose
    _tone_power over a Hann window of n frames is `power`."""
    w = float(np.sum(np.hanning(n + 2)[1:-1]))
    return 2.0 * math.sqrt(max(power, 0.0) / channels) / w


def _db(x: float, ref: float) -> float:
    if x <= 0.0:
        return -math.inf
    return 20.0 * math.log10(x / ref) if ref > 0.0 else math.inf


# How far each try got, so that when no candidate decodes the words given are those of the one that came nearest
# (a previous file's tone that was not a header at all ranks lowest).
_NOT_A_HEADER, _SHORT_PILOT, _NO_FIT, _CUT, _UNCLEAR, _CHECK = range(6)


def _try_candidate(X: np.ndarray, fs: int, rate: int, k_e: float, level: float,
                   base: Dict[str, Any]) -> Tuple[int, HeaderRead]:
    """Read the header as if its pilot fell at capture frame k_e with the steady amplitude `level`: (how far it got,
    the HeaderRead; number None when it did not decode)."""
    from dac.clock import fit as _FIT
    n = X.shape[0]
    hold: Dict[str, Any] = {"pilot_end": float(k_e), **base}
    s1 = int(math.floor(k_e - FIT_GUARD_S * fs))
    s0 = max(0, int(math.floor(k_e - FIT_SPAN_S * fs)))
    if s1 - s0 < FIT_MIN_S * fs:
        return _SHORT_PILOT, _unread("Too little of the pilot was captured to time the DAC's clock", **hold)
    names = ["L", "R"][:X.shape[1]] if X.shape[1] <= 2 else ["L"]
    lines = [pilot_line(nm, 10.0 ** (PILOT_DBFS / 20.0)) for nm in names]
    right = X[s0:s1, 1] if len(names) == 2 else None
    try:
        rep = _FIT.fit_report(X[s0:s1, 0], right, fs, rate, lines, block_s=FIT_BLOCK_S, drift=False)
    except Refused as r:
        return _NO_FIT, _unread(f"The pilot could not time the DAC's clock ({r.words or r.code})", **hold)
    a0, a1 = rep.clock.a[0], rep.clock.a[1]
    cyc = 1.0 / PILOT_HZ
    # the pilot's fall is centred on frame P - R/2 - 1/2 of the header (the raised cosine's half point)
    p, r = _frames(PILOT_S, rate), _ramp_frames(rate)
    t_edge = (p - r / 2.0 - 0.5) / rate
    t0_pred = t_edge - a1 * (k_e - s0) / fs
    # The edge chooses among half cycles of the pilot, not whole ones: a DAC (or a lead) that inverts both channels
    # shifts the fit's phase by half a cycle, and the start must still be exact ([design 0, rule 1]: nothing assumes a
    # DAC's polarity). A half-odd choice says the pilot was heard inverted.
    halves = int(round(2.0 * (t0_pred - a0) / cyc))
    inverted = halves % 2 != 0
    t0 = a0 + halves * cyc / 2.0
    clock = _M.ClockFit(fs, rate, (t0 - a1 * s0 / fs, a1, 0.0), rep.clock.sigma_s, rep.clock.source)
    edge_err = float(t_edge - clock.dac_time(k_e))
    note = ""
    if abs(edge_err) > EDGE_TOL_CYCLES * cyc:
        note = (f"The pilot's edge and its phase disagree by {_X.num(edge_err * 1e3, 'ms', signed=True)}: the start "
                f"may be half a cycle of the pilot ({_X.num(cyc * 0.5e3, 'ms')}) out.")
    start_exact = float(clock.capture_frame(header_frames(rate) / rate))
    hold.update(start=int(round(start_exact)), start_exact=start_exact, fit=clock, edge_error_s=edge_err, note=note,
                inverted=inverted)

    symbols: List[int] = []
    margins: List[float] = []
    levels: List[float] = []
    pilot_left: List[float] = []
    sf = _frames(SYMBOL_S, rate)
    for j in range(SYMBOLS):
        a, _ = symbol_span(j, rate)
        c0 = int(math.ceil(float(clock.capture_frame((a + sf / 4.0) / rate))))
        c1 = int(math.floor(float(clock.capture_frame((a + 3.0 * sf / 4.0) / rate))))
        if c0 < 0 or c1 > n or c1 - c0 < 16:
            return _CUT, _unread(f"The capture {'ends' if c1 > n else 'starts'} inside the header's symbols",
                                 symbols=tuple(symbols), margins_db=tuple(margins), **hold)
        seg = X[c0:c1]
        pw = np.array([_tone_power(seg, fs, f * a1) for f in TONES_HZ])
        order = np.argsort(pw)[::-1]
        best, second = float(pw[order[0]]), float(pw[order[1]])
        margin = math.inf if second <= 0 else 10.0 * math.log10(best / second) if best > 0 else -math.inf
        symbols.append(int(order[0]))
        margins.append(float(margin))
        levels.append(_db(_amp_of_power(best, seg.shape[0], X.shape[1]), level))
        pilot_left.append(_db(_amp_of_power(_tone_power(seg, fs, PILOT_HZ * a1), seg.shape[0], X.shape[1]), level))
    sym = {"symbols": tuple(symbols), "margins_db": tuple(margins)}
    # Symbols are at the pilot's level and 997 Hz has gone from them: otherwise what was taken for the pilot's end is
    # something else (a previous file's tone falling into this pilot, a player's gap), and the "symbols" are noise or
    # the pilot itself, where the tone nearest 997 Hz always wins and reads as a valid file 0.
    off = [j for j in range(SYMBOLS) if not abs(levels[j]) <= SYMBOL_LEVEL_DB]
    if off:
        j = off[0]
        how = (f"{_X.num(levels[j], 'dB', signed=True)} from the pilot's level" if math.isfinite(levels[j])
               else "silent")
        return _NOT_A_HEADER, _unread(f"What followed the 997 Hz tone was not the header's symbols (symbol {j + 1} "
                                      f"was {how})", **sym, **hold)
    still = [j for j in range(SYMBOLS) if pilot_left[j] > -PILOT_DROP_DB]
    if still:
        j = still[0]
        return _NOT_A_HEADER, _unread(f"What followed the 997 Hz tone was not the header's symbols (997 Hz was still "
                                      f"there in symbol {j + 1}, {_X.num(pilot_left[j], 'dB', signed=True)} from the "
                                      "pilot's level)", **sym, **hold)
    if min(margins) < SYMBOL_MARGIN_DB:
        j = int(np.argmin(margins))
        return _UNCLEAR, _unread(f"Symbol {j + 1} of the header was not clear (its strongest tone stood only "
                                 f"{_X.num(margins[j], 'dB')} over the next)", **sym, **hold)
    number, check, ok = decode_symbols(symbols)
    if not ok:
        return _CHECK, _unread(f"The header's check failed (it read file {number} with check {check}, where "
                               f"{check_of(number)} was due)", **sym, **hold)
    return _CHECK, HeaderRead(number=number, words="", check_ok=True, **sym, **hold)


def read_header(v, fs: int, rate: int) -> HeaderRead:
    """Read a test file's header from a capture (volts at the analyzer: [n], [n, channels] or a (left, right) pair),
    captured at `fs`, of a file at `rate` (the PCM rate, or the DSD bit rate). See the module's docstring. Never
    raises for what was heard: a header not found or not read gives number None with `words` saying why and that the
    file is named by the user [design 4.3]. Every pilot-like fall in the capture is tried in order, and the first that
    decodes (its symbols at the pilot's level, 997 Hz gone from them, each clear, the check holding) is taken."""
    fs = int(fs)
    if fs <= 0:
        raise ValueError("the capture rate must be above 0")
    rate = _check_rate(rate)
    X = _as_channels(v)
    base = {"fs": fs, "rate": rate}
    if PILOT_HZ >= 0.45 * fs or max(TONES_HZ) >= 0.45 * fs:
        raise ValueError(f"a capture at {fs} Hz can't hold the header's tones")
    e = _envelope(X, fs)
    found = _find_pilot_ends(e, fs)
    if not found:
        return _unread("No pilot was heard (a steady 997 Hz followed by the symbols)", **base)
    nearest: Optional[Tuple[int, HeaderRead]] = None
    for k_e, level in found:
        stage, got = _try_candidate(X, fs, rate, k_e, level, base)
        if got.number is not None:
            return got
        if nearest is None or stage > nearest[0]:
            nearest = (stage, got)
    return nearest[1]
