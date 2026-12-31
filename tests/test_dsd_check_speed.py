"""Check 1's search on packed words gives what comparing every bit at every shift gives, and checks 6 and 7 follow the
rate above DSD256 without holding a ten-second run whole [design 5.5, checks 1, 6 and 7]."""
import dataclasses

import numpy as np
import pytest

from conftest import need_native, run_native_dir

from dac.dsd import checks as C
from dac.dsd import patterns as PT
from dac.dsd import pieces as PC
from dac.dsd import profiles as P
from dac.dsd.modulate import modulate
from dac.dsd.reference import ChainLoop, Dither

SECOND_ORDER = ChainLoop(c=(1.0, 0.5), g=(0.0, 0.0))


@pytest.fixture(scope="module", autouse=True)
def native():
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TIMBRESCOPE_NATIVE_DIR", str(run_native_dir()))
        from dac import native as N
        N.reset()
        need_native("the compiled modulator loop")
        yield N
        N.reset()


def _plain(b, p, need):
    starts, lengths = PT._runs(b[:-p] == b[p:])
    ok = lengths >= need
    return starts[ok].tolist(), lengths[ok].tolist()


def _streams():
    rng = np.random.default_rng(11)
    r = lambda n: (rng.random(n) < 0.5).astype(np.uint8)
    yield "random", r(20001)
    yield "constant", np.ones(5000, np.uint8)
    for per in (1, 2, 63, 64, 65, 96, 127, 328, 1000):          # planted, at every sort of place, ends included
        cyc = r(per)
        for lead, copies in ((0, 6), (1, 4), (63, 5), (777, 9)):
            run = np.tile(cyc, max(copies, 700 // per + 1))
            yield f"{per} at {lead}", np.concatenate([r(lead), run, r(301), run[:len(run) // 2], r(64)])
            yield f"{per} at {lead}, to the end", np.concatenate([r(lead), run])
    b = np.tile(r(150), 60)                                       # a cycle that slips now and then
    b[rng.integers(0, b.size, 12)] ^= 1
    yield "slipping", b
    for dc in (0.0, 0.5, 1.0 / 64, 1.0 / 6):                      # an undithered loop's own cycles
        yield f"second order at {dc}", modulate(np.full(30000, dc), SECOND_ORDER, Dither(0.0, 1)).bits
    yield "a dithered loop", modulate(np.zeros(60000), P.profile("quiet", 2822400).loop, Dither(0.25, 1)).bits


def test_the_runs_at_every_shift_are_those_of_a_comparison_bit_by_bit():
    found = 0
    for name, b in _streams():
        runs = PT.ShiftRuns(b)
        assert runs.words is not None
        for p in list(range(1, 400)) + [511, 512, 513, 999, 1000, 1001, 1024, 2000]:
            for need in {max(256, 2 * p), 191, 192, 255}:
                if b.size - p < need:
                    continue
                s, n = runs.at(p, need)
                assert (s.tolist(), n.tolist()) == _plain(b, p, need), (name, p, need)
                found += len(s)
    assert found > 1000


def test_the_shortest_run_that_counts_is_found_wherever_it_starts():
    rng = np.random.default_rng(5)
    for p, need in ((40, 256), (300, 600), (1000, 2000)):
        for at in range(130):
            b = (rng.random(6000) < 0.5).astype(np.uint8)
            for i in range(need):
                b[at + i + p] = b[at + i]
            b[at + need + p] = 1 - b[at + need]                   # ends there ...
            if at:
                b[at - 1] = 1 - b[at - 1 + p]                     # ... and starts there
            s, n = PT.ShiftRuns(b).at(p, need)
            assert (s.tolist(), n.tolist()) == _plain(b, p, need) == ([at], [need]), (p, at)


def test_other_values_and_short_lengths_are_compared_bit_by_bit():
    b = np.tile(np.array([0, 3, 1], np.uint8), 400)
    runs = PT.ShiftRuns(b)
    assert runs.words is None
    assert [v.tolist() for v in runs.at(3, 256)] == [[0], [1197]]
    c = np.tile(np.array([0, 1], np.uint8), 100)
    s, n = PT.ShiftRuns(c).at(2, 10)
    assert (s.tolist(), n.tolist()) == _plain(c, 2, 10)


@pytest.mark.parametrize("rate, times", [(2822400, 1), (6144000, 1), (12288000, 1), (22579200, 2), (49152000, 4)])
def test_check6_follows_the_rate_above_dsd256_only(rate, times):
    assert C.check6_samples(rate) == (4096 * times, 4096 * times)
    assert C.check6_samples(rate, True) == (2048 * times, 4096 * times)


@pytest.mark.parametrize("dc", [None, 0.5])
def test_check7_in_pieces_is_check7_in_one(monkeypatch, dc):
    p = P.profile("high-level", 5644800)
    n = 300 * 4096 + 777
    whole = C.check7_counts(p, samples=n, dc=dc).to_json()
    held = []
    real = PC.modulate

    def spy(source, m, loop, d, *, keep_bits, piece):
        assert m == n and not keep_bits
        return real(lambda a, b: held.append(b - a) or source(a, b), m, loop, d, keep_bits=keep_bits, piece=piece)
    monkeypatch.setattr(C._PC, "modulate", spy)
    monkeypatch.setattr(C, "LONG_RUN_MAX_SAMPLES", 7 * 4096)
    assert C.check7_counts(p, samples=n, dc=dc).to_json() == whole
    assert sum(held) == n and max(held) <= 7 * 4096


def test_check7_runs_ten_seconds_at_the_rates_above_dsd256_and_never_holds_more_than_its_limit(monkeypatch):
    """The limit on what is held at once stays where it was, and applies to a piece; growth is judged once, over the
    whole run's trace."""
    assert C.LONG_RUN_MAX_SAMPLES == 1 << 27
    base = P.profile("high-level", 12288000)

    class Seen(Exception):
        pass
    got = {}

    def spy(source, n, loop, d, *, keep_bits, piece):
        assert not keep_bits and piece <= C.LONG_RUN_MAX_SAMPLES
        got["n"] = n
        raise Seen
    monkeypatch.setattr(C._PC, "modulate", spy)
    for rate in (22579200, 24576000, 45158400, 49152000):
        with pytest.raises(Seen):
            C.check7_counts(dataclasses.replace(base, rate=rate))
        assert got["n"] == round(P.RUN_S * rate)
