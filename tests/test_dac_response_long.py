"""The longest filter the measurement is made for: linear phase, 12 s either side of its peak, read in a window of 15 s from
a 48 kHz file recorded at 192 kHz, without distortion and with it, by a sweep that rises and by one that falls. The truth is
the filter's own formula (tests/response_player.py)."""
import math

import numpy as np
import pytest

import response_player as RP
from dac import response as R
from dac import signals as S
from dac.model import SignalSpec

RATE, FS, START = 48000, 192000, 0.25
LEVELS = (-60.0, -80.0, -90.0, -100.0, -110.0)
A2 = 0.02                                 # a second harmonic at -60 dB of a -20 dBFS sweep
CASES = [("Up", 0.0), ("Up", A2), ("Down", 0.0), ("Down", A2)]


@pytest.fixture(scope="module")
def filt():
    f = RP.Linear(12.0)
    made = f.taps(RATE)                    # (four million taps: made once)
    f.taps = lambda rate: made
    return f


@pytest.mark.parametrize("way,a2", CASES)
def test_a_filter_of_12_s_either_side_is_read_whole_or_said_not_to_be(filt, way, a2):
    params = dict(windowS=15.0, sweeps=1, f1=20.0, lengthS=0.0)
    if way != "Up":
        params["direction"] = way
    sig = S.make(SignalSpec(kind="response", rate=RATE, bits=24, level=-20.0, seed=3, params=params))
    lay = sig.layout
    wave, first = RP.play(sig.codes[:, 0], 24, RATE, filt, a2=a2)
    y = RP.capture(wave, first, RATE, FS, ppm=40.0, noise_v=3e-6, start_s=START, seconds=lay.end_mark[1] / RATE + 0.5 - START)
    del wave
    r = R.analyse(y, 1e-7 * np.random.default_rng(0).normal(size=len(y)), FS, lay, START * RATE, LEVELS, channels=("L",))
    assert not r.broken, r.broken
    c = r.channels["L"]
    assert c.floor_db < -112.0
    clean, other = ("after", "before") if way == "Up" else ("before", "after")
    signs = {"before": -1, "after": 1}
    second = lay.sweep_s * math.log(2) / math.log(lay.f2 / lay.f1)
    for t in c.times:
        truth = filt.truth(t.level_db, RATE, 1)
        if t.over_floor_db < 6.0:
            assert getattr(t, clean + "_why") == R.BELOW_FLOOR
            continue
        # the side no copy falls on: every time is the filter's own
        assert getattr(t, clean + "_s") == pytest.approx(truth, abs=getattr(t, clean + "_tol_s") + 1e-3), t.level_db
        # the other: the filter's own, or no time and the harmonic that stands in its way; never a shorter one
        v, why = getattr(t, other + "_s"), getattr(t, other + "_why")
        assert (v is None and "not given: " in why) or v == pytest.approx(truth, abs=getattr(t, other + "_tol_s") + 1e-3), (t.level_db, v)
    if a2:
        e = next(e for e in c.echoes if e["order"] == 2)
        assert e["atMs"] == pytest.approx(1000 * second, abs=2.0) and e["side"] == other
    assert signs[clean] in (-1, 1)
