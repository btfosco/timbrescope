"""pyproject.toml's [tool.setuptools] tables for the tests, on every Python the program supports (3.9 on).

With tomllib where Python has it (3.11 on); otherwise by the small reader below, which knows only what those tables
hold: keys, quoted or not, given strings, lists of strings (over several lines too), true or false. A value it cannot
read (an inline table, say) is left out rather than guessed; the tests compare it with tomllib wherever that exists."""
import ast
import re
from pathlib import Path

try:
    import tomllib
except ImportError:                    # Python 3.9 and 3.10
    tomllib = None

ROOT = Path(__file__).resolve().parents[1]
TABLES = ("tool.setuptools", "tool.setuptools.package-data")


def _value(text):
    """A TOML value of the kinds the tables hold, or raises ValueError."""
    t = text.strip()
    if t in ("true", "false"):
        return t == "true"
    try:
        return ast.literal_eval(t)
    except (ValueError, SyntaxError) as e:
        raise ValueError(f"not a value this reader knows: {t!r}") from e


def plain_toml(text):
    """The [tool.setuptools] tables of a pyproject.toml, without tomllib: {"packages": [...], "package-data": {...},
    and any other key of [tool.setuptools] whose value it can read}."""
    out, table, key, buf = {}, None, None, ""
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip() if not buf else raw.strip()
        if key is None:
            head = re.fullmatch(r"\[([^\]]+)\]", line)
            if head:
                table = head.group(1).strip()
                continue
            m = re.match(r'("[^"]*"|[A-Za-z0-9_.-]+)\s*=\s*(.*)$', line)
            if not m or table not in TABLES:
                continue
            key, buf = m.group(1).strip('"'), m.group(2)
        else:
            buf += " " + line
        if buf.count("[") == buf.count("]"):
            try:
                value = _value(buf)
            except ValueError:
                key, buf = None, ""
                continue
            if table == "tool.setuptools":
                out[key] = value
            else:
                out.setdefault("package-data", {})[key] = value
            key, buf = None, ""
    return out


def setuptools_tables(root=ROOT):
    """The [tool.setuptools] tables of the project's pyproject.toml, by tomllib where Python has it."""
    text = (Path(root) / "pyproject.toml").read_text(encoding="utf-8")
    if tomllib is None:
        return plain_toml(text)
    return tomllib.loads(text)["tool"]["setuptools"]
