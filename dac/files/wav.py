"""WAVE files of integer PCM codes, 16 and 24 bit [design 4.3].

The program's own reader (`qa403.signals.read_wav`) gives fractions of full scale as floats; a DAC's test file must
come back as the exact codes that went in, so this one works in integers throughout. Codes are in units of the file's
word length: a 16-bit file holds -32768 to 32767.

Written: RIFF/WAVE, little-endian, format 1 (integer PCM), one 'fmt ' chunk of 16 bytes and one 'data' chunk.
Read: format 1, or WAVE_FORMAT_EXTENSIBLE whose sub-format is integer PCM with every bit of the container valid;
one 'fmt ' chunk only; other chunks are skipped. The chunks must fill the RIFF chunk exactly, each odd one followed by
its pad byte.

The layout is the RIFF WAVE format's, with the WAVE_FORMAT_EXTENSIBLE header for reading. No definition of either is
among the program's sources, so the fields here are not cited to a clause: the tests check the round trip, bit for
bit.
"""
import os
import struct
from typing import Tuple

import numpy as np

FORMATS = (16, 24)
WAVE_FORMAT_PCM = 1
WAVE_FORMAT_EXTENSIBLE = 0xFFFE
# KSDATAFORMAT_SUBTYPE_PCM after its first two bytes (which repeat the format code).
_PCM_GUID_TAIL = bytes.fromhex("000000001000800000aa00389b71")
_MAX_CHANNELS = 8


def _as_codes(codes, bits: int) -> np.ndarray:
    c = np.asarray(codes)
    if c.ndim == 1:
        c = c[:, None]
    if c.ndim != 2 or not (1 <= c.shape[1] <= _MAX_CHANNELS):
        raise ValueError(f"PCM codes must be an array of shape [samples, channels] with 1 to {_MAX_CHANNELS} channels, "
                         f"not shape {c.shape}")
    if not np.issubdtype(c.dtype, np.integer):
        raise ValueError(f"PCM codes must be integers, not {c.dtype}")
    lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    if c.size and (int(c.min()) < lo or int(c.max()) > hi):
        raise ValueError(f"PCM codes run from {int(c.min())} to {int(c.max())}; a {bits}-bit file holds {lo} to {hi}")
    return c.astype(np.int32, copy=False)


