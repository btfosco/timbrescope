"""The DAC's clock through a signal that is played once (dac.signals.response), from its marks and its sweeps together, how
exactly it is known, and whether frames were lost or played twice in the silences between them.

What is known of the clock:
- each mark (dac.clock.marks) gives one instant and one ratio, each to what its level and the noise allow;
- each sweep gives an instant at every frequency it passes: the phase of its own response there. The device's own delay is
  in that too, and is the same in every sweep. It is taken as an even series in the frequency, with the term a coupling's
  high-pass adds at the bottom: what a filter gives well inside its band. A clock at another ratio delays each octave by
  the same step more, which no such series does, so one sweep alone shows the ratio too.

What is asked for: the clock's course (a ratio that walks at random, WALKS says how fast), a step in each silence (frames
lost or played twice), and the device's delay; all at once, by least squares with the walk's and the errors' own covariance
[a Gaussian process; the arrangement is the program's own]. How fast the clock walks and how far the device's delay departs
from its series are taken as the recording itself says, the most likely of a few steps of each. Every step comes out with
its uncertainty, which grows with the noise, with the length of the silence and with how much the clock was found to
wander: where it is too large to tell half a frame, of the file or of the recording, whichever is shorter, the caller says
so. A step in a silence says that what follows came at another time than the clock gives, and no more: frames lost there, or
a clock that ran at another rate for a while and came back, look alike.

Times in here are in us, ratios in ppm, both small departures from the clock the sweeps were read on."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Sequence, Tuple

import numpy as np

WALKS = (0.003, 0.01, 0.03, 0.1, 0.3, 1.0)        # ppm for each root second the ratio walks
DEVICE_US = (0.003, 0.01, 0.03, 0.1, 0.5, 3.0, 30.0)      # how far the device's delay departs from its series, us
TOLD = 4.0                                        # a step is one where it stands this many times over its uncertainty
LEAST_US = 0.001                                  # no arrival is taken as better known than this
SERIES = 4                                        # the even powers of the frequency in the device's delay


@dataclass
class Sweep:
    """One sweep's arrivals: `at` the instants (s) at which it passes `hz`, `late` how much later than the clock it was
    read on says each came (us), `sigma` how exactly."""
    at: np.ndarray
    hz: np.ndarray
    late: np.ndarray
    sigma: np.ndarray


@dataclass
class Course:
    """The clock found. steps, steps_sigma: how much later (us) everything after each silence comes for what was lost
    (negative) or played twice in it; walk and device_us: as taken; ratio_sigma: how exactly each sweep's ratio is known,
    ppm; late(i, t): how much later than the clock the sweeps were read on sweep i's surroundings come at instants t, us;
    late_covariance: how exactly that is known, us^2."""
    steps: np.ndarray
    steps_sigma: np.ndarray
    walk: float
    device_us: float
    ratio_sigma: np.ndarray
    _t0: float
    _t: np.ndarray
    _rate: np.ndarray
    _alpha: np.ndarray
    _line: Tuple[float, float]
    _chol: np.ndarray
    _design: np.ndarray
    _spread: np.ndarray

    def late(self, i: int, t: np.ndarray) -> np.ndarray:
        s = np.asarray(t, dtype=np.float64) - self._t0
        k = _walked(np.maximum(s, 0.0), self._t, np.zeros(len(s), bool), self._rate) * self.walk ** 2
        return self._line[0] + self._line[1] * s + float(np.sum(self.steps[:i + 1])) + k @ self._alpha

    def late_covariance(self, at: Sequence[np.ndarray]) -> np.ndarray:
        """The covariance of what late() is out by, at the instants at[i] of each sweep i, one sweep's after the other's."""
        s = np.concatenate([np.asarray(t, dtype=np.float64) for t in at]) - self._t0
        i = np.concatenate([np.full(len(t), k) for k, t in enumerate(at)])
        s0, no = np.maximum(s, 0.0), np.zeros(len(s), bool)
        q = self.walk ** 2
        known = np.linalg.solve(self._chol, q * _walked(s0, self._t, no, self._rate).T)
        cols = np.zeros((len(s), self._design.shape[1]))
        cols[:, 0], cols[:, 1] = 1.0, s
        for g in range(len(self.steps)):
            cols[:, 2 + g] = i >= g
        left = cols - known.T @ self._design
        return q * _walked(s0, s0, no, no) - known.T @ known + left @ self._spread @ left.T


def _walked(a: np.ndarray, b: np.ndarray, a_rate: np.ndarray, b_rate: np.ndarray) -> np.ndarray:
    """The covariance of a walk of unit speed between instants a and b (from its start): of the time gained, or, where
    a_rate or b_rate is set, of the ratio."""
    A, B = a[:, None], b[None, :]
    lo, hi = np.minimum(A, B), np.maximum(A, B)
    tt = lo * lo * (hi / 2.0 - lo / 6.0)
    rr = lo
    tr = np.where(A < B, A * A / 2.0, A * B - B * B / 2.0)            # a: time, b: ratio
    rt = np.where(B < A, B * B / 2.0, A * B - A * A / 2.0)            # a: ratio, b: time
    ar, br = a_rate[:, None], b_rate[None, :]
    return np.where(ar, np.where(br, rr, rt), np.where(br, tr, tt))


def course(marks: Sequence[Tuple[float, float, float, float, float]], sweeps: Sequence[Sweep], mark_hz: float) -> Course:
    """The clock's course from the two marks, each (instant, s; late, us; its sigma; the ratio's lateness, ppm: how much
    later it comes for each second; its sigma), and the sweeps between them in order."""
    n_sw = len(sweeps)
    t = np.concatenate([[m[0] for m in marks], [m[0] for m in marks]] + [s.at for s in sweeps])
    y = np.concatenate([[m[1] for m in marks], [m[3] for m in marks]] + [s.late for s in sweeps])
    sig = np.concatenate([[m[2] for m in marks], [m[4] for m in marks]] + [s.sigma for s in sweeps])
    is_rate = np.zeros(len(t), bool)
    is_rate[2:4] = True
    f = np.concatenate([[mark_hz] * 4] + [s.hz for s in sweeps])
    # (how many silences lie before each)
    after = np.concatenate([[0, n_sw + 1, 0, n_sw + 1]] + [[i + 1] * len(s.at) for i, s in enumerate(sweeps)])
    t0 = float(marks[0][0])
    s = t - t0
    s0 = np.maximum(s, 0.0)
    top = max(float(np.max(q.hz)) for q in sweeps)
    low = min(float(np.min(q.hz)) for q in sweeps)
    u = (f / top) ** 2
    cols = [np.where(is_rate, 0.0, 1.0), np.where(is_rate, 1.0, s)]
    cols += [np.where(is_rate, 0.0, (after > g).astype(float)) for g in range(n_sw + 1)]
    cols += [np.where(is_rate, 0.0, u ** k) for k in range(1, SERIES + 1)] + [np.where(is_rate, 0.0, (low / f) ** 2)]
    A = np.stack(cols, axis=1)
    W = _walked(s0, s0, is_rate, is_rate)
    same = (np.abs(f[:, None] / f[None, :] - 1.0) < 1e-6) & ~is_rate[:, None] & ~is_rate[None, :]
    noise = np.diag(np.maximum(sig, np.where(is_rate, 1e-6, LEAST_US)) ** 2)
    best = None
    for q in WALKS:
        for d in DEVICE_US:
            K = q * q * W + d * d * same + noise
            try:
                C = np.linalg.cholesky(K)
            except np.linalg.LinAlgError:
                continue
            Ai, yi = np.linalg.solve(C, A), np.linalg.solve(C, y)
            M = Ai.T @ Ai
            sgn, ld = np.linalg.slogdet(M)
            if sgn <= 0:
                continue
            g = np.linalg.solve(M, Ai.T @ yi)
            res = yi - Ai @ g
            like = -float(np.sum(np.log(np.diag(C)))) - 0.5 * ld - 0.5 * float(res @ res)
            if best is None or like > best[0]:
                best = (like, q, d, C, Ai, M, g, res)
    _, q, d, C, Ai, M, g, res = best
    V = np.linalg.inv(M)
    alpha = np.linalg.solve(C.T, res)
    # how exactly the ratio is known at each sweep's middle
    ratio_sigma = []
    for sw in sweeps:
        a = np.array([max(0.0, float(np.mean([sw.at.min(), sw.at.max()])) - t0)])
        k = q * q * _walked(a, s0, np.ones(1, bool), is_rate)[0]
        ki = np.linalg.solve(C, k)
        r = np.zeros(A.shape[1])
        r[1] = 1.0
        r = r - Ai.T @ ki
        ratio_sigma.append(math.sqrt(max(0.0, q * q * a[0] - float(ki @ ki) + float(r @ V @ r))))
    steps = g[2:3 + n_sw]
    return Course(steps=steps, steps_sigma=np.sqrt(np.maximum(np.diag(V)[2:3 + n_sw], 0.0)), walk=q, device_us=d,
                  ratio_sigma=np.array(ratio_sigma), _t0=t0, _t=s0, _rate=is_rate, _alpha=alpha, _line=(float(g[0]), float(g[1])),
                  _chol=C, _design=Ai, _spread=V)


def told_from(sigma_us: float) -> float:
    """How large a step has to be, us, for its uncertainty to leave no doubt of it."""
    return TOLD * float(sigma_us)


def told(steps: Sequence[float], sigmas: Sequence[float], frame_us: float) -> List[str]:
    """What can be said of each silence, frame_us the shorter of the file's frame and the recording's (either may lose one):
    "step" (half of it or more, and more than the timing can explain), "cannot tell" (the timing does not tell half of it), or
    ""."""
    out = []
    for v, s in zip(steps, sigmas):
        big = abs(v) >= max(0.5 * frame_us, told_from(s))
        out.append("step" if big else "cannot tell" if told_from(s) > 0.5 * frame_us else "")
    return out
