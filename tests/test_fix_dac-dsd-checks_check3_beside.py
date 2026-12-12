"""Check 3 and the bins beside the tone's harmonics [design 5.5, check 3: no lines at fractions of the tone's frequency,
in records long enough to show a 32-period repeat].

A harmonic is taken off at its own bin before the record is windowed. One that holds still over the record goes whole,
so nothing of it shows beside its bin, through the window or otherwise. One that wanders in size or phase over the
record leaves the wander in the bins either side of its own: that is the harmonic, not a line at a fraction of the
tone, and a repeat of up to 32 periods puts no line nearer a harmonic than two bins of a record of 64 periods. Those
bins are not searched; a line two bins from a harmonic still is found.

The planted records are those of test_dac_dsd_checks' test of lines between bins (32 samples a period, 64 periods, a
floor of noise), at 48 kHz, so the tenth harmonic is at 15 kHz as in the quiet DSD128 loop of the 48 kHz family."""
import math

import numpy as np
import pytest

from conftest import need_native

from dac.dsd import checks as C
from dac.dsd import profiles as P
from dac.dsd.modulate import modulate
from conftest import run_native_dir  # noqa: E402

FO, U, PERIODS = 48000.0, 32, 64
N = U * PERIODS
T = np.arange(N)
SIGMA = 1e-7
LINE = math.sqrt(2.0 * 10 ** 2.5 * SIGMA ** 2 * 2.0 / N)      # a line 25 dB over the floor's power per bin


def _lines(rec):
    return C._fraction_lines(rec, FO, PERIODS, 1000, C.CHECK3_REPEAT)["fractionLines"]


def _tone(seed=11):
    return 0.5 * np.sin(2 * np.pi * T / U) + SIGMA * np.random.default_rng(seed).standard_normal(N)


def test_a_harmonic_that_holds_still_leaves_nothing_beside_its_bin():
    for db in (0.0, 20.0, 40.0):
        for seed in range(5):
            rec = _tone(seed) + 10 ** (db / 20) * LINE * np.sin(2 * np.pi * 10 * T / U + 0.7)
            assert _lines(rec) == [], (db, seed)


def test_a_harmonic_that_wanders_leaves_no_line_beside_its_bin():
    # the tenth harmonic's size and phase move once over the record: its wander is in the bins either side of 640
    for pm in (0.5, -0.5):
        size = 1.0 + 0.5 * np.cos(2 * np.pi * T / N)
        rec = _tone() + 30 * LINE * size * np.sin(2 * np.pi * 10 * T / U + 0.7 + pm * np.sin(2 * np.pi * T / N))
        assert _lines(rec) == [], pm


def test_a_line_two_bins_from_a_harmonic_is_still_found():
    rec = _tone() + 30 * LINE * np.sin(2 * np.pi * 10 * T / U + 0.7) + LINE * np.sin(2 * np.pi * T * 638 / N + 0.3)
    got = _lines(rec)
    assert len(got) == 1 and abs(got[0]["ratio"] * PERIODS - 638) < 0.15, got
    # and 31/32 of the tone, two bins under the tone itself
    got = _lines(_tone() + LINE * np.sin(2 * np.pi * T * 62 / N + 0.3))
    assert len(got) == 1 and abs(got[0]["ratio"] * PERIODS - 62) < 0.15, got


def test_the_bins_counted_are_the_bins_searched():
    res = C._fraction_lines(_tone(), FO, PERIODS, 1000, C.CHECK3_REPEAT)
    k = np.arange(N // 2 + 1)
    f = k * FO / N
    off = np.abs((k + PERIODS // 2) % PERIODS - PERIODS // 2)
    band = (f >= C.BAND_HZ[0]) & (f <= C.BAND_HZ[1])
    assert res["fractionBins"] == int(np.count_nonzero(band & (off > 1)))
    p = P.profile("quiet", 6144000)                       # its record is this one: 1.5 kHz, 48 kHz, 64 periods
    assert C._band_count(p, PERIODS)[1] == res["fractionBins"] + 1   # (the tone's own bin is counted as searched)


@pytest.fixture
def native(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMBRESCOPE_NATIVE_DIR", run_native_dir())
    from dac import native as NA
    NA.reset()
    need_native("the compiled modulator loop")
    yield
    NA.reset()


def test_the_quiet_dsd128_loop_at_minus_50_db_shows_no_line_beside_its_tenth_harmonic(native):
    # the run of check 3's full form that found a line at 14976.6 Hz (ratio 9.9922, 14.3 dB over the floor): -50 dB
    # SA-CD at 135 degrees, the 56th run of the sweep, read against the full sweep's number of tests
    p = P.profile("quiet", 6144000)
    lv = [v for v in C.CHECK3_LEVELS_DB if v <= p.highest_db_sacd + 1e-9]
    i = lv.index(-50.0) * len(C.CHECK3_PHASES_DEG) + C.CHECK3_PHASES_DEG.index(135.0)
    runs = len(lv) * len(C.CHECK3_PHASES_DEG)
    nh, nf = C._band_count(p, C.CHECK3_PERIODS)
    r = modulate(C._tone(p, -50.0, C.CHECK3_PERIODS, 135.0), p.loop, C._dither(p, 300 + i))
    rec, fo = C._decimated_record(r.bits, p, C.CHECK3_PERIODS)
    ib = C._in_band(rec, fo, C.CHECK3_PERIODS, runs * nh, runs * nf, C.CHECK3_REPEAT, shape=C._shape_of(p))
    assert ib["fractionLines"] == []
