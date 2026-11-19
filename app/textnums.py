"""Numbers from the lines of a curve file (a weighting, a correction, a limit curve), read as they were written.

A file saved where the comma is the decimal mark ("31,5;-39,4", "20,00<tab>-1,25") is read with the comma as a decimal
mark: when no line holds a decimal point, some number holds a comma between digits, and every line separates its fields
some other way (a semicolon, a tab or a space). Otherwise a comma separates fields, as in "20,-1,1". The rule is the one
the loudspeaker impedance import (speaker.parse_text) uses. A line that still yields more numbers than the file's
columns is refused by the caller (too_many), never taken as other numbers."""
from __future__ import annotations

import re
from typing import List, Optional

NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_DATA = re.compile(r"^\s*[-+−.\d]")


def is_data(line: str) -> bool:
    """Whether a line starts with a number (a heading or a comment doesn't)."""
    return _DATA.match(line) is not None


def _clean(line: str) -> str:
    return line.strip().replace("−", "-")


def decimal_comma(lines: List[str]) -> bool:
    """Whether the data lines are written with decimal commas: no decimal point anywhere in them, a comma between digits
    somewhere, and every line separating its fields by a semicolon, a tab or a space."""
    body = [_clean(ln) for ln in lines if ln.strip()]
    if not body or any("." in ln for ln in body) or not any(re.search(r"\d,\d", ln) for ln in body):
        return False
    return all(re.search(r"[;\t]", ln) or re.search(r"\S\s+\S", ln) for ln in body)


def _decimal(line: str, dc: bool) -> str:
    s = _clean(line)
    return re.sub(r"(?<=\d),(?=\d)", ".", s) if dc else s


def fields(line: str, dc: bool) -> List[str]:
    """A line's fields, stripped: split at each comma, semicolon or tab where it has one (an empty field stays, as an
    open side), else at spaces. With dc, a comma between digits is a decimal mark first, not a separator."""
    s = _decimal(line, dc)
    if re.search(r"[,;\t]", s):
        return [c.strip() for c in re.split(r"[,;\t]", s)]
    return s.split()


def numbers(line: str, dc: bool) -> List[float]:
    """Every number on a line, read with decimal commas when dc."""
    return [float(v) for v in NUMBER.findall(_decimal(line, dc))]


def too_many(n: int, k: int, what: str) -> str:
    """The words for line n (from 1) that holds k numbers where `what` are expected."""
    return (f"Line {n} holds {k} number{'' if k == 1 else 's'} where {what} are expected (are some written with decimal "
            f"commas?): nothing was taken from the file.")


def as_number(cell: str) -> Optional[float]:
    try:
        return float(cell)
    except ValueError:
        return None
