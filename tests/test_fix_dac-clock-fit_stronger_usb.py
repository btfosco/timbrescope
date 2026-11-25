"""A signal's line weaker than a USB frame rate beside it, the two resolved on the record, is still timed
[design 8.1, 8.3, T3]: the coarse search passes over the peak that could be the USB line alone and its skirt, and
takes the signal's own peak. A USB line alone, or a signal's line on it, is still not taken for the line."""
import math

import numpy as np
import pytest

from dac import grid as G
from dac import model as M
from dac.clock import fit as F
from dac.errors import Refused

FS = 48000


def _record(f, ppm, seconds, tone_dbv, usb_dbv=-60.0):
    k = np.arange(int(round(seconds * FS)))
    x = 10.0 ** (tone_dbv / 20.0) * math.sqrt(2.0) * np.cos(2.0 * math.pi * f * (1.0 + ppm * 1e-6) * k / FS + 0.3)
    x = x + 10.0 ** (usb_dbv / 20.0) * math.sqrt(2.0) * np.cos(2.0 * math.pi * 8000.0 * k / FS + 1.1)
    return x + 1e-6 * np.random.default_rng(5).standard_normal(len(k))


def _line(f, dbv):
    return [M.Line(freq=f, cycles=0, amp=10.0 ** (dbv / 20.0) * math.sqrt(2.0), phase=0.0, channel="L")]


@pytest.mark.parametrize("ppm", [-20.0, 20.0, 300.0])
def test_7993_hz_beside_a_stronger_8000_hz_line_is_timed(ppm):
    """7993 Hz at -64 dBV, 8000 Hz at -60 dBV: 7 Hz apart, 21 bins of a 3 s record, both inside the search."""
    rep = F.fit_report(_record(7993.0, ppm, 3.0, -64.0), None, FS, FS, _line(7993.0, -64.0))
    assert rep.reference_hz == 7993.0
    assert abs(rep.clock.ppm - ppm) < 1e-3, rep.clock.ppm


@pytest.mark.parametrize("ppm", [-30.0, 30.0])
def test_a_grid_tone_beside_a_stronger_usb_line_on_a_long_record_is_timed(ppm):
    """8000.3999 Hz at -64 dBV, 30 ppm off, is 0.16 or 0.64 Hz from a -60 dBV 8000 Hz line: 10 or 38 bins of 60 s."""
    n, k = G.loop_length(FS, 8000.0)
    f = k * FS / n
    rep = F.fit_report(_record(f, ppm, 60.0, -64.0), None, FS, FS, _line(f, -64.0))
    assert rep.reference_hz == f
    assert abs(rep.clock.ppm - ppm) < 1e-3, rep.clock.ppm


def test_a_signal_line_on_the_usb_line_is_still_refused():
    """7993 Hz at +876 ppm lands on 8000 Hz: one peak, which could be the USB line alone; its skirt is not a line."""
    ppm = 8000.0 / 7993.0 * 1e6 - 1e6
    k = np.arange(3 * FS)
    x = 0.9 * np.cos(2.0 * math.pi * 7993.0 * (1.0 + ppm * 1e-6) * k / FS + 0.3)
    x = x + 1e-6 * np.random.default_rng(5).standard_normal(len(k))
    with pytest.raises(Refused) as e:
        F.fit_report(x, None, FS, FS, [M.Line(freq=7993.0, cycles=0, amp=0.9, phase=0.0, channel="L")])
    assert e.value.code == "no_strong_line"
