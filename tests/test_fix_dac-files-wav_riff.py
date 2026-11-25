"""The WAV reader takes a RIFF WAVE file only when its chunks walk exactly to the end the RIFF header gives: each
chunk whole, an odd one followed by its pad byte, no part of a chunk header left over; one 'fmt ' chunk only; and an
extensible 'fmt ' whose extension length (cbSize) is at least the 22 bytes of the WAVE_FORMAT_EXTENSIBLE fields and
fits in the chunk. Anything else is ValueError."""
import struct

import numpy as np
import pytest

from dac.files import wav

CODES = np.array([[1, -2], [-(1 << 23), (1 << 23) - 1], [3, 4]], dtype=np.int32)
BODY = (CODES.astype(np.int64) & 0xFFFFFF).astype("<u4").view(np.uint8).reshape(3, 2, 4)[:, :, :3].tobytes()
GUID = struct.pack("<H", 1) + bytes.fromhex("000000001000800000aa00389b71")
PCM_FMT = struct.pack("<HHIIHH", 1, 2, 48000, 48000 * 6, 6, 24)


def _ext_fmt(cb=22, extra=b""):
    return struct.pack("<HHIIHHHHI", 0xFFFE, 2, 96000, 96000 * 6, 6, 24, cb, 24, 3) + GUID + extra


def _chunk(tag, payload, pad=True):
    return tag + struct.pack("<I", len(payload)) + payload + (b"\0" if pad and len(payload) & 1 else b"")


def _riff(*chunks, tail=b""):
    inner = b"WAVE" + b"".join(chunks) + tail
    return b"RIFF" + struct.pack("<I", len(inner)) + inner


def _read(tmp_path, raw):
    p = tmp_path / "f.wav"
    p.write_bytes(raw)
    return wav.read_wav(p)


def test_well_formed_files_still_read(tmp_path):
    back, rate, _ = _read(tmp_path, _riff(_chunk(b"fmt ", PCM_FMT), _chunk(b"data", BODY)))
    assert rate == 48000 and np.array_equal(back, CODES)
    back, rate, _ = _read(tmp_path, _riff(_chunk(b"fmt ", _ext_fmt()), _chunk(b"data", BODY)))
    assert rate == 96000 and np.array_equal(back, CODES)
    # An odd unknown chunk last, with its pad byte; a longer extension that fits.
    back, _, _ = _read(tmp_path, _riff(_chunk(b"fmt ", PCM_FMT), _chunk(b"data", BODY), _chunk(b"LIST", b"abc")))
    assert np.array_equal(back, CODES)
    back, _, _ = _read(tmp_path, _riff(_chunk(b"fmt ", _ext_fmt(24, b"\0\0")), _chunk(b"data", BODY)))
    assert np.array_equal(back, CODES)


def test_second_fmt_chunk_refused(tmp_path):
    other = struct.pack("<HHIIHH", 1, 2, 44100, 44100 * 6, 6, 24)
    with pytest.raises(ValueError):
        _read(tmp_path, _riff(_chunk(b"fmt ", PCM_FMT), _chunk(b"fmt ", other), _chunk(b"data", BODY)))


@pytest.mark.parametrize("cb", [0, 21, 23, 0xFFFF])
def test_extensible_length_too_short_or_too_long_refused(tmp_path, cb):
    with pytest.raises(ValueError):
        _read(tmp_path, _riff(_chunk(b"fmt ", _ext_fmt(cb)), _chunk(b"data", BODY)))


def test_odd_last_chunk_without_its_pad_refused(tmp_path):
    with pytest.raises(ValueError):
        _read(tmp_path, _riff(_chunk(b"fmt ", PCM_FMT), _chunk(b"data", BODY), _chunk(b"LIST", b"abc", pad=False)))


@pytest.mark.parametrize("k", range(1, 8))
def test_part_of_a_chunk_header_left_inside_riff_refused(tmp_path, k):
    with pytest.raises(ValueError):
        _read(tmp_path, _riff(_chunk(b"fmt ", PCM_FMT), _chunk(b"data", BODY), tail=b"LIST\0\0\0"[:k]))
