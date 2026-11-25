"""A DC offset is not read as lines [design 8.3].

The fits of lines between bins (the skirts of unlisted hum, and the least-squares fallback for listed lines off the
bins) are fitted with a constant beside them: over a record that is not a whole number of a line's cycles, its cosine
and sine have a mean, so without a constant the record's DC is projected onto them and returns as line amplitude.
Records are built straight on the grid (192 kHz), one second long."""
import math

import numpy as np

from dac.clock import coherent as C
from dac.model import Line

G = 192000


def _cos(f, amp, phase, n):
    t = np.arange(n)
    return amp * np.cos(2.0 * math.pi * ((f / G * t) % 1.0) + phase)


def test_dc_does_not_move_listed_lines_through_the_skirt_fit():
    # a 997 Hz tone, a -120 dBc second harmonic and 1 mV of hum at 50.5 Hz (half a bin off): the hum is fitted as a
    # skirt over repeated passes; 1 V of DC added must leave every listed amplitude as it was
    n = G
    x = _cos(997.0, 0.5, 0.3, n) + _cos(1994.0, 1e-6, 1.0, n) + _cos(50.5, 1e-3, 0.4, n)
    lines = [Line(997.0, 997, 0.5, 0.0, "L", "tone"), Line(1994.0, 1994, 0.0, 0.0, "L", "harmonic", 2),
             Line(82.0, 82, 0.0, 0.0, "L", "harmonic", 3)]
    base = C.fit_lines(x, G, lines)
    dc = C.fit_lines(x + 1.0, G, lines)
    for a, b in zip(base, dc):
        assert abs(a.amp_v - b.amp_v) < 1e-9, (a.line.freq, a.amp_v, b.amp_v)
    assert dc[2].amp_v < 1e-9                  # nothing was planted at 82 Hz
    assert abs(dc[1].amp_v - 1e-6) < 1e-9


def test_dc_does_not_move_listed_lines_in_the_off_bin_fallback():
    n = G
    y = _cos(997.0, 0.5, 0.3, n) + _cos(82.3, 1e-5, 0.2, n)
    lines = [Line(997.0, 0, 0.0, 0.0, "L"), Line(82.3, 0, 0.0, 0.0, "L")]
    base = C.fit_lines(y, G, lines)
    dc = C.fit_lines(y + 1.0, G, lines)
    assert abs(base[1].amp_v - 1e-5) < 1e-12
    for a, b in zip(base, dc):
        assert abs(a.amp_v - b.amp_v) < 1e-9, (a.line.freq, a.amp_v, b.amp_v)
        assert abs(a.phase - b.phase) < 1e-6
    # the constant is not a line: the fits are the listed lines alone, and their synthesis leaves the DC behind
    assert len(dc) == 2
    assert abs(float(np.mean(y + 1.0 - C.synthesise(dc, G, n))) - 1.0) < 1e-6
