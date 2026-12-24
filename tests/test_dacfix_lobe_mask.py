"""The weighted low-pass sum of a record whose bins are wide: a line reads its own weight at its own frequency, whatever
the notch takes out beside it. Expected values from the weightings' own formulas, written out here: A from IEC 61672-1's
four poles, CCIR-RMS from BS.468-4's network less 5.6 dB [AES17 5.2.7]."""
import math

import numpy as np
import pytest

from dac import filters as F
from dac import model as M
from dac.clock import coherent as C


def _a_db(f):
    f2 = f * f
    r = 12194.217 ** 2 * f2 * f2 / ((f2 + 20.598997 ** 2) * math.sqrt((f2 + 107.65265 ** 2) * (f2 + 737.86223 ** 2))
                                    * (f2 + 12194.217 ** 2))
    return 20.0 * math.log10(r) + 1.9997


def _ccir_db(f):
    h1 = -4.737338981378384e-24 * f ** 6 + 2.043828333606125e-15 * f ** 4 - 1.363894795463638e-7 * f ** 2 + 1.0
    h2 = 1.306612257412824e-19 * f ** 5 - 2.118150887518656e-11 * f ** 3 + 5.559488023498642e-4 * f
    return 18.2 + 20.0 * math.log10(1.246332637532143e-4 * f / math.hypot(h1, h2)) - 5.6


OWN = {"A": _a_db, "CCIR-RMS": _ccir_db}


def _split(x):
    z = np.zeros(len(x))
    return M.Split(method="period-average", lines={"L": [], "R": []}, coherent={"L": z, "R": z},
                   remainder={"L": x, "R": z})


def _read_db(tones, weight, seconds, fs=192000, notch=None, phase=0.3):
    """Tones as (Hz, V RMS), read from 20 Hz to 20 kHz."""
    t = np.arange(int(fs * seconds)) / fs
    x = sum(v * math.sqrt(2.0) * np.sin(2.0 * np.pi * f * t + phase) for f, v in tones)
    return 10.0 * math.log10(max(C.band_sum(_split(x), "L", 20.0, 20000.0, fs=fs, weight=weight, lowpass=True, notch=notch),
                                 1e-30))


def test_the_formulas_here_give_the_standards_tabled_values():
    assert _a_db(20.0) == pytest.approx(-50.5, abs=0.2) and _a_db(50.0) == pytest.approx(-30.2, abs=0.1)
    assert _a_db(10.0) == pytest.approx(-70.4, abs=0.1) and _ccir_db(31.5) == pytest.approx(-29.9 - 5.6, abs=0.1)


@pytest.mark.parametrize("weight", ["A", "CCIR-RMS"])
@pytest.mark.parametrize("seconds", [0.25, 3.0])
@pytest.mark.parametrize("f", [20.0, 30.0, 50.0, 60.0])
def test_a_line_in_the_passband_reads_its_own_weight(f, seconds, weight):
    """50 Hz A-weighted read 0.040 dB high at 55 Hz and 0.064 dB at 60 Hz on 0.25 s, the lobe corrected on one side."""
    assert _read_db([(f, 1.0)], weight, seconds) == pytest.approx(OWN[weight](f), abs=0.02)


@pytest.mark.parametrize("weight", ["A", "CCIR-RMS"])
def test_a_10_hz_line_reads_no_more_than_its_own_weight(weight):
    """Bins of 5.9 Hz take a 10 Hz line in whole, at its own weight or a little under (2.5 cycles of it are there); on
    3 s it lies outside the band."""
    for phase in (0.3, 1.3):
        got = _read_db([(10.0, 1.0)], weight, 0.25, phase=phase) - OWN[weight](10.0)
        assert -1.0 < got < 0.15, got
    assert _read_db([(10.0, 1.0)], weight, 3.0) < OWN[weight](10.0) - 30.0


@pytest.mark.parametrize("weight", ["A", "CCIR-RMS"])
def test_what_the_notch_took_out_is_not_taken_off_again(weight):
    """1 V at 20 Hz removed by its bins, and a 1 kHz witness 60 dB (A) or 40 dB (CCIR-RMS) under it: the witness reads."""
    v = 1e-3 if weight == "A" else 1e-2
    notch = F.Notch(20.0, 1.2, shape="removed-bins", width_hz=60.0)
    got = _read_db([(20.0, 1.0), (1000.0, v)], weight, 0.25, notch=notch)
    assert got == pytest.approx(20.0 * math.log10(v) + OWN[weight](1000.0), abs=0.15)


@pytest.mark.parametrize("f", [5.0, 7.0, 8.0, 10.0])
def test_a_strong_line_under_the_band_takes_nothing_off_a_line_in_it(f):
    for phase in (0.3, 1.1, 1.9, 2.7):
        got = _read_db([(f, 1.0), (1000.0, 1e-4)], "A", 0.25, phase=phase)
        assert got > 20.0 * math.log10(1e-4) + _a_db(1000.0) - 0.01, (phase, got)
