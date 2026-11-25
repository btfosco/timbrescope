"""The smallest slip a record could have shown holds wherever in the blocks the slip falls [design 7.3; design 0,
rule 2].

A slip inside a block splits its step into two parts, the block reading between the two sides. Where the record holds
two blocks or more beyond that block on each side, the two parts are tried together; nearer either end they are judged
one by one, each about half the slip, and a record of four blocks has no such place at all. A fit made from the record
takes part of a lasting step into its ratio and drift as well. So "confirmed", which says a slip of one frame would have
shown, was given where a slip of one frame half way into the second of four blocks shows nothing: 20.83 us against a
threshold of 14.4 us leaves two half steps of 10.42 us.

Here a slip of one frame at 48 kHz is placed at the blocks' edges, a quarter, half and three quarters of the way into
each, and near both ends of the blocks read (no nearer than half a block, where less than half of any slip can show:
the program's own limit, said in the report), against the true clock and against a fit made from the record. Where the
record says a slip of one frame would have shown, it must not read "confirmed".
"""
import math

import numpy as np
import pytest

from dac import model as M
from dac.clock import blocks as BK

FS = 48000
RATE = 48000
F_TONE = 997.0
CYCLE = FS / F_TONE
BLK = int(round(round(0.17 * FS / CYCLE) * CYCLE))
TRUTH = M.ClockFit.of(FS, RATE, source="truth")


def _record(nb, at, frames=1, noise=1e-5, seed=0):
    k = np.arange(nb * BLK, dtype=float)
    tau = k / FS - np.where(k >= at, frames / RATE, 0.0)
    rng = np.random.default_rng(seed)
    return np.cos(2 * math.pi * F_TONE * tau + 0.3) + noise * rng.standard_normal(len(k))


def _own_fit(nb, at, frames=1):
    """A fit made from the record, as its ratio and drift take in a lasting step: the step in time fitted over every
    frame with a phase, a slope and a curve (what the waveform fit's ratio and drift do with it, small angles)."""
    n = nb * BLK
    s = np.arange(n, dtype=float) / FS
    step = np.where(np.arange(n) >= at, -frames / RATE, 0.0)
    X = np.stack([np.ones(n), s, s * s], axis=1)
    c = np.linalg.lstsq(X, step, rcond=None)[0]
    return M.ClockFit(FS, RATE, (float(c[0]), 1.0 + float(c[1]), float(c[2])), source="own")


def _density_for(nb, thr_s):
    """The noise density, given to the check, that sets its threshold to thr_s on a clean record of nb blocks."""
    probe = 1e-3
    rep = BK.block_check(_record(nb, nb * BLK + 1), FS, F_TONE, TRUTH, block_s=BLK / FS, density_v_rthz=probe)
    return probe * thr_s / rep.threshold_s


def _places(nb):
    for b in range(nb):
        for frac in (0.0, 0.25, 0.5, 0.75):
            if (b == 0 and frac < 0.5) or (b == nb - 1 and frac > 0.5):
                continue                                   # within half a block of an end
            yield b, frac, int(round((b + frac) * BLK))


@pytest.mark.parametrize("nb", [4, 8])
@pytest.mark.parametrize("own", [False, True])
def test_one_frame_is_never_confirmed_away(nb, own):
    # the claim's threshold: 14.4 us, so the old smallest slip was 19.2 us, under one frame (20.83 us)
    dens = _density_for(nb, 14.4e-6)
    for b, frac, at in _places(nb):
        fit = _own_fit(nb, at) if own else TRUTH
        rep = BK.block_check(_record(nb, at), FS, F_TONE, fit, block_s=BLK / FS, density_v_rthz=dens,
                             fitted=2 if own else 0)
        assert rep.word != "confirmed", (b, frac, rep.smallest_slip_s, rep.text)
        if rep.smallest_slip_s < rep.frame_s:
            assert rep.flagged, (b, frac, rep.text)


@pytest.mark.parametrize("nb", [4, 8, 17])
def test_where_one_frame_is_confirmed_a_slip_of_one_frame_shows_everywhere(nb):
    # a threshold low enough for the record to vouch for one frame: clean, it is confirmed; a frame lost at any of
    # the places is flagged
    dens = _density_for(nb, 2e-6)
    clean = BK.block_check(_record(nb, nb * BLK + 1), FS, F_TONE, TRUTH, block_s=BLK / FS, density_v_rthz=dens)
    assert clean.word == "confirmed", clean.text
    assert clean.smallest_slip_s < clean.frame_s
    assert "half a block" in clean.text
    for b, frac, at in _places(nb):
        rep = BK.block_check(_record(nb, at), FS, F_TONE, TRUTH, block_s=BLK / FS, density_v_rthz=dens)
        assert rep.word != "confirmed" and rep.flagged, (b, frac, rep.text)


