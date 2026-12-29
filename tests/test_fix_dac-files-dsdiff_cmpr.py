"""The compression type chunk of a DSDIFF file is written with the size of its own data [DSDIFF 1.5 §2.3, §3.2.3]: the
type, the count and the 14 letters of the name are 19 bytes, and the pad byte after them is not in the size. Every
other byte of the file is as versions up to 0.74.0 wrote it, and those files are still read."""
import struct

import numpy as np
import pytest

from dac.files import dsdiff

# two channels (0x80 0x55 left, 0x7F 0xAA right) and one (0x80), each file whole, as version 0.74.0 wrote it
V0_74_0 = {
    2: ("46524d38000000000000007a445344204656455200000000000000040105000050524f50000000000000004a534e44204653202000000000"
        "00000004002b110043484e4c000000000000000a0002534c465453524754434d50520000000000000014445344200e6e6f7420636f6d70"
        "72657373656400445344200000000000000004807f55aa"),
    1: ("46524d380000000000000074445344204656455200000000000000040105000050524f500000000000000046534e44204653202000000000"
        "00000004002b110043484e4c0000000000000006000143303030434d50520000000000000014445344200e6e6f7420636f6d7072657373"
        "65640044534420000000000000000180"
        "00"),
}
BYTES = {2: [[0x80, 0x7F], [0x55, 0xAA]], 1: [[0x80]]}


def _bits(channels):
    by = np.array(BYTES[channels], dtype=np.uint8)
    return np.unpackbits(by[:, None, :], axis=1).reshape(-1, channels)


def _written(tmp_path, channels):
    p = tmp_path / f"{channels}.dff"
    size = dsdiff.write_dsdiff(p, _bits(channels), 2822400)
    raw = p.read_bytes()
    assert size == len(raw)
    return raw


@pytest.mark.parametrize("channels", (1, 2))
def test_the_size_leaves_out_the_pad_byte_and_nothing_else_of_the_file_differs(tmp_path, channels):
    raw, old = _written(tmp_path, channels), bytes.fromhex(V0_74_0[channels])
    at = raw.index(b"CMPR")
    assert struct.unpack(">Q", raw[at + 4:at + 12])[0] == 19
    assert raw[at + 12:at + 32] == b"DSD \x0enot compressed" + b"\0"        # the pad byte is there, uncounted
    assert len(raw) == len(old)
    assert [k for k in range(len(old)) if raw[k] != old[k]] == [at + 11], "only the last byte of that size"
    assert old[at + 11] == 20


@pytest.mark.parametrize("channels", (1, 2))
def test_the_reader_takes_the_file_with_either_size(tmp_path, channels):
    for raw in (_written(tmp_path, channels), bytes.fromhex(V0_74_0[channels])):
        p = tmp_path / "x.dff"
        p.write_bytes(raw)
        bits, rate = dsdiff.read_dsdiff(p)
        assert rate == 2822400 and np.array_equal(bits, _bits(channels))


# 'ABSS' [DSDIFF 1.5 §3.2.4]: hours, minutes, seconds and samples, a chunk the reader passes over
ABSS = b"ABSS" + struct.pack(">QHBBI", 8, 1, 2, 3, 4)


def _with_after_cmpr(raw, after, padded=True):
    """The file with the chunks `after` put behind 'CMPR' in its property chunk, the pad byte before them or not."""
    at = raw.index(b"CMPR")
    cmpr = raw[at:at + 12 + 19] + (b"\0" if padded else b"")
    prop = raw.index(b"PROP")
    data = raw[prop + 12:at] + cmpr + after
    data += b"\0" * (len(data) & 1)
    body = raw[12:prop] + b"PROP" + struct.pack(">Q", len(data)) + data + raw[at + 32:]
    return b"FRM8" + struct.pack(">Q", len(body)) + body


def _without_rate(raw):
    """(the file's 'FS  ' chunk, the file without it)."""
    at, prop = raw.index(b"FS  "), raw.index(b"PROP")
    size = struct.unpack(">Q", raw[prop + 4:prop + 12])[0] - 16
    out = raw[12:prop + 4] + struct.pack(">Q", size) + raw[prop + 12:at] + raw[at + 16:]
    return raw[at:at + 16], b"FRM8" + struct.pack(">Q", len(out)) + out


def test_a_chunk_after_the_compression_type_is_found_past_the_uncounted_pad_byte(tmp_path):
    # the sample rate behind 'CMPR': the file reads only if the chunk after the pad byte is found where it starts
    fs, rest = _without_rate(_written(tmp_path, 2))
    p = tmp_path / "x.dff"
    p.write_bytes(rest)
    with pytest.raises(ValueError):
        dsdiff.read_dsdiff(p)
    for after in (fs, ABSS + fs):
        p.write_bytes(_with_after_cmpr(rest, after))
        bits, rate = dsdiff.read_dsdiff(p)
        assert rate == 2822400 and np.array_equal(bits, _bits(2))


@pytest.mark.parametrize("after", (b"", ABSS), ids=("last", "a chunk behind it"))
def test_a_file_without_the_pad_byte_is_refused(tmp_path, after):
    # an odd chunk must be followed by its pad byte [DSDIFF 1.5 §2.3]. Last in the property chunk, its absence is
    # seen; with a chunk behind it the reader steps over that chunk's first byte and finds no chunk that fits there
    raw = _written(tmp_path, 2)
    at, prop = raw.index(b"CMPR"), raw.index(b"PROP")
    if after:
        raw = _with_after_cmpr(raw, after, padded=False)
    else:
        body = (raw[12:prop + 4] + struct.pack(">Q", at + 31 - (prop + 12)) + raw[prop + 12:at + 31] + raw[at + 32:])
        raw = b"FRM8" + struct.pack(">Q", len(body)) + body
    p = tmp_path / "x.dff"
    p.write_bytes(raw)
    said = "runs past the end of the property chunk" if after else "no pad byte after it"
    with pytest.raises(ValueError, match=said):
        dsdiff.read_dsdiff(p)
