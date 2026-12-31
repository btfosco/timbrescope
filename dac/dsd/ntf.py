"""Noise and signal transfer functions of the reference loops; acceptance of a noise transfer function; the linear
model's ceiling [design 5.5: the modulators' rules, check 8, and the cross-checks of every stream's figures].

Both loop forms are linear once the quantiser is replaced by an additive error e (y = q + e), the linear model of
[Reiss 2008, Fig. 2, p.50; eq. 23, p.54]:

- ErrorFeedbackLoop: y = x + (1 - H) e, so NTF = 1 - H and STF = 1 (H includes the one-sample delay and the gain)
  [Lipshitz & Vanderkooy 2001, p.2].
- ChainLoop: the update of reference.py without clippers is linear in (states, x, y), s' = A s + bx x + by y,
  with q = C s (the state-space form of [Reefman et al. 2003, eq. 1, 2]). Then NTF(z) = 1 + C (zI - A')^-1 by and
  STF(z) = C (zI - A')^-1 bx with A' = A + by C. By the matrix determinant lemma (standard linear algebra)
  NTF = det(zI - A) / det(zI - A'): its zeros are the eigenvalues of A, its poles those of A', and its leading
  coefficient is 1. This way of getting them is the program's own. The matrices are built by applying
  reference.chain_linear_step (the definition's update without clippers, written as a function) to unit vectors.
  run() writes that update out inline for speed; tests/test_dac_dsd_reference.py replays run()'s outputs through
  chain_linear_step and requires identical quantiser inputs, resonators included, which is what keeps these matrices
  and the loop from drifting apart.
"""
from __future__ import annotations

import math
from typing import List, Sequence, Tuple

import numpy as np

from .reference import ChainLoop, ErrorFeedbackLoop, chain_linear_step

# [Gerzon & Craven 1989, Theorem 1, p.6; design 5.5]: the mean of ln|NTF| from 0 to half the rate is zero for an
# acceptable noise transfer function; this is how close the numerical mean must come (nepers): the program's own
# allowance for the numerical integral, as are the two tolerances below and the grid.
MEAN_LOG_TOL = 1e-3
# A zero or pole found by root-finding carries rounding: a zero counts as "on the unit circle" up to this far outside
# it, and a pole must lie at least this far inside.
UNIT_CIRCLE_TOL = 1e-6
# The leading coefficient (the first sample of the impulse response) must be 1 within this.
LEADING_TOL = 1e-9
# Midpoints on 0..pi for the mean of ln|NTF|; a log singularity at a zero on the circle costs about 0.3 / N each.
MEAN_LOG_GRID = 1 << 16
# The rule "at least one zero of the NTF exactly at DC" [design 5.5; Vanderkooy & Lipshitz I p.8: without a null at
# DC the idle tone departs from its predicted frequency]: |NTF| at 0 Hz is the loop's residual gain to the
# quantiser's error at DC (1 - H(1) for error feedback), so a loop whose gain is off by a part in 10^7 reads 1e-7.
# Root-finding cannot judge it (the seventh-order referee's DC zero comes out 1e-4 inside the circle); this bound
# lets through only the rounding of the printed coefficients (the referees read 1e-15 and 0).
DC_ZERO_TOL = 1e-9

# Above DSD256 a loop's zeros and poles all lie within about 0.01 of z = 1, and the eigenvalues of its matrices as they
# stand lose them (the seventh-order loop's poles come out 0.3 % of p - 1 off at DSD512 and 9 % at DSD1024, measured
# against 60-digit arithmetic). A chain loop whose poles stand less than this from z = 1 in sum is solved in the
# shifted, scaled variable instead (_shifted_eigenvalues), good to 1e-12 there. The sum is 0.126 and 0.099 for the
# DSD256 loops and 0.069 or less from DSD512 on, so every loop up to DSD256 is read as it always was, digit for digit.
CROWDED = 0.08

FULL_MOD_STEP = 2.0     # full modulation is +-1 [design 5.5 "Terms"]: the step between the quantiser's outputs is 2


