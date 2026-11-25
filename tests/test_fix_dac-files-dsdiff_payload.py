"""The DSDIFF reader reads each fixed field from inside its own chunk: the property chunk's type [DSDIFF 1.5 §3.2],
the channel count and ids, exactly 2 + 4 per channel bytes [DSDIFF 1.5 §3.2.2], and the compression type with its
counted name [DSDIFF 1.5 §3.2.3]. A field that would run into the next chunk is refused, not borrowed from it."""
import struct

import pytest

from dac.files import dsdiff

_C = dsdiff._chunk
_FVER = _C(b"FVER", struct.pack(">I", dsdiff.VERSION))
_SOUND = _C(b"DSD ", bytes([0x80, 0x7F, 0x55, 0xAA]))
_FS = _C(b"FS  ", struct.pack(">I", 2822400))
_CHNL = _C(b"CHNL", struct.pack(">H", 2) + b"SLFTSRGT")
_CMPR = _C(b"CMPR", b"DSD " + dsdiff._counted(b"not compressed"))


def _form(*chunks):
    body = b"DSD " + b"".join(chunks)
    return b"FRM8" + struct.pack(">Q", len(body)) + body


def _read(tmp_path, raw):
    p = tmp_path / "x.dff"
    p.write_bytes(raw)
    return dsdiff.read_dsdiff(p)


def test_the_well_formed_file_reads(tmp_path):
    bits, rate = _read(tmp_path, _form(_FVER, _C(b"PROP", b"SND " + _FS + _CHNL + _CMPR), _SOUND))
    assert rate == 2822400 and bits.shape == (16, 2)


def test_an_empty_last_compression_chunk_does_not_borrow_the_sound_chunk_id(tmp_path):
    # The empty CMPR ends the property chunk; the next four bytes are the sound chunk's id 'DSD '.
    prop = _C(b"PROP", b"SND " + _FS + _CHNL + _C(b"CMPR", b""))
    with pytest.raises(ValueError, match="compression type chunk"):
        _read(tmp_path, _form(_FVER, prop, _SOUND))


def test_a_compression_chunk_without_its_count_is_refused(tmp_path):
    prop = _C(b"PROP", b"SND " + _FS + _CHNL + _C(b"CMPR", b"DSD "))
    with pytest.raises(ValueError, match="compression type chunk"):
        _read(tmp_path, _form(_FVER, prop, _SOUND))


def test_a_compression_name_count_past_its_chunk_is_refused(tmp_path):
    cmpr = _C(b"CMPR", b"DSD " + bytes([200]) + b"not compressed" + b"\0")
    prop = _C(b"PROP", b"SND " + _FS + _CHNL + cmpr)
    with pytest.raises(ValueError, match="compression type chunk"):
        _read(tmp_path, _form(_FVER, prop, _SOUND))


def test_a_property_chunk_shorter_than_its_type_is_refused_as_such(tmp_path):
    # An empty PROP, then an unknown chunk whose id happens to be 'SND ': the type isn't read from it.
    with pytest.raises(ValueError, match="property chunk is shorter than its type"):
        _read(tmp_path, _form(_FVER, _C(b"PROP", b""), _C(b"SND ", b""), _SOUND))


def test_a_surplus_byte_in_the_channels_chunk_is_refused(tmp_path):
    chnl = _C(b"CHNL", struct.pack(">H", 2) + b"SLFTSRGT" + b"X")
    prop = _C(b"PROP", b"SND " + _FS + chnl + _CMPR)
    with pytest.raises(ValueError, match="channels chunk"):
        _read(tmp_path, _form(_FVER, prop, _SOUND))
