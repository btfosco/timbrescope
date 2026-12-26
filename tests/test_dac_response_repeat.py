"""How far the impulse and step response's figures move from one recording to the next (docs/api.md, the Guide): files
played through filters planted by a formula (tests/response_player.py), on clocks off by up to 100 ppm and drifting, in
noise of three sizes. Every ringing time stays within the tolerance the result gives with it, of the filter's own; the
step figures within the table below, by the floor of the envelope."""
import numpy as np
import pytest

import response_player as RP
from dac import response as R
from dac import signals as S
from dac.model import SignalSpec

RATE, FS, START = 48000, 96000, 0.25
LEVELS = (-20.0, -30.0, -40.0, -50.0, -60.0, -70.0, -80.0, -90.0, -100.0)
# the noise (V RMS, 20 kHz) and the step figures' largest move with the floor it gives: %, us, kHz, %
# (the rise time's in percent of itself: a slower filter's moves by more)
STEP = {2.4e-5: (-100.0, dict(stepOvershootPct=0.02, stepRiseUs=0.1, ringKhz=0.002, stepSagPct=0.05)),
        8e-5: (-90.0, dict(stepOvershootPct=0.04, stepRiseUs=0.3, ringKhz=0.002, stepSagPct=0.4)),
        2.4e-4: (-80.0, dict(stepOvershootPct=0.06, stepRiseUs=1.0, ringKhz=0.005, stepSagPct=0.7))}
CLOCKS = ((-100.0, 0.02), (30.0, -0.02), (100.0, 0.0))
FILTERS = {"linear phase": lambda: RP.Linear(0.2), "minimum phase": RP.MinimumPhase, "ringing": lambda: RP.Ringing(0.1, 0.01, 15000.0)}


@pytest.mark.parametrize("name", FILTERS)
def test_every_figure_repeats_within_the_tolerance_stated(name):
    filt = FILTERS[name]()
    sig = S.make(SignalSpec(kind="response", rate=RATE, bits=24, level=-20.0, seed=3,
                            params=dict(windowS=0.25, sweeps=1, lengthS=4.0)))
    lay = sig.layout
    wave, first = RP.play(sig.codes[:, 0], 24, RATE, filt)
    seconds = lay.end_mark[1] / RATE + 0.5 - START

    def read(noise, seed, ppm, drift):
        y = RP.capture(wave, first, RATE, FS, ppm=ppm, drift=drift, noise_v=noise, start_s=START, seconds=seconds, seed=seed)
        quiet = 1e-7 * np.random.default_rng(0).normal(size=len(y))
        got = R.analyse(y, quiet, FS, lay, START * RATE, LEVELS, channels=("L",))
        assert not got.broken, got.broken
        return got.channels["L"]

    still = read(0.0, 1, 0.0, 0.0)
    held = 0
    for noise, (floor, step) in STEP.items():
        for seed, (ppm, drift) in enumerate(CLOCKS, 1):
            c = read(noise, seed, ppm, drift)
            assert c.floor_db < floor
            for k, most in step.items():
                if still.step.get(k) is not None:
                    most_k = most / 100.0 * still.step[k] if k == "stepRiseUs" else most
                    assert abs(c.step[k] - still.step[k]) <= most_k + 1e-9, (noise, k)
            for t, t0 in zip(c.times, still.times):
                for side, sign in (("before", -1), ("after", 1)):
                    v, tol = getattr(t, side + "_s"), getattr(t, side + "_tol_s")
                    if v is None or getattr(t, side + "_own") or t.over_floor_db < 6.0:
                        continue
                    assert abs(v - getattr(t0, side + "_s")) <= tol, (noise, seed, t.level_db, side)
                    # (the formulas hold from 1 ms out; the minimum-phase filter's is known to a cycle of its ring alone)
                    if name != "minimum phase" and filt.truth(t.level_db, RATE, sign) > 1e-3:
                        assert abs(v - filt.truth(t.level_db, RATE, sign)) <= tol + 2e-5, (noise, seed, t.level_db, side)
                    held += 1
    assert held > (20 if name == "minimum phase" else 40), "too few times to say anything"
