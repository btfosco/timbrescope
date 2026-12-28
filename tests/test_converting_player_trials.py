"""How often the lasting-shift test of a converting player's records (dac.pathcheck, issue 7) is wrong: seeded trials.

The records are made as the bench's were: a 997 Hz tone of 3.1 V at -1 dBFS and the same noise at every level, white (50 nV per
root hertz) and rising below 3 kHz; an input offset that settles by 60 to 170 uV over the first tenths of a second and then moves
by some 30 uV; a clock that is off by up to 2 parts in a billion after the fit, drifts and wanders slowly by up to 0.2 ns. Lengths
of 0.5 to 10 s and the ladder's levels. What was planted is known without the code under test. docs/api.md quotes the figures."""
import math

import numpy as np
import pytest

from dac import pathcheck as PC
from dac import signals
from dac.clock import fit as CF
from dac.clock import resample as R
from dac.model import Capture, GridRecord, Part, spec

FS, RATE, HZ = 88200, 44100, 997.0
SENT = signals.make(spec("sine", RATE, freq=HZ, level=-1.0))
LENGTHS = (0.5, 1.0, 2.0, 5.0, 10.0)
LEVELS = (0.0, -1.0, -3.0, -6.0, -10.0, -20.0)          # dBFS: the ladder's
SHIFTS = (22.1e-9, 50e-9, 100e-9, 709e-9)


def noise(rng, n, fs=FS):
    """The recordings' noise: 50 nV per root hertz, its power doubled at 3 kHz and rising as 1/f below, down to 200 Hz."""
    f = np.fft.rfftfreq(n, 1.0 / fs)
    d = 50e-9 * np.sqrt(1.0 + 3000.0 / np.maximum(f, 200.0)) * math.sqrt(n * fs / 2.0) / math.sqrt(2.0)
    return np.fft.irfft(d * (rng.normal(size=len(f)) + 1j * rng.normal(size=len(f))), n)


def offset(rng, t):
    x = -rng.uniform(60e-6, 170e-6) * np.exp(-t / rng.uniform(0.1, 0.4))
    for _ in range(2):
        x = x + rng.uniform(0, 20e-6) * np.sin(2 * np.pi * (rng.uniform(0.3, 1.0) * t + rng.uniform()))
    return x


def late(rng, t):
    """The clock's own timing: an offset and a drift, and a slow wander."""
    T = t[-1]
    x = rng.uniform(-2e-9, 2e-9) * t + rng.uniform(-1e-9, 1e-9) * (t / T) ** 2
    for _ in range(3):
        x = x + rng.uniform(0, 0.1e-9) * np.sin(2 * np.pi * (rng.uniform(0.2, 1.5) * t + rng.uniform()))
    return x


