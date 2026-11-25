"""A sweep's top above 20 kHz (21,609 Hz at 44.1 kHz, 23,520 Hz at 48 kHz) is sent at the level asked: the level
correction reads it at a decimated rate whose flat pass band holds it, not in the decimator's transition band, and
the stream's own tone figure reads that level [design 5.5 "Level accuracy"]."""
import math

import numpy as np
import pytest

from dac.dsd import render as R
from dac.model import spec


@pytest.mark.parametrize("rate,freq", [(2822400, 21609.0), (3072000, 23520.0), (2822400, 1000.0)])
def test_a_tone_above_the_band_is_sent_and_figured_at_the_level_asked(rate, freq):
    sp = spec("sine", rate, bits=1, fmt="dsd", profile="quiet", seed=1, dither="tpdf", zero="dither", level=-20.0,
              freq=freq)
    st = R.render(sp, seconds=0.5)
    ln = st.lines[0]
    # fitted at the DSD rate itself, on the +-1 stream, with no decimator
    x = st.bits[st.lead:len(st.bits) - st.tail, 0].astype(float) * 2.0 - 1.0
    w = 2 * np.pi * ln.freq * np.arange(len(x)) / rate
    c = np.linalg.lstsq(np.c_[np.cos(w), np.sin(w), np.ones(len(x))], x, rcond=None)[0]
    got = math.hypot(c[0], c[1])
    assert ln.amp == pytest.approx(0.05, rel=1e-9)
    assert 20 * math.log10(got / ln.amp) == pytest.approx(0.0, abs=0.02)
    assert abs(st.figures["levelCorrection"]["appliedDb"]) < 0.05
    assert st.figures["toneDbSacd"] == pytest.approx(-20.0, abs=0.02)
