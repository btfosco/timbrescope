"""WAV of integer codes, DSF, DSDIFF, DoP and the silence pattern
[design 4.3, 4.4, 5.5; design T16, its packing and bit order]. The known pattern's bytes are worked out by hand in the
comments beside each assertion.

Where the expected bytes come from: DoP's markers 0x05 and 0xFA alternating, the same in every channel, over 16 DSD
bits with the oldest in the top bit [DoP 1.1 §2]; its carrier at the DSD rate over 16, 176.4 kHz for DSD64 and
352.8 kHz for 128 times [DoP 1.1 §2, §3, solution 1] (the program applies the same rule to every DSD rate); lock
after 32 consecutive marked frames and lost on one missing marker [DoP 1.1 §4]. DSF's layout, little-endian numbers,
4096-byte blocks per channel padded with zeros, and the oldest bit lowest when bits per sample is 1, highest when 8
[DSF 1.01 §II, Annotations 3 and 4]. DSDIFF's chunks, big-endian numbers and pad bytes [DSDIFF 1.5 §2.2, §2.3],
version 0x01050000 [§3.1], SLFT and SRGT [§3.2.2], 'DSD ' "not compressed" [§3.2.3], bytes with the oldest bit
highest interleaved in the CHNL order [§3.3; §1.2]. Silence: a silence pattern as [DSDIFF 1.5 §1.2] defines it (every
byte the same, four ones and four zeros); 0x69 is the program's choice of such a byte. WAV: the RIFF WAVE format and
WAVE_FORMAT_EXTENSIBLE.
"""
import re
import struct
from pathlib import Path

import numpy as np
import pytest

from dac.files import dop, dsdiff, dsf, wav

# The known pattern: left 1,0,0,0,0,0,0,0 then 0,1,0,1,0,1,0,1; right its complement. Chosen here so that each bit
# order (oldest bit highest or lowest) gives different bytes [design T16].
LEFT = [1, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 1, 0, 1, 0, 1]
PATTERN = np.array([LEFT, [1 - x for x in LEFT]], dtype=np.uint8).T          # [16, 2]


def _random_bits(n, seed, ch=2):
    return np.random.default_rng(seed).integers(0, 2, size=(n, ch), dtype=np.uint8)


# ---- DoP