def _polymul_all(polys: Sequence[Sequence[float]]) -> np.ndarray:
    out = np.array([1.0])
    for p in polys:
        out = np.convolve(out, np.asarray(p, dtype=np.float64))
    return out


def _trim_trailing(p: np.ndarray) -> np.ndarray:
    # Trailing zero coefficients in z^-1 only lower the polynomial's degree (a first-order section written as a
    # second-order one); left in, np.roots would report them as roots at z = 0.
    n = len(p)
    while n > 1 and p[n - 1] == 0.0:
        n -= 1
    return p[:n]


# The one definition lives in reference.py; the old private name is kept for scripts that used it.
_chain_linear_step = chain_linear_step


def chain_state_space(loop: ChainLoop) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """(A, bx, by, C) of a chain loop: s' = A s + bx x + by y, q = C s."""
    n = loop.order
    zero = np.zeros(n)
    A = np.zeros((n, n))
    for j in range(n):
        e = np.zeros(n)
        e[j] = 1.0
        A[:, j] = chain_linear_step(loop, e, 0.0, 0.0)
    bx = chain_linear_step(loop, zero, 1.0, 0.0)
    by = chain_linear_step(loop, zero, 0.0, 1.0)
    C = np.asarray(loop.c, dtype=np.float64)
    return A, bx, by, C


def _shifted_eigenvalues(m: np.ndarray, r: float) -> np.ndarray:
    """The eigenvalues of a chain loop's matrix that all lie near 1, by way of (m - I) / r with state k scaled by r^-k
    (standard linear algebra: neither changes them). Each state is the sum of the one before it over about 1 / r
    samples, so this puts every state, and the wanted numbers, on one scale. For the analysis only: the loop runs on
    its states as they are."""
    n = m.shape[0]
    k = np.arange(n)
    scaled = (m - np.eye(n)) * float(r) ** (k[:, None] - k[None, :] - 1.0)      # (the ones under the diagonal stay ones)
    return 1.0 + float(r) * np.linalg.eigvals(scaled)


def ntf_zpk(loop) -> Tuple[np.ndarray, np.ndarray, float]:
    """The noise transfer function's zeros, poles and leading coefficient.

    Zeros found by root-finding from a cluster near DC are only approximate (the seventh-order referee's DC zero
    comes out about 1e-4 inside the circle); to see whether the NTF is exactly zero at DC, evaluate ntf_of at 0 Hz.
    """
    if isinstance(loop, ErrorFeedbackLoop):
        nn = _polymul_all([s[:3] for s in loop.sos])
        dd = _polymul_all([(1.0, s[3], s[4]) for s in loop.sos])
        num = np.zeros(max(len(dd), len(nn) + 1))
        num[:len(dd)] += dd
        num[1:len(nn) + 1] -= loop.gain * nn
        num, dd = _trim_trailing(num), _trim_trailing(dd)
        k = float(num[0])
        zeros = np.roots(num) if len(num) > 1 else np.zeros(0, complex)
        poles = np.roots(dd) if len(dd) > 1 else np.zeros(0, complex)
        return zeros.astype(complex), poles.astype(complex), k
    if isinstance(loop, ChainLoop):
        A, bx, by, C = chain_state_space(loop)
        closed = A + np.outer(by, C)
        spread = float(loop.order - np.trace(closed))         # the sum of (1 - p) over the poles
        if 0.0 < spread < CROWDED:
            r = spread / loop.order
            return (_shifted_eigenvalues(A, r).astype(complex), _shifted_eigenvalues(closed, r).astype(complex), 1.0)
        zeros = np.linalg.eigvals(A)
        poles = np.linalg.eigvals(closed)
        return zeros.astype(complex), poles.astype(complex), 1.0
    raise ValueError(f"unknown loop type {type(loop).__name__}")


def _z(f, rate) -> np.ndarray:
    if not (rate > 0):
        raise ValueError(f"rate must be positive, not {rate}")
    return np.exp(2j * np.pi * np.asarray(f, dtype=np.float64) / float(rate))


