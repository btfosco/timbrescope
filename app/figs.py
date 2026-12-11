"""One way to write a figure: how many decimals, which sign, which prefix. The window's twin is QA.fig in
app/ui/js/core.js; tests/test_figs.py runs one table of cases through both and holds them equal.

- A figure to dp decimals is rounded to the nearest, an exact tie to the even digit (the figure's exact value, never its
  printed one), or outward for a bound; a figure that rounds to nought is written without a sign ("0.000", never
  "−0.000" or "+0.000"); the minus sign is U+2212; decimals are counted from 0 to 20, and a figure of 1e21 or more, or
  one that is not a number, is a dash.
- A level carries its sign. A level in dBV, dBu, dBFS, dBr, dBW, dB SA-CD (LEVEL_UNITS) is written with its sign always:
  "+7.730 dBV", "−10.0 dBV"; nought carries none. A bound keeps it after its own sign ("> +7.730 dBV"). A quantity that
  cannot be negative (volts, watts, %, Ω, Hz) carries none, nor does a density ("dBV/√Hz") or a step or difference
  between levels ("6 dBV apart").
- A pair is written to one place. The channels of one reading (two cells of one figure, two cells of a table's row) are
  brought to one unit prefix, the larger magnitude's, and both written at the finer of the two places each was written
  at there, never coarser than either, a gained digit taken from the figure's own value; never finer than the unit's
  step (0.001 dB) where neither was written finer. A bound is rounded outward ("<", "≤", "at most" up; ">", "≥",
  "at least" down) and never to a nought its value is not. The pair is left as it is where one of them is not a figure
  (a dash, a word, nought), where a reading stands beside a bound or a bound of the other kind, where the two are
  different quantities, where a text does not read back from its value, where one prefix would take more than
  MAX_PREFIX_DP decimals, or where a figure would gain more than MAX_GAIN decimals ("12.3 %" beside "0.0000074 %").
  One figure stands for both channels only where the two values are equal (app.present's merge joins only equal
  ones)."""
from __future__ import annotations

import math
import re
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Sequence

from dac import text as T

MINUS = "−"
DASH = "—"
MAX_DP = 20                         # the decimals a figure can be written to (the window's toFixed reaches 20 safely)
TOO_LARGE = 1e21                    # a figure this large or larger is not written (the window would write "1e+21")
# the units of a level: a figure in one of these is signed always (the rule above)
LEVEL_UNITS = ("dBV", "dBu", "dBFS", "dB FS", "dBr", "dBW", "dBqps", "dB SA-CD", "dBm")
# an SI prefix and its factor, for the units that take one (a dB, a % or a ppm takes none)
PREFIXES = {"p": 1e-12, "n": 1e-9, "µ": 1e-6, "m": 1e-3, "": 1.0, "k": 1e3, "M": 1e6}
PREFIXED = ("V", "W", "Ω", "s", "Hz", "A", "F", "H")
MAX_PREFIX_DP = 4                   # a pair brought to one prefix takes at most this many decimals, else each keeps its own
MAX_GAIN = 3                        # a figure gains at most this many decimals from its pair, else each keeps its own
# a bound's words and signs, each rounded outward that way
BOUND_WAY = {"<": "up", "≤": "up", "at most": "up", ">": "down", "≥": "down", "at least": "down"}

