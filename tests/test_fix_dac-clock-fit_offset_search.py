"""The coarse search covers the whole offset range beside a mains multiple or USB frame rate [design 8.1, 8.3, T3].

The signals' grid moves a tone a little off a round frequency (dac.grid.loop_length): 8000 Hz becomes 8000.3999 Hz at
48 kHz, 1000 Hz becomes 1000.05 Hz. A DAC 30 ppm slow puts them 0.16 Hz and 0.02 Hz above the USB frame rates of 8 kHz
and 1 kHz, nearer those than their own nominal place, but still resolved from them on a 3 s and a 60 s record. They
are timed, either sign of offset. The 41 + 7993 Hz pair [AES17 6.3.6] is timed by 7993 Hz across +-1000 ppm [design
T3], even at +876 ppm where 7993 Hz lands on 8000 Hz and only 41 Hz can say where the ratio is. A USB line alone is
still not taken for a signal's line."""
import math

import numpy as np
import pytest

from dac import grid as G
from dac import model as M
from dac.clock import fit as F
from dac.errors import Refused
from dac.signals import make
from dac.sim.dac import SimulatedDac, capture, lines_of

FS = 48000
T0 = 1.0


def _tone(f, ppm, seconds, *, amp=1.0, usb=None):
    k = np.arange(int(round(seconds * FS)))
    x = amp * np.cos(2.0 * math.pi * f * (1.0 + ppm * 1e-6) * k / FS + 0.3) if amp else np.zeros(len(k))
    if usb is not None:
        x = x + 10.0 ** (-60.0 / 20.0) * math.sqrt(2.0) * np.cos(2.0 * math.pi * usb * k / FS + 1.1)
    return x + 1e-6 * np.random.default_rng(5).standard_normal(len(k))


def _played(sig, **kw):
    d = SimulatedDac(**kw)
    d.play(rate=sig.spec.rate, bits=sig.spec.bits, frames=sig.frames, lines=lines_of(sig), start_s=0.0)
    return d


@pytest.mark.parametrize("nominal,seconds", [(8000.0, 3.0), (1000.0, 60.0)])
@pytest.mark.parametrize("ppm", [-30.0, 30.0])
def test_a_grid_tone_beside_a_usb_frame_rate_is_timed(nominal, seconds, ppm):
    n, k = G.loop_length(FS, nominal)
    f = k * FS / n                          # 8000.3999 Hz, 1000.05 Hz
    line = [M.Line(freq=f, cycles=0, amp=0.9, phase=0.0, channel="L")]
    rep = F.fit_report(_tone(f, ppm, seconds), None, FS, FS, line)
    assert rep.reference_hz == f
    assert abs(rep.clock.ppm - ppm) < 1e-3, rep.clock.ppm


@pytest.mark.parametrize("joint", [True, False])
@pytest.mark.parametrize("ppm", [-1000.0, 1000.0, 8000.0 / 7993.0 * 1e6 - 1e6])
def test_the_pair_is_timed_by_7993_hz_across_the_offset_range(ppm, joint):
    pair = make(M.spec("pair", 48000, params={"name": "mod"}))
    left, right = capture(_played(pair, ppm=ppm), FS, T0, 2 * FS)
    rep = F.fit_report(left, right, FS, 48000, pair.lines, joint=joint)
    assert rep.reference_hz == 7993.0
    assert abs(rep.clock.ppm - ppm) < 1e-3, rep.clock.ppm


def test_a_usb_line_alone_is_not_taken_for_a_grid_tone():
    """8000 Hz alone could be 8000.3999 Hz at -50 ppm: one peak can't tell, and the fit is refused."""
    n, k = G.loop_length(FS, 8000.0)
    f = k * FS / n
    line = [M.Line(freq=f, cycles=0, amp=0.9, phase=0.0, channel="L")]
    with pytest.raises(Refused) as e:
        F.fit_report(_tone(f, 0.0, 3.0, amp=0.0, usb=8000.0), None, FS, FS, line)
    assert e.value.code == "no_strong_line"
