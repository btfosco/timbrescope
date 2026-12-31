"""DSD over PCM frames [DoP 1.1] and the DSD silence pattern ([design 4.4]).

A DoP word is 24 bits: the top 8 a marker, the lower 16 one channel's next sixteen DSD bits, the oldest in bit 15.
The marker alternates 0x05, 0xFA, 0x05, ... from one sample to the next and is the same on every channel of a sample
[DoP 1.1 §2]. The carrier runs at the DSD rate over 16: 176.4 kHz for DSD64 [DoP 1.1 §2], raised in step for the
higher rates [DoP 1.1 §3, solution 1].

Words are held as signed 24-bit PCM codes (-2^23 to 2^23 - 1), so that they travel the same road as any 24-bit PCM
signal (a WAV file, a 24-bit stream) and arrive as exactly these bit patterns: a word whose marker is 0xFA is negative.
`unpack` takes signed or unsigned 24-bit values alike. (How the words are held is the program's own choice.)

A receiver switches to DSD after 32 consecutive markers on all channels and back to PCM on one missing marker
[DoP 1.1 §4]; `lock_states` follows that rule frame by frame. The rule is the standard's recommended receiver; a DAC
may differ, which is why the program also judges lock by the decoded tone [design 4.4]. The alternative layout for
links that can't double their rate (markers 0x06 and 0xF9, [DoP 1.1 §3, solution 2]) is not built: [DoP 1.1 §4]
recommends the first solution for USB.

The silence pattern is the byte 0x69 repeated. [DSDIFF 1.5 §1.2, "Silence Pattern"] asks only that every channel byte
be the same, with four ones and four zeros; 0x69 is the program's choice among such bytes. It is read most significant
bit first as DSDIFF ([DSDIFF 1.5 §3.3]) and DoP ([DoP 1.1 §2]) store it: in time 0, 1, 1, 0, 1, 0, 0, 1, then again.
DSF stores the oldest bit lowest ([DSF 1.01 Annotation 4]), so the same time sequence appears there as bytes of 0x96.
"""
from typing import Any, Dict, Optional, Sequence, Tuple

import numpy as np

from dac import thresholds as _T

# Defined once in dac.thresholds (DOP_MARKERS, DSD_SILENCE_BYTE, DOP_LOCK_MARKERS); these names are aliases of those.
MARKERS = _T.DOP_MARKERS
SILENCE_BYTE = _T.DSD_SILENCE_BYTE
LOCK_RUN = _T.DOP_LOCK_MARKERS      # consecutive marked frames before a receiver switches to DSD [DoP 1.1 §4]
BITS_PER_WORD = 16                  # DSD bits in a DoP word [DoP 1.1 §2]


def as_bits(bits, max_channels: int = 8) -> np.ndarray:
    """Bits as uint8 [n, channels] of 0 and 1; a 1-D array is one channel. Anything else raises ValueError."""
    b = np.asarray(bits)
    if b.ndim == 1:
        b = b[:, None]
    if b.ndim != 2:
        raise ValueError(f"DSD bits must be an array of shape [samples, channels], not {b.ndim}-dimensional")
    if not (1 <= b.shape[1] <= max_channels):
        raise ValueError(f"the DSD bits have {b.shape[1]} channels; 1 to {max_channels} are taken here")
    if b.dtype == np.bool_:
        return b.astype(np.uint8)
    if not np.issubdtype(b.dtype, np.integer):
        raise ValueError(f"DSD bits must be the integers 0 and 1, not {b.dtype}")
    if b.size and (int(b.min()) < 0 or int(b.max()) > 1):
        raise ValueError("DSD bits must be 0 or 1 only")
    return b.astype(np.uint8, copy=False)


def bit_pieces(bits, step: int, max_channels: int = 2):
    """(samples, channels, pieces) of DSD bits given as one array, or as stretches that follow one another: a list of
    arrays each [samples, channels]. A list of anything else is one array's rows or samples, as numpy reads it. `pieces`
    gives them as as_bits does, `step` samples at a time (the last what is left), so a writer never holds the whole again
    beside them."""
    if int(step) < 1:
        raise ValueError(f"the stretches are 1 sample or more, not {step!r}")
    stretches = (isinstance(bits, (list, tuple)) and len(bits) > 0
                 and all(isinstance(b, np.ndarray) and b.ndim == 2 for b in bits))
    parts = [as_bits(b, max_channels) for b in (bits if stretches else [bits])]
    ch = parts[0].shape[1]
    if any(p.shape[1] != ch for p in parts):
        raise ValueError("the stretches of a DSD stream have the same channels")
    n = sum(p.shape[0] for p in parts)

    def pieces():
        held, size = [], 0
        for p in parts:
            at = 0
            while at < p.shape[0]:
                take = p[at:at + step - size]
                held.append(take)
                at += take.shape[0]
                size += take.shape[0]
                if size == step:
                    yield held[0] if len(held) == 1 else np.concatenate(held)
                    held, size = [], 0
        if size:
            yield held[0] if len(held) == 1 else np.concatenate(held)

    return n, ch, pieces()