def record(seed, seconds=2.0, level=-1.0, slip=0.0, share=0.5, both=False):
    """One record on the grid, its tone shifted by `slip` seconds from `share` of its length on; each channel its own (both), or
    one for the two."""
    rng = np.random.default_rng(seed)
    n = int(round(seconds * FS))
    t = np.arange(n) / FS
    tt = t - late(rng, t) - np.where(t >= share * seconds, slip, 0.0)
    tone = 3.1 * 10 ** ((level + 1.0) / 20.0) * np.cos(2 * np.pi * HZ * tt + rng.uniform(0, 2 * np.pi))
    x = [tone + noise(rng, n) + offset(rng, t) for _ in range(1 + both)]
    period = FS if seconds >= 2.0 else n // 2                    # (half a shorter one holds no whole cycles: only its timing is asked)
    fit = CF.unity(FS, RATE)
    return Part("ladder:-1", SENT.spec, SENT, Capture(FS, x[0], x[-1], 0, False, SENT.spec, SENT.digest, meta={}),
                GridRecord(fs=FS, left=x[0], right=x[-1], period=period, periods=n // period, fit=fit, start_t=0.0))


def timed(part, ch="L"):
    return PC._lasting_shift(part, ch)


def alarms(length, count, base=0):
    """(records whose tone is called shifted, those by 100 ns or more, records) among `count` with nothing planted."""
    got = [timed(record([base, int(length * 10), i], length, LEVELS[i % len(LEVELS)])) for i in range(count)]
    return (sum(bool(g.get("shifted")) for g in got), sum(bool(g.get("shifted")) and abs(g["shiftS"]) >= PC.PERIOD_SLIP_FAILS_S for g in got),
            sum(bool(g["available"]) for g in got))


def misses(slip, length, count, level=None, base=1):
    """(records whose planted shift is not called one, records), at a place in the middle nine tenths."""
    n = 0
    for i in range(count):
        rng = np.random.default_rng([base, 99, i])
        got = timed(record([base, int(length * 10), i], length, LEVELS[i % len(LEVELS)] if level is None else level, slip if i % 2 else -slip,
                           rng.uniform(0.05, 0.95)))
        n += not got["shifted"]
    return n, count


def missed_at_what_is_said_to_show(length, count, base=2):
    """(records whose planted shift, of just the size that the same record without it says would show, is not found, records)."""
    n = 0
    for i in range(count):
        seed, level = [base, int(length * 10), i], LEVELS[i % len(LEVELS)]
        shows = timed(record(seed, length, level))["wouldShowS"]
        share = np.random.default_rng([base, 98, i]).uniform(0.05, 0.95)
        n += not timed(record(seed, length, level, shows if i % 2 else -shows, share))["shifted"]
    return n, count


def sizes(count, base=3):
    """[(slip planted, slip the fit finds, the most it leaves room for)] of the flagged periods among `count` records of two
    periods with a slip of 60 to 250 ns so near an end that they are flagged."""
    out = []
    for i in range(count):
        rng = np.random.default_rng([base, 97, i])
        slip, share = rng.uniform(60e-9, 250e-9) * rng.choice((-1, 1)), rng.uniform(0.0012, 0.15)
        part = record([base, i], 2.0, LEVELS[i % len(LEVELS)], slip, share if i % 2 else 1.0 - share)
        pb = PC._period_bursts(part, "L")
        if pb["flagged"]:
            got = PC._period_size(part, "L")
            if got["hits"]:
                out.append((abs(slip), got["slipS"], got["mostS"]))
    return out


@pytest.mark.parametrize("block", range(2))
@pytest.mark.parametrize("length", LENGTHS)
def test_records_without_a_shift_are_not_called_shifted(length, block):
    """Under 1 in 1,000: none in these 2,500."""
    called, large, tested = alarms(length, 250, base=100 + block)
    print(f"{length:g} s: {called} of {tested} records without a shift called shifted, {large} by 100 ns or more")
    assert tested == 250 and called == 0 and large == 0


@pytest.mark.parametrize("length", LENGTHS)
def test_a_lost_device_frame_is_never_missed_nor_a_smaller_shift_at_the_ladder_s_levels(length):
    got = {slip: misses(slip, length, 50) for slip in SHIFTS}
    print(f"{length:g} s: missed " + ", ".join(f"{n} of {of} shifts of {slip * 1e9:.0f} ns" for slip, (n, of) in got.items()))
    assert got[709e-9][0] == 0 and got[100e-9][0] == 0 and max(n for n, _ in got.values()) <= 1, got


@pytest.mark.parametrize("length", LENGTHS[:4])
def test_a_shift_of_the_size_that_is_said_to_show_is_found(length):
    n, of = missed_at_what_is_said_to_show(length, 100)
    assert n <= 0.03 * of


def test_a_slip_s_size_errs_by_the_clock_s_own_wander_and_the_noise():
    """The most a slip could be is never under it by more than the clock moves between two periods."""
    got = sizes(80)
    assert len(got) > 60
    for slip, found, most in got:
        assert abs(found - slip) < 5e-9 and -2e-9 < most - slip < 15e-9, (slip, found, most)


def test_a_lost_device_frame_fails_the_check_wherever_it_lies():
    """The whole check, the player stated as converting: from the first judged block to the last, at every level of the ladder;
    and the same records without it don't fail."""
    from test_converting_player_periods import _judged
    edge = (PC.BURST_EDGE_BLOCKS * 0.001 + 0.0005) / 2.0
    for i in range(48):
        rng = np.random.default_rng([4, i])
        share = (edge, 1.0 - 2 * edge)[i // 2 % 2] if i < 12 else rng.uniform(edge, 1.0 - 2 * edge)
        level = LEVELS[i % len(LEVELS)]
        got = _judged(record([4, i], 2.0, level, 709e-9 if i % 2 else -709e-9, share, both=True))[0]
        assert got.word == "failed", (i, share, level, got.detail)
        assert _judged(record([4, i], 2.0, level, both=True))[0].word != "failed", (i, level)