# Between the places tried. With a fit made from the record, how far over the threshold a slip must be changes along a
# block, and not only at the four places once tried: on four blocks a slip a third of the way into the second needs
# about 36 thresholds where the places tried gave 13.8, so "confirmed" vouched for one frame where one frame there
# showed nothing. The smallest slip must hold at every place, here every 48th of a block, and the report says what it tried.

def _departures(nb, x, fitted, share, blk=BLK):
    """A slip of one threshold at x blocks into nb blocks of blk frames, read against a fit made from the record that
    took `share` of it into its phase and `fitted` timing terms (a least-squares fit over every frame), as the block
    check reads them, without noise."""
    b = min(int(math.floor(x)), nb - 1)
    d = (np.arange(nb) > b).astype(float)
    d[b] = 1.0 - (x - b)
    if fitted:
        n = nb * blk
        k = np.arange(n, dtype=float)
        u = (k - (n - 1) / 2.0) / n
        X = np.stack([u ** p for p in range(1 + fitted)], axis=1)
        step = (np.arange(n) >= int(round(x * blk))).astype(float)
        c = np.linalg.lstsq(X, step, rcond=None)[0]
        absorbed = X @ c
        d = d - share * absorbed.reshape(nb, blk).mean(axis=1)
    return d


def _need(d, single):
    """How many thresholds the slip must be to be flagged, to a per cent (inf over 1000)."""
    lo, hi = 1.0, 1.0
    while not BK._slip_shows(d, 1.0 / hi, single):
        lo, hi = hi, hi * 1.25
        if hi > 1000:
            return math.inf
    while hi / lo > 1.005:
        mid = math.sqrt(lo * hi)
        lo, hi = (lo, mid) if BK._slip_shows(d, 1.0 / mid, single) else (mid, hi)
    return hi


@pytest.mark.parametrize("nb,fitted,single", [(4, 2, False), (4, 1, False), (4, 2, True), (5, 2, False),
                                               (6, 2, False), (8, 1, False), (12, 2, False), (17, 2, False)])
def test_the_weakest_place_holds_between_the_places_tried(nb, fitted, single):
    reported = BK._weakest_place(nb, single, fitted, 1.0, 0, nb * BLK, BLK)
    worst, where = 1.0, None
    for i in range(nb * 48 + 1):
        x = i / 48.0
        if x < 0.5 or x > nb - 0.5:
            continue
        v = _need(_departures(nb, x, fitted, 1.0), single)
        if v > worst:
            worst, where = v, x
    # within the two searches' precision (a per cent each)
    assert reported >= worst / 1.02, (reported, worst, where)


def test_one_frame_between_the_places_tried_is_never_confirmed_away():
    # four blocks, a fit made from the record. Thresholds of 1 us and 0.4 us: the one leaves one frame about 21
    # thresholds, under the 36 a slip a third of the way into the second block needs; the other 52, over it
    nb = 4
    clean = _record(nb, nb * BLK + 1)
    probe = 1e-3
    rep = BK.block_check(clean, FS, F_TONE, TRUTH, block_s=BLK / FS, density_v_rthz=probe, fitted=2)
    confirmed = 0
    for thr in (1.0e-6, 0.4e-6):
        dens = probe * thr / rep.threshold_s
        ok = BK.block_check(clean, FS, F_TONE, TRUTH, block_s=BLK / FS, density_v_rthz=dens, fitted=2)
        if ok.word != "confirmed":
            assert ok.smallest_slip_s > ok.frame_s, ok.text
            continue
        confirmed += 1
        for i in range(12, nb * 24 - 11):
            at = int(round(i / 24.0 * BLK))
            r = BK.block_check(_record(nb, at), FS, F_TONE, _own_fit(nb, at), block_s=BLK / FS, density_v_rthz=dens,
                               fitted=2)
            assert r.word != "confirmed" and r.flagged, (thr, i / 24.0, ok.smallest_slip_s, r.text)
        # and the report says what it tried, not that a slip would have shown anywhere
        assert "anywhere" not in ok.text, ok.text
        assert "every place tried" in ok.text, ok.text
    assert confirmed, "neither threshold let the record vouch for one frame"


def test_a_slip_not_shown_at_the_largest_size_tried_is_not_said_to_escape_at_any_size(monkeypatch):
    # the sizes tried end somewhere (69 thresholds): past the last, nothing was tried, and a larger slip may well show
    monkeypatch.setattr(BK, "SLIP_SHARES", (1.25, 1.5625))
    BK._weakest_place.cache_clear()
    try:
        nb = 4
        rep = BK.block_check(_record(nb, nb * BLK + 1), FS, F_TONE, TRUTH, block_s=BLK / FS, density_v_rthz=1e-6,
                             fitted=2)
        assert rep.word == "cannot tell", rep.text
        assert not math.isfinite(rep.smallest_slip_s)
        assert "at any size" not in rep.text, rep.text
        assert "1.6 times" in rep.text, rep.text
        assert math.isfinite(_need(_departures(nb, 4.0 / 3.0, 2, 1.0), False))
    finally:
        BK._weakest_place.cache_clear()
