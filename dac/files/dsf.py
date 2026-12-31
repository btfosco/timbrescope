"""DSF files, version 1.01 [DSF 1.01 §II] ([design 4.3, 5.5]).

Layout, every number least significant byte first [DSF 1.01 §II]:

    offset  'DSD ' chunk, 28 bytes: id, chunk size (28), total file size, pointer to the metadata (0: none)
    28      'fmt ' chunk, 52 bytes: id, chunk size (52), format version (1), format id (0: DSD raw), channel type,
            channel count, sampling frequency in hertz, bits per sample (1), sample count per channel,
            block size per channel (4096), reserved (0)
    80      'data' chunk: id, chunk size (12 + the sample data), the sample data
    92      sample data: 4096 bytes of channel 1, 4096 of channel 2, then the next block of each; within a byte the
            least significant bit is the oldest [DSF 1.01 Annotation 4]; the unused end of the last block is zero
            [DSF 1.01 Annotation 3]; channel 1 is front left, 2 front right [DSF 1.01 Annotation 1]

The silence pattern (the byte 0x69 read most significant bit first, as DSDIFF and DoP hold it) is written here as
bytes of 0x96: the same sequence in time, stored oldest bit lowest. Both are four ones and four zeros a byte
[DSDIFF 1.5 §1.2]; DSF itself defines no silence pattern.

The reader also takes 8 bits per sample, which [DSF 1.01 Annotation 4] stores most significant bit first; the sample
count is in bits either way [DSF 1.01 Annotation 2].

[DSF 1.01 §II] lists the sampling frequencies 2 822 400 and 5 644 800 Hz; the program writes and reads any rate it is
given (the 48 kHz family and DSD256 too), a departure from that list.

No ID3v2 tag is written (the pointer is 0, as [DSF 1.01 §II] asks when there is no metadata); a reader stops at the
end of the data chunk, so a tag after it is skipped.
"""
import os
import struct
from typing import Tuple

import numpy as np

from dac.files.dop import FileBits, bit_pieces, check_rate

BLOCK = 4096
PIECE_BLOCKS = 128                 # blocks of each channel packed at a time (the program's own)
DSD_CHUNK = 28
FMT_CHUNK = 52
DATA_HEAD = 12
# Channel type by channel count for what is written: [DSF 1.01 §II] gives 1 mono, 2 stereo.
_CHANNEL_TYPE = {1: 1, 2: 2}
# Channel count of each channel type, for what is read [DSF 1.01 §II, Annotation 1]: 3 "3 channels", 4 quad,
# 5 "4 channels", 6 "5 channels", 7 5.1.
_TYPE_CHANNELS = {1: 1, 2: 2, 3: 3, 4: 4, 5: 4, 6: 5, 7: 6}


