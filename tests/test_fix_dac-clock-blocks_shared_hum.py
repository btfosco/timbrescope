"""What a clock fit shared between two channels leaves of the lines on other clocks [design 8.3; design errata E16].

A fit made from the record takes its ratio and drift from every line that timed it. Fitting the lines on other clocks
beside the tone (the 1 kHz USB line 3 Hz from 997 Hz) leaves each block's tone an error that moves slowly from block to
block, and the fit takes part of it as it would any slow wander. Where the same tone on the other channel gave half the
fit, the fit takes half of this channel's error and half of the other's, which is independent of it: the blocks keep
the other channel's share as well as what is left of their own. Without it the covariance is short by a quarter of the
projected hum covariance, and the blocks kept and the degrees of freedom the gate takes are off.

The joint covariance is built here independently of the module's algebra: each block's tone error with the lines
fitted alongside written out as one least-squares problem over every frame (its covariance the inverse of the normal
matrix), the white part of the fit frame by frame, and the two channels' errors stacked and passed through the
equal-share fit's own linear map.
"""
import math

import numpy as np
import pytest

from dac import model as M
from dac.clock import blocks as BK
from dac.clock import fit as F

FS = 16000
F_TONE = 997.0
NB = 5


def _joint(fit, blk, hz, share):
    n = NB * blk
    k = np.arange(n, dtype=float)
    kc = (n - 1) / 2.0
    cyc = fit.dac_time(k) * F_TONE
    th = 2 * math.pi * (cyc - np.floor(cyc))
    u = (k - kc) / FS
    hc = 2 * math.pi * (u[:, None] * hz[None, :] - np.floor(u[:, None] * hz[None, :]))
    Hm = np.concatenate([np.cos(hc), np.sin(hc), u[:, None] * np.cos(hc), u[:, None] * np.sin(hc)], axis=1)
    # every block's tone (cos, sin) and DC, then the lines: one least-squares problem over all the frames
    Mx = np.zeros((n, 3 * NB + Hm.shape[1]))
    base = np.zeros(NB)
    for b in range(NB):
        s = slice(b * blk, (b + 1) * blk)
        T = np.stack([np.cos(th[s]), np.sin(th[s]), np.ones(blk)], axis=1)
        Mx[s, 3 * b:3 * b + 3] = T
        iT = np.linalg.inv(T.T @ T)
        base[b] = 0.5 * (iT[0, 0] + iT[1, 1])
    Mx[:, 3 * NB:] = Hm
    d = np.sqrt(np.sum(Mx * Mx, axis=0))
    cov = np.linalg.inv((Mx / d).T @ (Mx / d)) / d[:, None] / d[None, :]
    ic, is_ = 3 * np.arange(NB), 3 * np.arange(NB) + 1
    full = 0.5 * (cov[np.ix_(ic, ic)] + cov[np.ix_(is_, is_)])        # each block's tone, per frame's variance
    Hh = full - np.diag(base)                                           # what the lines add
    mean_base = float(np.mean(base))
    # the white part of the fit, frame by frame: phase, ratio and drift fitted over the frames of both channels, each
    # channel's estimate weighted by its share
    X = np.vander((k - kc) / n, 3, increasing=True)
    B = np.zeros((NB, n))
    for b in range(NB):
        B[b, b * blk:(b + 1) * blk] = 1.0 / blk
    L = (B @ X) @ np.linalg.solve(X.T @ X, X.T)
    RL, RR = B - share * L, -(1.0 - share) * L
    W = blk * (RL @ RL.T + RR @ RR.T)                                   # in one block's variance
    white = np.diag(base) + mean_base * (W - np.eye(NB))
    # the lines' part: the fit takes each channel's share of its slow wander over the blocks (phase, slope, curve)
    Xb = np.vander(np.linspace(-1, 1, NB), 3, increasing=True)
    Pi = Xb @ np.linalg.pinv(Xb)
    A = np.concatenate([np.eye(NB) - share * Pi, -(1.0 - share) * Pi], axis=1)
    lines = A @ np.kron(np.eye(2), Hh) @ A.T
    C = lines + white
    P = np.eye(NB) - 1.0 / NB
    inflation = float(np.trace(P @ full @ P)) / float(np.trace(P @ np.diag(base) @ P))
    CP = P @ C @ P
    tr = float(np.trace(CP))
    dof = min(max(tr * tr / float(np.sum(CP * CP)), 1.0), NB - 1)
    projected = float(np.trace(P @ Pi @ Hh @ Pi.T @ P)) / (inflation * mean_base)
    return inflation, dof, tr / (inflation * mean_base), projected


@pytest.mark.parametrize("share", [1.0, 0.5])
def test_equal_share_fit_near_the_usb_line(share):
    fit = M.ClockFit.of(FS, FS, ppm=3.0)
    cycle = FS / (F_TONE * fit.a[1])
    blk = int(round(round(0.17 * FS / cycle) * cycle))
    n = NB * blk
    hz = np.array(F.interference_hz(FS, n, [F_TONE * fit.a[1]]))
    assert 1000.0 in hz                                  # the USB line 3 Hz from the tone is fitted beside it
    _, inflation, dof, kept = BK._hum_fit(np.zeros(n), FS, [F_TONE], fit, blk / FS, list(hz), fitted=2, share=share)
    want_inf, want_dof, want_kept, quarter = _joint(fit, blk, hz, share)
    assert inflation > 1.2 and inflation == pytest.approx(want_inf, rel=1e-6)
    if share < 1.0:
        # the other channel's share is no rounding matter
        assert (1.0 - share) ** 2 * quarter > 0.01 * want_kept, (quarter, want_kept)
    assert kept == pytest.approx(want_kept, rel=1e-6), (kept, want_kept)
    assert dof == pytest.approx(want_dof, rel=1e-6), (dof, want_dof)
