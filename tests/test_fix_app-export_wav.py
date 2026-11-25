"""The float WAV's container: a RIFF file's sizes are 32-bit, so a recording too long for one is refused before its
samples are packed, with the data still at byte 44 below the limit; and read_wav, the tests' reader of it, reads only
IEEE float data (format tag 3) inside the declared RIFF chunk and the bytes there are (the RIFF WAVE format)."""
import struct

import numpy as np
import pytest

from app import export as XP

PAIRS = XP.notes(run_id="r0001", measurement="thd", title="Level", part="main", rate=48000, volts_at_one=1.0,
                 scale="volts", ranges=[0], ext_db=[0.0, 0.0], label="U-ABCDEFGH")
NAME = "r0001 thd main"
LIST_LEN = len(XP.info_chunk(PAIRS, NAME))
# the most frames a RIFF file can hold beside these notes: 4 (WAVE) + 24 (fmt) + 8 (data's header) + 8 a frame + notes
TOP = (0xFFFFFFFF - 4 - 24 - 8 - LIST_LEN) // 8


def test_the_riff_size_is_checked_at_and_just_above_its_limit():
    assert XP.wav_riff_size(TOP, LIST_LEN) <= 0xFFFFFFFF                 # at the limit: it fits
    with pytest.raises(ValueError, match="too long"):
        XP.wav_riff_size(TOP + 1, LIST_LEN)                              # one frame more: refused
    with pytest.raises(ValueError, match="too long"):
        XP.wav_riff_size(0x20000000, 0)                                  # the data chunk alone past 32 bits


def test_a_recording_too_long_for_riff_is_refused_before_its_samples_are_packed(monkeypatch):
    # zero-stride arrays of TOP + 1 frames: nothing of their size exists, and packing them would take gigabytes
    left = np.broadcast_to(np.float64(0.0), (TOP + 1,))             # float64: asarray(..., float64) copies nothing

    def packed(*a, **k):
        raise AssertionError("the samples were packed before the size was checked")
    monkeypatch.setattr(np, "stack", packed)
    with pytest.raises(ValueError, match="too long"):
        XP.wav_bytes(left, left, 48000, 1.0, PAIRS, NAME)


def test_below_the_limit_the_data_is_still_at_byte_44():
    x = np.linspace(-0.5, 0.5, 9)
    wav = XP.wav_bytes(x, -x, 48000, 1.0, PAIRS, NAME)
    assert wav[36:40] == b"data" and int.from_bytes(wav[40:44], "little") == 9 * 8
    assert np.array_equal(np.frombuffer(wav[44:44 + 72], "<f4").reshape(-1, 2)[:, 0], x.astype("<f4"))
    assert int.from_bytes(wav[4:8], "little") == len(wav) - 8 == XP.wav_riff_size(9, LIST_LEN)
    fs, d, info = XP.read_wav(wav)
    assert fs == 48000 and d.shape == (9, 2) and info["INAM"] == NAME


def _wav(chunks, riff=None):
    body = b"WAVE" + b"".join(cid + struct.pack("<I", n) + data for cid, n, data in chunks)
    return b"RIFF" + struct.pack("<I", len(body) if riff is None else riff) + body


def _fmt(tag):
    return (b"fmt ", 16, struct.pack("<HHIIHH", tag, 2, 48000, 48000 * 8, 8, 32))


def test_read_wav_reads_only_float_data_within_the_riff_and_the_bytes_there():
    two = np.array([[0.25, -0.25], [0.5, -0.5]], "<f4").tobytes()
    fs, d, _ = XP.read_wav(_wav([_fmt(3), (b"data", 16, two)]))         # the well-formed file reads
    assert d.shape == (2, 2) and d[1, 0] == 0.5
    # 32-bit PCM (tag 1): the word 0x3F800000 is 1.0 as a float, but as PCM it is another number
    pcm = struct.pack("<ii", 0x3F800000, 0)
    with pytest.raises(ValueError):
        XP.read_wav(_wav([_fmt(1), (b"data", 8, pcm)]))
    # the RIFF ends before the fmt chunk: what follows is not the file's
    with pytest.raises(ValueError):
        XP.read_wav(_wav([_fmt(3), (b"data", 16, two)], riff=4))
    # a data chunk that says two frames with only one there
    with pytest.raises(ValueError):
        XP.read_wav(_wav([_fmt(3), (b"data", 16, two[:8])]))
