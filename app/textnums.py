"""Numbers from the lines of a curve file (a weighting, a correction, a limit curve), read as they were written.

A file saved where the comma is the decimal mark ("31,5;-39,4", "20,00<tab>-1,25") is read with the comma as a decimal
mark: when no line holds a decimal point, some number holds a comma between digits, and every line separates its fields
some other way (a semicolon, a tab or a space). Otherwise a comma separates fields, as in "20,-1,1". The rule is the one
the loudspeaker impedance import (speaker.parse_text) uses. A line that still yields more numbers than the file's
columns is refused by the caller (too_many), never taken as other numbers. The decimal mark and the separator are decided
once for the whole file: in a file read with decimal points, a line with a comma between digits that can't be a separator
there (the line also has a semicolon or a tab, or a space inside a comma-separated field), or a comma-separated file whose
lines hold different numbers of fields where some comma stands between digits, is refused, naming the line (mixed).
A decimal comma on a comma-separated line that keeps the file's number of fields ("31,5,-1.0" among "20,-1.25,10.0")
can't be told from a separator, and is read as one: the help and docs/api.md say so."""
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


def unquote(line: str) -> str:
    """A line with its double quotes taken out, as a spreadsheet's export quotes each cell ("20","-50.5"). Only after
    quoted_comma has passed the file: the quotes are what keep a comma inside a cell from being a separator."""
    return line.replace('"', "")


def quoted_comma(lines: List[str]) -> Optional[str]:
    """Words refusing the first data line (from 1) with a comma between digits inside a quoted cell ("-1,25", "1,000"),
    or None. Quotes round a cell with a comma in it are a spreadsheet's way of saying the comma is not a separator: a
    decimal comma, or a thousands separator, which can't be told apart. With the quotes taken out it would be read as a
    separator and the line as other numbers, so the file is refused."""
    for n, ln in enumerate(lines, 1):
        s = _clean(ln)
        if '"' not in s or s.startswith(("#", ";", "*")) or not is_data(unquote(s)):
            continue
        for cell in re.findall(r'"([^"]*)"', s):
            if re.search(r"\d,\d", cell):
                return (f"Line {n} has a comma inside a quoted number (\"{cell}\"): a decimal comma and a thousands "
                        f"separator can't be told apart there, so nothing was taken from the file. Write the numbers "
                        f"without quotes, with decimal points.")
    return None


def _comma_fields(line: str) -> List[str]:
    return [c.strip() for c in _clean(line).split(",")]


def mixed(rows: List[tuple], dc: bool) -> Optional[str]:
    """Words refusing the first data line (n, line) that doesn't fit the file's decimal mark and separator, or None when
    every line fits. Read with decimal commas (dc) every line fits. Read with decimal points, a comma between digits has
    to be a separator: a line where it can't be (the line also has a semicolon or a tab, or a field between its commas
    holds a space between two numbers) is written with a decimal comma; and in a file with a comma between digits, a
    line with another number of fields than the commonest may be one ("31,5,-39.4" against "20,-50.5")."""
    if dc:
        return None
    marked = [(n, ln) for n, ln in rows if re.search(r"\d,\d", _clean(ln))]
    if not marked:
        return None
    for n, ln in marked:
        s = _clean(ln)
        if re.search(r"[;\t]", s) or any(re.search(r"\S\s+\S", c) for c in _comma_fields(s)):
            return (f"Line {n} has a decimal comma where the file's other numbers have decimal points: nothing was taken "
                    f"from the file. Write every number one way.")
    counts = [len(fields(ln, False)) for _, ln in rows]
    common = max(set(counts), key=counts.count)
    for (n, ln), k in zip(rows, counts):
        if k != common:
            return (f"Line {n} has {k} fields where the file's other lines have {common} (is a decimal comma written "
                    f"where the others have decimal points?): nothing was taken from the file.")
    return None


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


_KILO = re.compile(r"((?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*k(?:hz)?(?![a-z0-9])", re.I)
_UNIT = re.compile(r"(?<![a-z])(?:hertz|hz|db\s*spl|db\(a\)|dba|dbr|db|degrees|deg)(?![a-z])|°", re.I)
_SEPARATORS = re.compile(r"[\s,;]*")


def _kilo(s: str) -> str:
    # a k with a digit straight after it ('1k2', a resistor's way of writing 1200) is left alone, and so no plain line:
    # read as 1 kHz with the 2 run on, it gave 1000.02 Hz
    return _KILO.sub(lambda m: repr(float(m.group(1)) * 1000.0), s)


def plain(line: str) -> bool:
    """Whether a line holds nothing but numbers, separators and units (Hz, Hertz, kHz or a k after the number, dB, dBr,
    dBA, dB(A), dB SPL, degrees, deg, °): '20 Hz, -50.5 dB' and '1 kHz<tab>0' are; '48 kHz 24 bit', '1 kHz = 0 dB',
    '2 mics, 3 positions' and '20 -50.5 (lower limit)' aren't (a title led by a number, whose numbers are no point, or
    a point with a note: the two can't be told apart)."""
    rest = _UNIT.sub(" ", NUMBER.sub(" ", _kilo(_clean(line))))
    return _SEPARATORS.fullmatch(rest) is not None


def numbers_scaled(line: str, dc: bool) -> List[float]:
    """Every number on a plain line, read with decimal commas when dc; a number written with kHz or k after it (1 kHz,
    1k) is read in Hz."""
    return [float(v) for v in NUMBER.findall(_kilo(_decimal(line, dc)))]


def wordy(n: int, what: str) -> str:
    """The words for line n (from 1): led by a number, but holding words besides its numbers and units."""
    return (f"Line {n} holds words besides its numbers and units, so it can't be told whether it is a title or a "
            f"point: nothing was taken from the file. Start a title or a note with #, and make every line of points "
            f"{what} only.")


def too_many(n: int, k: int, what: str) -> str:
    """The words for line n (from 1) that holds k numbers where `what` are expected."""
    return (f"Line {n} holds {k} number{'' if k == 1 else 's'} where {what} are expected (are some written with decimal "
            f"commas?): nothing was taken from the file.")


def as_number(cell: str) -> Optional[float]:
    try:
        return float(cell)
    except ValueError:
        return None
