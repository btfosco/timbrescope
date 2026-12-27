"""How far the impulse and step response's figures differ between two recordings of the same filter (docs/api.md, the
Guide): two noisy recordings held against each other, never against one without noise. Files played through filters planted
by a formula (tests/response_player.py), on clocks off by up to 100 ppm and drifting, in white noise and in interference
that repeats in step with the sweeps, one sweep and four averaged. Two times of one level differ by no more than the two
tolerances they are given with; two step figures by no more than theirs; and TABLE is what the times differed by at most, by
how far their level stands over the floor."""
import numpy as np
import pytest

import response_player as RP
from dac import response as R
from dac import signals as S
from dac.model import SignalSpec

START = 0.25
LEVELS = tuple(float(v) for v in range(-20, -112, -4))
# (volts RMS of white noise in 20 kHz, volts of each line that repeats in step)
NOISES = {"white": [(2.4e-5, 0.0), (2.4e-4, 0.0)], "lines in step": [(3e-6, 4e-5), (3e-6, 4e-4)]}
CLOCKS = ((-100.0, 0.02, 0.9), (30.0, -0.02, 2.1), (100.0, 0.0, 4.4))
FILTERS = {"linear phase": lambda: RP.Linear(0.2), "minimum phase": RP.MinimumPhase, "ringing": lambda: RP.Ringing(0.1, 0.01, 15000.0)}
CASES = [(48000, 96000, 1), (48000, 96000, 4), (44100, 192000, 1)]
# The most two runs' envelopes differ by, dB, at a level this far over the floor (dB, to the next line's).
TABLE = {6.0: 2.5, 10.0: 1.6, 20.0: 0.5, 30.0: 0.2, 40.0: 0.1}


def over_words(over):
    return max(k for k in TABLE if k <= over + 1e-9)


@pytest.mark.parametrize("kind", NOISES)
@pytest.mark.parametrize("rate,fs,sweeps", CASES)
@pytest.mark.parametrize("name", FILTERS)
def test_two_noisy_runs_differ_by_no_more_than_the_tolerances_stated(name, rate, fs, sweeps, kind):
    filt = FILTERS[name]()
    sig = S.make(SignalSpec(kind="response", rate=rate, bits=24, level=-20.0, seed=3,
                            params=dict(windowS=0.25, sweeps=sweeps, lengthS=2.0 if sweeps > 1 else 4.0)))
    lay = sig.layout
    wave, first = RP.play(sig.codes[:, 0], 24, rate, filt)
    seconds = lay.end_mark[1] / rate + 0.5 - START
    each = (lay.sweeps[1][0] - lay.sweeps[0][0]) / rate if sweeps > 1 else 5.0

    def read(noise, line, seed, ppm, drift, phase):
        # (whole cycles from sweep to sweep: averaging lowers none of it)
        lines = [(round(hz * each) / each * (1 + ppm * 1e-6), line, phase * (i + 1)) for i, hz in enumerate((1000.0, 8000.0))]
        y = RP.capture(wave, first, rate, fs, ppm=ppm, drift=drift, noise_v=noise, start_s=START, seconds=seconds, seed=seed,
                       lines=lines if line else ())
        got = R.analyse(y, y, fs, lay, START * rate, LEVELS, channels=("L",))
        assert not got.broken, got.broken
        return got.channels["L"]

    held, worst = 0, {}
    for noise, line in NOISES[kind]:
        runs = [read(noise, line, seed, *c) for seed, c in enumerate(CLOCKS, 1)]
        for i, a in enumerate(runs):
            for b in runs[:i]:
                assert abs(a.floor_db - b.floor_db) < 3.0
                for k in a.step:
                    if a.step[k] is not None and b.step[k] is not None:
                        assert abs(a.step[k] - b.step[k]) <= a.step_tol[k] + b.step_tol[k], (noise, line, k, a.step, b.step)
                for t, u in zip(a.times, b.times):
                    for side, sign in (("before", -1), ("after", 1)):
                        v, w = getattr(t, side + "_s"), getattr(u, side + "_s")
                        if v is None or w is None or getattr(t, side + "_own") or getattr(u, side + "_own"):
                            continue
                        lo, hi = (t, u) if v < w else (u, t)
                        assert abs(v - w) <= getattr(lo, side + "_more_s") + getattr(hi, side + "_less_s"), \
                            (noise, line, t.level_db, t.over_floor_db, side, v, w)
                        for x, z in ((t, v), (u, w)):
                            truth = filt.truth(x.level_db, rate, sign)
                            if name != "minimum phase" and truth > 1e-3:
                                assert -getattr(x, side + "_less_s") - 3e-5 <= truth - z <= getattr(x, side + "_more_s") + 3e-5
                        # by how much the envelope itself moved: the time's difference times its fall there (dB/s)
                        if name == "ringing":
                            k = over_words(min(t.over_floor_db, u.over_floor_db))
                            d = abs(v - w) * 20.0 / np.log(10.0) / filt.tau
                            worst[k] = max(worst.get(k, 0.0), d)
                        held += 1
    assert held > 20, "too few times to say anything"
    for k, d in worst.items():
        assert d <= TABLE[k], (k, worst)
