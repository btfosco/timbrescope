"""One way to write a figure: how many decimals, which sign, which prefix. The window's twin is QA.fig in
app/ui/js/core.js; tests/test_figs.py runs one table of cases through both and holds them equal.

Two rules, each written here once:

- A level carries its sign. A level in dBV, dBu, dBFS (and the other level units, LEVEL_UNITS) is written with its sign
  always: "+7.730 dBV", "−10.0 dBV"; nought carries none ("0.000 dBV", never "+0.000" or "−0.000"), the sign taken
  after rounding. A bound keeps it ("> +7.730 dBV"). A quantity that cannot be negative (volts, watts, %, Ω, Hz) carries
  none. The minus sign is U+2212.
- A pair is written to one place: the place of the larger. The channels of one reading (two cells of one figure, two
  cells of a table's row) share their decimals and their unit's prefix: the prefix of the larger figure, and the place
  its own significant figures reach (as many as the pair's figure written with the most has, three at least, never
  finer than 0.001 dB), never finer than the finer of the two as they were written: "−100 dB" beside "−98.7 dB" reads
  "−100" beside "−99", never a fourth figure "−100.1"; "0.000007 %" beside "0.0000074 %" reads "0.0000070" beside
  "0.0000074". A bound is rounded outward ("<" up, ">" down), any other to the nearest; its value stays the run's.
  Where the smaller would read nought at that place, a reading stands beside a bound, or a figure cannot be written
  again from its value, each keeps its own. Where one figure stands for both channels the two values agree to the digits shown (app.present's merge
  only joins equal ones)."""
from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence

from dac import text as T

MINUS = "−"
DASH = "—"
# the units of a level: a figure in one of these is signed always (the rule above)
LEVEL_UNITS = ("dBV", "dBu", "dBFS", "dB FS", "dBr", "dBW", "dBqps", "dB SA-CD", "dBm")
# an SI prefix and its factor, for the units that take one (a dB, a % or a ppm takes none)
PREFIXES = {"p": 1e-12, "n": 1e-9, "µ": 1e-6, "m": 1e-3, "": 1.0, "k": 1e3, "M": 1e6}
PREFIXED = ("V", "W", "Ω", "s", "Hz", "A", "F", "H")
SIG_LEAST = 3                       # a pair's figures are read as written to three significant figures at least
DB_DECIMALS = 3                     # never finer than a decibel's step, 0.001 dB (dac.text.STEPS)

# a figure as a cell writes it: a bound, a sign, the digits, then the rest (its unit and anything after)
FIGURE = re.compile(r"^([<>≥≤]\s?)?([+−-]?)(\d+(?:\.(\d+))?)(.*)$", re.S)
_UNITS_RX = "|".join(re.escape(u) for u in LEVEL_UNITS)
# a level's figure: before its unit, or before " to " and the other end of a range in that unit ("2.41 to 2.44 dBV")
_LEVEL_IN_TEXT = re.compile(r"(?<![\w.+−-])(\d+(?:\.\d+)?)(?=\s(?:%s)\b|\sto\s[+−-]?\d+(?:\.\d+)?\s(?:%s)\b)" % (_UNITS_RX, _UNITS_RX))


