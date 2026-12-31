"""What design_loops.py uses above DSD256: a loop's coefficients solved in the shifted variable w = z - 1 with exact
fractions and 60-digit decimals (the standard library's), rounded to doubles only at the end; and the acceptance of a
loop as realized, from its ROUNDED coefficients, by a way of its own.

Why. The filter's zeros and poles lie within 2 pi x corner / rate of z = 1. A polynomial in z with all its roots there
has coefficients that nearly cancel, so solving in z with doubles loses the last coefficients: for the seventh-order
loop the last one is off by about 1 % at DSD256, 60 % and more at DSD512 and up to a hundred times at DSD1024. In
w = z - 1 the roots are small numbers of their own size and nothing cancels.

The solve. With resonators D_i = w^2 + g_i w + g_i (states 2-3, 4-5, 6-7), the loop's characteristic polynomial
(dac.dsd.reference's update) is

    (w + c1) D1 D2 D3 + (c2 w + c3) D2 D3 + (c4 w + c5) D3 + (c6 w + c7)

so dividing the polynomial with the wanted poles by D3, then the quotient by D2, then by D1, gives the coefficients as
the remainders, exactly. The g are the doubles the loop will run with, so their rounding is taken up by the c.

The acceptance. `poles` takes the loop's doubles as the exact fractions they are, applies the update to unit vectors,
gets the characteristic polynomial of that matrix by the Faddeev-LeVerrier recursion (exact), and its roots by the
Durand-Kerner iteration at 60 digits; `zeros` does the same with the quantiser's path cut, since the noise transfer
function is det(z I - A) / det(z I - A') (dac.dsd.ntf). None of it uses the solve above, nor the filter it solved for:
`realized` compares both with the zeros and poles design_loops.py works out in its own way (zero_freqs,
butter_hp_poles), and the in-band noise with theirs, so an error in the wanted filter shows as well as one in the
solve. `refusals` holds the three to POLE_TOL and NOISE_TOL_DB.

Not imported by the program.
"""
from __future__ import annotations

import math
from decimal import Decimal, localcontext
from fractions import Fraction
from typing import Any, Dict, List, Sequence, Tuple

DIGITS = 60                       # decimal digits carried
POLE_TOL = 1e-6                   # the largest relative error of (p - 1) of a loop as realized, and of (z - 1) of its
                                  # zeros (rounding to doubles alone leaves about 1e-14)
NOISE_TOL_DB = 0.01               # its in-band noise against that of the wanted zeros and poles
NOISE_FROM_HZ = 20.0              # the in-band figures are from here to the band's edge
NOISE_NODES = 64                  # Gauss-Legendre nodes over the band

Cx = Tuple[Decimal, Decimal]      # a complex number


# --- Elementary functions at DIGITS digits ---------------------------------------------------------------------------

def _small() -> Decimal:
    return Decimal(10) ** -(DIGITS + 8)


def _sin(x: Decimal) -> Decimal:
    s = t = x
    k = 1
    while abs(t) > _small():
        t = -t * x * x / ((k + 1) * (k + 2))
        k += 2
        s += t
    return s


def _arctan_inverse(n: int) -> Decimal:
    s = t = Decimal(1) / n
    k = 1
    while abs(t) > _small():
        t = -t / (n * n)
        k += 2
        s += t / k
    return s


def _pi() -> Decimal:
    return 4 * (4 * _arctan_inverse(5) - _arctan_inverse(239))       # Machin's formula


def _cos(x: Decimal) -> Decimal:
    return _sin(_pi() / 2 - x)


def _decimal(v: Any) -> Decimal:
    f = Fraction(v)
    return Decimal(f.numerator) / Decimal(f.denominator)


# --- Polynomials, highest power first ----------------------------------------------------------------------------------