# a figure as a cell writes it: a bound, a sign, the digits, then the rest (its unit and anything after)
FIGURE = re.compile(r"^((?:at least|at most|[<>≥≤])\s?)?([+−-]?)(\d+(?:\.(\d+))?)(.*)$", re.S)
_UNITS_RX = "|".join(re.escape(u) for u in sorted(LEVEL_UNITS, key=len, reverse=True))
# words after a level's unit that make the figure a difference or a step, never a level ("6 dBV apart")
_NOT_A_LEVEL_AFTER = r"(?!\s(?:steps?|apart|wide|more|less|higher|lower|above|below|louder|quieter)\b)"
_UNIT_END = r"(?![\w/])"            # a unit followed by "/" is a density ("dBV/√Hz"), never a level
# a level's figure in a line: before its unit, or before " to " and the other end of a range in that unit ("2.41 to
# 2.44 dBV"); never after a sign, a "±", a dash of a range ("0–20 dBV") or anything of a word
# (never after a letter, a digit, a sign, "±" (spaced or not), "Δ", a dash of a range or "/": the window's twin the same)
_LEVEL_IN_TEXT = re.compile(r"(?<![\w.+−\-–±/Δ])(?<!±\s)(\d+(?:\.\d+)?)(?=\s(?:%s)%s%s|\sto\s[+−-]?\d+(?:\.\d+)?\s(?:%s)%s)"
                            % (_UNITS_RX, _UNIT_END, _NOT_A_LEVEL_AFTER, _UNITS_RX, _UNIT_END))


