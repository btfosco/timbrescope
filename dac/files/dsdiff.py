"""DSDIFF files, version 1.5 [DSDIFF 1.5] ([design 4.3, 5.5]): uncompressed DSD only.

Every number is most significant byte first [DSDIFF 1.5 §2.2] and every chunk size is 64 bits, not counting the
chunk's 12-byte head; a chunk of odd length is followed by a pad byte that its size doesn't count [DSDIFF 1.5 §2.3].
What is written:

    'FRM8' (size: the file less 12) form type 'DSD '                                     [DSDIFF 1.5 §3]
        'FVER' 4: 0x01050000 (version 1.5.0.0), the first chunk                           [DSDIFF 1.5 §3.1]
        'PROP' form type 'SND '                                                           [DSDIFF 1.5 §3.2]
            'FS  ' 4: the sample rate in hertz                                            [DSDIFF 1.5 §3.2.1]
            'CHNL' 2 + 4 per channel: the channel count, then 'SLFT', 'SRGT' (one channel: 'C000', one of the
                   context-specific ids)                                                  [DSDIFF 1.5 §3.2.2]
            'CMPR' 19: 'DSD ', then the name "not compressed" after its length in one byte; the pad byte that
                   follows is not in the size (versions up to 0.74.0 wrote 20, and such a file is read too)
                                                                                          [DSDIFF 1.5 §2.3, §3.2.3]
        'DSD ' the sound data: channel bytes interleaved in the order of 'CHNL', the most significant bit the oldest
                                                                                          [DSDIFF 1.5 §3.3]

The reader follows the channel ids: left and right (SLFT/SRGT, or MLFT/MRGT) come back left first whatever order
the file stores them in; a channel named twice is refused. [DSDIFF 1.5 §3.2.2] requires the order SLFT, SRGT, so
reading the other order is leniency, not a reading of the specification. A reader skips chunks it doesn't know
(comments, markers, an ID3 tag, ...), as [DSDIFF 1.5 §2.4] requires. Compressed DSD (DST, [DSDIFF 1.5 §3.4]) is
neither written nor read.
"""
import os
import struct
from typing import Tuple

import numpy as np

from dac.files.dop import FileBits, bit_pieces, check_rate

VERSION = 0x01050000
PIECE_SAMPLES = 1 << 22             # samples of each channel packed at a time, whole bytes (the program's own)
_IDS = {1: [b"C000"], 2: [b"SLFT", b"SRGT"]}
_CMPR_NAME = b"not compressed"


def _chunk(ck_id: bytes, payload: bytes) -> bytes:
    return ck_id + struct.pack(">Q", len(payload)) + payload + (b"\0" if len(payload) & 1 else b"")


def _counted(text: bytes) -> bytes:
    return bytes([len(text)]) + text


def write_dsdiff(path, bits: np.ndarray, rate: int) -> int:
    """Write 1-bit DSD [n, channels] (one or two channels, n a multiple of 8: whole channel bytes,
    [DSDIFF 1.5 §3.3]) as a DSDIFF file; returns its size. The bits may be a list of such arrays that follow one another
    (a header and its signal). Written PIECE_SAMPLES at a time."""
    n, ch, pieces = bit_pieces(bits, PIECE_SAMPLES)
    rate = check_rate(rate, "the DSD")
    if n % 8:
        raise ValueError(f"DSDIFF holds whole bytes of each channel: {n} bits per channel isn't a multiple of 8")
    sound = n // 8 * ch                                        # its size in bytes
    prop = (b"SND "
            + _chunk(b"FS  ", struct.pack(">I", rate))
            + _chunk(b"CHNL", struct.pack(">H", ch) + b"".join(_IDS[ch]))
            + _chunk(b"CMPR", b"DSD " + _counted(_CMPR_NAME)))
    head = b"DSD " + _chunk(b"FVER", struct.pack(">I", VERSION)) + _chunk(b"PROP", prop)
    tail = b"\0" if sound & 1 else b""
    form = len(head) + 12 + sound + len(tail)
    with open(os.fspath(path), "wb") as fh:
        fh.write(b"FRM8" + struct.pack(">Q", form) + head)
        fh.write(b"DSD " + struct.pack(">Q", sound))
        for b in pieces:
            # [n/8, ch] bytes, most significant bit first, then interleaved byte by byte [DSDIFF 1.5 §3.3].
            fh.write(np.packbits(b.reshape(-1, 8, ch), axis=1, bitorder="big").reshape(-1, ch).tobytes())
        fh.write(tail)
    return 12 + form


