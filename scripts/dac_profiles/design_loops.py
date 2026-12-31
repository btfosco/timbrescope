"""Remake the loops of dac/dsd/profiles.py's DESIGNS: each profile's feed-forward c, resonator feedback g, zero
frequencies and out-of-band gain (hinf), from its order and corner (that module's docstring says why these).

The noise transfer function's zeros: one at DC (the lone first integrator) and pairs on the unit circle at the roots
of the Legendre polynomial of the order times 20 kHz. Its poles: a Butterworth high-pass of the order at the corner
(bilinear, prewarped). The loop is a dac.dsd.reference.ChainLoop with resonators (states 2-3, 4-5, 6-7) at the zeros,
g = 2 (1 - cos(2 pi f / rate)), and c solved so that the loop's characteristic polynomial is the poles'; b0 = 1.

Two ways of solving for c. The twelve loops up to DSD256 were made in November 2026 by least squares on polynomials in
z, in double precision (chain_for), and they keep the coefficients that gave: their tables were measured with them.
That way loses the last coefficients as the rate rises, since all the polynomial's roots crowd at z = 1. The last
coefficient of the DSD256 quiet loops is about 1 % off the exact value (1.0 % at 11289600 Hz, 1.4 % at 12288000 Hz),
which moves their poles by under 0.2 % of their distance from z = 1 and their in-band noise by under 0.002 dB: harmless.
At DSD512 it is off by more than half of itself, and at DSD1024 the loop would be another filter. So above DSD256
(EXACT_ABOVE_HZ) c and g are solved exactly in z - 1 and rounded to doubles only at the end (exact_loops.solve), and
every loop solved so is accepted only when the poles and the in-band noise it has with its rounded coefficients, worked
out again at 60 digits by a way of its own, are the wanted ones (exact_loops.realized, refusals).

    python scripts/dac_profiles/design_loops.py [NAME@RATE ...]          print the DESIGNS fields
    python scripts/dac_profiles/design_loops.py --check [NAME@RATE ...]  compare them with dac/dsd/profiles.py
    python scripts/dac_profiles/design_loops.py --exact [NAME@RATE ...]  say how far the loops in dac/dsd/profiles.py
                                                                         stand from the exact solution

A second or two for all of them. The clip levels and swings come from swings.py.
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exact_loops as exact    # noqa: E402
import profile_probe as probe  # noqa: E402  (puts the repository on the path)

from dac.dsd import ntf as NT                     # noqa: E402
from dac.dsd import profiles as P                 # noqa: E402
from dac.dsd.reference import ChainLoop           # noqa: E402

BAND_HZ = 20000.0                                  # the zeros are spread over 20 Hz to this
# Each profile's order and Butterworth corner, the same at every rate (profiles.py's docstring)
SHAPE: Dict[str, Tuple[int, float]] = {"quiet": (7, 55000.0), "high-level": (5, 60000.0)}
EXACT_ABOVE_HZ = 12288000                           # above this DSD rate the loops are solved exactly (docstring)
HINF_POINTS = 20001                                # |NTF| is searched at this many points from DC to half the rate


def legendre_roots(n: int) -> np.ndarray:
    c = np.zeros(n + 1)
    c[n] = 1.0
    return np.sort(np.real(np.polynomial.legendre.legroots(c)))


def zero_freqs(order: int, band_hz: float = BAND_HZ) -> List[float]:
    """The positive zero frequencies (Hz) of the resonator pairs; DC is the first integrator's."""
    return [float(v * band_hz) for v in legendre_roots(order) if v > 1e-9]


def butter_hp_poles(order: int, corner_hz: float, rate: int) -> np.ndarray:
    """The z-plane poles of a Butterworth high-pass of `order` at `corner_hz` (bilinear, prewarped)."""
    wc = 2.0 * math.pi * corner_hz / rate
    oc = 2.0 * math.tan(wc / 2.0)
    k = np.arange(order)
    s_lp = np.exp(1j * math.pi * (2 * k + order + 1) / (2 * order))     # the left half-plane, on the unit circle
    s_hp = oc / s_lp
    return (2.0 + s_hp) / (2.0 - s_hp)