def _sos_response(sos, zinv: np.ndarray) -> np.ndarray:
    h = np.ones_like(zinv)
    for b0, b1, b2, a1, a2 in sos:
        h = h * (b0 + zinv * (b1 + zinv * b2)) / (1.0 + zinv * (a1 + zinv * a2))
    return h


def _chain_response(loop: ChainLoop, z: np.ndarray, which: str) -> np.ndarray:
    A, bx, by, C = chain_state_space(loop)
    Ap = A + np.outer(by, C)
    n = loop.order
    zf = z.reshape(-1)
    M = zf[:, None, None] * np.eye(n)[None, :, :] - Ap[None, :, :]
    rhs = np.broadcast_to((by if which == "ntf" else bx).astype(complex), (len(zf), n))[..., None]
    sol = np.linalg.solve(M, rhs)[..., 0]
    r = sol @ C.astype(complex)
    if which == "ntf":
        r = 1.0 + r
    return r.reshape(z.shape)


def ntf_of(loop, f, rate) -> np.ndarray:
    """The noise transfer function (complex) at frequencies ``f`` (Hz) for a loop run at ``rate``."""
    z = _z(f, rate)
    if isinstance(loop, ErrorFeedbackLoop):
        zinv = 1.0 / z
        return 1.0 - loop.gain * zinv * _sos_response(loop.sos, zinv)
    if isinstance(loop, ChainLoop):
        return _chain_response(loop, z, "ntf")
    raise ValueError(f"unknown loop type {type(loop).__name__}")


def stf_of(loop, f, rate) -> np.ndarray:
    """The signal transfer function (complex) at frequencies ``f`` (Hz)."""
    z = _z(f, rate)
    if isinstance(loop, ErrorFeedbackLoop):
        return np.ones(z.shape, dtype=complex)
    if isinstance(loop, ChainLoop):
        return _chain_response(loop, z, "stf")
    raise ValueError(f"unknown loop type {type(loop).__name__}")


def mean_log_ntf(ntf_zeros, ntf_poles, gain: float = 1.0, n_grid: int = MEAN_LOG_GRID) -> float:
    """The mean of ln|NTF| over 0 to half the rate (midpoint rule), the NTF given by zeros, poles and gain."""
    w = (np.arange(n_grid) + 0.5) * (np.pi / n_grid)
    zinv = np.exp(-1j * w)
    acc = np.full(n_grid, math.log(abs(gain)) if gain != 0 else -math.inf)
    for r in np.asarray(ntf_zeros, dtype=complex).ravel():
        acc += np.log(np.abs(1.0 - r * zinv))
    for p in np.asarray(ntf_poles, dtype=complex).ravel():
        acc -= np.log(np.abs(1.0 - p * zinv))
    return float(np.mean(acc))


def accept(ntf_zeros, ntf_poles, *, gain: float = 1.0) -> Tuple[bool, List[str]]:
    """Acceptance of a noise transfer function [Gerzon & Craven 1989, Theorem 1, p.6; design 5.5, check 8].

    The NTF is ``gain * prod(1 - z_i z^-1) / prod(1 - p_i z^-1)``: ``gain`` is its leading coefficient. Accepted when
    the leading coefficient is 1, every pole lies strictly inside the unit circle, every zero inside or on it, and the
    mean of ln|NTF| from zero to half the rate is zero (within MEAN_LOG_TOL). Returns (accepted, reasons for refusal).
    The theorem's conditions are a leading coefficient of 1 and a minimum-phase shaping filter, for which the mean of
    the log is exactly zero; letting zeros lie on the unit circle (where the integral still converges to zero) is the
    design's, since every loop here puts its zeros there.
    """
    zeros = np.asarray(ntf_zeros, dtype=complex).ravel()
    poles = np.asarray(ntf_poles, dtype=complex).ravel()
    if not (np.all(np.isfinite(zeros)) and np.all(np.isfinite(poles)) and math.isfinite(gain)):
        raise ValueError("zeros, poles and gain must be finite")
    reasons: List[str] = []
    if abs(gain - 1.0) > LEADING_TOL:
        reasons.append(f"its leading coefficient is {gain:.6f}, not 1")
    if poles.size:
        worst = float(np.max(np.abs(poles)))
        if worst >= 1.0 - UNIT_CIRCLE_TOL:
            reasons.append(f"a pole lies on or outside the unit circle (radius {worst:.6f})")
    if zeros.size:
        worst = float(np.max(np.abs(zeros)))
        if worst > 1.0 + UNIT_CIRCLE_TOL:
            reasons.append(f"a zero lies outside the unit circle (radius {worst:.6f})")
    if gain != 0.0:
        m = mean_log_ntf(zeros, poles, gain)
        if abs(m) > MEAN_LOG_TOL:
            reasons.append(f"the mean of ln|NTF| from zero to half the rate is {m:.4f}, not zero")
    return (not reasons), reasons