def test_dop_pack_unpack_round_trip_several_lengths():
    for i, n in enumerate((16, 32 * 16, 4096, 16 * 1001)):
        bits = _random_bits(n, seed=i)
        words = dop.pack(bits)
        assert words.shape == (n // 16, 2) and words.dtype == np.int32
        back, rep = dop.unpack(words)
        assert np.array_equal(back, bits)
        assert rep["breaks"] == [] and rep["markerOk"] == 1.0
        assert rep["locked"] == (n // 16 >= 32)


def test_dop_markers_alternate_unbroken_and_match_across_channels():
    words = dop.pack(_random_bits(16 * 500, seed=7))
    u = words.astype(np.int64) & 0xFFFFFF
    mk = u >> 16
    assert np.array_equal(mk[:, 0], mk[:, 1])
    assert np.all(mk[0::2, 0] == 0x05) and np.all(mk[1::2, 0] == 0xFA)
    # Signed 24-bit codes: a 0xFA word is negative, a 0x05 word positive, all within 24 bits.
    assert np.all(words[1::2] < 0) and np.all(words[0::2] >= 0)
    assert words.min() >= -(1 << 23) and words.max() < (1 << 23)
    # Starting on the other marker, and continuing a block with next_start.
    w2 = dop.pack(_random_bits(16 * 3, seed=8), start_marker=1)
    assert [int(x) for x in (w2[:, 0].astype(np.int64) & 0xFFFFFF) >> 16] == [0xFA, 0x05, 0xFA]
    assert dop.pack(_random_bits(16, 9), start_marker=0xFA)[0, 0] < 0
    nxt = dop.next_start(0, len(words))
    both = np.concatenate([words, dop.pack(_random_bits(16 * 40, seed=10), start_marker=nxt)])
    assert dop.unpack(both)[1]["breaks"] == []


def test_dop_one_corrupted_marker_breaks_lock_until_32_good_frames():
    # [DoP 1.1 §4]: into DSD mode after 32 consecutive marked frames, out of it on one missing marker
    words = dop.pack(_random_bits(16 * 200, seed=3)).copy()
    k = 100
    words[k, 1] = (words[k, 1] & 0xFFFF) | (0x12 << 16)        # one channel's marker spoiled
    lock = dop.lock_states(words)
    assert not lock[:31].any() and lock[31:k].all()            # locks on the 32nd marked frame
    assert not lock[k:k + 32].any()                             # out at the spoiled frame and for 31 good ones after
    assert lock[k + 32:].all()                                  # back after 32 good frames
    bits, rep = dop.unpack(words)
    assert rep["breaks"] == [k] and rep["lockLost"] == [k]
    assert rep["lockedAt"] == k + 32 and rep["locked"] is False
    # Relocked by the end: the receiver's state at the end is reported apart from "never dropped".
    assert rep["lockedAtEnd"] is True
    assert rep["markerOk"] == pytest.approx(199 / 200, abs=1e-12)
    # A break too late to relock: neither.
    words[195, 0] = 0
    rep = dop.unpack(words)[1]
    assert rep["locked"] is False and rep["lockedAtEnd"] is False and rep["lockedAt"] is None
    # Unbroken: both.
    rep = dop.unpack(dop.pack(_random_bits(16 * 40, seed=6)))[1]
    assert rep["locked"] is True and rep["lockedAtEnd"] is True and rep["lockedAt"] == 31


def test_dop_repeated_marker_is_a_break_and_pcm_never_locks():
    words = dop.pack(_random_bits(16 * 100, seed=4)).copy()
    words[50] = words[49]                                       # the same marker twice running: alternation broken
    rep = dop.unpack(words)[1]
    assert rep["breaks"] == [50] and rep["lockLost"] == [50]
    pcm = np.random.default_rng(5).integers(-(1 << 20), 1 << 20, size=(300, 2))
    rep = dop.unpack(pcm)[1]
    assert rep["locked"] is False and rep["lockedAt"] is None and rep["markerOk"] < 0.1


def test_dop_known_pattern_first_word():
    words = dop.pack(PATTERN)
    # Bit 15 the oldest: left 1000 0000 0101 0101 = 0x8055, right 0111 1111 1010 1010 = 0x7FAA; marker 0x05.
    assert int(words[0, 0]) & 0xFFFF == 0x8055 and int(words[0, 1]) & 0xFFFF == 0x7FAA
    assert int(words[0, 0]) == 0x058055 and int(words[0, 1]) == 0x057FAA
    assert np.array_equal(dop.unpack(words)[0], PATTERN)
    # Unsigned words unpack the same as signed ones.
    assert np.array_equal(dop.unpack(words.astype(np.int64) & 0xFFFFFF)[0], PATTERN)


def test_dop_refuses_bad_input_and_carrier_rate():
    with pytest.raises(ValueError):
        dop.pack(_random_bits(17, 1))                           # not a multiple of 16
    with pytest.raises(ValueError):
        dop.pack(np.full((16, 2), 2, dtype=np.uint8))           # not bits
    with pytest.raises(ValueError):
        dop.pack(_random_bits(16, 1), start_marker=3)
    with pytest.raises(ValueError):
        dop.unpack(np.array([[1 << 24, 0]]))                    # wider than 24 bits
    # the DSD rate over 16 [DoP 1.1 §2, §3]; 11.2896 MHz and the 48 kHz family by the same rule, the program's extension
    assert dop.carrier_rate(2822400) == 176400
    assert dop.carrier_rate(5644800) == 352800
    assert dop.carrier_rate(11289600) == 705600
    assert dop.carrier_rate(3072000) == 192000
    with pytest.raises(ValueError):
        dop.carrier_rate(2822401)


def test_silence_pattern_bytes_are_0x69():
    s = dop.silence_bits(800)
    assert s.shape == (800, 2) and s.dtype == np.uint8
    # most significant bit the oldest, as DSDIFF and DoP store it [DSDIFF 1.5 §3.3; DoP 1.1 §2]; a silence pattern as
    # [DSDIFF 1.5 §1.2] defines it (every byte the same, four ones and four zeros); 0x69 is the program's choice of one
    by = np.packbits(s, axis=0, bitorder="big")
    assert np.all(by == 0x69) and dop.SILENCE_BYTE == 0x69
    assert np.all(s.reshape(100, 8, 2).sum(axis=1) == 4)        # four ones and four zeros in every byte
    w = dop.pack(dop.silence_bits(32, channels=2))
    assert np.all((w & 0xFFFF) == 0x6969)
    assert dop.silence_bits(5, channels=1).ravel().tolist() == [0, 1, 1, 0, 1]


# ---- DSF

def test_dsf_known_pattern_bytes_and_round_trip(tmp_path):
    p = tmp_path / "k.dsf"
    size = dsf.write_dsf(p, PATTERN, 2822400)
    raw = p.read_bytes()
    assert size == len(raw) == 28 + 52 + 12 + 2 * 4096
    # Least significant bit the oldest: left 1,0,0,0,0,0,0,0 -> 0x01; 0,1,0,1,0,1,0,1 -> 0xAA. Right 0xFE, 0x55.
    assert raw[92] == 0x01 and raw[93] == 0xAA
    assert raw[92 + 4096] == 0xFE and raw[92 + 4097] == 0x55
    assert raw[94:92 + 4096] == bytes(4096 - 2)                 # rest of the left block zero
    bits, rate = dsf.read_dsf(p)
    assert rate == 2822400 and np.array_equal(bits, PATTERN)


def test_dsf_header_fields(tmp_path):
    p = tmp_path / "h.dsf"
    n = 12345
    dsf.write_dsf(p, _random_bits(n, 11), 5644800)
    raw = p.read_bytes()
    assert raw[:4] == b"DSD " and struct.unpack("<QQQ", raw[4:28]) == (28, len(raw), 0)
    assert raw[28:32] == b"fmt "
    fields = struct.unpack("<QIIIIIIQII", raw[32:80])
    assert fields == (52, 1, 0, 2, 2, 5644800, 1, n, 4096, 0)
    assert raw[80:84] == b"data" and struct.unpack("<Q", raw[84:92])[0] == len(raw) - 80


def test_dsf_last_block_zero_padded_and_sample_count(tmp_path):
    n = 8 * 5000 + 3                                             # 5001 bytes a channel: two blocks, the last mostly unused
    bits = np.ones((n, 2), dtype=np.uint8)
    p = tmp_path / "pad.dsf"
    dsf.write_dsf(p, bits, 2822400)
    raw = p.read_bytes()
    assert struct.unpack("<Q", raw[64:72])[0] == n               # sample count per channel
    data = np.frombuffer(raw[92:], dtype=np.uint8).reshape(2, 2, 4096)   # [block, channel, byte]
    assert len(raw) == 92 + 2 * 2 * 4096
    for c in range(2):
        last = data[1, c]
        assert np.all(last[:5000 - 4096] == 0xFF)
        assert last[5000 - 4096] == 0x07                         # three ones, oldest in bit 0, the rest zero
        assert np.all(last[5001 - 4096:] == 0)
    back, _ = dsf.read_dsf(p)
    assert back.shape == (n, 2) and np.array_equal(back, bits)


def test_dsf_round_trip_random_and_mono(tmp_path):
    for i, n in enumerate((1, 8, 4096 * 8, 4096 * 8 + 9, 70001)):
        bits = _random_bits(n, 20 + i)
        dsf.write_dsf(tmp_path / "r.dsf", bits, 2822400)
        back, rate = dsf.read_dsf(tmp_path / "r.dsf")
        assert np.array_equal(back, bits) and rate == 2822400
    mono = _random_bits(1000, 30, ch=1)
    dsf.write_dsf(tmp_path / "m.dsf", mono[:, 0], 2822400)
    assert np.array_equal(dsf.read_dsf(tmp_path / "m.dsf")[0], mono)


def test_dsf_reader_8_bits_per_sample_is_most_significant_bit_first(tmp_path):
    # [DSF 1.01 Annotation 4] allows 8 bits per sample, stored most significant bit first. Built by hand: the 1-bit
    # header with the bits-per-sample field (offset 60) set to 8 and each channel's bytes in MSB-first order.
    dsf.write_dsf(tmp_path / "one.dsf", PATTERN, 2822400)
    head = bytearray((tmp_path / "one.dsf").read_bytes()[:92])
    assert struct.unpack("<I", head[60:64])[0] == 1
    head[60:64] = struct.pack("<I", 8)
    left = bytes([0x80, 0x55]) + bytes(4094)                   # 1000 0000, 0101 0101 read from the top bit down
    right = bytes([0x7F, 0xAA]) + bytes(4094)
    p = tmp_path / "eight.dsf"
    p.write_bytes(bytes(head) + left + right)
    bits, rate = dsf.read_dsf(p)
    assert rate == 2822400 and np.array_equal(bits, PATTERN)
    # The same bytes declared 1 bit per sample read as the bit-reversed sequence, so the field decides the order.
    head[60:64] = struct.pack("<I", 1)
    p.write_bytes(bytes(head) + left + right)
    assert not np.array_equal(dsf.read_dsf(p)[0], PATTERN)


def test_dsf_silence_pattern_is_stored_as_0x96(tmp_path):
    # The pattern's time order (0,1,1,0,1,0,0,1, the byte 0x69 read MSB first) stored LSB first is 0x96. Pinned so
    # that a change to either bit order is a visible decision.
    dsf.write_dsf(tmp_path / "s.dsf", dop.silence_bits(8 * 4096), 2822400)
    raw = (tmp_path / "s.dsf").read_bytes()
    assert set(raw[92:]) == {0x96}
    dsdiff.write_dsdiff(tmp_path / "s.dff", dop.silence_bits(64), 2822400)
    assert set((tmp_path / "s.dff").read_bytes()[-16:]) == {0x69}


def test_dsf_reader_skips_an_id3_tag_and_refuses_malformed(tmp_path):
    p = tmp_path / "t.dsf"
    bits = _random_bits(4000, 40)
    dsf.write_dsf(p, bits, 2822400)
    raw = bytearray(p.read_bytes())
    tag = b"ID3\x04\x00\x00\x00\x00\x00\x0a" + bytes(10)
    meta = len(raw)
    raw += tag
    raw[12:28] = struct.pack("<QQ", len(raw), meta)
    q = tmp_path / "tagged.dsf"
    q.write_bytes(bytes(raw))
    assert np.array_equal(dsf.read_dsf(q)[0], bits)
    good = p.read_bytes()
    for bad in (good[:2000],                                     # cut short
                b"RIFF" + good[4:],                              # not DSF
                good[:44] + struct.pack("<I", 1) + good[48:],     # format id 1 (not raw DSD)
                good[:40] + struct.pack("<I", 2) + good[44:]):   # format version 2
        q.write_bytes(bad)
        with pytest.raises(ValueError):
            dsf.read_dsf(q)
    with pytest.raises(ValueError):
        dsf.write_dsf(p, _random_bits(16, 1, ch=3), 2822400)
    with pytest.raises(ValueError):
        dsf.write_dsf(p, _random_bits(16, 1), 0)


# ---- DSDIFF

def _walk(raw, start, end):
    """[(id, size, offset)] of the chunks between start and end, with the pad rule [DSDIFF 1.5 §2.3]."""
    out, pos = [], start
    while pos < end:
        size = struct.unpack(">Q", raw[pos + 4:pos + 12])[0]
        out.append((raw[pos:pos + 4], size, pos))
        pos += 12 + size + (size & 1)
    assert pos == end
    return out


def test_dsdiff_known_pattern_bytes_and_round_trip(tmp_path):
    p = tmp_path / "k.dff"
    size = dsdiff.write_dsdiff(p, PATTERN, 2822400)
    raw = p.read_bytes()
    assert size == len(raw)
    # FRM8 head and form type 16, FVER 16, PROP 12 + 74 (SND , FS 16, CHNL 22, CMPR 32), 'DSD ' head 12: data at 130.
    assert raw[118:122] == b"DSD " and struct.unpack(">Q", raw[122:130])[0] == 4
    # Most significant bit the oldest, bytes interleaved L, R: 0x80, 0x7F, then 0x55, 0xAA.
    assert raw[130:134] == bytes([0x80, 0x7F, 0x55, 0xAA])
    bits, rate = dsdiff.read_dsdiff(p)
    assert rate == 2822400 and np.array_equal(bits, PATTERN)


def test_dsdiff_chunk_sizes_add_up_and_header_fields(tmp_path):
    p = tmp_path / "s.dff"
    dsdiff.write_dsdiff(p, _random_bits(8 * 777, 50), 5644800)
    raw = p.read_bytes()
    assert raw[:4] == b"FRM8" and struct.unpack(">Q", raw[4:12])[0] == len(raw) - 12 and raw[12:16] == b"DSD "
    top = _walk(raw, 16, len(raw))
    assert [c[0] for c in top] == [b"FVER", b"PROP", b"DSD "]
    fver, prop, snd = top
    assert fver[1] == 4 and struct.unpack(">I", raw[fver[2] + 12:fver[2] + 16])[0] == 0x01050000
    assert snd[1] == 777 * 2
    assert raw[prop[2] + 12:prop[2] + 16] == b"SND "
    inner = _walk(raw, prop[2] + 16, prop[2] + 12 + prop[1])
    assert [c[0] for c in inner] == [b"FS  ", b"CHNL", b"CMPR"]
    fs, chnl, cmpr = inner
    assert struct.unpack(">I", raw[fs[2] + 12:fs[2] + 16])[0] == 5644800
    assert raw[chnl[2] + 12:chnl[2] + 12 + chnl[1]] == b"\x00\x02SLFTSRGT"
    # [DSDIFF 1.5 §2.3, §3.2.3]: 'DSD ', then the name as a count and its text, 19 bytes; the pad byte after them is
    # not counted in the chunk's size
    assert raw[cmpr[2] + 12:cmpr[2] + 12 + cmpr[1]] == b"DSD \x0enot compressed"
    assert raw[cmpr[2] + 31:cmpr[2] + 32] == b"\x00"
    assert 12 + fver[1] + 12 + prop[1] + 12 + snd[1] + 4 == struct.unpack(">Q", raw[4:12])[0]


def test_dsdiff_round_trip_random_mono_and_skips_unknown_chunks(tmp_path):
    for i, n in enumerate((8, 4096, 8 * 1001)):
        bits = _random_bits(n, 60 + i)
        dsdiff.write_dsdiff(tmp_path / "r.dff", bits, 2822400)
        assert np.array_equal(dsdiff.read_dsdiff(tmp_path / "r.dff")[0], bits)
    mono = _random_bits(8 * 3, 70, ch=1)                         # three bytes: an odd chunk, padded
    size = dsdiff.write_dsdiff(tmp_path / "m.dff", mono, 2822400)
    raw = (tmp_path / "m.dff").read_bytes()
    assert size == len(raw) and len(raw) % 2 == 0
    assert np.array_equal(dsdiff.read_dsdiff(tmp_path / "m.dff")[0], mono)
    # A comment chunk of odd length after the sound data is skipped.
    bits = _random_bits(64, 71)
    dsdiff.write_dsdiff(tmp_path / "c.dff", bits, 2822400)
    raw = bytearray((tmp_path / "c.dff").read_bytes())
    raw += b"COMT" + struct.pack(">Q", 3) + b"abc\x00"
    raw[4:12] = struct.pack(">Q", len(raw) - 12)
    (tmp_path / "c.dff").write_bytes(bytes(raw))
    assert np.array_equal(dsdiff.read_dsdiff(tmp_path / "c.dff")[0], bits)


def test_dsdiff_reader_puts_left_first_whatever_the_channel_order(tmp_path):
    # A file whose CHNL lists SRGT then SLFT, with the bytes interleaved in that order: right 0x7F, left 0x80.
    # [DSDIFF 1.5 §3.2.2] asks for SLFT first; the reader taking the reverse too is the program's choice.
    p = tmp_path / "k.dff"
    dsdiff.write_dsdiff(p, PATTERN, 2822400)
    raw = bytearray(p.read_bytes())
    i = raw.index(b"\x00\x02SLFTSRGT")
    raw[i:i + 10] = b"\x00\x02SRGTSLFT"
    assert raw[130:134] == bytes([0x80, 0x7F, 0x55, 0xAA])
    raw[130:134] = bytes([0x7F, 0x80, 0xAA, 0x55])
    p.write_bytes(bytes(raw))
    bits, _ = dsdiff.read_dsdiff(p)
    assert np.array_equal(bits, PATTERN)                         # column 0 is left
    # Generic ids (C000, C001) carry no side: file order is kept.
    raw[i:i + 10] = b"\x00\x02C000C001"
    p.write_bytes(bytes(raw))
    assert np.array_equal(dsdiff.read_dsdiff(p)[0], PATTERN[:, ::-1])
    # Two channels both called left can't be told apart: refused in words.
    raw[i:i + 10] = b"\x00\x02SLFTSLFT"
    p.write_bytes(bytes(raw))
    with pytest.raises(ValueError, match="channel"):
        dsdiff.read_dsdiff(p)


def test_dsdiff_refuses_dst_and_malformed(tmp_path):
    p = tmp_path / "d.dff"
    dsdiff.write_dsdiff(p, _random_bits(64, 80), 2822400)
    good = p.read_bytes()
    i = good.index(b"CMPR") + 12
    dst = good[:i] + b"DST " + good[i + 4:]
    p.write_bytes(dst)
    with pytest.raises(ValueError, match="DST"):
        dsdiff.read_dsdiff(p)
    assert good[118:122] == b"DSD "                              # the sound data chunk, renamed as DST data
    p.write_bytes(good[:118] + b"DST " + good[122:])
    with pytest.raises(ValueError, match="DST"):
        dsdiff.read_dsdiff(p)
    for bad in (good[:100], b"FORM" + good[4:], good[:12] + b"AIFF" + good[16:]):
        p.write_bytes(bad)
        with pytest.raises(ValueError):
            dsdiff.read_dsdiff(p)
    with pytest.raises(ValueError):
        dsdiff.write_dsdiff(p, _random_bits(12, 1), 2822400)      # not whole bytes


def test_known_pattern_same_through_all_three(tmp_path):
    bits = np.concatenate([PATTERN, _random_bits(16 * 63, 90)])
    dsf.write_dsf(tmp_path / "a.dsf", bits, 2822400)
    dsdiff.write_dsdiff(tmp_path / "a.dff", bits, 2822400)
    a = dsf.read_dsf(tmp_path / "a.dsf")[0]
    b = dsdiff.read_dsdiff(tmp_path / "a.dff")[0]
    c = dop.unpack(dop.pack(bits))[0]
    assert np.array_equal(a, bits) and np.array_equal(b, bits) and np.array_equal(c, bits)
    # DoP words written as a 24-bit WAV come back as the same words.
    wav.write_wav(tmp_path / "dop.wav", dop.pack(bits), dop.carrier_rate(2822400), 24)
    words, rate, nbits = wav.read_wav(tmp_path / "dop.wav")
    assert rate == 176400 and nbits == 24 and np.array_equal(dop.unpack(words)[0], bits)


# ---- WAV (the RIFF WAVE format and WAVE_FORMAT_EXTENSIBLE)

def test_wav_round_trip_exact_16_and_24(tmp_path):
    rng = np.random.default_rng(100)
    for bits in (16, 24):
        lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
        codes = rng.integers(lo, hi + 1, size=(1001, 2)).astype(np.int32)
        codes[:4] = [[lo, hi], [hi, lo], [0, -1], [1, 0]]
        p = tmp_path / f"x{bits}.wav"
        size = wav.write_wav(p, codes, 48000, bits)
        raw = p.read_bytes()
        assert size == len(raw) == 44 + 1001 * 2 * bits // 8 + (1001 * 2 * bits // 8) % 2
        assert struct.unpack("<HHIIHH", raw[20:36]) == (1, 2, 48000, 48000 * 2 * bits // 8, 2 * bits // 8, bits)
        back, rate, b = wav.read_wav(p)
        assert back.dtype == np.int32 and rate == 48000 and b == bits
        assert np.array_equal(back, codes)
    # 24-bit bytes by hand: -2^23 is 00 00 80, -1 is ff ff ff, little-endian.
    wav.write_wav(tmp_path / "h.wav", np.array([[-(1 << 23), -1]]), 44100, 24)
    assert (tmp_path / "h.wav").read_bytes()[44:50] == bytes([0, 0, 0x80, 0xFF, 0xFF, 0xFF])


def test_wav_reads_extensible_and_refuses_others(tmp_path):
    codes = np.array([[1, -2], [-(1 << 23), (1 << 23) - 1], [3, 4]], dtype=np.int32)
    body = (codes.astype(np.int64) & 0xFFFFFF).astype("<u4").view(np.uint8).reshape(3, 2, 4)[:, :, :3].tobytes()
    guid = struct.pack("<H", 1) + bytes.fromhex("000000001000800000aa00389b71")
    fmt = struct.pack("<HHIIHHHHI", 0xFFFE, 2, 96000, 96000 * 6, 6, 24, 22, 24, 3) + guid
    raw = (b"RIFF" + struct.pack("<I", 4 + 8 + len(fmt) + 8 + len(body)) + b"WAVE" + b"fmt " + struct.pack("<I", len(fmt))
           + fmt + b"data" + struct.pack("<I", len(body)) + body)
    p = tmp_path / "e.wav"
    p.write_bytes(raw)
    back, rate, bits = wav.read_wav(p)
    assert rate == 96000 and bits == 24 and np.array_equal(back, codes)
    # Float sub-format refused; 32-bit refused; out-of-range codes refused; truncated file refused.
    p.write_bytes(raw.replace(guid, struct.pack("<H", 3) + guid[2:]))
    with pytest.raises(ValueError):
        wav.read_wav(p)
    with pytest.raises(ValueError):
        wav.write_wav(p, codes, 48000, 32)
    with pytest.raises(ValueError):
        wav.write_wav(p, np.array([[1 << 15, 0]]), 48000, 16)
    with pytest.raises(ValueError):
        wav.write_wav(p, np.array([[0.5, 0.0]]), 48000, 16)
    wav.write_wav(p, codes, 48000, 24)
    p.write_bytes(p.read_bytes()[:-3])
    with pytest.raises(ValueError):
        wav.read_wav(p)


# ---- boundaries of the package

def test_files_package_imports_nothing_it_must_not():
    here = Path(wav.__file__).parent
    for name in ("__init__.py", "wav.py", "dsf.py", "dsdiff.py", "dop.py"):
        src = (here / name).read_text(encoding="utf-8")
        assert not re.search(r"^\s*(from|import)\s+(app|dac\.model|dac\.errors|sounddevice|scipy)\b", src, re.M), name


def test_rows_of_samples_are_one_array_and_stretches_are_arrays_of_rows(tmp_path):
    """Eight stereo rows given as a list are eight stereo samples, as they are in an array; stretches that follow one
    another are arrays of rows themselves."""
    rows = _random_bits(8, 5)
    for write, read in ((dsf.write_dsf, dsf.read_dsf), (dsdiff.write_dsdiff, dsdiff.read_dsdiff)):
        p = tmp_path / "x"
        for given in (rows.tolist(), tuple(map(tuple, rows.tolist())), list(rows), [rows], [rows[:3], rows[3:]],
                      (rows[:0], rows)):
            write(p, given, 2822400)
            assert np.array_equal(read(p)[0], rows), given
        write(p, rows[:, 0].tolist(), 2822400)                         # (samples of one channel)
        assert np.array_equal(read(p)[0], rows[:, :1])
        for given in ([rows[:, 0], rows[:, 1]], [rows, rows[:, 0]], [rows, rows.tolist()], []):
            with pytest.raises(ValueError):
                write(p, given, 2822400)