def ok(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def is_level(unit: Any) -> bool:
    """Whether a figure in `unit` is a level, signed always: dBV, dBu, dBFS, dBr, dBW, dB SA-CD ... (never a density)."""
    u = str(unit or "").strip()
    return any(u == x or u.startswith(x + " ") for x in LEVEL_UNITS)


def _dp(dp: Any) -> int:
    try:
        return min(max(int(dp), 0), MAX_DP)
    except (TypeError, ValueError):
        return 0


def _rounded(v: float, dp: int, toward: Optional[str] = None) -> Decimal:
    return T._rounded(float(v), _dp(dp), toward)


def rounded(v: float, dp: int, toward: Optional[str] = None) -> float:
    """v to dp decimals, to the nearest (an exact tie to the even digit), or toward "up" or "down" (a bound outward)."""
    return float(_rounded(v, dp, toward))


def fixed(v: Any, dp: int, signed: bool = False, toward: Optional[str] = None) -> str:
    """A figure to dp decimals (0 to MAX_DP): the minus sign U+2212, never "−0.0"; signed, a "+" before one above nought
    once rounded; a dash where there is none, or where it is 1e21 or more."""
    if not ok(v) or abs(float(v)) >= TOO_LARGE:
        return DASH
    dp = _dp(dp)
    x = _rounded(float(v), dp, toward)
    t = f"{abs(x):.{dp}f}"
    if x == 0:
        return t
    return (MINUS if x < 0 else "+" if signed else "") + t


def level(v: Any, dp: int, toward: Optional[str] = None) -> str:
    """A level to dp decimals with its sign always: "+7.730", "−10.0", "0.000"."""
    return fixed(v, dp, True, toward)


def unsigned_nought(text: str) -> str:
    """A figure that reads nought written with no sign: "−0.00" and "+0.000" read "0.00" and "0.000"."""
    return re.sub(r"(^|[\s(<>≤≥])[+−-](0(?:\.0+)?)(?![\d.])", r"\1\2", str(text))


def signed(text: str) -> str:
    """A level's figure written by another rule given its sign: "7.730" reads "+7.730", "> 7.7" reads "> +7.7"; nought
    unsigned ("−0.0" reads "0.0"); a dash or a word as it was."""
    text = unsigned_nought(text)
    m = FIGURE.match(str(text))
    if not m or m.group(2) or float(m.group(3)) == 0:
        return text
    return (m.group(1) or "") + "+" + str(text)[len(m.group(1) or ""):]


def signed_levels(text: str, keep: Sequence[str] = ()) -> str:
    """Every unsigned figure of a level in a line the program made given its sign: "2.437 V, 7.73 dBV" reads "2.437 V,
    +7.73 dBV". `keep`: words a person typed or named inside it (a device's name), never changed."""
    s = str(text)
    held: List[str] = []
    for i, k in enumerate(sorted({str(k) for k in keep if k and str(k) in s}, key=len, reverse=True)):
        held.append(k)
        s = s.replace(k, f"\x00{len(held) - 1}\x00")
    s = _LEVEL_IN_TEXT.sub(lambda m: m.group(1) if float(m.group(1)) == 0 else "+" + m.group(1), s)
    return re.sub(r"\x00(\d+)\x00", lambda m: held[int(m.group(1))], s)


# -- the pair ----------------------------------------------------------------------------------------------------------

def _split_unit(unit: str):
    """(prefix, base) of a unit that takes a prefix ("mV": ("m", "V")); None for one that takes none."""
    u = str(unit or "").strip()
    if u in PREFIXED:
        return "", u
    if len(u) >= 2 and u[0] in PREFIXES and u[1:] in PREFIXED:
        return u[0], u[1:]
    return None


def _fac(unit: str) -> float:
    return PREFIXES[(_split_unit(unit) or ("", ""))[0]]


def _parse(text: str, unit: str) -> Optional[Dict[str, Any]]:
    """A cell's figure: its bound, sign, digits, decimals, its unit (in its text or beside it) and what follows."""
    m = FIGURE.match(str(text or ""))
    if not m:
        return None
    rest = m.group(5)
    u, gap, tail, own = str(unit or ""), "", rest, False
    lead = re.match(r"^(\s?)", rest).group(1)
    after = rest[len(lead):]
    for lu in sorted(LEVEL_UNITS, key=len, reverse=True):          # (a unit of two words, "dB SA-CD", whole)
        if after.startswith(lu) and not re.match(r"[\w/]", after[len(lu):len(lu) + 1] or " "):
            u, gap, tail, own = lu, lead, after[len(lu):], True
            break
    else:
        inner = re.match(r"^(\s?)([^\s(;,]+)(.*)$", rest, re.S) if rest.strip() else None
        if inner and (inner.group(2) == "%" or _split_unit(inner.group(2)) or inner.group(2).startswith(("dB", "ppm"))):
            u, gap, tail, own = inner.group(2), inner.group(1), inner.group(3), True
    num = float(m.group(3)) * (-1.0 if m.group(2) in (MINUS, "-") else 1.0)
    bound = m.group(1) or ""
    return {"bound": bound, "way": BOUND_WAY.get(bound.strip()), "sign": m.group(2), "num": num,
            "dp": len(m.group(4) or ""), "unit": u, "gap": gap, "tail": tail, "own": own}


def _shown(value: Any, p: Dict[str, Any], shown: Any = None) -> Optional[float]:
    """The value in the unit its text is written in: the cell's own `shown`, else its value scaled by the power of ten
    its text is written at, where the text reads back as it ("911.2" of 0.9112 V in mV); None where it doesn't, and for
    a text of nought (which tells no scale)."""
    if p["num"] == 0:
        return None
    if ok(shown):
        x = float(shown)
    elif ok(value) and float(value) != 0:
        # (a unit that takes a prefix may stand a power of 1000 from its value, "911.2" mV of 0.9112 V; any other, a dB,
        # a %, bits, none: its text and its value are one figure, or the pair is left alone)
        e = round(math.log10(abs(p["num"] / float(value))))
        if (e % 3 != 0) if _split_unit(p["unit"]) else (e != 0):
            return None
        x = float(f"{float(value) * 10.0 ** e:.12g}")   # (the scaling's own rounding taken off: 7600 Hz is 7.6 kHz)
    else:
        return None
    half = 0.5 * 10.0 ** -p["dp"] + 1e-9 * max(1.0, abs(p["num"]))
    # (a bound written outward is a step off at most; any other the nearest)
    return x if abs(x - p["num"]) <= (2 * half if p["bound"] else half) else None


def _step_dp(unit: str) -> Optional[int]:
    st = T.step_for(unit)
    return None if st is None else max(0, -int(math.floor(math.log10(st) + 1e-9)))


def _plan(cells: Iterable[Dict[str, Any]]):
    """What pair() writes: [(cell, new text, new unit or None)], or None where the pair is left as it is."""
    got = []
    for c in cells:
        if not isinstance(c, dict):
            return None
        p = _parse(c.get("text"), c.get("unit") or "")
        if p is None:
            return None                                  # (a dash or a word: the pair as it is)
        x = _shown(c.get("value"), p, c.get("shown"))
        if x is None:
            return None
        got.append((c, p, x))
    if len(got) < 2:
        return None
    if len({p["way"] for _, p, _ in got}) > 1 or len({bool(p["bound"]) for _, p, _ in got}) > 1:
        return None                                      # (a reading beside a bound, or bounds of two kinds)
    units = {p["unit"] for _, p, _ in got}
    if len(units) > 1:
        sp = [_split_unit(u) for u in units]
        if any(s is None for s in sp) or len({s[1] for s in sp}) != 1:
            return None                                  # (two quantities, or units with no prefix that differ)
    if len(units) == 1 and len({p["dp"] for _, p, _ in got}) == 1:
        return None                                      # (one unit, one place already: as written)
    big = max(got, key=lambda g: abs(g[2]) * _fac(g[1]["unit"]))
    to_u = big[1]["unit"]
    places = [p["dp"] + int(round(math.log10(_fac(to_u) / _fac(p["unit"])))) for _, p, _ in got]
    dp = max(places)
    if dp < 0 or dp > MAX_DP or (len(units) > 1 and dp > MAX_PREFIX_DP) or dp - min(places) > MAX_GAIN:
        return None                                      # ("12.3 %" beside "0.0000074 %": each as it is)
    sd = _step_dp(to_u)
    own_here = [p["dp"] for _, p, _ in got if p["unit"] == to_u]
    if sd is not None and dp > sd:
        dp = max([sd] + own_here)                        # (never finer than the unit's step where neither was written finer)
    out = []
    for c, p, x in got:
        xt = float(f"{x * _fac(p['unit']) / _fac(to_u):.12g}")
        if p["way"] and _rounded(xt, dp, p["way"]) == 0:
            return None                                  # (a bound never rounded to a nought its value is not)
        t = fixed(xt, dp, signed=p["sign"] == "+" or is_level(to_u), toward=p["way"])
        text = p["bound"] + t + ((p["gap"] + to_u) if p["own"] else "") + p["tail"]
        out.append((c, text, to_u if (not p["own"] and c.get("unit") and c.get("unit") != to_u) else None))
    if all(text == c.get("text") and u is None for c, text, u in out):
        return None
    return out


def pair(cells: Iterable[Dict[str, Any]]) -> None:
    """The channels' cells of one figure written to one place (the rule above), in place: each a dict with its "text",
    "value" (and "unit", "shown" where it has them)."""
    plan = _plan(list(cells))
    for c, text, u in plan or []:
        c["text"] = text
        if u:
            c["unit"] = u


def pair_texts(texts: Sequence[str], values: Sequence[Any]) -> List[str]:
    """pair() for the cells of a table's row given as texts and the values they were written from."""
    cells = [{"text": t, "value": v} for t, v in zip(texts, values)]
    pair(cells)
    return [c["text"] for c in cells]


def differ(a: str, b: str) -> bool:
    """Whether two channels' texts of one reading, as shown, are written to different places where the rule would write
    them to one (the readability check's class, QA.fig.differ its twin): read from their texts alone, each taken as its
    own value; a pair the rule leaves alone by what its texts show is never said to differ."""
    pa, pb = _parse(a, ""), _parse(b, "")
    if not pa or not pb:
        return False
    plan = _plan([{"text": a, "value": pa["num"], "shown": pa["num"]}, {"text": b, "value": pb["num"], "shown": pb["num"]}])
    return bool(plan) and any(text != t for (_, text, _), t in zip(plan, (a, b)))
