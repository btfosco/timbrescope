"""How far the impulse and step response's figures differ between two recordings of the same filter (docs/api.md, the
Guide): two noisy recordings held against each other, never against one without noise. Files played through filters planted
by a formula (tests/response_player.py), on clocks off by up to 100 ppm and drifting, in white noise and in interference
that repeats in step with the sweeps, one sweep and four averaged. The other run's time of a level lies within what either
run says another may read, that run's tolerance alone and never the sum of the two; so do the step's figures; and TABLE is
what the times differed by at most, by how far their level stands over the floor."""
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


def recorded(sig, wave, first, fs, **kw):
    lay = sig.layout
    y = RP.capture(wave, first, lay.rate, fs, start_s=START, seconds=lay.end_mark[1] / lay.rate + 0.5 - START, **kw)
    got = R.analyse(y, y, fs, lay, START * lay.rate, LEVELS, channels=("L",))
    assert not got.broken, got.broken
    return got.channels["L"]


@pytest.mark.parametrize("kind", NOISES)
@pytest.mark.parametrize("rate,fs,sweeps", CASES)
@pytest.mark.parametrize("name", FILTERS)
def test_two_noisy_runs_differ_by_no_more_than_the_tolerances_stated(name, rate, fs, sweeps, kind):
    filt = FILTERS[name]()
    sig = S.make(SignalSpec(kind="response", rate=rate, bits=24, level=-20.0, seed=3,
                            params=dict(windowS=0.25, sweeps=sweeps, lengthS=2.0 if sweeps > 1 else 4.0)))
    lay = sig.layout
    wave, first = RP.play(sig.codes[:, 0], 24, rate, filt)
    each = (lay.sweeps[1][0] - lay.sweeps[0][0]) / rate if sweeps > 1 else 5.0

    def read(noise, line, seed, ppm, drift, phase):
        # (whole cycles from sweep to sweep: averaging lowers none of it)
        lines = [(round(hz * each) / each * (1 + ppm * 1e-6), line, phase * (i + 1)) for i, hz in enumerate((1000.0, 8000.0))]
        return recorded(sig, wave, first, fs, ppm=ppm, drift=drift, noise_v=noise, seed=seed, lines=lines if line else ())

    held, worst = 0, {}
    for noise, line in NOISES[kind]:
        runs = [read(noise, line, seed, *c) for seed, c in enumerate(CLOCKS, 1)]
        for i, a in enumerate(runs):
            for b in runs[:i]:
                assert abs(a.floor_db - b.floor_db) < 3.0
                for k in a.step:
                    if a.step[k] is not None and b.step[k] is not None:
                        assert abs(a.step[k] - b.step[k]) <= min(a.step_tol[k], b.step_tol[k]) + 1e-9, (noise, line, k, a.step, b.step)
                for t, u in zip(a.times, b.times):
                    for side, sign in (("before", -1), ("after", 1)):
                        v, w = getattr(t, side + "_s"), getattr(u, side + "_s")
                        if v is None or w is None or getattr(t, side + "_own") or getattr(u, side + "_own"):
                            continue
                        lo, hi = (t, u) if v < w else (u, t)
                        assert abs(v - w) <= min(getattr(lo, side + "_more_s"), getattr(hi, side + "_less_s")), \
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


def wandering(seed, size):
    """A clock whose rate walks at random: `size` ppm in a second. How far it has run ahead by second s, s."""
    rng = np.random.default_rng(100 + seed)
    ahead = np.cumsum(np.cumsum(rng.normal(0.0, size * 0.1, 6000))) * 0.01 * 1e-6
    return lambda s: np.interp(s, 0.01 * np.arange(6000), ahead)


@pytest.mark.parametrize("sweeps,size", [(1, 0.0), (1, 0.03), (4, 0.03), (2, 0.1)])
@pytest.mark.parametrize("name", FILTERS)
def test_a_second_run_stays_within_what_the_first_says_over_seeds_and_clocks(name, sweeps, size):
    """Six runs of one filter, each on a clock that walks its own way, with a coupling capacitor in the DAC so that there is a
    sag to read: every one of the others within what each says another run may read."""
    sig = S.make(SignalSpec(kind="response", rate=48000, bits=24, level=-20.0, seed=3,
                            params=dict(windowS=0.25, sweeps=sweeps, lengthS=3.0)))
    wave, first = RP.play(sig.codes[:, 0], 24, 48000, FILTERS[name]())
    runs = [recorded(sig, wave, first, 96000, ppm=20.0 * seed, noise_v=1e-4, highpass_hz=1.5, seed=seed,
                     wander=wandering(seed, size) if size else None) for seed in range(1, 7)]
    times, steps, out = 0, set(), []
    for i, a in enumerate(runs):
        for j, b in enumerate(runs):
            if i == j:
                continue
            for k, v in a.step.items():
                if v is not None and b.step[k] is not None:
                    steps.add(k)
                    if abs(b.step[k] - v) > a.step_tol[k] + 1e-9:
                        out.append((i, j, k, v, a.step_tol[k], b.step[k]))
            for t, u in zip(a.times, b.times):
                for side in ("before", "after"):
                    v, w = getattr(t, side + "_s"), getattr(u, side + "_s")
                    if v is None or w is None:
                        continue
                    times += 1
                    less, more = getattr(t, side + "_less_s"), getattr(t, side + "_more_s")
                    if not -less <= w - v <= more:
                        out.append((i, j, t.level_db, t.over_floor_db, side, v, less, more, w))
    assert not out, out
    assert times > 100 and {"stepOvershootPct", "stepRiseUs", "stepSagPct"} <= steps
    assert name != "ringing" or "ringKhz" in steps


def test_a_tolerance_is_no_wider_than_the_noise_asks():
    """A tolerance that holds because it is wide says nothing: at a level 30 dB over the floor of a filter that rings by a
    formula, 0.5 dB of its fall at most, and three times that at 20 dB."""
    filt = RP.Ringing(0.1, 0.01, 15000.0)
    sig = S.make(SignalSpec(kind="response", rate=48000, bits=24, level=-20.0, seed=3, params=dict(windowS=0.25, sweeps=1, lengthS=3.0)))
    wave, first = RP.play(sig.codes[:, 0], 24, 48000, filt)
    c = recorded(sig, wave, first, 96000, ppm=20.0, noise_v=1e-4, seed=1)
    seen = 0
    for t in c.times:
        if t.after_s is not None and t.over_floor_db >= 20.0:
            seen += 1
            assert (t.after_less_s + t.after_more_s) / 2 * 20.0 / np.log(10.0) / filt.tau < (0.5 if t.over_floor_db >= 30.0 else 1.5), t
    assert seen >= 3