def write_wav(path, codes: np.ndarray, rate: int, bits: int) -> int:
    """Write integer codes [n, channels] as a 16 or 24-bit PCM WAVE file; returns the file's size in bytes."""
    if bits not in FORMATS:
        raise ValueError(f"WAV files are written at 16 or 24 bits, not {bits!r}")
    try:
        ok = not isinstance(rate, bool) and int(rate) == rate and 0 < int(rate) < 2 ** 32
    except (TypeError, ValueError, OverflowError):      # not a number, or infinite or NaN
        ok = False
    if not ok:
        raise ValueError(f"the sample rate must be a positive whole number of hertz, not {rate!r}")
    rate = int(rate)
    c = _as_codes(codes, bits)
    n, ch = c.shape
    width = bits // 8
    if rate * ch * width >= 2 ** 32:
        # The header's byte rate, like its sample rate, is a 32-bit field.
        raise ValueError(f"a sample rate of {rate} Hz with {ch} channels of {bits} bits is {rate * ch * width} bytes "
                         "a second, more than a WAV file's header can hold (2^32 - 1)")
    if width == 2:
        body = c.astype("<i2").tobytes()
    else:
        # Two's complement in the low three bytes of each little-endian 32-bit word.
        # In sample order whatever the caller's memory layout: the byte view needs a contiguous channel axis.
        u = np.ascontiguousarray((c.astype(np.int64) & 0xFFFFFF).astype("<u4"))
        body = u.view(np.uint8).reshape(n, ch, 4)[:, :, :3].tobytes()
    size = len(body)
    if 36 + size + (size & 1) >= 2 ** 32:
        raise ValueError("the signal is too long for one WAV file (over 4 GiB)")
    block = ch * width
    fmt = struct.pack("<HHIIHH", WAVE_FORMAT_PCM, ch, rate, rate * block, block, bits)
    pad = b"\0" if size & 1 else b""
    head = (b"RIFF" + struct.pack("<I", 4 + 8 + len(fmt) + 8 + size + len(pad)) + b"WAVE"
            + b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", size))
    with open(os.fspath(path), "wb") as fh:
        fh.write(head)
        fh.write(body)
        fh.write(pad)
    return len(head) + size + len(pad)


def read_wav(path) -> Tuple[np.ndarray, int, int]:
    """(int32 codes [n, channels], sample rate, bits) from a 16 or 24-bit integer PCM WAVE file."""
    with open(os.fspath(path), "rb") as fh:
        data = fh.read()
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("not a WAVE file: it doesn't start with RIFF ... WAVE")
    riff_end = 8 + struct.unpack("<I", data[4:8])[0]
    if riff_end > len(data):
        raise ValueError(f"the WAVE file is cut short: its header says {riff_end} bytes, the file has {len(data)}")
    pos, fmt, body = 12, None, None
    # The chunks must fill the RIFF chunk exactly: each whole, an odd one followed by its pad byte.
    while pos < riff_end:
        if pos + 8 > riff_end:
            raise ValueError("the WAVE file ends inside a chunk's header")
        tag, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        end = pos + 8 + size
        if end > riff_end:
            raise ValueError(f"the WAVE file's {tag!r} chunk runs past the end of the file")
        if size & 1 and end + 1 > riff_end:
            raise ValueError(f"the WAVE file's {tag!r} chunk is of odd length and has no pad byte after it")
        if tag == b"fmt ":
            if fmt is not None:
                raise ValueError("the WAVE file has two fmt chunks")
            fmt = _parse_fmt(data[pos + 8:end])
        elif tag == b"data":
            if body is not None:
                raise ValueError("the WAVE file has two data chunks")
            body = data[pos + 8:end]
        pos = end + (size & 1)
    if fmt is None:
        raise ValueError("the WAVE file has no fmt chunk")
    if body is None:
        raise ValueError("the WAVE file has no data chunk")
    ch, rate, bits = fmt
    width = bits // 8
    if len(body) % (ch * width):
        raise ValueError(f"the WAVE file's data ({len(body)} bytes) isn't a whole number of {ch}-channel {bits}-bit frames")
    n = len(body) // (ch * width)
    if width == 2:
        codes = np.frombuffer(body, dtype="<i2").astype(np.int32).reshape(n, ch)
    else:
        b = np.frombuffer(body, dtype=np.uint8).reshape(n * ch, 3).astype(np.int32)
        u = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        codes = ((u ^ 0x800000) - 0x800000).reshape(n, ch)
    return codes, rate, bits


def _parse_fmt(f: bytes) -> Tuple[int, int, int]:
    if len(f) < 16:
        raise ValueError(f"the WAVE file's fmt chunk is {len(f)} bytes, too short")
    code, ch, rate, _, block, bits = struct.unpack("<HHIIHH", f[:16])
    if code == WAVE_FORMAT_EXTENSIBLE:
        # The extension's length (the 2 bytes after the first 16) covers at least its 22 bytes of fields and fits.
        if len(f) < 40:
            raise ValueError("the WAVE file says it is extensible but its fmt chunk is too short to say what it holds")
        cb = struct.unpack("<H", f[16:18])[0]
        if cb < 22 or 18 + cb > len(f):
            raise ValueError(f"the WAVE file's extensible fmt chunk gives its extension as {cb} bytes; "
                             f"it must be 22 or more and fit the chunk's {len(f) - 18}")
        valid, _mask = struct.unpack("<HI", f[18:24])
        sub = f[24:40]
        if struct.unpack("<H", sub[:2])[0] != WAVE_FORMAT_PCM or sub[2:] != _PCM_GUID_TAIL:
            raise ValueError("the WAVE file holds something other than integer PCM; only integer PCM is read here")
        if valid not in (0, bits):
            raise ValueError(f"the WAVE file holds {valid}-bit samples in {bits}-bit words; "
                             "only files whose every bit is valid are read here")
    elif code != WAVE_FORMAT_PCM:
        raise ValueError(f"the WAVE file's format is {code:#06x}; only integer PCM (format 1) is read here")
    if bits not in FORMATS:
        raise ValueError(f"the WAVE file is {bits}-bit; 16 and 24-bit files are read here")
    if not (1 <= ch <= _MAX_CHANNELS):
        raise ValueError(f"the WAVE file has {ch} channels; 1 to {_MAX_CHANNELS} are read")
    if block != ch * bits // 8:
        raise ValueError(f"the WAVE file's block alignment ({block}) doesn't match {ch} channels of {bits} bits")
    if rate == 0:
        raise ValueError("the WAVE file's sample rate is zero")
    return ch, rate, bits
