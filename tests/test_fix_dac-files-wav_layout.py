"""write_wav takes codes as [samples, channels] in any memory layout: a transposed (non-contiguous) array is written
in sample order, the same as its contiguous copy."""
import numpy as np
import pytest

from dac.files import wav


@pytest.mark.parametrize("bits", [16, 24])
def test_transposed_stereo_round_trips_in_sample_order(tmp_path, bits):
    codes = np.array([[1, 2, 3], [-4, -5, -6]], dtype=np.int32).T      # [3, 2], channel axis not contiguous
    assert not codes.flags.c_contiguous
    p = tmp_path / "t.wav"
    wav.write_wav(p, codes, 48000, bits)
    back, _, _ = wav.read_wav(p)
    assert back.tolist() == [[1, -4], [2, -5], [3, -6]]
    q = tmp_path / "c.wav"
    wav.write_wav(q, np.ascontiguousarray(codes), 48000, bits)
    assert p.read_bytes() == q.read_bytes()
