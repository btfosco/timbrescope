"""A line at a USB frame rate beside the tone that times the DAC's clock. The USB line runs on the computer's clock, up
to 100 ppm off its nominal place, and nothing in one line says whose it is: the tone is taken only where the level it
was sent at, or the place it was sent at, singles out one line; else the fit is refused with the reason and the pilots
time the part. Offsets expected are the planted ones. No instrument, no DAC."""
import math

import numpy as np
import pytest

from dac import model as M
from dac.clock import fit as FIT
from dac.errors import Refused

FS = 48000


def _record(tones, seconds=3.0):
    """Tones as (Hz on the analyzer's clock, dBV), and 1 µV of noise."""
    k = np.arange(int(round(seconds * FS)))
    x = sum(10.0 ** (dbv / 20.0) * math.sqrt(2.0) * np.cos(2.0 * math.pi * f * k / FS + 0.3 + i)
            for i, (f, dbv) in enumerate(tones))
    return x + 1e-6 * np.random.default_rng(5).standard_normal(len(k))


def _fit(tones, f, dbfs=-64.0, full_scale=None, seconds=3.0):
    line = [M.Line(freq=f, cycles=0, amp=10.0 ** (dbfs / 20.0), phase=0.0, channel="L")]
    return FIT.fit_report(_record(tones, seconds), None, FS, FS, line, full_scale_v=full_scale)


def _refused(*a, **k):
    with pytest.raises(Refused) as e:
        _fit(*a, **k)
    assert e.value.code == "no_strong_line" and "USB frame rate at 8000 Hz" in e.value.words, e.value.words
    assert "(8." not in e.value.words, e.value.words
    return e.value.words


# (name, sent Hz, the tone as it arrives, the other line, the record's seconds): the tone's own offset in ppm beside it
CASES = [
    ("a tone 21 dB under a line at 8000.8 Hz", 7993.0, 20.0, -85.0, (8000.8, -64.0), 3.0),
    ("a spur 15 dB under the tone, outside the USB window", 8000.4, 20.0, -64.0, (8002.0, -79.0), 3.0),
    ("a tone near 8 kHz over a weaker line at 7993 Hz", 8000.16, 0.0, -60.0, (7993.0, -70.0), 10.0),
    ("a USB line 20 ppm off, 10 dB over the tone", 7993.0, 20.0, -70.0, (8000.16, -60.0), 3.0),
    ("the same on a DAC 300 ppm off", 7993.0, 300.0, -70.0, (7999.7, -60.0), 3.0),
]


@pytest.mark.parametrize("name,sent,ppm,dbv,other,seconds", CASES, ids=[c[0] for c in CASES])
def test_two_lines_and_no_level_known_time_nothing(name, sent, ppm, dbv, other, seconds):
    words = _refused([(sent * (1.0 + ppm * 1e-6), dbv), other], sent, dbfs=dbv, seconds=seconds)
    assert "There are 2 lines near the expected frequency" in words and "no level known" in words, words


@pytest.mark.parametrize("name,sent,ppm,dbv,other,seconds", CASES, ids=[c[0] for c in CASES])
def test_with_the_level_known_the_line_at_that_level_is_timed(name, sent, ppm, dbv, other, seconds):
    """Every other line here is 10 dB or more from the level sent. The USB line is taken off where it stands, so it
    pulls the tone by less than 0.1 ppm: it left 1.5 to 20 ppm when it was fitted at 8000 Hz. A spur of no known
    clock is not taken off, and pulls a tone five bins away by some 3 ppm (its timing scatter, microseconds, shows it)."""
    rep = _fit([(sent * (1.0 + ppm * 1e-6), dbv), other], sent, dbfs=dbv, full_scale=1.0, seconds=seconds)
    assert abs(rep.clock.ppm - ppm) < (4.0 if name.startswith("a spur") else 0.1), rep.clock.ppm


def test_one_usb_line_alone_is_not_taken_for_a_tone_sent_at_7993_hz():
    """8000.16 Hz is 896 ppm from 7993 Hz and 20 ppm from the USB rate: the tone is absent, and nothing says so but
    that."""
    words = _refused([(8000.16, -60.0)], 7993.0)
    assert "20 ppm from the USB frame rate" in words and "may be only that line" in words, words


def test_two_lines_at_the_level_sent_time_nothing():
    """4 dB apart, both within 6 dB of the level sent: the level does not tell them apart either."""
    _refused([(7993.0 * (1.0 + 20e-6), -64.0), (8000.16, -60.0)], 7993.0, full_scale=1.0)


def test_no_line_at_the_level_sent_times_nothing():
    """The tone sent at -40 dBV is absent; a USB line and a spur are not it."""
    words = _refused([(8000.16, -60.0), (7993.1, -90.0)], 7993.0, dbfs=-40.0, full_scale=1.0)
    assert "from the level the line was sent at" in words, words


@pytest.mark.parametrize("ppm", [-30.0, 30.0])
def test_a_lone_line_where_the_tone_was_sent_is_timed_as_before(ppm):
    """8000.4 Hz sent and one line there, on a DAC of ordinary crystals: where it was sent singles it out."""
    rep = _fit([(8000.4 * (1.0 + ppm * 1e-6), -1.0), (8000.0, -60.0)], 8000.4, dbfs=-1.0)
    assert abs(rep.clock.ppm - ppm) < 0.1, rep.clock.ppm


def test_the_usb_window_is_100_ppm_and_no_wider():
    """A lone line 0.95 Hz (119 ppm) over the USB rate, on 3 s of record whose bins are 0.33 Hz: no USB clock puts it
    there, so it is the tone's, a DAC 100 ppm fast."""
    sent = 8000.95 / (1.0 + 100e-6)
    assert abs(_fit([(8000.95, -20.0)], sent, dbfs=-20.0).clock.ppm - 100.0) < 0.01


@pytest.mark.parametrize("usb", [8000.16, 7999.7, 8000.8])
def test_a_usb_line_is_taken_off_where_it_was_found(usb):
    """A strong 7993 Hz tone, the USB line 40 dB under it: at its nominal place it was not taken out whole."""
    rep = _fit([(7993.0 * (1.0 + 20e-6), -20.0), (usb, -60.0)], 7993.0, dbfs=-20.0)
    assert abs(rep.clock.ppm - 20.0) < 1e-3, rep.clock.ppm
    assert min(abs(h - usb) for h in rep.interference_hz) < 0.01, rep.interference_hz


def test_the_pilots_take_a_usb_line_off_where_it_was_found():
    """997 Hz pilots at -20 dBV beside a USB line at 1000.09 Hz (90 ppm off), 26 dB under: a DAC 20 ppm fast."""
    x = _record([(997.0 * (1.0 + 20e-6), -20.0), (1000.09, -46.0)], seconds=8.0)
    fit = FIT.from_pilots(x, FS, FS, ((0, 3 * FS), (5 * FS, 8 * FS)))
    assert abs(fit.ppm - 20.0) < 1e-2, fit.ppm
