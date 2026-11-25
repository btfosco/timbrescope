"""The DSF reader refuses a header whose fields contradict each other or the file [DSF 1.01 §II, Annotations 1 to 3].

Each case alters one field of a valid stereo file (two 4096-byte blocks per channel would fit 2 * 4096 * 8 bits; the
file written holds one block per channel) and the reader must raise ValueError rather than return samples.
Offsets: total file size 12, metadata pointer 20, channel type 48, channel count 52, sample count 64, block size 72,
'data' chunk size 84.
"""
import struct

import numpy as np
import pytest

from dac.files import dsf


def _good(tmp_path):
    bits = np.random.default_rng(5).integers(0, 2, size=(4000, 2), dtype=np.uint8)
    p = tmp_path / "good.dsf"
    dsf.write_dsf(p, bits, 2822400)
    return bits, bytearray(p.read_bytes())


def _put(raw, offset, fmt, value):
    out = bytearray(raw)
    out[offset:offset + struct.calcsize(fmt)] = struct.pack(fmt, value)
    return bytes(out)


def _refused(tmp_path, raw):
    q = tmp_path / "bad.dsf"
    q.write_bytes(raw)
    with pytest.raises(ValueError):
        dsf.read_dsf(q)


def test_the_unaltered_file_reads(tmp_path):
    bits, raw = _good(tmp_path)
    assert len(raw) == 92 + 2 * 4096
    assert np.array_equal(dsf.read_dsf(tmp_path / "good.dsf")[0], bits)


def test_block_size_other_than_4096_is_refused(tmp_path):
    # [DSF 1.01 §II, Annotation 3]: the block size per channel is fixed at 4096. 2048 divides the data evenly, so
    # without the check the channels come back interleaved wrongly.
    _, raw = _good(tmp_path)
    for block in (2048, 1024, 8192):
        _refused(tmp_path, _put(raw, 72, "<I", block))


def test_channel_type_must_match_channel_count(tmp_path):
    # [DSF 1.01 §II]: channel type 1 mono, 2 stereo, ... 7 5.1; the file is stereo (count 2).
    _, raw = _good(tmp_path)
    for ctype in (0, 1, 3, 8):
        _refused(tmp_path, _put(raw, 48, "<I", ctype))


def test_channel_count_against_type_is_refused(tmp_path):
    # Count 1 with type 2 (stereo): the data still divides into whole blocks for one channel.
    _, raw = _good(tmp_path)
    _refused(tmp_path, _put(raw, 52, "<I", 1))


def test_total_size_shorter_than_the_data_is_refused(tmp_path):
    _, raw = _good(tmp_path)
    _refused(tmp_path, _put(raw, 12, "<Q", 92))
    _refused(tmp_path, _put(raw, 12, "<Q", len(raw) - 1))


def test_metadata_pointer_outside_the_file_is_refused(tmp_path):
    _, raw = _good(tmp_path)
    _refused(tmp_path, _put(raw, 20, "<Q", len(raw)))
    _refused(tmp_path, _put(raw, 20, "<Q", len(raw) + 100))


def test_data_beyond_the_sample_count_by_whole_blocks_is_refused(tmp_path):
    # The sample count says one block per channel would do, the data holds two [DSF 1.01 Annotations 2, 3].
    _, raw = _good(tmp_path)
    extra = bytes(2 * 4096)
    longer = bytearray(raw) + extra
    longer[12:20] = struct.pack("<Q", len(longer))
    longer[84:92] = struct.pack("<Q", 12 + 4 * 4096)
    _refused(tmp_path, bytes(longer))
