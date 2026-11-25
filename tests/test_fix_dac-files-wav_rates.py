"""A rate the WAV writer or DoP can't hold is refused with ValueError, the files package's contract for malformed
input, and no file is written. The RIFF WAVE 'fmt ' chunk holds the sample rate and the byte rate (rate times
channels times bytes per sample) each in 32 bits; a rate that fits but whose byte rate doesn't is refused too."""
import math

import numpy as np
import pytest

from dac.files import dop, wav

STEREO = np.zeros((4, 2), dtype=np.int32)


@pytest.mark.parametrize("rate", [1_000_000_000, 2 ** 32 - 1])
def test_wav_byte_rate_over_32_bits_refused_and_no_file(tmp_path, rate):
    p = tmp_path / "big.wav"
    with pytest.raises(ValueError):
        wav.write_wav(p, STEREO, rate, 24)                 # 6 bytes a frame: over 2^32 bytes a second
    assert not p.exists()


def test_wav_byte_rate_just_under_32_bits_written(tmp_path):
    p = tmp_path / "edge.wav"
    rate = (2 ** 32 - 1) // 6
    wav.write_wav(p, STEREO, rate, 24)
    back, r, bits = wav.read_wav(p)
    assert r == rate and bits == 24 and np.array_equal(back, STEREO)


@pytest.mark.parametrize("rate", [math.inf, -math.inf, math.nan, None, "48000", [48000], 48000.5, 0, -48000, True])
def test_wav_invalid_rate_refused_and_no_file(tmp_path, rate):
    p = tmp_path / "bad.wav"
    with pytest.raises(ValueError):
        wav.write_wav(p, STEREO, rate, 16)
    assert not p.exists()


@pytest.mark.parametrize("rate", [math.inf, -math.inf, math.nan, None, "2822400", 2 ** 32, 0, True])
def test_dop_check_rate_refuses_with_value_error(rate):
    with pytest.raises(ValueError):
        dop.check_rate(rate)
    with pytest.raises(ValueError):
        dop.carrier_rate(rate)
