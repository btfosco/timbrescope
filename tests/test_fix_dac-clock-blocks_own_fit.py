"""The gate on a record whose clock fit was made from the record itself [design 8.4; design errata E16].

A part timed by its own lines (dac.run's own fit) has its ratio and drift fitted over the same frames its blocks are
read from. That takes part of the blocks' scatter with them: sigma squared keeps less of it, with fewer degrees of
freedom, than a fit made elsewhere leaves. Read as if the fit came from elsewhere (the record's own phase only taken
off), the gate's chi-square point stands too high and a clean clock passes it far less often than the rate it states.

- Five blocks with the ratio and drift fitted over exactly their frames: the blocks alone (the linearised model of the
  fit by block phases) leave rank two, not four; with the frames inside each block counted too, the fit leaves about
  2.2 of their scatter. block_check's blocks kept and degrees of freedom are those of the frame-by-frame model,
  checked here against it worked out independently with every frame's least squares written out.
- Records of a tone in white noise, each timed afresh by dac.clock.fit from its own frames, near the 1 kHz USB line
  (997 Hz) and away from it (3001 Hz): sigma squared averages the blocks kept over the blocks, and the gate fires at
  the rate it states (within 35 %), where read as a fit from elsewhere it fires under half as often.
- The same tone on both channels, fitted together: each channel's tone gave half of the fit, and the gate, told so,
  fires at its rate.
"""
import math

import numpy as np
import pytest

from dac import model as M
from dac.clock import blocks as BK
from dac.clock import fit as F

FS = 16000                       # a lower rate than the analyzer's keeps the records quick; the blocks are as long
REC_S = 0.9                      # five blocks of 0.17 s (whole cycles of the tone)
NOISE_V = 1e-3


def _line(freq, ch="L"):
    return M.Line(freq, 1, 1.0, 0.0, ch)


def _tone(rng, freq, n, ph):
    k = np.arange(n)
    return np.cos(2 * math.pi * freq * (1 + 3e-6) * k / FS + ph) + NOISE_V * rng.standard_normal(n)


def _kept_by_frames(nb, blk, n_fit, off=0, terms=3):
    """Blocks kept and degrees of freedom, worked out frame by frame: each block's phase error the mean of its
    frames', a least-squares fit of phase, ratio and drift (terms) over the n_fit frames taken off them, then the
    blocks' mean."""
    u = (np.arange(n_fit) - (n_fit - 1) / 2.0) / n_fit
    X = np.vander(u, terms, increasing=True)
    B = np.zeros((nb, n_fit))
    for b in range(nb):
        B[b, off + b * blk:off + (b + 1) * blk] = 1.0 / blk
    R = B - (B @ X) @ np.linalg.solve(X.T @ X, X.T)          # each block's error less the fit's, per frame
    C = blk * (R @ R.T)                                      # in one block's variance
    P = np.eye(nb) - 1.0 / nb
    CP = P @ C @ P
    tr = float(np.trace(CP))
    return tr, tr * tr / float(np.sum(CP * CP))