def _chunks(data: bytes, start: int, end: int, where: str):
    """(id, payload start, payload end) for each chunk between start and end."""
    pos = start
    while pos < end:
        if pos + 12 > end:
            raise ValueError(f"the DSDIFF file is cut short inside {where}")
        ck_id = data[pos:pos + 4]
        size = struct.unpack(">Q", data[pos + 4:pos + 12])[0]
        if pos + 12 + size > end:
            raise ValueError(f"the DSDIFF file's {ck_id!r} chunk runs past the end of {where}")
        if size & 1 and pos + 13 + size > end:
            # An odd chunk is followed by its pad byte [DSDIFF 1.5 §2.3].
            raise ValueError(f"the DSDIFF file's {ck_id!r} chunk is of odd length and has no pad byte after it")
        yield ck_id, pos + 12, pos + 12 + size
        pos += 12 + size + (size & 1)


def _dst_refusal() -> ValueError:
    return ValueError("the DSDIFF file holds DST-compressed DSD, which isn't read here: only uncompressed DSD is")


def read_dsdiff(path) -> Tuple[np.ndarray, int]:
    """(bits uint8 [n, channels], DSD rate in hertz) from an uncompressed DSDIFF file. A stereo file whose channels
    chunk names left and right comes back left in column 0 whatever its stored order; otherwise the file's order."""
    bits, rate = open_dsdiff(path)
    return np.ascontiguousarray(bits.read()), rate


def open_dsdiff(path) -> Tuple[FileBits, int]:
    """read_dsdiff's, with the bits left as the file holds them (FileBits)."""
    with open(os.fspath(path), "rb") as fh:
        data = fh.read()
    if len(data) < 16 or data[:4] != b"FRM8":
        raise ValueError("not a DSDIFF file: it doesn't start with 'FRM8'")
    form = struct.unpack(">Q", data[4:12])[0]
    if 12 + form > len(data):
        raise ValueError(f"the DSDIFF file is cut short: its header says {12 + form} bytes, the file has {len(data)}")
    if data[12:16] != b"DSD ":
        raise ValueError(f"the DSDIFF file's form type is {data[12:16]!r}, not 'DSD '")
    rate = ids = None
    sound = None
    seen_version = False
    seen = set()
    for k, (ck_id, a, z) in enumerate(_chunks(data, 16, 12 + form, "the form")):
        # FVER is the first chunk; FVER, PROP and the sound data each appear once [DSDIFF 1.5 §3.1-3.3].
        if k == 0 and ck_id != b"FVER":
            raise ValueError(f"the DSDIFF file's first chunk is {ck_id!r}, not the version chunk 'FVER'")
        if ck_id in (b"FVER", b"PROP", b"DSD "):
            if ck_id in seen:
                raise ValueError(f"the DSDIFF file has its {ck_id!r} chunk more than once")
            seen.add(ck_id)
        if ck_id == b"FVER":
            if z - a != 4:
                raise ValueError("the DSDIFF file's version chunk isn't 4 bytes")
            version = struct.unpack(">I", data[a:z])[0]
            if version >> 24 != 1:
                raise ValueError(f"the DSDIFF file is version {version >> 24}; version 1 files are read")
            seen_version = True
        elif ck_id == b"PROP":
            if z - a < 4:
                # The type is the first 4 bytes of the chunk's own data [DSDIFF 1.5 §3.2].
                raise ValueError("the DSDIFF file's property chunk is shorter than its type")
            if data[a:a + 4] != b"SND ":
                raise ValueError(f"the DSDIFF file's property chunk is of type {data[a:a + 4]!r}, not 'SND '")
            rate, ids = _read_prop(data, a + 4, z)
        elif ck_id == b"DST ":
            raise _dst_refusal()
        elif ck_id == b"DSD ":
            if rate is None:
                raise ValueError("the DSDIFF file's sound data comes before its property chunk")
            sound = (a, z)
    if not seen_version:
        raise ValueError("the DSDIFF file has no version chunk")
    if rate is None:
        raise ValueError("the DSDIFF file has no property chunk")
    if sound is None:
        raise ValueError("the DSDIFF file has no DSD sound data")
    ch = len(ids)
    a, z = sound
    if (z - a) % ch:
        raise ValueError(f"the DSDIFF file's sound data ({z - a} bytes) isn't whole frames of {ch} channels")
    by = np.frombuffer(data, dtype=np.uint8, count=z - a, offset=a).reshape(-1, ch)
    return FileBits(by, 8 * by.shape[0], "big", _column_order(ids)), rate


