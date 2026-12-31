"""[AES17 6.3.2]: a point of THD+N against frequency whose second harmonic lies above the band-edge has no harmonic of
the tone in band, but its residual is not therefore the noise alone: a product folded into the band (a 20 kHz tone's
second harmonic at 40 kHz folds to 8 kHz at 48 kHz) or any other line in band is in it. Here an 8 kHz line is planted
in the capture of a 20 kHz tone and the residual is shown to hold it; the words must not call that residual noise
alone. Simulated DAC only."""
import math

import numpy as np

from dac import meas
from dac.clock import coherent as C
from dac.clock import fit as F
from dac.clock import resample as RS
from dac.model import Capture, Part
from dac.sim.dac import SimulatedDac, capture, lines_of

import tests.test_dac_aes17 as TA

LINE_HZ, LINE_V = 8000.0, 1e-4          # an 8 kHz line, 1e-4 V peak: about 69 dB under the -20 dBFS tone of 2 V FS


def _part_with_line(name, sig, dac, fs=48000):
    """TA._part's capture, grid and split, with LINE_HZ added to both channels of the capture before the fit."""
    rate = sig.spec.rate
    dac.play(rate=rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    n = int((sig.period / rate + TA.MARGIN_S) * fs)
    left, right = capture(dac, fs, TA.START_S, n, analyzer_noise_dbv=-116.0, seed=1)
    t = TA.START_S + np.arange(len(left)) / fs
    extra = LINE_V * np.sin(2.0 * math.pi * LINE_HZ * t)
    left, right = left + extra, right + extra
    cap = Capture(fs=fs, left=left, right=right, input_range=18, overloaded=False, spec=sig.spec, digest=sig.digest)
    fit = F.fit(left, right, fs, rate, sig.lines)
    grid = RS.to_grid(cap, fit, sig.period, rate, periods=1, kind="pcm")
    return Part(name=name, spec=sig.spec, sent=sig, capture=cap, grid=grid, split=C.split(grid, sig))


def test_a_point_with_no_harmonic_in_band_is_not_called_noise_alone():
    kw = {"filter": "sharp", "noise_v": 2e-6}
    plain = TA._part("f:20000:-20", TA._sine(48000, level=-20.0, freq=20000.0), SimulatedDac(**kw))
    lined = _part_with_line("f:20000:-20", TA._sine(48000, level=-20.0, freq=20000.0), SimulatedDac(**kw))
    a = meas.run("aes17.thdn_vs_freq", TA._inp({"f:20000:-20": plain}))
    b = meas.run("aes17.thdn_vs_freq", TA._inp({"f:20000:-20": lined}))
    TA._readable(b)
    ra, rb = a.reading("thdn:20000:-20", "L"), b.reading("thdn:20000:-20", "L")
    # the residual holds the planted line: well over what the noise alone gives
    tone_v = 2.0 * math.sqrt(2.0) * 10.0 ** (-20.0 / 20.0)
    assert rb.value > ra.value + 10.0, (ra.value, rb.value)
    assert abs(rb.value - 20.0 * math.log10(LINE_V / tone_v)) < 1.0, rb.value
    # marked as having no harmonic in band, and never as noise alone
    assert any("no harmonic in band" in n for n in rb.notes), rb.notes
    assert not any("noise alone" in n for n in rb.notes), rb.notes
    for s in b.series:
        assert "noise alone" not in s.label, s.label