def test_five_blocks_with_ratio_and_drift_fitted_over_them():
    freq = 3001.0                # nothing near it
    cycle = FS / freq
    blk = int(round(round(0.17 * FS / cycle) * cycle))
    n = 5 * blk
    rng = np.random.default_rng(1)
    x = _tone(rng, freq, n, 0.4)
    own = F.fit(x, None, FS, FS, [_line(freq)])
    rep = BK.block_check(x, FS, freq, own, block_s=blk / FS, fitted=2, fit_share=1.0)
    assert rep.blocks == 5 and int(round(rep.block_s * FS)) == blk
    # the blocks alone: phase, slope and curve over five blocks leave rank two of the four the record's phase leaves
    u = np.linspace(-1.0, 1.0, 5)
    Pi = np.vander(u, 3, increasing=True)
    assert np.linalg.matrix_rank(np.eye(5) - Pi @ np.linalg.pinv(Pi)) == 2
    # frame by frame, a little more is kept: the frames inside each block carry some of the ratio and drift too
    kept, dof = _kept_by_frames(5, blk, n)
    assert 2.0 < kept < 2.5, kept
    assert rep.kept == pytest.approx(kept, rel=1e-6), (rep.kept, kept)
    assert rep.dof == pytest.approx(dof, rel=1e-6), (rep.dof, dof)
    assert rep.fitted == 2 and rep.to_json()["keptBlocks"] == pytest.approx(kept, rel=1e-6)
    # the gate takes both: its point is the chi-square's for dof, over the blocks kept
    g = rep.gate()
    one = rep.predicted_s / math.sqrt(2.0)
    want = math.sqrt(max(rep.kept / 5 * BK.chi2_quantile(rep.dof, 1 - BK.GATE_FALSE_ALARM) / rep.dof - 1, 0.0))
    assert g.seen_s / one == pytest.approx(want, rel=1e-9)
    # a fit made from more frames than the blocks hold (the record runs on past them) takes less of them
    longer = _kept_by_frames(5, blk, n + blk // 3)[0]
    x2 = _tone(rng, freq, n + blk // 3, 0.4)
    rep2 = BK.block_check(x2, FS, freq, F.fit(x2, None, FS, FS, [_line(freq)]), block_s=blk / FS, fitted=2)
    assert kept < longer and rep2.kept > kept, (kept, longer, rep2.kept)
    # a fit made elsewhere: the four of the record's own phase, as before
    elsewhere = BK.block_check(x, FS, freq, own, block_s=blk / FS)
    assert elsewhere.kept == pytest.approx(4.0, abs=1e-9) and elsewhere.dof == pytest.approx(4.0, abs=1e-6)


@pytest.mark.parametrize("freq", [997.0, 3001.0])
def test_the_gate_fires_at_its_rate_on_records_timed_by_their_own_lines(freq):
    rng = np.random.default_rng(int(freq))
    n = int(REC_S * FS)
    reps = []
    for _ in range(600):
        x = _tone(rng, freq, n, rng.uniform(0, 2 * math.pi))
        own = F.fit_report(x, None, FS, FS, [_line(freq)])
        share = F.timing_share([_line(freq)], freq, "L", own.timed_hz)
        reps.append(BK.block_check(x, FS, freq, own.clock, fitted=2, fit_share=share))
    assert share == 1.0 and all(r.blocks == 5 for r in reps)
    r0 = reps[0]
    if freq == 997.0:
        assert r0.hum_inflation > 1.2, r0.hum_inflation        # the 1 kHz line fitted beside the tone
    else:
        assert r0.hum_inflation == pytest.approx(1.0, abs=0.01)
    assert 2.0 < r0.kept < 3.0 and r0.dof < 3.5, (r0.kept, r0.dof)
    got = np.mean([r.sigma_s ** 2 / (r.predicted_s ** 2 / 2) for r in reps])
    assert got == pytest.approx(r0.kept / r0.blocks, rel=0.1), (got, r0.kept / r0.blocks)
    for alpha in (0.1, 0.05):
        fired = np.mean([BK.gate(r.sigma_s, r.predicted_s, r.blocks, freq, dof=r.dof, kept=r.kept,
                                 false_alarm=alpha).seen for r in reps])
        assert abs(fired / alpha - 1) < 0.35, (alpha, fired)
        if freq == 3001.0:
            bare = np.mean([BK.gate(r.sigma_s, r.predicted_s, r.blocks, freq, false_alarm=alpha).seen for r in reps])
            assert bare < 0.5 * alpha, (alpha, bare)


def test_the_same_tone_on_both_channels_gave_each_half_of_the_fit():
    freq = 3001.0
    lines = [_line(freq, "L"), _line(freq, "R")]
    share = F.timing_share(lines, freq, "L")
    assert share == pytest.approx(0.5)
    rng = np.random.default_rng(12)
    n = int(REC_S * FS)
    reps = []
    for _ in range(400):
        ph = rng.uniform(0, 2 * math.pi)
        xl, xr = _tone(rng, freq, n, ph), _tone(rng, freq, n, ph)
        own = F.fit(xl, xr, FS, FS, lines)
        reps.append(BK.block_check(xl, FS, freq, own, fitted=2, fit_share=share))
    r0 = reps[0]
    x1 = _tone(rng, freq, n, 0.0)
    alone = BK.block_check(x1, FS, freq, F.fit(x1, None, FS, FS, lines[:1]), fitted=2)
    assert alone.kept < r0.kept < 4.0, (alone.kept, r0.kept)
    got = np.mean([r.sigma_s ** 2 / (r.predicted_s ** 2 / 2) for r in reps])
    assert got == pytest.approx(r0.kept / r0.blocks, rel=0.1), (got, r0.kept / r0.blocks)
    fired = np.mean([BK.gate(r.sigma_s, r.predicted_s, r.blocks, freq, dof=r.dof, kept=r.kept,
                             false_alarm=0.1).seen for r in reps])
    assert abs(fired / 0.1 - 1) < 0.35, fired


def test_timing_share_weighs_each_line_by_its_power_and_frequency_squared():
    # [design 8.1]'s pair: 41 Hz 12 dB over 7993 Hz on one channel; the high tone carries nearly all the timing
    pair = [M.Line(41.0, 1, 1.0, 0.0, "L"), M.Line(7993.0, 1, 10 ** (-12 / 20), 0.0, "L")]
    hi = F.timing_share(pair, 7993.0, "L")
    lo_w, hi_w = 41.0 ** 2, 10 ** (-12 / 10) * 7993.0 ** 2
    assert hi == pytest.approx(hi_w / (lo_w + hi_w), rel=1e-12) and hi > 0.99
    # timed by the high tone alone (joint=False): all of it
    assert F.timing_share(pair, 7993.0, "L", timed_hz=[7993.0]) == pytest.approx(1.0)
    # a line on another clock or an image is never timed
    assert F.timing_share(pair + [M.Line(1000.0, 1, 1.0, 0.0, "L", role="usb")], 7993.0, "L") == pytest.approx(hi)
    assert F.timing_share(pair, 7993.0, "R") == 0.0


def test_fitted_is_checked():
    x = _tone(np.random.default_rng(0), 3001.0, int(REC_S * FS), 0.0)
    fit = M.ClockFit.of(FS, FS, source="truth")
    with pytest.raises(ValueError):
        BK.block_check(x, FS, 3001.0, fit, fitted=3)
    with pytest.raises(ValueError):
        BK.block_check(x, FS, 3001.0, fit, fitted=2, fit_share=1.5)