class FileBits:
    """A DSD file's bits as the file holds them, eight to a byte: a minute of stereo DSD1024 takes 0.7 GB so, and 6 GB
    with a byte for each bit. `packed` is [bytes, channels], or [blocks, channels, bytes of a block] where the channels
    take turns by blocks; `order` is numpy's name for the oldest bit's place in a byte; `columns`, where the file has
    the channels in another order, says which of its columns is which."""

    def __init__(self, packed: np.ndarray, samples: int, order: str, columns: Optional[Sequence[int]] = None):
        self._packed, self._order, self._columns = packed, order, None if columns is None else list(columns)
        self.shape = (int(samples), int(packed.shape[1]))

    def read(self, start: int = 0, n: Optional[int] = None) -> np.ndarray:
        """Samples start..start+n (to the end if n is None) as uint8 [n, channels] of 0 and 1."""
        start = int(start)
        n = self.shape[0] - start if n is None else int(n)
        if start < 0 or n < 0 or start + n > self.shape[0]:
            raise ValueError(f"samples {start} to {start + n} are not all among the file's {self.shape[0]}")
        a, b = start // 8, -(-(start + n) // 8)
        if self._packed.ndim == 3:
            k = self._packed.shape[2]
            by = self._packed[a // k:-(-b // k)].transpose(0, 2, 1).reshape(-1, self.shape[1])[a % k:a % k + b - a]
        else:
            by = self._packed[a:b]
        if self._columns is not None:
            by = by[:, self._columns]
        return np.unpackbits(by, axis=0, bitorder=self._order)[start - 8 * a:start - 8 * a + n]


def check_rate(rate, what: str = "the sample") -> int:
    """A rate in hertz that fits the 32-bit fields of every format here, or ValueError."""
    if isinstance(rate, bool) or not isinstance(rate, (int, np.integer, float)) \
            or (isinstance(rate, float) and not np.isfinite(rate)) \
            or int(rate) != rate or not (0 < int(rate) < 2 ** 32):
        raise ValueError(f"{what} rate must be a positive whole number of hertz below 2^32, not {rate!r}")
    return int(rate)


def carrier_rate(dsd_rate: int) -> int:
    """The PCM rate that carries a DSD rate by DoP: the DSD rate over 16 (2 822 400 Hz -> 176 400 Hz) [DoP 1.1 §2,
    §3 solution 1]."""
    r = check_rate(dsd_rate, "the DSD")
    if r % BITS_PER_WORD:
        raise ValueError(f"a DSD rate of {r} Hz isn't a multiple of 16 and can't be carried by DoP")
    return r // BITS_PER_WORD


def dsd_rate_of_carrier(carrier_hz: int) -> int:
    """The DSD rate that DoP words arriving at a PCM rate of carrier_hz hold: the way back from carrier_rate, for a
    rate that comes from a device or a receiver. Nothing tells the two kinds apart by size: DSD1024's carrier rates are
    DSD64's bit rates."""
    return check_rate(carrier_hz, "the carrier") * BITS_PER_WORD


def silence_bits(n: int, channels: int = 2) -> np.ndarray:
    """n bits per channel of the silence pattern (uint8 [n, channels]), starting at the start of a byte."""
    if isinstance(n, bool) or int(n) != n or n < 0:
        raise ValueError(f"the number of bits must be a whole number, zero or more, not {n!r}")
    if isinstance(channels, bool) or int(channels) != channels or channels < 1:
        raise ValueError(f"the number of channels must be one or more, not {channels!r}")
    n, channels = int(n), int(channels)
    one = np.unpackbits(np.array([SILENCE_BYTE], dtype=np.uint8))            # most significant bit first
    pattern = np.resize(one, n)
    return np.repeat(pattern[:, None], channels, axis=1).astype(np.uint8)


def _start_phase(start_marker) -> int:
    if start_marker in (0, 1):
        return int(start_marker)
    if start_marker in MARKERS:
        return MARKERS.index(start_marker)
    raise ValueError(f"start_marker is 0 or 1 (or the marker itself, 0x05 or 0xFA), not {start_marker!r}")


def next_start(start_marker, words: int) -> int:
    """The start_marker (0 or 1) for the block after one of `words` frames packed from start_marker, so that
    markers run unbroken across blocks."""
    return (_start_phase(start_marker) + int(words)) % 2


def pack(bits: np.ndarray, start_marker: int = 0) -> np.ndarray:
    """DSD bits [n, channels], n a multiple of 16, into DoP words: int32 [n / 16, channels], signed 24-bit.

    start_marker 0 (or 0x05) starts with marker 0x05; 1 (or 0xFA) with 0xFA. `next_start` gives the value that
    continues the alternation into the next block."""
    b = as_bits(bits)
    phase = _start_phase(start_marker)
    n, ch = b.shape
    if n % BITS_PER_WORD:
        raise ValueError(f"DoP packs 16 bits per word: {n} bits per channel isn't a multiple of 16")
    m = n // BITS_PER_WORD
    # Two bytes per word per channel, most significant bit the oldest (t0 in bit 15, [DoP 1.1 §2]); byte 0 is bits
    # 15..8.
    by = np.packbits(b.reshape(m, BITS_PER_WORD, ch), axis=1, bitorder="big").astype(np.int32)   # [m, 2, ch]
    low = (by[:, 0, :] << 8) | by[:, 1, :]
    markers = np.where((np.arange(m) + phase) % 2 == 0, MARKERS[0], MARKERS[1]).astype(np.int32)
    words = (markers[:, None] << 16) | low
    return ((words ^ 0x800000) - 0x800000).astype(np.int32)        # unsigned 24-bit to signed


def lock_states(words: np.ndarray) -> np.ndarray:
    """For each frame, whether a receiver following [DoP 1.1 §4] is in DSD mode once that frame has arrived: after 32
    consecutive marked frames, and out again at the first frame missing a marker on any channel."""
    good = frame_marked(words)
    if not len(good):
        return good
    # The run of marked frames ending at each frame: its index less that of the last unmarked frame up to it.
    idx = np.arange(len(good))
    last_bad = np.maximum.accumulate(np.where(good, -1, idx))
    return idx - last_bad >= LOCK_RUN


def frame_marked(words: np.ndarray) -> np.ndarray:
    """For each frame, whether it carries a DoP marker: 0x05 or 0xFA, the same on every channel, and alternating from
    the frame before (when that frame had one) [DoP 1.1 §2]. A marker flipped to the other value breaks the
    alternation on both sides of it, so it shows as two unmarked frames in one break: which of the two is wrong can't
    be told. Holding a repeated marker as missing is the program's reading: [DoP 1.1 §4] counts markers without
    saying whether one that fails to alternate counts."""
    w = _as_words(words)
    mk = (w >> 16) & 0xFF
    first = mk[:, 0]
    good = np.isin(first, MARKERS) & np.all(mk == first[:, None], axis=1)
    # A marker that repeats the previous frame's breaks the alternation.
    repeat = np.zeros(len(good), dtype=bool)
    if len(good) > 1:
        repeat[1:] = good[1:] & good[:-1] & (first[1:] == first[:-1])
    return good & ~repeat


def unpack(words: np.ndarray) -> Tuple[np.ndarray, Dict[str, Any]]:
    """DoP words [m, channels] to (bits uint8 [16 m, channels], report).

    The report:
      "locked"       the stream is sound: a receiver is in DSD mode at the last frame and never dropped out after it
                     first locked. A stream that loses lock and relocks is not "locked": the signal had a gap.
      "lockedAtEnd"  only the receiver's state at the last frame, true also after a loss and a relock.
      "breaks"       the first frame of each run of frames missing a marker.
      "markerOk"     the fraction of frames that carry one.
      "lockedAt"     the frame from which the receiver is last in DSD mode, or None when it isn't at the end.
      "lockLost"     the frames at which a locked receiver drops out."""
    w = _as_words(words)
    m, ch = w.shape
    low = (w & 0xFFFF).astype(np.uint16)
    by = np.stack([(low >> 8).astype(np.uint8), (low & 0xFF).astype(np.uint8)], axis=1)      # [m, 2, ch]
    bits = np.unpackbits(by, axis=1, bitorder="big").reshape(m * BITS_PER_WORD, ch)
    good = frame_marked(w)
    lock = lock_states(w)
    bad = ~good
    starts = np.flatnonzero(bad & np.concatenate(([True], good[:-1]))) if m else np.array([], dtype=int)
    lost = np.flatnonzero(~lock[1:] & lock[:-1]) + 1 if m > 1 else np.array([], dtype=int)
    if m and lock[-1]:
        unlocked = np.flatnonzero(~lock)
        locked_at = int(unlocked[-1]) + 1 if len(unlocked) else 0
    else:
        locked_at = None
    report = {
        "locked": bool(m and lock[-1] and not len(lost)),
        "lockedAtEnd": bool(m and lock[-1]),
        "breaks": [int(i) for i in starts],
        "markerOk": float(good.mean()) if m else 0.0,
        "lockedAt": locked_at,
        "lockLost": [int(i) for i in lost],
    }
    return bits, report


def _as_words(words) -> np.ndarray:
    w = np.asarray(words)
    if w.ndim == 1:
        w = w[:, None]
    if w.ndim != 2 or w.shape[1] < 1:
        raise ValueError(f"DoP words must be an array of shape [frames, channels], not shape {w.shape}")
    if not np.issubdtype(w.dtype, np.integer):
        raise ValueError(f"DoP words must be integers, not {w.dtype}")
    if w.size and (int(w.min()) < -(1 << 23) or int(w.max()) > 0xFFFFFF):
        raise ValueError("DoP words must be 24-bit values, signed or unsigned")
    return w.astype(np.int64) & 0xFFFFFF
