"""A strong line set aside because it lies on a USB frame rate or a mains multiple is refused for that reason, not as
"no line stands over the noise" [design 8.3, 8.5].

On a 3 s record at 48 kHz the 8 kHz grid tone is 8000.3999 Hz; a DAC 50 ppm slow puts a full-level tone 0.0001 Hz
from the 8 kHz USB frame rate. One peak there could be the USB line alone, so it does not time the clock and the pilots
give the ratio; the record says why. A USB line alone is still refused, and a weak line still reads as too weak."""
import math

import numpy as np
import pytest

from dac import grid as G
from dac import model as M
from dac.clock import fit as F
from dac.errors import Refused

FS = 48000


def _grid_8k():
    n, k = G.loop_length(FS, 8000.0)
    return k * FS / n


def _record(f, ppm, amp, usb_dbv=None):
    k = np.arange(3 * FS)
    x = amp * np.cos(2.0 * math.pi * f * (1.0 + ppm * 1e-6) * k / FS + 0.3)
    if usb_dbv is not None:
        x = x + 10.0 ** (usb_dbv / 20.0) * math.sqrt(2.0) * np.cos(2.0 * math.pi * 8000.0 * k / FS + 1.1)
    return x + 1e-6 * np.random.default_rng(5).standard_normal(len(k))


def _refusal(x, f):
    with pytest.raises(Refused) as e:
        F.fit_report(x, None, FS, FS, [M.Line(freq=f, cycles=0, amp=0.9, phase=0.0, channel="L")])
    return e.value


@pytest.mark.parametrize("ppm", [-50.0, -45.0])
def test_a_full_level_tone_on_the_usb_rate_is_refused_for_that_reason(ppm):
    f = _grid_8k()
    e = _refusal(_record(f, ppm, 0.9), f)
    assert e.code == "no_strong_line"                    # the pilots are still taken (dac.run)
    assert "far enough above the noise" not in e.words, e.words
    assert "USB frame rate" in e.words and "8000 Hz" in e.words, e.words


def test_a_usb_line_alone_is_still_refused():
    f = _grid_8k()
    e = _refusal(_record(f, 0.0, 0.0, usb_dbv=-60.0), f)
    assert e.code == "no_strong_line"


def test_a_weak_tone_still_reads_as_too_weak():
    f = 7993.0
    e = _refusal(_record(f, 20.0, 1e-9), f)
    assert e.code == "no_strong_line" and "far enough above the noise" in e.words, e.words