def _times(a: Sequence, b: Sequence) -> list:
    out = [0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            out[i + j] += x * y
    return out


def _divide(a: Sequence, d: Sequence) -> Tuple[list, list]:
    """(quotient, remainder) of a by the monic polynomial d."""
    a, q = list(a), []
    for i in range(len(a) - len(d) + 1):
        c = a[i]
        q.append(c)
        for j, v in enumerate(d):
            a[i + j] -= c * v
    return q, a[len(q):]


def _legendre_even(n: int) -> List[Fraction]:
    """The Legendre polynomial of odd order n over v, as a polynomial in v^2, highest power first."""
    p0, p1 = [Fraction(1)], [Fraction(1), Fraction(0)]
    for k in range(1, n):
        a = [Fraction(2 * k + 1, k + 1) * v for v in p1] + [Fraction(0)]
        b = [Fraction(0), Fraction(0)] + [Fraction(k, k + 1) * v for v in p0]
        p0, p1 = p1, [x - y for x, y in zip(a, b)]
    return p1[0:-1:2]


def _legendre_roots(n: int, near: Sequence[float]) -> List[Decimal]:
    """The positive roots of the Legendre polynomial of odd order n, by Newton's method from `near`."""
    co = [_decimal(v) for v in _legendre_even(n)]
    out = []
    for v0 in near:
        u = Decimal(float(v0)) ** 2
        for _ in range(10):
            f = d = Decimal(0)
            for c in co:
                d = d * u + f
                f = f * u + c
            u -= f / d
        out.append(u.sqrt())
    return out


# --- The wanted filter ---------------------------------------------------------------------------------------------------

def _zero_freqs(order: int, band_hz: float) -> List[Decimal]:
    import numpy as np
    near = [float(v) for v in np.sort(np.real(np.polynomial.legendre.legroots([0.0] * order + [1.0]))) if v > 1e-9]
    return [v * _decimal(band_hz) for v in _legendre_roots(order, near)]


def _wanted(order: int, corner_hz: float, band_hz: float, rate: int) -> Tuple[List[Decimal], List[list]]:
    """(each resonator's g, the factors in w of the polynomial with the wanted poles): a Butterworth high-pass of the
    order at the corner (bilinear, prewarped). A pole s of it stands at w = 2 s / (2 - s), so with s = 2 w / (2 + w)
    its factor s^2 + 2 a oc s + oc^2 becomes a quadratic in w."""
    pi = _pi()
    g = [4 * _sin(pi * f / rate) ** 2 for f in _zero_freqs(order, band_hz)]        # 2 (1 - cos(2 pi f / rate))
    x = pi * _decimal(corner_hz) / rate
    oc = 2 * _sin(x) / _cos(x)
    one = Decimal(1)
    factors = [[one, 2 * oc / (2 + oc)]]
    for k in range(1, (order - 1) // 2 + 1):
        a = _cos(pi * k / order)
        d = 4 + 4 * a * oc + oc * oc
        factors.append([one, (8 * a * oc + 4 * oc * oc) / d, 4 * oc * oc / d])
    return g, factors


def solve(order: int, corner_hz: float, band_hz: float, rate: int) -> Tuple[Tuple[float, ...], Tuple[float, ...]]:
    """(c, g) of the ChainLoop whose noise transfer function has the wanted zeros and poles, b0 = 1."""
    if order % 2 != 1 or order < 3:
        raise ValueError("an odd order of 3 or more: the DC zero and pairs")
    with localcontext() as ctx:
        ctx.prec = DIGITS + 10
        gd, factors = _wanted(order, corner_hz, band_hz, rate)
        gs = [float(v) for v in gd]
        q: list = [Fraction(1)]
        for f in factors:
            q = _times(q, [Fraction(v) for v in f])
        c = [Fraction(0)] * order
        for i in range(len(gs) - 1, -1, -1):
            gi = Fraction(gs[i])
            q, r = _divide(q, [Fraction(1), gi, gi])
            c[1 + 2 * i], c[2 + 2 * i] = r
        c[0] = q[1]
        g = [0.0] * order
        for i, v in enumerate(gs):
            g[1 + 2 * i] = v
        return tuple(float(v) for v in c), tuple(g)


# --- The loop as realized ----------------------------------------------------------------------------------------------

def _update(c: Sequence[Fraction], g: Sequence[Fraction], s: Sequence[Fraction]) -> List[Fraction]:
    """dac.dsd.reference's update without clippers and input, with the quantiser replaced by its input (y = the sum
    of c s): the closed loop whose poles are wanted, in exact fractions."""
    n = len(c)
    y = sum((a * b for a, b in zip(c, s)), Fraction(0))
    ext = list(s) + [Fraction(0)]
    for k in range(n - 1, 0, -1):
        ext[k] = ext[k] + ext[k - 1] - g[k] * ext[k + 1]
    ext[0] = ext[0] - y - g[0] * ext[1]
    return ext[:n]


def _characteristic(loop: Any, closed: bool = True) -> List[Fraction]:
    """det(w I - (A' - I)) of the closed loop, exact, by the Faddeev-LeVerrier recursion; highest power first. With
    `closed` False det(w I - (A - I)), A the update's own matrix with the quantiser's path cut."""
    c, g = [Fraction(v) if closed else Fraction(0) for v in loop.c], [Fraction(v) for v in loop.g]
    n = len(c)
    cols = []
    for j in range(n):
        e = [Fraction(int(i == j)) for i in range(n)]
        cols.append([a - b for a, b in zip(_update(c, g, e), e)])
    m = [[cols[j][i] for j in range(n)] for i in range(n)]
    out = [Fraction(1)]
    b = [[Fraction(int(i == j)) for j in range(n)] for i in range(n)]
    for k in range(1, n + 1):
        mb = [[sum((m[i][q] * b[q][j] for q in range(n)), Fraction(0)) for j in range(n)] for i in range(n)]
        ck = -sum((mb[i][i] for i in range(n)), Fraction(0)) / k
        out.append(ck)
        b = [[mb[i][j] + (ck if i == j else 0) for j in range(n)] for i in range(n)]
    return out


def _cx_times(a: Cx, b: Cx) -> Cx:
    return a[0] * b[0] - a[1] * b[1], a[0] * b[1] + a[1] * b[0]


def _cx_over(a: Cx, b: Cx) -> Cx:
    d = b[0] * b[0] + b[1] * b[1]
    return (a[0] * b[0] + a[1] * b[1]) / d, (a[1] * b[0] - a[0] * b[1]) / d


def _at(poly: Sequence[Decimal], w: Cx) -> Cx:
    r = (Decimal(0), Decimal(0))
    for c in poly:
        r = _cx_times(r, w)
        r = (r[0] + c, r[1])
    return r


def _roots(poly: Sequence[Decimal]) -> List[Cx]:
    """Every root of a monic polynomial by the Durand-Kerner iteration, from points on a circle of the roots' mean
    size. Roots at zero (z = 1) are taken off first: they would make that size zero."""
    poly = list(poly)
    none = []
    while len(poly) > 1 and poly[-1] == 0:
        poly.pop()
        none.append((Decimal(0), Decimal(0)))
    n = len(poly) - 1
    if n == 0:
        return none
    size = float(abs(poly[-1])) ** (1.0 / n)
    z = [(Decimal(size * math.cos(2 * math.pi * k / n + 0.4)), Decimal(size * math.sin(2 * math.pi * k / n + 0.4)))
         for k in range(n)]
    for _ in range(500):
        moved = Decimal(0)
        for i in range(n):
            d = (Decimal(1), Decimal(0))
            for j in range(n):
                if j != i:
                    d = _cx_times(d, (z[i][0] - z[j][0], z[i][1] - z[j][1]))
            t = _cx_over(_at(poly, z[i]), d)
            z[i] = (z[i][0] - t[0], z[i][1] - t[1])
            moved = max(moved, abs(t[0]) + abs(t[1]))
        if moved < Decimal(10) ** -(DIGITS - 10) * Decimal(size):
            return z + none
    raise RuntimeError("the roots of the loop's characteristic polynomial were not found")


def poles(loop: Any) -> List[complex]:
    """p - 1 for every pole of the loop as realized from its doubles, worked out at DIGITS digits."""
    return _as_complex(loop, True)


def zeros(loop: Any) -> List[complex]:
    """z - 1 for every zero of its noise transfer function, in the same way."""
    return _as_complex(loop, False)


def _as_complex(loop: Any, closed: bool) -> List[complex]:
    with localcontext() as ctx:
        ctx.prec = DIGITS + 10
        return [complex(float(a), float(b)) for a, b in _roots([_decimal(v) for v in _characteristic(loop, closed)])]


def _size(a: Cx) -> Decimal:
    return (a[0] * a[0] + a[1] * a[1]).sqrt()


def _root_error(got: Sequence[Cx], wanted: Sequence[Cx]) -> float:
    """The largest distance of a root from the wanted one it is nearest to, each used once, relative to the wanted one's
    distance from z = 1; for one wanted at z = 1, relative to the nearest of the others."""
    left = list(got)
    least = min(_size(t) for t in wanted if _size(t) > 0)
    worst = 0.0
    for t in sorted(wanted, key=_size):
        best = min(left, key=lambda p: _size((p[0] - t[0], p[1] - t[1])))
        left.remove(best)
        worst = max(worst, float(_size((best[0] - t[0], best[1] - t[1])) / (_size(t) or least)))
    return worst


def _designed(order: int, corner_hz: float, band_hz: float, rate: int) -> Tuple[List[Cx], List[Cx]]:
    """(zeros, poles) less 1 of the filter wanted, as design_loops.py works them out: Legendre roots from numpy, and the
    poles from their angles, in doubles (good to 1e-13 of their distance from z = 1)."""
    import design_loops as DL
    pi = _pi()
    zs: List[Cx] = [(Decimal(0), Decimal(0))]
    for f in DL.zero_freqs(order, band_hz):
        h = pi * _decimal(f) / rate
        s, c = _sin(h), _cos(h)
        zs += [(-2 * s * s, 2 * s * c), (-2 * s * s, -2 * s * c)]     # exp(+-2 j h) - 1
    ps = [(_decimal(float(p.real)) - 1, _decimal(float(p.imag))) for p in DL.butter_hp_poles(order, corner_hz, rate)]
    return zs, ps


def _band_power(zs: Sequence[Cx], ps: Sequence[Cx], rate: int, band: Tuple[float, float]) -> float:
    """The integral of |NTF|^2 over `band` (Hz) from its zeros and poles, each less 1."""
    import numpy as np
    nodes, weights = np.polynomial.legendre.leggauss(NOISE_NODES)
    lo, hi = band
    if not 0.0 <= lo < hi <= rate / 2.0:
        raise ValueError(f"a band within 0 to {rate / 2.0:g} Hz, not {lo!r} to {hi!r}")
    tot = 0.0
    pi = _pi()
    for x, wt in zip(nodes, weights):
        h = pi * _decimal(0.5 * (hi - lo) * (float(x) + 1.0) + lo) / rate
        s, c = _sin(h), _cos(h)
        w = (-2 * s * s, 2 * s * c)                                   # exp(2 j h) - 1
        num = den = Decimal(1)
        for z in zs:
            num *= (w[0] - z[0]) ** 2 + (w[1] - z[1]) ** 2
        for p in ps:
            den *= (w[0] - p[0]) ** 2 + (w[1] - p[1]) ** 2
        tot += float(wt) * float(num / den)
    return 0.5 * (hi - lo) * tot


def realized(loop: Any, order: int, corner_hz: float, band_hz: float, rate: int) -> Dict[str, float]:
    """How the loop, from its doubles as they are, stands to the wanted filter: "poleError" and "zeroError", the largest
    relative errors of (p - 1) over its poles and of (z - 1) over the zeros of its noise transfer function, and
    "noiseDb", its noise from NOISE_FROM_HZ to band_hz over that of the wanted zeros and poles."""
    if len(loop.c) != order or len(loop.g) != order:
        raise ValueError(f"a loop of order {order}, not one with {len(loop.c)} c and {len(loop.g)} g")
    with localcontext() as ctx:
        ctx.prec = DIGITS + 10
        want_z, want_p = _designed(order, corner_hz, band_hz, rate)
        got_z, got_p = (_roots([_decimal(v) for v in _characteristic(loop, closed)]) for closed in (False, True))
        band = (NOISE_FROM_HZ, float(band_hz))
        noise = _band_power(got_z, got_p, rate, band) / _band_power(want_z, want_p, rate, band)
        return {"poleError": _root_error(got_p, want_p), "zeroError": _root_error(got_z, want_z),
                "noiseDb": 10.0 * math.log10(noise)}


def refusals(r: Dict[str, float]) -> List[str]:
    """Why a loop as realized is not the wanted filter; empty when it is."""
    out = []
    for k, what in (("poleError", "pole"), ("zeroError", "zero")):
        if not r[k] <= POLE_TOL:
            out.append(f"a {what} stands {r[k]:.2g} of its distance from z = 1 away from where it was wanted (at most "
                       f"{POLE_TOL:g})")
    if not abs(r["noiseDb"]) <= NOISE_TOL_DB:
        out.append(f"the in-band noise is {r['noiseDb']:+.3g} dB from the wanted filter's (at most {NOISE_TOL_DB:g})")
    return out
