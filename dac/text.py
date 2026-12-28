"""Numbers and dashes in words, for anything a person reads: three significant figures, never exponent notation, the
minus sign U+2212 (never a hyphen), the unit after the number. A reading that is not a number is a dash with its reason.

sig() and minus() mirror app/words.py so that a figure reads the same in the window and in a DAC result; the dac
package does not import the app, so they are repeated here rather than shared.

No figure is printed finer than the smallest step its unit can mean ([design 11]; [design errata E20]): three
significant figures at any size would print a flat response as "−0.000000872 dB". STEPS holds the step per unit, in one
table: a level or ratio in decibels (dB, dBc, dBFS, dBV, dB SA-CD ...) to 0.001 dB, an angle to 0.001°, parts in a
million to 0.0001 ppm, a percentage to 0.0001 %. A figure other than nought that rounds to nought at its step prints as
nought to that step, with its sign dropped ("0.000 dB"), so it reads as "under the step"; nought itself (a reference, a
level as set: "0 dB re L1") reads "0". Volts and seconds have no step: their callers choose the prefix (mV, µs, ns ...)
and three significant figures follow. The rules are the program's own house style.

A bound or an interval's end is rounded outward, so the figure printed still holds the one it stands for
([design 11.2]; [design errata E20]): a "<" bound and an upper end round up, a ">" bound and a lower end round down
("< −110.68 dBc" reads "< −110 dBc", never "< −111 dBc")."""
from __future__ import annotations

import math
import re
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Any, Optional

MINUS = "−"
DASH = "—"
_HYPHEN_FIGURE = re.compile(r"(?<![\w.])-(?=\d)")
# Units written straight after the figure; every other unit takes a space (12°, but 0.06 dB and 1.23 %).
_CLOSED_UNITS = ("°",)

# [design errata E20]: the smallest step a figure is printed to, by unit. A unit that starts with "dB" (dBc, dBFS, dBV,
# dB SA-CD, dBV/√Hz ...) takes the "dB" step; one that starts with "ppm" (ppm/s) the "ppm" step; a unit not here has
# none.
STEPS = {"dB": 0.001, "°": 0.001, "ppm": 0.0001, "%": 0.0001}


def step_for(unit: Optional[str]) -> Optional[float]:
    """The smallest step a figure in `unit` is printed to (STEPS), or None for a unit with none (V, s, Hz ...)."""
    u = str(unit or "").strip()
    if not u:
        return None
    if u in STEPS:
        return STEPS[u]
    for family in ("dB", "ppm"):
        if u.startswith(family):
            return STEPS[family]
    return None


UP, DOWN = "up", "down"        # the ways a bound or an interval's end is rounded (toward)
TOWARD = {"<": UP, ">": DOWN}


def _rounded(v: float, dp: int, toward: Optional[str]) -> Decimal:
    """v to dp decimal places (dp < 0: to tens, hundreds ...): to the nearest, an exact tie to the even digit, as
    round() does; toward UP or DOWN, the next figure at or above (below) v where v is not already one, a figure whose
    nearest double is v's counting as v (0.1 is "0.1", not "0.2" up)."""
    q = Decimal(1).scaleb(-dp)
    exact = Decimal(v)
    with localcontext() as ctx:
        # enough digits for any double at any of these places (1e300 to 0.001 is 304 digits): quantize refuses a
        # result longer than the context's precision
        ctx.prec = max(ctx.prec, exact.adjusted() + dp + 2)
        near = exact.quantize(q, rounding=ROUND_HALF_EVEN)
        if toward is None or float(near) == v:
            return near
        if toward == UP and near < exact:
            return near + q
        if toward == DOWN and near > exact:
            return near - q
        return near


def round_sig(v: float, n: int = 3, toward: Optional[str] = None) -> float:
    """v to n significant figures, toward UP or DOWN (or the nearest): the volts beside a bound are rounded so."""
    v = float(v)
    if v == 0 or not math.isfinite(v):
        return v
    e = math.floor(math.log10(abs(v)))
    r = _rounded(v, n - 1 - e, toward)
    if r != 0 and r.adjusted() > e:
        r = _rounded(v, n - 2 - e, toward)
    return float(r)


def minus(text: str) -> str:
    """A hyphen before a figure as the minus sign: "-102.7 dB" reads "−102.7 dB"."""
    return _HYPHEN_FIGURE.sub(MINUS, str(text))


