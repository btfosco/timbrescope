"""A sent tone that lies within a quarter bin of a USB frame rate or a mains multiple times the DAC's clock when its
level is the one sent [design 8.1, 8.3, 8.5]: the program knows what it sent, and an interference line is tens of
decibels under a full-level tone. The level expected comes from the DAC's level when it is given (full_scale_v), else
from the other sent tones as measured. The line is then marked as one the USB line or mains may add to. A line far
under the level expected is still set aside, and a tone weak in itself still reads as too weak.

On a 3 s record at 48 kHz the 8 kHz grid tone is 8000.3999 Hz; a DAC 50 ppm slow puts it 0.0001 Hz from 8000 Hz."""
import math

import numpy as np
import pytest

from dac import grid as G
from dac import model as M
from dac.clock import fit as F
from dac.errors import Refused

FS = 48000
PEAK = 0.9                         # peak volts of the full-level tone, and its fraction of full scale as sent
FULL_SCALE_V = 1.0 / math.sqrt(2.0)   # so a full-scale sine is 1 V peak


def _grid_8k():
    n, k = G.loop_length(FS, 8000.0)
    return k * FS / n


def _tone(f, ppm, peak, phase=0.3, seconds=3):
    k = np.arange(seconds * FS)
    return peak * np.cos(2.0 * math.pi * f * (1.0 + ppm * 1e-6) * k / FS + phase)


def _noise(seconds=3):
    return 1e-6 * np.random.default_rng(5).standard_normal(seconds * FS)


def _at(f_hz, dbv, phase=1.1, seconds=3):
    k = np.arange(seconds * FS)
    return 10.0 ** (dbv / 20.0) * math.sqrt(2.0) * np.cos(2.0 * math.pi * f_hz * k / FS + phase)


def _line(f, amp=PEAK):
    return M.Line(freq=f, cycles=0, amp=amp, phase=0.0, channel="L")


@pytest.mark.parametrize("ppm, usb_dbv, tol", [(-50.0, -60.0, 1e-3), (-45.0, None, 1e-3), (-45.0, -60.0, 0.02)])
def test_a_full_level_tone_on_the_usb_rate_times_the_clock_with_the_dacs_level(ppm, usb_dbv, tol):
    """At -45 ppm the tone is 0.04 Hz from 8000 Hz, an eighth of a bin: a -60 dBV USB line there can't be fitted
    apart and moves the ratio by some 0.006 ppm, which is what "may add to it" says."""
    f = _grid_8k()
    x = _tone(f, ppm, PEAK) + _noise()
    if usb_dbv is not None:
        x = x + _at(8000.0, usb_dbv)
    rep = F.fit_report(x, None, FS, FS, [_line(f)], full_scale_v=FULL_SCALE_V)
    assert rep.reference_hz == f
    assert abs(rep.clock.ppm - ppm) < tol, rep.clock.ppm
    assert 8000.0 in rep.unresolved_hz
    assert "USB frame rate" in rep.note and "8000 Hz" in rep.note, rep.note


def test_a_full_level_tone_on_the_usb_rate_times_the_clock_from_another_sent_tone():
    """997 Hz sent 99 dB under the 8 kHz tone is too weak to time, but its level says what the DAC plays."""
    f = _grid_8k()
    x = _tone(f, -50.0, PEAK) + _tone(997.0, -50.0, PEAK * 1e-5, 0.7) + _noise()
    rep = F.fit_report(x, None, FS, FS, [_line(f), _line(997.0, PEAK * 1e-5)])
    assert rep.reference_hz == f
    assert abs(rep.clock.ppm + 50.0) < 1e-3, rep.clock.ppm
    assert "USB frame rate" in rep.note, rep.note


def test_a_full_level_tone_on_a_mains_multiple_times_the_clock():
    """300.06 Hz on a 20 s record, 200 ppm slow, lands on 300 Hz: 1.2 bins from it as sent, on it as played."""
    ppm = 300.0 / 300.06 * 1e6 - 1e6
    x = _tone(300.06, ppm, PEAK, seconds=20) + _noise(20)
    rep = F.fit_report(x, None, FS, FS, [_line(300.06)], full_scale_v=FULL_SCALE_V)
    assert rep.reference_hz == 300.06
    assert abs(rep.clock.ppm - ppm) < 1e-3, rep.clock.ppm
    assert "mains multiple" in rep.note and "300 Hz" in rep.note, rep.note


def test_a_usb_line_far_under_the_tone_sent_is_still_set_aside():
    """The tone sent full-level is absent (a muted DAC); the -60 dBV USB line is 56 dB under it."""
    f = _grid_8k()
    x = _at(8000.0, -60.0) + _noise()
    with pytest.raises(Refused) as e:
        F.fit_report(x, None, FS, FS, [_line(f)], full_scale_v=FULL_SCALE_V)
    assert e.value.code == "no_strong_line"
    assert "USB frame rate" in e.value.words and "from the level the line was sent at" in e.value.words, e.value.words


def test_a_usb_line_far_under_what_another_sent_tone_implies_is_still_set_aside():
    f = _grid_8k()
    x = _at(8000.0, -60.0) + _tone(997.0, 0.0, PEAK * 1e-5, 0.7) + _noise()
    with pytest.raises(Refused) as e:
        F.fit_report(x, None, FS, FS, [_line(f), _line(997.0, PEAK * 1e-5)])
    assert e.value.code == "no_strong_line"
    assert "USB frame rate" in e.value.words and "from the level the line was sent at" in e.value.words, e.value.words


def test_without_a_level_to_compare_a_lone_tone_on_the_usb_rate_is_still_set_aside():
    f = _grid_8k()
    with pytest.raises(Refused) as e:
        F.fit_report(_tone(f, -50.0, PEAK) + _noise(), None, FS, FS, [_line(f)])
    assert e.value.code == "no_strong_line" and "USB frame rate" in e.value.words, e.value.words
    assert "no level known" in e.value.words, e.value.words


def test_a_weak_tone_still_reads_as_too_weak_with_the_dacs_level():
    with pytest.raises(Refused) as e:
        F.fit_report(_tone(7993.0, 20.0, 1e-9) + _noise(), None, FS, FS, [_line(7993.0, 1e-9)],
                     full_scale_v=FULL_SCALE_V)
    assert e.value.code == "no_strong_line" and "far enough above the noise" in e.value.words, e.value.words