def _column_order(ids) -> list:
    """File columns in the package's order: a stereo file whose 'CHNL' names its sides (SLFT and SRGT, or the
    multi-channel pair MLFT and MRGT [DSDIFF 1.5 §3.2.2]) gives left then right, whatever order the file stores them
    in; any other set of ids keeps the file's order, which is then the only thing that says which channel is which."""
    if len(set(ids)) != len(ids):
        raise ValueError(f"the DSDIFF file's channels chunk names a channel twice: {[i.decode('latin-1') for i in ids]}")
    for pair in ((b"SLFT", b"SRGT"), (b"MLFT", b"MRGT")):
        if set(ids) == set(pair):
            return [ids.index(pair[0]), ids.index(pair[1])]
    return list(range(len(ids)))


def _read_prop(data: bytes, start: int, end: int) -> Tuple[int, list]:
    """(rate, channel ids in file order) from the property chunk."""
    rate = ids = cmpr = None
    seen = set()
    for ck_id, a, z in _chunks(data, start, end, "the property chunk"):
        # Each of these appears only once in the property chunk [DSDIFF 1.5 §3.2.1-3.2.3].
        if ck_id in (b"FS  ", b"CHNL", b"CMPR"):
            if ck_id in seen:
                raise ValueError(f"the DSDIFF file's property chunk has its {ck_id!r} chunk more than once")
            seen.add(ck_id)
        if ck_id == b"FS  ":
            if z - a != 4:
                raise ValueError("the DSDIFF file's sample rate chunk isn't 4 bytes")
            rate = struct.unpack(">I", data[a:z])[0]
        elif ck_id == b"CHNL":
            if z - a < 2:
                raise ValueError("the DSDIFF file's channels chunk is empty")
            ch = struct.unpack(">H", data[a:a + 2])[0]
            if ch < 1 or z - a < 2 + 4 * ch:
                raise ValueError(f"the DSDIFF file's channels chunk says {ch} channels but doesn't name them all")
            # The chunk is the count and one 4-byte id per channel, nothing more [DSDIFF 1.5 §3.2.2].
            if z - a != 2 + 4 * ch:
                raise ValueError(f"the DSDIFF file's channels chunk is {z - a} bytes; {ch} channels take {2 + 4 * ch}")
            ids = [data[a + 2 + 4 * k:a + 6 + 4 * k] for k in range(ch)]
        elif ck_id == b"CMPR":
            # The type, a count, then that many bytes of name, all inside the chunk [DSDIFF 1.5 §3.2.3].
            if z - a < 5 or z - a < 5 + data[a + 4]:
                raise ValueError("the DSDIFF file's compression type chunk is shorter than its type and name")
            cmpr = data[a:a + 4]
    if rate is None or rate == 0:
        raise ValueError("the DSDIFF file has no sample rate")
    if ids is None:
        raise ValueError("the DSDIFF file has no channels chunk")
    if cmpr == b"DST ":
        raise _dst_refusal()
    if cmpr != b"DSD ":
        raise ValueError(f"the DSDIFF file's compression type is {cmpr!r}; only 'DSD ' (not compressed) is read")
    return rate, ids
