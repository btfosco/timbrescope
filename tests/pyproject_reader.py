"""pyproject.toml for the tests, read with tomllib."""
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def pyproject(root=ROOT):
    """The whole of the project's pyproject.toml."""
    return tomllib.loads((Path(root) / "pyproject.toml").read_text(encoding="utf-8"))


def setuptools_tables(root=ROOT):
    """Its [tool.setuptools] tables."""
    return pyproject(root)["tool"]["setuptools"]