def write_dsf(path, bits: np.ndarray, rate: int) -> int:
    """Write 1-bit DSD [n, channels] (one or two channels, any n) at `rate` hertz as a DSF file; returns its size. The
    bits may be a list of such arrays that follow one another (a header and its signal). Written PIECE_BLOCKS at a
    time."""
    n, ch, pieces = bit_pieces(bits, PIECE_BLOCKS * BLOCK * 8)
    rate = check_rate(rate, "the DSD")
    per_channel = -(-n // 8)                                   # bytes holding n bits
    blocks = -(-per_channel // BLOCK)
    data_size = DATA_HEAD + ch * blocks * BLOCK
    total = DSD_CHUNK + FMT_CHUNK + data_size
    head = (b"DSD " + struct.pack("<QQQ", DSD_CHUNK, total, 0)
            + b"fmt " + struct.pack("<QIIIIIIQII", FMT_CHUNK, 1, 0, _CHANNEL_TYPE[ch], ch, rate, 1, n, BLOCK, 0)
            + b"data" + struct.pack("<Q", data_size))
    assert len(head) == DSD_CHUNK + FMT_CHUNK + DATA_HEAD
    with open(os.fspath(path), "wb") as fh:
        fh.write(head)
        for b in pieces:
            got = np.packbits(b.T, axis=1, bitorder="little")  # the unused high bits of a last partial byte stay zero
            k = -(-got.shape[1] // BLOCK)
            plane = np.zeros((ch, k * BLOCK), dtype=np.uint8)
            plane[:, :got.shape[1]] = got
            fh.write(plane.reshape(ch, k, BLOCK).transpose(1, 0, 2).tobytes())   # block by block, channel by channel
    return total


def read_dsf(path) -> Tuple[np.ndarray, int]:
    """(bits uint8 [n, channels], DSD rate in hertz) from a DSF file of 1 or 8 bits per sample."""
    bits, rate = open_dsf(path)
    return np.ascontiguousarray(bits.read()), rate


def open_dsf(path) -> Tuple[FileBits, int]:
    """read_dsf's, with the bits left as the file holds them (FileBits)."""
    with open(os.fspath(path), "rb") as fh:
        data = fh.read()
    if len(data) < DSD_CHUNK or data[:4] != b"DSD ":
        raise ValueError("not a DSF file: it doesn't start with a 'DSD ' chunk")
    size, total, meta = struct.unpack("<QQQ", data[4:28])
    if size != DSD_CHUNK:
        raise ValueError(f"the DSF file's 'DSD ' chunk says {size} bytes; it is always 28")
    if total > len(data):
        raise ValueError(f"the DSF file is cut short: its header says {total} bytes, the file has {len(data)}")
    pos = DSD_CHUNK
    if data[pos:pos + 4] != b"fmt ":
        raise ValueError("the DSF file has no 'fmt ' chunk after its 'DSD ' chunk")
    if pos + 12 > len(data):
        raise ValueError("the DSF file is cut short in its 'fmt ' chunk")
    fmt_size = struct.unpack("<Q", data[pos + 4:pos + 12])[0]
    if fmt_size < FMT_CHUNK or pos + fmt_size > len(data):
        raise ValueError(f"the DSF file's 'fmt ' chunk is {fmt_size} bytes; it must be at least 52 and inside the file")
    version, fmt_id, ctype, ch, rate, bps, count, block, _ = struct.unpack("<IIIIIIQII", data[pos + 12:pos + FMT_CHUNK])
    if version != 1:
        raise ValueError(f"the DSF file is format version {version}; version 1 is read")
    if fmt_id != 0:
        raise ValueError(f"the DSF file's format id is {fmt_id}; only raw DSD (0) is read")
    if not (1 <= ch <= 6):
        raise ValueError(f"the DSF file says {ch} channels; DSF holds 1 to 6")
    if _TYPE_CHANNELS.get(ctype) != ch:
        raise ValueError(f"the DSF file's channel type {ctype} doesn't match its {ch} channels")
    if rate == 0:
        raise ValueError("the DSF file's sampling frequency is zero")
    if bps not in (1, 8):
        raise ValueError(f"the DSF file has {bps} bits per sample; DSF has 1 or 8")
    if block != BLOCK:
        raise ValueError(f"the DSF file's block size per channel is {block}; it is always 4096")
    pos += fmt_size
    if data[pos:pos + 4] != b"data" or pos + DATA_HEAD > len(data):
        raise ValueError("the DSF file has no 'data' chunk after its 'fmt ' chunk")
    data_size = struct.unpack("<Q", data[pos + 4:pos + 12])[0]
    end = pos + data_size
    if data_size < DATA_HEAD or end > len(data):
        raise ValueError(f"the DSF file's 'data' chunk ({data_size} bytes) runs past the end of the file")
    if end > total:
        raise ValueError(f"the DSF file's header says {total} bytes, but its 'data' chunk ends at byte {end}")
    if meta and meta < end:
        raise ValueError("the DSF file's metadata pointer points inside its sound data")
    if meta and meta >= total:
        raise ValueError(f"the DSF file's metadata pointer ({meta}) is past the end of the file ({total} bytes)")
    body = np.frombuffer(data, dtype=np.uint8, count=data_size - DATA_HEAD, offset=pos + DATA_HEAD)
    if len(body) % (block * ch):
        raise ValueError(f"the DSF file's sound data ({len(body)} bytes) isn't whole blocks of {block} bytes "
                         f"for {ch} channels")
    blocks = len(body) // (block * ch)
    if -(-count // 8) > blocks * block:
        raise ValueError(f"the DSF file says {count} samples per channel but holds only {blocks * block * 8}")
    if -(-count // (8 * block)) != blocks:
        # Only the last block is part filled [DSF 1.01 Annotation 3].
        raise ValueError(f"the DSF file says {count} samples per channel but holds {blocks} blocks per channel")
    return FileBits(body.reshape(blocks, ch, block), int(count), "little" if bps == 1 else "big"), int(rate)
