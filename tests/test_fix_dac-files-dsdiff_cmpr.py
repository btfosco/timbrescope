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