def sig(v: float, n: int = 3, signed: bool = False, step: Optional[float] = None, toward: Optional[str] = None,
        zeros: bool = False) -> str:
    """A plain figure to n significant figures, with no exponent and no trailing zeros: 3.216 reads 3.22, 0.000398
    reads 0.000398, 5645520 reads 5650000. A minus sign, never a hyphen; signed: a "+" before a positive figure;
    never "−0". A figure that is not finite reads as a dash. step (a power of ten, STEPS): never finer than it, and a
    figure other than nought that rounds to nought at it reads as nought to that step ("0.000" for 0.001), with no
    sign; nought itself (a reference, a level as set) still reads "0". toward: UP or DOWN for a bound or an interval's
    end, so the figure printed holds v (the module's note). zeros: the zeros it ends in stay (9.00)."""
    v = float(v)
    if not math.isfinite(v):
        return DASH
    cap = None
    if step is not None:
        if not step > 0:
            raise ValueError("a step is a figure above 0")
        cap = max(0, -int(math.floor(math.log10(float(step)) + 1e-9)))
        if v != 0 and _rounded(v, cap, toward) == 0:
            return f"{0.0:.{cap}f}"
    if v == 0:
        return "0"
    e = math.floor(math.log10(abs(v)))
    dp = n - 1 - e
    r = _rounded(v, dp, toward)
    if r != 0 and r.adjusted() > e:       # 9.996 to 3 figures is 10.0, not 10.00
        dp -= 1
        r = _rounded(v, dp, toward)
    if cap is not None and dp > cap:
        dp = cap
        r = _rounded(v, dp, toward)
    t = f"{r:.{max(dp, 0)}f}"
    if "." in t and not zeros:
        t = t.rstrip("0").rstrip(".")
    if float(t) == 0:
        return "0"
    if t.startswith("-"):
        return MINUS + t[1:]
    return ("+" + t) if signed else t


def _with_unit(figure: str, unit: str) -> str:
    if not unit:
        return figure
    if unit in _CLOSED_UNITS:
        return figure + unit
    return f"{figure} {unit}"


# A reading that is held against another run's is written with its zeros: 9.00 % and 9.01 %, never "9 %" and "9.01 %".
FULL_KEYS = ("stepOvershootPct", "stepRiseUs", "stepSagPct", "ringKhz", "ringBefore", "ringAfter", "envelopeFloor")


def full(key: Any) -> bool:
    """Whether the reading `key` ("ringBefore:-60") is written with the zeros its figures end in (FULL_KEYS)."""
    return str(key or "").split(":")[0] in FULL_KEYS


OWN_LIMIT_KEYS = ("ringBefore", "ringAfter")        # a bound of these is the measurement's own limit: "≤", and its card says so
OWN_LIMIT_WORDS = "the measurement's own limit"


def own_limit(key: Any, sign: Any) -> bool:
    """Whether a bound `sign` of the reading `key` is what the measurement itself gives there."""
    return sign == "<" and str(key or "").split(":")[0] in OWN_LIMIT_KEYS


def at_most(v: float, unit: str = "") -> str:
    """A bound that is the measurement's own limit, rounded outward: at_most(7.28, "ms") reads "≤ 7.28 ms"."""
    return "≤" + bound("<", v, unit, zeros=True)[1:]


def num(v: Optional[float], unit: str = "", n: int = 3, signed: bool = False, toward: Optional[str] = None, zeros: bool = False) -> str:
    """A figure with its unit after it: num(-104.3, "dB") reads "−104 dB", never finer than the unit's step (STEPS:
    num(-8.72e-7, "dB") reads "0.000 dB"). None or a figure that is not finite reads as a bare dash; a reading that
    carries a reason prints it through dash() instead. toward and zeros: as sig's."""
    if v is None or not math.isfinite(float(v)):
        return DASH
    return _with_unit(sig(v, n, signed, step_for(unit), toward, zeros), unit)


def counted(v: float, noun: str, n: int = 2) -> str:
    """A figure with what it counts: counted(0.021, "sample") reads "0.021 samples", counted(1.0, "sample") "1 sample"."""
    t = sig(v, n)
    return f"{t} {noun}{'' if t == '1' else 's'}"


def db(v: Optional[float], unit: str = "dB", n: int = 3, signed: bool = False) -> str:
    """A figure in decibels (or dBc, dBFS, dB SA-CD, dBV ... as `unit` says): db(-3.0103, "dBFS") reads "−3.01 dBFS"."""
    return num(v, unit, n, signed)


def bound(sign: str, v: float, unit: str = "", n: int = 3, zeros: bool = False) -> str:
    """A bound, rounded outward so it holds its figure: bound("<", -120.4, "dBc") reads "< −120 dBc",
    bound(">", -120.4, "dBc") "> −121 dBc"."""
    if sign not in ("<", ">"):
        raise ValueError(f"a bound is '<' or '>', not {sign!r}")
    if v is None or not math.isfinite(float(v)):
        raise ValueError("a bound needs a finite figure")
    return f"{sign} {num(v, unit, n, toward=TOWARD[sign], zeros=zeros)}"


def dash(reason: Optional[str]) -> str:
    """A reading that is not a number: "— (not measured in this run)". The reason is required [design 0, rule 2]."""
    if reason is None or not str(reason).strip():
        raise ValueError("a dash needs its reason")
    return f"{DASH} ({str(reason).strip()})"