def chain_for(order: int, zf_hz: Sequence[float], poles: np.ndarray, rate: int, b0: float = 1.0) -> ChainLoop:
    """The ChainLoop with resonators at zf_hz and its noise transfer function's poles at `poles`, by least squares in z
    and double precision: how the twelve loops up to DSD256 were made (not good enough above, see the docstring)."""
    if 1 + 2 * len(zf_hz) != order:
        raise ValueError("an odd order: the DC zero and pairs")
    g = [0.0] * order
    for i, f in enumerate(zf_hz):
        g[1 + 2 * i] = 2.0 * (1.0 - math.cos(2.0 * math.pi * f / rate))
    base = ChainLoop(c=(1.0,) + (0.0,) * (order - 1), g=tuple(g), b0=b0)
    a, _bx, by, _c = NT.chain_state_space(base)
    pa = np.real(np.poly(a))
    target = np.real(np.poly(poles))
    # the characteristic polynomial is linear in c: one column per feed-forward coefficient
    q = []
    for j in range(order):
        e = np.zeros(order)
        e[j] = 1.0
        q.append(pa - np.real(np.poly(a + np.outer(by, e))))
    q = np.array(q).T
    c, *_ = np.linalg.lstsq(q[1:], (pa - target)[1:], rcond=None)
    return ChainLoop(c=tuple(float(v) for v in c), g=tuple(g), b0=b0)


def hinf(loop: ChainLoop, rate: int) -> float:
    f = np.linspace(0, rate / 2, HINF_POINTS)
    return float(np.max(np.abs(NT.ntf_of(loop, f, rate))))


def design(name: str, rate: int) -> Dict[str, object]:
    """DESIGNS' loop fields for one profile, as profiles.py holds them (zeros to 0.1 Hz, hinf to 4 figures)."""
    order, corner = SHAPE[name]
    if rate > EXACT_ABOVE_HZ:
        c, g = exact.solve(order, corner, BAND_HZ, rate)
        loop = ChainLoop(c=c, g=g, b0=1.0)
        refused = exact.refusals(exact.realized(loop, order, corner, BAND_HZ, rate))
        if refused:
            raise RuntimeError(f"{name}@{rate}: the loop as rounded is not the one wanted: {'; '.join(refused)}")
    else:
        loop = chain_for(order, zero_freqs(order), butter_hp_poles(order, corner, rate), rate)
    ok, why = NT.accept_loop(loop)
    if not ok or not NT.has_dc_zero(loop):
        raise RuntimeError(f"{name}@{rate}: the designed loop is not acceptable: {why}")
    return {"c": tuple(loop.c), "g": tuple(loop.g), "corner_hz": corner,
            "zeros_hz": tuple(round(z, 1) for z in zero_freqs(order)), "hinf": float("%.4g" % hinf(loop, rate))}


def differences(key: Tuple[str, int], got: Dict[str, object]) -> List[str]:
    d = P.DESIGNS[key]
    out = []
    if max(abs(a - b) / max(abs(b), 1e-300) for a, b in zip(got["c"], d.c)) > 1e-9 or len(got["c"]) != len(d.c):
        out.append(f"c {got['c']} against {d.c}")
    if max(abs(a - b) for a, b in zip(got["g"], d.g)) > 1e-15:
        out.append(f"g {got['g']} against {d.g}")
    for f in ("corner_hz", "zeros_hz", "hinf"):
        if got[f] != getattr(d, f):
            out.append(f"{f} {got[f]} against {getattr(d, f)}")
    return out


def against_exact(name: str, rate: int) -> Dict[str, float]:
    """How the loop in profiles.py stands to the exact solution: the relative error of its last coefficient
    ("lastC"), and its worst pole and in-band noise as exact_loops.realized gives them."""
    order, corner = SHAPE[name]
    d = P.DESIGNS[(name, rate)]
    c, _ = exact.solve(order, corner, BAND_HZ, rate)
    return dict(exact.realized(ChainLoop(c=d.c, g=d.g), order, corner, BAND_HZ, rate), lastC=d.c[-1] / c[-1] - 1.0)


def main(argv: Sequence[str] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="compare with dac/dsd/profiles.py's DESIGNS")
    ap.add_argument("--exact", action="store_true", help="say how far DESIGNS' loops stand from the exact solution")
    ap.add_argument("profiles", nargs="*", help="NAME@RATE (every profile when none)")
    a = ap.parse_args(argv)
    bad = 0
    for name, rate in probe.keys(a.profiles):
        if a.exact:
            r = against_exact(name, rate)
            print(f"{name}@{rate}: last coefficient {100.0 * r['lastC']:+.2g} % off, poles within "
                  f"{100.0 * r['poleError']:.2g} % of their distance from z = 1, in-band noise {r['noiseDb']:+.2g} dB")
            continue
        got = design(name, rate)
        if a.check:
            diff = differences((name, rate), got)
            bad += bool(diff)
            print(f"{name}@{rate}: " + ("as in DESIGNS" if not diff else "DIFFERS: " + "; ".join(diff)))
        else:
            print(f'    ("{name}", {rate}): c={got["c"]!r},\n        g={got["g"]!r},\n'
                  f'        corner_hz={got["corner_hz"]!r}, zeros_hz={got["zeros_hz"]!r}, hinf={got["hinf"]!r}')
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