def accept_loop(loop) -> Tuple[bool, List[str]]:
    """accept() applied to a loop's own noise transfer function."""
    z, p, k = ntf_zpk(loop)
    return accept(z, p, gain=k)


def has_dc_zero(loop, tol: float = DC_ZERO_TOL) -> bool:
    """Whether a loop's noise transfer function has a zero exactly at DC [design 5.5, the rule for every plain
    profile; Vanderkooy & Lipshitz I p.8]: |NTF| at 0 Hz no more than ``tol``. Judged from ntf_of, not from ntf_zpk's
    roots, which carry rounding
    round a cluster of zeros near DC."""
    if not (tol >= 0.0):
        raise ValueError(f"tol must be zero or more, not {tol!r}")
    return bool(abs(complex(ntf_of(loop, np.array([0.0]), 1.0)[0])) <= tol)


def linear_ceiling_db(order: int, rate: int, band_hz: float, amp: float = 1.0) -> float:
    """The linear model's signal to noise for a pure differencing shaper [design 5.5, cross-checks], in dB: a
    reference, not a bound on every loop of that order. Under the same model a shaper of the same order with its zeros
    spread over the band does better (fifth order, DSD64, 20 kHz: 183.7 dB with zeros at DC and at 0.538 and 0.906 of
    the band's edge, against 165.8 dB here; the program's own computation).

    A pure differencing shaper of ``order``, NTF = (1 - z^-1)^order [Reiss 2008, eq. 24], at ``rate``; the
    quantiser's error white with variance step^2 / 12 [Reiss 2008, eq. 3-5, p.50] (step 2: full modulation is +-1); a
    sine of peak ``amp`` (a fraction of full modulation) against the shaped noise in 0 to ``band_hz``, the noise being
    the error's density times |NTF|^2 integrated over the band [Reiss 2008, eq. 20], here by Gauss-Legendre
    quadrature rather than the paper's small-angle approximation (eq. 25, 26). Fifth order at DSD64 with ``amp`` 1
    gives 165.8 dB in 20 kHz and 161.1 dB in 22.05 kHz; the 167 dB of [Reiss 2008, eq. 27] (eq. 26 for one bit, fifth
    order, 64 times oversampling) is for a sine whose peak equals the step (``amp`` 2) in 22.05 kHz.
    """
    if not isinstance(order, (int, np.integer)) or isinstance(order, bool) or order < 1:
        raise ValueError(f"order must be a whole number of 1 or more, not {order!r}")
    if not (rate > 0):
        raise ValueError(f"rate must be positive, not {rate}")
    if not (0 < band_hz <= rate / 2):
        raise ValueError(f"band must lie between 0 and half the rate, not {band_hz}")
    if not (amp > 0):
        raise ValueError(f"amplitude must be positive, not {amp}")
    var = FULL_MOD_STEP ** 2 / 12.0
    nodes, weights = np.polynomial.legendre.leggauss(64)
    f = 0.5 * band_hz * (nodes + 1.0)
    shaped = (2.0 * np.sin(np.pi * f / rate)) ** (2 * int(order))
    integral = 0.5 * band_hz * float(np.sum(weights * shaped))
    noise = 2.0 * var / rate * integral          # one-sided density 2 var / rate over 0..rate/2
    signal = amp * amp / 2.0
    return 10.0 * math.log10(signal / noise)
