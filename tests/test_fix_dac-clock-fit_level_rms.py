"""The level a sent line should arrive at, from the DAC's level: full_scale_v is the RMS volts of a full-scale sine
[AES17 3.12.1, 3.12.2], so a line sent at peak fraction a of full scale arrives at a x full_scale_v RMS, and the peak
found (RMS volts) is compared with that, within SENT_LEVEL_DB either way.

On a 3 s record at 48 kHz the 8 kHz grid tone is 8000.3999 Hz; a DAC 50 ppm slow puts it 0.0001 Hz from 8000 Hz."""
import math
import re

import numpy as np
import pytest

from dac import grid as G
from dac import model as M
from dac.clock import fit as F
from dac.errors import Refused

FS = 48000
PEAK = 0.9                             # the tone's fraction of full scale as sent, and its peak volts
FULL_SCALE_V = 1.0 / math.sqrt(2.0)    # RMS volts of a full-scale sine: a full-scale sine is 1 V peak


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


def test_the_level_expected_is_the_rms_of_the_tone_as_sent():
    """0.9 of full scale with a full-scale sine of 1/sqrt 2 V RMS: 0.636 V RMS, what the tone arrives at."""
    f = _grid_8k()
    ln = _line(f)
    ch = F._Channel(_tone(f, 0.0, PEAK) + _noise(), FS)
    want = F._expected_rms(ln, [ln], {"L": ch}, [], FULL_SCALE_V)
    assert want == pytest.approx(PEAK / math.sqrt(2.0), rel=1e-12)
    got = F._peak(ch, f - 5.0, f + 5.0)
    assert abs(20.0 * math.log10(got[1] / want)) < 0.1, (got, want)


def test_a_muted_dac_prints_how_far_the_usb_line_is_under_the_level_sent():
    """The -60 dBV USB line alone, the tone sent at 0.9 of a 1/sqrt 2 V RMS full scale (-3.9 dBV): 56.1 dB under."""
    f = _grid_8k()
    with pytest.raises(Refused) as e:
        F.fit_report(_at(8000.0, -60.0) + _noise(), None, FS, FS, [_line(f)], full_scale_v=FULL_SCALE_V)
    m = re.search(r"([-+−]\s*[\d.]+)\s*dB from the level the line was sent at", e.value.words)
    assert m, e.value.words
    db = float(m.group(1).replace("−", "-").replace(" ", ""))
    assert abs(db - (-60.0 - 20.0 * math.log10(PEAK * FULL_SCALE_V))) < 0.5, e.value.words


def test_a_dac_4_db_over_its_stated_level_still_times_the_clock():
    f = _grid_8k()
    x = _tone(f, -50.0, PEAK * 10.0 ** (4.0 / 20.0)) + _at(8000.0, -60.0) + _noise()
    rep = F.fit_report(x, None, FS, FS, [_line(f)], full_scale_v=FULL_SCALE_V)
    assert rep.reference_hz == f
    assert abs(rep.clock.ppm + 50.0) < 1e-3, rep.clock.ppm
    assert "USB frame rate" in rep.note, rep.note


def test_a_line_8_db_under_the_level_sent_is_set_aside():
    f = _grid_8k()
    x = _tone(f, -50.0, PEAK * 10.0 ** (-8.0 / 20.0)) + _noise()
    with pytest.raises(Refused) as e:
        F.fit_report(x, None, FS, FS, [_line(f)], full_scale_v=FULL_SCALE_V)
    assert e.value.code == "no_strong_line"
    assert "USB frame rate" in e.value.words and "from the level the line was sent at" in e.value.words, e.value.words