def ok(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def is_level(unit: Any) -> bool:
    """Whether a figure in `unit` is a level, signed always: dBV, dBu, dBFS, dBr, dBW, dB SA-CD ..."""
    u = str(unit or "").strip()
    return any(u == x or u.startswith(x + " ") for x in LEVEL_UNITS)


def rounded(v: float, dp: int, toward: Optional[str] = None) -> float:
    """v to dp decimals, to the nearest (an exact tie to the even digit), or toward "up" or "down" (a bound outward)."""
    return float(T._rounded(float(v), int(dp), toward))


def fixed(v: Any, dp: int, signed: bool = False, toward: Optional[str] = None) -> str:
    """A figure to dp decimals: the minus sign U+2212, never "−0.0"; signed, a "+" before one above nought once
    rounded; a dash where there is none."""
    if not ok(v):
        return DASH
    x = rounded(float(v), max(int(dp), 0), toward)
    t = f"{abs(x):.{max(int(dp), 0)}f}"
    if float(t) == 0:
        return t
    return (MINUS if x < 0 else "+" if signed else "") + t


def level(v: Any, dp: int, toward: Optional[str] = None) -> str:
    """A level to dp decimals with its sign always: "+7.730", "−10.0", "0.000"."""
    return fixed(v, dp, True, toward)


def signed(text: str) -> str:
    """A level's figure written by another rule given its sign: "7.730" reads "+7.730", "> 7.7" reads "> +7.7"; a
    figure of nought, a dash or a word as it was."""
    m = FIGURE.match(str(text))
    if not m or m.group(2) or float(m.group(3)) == 0:
        return text
    return (m.group(1) or "") + "+" + str(text)[len(m.group(1) or ""):]


def signed_levels(text: str) -> str:
    """Every unsigned figure of a level in a line given its sign: "2.437 V, 7.73 dBV" reads "2.437 V, +7.73 dBV"."""
    return _LEVEL_IN_TEXT.sub(lambda m: m.group(1) if float(m.group(1)) == 0 else "+" + m.group(1), str(text))


# -- the pair ----------------------------------------------------------------------------------------------------------

def _split_unit(unit: str):
    """(prefix, base) of a unit that takes a prefix ("mV": ("m", "V")); None for one that takes none."""
    u = str(unit or "").strip()
    if u in PREFIXED:
        return "", u
    if len(u) >= 2 and u[0] in PREFIXES and u[1:] in PREFIXED:
        return u[0], u[1:]
    return None


def _parse(text: str, unit: str) -> Optional[Dict[str, Any]]:
    """A cell's figure: its bound, sign, digits, decimals, its unit (in its text or beside it) and what follows."""
    m = FIGURE.match(str(text or ""))
    if not m:
        return None
    rest = m.group(5)
    inner = re.match(r"^(\s?)([^\s(;,]+)(.*)$", rest, re.S) if rest.strip() else None
    if inner and (inner.group(2) == "%" or _split_unit(inner.group(2)) or inner.group(2).startswith(("dB", "ppm"))):
        u, gap, tail, own = inner.group(2), inner.group(1), inner.group(3), True
    else:
        u, gap, tail, own = str(unit or ""), "", rest, False
    num = float(m.group(3)) * (-1.0 if m.group(2) in (MINUS, "-") else 1.0)
    return {"bound": m.group(1) or "", "sign": m.group(2), "num": num, "dp": len(m.group(4) or ""), "digits": m.group(3), "unit": u, "gap": gap,
            "tail": tail, "own": own}


def _shown(value: Any, p: Dict[str, Any], shown: Any = None) -> Optional[float]:
    """The value in the unit its text is written in: the cell's own `shown`, else its value scaled by the power of ten
    its text is written at, where the text reads back as it ("911.2" of 0.9112 V in mV); None where it doesn't."""
    if ok(shown):
        cand = [float(shown)]
    elif ok(value) and float(value) != 0:
        r = p["num"] / float(value) if p["num"] else 1.0
        k = 10.0 ** round(math.log10(abs(r))) if r else 1.0
        cand = [float(value) * k]
    elif ok(value):
        cand = [0.0]
    else:
        return None
    half = 0.5 * 10.0 ** -p["dp"] + 1e-9 * max(1.0, abs(p["num"]))
    x = cand[0]
    # (a bound written outward is a step off at most; any other the nearest)
    return x if abs(x - p["num"]) <= (2 * half if p["bound"] else half) else None


def _digits(p: Dict[str, Any]) -> int:
    """How many significant figures a parsed figure is written with ("0.0000074": 2, "−100": 3, "0.000": 0)."""
    d = str(p["digits"]).replace(".", "").lstrip("0")
    return len(d)


def _place(nums: Sequence[float], digits: Sequence[int], unit: str = "", finest: Optional[int] = None) -> Optional[int]:
    """The decimals a pair is written to: the place the larger figure's significant figures reach, as many as the pair's
    most and three at least (a figure written to three that dropped its trailing nought, "0.19" of 0.190, is read as
    three), never finer than a decibel's step (0.001 dB, dac.text.STEPS); None where the larger is nought or a smaller
    one other than nought would read nought there."""
    big = max(abs(x) for x in nums)
    if big == 0:
        return None
    n = max(max(digits), SIG_LEAST)
    dp = max(0, n - 1 - math.floor(math.log10(big) + 1e-12))
    if str(unit or "").startswith("dB"):
        dp = min(dp, DB_DECIMALS)
    if finest is not None:
        dp = min(dp, max(0, int(finest)))                # (never a decimal neither figure was written with)
    if dp > 12 or any(x != 0 and abs(x) < 0.5 * 10.0 ** -dp for x in nums):
        return None
    return dp


def _finest(places: Sequence[Any], to_u: str) -> int:
    """The finer of the places the figures were written to, in the unit `to_u` ("911" mV is written to 0.001 V)."""
    fac = lambda u: PREFIXES[(_split_unit(u) or ("", ""))[0]]       # noqa: E731
    return max(int(dp) + int(round(math.log10(fac(u) / fac(to_u)))) for dp, u in places)


def pair(cells: Iterable[Dict[str, Any]]) -> None:
    """The channels' cells of one figure written to one place (the rule above), in place: each a dict with its "text",
    "value" (and "unit", "bound", "shown" where it has them). A cell with no figure (a dash, a word) is left out."""
    got = []
    for c in cells:
        if not isinstance(c, dict):
            continue
        p = _parse(c.get("text"), c.get("unit") or "")
        if p is None:
            continue
        x = _shown(c.get("value"), p, c.get("shown"))
        if x is None:
            continue
        got.append((c, p, x))
    if len(got) < 2 or len({p["bound"].strip() for _, p, _ in got}) > 1:
        return                                           # (a reading beside a bound: each written by its own rule)
    units = {p["unit"] for _, p, _ in got}
    if len(units) > 1:
        sp = [_split_unit(u) for u in units]
        if any(s is None for s in sp) or len({s[1] for s in sp}) != 1:
            return                                       # (two quantities, or units with no prefix that differ)
    if len(units) == 1 and len({p["dp"] for _, p, _ in got}) == 1:
        return                                           # (one unit, one place already: as written)
    fac = lambda u: PREFIXES[(_split_unit(u) or ("", ""))[0]]       # noqa: E731
    big = max(got, key=lambda g: abs(g[1]["num"]) * fac(g[1]["unit"]))
    to_u = big[1]["unit"]
    plan = [(c, p, x * fac(p["unit"]) / fac(to_u), p["num"] * fac(p["unit"]) / fac(to_u)) for c, p, x in got]
    dp = _place([q[3] for q in plan], [_digits(p) for _, p, _ in got], to_u, _finest([(p["dp"], p["unit"]) for _, p, _ in got], to_u))
    if dp is None:
        return
    for c, p, x, _ in plan:
        toward = T.TOWARD.get(p["bound"].strip()) if p["bound"].strip() in ("<", ">") else None
        t = fixed(x, dp, signed=p["sign"] == "+" or is_level(to_u), toward=toward)
        unit_txt = (p["gap"] + to_u) if p["own"] else ""
        c["text"] = p["bound"] + t + unit_txt + p["tail"]
        if not p["own"] and c.get("unit") and c.get("unit") != to_u:
            c["unit"] = to_u


def pair_texts(texts: Sequence[str], values: Sequence[Any], bounds: Sequence[Optional[str]] = ()) -> List[str]:
    """pair() for the cells of a table's row given as texts and the values they were written from."""
    cells = [{"text": t, "value": v, "bound": (list(bounds) + [None] * len(texts))[i]} for i, (t, v) in enumerate(zip(texts, values))]
    pair(cells)
    return [c["text"] for c in cells]


def differ(a: str, b: str) -> bool:
    """Whether two channels' texts of one reading are written to different places where the rule would write them to
    one (the readability check's class, QA.fig.differ its twin): one unit, or one quantity in two prefixes, and a place
    the rule gives that one of them is not written to."""
    pa, pb = _parse(a, ""), _parse(b, "")
    if not pa or not pb or pa["bound"].strip() != pb["bound"].strip():
        return False
    sa, sb = _split_unit(pa["unit"]), _split_unit(pb["unit"])
    if pa["unit"] != pb["unit"] and (not sa or not sb or sa[1] != sb[1]):
        return False
    if pa["unit"] == pb["unit"] and pa["dp"] == pb["dp"]:
        return False
    fa, fb = PREFIXES[(sa or ("", ""))[0]], PREFIXES[(sb or ("", ""))[0]]
    to = fa if abs(pa["num"]) * fa >= abs(pb["num"]) * fb else fb
    to_u = pa["unit"] if abs(pa["num"]) * fa >= abs(pb["num"]) * fb else pb["unit"]
    dp = _place([pa["num"] * fa / to, pb["num"] * fb / to], [_digits(pa), _digits(pb)], pa["unit"],
                _finest([(pa["dp"], pa["unit"]), (pb["dp"], pb["unit"])], to_u))
    if dp is None:
        return False
    return pa["unit"] != pb["unit"] or pa["dp"] != dp or pb["dp"] != dp
