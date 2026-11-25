"""The DSDIFF reader holds a file to the chunk rules of [DSDIFF 1.5 §3.1-3.3]: the version chunk first, one property
chunk before one sound data chunk, each required local property chunk once, and the pad byte after an odd chunk
present [DSDIFF 1.5 §2.3]."""
import struct

import numpy as np
import pytest

from dac.files import dsdiff

_C = dsdiff._chunk


def _prop(rate=2822400, ids=(b"SLFT", b"SRGT"), extra=b""):
    return _C(b"PROP", b"SND " + _C(b"FS  ", struct.pack(">I", rate))
              + _C(b"CHNL", struct.pack(">H", len(ids)) + b"".join(ids))
              + _C(b"CMPR", b"DSD " + dsdiff._counted(b"not compressed")) + extra)


_FVER = _C(b"FVER", struct.pack(">I", dsdiff.VERSION))
_SOUND = _C(b"DSD ", bytes([0x80, 0x7F, 0x55, 0xAA]))


def _form(*chunks):
    body = b"DSD " + b"".join(chunks)
    return b"FRM8" + struct.pack(">Q", len(body)) + body


def _read(tmp_path, raw):
    p = tmp_path / "x.dff"
    p.write_bytes(raw)
    return dsdiff.read_dsdiff(p)


def test_the_built_file_reads(tmp_path):
    bits, rate = _read(tmp_path, _form(_FVER, _prop(), _SOUND))
    assert rate == 2822400 and bits.shape == (16, 2)


@pytest.mark.parametrize("chunks", [
    (_FVER, _FVER, _prop(), _SOUND),                          # version chunk twice
    (_FVER, _prop(), _prop(5644800), _SOUND),                 # property chunk twice
    (_FVER, _prop(), _SOUND, _prop(5644800)),                 # a late property chunk after the sound data
    (_FVER, _prop(), _SOUND, _SOUND),                         # sound data twice
], ids=["fver-twice", "prop-twice", "late-prop", "sound-twice"])
def test_a_required_chunk_twice_is_refused(tmp_path, chunks):
    with pytest.raises(ValueError, match="more than once"):
        _read(tmp_path, _form(*chunks))


@pytest.mark.parametrize("extra", [
    _C(b"FS  ", struct.pack(">I", 5644800)),
    _C(b"CHNL", struct.pack(">H", 1) + b"C000"),
    _C(b"CMPR", b"DSD " + dsdiff._counted(b"not compressed")),
], ids=["fs", "chnl", "cmpr"])
def test_a_required_property_chunk_twice_is_refused(tmp_path, extra):
    with pytest.raises(ValueError, match="more than once"):
        _read(tmp_path, _form(_FVER, _prop(extra=extra), _SOUND))


@pytest.mark.parametrize("chunks", [
    (_prop(), _FVER, _SOUND),
    (_C(b"COMT", b"\0\0"), _FVER, _prop(), _SOUND),
], ids=["after-prop", "after-unknown"])
def test_the_version_chunk_not_first_is_refused(tmp_path, chunks):
    with pytest.raises(ValueError, match="first chunk"):
        _read(tmp_path, _form(*chunks))


def test_a_final_odd_chunk_without_its_pad_is_refused(tmp_path):
    mono = np.random.default_rng(70).integers(0, 2, size=(24, 1), dtype=np.uint8)
    p = tmp_path / "m.dff"
    dsdiff.write_dsdiff(p, mono, 2822400)
    raw = bytearray(p.read_bytes())
    assert raw[-1] == 0                                       # three bytes of sound, then the pad
    del raw[-1]
    raw[4:12] = struct.pack(">Q", len(raw) - 12)
    with pytest.raises(ValueError, match="pad"):
        _read(tmp_path, bytes(raw))
